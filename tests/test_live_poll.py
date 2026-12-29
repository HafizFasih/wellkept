"""The live poller: liveness, popups and /api/live, with a fake clock and fake processes."""

import json
import os
from datetime import UTC, datetime

import pytest
from conftest import mode_is
from fastapi.testclient import TestClient

from test_live import SID, put
from wellkept import index, prefs
from wellkept.features import live
from wellkept.homes import Home
from wellkept.server import create_app

WAIT = {"status": "waiting", "waitingFor": "permission prompt"}


class FakeProcs:
    def __init__(self):
        self.table = {}  # (home, pid) -> start
        self.asked = []
        self.fail = False
        self.sleeping = set()
        self.unsure = set()  # Windows couldn't say whether this distro runs
        self.closed = False

    def awake(self, h):
        return None if h.id in self.unsure else h.id not in self.sleeping

    def starts(self, h, pids):
        self.asked.append((h.id, sorted(pids)))
        return None if self.fail else {p: self.table[h.id, p] for p in pids if (h.id, p) in self.table}

    def tidy(self):
        pass

    def close(self):
        self.closed = True


class World:
    def __init__(self, tmp_path):
        self.homes = [
            Home("wsl", "Test on WSL", tmp_path / "w", "/home/user", False, tmp_path / "w/.claude"),
            Home("windows", "Windows", tmp_path / "c", "C:\\Users\\Jane", True, tmp_path / "c/.claude", drive_prefix="/mnt"),
        ]
        self.wsl, self.win = (h.config_dir / "sessions" for h in self.homes)
        self.db = tmp_path / "index.db"
        self.t = 1798030500.0
        self.procs = FakeProcs()
        self.sent, self.kinds = [], []
        self.live = live.Live(lambda: self.homes, self.db, procs=self.procs, popup=self.show, popup_now=self.show, now=lambda: self.t)

    def show(self, title, text, kind):
        self.sent.append((title, text))
        self.kinds.append(kind)
        return True

    def chat(self, pid=4242, folder=None, alive=True, start="7305013", **kw):
        folder = folder or self.wsl
        put(folder, pid=pid, procStart=start, pidDomain=None, **kw)
        # The clock on /mnt/c is coarse: make sure a rewrite is seen as one.
        self.t_ns = getattr(self, "t_ns", int(self.t) * 10**9) + 10**7
        os.utime(folder / f"{pid}.json", ns=(self.t_ns, self.t_ns))
        home = "windows" if folder == self.win else "wsl"
        if alive:
            self.procs.table[home, pid] = start

    def dated(self, *files):
        """Files the fake clock would have seen written just now. Their real date is another day."""
        for f in files:
            os.utime(f, (self.t, self.t))

    def poll(self, seconds=2):
        self.t += seconds
        self.live.poll()
        return self.live.snapshot()["chats"]

    def states(self, **kw):
        return {(c["home"], c["state"]) for c in self.poll(**kw)}


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))  # not the real popup settings
    return World(tmp_path)


def test_a_killed_chat_that_still_says_busy_is_not_shown(w):
    w.chat(1, status="busy", alive=False)
    w.chat(2, status="busy", start="500")
    w.procs.table["wsl", 2] = "900"  # the pid belongs to another program now
    w.chat(3, status="busy")
    assert [c["state"] for c in w.poll()] == ["working"]


def test_a_dead_chat_is_never_checked_again_until_its_file_changes(w):
    w.chat(1, status="busy", alive=False)
    w.poll()
    for _ in range(5):
        w.poll(6)
    assert w.procs.asked == [("wsl", [1])]
    w.chat(1, status="busy", start="999")  # the pid was reused by a new chat
    assert [c["state"] for c in w.poll()] == ["working"]


def test_living_chats_are_checked_together_every_five_seconds(w):
    w.chat(1, status="busy")
    w.chat(2, status="idle")
    w.chat(3, w.win, status="busy")
    w.poll()
    assert sorted(w.procs.asked) == [("windows", [3]), ("wsl", [1, 2])]
    w.procs.asked.clear()
    w.poll(2)
    w.poll(2)
    assert w.procs.asked == []
    del w.procs.table["wsl", 1]
    assert len(w.poll(2)) == 2
    assert sorted(w.procs.asked) == [("windows", [3]), ("wsl", [1, 2])]


def test_a_clock_set_back_does_not_stop_the_checks(w):
    w.chat(1, status="busy")
    w.poll()
    del w.procs.table["wsl", 1]
    assert w.poll(-3600) == []


def test_a_failed_check_is_status_unknown_without_a_popup(w):
    w.poll()
    w.procs.fail = True
    w.chat(1, **WAIT)
    assert w.states() == {("wsl", "unknown")}
    w.poll(6)
    assert w.sent == []
    w.procs.fail = False
    assert ("wsl", "waiting") in w.states(seconds=6)


def test_an_unreadable_start_time_is_unknown_too(w):
    w.chat(1, status="busy")
    w.procs.table["wsl", 1] = ""
    assert w.states() == {("wsl", "unknown")}


def test_a_pid_from_another_machine_or_container_is_not_checked_here(w, monkeypatch):
    monkeypatch.setattr(live, "_pid_namespace", lambda: "pid:[1]")
    for pid, domain in ((1, "linux:abc:pid:[2]"), (2, "linux:abc:pid:[1]"), (3, "win32:pc")):
        put(w.wsl, pid=pid, status="busy", procStart="5", pidDomain=domain)
        w.procs.table["wsl", pid] = "5"
    w.dated(*w.wsl.iterdir())
    assert sorted((c["pid"], c["state"]) for c in w.poll()) == [(1, "unknown"), (2, "working"), (3, "unknown")]
    old = w.t - 2 * 86400
    os.utime(w.wsl / "1.json", (old, old))
    os.utime(w.wsl / "3.json", (old, old))
    assert [c["pid"] for c in w.poll()] == [2]  # can never be shown dead, so an old one isn't kept forever


def test_a_half_written_file_keeps_the_last_status_for_one_poll(w):
    w.chat(1, status="busy")
    w.poll()
    (w.wsl / "1.json").write_text('{"pid": 1, "sta')
    assert w.states() == {("wsl", "working")}
    assert w.states() == {("wsl", "unknown")}
    w.chat(1, status="idle")
    assert w.states() == {("wsl", "done")}


def test_one_bad_file_does_not_hide_the_others(w):
    (w.wsl).mkdir(parents=True)
    (w.wsl / "9.json").write_text("{{{")
    w.dated(w.wsl / "9.json")
    w.procs.table["wsl", 9] = "1"
    w.chat(1, status="busy")
    w.poll()
    assert {(c["pid"], c["state"]) for c in w.poll()} == {(1, "working"), (9, "unknown")}


def test_no_sessions_folder_means_no_live_chats(w):
    assert w.poll() == []


def test_a_sleeping_distro_is_not_touched(w):
    w.chat(1, status="busy")
    w.procs.sleeping.add("wsl")
    assert w.poll() == [] and w.procs.asked == []


def test_only_changed_files_are_read_again(w, monkeypatch):
    w.chat(1, status="busy")
    w.chat(2, status="busy")
    w.poll()
    read = []
    real = live.status.read
    monkeypatch.setattr(live.status, "read", lambda p: read.append(p.name) or real(p))
    w.poll()
    assert read == []
    w.chat(2, status="idle")
    w.poll()
    assert read == ["2.json"]


# --- popups


def test_popup_when_a_chat_turns_to_waiting_and_stays_there(w):
    w.chat(1, status="busy", cwd="/home/user/app")
    w.poll()
    w.chat(1, **WAIT, statusUpdatedAt=1798030501000)
    w.poll()
    assert w.sent == []  # perhaps answered at once
    w.poll()
    assert w.sent == [("app", "Needs your approval · WSL")]
    for _ in range(5):
        w.poll(6)
    assert len(w.sent) == 1


def test_no_popup_when_answered_before_the_next_poll(w):
    w.poll()
    w.chat(1, **WAIT)
    w.poll()
    w.chat(1, status="busy")
    w.poll()
    w.poll()
    assert w.sent == []


def test_each_wait_gets_its_own_popup(w):
    w.poll()
    for n, waiting_for in enumerate(("permission prompt", "input needed")):
        w.chat(1, status="waiting", waitingFor=waiting_for, statusUpdatedAt=1798030501000 + n)
        w.poll()
        w.poll()
    assert [b for _, b in w.sent] == ["Needs your approval · WSL", "Needs your answer · WSL"]


def test_two_chats_waiting_at_once(w):
    w.poll()
    w.chat(1, **WAIT, cwd="/home/user/one")
    w.chat(2, w.win, **WAIT, cwd="D:\\work\\two")
    w.poll()
    w.poll()
    assert sorted(w.sent) == [("one", "Needs your approval · WSL"), ("two", "Needs your approval · Windows")]


def test_no_popup_for_chats_already_waiting_when_wellkept_starts(w):
    w.chat(1, **WAIT)
    for _ in range(4):
        w.poll()
    assert w.sent == []


def test_no_popup_for_a_dialog_a_finished_chat_or_a_chat_killed_while_waiting(w):
    w.poll()
    w.chat(1, status="waiting", waitingFor="dialog open")
    w.chat(2, status="idle")
    w.chat(3, **WAIT)
    w.poll()
    del w.procs.table["wsl", 3]
    w.poll()  # checked again right before the popup, not 5 seconds later
    w.poll()
    assert w.sent == []


def test_popup_uses_the_chat_title_cleaned_up(w):
    con = index.connect(w.db)
    con.execute("INSERT INTO sessions(path,home,session_id,title) VALUES('x','wsl',?,?)", (SID, "Fix\x1b[31m login\n\x00bug " + "y" * 200))
    con.commit()
    con.close()
    w.poll()
    w.chat(1, **WAIT)
    w.poll()
    w.poll()
    title = w.sent[0][0]
    assert title.startswith("Fix [31m login bug y") and len(title) <= 80 and title.isprintable()


def test_a_popup_that_fails_does_not_stop_the_poller(w):
    def broken(*a):
        raise OSError("no powershell")

    w.live.popup = broken
    w.poll()
    w.chat(1, **WAIT)
    w.poll()
    w.poll()
    assert w.poll()[0]["state"] == "waiting"


# --- what the page gets


def test_order_and_waiting_time(w):
    now = int(w.t * 1000)
    w.chat(1, status="idle")
    w.chat(2, status="busy")
    w.chat(3, **WAIT, statusUpdatedAt=now - 10_000)
    w.chat(4, **WAIT, statusUpdatedAt=now - 60_000)
    w.chat(5, **WAIT, statusUpdatedAt=now + 60_000)  # WSL's clock steps back now and then
    w.chat(6, status="new word")
    got = w.poll()
    assert [c["pid"] for c in got] == [4, 3, 5, 2, 1, 6]
    assert [c["seconds"] for c in got[:3]] == [62, 12, 0]


def test_api_live(w, monkeypatch, tmp_path):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    app = create_app("tok", 1234, homes=w.homes, db_path=w.db, live=w.live)
    con = index.connect(w.db)
    con.execute("INSERT INTO sessions(id,path,home,session_id,title) VALUES(7,'x','wsl',?,'Fix login')", (SID,))
    con.commit()
    con.close()
    c = TestClient(app, base_url="http://127.0.0.1:1234")
    assert c.get("/api/live").status_code == 401
    head = {"X-Wellkept-Token": "tok"}
    assert c.get("/api/live", headers=head).json() == {"ready": False, "chats": []}
    w.chat(1, **WAIT, version="2.1.999")
    w.poll()
    r = c.get("/api/live", headers=head).json()
    (chat,) = r["chats"]
    assert r["ready"] is True
    assert {k: chat[k] for k in ("chat", "title", "home", "state", "need", "untested", "version", "folder")} == {
        "chat": 7, "title": "Fix login", "home": "wsl", "state": "waiting", "need": "approval", "untested": True, "version": "2.1.999", "folder": "app"}


def test_a_broken_index_does_not_break_the_strip(w):
    w.db.write_text("not a database")
    w.chat(1, status="busy")
    assert w.poll()[0]["title"] is None


def test_start_and_close(w):
    w.live.start(every=0.01)
    w.live.close()
    assert w.procs.closed and not w.live.thread.is_alive()


def test_a_new_chat_is_not_shown_before_its_first_check(w):
    """Seen for real: the page asked while PowerShell was still starting, and a healthy chat said "unknown"."""
    w.poll()
    w.chat(1, status="busy")
    seen = []
    real = w.procs.starts
    w.procs.starts = lambda h, pids: seen.append(w.live.snapshot()["chats"]) or real(h, pids)
    assert [c["state"] for c in w.poll()] == ["working"]
    assert seen == [[]]


# --- a chat never disappears while its process is alive (seen in daily use)


def test_a_file_missed_by_one_look_keeps_its_row(w):
    w.chat(1, **WAIT)
    w.poll()
    os.rename(w.wsl / "1.json", w.wsl / "1.away")
    assert w.states() == {("wsl", "waiting")}
    os.rename(w.wsl / "1.away", w.wsl / "1.json")
    assert w.states() == {("wsl", "waiting")}


def test_a_file_that_stays_away_is_unknown_while_the_process_lives_and_gone_after(w):
    w.chat(1, **WAIT)
    w.poll()
    (w.wsl / "1.json").unlink()
    w.poll()
    for _ in range(4):
        assert w.states() == {("wsl", "unknown")}  # "waiting" could be long over
    del w.procs.table["wsl", 1]
    assert w.poll() == []


def test_a_chat_that_exits_goes_at_once(w):
    w.chat(1, status="idle")
    w.poll()
    (w.wsl / "1.json").unlink()
    del w.procs.table["wsl", 1]
    assert w.poll() == []  # not 5 seconds later


def test_a_missing_file_whose_process_cannot_be_checked_is_not_kept_forever(w):
    w.chat(1, status="idle")
    w.poll()
    (w.wsl / "1.json").unlink()
    w.procs.fail = True
    w.poll()
    assert w.poll() == []


def test_a_row_is_never_hidden_during_a_new_check(w):
    w.chat(1, status="busy")
    w.poll()
    seen = []
    real = w.procs.starts
    w.procs.starts = lambda h, pids: seen.append(len(w.live.snapshot()["chats"])) or real(h, pids)
    (w.wsl / "1.json").rename(w.wsl / "x")
    w.poll()
    w.poll(6)
    assert seen and set(seen) == {1}


def test_a_changed_file_brings_a_chat_wrongly_taken_for_dead_back(w):
    w.chat(1, status="busy", alive=False)
    assert w.poll() == []
    w.chat(1, status="idle")  # somebody wrote it, so it lives
    assert len(w.poll()) == 1


def test_an_old_idle_chat_stays_when_one_check_fails(w):
    w.chat(1, status="idle")
    old = w.t - 3 * 86400
    os.utime(w.wsl / "1.json", (old, old))
    assert len(w.poll()) == 1
    w.procs.fail = True
    assert w.states(seconds=6) == {("wsl", "unknown")}


def test_one_odd_read_keeps_the_last_state_and_sends_no_popup(w):
    w.poll()
    w.chat(1, **WAIT)
    w.poll()
    w.chat(1, status="odd")
    assert w.states() == {("wsl", "waiting")} and w.sent == []
    assert w.states() == {("wsl", "unknown")} and w.sent == []


def test_a_bad_look_does_not_repeat_a_popup(w):
    w.poll()
    w.chat(1, **WAIT)
    w.poll()
    w.poll()
    assert len(w.sent) == 1
    (w.wsl / "1.json").write_text("{")
    w.poll()
    w.chat(1, **WAIT)
    for _ in range(3):
        w.poll()
    assert len(w.sent) == 1


# --- Done and Idle


def test_done_only_right_after_a_turn_then_idle(w):
    w.chat(1, status="busy")
    w.poll()
    w.chat(1, status="idle", statusUpdatedAt=int(w.t * 1000))
    assert w.states() == {("wsl", "done")}
    assert w.states(seconds=200) == {("wsl", "done")}
    assert w.states(seconds=200) == {("wsl", "idle")}


def test_a_chat_that_is_just_open_is_idle(w):
    w.chat(1, status="idle", statusUpdatedAt=int(w.t * 1000))
    assert w.states() == {("wsl", "idle")}
    w.chat(1, status="waiting", waitingFor="dialog open")
    w.poll()
    w.chat(1, status="idle", statusUpdatedAt=int(w.t * 1000))  # only a dialog closed
    assert w.states() == {("wsl", "idle")}


# --- sound setting


def test_the_sound_setting(w, monkeypatch, tmp_path):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    c = TestClient(create_app("tok", 1234, homes=w.homes, db_path=w.db, live=w.live), base_url="http://127.0.0.1:1234")
    head = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"}
    sound = lambda: c.get("/api/settings", headers=head).json()["popup"]["approval"]["sound"]  # noqa: E731
    save = lambda x: c.post("/api/live/sound", json={"kind": "approval", "sound": x}, headers=head)  # noqa: E731
    assert sound() == "knock"
    assert save("doorbell").json() == {"sound": "doorbell"} and sound() == "doorbell"
    f = tmp_path / "wk" / "settings.json"
    assert json.loads(f.read_text()) == {"sound_approval": "doorbell"} and mode_is(f, 0o600)
    assert save("../x.wav").status_code == 422 and sound() == "doorbell"
    for odd in ('"loud"', "true", "[]", "null"):
        f.write_text('{"sound_approval": %s, "later": 1}' % odd)
        assert sound() == "knock"
    save("off")
    assert json.loads(f.read_text()) == {"sound_approval": "off", "later": 1}
    f.chmod(0o644)
    save("windows")
    assert mode_is(f, 0o600)  # made private again
    f.write_text("{broken")
    assert sound() == "knock"
    assert save("off").status_code == 409
    assert f.read_text() == "{broken"


def test_the_sound_preview(w, monkeypatch, tmp_path):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    played = []
    monkeypatch.setattr(live.popups, "preview", lambda s, kind: played.append(s) or s != "windows")
    c = TestClient(create_app("tok", 1234, homes=w.homes, db_path=w.db, live=w.live), base_url="http://127.0.0.1:1234")
    head = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"}
    play = lambda x, h=head: c.post("/api/live/sound/play", json={"kind": "approval", "sound": x}, headers=h)  # noqa: E731
    assert play("doorbell").json() == {"played": True} and play("windows").json() == {"played": False}
    assert play("/etc/passwd").status_code == 422 and play("off").status_code == 422
    assert play("knock", {"Origin": "http://127.0.0.1:1234"}).status_code == 401
    assert played == ["doorbell", "windows"] and not (tmp_path / "wk" / "settings.json").exists()


# --- found by /code-review


def test_one_failed_check_does_not_repeat_a_popup(w):
    w.poll()
    w.chat(1, w.win, **WAIT)
    w.poll()
    w.poll()
    assert len(w.sent) == 1
    w.procs.fail = True
    assert w.states(seconds=6) == {("windows", "unknown")}
    w.procs.fail = False
    for _ in range(4):
        w.poll(6)
    assert len(w.sent) == 1
    w.chat(1, w.win, status="busy")
    w.poll()
    w.chat(1, w.win, **WAIT, statusUpdatedAt=int(w.t * 1000))  # a new wait still gets its own
    w.poll()
    w.poll()
    assert len(w.sent) == 2


def test_two_odd_reads_do_not_repeat_a_popup(w):
    w.poll()
    w.chat(1, **WAIT)
    w.poll()
    w.poll()
    w.chat(1, status="odd")
    w.poll()
    assert w.states() == {("wsl", "unknown")}
    w.chat(1, **WAIT)
    for _ in range(3):
        w.poll()
    assert len(w.sent) == 1


def test_already_waiting_at_start_gets_no_popup_even_if_the_first_check_failed(w):
    w.chat(1, **WAIT)
    w.procs.fail = True
    w.poll()
    w.procs.fail = False
    for _ in range(4):
        w.poll(6)
    assert w.states() == {("wsl", "waiting")} and w.sent == []


def test_not_knowing_whether_wsl_runs_keeps_the_rows_and_touches_nothing(w):
    w.poll()
    w.chat(1, **WAIT)
    w.poll()
    w.poll()
    assert len(w.sent) == 1
    w.procs.unsure = {"wsl"}
    w.procs.asked.clear()
    assert w.states(seconds=6) == {("wsl", "unknown")}
    assert w.states(seconds=6) == {("wsl", "unknown")} and w.procs.asked == []  # a look could start WSL
    w.procs.unsure = set()
    for _ in range(3):
        w.poll(6)
    assert w.states() == {("wsl", "waiting")} and len(w.sent) == 1
    w.procs.sleeping = {"wsl"}
    assert w.poll() == []


def test_not_knowing_at_the_start_counts_as_not_looked_yet(w):
    w.chat(1, **WAIT)
    w.procs.unsure = {"wsl"}
    assert w.poll() == []
    w.procs.unsure = set()
    for _ in range(3):
        w.poll()
    assert w.states() == {("wsl", "waiting")} and w.sent == []


def test_a_broken_character_in_one_folder_name_does_not_hide_the_others(w):
    w.chat(1, status="busy", cwd="/home/u/a\ud83d", version="2\udc00")
    w.chat(2, **WAIT)
    w.poll()
    c = TestClient(create_app("tok", 1234, homes=w.homes, db_path=w.db, live=w.live), base_url="http://127.0.0.1:1234")
    r = c.get("/api/live", headers={"X-Wellkept-Token": "tok"})
    assert r.status_code == 200
    assert {(x["state"], x["cwd"]) for x in r.json()["chats"]} >= {("working", "/home/u/a?")} and len(r.json()["chats"]) == 2


# --- which chats run right now, for a dialog that warns about them ---------------------------------


@pytest.mark.parametrize("side", ["wsl", "windows"])
def test_running_asks_the_processes_not_the_files(w, side):
    folder, h = (w.wsl, w.homes[0]) if side == "wsl" else (w.win, w.homes[1])
    for pid in (1, 2, 3, 4):  # like four files left in a real project: "busy", and long gone
        w.chat(pid, folder, status="busy", alive=False)
    w.chat(5, folder, status="busy", start="500")
    w.procs.table[side, 5] = "900"  # another program has this pid now
    assert w.live.running(h) == ([], True)  # also before the first poll
    w.chat(6, folder, status="busy")
    assert [s.pid for s in w.live.running(h)[0]] == [6]
    w.poll()
    del w.procs.table[side, 6]  # it ended after the last look
    assert w.live.running(h) == ([], True)


def test_running_does_not_ask_twice_about_a_dead_one(w):
    w.chat(1, alive=False)
    w.poll()
    w.procs.asked.clear()
    assert w.live.running(w.homes[0]) == ([], True) and w.procs.asked == []


def test_running_says_when_it_cannot_tell(w):
    h = w.homes[0]
    assert w.live.running(h) == ([], False)  # no sessions folder
    w.chat(1)
    w.procs.fail = True
    assert w.live.running(h) == ([], False)
    w.procs.fail = False
    w.procs.sleeping.add(h.id)
    assert w.live.running(h) == ([], False)


def test_one_file_it_cannot_judge_does_not_hide_a_running_chat(w):
    w.chat(1, status="busy")
    (w.wsl / "7.json").write_text("{ half")
    assert [s.pid for s in w.live.running(w.homes[0])[0]] == [1] and w.live.running(w.homes[0])[1]  # 7 isn't running
    w.procs.table["wsl", 7] = "1"
    found, sure = w.live.running(w.homes[0])
    assert [s.pid for s in found] == [1] and not sure


# --- wellkept on Windows runs too: only that one shows popups (it sees every WSL, a WSL one only its own)


def windows_runs(w, run=None, alive="777"):
    f = w.homes[1].root / ".wellkept" / "run.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(run if run is not None else json.dumps({"pid": 50, "started": "777", "port": 1, "token": "never-used"}))
    if alive is not None:
        w.procs.table["windows", 50] = alive


def needs_me(w, waiting_for="permission prompt"):
    w.poll()  # what waits at the first look is never told
    w.chat(1, status="waiting", waitingFor=waiting_for)
    w.poll()
    w.poll()
    return len(w.sent)


@pytest.mark.parametrize("what", ["permission prompt", "input needed"])
def test_no_second_popup_when_wellkept_on_windows_shows_it(w, what):
    windows_runs(w)
    assert needs_me(w, what) == 0
    assert [c["state"] for c in w.poll()] == ["waiting"]  # the bell still says so
    w.procs.table.pop(("windows", 50))  # stopped: from now on they are ours again, not the old one late
    w.poll()
    assert w.sent == []
    w.chat(2, status="busy")
    w.poll()
    w.chat(2, status="waiting", waitingFor=what)
    w.poll()
    w.poll()
    assert len(w.sent) == 1


@pytest.mark.parametrize(
    "run,alive",
    [
        (None, None),  # it crashed and left its file
        (None, "900"),  # its pid belongs to another program now
        (None, ""),  # Windows won't say
        ("{", "777"),
        ("[]", "777"),
        ('{"pid": 50}', "777"),  # an older wellkept: can't be sure it's that process
        ('{"pid": "50", "started": "777"}', "777"),
        ('{"pid": true, "started": "777"}', "777"),
        ('{"pid": 50, "started": ""}', ""),
    ],
)
def test_when_it_isnt_sure_the_popup_is_shown(w, run, alive):
    """Two popups are better than none."""
    windows_runs(w, run, alive)
    assert needs_me(w) == 1


def test_a_failed_question_shows_the_popup(w, monkeypatch):
    windows_runs(w)
    ask = w.procs.starts
    monkeypatch.setattr(w.procs, "starts", lambda h, pids: None if h.windows else ask(h, pids))
    assert needs_me(w) == 1


def test_the_one_on_windows_never_holds_back(w):
    """Its own run.json names itself."""
    windows_runs(w)
    w.homes = [Home("windows", "Windows", w.homes[1].root, "C:\\Users\\Jane", True, w.homes[1].config_dir)]
    w.poll()
    w.chat(1, w.win, **WAIT)
    w.poll()
    w.poll()
    assert len(w.sent) == 1


def test_windows_is_only_asked_when_a_popup_is_due(w):
    windows_runs(w)
    w.chat(1, status="busy")
    w.poll()
    w.poll(6)
    assert not [a for a in w.procs.asked if a[0] == "windows"]


# --- each popup its own kind, a reminder, and "finished"


def ms(w):
    return int(w.t * 1000)


def test_approval_and_a_question_are_different_popups(w):
    prefs.save(popup_approval="off")
    w.poll()
    for waiting_for in ("permission prompt", "input needed"):
        w.chat(1, status="waiting", waitingFor=waiting_for, statusUpdatedAt=ms(w))
        w.poll()
        w.poll()
    assert w.kinds == ["answer"]


def test_one_reminder_when_it_still_waits(w):
    prefs.save(popup_still="on", after_still="5")
    w.poll()
    w.chat(1, **WAIT, cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    w.poll()
    w.poll(200)
    assert w.kinds == ["approval"]
    w.poll(100)
    assert w.kinds == ["approval", "still"] and w.sent[1] == ("app", "Still needs your approval, for 5 min · WSL")
    w.poll(3000)
    assert len(w.sent) == 2  # once, not every five minutes


def test_no_reminder_unless_you_want_it_nor_after_you_answered(w):
    w.poll()
    w.chat(1, **WAIT, statusUpdatedAt=ms(w))
    w.poll()
    w.poll()
    w.poll(900)
    assert w.kinds == ["approval"]  # off at first
    prefs.save(popup_still="on")
    w.poll()
    assert w.kinds == ["approval"]  # the moment for that one is over
    w.chat(1, status="busy", statusUpdatedAt=ms(w))
    w.poll(900)
    assert w.kinds == ["approval"]


def test_a_chat_that_waited_long_before_wellkept_started_gets_no_reminder(w):
    prefs.save(popup_still="on")
    w.chat(1, **WAIT, statusUpdatedAt=ms(w) - 3_600_000)
    w.chat(2, **WAIT, statusUpdatedAt=ms(w))
    w.poll()
    w.poll(700)
    assert w.kinds == ["still"]  # only the second


def turn(w, seconds, **end):
    """Claude works that long, then the chat is idle."""
    w.chat(1, status="busy", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    w.poll(seconds - 2)
    w.chat(1, **{"status": "idle", "cwd": "/home/user/app", "statusUpdatedAt": ms(w), **end})
    w.poll()


def test_finished_only_after_a_long_turn(w):
    prefs.save(popup_finished="on")
    w.poll()
    turn(w, 120)
    w.poll()
    assert w.sent == []  # under five minutes
    turn(w, 720)
    assert w.sent == []  # perhaps it goes on at once
    w.poll()
    assert w.sent == [("app", "Finished after 12 min · WSL")] and w.kinds == ["finished"]
    for _ in range(3):
        w.poll(6)
    assert len(w.sent) == 1


def test_finished_is_off_at_first_and_can_mean_every_turn(w):
    w.poll()
    turn(w, 720)
    w.poll()
    assert w.sent == []
    prefs.save(popup_finished="on", after_finished="0")
    w.poll()
    assert w.sent == []  # that turn is over
    turn(w, 40)
    w.poll()
    assert w.sent == [("app", "Finished after 40 s · WSL")]


def test_finished_counts_from_your_last_answer(w):
    prefs.save(popup_finished="on")
    w.poll()
    w.chat(1, status="busy", statusUpdatedAt=ms(w))
    w.poll(600)
    w.chat(1, **WAIT, statusUpdatedAt=ms(w))
    w.poll(600)
    turn(w, 60)  # you just answered, so you are there
    w.poll()
    assert "finished" not in w.kinds


def test_no_finished_when_it_goes_on_ends_or_was_stopped_by_you_at_a_question(w):
    prefs.save(popup_finished="on")
    w.poll()
    turn(w, 720)
    w.chat(1, status="busy", statusUpdatedAt=ms(w))  # its next turn began by itself
    w.poll()
    w.poll(720)
    w.chat(1, **WAIT, statusUpdatedAt=ms(w))
    w.poll()
    w.chat(1, status="idle", statusUpdatedAt=ms(w))
    w.poll()
    w.poll()
    turn(w, 720)
    del w.procs.table["wsl", 1]  # closed
    w.poll()
    assert "finished" not in w.kinds


def test_a_look_that_fails_in_the_middle_does_not_start_the_count_again(w):
    prefs.save(popup_finished="on")
    w.poll()
    w.chat(1, status="busy", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll(400)
    (w.wsl / "1.json").write_text("{half")
    w.poll()
    w.poll()
    w.chat(1, status="shell", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    w.chat(1, status="idle", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    w.poll()
    assert w.kinds == ["finished"]


# --- how a turn ended: the end of the chat's own file (measured)


def said(w, *lines, after=0):
    """The end of chat 1's file. `after`: ms after now."""
    f = w.homes[0].config_dir / "projects/-home-user-app" / f"{SID}.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    at = datetime.fromtimestamp(w.t + after / 1000, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    with f.open("a") as out:
        out.writelines(json.dumps({"timestamp": at, **x}) + "\n" for x in lines)


LIMIT = "You've hit your 5-hour limit · resets 8pm (Asia/Karachi)"


def failed(text=LIMIT, **more):
    return {"type": "assistant", "isSidechain": False, "error": "rate_limit", "isApiErrorMessage": True, "message": {"model": "<synthetic>", "content": [{"type": "text", "text": text}]}, **more}


ASKED = {"type": "user", "isSidechain": False, "message": {"content": "Fix the login page"}}
OK = {"type": "assistant", "isSidechain": False, "message": {"content": [{"type": "text", "text": "Done."}]}}
STOPPED = {"type": "user", "isSidechain": False, "message": {"content": [{"type": "text", "text": "[Request interrupted by user for tool use]"}]}}
AFTER = [{"type": "system", "subtype": "informational", "content": "x"}, {"type": "last-prompt"}]


def ends(w, *lines, seconds=720):
    w.chat(1, status="busy", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    said(w, ASKED)
    w.poll(seconds - 2)
    w.chat(1, status="idle", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    said(w, *lines, *AFTER)  # Claude Code writes it about 0.1 s after "idle"
    w.poll()
    w.poll()


def test_stopped_by_an_error_says_what_claude_code_says(w):
    prefs.save(popup_error="on", popup_finished="on")
    w.poll()
    ends(w, failed(), seconds=20)  # also after a short turn
    assert w.sent == [("app", f"Stopped: {LIMIT} · WSL")] and w.kinds == ["error"]
    ends(w, OK)
    assert w.kinds == ["error", "finished"]


def test_without_its_own_popup_an_error_is_told_by_finished_and_never_as_finished(w):
    w.poll()
    ends(w, failed())
    assert w.sent == []  # both are off at first
    prefs.save(popup_finished="on")
    ends(w, failed("API Error: 500 Internal server error."))
    assert w.sent == [("app", "Stopped after 12 min: API Error: 500 Internal server error. · WSL")] and w.kinds == ["finished"]
    ends(w, failed(), seconds=20)
    assert len(w.sent) == 1


def test_no_popup_after_you_stopped_it(w):
    prefs.save(popup_error="on", popup_finished="on")
    w.poll()
    ends(w, STOPPED)
    assert w.sent == []


def test_an_old_error_or_a_helpers_is_not_this_turns(w):
    prefs.save(popup_error="on")
    said(w, failed())
    w.poll(60)
    w.poll()
    ends(w, OK, failed(isSidechain=True))
    w.chat(1, status="busy", cwd="/home/user/app", statusUpdatedAt=ms(w) + 1000)  # Esc at once: nothing is written
    w.poll()
    w.chat(1, status="idle", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    w.poll()
    assert w.sent == []
    ends(w, failed(), seconds=10)
    w.poll(30)
    w.chat(1, status="busy", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    w.chat(1, status="idle", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    w.poll()
    assert len(w.sent) == 1


def test_an_errors_text_is_one_short_line_without_keys(w):
    prefs.save(popup_error="on")
    w.poll()
    key = "sk-ant-api03-" + "Ab1" * 20
    ends(w, failed(f"API Error: bad key {key}\nsecond line " + "x" * 300))
    ends(w, failed("API Error: " + "long " * 80))
    first, second = (t for _, t in w.sent)
    assert key not in first and "second line" not in first and "\n" not in first
    assert len(second) < 160 and "…" in second


def test_an_unreadable_chat_file_is_just_finished(w):
    prefs.save(popup_error="on", popup_finished="on")
    w.poll()
    ends(w, {"type": "assistant", "isApiErrorMessage": True, "message": "?"})
    assert w.kinds == ["finished"]


def test_an_error_right_after_your_answer_is_told(w):
    prefs.save(popup_error="on", popup_finished="on", after_finished="0")
    w.poll()
    w.chat(1, status="busy", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    w.chat(1, **WAIT, cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    w.poll()
    said(w, failed())
    w.chat(1, status="idle", cwd="/home/user/app", statusUpdatedAt=ms(w))  # it worked for a moment that no look saw
    w.poll()
    w.poll()
    assert w.kinds == ["approval", "error"]
    w.poll(60)
    said(w, ASKED, failed("API Error: 500"))
    w.chat(1, status="idle", cwd="/home/user/app", statusUpdatedAt=ms(w))
    w.poll()
    w.poll()
    w.poll()
    assert w.kinds == ["approval", "error", "error"] and "500" in w.sent[-1][1]


def test_an_error_that_was_there_before_us_or_belongs_to_the_last_turn_is_not_told(w):
    prefs.save(popup_error="on")
    w.chat(1, status="idle", cwd="/home/user/app", statusUpdatedAt=ms(w))
    said(w, failed(), after=60)  # written just after "idle"
    w.poll()
    w.poll()
    w.poll(60)
    w.chat(1, status="idle", cwd="/home/user/app", statusUpdatedAt=ms(w))  # a menu was opened and closed
    w.poll()
    w.poll()
    assert w.sent == []


@pytest.mark.parametrize("last", [ASKED, {"type": "user", "message": {"content": [{"type": "text", "text": "Fix it"}]}}])
def test_no_finished_when_nobody_answered(w, last):
    prefs.save(popup_finished="on")
    w.poll()
    ends(w, last)  # Esc before Claude's first word: only your message is there
    assert w.sent == []


def test_finished_after_a_command_that_leaves_no_reply(w):
    prefs.save(popup_finished="on")
    w.poll()
    ends(w, {"type": "user", "isCompactSummary": True, "message": {"content": "This session is being continued"}}, {"type": "user", "message": {"content": "<local-command-stdout>Compacted</local-command-stdout>"}})
    assert w.kinds == ["finished"]


def test_a_pinned_chat_is_told_by_the_install_it_was_pinned_in(w):
    prefs.save(popup_pinned="on", popup_guard="on")
    windows_runs(w)
    assert w.live.tell("guard", "a", "b", "WSL") is None and w.sent == []
    assert w.live.tell("pinned", "a", "b", "WSL") is True and w.sent == [("a", "b · WSL")]


def test_a_popup_that_could_not_be_shown_is_known_when_asked(w, monkeypatch):
    prefs.save(popup_pinned="on")
    w.live.popup_now = lambda *a: False
    assert w.live.tell("pinned", "a", "b", "WSL", wait=True) is False
    w.live.popup_now = lambda *a: 1 / 0
    assert w.live.tell("pinned", "a", "b", "WSL", wait=True) is False
