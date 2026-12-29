"""Linux permissions of the files wellkept writes: a file keeps the ones it has, a new one is private.

Seen from Windows, a file in WSL shows no permissions, chmod does nothing, and whatever is written there
gets 644 (measured). So there they are read and set by `wsl.exe` (about 0.14 s a call: many files go in one).
They are set before the first byte is written. wellkept's trash on a Windows disk can't hold them: it has
them in a file beside, modes.json, for Undo."""

import json
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from wellkept import runfile, wsl

FILE, FOLDER = 0o600, 0o700  # what a new one gets
KEPT = "modes.json"
LONGEST = 20_000  # letters of paths in one command; Windows allows 32,767 in all


_putting_back: ContextVar[bool] = ContextVar("putting_back", default=False)


@contextmanager
def putting_back():
    """For a rollback: getting the bytes back comes first, also when wsl.exe doesn't work right now."""
    token = _putting_back.set(True)
    try:
        yield
    finally:
        _putting_back.reset(token)


def is_putting_back() -> bool:
    return _putting_back.get()


def _ask(distro: str, *argv: str) -> str:
    try:
        return wsl.run(distro, *argv)
    except wsl.Failed:
        if not is_putting_back():
            raise
        return ""


def _batches(paths: list[Path]) -> Iterator[tuple[str, list[Path]]]:
    """(distro, paths) for each command to run."""
    for d in dict.fromkeys(wsl.distro_of(p) for p in paths):
        if d is None:
            continue
        batch, size = [], 0
        for p in (p for p in paths if wsl.distro_of(p) == d):
            if batch and size + len(str(p)) > LONGEST:
                yield d, batch
                batch, size = [], 0
            batch.append(p)
            size += len(str(p)) + 3
        yield d, batch


def of(paths: list[Path]) -> list[int | None]:
    """The permissions of each of these. None: it isn't there, or its disk has none."""
    got: dict[Path, int | None] = {}
    there = []
    for p in paths:
        if wsl.distro_of(p):
            wsl.check(p)
            if p.exists():
                there.append(p)
        elif (kept := _recall(p)) is not None:
            got[p] = kept
        elif os.name != "nt" and p.exists():
            got[p] = p.stat().st_mode & 0o777
    for d, batch in _batches(there):
        lines = _ask(d, "stat", "-L", "-c", "%a", "--", *map(wsl.linux, batch)).split()
        if len(lines) == len(batch):  # else it failed, while putting back
            got.update({p: int(m, 8) & 0o777 for p, m in zip(batch, lines)})
    return [got.get(p) for p in paths]


def give(wanted: dict[Path, int]) -> None:
    for mode in sorted(set(wanted.values())):
        paths = [p for p, m in wanted.items() if m == mode]
        for d, batch in _batches(paths):
            wsl.check(batch[0])
            _ask(d, "chmod", "--", f"{mode:o}", *map(wsl.linux, batch))
        for p in paths:
            if os.name != "nt" and not wsl.distro_of(p):
                try:
                    os.chmod(p, mode)
                except OSError:
                    pass  # best effort: /mnt/c and some mounts have no permissions or refuse chmod


# --- the trash -----------------------------------------------------------------------------------


def _beside(p: Path) -> tuple[Path, str] | None:
    """For a path in wellkept's trash: its modes.json, and the name it has in there."""
    trash = runfile.home() / "trash"
    if not p.is_relative_to(trash) or len(parts := p.relative_to(trash).parts) < 2:
        return None
    return trash / parts[0] / KEPT, "/".join(parts[1:])


def _load(file: Path) -> dict:
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if type(v) is int and 0 <= v <= 0o777}
    except (OSError, ValueError, AttributeError):
        return {}


def _recall(p: Path) -> int | None:
    at = _beside(p)
    return _load(at[0]).get(at[1]) if at else None


def _remember(got: dict[Path, int | None]) -> None:
    from wellkept import writes

    new: dict[Path, dict] = {}
    for p, mode in got.items():
        if mode is not None and (at := _beside(p)):
            new.setdefault(at[0], {})[at[1]] = mode
    for file, more in new.items():
        writes.write_private(file, json.dumps({**_load(file), **more}).encode())


def _from(paths: list[Path]) -> list[int | None]:
    """`of`, for the files of a copy out of WSL or into it. What a Windows disk itself says means nothing."""
    return of(paths) if wsl.distro_of(paths[0]) else [_recall(p) for p in paths]


# --- copies --------------------------------------------------------------------------------------


def copy_file(src: Path, dst: Path, mode: int | None = None) -> None:
    """A copy with the same date and permissions, never over a file that is there. `mode`: when already known."""
    if not wsl.distro_of(src) and not wsl.distro_of(dst):
        shutil.copy2(src, dst)
        return
    mode = _from([src])[0] if mode is None else mode
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as f:
            if wsl.distro_of(dst):
                give({dst: FILE if mode is None else mode})
            shutil.copyfileobj(f, out, 1 << 20)
        st = src.stat()
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
        _remember({dst: mode})
    except BaseException:
        dst.unlink(missing_ok=True)
        raise


def copy_tree(src: Path, dst: Path) -> None:
    """The same for a folder. `dst` may be there already, without the same files."""
    if not wsl.distro_of(src) and not wsl.distro_of(dst):
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
        return
    entries = [src, *src.rglob("*")]
    got = dict(zip(entries, _from(entries)))
    if not wsl.distro_of(dst):
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
        _remember({dst / p.relative_to(src): m for p, m in got.items()})
        return
    was = of([dst])[0]
    dst.mkdir(parents=True, exist_ok=True)
    give({dst: FOLDER})  # nobody else can look in while its files don't have their own permissions yet
    try:
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
        give({dst / p.relative_to(src): m if m is not None else FOLDER if p.is_dir() else FILE for p, m in got.items()})
    except BaseException:
        if was is not None:
            give({dst: was})
        raise
