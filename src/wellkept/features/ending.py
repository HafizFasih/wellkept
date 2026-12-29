"""How a turn ended, from the end of the chat's own file (measured).

Claude Code's status file only says "idle". About 0.1 s later the chat's file gets its last line: a reply,
"[Request interrupted by user]" after Esc, or an error in Claude Code's own words (isApiErrorMessage).
After Esc before Claude's first word, the last line is your own message.
A helper's error goes into the helper's file, and the chat goes on."""

from datetime import datetime
from pathlib import Path

from wellkept import wsl
from wellkept.features.context import end
from wellkept.parse.common import chat_line, redact
from wellkept.parse.transcript import SKIP_PREFIX

BY_YOU = "[Request interrupted by user"
LONGEST = 120  # characters of an error a popup shows


def read(path: Path, since: int) -> tuple[str, str] | None:
    """What was said last since then (ms): ("error", its text) | ("you", ""): you stopped it | ("nobody", ""): no
    answer came. None: anything else."""
    wsl.check(path)
    with path.open("rb") as f:
        data = end(f, f.seek(0, 2), _last)[1]
    d = _last(data) or {}
    try:
        if datetime.fromisoformat(d["timestamp"]).timestamp() * 1000 < since:
            return "nobody", ""  # an older turn's
        content = d["message"]["content"]
        text = content if isinstance(content, str) else content[0]["text"]
        if d["type"] == "assistant" and d.get("isApiErrorMessage") is True:
            line = redact(text.strip().split("\n")[0])
            return "error", line if len(line) <= LONGEST else line[: LONGEST - 1].rstrip() + "…"
        if d["type"] == "user" and text.startswith(BY_YOU):
            return "you", ""
        # Claude Code's own lines after a command, such as /compact, are "user" too and begin with a tag.
        yours = d["type"] == "user" and not text.startswith("<") and not d.get("isCompactSummary")
        return ("nobody", "") if yours else None
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        return None


def _last(data: bytes) -> dict | None:
    """The last message of the chat itself."""
    for raw in reversed(data.split(b"\n")):
        if raw.startswith(SKIP_PREFIX) or not (b'"user"' in raw or b'"assistant"' in raw):
            continue
        try:
            d = chat_line(raw)
        except ValueError:
            continue  # also a line that is still being written
        if isinstance(d, dict) and d.get("type") in ("user", "assistant") and not d.get("isSidechain") and not d.get("isMeta"):
            return d
    return None
