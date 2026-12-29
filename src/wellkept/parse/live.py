"""One of Claude Code's status files (~/.claude/sessions/<pid>.json) -> one safe record.

Undocumented and internal, so it is judged by shape and words: every field we use must have
the type we know and every word must be one we know. Anything else is "unknown", never a guess.
The files beside it (<pid>.<hash>.key) hold tokens and are never opened."""

import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from wellkept import wsl

TESTED_VERSIONS = {"2.1.354", "2.1.357"}  # versions this was tried on: Windows, WSL
MAX_BYTES = 65_536
NAME = re.compile(r"([0-9]{1,10})\.json")
SESSION = re.compile(r"[0-9a-fA-F-]{36}")

STATES = {"busy": "working", "shell": "working", "idle": "idle"}
WAITS = {"permission prompt": ("waiting", "approval"), "input needed": ("waiting", "answer"), "dialog open": ("dialog", None)}


@dataclass(frozen=True)
class Status:
    pid: int  # from the file's name
    state: str = "unknown"  # working | waiting | dialog | idle | unknown
    need: str | None = None  # approval | answer, only while waiting
    why: str | None = None  # why it is unknown
    session_id: str | None = None
    cwd: str | None = None
    version: str | None = None
    proc_start: str | None = None
    domain: str | None = None  # which machine and process list the pid belongs to
    since: int | None = None  # ms: when the status last changed
    untested: bool = False


def files(folder: Path) -> dict[str, tuple[int, int]]:
    """{file name: (modified time, size)} of the status files in a sessions folder."""
    out = {}
    try:
        wsl.check(folder)
        with os.scandir(folder) as it:
            for e in it:
                try:
                    if NAME.fullmatch(e.name) and e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        out[e.name] = (st.st_mtime_ns, st.st_size)
                except OSError:
                    continue  # it went away
    except OSError:
        pass
    return out


def read(path: Path) -> Status | None:
    """None: gone, a link, too big or not JSON (perhaps caught mid-write)."""
    pid = int(NAME.fullmatch(path.name)[1])
    try:
        wsl.check(path)
        if os.name == "nt" and path.is_symlink():  # Windows has no NOFOLLOW
            return None
        # NONBLOCK: a pipe with this name must not hang us. NOFOLLOW: never read through a link.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return None
        d = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return None
    return _status(pid, d)


def _status(pid: int, d: object) -> Status:
    if not isinstance(d, dict):
        return Status(pid, why="the file has a different shape")
    # Half a character pair (Windows allows it in a folder name) can't be sent on, so it becomes "?".
    text = lambda k: d[k].encode("utf-8", "replace").decode() if isinstance(d.get(k), str) else None
    session, start, since = text("sessionId"), text("procStart"), d.get("statusUpdatedAt")
    ok = {
        "pid": type(d.get("pid")) is int and d["pid"] == pid,
        "sessionId": bool(session and SESSION.fullmatch(session)),
        "cwd": bool(text("cwd")),
        "version": bool(text("version")),
        "procStart": bool(start and re.fullmatch(r"[0-9]+", start)),
        "pidDomain": d.get("pidDomain") is None or text("pidDomain") is not None,  # older versions had none
        "status": text("status") is not None,
        "statusUpdatedAt": type(since) is int and since > 0,
    }
    known = dict(
        session_id=session if ok["sessionId"] else None,
        cwd=text("cwd"),
        version=text("version"),
        proc_start=start if ok["procStart"] else None,
        domain=text("pidDomain"),
        untested=text("version") not in TESTED_VERSIONS,
    )
    if bad := [k for k, good in ok.items() if not good]:
        return Status(pid, why=f"{', '.join(bad)} missing or in a new form", **known)
    if d["status"] == "waiting":
        state, need = WAITS.get(text("waitingFor") or "", ("unknown", None))
    else:
        state, need = STATES.get(d["status"], "unknown"), None
    why = "Claude Code uses a word wellkept doesn't know" if state == "unknown" else None
    return Status(pid, state, need, why, since=since, **known)
