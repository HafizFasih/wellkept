"""The two slow popups: a pinned chat will be deleted soon, a guard stopped working."""

import json

import pytest
from conftest import mode_is

from wellkept import prefs
from wellkept.features import alerts

DAY = 86400
NOW = 1_798_030_500.0


def chat(cid="c1", days=3.5, title="Fix the login page", **more):
    return {"id": cid, "home": "wsl", "home_label": "Ubuntu on WSL", "title": title, "pinned": True, "expires": NOW + days * DAY, "kept": None, **more}


def guard(gid="g1", state="ok", problem=None, name="Block reading .env"):
    return {"id": gid, "home": "wsl", "home_label": "Ubuntu on WSL", "name": name, "state": state, "problem": problem}


class World:
    def __init__(self):
        self.sent, self.asked, self.chats, self.guards, self.homes = [], [], [], [], ["wsl"]
        self.answer, self.told, self.shorteners, self.stopped = True, [], [], []
        self.between = lambda: None  # what happens between the two looks
        self.start()

    def tell(self, kind, title, text, where):
        self.sent.append((kind, title, text, where))
        return self.answer

    def start(self):
        homes = lambda: [{"home": h} for h in self.homes]  # noqa: E731
        self.alerts = alerts.Alerts(
            self.tell,
            lambda: self.asked.append("retention") or {"homes": homes(), "chats": self.chats, "shorteners": self.shorteners, "stopped": []},
            lambda: self.asked.append("guards") or {"places": homes(), "guards": self.guards, "stopped": self.stopped},
            pause=lambda seconds: self.between(),
            now=lambda: NOW,
        )

    def look(self):
        self.sent.clear()
        self.alerts.look()
        return list(self.sent)


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    prefs.save(popup_pinned="on", popup_guard="on")
    return World()


def test_a_pinned_chat_is_told_once_also_after_a_restart(w, tmp_path):
    w.chats = [chat(), chat("c2", days=20), chat("c3", pinned=False)]
    assert w.look() == [("pinned", "Fix the login page", "This pinned chat will be deleted in 3 days", "Ubuntu on WSL")]
    assert w.look() == []
    w.start()
    assert w.look() == []
    assert mode_is(tmp_path / "wk/told.json", 0o600)
    w.chats = [chat(days=30)]  # used again
    assert w.look() == []
    w.chats = [chat(days=0.5)]
    assert [t for _, _, t, _ in w.look()] == ["This pinned chat will be deleted within a day"]


def test_a_chat_wellkept_can_bring_back_is_not_lost(w):
    w.chats = [chat(kept={"changed_since": False}), chat("c2", days=-1, kept={"changed_since": True}), chat("c3", expires=None)]
    assert [t for _, _, t, _ in w.look()] == ["This pinned chat can be deleted any time now"]


def test_several_at_once_are_one_popup(w):
    w.chats = [chat(), chat("c2", days=1.5)]
    w.guards = [guard(state="broken", problem="script missing"), guard("g2", state="off", problem="x")]
    assert w.look() == [
        ("pinned", "2 pinned chats", "Will be deleted soon, the first in 1 day. See Retention", "wellkept"),
        ("guard", "2 guards", "They stopped working. See Guards in the Inventory", "wellkept"),
    ]


def test_a_guard_that_breaks_works_and_breaks_again(w):
    w.guards = [guard(), guard("g2", state="paused"), guard("g3", state="unknown", problem="wellkept couldn't try it from here")]
    assert w.look() == []
    w.guards[0] = guard(state="broken", problem="script missing")
    assert w.look() == [("guard", "Block reading .env", "This guard stopped working: script missing", "Ubuntu on WSL")]
    assert w.look() == []
    w.guards[0] = guard(state="unknown")  # couldn't be tried now: says nothing about it
    assert w.look() == []
    w.guards[0] = guard(state="broken", problem="script missing")
    assert w.look() == []
    w.guards[0] = guard()
    w.look()
    w.guards[0] = guard(state="broken", problem="script missing")
    assert len(w.look()) == 1


def test_a_side_that_cannot_be_read_now_is_not_forgotten(w):
    w.chats, w.guards = [chat()], [guard(state="broken", problem="script missing")]
    assert len(w.look()) == 2
    w.chats, w.guards, w.homes = [], [], []
    assert w.look() == []
    w.chats, w.guards, w.homes = [chat()], [guard(state="broken", problem="script missing")], ["wsl"]
    assert w.look() == []


def test_off_means_not_even_looking_and_on_tells_what_is_wrong_now(w):
    prefs.save(popup_pinned="off", popup_guard="off")
    w.chats = [chat()]
    assert w.look() == [] and w.asked == []
    prefs.save(popup_pinned="on")
    assert len(w.look()) == 1 and set(w.asked) == {"retention"}


def test_not_shown_is_not_told(w):
    w.chats, w.answer = [chat()], None  # a wellkept on Windows shows them instead of us
    for _ in range(5):
        assert len(w.look()) == 1
    w.answer = True
    assert len(w.look()) == 1
    assert w.look() == []


def test_a_popup_that_failed_comes_again_but_not_forever(w):
    w.chats, w.answer = [chat()], False
    assert [len(w.look()) for _ in range(5)] == [1, 1, 1, 0, 0]  # perhaps only its sound fails
    w.chats, w.answer = [chat("c2")], False
    w.look()
    w.answer = True
    assert len(w.look()) == 1 and w.look() == []


def test_one_bad_look_is_not_told(w):
    def works_after_all():
        w.guards = [guard()]

    w.guards, w.between = [guard(state="broken", problem="no settings file uses it")], works_after_all
    assert w.look() == [] and w.asked.count("guards") == 2
    w.between = lambda: True  # wellkept is being stopped
    w.guards = [guard(state="broken", problem="script missing")]
    assert w.look() == []


def test_the_first_date_is_of_the_chats_it_names(w):
    w.chats = [chat(days=0.5)]
    w.look()
    w.chats += [chat("c2", days=6.2), chat("c3", days=6.7)]
    assert [t for _, _, t, _ in w.look()] == ["Will be deleted soon, the first in 6 days. See Retention"]


def test_a_project_that_shortens_the_time_is_told_too(w):
    rule = {"home": "wsl", "home_label": "Ubuntu on WSL", "project": "/home/user/demo", "file": "~/demo/.claude/settings.json", "pinned": 1}
    w.chats, w.shorteners = [chat(days=265)], [rule, {**rule, "project": "/home/user/other", "file": "x", "pinned": 0}]
    assert w.look() == [("pinned", "demo", "Starting Claude Code in this project will delete a pinned chat", "Ubuntu on WSL")]
    assert w.look() == []
    w.shorteners = [{**rule, "project": "C:\\Users\\Jane\\big", "file": "y", "pinned": 2}]
    assert [(a, t) for _, a, t, _ in w.look()] == [("big", "Starting Claude Code in this project will delete 2 pinned chats")]
    w.chats, w.shorteners = [chat("c9")], [rule]
    assert [(a, t) for _, a, t, _ in w.look()] == [("Pinned chats", "Some will be deleted soon. See Retention")]


def test_a_guard_whose_project_is_in_a_stopped_wsl_is_not_told_twice(w):
    w.guards = [guard(state="broken", problem="script missing")]
    assert len(w.look()) == 1
    w.guards, w.stopped = [guard("other id", state="unknown")], [{"name": "Ubuntu"}]
    assert w.look() == []
    w.guards, w.stopped = [guard(state="broken", problem="script missing")], []
    assert w.look() == []


def test_switching_it_off_forgets_what_was_told(w):
    w.guards = [guard(state="broken", problem="script missing")]
    w.look()
    prefs.save(popup_guard="off")
    assert w.look() == []
    prefs.save(popup_guard="on")  # it may have worked in between
    assert len(w.look()) == 1


def test_a_failed_read_of_one_does_not_stop_the_other(w):
    w.alerts.retention = lambda: 1 / 0
    w.guards = [guard(state="broken", problem="script missing")]
    assert [k for k, *_ in w.look()] == ["guard"]


def test_its_own_broken_file_counts_as_nothing_told(w, tmp_path):
    (tmp_path / "wk/told.json").write_text("{half")
    w.chats = [chat()]
    assert len(w.look()) == 1
    assert json.loads((tmp_path / "wk/told.json").read_text()) == {"pinned": {"c1": "wsl"}, "guard": {}}
