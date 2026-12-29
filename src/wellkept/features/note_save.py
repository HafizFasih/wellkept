"""Save a decision from a compacted chat as a new memory note, and undo it.

What tests with Claude Code 2.1.358 showed:
- Claude is only ever sent the note's line in MEMORY.md, so that line holds the decision itself.
- In a git repo every subfolder and worktree uses the memory of the repo's main folder; without git
  each folder has its own.

preview -> confirm -> apply -> undo. A note is never overwritten. Undo moves the note to
wellkept's trash and puts MEMORY.md back byte for byte, or takes out only our line if it changed since.
The chat is named by its home and Claude Code's own chat id (the index gives a chat a new number each time
it is read again); no path ever comes from the page.
"""

import contextlib
import json
import re
import shutil
import sqlite3
import time
from pathlib import Path

from wellkept import fs, modes, writes, wsl
from wellkept.features import memory_place, pins
from wellkept.features.memory_delete import ENTRY, TRASH_ID, _set_mode, diff, home_version, lines_for, split
from wellkept.features.memory_place import main_folder
from wellkept.features.retention import settings_files
from wellkept.homes import Home
from wellkept.parse import settings_check
from wellkept.parse.common import redact, safe_dir
from wellkept.parse.memory import _big_drive, encode, project_of

KIND = "note-save"
UNDOABLE = ("saved", "saving")  # "saving": cut short after the note was written; the hashes decide
TESTED_VERSIONS = {"2.1.358"}  # Claude Code versions this was tried on
MAX_LINE = 300
MAX_TEXT = 50_000
READ_LINES, READ_BYTES = 200, 25_000  # how much of MEMORY.md Claude is sent
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)")  # no file can have these names on Windows


# --- which memory folder ------------------------------------------------------------------------


def _chat(homes: list[Home], db: Path, home: str, session: str) -> tuple[Home, str, str | None]:
    """(home, its folder under projects/, the project's path)."""
    row, h = None, next((h for h in homes if h.id == home), None)
    if h and db.exists():
        con = sqlite3.connect(db)
        try:
            row = con.execute("SELECT path, cwd FROM sessions WHERE home = ? AND session_id = ? ORDER BY ended DESC", (home, session)).fetchone()
        finally:
            con.close()
    if row is None:
        raise writes.NotFound("no such chat")
    folder = Path(row[0]).parent.name
    # A chat that doesn't record its folder has the encoded name there instead of a path.
    if row[1] and row[1] != folder and encode(row[1]) == _big_drive(folder):
        return h, folder, row[1]
    return h, folder, project_of(pins.project_names(h, db), folder)  # the chat moved on to another folder


def memory_must_be_on(h: Home, start: str) -> None:
    on, env = None, {}
    for scope, path in settings_files(h, start):  # the strongest first
        try:
            data = settings_check.in_effect(path, scope == "managed")
        except OSError:
            continue
        if on is None and isinstance(data.get("autoMemoryEnabled"), bool):
            on = data["autoMemoryEnabled"]
        if isinstance(data.get("env"), dict):
            env = {**data["env"], **env}
    if on is False or str(env.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY", "")).lower() in ("1", "true"):
        raise writes.WriteRefused("Claude Code's memory is switched off for this project, so Claude would never see the note.", "memory-off")


def _target(homes: list[Home], db: Path, home: str, session: str) -> tuple[Home, str, Path]:
    """(home, project, its memory folder, which may not exist yet)."""
    h, folder, start = _chat(homes, db, home, session)
    if start and start.startswith(("\\\\", "//")) and h.drive_prefix is not None:
        raise writes.WriteRefused("This Windows chat ran in a network or WSL folder, which wellkept can't look at from WSL. Save the note from wellkept on Windows.", "other-side")
    try:
        if start is None or not fs.is_dir(h.local(start)):
            raise writes.WriteRefused("This chat's project folder is gone, so no new chat there would read the note.", "project-gone")
        memory_must_be_on(h, start)
        project = main_folder(h, start)
        moved = memory_place.folder_for(h, start)
    except OSError as e:
        if isinstance(e, wsl.Stopped):
            raise
        raise writes.WriteRefused("wellkept couldn't look at this chat's project folder, so it can't tell where its notes are.", "unknown-project") from None
    if moved and not fs.is_dir(moved) and moved.is_relative_to(h.local(project)):
        raise writes.WriteRefused("This project keeps its notes in the repo, but that folder isn't there now. Is the repo on another git branch? A note saved here would start a second set.", "branch")
    mem = moved or normal_place(h, project, folder)
    _no_links(mem)
    return h, project, mem


def normal_place(h: Home, project: str, folder: str = "") -> Path:
    """Where Claude Code keeps a project's notes when no setting says otherwise. `folder`: a chat's own."""
    projects = h.config_dir / "projects"
    if encode(project) != _big_drive(folder):
        folder = next((d.name for d in safe_dir(projects) if _big_drive(d.name) == encode(project)), encode(project))
    return projects / folder / "memory"


def _no_links(mem: Path) -> None:
    for p in (mem.parent, mem, mem / "MEMORY.md"):
        if fs.is_symlink(p):
            raise writes.WriteRefused(f"{p.name} is a link to somewhere else; wellkept won't write through it.", "symlink")


# --- what is written ----------------------------------------------------------------------------


def _file_name(title: str, mem: Path, index: bytes | None) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    if len(slug) > 50:
        slug = slug[:50].rpartition("-")[0] or slug[:50]
    slug = slug or "decision"
    if RESERVED.fullmatch(slug):
        slug = f"note-{slug}"
    # Compared in small letters: on Windows, No-PayPal.md and no-paypal.md are one file.
    taken = {"memory.md", *(p.name.lower() for p in safe_dir(mem))}
    taken |= {m[1].decode(errors="replace").removeprefix("./").lower() for ln in split(index)[1] if (m := ENTRY.match(ln))}
    n, name = 1, f"{slug}.md"
    while name in taken:
        n += 1
        name = f"{slug}-{n}.md"
    return name


def _add_line(index: bytes | None, line: str) -> bytes:
    index = index or b""
    nl = b"\r\n" if b"\r\n" in index else b"\n"
    gap = nl if split(index)[1] and not index.endswith((b"\n", b"\r")) else b""
    return index + gap + line.encode() + nl


def _warnings(h: Home, text: str, index: bytes) -> list[dict]:
    out = []
    if redact(text) != text:
        out.append({"code": "secret", "text": "This text looks like it holds a key or token. A note is a plain file that Claude reads."})
    out += index_full(index, "this one")
    v = home_version(h)
    if v not in TESTED_VERSIONS:
        out.append({"code": "untested_version", "text": f"wellkept tested saving notes with Claude Code {', '.join(sorted(TESTED_VERSIONS))}; {h.label} uses {v or 'a version it could not tell'}. A backup is kept either way."})
    return out


def index_full(index: bytes, what: str) -> list[dict]:
    lines = len(split(index)[1])
    if lines > READ_LINES or len(index) > READ_BYTES:
        return [{"code": "index_full", "text": f"MEMORY.md would have {lines} lines. Claude is sent only the first {READ_LINES} lines or 25 KB, so it may never see {what}. Delete old notes first."}]
    if lines > READ_LINES * 0.95 or len(index) > READ_BYTES * 0.95:
        return [{"code": "index_full", "text": f"MEMORY.md is nearly full: Claude is sent only its first {READ_LINES} lines or 25 KB. Delete old notes soon."}]
    return []


def preview(homes: list[Home], db: Path, home: str, session: str, line: str, text: str, store: writes.ConfirmStore) -> dict:
    line = re.sub(r"^(: )+", "", " ".join(line.split()))  # selected from just after a label
    text = text.replace("\r\n", "\n").strip() or line
    if not line:
        raise writes.WriteRefused("Write the decision in one line first.", "empty")
    if len(line) > MAX_LINE or len(text) > MAX_TEXT:
        raise writes.WriteRefused(f"That's too long: the decision can have {MAX_LINE} letters, the details {MAX_TEXT:,}.", "too-long")
    h, project, mem = _target(homes, db, home, session)
    wsl.check(mem)
    md = mem / "MEMORY.md"
    old = md.read_bytes() if md.is_file() else None
    title, _, rest = line.partition(": ")
    file = _file_name(title, mem, old)
    link = title.replace("[", "(").replace("]", ")")  # brackets would end the link early
    entry = f"- [{link}]({file})" + (f" — {rest}" if rest else "")
    # The description is quoted (JSON strings are valid YAML): a colon in it would break the header.
    note = f"---\nname: {file[:-3]}\ndescription: {json.dumps(line, ensure_ascii=False)}\nmetadata:\n  type: project\n---\n\n{text}\n"
    new = _add_line(old, entry)
    warnings = _warnings(h, f"{line}\n{text}", new)
    cid = store.issue(KIND, {
        "home": h.id, "home_label": h.label, "project": project, "mem": str(mem), "file": file, "note": note,
        "md_sha": writes.sha(old) if old is not None else None, "new": new, "warnings": [w["code"] for w in warnings],
    })  # fmt: skip
    return {"confirm_id": cid, "file": file, "project": project, "home_label": h.label, "note": note, "diff": diff(old, new), "warnings": warnings}


@wsl.one_write
def apply(store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str]) -> dict:
    d = store.take(confirm_id, KIND)
    if set(d["warnings"]) - set(acknowledged):
        raise writes.WriteRefused("Confirm the warnings first. Preview again.", "needs-ack")
    mem = Path(d["mem"])
    md, note = mem / "MEMORY.md", mem / d["file"]
    changed = writes.WriteRefused("MEMORY.md changed since the preview (Claude Code may have written to it). Nothing was saved; preview again.", "changed")
    _no_links(mem)
    if writes.file_sha(md) != d["md_sha"]:
        raise changed

    tdir = writes.new_trash_dir()
    made: list[Path] = []
    written = False
    try:
        if d["md_sha"] is not None:
            writes.write_private(tdir / "MEMORY.md.before", md.read_bytes())  # backup first
        m = {
            "kind": KIND, "format": 1, "id": tdir.name, "state": "saving", "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "home": d["home"], "home_label": d["home_label"], "project": d["project"], "name": d["file"][:-3], "file": d["file"],
            "mem": d["mem"], "note_sha": writes.sha(d["note"].encode()), "md_sha_before": d["md_sha"], "md_sha_after": writes.sha(d["new"]),
        }  # fmt: skip
        for p in reversed([p for p in (mem, *mem.parents) if not p.exists()]):
            p.mkdir()
            made.append(p)
        m["made"] = [str(p) for p in made]
        writes.write_manifest(tdir, m)
        try:
            writes.create_new(note, d["note"].encode())
        except FileExistsError:
            raise writes.WriteRefused(f"A note named {d['file']} was just added there. Nothing was saved; preview again.", "changed") from None
        written = True
        if writes.file_sha(md) != d["md_sha"]:  # last check, right before the change
            raise changed
        if d["md_sha"] is None:
            writes.create_new(md, d["new"])
        else:
            writes.atomic_write(md, d["new"], was=d["md_sha"])
    except BaseException:  # nothing half-saved: our note, our folders and the backup go again
        if written:
            note.unlink(missing_ok=True)
        _remove_empty(made)
        shutil.rmtree(tdir, ignore_errors=True)
        raise
    m["state"] = "saved"
    with contextlib.suppress(OSError):  # both files are written, and undo accepts "saving" too
        writes.write_manifest(tdir, m)
    return {"undo_id": tdir.name, "name": m["name"]}


def _remove_empty(folders: list[Path]) -> None:
    for p in reversed(folders):
        try:
            p.rmdir()  # refuses a folder that holds anything
        except OSError:
            return


# --- undo ---------------------------------------------------------------------------------------


def _undo_plan(undo_id: str) -> tuple[Path, dict, bytes | None, bytes | None, bool]:
    """(trash folder, manifest, MEMORY.md now, MEMORY.md after the undo (None: no file), exact?)"""
    d = writes.trash_root() / undo_id if TRASH_ID.fullmatch(undo_id or "") else None
    m = writes.read_manifest(d) if d else None
    if not m or m.get("kind") != KIND or m.get("state") not in UNDOABLE:
        raise writes.NotFound("no such saved note")
    mem = memory_place.now(Path(m["mem"]), writes.made_at(m))
    _no_links(mem)
    if fs.is_symlink(mem / m["file"]) or writes.file_sha(mem / m["file"]) != m["note_sha"]:
        raise writes.WriteRefused("This note was changed, renamed or deleted since you saved it, so it can't be undone. You can delete it on the Memory page.", "changed")
    md = mem / "MEMORY.md"
    now = md.read_bytes() if md.is_file() else None
    if now is not None and writes.sha(now) == m["md_sha_after"]:
        if m["md_sha_before"] is None:
            return d, m, now, None, True
        before = (d / "MEMORY.md.before").read_bytes()
        if writes.sha(before) == m["md_sha_before"]:
            return d, m, now, before, True
    bom, lines = split(now)
    ours = lines_for(lines, m["file"])
    new = bom + b"".join(ln for i, ln in enumerate(lines) if i not in ours) if ours else now
    return d, m, now, new, False


def undo_preview(store: writes.ConfirmStore, undo_id: str) -> dict:
    _, m, now, new, exact = _undo_plan(undo_id)
    cid = store.issue(f"{KIND}-undo", {"undo_id": undo_id, "md_sha": writes.sha(now) if now is not None else None})
    return {"confirm_id": cid, "name": m["name"], "file": m["file"], "project": m["project"], "home_label": m["home_label"], "exact": exact, "diff": diff(now, new)}


@wsl.one_write
def undo_apply(store: writes.ConfirmStore, confirm_id: str) -> dict:
    c = store.take(confirm_id, f"{KIND}-undo")
    d, m, now, new, exact = _undo_plan(c["undo_id"])
    if (writes.sha(now) if now is not None else None) != c["md_sha"]:
        raise writes.WriteRefused("MEMORY.md changed since the undo preview. Preview again.", "changed")
    mem = memory_place.now(Path(m["mem"]), writes.made_at(m))
    md, note = mem / "MEMORY.md", mem / m["file"]
    mode = note.stat().st_mode & 0o777
    writes.move(note, d / m["file"])
    try:
        if now is not None and new != now:
            if not exact:
                writes.write_private(d / "MEMORY.md.undone", now)  # backup first
            if writes.file_sha(md) != c["md_sha"]:  # last check, right before the change
                raise writes.WriteRefused("MEMORY.md changed just now (Claude Code may have written to it). Nothing was undone; try again.", "changed")
            if new is None:
                writes.move(md, d / "MEMORY.md")  # we made it
            else:
                writes.atomic_write(md, new, was=c["md_sha"])
    except BaseException:  # back where it was, so Undo can be tried again
        with modes.putting_back():
            writes.move(d / m["file"], note)
            _set_mode(note, mode)
        raise
    if exact:
        _remove_empty([Path(p) for p in m["made"]])
    m["state"] = "undone"
    writes.write_manifest(d, m)
    return {"name": m["name"], "exact": exact}
