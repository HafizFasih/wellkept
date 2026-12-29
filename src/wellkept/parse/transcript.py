"""Session transcript (JSONL) -> searchable messages + session facts. Read-only, line by line.

Allowlist: only the fields named here are read. Identity lines (`session-owner`), request copies
(`api-request*`, except the sizes of MCP tools: mcplog), attachments, thinking, images, hook-injected
(`isMeta`) and compaction summaries are never extracted. Secrets are redacted before anything leaves this module.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from wellkept import wsl
from wellkept.parse.common import TooDeep, capped, chat_line
from wellkept.parse import hooklog, mcplog
from wellkept.parse.compaction import Compaction, Compactions
from wellkept.parse.usage import Replies, Reply

TEXT_CAP = 20_000  # one user/assistant text block
TOOL_CAP = 2_000  # tool output: the start is what people search for
INPUT_CAP = 500  # tool input (command, file path, pattern)
TITLE_CAP = 120
SKIP_PREFIX = b'{"type":"api-request'  # 21% of bytes; always written with type first (checked 2.1.321-2.1.355)

# Read in 1 MB pieces: from Windows, each piece is one trip into WSL. Three chats, 174 MB: 1.9 s, and 10-15 s with Python's 8 KB.
PIECE = 1 << 20


@dataclass
class Message:
    uuid: str | None
    role: str  # user | assistant
    kind: str  # text | tool
    ts: str | None
    branch: str | None
    text: str
    gone: int | None = None  # the compaction that hid it from Claude, from 1
    older: bool = False  # claude.ai: an earlier version of an edited prompt or a retried answer


# Values watched per reply. Only short plain ids are kept: anything else reads as missing.
_VALUE = re.compile(r"[A-Za-z0-9._:/\[\]-]{1,80}")


def _val(v) -> str | None:
    return v if isinstance(v, str) and _VALUE.fullmatch(v) else None


@dataclass
class Run:
    """Consecutive replies of one chat with the same settings, within one UTC hour (so the browser
    can place them on the user's local day)."""

    first: str
    last: str
    n: int
    version: str | None
    requested_model: str | None
    model: str | None
    effort: str | None
    cache: str | None
    advisor: str | None

    def values(self) -> tuple:
        return (self.version, self.requested_model, self.model, self.effort, self.cache, self.advisor)


@dataclass
class Transcript:
    messages: list[Message] = field(default_factory=list)
    cwd: str | None = None
    title: str | None = None
    custom_title: str | None = None  # a name set with /rename, /branch or a wellkept fork; beats ai-title
    first_prompt: str | None = None
    versions: list[str] = field(default_factory=list)
    runs: list[Run] = field(default_factory=list)
    replies: list[Reply] = field(default_factory=list)  # tokens
    compactions: list[Compaction] = field(default_factory=list)
    bypass: str | None = None  # when Claude last worked here without permission checks
    hooks: list[hooklog.Hook] = field(default_factory=list)
    mcp_calls: list[mcplog.Call] = field(default_factory=list)
    mcp_tools: list[tuple[str, str, str]] = field(default_factory=list)  # tools it got whole
    mcp_seen: str | None = None  # the servers this chat had: names, lengths and status
    app: str | None = None  # "desktop" or "cowork"; None: the terminal, or it doesn't say
    script: bool = False  # a program started it (`claude -p`, the Agent SDK), so its settings aren't the user's
    bad_lines: int = 0
    lost: int = 0  # bad lines that were whole: not just a last line that is being written
    lines: int = 0


# Claude Code's cleanup spares a chat whose first or last line with an entry point has one of these (measured).
APPS = {"claude-desktop": "desktop", "claude-desktop-3p": "desktop", "local-agent": "cowork"}


def _app(first, last) -> str | None:
    return next((APPS[e] for e in (first, last) if isinstance(e, str) and e in APPS), None)


def app_of(path: Path) -> str | None:
    """The same answer as parse() gives, from the file's ends only: for a chat that isn't in the index yet."""

    def named(line: bytes):
        if b'"entrypoint"' not in line:
            return None
        try:
            d = chat_line(line)
        except ValueError:  # broken, or the piece starts in the middle of it
            return None
        return d.get("entrypoint") if isinstance(d, dict) else None

    wsl.check(path)
    with path.open("rb") as f:
        first = next((e for e in map(named, f) if e), None)
        if first is None:
            return None
        size, piece = f.seek(0, 2), 1 << 18
        while True:
            f.seek(max(0, size - piece))
            last = next((e for e in map(named, reversed(f.read(piece).split(b"\n"))) if e), None)
            if last is not None or piece >= size:
                return _app(first, last)
            piece *= 8


def utc(ts) -> str | None:
    """Any ISO timestamp -> 'YYYY-MM-DDTHH:MM:SS.mmmZ' in UTC, so plain string order is time order."""
    if not isinstance(ts, str):
        return None
    try:
        d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


EMPTY = "\u2014"  # stands for a tool output without text (a picture): the page gives outputs to calls in order
_ESCAPED = re.compile(r"\\(.)")


def tool_call(name, given) -> str:
    """'Bash {"command": "ls"}', with real line breaks: written as \\n, search would read "nLisbon"."""
    s = json.dumps(given, ensure_ascii=False) if given is not None else ""
    return f"{name} {_ESCAPED.sub(lambda m: {'n': chr(10), 't': chr(9), 'r': ''}.get(m[1], m[0]), s)}"


def _tool_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            b.get("text", "")
            for b in content
            if isinstance(b, dict) and b.get("type") == "text"
        )
    return ""


def _blocks(role: str, content) -> list[tuple[str, str]]:
    """(kind, text) pieces of one message."""
    if isinstance(content, str):
        return [("text", capped(content, TEXT_CAP))]
    if not isinstance(content, list):
        return []
    out, text = [], []
    for b in content:
        if not isinstance(b, dict):
            continue
        t = b.get("type")
        if t == "text" and isinstance(b.get("text"), str):
            text.append(b["text"])
        elif t == "tool_use":
            name = str(b.get("name", "tool"))
            out.append(("tool", capped(tool_call(name, b.get("input")), len(name) + 1 + INPUT_CAP)))
        elif t == "tool_result":
            out.append(("tool", capped(_tool_text(b.get("content")), TOOL_CAP).strip() or EMPTY))
    if text:
        out.insert(0, ("text", capped("\n".join(text), TEXT_CAP)))
    return out


def parse(path: Path) -> Transcript:
    tr = Transcript()
    usage, turn = Replies(path.stem), -1  # turn: counted like features/sessions.py does
    hid, hooks, servers = Compactions(), hooklog.HookLog(), mcplog.McpLog()
    mode = started_in = last_in = None
    with path.open("rb", buffering=PIECE) as f:
        for raw in f:
            if not raw.strip():
                continue
            tr.lines += 1
            if raw.startswith(SKIP_PREFIX) and not raw.startswith(mcplog.SHAPE):
                continue
            try:
                d = chat_line(raw)
            except ValueError as e:
                tr.bad_lines += 1
                tr.lost += isinstance(e, TooDeep)
                continue
            if not isinstance(d, dict):
                tr.bad_lines += 1
                continue
            t = d.get("type")
            if "entrypoint" in d:
                last_in = d["entrypoint"]
                started_in = started_in or last_in
            if t == "ai-title" and isinstance(d.get("aiTitle"), str):
                tr.title = capped(d["aiTitle"].strip(), TITLE_CAP)  # the last one wins
                continue
            if t == "custom-title" and isinstance(d.get("customTitle"), str):
                tr.custom_title = capped(d["customTitle"].strip(), TITLE_CAP)
                continue
            if isinstance(d.get("permissionMode"), str) and not _copied(d, path.stem):  # on every prompt, or alone after Shift+Tab
                mode = d["permissionMode"]
            msg = d.get("message")
            ts = utc(d.get("timestamp"))
            hid.line(d, ts)
            hooks.line(d, ts)
            servers.line(d, ts, _copied(d, path.stem))
            if t in ("assistant", "system", "user", "attachment"):
                usage.line(d, ts, _val(msg.get("model")) if isinstance(msg, dict) else None, max(turn, 0))
            if (
                t not in ("user", "assistant")
                or d.get("isMeta")
                or d.get("isCompactSummary")
                or d.get("isSidechain")
            ):
                continue
            if not isinstance(msg, dict):
                continue
            if isinstance(d.get("cwd"), str) and not tr.cwd:
                tr.cwd = d["cwd"]
            v = d.get("version")
            if isinstance(v, str) and (not tr.versions or tr.versions[-1] != v):
                tr.versions.append(v)
            branch = d.get("gitBranch") if isinstance(d.get("gitBranch"), str) else None
            uuid = d.get("uuid") if isinstance(d.get("uuid"), str) else None
            if t == "assistant" and ts:
                _add_run(tr, d, msg, ts)
                if mode == "bypassPermissions" and not _copied(d, path.stem):
                    tr.bypass = max(tr.bypass or "", ts)
            for kind, text in _blocks(t, msg.get("content")):
                text = text.strip()  # already redacted by capped
                if not text:
                    continue
                if t == "user" and kind == "text" and tr.first_prompt is None:
                    tr.first_prompt = " ".join(text.split())[:TITLE_CAP]
                tr.messages.append(Message(uuid, t, kind, ts, branch, text))
                if turn < 0 or (t == "user" and kind == "text"):
                    turn += 1
                hid.message(t, turn)
    tr.app = _app(started_in, last_in)
    tr.script = isinstance(started_in, str) and started_in.startswith("sdk-")
    tr.replies, tr.hooks = usage.all(), hooks.all
    tr.mcp_calls, tr.mcp_seen, tr.mcp_tools = servers.calls, servers.seen(), servers.described()
    tr.compactions = hid.all
    for m in tr.messages:
        m.gone = hid.gone.get(m.uuid)
    return tr


def _copied(d: dict, chat: str) -> bool:
    """A line that came from another chat (/branch, a fork, a chat continued in a new file)."""
    return "forkedFrom" in d or any(isinstance(d.get(k), str) and d[k] != chat for k in ("sessionId", "requestSessionId"))


def _add_run(tr: Transcript, d: dict, msg: dict, ts: str) -> None:
    model = msg.get("model")
    if model == "<synthetic>":  # Claude Code's own placeholder replies, not a model call
        return
    vals = (_val(d.get("version")), _val(d.get("requestedModel")), _val(model), _val(d.get("effort")), _val(d.get("promptCacheRequested")), _val(d.get("advisorModel")))
    last = tr.runs[-1] if tr.runs else None
    if last and last.values() == vals and last.first[:13] == ts[:13] and ts >= last.last:
        last.last, last.n = ts, last.n + 1
    else:
        tr.runs.append(Run(ts, ts, 1, *vals))
