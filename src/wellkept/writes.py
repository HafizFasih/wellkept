"""The only way wellkept changes files. Every write is preview -> confirm -> apply, with a backup
first and an undo.

- ConfirmStore: a preview returns a one-time `confirm_id`; apply must present it. The id holds
  what the preview saw (file hashes), so apply can refuse if anything changed meanwhile.
- Trash: `~/.wellkept/trash/<id>/` with a manifest; the folder is the backup.
- atomic_write: temp file in the same folder, fsync, os.replace. The file keeps its permissions (modes.py).
- move: rename; across filesystems (e.g. /mnt/c -> WSL) copy, verify the hash, then delete.
"""

import errno
import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path

from wellkept import modes, runfile, wsl

CONFIRM_TTL = 300  # seconds a preview stays valid


class NotFound(Exception):
    """An id from the client that names nothing we may touch (the API answers 404)."""


# Said for every refusal by the disk itself; each write puts things back before this reaches the page.
IN_USE = "wellkept wasn't allowed to change this file. It may be open in another program, or read-only. Close it there, then try again."


class WriteRefused(Exception):
    """A write that must not happen as previewed. The message is shown to the user."""

    def __init__(self, message: str, code: str = "refused"):
        super().__init__(message)
        self.code = code


class Changed(WriteRefused):
    """Something else wrote the file since the last look."""

    def __init__(self, path: Path):
        super().__init__(f"{path.name} changed just now (Claude Code may have written to it). Nothing was changed; try again.", "changed")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha(path: Path) -> str | None:
    wsl.check(path)
    try:
        return sha(path.read_bytes())
    except FileNotFoundError:
        return None


class ConfirmStore:
    """One-time confirm ids, kept in memory for this run only."""

    def __init__(self, ttl: int = CONFIRM_TTL):
        self.ttl = ttl
        self._items: dict[str, tuple[float, str, dict]] = {}
        self._lock = threading.Lock()

    def issue(self, kind: str, data: dict) -> str:
        cid = secrets.token_urlsafe(18)
        with self._lock:
            now = time.monotonic()
            self._items = {k: v for k, v in self._items.items() if v[0] > now}
            self._items[cid] = (now + self.ttl, kind, data)
        return cid

    def take(self, cid: str, kind: str) -> dict:
        with self._lock:
            item = self._items.pop(cid, None)
        if item is None or item[1] != kind:
            raise WriteRefused(
                "This preview was already used or is unknown. Preview again.", "stale"
            )
        if item[0] < time.monotonic():
            raise WriteRefused("This preview expired. Preview again.", "stale")
        return item[2]


def trash_root() -> Path:
    return runfile.home() / "trash"


def new_trash_dir() -> Path:
    root = trash_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    tid = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
    d = root / tid
    d.mkdir(mode=0o700)
    return d


def write_private(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def made_at(manifest: dict) -> int:
    """When a trash entry was made, in ns. Older entries only have the second in their id."""
    if isinstance(manifest.get("at"), int):
        return manifest["at"]
    try:
        return int(time.mktime(time.strptime(str(manifest.get("id"))[:15], "%Y%m%d-%H%M%S"))) * 10**9
    except (ValueError, OverflowError):
        return 0


def stamp() -> int:
    """Now, but always later than every stamp so far: the clock can go back (WSL does that by seconds)."""
    last = 0
    for f in [*trash_root().glob("*/manifest.json"), *(runfile.home() / "forks").glob("*.json")]:
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
            last = max(last, *(m[k] for k in ("at", "undone_at", "created_ns") if isinstance(m.get(k), int)), 0)
        except (OSError, ValueError, AttributeError):
            continue
    return max(time.time_ns(), last + 1)


def write_manifest(d: Path, manifest: dict) -> None:
    if not (d / "manifest.json").exists():
        manifest.setdefault("at", stamp())
    tmp = d / "manifest.json.new"  # a full disk must not leave the old one half written
    write_private(tmp, json.dumps(manifest, indent=2).encode())
    os.replace(tmp, d / "manifest.json")


def read_manifest(d: Path) -> dict | None:
    try:
        return json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def create_new(path: Path, data: bytes, mode: int | None = None) -> None:
    """Write a file that must not exist yet (O_EXCL): never overwrites anything. Private, or as `mode`."""
    wsl.check(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            if mode is not None or wsl.distro_of(path):
                modes.give({path: modes.FILE if mode is None else mode})
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def atomic_write(path: Path, data: bytes, mode: int | None = None, was: str | None = None) -> None:
    """The file keeps its permissions, unless `mode` says otherwise. `was`: the hash it must still have.
    That is looked at when all else is ready: from Windows, preparing takes long enough for Claude Code to write."""
    wsl.check(path)
    if modes.is_putting_back() and wsl.distro_of(path) and path.exists():
        with open(path, "r+b") as f:  # writing into it keeps its permissions without asking wsl.exe
            f.write(data)
            f.truncate()
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            modes.give({path: mode})
        return
    tmp = path.with_name(f".{path.name}.wellkept-{secrets.token_hex(4)}")
    try:
        create_new(tmp, data, modes.of([path])[0] if mode is None else mode)
        if was is not None and file_sha(path) != was:
            raise Changed(path)
        os.replace(tmp, path)  # same folder, so same filesystem: atomic
    finally:
        tmp.unlink(missing_ok=True)


def move(src: Path, dst: Path, mode: int | None = None) -> str:
    """Move one file. Returns how: 'rename' or 'copy' (across filesystems). `mode`: its permissions, when known."""
    wsl.check(src)
    wsl.check(dst)
    if dst.exists():
        raise WriteRefused(f"{dst.name} already exists where it would go.", "exists")
    try:
        os.rename(src, dst)
        return "rename"
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    want = sha(src.read_bytes())
    modes.copy_file(src, dst, mode)
    if file_sha(dst) != want:
        dst.unlink()
        raise WriteRefused("Copy check failed; nothing was moved.", "copy-failed")
    src.unlink()
    return "copy"
