"""Delete the user's own skills, agents and commands: move them to wellkept's trash, undo moves
them back. A skill is its whole folder (SKILL.md plus any scripts); an agent or command is one file.

Measured with Claude Code 2.1.356: moved out, the next chat no longer sends them and nothing
recreates them; moved back, byte-identical, and the next chat sees them again.
Items synced from claude.ai or shipped by a plugin are never deleted here (their source would
bring them back); nor is anything else in the inventory.
"""

import errno
import hashlib
import os
import shutil
import time
from pathlib import Path

from wellkept import modes, writes, wsl
from wellkept.features import global_edit, inventory, memory_delete
from wellkept.features.memory_delete import TRASH_ID
from wellkept.homes import Home
from wellkept.writes import NotFound

KIND = "item-delete"
DELETE_KINDS = {"skill", "agent", "command"}
TESTED_VERSIONS = {"2.1.356"}  # Claude Code versions this was tried on
MAX_FILES = 2000
MAX_BYTES = 100_000_000


def _target(homes: list[Home], item_id: str) -> tuple[dict, Home, Path]:
    """The item, its home, and what a delete moves (a skill's folder, else the file). Found by the
    server from the id; refuses kinds and owners wellkept never deletes."""
    it = inventory.find(homes, item_id)
    if it is None or it["kind"] not in DELETE_KINDS:
        raise NotFound("no such item")
    path, h = inventory.editable(
        homes, item_id
    )  # own files only (not synced, not from a plugin)
    src = path.parent if it["kind"] == "skill" else path
    wsl.check(src)
    if src.is_symlink():
        raise writes.WriteRefused(
            "This is a link to another place; delete it there instead.", "link"
        )
    return it, h, src


def state(src: Path, what: str = "skill", limit: bool = True) -> tuple[str, int, int]:
    """(hash of every path and file's bytes, files, bytes). Refuses links inside, and huge folders (`limit`)."""
    h = hashlib.sha256()
    files = size = 0
    if src.is_file():
        one = hashlib.sha256(b".\0")
        with src.open("rb") as f:
            while data := f.read(1 << 20):  # a chat can be hundreds of MB
                one.update(data)
                size += len(data)
        return one.hexdigest(), 1, size
    for root, dirs, names in os.walk(src, followlinks=False):
        dirs.sort()
        for n in sorted(dirs + names):
            p = Path(root) / n
            rel = p.relative_to(src).as_posix()
            if p.is_symlink():
                raise writes.WriteRefused(
                    f"{rel} inside this {what} is a link; wellkept won't move it. Move or delete it by hand.",
                    "link",
                )
            if p.is_dir():
                h.update(b"d" + rel.encode() + b"\0")
                continue
            with p.open("rb") as f:
                data = hashlib.file_digest(f, "sha256").digest()
                files, size = files + 1, size + f.tell()
            if limit and (files > MAX_FILES or size > MAX_BYTES):
                raise writes.WriteRefused(
                    f"This {what}'s folder is very large; do it by hand.", "too-big"
                )
            h.update(b"f" + rel.encode() + b"\0" + data)
    return h.hexdigest(), files, size


def _put_back(src: Path, copy: Path, want: str) -> None:
    """Removing the original stopped halfway (a file another program has open): the copy is now the only
    full one. Give back what's missing and drop the copy only when the original is whole again."""
    try:
        if copy.is_dir():
            for p in sorted(copy.rglob("*")):
                back = src / p.relative_to(copy)
                if p.is_dir():
                    back.mkdir(parents=True, exist_ok=True)
                elif not back.exists():
                    back.parent.mkdir(parents=True, exist_ok=True)
                    modes.copy_file(p, back)
        whole = state(src, limit=False)[0] == want
    except OSError:
        whole = False
    if not whole:
        raise writes.WriteRefused(
            f"A file in it is open in another program, and wellkept couldn't put everything back. The full copy is in {copy}.",
            "in-use-partly",
        )
    shutil.rmtree(copy) if copy.is_dir() else copy.unlink()
    raise writes.WriteRefused(writes.IN_USE, "in-use")


def _move(src: Path, dst: Path, want: str | None = None) -> None:
    """Move a file or folder; across filesystems copy, check the copy, then remove the original. `want`: its hash, when known."""
    if dst.exists() or dst.is_symlink():
        raise writes.WriteRefused(
            f"{dst.name} already exists where it would go.", "exists"
        )
    try:
        os.rename(src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    want = want or state(src, limit=False)[0]
    try:
        modes.copy_tree(src, dst) if src.is_dir() else modes.copy_file(src, dst)
    except BaseException:
        shutil.rmtree(dst, ignore_errors=True) if dst.is_dir() else dst.unlink(missing_ok=True)
        raise
    if state(dst, limit=False)[0] != want:
        shutil.rmtree(dst) if dst.is_dir() else dst.unlink()
        raise writes.WriteRefused(
            "Copy check failed; nothing was moved.", "copy-failed"
        )
    try:
        shutil.rmtree(src) if src.is_dir() else src.unlink()
    except OSError:
        with modes.putting_back():
            _put_back(src, dst, want)


def _warnings(h: Home) -> list[dict]:
    v = memory_delete.home_version(h)
    if v in TESTED_VERSIONS:
        return []
    return [
        {
            "code": "untested_version",
            "text": f"wellkept tested deletes with Claude Code {', '.join(sorted(TESTED_VERSIONS))}; "
            f"{h.label} uses {v or 'a version it could not tell'}. It stays in wellkept's trash either way.",
        }
    ]


def preview(homes: list[Home], item_id: str, store: writes.ConfirmStore) -> dict:
    it, h, src = _target(homes, item_id)
    sha, files, size = state(src)
    warnings = _warnings(h)
    cid = store.issue(
        KIND, {"item": item_id, "sha": sha, "warnings": [w["code"] for w in warnings]}
    )
    return {
        "confirm_id": cid,
        "name": it["name"],
        "kind": it["kind"],
        "what": src.name + ("/" if src.is_dir() else ""),
        "files": files,
        "bytes": size,
        "home_label": h.label,
        "reach": global_edit.reach(homes, item_id),
        "warnings": warnings,
    }


@wsl.one_write
def apply(
    homes: list[Home],
    store: writes.ConfirmStore,
    confirm_id: str,
    acknowledged: list[str],
) -> dict:
    d = store.take(confirm_id, KIND)
    if set(d["warnings"]) - set(acknowledged):
        raise writes.WriteRefused(
            "Confirm the warnings first. Preview again.", "needs-ack"
        )
    it, h, src = _target(homes, d["item"])
    if state(src)[0] != d["sha"]:
        raise writes.WriteRefused(
            "It changed since the preview (Claude Code may have written to it). Nothing was deleted; preview again.",
            "changed",
        )
    tdir = writes.new_trash_dir()
    manifest = {
        "kind": KIND,
        "format": 1,
        "id": tdir.name,
        "deleted_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "home": h.id,
        "home_label": h.label,
        "item_kind": it["kind"],
        "name": it["name"],
        "path": str(
            src
        ),  # where undo puts it back (written by the server, never from the page)
        "entry": src.name,
        "sha": d["sha"],
        "state": "moving",
    }
    writes.write_manifest(tdir, manifest)
    try:
        _move(src, tdir / src.name, d["sha"])
    except BaseException:
        if not (tdir / src.name).exists():
            shutil.rmtree(tdir, ignore_errors=True)  # nothing moved
        raise
    if (
        state(tdir / src.name)[0] != d["sha"]
    ):  # changed in the last instant: put it back
        with modes.putting_back():
            _move(tdir / src.name, src, state(tdir / src.name)[0])
        shutil.rmtree(tdir, ignore_errors=True)
        raise writes.WriteRefused(
            "It changed during the delete. It was put back; preview again.", "changed"
        )
    manifest["state"] = "deleted"
    writes.write_manifest(tdir, manifest)
    return {"trash_id": tdir.name, "name": it["name"]}


def _trash(trash_id: str) -> tuple[Path, dict]:
    if not TRASH_ID.fullmatch(trash_id or ""):
        raise NotFound("no such deleted item")
    d = writes.trash_root() / trash_id
    m = writes.read_manifest(d)
    if not m or m.get("kind") != KIND or m.get("state") != "deleted":
        raise NotFound("no such deleted item")
    return d, m


def _undo_check(trash_id: str) -> tuple[Path, dict, Path]:
    d, m = _trash(trash_id)
    dest = Path(m["path"])
    wsl.check(dest)
    if dest.exists() or dest.is_symlink():
        raise writes.WriteRefused(
            f"Something named {dest.name} is there again, so undo would overwrite it. Rename or delete that first.",
            "exists",
        )
    if not dest.parent.is_dir():
        raise writes.WriteRefused(
            "The folder it lived in is gone, so there's nowhere to put it back.", "gone"
        )
    return d, m, dest


def undo_preview(store: writes.ConfirmStore, trash_id: str) -> dict:
    _, m, _ = _undo_check(trash_id)
    cid = store.issue(KIND + "-undo", {"trash_id": trash_id})
    return {
        "confirm_id": cid,
        "name": m["name"],
        "kind": m["item_kind"],
        "what": m["entry"],
        "home_label": m["home_label"],
    }


@wsl.one_write
def undo_apply(store: writes.ConfirmStore, confirm_id: str) -> dict:
    data = store.take(confirm_id, KIND + "-undo")
    d, m, dest = _undo_check(data["trash_id"])
    _move(d / m["entry"], dest, m["sha"])
    shutil.rmtree(d)
    return {"name": m["name"]}
