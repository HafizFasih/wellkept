"""No test leaves a background thread behind. A leftover one shares wellkept's globals with the next
test: a poller of an earlier test once told the WSL gate "Ubuntu is running" in a test where it was stopped."""

import os
import sys
import threading
import traceback
from pathlib import Path

import pytest

if os.name == "nt":  # the tests' own files get the same bytes on Windows: UTF-8, and \n stays \n
    _read, _write = Path.read_text, Path.write_text
    Path.read_text = lambda self, encoding="utf-8", errors=None: _read(self, encoding, errors)
    Path.write_text = lambda self, data, encoding="utf-8", errors=None, newline="\n": _write(self, data, encoding, errors, newline)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """A test that may not make its link is skipped. GitHub's Windows user may, so there it runs."""
    try:
        return (yield)
    except OSError as e:
        if getattr(e, "winerror", None) != 1314:
            raise
        pytest.skip("this Windows user may not make links")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    return (yield from pytest_runtest_call(item))


posix = pytest.mark.skipif(os.name == "nt", reason="about Linux: its permissions, programs, paths or file names")


def mode_is(path: Path, mode: int) -> bool:
    """Windows has no such permissions: true there."""
    return os.name == "nt" or path.stat().st_mode & 0o777 == mode


IDLE = "AnyIO worker thread"  # the test client's own; it has no work once the answer is there


def settle(but=()) -> None:
    """Waits until the background threads are done. Not a guess: it joins them. 30 s means one never ends."""
    if threading.current_thread() is not threading.main_thread():
        return  # called from inside such a thread
    for t in threading.enumerate():
        if t is threading.main_thread() or t in but or t.name.startswith(IDLE):
            continue
        t.join(30)
        if t.is_alive():  # with every thread's place in the code: the one it waits for may be another
            names = {x.ident: x.name for x in threading.enumerate()}
            stacks = "".join(f"\n--- {names.get(i, i)}\n{''.join(traceback.format_stack(f))}" for i, f in sys._current_frames().items())
            raise AssertionError(f"{t.name} is still running: close() what this test started{stacks}")


@pytest.fixture(autouse=True)
def no_thread_left(monkeypatch):  # monkeypatch: so the threads end before its patches are undone
    before = set(threading.enumerate())
    yield
    settle(before)
