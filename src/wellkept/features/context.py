"""How full an open chat is, and where Claude Code will compact it (measured).

- Full: the last reply's input + cache tokens. The same number as in the status line and /context.
- Where: about 33,000 tokens before the auto-compact window. The window comes from the model and the
  settings; --autocompact and environment variables of a terminal can't be seen from here.

Reads only: the end of the transcript, and the compaction keys of the settings files.
"""

import re
from collections.abc import Callable
from pathlib import Path

from wellkept import wsl
from wellkept.features.retention import settings_files
from wellkept.homes import Home
from wellkept.parse import settings_check
from wellkept.parse.common import chat_line
from wellkept.parse.compaction import context_tokens
from wellkept.parse.transcript import PIECE, SKIP_PREFIX

FIRST = PIECE  # how much of a file's end is read first
ROOM = 33_000  # Claude Code compacts this many tokens before the window is full
WARN = 85  # percent of the way
AGAIN = 30  # seconds after which the settings are read again, for a chat that said nothing new
WRONG = 105  # further past the point than this, the window can't be what we think it is
LONG = "[1m]"  # an older model with a 1M window
SMALLEST = 100_000  # Claude Code ignores a smaller window
AUTO = 400_000  # its own choice on models with a 1M window


class Reader:
    """Remembers how far each transcript was read, so only what is new is read again."""

    def __init__(self) -> None:
        self._seen: dict[Path, tuple[int, tuple[int, str | None] | None]] = {}

    def look(self, path: Path) -> tuple[int, str | None] | None:
        """(tokens, model) of the last reply; (0, None) right after a compaction; None: not known."""
        try:
            wsl.check(path)
            with path.open("rb") as f:
                size = f.seek(0, 2)
                at, found = self._seen.get(path, (None, None))
                if at is not None and at <= size:
                    f.seek(at)
                    data = f.read(size - at)
                else:
                    at, data = end(f, size, _last)
                    found = None
        except OSError:
            return None
        whole = data.rfind(b"\n") + 1  # the last line may still be being written
        found = _last(data[:whole]) or found
        self._seen[path] = (at + whole, found)
        return found


def end(f, size: int, found: Callable[[bytes], object]) -> tuple[int, bytes]:
    """The end of a file, and where it begins: bigger and bigger pieces until one holds what is looked for."""
    piece = FIRST
    while True:
        at = max(0, size - piece)
        f.seek(at)
        data = f.read(size - at)
        if at:
            cut = data.find(b"\n") + 1  # starts in the middle of a line
            at, data = at + cut, data[cut:]
        if size <= piece or found(data):
            return at, data
        piece *= 4


def _last(data: bytes) -> tuple[int, str | None] | None:
    for raw in reversed(data.split(b"\n")):
        if raw.startswith(SKIP_PREFIX) or not (b'"usage"' in raw or b'"compact_boundary"' in raw):
            continue
        try:
            d = chat_line(raw)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("isSidechain"):
            continue
        if d.get("type") == "system" and d.get("subtype") == "compact_boundary":
            return 0, None
        if tokens := context_tokens(d):
            model, asked = d["message"].get("model"), d.get("requestedModel")
            if isinstance(asked, str) and asked == f"{model}{LONG}":
                model = asked  # only the model asked for says that the window is 1M
            return tokens, model if isinstance(model, str) else None
    return None


def _holds(model: str) -> int | None:
    """How many tokens a model holds; None: a model we don't know."""
    m = re.fullmatch(r"claude-(opus|sonnet|haiku|fable|mythos)-(\d+)(?:-(\d{1,2}))?", model)
    if not m:
        return None
    since = {"opus": (4, 7), "sonnet": (5, 0), "haiku": (5, 5), "fable": (0, 0), "mythos": (0, 0)}[m[1]]
    return 1_000_000 if (int(m[2]), int(m[3] or 0)) >= since else 200_000


def _size(v) -> int | None:
    """A window as the settings hold it, or as an environment variable does ("200k")."""
    if isinstance(v, str) and (m := re.fullmatch(r"(\d+)([kKmM]?)", v.strip())):
        v = int(m[1]) * {"": 1, "k": 1000, "m": 1_000_000}[m[2].lower()]
    return v if type(v) is int and v >= SMALLEST else None


def cutoff(h: Home, cwd: str | None, model: str | None) -> int | None:
    """The tokens at which this chat is compacted; None: never, or we can't tell."""
    long = (model or "").endswith(LONG)
    model = re.sub(r"-\d{8}$", "", (model or "").removesuffix(LONG))
    holds = _holds(model)
    if holds is None:
        return None
    if long:
        holds = 1_000_000
    try:
        files = settings_files(h, cwd)
    except OSError:  # its folder can't be checked now: a stopped WSL, no permission
        return None
    window, on, env = None, None, {}
    for scope, path in files:  # the strongest first
        try:
            data = settings_check.in_effect(path, scope == "managed")
        except OSError:
            continue
        own = data.get("modelSettings")
        own = own.get(model) if isinstance(own, dict) else None
        for v in (own.get("autoCompactWindow") if isinstance(own, dict) else None, data.get("autoCompactWindow")):
            if window is None:
                window = "auto" if v == "auto" else _size(v)
        if on is None and isinstance(data.get("autoCompactEnabled"), bool):
            on = data["autoCompactEnabled"]
        if isinstance(data.get("env"), dict):
            env = {**data["env"], **env}
    off = any(str(env.get(k, "")).lower() in ("1", "true") for k in ("DISABLE_AUTO_COMPACT", "DISABLE_COMPACT"))
    if on is False or off or "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE" in env:
        return None
    window = _size(env.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW")) or window
    if window in (None, "auto"):
        window = holds if long else AUTO  # a 1M window that was asked for is used whole (tried: no compaction at 420k)
    return min(window, holds) - ROOM


def percent(h: Home, cwd: str | None, tokens: int, model: str | None) -> int | None:
    """How far along the way to its compaction a chat is."""
    if not tokens:
        return 0
    at = cutoff(h, cwd, model)
    p = tokens * 100 // at if at else None
    return None if p is None or p > WRONG else min(p, 99)
