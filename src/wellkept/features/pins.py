"""Pins ("always keep this chat"), in wellkept's own ~/.wellkept/pins.json. Never touches a chat.

A pin is {home, home_label, title, file: [project folder, file name], pinned_at, keep?}. `keep` means
wellkept also holds its own copy (archive.py).
"""

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path, PurePosixPath, PureWindowsPath

from wellkept import index, runfile, wsl
from wellkept.features.memory_manager import encode
from wellkept.features.sessions import _read
from wellkept.homes import DRIVE, Home
from wellkept.parse.claude_json import read_mcp
from wellkept.parse.memory import project_of
from wellkept.writes import NotFound, WriteRefused, atomic_write

_lock = threading.Lock()


def path() -> Path:
    return runfile.home() / "pins.json"


def read() -> dict[str, dict] | None:
    """None: the file exists but can't be used (so it must not be overwritten)."""
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    ok = isinstance(data, dict) and all(isinstance(v, dict) for v in data.values())
    return data if ok else None


def change(fn) -> None:
    """Run fn(pins) and save what it left, one change at a time."""
    with _lock:
        pins = read()
        if pins is None:
            raise WriteRefused(f"wellkept can't read its own {path().name}, so it won't overwrite it.")
        fn(pins)
        runfile.home().mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(path(), json.dumps(pins, indent=2).encode())
        os.chmod(path(), 0o600)


def chat_id(h: Home, file: Path) -> str:
    return id_of(h.id, file)


def id_of(home: str, file: Path) -> str:
    key = f"{file.parent.name}/{file.name}"
    return f"{home}:{hashlib.sha1(key.encode('utf-8', 'surrogatepass')).hexdigest()[:12]}"


def project_names(h: Home, db: Path) -> dict[str, str]:
    """{folder name under projects/: the path it stands for}. The name can't be decoded (every odd
    character became "-"), so it is matched against the folders this home is known to use."""

    def run(con: sqlite3.Connection) -> list[str]:
        return [r[0] for r in con.execute("SELECT DISTINCT cwd FROM sessions WHERE home = ?", (h.id,)) if r[0]]

    projects = wsl.last_known(("projects", h.id), h.root, lambda: list(read_mcp(h.claude_json)[1]), [])
    known = [p.replace("/", "\\") if DRIVE.match(p) else p for p in [h.native_root, *projects, *_read(db, run, [])] if p.startswith("/") or DRIVE.match(p)]
    out: dict[str, str] = {}
    for p in known:
        out.setdefault(encode(p), p)
    for p in known:
        for up in (PureWindowsPath(p) if DRIVE.match(p) else PurePosixPath(p)).parents:
            out.setdefault(encode(str(up)), str(up))
    return out


def find(homes: list[Home], db: Path, cid: str) -> tuple[Home, Path, dict] | None:
    """The chat an id names: (home, file, {title, cwd}). Found by listing, never built from the id."""
    for h in homes:
        if cid.rpartition(":")[0] != h.id:
            continue
        wsl.check(h.root)
        for f in index.transcripts(h):
            if chat_id(h, f) != cid:
                continue

            def run(con: sqlite3.Connection):
                return con.execute("SELECT title, first_prompt, cwd FROM sessions WHERE path = ?", (str(f),)).fetchone()

            r = _read(db, run, None)
            # A chat that doesn't say where it ran is indexed under its folder's name: not a real path.
            cwd = r["cwd"] if r and r["cwd"] != f.parent.name else project_of(project_names(h, db), f.parent.name)
            return h, f, {"title": (r and (r["title"] or r["first_prompt"])) or "Untitled chat", "cwd": cwd}
    return None


def new(h: Home, f: Path, info: dict) -> dict:
    return {"home": h.id, "home_label": h.label, "title": info["title"], "file": [f.parent.name, f.name], "pinned_at": time.time()}


def archive_dir(cid: str) -> Path:
    return runfile.home() / "archive" / re.sub(r"[^A-Za-z0-9-]", "-", cid)


def set_pin(homes: list[Home], db: Path, cid: str, pinned: bool) -> None:
    if pinned:
        got = find(homes, db, cid)
        if got is None:
            raise NotFound("no such chat")
        change(lambda pins: pins.update({cid: {**pins.get(cid, {}), **new(*got)}}))
        return
    pins = read()
    if pins == {} or (pins and cid not in pins):
        return
    if pins and pins[cid].get("keep") and (archive_dir(cid) / "manifest.json").is_file():
        raise WriteRefused("wellkept holds a copy of this chat. Stop keeping it first.", "kept")
    change(lambda pins: pins.pop(cid, None))


def is_gone(h: Home, pin: dict) -> bool:
    """Only when the file is really absent: a home or folder we can't read now hasn't lost anything."""
    projects = h.config_dir / "projects"
    try:
        folder, name = pin["file"]
        wsl.check(projects)
        if not projects.is_dir():
            return False
        (projects / folder / name).lstat()
    except FileNotFoundError:
        return True
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return False
