"""From Windows, just looking at \\\\wsl.localhost\\Ubuntu\\... starts a stopped Ubuntu. So wellkept
asks Windows first, leaves a stopped distro alone, and shows what it last knew.

Here a folder plays the distro. While it is "stopped", every system call into it is recorded."""

import builtins
import io
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import settle
from fastapi.testclient import TestClient

from wellkept import homes as homes_mod
from wellkept import index, writes, wsl
from wellkept.features import archive, global_edit, memory_manager
from wellkept.homes import Home
from wellkept.server import create_app

FIX = Path(__file__).resolve().parent / "fixtures" / "cc-2.1.355" / "homes"
CALLS = ("stat", "lstat", "scandir", "listdir", "open", "readlink", "rename", "replace", "unlink", "remove", "mkdir", "rmdir", "chmod", "utime", "link")


class World:
    def __init__(self, tmp_path, monkeypatch):
        self.tmp, self.running, self.asked, self.touched = tmp_path, ["Ubuntu"], 0, []
        self.share = tmp_path / "Ubuntu"
        root = self.share / "home/user"
        shutil.copytree(FIX / "wsl", root)
        shutil.copytree(FIX / "windows", tmp_path / "c")
        mine = root / ".claude/skills/mine"  # one of the user's own
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("---\nname: mine\ndescription: Use when testing.\n---\nHi\n")
        (tmp_path / "c/.claude/CLAUDE.md").write_text("Be kind.\n")
        # Windows Claude Code was once started in a folder inside WSL.
        goose = self.share / "home/user/goose"
        (goose / ".claude").mkdir(parents=True)
        (goose / "CLAUDE.md").write_text("Goose rules.\n")
        (goose / ".claude/settings.json").write_text('{"cleanupPeriodDays": 5}')
        cj = tmp_path / "c/.claude.json"
        data = json.loads(cj.read_text())
        data.setdefault("projects", {})[str(goose)] = {"mcpServers": {"kiwi": {"command": "kiwi"}}}
        cj.write_text(json.dumps(data))
        self.wsl = Home("wsl:Ubuntu", "Ubuntu on WSL", root, "/home/user", False, root / ".claude", posix_prefix=str(self.share))
        self.win = Home("windows", "Windows", tmp_path / "c", "C:\\Users\\user", True, tmp_path / "c/.claude", drive_prefix=None if os.name == "nt" else str(tmp_path / "mnt"))
        self.db = tmp_path / "i.db"
        self.goose = str(goose)

        monkeypatch.setattr(homes_mod, "running_distros", self.ask)
        monkeypatch.setattr(wsl, "distro_of", lambda p: "Ubuntu" if self.inside(p) else None)
        # What wellkept lets the distro do (stat, chmod) is done here: the folder's paths are real ones.
        monkeypatch.setattr(wsl, "run", lambda distro, *argv: "644\n" * len(argv[5:]) if os.name == "nt" else subprocess.run(argv, capture_output=True, check=True, text=True).stdout)
        for name in CALLS:
            self.watch(monkeypatch, os, name)
        for mod in (io, builtins):
            self.watch(monkeypatch, mod, "open")

    def inside(self, p):
        p = str(p)
        return p == str(self.share) or p.startswith(str(self.share) + os.sep)

    def ask(self):
        self.asked += 1
        return self.running

    def watch(self, monkeypatch, mod, name):
        real = getattr(mod, name)

        def call(*a, **k):
            if self.running != ["Ubuntu"]:
                self.touched += [f"{name} {p}" for p in a[:2] if isinstance(p, (str, os.PathLike)) and self.inside(p)]
            return real(*a, **k)

        monkeypatch.setattr(mod, name, call)

    def stop(self, answer=()):
        settle()  # a read under way was let in rightly; it would be recorded as a touch
        self.running = None if answer is None else list(answer)
        wsl.reset_answer()  # as if the last answer were too old

    def start(self):
        settle()
        self.running = ["Ubuntu"]
        wsl.reset_answer()

    def client(self, homes=None):
        self.app = create_app("tok", 1234, homes=homes or [self.win, self.wsl], db_path=self.db)
        return TestClient(self.app, base_url="http://127.0.0.1:1234", headers={"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"})


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    wsl.forget_all()
    yield World(tmp_path, monkeypatch)
    wsl.forget_all()


# --- the gate itself ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path, distro",
    [
        (r"\\wsl.localhost\Ubuntu\home\user", "Ubuntu"),
        ("//wsl.localhost/Ubuntu/home/user/goose", "Ubuntu"),
        (r"\\WSL$\Debian", "Debian"),
        (r"\\?\UNC\wsl.localhost\Ubuntu\home", "Ubuntu"),
        (r"C:\Users\user", None),
        ("/home/user/wsl.localhost/x", None),
        (r"\\server\share\x", None),
    ],
)
def test_which_distro_a_path_is_in(path, distro):
    assert wsl.distro_of(path) == distro


def test_windows_is_asked_often_enough_but_not_for_every_file(w):
    assert wsl.FRESH <= 2
    for _ in range(50):
        wsl.check(w.wsl.root)
    assert w.asked == 1
    w.stop()
    with pytest.raises(wsl.Stopped):
        wsl.check(w.wsl.root)
    wsl.check(w.win.root)  # Windows' own files need no question
    assert w.asked == 2


def test_an_old_answer_is_asked_again(w, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(wsl, "now", lambda: t[0])
    assert wsl.running("ubuntu") is True  # Windows doesn't mind the case
    w.running = []
    assert wsl.running("Ubuntu") is True
    t[0] += wsl.FRESH + 0.01
    assert wsl.running("Ubuntu") is False
    w.running = None
    t[0] += wsl.FRESH + 0.01
    assert wsl.running("Ubuntu") is None
    with pytest.raises(wsl.Stopped):  # not knowing is no reason to risk starting it
        wsl.check(w.wsl.root)


# --- pages --------------------------------------------------------------------------------------


def pages(c, fresh=True):
    f = {"fresh": True} if fresh else {}
    return {p: c.get(f"/api/{p}", params=f).json() for p in ("inventory", "memory", "retention")}


def names(got):
    return {
        "inventory": sorted(i["id"] for i in got["inventory"]["items"]),
        "memory": sorted(n["id"] for n in got["memory"]["notes"]),
        "retention": sorted(x["id"] for x in got["retention"]["chats"]),
        "rules": got["retention"]["shorteners"],
        "homes": [h["id"] for h in got["inventory"]["homes"]],
        "badges": sorted(b["text"] for i in got["inventory"]["items"] for b in i["badges"]),
        "global": [g["text"] for g in got["memory"]["global"]],
        "lost": got["retention"]["lost_pins"],
    }


@pytest.mark.parametrize("answer", [[], ["Debian"], None])
def test_a_stopped_distro_is_never_touched_and_its_last_data_stays(w, answer):
    index.update(w.db, [w.win, w.wsl])
    c = w.client()
    before = pages(c)
    assert not any(p["stopped"] for p in before.values())
    assert any("Goose" in (i["project"] or "") or i["project"] == w.goose for i in before["inventory"]["items"])
    w.stop(answer)
    after = pages(c)
    assert w.touched == []
    assert names(after) == names(before)
    for p in after.values():
        [s] = p["stopped"]
        assert s["name"] == "Ubuntu" and s["sure"] is (answer is not None)
        assert abs(s["at"] - before["inventory"]["generated_at"]) < 30
    w.start()
    (w.wsl.config_dir / "CLAUDE.md").write_text("New after the start.\n")
    again = pages(c)
    assert not any(p["stopped"] for p in again.values())
    assert "New after the start.\n" in names(again)["global"]


def test_the_rest_of_a_page_is_still_read(w):
    c = w.client()
    pages(c)
    w.stop()
    (w.win.config_dir / "CLAUDE.md").write_text("Changed on Windows.\n")
    assert "Changed on Windows.\n" in names(pages(c))["global"] and w.touched == []


def test_wellkept_starting_while_ubuntu_is_stopped(w):
    """Step 8, B: the only trace of WSL was one project in the Windows ~/.claude.json, and that woke it."""
    for drive in "cd":  # plugged in, or a folder there is only out of reach
        (w.tmp / "mnt" / drive / "x").mkdir(parents=True, exist_ok=True)
    w.stop()
    c = w.client([w.win])
    got = pages(c)
    for p in ("chats", "watch", "live", "trash", "memory/trash", "chats/forks", "reading"):
        assert c.get(f"/api/{p}").status_code == 200
    c.post("/api/chats/reindex")
    assert w.touched == []
    items = got["inventory"]["items"]
    assert any(i["name"] == "kiwi" for i in items)  # that one is written on the Windows side
    assert not any("missing" in b["text"] for i in items if i["project"] == w.goose for b in i["badges"])
    assert len(got["inventory"]["homes"][0]["gone"]) == sum(1 for p in json.loads((w.win.root / ".claude.json").read_text())["projects"] if p != w.goose)
    assert got["inventory"]["stopped"] == [{"name": "Ubuntu", "at": None, "sure": True}]
    w.start()
    assert any(i["project"] == w.goose and i["name"] == "CLAUDE.md" for i in pages(c)["inventory"]["items"])


def test_a_distro_that_stops_during_a_read_never_leaves_half_a_page(w, monkeypatch):
    c = w.client()
    before = names(pages(c))
    real, seen = wsl.check, []

    def check(p):
        if wsl.distro_of(p):
            seen.append(p)
            if len(seen) == 40:
                w.stop()
        return real(p)

    monkeypatch.setattr(wsl, "check", check)
    assert names(pages(c)) == before
    assert len(seen) >= 40


def test_one_read_error_still_shows(w, monkeypatch):
    """Only a stopped distro falls back to old data: a real fault is not hidden."""
    monkeypatch.setattr(memory_manager, "_folder", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        memory_manager.build([w.win, w.wsl])


def test_what_was_known_before_a_write_is_not_shown_after_it(w):
    """A deleted note must not come back because Ubuntu stopped right after the delete."""
    c = w.client()
    got = pages(c)
    note = next(n for n in got["memory"]["notes"] if n["home"] == "wsl:Ubuntu")
    p = c.post("/api/memory/delete/preview", json={"note": note["id"]}).json()
    r = c.post("/api/memory/delete/apply", json={"confirm_id": p["confirm_id"], "acknowledged": [x["code"] for x in p["warnings"]]})
    assert r.status_code == 200
    w.stop()
    after = pages(c)
    assert note["id"] not in [n["id"] for n in after["memory"]["notes"]] and w.touched == []
    assert after["memory"]["stopped"] == [{"name": "Ubuntu", "at": None, "sure": True}]


def test_a_write_on_windows_keeps_the_wsl_data(w):
    c = w.client()
    before = pages(c)
    w.stop()
    sha = next(g["sha"] for g in before["memory"]["global"] if g["home"] == "windows")
    p = c.post("/api/global/preview", json={"home": "windows", "text": "Be very kind.\n", "basis": sha}).json()
    assert c.post("/api/global/apply", json={"confirm_id": p["confirm_id"]}).status_code == 200
    after = pages(c, fresh=False)
    assert names(after)["memory"] == names(before)["memory"] and "Be very kind.\n" in names(after)["global"]
    skill = w.win.config_dir / "skills/mine"
    assert not skill.exists() and w.touched == []


def test_a_windows_edit_works_though_its_twin_is_asleep(w):
    twin = w.win.config_dir / "skills/mine"
    twin.mkdir(parents=True)
    (twin / "SKILL.md").write_text("---\nname: mine\ndescription: Use when testing.\n---\nHi\n")
    c = w.client()
    it = next(i for i in pages(c)["inventory"]["items"] if i["name"] == "mine" and i["home"] == "windows")
    w.stop()
    f = c.post("/api/inventory/text", json={"item": it["id"]}).json()
    r = c.post("/api/inventory/edit/preview", json={"item": it["id"], "text": f["text"] + "more\n", "basis": f["sha"]})
    assert r.status_code == 200 and w.touched == []
    assert [e["home_label"] for e in r.json()["reach"]["elsewhere"]] == ["Ubuntu on WSL"]  # as last known


# --- chats, kept copies, trash, the open-chats bell -----------------------------------------------


def test_the_chat_index_keeps_the_chats_of_a_stopped_distro(w):
    c = w.client()
    c.post("/api/chats/reindex")
    ids = lambda: sorted(s["id"] for s in c.get("/api/chats").json()["sessions"])
    before = ids()
    assert c.get("/api/chats").json()["stopped"] == []
    w.stop()
    got = c.post("/api/chats/reindex").json()
    assert got["index"]["last"]["removed"] == 0 and ids() == before
    for p in ("chats", "watch"):
        [s] = c.get(f"/api/{p}").json()["stopped"]
        assert s["name"] == "Ubuntu" and time.time() - s["at"] < 30
    assert w.touched == []


def test_the_index_keeps_chats_when_the_distro_stops_halfway(w, monkeypatch):
    index.update(w.db, [w.win, w.wsl])
    real, seen = wsl.check, []

    def check(p):
        if wsl.distro_of(p):
            seen.append(p)
            if len(seen) == 4:
                w.stop()
            if len(seen) == 9:
                w.start()  # and it's back before the read is over
        return real(p)

    monkeypatch.setattr(wsl, "check", check)
    assert index.update(w.db, [w.win, w.wsl])["removed"] == 0


def wsl_chat(c):
    return next(x for x in c.get("/api/retention", params={"fresh": True}).json()["chats"] if x["home"] == "wsl:Ubuntu")


def test_a_kept_chat_is_not_called_deleted(w, capsys):
    index.update(w.db, [w.win, w.wsl])
    c = w.client()
    chat = wsl_chat(c)
    p = c.post("/api/retention/keep/preview", json={"chat": chat["id"]}).json()
    assert c.post("/api/retention/keep/apply", json={"confirm_id": p["confirm_id"]}).status_code == 200
    before = c.get("/api/retention", params={"fresh": True}).json()
    w.stop()
    capsys.readouterr()
    archive.refresh([w.win, w.wsl], w.db)
    assert "Traceback" not in capsys.readouterr().err  # every 10 minutes: not news
    after = c.get("/api/retention", params={"fresh": True}).json()
    assert after["kept"] == before["kept"] == [] and after["lost_pins"] == []
    assert next(x for x in after["chats"] if x["id"] == chat["id"])["kept"]["changed_since"] is False
    r = c.post("/api/retention/unkeep/preview", json={"chat": chat["id"]})  # can't tell whether it's the only copy
    assert r.status_code == 409 and r.json()["code"] == "stopped"
    assert w.touched == []


def test_unpinning_shows_at_once_while_it_is_stopped(w):
    index.update(w.db, [w.win, w.wsl])
    c = w.client()
    chat = wsl_chat(c)["id"]
    assert c.post("/api/retention/pin", json={"chat": chat, "pinned": True}).status_code == 200
    assert next(x for x in c.get("/api/retention").json()["chats"] if x["id"] == chat)["pinned"] is True
    w.stop()
    assert c.post("/api/retention/pin", json={"chat": chat, "pinned": False}).status_code == 200
    assert next(x for x in c.get("/api/retention").json()["chats"] if x["id"] == chat)["pinned"] is False
    r = c.post("/api/retention/pin", json={"chat": chat, "pinned": True})
    assert r.status_code == 409 and r.json()["code"] == "stopped" and w.touched == []


def test_every_action_on_a_stopped_distro_is_refused_and_leaves_it_alone(w):
    index.update(w.db, [w.win, w.wsl])
    c = w.client()
    got = pages(c)
    mine = next(i for i in got["inventory"]["items"] if i["name"] == "mine")
    hook = next(i for i in got["inventory"]["items"] if i["home"] == "wsl:Ubuntu" and "remove-hook" in i["actions"])
    goose = next(i for i in got["inventory"]["items"] if i["project"] == w.goose and i["name"] == "CLAUDE.md")
    note = next(n for n in got["memory"]["notes"] if n["home"] == "wsl:Ubuntu")
    glob = next(g for g in got["memory"]["global"] if g["home"] == "wsl:Ubuntu")
    chats = [s for s in c.get("/api/chats").json()["sessions"] if s["home"] == "wsl:Ubuntu"]
    lines = {s["id"]: c.get("/api/chats/timeline", params={"chat": s["id"]}).json()["items"] for s in chats}
    chat, cut = next((s, t["cut"]) for s in chats for t in lines[s["id"]] if t["cut"])
    # Something of each kind to undo.
    p = c.post("/api/inventory/delete/preview", json={"item": mine["id"]}).json()
    gone = c.post("/api/inventory/delete/apply", json={"confirm_id": p["confirm_id"], "acknowledged": [x["code"] for x in p["warnings"]]}).json()["trash_id"]
    p = c.post("/api/global/preview", json={"home": "wsl:Ubuntu", "text": "x\n", "basis": glob["sha"]}).json()
    saved = c.post("/api/global/apply", json={"confirm_id": p["confirm_id"]}).json()["undo_id"]
    p = c.post("/api/memory/delete/preview", json={"note": note["id"]}).json()
    dropped = c.post("/api/memory/delete/apply", json={"confirm_id": p["confirm_id"], "acknowledged": [x["code"] for x in p["warnings"]]}).json()["trash_id"]
    other = next((n for n in c.get("/api/memory").json()["notes"] if n["home"] == "wsl:Ubuntu"), None)
    p = c.post("/api/chats/fork/preview", json={"chat": chat["id"], "cut": cut}).json()
    fork = c.post("/api/chats/fork/apply", json={"confirm_id": p["confirm_id"], "acknowledged": [x["code"] for x in p["warnings"]]}).json()["fork_id"]
    pending = c.post("/api/chats/fork/preview", json={"chat": chat["id"], "cut": cut}).json()
    pages(c)

    w.stop()
    trash_before = sorted((w.tmp / "wk/trash").iterdir())
    acks = {"acknowledged": [x["code"] for x in pending["warnings"]]}
    tries = [
        ("/api/inventory/text", {"item": hook["id"]}),
        ("/api/inventory/text", {"item": goose["id"]}),
        ("/api/inventory/reveal", {"item": goose["id"]}),
        ("/api/inventory/edit/preview", {"item": goose["id"], "text": "x", "basis": "x"}),
        ("/api/inventory/action/preview", {"item": hook["id"], "action": "remove-hook"}),
        ("/api/inventory/undo/preview", {"trash_id": gone}),
        ("/api/global/preview", {"home": "wsl:Ubuntu", "text": "y\n", "basis": "x"}),
        ("/api/global/undo/preview", {"undo_id": saved}),
        ("/api/memory/undo/preview", {"trash_id": dropped}),
        ("/api/chats/fork/preview", {"chat": chat["id"], "cut": cut}),
        ("/api/chats/fork/apply", {"confirm_id": pending["confirm_id"], **acks}),
        ("/api/chats/fork/undo/preview", {"fork_id": fork}),
    ]
    if other:
        tries += [("/api/memory/reveal", {"note": other["id"]}), ("/api/memory/delete/preview", {"note": other["id"]}), ("/api/memory/edit/preview", {"note": other["id"], "text": "x", "basis": "x"})]
    for path, body in tries:
        r = c.post(path, json=body)
        assert (path, r.status_code, r.json().get("code")) == (path, 409, "stopped")
        assert "Ubuntu is stopped" in r.json()["detail"]
    r = c.get("/api/chats/timeline", params={"chat": chat["id"]})
    assert r.status_code == 409 and r.json()["code"] == "stopped"
    # What only lists them still works, from wellkept's own records.
    assert fork in [f["id"] for f in c.get("/api/chats/forks").json()["items"]]
    rows = {i["id"]: i for i in c.get("/api/trash").json()["items"]}
    assert rows[gone]["title"] == "mine" and rows[saved]["title"] == "CLAUDE.md"
    assert w.touched == [] and sorted((w.tmp / "wk/trash").iterdir()) == trash_before


def test_the_open_chats_look_asks_right_before_it_looks(w):
    c = w.client()
    folder = w.wsl.config_dir / "sessions"
    folder.mkdir()
    (folder / "42.json").write_text("{}")
    w.app.live.poll()
    asked = w.asked
    w.running = []  # stopped a moment after the last answer
    time.sleep(0.25)
    w.app.live.poll()
    assert w.asked > asked and w.touched == []
    assert all(x["home"] != "wsl:Ubuntu" for x in c.get("/api/live").json().get("chats", []))


def test_when_ubuntu_starts_again_its_chats_and_pages_are_read_again(w):
    c = w.client()
    c.post("/api/chats/reindex")
    pages(c)
    w.app.add_new_homes()
    w.stop()
    w.app.add_new_homes()
    assert w.touched == []
    w.start()
    src = next(w.wsl.config_dir.glob("projects/*/*.jsonl"))
    shutil.copy(src, src.with_name("dddd4444-0000-4000-8000-000000000004.jsonl"))
    before = c.get("/api/chats").json()["index"]["last"]
    w.app.add_new_homes()  # every 10 seconds
    assert c.get("/api/inventory").json()["read"]["refreshing"] is True
    end = time.time() + 5
    while c.get("/api/chats").json()["index"]["last"] == before and time.time() < end:
        time.sleep(0.02)
    assert c.get("/api/chats").json()["index"]["last"]["indexed"] == 1
    w.app.add_new_homes()
    assert c.get("/api/chats").json()["index"]["running"] is False  # once, not every 10 seconds


def test_restoring_a_windows_chat_that_ran_in_a_wsl_folder(w):
    """The dialog checks whether the chat's project folder still exists."""
    index.update(w.db, [w.win, w.wsl])
    c = w.client()
    chat = next(x for x in c.get("/api/retention").json()["chats"] if x["home"] == "windows")
    p = c.post("/api/retention/keep/preview", json={"chat": chat["id"]}).json()
    c.post("/api/retention/keep/apply", json={"confirm_id": p["confirm_id"]})
    [m] = (w.tmp / "wk/archive").glob("*/manifest.json")
    m.write_text(json.dumps({**json.loads(m.read_text()), "cwd": w.goose}))
    for f in w.win.config_dir.glob("projects/*/*.jsonl"):
        f.unlink()
    w.stop()
    r = c.post("/api/retention/restore/preview", json={"chat": chat["id"]})
    assert r.status_code == 200 and r.json()["cwd_missing"] is False  # not known, so not claimed
    assert w.touched == []


# --- found in review -------------------------------------------------------------------------


def unsure_after(w, monkeypatch, name):
    """Windows stops answering right after `writes.<name>` did its work once."""
    real, calls = getattr(writes, name), []

    def then(*a):
        out = real(*a)
        calls.append(1)
        if len(calls) == 1:
            w.stop(None)
        return out

    monkeypatch.setattr(writes, name, then)


def acks(p):
    return {"confirm_id": p["confirm_id"], "acknowledged": [x["code"] for x in p.get("warnings") or []]}


def wsl_note(c):
    m = c.get("/api/memory", params={"fresh": True}).json()
    listed = {e["file"] for f in m["folders"] if f["home"] == "wsl:Ubuntu" for e in f["index"]["entries"]}
    return next(n for n in m["notes"] if n["home"] == "wsl:Ubuntu" and n["file"] in listed)


def test_a_delete_that_began_is_finished_and_can_be_undone(w, monkeypatch):
    """The gate said "stopped" between moving the note and rewriting MEMORY.md: the note was only in
    the trash, and no Undo offered it."""
    c = w.client()
    note = wsl_note(c)
    p = c.post("/api/memory/delete/preview", json={"note": note["id"]}).json()
    unsure_after(w, monkeypatch, "move")
    r = c.post("/api/memory/delete/apply", json=acks(p))
    assert r.status_code == 200
    after = c.get("/api/memory", params={"fresh": True}).json()
    assert note["id"] not in [n["id"] for n in after["notes"]]  # nor does it come back while Windows can't say
    w.start()
    assert r.json()["trash_id"] in [t["id"] for t in c.get("/api/memory/trash").json()["items"]]
    p = c.post("/api/memory/undo/preview", json={"trash_id": r.json()["trash_id"]}).json()
    unsure_after(w, monkeypatch, "move")
    assert c.post("/api/memory/undo/apply", json=acks(p)).status_code == 200
    w.start()
    assert wsl_note(c)


def test_a_save_that_fails_halfway_is_rolled_back_whatever_the_gate_says(w, monkeypatch):
    store = writes.ConfirmStore()
    a, b = w.wsl.config_dir / "CLAUDE.md", w.win.config_dir / "CLAUDE.md"
    was = a.read_bytes(), b.read_bytes()
    files = [global_edit._item({"home": h.id}, writes.sha(x), b"new\n") for h, x in zip((w.wsl, w.win), was)]
    real = writes.atomic_write

    def write(path, data, mode=None, was=None):
        if path == b:
            w.stop(None)
            raise PermissionError("open in another program")
        real(path, data)

    monkeypatch.setattr(writes, "atomic_write", write)
    with pytest.raises(PermissionError):
        global_edit.apply([w.win, w.wsl], store, store.issue(global_edit.KIND, {"files": files}))
    assert (a.read_bytes(), b.read_bytes()) == was


def test_a_new_write_still_asks_first(w):
    """Being let through lasts for that one write, not longer."""

    @wsl.one_write
    def write():
        wsl.check(w.wsl.root)
        w.stop()
        wsl.check(w.wsl.root)

    write()
    for _ in range(2):
        with pytest.raises(wsl.Stopped):
            wsl.one_write(lambda: wsl.check(w.wsl.root))()


def test_every_write_is_one_write():
    from wellkept.features import fork, item_delete, memory_delete, note_save, sync_copy

    for fn in (
        sync_copy.apply, global_edit.save,
        memory_delete.apply_delete, memory_delete.apply_undo, item_delete.apply, item_delete.undo_apply, global_edit.apply, global_edit.undo_apply,
        fork.apply, fork.apply_undo, archive.restore_apply, archive.restore_undo_apply, note_save.apply, note_save.undo_apply,
    ):
        assert getattr(fn, "one_write", False), fn.__qualname__


def test_a_write_never_blocks_the_other_requests(w, monkeypatch):
    """What follows a write asks wsl.exe, which can take 10 seconds: not on the event loop."""
    import asyncio

    on_loop = []

    def after():
        try:
            on_loop.append(asyncio.get_running_loop())
        except RuntimeError:
            on_loop.append(None)

    monkeypatch.setattr(wsl, "after_write", after)
    w.client().post("/api/retention/pin", json={"chat": "windows:0", "pinned": False})
    assert on_loop == [None]
