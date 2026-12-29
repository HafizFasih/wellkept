""""Keep forever" = wellkept's own copy of a pinned chat + restore."""

import json
import os
import shutil
import stat
import threading
import time

import pytest
from fastapi.testclient import TestClient

from wellkept import index, writes
from wellkept.features import archive, retention
from wellkept.homes import Home
from wellkept.server import create_app

DAY = 86400
LINE = '{"type":"user","uuid":"%s","cwd":"/home/user/app","version":"2.1.357","message":{"role":"user","content":"%s"}}\n'


@pytest.fixture(autouse=True)
def own_data(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr(retention, "MANAGED", dict.fromkeys(("windows", "macos", "linux"), "/nonexistent/managed-settings.json"))


@pytest.fixture
def wsl(tmp_path):
    root = tmp_path / "wsl"
    (root / ".claude" / "projects").mkdir(parents=True)
    return Home("wsl", "Test on WSL", root, "/home/user", False, root / ".claude")


class Env:
    def __init__(self, tmp_path, h):
        self.h, self.db, self.store = h, tmp_path / "index.db", writes.ConfirmStore()
        self.folder = h.config_dir / "projects" / "-home-user-app"
        self.chat = self.folder / "11111111-2222-4333-8444-555555555555.jsonl"
        self.side = self.chat.with_suffix("")
        self.folder.mkdir(parents=True)
        (h.root / "app").mkdir()
        self.chat.write_text(LINE % ("u1", "my important chat") + LINE % ("u2", "second"))
        for rel, text in (("subagents/agent-a.jsonl", LINE % ("s", "sub")), ("tool-results/r1.txt", "result one"), ("tool-results/pdf-1/p.png", "img")):
            p = self.side / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        index.update(self.db, [h])

    def report(self):
        return retention.build([self.h], self.db)

    @property
    def id(self):
        return self.report()["chats"][0]["id"]

    def keep(self):
        cid = self.id
        p = archive.keep_preview([self.h], self.db, cid, self.store)
        archive.keep_apply([self.h], self.db, self.store, p["confirm_id"])
        return cid

    def refresh(self):
        archive.refresh([self.h], self.db)

    def delete_original(self):
        self.chat.unlink()
        shutil.rmtree(self.side, ignore_errors=True)

    def restore(self, cid):
        p = archive.restore_preview([self.h], cid, self.store)
        return archive.restore_apply([self.h], self.store, p["confirm_id"], [w["code"] for w in p["warnings"]])

    def undo(self, cid):
        p = archive.restore_undo_preview([self.h], cid, self.store)
        return archive.restore_undo_apply([self.h], self.store, p["confirm_id"], [w["code"] for w in p["warnings"]])


@pytest.fixture
def env(tmp_path, wsl):
    return Env(tmp_path, wsl)


def root(tmp_path):
    return tmp_path / "wk" / "archive"


def copies(tmp_path):
    """{relative path: bytes} of what is kept (not the bookkeeping)."""
    (d,) = root(tmp_path).iterdir()
    return {p.relative_to(d / "files").as_posix(): p.read_bytes() for p in (d / "files").rglob("*") if p.is_file()}


def tree(base):
    return {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob("*") if p.is_file()}


# --- keeping -------------------------------------------------------------------------------------


def test_keep_copies_the_whole_chat_and_never_changes_the_original(tmp_path, env):
    def shape():
        return {p: (p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_ctime_ns, p.stat().st_mode) for p in env.folder.rglob("*") if p.is_file()}

    before = shape()
    cid = env.keep()
    assert shape() == before
    assert copies(tmp_path) == tree(env.folder)
    c = env.report()["chats"][0]
    assert c["id"] == cid and c["pinned"] and c["kept"]["changed_since"] is False and c["kept"]["size"] == c["size"]


def test_preview_says_the_size_and_writes_nothing(tmp_path, env):
    p = archive.keep_preview([env.h], env.db, env.id, env.store)
    assert p["bytes"] == env.report()["chats"][0]["size"] and p["files"] == 4
    assert not root(tmp_path).exists() and not env.report()["chats"][0]["pinned"]


def test_keep_is_refused_without_enough_disk_space(tmp_path, env, monkeypatch):
    monkeypatch.setattr(archive.shutil, "disk_usage", lambda p: type("U", (), {"free": 10})())
    with pytest.raises(writes.WriteRefused) as e:
        archive.keep_preview([env.h], env.db, env.id, env.store)
    assert e.value.code == "no-space"


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_the_archive_is_private_even_when_the_source_is_777_and_again_on_every_copy(tmp_path, env):
    for p in [env.folder, *env.folder.rglob("*")]:
        p.chmod(0o777)  # how files under /mnt/c look from WSL
    old = os.umask(0)
    try:
        env.keep()

        def modes():
            a = root(tmp_path)
            return {(p.is_dir(), stat.S_IMODE(p.stat().st_mode)) for p in [a, *a.rglob("*")]}

        assert modes() == {(True, 0o700), (False, 0o600)}
        for p in [root(tmp_path), *root(tmp_path).rglob("*")]:
            p.chmod(0o777)
        with env.chat.open("a") as f:
            f.write(LINE % ("u3", "more"))
        env.refresh()
        assert modes() == {(True, 0o700), (False, 0o600)}
    finally:
        os.umask(old)


def test_links_inside_a_chats_folder_are_never_followed(tmp_path, env):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET")
    (env.side / "tool-results" / "link.txt").symlink_to(secret)
    (env.side / "linkdir").symlink_to(tmp_path)
    env.keep()
    assert not any(b"TOPSECRET" in b for b in copies(tmp_path).values())


# --- refreshing ------------------------------------------------------------------------------------


def test_refresh_copies_changes_and_never_removes(tmp_path, env):
    env.keep()
    with env.chat.open("a") as f:
        f.write(LINE % ("u3", "third"))
    (env.side / "tool-results" / "r1.txt").unlink()  # Claude Code's cleanup does this to chats it keeps
    (env.side / "tool-results" / "r2.txt").write_text("new")
    assert env.report()["chats"][0]["kept"]["changed_since"] is True
    env.refresh()
    got = copies(tmp_path)
    stem = env.chat.stem
    assert got[env.chat.name] == env.chat.read_bytes()
    assert got[f"{stem}/tool-results/r1.txt"] == b"result one" and got[f"{stem}/tool-results/r2.txt"] == b"new"
    assert env.report()["chats"][0]["kept"]["changed_since"] is False


def test_nothing_is_copied_when_nothing_changed(tmp_path, env, monkeypatch):
    env.keep()
    monkeypatch.setattr(archive, "_copy", lambda *a, **k: pytest.fail("copied again"))
    env.refresh()


def test_a_half_written_last_line_is_left_for_the_next_copy(tmp_path, env):
    whole = env.chat.read_bytes()
    with env.chat.open("ab") as f:
        f.write(b'{"type":"user","uu')
    env.keep()
    assert copies(tmp_path)[env.chat.name] == whole
    with env.chat.open("ab") as f:
        f.write(b'id":"u3"}\n')
    env.refresh()
    assert copies(tmp_path)[env.chat.name] == env.chat.read_bytes()


def test_a_whole_last_line_without_a_newline_is_kept(tmp_path, env):
    env.chat.write_bytes(env.chat.read_bytes().rstrip(b"\n"))
    env.keep()
    assert copies(tmp_path)[env.chat.name] == env.chat.read_bytes()


def test_a_chat_that_no_longer_continues_the_copy_keeps_both(tmp_path, env):
    env.keep()
    good = env.chat.read_bytes()
    env.chat.write_bytes(b'{"other":"chat"}\n')
    env.refresh()
    (d,) = root(tmp_path).iterdir()
    assert [p.read_bytes() for p in (d / "older").rglob("*.jsonl")] == [good]


def test_an_interrupted_copy_leaves_the_last_good_one(tmp_path, env, monkeypatch):
    env.keep()
    good = copies(tmp_path)
    with env.chat.open("a") as f:
        f.write(LINE % ("u3", "third"))
    monkeypatch.setattr(archive.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    env.refresh()  # one failing chat never stops the others, or wellkept
    assert copies(tmp_path) == good
    assert env.report()["chats"][0]["kept"]["changed_since"] is True


def test_a_deleted_original_never_touches_the_copy(tmp_path, env):
    env.keep()
    good = copies(tmp_path)
    env.delete_original()
    env.refresh()
    assert copies(tmp_path) == good


# --- gone from Claude Code, restored from wellkept ----------------------------------------------------


def test_restore_is_byte_identical_with_a_fresh_date(tmp_path, env):
    for p in env.folder.rglob("*"):
        os.utime(p, (time.time() - 40 * DAY,) * 2)
    before = tree(env.folder)
    cid = env.keep()
    env.delete_original()
    env.folder.rmdir()  # Claude Code removes an emptied project folder too
    r = env.report()
    assert r["lost_pins"] == [] and [(k["id"], k["state"]) for k in r["kept"]] == [(cid, "gone")]
    out = env.restore(cid)
    assert tree(env.folder) == before
    assert time.time() - env.chat.stat().st_mtime < 60  # the old date would be deleted again (measured)
    assert out["resume"] == f"cd '/home/user/app' && claude --resume {env.chat.stem}"
    assert [k["state"] for k in env.report()["kept"]] == ["restored"]


def test_restore_never_overwrites(tmp_path, env):
    cid = env.keep()
    with pytest.raises(writes.WriteRefused) as e:
        archive.restore_preview([env.h], cid, env.store)
    assert e.value.code == "exists"
    env.delete_original()
    p = archive.restore_preview([env.h], cid, env.store)
    env.chat.write_text("back already")  # between preview and confirm
    with pytest.raises(writes.WriteRefused):
        archive.restore_apply([env.h], env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    assert env.chat.read_text() == "back already" and not env.side.exists()


def test_a_damaged_copy_is_refused_and_leaves_nothing_behind(tmp_path, env):
    cid = env.keep()
    env.delete_original()
    (d,) = root(tmp_path).iterdir()
    (d / "files" / env.chat.name).write_text("damaged")
    with pytest.raises(writes.WriteRefused) as e:
        env.restore(cid)
    assert e.value.code == "damaged"
    assert not env.chat.exists() and not env.side.exists()


def test_restore_undo_moves_it_to_the_trash_and_it_is_still_kept(tmp_path, env):
    cid = env.keep()
    env.delete_original()
    env.folder.rmdir()
    env.restore(cid)
    assert archive.restore_undo_preview([env.h], cid, env.store)["warnings"] == []
    env.undo(cid)
    assert not env.folder.exists()
    assert [k["state"] for k in env.report()["kept"]] == ["gone"]
    env.restore(cid)
    assert env.chat.exists()


def test_undo_after_new_messages_needs_a_tick_and_loses_nothing(tmp_path, env):
    cid = env.keep()
    env.delete_original()
    env.restore(cid)
    with env.chat.open("a") as f:
        f.write(LINE % ("u9", "after restore"))
    p = archive.restore_undo_preview([env.h], cid, env.store)
    assert "changed" in [w["code"] for w in p["warnings"]]
    with pytest.raises(writes.WriteRefused):
        archive.restore_undo_apply([env.h], env.store, p["confirm_id"], [])
    env.undo(cid)
    assert any("after restore" in f.read_text() for f in (tmp_path / "wk" / "trash").rglob("*.jsonl"))


def test_undo_takes_everything_the_chat_added_even_after_a_refresh_but_no_leftovers(tmp_path, env):
    cid = env.keep()
    env.chat.unlink()  # its folder was left behind, with a file of its own
    (env.side / "tool-results" / "r1.txt").write_text("leftover")
    env.restore(cid)
    (env.side / "subagents" / "agent-new.jsonl").write_text(LINE % ("n", "new agent"))
    env.refresh()
    env.undo(cid)
    left = {p.relative_to(env.folder).as_posix(): p.read_text() for p in env.folder.rglob("*") if p.is_file()}
    assert left[f"{env.chat.stem}/tool-results/r1.txt"] == "leftover"
    assert not any("agent-new" in x or x == env.chat.name for x in left)


def test_undo_is_only_for_chats_wellkept_restored(tmp_path, env):
    cid = env.keep()
    with pytest.raises(writes.NotFound):
        archive.restore_undo_preview([env.h], cid, env.store)
    assert env.chat.exists()


def test_an_untested_claude_code_version_needs_a_tick(tmp_path, env, monkeypatch):
    cid = env.keep()
    env.delete_original()
    monkeypatch.setattr(archive, "home_version", lambda h: "9.9.9")
    p = archive.restore_preview([env.h], cid, env.store)
    assert [w["code"] for w in p["warnings"]] == ["untested_version"]
    with pytest.raises(writes.WriteRefused):
        archive.restore_apply([env.h], env.store, p["confirm_id"], [])
    assert not env.chat.exists()


# --- letting go ----------------------------------------------------------------------------------------


def test_a_kept_chat_isnt_unpinned_without_asking(tmp_path, env):
    cid = env.keep()
    with pytest.raises(writes.WriteRefused):
        retention.set_pin([env.h], env.db, cid, False)
    assert env.report()["chats"][0]["kept"]


def test_unkeep_moves_the_copy_to_the_trash_with_undo(tmp_path, env):
    cid = env.keep()
    good = copies(tmp_path)
    env.delete_original()
    p = archive.unkeep_preview([env.h], cid, env.store)
    assert p["only_copy"] is True
    t = archive.unkeep_apply(env.store, p["confirm_id"])
    r = env.report()
    assert r["kept"] == [] and r["lost_pins"] == [] and list(root(tmp_path).iterdir()) == []
    archive.unkeep_undo(t["trash_id"])
    assert copies(tmp_path) == good and [k["state"] for k in env.report()["kept"]] == ["gone"]


def test_a_missing_archive_is_reported_as_lost_not_kept(tmp_path, env):
    env.keep()
    env.delete_original()
    shutil.rmtree(root(tmp_path))
    r = env.report()
    assert r["kept"] == [] and len(r["lost_pins"]) == 1


def test_kept_chats_dont_count_as_pinned_chats_at_risk(tmp_path, env):
    os.utime(env.chat, (time.time() - 29 * DAY,) * 2)
    env.keep()
    h = env.report()["homes"][0]
    assert (h["soon"], h["kept_soon"], h["pinned_soon"]) == (0, 1, 0)


def test_a_project_that_shortens_retention_still_names_kept_chats(tmp_path, env):
    from wellkept import cli

    (env.h.config_dir / "settings.json").write_text('{"cleanupPeriodDays": 365}')
    p = env.h.root / "app" / ".claude"
    p.mkdir(parents=True)
    (p / "settings.json").write_text('{"cleanupPeriodDays": 10}')
    os.utime(env.chat, (time.time() - 20 * DAY,) * 2)
    env.keep()
    (s,) = env.report()["shorteners"]
    assert (s["deletes"], s["kept"]) == (0, 1)
    assert "1 kept by wellkept" in cli.retention_lines(env.report())[0]


def test_a_stale_copy_doesnt_make_a_chat_safe(tmp_path, env):
    env.keep()
    grow(env)
    os.utime(env.chat, (time.time() - 29 * DAY,) * 2)
    h = env.report()["homes"][0]
    assert (h["soon"], h["kept_soon"], h["pinned_soon"]) == (1, 0, 1)


# --- found by /code-review ------------------------------------------------------------------------------


def grow(env):
    with env.chat.open("a") as f:
        f.write(LINE % ("u3", "third"))
    return env.chat.read_bytes()


def test_one_file_that_cant_be_copied_doesnt_spoil_the_rest(tmp_path, env, monkeypatch):
    cid = env.keep()
    now = grow(env)
    (env.side / "tool-results" / "r1.txt").write_text("result one, longer")
    real = archive._copy

    def copy(src, *a, **k):
        if src.name == "r1.txt":
            raise PermissionError("locked")
        return real(src, *a, **k)

    monkeypatch.setattr(archive, "_copy", copy)
    env.refresh()
    env.delete_original()
    env.restore(cid)
    assert env.chat.read_bytes() == now
    assert (env.side / "tool-results" / "r1.txt").read_text() == "result one"


@pytest.mark.parametrize("stop_at", range(1, 6))
def test_a_copy_killed_at_any_point_can_still_be_restored(tmp_path, env, monkeypatch, stop_at):
    """`wellkept stop` can end the process between any two file replacements."""

    class Killed(BaseException):
        pass

    cid = env.keep()
    before, now = env.chat.read_bytes(), grow(env)
    (env.side / "tool-results" / "r1.txt").write_text("result one, longer")
    real, n = os.replace, []

    def replace(*a):
        n.append(1)
        if len(n) >= stop_at:
            raise Killed
        real(*a)

    with monkeypatch.context() as m:
        m.setattr(os, "replace", replace)
        try:
            env.refresh()
        except Killed:
            pass
    env.delete_original()
    env.restore(cid)
    assert env.chat.read_bytes() in (before, now)
    assert (env.side / "tool-results" / "r1.txt").read_text() in ("result one", "result one, longer")
    assert archive.restore_undo_preview([env.h], cid, env.store)["warnings"] == []


def test_a_keep_says_how_many_files_it_couldnt_copy(tmp_path, env, monkeypatch):
    real = archive._copy
    monkeypatch.setattr(archive, "_copy", lambda src, *a, **k: real(src, *a, **k) if src.name != "r1.txt" else (_ for _ in ()).throw(PermissionError()))
    p = archive.keep_preview([env.h], env.db, env.id, env.store)
    assert archive.keep_apply([env.h], env.db, env.store, p["confirm_id"])["skipped"] == 1


def test_a_chat_kept_before_it_was_read_gets_its_title_and_folder_later(tmp_path, wsl):
    env = Env(tmp_path, wsl)
    env.db.unlink()
    cid = env.keep()
    index.update(env.db, [env.h])
    env.refresh()
    env.delete_original()
    (k,) = env.report()["kept"]
    assert (k["title"], k["cwd"]) == ("my important chat", "/home/user/app")
    assert archive.restore_preview([env.h], cid, env.store)["resume"].startswith("cd ")


@pytest.mark.parametrize("now", ["", "rewritten"])
def test_a_rewritten_tool_result_never_loses_the_archived_one(tmp_path, env, now):
    env.keep()
    (env.side / "tool-results" / "r1.txt").write_text(now)
    env.refresh()
    assert "result one" in [p.read_text() for p in root(tmp_path).rglob("*r1.txt")]


def test_an_emptied_chat_never_replaces_the_good_copy(tmp_path, env):
    cid = env.keep()
    good = env.chat.read_bytes()
    env.chat.write_bytes(b"")
    env.refresh()
    env.delete_original()
    env.restore(cid)
    assert env.chat.read_bytes() == good


def test_earlier_versions_are_mentioned_before_restoring(tmp_path, env):
    cid = env.keep()
    env.chat.write_bytes(b'{"other":"chat"}\n')
    env.refresh()
    env.delete_original()
    p = archive.restore_preview([env.h], cid, env.store)
    assert p["older"] == 1 and env.report()["kept"][0]["older"] == 1
    assert len(list((root(tmp_path).parent / p["older_folder"]).iterdir())) == 1


@pytest.mark.parametrize("now", [b"", b'{"other":"chat"}\n'])
def test_a_rewritten_chat_keeps_its_known_title_and_folder(tmp_path, env, now):
    cid = env.keep()
    env.chat.write_bytes(now)
    index.update(env.db, [env.h])  # it no longer says where it belongs
    env.refresh()
    env.delete_original()
    p = archive.restore_preview([env.h], cid, env.store)
    assert (p["title"], p["cwd"]) == ("my important chat", "/home/user/app")


def test_a_failed_replace_leaves_no_pile_of_earlier_versions(tmp_path, env, monkeypatch):
    env.keep()
    env.chat.write_bytes(b'{"other":"chat"}\n')
    real = os.replace
    with monkeypatch.context() as m:
        m.setattr(os, "replace", lambda a, b: real(a, b) if str(b).endswith(".json") else (_ for _ in ()).throw(OSError("busy")))
        env.refresh()
        env.refresh()
    assert not list(root(tmp_path).rglob("older/*"))


def test_undo_that_fails_halfway_puts_everything_back(tmp_path, env, monkeypatch):
    cid = env.keep()
    env.delete_original()
    env.restore(cid)
    before = tree(env.folder)
    real = writes.move

    def move(src, dst, mode=None):
        if src.name == "r1.txt":
            raise PermissionError("locked")
        return real(src, dst)

    with monkeypatch.context() as m:
        m.setattr(writes, "move", move)
        with pytest.raises(writes.WriteRefused):
            env.undo(cid)
    assert tree(env.folder) == before
    env.undo(cid)  # and it can be tried again
    assert not env.chat.exists()


def test_restore_never_writes_through_a_linked_folder(tmp_path, env):
    cid = env.keep()
    env.delete_original()
    other = tmp_path / "other"
    other.mkdir()
    env.side.symlink_to(other)
    with pytest.raises(writes.WriteRefused):
        env.restore(cid)
    assert list(other.iterdir()) == [] and not env.chat.exists()


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX modes, not root")
def test_an_unreadable_folder_in_a_kept_chat_doesnt_break_the_page(tmp_path, env):
    env.keep()
    d = env.side / "tool-results"
    d.chmod(0o600)
    try:
        assert env.report()["chats"][0]["kept"]
    finally:
        d.chmod(0o700)


# --- found on the real setup ---------------------------------------------------------------------------


def test_a_restored_chat_that_is_used_again_is_copied_again(tmp_path, env):
    cid = env.keep()
    env.delete_original()
    env.restore(cid)
    now = grow(env)
    env.refresh()
    assert copies(tmp_path)[env.chat.name] == now


def test_the_timer_follows_the_wall_clock_when_the_machine_sleeps():
    """WSL pauses the clock time.sleep() uses: one real `sleep(600)` lasted over 35 minutes."""
    from wellkept import server

    class Stop(Exception):
        pass

    clock, ran, naps = [1000.0], [], []

    def sleep(s):
        naps.append(s)
        if len(naps) > 3:
            raise Stop
        clock[0] += s + (2400 if len(naps) == 2 else 0)  # the machine slept 40 minutes in the second nap

    with pytest.raises(Stop):
        server.every(600, lambda: ran.append(clock[0]), sleep=sleep, now=lambda: clock[0])
    assert len(ran) == 1 and max(naps) <= 60


def test_opening_the_page_refreshes_a_stale_copy(tmp_path, env):
    c = TestClient(create_app("tok", 1234, homes=[env.h], db_path=env.db), base_url="http://127.0.0.1:1234")
    env.keep()
    now = grow(env)

    def get():
        return c.get("/api/retention", headers={"X-Wellkept-Token": "tok"}).json()

    assert get()["refreshing"] is True
    for _ in range(100):
        r = get()
        if not r["refreshing"] and not r["read"]["refreshing"]:  # the copy, then the page's own read of it
            break
        time.sleep(0.02)
    assert copies(tmp_path)[env.chat.name] == now
    assert r["chats"][0]["kept"]["changed_since"] is False


def test_a_refresh_that_ends_while_the_page_is_built_is_asked_about_again(tmp_path, env, monkeypatch):
    """The report was read before the copy finished: without another look the page would stay stale."""
    c = TestClient(create_app("tok", 1234, homes=[env.h], db_path=env.db), base_url="http://127.0.0.1:1234")
    env.keep()
    grow(env)
    go, ended = threading.Event(), threading.Event()
    real_refresh, real_build = archive.refresh, retention.build

    def refresh(*a):
        go.wait(5)
        real_refresh(*a)
        ended.set()

    monkeypatch.setattr(archive, "refresh", refresh)

    def get(query=""):
        return c.get("/api/retention" + query, headers={"X-Wellkept-Token": "tok"}).json()

    assert get()["refreshing"] is True

    def build(*a):
        r = real_build(*a)  # stale: read before the copy is done
        go.set()
        ended.wait(5)
        time.sleep(0.05)
        return r

    monkeypatch.setattr(retention, "build", build)
    r = get("?fresh=true")
    assert r["chats"][0]["kept"]["changed_since"] is True and r["refreshing"] is True
    for _ in range(200):  # the page asks until neither the copies nor the report are being refreshed
        if not (r["refreshing"] or r["read"]["refreshing"]):
            break
        time.sleep(0.02)
        r = get()
    assert r["chats"][0]["kept"]["changed_since"] is False


def test_a_copy_that_keeps_failing_isnt_retried_in_a_loop(tmp_path, env, monkeypatch):
    c = TestClient(create_app("tok", 1234, homes=[env.h], db_path=env.db), base_url="http://127.0.0.1:1234")
    env.keep()
    grow(env)
    calls = []
    monkeypatch.setattr(archive, "refresh", lambda *a: calls.append(1))
    for _ in range(5):
        c.get("/api/retention", headers={"X-Wellkept-Token": "tok"})
        time.sleep(0.02)
    assert len(calls) == 1


def test_a_chat_without_a_folder_gets_its_project_from_the_folder_name(tmp_path, env):
    (env.h.root / ".claude.json").write_text(json.dumps({"projects": {"/home/user/app": {}}}))
    env.chat.write_text('{"type":"user","uuid":"a","message":{"role":"user","content":"hi"}}\n')
    index.update(env.db, [env.h])
    cid = env.keep()
    env.delete_original()
    assert env.report()["kept"][0]["cwd"] == "/home/user/app"
    assert archive.restore_preview([env.h], cid, env.store)["resume"].startswith("cd '/home/user/app'")


# --- API ------------------------------------------------------------------------------------------------


def test_api_keep_restore_undo_without_any_path(tmp_path, env):
    c = TestClient(create_app("tok", 1234, homes=[env.h], db_path=env.db), base_url="http://127.0.0.1:1234")
    head = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"}
    seen = []

    def post(path, **body):
        r = c.post("/api/retention/" + path, json=body, headers=head)
        assert r.status_code == 200, r.text
        seen.append(r.text)
        return r.json()

    cid = env.id
    post("keep/apply", confirm_id=post("keep/preview", chat=cid)["confirm_id"])
    with env.chat.open("a") as f:
        f.write(LINE % ("u3", "third"))
    assert c.post("/api/chats/reindex", headers=head).status_code == 200  # "Read again" refreshes the copy
    kept = env.chat.read_bytes()
    env.delete_original()
    p = post("restore/preview", chat=cid)
    post("restore/apply", confirm_id=p["confirm_id"], acknowledged=[w["code"] for w in p["warnings"]])
    assert env.chat.read_bytes() == kept
    p = post("restore/undo/preview", chat=cid)
    post("restore/undo/apply", confirm_id=p["confirm_id"], acknowledged=[w["code"] for w in p["warnings"]])
    t = post("unkeep/apply", confirm_id=post("unkeep/preview", chat=cid)["confirm_id"])
    post("unkeep/undo", trash_id=t["trash_id"])
    seen.append(c.get("/api/retention", headers=head).text)
    assert not any(str(tmp_path) in x for x in seen)
    for path in ("keep/preview", "restore/preview", "unkeep/preview", "restore/undo/preview"):
        assert c.post("/api/retention/" + path, json={"chat": "../../x"}, headers=head).status_code == 404
    assert c.post("/api/retention/unkeep/undo", json={"trash_id": "../x"}, headers=head).status_code == 404
    evil = {**head, "Origin": "http://evil.example"}
    assert c.post("/api/retention/restore/preview", json={"chat": cid}, headers=evil).status_code == 403


def test_the_page_still_lists_chats_wellkept_kept(tmp_path, env):
    """The fields about the kept page result must not replace one of the page's own."""
    c = TestClient(create_app("tok", 1234, homes=[env.h], db_path=env.db), base_url="http://127.0.0.1:1234")
    env.keep()
    env.delete_original()
    r = c.get("/api/retention", headers={"X-Wellkept-Token": "tok"}).json()
    assert [k["state"] for k in r["kept"]] == ["gone"]
    assert set(r["read"]) == {"age", "refreshing", "failed"}


def test_a_restored_chat_whose_project_is_gone_resumes_without_cd(tmp_path, env):
    (env.h.root / "app").rmdir()
    cid = env.keep()
    env.delete_original()
    p = archive.restore_preview([env.h], cid, env.store)
    assert (p["cwd_missing"], p["resume"]) == (True, f"claude --resume {env.chat.stem}")
    assert env.restore(cid)["resume"] == p["resume"] == env.report()["kept"][0]["resume"]


def test_a_last_line_nested_too_deep_does_not_stop_the_copies(tmp_path, env):
    env.keep()
    with env.chat.open("a") as f:
        f.write('{"x":' + "[" * 200_000 + "]" * 200_000 + "}")  # no newline: it is looked at to see if it's whole
    env.refresh()  # raised RecursionError, and the chats after this one weren't copied
    assert archive.manifest(env.id)
