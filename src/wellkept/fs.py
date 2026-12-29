"""Looking at files, each question asked once per page read.

Between Windows and WSL every look takes 3-16 ms (measured), and a page asks thousands, more
than half of them twice. Inside `with one_read():` an answer is remembered until the read ends, a
folder's listing also answers what its files are, and each() asks several at a time. Outside it
nothing is remembered: previews, conflict checks and writes always see the disk as it is."""

import errno
import os
import stat
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from pathlib import Path

from wellkept import wsl

WORKERS = 8
REPARSE = 0x400  # Windows: a link of any kind, also the Linux ones that is_symlink() doesn't see

_memo: ContextVar[dict | None] = ContextVar("memo", default=None)
_nested: ContextVar[bool] = ContextVar("nested", default=False)


@contextmanager
def one_read():
    if _memo.get() is not None:  # already inside one
        yield
        return
    token = _memo.set({})
    try:
        yield
    finally:
        _memo.reset(token)


def _ask(what: str, p: Path, look: Callable):
    wsl.check(p)
    memo = _memo.get()
    if memo is None:
        return look()
    key = (what, str(p))
    if key not in memo:
        try:
            memo[key] = (look(), None)
        except OSError as e:
            memo[key] = (None, e)
    answer, error = memo[key]
    if error is not None:
        raise error
    return answer


def _stat(p: Path):
    """Kind and time come from one answer, so a page asks the disk once for both."""
    return _ask("stat", p, p.stat)


def _mode(p: Path) -> int:
    """0: surely nothing there. Any other error is raised: "we may not look" isn't "not there". (Path's own
    is_dir(), is_file() and exists() say False for both since Python 3.14.)"""
    try:
        return _stat(p).st_mode
    except ValueError:  # a name no file can have
        return 0
    except OSError as e:
        if e.errno in (errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP) or getattr(e, "winerror", None) in (21, 123, 1921):
            return 0
        raise


def is_file(p: Path) -> bool:
    return _ask("file", p, lambda: stat.S_ISREG(_mode(p)))


def is_dir(p: Path) -> bool:
    return _ask("dir", p, lambda: stat.S_ISDIR(_mode(p)))


def is_symlink(p: Path) -> bool:
    return _ask("link", p, p.is_symlink)


def exists(p: Path) -> bool:
    memo = _memo.get() or {}
    if any(memo.get((kind, str(p)), (False,))[0] for kind in ("file", "dir")):
        return True
    return _ask("exists", p, lambda: _mode(p) != 0)


def mtime(p: Path) -> int | None:
    """When it last changed, in whole seconds. None: not there, or we may not look."""
    try:
        return int(_stat(p).st_mtime)
    except wsl.Stopped:
        raise
    except (OSError, ValueError):
        return None


def resolve(p: Path) -> Path:
    return _ask("real", p, p.resolve)


def plain(p: Path) -> bool:
    """Surely not a link, so its real name is its own name."""
    try:
        return _plain(p)
    except OSError:
        return False


def is_link(p: Path) -> bool:
    """Surely a link of any kind, also the Linux ones seen from Windows."""
    try:
        return not _plain(p)
    except OSError:
        return False


def _plain(p: Path) -> bool:
    def look() -> bool:
        st = os.lstat(p)
        return not stat.S_ISLNK(st.st_mode) and not getattr(st, "st_file_attributes", 0) & REPARSE

    return _ask("plain", p, look)


def read_bytes(p: Path, limit: int | None = None) -> bytes:
    """The file's bytes, at most `limit`. A whole file is remembered, a cut one isn't."""
    wsl.check(p)
    memo = _memo.get()
    key = ("bytes", str(p))
    if memo is not None and key in memo:
        raw = memo[key][0]
        return raw if limit is None else raw[:limit]
    with p.open("rb") as f:
        raw = f.read() if limit is None else f.read(limit)
    if memo is not None and (limit is None or len(raw) < limit):
        memo[key] = (raw, None)
    return raw


def children(d: Path) -> list[Path]:
    """What is in a folder, sorted. Raises like iterdir()."""
    memo = _memo.get()
    if memo is None:
        wsl.check(d)
        return sorted(d.iterdir())

    def look() -> list[Path]:
        out = []
        with os.scandir(d) as entries:
            for e in entries:
                p = d / e.name
                out.append(p)
                try:
                    if e.is_symlink() or (os.name == "nt" and e.stat(follow_symlinks=False).st_file_attributes & REPARSE):
                        continue  # what a link points to must be asked
                    kind = (e.is_dir(), e.is_file())
                except OSError:
                    continue
                for what, answer in zip(("dir", "file", "link", "plain"), (*kind, False, True)):
                    memo.setdefault((what, str(p)), (answer, None))
        return sorted(out)

    return _ask("children", d, look)


def each(fn: Callable, items: Iterable) -> list:
    """[fn(x) for x in items], several at a time inside one_read(). Order kept; an error is raised."""
    items = list(items)
    if len(items) < 2 or _memo.get() is None or _nested.get():
        return [fn(x) for x in items]

    def run(x):
        _nested.set(True)
        return fn(x)

    jobs = [(copy_context(), x) for x in items]  # each job sees this read's answers
    with ThreadPoolExecutor(min(WORKERS, len(items))) as pool:
        return list(pool.map(lambda job: job[0].run(run, job[1]), jobs))
