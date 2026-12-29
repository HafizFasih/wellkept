"""A project folder that moved to the other side (D:\\projects\\x -> ~/projects/x). Each side's
Claude Code has its own notes, so the new place knows nothing of the old ones. Copy them there.

- Copied, never moved: the originals stay. Chats, settings and ~/.claude.json are left out.
- Matched like a move inside one home (moved.py), by the end of the path, so the user confirms every one.
  A move inside one home wins.
- Saved by global_edit, like every other edit: preview, backup, all or nothing, undo.
- A note is offered until it is there or was copied once (the save in the trash knows which)."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from wellkept import fs, writes, wsl
from wellkept.features import global_edit, item_delete, memory_place, moved, note_save, repo_memory, sync, sync_copy
from wellkept.features.memory_delete import Running, lines_for, split
from wellkept.homes import Home
from wellkept.parse import elsewhere
from wellkept.parse.common import no_passwords, safe_dir

KIND = "notes-copy"
LINK = re.compile(rb"^\s*[-*]\s*\[[^\]]+\]\(([^)]+)\)")  # ENTRY, also for names with a space
OUTSIDE = re.compile(r"[a-z]+://|[/~\\]|[A-Za-z]:|\.\./", re.IGNORECASE)  # what isn't a note beside the index
_refuse = repo_memory._refuse


@dataclass(frozen=True)
class Copy:
    src: Home
    dst: Home
    old: str
    new: str
    old_dir: Path  # projects/<old path>
    notes: tuple[tuple[str, str], ...]  # (file, hash) of what isn't in the new place
    first: bool  # nothing was copied before

    @property
    def id(self) -> str:
        key = "\0".join((self.dst.id, self.old, self.new)).encode("utf-8", "surrogatepass")
        return f"{self.src.id}:notes:{hashlib.sha1(key).hexdigest()[:12]}"


# --- finding them -------------------------------------------------------------------------------


def _copied(h: Home, old: str) -> set[str]:
    """Hashes of this project's notes that were copied and not undone."""
    out = set()
    for d in safe_dir(writes.trash_root()):
        m = writes.read_manifest(d)
        src = m.get("copied") if isinstance(m, dict) and m.get("state") == "saved" else None
        if isinstance(src, dict) and (src.get("home"), src.get("old")) == (h.id, old) and isinstance(src.get("notes"), list):
            out.update(src["notes"])
    return out


def _place(h: Home, project: str) -> tuple[str, Path]:
    """(the folder whose notes Claude Code reads there, where they are)."""
    main = moved._tidy(memory_place.main_folder(h, project))
    if own := memory_place.folder_for(h, project):  # also a setting in the subfolder only
        note_save._no_links(own)
        return main, own
    return main, sync_copy._mem(h, main)


def _bad_name(h: Home, file: str) -> bool:
    return h.windows and elsewhere.bad_name(file)


def _there(b: Home, new: str, files: list[str]) -> dict[str, bytes]:
    try:
        mem = _place(b, new)[1]
        near = {p.relative_to(mem).as_posix().lower(): p for d in {(mem / f).parent for f in files} for p in safe_dir(d) if fs.is_file(p)}
        return {f: sync._plain(fs.read_bytes(near[f.lower()])) for f in files if f.lower() in near}
    except writes.WriteRefused:  # said when you ask for the copy
        return {}


def _find(a: Home, b: Home, db: Path) -> list[Copy]:
    """Projects of `a` whose folder is gone there and is now in `b`."""
    wsl.check(a.root)
    wsl.check(b.root)
    known, dir_of = moved._known(a, db), moved.project_dirs(a)
    inside = {mv.old for mv in moved._find(a, db)}
    lost = {p: moved._files(dir_of(p) / "memory") for p in moved._gone(a, known) if p not in inside}
    lost = {p: files for p, files in lost.items() if moved._notes(files)}
    if not lost:
        return []
    there = lambda p: moved._there(b, p)
    roots, out = moved._roots(moved._here(b, moved._known(b, db))), []
    for old, files in lost.items():
        done, mem = _copied(a, old), dir_of(old) / "memory"
        notes = [f for f in moved._notes(files) if files[f] not in done and not sync.HOLDS_KEYS.search(f) and not _bad_name(b, f)]
        for new in moved._matches(old, roots, there, across=True) if notes else []:
            same = _there(b, new, notes)
            left = tuple((f, files[f]) for f in notes if same.get(f) != sync._plain(fs.read_bytes(mem / f)))
            if left:
                out.append(Copy(a, b, old, new, dir_of(old), left, not done))
    return out


def _all(homes: list[Home], db: Path) -> list[Copy]:
    out = []
    if two := sync.pair(homes):
        for a, b in (two, two[::-1]):
            try:
                out += _find(a, b, db)
            except (OSError, writes.WriteRefused):  # a side that can't be read now has nothing to offer
                continue
    return out


def listing(homes: list[Home], db: Path) -> list[dict]:
    """The "Moved projects" list: moves inside one home, then these."""
    with fs.one_read():
        return [{**r, "to": None} for r in moved.listing(homes, db)] + [
            {"id": c.id, "home": c.src.id, "home_label": c.src.label, "to": c.dst.id, "old": c.old, "new": c.new,
             "chats": 0, "notes": len(c.notes), "setting": False}
            for c in _all(homes, db)
        ]  # fmt: skip


# --- the copy -----------------------------------------------------------------------------------


def _closed(c: Copy, main: str, mem: Path, running: Running) -> None:
    dir_of = moved.project_dirs(c.dst)
    moved._closed(c.src, [(c.old, c.old_dir)], running, sync_copy._at(c.src))
    moved._closed(c.dst, [(c.new, dir_of(c.new)), (main, dir_of(main))], running, sync_copy._at(c.dst))


def _plan(homes: list[Home], db: Path, copy_id: str, running: Running) -> dict:
    for h in sync.pair(homes) or ():
        wsl.check(h.root)
    c = next((c for c in _all(homes, db) if c.id == copy_id), None)
    if c is None:
        raise writes.NotFound("no such move")
    a, b, old_mem = c.src, c.dst, c.old_dir / "memory"
    moved._not_shared(a, c.old, db)
    moved._not_shared(b, c.new, db)
    moved._no_links(c.old_dir, old_mem)
    item_delete.state(old_mem, "memory folder")  # refuses links in it, and a very large one
    note_save.memory_must_be_on(b, c.new)
    main, mem = _place(b, c.new)
    if not mem.is_dir() and mem.is_relative_to(b.local(main)):
        raise _refuse("This project keeps its notes in the repo, but that folder isn't there now. Is the repo on another git branch? Switch back first.", "branch")
    _closed(c, main, mem, running)

    files = [f for f, _ in c.notes]
    has_index = bool((sync_copy._read(mem / "MEMORY.md") or b"").strip())

    def comes_along(line: bytes) -> bool:
        if m := LINK.match(line):  # never one of a note that is left out, or was deleted
            to = m[1].decode("utf-8", errors="replace")
            return to in files or any(lines_for([line], f) for f in files) or c.first and bool(OUTSIDE.match(to))
        return c.first and not (has_index and line.lstrip().startswith(b"#"))  # its headings are for a list of its own

    rows, index, after = repo_memory.join_notes(old_mem, mem, files, comes_along)
    ref = lambda f: {"sync": {"home": b.id, "project": main, "mem": str(mem), "file": f}}
    entries, notes = [], []
    for r in rows:
        if r["as"]:
            raw = fs.read_bytes(old_mem / r["file"])
            sync_copy.target(homes, ref(r["as"]))  # refused here, not at the save
            entries.append(sync_copy._entry(ref(r["as"]), r["as"], None, raw))
            for flag in elsewhere.text(raw.decode("utf-8", errors="replace"), a, b, commands=False):
                notes.append(f"{no_passwords(r['file'])} {flag[0].lower()}{flag[1:]}")
    if after != index:
        sync_copy.target(homes, ref("MEMORY.md"))
        e = sync_copy._entry(ref("MEMORY.md"), "MEMORY.md", index, after)
        e["item"]["ours"] = {"lines": [[ln, None] for ln in moved._added(index, after)], "files": [r["as"] for r in rows if r["as"] and not lines_for(split(index)[1], r["as"])]}
        entries.append(e)
    warnings = moved._warnings(b) + (note_save.index_full(after, "these") if after != index else [])
    if mem.is_relative_to(b.local(main)):  # into the repo: the same look as "Keep in the repo"
        warnings = repo_memory._scan(old_mem, files) + warnings
        if fs.exists(b.local(main) / ".git"):
            repo_memory._check_names(b, main, [(mem / r["as"]).relative_to(b.local(main)).as_posix() for r in rows if r["as"]])
    lost = moved._notes(moved._files(old_mem))
    return {"c": c, "entries": entries, "rows": rows, "joined": has_index, "flags": notes, "warnings": warnings,
            "left_out": [f for f in lost if sync.HOLDS_KEYS.search(f)], "bad_names": [f for f in lost if _bad_name(b, f)]}  # fmt: skip


def _items(p: dict) -> list[dict]:
    return [e["item"] for e in p["entries"]]


def preview(homes: list[Home], db: Path, copy_id: str, store: writes.ConfirmStore, running: Running) -> dict:
    p = _plan(homes, db, copy_id, running)
    c = p["c"]
    return {
        "confirm_id": store.issue(KIND, {"id": copy_id, "items": _items(p), "warnings": [w["code"] for w in p["warnings"]]}),
        "home": c.src.id, "to": c.dst.id, "old": c.old, "new": c.new, "joined": p["joined"],
        "files": [e["show"] for e in p["entries"]], "renamed": [{k: no_passwords(v) for k, v in r.items()} for r in p["rows"] if r["as"] and r["as"] != r["file"]],
        "left_out": [no_passwords(f) for f in p["left_out"]], "bad_names": [no_passwords(f) for f in p["bad_names"]], "notes": p["flags"], "warnings": p["warnings"], "diff": [],
    }  # fmt: skip


@wsl.one_write
def apply(homes: list[Home], db: Path, store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str], running: Running) -> dict:
    d = store.take(confirm_id, KIND)
    if set(d["warnings"]) - set(acknowledged):
        raise _refuse("Confirm the warnings first. Preview again.", "needs-ack")
    try:  # looked at once more, both sides: what is written is what you saw
        p = _plan(homes, db, d["id"], running)
    except writes.NotFound:
        p = None
    if p is None or _items(p) != d["items"]:
        raise _refuse("Something changed since the preview (Claude Code may have written to it). Nothing was copied; preview again.", "changed")
    c = p["c"]
    name = elsewhere.shown_name(c.new)
    done = global_edit.save(homes, {"files": d["items"], "title": name, "copied": {"home": c.src.id, "old": c.old, "notes": [sha for _, sha in c.notes]}})
    return {"undo_id": done["undo_id"], "name": name, "to": c.dst.id, "notes": len(c.notes)}
