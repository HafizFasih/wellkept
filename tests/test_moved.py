"""A project folder that was moved. Its chats and notes are connected to the new place (measured)."""

import json
import os
import shutil

import pytest
from fastapi.testclient import TestClient

from test_note_save import SID, Env
from test_repo_memory import nobody, note, running, tree
from wellkept import writes
from wellkept.features import archive, fork, global_edit, item_delete, memory_delete, memory_manager, memory_place, moved, pins
from wellkept.features import trash as trash_list
from wellkept.server import create_app

OLD, NEW = "/home/user/old/shop", "/home/user/code/shop"
OTHER = "cccc3333-0000-4000-8000-000000000003"


class Move(Env):
    """Made in OLD, then the folder was moved to NEW. Claude Code doesn't know NEW, only a project beside it."""

    old_path, new_path, beside = OLD, NEW, "/home/user/code/blog"

    def __init__(self, tmp, monkeypatch, **k):
        super().__init__(tmp, monkeypatch, cwd=self.old_path, **k)
        os.utime(self.chat_file, (1, 1))
        self.old, self.new = self.folder(self.old_path), self.folder(self.new_path)
        self.side = self.old / SID
        (self.side / "subagents").mkdir(parents=True)
        (self.side / "subagents" / "a.jsonl").write_text("{}\n")
        self.index_file(b"- [Pay](pay.md) \xe2\x80\x94 Stripe\r\n")
        (self.mem() / "pay.md").write_bytes(b"\xef\xbb\xbf" + note("pay"))
        self.repo = self.h.local(self.new_path)
        self.repo.parent.mkdir(parents=True, exist_ok=True)
        os.rename(self.h.local(self.old_path), self.repo)
        self.h.local(self.beside).mkdir(parents=True)
        self.settings = self.repo / ".claude" / "settings.local.json"
        self.knows({self.old_path: {}, self.beside: {}})

    def knows(self, projects):
        self.h.claude_json.write_text(json.dumps({"projects": projects, "oauthAccount": {"emailAddress": "never-read"}}))

    def list(self):
        return moved.listing(self.homes, self.db)

    def look(self, chats=nobody):
        [row] = self.list()
        return moved.preview(self.homes, self.db, row["id"], self.store, chats)

    def go(self, chats=nobody):
        p = self.look()
        return moved.apply(self.homes, self.db, self.store, p["confirm_id"], [w["code"] for w in p["warnings"]], chats)["undo_id"]

    def back(self, uid, chats=nobody):
        p = moved.undo_preview(self.homes, self.store, uid, chats)
        moved.undo_apply(self.homes, self.store, p["confirm_id"], [w["code"] for w in p["warnings"]], chats)
        return p

    def beside_notes(self):
        """The new place has a chat and notes already."""
        mem = self.new / "memory"
        mem.mkdir(parents=True)
        (mem / "MEMORY.md").write_bytes(b"- [New](new.md) - n\n")
        (mem / "new.md").write_bytes(note("new"))
        (self.new / f"{OTHER}.jsonl").write_text(json.dumps({"type": "user", "cwd": self.new_path}) + "\n")
        os.utime(self.new / f"{OTHER}.jsonl", (1, 1))
        return mem


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Move(tmp_path, monkeypatch)


def refused(env, code, do=None):
    before = tree(env.w)
    with pytest.raises(writes.WriteRefused) as e:
        (do or env.go)()
    assert e.value.code == code, e.value
    assert tree(env.w) == before


# --- finding them -------------------------------------------------------------------------------


def test_a_moved_project_is_found_beside_a_project_claude_code_knows(env):
    [row] = env.list()
    assert {k: row[k] for k in ("home", "old", "new", "notes", "chats")} == {"home": "wsl", "old": OLD, "new": NEW, "notes": 1, "chats": 1}


def test_the_longest_matching_path_wins(env):
    env.h.local("/home/user/code/old/shop").mkdir(parents=True)
    assert [r["new"] for r in env.list()] == ["/home/user/code/old/shop"]


def test_two_folders_that_fit_equally_well_are_both_offered(env):
    env.h.local("/home/user/work/shop").mkdir(parents=True)
    env.h.local("/home/user/work/x").mkdir()
    env.knows({OLD: {}, env.beside: {}, "/home/user/work/x": {}})
    assert sorted(r["new"] for r in env.list()) == [NEW, "/home/user/work/shop"]


def test_nothing_is_offered_when_there_is_nothing_to_bring_or_nowhere_to_go(env):
    shutil.rmtree(env.repo)
    assert env.list() == []
    env.repo.mkdir()
    assert len(env.list()) == 1
    shutil.rmtree(env.old)
    assert env.list() == []


def test_a_folder_that_is_still_there_was_not_moved(env):
    env.h.local(OLD).mkdir(parents=True)
    (env.h.local(OLD) / "app.py").write_text("x")
    assert env.list() == []


def test_a_folder_claude_code_made_again_for_its_notes_counts_as_gone(env):
    (env.h.local(OLD) / ".claude" / "memory").mkdir(parents=True)
    assert len(env.list()) == 1
    (env.h.local(OLD) / ".claude" / "settings.json").write_text("{}")
    assert env.list() == []


def test_an_unplugged_drive_is_not_a_move(tmp_path, monkeypatch):
    class Drive(Move):
        old_path = "/mnt/e/work/shop"

    env = Drive(tmp_path, monkeypatch)
    shutil.rmtree(env.h.local("/mnt/e"))
    assert env.list() == []
    (env.h.local("/mnt/e") / "music").mkdir(parents=True)
    assert len(env.list()) == 1


# --- the move -----------------------------------------------------------------------------------


def test_the_preview_changes_nothing_and_asks_whether_it_is_the_same_project(env):
    before = tree(env.w)
    p = env.look()
    assert tree(env.w) == before
    assert (p["old"], p["new"], p["chats"], [n["file"] for n in p["notes"]], p["diff"]) == (OLD, NEW, 1, ["pay.md"], [])
    assert [w["code"] for w in p["warnings"]] == ["match"]
    with pytest.raises(writes.WriteRefused) as e:
        moved.apply(env.homes, env.db, env.store, p["confirm_id"], [], nobody)
    assert e.value.code == "needs-ack" and tree(env.w) == before


def test_everything_moves_byte_for_byte_and_undo_is_exact(env):
    before = tree(env.w)
    was = {p.relative_to(env.old).as_posix(): p.read_bytes() for p in env.old.rglob("*") if p.is_file()}
    times = env.chat_file.stat().st_mtime  # its days until the cleanup don't start again
    uid = env.go()
    assert not env.old.exists()
    assert {p.relative_to(env.new).as_posix(): p.read_bytes() for p in env.new.rglob("*") if p.is_file()} == was
    assert (env.new / env.chat_file.name).stat().st_mtime == times
    assert (writes.trash_root() / uid / "memory" / "pay.md").read_bytes() == was["memory/pay.md"]  # the backup
    assert env.list() == []
    p = env.back(uid)
    assert p["exact"] and tree(env.w) == before
    with pytest.raises(writes.NotFound):
        env.back(uid)


def test_the_new_place_has_notes_already_so_both_are_joined(env):
    mem = env.beside_notes()
    before = tree(env.w)
    p = env.look()
    assert any(ln.startswith("+") and "pay.md" in ln for ln in p["diff"])
    uid = env.go()
    assert (mem / "MEMORY.md").read_bytes() == "- [New](new.md) - n\n- [Pay](pay.md) — Stripe\n".encode()
    assert sorted(x.name for x in mem.iterdir()) == ["MEMORY.md", "new.md", "pay.md"]
    assert sorted(x.name for x in env.new.glob("*.jsonl")) == sorted([env.chat_file.name, f"{OTHER}.jsonl"])
    assert not env.old.exists()
    env.back(uid)
    assert tree(env.w) == before


def test_the_same_name_with_another_text_keeps_both(env):
    mem = env.beside_notes()
    (mem / "pay.md").write_bytes(note("pay", text="PayPal"))
    before = tree(env.w)
    assert env.look()["notes"] == [{"file": "pay.md", "as": "pay-2.md"}]
    uid = env.go()
    assert b"PayPal" in (mem / "pay.md").read_bytes() and b"Stripe" in (mem / "pay-2.md").read_bytes()
    assert "(pay-2.md)" in (mem / "MEMORY.md").read_text()
    env.back(uid)
    assert tree(env.w) == before


def test_the_same_note_isnt_doubled(env):
    mem = env.beside_notes()
    shutil.copy(env.mem() / "pay.md", mem / "pay.md")
    before = tree(env.w)
    assert env.look()["notes"] == [{"file": "pay.md", "as": None}]
    env.back(env.go())
    assert tree(env.w) == before


def test_an_empty_memory_folder_in_the_new_place_is_no_reason_to_rewrite_the_index(env):
    (env.new / "memory").mkdir(parents=True)
    before = tree(env.w)
    was = (env.mem() / "MEMORY.md").read_bytes()
    uid = env.go()
    assert (env.new / "memory" / "MEMORY.md").read_bytes() == was
    env.back(uid)
    assert tree(env.w) == before


def test_only_chats_and_only_notes(env):
    shutil.rmtree(env.mem())
    before = tree(env.w)
    uid = env.go()
    assert (env.new / env.chat_file.name).is_file() and not (env.new / "memory").exists()
    env.back(uid)
    assert tree(env.w) == before


def test_in_a_repo_the_notes_go_where_claude_code_reads_them(tmp_path, monkeypatch):
    class Sub(Move):
        old_path, new_path, beside = "/home/user/old/mono/web", "/home/user/code/mono/web", "/home/user/code/mono/api"

    env = Sub(tmp_path, monkeypatch)
    (env.repo.parent / ".git").mkdir()
    before = tree(env.w)
    uid = env.go()
    assert (env.folder("/home/user/code/mono") / "memory" / "pay.md").is_file()
    assert (env.new / env.chat_file.name).is_file() and not (env.new / "memory").exists()
    env.back(uid)
    assert tree(env.w) == before


def test_on_windows_too(tmp_path, monkeypatch):
    class Win(Move):
        old_path, new_path, beside = "D:\\old\\shop", "D:\\code\\shop", "D:\\code\\blog"

    env = Win(tmp_path, monkeypatch, windows=True)
    env.knows({"d:/old/shop": {}, "D:/code/blog": {}})
    before = tree(env.w)
    uid = env.go()
    assert (env.new / "memory" / "pay.md").is_file()
    env.back(uid)
    assert tree(env.w) == before


# --- refusals: nothing changes -------------------------------------------------------------------


def test_the_same_chat_in_both_places(env):
    env.new.mkdir()
    (env.new / env.chat_file.name).write_text("{}\n")
    refused(env, "same-chat")
    (env.new / env.chat_file.name).unlink()
    (env.new / SID).mkdir()  # only its folder
    refused(env, "same-chat")


@pytest.mark.parametrize("cwd", [OLD, NEW, NEW + "/web"])
def test_while_a_chat_is_open(env, cwd):
    refused(env, "chat-open", lambda: env.look(running("wsl", cwd)))
    refused(env, "chat-open", lambda: env.go(running("wsl", cwd)))
    uid = env.go()
    refused(env, "chat-open", lambda: env.back(uid, running("wsl", cwd)))


def test_two_paths_that_share_one_folder(env):
    env.knows({OLD: {}, env.beside: {}, "/home/user/old-shop": {}})
    env.h.local("/home/user/old-shop").mkdir()
    [row] = env.list()  # still named, so you know
    refused(env, "shared-name", env.look)
    env.knows({OLD: {}, env.beside: {}, "/home/user/code-shop": {}})
    env.h.local("/home/user/code-shop").mkdir()
    refused(env, "shared-name", env.look)


def test_a_link(env, tmp_path):
    os.rename(env.old, tmp_path / "elsewhere")
    env.old.symlink_to(tmp_path / "elsewhere")
    refused(env, "symlink", env.look)


def test_something_changed_since_the_preview(env):
    p = env.look()
    (env.mem() / "late.md").write_text("late")
    refused(env, "changed", lambda: moved.apply(env.homes, env.db, env.store, p["confirm_id"], ["match"], nobody))


@pytest.mark.parametrize("fails_at", range(1, 9))
@pytest.mark.parametrize("joined", [False, True])
def test_a_failure_at_any_step_puts_everything_back(env, monkeypatch, joined, fails_at):
    """A file another program has open: Windows refuses to move it."""
    if joined:
        env.beside_notes()
    env.settings.parent.mkdir(exist_ok=True)
    env.settings.write_text(json.dumps({"autoMemoryDirectory": f"{OLD}/.claude/memory", "x": 1}))
    before, n, broken = tree(env.w), [0], [False]

    def sometimes(real):
        def f(*a, **k):
            n[0] += 1
            if n[0] == fails_at and not broken[0]:
                broken[0] = True
                raise PermissionError(13, "in use")
            return real(*a, **k)

        return f

    p = env.look()
    for owner, name in ((moved, "_rename"), (item_delete, "_move"), (writes, "create_new"), (writes, "atomic_write")):
        monkeypatch.setattr(owner, name, sometimes(getattr(owner, name)))
    try:
        r = moved.apply(env.homes, env.db, env.store, p["confirm_id"], ["match"], nobody)
    except PermissionError:
        assert tree(env.w) == before
        assert not list(writes.trash_root().glob("*"))
    else:
        assert not broken[0] and not env.old.exists()
        n[0] = 0
        env.back(r["undo_id"])
        assert tree(env.w) == before


@pytest.mark.parametrize("fails_at", range(1, 9))
@pytest.mark.parametrize("joined", [False, True])
def test_an_undo_that_fails_at_any_step_can_be_tried_again(env, monkeypatch, joined, fails_at):
    if joined:
        env.beside_notes()
    env.settings.parent.mkdir(exist_ok=True)
    env.settings.write_text(json.dumps({"autoMemoryDirectory": f"{OLD}/.claude/memory", "x": 1}))
    start = tree(env.w)
    uid = env.go()
    moved_, n, broken = tree(env.w), [0], [False]

    def sometimes(real):
        def f(*a, **k):
            n[0] += 1
            if n[0] == fails_at and not broken[0]:
                broken[0] = True
                raise PermissionError(13, "in use")
            return real(*a, **k)

        return f

    with monkeypatch.context() as mp:
        for owner, name in ((moved, "_rename"), (item_delete, "_move"), (writes, "move"), (writes, "atomic_write")):
            mp.setattr(owner, name, sometimes(getattr(owner, name)))
        try:
            env.back(uid)
        except PermissionError:
            assert tree(env.w) == moved_
        else:
            assert not broken[0]
    if broken[0]:
        env.back(uid)
    assert tree(env.w) == start


def test_stopped_in_the_middle_can_be_undone(env, monkeypatch):
    """The computer went off between two steps: no rollback ran."""
    before, real, n = tree(env.w), moved._rename, []

    def off(*a):
        n.append(1)
        if len(n) == 2:
            raise KeyboardInterrupt
        real(*a)

    p = env.look()
    monkeypatch.setattr(moved, "_rename", off)
    monkeypatch.setattr(moved.repo_memory, "_all_or_nothing", lambda *a: None)
    with pytest.raises(KeyboardInterrupt):
        moved.apply(env.homes, env.db, env.store, p["confirm_id"], ["match"], nobody)
    monkeypatch.setattr(moved, "_rename", real)
    assert tree(env.w) != before
    [row] = [i for i in trash_list.listing(env.homes, env.db) if i["kind"] == "moved-project"]
    env.back(row["id"])
    assert tree(env.w) == before


# --- the setting, and what only you can do --------------------------------------------------------


def test_a_setting_with_the_old_path_is_put_right(env):
    env.settings.parent.mkdir(exist_ok=True)
    env.settings.write_text('{\n\t"env": {"K": "very-secret"},\n\t"autoMemoryDirectory": "%s/.claude/memory"\n}\n' % OLD)
    (env.repo / ".claude" / "memory").mkdir()
    before = tree(env.w)
    p = env.look()
    assert "secret" not in json.dumps(p)
    uid = env.go()
    assert json.loads(env.settings.read_text())["autoMemoryDirectory"] == f"{NEW}/.claude/memory"
    assert memory_place.folder_for(env.h, NEW) == env.repo / ".claude" / "memory"
    env.back(uid)
    assert tree(env.w) == before


def test_only_the_setting_is_left_to_fix(env):
    shutil.rmtree(env.old)
    env.knows({OLD: {}, NEW: {}})
    env.settings.parent.mkdir(exist_ok=True)
    env.settings.write_text(json.dumps({"autoMemoryDirectory": f"{OLD}/.claude/memory"}))
    before = tree(env.w)
    uid = env.go()
    assert f"{NEW}/.claude/memory" in env.settings.read_text()
    env.back(uid)
    assert tree(env.w) == before


def test_a_setting_changed_since_is_not_overwritten_by_undo(env):
    env.settings.parent.mkdir(exist_ok=True)
    env.settings.write_text(json.dumps({"autoMemoryDirectory": f"{OLD}/.claude/memory"}))
    uid = env.go()
    env.settings.write_text(json.dumps({"autoMemoryDirectory": "/elsewhere"}))
    refused(env, "changed", lambda: env.back(uid))
    env.settings.write_text(json.dumps({"autoMemoryDirectory": f"{NEW}/.claude/memory", "later": 1}))
    env.back(uid)
    assert json.loads(env.settings.read_text()) == {"autoMemoryDirectory": f"{OLD}/.claude/memory", "later": 1}


def test_what_wellkept_doesnt_change_is_named(env):
    env.knows({OLD: {"mcpServers": {"stripe": {"env": {"KEY": "never-shown"}}}}, env.beside: {}})
    env.settings.parent.mkdir(exist_ok=True)
    shared = env.settings.with_name("settings.json")
    shared.write_text(json.dumps({"autoMemoryDirectory": f"{OLD}/notes", "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": f"TOKEN=never-shown sh {OLD}/check.sh"}]}]}}))
    before = env.h.claude_json.read_bytes(), shared.read_bytes()
    p = env.look()
    said = " ".join(p["steps"])
    assert "trust" in said and "stripe" in said and "PreToolUse" in said and "autoMemoryDirectory" in said
    assert "never-shown" not in json.dumps(p) and "never-read" not in json.dumps(p)
    env.go()
    assert (env.h.claude_json.read_bytes(), shared.read_bytes()) == before


def test_notes_in_a_folder_claude_code_made_again_are_named(env):
    (env.h.local(OLD) / ".claude" / "memory").mkdir(parents=True)
    (env.h.local(OLD) / ".claude" / "memory" / "x.md").write_text("x")
    assert any("1 note" in s and OLD in s for s in env.look()["steps"])


# --- undo after you went on working ---------------------------------------------------------------


def test_undo_leaves_new_chats_and_brings_the_notes_as_they_are_now(env):
    uid = env.go()
    (env.new / f"{OTHER}.jsonl").write_text("{}\n")
    (env.new / "memory" / "later.md").write_bytes(note("later"))
    p = env.back(uid)
    assert (p["exact"], p["added"]) == (False, 1)
    assert [x.name for x in env.new.iterdir()] == [f"{OTHER}.jsonl"]
    assert (env.mem() / "later.md").is_file() and env.chat_file.is_file()


def test_undo_refuses_when_a_joined_note_changed(env):
    env.beside_notes()
    uid = env.go()
    (env.new / "memory" / "pay.md").write_text("changed")
    refused(env, "changed", lambda: env.back(uid))


def test_undo_when_the_old_place_is_used_again(env):
    uid = env.go()
    env.mem().mkdir(parents=True)
    (env.mem() / "x.md").write_text("x")
    refused(env, "left", lambda: env.back(uid))


def test_undo_after_the_notes_went_into_the_repo(env):
    uid = env.go()
    shutil.rmtree(env.new / "memory")
    refused(env, "notes-moved", lambda: env.back(uid))


def test_a_note_deleted_before_the_move_comes_back_in_the_new_place(env):
    n = memory_manager.build(env.homes)["notes"][0]
    p = memory_delete.preview_delete(env.homes, n["id"], env.store, nobody)
    gone = memory_delete.apply_delete(env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])["trash_id"]
    env.go()
    memory_delete.apply_undo(env.store, memory_delete.preview_undo(env.store, gone)["confirm_id"])
    assert (env.new / "memory" / "pay.md").is_file() and not env.old.exists()


# --- pins and kept copies --------------------------------------------------------------------------


def test_pins_and_kept_copies_go_along_and_back(env):
    cid = pins.chat_id(env.h, env.chat_file)
    archive.keep_apply(env.homes, env.db, env.store, archive.keep_preview(env.homes, env.db, cid, env.store)["confirm_id"])
    was = pins.read()
    uid = env.go()
    new = pins.chat_id(env.h, env.new / env.chat_file.name)
    assert list(pins.read()) == [new] and pins.read()[new]["file"] == [env.new.name, env.chat_file.name]
    assert archive.manifest(new)["folder"] == env.new.name and archive.manifest(cid) is None
    assert not pins.is_gone(env.h, pins.read()[new])
    env.back(uid)
    assert pins.read() == was and archive.manifest(cid)["folder"] == env.old.name


# --- the server -------------------------------------------------------------------------------------


def test_the_api_end_to_end(env):
    app = create_app("tok", 46189, homes=env.homes, db_path=env.db)
    c = TestClient(app, base_url="http://127.0.0.1:46189", headers={"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:46189"})
    before = tree(env.w)
    try:
        [row] = c.get("/api/memory").json()["moved"]
        assert c.post("/api/moved/preview", json={"id": "wsl:nope"}).status_code == 404
        p = c.post("/api/moved/preview", json={"id": row["id"]}).json()
        r = c.post("/api/moved/apply", json={"confirm_id": p["confirm_id"], "acknowledged": ["match"]}).json()
        assert c.get("/api/memory").json()["moved"] == []
        [t] = [i for i in c.get("/api/trash").json()["items"] if i["id"] == r["undo_id"]]
        assert (t["kind"], t["undo"], t["title"], t["where"]) == ("moved-project", "project", "shop", NEW)
        u = c.post("/api/moved/undo/preview", json={"undo_id": r["undo_id"]}).json()
        assert c.post("/api/moved/undo/apply", json={"confirm_id": u["confirm_id"], "acknowledged": []}).status_code == 200
    finally:
        app.close()
    assert tree(env.w) == before
    [t] = [i for i in trash_list.listing(env.homes, env.db) if i["id"] == r["undo_id"]]
    assert t["undone"] and t["undo"] is None


# --- /code-review ------------------------------------------------------------------------------------


def delete(env, name):
    [n] = [n for n in memory_manager.build(env.homes)["notes"] if n["file"] == name]
    p = memory_delete.preview_delete(env.homes, n["id"], env.store, nobody)
    return memory_delete.apply_delete(env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])["trash_id"]


def restore(env, gone):
    memory_delete.apply_undo(env.store, memory_delete.preview_undo(env.store, gone)["confirm_id"])


def test_a_note_deleted_after_an_undone_move_comes_back_where_it_was(env):
    env.back(env.go())
    mem = env.new / "memory"
    mem.mkdir(parents=True)
    (mem / "new.md").write_bytes(note("new"))
    gone = delete(env, "new.md")
    restore(env, gone)
    assert (mem / "new.md").is_file() and not (env.mem() / "new.md").exists()


def test_a_new_project_at_the_old_path_keeps_its_own_notes(env):
    env.go()
    env.mem().mkdir(parents=True)
    (env.mem() / "own.md").write_bytes(note("own"))
    restore(env, delete(env, "own.md"))
    assert (env.mem() / "own.md").is_file() and not (env.new / "memory" / "own.md").exists()


def test_a_note_deleted_while_moved_follows_the_undo(env):
    (env.mem() / "more.md").write_bytes(note("more"))
    uid = env.go()
    gone = delete(env, "pay.md")
    env.back(uid)
    restore(env, gone)
    assert (env.mem() / "pay.md").is_file()


def test_undo_leaves_the_pins_of_chats_that_didnt_move(env):
    env.beside_notes()
    for f in (env.new / f"{OTHER}.jsonl", env.chat_file):
        pins.set_pin(env.homes, env.db, pins.chat_id(env.h, f), True)
    was = pins.read()
    env.back(env.go())
    assert pins.read() == was and not any(pins.is_gone(env.h, p) for p in was.values())


def in_mono(env_type=Move, **k):
    class Mono(env_type):
        old_path, new_path = "/home/user/old/mono/web", "/home/user/code/mono/web"

    return Mono(**k)


def test_a_chat_open_in_the_repos_main_folder(tmp_path, monkeypatch):
    env = in_mono(tmp=tmp_path, monkeypatch=monkeypatch)
    main = env.h.local("/home/user/code/mono")
    (main / ".git").mkdir()
    there = running("wsl", "/home/user/code/mono")
    refused(env, "chat-open", lambda: env.look(there))
    refused(env, "chat-open", lambda: env.go(there))
    uid = env.go()
    refused(env, "chat-open", lambda: env.back(uid, there))
    env.back(uid)


def test_notes_under_the_old_repos_main_folder_are_offered_too(tmp_path, monkeypatch):
    """Claude was only started in web/, but its notes are filed under the repo."""
    env = in_mono(tmp=tmp_path, monkeypatch=monkeypatch)
    (env.h.local("/home/user/code/mono") / ".git").mkdir()
    env.h.local("/home/user/old/mono").rmdir()
    mem = env.folder("/home/user/old/mono") / "memory"
    mem.mkdir(parents=True)
    (mem / "repo.md").write_bytes(note("repo"))
    rows = {r["old"]: (r["new"], r["notes"]) for r in env.list()}
    assert rows == {"/home/user/old/mono": ("/home/user/code/mono", 1), env.old_path: (env.new_path, 1)}


def test_wellkept_knows_the_new_place_before_claude_was_started_there(env):
    env.go()
    [f] = memory_manager.build(env.homes)["folders"]
    assert (f["project"], f["known_project"]) == (NEW, True)
    os.rename(env.repo, env.h.local("/home/user/shop"))
    [row] = env.list()
    assert (row["old"], row["new"], row["notes"], row["chats"]) == (NEW, "/home/user/shop", 1, 1)


def test_undoing_the_first_of_two_moves_says_to_undo_the_second_first(env):
    shutil.rmtree(env.mem())
    first = env.go()
    os.rename(env.repo, env.h.local("/home/user/shop"))
    second = env.go()
    refused(env, "chats-moved", lambda: env.back(first))
    env.back(second)
    env.back(first)
    assert env.chat_file.is_file()


def test_an_edit_from_before_the_move_can_still_be_undone(env):
    before = (env.mem() / "pay.md").read_bytes()
    [n] = memory_manager.build(env.homes)["notes"]
    raw = before.decode()
    p = global_edit.preview_note(env.homes, n["id"], raw + "more\n", global_edit.basis_of(before), env.store)
    uid = global_edit.apply(env.homes, env.store, p["confirm_id"])["undo_id"]
    mem = env.beside_notes()
    (mem / "pay.md").write_bytes(note("pay", "another text"))
    env.go()
    global_edit.undo_apply(env.homes, env.store, global_edit.undo_preview(env.homes, uid, env.store)["confirm_id"])
    assert (mem / "pay-2.md").read_bytes() == before
    assert (mem / "pay.md").read_bytes() == note("pay", "another text")


def test_a_fork_from_before_the_move_can_still_be_undone(env):
    fid = "dddd4444-0000-4000-8000-000000000004"
    f = env.old / f"{fid}.jsonl"
    f.write_text("{}\n")
    os.utime(f, (1, 1))
    fork._forks_dir().mkdir(parents=True)
    (fork._forks_dir() / f"{fid}.json").write_text(json.dumps({
        "id": fid, "path": str(f), "home": "wsl", "home_label": "WSL", "title": "t", "created": "x", "created_ns": 1, "sha": writes.file_sha(f),
        "resume": f"cd {OLD} && claude --resume {fid}"}))
    uid = env.go()
    [row] = fork.list_forks()
    assert row["resume"] == f"cd '{NEW}' && claude --resume {fid}"
    env.back(uid)
    assert fork.list_forks()[0]["resume"].startswith(f"cd {OLD}")
    env.go()
    p = fork.preview_undo(env.store, fid)
    fork.apply_undo(env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    assert not (env.new / f.name).exists()


def test_a_setting_wellkept_doesnt_change_is_no_reconnect(env):
    shutil.rmtree(env.old)
    env.knows({OLD: {}, env.beside: {}, NEW: {}})
    env.settings.parent.mkdir()
    (env.repo / ".claude" / "settings.json").write_text(json.dumps({"autoMemoryDirectory": f"{OLD}/notes"}))
    assert len(env.list()) == 1
    refused(env, "by-hand", env.look)


def test_undo_can_be_tried_again_when_the_join_made_the_index(env, monkeypatch):
    mem = env.beside_notes()
    (mem / "MEMORY.md").unlink()
    start = tree(env.w)
    uid = env.go()

    def locked(*a):
        raise PermissionError(13, "in use")

    with monkeypatch.context() as mp:
        mp.setattr(moved, "_rename", locked)
        with pytest.raises(PermissionError):
            env.back(uid)
    env.back(uid)
    assert tree(env.w) == start


def test_undo_of_a_join_takes_out_every_line_it_added(env):
    mem = env.beside_notes()
    env.index_file(b"# Shop\r\nUse Stripe only\r\n- [Pay](pay.md) - Stripe\r\n")
    uid = env.go()
    index = mem / "MEMORY.md"
    index.write_bytes(index.read_bytes() + b"- [Later](later.md) - l\n")
    env.back(uid)
    assert index.read_bytes() == b"- [New](new.md) - n\n- [Later](later.md) - l\n"


def test_a_file_that_is_no_chat_in_both_places(env):
    env.beside_notes()
    (env.old / "sessions-index.json").write_text("old")
    (env.new / "sessions-index.json").write_text("new")
    start = tree(env.w)
    uid = env.go()
    assert (env.new / "sessions-index.json").read_text() == "new" and not env.old.exists()
    env.back(uid)
    assert tree(env.w) == start


def test_a_folder_that_is_no_chat_in_both_places_is_named_as_that(env):
    for d in (env.old, env.new):
        (d / "extra").mkdir(parents=True)
        (d / "extra" / "x").write_text("x")
    refused(env, "exists", env.look)


def test_a_move_made_before_these_fixes_can_be_undone(env):
    start = tree(env.w)
    uid = env.go()
    d = writes.trash_root() / uid
    m = writes.read_manifest(d)
    for k in ("at", "main", "lines", "other", "as", "pinned"):
        m.pop(k, None)
    (d / "manifest.json").write_text(json.dumps(m))
    env.back(uid)
    assert tree(env.w) == start


def test_a_clock_that_goes_back_doesnt_mix_up_the_order(env, monkeypatch):
    """WSL sets its clock back by seconds now and then (seen 2026-12-26: 2.9 s)."""
    clock = [10**19]

    def back():
        clock[0] -= 10**9
        return clock[0]

    monkeypatch.setattr(writes.time, "time_ns", back)
    gone = delete(env, "pay.md")
    (env.mem() / "more.md").write_bytes(note("more"))
    uid = env.go()
    late = delete(env, "more.md")
    env.back(uid)
    for x in (gone, late):
        restore(env, x)
    assert (env.mem() / "pay.md").is_file() and (env.mem() / "more.md").is_file()
