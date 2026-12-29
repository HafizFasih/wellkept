"""The Both / WSL / Windows switch: every page offers the same sides, also one without chats or notes."""

import shutil

import pytest
from fastapi.testclient import TestClient

from wellkept import index
from wellkept.homes import Home
from wellkept.server import create_app

from test_kept import FIX, HEAD, ORIGIN

PAGES = ("chats", "watch", "usage", "memory")


@pytest.fixture
def two(tmp_path, monkeypatch):
    """Windows has been used, WSL never: as on the owner's second laptop."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    shutil.copytree(FIX / "windows", tmp_path / "windows")
    (tmp_path / "wsl").mkdir()
    w, win = tmp_path / "wsl", tmp_path / "windows"
    return [
        Home("wsl", "Test on WSL", w, "/home/user", False, w / ".claude", posix_prefix=str(tmp_path)),
        Home("windows", "Windows", win, "C:\\Users\\user", True, win / ".claude", posix_prefix=str(tmp_path), drive_prefix=str(tmp_path / "mnt")),
    ]


def sides(homes, db, page):
    c = TestClient(create_app("tok", 48123, homes=homes, db_path=db), base_url=ORIGIN)
    return [s["id"] for s in c.get(f"/api/{page}", headers=HEAD).json()["sides"]]


@pytest.mark.parametrize("page", PAGES)
def test_a_side_without_chats_or_notes_is_offered_too(two, tmp_path, page):
    index.update(tmp_path / "i.db", two)
    assert sides(two, tmp_path / "i.db", page) == ["wsl", "windows"]


@pytest.mark.parametrize("page", PAGES)
def test_only_one_side_found(two, tmp_path, page):
    index.update(tmp_path / "i.db", two[1:])
    assert sides(two[1:], tmp_path / "i.db", page) == ["windows"]


@pytest.mark.parametrize("page", ["chats", "watch", "usage"])
def test_a_side_that_isnt_found_now_stays_while_its_chats_are_listed(two, tmp_path, page):
    """From Windows, a stopped WSL isn't found, but the index still has its chats."""
    index.update(tmp_path / "i.db", two)
    assert sides(two[:1], tmp_path / "i.db", page) == ["wsl", "windows"]
