"""The one gate to files inside a WSL distro, seen from Windows.

Just looking at \\\\wsl.localhost\\Ubuntu\\... starts a stopped Ubuntu. So every such look
passes check(), which asks Windows first; asking starts nothing. What a page last read is kept, in
memory only, and shown while the distro is stopped."""

import functools
import re
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from wellkept import homes

FRESH = 1.0  # seconds an answer about running distros counts; asking takes about 60 ms
SHARE = re.compile(r"^[\\/]{2}(?:[?.][\\/]UNC[\\/])?(?:wsl\.localhost|wsl\$)[\\/]+([^\\/]+)", re.IGNORECASE)

now = time.time


class Stopped(OSError):
    """The file is inside a distro that isn't running (or that we can't be sure about)."""

    def __init__(self, distro: str, sure: bool = True) -> None:
        why = f"{distro} is stopped, and opening its files would start it." if sure else f"Windows didn't say whether {distro} is running, so wellkept leaves its files alone."
        super().__init__(f"{why} {f'Start {distro}' if sure else 'Wait a moment'}, then try again.")
        self.distro, self.sure = distro, sure


class Failed(OSError):
    """A command inside a distro didn't work."""


def distro_of(p) -> str | None:
    m = SHARE.match(str(p))
    return m[1] if m else None


def linux(p) -> str:
    """The path inside the distro. Letters Linux allows in a name and Windows doesn't (such as `:`) show
    as U+F0xx on the share."""
    path = str(p)
    if m := SHARE.match(path):
        path = path[m.end() :].replace("\\", "/") or "/"
    return "".join(chr(ord(c) - 0xF000) if 0xF001 <= ord(c) <= 0xF07F else c for c in path)


def run(distro: str, *argv: str) -> str:
    """One command in a distro that check() let us into."""
    try:
        r = subprocess.run(["wsl.exe", "-d", distro, "-e", *argv], capture_output=True, timeout=20, **homes._no_window())
        if r.returncode == 0:
            return r.stdout.decode("utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        pass
    raise Failed(f"wellkept couldn't read or set a file's permissions in {distro}, so it didn't go on. Try again.")


# --- is it running? ---------------------------------------------------------------------------

_ask = threading.Lock()
_answer: tuple[float, set[str] | None] = (float("-inf"), None)
_refused: dict[str, int] = {}  # how often check() said no, per distro


def running(distro: str, fresh: float | None = None) -> bool | None:
    """None: Windows couldn't say. `fresh`: how old the answer may be, for a look that can't risk FRESH."""
    global _answer
    with _ask:  # one question at a time; the others wait for its answer
        if abs(now() - _answer[0]) > (FRESH if fresh is None else fresh):
            names = homes.running_distros()  # can take 10 seconds, so the time is noted after it
            _answer = (now(), None if names is None else {n.lower() for n in names})
        names = _answer[1]
    return None if names is None else distro.lower() in names


def check(p) -> None:
    """Call before any look at a file that may be in WSL. Raises Stopped."""
    d = distro_of(p)
    passed = _passed.get()
    if d is None or (passed is not None and d in passed):
        return
    if not (up := running(d)):
        _refused[d] = _refused.get(d, 0) + 1
        raise Stopped(d, up is False)
    if passed is not None:
        passed.add(d)


_passed: ContextVar[set | None] = ContextVar("passed", default=None)  # distros the write under way was let into
_written: set[str] = set()  # distros written to since the last after_write()


def one_write(fn: Callable) -> Callable:
    """For a function that changes files. Once let into a distro it stays let in until it returns:
    refused halfway, it could neither finish nor put things back. (That can start a distro that
    stopped at that very moment, which is better than a half-done write.)"""

    @functools.wraps(fn)
    def run(*args, **kwargs):
        if _passed.get() is not None:  # part of a bigger write
            return fn(*args, **kwargs)
        passed: set[str] = set()
        token = _passed.set(passed)
        try:
            return fn(*args, **kwargs)
        finally:
            _passed.reset(token)
            with _lock:
                _written.update(passed)

    run.one_write = True
    return run


def refusals(p) -> int:
    """Compare before and after a long read: a difference means it saw only part of the distro."""
    return _refused.get(distro_of(p) or "", 0)


# --- what was last read -------------------------------------------------------------------------


@dataclass
class _Last:
    distro: str
    at: float
    value: object


_last: dict[tuple, _Last] = {}
_writes = 0
_lock = threading.Lock()
_seen: ContextVar[dict | None] = ContextVar("seen", default=None)


def last_known(key: tuple, where, read: Callable, default=None):
    """read(), or its last result while the distro `where` is in is stopped (`default` if there is none)."""
    d = distro_of(where)
    if d is None:
        return read()
    began, before = _writes, refusals(where)
    try:
        check(where)
        value = read()
    except Stopped:
        pass
    else:
        if refusals(where) == before:  # else it stopped halfway, and some of its files looked missing
            with _lock:
                if began == _writes:
                    _last[key] = _Last(d, now(), value)
            return value
    kept = _last.get(key)
    if (seen := _seen.get()) is not None:
        seen.setdefault(d, []).append(kept.at if kept else None)
    return kept.value if kept else default


@contextmanager
def noting():
    """Collects which distros a page couldn't read, for the note on that page."""
    seen: dict[str, list] = {}
    token = _seen.set(seen)
    try:
        yield seen
    finally:
        _seen.reset(token)


def notes(seen: dict[str, list]) -> list[dict]:
    """[{name, at: when the oldest data shown was read (None: nothing to show), sure}]"""
    return [
        {"name": d, "at": min((t for t in ats if t is not None), default=None), "sure": running(d) is not None}
        for d, ats in sorted(seen.items())
    ]


def after_write() -> None:
    """What was read before a write may be wrong now, also when Windows can't say any more whether the
    distro runs. One that is stopped and wasn't written to keeps its last known data."""
    global _writes
    names = {x.distro for x in list(_last.values())}
    up = {d for d in names if running(d)}
    with _lock:
        _writes += 1
        for key in [k for k, x in _last.items() if x.distro in up | _written]:
            del _last[key]
        _written.clear()


# --- for tests ------------------------------------------------------------------------------------


def reset_answer() -> None:
    global _answer
    _answer = (float("-inf"), None)


def forget_all() -> None:
    reset_answer()
    _last.clear()
    _refused.clear()
    _written.clear()
