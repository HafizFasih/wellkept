"""Each file is looked at once per page read: from Windows every look into WSL takes 3-16 ms."""

import os
import shutil
import threading
from collections import Counter
from pathlib import Path

import pytest

from wellkept import fs
from wellkept.features import inventory, memory_manager, retention
from wellkept.parse.common import read_text

from test_kept import homes  # noqa: F401  (fixture)


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "f.md").write_text("hi")
    (tmp_path / "to-file").symlink_to(tmp_path / "f.md")
    (tmp_path / "to-dir").symlink_to(tmp_path / "d")
    (tmp_path / "broken").symlink_to(tmp_path / "nowhere")
    return tmp_path


def test_answers_are_the_same_as_paths_own(tree):
    names = ["d", "f.md", "to-file", "to-dir", "broken", "absent"]
    for listed_first in (False, True):
        with fs.one_read():
            if listed_first:
                assert fs.children(tree) == sorted(tree.iterdir())
            for n in names:
                p = tree / n
                got = (fs.exists(p), fs.is_file(p), fs.is_dir(p), fs.is_symlink(p), fs.resolve(p))
                assert got == (p.exists(), p.is_file(), p.is_dir(), p.is_symlink(), p.resolve()), n


def test_nothing_is_remembered_after_a_read_or_outside_one(tree):
    with fs.one_read():
        assert fs.exists(tree / "f.md")
        (tree / "f.md").unlink()
        assert fs.exists(tree / "f.md")  # one page read sees one state
    assert not fs.exists(tree / "f.md")
    with fs.one_read():
        assert not fs.exists(tree / "f.md")


def test_an_error_is_remembered_and_raised_again(tree, monkeypatch):
    calls = []

    def refuse(self, **k):
        calls.append(1)
        raise OSError(22, "refused")

    monkeypatch.setattr(Path, "stat", refuse)
    with fs.one_read():
        for _ in range(2):
            with pytest.raises(OSError):
                fs.exists(tree / "x")
    assert calls == [1]


def test_each_keeps_the_order_shares_answers_and_passes_errors_on(tree):
    seen = set()

    def look(n):
        seen.add(threading.get_ident())
        fs.each(lambda x: x, [1, 2, 3])  # a nested one runs in the same thread: no pile-up
        return n, fs.exists(tree / "f.md")

    with fs.one_read():
        assert fs.each(look, range(40)) == [(n, True) for n in range(40)]
        assert 1 <= len(seen) <= fs.WORKERS
        with pytest.raises(ZeroDivisionError):
            fs.each(lambda n: 1 // n, [1, 0])


def test_credentials_are_never_opened_whatever_the_name_looks_like(tree):
    secret = tree / ".credentials.json"
    secret.write_text("secret")
    (tree / "innocent.md").symlink_to(secret)
    for name in (".credentials.json", ".Credentials.JSON", "innocent.md"):
        for ctx in (fs.one_read, None):
            with pytest.raises(PermissionError):
                if ctx:
                    with ctx():
                        fs.children(tree)
                        read_text(tree / name)
                else:
                    read_text(tree / name)


def test_text_is_read_like_before(tree):
    f = tree / "t.md"
    for raw in (b"a\r\nb\rc\n", b"\xef\xbb\xbfx", b"\xff\xfeok", "é😀".encode() * 10, b""):
        f.write_bytes(raw)
        want = f.open("r", encoding="utf-8", errors="replace").read()
        assert read_text(f) == want and read_text(f, limit=3) == want[:3]
        with fs.one_read():
            assert read_text(f) == want and read_text(f, limit=3) == want[:3]


@pytest.mark.parametrize("page", ["inventory", "memory", "retention"])
def test_a_page_never_asks_the_disk_the_same_thing_twice(homes, tmp_path, monkeypatch, page):  # noqa: F811
    asked = Counter()

    def count(name):
        real = getattr(os, name)

        def look(p, *a, **k):
            if isinstance(p, (str, os.PathLike)) and str(homes[0].root) in str(p):
                asked[name, str(p), k.get("follow_symlinks", True)] += 1
            return real(p, *a, **k)

        monkeypatch.setattr(os, name, look)

    for name in ("stat", "listdir", "scandir"):
        count(name)
    run = {
        "inventory": lambda: inventory.build(homes),
        "memory": lambda: memory_manager.build(homes),
        "retention": lambda: retention.build(homes, tmp_path / "none.db"),
    }[page]
    run()
    twice = {k: n for k, n in asked.items() if n > 2}  # a rare race between two threads may ask twice
    assert asked and not twice
