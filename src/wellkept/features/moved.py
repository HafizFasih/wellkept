"""A project folder that was moved. Connect its chats and notes to the new place.

Claude Code files both under the folder's full path, so after a move it finds neither. Renaming
`projects/<old path>` to `projects/<new path>` is enough; the paths inside the chats don't matter
(measured with Claude Code 2.1.358). preview -> confirm -> apply -> undo, one project at a time.

- The old folder is gone, so a match goes by name only: the user confirms every one.
- If the new place has chats or notes already, the old ones join them. The same chat in both: refused.
- `autoMemoryDirectory` with the old path is put right, only in this machine's own settings.local.json.
- Never writes ~/.claude.json: what is in there, and hooks, are named for the user to do.
- Chats are moved, not copied: they can be hundreds of MB. Notes and settings are backed up first.
"""

import contextlib
import hashlib
import ntpath
import os
import posixpath
import shutil
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from wellkept import fs, json_text, modes, writes, wsl
from wellkept.features import archive, guards, item_delete, memory_place, note_save, pins, repo_memory, retention, settings_edit
from wellkept.features.fork import UUID
from wellkept.features.memory_delete import BOM, TRASH_ID, Running, chat_open, diff, home_version, in_project, lines_for, split
from wellkept.features.sessions import folder_gone
from wellkept.homes import DRIVE, Home, big_drive
from wellkept.parse import settings_check
from wellkept.parse.claude_json import read_mcp
from wellkept.parse.common import no_passwords, safe_dir, strict_json
from wellkept.parse.memory import _big_drive, encode, project_dirs

KIND = "project-move"
KEY = memory_place.KEY
TESTED_VERSIONS = {"2.1.358"}  # Claude Code versions this was tried on
_refuse, _bytes, _sha, _files = repo_memory._refuse, repo_memory._bytes, repo_memory._sha, repo_memory._files
_rename = os.rename  # tests make it fail


# --- finding them -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Move:
    h: Home
    old: str  # as this home's Claude Code writes paths
    new: str
    old_dir: Path  # projects/<old path>
    new_dir: Path
    stale: tuple[str, Path, str] | None  # (scope, file, value) of an autoMemoryDirectory with the old path

    @property
    def id(self) -> str:
        both = "\0".join((self.old, self.new)).encode("utf-8", "surrogatepass")
        return f"{self.h.id}:move:{hashlib.sha1(both).hexdigest()[:12]}"


def _tidy(p: str) -> str:
    """One spelling for one folder: C:/x and c:\\x are the same."""
    return big_drive(p).replace("/", "\\").rstrip("\\") if DRIVE.match(p) else p.rstrip("/")


def _path(p: str):
    return ntpath if DRIVE.match(p) else posixpath


def _known(h: Home, db: Path) -> list[str]:
    return sorted({_tidy(p) for p in retention._projects(h, db) if not p.startswith("//")} - {""})


def _made_again(h: Home, p: str) -> bool:
    """Claude Code re-creates an old folder with only `.claude/memory` in it, for a setting that names it."""
    top = h.local(p)
    return [x.name for x in safe_dir(top)] == [".claude"] and [x.name for x in safe_dir(top / ".claude")] in ([], ["memory"])


def _there(h: Home, p: str) -> bool:
    try:
        return fs.is_dir(h.local(p)) and not _made_again(h, p)
    except OSError:
        return False


def _stale(h: Home, old: str, new: str) -> tuple[str, Path, str] | None:
    got = memory_place.setting(h, new)
    full = memory_place._full(h, new, got[0]) if got else None
    return (got[1], got[2], full) if full and in_project(old, full) else None


def _matches(old: str, roots: list[str], there: Callable[[str], bool], across: bool = False) -> list[str]:
    """The end of the old path, found again under a folder that holds a known project: the longest end wins.
    `across`: the roots are the other side's (moved_notes.py)."""
    path = _path(old)
    parts = [x for x in path.splitdrive(old)[1].replace("\\", "/").split("/") if x]
    for n in range(len(parts), 0, -1):
        tries = [p for r in roots if (across or _path(r) is path) and (p := _path(r).join(r, *parts[-n:])) != old]
        if found := [p for p, ok in zip(tries, fs.each(there, tries)) if ok]:
            return found
    return []


def _gone(h: Home, known: list[str]) -> list[str]:
    """Projects whose folder is gone, also main folders that only have notes."""
    gone = [p for p, no in zip(known, fs.each(lambda p: folder_gone(h, p) or _made_again(h, p), known)) if no]
    # Claude Code files a repo's notes under its main folder, also when it was only started in a subfolder.
    filed, taken, ups = {_big_drive(d.name) for d in safe_dir(h.config_dir / "projects")}, {encode(p) for p in known}, {}
    for p in gone:
        up = _path(p).dirname(p)
        while up and up != _path(up).dirname(up):
            if encode(up) in filed - taken:
                ups[up] = None
            up = _path(up).dirname(up)
    return gone + [p for p, no in zip(ups, fs.each(lambda p: folder_gone(h, p), list(ups))) if no]


def _here(h: Home, known: list[str]) -> list[str]:
    return [p for p, ok in zip(known, fs.each(lambda p: _there(h, p), known)) if ok]


def _roots(here: list[str]) -> list[str]:
    """Every folder above a project."""
    roots = {}
    for p in here:
        up = _path(p).dirname(p)
        while up and up != _path(up).dirname(up):  # not / or C:\ itself
            roots[up] = None
            up = _path(up).dirname(up)
    return list(roots)


def _find(h: Home, db: Path) -> list[Move]:
    wsl.check(h.root)
    known = _known(h, db)
    if not (gone := _gone(h, known)):
        return []
    here = _here(h, known)
    roots, there = _roots(here), lambda p: _there(h, p)
    dir_of, out = project_dirs(h), []
    for old in gone:
        a = dir_of(old)
        has = bool(_chats(a) or _files(a / "memory"))
        if has or _made_again(h, old):
            found = _matches(old, roots, there)
        else:  # nothing to bring: only a project Claude Code already runs in can still have the old path in a setting
            found = [p for p in here if _path(p).basename(p) == _path(old).basename(old)]
        for new in found:
            b, stale = dir_of(new), _stale(h, old, new)
            if stale or has and a != b:
                out.append(Move(h, old, new, a, b, stale))
    return out


def _chats(folder: Path) -> list[str]:
    return [p.name for p in safe_dir(folder) if p.suffix == ".jsonl"]


def _notes(files) -> list[str]:
    return [f for f in files if f.endswith(".md") and f != "MEMORY.md"]


def _row(mv: Move) -> dict:
    apart = mv.old_dir != mv.new_dir
    return {
        "id": mv.id, "home": mv.h.id, "home_label": mv.h.label, "old": mv.old, "new": mv.new,
        "chats": len(_chats(mv.old_dir)) if apart else 0,
        "notes": len(_notes(p.name for p in safe_dir(mv.old_dir / "memory"))) if apart else 0,
        "setting": mv.stale is not None,
    }  # fmt: skip


def listing(homes: list[Home], db: Path) -> list[dict]:
    out = []
    with fs.one_read():
        for h in homes:
            try:
                out += [_row(mv) for mv in _find(h, db)]
            except (OSError, writes.WriteRefused):  # a home that can't be read now has nothing to offer
                continue
    return out


def _get(homes: list[Home], db: Path, move_id: str) -> Move:
    for h in homes:
        if move_id.startswith(f"{h.id}:move:"):
            for mv in _find(h, db):
                if mv.id == move_id:
                    return mv
    raise writes.NotFound("no such move")


# --- the plan -----------------------------------------------------------------------------------


def _closed(h: Home, places: list[tuple[str, Path]], running: Running, where: str = "") -> None:
    for project, folder in places:
        if how := chat_open(h, project, folder, running):
            here = f"in this project {where}".rstrip()
            raise _refuse(f"A chat is open {here}. Close it first, then try again." if how == "open" else
                          f"A chat {here} changed in the last 5 minutes and may still be open. Close it, or wait a moment, then try again.", "chat-open")


def _no_links(*paths: Path) -> None:
    for p in paths:
        wsl.check(p)
        if p.is_symlink():
            raise _refuse(f"{p.name} is a link to another place; wellkept won't move things through it.", "symlink")


def _settings_with(raw: bytes, value: str) -> bytes:
    try:
        text = guards._text(raw)
        return guards._raw(json_text.put(json_text.drop(text, KEY), KEY, value), raw)
    except (UnicodeDecodeError, ValueError, TypeError, IndexError, KeyError):
        raise _refuse("settings.local.json isn't in a shape wellkept can edit safely. Fix it by hand first.", "not-json") from None


def _listed(folder: Path) -> list[tuple]:
    """Every file with its size and time: enough to see that something changed, without reading chats."""
    out = []
    for top, dirs, names in os.walk(folder):
        dirs.sort()
        for n in sorted(names):
            st = os.lstat(os.path.join(top, n))
            out.append((os.path.relpath(os.path.join(top, n), folder), st.st_size, st.st_mtime_ns))
    return out


def _not_shared(h: Home, p: str, db: Path) -> None:
    if any(q != p and encode(q) == encode(p) for q in _known(h, db)):
        raise _refuse(f"Another project's path gives the same folder name as {p}, so wellkept can't tell whose chats and notes these are.", "shared-name")


def _plan(db: Path, mv: Move) -> dict:
    h = mv.h
    for p in (mv.old, mv.new):
        _not_shared(h, p, db)
    main = _tidy(memory_place.main_folder(h, mv.new))  # in a repo the main folder's notes are read
    new_mem = (mv.new_dir if main == mv.new else project_dirs(h)(main)) / "memory"
    old_mem, local = mv.old_dir / "memory", h.local(mv.new) / ".claude" / "settings.local.json"
    _no_links(mv.old_dir, mv.new_dir, new_mem.parent, old_mem, new_mem, local.parent, local)
    apart = mv.old_dir != mv.new_dir and mv.old_dir.is_dir()
    entries = sorted(p.name for p in mv.old_dir.iterdir() if p.name != "memory") if apart else []
    taken = {p.name.lower() for p in mv.new_dir.iterdir()} if mv.new_dir.is_dir() else set()
    both = [e for e in entries if e.lower() in taken]
    if chat := next((e for e in both if e.endswith(".jsonl") or UUID.fullmatch(e)), None):
        raise _refuse(f"The same chat is in both places ({chat}), so wellkept can't tell which one to keep. Nothing was moved.", "same-chat")
    if odd := next((e for e in both if not stat.S_ISREG((mv.old_dir / e).lstat().st_mode)), None):
        raise _refuse(f"Both places have a folder named {odd}, and wellkept doesn't know what it is. Nothing was moved.", "exists")
    entries = [e for e in entries if e not in both]  # `both`: files that are no chat; the new place keeps its own

    notes = None  # "moved" as they are, or "joined" with the ones in the new place
    rows, index, after, sha = [], None, None, None
    if apart and old_mem.is_dir():
        sha = item_delete.state(old_mem, "memory folder")[0]
        files = list(_files(old_mem))
        if _files(new_mem):
            notes = "joined"
            rows, index, after = repo_memory.join_notes(old_mem, new_mem, files)
            rows = [r for r in rows if r["file"] != "MEMORY.md"]
        else:
            notes, rows = "moved", [{"file": f, "as": f} for f in files if f != "MEMORY.md"]
            if new_mem.is_dir() and any(new_mem.iterdir()):
                raise _refuse("The new place has a memory folder with only empty folders in it. Remove them first.", "not-empty")

    before = now = value = None
    if mv.stale and mv.stale[1] == local:
        before = _bytes(local)
        tail = _path(mv.old).relpath(mv.stale[2], mv.old)
        value = _path(mv.new).normpath(_path(mv.new).join(mv.new, tail))
        now = _settings_with(before, value)
    if not (entries or both or notes or now) and mv.stale:
        raise _refuse(f"There is nothing to move here. {_by_hand(mv)}", "by-hand")
    return {
        "other": both,        "apart": apart, "entries": entries, "old_mem": old_mem, "new_mem": new_mem, "main": main, "notes": notes, "rows": rows, "index": index, "after": after,
        "sha": sha, "local": local, "before": before, "now": now, "value": value, "listed": _listed(mv.old_dir) if apart else [], "taken": sorted(taken),
    }  # fmt: skip


def _print(plan: dict) -> str:
    return writes.sha(repr([plan[k] for k in ("entries", "other", "notes", "rows", "index", "sha", "before", "listed", "taken")] + [str(plan["new_mem"])]).encode())


def _by_hand(mv: Move) -> str:
    return f"{retention._show(mv.h, mv.stale[1], mv.new)} still sends the notes to the old folder ({KEY}). Correct it by hand; wellkept changes this only in settings.local.json."


def _steps(mv: Move, plan: dict) -> list[str]:
    """What only the user can do. Names only: a hook's command or a server's settings can hold a key."""
    h = mv.h
    out = ["The first time you start Claude Code there, it asks whether you trust the folder. That is normal after a move."]
    servers = {_tidy(p): s for p, s in read_mcp(h.claude_json)[1].items()}
    if lost := sorted(set(servers.get(mv.old, {})) - set(servers.get(mv.new, {}))):
        out.append(f"These MCP servers were set up only for the old path. Add them again in the new folder with claude mcp add: {', '.join(no_passwords(s) for s in lost)}.")
    spellings = {mv.old, mv.old.replace("\\", "/")}
    for scope, path in retention.settings_files(h, mv.new):
        with contextlib.suppress(OSError):
            data = settings_check.in_effect(path, scope == "managed")
            hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
            for event, groups in hooks.items():
                if any(s in str(groups) or s in str(groups).replace("\\\\", "\\") for s in spellings):
                    out.append(f"A {event} hook in {retention._show(h, path, mv.new)} still names the old folder. Correct it by hand: a hook whose script is missing can stop Claude's commands.")
    if mv.stale and plan["value"] is None:
        out.append(_by_hand(mv))
    if plan["notes"] and (memory_place.setting(h, plan["main"]) or plan["value"]):
        out.append('This project keeps its notes where a setting says. After this, open it on the Memory page and use "Move them too".')
    if left := _notes(_files(h.local(mv.old) / ".claude" / "memory")):
        out.append(f"Claude Code made the old folder again and saved {len(left)} {'note' if len(left) == 1 else 'notes'} there: {mv.old}. wellkept leaves {'it' if len(left) == 1 else 'them'} alone; copy what you need.")
    return out


def _warnings(h: Home) -> list[dict]:
    out = [{"code": "match", "text": "wellkept matched these two folders by name only. Check that it is the same project."}]
    v = home_version(h)
    if v not in TESTED_VERSIONS:
        out.append({"code": "untested_version", "text": f"wellkept tested this with Claude Code {', '.join(sorted(TESTED_VERSIONS))}; {h.label} uses {v or 'a version it could not tell'}. You can undo it either way."})
    return out


def _places(mv: Move) -> list[tuple[str, Path]]:
    return [(mv.old, mv.old_dir), (mv.new, mv.new_dir)]


def _main_closed(h: Home, notes, main: str | None, mem: Path, running: Running) -> None:
    """In a repo the notes are the main folder's, so a chat open there uses them too."""
    if notes and main:
        _closed(h, [(main, mem.parent)], running)


def preview(homes: list[Home], db: Path, move_id: str, store: writes.ConfirmStore, running: Running) -> dict:
    mv = _get(homes, db, move_id)
    _closed(mv.h, _places(mv), running)
    plan = _plan(db, mv)
    _main_closed(mv.h, plan["notes"], plan["main"], plan["new_mem"], running)
    warnings = _warnings(mv.h)
    return {
        "confirm_id": store.issue(KIND, {"id": move_id, "print": _print(plan), "warnings": [w["code"] for w in warnings]}),
        "home": mv.h.id, "home_label": mv.h.label, "old": mv.old, "new": mv.new,
        "chats": sum(e.endswith(".jsonl") for e in plan["entries"]),
        "notes": [{k: no_passwords(v) if v else v for k, v in r.items()} for r in plan["rows"]],
        "joined": plan["notes"] == "joined", "diff": diff(plan["index"], plan["after"]) if plan["notes"] == "joined" else [],
        "settings": settings_edit.masked_bytes_diff(plan["before"], plan["now"]) if plan["now"] else [],
        "steps": _steps(mv, plan), "warnings": warnings,
    }  # fmt: skip


# --- the move -----------------------------------------------------------------------------------


def _go(src: Path, dst: Path, back: list[Callable]) -> None:
    """Rename within projects/. Never over something that is there."""
    if os.path.lexists(dst):
        raise _refuse(f"{dst.name} already exists where it would go. Nothing was changed.", "exists")
    _rename(src, dst)
    back.append(lambda: os.rename(dst, src))


def _bring(src: Path, dst: Path) -> None:
    """For a rollback: back where it was, if it left and nothing took its place."""
    if os.path.lexists(src) and not os.path.lexists(dst):
        writes.move(src, dst)


def _index_back(path: Path, old: bytes | None, new: bytes | None, trash: Path) -> None:
    repo_memory._write_back(path, old, new, trash)
    if new is None and _bytes(path) == old:  # it had gone to the trash; a copy left there would stop the next try
        (trash / path.name).unlink(missing_ok=True)


def _text(line: bytes) -> str:
    return line.decode("utf-8", errors="replace").strip()


def _added(before: bytes | None, after: bytes | None) -> list[str]:
    """The lines a join adds. Never one the new place had already (join_notes leaves those out)."""
    had = {_text(ln) for ln in split(before)[1]}
    return [t for ln in split(after)[1] if (t := _text(ln)) and t not in had]


def _mkdir(folder: Path, back: list[Callable]) -> list[Path]:
    made = [p for p in (folder, *folder.parents) if not p.exists()]
    folder.mkdir(parents=True, exist_ok=True)
    if made:
        back.append(lambda: note_save._remove_empty(made[::-1]))
    return made


def _rmdir(folder: Path, back: list[Callable]) -> None:
    folder.rmdir()
    back.append(folder.mkdir)


def _repin(h: Home, pairs: list[tuple[Path, Path]], back: list[Callable]) -> None:
    """Pins and "keep forever" copies are named by the chat's folder, so they go along."""
    known = pins.read()
    todo = [(a, b, x, y) for a, b in pairs if (x := pins.chat_id(h, a)) in (known or {}) and (y := pins.chat_id(h, b)) not in known]
    if not todo:
        return

    def change(items) -> None:
        with archive._lock:
            for _, b, x, y in items:
                src, dst = pins.archive_dir(x), pins.archive_dir(y)
                if src.is_dir() and not dst.exists():
                    os.rename(src, dst)
                    if m := archive.manifest(y):
                        writes.write_manifest(dst, {**m, "id": y, "folder": b.parent.name})

            def rename(all_: dict) -> None:
                for _, b, x, y in items:
                    if x in all_:
                        all_[y] = {**all_.pop(x), "file": [b.parent.name, b.name]}

            pins.change(rename)

    back.append(lambda: change([(b, a, y, x) for a, b, x, y in todo]))
    change(todo)


def _pinned(h: Home, folder: Path, to: Path) -> list[tuple[Path, Path]]:
    """Also of chats Claude Code already deleted: their copy must be restored to where Claude looks."""
    files = [p.get("file") for p in (pins.read() or {}).values() if p.get("home") == h.id]
    return [(folder / f[1], to / f[1]) for f in files if isinstance(f, list) and len(f) == 2 and f[0] == folder.name]


@wsl.one_write
def apply(homes: list[Home], db: Path, store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str], running: Running) -> dict:
    c = store.take(confirm_id, KIND)
    if set(c["warnings"]) - set(acknowledged):
        raise _refuse("Confirm the warnings first. Preview again.", "needs-ack")
    mv = _get(homes, db, c["id"])
    h, plan = mv.h, None
    _closed(h, _places(mv), running)
    plan = _plan(db, mv)
    _main_closed(h, plan["notes"], plan["main"], plan["new_mem"], running)
    if _print(plan) != c["print"]:
        raise _refuse(f"Something {repo_memory.CHANGED}", "changed")
    old_mem, new_mem, joined = plan["old_mem"], plan["new_mem"], plan["notes"] == "joined"
    tdir, back = writes.new_trash_dir(), []
    try:
        for name, data in (("settings.before", plan["before"]), ("MEMORY.md.before", plan["index"])):  # backups first
            if data is not None:
                writes.write_private(tdir / name, data)
        if plan["notes"]:
            back.append(lambda: repo_memory._give_back(tdir / "memory", old_mem, plan["sha"]))
        m = {
            "kind": KIND, "format": 1, "id": tdir.name, "state": "moving", "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "home": h.id, "home_label": h.label, "name": _path(mv.new).basename(mv.new), "project": mv.new, "old": mv.old,
            "from": str(mv.old_dir), "to": str(mv.new_dir), "entries": plan["entries"], "other": plan["other"],
            "main": plan["main"], "as": {r["file"]: r["as"] for r in plan["rows"]}, "lines": _added(plan["index"], plan["after"]) if joined else [],
            "pinned": [a.name for a, _ in _pinned(h, mv.old_dir, mv.new_dir)] if plan["apart"] else [],
            "notes": plan["notes"], "old_mem": str(old_mem), "new_mem": str(new_mem), "notes_sha": plan["sha"], "files": _files(old_mem) if plan["notes"] else {},
            "had_empty": plan["notes"] == "moved" and new_mem.is_dir(), "new_dirs": [str(p) for p in dict.fromkeys((new_mem.parent, mv.new_dir)) if not p.exists()],
            "made": {r["as"]: writes.file_sha(old_mem / r["file"]) for r in plan["rows"] if r["as"]} if joined else {},
            "index_before": _sha(plan["index"]), "index_after": _sha(plan["after"]),
            "settings": str(plan["local"]) if plan["now"] else None, "settings_before": _sha(plan["before"]), "settings_after": _sha(plan["now"]),
            "value": plan["value"], "value_before": strict_json(guards._text(plan["before"]))[KEY] if plan["now"] else None,
        }  # fmt: skip
        writes.write_manifest(tdir, m)
        if joined:
            for r, mode in zip(plan["rows"], modes.of([old_mem / r["file"] for r in plan["rows"]])):
                if r["as"]:
                    dst = new_mem / r["as"]
                    _mkdir(dst.parent, back)
                    writes.create_new(dst, (old_mem / r["file"]).read_bytes(), mode)
                    back.append(lambda p=dst: p.unlink(missing_ok=True))
            if plan["after"] != plan["index"]:
                back.append(lambda: repo_memory._write_back(new_mem / "MEMORY.md", plan["index"], plan["after"], tdir))
                repo_memory._write(new_mem / "MEMORY.md", plan["index"], plan["after"], tdir)
            item_delete._move(old_mem, tdir / "memory", plan["sha"])
        elif plan["notes"]:
            modes.copy_tree(old_mem, tdir / "memory")
            if item_delete.state(tdir / "memory", "memory folder")[0] != plan["sha"]:
                raise _refuse(f"A note {repo_memory.CHANGED}", "changed")
            if m["had_empty"]:
                _rmdir(new_mem, back)
            _mkdir(new_mem.parent, back)
            _go(old_mem, new_mem, back)
        if plan["apart"]:
            if plan["entries"]:
                _mkdir(mv.new_dir, back)
            for e in plan["entries"]:
                _go(mv.old_dir / e, mv.new_dir / e, back)
            for e in plan["other"]:
                (tdir / "other").mkdir(exist_ok=True)
                back.append(lambda e=e: _bring(tdir / "other" / e, mv.old_dir / e))
                writes.move(mv.old_dir / e, tdir / "other" / e)
            if any(mv.old_dir.iterdir()):
                raise _refuse("Claude Code wrote something new for this project just now. Nothing was moved; try again.", "changed")
            _rmdir(mv.old_dir, back)
        if plan["now"]:
            back.append(lambda: repo_memory._write_back(plan["local"], plan["before"], plan["now"], tdir))
            repo_memory._write(plan["local"], plan["before"], plan["now"], tdir)
        if plan["apart"]:
            _repin(h, _pinned(h, mv.old_dir, mv.new_dir), back)
    except BaseException:
        repo_memory._all_or_nothing(back, None, tdir)
        if not (tdir / "memory").exists() and not any(safe_dir(tdir / "other")):  # all is back where it was
            shutil.rmtree(tdir, ignore_errors=True)
        raise
    m["state"] = "moved"
    with contextlib.suppress(OSError):  # all is in place, and undo accepts "moving"
        writes.write_manifest(tdir, m)
    return {"undo_id": tdir.name, "name": m["name"]}


# --- undo ---------------------------------------------------------------------------------------


def _undo_plan(homes: list[Home], undo_id: str, running: Running) -> dict:
    d = writes.trash_root() / undo_id if TRASH_ID.fullmatch(undo_id or "") else None
    m = writes.read_manifest(d) if d else None
    if not m or m.get("kind") != KIND or m.get("state") not in ("moved", "moving"):
        raise writes.NotFound("no such move")
    h = next((h for h in homes if h.id == m["home"]), None)
    if h is None:
        raise writes.NotFound("this home isn't here now")
    old, new, old_mem, new_mem, partly = Path(m["from"]), Path(m["to"]), Path(m["old_mem"]), Path(m["new_mem"]), m["state"] == "moving"
    _closed(h, [(m["old"], old), (m["project"], new)], running)
    _main_closed(h, m["notes"], m.get("main"), new_mem, running)
    _no_links(old, new, new_mem.parent, old_mem, new_mem)
    entries = [e for e in m["entries"] if os.path.lexists(new / e)]  # Claude Code may have deleted an old chat since
    if any(os.path.lexists(old / e) for e in entries):
        raise _refuse("The old place holds one of these chats again. Nothing was changed.", "left")
    if m["entries"] and not entries and not partly and not new.is_dir():
        raise _refuse("The chats aren't in the new place any more. If you reconnected the project once more, undo that first.", "chats-moved")

    now_files, index, bring = {}, (None, None), False
    exact = True
    if m["notes"]:
        back_already = partly and old_mem.is_dir()  # it stopped before the notes had moved
        if not back_already and _files(old_mem):
            raise _refuse("There are notes in the old place again, so they would get mixed up. Nothing was changed.", "left")
        bring = not back_already
        now_files = _files(new_mem)
        if m["notes"] == "moved":
            if bring and not now_files and m["files"]:
                raise _refuse('The notes aren\'t in the new place any more. If you moved them into the repo, undo that first.', "notes-moved")
            exact = now_files == m["files"] or not bring
        else:
            if not partly and any(now_files.get(n) != sha for n, sha in m["made"].items()):
                raise _refuse("One of these notes was changed or deleted since, so this can't be undone. You can edit or delete it on the Memory page.", "changed")
            was = _bytes(new_mem / "MEMORY.md")
            if _sha(was) == m["index_after"]:
                index = was, (d / "MEMORY.md.before").read_bytes() if m["index_before"] else None
            elif _sha(was) == m["index_before"]:
                index = was, was
            else:
                exact = False
                bom, lines = split(was)
                ours = {i for n in m["made"] for i in lines_for(lines, n)}
                for text in m.get("lines", []):
                    ours |= {i for i, ln in enumerate(lines) if _text(ln) == text}
                left = bom + b"".join(ln for i, ln in enumerate(lines) if i not in ours) if ours else was
                # A copy (moved_notes.py) that was undone since had made this file: nothing is left of it.
                index = was, None if ours and not left.removeprefix(BOM).strip() and not set(now_files) - {*m["made"], "MEMORY.md"} else left
    settings = (None, None)
    if m["settings"]:
        path = Path(m["settings"])
        _no_links(path)
        raw = _bytes(path)
        if _sha(raw) == m["settings_after"]:
            settings = raw, (d / "settings.before").read_bytes()
        elif _sha(raw) == m["settings_before"]:
            settings = raw, raw
        else:
            try:
                value = strict_json(guards._text(raw or b"{}")).get(KEY)
            except (ValueError, AttributeError):
                value = None
            if value != m["value"]:
                raise _refuse(f"{KEY} in {path.name} was changed since, so wellkept can't tell what to go back to.", "changed")
            settings, exact = (raw, _settings_with(raw, m["value_before"])), False
    return {"d": d, "m": m, "h": h, "old": old, "new": new, "old_mem": old_mem, "new_mem": new_mem, "entries": entries, "files": now_files, "bring": bring, "index": index, "settings": settings, "exact": exact}


def _undo_print(p: dict) -> str:
    return writes.sha(repr([p[k] for k in ("entries", "files", "bring", "index", "settings")]).encode())


def undo_preview(homes: list[Home], store: writes.ConfirmStore, undo_id: str, running: Running) -> dict:
    p = _undo_plan(homes, undo_id, running)
    m, moved = p["m"], p["m"]["notes"] == "moved"
    return {
        "confirm_id": store.issue(f"{KIND}-undo", {"undo_id": undo_id, "print": _undo_print(p)}),
        "name": m["name"], "home_label": m["home_label"], "old": m["old"], "new": m["project"], "exact": p["exact"],
        "chats": sum(e.endswith(".jsonl") for e in p["entries"]), "notes": len(_notes(p["files"] if moved else m["files"])),
        "added": sum(f not in m["files"] for f in p["files"]) if moved else 0,
        "changed": sum(p["files"].get(f, s) != s for f, s in m["files"].items()) if moved else 0,
        "diff": diff(*p["index"]) if p["index"][0] != p["index"][1] else [],
        "settings": settings_edit.masked_bytes_diff(*p["settings"]) if p["settings"][0] != p["settings"][1] else [], "warnings": [],
    }  # fmt: skip


@wsl.one_write
def undo_apply(homes: list[Home], store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str], running: Running) -> dict:
    c = store.take(confirm_id, f"{KIND}-undo")
    p = _undo_plan(homes, c["undo_id"], running)
    if _undo_print(p) != c["print"]:
        raise _refuse("Something changed since the undo preview. Nothing was undone; preview again.", "changed")
    d, m, old, new, old_mem, new_mem = p["d"], p["m"], p["old"], p["new"], p["old_mem"], p["new_mem"]
    back: list[Callable] = []
    try:
        if m["notes"] or p["entries"]:
            _mkdir(old, back)
        if p["bring"] and old_mem.is_dir():  # only empty folders in it: made again by Claude Code
            _rmdir(old_mem, back)
        if m["notes"] == "moved" and p["bring"]:
            _go(new_mem, old_mem, back)
            if m["had_empty"]:
                new_mem.mkdir()
                back.append(new_mem.rmdir)
        elif m["notes"] == "joined":
            if p["bring"]:
                item_delete._move(d / "memory", old_mem, m["notes_sha"])
                back.append(lambda: item_delete._move(old_mem, d / "memory", m["notes_sha"]))
            if p["index"][0] != p["index"][1]:
                back.append(lambda: _index_back(new_mem / "MEMORY.md", *p["index"], d))
                repo_memory._write(new_mem / "MEMORY.md", *p["index"], d)
            for n, sha in m["made"].items():
                if p["files"].get(n) == sha:
                    (d / "made" / n).parent.mkdir(parents=True, exist_ok=True)
                    writes.move(new_mem / n, d / "made" / n)
                    back.append(lambda n=n: writes.move(d / "made" / n, new_mem / n))
                    with contextlib.suppress(OSError, ValueError):  # a subfolder only this note needed
                        if (new_mem / n).parent != new_mem:
                            _rmdir((new_mem / n).parent, back)
        for e in p["entries"]:
            _go(new / e, old / e, back)
        for e in m.get("other", []):
            if (d / "other" / e).is_file() and not os.path.lexists(old / e):
                _mkdir(old, back)
                back.append(lambda e=e: _bring(old / e, d / "other" / e))
                writes.move(d / "other" / e, old / e)
        if p["settings"][0] != p["settings"][1]:
            back.append(lambda: repo_memory._write_back(Path(m["settings"]), *p["settings"], d))
            repo_memory._write(Path(m["settings"]), *p["settings"], d)
        ours = {*m["entries"], *m.get("pinned", [])}  # not the chats that were there, or came since
        _repin(p["h"], [(a, b) for a, b in _pinned(p["h"], new, old) if a.name in ours], back)
    except BaseException:
        repo_memory._all_or_nothing(back, None, d)
        raise
    for folder in m["new_dirs"]:
        note_save._remove_empty([Path(folder)])
    if p["index"][0] is not None and p["index"][1] is None:
        note_save._remove_empty([new_mem.parent, new_mem])
    m["state"], m["undone_at"] = "undone", writes.stamp()
    writes.write_manifest(d, m)
    return {"name": m["name"]}
