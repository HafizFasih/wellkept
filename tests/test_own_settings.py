"""The Settings page: which popups come, and what ~/.wellkept holds."""

import json
import os
import threading

import pytest
from conftest import mode_is, posix
from fastapi.testclient import TestClient

from test_live_poll import World, needs_me, windows_runs
from wellkept import popup, prefs, reveal
from wellkept.server import create_app

HEAD = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"}


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    w = World(tmp_path)
    w.c = TestClient(create_app("tok", 1234, homes=w.homes, db_path=w.db, live=w.live), base_url="http://127.0.0.1:1234")
    w.file = tmp_path / "wk" / "settings.json"
    w.get = lambda: w.c.get("/api/settings", headers=HEAD).json()
    w.set = lambda kind, on: w.c.post("/api/live/popup", json={"kind": kind, "on": on}, headers=HEAD)
    return w


def fills_up(w):
    """A chat gets nearly full while we look."""
    w.chat(7, status="busy")
    w.live._percent = lambda h, s: w.percent
    w.percent = 20
    w.poll()
    w.percent = 90
    w.poll()


def on(w):
    return [k for k, p in w.get()["popup"].items() if p["on"]]


def test_the_popups_there_were_are_on_until_you_turn_them_off(w):
    assert on(w) == ["approval", "answer", "compact"] and not w.file.exists()
    assert needs_me(w) == 1
    fills_up(w)
    assert len(w.sent) == 2


@pytest.mark.parametrize("off,left", [("approval", "Will be compacted soon"), ("compact", "Needs your approval")])
def test_one_kind_can_be_off_and_the_other_still_comes(w, off, left):
    assert w.set(off, False).json() == {"kind": off, "on": False}
    assert on(w) == [k for k in ("approval", "answer", "compact") if k != off]
    needs_me(w)
    fills_up(w)
    assert len(w.sent) == 1 and left in " ".join(w.sent[0])


def test_turning_popups_on_again_does_not_bring_the_old_ones(w):
    w.set("approval", False)
    w.set("compact", False)
    needs_me(w)
    fills_up(w)
    w.set("approval", True)
    w.set("compact", True)
    w.poll()
    w.poll()
    assert w.sent == []


def test_only_the_known_kinds_and_only_from_our_page(w):
    assert w.set("everything", False).status_code == 422
    body = {"kind": "approval", "on": False}
    assert w.c.post("/api/live/popup", json=body, headers={**HEAD, "Origin": "http://evil.example"}).status_code == 403
    assert w.c.post("/api/live/popup", json=body, headers={"Origin": HEAD["Origin"]}).status_code == 401
    assert w.c.get("/api/settings").status_code == 401
    assert not w.file.exists()


def test_a_broken_settings_file_is_not_overwritten_and_popups_still_come(w):
    w.file.parent.mkdir(parents=True)
    w.file.write_text("{broken")
    assert w.set("approval", False).status_code == 409 and w.file.read_text() == "{broken"
    assert needs_me(w) == 1
    w.file.write_text('{"popup_approval": false, "popup_compact": [], "later": 1}')  # not how we write them
    assert on(w) == ["approval", "answer", "compact"]
    w.set("approval", False)
    assert json.loads(w.file.read_text()) == {"popup_approval": "off", "popup_compact": [], "later": 1}


def test_the_page_says_who_shows_the_popups_and_where_wellkept_runs(w):
    r = w.get()
    assert r["windows"] is False
    assert r["version"] and r["system"] in ("WSL", "Windows", "macOS", "Linux")
    windows_runs(w)
    assert w.get()["windows"] is True


@posix
def test_what_wellkepts_folder_holds(w):
    home = w.file.parent
    assert w.get()["data"] == {"total": 0, "parts": {"index": 0, "archive": 0, "claude-ai": 0, "trash": 0}}  # nothing there yet
    for name, size in (("index.db", 100), ("index.db-wal", 20), ("archive/a/chat.jsonl", 30), ("claude-ai/x.jsonl", 7), ("trash/t/manifest.json", 5), ("log.txt", 1)):
        f = home / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * size)
    (w.homes[0].root).mkdir(parents=True, exist_ok=True)
    big = w.homes[0].root / "big"
    big.write_bytes(b"x" * 9999)
    os.symlink(big, home / "archive" / "a" / "link")  # what a link leads to isn't ours
    got = w.get()["data"]
    assert got["parts"] == {"index": 120, "archive": 30 + len(str(big)), "claude-ai": 7, "trash": 5}
    assert got["total"] == sum(got["parts"].values()) + 1


def test_show_in_folder_opens_only_wellkepts_own(w, monkeypatch):
    opened = []
    monkeypatch.setattr(reveal, "launch", lambda path: opened.append(path) or "test")
    w.file.parent.mkdir(parents=True)
    r = w.c.post("/api/settings/reveal", json={"path": "/etc"}, headers=HEAD)
    assert r.json() == {"ok": True} and opened == [w.file.parent]


# --- a sound and a time for each popup


def test_each_popup_has_its_own_sound_and_time(w):
    got = w.get()["popup"]
    assert {k: p["sound"] for k, p in got.items()} == {"approval": "knock", "answer": "doorbell", "still": "knock", "finished": "chime", "error": "low", "compact": "knock", "pinned": "knock", "guard": "low"}
    assert {k: p["after"] for k, p in got.items()} == {"approval": None, "answer": None, "still": 10, "finished": 5, "error": None, "compact": None, "pinned": None, "guard": None}
    post = lambda url, **body: w.c.post(url, json=body, headers=HEAD)  # noqa: E731
    assert post("/api/live/sound", kind="finished", sound="bell").json() == {"sound": "bell"}
    assert post("/api/live/popup/after", kind="finished", minutes=0).json() == {"after": 0}
    got = w.get()["popup"]
    assert (got["finished"]["sound"], got["finished"]["after"], got["approval"]["sound"]) == ("bell", 0, "knock")
    for body in ({"kind": "approval", "minutes": 5}, {"kind": "still", "minutes": 0}, {"kind": "still", "minutes": 7}, {"kind": "finished", "minutes": -1}):
        assert post("/api/live/popup/after", **body).status_code == 422
    assert post("/api/live/sound", kind="everything", sound="bell").status_code == 422


def test_an_example_shows_that_popup_and_changes_nothing(w, monkeypatch):
    shown = []
    monkeypatch.setattr(popup, "show", lambda *a: shown.append(a) or object())
    for kind in w.get()["popup"]:
        assert w.c.post("/api/live/popup/example", json={"kind": kind}, headers=HEAD).json() == {"shown": True}
    assert [k for _, _, k in shown] == list(w.get()["popup"]) and all("Example" in text for _, text, _ in shown)
    assert not w.file.exists()
    monkeypatch.setattr(popup, "show", lambda *a: None)
    assert w.c.post("/api/live/popup/example", json={"kind": "still"}, headers=HEAD).json() == {"shown": False}


def test_what_you_had_moves_to_the_new_settings_once(w):
    prefs.migrate()
    assert not w.file.exists()  # nothing to move
    sounds = w.file.parent / "sounds"
    sounds.mkdir(parents=True)
    (sounds / "yours.wav").write_bytes(b"mine")
    w.file.write_text('{"popup_sound": "yours", "popup_waiting": "off", "popup_compact": "on", "later": 1}')
    prefs.migrate()
    got = w.get()["popup"]
    assert on(w) == ["compact"]
    assert {k: p["sound"] for k, p in got.items() if p["yours"]} == {"approval": "yours", "answer": "yours", "compact": "yours"}
    assert sorted(f.name for f in sounds.iterdir()) == ["answer.wav", "approval.wav", "compact.wav"] and (sounds / "answer.wav").read_bytes() == b"mine"
    assert mode_is(sounds / "answer.wav", 0o600)
    saved = json.loads(w.file.read_text())
    assert saved["later"] == 1 and "popup_sound" not in saved and "popup_waiting" not in saved
    w.set("approval", True)
    prefs.migrate()
    assert on(w) == ["approval", "compact"]
    w.file.write_text("{broken")
    prefs.migrate()
    assert w.file.read_text() == "{broken"


def test_switching_a_slow_popup_on_looks_right_away(w):
    looked = threading.Event()
    w.c.app.alerts.look = looked.set
    w.set("finished", True)
    assert not looked.is_set()
    for on in (True, False):  # off: what was told is forgotten
        looked.clear()
        w.set("guard", on)
        assert looked.wait(5)
