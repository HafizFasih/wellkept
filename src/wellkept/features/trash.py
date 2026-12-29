"""The Trash page: everything in ~/.wellkept/trash in one list, newest first.

Only reads. Each row says which existing undo it has (`undo`), and the page calls that feature's own
preview and apply; there is no delete. A folder we can't make sense of is still listed.
"""

import os
import sqlite3
from datetime import datetime
from pathlib import Path

from wellkept import fs, modes, writes, wsl
from wellkept.features import chat_delete, global_edit, moved, note_save, pins, repo_memory, settings_words
from wellkept.features.memory_delete import TRASH_ID
from wellkept.homes import Home
from wellkept.parse.memory import project_of


def _size(d: Path) -> int:
    total = 0
    for top, _, names in os.walk(d):
        for n in names:
            if top == str(d) and n in ("manifest.json", modes.KEPT):
                continue
            try:
                total += os.lstat(os.path.join(top, n)).st_size
            except OSError:
                pass
    return total


def _when(m: dict, d: Path) -> float:
    for text, form in ((m.get("deleted_at") or m.get("saved_at"), "%Y-%m-%dT%H:%M:%S%z"), (d.name[:15], "%Y%m%d-%H%M%S")):
        try:
            return datetime.strptime(text, form).timestamp()
        except (TypeError, ValueError, OverflowError):
            continue
    return d.lstat().st_mtime


def _edited(homes: list[Home], f: dict, seen: dict) -> tuple[Home | None, str | None]:
    """(home, file) of one saved file. Saves from before `where` was recorded are looked up."""
    ref = f.get("ref") if isinstance(f.get("ref"), dict) else {}
    if isinstance(f.get("where"), str):
        return next((h for h in homes if h.id == f.get("home")), None), f["where"]
    key = repr(sorted(ref.items()))
    if key not in seen:
        try:
            path, h = global_edit._target(homes, ref)
            seen[key] = (h, h.display(path))
        except wsl.Stopped as e:
            return None, f"A file in {e.distro} (stopped)"
        except (writes.NotFound, writes.WriteRefused, OSError, ValueError, TypeError, AttributeError):
            seen[key] = (None, None)
    return seen[key]


class _Files:
    """The files that edits were about, as they are now: each is read once per list."""

    def __init__(self, homes: list[Home]) -> None:
        self.homes, self.known = {h.id: h for h in homes}, {}

    def now(self, home: str | None, where: str | None) -> bytes | None:
        """None: it's gone. OSError: can't tell."""
        h, key = self.homes.get(home), (home, where)
        if h is None or not where:
            raise OSError("not known")
        if key not in self.known:
            try:
                self.known[key] = fs.read_bytes(h.local(where))
            except (FileNotFoundError, NotADirectoryError):
                self.known[key] = None
            except OSError as e:
                self.known[key] = e
        if isinstance(got := self.known[key], OSError):
            raise got
        return got


def _about(files: _Files, d: Path, m: dict, later: list[tuple[dict, Path]]) -> dict | None:
    """What a save of a settings file did. Saves from before wellkept noted it: compared with the version after, which
    is the next save's backup, or the file as it is now."""
    if isinstance(got := m.get("about"), dict) and all(isinstance(got.get(k), str) for k in ("what", "name", "did")):
        return {k: got[k] for k in ("what", "name", "did")}
    try:
        if (at := settings_words.only(m["files"])) is None:
            return None
        f = m["files"][at]
        old = (d / global_edit._backup_name(at)).read_bytes() if f["existed"] else None
        for ref, backup in later:
            if ref == f["ref"] and backup.exists() and writes.sha(new := backup.read_bytes()) == f["written"]:
                return settings_words.about(old, new)
        new = files.now(f.get("home"), f.get("where"))
        return settings_words.about(old, new) if new is not None and writes.sha(new) == f["written"] else None
    except (OSError, KeyError, ValueError, TypeError):
        return None


def _blocked(files: _Files, saved: list[dict], home: str | None, where: str | None) -> bool:
    """Undo would surely refuse, because a file changed since. When it can't tell, the button stays: a note may have
    moved with its project, and a file with `ours` gets only our part taken out. It doesn't ask Undo's own check: that
    one looks every file up again, up to a full read of the inventory for each row."""
    for i, f in enumerate(saved):
        if "ours" in f:
            continue
        try:
            now = files.now(f.get("home", home), f.get("where") or (where if i == 0 else None))
        except OSError:
            continue
        if now is None:
            if f["existed"] and not {"note", "sync"} & f["ref"].keys():
                return True
        elif writes.sha(now) != f["written"]:
            return True
    return False


def listing(homes: list[Home], db: Path) -> list[dict]:
    by_id = {h.id: h for h in homes}
    names: dict[str, dict] = {}
    seen: dict = {}
    now = _Files(homes)
    later: list[tuple[dict, Path]] = []  # settings files and their backups in the saves after the one being read, the nearest first

    def project(home: str, folder: str) -> str | None:
        if home not in by_id:
            return None
        if home not in names:
            names[home] = pins.project_names(by_id[home], db)
        return project_of(names[home], folder)

    def path_of(m: dict, where: str) -> str | None:
        return where if "/" in where or "\\" in where else project(m.get("home"), where)

    def row(d: Path) -> dict:
        m = writes.read_manifest(d)
        m = m if isinstance(m, dict) else {}
        kind, state = m.get("kind"), m.get("state")
        out = {
            "id": d.name, "kind": "unknown", "title": "Unknown item", "where": None, "home": None, "home_label": None,
            "size": _size(d), "at": _when(m, d), "undo": None, "undone": False, "blocked": False, "more": 0, "about": None,
        }

        def of(src: dict) -> None:
            h = by_id.get(src.get("home"))
            out.update(home=src.get("home"), home_label=src.get("home_label") or (h.label if h else None))

        if kind == "memory-delete":
            of(m)
            where = str(m.get("project") or "")  # a path, or the folder's encoded name when it wasn't known
            out.update(kind="note", title=m["name"], where=path_of(m, where), undo="memory" if state == "deleted" else None)
        elif kind == note_save.KIND:
            of(m)
            out.update(kind="new-note", title=m["name"], where=m["project"], undo="new-note" if state in note_save.UNDOABLE else None, undone=state == "undone")
        elif kind == repo_memory.KIND:
            of(m)
            out.update(kind="moved-notes", title=m["name"], where=m["project"], undo="repo" if state != "undone" and (d / "memory").is_dir() else None, undone=state == "undone")
        elif kind == moved.KIND:
            of(m)
            out.update(kind="moved-project", title=m["name"], where=m["project"], undo="project" if state != "undone" else None, undone=state == "undone")
        elif kind == "item-delete":
            of(m)
            h = by_id.get(m.get("home"))
            out.update(kind=m["item_kind"], title=m["name"], where=h.display(Path(m["path"])) if h else None, undo="item" if state == "deleted" else None)
        elif kind == chat_delete.KIND:
            of(m)
            out.update(kind="chat", title=m["title"], where=path_of(m, m["project"] or ""), undo="chat" if chat_delete.undoable(d, m) else None, undone=state == "undoing" and not chat_delete.undoable(d, m))
        elif kind == "fork":
            r = m["record"]
            of(r)
            out.update(kind="fork", title=r["title"], where=project(r["home"], Path(r["path"]).parent.name))
        elif kind == "chat-restore":
            of(m)
            out.update(kind="restored-chat", title=m["title"], where=project(m["home"], m["folder"]))
        elif kind == "archive":
            p = m["pin"]
            of(p)
            out.update(kind="archive", title=p["title"], where=project(p["home"], p["file"][0]), undo="archive" if (d / "archive").is_dir() else None)
        elif kind == global_edit.KIND:
            files = m["files"] if "files" in m else [m]  # one-file saves from before copies
            shown = [f for f in files if "exclude" not in (f.get("ref") or {})] or files  # a line that tells git isn't what it was about
            h, where = _edited(homes, shown[0], seen)
            name = (where or "A file that's gone").replace("\\", "/").split("/")
            out.update(
                kind="edit", title=name[-2] if name[-1] == "SKILL.md" and len(name) > 1 else name[-1], where=where, more=len(shown) - 1,
                home=h.id if h else None, home_label=h.label if h else None,
                undo="edit" if state == "saved" else None, undone=state == "undone",
            )
            if any("guard" in (f.get("ref") or {}) for f in files):
                out.update(kind="guard", title=m["title"])
            if "sync" in m or "copied" in m:
                out.update(kind="copy", title=m["title"])
            if out["kind"] == "edit" and "files" in m:
                out["about"] = _about(now, d, m, later)
            if out["undo"] and _blocked(now, shown, out["home"], where):
                out.update(undo=None, blocked=True)
            later[:0] = [(f["ref"], d / global_edit._backup_name(i)) for i, f in enumerate(files) if isinstance(f.get("ref"), dict) and "settings" in f["ref"]]
        if not isinstance(out["title"], str):
            raise TypeError
        return out

    out = []
    try:
        folders = [d for d in writes.trash_root().iterdir() if TRASH_ID.fullmatch(d.name) and d.is_dir() and not d.is_symlink()]
    except OSError:
        return []
    for d in sorted(folders, reverse=True):  # by name, which starts with the time
        try:
            out.append(row(d))
        except (KeyError, TypeError, AttributeError, IndexError, ValueError, OSError, sqlite3.Error):
            out.append({
                "id": d.name, "kind": "unknown", "title": "Unknown item", "where": None, "home": None, "home_label": None,
                "size": _size(d), "at": _when({}, d), "undo": None, "undone": False, "blocked": False, "more": 0, "about": None,
            })
    return sorted(out, key=lambda i: (i["at"], i["id"]), reverse=True)
