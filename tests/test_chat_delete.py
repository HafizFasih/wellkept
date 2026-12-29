"""Delete a chat: it moves to wellkept's trash with its helper chats and tool results, Undo brings it back (measured)."""

import errno
import json
import os
import shutil
import time

import pytest
from conftest import mode_is
from fastapi.testclient import TestClient

from test_claude_ai import A, chat as exported, put
from test_moved import NEW, Move
from test_note_save import SID, Env
from test_repo_memory import nobody, running, tree
from wellkept import index, runfile, writes
from wellkept.features import uninstall as parts
from wellkept.features import archive, chat_delete, claude_ai, moved, pins, retention, sessions
from wellkept.features import trash as trash_list
from wellkept.server import create_app

DAY = 86400


class Del(Env):
    def __init__(self, tmp, monkeypatch, **k):
        super().__init__(tmp, monkeypatch, **k)
        self.side = self.chat_file.with_suffix("")
        (self.side / "subagents").mkdir(parents=True)
        (self.side / "subagents" / "agent-a.jsonl").write_text("{}\n")
        (self.side / "subagents" / "agent-a.meta.json").write_text("{}")
        (self.side / "tool-results").mkdir()
        (self.side / "tool-results" / "r1.txt").write_text("x" * 100)
        self.old(self.chat_file, 25)
        (self.mem()).mkdir()
        (self.mem() / "pay.md").write_text("note")
        index.update(self.db, self.homes)

    def old(self, path, days):
        t = time.time() - days * DAY
        os.utime(path, (t, t))

    @property
    def id(self):
        return next(s["id"] for s in sessions.list_sessions(self.db) if s["session_id"] == SID)

    def look(self, chats=nobody):
        return chat_delete.preview(self.homes, self.db, self.id, self.store, chats)

    def go(self, chats=nobody):
        p = self.look()
        return chat_delete.apply(self.homes, self.db, self.store, p["confirm_id"], [w["code"] for w in p["warnings"]], chats)["trash_id"]

    def back(self, tid):
        return chat_delete.undo_apply(self.store, chat_delete.undo_preview(self.store, tid)["confirm_id"])


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Del(tmp_path, monkeypatch)


def refused(env, code, do=None):
    before = tree(env.w)
    with pytest.raises(writes.WriteRefused) as e:
        (do or env.go)()
    assert e.value.code == code, e.value
    assert tree(env.w) == before


def test_the_preview_says_what_goes_and_changes_nothing(env):
    before = tree(env.w)
    p = env.look()
    assert (p["title"], p["home_label"], p["helpers"], p["results"], p["imported"], p["warnings"]) == ("first", "Test on WSL", 1, 1, False, [])
    assert p["bytes"] == sum(f.stat().st_size for f in [env.chat_file, *env.side.rglob("*")] if f.is_file())
    assert tree(env.w) == before and not writes.trash_root().exists()


def test_a_chat_goes_with_everything_of_its_own_and_undo_brings_all_of_it_back(env):
    before = tree(env.w)
    tid = env.go()
    assert not env.chat_file.exists() and not env.side.exists()
    assert (env.mem() / "pay.md").read_text() == "note"  # Claude's notes stay
    assert sessions.list_sessions(env.db) == []  # at once, not after the next full read
    [row] = trash_list.listing(env.homes, env.db)
    assert (row["kind"], row["title"], row["undo"], row["home"], row["where"]) == ("chat", "first", "chat", "wsl", "/home/user/shop")
    env.back(tid)
    assert tree(env.w) == before and trash_list.listing(env.homes, env.db) == []
    index.update(env.db, env.homes)
    assert [s["session_id"] for s in sessions.list_sessions(env.db)] == [SID]


def test_time_in_the_trash_doesnt_count_as_age(env):
    """A chat put back with its old date was deleted by Claude Code's next cleanup."""
    results = env.side / "tool-results" / "r1.txt"
    env.old(results, 3)
    tid = env.go()
    d = writes.trash_root() / tid
    m = writes.read_manifest(d)
    m["at"] -= 35 * DAY * 10**9
    writes.write_manifest(d, m)
    for f in d.rglob("*"):  # it lay there for 35 days: all of it is that much older
        if f.is_file() and f.name != "manifest.json":
            os.utime(f, (f.stat().st_mtime - 35 * DAY,) * 2)
    m["times"] = {k: t - 35 * DAY * 10**9 for k, t in m["times"].items()}
    writes.write_manifest(d, m)
    env.back(tid)
    for f, days in ((env.chat_file, 25), (results, 3)):
        assert abs((time.time() - f.stat().st_mtime) / DAY - days) < 0.01


def test_an_open_chat_is_never_deleted(env):
    refused(env, "chat-open", lambda: env.look(running("wsl", env.cwd, SID)))
    p = env.look()  # opened between the preview and the click
    refused(env, "chat-open", lambda: chat_delete.apply(env.homes, env.db, env.store, p["confirm_id"], [], running("wsl", env.cwd, SID)))
    assert env.look(running("wsl", env.cwd, "another-chat"))["warnings"] == []  # another chat of the project may be open
    refused(env, "chat-open", lambda: env.look(running("wsl", env.cwd, None)))  # it doesn't say which chat it is


def test_where_processes_cant_be_checked_a_fresh_chat_counts_as_open(env):
    unsure = lambda h: ([], False)  # noqa: E731
    assert env.look(unsure)["warnings"] == []
    env.old(env.chat_file, 0)
    refused(env, "chat-open", lambda: env.look(unsure))


def test_changed_since_the_preview(env):
    p = env.look()
    with env.chat_file.open("a") as f:
        f.write("{}\n")
    refused(env, "changed", lambda: chat_delete.apply(env.homes, env.db, env.store, p["confirm_id"], [], nobody))
    p = env.look()
    (env.side / "tool-results" / "r2.txt").write_text("new")
    refused(env, "changed", lambda: chat_delete.apply(env.homes, env.db, env.store, p["confirm_id"], [], nobody))


def test_a_chat_written_to_during_the_delete_is_put_back(env, monkeypatch):
    p, real = env.look(), chat_delete._move

    def late(src, dst):
        if src == env.chat_file:
            with src.open("a") as f:
                f.write('{"late": 1}\n')
        real(src, dst)

    monkeypatch.setattr(chat_delete, "_move", late)
    with pytest.raises(writes.WriteRefused) as e:
        chat_delete.apply(env.homes, env.db, env.store, p["confirm_id"], [], nobody)
    assert e.value.code == "changed" and env.chat_file.read_text().endswith('{"late": 1}\n')
    assert (env.side / "tool-results" / "r1.txt").is_file() and not list(writes.trash_root().iterdir())


def test_both_or_neither(env, monkeypatch):
    before, real = tree(env.w), chat_delete._move

    def fails(src, dst):
        if src == env.side:
            raise PermissionError(errno.EACCES, "in use")
        real(src, dst)

    monkeypatch.setattr(chat_delete, "_move", fails)
    with pytest.raises(PermissionError):
        env.go()
    assert tree(env.w) == before and not list(writes.trash_root().iterdir())


def test_undo_is_both_or_neither_too(env, monkeypatch):
    tid = env.go()
    after, kept, real = tree(env.w), tree(writes.trash_root()), chat_delete._move

    def fails(src, dst):
        if dst == env.chat_file:
            raise PermissionError(errno.EACCES, "in use")
        real(src, dst)

    monkeypatch.setattr(chat_delete, "_move", fails)
    with pytest.raises(PermissionError):
        env.back(tid)
    assert tree(env.w) == after and tree(writes.trash_root()) == kept
    monkeypatch.setattr(chat_delete, "_move", real)
    env.back(tid)
    assert env.chat_file.is_file()


def test_across_two_disks_it_is_copied_checked_then_removed(env, monkeypatch):
    def rename(a, b):
        raise OSError(errno.EXDEV, "cross-device")

    before = tree(env.w)
    monkeypatch.setattr(chat_delete.item_delete.os, "rename", rename)
    monkeypatch.setattr(chat_delete.item_delete, "MAX_BYTES", 10)  # that limit is for skills: chats are big
    env.back(env.go())
    assert tree(env.w) == before


def test_pinned_and_kept_chats_need_a_tick(env):
    cid = pins.chat_id(env.h, env.chat_file)
    pins.set_pin(env.homes, env.db, cid, True)
    p = env.look()
    assert [w["code"] for w in p["warnings"]] == ["pinned"]
    refused(env, "needs-ack", lambda: chat_delete.apply(env.homes, env.db, env.store, p["confirm_id"], [], nobody))
    tid = env.go()
    assert pins.read() == {}  # so Retention doesn't mourn a chat that you deleted yourself
    assert retention.build(env.homes, env.db)["lost_pins"] == []
    env.back(tid)
    assert list(pins.read()) == [cid]
    index.update(env.db, env.homes)

    archive.keep_apply(env.homes, env.db, env.store, archive.keep_preview(env.homes, env.db, cid, env.store)["confirm_id"])
    assert [w["code"] for w in env.look()["warnings"]] == ["kept"]
    env.go()
    [row] = retention.build(env.homes, env.db)["kept"]  # wellkept's own copy isn't touched
    assert row["state"] == "gone"


def test_pins_that_cant_be_read_are_said(env):
    runfile.home().mkdir(parents=True, exist_ok=True)
    pins.path().write_text("{broken")
    assert [w["code"] for w in env.look()["warnings"]] == ["pins-unreadable"]
    env.go()
    assert pins.path().read_text() == "{broken"


def test_an_untested_version_needs_a_tick(env):
    env.version = "9.9.9"
    env.write_chat()
    env.old(env.chat_file, 25)
    index.update(env.db, env.homes)
    assert [w["code"] for w in env.look()["warnings"]] == ["untested_version"]


def test_links_are_refused(env, tmp_path):
    shutil.rmtree(env.side)
    (tmp_path / "elsewhere").mkdir()
    env.side.symlink_to(tmp_path / "elsewhere")
    refused(env, "link")


def test_undo_never_writes_over_something(env):
    tid = env.go()
    env.chat_file.write_text("a new one\n")
    refused(env, "exists", lambda: env.back(tid))
    env.chat_file.unlink()
    env.side.mkdir()
    refused(env, "exists", lambda: env.back(tid))


def test_undo_when_claude_code_removed_the_empty_project_folder(env):
    before = tree(env.w)
    del before[str(env.mem())], before[str(env.mem() / "pay.md")]
    tid = env.go()
    shutil.rmtree(env.chat_file.parent)
    env.back(tid)
    assert tree(env.w) == before
    assert mode_is(env.chat_file.parent, 0o700)


def test_undo_after_a_crash_halfway(env):
    before, tid = tree(env.w), env.go()
    d = writes.trash_root() / tid
    m = writes.read_manifest(d)
    m["state"] = "moving"
    writes.write_manifest(d, m)
    os.rename(d / SID, env.side)  # its folder had not gone yet
    [row] = trash_list.listing(env.homes, env.db)
    assert row["undo"] == "chat"
    env.back(tid)
    assert tree(env.w) == before


def killed(env, tid, state="moving"):
    """As if the process had ended in the middle: the note about it is still there."""
    d = writes.trash_root() / tid
    writes.write_manifest(d, {**writes.read_manifest(d), "state": state})
    return d


def part_of(src, dst):
    """A copy between two disks that stopped halfway: one file cut short, the others not there yet."""
    dst.mkdir(parents=True)
    (dst / "tool-results").mkdir()
    (dst / "tool-results" / "r1.txt").write_text((src / "tool-results" / "r1.txt").read_text()[:40])


def test_undo_after_a_delete_that_stopped_while_the_folder_was_copied(env, monkeypatch):
    """/code-review: the part in the trash made every Restore say "is there again"."""
    before, tid = tree(env.w), env.go()
    d = killed(env, tid)
    os.rename(d / SID, env.side)  # the folder is still whole where it was
    part_of(env.side, d / SID)
    env.back(tid)
    assert tree(env.w) == before and not d.exists()


def test_undo_after_a_delete_that_stopped_while_the_original_was_removed(env, monkeypatch):
    before, tid = tree(env.w), env.go()
    d = killed(env, tid)
    env.side.mkdir()
    shutil.copytree(d / SID / "tool-results", env.side / "tool-results")  # the rest was removed already
    env.back(tid)
    assert tree(env.w) == before


def test_undo_after_an_undo_that_stopped_halfway(env, monkeypatch):
    before, tid = tree(env.w), env.go()
    d = writes.trash_root() / tid
    real, states = chat_delete._move, []

    def fails(src, dst):
        states.append(writes.read_manifest(d)["state"])
        raise PermissionError(errno.EACCES, "in use")

    monkeypatch.setattr(chat_delete, "_move", fails)
    with pytest.raises(PermissionError):
        env.back(tid)
    monkeypatch.setattr(chat_delete, "_move", real)
    assert states == ["undoing"] and writes.read_manifest(d)["state"] == "deleted"  # noted before the first move
    killed(env, tid, "undoing")
    part_of(d / SID, env.side)
    env.back(tid)
    assert tree(env.w) == before


def test_something_new_in_its_place_is_never_removed_after_a_crash_either(env, monkeypatch):
    tid = env.go()
    killed(env, tid)
    env.side.mkdir()
    (env.side / "mine.txt").write_text("new")
    refused(env, "exists", lambda: env.back(tid))
    shutil.rmtree(env.side)
    env.chat_file.write_text("a new one\n")
    refused(env, "exists", lambda: env.back(tid))


def test_undo_follows_a_project_that_was_moved_since(tmp_path, monkeypatch):
    env = Move(tmp_path, monkeypatch)
    row = next(s for s in sessions.list_sessions(env.db) if s["session_id"] == SID)
    other = env.old / "dddd4444-0000-4000-8000-000000000004.jsonl"
    other.write_text(json.dumps({"type": "user", "cwd": env.old_path}) + "\n")
    os.utime(other, (1, 1))
    p = chat_delete.preview(env.homes, env.db, row["id"], env.store, nobody)
    tid = chat_delete.apply(env.homes, env.db, env.store, p["confirm_id"], [w["code"] for w in p["warnings"]], nobody)["trash_id"]
    env.go()
    chat_delete.undo_apply(env.store, chat_delete.undo_preview(env.store, tid)["confirm_id"])
    assert (env.folder(NEW) / f"{SID}.jsonl").is_file() and not env.old.exists()


def test_uninstall_says_the_trash_holds_the_only_copy(env):
    env.go()
    assert "1 chat you deleted, still in the trash: THE ONLY COPY" in parts.folder(env.homes).lines


# --- claude.ai ----------------------------------------------------------------------------------


@pytest.fixture
def ai(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    return tmp_path / "wk" / "index.db"


def test_an_imported_chat_and_the_next_import(ai):
    store = writes.ConfirmStore()
    put(ai, exported())
    [s] = sessions.list_sessions(ai)
    before = (claude_ai.folder(ai) / f"{A}.json").read_bytes()
    p = chat_delete.preview([], ai, s["id"], store, nobody)
    assert (p["imported"], p["home_label"], p["warnings"], p["helpers"]) == (True, "claude.ai", [], 0)
    tid = chat_delete.apply([], ai, store, p["confirm_id"], [], nobody)["trash_id"]
    assert sessions.list_sessions(ai) == [] and claude_ai.files(ai) == []
    [row] = trash_list.listing([], ai)
    assert (row["kind"], row["home"], row["home_label"], row["undo"], row["where"]) == ("chat", "claude-ai", "claude.ai", "chat", None)

    assert put(ai, exported(updated="2026-04-04T11:00:00Z")) == {"new": 0, "updated": 0, "same": 0, "empty": 0, "deleted": 1}
    assert sessions.list_sessions(ai) == []
    claude_ai.folder(ai).rmdir()  # "Remove the imported chats"
    chat_delete.undo_apply(store, chat_delete.undo_preview(store, tid)["confirm_id"])
    assert (claude_ai.folder(ai) / f"{A}.json").read_bytes() == before
    assert put(ai, exported(updated="2026-04-04T11:00:00Z"))["updated"] == 1


# --- through the server ---------------------------------------------------------------------------


def test_api(env, monkeypatch):
    app = create_app("tok", 46189, homes=env.homes, db_path=env.db)
    monkeypatch.setattr(app.live, "running", nobody)
    c = TestClient(app, base_url="http://127.0.0.1:46189")
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:46189"}
    before = tree(env.w)
    p = c.post("/api/chats/delete/preview", json={"chat": env.id}, headers=h).json()
    r = c.post("/api/chats/delete/apply", json={"confirm_id": p["confirm_id"], "acknowledged": []}, headers=h).json()
    assert r["title"] == "first" and not env.chat_file.exists()
    u = c.post("/api/chats/delete/undo/preview", json={"trash_id": r["trash_id"]}, headers=h).json()
    assert u["title"] == "first" and u["home_label"] == "Test on WSL"
    assert c.post("/api/chats/delete/undo/apply", json={"confirm_id": u["confirm_id"]}, headers=h).status_code == 200
    assert tree(env.w) == before
    for path, body in (("preview", {"chat": 999}), ("undo/preview", {"trash_id": "../../etc"})):
        assert c.post(f"/api/chats/delete/{path}", json=body, headers=h).status_code == 404
    assert c.post("/api/chats/delete/preview", json={"chat": 1}).status_code in (401, 403)
    app.close()
