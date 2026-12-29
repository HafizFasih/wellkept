"""Retention guard, warn-only. Which chats Claude Code's own cleanup will delete, and when.

Rules measured with Claude Code 2.1.357, not taken from documentation:
- A chat expires `cleanupPeriodDays` after its file's **modified time** (default 30). Dates inside
  the file don't count. The cleanup runs about once a day, over **every** project of that home.
- The settings of the folder Claude Code starts in win over the user's: managed > local > project >
  user. So one project's file can shorten retention for all projects ("shorteners").
- `settings.json` counts only when starting in exactly that folder; `settings.local.json` also from
  subfolders of the same git repo, where the repo root's file beats the subfolder's own. Not on Windows,
  nor when the root is the home folder or not yours (docs: settings, "Where Claude Code keeps the local
  file in a git repository"): there only the file beside `settings.json` counts.
- A settings file that can't be parsed, or a value that isn't a whole number above 0, pauses the
  cleanup: nothing is deleted. So does any other error that turns off a file which sets the days (measured).
  A file that is off without setting them just doesn't count: the default of 30 days runs.
- Chats from the Desktop app or Cowork (Claude Code 2.1.358; docs: since 2.1.248) stay for good, unless an
  administrator sets the days, or `desktopSessionCleanupPeriodDays` (administrator's, then the user's;
  never a project's; 0 = no limit) is set: then they go after the longer of the two. A wrong value for it
  pauses the cleanup too, but only in the user's own file.
- An administrator's files (Claude Code 2.1.358): the last one that sets the days wins, and then nothing of the
  user's or a project's pauses the cleanup. A wrong value there is left out, and Desktop chats lose their
  own days with it. Only broken JSON there pauses.

Reads only. Pins (pins.py) and copies of kept chats (archive.py) live in wellkept's own folder.
"""

import json
import os
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from wellkept import fs, index, wsl
from wellkept.features import archive, memory_place, pins as pinned
from wellkept.features.pins import set_pin  # noqa: F401  (part of this feature's API)
from wellkept.features.sessions import _read
from wellkept.homes import DRIVE, Home, system
from wellkept.parse import settings_check
from wellkept.parse.claude_json import read_mcp
from wellkept.parse.memory import project_of
from wellkept.parse.transcript import app_of
from wellkept.parse.common import read_text, safe_dir, strict_json
from wellkept.writes import WriteRefused  # noqa: F401

KEY = "cleanupPeriodDays"
DESKTOP_KEY = "desktopSessionCleanupPeriodDays"
DEFAULT_DAYS = 30
SOON_DAYS = 7
DAY = 86400
# Settings set by an administrator.
MANAGED = {
    "windows": "C:\\Program Files\\ClaudeCode\\managed-settings.json",
    "macos": "/Library/Application Support/ClaudeCode/managed-settings.json",
    "linux": "/etc/claude-code/managed-settings.json",
}
FOREVER_DAYS = 36500  # people set huge values to keep chats; a date 100 years on is one every clock can hold


def _expires(modified: float, days: int) -> float:
    return modified + min(days, FOREVER_DAYS) * DAY


# --- settings ---------------------------------------------------------------------------------


def _setting(path: Path, managed: bool = False, key: str = KEY) -> tuple[int | None, str | None]:
    """(days or None when not set, why this file pauses the cleanup or None)."""
    least = 0 if key == DESKTOP_KEY else 1
    try:
        if not fs.is_file(path):
            return None, None
    except OSError:  # a folder we may not enter
        return None, "can't be read"
    text = read_text(path)
    if text is None:
        return None, "can't be read"
    try:
        data = strict_json(text.removeprefix("\ufeff"))  # Claude Code accepts a BOM
    except ValueError as e:
        where = f" (line {e.lineno}, column {e.colno})" if isinstance(e, json.JSONDecodeError) else f" ({e})"
        return None, f"broken JSON{where}"
    if not isinstance(data, dict):
        return None, "unexpected shape (not a JSON object)"
    if key not in data:
        return None, None
    v = data[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")) or v != int(v) or v < least:
        return None, _wrong(key, least)
    off = None if managed else next((p["text"] for p in settings_check.problems(data) if p["off"]), None)
    if off:  # another setting turned the file off; with a number of days in it, that pauses the cleanup (measured)
        return None, off.removeprefix(settings_check.OFF)
    return int(v), None


def _wrong(key: str, least: int) -> str:
    return f"{key} must be a whole number" + (" above 0" if least else ", 0 or more")


def _managed(h: Home) -> Path:
    return h.local(MANAGED[system(h)])


def managed_files(h: Home) -> list[Path]:
    """The administrator's file and the parts beside it (managed-settings.d/*.json) that exist."""
    main = _managed(h)
    parts = sorted(p for p in safe_dir(main.with_suffix(".d")) if p.suffix == ".json" and not p.name.startswith("."))

    def there(p: Path) -> bool:
        try:
            return fs.is_file(p)
        except wsl.Stopped:
            raise
        except OSError:  # a folder only the administrator may enter: listed, so the page can say so
            return True

    return [p for p in [main, *parts] if there(p)]


def _fix(h: Home, got: dict) -> dict | None:
    """One machine-wide setting beats every project's (measured). Only text to copy: it needs an
    administrator, and wellkept never runs or writes it. None: already set, or no safe advice."""
    if got["paused"]:
        return None  # the user's own number can't be read, and ours would beat it once it can
    there = managed_files(h)
    if system(h) not in ("linux", "windows") or any(days is not None or problem for days, problem in (_setting(p, True) for p in there)):
        return None
    days = got["days"] if got["source"] == "user" else 365
    file, line = MANAGED[system(h)], f'"{KEY}": {days}'
    if _managed(h) in there:
        return {"state": "add", "days": days, "file": file, "command": line}
    # Neither overwrites a file. Everyone must be able to read it, or Claude Code may refuse to start.
    if system(h) == "windows":
        folder = file.rsplit("\\", 1)[0]
        command = f"New-Item -ItemType Directory -Force '{folder}' | Out-Null; New-Item -ItemType File '{file}' -Value '{{{line}}}'"
    else:
        escaped = line.replace('"', '\\"')
        command = f"sudo sh -c 'umask 022; set -C; mkdir -p {file.rsplit('/', 1)[0]} && echo \"{{{escaped}}}\" > {file}'"
    return {"state": "command", "days": days, "file": file, "command": command}


def _pick(h: Home, proj: str | None) -> dict:
    """What counts when Claude Code starts in this folder (None: the home's own files alone).
    `desktop`: the least days a Desktop chat is kept, whatever `days` says; None: for good."""
    got = {"days": None, "source": None, "file": None, "paused": None, "paused_file": None, "desktop": None}
    own = wrong = None

    def pause(problem: str, path: Path) -> None:
        if not got["paused"]:
            got.update(paused=problem, paused_file=path)

    for path in managed_files(h):  # the last one wins
        for key in (KEY, DESKTOP_KEY):
            days, problem = _setting(path, True, key)
            if problem and problem.startswith(key):
                wrong = True
            elif problem:
                pause(problem, path)
            elif days is not None and key == KEY:
                got.update(days=days, source="managed", file=path)
            elif days is not None:
                own = days
    decided = got["days"] is not None
    for source, path in settings_files(h, proj)[1:]:  # the strongest first
        days, problem = _setting(path)
        limit, problem2 = _setting(path, key=DESKTOP_KEY) if source == "user" else (None, None)
        if (problem or problem2) and not decided:  # one unusable file pauses it, whatever the others say
            pause(problem or problem2, path)
        if days is not None and got["days"] is None:
            got.update(days=days, source=source, file=path)
        own = limit if own is None else own
    got["desktop"] = 0 if decided or wrong else own or None
    return got


def _repo_root(folder: Path) -> Path | None:
    return next((p for p in (folder, *folder.parents) if fs.exists(p / ".git")), None)


def _show(h: Home, path: Path, project: str | None = None) -> str:
    """~/... inside the home (C:\\Users\\... on Windows), else the path as that home writes it (never
    our /mnt view of it)."""
    short = h.display(path)
    if h.windows and short.startswith("~"):
        return h.native_root + short[1:].replace("/", "\\")
    if short.startswith("~") or project is None:
        return short
    base = h.local(project)
    for up in (base, *base.parents):  # the file may sit in a parent of the project (repo root)
        if path.is_relative_to(up):
            depth = len(base.relative_to(up).parts)
            sep = "\\" if DRIVE.match(project) else "/"
            root = re.split(r"[\\/]", project.rstrip("\\/"))
            return sep.join(root[: len(root) - depth] + list(path.relative_to(up).parts))
    return short


def _projects(h: Home, db: Path) -> list[str]:
    """Every folder this home's Claude Code has been started in, as it writes them."""
    known = set(read_mcp(h.claude_json)[1])

    def run(con: sqlite3.Connection) -> list[str]:
        return [r[0] for r in con.execute("SELECT DISTINCT cwd FROM sessions WHERE home = ?", (h.id,)) if r[0]]

    known.update(_read(db, run, []))
    known.update(memory_place.reconnected(h))
    known = {p[0].upper() + p[1:] if DRIVE.match(p) else p for p in known}  # c:\x is C:\x
    return sorted(p for p in known if p.startswith("/") or DRIVE.match(p))


def _owner(p: Path) -> int | None:
    """None: not there. From Windows every file has the same owner, so there this never tells two apart."""
    try:
        wsl.check(p)
        return p.stat().st_uid
    except (FileNotFoundError, NotADirectoryError):
        return None


def _lends_local_file(h: Home, root: Path) -> bool:
    """Does Claude Code use the repo root's settings.local.json for its subfolders too?"""
    if h.windows or fs.resolve(root) == fs.resolve(h.root):
        return False
    return {_owner(p) for p in (root, root / ".git", root / ".claude")} <= {_owner(h.root), None}


def settings_files(h: Home, proj: str | None) -> list[tuple[str, Path]]:
    """Every settings file that counts when Claude Code starts in this folder, the strongest first."""
    files = [("managed", _managed(h))]
    if proj:
        folder = h.local(proj)
        dot, root = folder / ".claude", _repo_root(folder)
        if root and root != folder and _lends_local_file(h, root):
            files.append(("local", root / ".claude" / "settings.local.json"))
        files.append(("local", dot / "settings.local.json"))
        if fs.resolve(dot) != fs.resolve(h.config_dir):  # in the home folder itself this is the user's own file
            files.append(("project", dot / "settings.json"))
    return [*files, ("user", h.config_dir / "settings.json")]


def _project_rules(h: Home, db: Path) -> list[dict]:
    """What applies when Claude Code starts in each known project, where a project file decides it."""

    def rule(proj: str) -> dict | None:
        try:
            return _pick(h, proj) if fs.is_dir(h.local(proj)) else None
        except OSError:
            return None

    def known_rule(proj: str) -> dict | None:  # a Windows home can know a project inside WSL
        return wsl.last_known(("rule", h.id, proj), h.local(proj), lambda: rule(proj))

    out, seen = [], set()
    projects = _projects(h, db)
    for proj, got in zip(projects, fs.each(known_rule, projects)):
        if got is None:
            continue
        file = got["paused_file"] or (got["file"] if got["source"] in ("local", "project") else None)
        if file is None or file in seen:
            continue
        seen.add(file)
        out.append({
            "home": h.id, "home_label": h.label, "project": proj,
            "file": _show(h, file, proj), "days": got["days"], "paused": got["paused"],
        })
    return out


# --- chats ------------------------------------------------------------------------------------


def _folder_size(folder: Path) -> int:
    total = 0
    try:
        with os.scandir(folder) as entries:
            for e in entries:
                try:
                    total += _folder_size(Path(e.path)) if e.is_dir(follow_symlinks=False) else e.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _chats(h: Home, db: Path) -> list[dict]:
    """Straight from the disk (the index may be old or not built yet); titles come from the index."""

    def run(con: sqlite3.Connection) -> dict:
        rows = con.execute("SELECT id, path, title, first_prompt, cwd, app FROM sessions WHERE home = ?", (h.id,))
        return {r["path"]: r for r in rows}

    known = _read(db, run, {})
    names = None
    out = []

    def look(path: Path) -> tuple[float, int, str | None] | None:
        try:
            wsl.check(path)
            st = path.stat()
            r = known.get(str(path))
            app = r["app"] if r else app_of(path)
        except OSError:
            return None
        return st.st_mtime, st.st_size + _folder_size(path.with_suffix("")), app

    paths = index.transcripts(h)
    for path, got in zip(paths, fs.each(look, paths)):
        if got is None:
            continue
        r = known.get(str(path))
        cwd = r["cwd"] if r else None
        if cwd in (None, path.parent.name):  # not read yet, or it doesn't say where it ran
            names = pinned.project_names(h, db) if names is None else names
            cwd = project_of(names, path.parent.name)
        out.append({
            "id": pinned.chat_id(h, path), "home": h.id, "home_label": h.label,
            "chat": r["id"] if r else None,
            "app": got[2],
            "title": (r["title"] or r["first_prompt"] if r else None) or "Untitled chat",
            "cwd": cwd, "folder": path.parent.name,
            "modified": got[0],
            "_path": path,  # server-side only
            "size": got[1],
        })
    return out


def _last_cleanup(h: Home) -> float | None:
    try:
        text = (h.config_dir / ".last-cleanup").read_text(encoding="utf-8").strip()
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (OSError, ValueError, OverflowError):
        return None


# --- the page --------------------------------------------------------------------------------


def build(homes: list[Home], db: Path, now: float | None = None) -> dict:
    with fs.one_read(), wsl.noting() as seen:
        out = _build(homes, db, now)
        return {**out, "stopped": wsl.notes(seen)}


def _look(h: Home, db: Path, pins: dict) -> dict:
    """Everything that needs this home's files. The rest is worked out from it each time, so pins and
    dates are right even while the home can't be read."""
    got = _pick(h, None)
    chats = _chats(h, db)
    kept = {c["id"]: archive.status(c["id"], c["_path"]) for c in chats if pins.get(c["id"], {}).get("keep")}
    rows, lost = {}, set()
    for i, p in pins.items():
        if p.get("home") != h.id:
            continue
        row = archive.listed(h, i, p) if p.get("keep") else None
        if row:
            rows[i] = row
        elif pinned.is_gone(h, p):
            lost.add(i)
    return {
        "got": got, "fix": _fix(h, got), "chats": chats, "kept": kept, "rows": rows, "lost": lost, "last_cleanup": _last_cleanup(h),
        # When the user's own file pauses the cleanup, it does so everywhere: no project can shorten anything.
        "rules": [] if got["paused"] else _project_rules(h, db),
    }


def lost_soon(c: dict, now: float) -> bool:
    """Will this chat of the page be deleted within SOON_DAYS, with nothing to bring it back whole?"""
    safe = c["kept"] and not c["kept"]["changed_since"]
    return c["expires"] is not None and c["expires"] <= now + SOON_DAYS * DAY and not safe


def _build(homes: list[Home], db: Path, now: float | None) -> dict:
    now = time.time() if now is None else now
    pins = pinned.read() or {}
    out = {"generated_at": now, "soon_days": SOON_DAYS, "homes": [], "shorteners": [], "paused_projects": [], "chats": [], "unread": 0, "kept": [], "lost_pins": []}
    for h in homes:
        seen = wsl.last_known(("retention", h.id), h.root, lambda: _look(h, db, pins))
        if seen is None:
            continue  # stopped before it was read once
        got = seen["got"]
        days = got["days"] or DEFAULT_DAYS
        paused = f"{_show(h, got['paused_file'])}: {got['paused']}" if got["paused"] else None

        def goes(c: dict, days: int, least: int | None = got["desktop"]) -> float | None:
            if c["app"]:
                return None if least is None else _expires(c["modified"], max(days, least))
            return _expires(c["modified"], days)

        chats = []
        for c in seen["chats"]:
            keep = pins.get(c["id"], {}).get("keep")
            chats.append({
                **{k: v for k, v in c.items() if k != "_path"},
                "expires": None if paused else goes(c, days),
                "stays": not paused and goes(c, days) is None,
                "pinned": c["id"] in pins,
                "kept": seen["kept"].get(c["id"]) if keep else None,
            })
        # wellkept can bring these back whole, so they aren't counted as chats about to be lost.
        safe = {c["id"] for c in chats if c["kept"] and not c["kept"]["changed_since"]}
        leaving = [c for c in chats if c["expires"] is not None and c["expires"] <= now + SOON_DAYS * DAY]
        soon = [c for c in chats if lost_soon(c, now)]
        out["homes"].append({
            "home": h.id, "home_label": h.label, "days": days, "source": got["source"] or "default",
            "file": _show(h, got["file"] or h.config_dir / "settings.json"), "paused": paused, "fix": seen["fix"],
            "last_cleanup": seen["last_cleanup"], "chats": len(chats),
            "soon": len(soon),  # includes the ones already due
            "due": sum(c["expires"] <= now for c in soon),
            "desktop": sum(c["app"] is not None for c in chats),
            "kept_soon": len(leaving) - len(soon),
            "pinned_soon": sum(c["pinned"] for c in soon),
        })
        out["chats"] += chats
        out["unread"] += sum(c["chat"] is None for c in chats)  # their folders may not be known yet
        for i, p in pins.items():
            if i in seen["rows"] and p.get("keep"):
                out["kept"].append(seen["rows"][i])
            elif i in seen["lost"]:
                out["lost_pins"].append({"id": i, "home": h.id, "home_label": h.label, "title": str(p.get("title") or "Untitled chat")})
        for rule in seen["rules"]:
            if rule["paused"]:
                out["paused_projects"].append(rule)
            elif rule["days"] < days:
                old = [c for c in chats if (end := goes(c, rule["days"])) is not None and end <= now]
                lost = [c for c in old if c["id"] not in safe]
                out["shorteners"].append({**rule, "home_days": days, "deletes": len(lost), "kept": len(old) - len(lost), "pinned": sum(c["pinned"] for c in lost)})
    out["shorteners"].sort(key=lambda s: (-s["deletes"], s["days"]))
    out["chats"].sort(key=lambda c: (c["expires"] is None, c["expires"] or c["modified"]))
    return out
