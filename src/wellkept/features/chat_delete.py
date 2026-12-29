"""Delete a chat: its file and its own folder (helper chats, tool results) move to wellkept's trash. Undo moves
them back. An imported claude.ai chat is one file of our own and goes the same way.

Measured with Claude Code 2.1.358:
- A chat that is gone leaves /resume and --continue without a word; moved back, it is there with all of it.
- Deleting an open chat damages it: Claude Code writes the file again, without what came before. So an open one
  is refused, not warned about. Claude Code's status file follows /resume and /clear.
- Put back with its old date, the next cleanup deletes it again. So time in the trash doesn't count as age.
Left alone: notes, history.jsonl, and what Claude Code keeps elsewhere under the chat's id (file-history/,
session-env/), which its own cleanup removes by age (measured).
"""

import contextlib
import os
import shutil
import time
from pathlib import Path

from wellkept import index, modes, writes, wsl
from wellkept.features import claude_ai, fork, item_delete, memory_place, pins, sessions
from wellkept.features.memory_delete import OPEN_CHAT_SECONDS, TRASH_ID, Running, home_version, in_project
from wellkept.homes import Home
from wellkept.parse.common import NEVER_OPEN
from wellkept.writes import NotFound, WriteRefused

KIND = claude_ai.DELETED
PIECE = 1 << 20
TESTED_VERSIONS = {"2.1.354", "2.1.357", "2.1.358"}  # versions this was tried on, Windows and WSL


def _move(src: Path, dst: Path) -> None:
    item_delete._move(src, dst)


def _target(homes: list[Home], db: Path, chat: int) -> tuple[Home | None, Path, dict]:
    """(home, or None for an imported chat; its file; its row). Found by the index's id, never by a path."""
    row = sessions.chat_row(db, chat)
    if row and row["home"] == claude_ai.HOME:
        path = Path(row["path"])
        if path not in claude_ai.files(db.resolve()):
            raise NotFound("no such chat")
        return None, path, row
    return fork._chat(homes, db, chat)


def _parts(path: Path) -> tuple[list[Path], dict[str, tuple[int, int]]]:
    """(what moves, {file: (size, modified)}). The chat's own folder counts only if it is a real one."""
    side = path.with_suffix("")
    files = [path]
    if side.is_symlink():
        raise WriteRefused("This chat's folder is a link to another place, so wellkept won't move it.", "link")
    parts = [path, side] if side.is_dir() else [path]
    for top, dirs, names in os.walk(side):
        for n in dirs + names:
            if (Path(top) / n).is_symlink():
                raise WriteRefused("A file in this chat's folder is a link to another place, so wellkept won't move it.", "link")
            if n in NEVER_OPEN:
                raise WriteRefused("There is a sign-in file in this chat's folder, so wellkept won't move it.", "never")
        files += [Path(top) / n for n in names]
    stats = ((p, p.lstat()) for p in files)
    return parts, {p.relative_to(path.parent).as_posix(): (st.st_size, st.st_mtime_ns) for p, st in stats}


def _closed(h: Home, path: Path, row: dict, running: Running) -> None:
    found, sure = running(h)
    if any(s.session_id == path.stem or (not s.session_id and in_project(row["cwd"], s.cwd)) for s in found):
        raise WriteRefused("This chat is open in Claude Code. Close it first, then delete it.", "chat-open")
    # The Desktop app's own chats may not show up among the processes.
    if (not sure or row["app"]) and time.time() - path.stat().st_mtime < OPEN_CHAT_SECONDS:
        raise WriteRefused("This chat changed in the last 5 minutes and may still be open. Close it, or wait a moment, then try again.", "chat-open")


def _pin(h: Home, path: Path) -> tuple[str, dict | None, bool]:
    """(its id, its pin, could the pins be read?)"""
    cid, known = pins.chat_id(h, path), pins.read()
    return cid, (known or {}).get(cid), known is not None


def _warnings(h: Home, path: Path) -> list[dict]:
    out = []
    _, pin, readable = _pin(h, path)
    if not readable:
        out.append({"code": "pins-unreadable", "text": "wellkept can't read its list of pinned chats, so it can't tell whether you pinned this one."})
    elif pin and pin.get("keep"):
        out.append({"code": "kept", "text": "You chose to keep this chat forever. wellkept's own copy stays, on the Retention page."})
    elif pin:
        out.append({"code": "pinned", "text": "You pinned this chat to keep it."})
    if (v := home_version(h)) not in TESTED_VERSIONS:
        out.append({"code": "untested_version", "text": f"wellkept tested this with Claude Code {', '.join(sorted(TESTED_VERSIONS))}; {h.label} uses {v or 'a version it could not tell'}. You can undo it either way."})
    return out


def _title(row: dict) -> str:
    return row["title"] or row["first_prompt"] or "Untitled chat"


def preview(homes: list[Home], db: Path, chat: int, store: writes.ConfirmStore, running: Running) -> dict:
    h, path, row = _target(homes, db, chat)
    if h:
        _closed(h, path, row, running)
    _, files = _parts(path)
    warnings = _warnings(h, path) if h else []
    cid = store.issue(KIND, {"chat": chat, "path": str(path), "files": files, "warnings": [w["code"] for w in warnings]})
    below = lambda name: [f for f in files if f.split("/")[1:2] == [name]]  # noqa: E731
    return {
        "confirm_id": cid,
        "title": _title(row),
        "home_label": row["home_label"],
        "imported": h is None,
        "helpers": sum(f.endswith(".jsonl") for f in below("subagents")),
        "results": len(below("tool-results")),
        "bytes": sum(size for size, _ in files.values()),
        "warnings": warnings,
    }


@wsl.one_write
def apply(homes: list[Home], db: Path, store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str], running: Running) -> dict:
    d = store.take(confirm_id, KIND)
    if set(d["warnings"]) - set(acknowledged):
        raise WriteRefused("Confirm the warnings first. Preview again.", "needs-ack")
    changed = WriteRefused("This chat changed since the preview. Nothing was deleted; preview again.", "changed")
    h, path, row = _target(homes, db, d["chat"])
    parts, files = _parts(path)
    if str(path) != d["path"] or files != d["files"]:
        raise changed
    cid, pin, _ = _pin(h, path) if h else (None, None, True)
    if h:
        _closed(h, path, row, running)
        if {w["code"] for w in _warnings(h, path)} - set(d["warnings"]):  # pinned since
            raise changed
    pin = pin if pin and not pin.get("keep") else None  # a kept chat stays pinned: wellkept still has its copy
    tdir = writes.new_trash_dir()
    manifest = {
        "kind": KIND, "format": 1, "id": tdir.name, "deleted_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "home": row["home"], "home_label": row["home_label"], "title": _title(row), "path": str(path),
        "project": row["cwd"] if h else None, "times": {f: at for f, (_, at) in files.items()}, "pin": pin, "state": "moving",
    }
    done: list[Path] = []
    try:
        writes.write_manifest(tdir, manifest)
        for p in parts:  # the chat first: without it Claude Code doesn't look at the rest
            _move(p, tdir / p.name)
            done.append(p)
        # Written to in the last instant. By size: a date can lose its last digits between Windows and WSL.
        if {f: size for f, (size, _) in _parts(tdir / path.name)[1].items()} != {f: size for f, (size, _) in files.items()}:
            raise changed
        writes.write_manifest(tdir, {**manifest, "state": "deleted"})
    except BaseException:
        with modes.putting_back():
            for p in reversed(done):
                _move(tdir / p.name, p)
        if not any((tdir / p.name).exists() for p in parts):  # else it holds the only full copy
            shutil.rmtree(tdir, ignore_errors=True)
        raise
    if pin:
        pins.change(lambda all_: all_.pop(cid, None))
    index.forget(db, path)
    return {"trash_id": tdir.name, "title": manifest["title"]}


# --- undo --------------------------------------------------------------------------------------


def undoable(d: Path, m: dict) -> bool:
    return (d / Path(m["path"]).name).is_file()


def _within(a: Path, b: Path) -> bool:
    """Every file of `a` is in `b` too, whole or cut short: `a` is what a copy that stopped left, or what wasn't removed yet."""
    if a.is_symlink() or b.is_symlink():
        return False
    if a.is_dir():
        return b.is_dir() and all(_within(p, b / p.name) for p in a.iterdir())
    if not b.is_file() or a.stat().st_size > b.stat().st_size:
        return False
    with a.open("rb") as x, b.open("rb") as y:
        while piece := x.read(PIECE):
            if y.read(len(piece)) != piece:
                return False
    return True


def _undo_check(trash_id: str) -> tuple[Path, dict, Path, list[Path], list[Path]]:
    """(trash entry, its manifest, where the chat goes, what moves, what must go there first).

    When wellkept was stopped in the middle of a move between two disks, one side has a whole copy and the other a
    part of it. The whole one counts, wherever it is."""
    d = writes.trash_root() / (trash_id if TRASH_ID.fullmatch(trash_id or "") else "-")
    m = writes.read_manifest(d)
    if not m or m.get("kind") != KIND or not undoable(d, m):
        raise NotFound("no such deleted chat")
    was = Path(m["path"])
    dest = was if m["home"] == claude_ai.HOME else memory_place.folder_now(was, writes.made_at(m)) / was.name
    wsl.check(dest)
    parts = [p for p in (d / was.stem, d / was.name) if p.exists()]  # the chat last: Claude Code lists it when all is there
    stopped, rest = m["state"] in ("moving", "undoing"), []
    for p in list(parts):
        there = dest.parent / p.name
        if not os.path.lexists(there):
            continue
        if stopped and _within(p, there):
            parts.remove(p)
        elif stopped and _within(there, p):
            rest.append(there)
        else:
            raise WriteRefused("A chat with this id is there again, so putting this one back would overwrite it.", "exists")
    if not dest.parent.parent.is_dir():
        raise WriteRefused("The folder it lived in is gone, so there's nowhere to put it back.", "gone")
    return d, m, dest, parts, rest


def undo_preview(store: writes.ConfirmStore, trash_id: str) -> dict:
    _, m, *_ = _undo_check(trash_id)
    return {"confirm_id": store.issue(KIND + "-undo", {"trash_id": trash_id}), "title": m["title"], "home_label": m["home_label"]}


@wsl.one_write
def undo_apply(store: writes.ConfirmStore, confirm_id: str) -> dict:
    d, m, dest, parts, rest = _undo_check(store.take(confirm_id, KIND + "-undo")["trash_id"])
    away = max(0, time.time_ns() - writes.made_at(m))
    for f, at in m["times"].items():
        with contextlib.suppress(FileNotFoundError):
            os.utime(d / f, ns=(at + away, at + away))
    made, done = not dest.parent.exists(), []
    try:
        if made:
            dest.parent.mkdir(mode=0o700)
            modes.give({dest.parent: modes.FOLDER})
        writes.write_manifest(d, {**m, "state": "undoing"})
        for p in rest:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
        for p in parts:
            _move(p, dest.parent / p.name)
            done.append(p)
    except BaseException:
        with modes.putting_back():
            for p in reversed(done):
                _move(dest.parent / p.name, p)
            if made:
                with contextlib.suppress(OSError):
                    dest.parent.rmdir()
        with contextlib.suppress(OSError):
            writes.write_manifest(d, m)
        raise
    if m["pin"]:
        pin = {**m["pin"], "file": [dest.parent.name, dest.name]}
        with contextlib.suppress(WriteRefused):  # the pins can't be read: the chat is back all the same
            pins.change(lambda all_: all_.setdefault(pins.id_of(m["home"], dest), pin))
    shutil.rmtree(d)
    return {"title": m["title"]}
