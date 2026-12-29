""""Keep forever": wellkept's own copy of a pinned chat, and Restore.

~/.wellkept/archive/<chat>/  manifest.json, files/ (the chat + its subagents and tool results),
older/ (a copy the chat no longer continues), restored.json (what the last Restore wrote).

Measured with Claude Code 2.1.357:
- The original is only ever read. Copies are taken while a chat may be in use, so a chat is copied up
  to its last whole line.
- A refresh adds and updates, never removes: Claude Code deletes old tool results from chats it keeps.
- A restored file gets today's date; with its old date the next cleanup deletes it again.
- Private: folders 700, files 600, applied again on every copy (files under /mnt/c show as 777).
"""

import hashlib
import json
import os
import secrets
import shutil
import threading
import time
import traceback
from pathlib import Path

from wellkept import modes, runfile, writes, wsl
from wellkept.features import pins
from wellkept.features.memory_delete import OPEN_CHAT_SECONDS, TRASH_ID, home_version
from wellkept.features.sessions import folder_gone, resume_command
from wellkept.homes import Home
from wellkept.parse.common import NEVER_OPEN, chat_line
from wellkept.writes import NotFound, WriteRefused

TESTED_VERSIONS = {"2.1.354", "2.1.357"}  # restore tested on Windows (2.1.354) and WSL (2.1.357)
CHUNK = 1 << 20
_lock = threading.RLock()  # one copy, restore or removal at a time


# --- files -------------------------------------------------------------------------------------


def _files(chat: Path) -> dict[str, Path]:
    """{name inside the archive: file} for a chat and everything in its own folder. Links, and files
    we may not look at, are skipped."""
    def real(p: Path) -> bool:
        try:
            return not p.is_symlink() and p.is_file()
        except OSError:
            return False

    wsl.check(chat)
    out = {chat.name: chat} if real(chat) else {}
    side = chat.with_suffix("")
    if side.is_symlink():
        return out
    for d, _, names in os.walk(side, followlinks=False):
        for n in names:
            p = Path(d) / n
            if real(p) and n not in NEVER_OPEN:
                out[p.relative_to(chat.parent).as_posix()] = p
    return out


def _private_dir(d: Path) -> None:
    d.mkdir(mode=0o700, parents=True, exist_ok=True)


def _make_private(top: Path) -> None:
    os.chmod(top, 0o700)
    for d, dirs, names in os.walk(top):
        for n in dirs:
            os.chmod(os.path.join(d, n), 0o700)
        for n in names:
            os.chmod(os.path.join(d, n), 0o600)


def _whole_lines(f, size: int) -> int:
    """How much of a JSONL file is whole lines. A last line without a newline counts if it's whole JSON."""
    end = size
    tail = b""
    while end > 0:
        start = max(0, end - CHUNK)
        f.seek(start)
        tail = f.read(end - start) + tail
        cut = tail.rfind(b"\n")
        if cut >= 0 or start == 0:
            rest = tail[cut + 1 :]
            try:
                chat_line(rest)
                return size
            except ValueError:
                return size - len(rest)
        end = start
    return size


def _copy(src: Path, dst: Path, older: Path, before_replace) -> dict | None:
    """Copy one file into the archive; the last good copy stays until the new one is complete, and is
    moved to older/ if the new one doesn't continue it. before_replace(sha) runs just before the new
    copy takes its place. None: the file was emptied, so the good copy stays.
    The size and time recorded are from *before* the copy, so a change during it is seen next time."""
    st = src.stat()
    _private_dir(dst.parent)
    tmp = older.parent / "partial"
    jsonl = src.suffix == ".jsonl"
    sha, kept, continues = hashlib.sha256(), 0, True
    old = dst.open("rb") if dst.is_file() else None
    aside = None
    tmp.unlink(missing_ok=True)
    try:
        with src.open("rb") as f, os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as out:
            left = os.fstat(f.fileno()).st_size
            if jsonl:
                left = _whole_lines(f, left)
                f.seek(0)
            while left > 0 and (block := f.read(min(CHUNK, left))):
                left -= len(block)
                if old:
                    was = old.read(len(block))
                    continues = continues and block.startswith(was)
                out.write(block)
                sha.update(block)
                kept += len(block)
            if old and old.read(1):
                continues = False  # shorter than what we have
            out.flush()
            os.fsync(out.fileno())
        if old:
            old.close()
        if not continues:
            if kept == 0:
                return None
            _private_dir(older)
            aside = older / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}-{dst.name}"
            shutil.copyfile(dst, aside)
        before_replace(sha.hexdigest())
        try:
            os.replace(tmp, dst)
        except OSError:
            if aside:
                aside.unlink(missing_ok=True)  # dst is still the good copy
            raise
    finally:
        if old:
            old.close()
        tmp.unlink(missing_ok=True)
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "bytes": kept, "sha": sha.hexdigest()}


def manifest(cid: str) -> dict | None:
    m = writes.read_manifest(pins.archive_dir(cid))
    ok = isinstance(m, dict) and m.get("format") == 1 and isinstance(m.get("files"), dict) and m.get("name") in m["files"]
    return m if ok else None


def _changed(m: dict, src: dict[str, Path]) -> list[str]:
    out = []
    for rel, p in src.items():
        try:
            st = p.stat()
        except OSError:
            continue
        was = m["files"].get(rel)
        if not was or (was["size"], was["mtime_ns"]) != (st.st_size, st.st_mtime_ns):
            out.append(rel)
    return out


def _size(m: dict) -> int:
    return sum(f["bytes"] for f in m["files"].values())


def _older(cid: str) -> dict:
    """Earlier versions a chat stopped continuing. Restore doesn't use them, so the page names them."""
    d = pins.archive_dir(cid) / "older"
    try:
        n = len(os.listdir(d))
    except OSError:
        n = 0
    return {"older": n, "older_folder": f"archive/{d.parent.name}/older" if n else None}


def _save(cid: str, h: Home, chat: Path, info: dict) -> int:
    """Bring the copy of one chat up to date. Returns how many of its files couldn't be copied.

    The manifest is written before and after each file is replaced, so stopping at any point leaves a
    copy Restore accepts: until the second write the entry says both what was there and what's `next`."""
    d = pins.archive_dir(cid)
    src = _files(chat)
    if chat.name not in src:
        return 0  # deleted or unreadable: the copy stays as it is
    m = manifest(cid) or {"format": 1, "files": {}}
    known = {
        "id": cid, "home": h.id, "home_label": h.label, "home_windows": h.windows, "folder": chat.parent.name, "name": chat.name,
        "title": info["title"] if info["title"] != "Untitled chat" else m.get("title") or "Untitled chat",
        "cwd": info["cwd"] or (m.get("cwd") if m.get("cwd") != chat.parent.name else None),
    }
    todo = _changed(m, src)  # the chat itself is first
    if not todo and known.items() <= m.items():
        return 0
    m.update(known)
    _private_dir(d)

    def save() -> None:
        writes.atomic_write(d / "manifest.json", json.dumps(m, indent=1).encode())

    failed = 0
    try:
        for rel in todo:
            was = m["files"].get(rel)

            def about_to(sha: str) -> None:
                if was:
                    m["files"][rel] = {**was, "next": sha}
                    save()

            try:
                got = _copy(src[rel], d / "files" / rel, d / "older", about_to)
            except FileNotFoundError:
                if rel == chat.name:
                    raise
                continue  # a tool result Claude Code just removed: keep what we have
            except OSError:
                if rel == chat.name:
                    raise
                traceback.print_exc()
                failed += 1  # tried again next time
                continue
            if got:
                m["files"][rel] = got
                m["copied_at"] = time.time()
                if was:
                    save()
        save()
    finally:
        _make_private(d.parent)
    return failed


def refresh(homes: list[Home], db: Path) -> None:
    """Update the copy of every kept chat that changed. One failing chat never stops the others."""
    for cid, pin in (pins.read() or {}).items():
        if not pin.get("keep"):
            continue
        try:
            with _lock:
                got = pins.find(homes, db, cid)
                # Checked again under the lock: "stop keeping" may have run meanwhile.
                if got and (pins.read() or {}).get(cid, {}).get("keep"):
                    _save(cid, *got)
        except wsl.Stopped:
            pass  # the copy waits until it runs again
        except (OSError, ValueError):
            traceback.print_exc()  # ~/.wellkept/log.txt; the page shows the copy is behind


# --- keep and stop keeping ---------------------------------------------------------------------


def keep_preview(homes: list[Home], db: Path, cid: str, store: writes.ConfirmStore) -> dict:
    got = pins.find(homes, db, cid)
    if got is None:
        raise NotFound("no such chat")
    sizes = [p.stat().st_size for p in _files(got[1]).values()]
    root = runfile.home()
    free = shutil.disk_usage(root if root.is_dir() else root.parent).free
    if free < sum(sizes) * 2:  # an update writes the new copy before the old one goes
        raise WriteRefused("There isn't enough free disk space to keep a copy of this chat.", "no-space")
    return {"confirm_id": store.issue("keep", {"id": cid}), "title": got[2]["title"], "home_label": got[0].label, "bytes": sum(sizes), "files": len(sizes)}


def keep_apply(homes: list[Home], db: Path, store: writes.ConfirmStore, confirm_id: str) -> dict:
    cid = store.take(confirm_id, "keep")["id"]
    with _lock:
        got = pins.find(homes, db, cid)
        if got is None:
            raise NotFound("no such chat")
        try:
            skipped = _save(cid, *got)
        except OSError:
            traceback.print_exc()
            skipped = 0
        if manifest(cid) is None:
            raise WriteRefused("The chat couldn't be copied. Nothing changed; try again.", "copy-failed")
        pins.change(lambda p: p.update({cid: {**pins.new(*got), "keep": True}}))
    return {"title": got[2]["title"], "skipped": skipped}


def _kept(cid: str) -> dict:
    m = manifest(cid) if (pins.read() or {}).get(cid, {}).get("keep") else None
    if m is None:
        raise NotFound("no such kept chat")
    return m


def unkeep_preview(homes: list[Home], cid: str, store: writes.ConfirmStore) -> dict:
    m = _kept(cid)
    h = next((h for h in homes if h.id == m["home"]), None)
    if h:
        wsl.check(h.root)  # without looking, this may be the only copy
    there = h is not None and (h.config_dir / "projects" / m["folder"] / m["name"]).is_file()
    return {"confirm_id": store.issue("unkeep", {"id": cid}), "title": m["title"], "bytes": _size(m), "only_copy": not there}


def unkeep_apply(store: writes.ConfirmStore, confirm_id: str) -> dict:
    cid = store.take(confirm_id, "unkeep")["id"]
    with _lock:
        m = _kept(cid)
        tdir = writes.new_trash_dir()
        pin = pins.read()[cid]
        writes.write_manifest(tdir, {"kind": "archive", "format": 1, "id": tdir.name, "deleted_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "chat": cid, "pin": pin})
        os.rename(pins.archive_dir(cid), tdir / "archive")  # both under ~/.wellkept
        try:
            pins.change(lambda p: p.pop(cid, None))
        except BaseException:
            os.rename(tdir / "archive", pins.archive_dir(cid))
            shutil.rmtree(tdir, ignore_errors=True)
            raise
    return {"trash_id": tdir.name, "title": m["title"]}


def unkeep_undo(trash_id: str) -> dict:
    tdir = writes.trash_root() / trash_id if TRASH_ID.fullmatch(trash_id or "") else None
    t = writes.read_manifest(tdir) if tdir else None
    if not t or t.get("kind") != "archive" or not (tdir / "archive").is_dir():
        raise NotFound("no such deleted copy")
    cid = t["chat"]
    with _lock:
        d = pins.archive_dir(cid)
        if d.exists():
            raise WriteRefused("wellkept already keeps this chat again.", "exists")
        _private_dir(d.parent)
        os.rename(tdir / "archive", d)
        try:
            pins.change(lambda p: p.update({cid: t["pin"]}))
        except BaseException:
            os.rename(d, tdir / "archive")
            raise
        shutil.rmtree(tdir)
    return {"title": t["pin"].get("title") or "Untitled chat"}


# --- restore -------------------------------------------------------------------------------------


def _resume(h: Home, m: dict) -> str:
    return resume_command({"home_windows": m["home_windows"], "session_id": Path(m["name"]).stem, "cwd": m["cwd"], "gone": folder_gone(h, m["cwd"])})


def _target(homes: list[Home], m: dict) -> tuple[Home, Path]:
    """Where the chat belongs, from what wellkept recorded (never from the page)."""
    h = next((h for h in homes if h.id == m["home"]), None)
    root = h.config_dir / "projects" if h else None
    if h:
        wsl.check(h.root)
    if root is None or not root.is_dir():
        raise WriteRefused(f"wellkept can't reach {m['home_label']} right now, so there's nowhere to put it back.", "no-home")
    folder = root / m["folder"]
    if folder.parent != root or folder.is_symlink() or any(".." in Path(r).parts or Path(r).is_absolute() for r in m["files"]):
        raise WriteRefused("The record of this copy doesn't look right, so wellkept won't restore it.", "damaged")
    return h, folder


def _restore_check(homes: list[Home], cid: str) -> tuple[dict, Home, Path]:
    m = _kept(cid)
    h, folder = _target(homes, m)
    if os.path.lexists(folder / m["name"]):
        raise WriteRefused("This chat is there already, so there's nothing to restore.", "exists")
    for rel in m["files"]:
        if any(p.is_symlink() for p in (folder / rel).parents if folder in p.parents):
            raise WriteRefused("This chat's folder is a link to somewhere else, so wellkept won't write into it.", "link")
    return m, h, folder


def restore_preview(homes: list[Home], cid: str, store: writes.ConfirmStore) -> dict:
    m, h, _ = _restore_check(homes, cid)
    v = home_version(h)
    warnings = [] if v in TESTED_VERSIONS else [{
        "code": "untested_version",
        "text": f"wellkept tested restoring with Claude Code {', '.join(sorted(TESTED_VERSIONS))}; {h.label} uses {v or 'a version it could not tell'}. wellkept keeps its copy either way.",
    }]
    cid_ = store.issue("restore", {"id": cid, "copied_at": m["copied_at"], "warnings": [w["code"] for w in warnings]})
    return {
        "confirm_id": cid_, "title": m["title"], "home_label": h.label, "cwd": m["cwd"], "cwd_missing": folder_gone(h, m["cwd"]),
        "files": len(m["files"]), "bytes": _size(m), "copied_at": m["copied_at"], "resume": _resume(h, m), "warnings": warnings, **_older(cid),
    }


def _put_back(src: Path, dst: Path, entry: dict, alone: bool) -> str:
    """Write one file that must not exist yet, checked against the hash taken when it was archived
    (two hashes if a copy was cut short, see _save). Returns the hash.
    Its date is now. The name appears only once the file is complete. `alone`: it isn't in a private folder
    we made, so it must be private itself before anything is in it."""
    tmp = dst.with_name(f".{dst.name[:80]}.wellkept-{secrets.token_hex(4)}")
    sha = hashlib.sha256()
    try:
        with src.open("rb") as f, os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as out:
            if alone:
                modes.give({tmp: modes.FILE})
            while block := f.read(CHUNK):
                sha.update(block)
                out.write(block)
            out.flush()
            os.fsync(out.fileno())
        if sha.hexdigest() not in (entry["sha"], entry.get("next")):
            raise WriteRefused("wellkept's copy of this chat is damaged, so nothing was restored.", "damaged")
        try:
            os.link(tmp, dst)  # fails if dst exists: never overwrites
        except FileExistsError:
            raise WriteRefused(f"{dst.name} is there already. Nothing was restored.", "exists") from None
        except OSError:  # a filesystem without hard links
            if os.path.lexists(dst):
                raise WriteRefused(f"{dst.name} is there already. Nothing was restored.", "exists") from None
            os.rename(tmp, dst)
    except FileNotFoundError:
        raise WriteRefused("Part of wellkept's copy is missing, so nothing was restored.", "damaged") from None
    finally:
        tmp.unlink(missing_ok=True)
    return sha.hexdigest()


@wsl.one_write
def restore_apply(homes: list[Home], store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str]) -> dict:
    d = store.take(confirm_id, "restore")
    if set(d["warnings"]) - set(acknowledged):
        raise WriteRefused("Confirm the warnings first. Preview again.", "needs-ack")
    with _lock:
        m, h, folder = _restore_check(homes, d["id"])
        if m["copied_at"] != d["copied_at"]:
            raise WriteRefused("The copy changed since the preview. Preview again.", "changed")
        arch = pins.archive_dir(d["id"])
        made_files: list[Path] = []
        made_dirs: list[Path] = []
        leftovers: list[str] = []
        try:
            # The chat itself goes last: Claude Code lists it only once everything else is there.
            for rel in sorted(m["files"], key=lambda r: r == m["name"]):
                dst = folder / rel
                if rel != m["name"] and os.path.lexists(dst):
                    leftovers.append(rel)
                    continue  # a leftover of the original: leave it
                for up in [p for p in reversed(dst.parents) if p == folder or folder in p.parents]:
                    if not up.is_dir():
                        up.mkdir(mode=0o700)
                        if up.parent not in made_dirs:  # nobody can look past this one
                            modes.give({up: modes.FOLDER})
                        made_dirs.append(up)
                sha = _put_back(arch / "files" / rel, dst, m["files"][rel], dst.parent not in made_dirs)  # the chat's own hash in the end
                made_files.append(dst)
            modes.give({**dict.fromkeys(made_dirs, modes.FOLDER), **dict.fromkeys(made_files, modes.FILE)})
            record = {
                "restored_at": time.time(), "size": (folder / m["name"]).stat().st_size, "sha": sha,
                "leftovers": leftovers,
                "dirs": [p.relative_to(folder).as_posix() for p in made_dirs],
            }
            writes.atomic_write(arch / "restored.json", json.dumps(record).encode())
            os.chmod(arch / "restored.json", 0o600)
        except BaseException:
            for p in made_files:
                p.unlink(missing_ok=True)
            for p in reversed(made_dirs):
                try:
                    p.rmdir()
                except OSError:
                    pass
            raise
    return {"title": m["title"], "resume": _resume(h, m)}


def _restored(cid: str) -> dict | None:
    try:
        r = json.loads((pins.archive_dir(cid) / "restored.json").read_text(encoding="utf-8"))
        return r if isinstance(r, dict) and isinstance(r.get("leftovers"), list) else None
    except (OSError, ValueError):
        return None


def _undo_target(homes: list[Home], cid: str) -> tuple[dict, dict, Path]:
    m = _kept(cid)
    r = _restored(cid)
    _, folder = _target(homes, m)
    if r is None or not (folder / m["name"]).is_file():
        raise NotFound("no restored chat to undo")
    return m, r, folder


def restore_undo_preview(homes: list[Home], cid: str, store: writes.ConfirmStore) -> dict:
    m, r, folder = _undo_target(homes, cid)
    chat = folder / m["name"]
    st = chat.stat()
    sha = writes.file_sha(chat)
    warnings = []
    if sha != r["sha"]:
        warnings.append({"code": "changed", "text": "This chat has new messages since wellkept restored it. They go to the trash with it."})
        if st.st_mtime > time.time() - OPEN_CHAT_SECONDS:
            warnings.append({"code": "chat_open", "text": "This chat changed in the last 5 minutes, so it may be open in Claude Code right now."})
    return {"confirm_id": store.issue("restore-undo", {"id": cid, "sha": sha, "warnings": [w["code"] for w in warnings]}), "title": m["title"], "warnings": warnings}


@wsl.one_write
def restore_undo_apply(homes: list[Home], store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str]) -> dict:
    d = store.take(confirm_id, "restore-undo")
    if set(d["warnings"]) - set(acknowledged):
        raise WriteRefused("Confirm the warnings first. Preview again.", "needs-ack")
    with _lock:
        m, r, folder = _undo_target(homes, d["id"])
        chat = folder / m["name"]
        if writes.file_sha(chat) != d["sha"]:
            raise WriteRefused("The chat changed since the preview. Preview again.", "changed")
        # Everything Restore wrote and the chat added since; not what was there before Restore.
        there = {rel: p for rel, p in _files(chat).items() if rel not in r["leftovers"]}
        tdir = writes.new_trash_dir()
        writes.write_manifest(tdir, {
            "kind": "chat-restore", "format": 1, "id": tdir.name, "deleted_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "home": m["home"], "folder": m["folder"], "title": m["title"], "files": sorted(there),
        })
        moved: list[tuple[Path, Path]] = []
        rels = sorted(there, key=lambda r: r != m["name"])  # the chat first: Claude Code stops listing it
        try:
            for rel, mode in zip(rels, modes.of([there[rel] for rel in rels])):
                dst = tdir / "files" / rel
                _private_dir(dst.parent)
                writes.move(there[rel], dst, mode)
                moved.append((there[rel], dst))
        except (OSError, WriteRefused):
            traceback.print_exc()
            with modes.putting_back():
                for src, dst in reversed(moved):
                    writes.move(dst, src)
            shutil.rmtree(tdir, ignore_errors=True)  # everything it held is back
            raise WriteRefused("One of the chat's files couldn't be moved; it may be in use. Nothing changed. Close the chat and try again.", "in-use") from None
        side = chat.with_suffix("")
        empty = [Path(x) for x, _, _ in os.walk(side, topdown=False)] if side.is_dir() else []
        for p in [*empty, *([folder] if "." in r["dirs"] else [])]:
            try:
                p.rmdir()  # only when empty
            except OSError:
                pass
        (pins.archive_dir(d["id"]) / "restored.json").unlink(missing_ok=True)
        _make_private(tdir)
    return {"title": m["title"]}


# --- for the page ------------------------------------------------------------------------------


def status(cid: str, chat: Path) -> dict | None:
    """The copy of a chat that still exists: how big, how old, and whether the chat moved on since."""
    m = manifest(cid)
    if m is None:
        return None
    return {"copied_at": m["copied_at"], "size": _size(m), "changed_since": bool(_changed(m, _files(chat)))}


def listed(h: Home, cid: str, pin: dict) -> dict | None:
    """A kept chat Claude Code deleted, or one just restored. None: the original is simply there."""
    m = manifest(cid)
    if m is None:
        return None
    row = {"id": cid, "home": h.id, "home_label": h.label, "title": m["title"], "cwd": m["cwd"], "copied_at": m["copied_at"], "size": _size(m), "restored_at": None, "resume": None, **_older(cid)}
    if pins.is_gone(h, pin):
        return {**row, "state": "gone"}
    r = _restored(cid)
    try:
        wsl.check(h.root)
        same = r is not None and (h.config_dir / "projects" / m["folder"] / m["name"]).stat().st_size == r["size"]
    except OSError:
        same = False
    # Once the restored chat has been used again it's an ordinary chat.
    return {**row, "state": "restored", "restored_at": r["restored_at"], "resume": _resume(h, m)} if same else None
