"""Which folder holds a project's notes. The one place that knows, for every page and every write.

Normally `projects/<encoded project>/memory` in the Claude home. The setting `autoMemoryDirectory` moves it.
Measured with Claude Code 2.1.358 on WSL and Windows:
- The strongest settings file that has the setting decides. If its path is no good, the notes are in the
  normal place: the next file isn't asked.
- Only a full path or ~/ counts, in the home's own style. Windows takes /x from the top of the drive.
- In a git repo, subfolders and worktrees use the main folder's notes; without git each folder has its own.
"""

import contextlib
import ntpath
import posixpath
from dataclasses import dataclass, replace
from pathlib import Path

from wellkept import fs, writes, wsl
from wellkept.homes import DRIVE, Home, big_drive
from wellkept.parse import settings_check
from wellkept.parse.common import is_folder, safe_dir
from wellkept.parse.memory import _big_drive, encode, project_of

KEY = "autoMemoryDirectory"


def _first_line(p: Path) -> str:
    wsl.check(p)
    return p.read_text(encoding="utf-8", errors="replace").partition("\n")[0].strip()


def main_folder(h: Home, start: str) -> str:
    """The folder whose memory a chat started here uses, written the way `start` is (C:/x or C:\\x)."""
    main = _main_folder(h, start)
    return main.replace("\\", "/") if DRIVE.match(start) and "\\" not in start else main


def _main_folder(h: Home, start: str) -> str:
    path = ntpath if DRIVE.match(start) or start.startswith("\\\\") else posixpath
    top = path.normpath(start)
    while not fs.exists(h.local(top) / ".git"):
        up = path.dirname(top)
        if up == top:
            return start  # no git: each folder has its own memory
        top = up
    git = h.local(top) / ".git"
    if fs.is_dir(git):
        return top
    # A worktree's .git is a file that leads to <main folder>/.git/worktrees/<name>. A submodule's leads
    # to a folder without `commondir`: it is a project of its own.
    where = path.normpath(path.join(top, _first_line(git).removeprefix("gitdir:").strip()))
    if not fs.is_file(h.local(where) / "commondir"):
        return top
    common = path.normpath(path.join(where, _first_line(h.local(where) / "commondir")))
    if path.basename(common) != ".git":
        raise writes.WriteRefused("This chat ran in a git worktree without a main folder, so wellkept can't tell which notes Claude reads there.", "unknown-project")
    return path.dirname(common)


def setting(h: Home, project: str) -> tuple[object, str, Path] | None:
    """(value, scope, file) of the setting that counts for a chat started in this folder."""
    from wellkept.features.retention import _lends_local_file, settings_files  # it needs the pages that need this module

    files = settings_files(h, project)
    with contextlib.suppress(writes.WriteRefused):
        main = h.local(main_folder(h, project))
        if main not in (h.local(project), *h.local(project).parents) and _lends_local_file(h, main):
            files.insert(1, ("local", main / ".claude" / "settings.local.json"))  # a worktree uses the main folder's
    for scope, path in files:
        try:
            data = settings_check.in_effect(path, scope == "managed")
        except wsl.Stopped:
            raise
        except OSError:
            continue
        if KEY in data:
            return data[KEY], scope, path
    return None


def _full(h: Home, project: str, value: object) -> str | None:
    """The folder as the home's own Claude Code understands the value; None: it ignores it."""
    if not isinstance(value, str):
        return None
    if value.startswith("~/"):
        value = h.native_root + value[1:]
    if not h.windows:
        return posixpath.normpath(value) if value.startswith("/") else None
    if value.startswith("/") and not value.startswith("//"):
        value = ntpath.splitdrive(project)[0] + value
        return ntpath.normpath(value) if value[0] != "/" else None
    return ntpath.normpath(big_drive(value)) if DRIVE.match(value) else None


def folder_for(h: Home, project: str) -> Path | None:
    """Where the setting sends this project's notes; None: they are in the normal place."""
    got = setting(h, project)
    full = _full(h, project, got[0]) if got else None
    return h.local(full) if full else None


@dataclass(frozen=True)
class Place:
    name: str  # the project's folder under projects/ (it need not exist)
    project: str | None  # None: no known project has this folder
    mem: Path  # where Claude Code reads the notes
    chats: Path
    moved: bool = False
    unread: tuple[tuple[str, Path], ...] = ()  # other projects this folder also serves: (project, its normal folder)

    @property
    def old(self) -> Path:
        """The normal place."""
        return self.chats / "memory"


def places(h: Home, projects: list[str]) -> list[Place]:
    """Every memory folder of a home. `projects`: the folders its Claude Code was started in."""
    base = h.config_dir / "projects"
    known = {encode(p) for p in projects}
    projects = [*projects, *(p for p in dict.fromkeys(reconnected(h)) if encode(p) not in known)]
    names = {encode(p): p for p in projects}
    folders = {_big_drive(d.name): d for d in safe_dir(base)}

    def look(p: str) -> Place | None:
        if not is_folder(h.local(p)):
            return None
        try:
            got = setting(h, p)
            full = _full(h, p, got[0]) if got else None
            if full is None:
                return None
            try:
                main = main_folder(h, p)
            except writes.WriteRefused:
                main = p
            if main != p and folder_for(h, main) != h.local(full):
                main = p  # a setting in the subfolder only: the project's own notes stay where they are
        except wsl.Stopped:
            raise
        except (OSError, writes.WriteRefused):
            return None
        d = folders.get(encode(main), base / encode(main))
        return Place(d.name, main, h.local(full), d, True)

    def other_side(p: str) -> Place | None:  # a Windows home can know a project inside WSL
        return wsl.last_known(("memory-place", h.id, p), h.local(p), lambda: look(p))

    found = [got for got in fs.each(other_side, sorted(projects)) if got]
    moved: dict[Path, Place] = {}
    for got in found:
        first = moved.setdefault(got.mem, got)
        if got.name != first.name and got.old not in [d for _, d in first.unread]:
            moved[got.mem] = replace(first, unread=(*first.unread, (got.project, got.old)))
    taken = {_big_drive(x.name) for x in found}
    normal = [
        Place(d.name, project_of(names, d.name), d / "memory", d)
        for name, d in folders.items()
        if name not in taken and fs.is_dir(d / "memory")
    ]
    return [*moved.values(), *normal]


def left_in(folder: Path) -> list[str]:
    """What an old folder still holds, by its path in there: every file, or only its MEMORY.md if that is all."""

    def walk(d: Path) -> list[Path]:
        return [f for p in safe_dir(d) if not fs.is_symlink(p) for f in (walk(p) if fs.is_dir(p) else [p])]

    files = sorted(p.relative_to(folder).as_posix() for p in walk(folder))
    return [f for f in files if f != "MEMORY.md"] or files


def _entries() -> list[dict]:
    found = (writes.read_manifest(d) for d in safe_dir(writes.trash_root()))
    return sorted((m for m in found if isinstance(m, dict) and m.get("kind") in ("repo-memory", "project-move")), key=writes.made_at)


def reconnected(h: Home) -> list[str]:
    """New places of moved projects (features/moved.py). Claude Code knows them only once it was started there."""
    return [p for m in _entries() if m["kind"] == "project-move" and m.get("state") == "moved" and m.get("home") == h.id
            for p in dict.fromkeys((m.get("project"), m.get("main") if m.get("notes") else None)) if p]  # fmt: skip


def _since(since: int) -> list[tuple[dict, bool]]:
    """What happened to projects after `since`, in order: (entry, was it undone?). A move that was made and
    undone after it, or before it, changed nothing for what is asked about."""
    out = []
    for m in _entries():
        at, undone = writes.made_at(m), m.get("undone_at", 0)
        if m["kind"] == "repo-memory":
            out.append((at, m, m.get("state") == "undone"))
        elif m.get("state") == "moved" and at > since:
            out.append((at, m, False))
        elif m.get("state") == "undone" and at <= since < undone:
            out.append((undone, m, True))
    return [(m, back) for _, m, back in sorted(out, key=lambda x: x[0])]


def now(mem: Path, since: int) -> Path:
    """Where the notes of a folder that a trash entry of that time (`writes.made_at`) names are today: "Keep in
    the repo" or a reconnect moved them, or an undo did."""
    there = mem
    for m, undone in _since(since):
        if m["kind"] == "repo-memory":
            if str(there) in (m.get("old"), m.get("new")):
                if m.get("state") in ("moved", "moving"):
                    there = Path(m["new"])
                if undone and "made" in m and not isinstance(m["made"], dict):
                    there = Path(m["old"])
        elif not undone and str(there) == m["old_mem"]:
            there = Path(m["new_mem"])
        elif undone and str(there) == m["new_mem"] and m.get("notes") == "moved":
            there = Path(m["old_mem"])
    return there


def file_now(mem: Path, file: str, since: int) -> str | None:
    """What a note in this folder is called after the joins since. None: a join met the same text there under
    that name, so the note now belongs to the other side of the join too, and isn't ours to take away."""
    there = mem
    for m, undone in _since(since):
        if m["kind"] == "project-move" and not undone:
            rows = m.get("as", {})
            if str(there) == m["old_mem"]:
                file, there = rows.get(file, file), Path(m["new_mem"])
            elif str(there) == m["new_mem"] and any(to is None and f.lower() == file.lower() for f, to in rows.items()):
                return None
            if file is None:
                return None
    return file


def note_now(note_id: str, file: str, since: int) -> str:
    """The id a note has today; `since`: when it had this one. The id is made from the project's folder name."""
    from wellkept.features.memory_manager import _id  # it needs this module

    for m, undone in _since(since):
        if m["kind"] != "project-move" or undone and m.get("notes") != "moved":
            continue
        a, b = (Path(m[k]).parent.name for k in (("new_mem", "old_mem") if undone else ("old_mem", "new_mem")))
        if note_id == f"{m['home']}:note:{_id(m['home'], a, file)}":
            file = m.get("as", {}).get(file, file) if not undone else file
            if file is None:  # the new place had this exact note already, and that one isn't ours to change
                return note_id
            note_id = f"{m['home']}:note:{_id(m['home'], b, file)}"
    return note_id


def folder_now(chat: Path, since: int) -> Path:
    """The folder a chat that wasn't there (deleted at `since`) belongs in today: its project may have moved."""
    there = chat.parent
    for m, undone in _since(since):
        if m["kind"] != "project-move":
            continue
        if not undone and str(there) == m["from"]:
            there = Path(m["to"])
        elif undone and str(there) == m["to"] and chat.name in m["entries"]:
            there = Path(m["from"])
    return there


def chat_now(chat: Path, since: int) -> tuple[Path, str | None]:
    """(where a chat's file is today, its project's new folder: None when it didn't move)."""
    project = None
    for m, undone in _since(since):
        if m["kind"] == "project-move" and not undone and str(chat.parent) == m["from"] and chat.name in m["entries"]:
            chat, project = Path(m["to"]) / chat.name, m["project"]
    return chat, project
