"""The tokens of every reply, from the same transcript lines the chat index reads.

- Claude Code writes one reply on several lines, each with the reply's `usage`; the first can still
  say 0. So: one entry per message id, with the highest output seen.
- A reply can be in more than one file: /branch and a wellkept fork copy it (`forkedFrom`), and so
  does Claude Code when it continues a chat in a new file (`requestSessionId`, or in a subagent's
  file `sessionId`, keeps the old chat's id). Those are marked `copied`; who counts them is decided
  when the page is built, because the original may be gone.
- Each reply also notes what was true when it was made: the effort, how much text the instruction
  files had, and whether you or something else (a finished background job, a helper's report, a
  schedule) started the turn. Sizes only: the instruction text itself is never kept.
"""

from dataclasses import dataclass
from pathlib import Path

from wellkept.parse import hooklog, mcplog
from wellkept.parse.common import TooDeep, chat_line


@dataclass
class Reply:
    msg: str
    ts: str
    model: str | None
    turn: int  # as features/sessions.py counts them; 0 in a subagent's file
    input: int
    read: int
    w5: int
    w1h: int
    out: int
    fast: bool
    compacted: bool  # the first reply after a compaction
    copied: bool
    side: bool  # a subagent's reply (old versions wrote them into the chat's own file)
    effort: str | None = None
    rules: int = 0  # letters in the instruction files Claude Code had loaded
    auto: int = 0  # 0: you started this turn; else the chat's nth start by something else
    after: str = "you"  # what this reply waited for: "you", a "tool", or "auto" (as above)


ASKS = ("AskUserQuestion", "ExitPlanMode")  # tools whose result is your answer


def _n(v) -> int:
    return v if type(v) is int and v > 0 else 0


class Replies:
    """Takes transcript lines one by one. `owner`: the id of the chat the file belongs to."""

    def __init__(self, owner: str) -> None:
        self.owner = owner
        self._found: dict[str, Reply] = {}
        self._compacted = False
        self._rules: dict[str, int] = {}  # instruction file -> its length, as last loaded
        self._auto = self._autos = 0
        self._after = "you"
        self._asks: set[str] = set()  # tool calls that wait for your answer

    def all(self) -> list[Reply]:
        return list(self._found.values())

    def line(self, d: dict, ts: str | None, model: str | None, turn: int) -> None:
        if d.get("type") == "system" and d.get("subtype") == "compact_boundary":
            self._compacted = True
        if d.get("type") == "attachment":
            self._loaded(d.get("attachment"))
        elif d.get("type") == "user":
            self._started(d)
        msg = d.get("message")
        if d.get("type") == "assistant" and isinstance(msg, dict) and isinstance(msg.get("content"), list):
            self._asks.update(b["id"] for b in msg["content"] if isinstance(b, dict) and b.get("name") in ASKS and isinstance(b.get("id"), str))
        if d.get("type") != "assistant" or not ts or not isinstance(msg, dict) or msg.get("model") == "<synthetic>":
            return
        u = msg.get("usage")
        if not isinstance(u, dict):
            return
        mid = msg.get("id") if isinstance(msg.get("id"), str) else d.get("uuid")
        if not isinstance(mid, str):
            return
        split = u.get("cache_creation")
        split = split if isinstance(split, dict) else {"ephemeral_5m_input_tokens": u.get("cache_creation_input_tokens")}  # 5 minutes is the API's default
        tokens = {
            "input": _n(u.get("input_tokens")),
            "read": _n(u.get("cache_read_input_tokens")),
            "w5": _n(split.get("ephemeral_5m_input_tokens")),
            "w1h": _n(split.get("ephemeral_1h_input_tokens")),
            "out": _n(u.get("output_tokens")),
        }
        old = self._found.get(mid)
        if old:
            if tokens["out"] > old.out:
                old.__dict__.update(tokens)
            return
        copied = "forkedFrom" in d or any(isinstance(d.get(k), str) and d[k] != self.owner for k in ("sessionId", "requestSessionId"))
        side = d.get("isSidechain") is True
        self._found[mid] = Reply(mid, ts, model, turn, **tokens, fast=u.get("speed") == "fast", compacted=self._compacted and not side, copied=copied, side=side)
        if not side:
            self._compacted = False
            new = self._found[mid]
            new.rules, new.auto, new.after = sum(self._rules.values()), self._auto, self._after
            new.effort = d["effort"] if isinstance(d.get("effort"), str) else None

    def _loaded(self, a) -> None:
        if not isinstance(a, dict):
            return
        if a.get("type") == "queued_command" and isinstance(a.get("origin"), dict) and a["origin"].get("kind") == "human":
            self._auto = 0  # you typed while it was working: what follows is yours
        if a.get("type") != "instructions":
            return
        gone, files = a.get("removed"), a.get("files")
        for path in gone if isinstance(gone, list) else []:
            if isinstance(path, str):
                self._rules.pop(path, None)
        for f in files if isinstance(files, list) else []:
            if isinstance(f, dict) and isinstance(f.get("path"), str) and isinstance(f.get("content"), str):
                self._rules[f["path"]] = len(f["content"])

    def _started(self, d: dict) -> None:
        """Who started what follows. A tool's result, a note (isMeta) without a sender and a compaction's
        summary start nothing."""
        msg, origin, source = d.get("message"), d.get("origin"), d.get("promptSource")
        content = msg.get("content") if isinstance(msg, dict) else None
        if d.get("isSidechain") or d.get("isCompactSummary"):
            return
        results = [b.get("tool_use_id") for b in content if isinstance(b, dict) and b.get("type") == "tool_result"] if isinstance(content, list) else []
        if results:
            self._after = "you" if any(isinstance(i, str) and i in self._asks for i in results) else "tool"
            return
        kind = origin.get("kind") if isinstance(origin, dict) else None
        if source == "system" or (isinstance(kind, str) and kind != "human"):
            self._autos += 1
            self._auto = self._autos
            self._after = "auto"
        elif kind == "human" or not d.get("isMeta"):
            self._auto = 0
            self._after = "you"


def subagent(path: Path, chat: str) -> tuple[list[Reply], list[hooklog.Hook], list[mcplog.Call], int]:
    """Every reply in one subagent file of a chat, what hooks did there, its MCP calls, and how many lines are lost (like Transcript.lost)."""
    from wellkept.parse.transcript import PIECE, SKIP_PREFIX, _copied, _val, utc

    found, hooks, calls, lost = Replies(chat), hooklog.HookLog(), [], 0
    with path.open("rb", buffering=PIECE) as f:
        for raw in f:
            if raw.startswith(SKIP_PREFIX) or not any(w in raw for w in (b'"assistant"', b'"permissionDecision"', b'"hookEvent"')):
                continue
            try:
                d = chat_line(raw)
            except ValueError as e:
                lost += isinstance(e, TooDeep)
                continue
            if isinstance(d, dict):
                msg, ts = d.get("message"), utc(d.get("timestamp"))
                hooks.line(d, ts)
                if b'"assistant"' not in raw:
                    continue
                found.line(d, ts, _val(msg.get("model")) if isinstance(msg, dict) else None, 0)
                calls += mcplog.calls(d, ts, _copied(d, chat))
    return found.all(), hooks.all, calls, lost
