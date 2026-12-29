"""Delete a memory note (to wellkept's trash) and undo it.

Delete: preview (the note + every MEMORY.md line pointing to it, as a diff) -> apply: refuse if
MEMORY.md or the note changed since the preview; back up MEMORY.md; move the note to the trash;
check MEMORY.md once more (put the note back if it changed); rewrite MEMORY.md atomically.

Undo: if MEMORY.md is unchanged since the delete, restore both byte-for-byte. If Claude Code changed
it meanwhile, restore the note and put each line back after the line that preceded it (or at the
top / end), never duplicating a line that is there again, and show that as a new diff to confirm.

Files are addressed by note id (from the Memory screen) or trash id; never by a path from a client.
"""

import base64
import difflib
import re
import shutil
import time
from collections.abc import Callable
from pathlib import Path

from wellkept import index, modes, writes, wsl
from wellkept.features import memory_place
from wellkept.features.memory_manager import _id, front_matter, inside, where
from wellkept.homes import Home, big_drive
from wellkept.parse.claude_json import read_mcp
from wellkept.parse.common import no_passwords, read_text, safe_dir

BOM = b"\xef\xbb\xbf"
ENTRY = re.compile(rb"^\s*[-*]\s*\[[^\]]+\]\(([^)\s]+)\)")
TRASH_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")
VERSION = re.compile(rb'"version"\s*:\s*"(\d+\.\d+\.\d+)"')
OPEN_CHAT_SECONDS = 300
TESTED_VERSIONS = {"2.1.355", "2.1.358"}  # versions this was tried on


NotFound = writes.NotFound


def _set_mode(path: Path, mode: int) -> None:
    """After a rename. In WSL seen from Windows the move has done it, and `mode` came from Windows, which can't know."""
    if not wsl.distro_of(path):
        modes.give({path: mode})


# --- finding things -----------------------------------------------------------------------------


def locate(homes: list[Home], note_id: str) -> dict | None:
    """The real note file behind a Memory-screen note id (no symlinks, nothing outside its folder)."""
    if known := where(homes, note_id):  # the last full read says where; the disk is checked again
        h, p, place = known
        if _usable(place) and inside(place.mem, p):
            return _found(h, p, place)
    for h in homes:
        if not note_id.startswith(f"{h.id}:note:"):
            continue
        wsl.check(h.root)
        for place in memory_place.places(h, read_mcp(h.claude_json)[1]):
            if not _usable(place):
                continue
            for p in safe_dir(place.mem):
                if (
                    p.suffix == ".md"
                    and p.name != "MEMORY.md"
                    and f"{h.id}:note:{_id(h.id, place.name, p.name)}" == note_id
                ):
                    return _found(h, p, place) if inside(place.mem, p) else None
    return None


def _usable(place: memory_place.Place) -> bool:
    mem = place.mem
    wsl.check(mem)
    return not mem.parent.is_symlink() and mem.is_dir() and not mem.is_symlink()


def _found(h: Home, p: Path, place: memory_place.Place) -> dict:
    fm, _ = front_matter(read_text(p) or "")
    return {
        "home": h,
        "mem": p.parent.resolve(),
        "chats": place.chats,
        "file": p.name,
        "name": no_passwords((fm or {}).get("name") or p.stem),
        "project": place.project or place.name,
    }


Running = Callable[[Home], tuple[list, bool]]  # live.Live.running


def in_project(project: str, cwd: str | None) -> bool:
    tidy = lambda p: big_drive(p).replace("\\", "/").rstrip("/") + "/"
    return bool(cwd) and tidy(cwd).startswith(tidy(project))


def chat_open(h: Home, project: str, chats: Path, running: Running) -> str | None:
    """"open": the process of a chat in this project runs. "maybe": that can't be checked, but one was used
    just now. A fresh transcript alone isn't enough: a chat that has ended leaves one too."""
    found, sure = running(h)
    if any(in_project(project, s.cwd) or (s.session_id and (chats / f"{s.session_id}.jsonl").is_file()) for s in found):
        return "open"
    return "maybe" if not sure and _used_just_now(chats) else None


def _used_just_now(chats: Path) -> bool:
    cutoff = time.time() - OPEN_CHAT_SECONDS
    for t in safe_dir(chats):
        try:
            if t.suffix == ".jsonl" and t.is_file() and t.stat().st_mtime > cutoff:
                return True
        except OSError:
            continue
    return False


def home_version(h: Home) -> str | None:
    """The Claude Code version in the newest transcript of this home (the one in use now)."""
    newest = index.newest(h)
    if newest is None:
        return None
    try:
        with newest.open("rb", buffering=0) as f:  # few, whole reads: slow from Windows into WSL
            size = f.seek(0, 2)
            for tail in (32_768, 262_144):  # nearly every line names it, but one line can be long
                f.seek(max(0, size - tail))
                if found := VERSION.findall(f.read(tail)):
                    break
    except OSError:
        return None
    return found[-1].decode() if found else None


def warnings_for(h: Home, project: str, chats: Path, running: Running) -> list[dict]:
    out = []
    if how := chat_open(h, project, chats, running):
        out.append(
            {
                "code": "chat_open",
                "text": ("A Claude Code chat is open in this project. " if how == "open" else
                "A Claude Code chat may be open in this project: one of its chats changed in the last 5 minutes. ") + "If it writes MEMORY.md at the same moment, that write could be lost.",
            }
        )
    v = home_version(h)
    if v not in TESTED_VERSIONS:
        out.append(
            {
                "code": "untested_version",
                "text": f"wellkept tested deletes with Claude Code {', '.join(sorted(TESTED_VERSIONS))}; "
                f"{h.label} uses {v or 'a version it could not tell'}. A backup is kept either way.",
            }
        )
    return out


# --- bytes ---------------------------------------------------------------------------------------


def split(data: bytes | None) -> tuple[bytes, list[bytes]]:
    data = data or b""
    bom = BOM if data.startswith(BOM) else b""
    return bom, data[len(bom) :].splitlines(keepends=True)


def lines_for(lines: list[bytes], file: str) -> list[int]:
    return [
        i
        for i, ln in enumerate(lines)
        if (m := ENTRY.match(ln))
        and m.group(1).decode(errors="replace").removeprefix("./") == file
    ]


def diff(old: bytes | None, new: bytes | None) -> list[str]:
    """What a save changes, for the confirm window. What can't be seen in it is said in a last line, @@ words @@."""
    raw_a, raw_b = split(old)[1], split(new)[1]
    a = [ln.decode("utf-8", errors="replace").rstrip("\r\n") for ln in raw_a]
    b = [ln.decode("utf-8", errors="replace").rstrip("\r\n") for ln in raw_b]
    shown = {}
    for lines in (a, b):  # hidden in the whole text, because a private key has many lines
        shown.update((x, y) for x, y in zip(lines, no_passwords("\n".join(lines)).split("\n")) if x != y)
    return [
        ln[:1] + shown.get(ln[1:], ln[1:])
        for ln in list(difflib.unified_diff(a, b, n=2, lineterm=""))[2:]  # without its two file names
    ] + _unseen(a, b, raw_a, raw_b)


def _unseen(a: list[str], b: list[str], raw_a: list[bytes], raw_b: list[bytes]) -> list[str]:
    style = "(Windows or Linux style)"
    if a == b:
        if raw_a == raw_b:
            return []
        only_last = raw_a[:-1] == raw_b[:-1] and not (raw_a[-1].endswith(b"\n") and raw_b[-1].endswith(b"\n"))
        return ["@@ Only the line break at the end of the file changes. @@" if only_last else f"@@ Only line endings change {style}. @@"]
    same = (
        (raw_a[m.a + k], raw_b[m.b + k])
        for m in difflib.SequenceMatcher(None, a, b).get_matching_blocks()
        for k in range(m.size)
    )
    changed = any(x != y and x.endswith(b"\n") and y.endswith(b"\n") for x, y in same)
    return [f"@@ Line endings change too {style}. @@"] if changed else []


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _unb64(s: str) -> bytes:
    return base64.b64decode(s)


def reinsert(current: bytes | None, removed: list[dict]) -> tuple[bytes, list[str]]:
    """Put removed lines back into a MEMORY.md that changed since the delete. Each goes after the
    line that preceded it (old spot), else to the top (it was first) or the end. A line that is
    there again is not added twice."""
    bom, lines = split(current)
    nl = b"\r\n" if current and b"\r\n" in current else b"\n"
    placed = []
    for r in sorted(removed, key=lambda r: r["index"]):
        line = _unb64(r["line"])
        bare = line.rstrip(b"\r\n")
        if any(ln.rstrip(b"\r\n") == bare for ln in lines):
            placed.append("already there")
            continue
        if not line.endswith((b"\n", b"\r")):
            line += nl
        if r["anchor"] is None:
            pos, where = 0, "top"
        else:
            anchor = _unb64(r["anchor"]).rstrip(b"\r\n")
            hit = next(
                (j for j, ln in enumerate(lines) if ln.rstrip(b"\r\n") == anchor), None
            )
            pos, where = (
                (hit + 1, "old spot") if hit is not None else (len(lines), "end")
            )
        if pos == len(lines) and lines and not lines[-1].endswith((b"\n", b"\r")):
            lines[-1] += nl
        lines.insert(pos, line)
        placed.append(where)
    return bom + b"".join(lines), placed


def _exact(after: bytes | None, removed: list[dict]) -> bytes:
    bom, lines = split(after)
    for r in sorted(removed, key=lambda r: r["index"]):
        lines.insert(r["index"], _unb64(r["line"]))
    return bom + b"".join(lines)


# --- delete --------------------------------------------------------------------------------------


def preview_delete(homes: list[Home], note_id: str, store: writes.ConfirmStore, running: Running = lambda h: ([], False)) -> dict:
    loc = locate(homes, note_id)
    if loc is None:
        raise NotFound("no such note")
    mem, file = loc["mem"], loc["file"]
    md_path = mem / "MEMORY.md"
    if md_path.is_symlink():
        raise writes.WriteRefused("MEMORY.md in that folder is a link to another file; wellkept won't edit it.", "symlink")
    md = md_path.read_bytes() if md_path.is_file() else None
    bom, lines = split(md)
    remove = lines_for(lines, file)
    new = (
        bom + b"".join(ln for i, ln in enumerate(lines) if i not in remove)
        if md is not None
        else None
    )
    warns = warnings_for(loc["home"], loc["project"], loc["chats"], running)
    cid = store.issue(
        "memory-delete",
        {
            "home": loc["home"].id,
            "home_label": loc["home"].label,
            "project": loc["project"],
            "name": loc["name"],
            "mem": str(mem),
            "file": file,
            "md_sha": writes.file_sha(md_path),
            "note_sha": writes.file_sha(mem / file),
            "remove": remove,
            "warnings": [w["code"] for w in warns],
        },
    )
    return {
        "confirm_id": cid,
        "note": {
            "name": loc["name"],
            "file": file,
            "project": loc["project"],
            "home": loc["home"].id,
            "home_label": loc["home"].label,
        },
        "diff": diff(md, new) if md is not None else [],
        "lines": [i + 1 for i in remove],
        "index_exists": md is not None,
        "warnings": warns,
    }


@wsl.one_write
def apply_delete(
    store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str]
) -> dict:
    d = store.take(confirm_id, "memory-delete")
    if set(d["warnings"]) - set(acknowledged):
        raise writes.WriteRefused(
            "Confirm the warnings first. Preview again.", "needs-ack"
        )
    mem = Path(d["mem"])
    md_path, note_path = mem / "MEMORY.md", mem / d["file"]
    if writes.file_sha(md_path) != d["md_sha"]:
        raise writes.WriteRefused(
            "MEMORY.md changed since the preview (Claude Code may have written to it). Preview again.",
            "changed",
        )
    if writes.file_sha(note_path) != d["note_sha"] or note_path.is_symlink():
        raise writes.WriteRefused(
            "The note changed since the preview. Preview again.", "changed"
        )

    md = md_path.read_bytes() if d["md_sha"] else None
    bom, lines = split(md)
    remove = d["remove"]
    removed = [
        {
            "index": i,
            "line": _b64(lines[i]),
            "anchor": _b64(lines[i - 1]) if i > 0 else None,
        }
        for i in remove
    ]
    new = (
        bom + b"".join(ln for i, ln in enumerate(lines) if i not in remove)
        if md is not None
        else None
    )

    tdir = writes.new_trash_dir()
    manifest = {
        "kind": "memory-delete",
        "format": 1,
        "id": tdir.name,
        "deleted_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "deleted_ns": time.time_ns(),  # exact order for the Recently deleted list
        "home": d["home"],
        "home_label": d["home_label"],
        "project": d["project"],
        "name": d["name"],
        "file": d["file"],
        "mem": d["mem"],
        "note_sha": d["note_sha"],
        "note_mode": note_path.stat().st_mode & 0o777,  # put back on undo
        "md_sha_before": d["md_sha"],
        "md_sha_after": writes.sha(new) if new is not None else None,
        "removed": removed,
        "state": "moving",
    }
    if md is not None:
        writes.write_private(tdir / "MEMORY.md.before", md)  # backup first
    writes.write_manifest(tdir, manifest)
    try:
        manifest["move"] = writes.move(note_path, tdir / d["file"])
    except BaseException:
        shutil.rmtree(tdir, ignore_errors=True)  # the move failed, so the note is still in place
        raise
    # From here the note is only in the trash: every failure must put it back, never drop the folder with it.
    _set_mode(tdir / d["file"], 0o600)  # the trash is private, like the rest of ~/.wellkept

    def put_back(message: str) -> writes.WriteRefused:
        with modes.putting_back():
            writes.move(tdir / d["file"], note_path)
            _set_mode(note_path, manifest["note_mode"])
        shutil.rmtree(tdir, ignore_errors=True)
        return writes.WriteRefused(message, "changed")

    changed = "MEMORY.md changed during the delete. The note was put back; preview again."
    if writes.file_sha(md_path) != d["md_sha"]:
        raise put_back(changed)
    if new is not None and remove:
        try:
            writes.atomic_write(md_path, new, was=d["md_sha"])
        except writes.Changed:
            raise put_back(changed) from None
        except OSError:
            raise put_back("wellkept couldn't rewrite MEMORY.md (is it open or locked?). The note was put back; nothing changed.") from None
    manifest["state"] = "deleted"
    writes.write_manifest(tdir, manifest)
    return {"trash_id": tdir.name, "name": d["name"], "lines_removed": len(remove)}


# --- trash and undo -------------------------------------------------------------------------------


def _trash_dir(trash_id: str) -> Path:
    if not TRASH_ID.fullmatch(trash_id or ""):
        raise NotFound("no such deleted note")
    d = writes.trash_root() / trash_id
    m = writes.read_manifest(d)
    if not m or m.get("kind") != "memory-delete" or m.get("state") != "deleted":
        raise NotFound("no such deleted note")
    return d


def list_trash() -> list[dict]:
    out = []
    for d in safe_dir(writes.trash_root()):
        m = writes.read_manifest(d)
        if (
            TRASH_ID.fullmatch(d.name)
            and m
            and m.get("kind") == "memory-delete"
            and m.get("state") == "deleted"
        ):
            out.append(
                (m.get("deleted_ns", 0), {
                    k: m[k]
                    for k in (
                        "id",
                        "name",
                        "file",
                        "project",
                        "home",
                        "home_label",
                        "deleted_at",
                    )
                })
            )
    return [x for _, x in sorted(out, key=lambda p: p[0], reverse=True)]


def _undo_plan(d: Path, m: dict) -> tuple[bytes | None, bytes | None, bool, list[str]]:
    """(current MEMORY.md, MEMORY.md after undo, exact?, where each line goes)."""
    mem = memory_place.now(Path(m["mem"]), writes.made_at(m))
    md_path, note_path = mem / "MEMORY.md", mem / m["file"]
    wsl.check(mem)
    if not mem.is_dir():
        raise writes.WriteRefused(f"This project's memory folder isn't there now ({mem}). If it is in a repo, that may be on another git branch.", "folder-gone")
    if md_path.is_symlink():
        raise writes.WriteRefused("MEMORY.md in that folder is a link to another file; wellkept won't edit it.", "symlink")
    if note_path.exists() or note_path.is_symlink():
        raise writes.WriteRefused(
            f"A note named {m['file']} exists again in that folder. Rename or delete it first.",
            "exists",
        )
    if writes.file_sha(d / m["file"]) != m["note_sha"]:
        raise writes.WriteRefused(
            "The copy in wellkept's trash changed, so it can't be trusted.", "tampered"
        )
    current = md_path.read_bytes() if md_path.is_file() else None
    if not m["removed"]:
        return current, current, True, []
    if m["md_sha_after"] is not None and writes.file_sha(md_path) == m["md_sha_after"]:
        return (
            current,
            _exact(current, m["removed"]),
            True,
            ["old spot"] * len(m["removed"]),
        )
    new, placed = reinsert(current, m["removed"])
    return current, new, False, placed


def preview_undo(store: writes.ConfirmStore, trash_id: str) -> dict:
    d = _trash_dir(trash_id)
    m = writes.read_manifest(d)
    current, new, exact, placed = _undo_plan(d, m)
    cid = store.issue(
        "memory-undo",
        {
            "trash_id": trash_id,
            "md_sha": writes.sha(current) if current is not None else None,
        },
    )
    return {
        "confirm_id": cid,
        "note": {k: m[k] for k in ("name", "file", "project", "home", "home_label")},
        "exact": exact,
        "placed": placed,
        "diff": diff(current, new) if new != current else [],
    }


@wsl.one_write
def apply_undo(store: writes.ConfirmStore, confirm_id: str) -> dict:
    data = store.take(confirm_id, "memory-undo")
    d = _trash_dir(data["trash_id"])
    m = writes.read_manifest(d)
    mem = memory_place.now(Path(m["mem"]), writes.made_at(m))
    md_path = mem / "MEMORY.md"
    if writes.file_sha(md_path) != data["md_sha"]:
        raise writes.WriteRefused(
            "MEMORY.md changed since the undo preview. Preview again.", "changed"
        )
    current, new, exact, _ = _undo_plan(d, m)
    writes.move(d / m["file"], mem / m["file"])
    _set_mode(mem / m["file"], m.get("note_mode", 0o644))
    if writes.file_sha(md_path) != data["md_sha"]:
        with modes.putting_back():
            writes.move(mem / m["file"], d / m["file"])
        raise writes.WriteRefused(
            "MEMORY.md changed during the undo. Nothing was restored; preview again.",
            "changed",
        )
    if new is not None and new != current:
        try:
            writes.atomic_write(md_path, new, was=data["md_sha"])
        except BaseException:  # back to the trash, so Undo can be tried again
            with modes.putting_back():
                writes.move(mem / m["file"], d / m["file"])
            _set_mode(d / m["file"], 0o600)
            raise
    shutil.rmtree(d)
    return {"name": m["name"], "exact": exact}
