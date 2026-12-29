"""Keep a project's notes in its repo. Preview, move, undo, and notes an open chat left behind (measured)."""

import errno
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from test_note_save import Env
from test_redact_keys import KEYS, sample
from wellkept import writes, wsl
from wellkept.features import global_edit, guards, item_delete, memory_delete, memory_manager, memory_place, repo_memory
from wellkept.features import trash as trash_list
from wellkept.homes import Home
from wellkept.parse.live import Status
from wellkept.server import create_app

SHOP = "/home/user/shop"
VALUE = f"{SHOP}/.claude/memory"


def nobody(h):
    """No chat's process runs (live.running)."""
    return [], True


def running(home, cwd, session="x"):
    return lambda h: ([Status(1, session_id=session, cwd=cwd)] if h.id == home else [], True)


def git(folder, *args):
    return subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", *args], cwd=folder, check=True, capture_output=True, text=True).stdout


def note(name, kind="project", text="Stripe"):
    return f"---\nname: {name}\ndescription: d\nmetadata:\n  type: {kind}\n---\n\n{text}\n".encode()


class Repo(Env):
    def __init__(self, tmp, monkeypatch, **k):
        super().__init__(tmp, monkeypatch, **k)
        os.utime(self.chat_file, (1, 1))  # no chat was used just now
        self.h.claude_json.write_text(json.dumps({"projects": {self.cwd: {}}}))
        self.repo = self.h.local(self.cwd)
        git(self.repo, "init", "-q")
        self.new = self.repo / ".claude" / "memory"
        self.settings = self.repo / ".claude" / "settings.local.json"
        self.exclude = self.repo / ".git" / "info" / "exclude"
        self.index_file(b"- [Pay](pay.md) \xe2\x80\x94 Stripe\r\n")
        (self.mem() / "pay.md").write_bytes(b"\xef\xbb\xbf" + note("pay"))
        (self.mem() / "ship.md").write_bytes(note("ship", text="Fridays"))
        (self.mem() / "more").mkdir()
        (self.mem() / "more" / "raw.bin").write_bytes(bytes(range(256)))

    def folder_id(self):
        return next(f for f in memory_manager.build(self.homes)["folders"])["id"]

    def look(self, chats=nobody):
        return repo_memory.preview(self.homes, self.folder_id(), self.store, chats)

    def move(self, chats=nobody):
        p = self.look(chats)
        return repo_memory.apply(self.homes, self.store, p["confirm_id"], [w["code"] for w in p["warnings"]])["undo_id"]

    def back(self, undo_id):
        p = repo_memory.undo_preview(self.homes, self.store, undo_id, nobody)
        repo_memory.undo_apply(self.homes, self.store, p["confirm_id"], [w["code"] for w in p.get("warnings", [])])
        return p


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Repo(tmp_path, monkeypatch)


def tree(*roots):
    """Every file and folder with its bytes; the clock and git's own index don't count."""
    return {str(p): p.read_bytes() if p.is_file() else None for r in roots for p in sorted(r.rglob("*")) if p.name != "index"}


def all_of(env):
    return tree(env.w)


# --- the move -----------------------------------------------------------------------------------


def test_preview_changes_nothing_and_says_what_moves(env):
    before = all_of(env)
    p = env.look()
    assert all_of(env) == before
    assert p["notes"] == 2 and p["to"] == ".claude/memory" and p["project"] == SHOP
    assert p["files"] == ["MEMORY.md", "more/raw.bin", "pay.md", "ship.md"]
    assert any("autoMemoryDirectory" in ln and VALUE in ln for ln in p["settings"]["diff"]) and p["settings"]["new"]
    assert any("settings.local.json" in ln for ln in p["exclude"]["diff"])
    assert p["warnings"] == []


def test_the_notes_move_byte_for_byte(env):
    was = {str(p.relative_to(env.mem())): p.read_bytes() for p in env.mem().rglob("*") if p.is_file()}
    times = {p.name: int(p.stat().st_mtime) for p in env.mem().rglob("*") if p.is_file()}
    uid = env.move()
    assert {str(p.relative_to(env.new)): p.read_bytes() for p in env.new.rglob("*") if p.is_file()} == was
    assert {p.name: int(p.stat().st_mtime) for p in env.new.rglob("*") if p.is_file()} == times
    assert not env.mem().exists()
    assert json.loads(env.settings.read_text()) == {"autoMemoryDirectory": VALUE}
    assert memory_place.folder_for(env.h, SHOP) == env.new
    copy = writes.trash_root() / uid / "memory"
    assert {str(p.relative_to(copy)): p.read_bytes() for p in copy.rglob("*") if p.is_file()} == was  # the backup
    # git sees the notes, not the settings
    seen = git(env.repo, "status", "--porcelain", "-uall")
    assert ".claude/memory/pay.md" in seen and "settings.local.json" not in seen
    f = memory_manager.build(env.homes)["folders"][0]
    assert f["moved"]["uncommitted"] == 4 and f["moved"]["undo"] == uid
    git(env.repo, "add", ".")
    git(env.repo, "commit", "-qm", "notes")
    assert memory_manager.build(env.homes)["folders"][0]["moved"]["uncommitted"] == 0


@pytest.mark.parametrize("text", ['{}', '{\n  "permissions": {"allow": ["x"]}\n}\n', '{\r\n\t"env": {},\r\n\t"x": [1,2]\r\n}', '{"a":1}', '\ufeff{ "a" : "\\u00e9" }\n', '{\n}\n'])
def test_the_settings_file_keeps_every_other_byte_and_undo_is_exact(env, text):
    env.settings.parent.mkdir()
    env.settings.write_bytes(text.encode())
    before = all_of(env)
    uid = env.move()
    now = json.loads(env.settings.read_text(encoding="utf-8-sig"))
    assert now.pop("autoMemoryDirectory") == VALUE and now == json.loads(text.removeprefix("\ufeff"))
    assert env.back(uid)["exact"]
    assert all_of(env) == before


def test_undo_without_a_settings_file_removes_ours(env):
    before = all_of(env)
    assert env.back(env.move())["exact"]
    assert all_of(env) == before and not (env.repo / ".claude").exists()


def test_the_settings_diff_hides_values(env):
    env.settings.parent.mkdir()
    env.settings.write_text(json.dumps({"env": {"KEY": "plainvalue"}}, indent=2))
    assert "plainvalue" not in json.dumps(env.look())


def test_git_already_ignoring_the_settings_leaves_exclude_alone(env):
    (env.repo / ".gitignore").write_text("settings.local.json\n")
    was = env.exclude.read_bytes()
    assert env.look()["exclude"] is None
    env.move()
    assert env.exclude.read_bytes() == was


# --- refused ------------------------------------------------------------------------------------


def refused(env, code, chats=nobody):
    before, fid = all_of(env), env.folder_id()
    with pytest.raises(writes.WriteRefused) as e:
        repo_memory.preview(env.homes, fid, env.store, chats)
    assert e.value.code == code and all_of(env) == before
    return str(e.value)


def test_no_git(env):
    shutil.rmtree(env.repo / ".git")
    refused(env, "no-git")


def test_folder_gone(env):
    shutil.rmtree(env.repo)
    refused(env, "project-gone")


def test_unknown_project(env):
    env.h.claude_json.write_text("{}")
    refused(env, "unknown-project")


def test_settings_file_in_git(env):
    env.settings.parent.mkdir()
    env.settings.write_text("{}")
    git(env.repo, "add", "-f", ".claude/settings.local.json")
    assert "settings.local.json" in refused(env, "in-git")


@pytest.mark.parametrize("rule", [".claude/", ".claude/memory/", "*.md"])
def test_notes_that_git_would_ignore(env, rule):
    (env.repo / ".gitignore").write_text(rule + "\n")
    refused(env, "ignored")


def test_the_repo_already_has_notes(env):
    env.new.mkdir(parents=True)
    (env.new / "x.md").write_text("x")
    refused(env, "not-empty")


def test_an_empty_folder_there_is_fine(env):
    env.new.mkdir(parents=True)
    env.back(env.move())
    assert env.new.is_dir()  # it was there before


@pytest.mark.parametrize("what", [".claude", "memory", "settings", "old"])
def test_links(env, tmp_path, what):
    out = tmp_path / "out"
    out.mkdir()
    if what == ".claude":
        (env.repo / ".claude").symlink_to(out)
    else:
        (env.repo / ".claude").mkdir()
    if what == "memory":
        env.new.symlink_to(out)
    if what == "settings":
        (out / "s.json").write_text("{}")
        env.settings.symlink_to(out / "s.json")
    if what == "old":
        (env.mem() / "ship.md").unlink()
        (env.mem() / "ship.md").symlink_to(out / "s.json")
    refused(env, "link" if what == "old" else "symlink")


def test_memory_off(env):
    (env.h.config_dir / "settings.json").write_text('{"autoMemoryEnabled": false}')
    refused(env, "memory-off")


def test_already_moved(env):
    env.move()
    refused(env, "already")


@pytest.mark.parametrize("where", ["user", "local"])
def test_a_setting_that_is_there_already(env, where):
    p = env.h.config_dir / "settings.json" if where == "user" else env.settings
    p.parent.mkdir(exist_ok=True)
    p.write_text('{"autoMemoryDirectory": "relative/x"}')
    refused(env, "has-setting")


@pytest.mark.parametrize("text", ["{ nope", "[1]", '{"cleanupPeriodDays": "x"}'])
def test_a_settings_file_that_is_broken_or_off(env, text):
    env.settings.parent.mkdir()
    env.settings.write_text(text)
    refused(env, "not-json" if "cleanup" not in text else "off")


def other_home(env, tmp_path, project):
    root = tmp_path / "win"
    (root / ".claude").mkdir(parents=True)
    h = Home("windows", "Windows", root, "C:\\Users\\user", True, root / ".claude", drive_prefix=str(tmp_path / "mnt"))
    h.claude_json.write_text(json.dumps({"projects": {project: {}}}))
    env.homes.append(h)
    return h


def test_a_folder_that_both_sides_use(env, tmp_path):
    other_home(env, tmp_path, "D:/shop")
    (tmp_path / "mnt/d").mkdir(parents=True)
    (tmp_path / "mnt/d/shop").symlink_to(env.repo)  # the same folder, seen from Windows
    assert "Windows" in refused(env, "shared")


def test_another_project_on_the_other_side_is_fine(env, tmp_path):
    other_home(env, tmp_path, "D:/other")
    (tmp_path / "mnt/d/other").mkdir(parents=True)
    assert env.look()["notes"] == 2


def test_the_path_is_written_the_way_its_own_claude_code_does():
    assert repo_memory.setting_value("D:/shop") == "D:/shop/.claude/memory"
    assert repo_memory.setting_value("C:\\Users\\user\\shop") == "C:\\Users\\user\\shop\\.claude\\memory"
    with pytest.raises(writes.WriteRefused) as e:
        repo_memory.setting_value("\\\\wsl.localhost\\Ubuntu\\home\\user\\shop")
    assert e.value.code == "other-side"


# --- warnings -----------------------------------------------------------------------------------


def codes(p):
    return {w["code"]: w for w in p["warnings"]}


def test_notes_about_you_are_named_strongly(env):
    (env.mem() / "me.md").write_bytes(note("my-values", "user"))
    (env.mem() / "me2.md").write_bytes(note("my-skills", "user"))
    w = codes(env.look())["personal"]
    assert w["strong"] and w["text"] == "2 notes are about you personally; anyone who can open the repo can read them: my-values, my-skills."


@pytest.mark.parametrize("name", KEYS)
def test_the_scan_names_notes_with_keys_and_never_the_values(env, name):
    text, secret = sample(name)
    (env.mem() / "keys.md").write_bytes(note("keys", text=text))
    p = env.look()
    assert codes(p)["secret"]["strong"] and "keys" in codes(p)["secret"]["text"]
    assert secret not in json.dumps(p, ensure_ascii=False)


def test_a_key_in_a_notes_name_or_in_the_index(env):
    secret = KEYS["github"][1]
    (env.mem() / "k.md").write_bytes(note(secret))
    env.index_file(f"- [Pay](pay.md) {secret}\n".encode())
    p = env.look()
    assert "MEMORY.md" in codes(p)["secret"]["text"] and secret not in json.dumps(p)


def test_an_email_address(env):
    (env.mem() / "mail.md").write_bytes(note("mail", text="write to jane@shop.example, clone git@github.com:x/y"))  # leak-check: allow
    w = codes(env.look())["email"]
    assert w["text"].startswith("1 note holds an email address: mail") and "jane@" not in w["text"]
    (env.mem() / "mail.md").write_bytes(note("mail", text="clone git@github.com:x/y"))  # leak-check: allow
    assert "email" not in codes(env.look())


@pytest.mark.parametrize("cwd, warned", [(SHOP, True), (f"{SHOP}/web", True), ("/home/user/shop2", False), (None, False)])
def test_an_open_chat(env, cwd, warned):
    assert ("chat_open" in codes(env.look(running("wsl", cwd)))) == warned
    assert "chat_open" not in codes(env.look(running("windows", cwd)))


def test_a_chat_used_just_now_and_closed_again_is_no_warning(env):
    """The first real undo: a `claude -p` had just ended, and wellkept said a chat was open."""
    os.utime(env.chat_file)
    assert "chat_open" not in codes(env.look())
    uid = env.move()
    assert repo_memory.undo_preview(env.homes, env.store, uid, nobody)["warnings"] == []


def test_a_chat_of_this_project_that_went_to_another_folder(env):
    assert "chat_open" in codes(env.look(running("wsl", "/home/user/elsewhere", env.chat_file.stem)))


def test_when_processes_cant_be_checked_a_chat_used_just_now_may_be_open(env):
    cant = lambda h: ([], False)
    assert "chat_open" not in codes(env.look(cant))
    os.utime(env.chat_file)
    assert "may still be open" in codes(env.look(cant))["chat_open"]["text"]


def test_warnings_need_a_tick(env):
    (env.mem() / "me.md").write_bytes(note("me", "user"))
    p, before = env.look(), all_of(env)
    with pytest.raises(writes.WriteRefused) as e:
        repo_memory.apply(env.homes, env.store, p["confirm_id"], [])
    assert e.value.code == "needs-ack" and all_of(env) == before


# --- nothing half done --------------------------------------------------------------------------


@pytest.mark.parametrize("change", ["note", "new note", "settings", "target", "exclude", "setting elsewhere"])
def test_something_changed_after_the_preview(env, change):
    p = env.look()
    if change == "note":
        (env.mem() / "pay.md").write_text("new")
    elif change == "new note":
        (env.mem() / "z.md").write_text("new")
    elif change == "settings":
        env.settings.parent.mkdir()
        env.settings.write_text('{"a": 1}')
    elif change == "target":
        env.new.mkdir(parents=True)
        (env.new / "x.md").write_text("x")
    elif change == "exclude":
        env.exclude.write_text("x\n")
    else:
        (env.h.config_dir / "settings.json").write_text('{"autoMemoryDirectory": "/x"}')
    before = all_of(env)
    with pytest.raises(writes.WriteRefused):
        repo_memory.apply(env.homes, env.store, p["confirm_id"], [])
    assert all_of(env) == before and list(writes.trash_root().glob("*")) == []


STEPS = ["copytree", "atomic_write", "create_new", "_move", "write_manifest-2"]


@pytest.mark.parametrize("step", STEPS)
def test_a_failure_at_any_step_puts_everything_back(env, monkeypatch, step):
    p, before = env.look(), all_of(env)
    boom = OSError("disk full")
    if step == "copytree":
        real = shutil.copytree

        def half(src, dst, *a, **k):
            real(src, dst, *a, **k)
            raise boom
        monkeypatch.setattr(repo_memory.shutil, "copytree", half)
    elif step == "_move":
        monkeypatch.setattr(item_delete, "_move", lambda *a: (_ for _ in ()).throw(boom))
    elif step == "write_manifest-2":
        real_m, n = writes.write_manifest, []

        def second(d, m):
            n.append(1)
            if len(n) == 2:
                raise boom
            real_m(d, m)
        monkeypatch.setattr(writes, "write_manifest", second)
        uid = repo_memory.apply(env.homes, env.store, p["confirm_id"], [])["undo_id"]  # all is done: undo must still work
        monkeypatch.undo()
        monkeypatch.setenv("HOME", str(env.w.parent / "nohome"))
        monkeypatch.setenv("WELLKEPT_HOME", str(env.w.parent / "wk"))
        env.back(uid)
        assert all_of(env) == before
        return
    else:
        monkeypatch.setattr(writes, step, lambda *a, **k: (_ for _ in ()).throw(boom))
    with pytest.raises(OSError):
        repo_memory.apply(env.homes, env.store, p["confirm_id"], [])
    assert all_of(env) == before and list(writes.trash_root().glob("*")) == []


def test_a_note_written_during_the_move_is_not_lost(env, monkeypatch):
    p, real = env.look(), shutil.copytree

    def copy(src, dst, *a, **k):
        real(src, dst, *a, **k)
        (env.mem() / "late.md").write_text("late")
    monkeypatch.setattr(repo_memory.shutil, "copytree", copy)
    with pytest.raises(writes.WriteRefused) as e:
        repo_memory.apply(env.homes, env.store, p["confirm_id"], [])
    assert e.value.code == "changed" and (env.mem() / "late.md").exists() and not env.new.exists() and not env.settings.exists()


# --- undo ---------------------------------------------------------------------------------------


def test_undo_brings_the_notes_back_as_they_are_now(env):
    uid = env.move()
    (env.new / "new.md").write_bytes(note("new"))
    (env.new / "pay.md").write_bytes(b"changed")
    (env.new / "ship.md").unlink()
    env.settings.write_text(json.dumps({**json.loads(env.settings.read_text()), "later": 1}))
    git(env.repo, "add", "-f", ".claude/memory/new.md")
    p = env.back(uid)
    assert not p["exact"] and (p["added"], p["changed"], p["gone"], p["in_git"]) == (1, 1, ["ship.md"], True)
    assert (env.mem() / "new.md").read_bytes() == note("new") and (env.mem() / "pay.md").read_bytes() == b"changed"
    assert json.loads(env.settings.read_text()) == {"later": 1} and not env.new.exists()
    assert (writes.trash_root() / uid / "memory" / "ship.md").exists()  # still in the trash


def undo_refused(env, uid, code):
    before = all_of(env)
    with pytest.raises(writes.WriteRefused) as e:
        env.back(uid)
    assert e.value.code == code and all_of(env) == before


def test_undo_on_a_branch_without_the_notes(env):
    uid = env.move()
    shutil.rmtree(env.new)
    undo_refused(env, uid, "branch")


def test_undo_when_notes_were_left_in_the_old_place(env):
    uid = env.move()
    env.mem().mkdir(parents=True)
    (env.mem() / "late.md").write_text("late")
    undo_refused(env, uid, "left")


@pytest.mark.parametrize("text, code", [('{"autoMemoryDirectory": "/elsewhere"}', "changed"), ("{ nope", "not-json")])
def test_undo_when_the_setting_was_changed(env, text, code):
    uid = env.move()
    env.settings.write_text(text)
    undo_refused(env, uid, code)


def test_undo_twice(env):
    uid = env.move()
    env.back(uid)
    with pytest.raises(writes.NotFound):
        env.back(uid)


def test_a_note_written_after_the_undo_preview(env):
    uid = env.move()
    p = repo_memory.undo_preview(env.homes, env.store, uid, nobody)
    (env.new / "late.md").write_text("late")
    before = all_of(env)
    with pytest.raises(writes.WriteRefused):
        repo_memory.undo_apply(env.homes, env.store, p["confirm_id"], [])
    assert all_of(env) == before


@pytest.mark.parametrize("step", ["copytree", "_move"])
def test_an_undo_that_fails_puts_everything_back(env, monkeypatch, step):
    uid = env.move()
    p, before = repo_memory.undo_preview(env.homes, env.store, uid, nobody), all_of(env)
    monkeypatch.setattr(repo_memory.shutil if step == "copytree" else item_delete, step, lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(OSError):
        repo_memory.undo_apply(env.homes, env.store, p["confirm_id"], [])
    assert all_of(env) == before
    monkeypatch.undo()


def test_a_guard_and_the_notes_share_gits_ignore_line(env, monkeypatch):
    """Taking one back must not let git see the settings file while the other still needs that."""
    ours = b"settings.local.json"
    if guards._shell(env.h) is None:
        pytest.skip("no shell")
    monkeypatch.setattr(guards, "must_work", lambda *a: None)  # this home's paths aren't real ones; test_guards.py tries it
    g = guards.preview(env.homes, "wsl", SHOP, "command", ["npm"], "Use uv.", env.store)
    gid = global_edit.apply(env.homes, env.store, g["confirm_id"])["undo_id"]
    uid = env.move()
    global_edit.undo_apply(env.homes, env.store, global_edit.undo_preview(env.homes, gid, env.store)["confirm_id"])
    assert ours in env.exclude.read_bytes()
    env.back(uid)
    uid = env.move()
    g = guards.preview(env.homes, "wsl", SHOP, "command", ["npm"], "Use uv.", env.store)
    global_edit.apply(env.homes, env.store, g["confirm_id"])
    env.back(uid)
    assert ours in env.exclude.read_bytes()


# --- notes left behind by an open chat ----------------------------------------------------------


def leave(env, files, index=b""):
    env.mem().mkdir(parents=True)
    for n, b in files.items():
        (env.mem() / n).write_bytes(b)
    if index:
        env.index_file(index)


def test_left_notes_move_too_and_undo_is_exact(env):
    env.move()
    leave(env, {"late.md": note("late"), "ship.md": note("ship", text="Mondays"), "pay.md": (env.new / "pay.md").read_bytes()}, b"- [Late](late.md) \xe2\x80\x94 x\n- [Ship](ship.md) \xe2\x80\x94 y\n- [Pay](pay.md) \xe2\x80\x94 Stripe\n")
    before = all_of(env)
    p = repo_memory.left_preview(env.homes, env.folder_id(), env.store)
    assert all_of(env) == before
    assert [(n["file"], n["as"]) for n in p["notes"]] == [("late.md", "late.md"), ("pay.md", None), ("ship.md", "ship-2.md")]
    r = repo_memory.left_apply(env.homes, env.store, p["confirm_id"], [])
    assert (env.new / "late.md").read_bytes() == note("late")
    assert (env.new / "ship.md").read_bytes() == note("ship", text="Fridays") and (env.new / "ship-2.md").read_bytes() == note("ship", text="Mondays")
    assert (env.new / "MEMORY.md").read_bytes().decode().endswith("- [Late](late.md) — x\r\n- [Ship](ship-2.md) — y\r\n") and not env.mem().exists()
    assert memory_manager.build(env.homes)["folders"][0]["moved"]["left"] == 0
    env.back(r["undo_id"])
    assert all_of(env) == before


def test_left_notes_when_something_changed_since(env):
    env.move()
    leave(env, {"late.md": note("late")})
    p = repo_memory.left_preview(env.homes, env.folder_id(), env.store)
    (env.mem() / "later.md").write_text("x")
    before = all_of(env)
    with pytest.raises(writes.WriteRefused):
        repo_memory.left_apply(env.homes, env.store, p["confirm_id"], [])
    assert all_of(env) == before


def test_left_notes_with_a_warning_need_a_tick_and_are_a_problem_on_the_page(env):
    env.move()
    leave(env, {"me.md": note("me", "user")})
    assert any(i["code"] == "left-notes" and i["level"] == "warn" for i in memory_manager.build(env.homes)["issues"])
    p, before = repo_memory.left_preview(env.homes, env.folder_id(), env.store), all_of(env)
    with pytest.raises(writes.WriteRefused) as e:
        repo_memory.left_apply(env.homes, env.store, p["confirm_id"], [])
    assert e.value.code == "needs-ack" and all_of(env) == before


def test_left_notes_need_the_repo_folder(env):
    env.move()
    shutil.rmtree(env.new)
    leave(env, {"late.md": note("late")})
    with pytest.raises(writes.WriteRefused) as e:
        repo_memory.left_preview(env.homes, env.folder_id(), env.store)
    assert e.value.code == "branch"


# --- trash page, server, stopped WSL ------------------------------------------------------------


def test_it_is_on_the_trash_page(env):
    uid = env.move()
    row = lambda: next(t for t in trash_list.listing(env.homes, env.db) if t["id"] == uid)
    assert (row()["kind"], row()["title"], row()["undo"], row()["home"]) == ("moved-notes", "shop", "repo", "wsl")
    env.back(uid)
    assert row()["undo"] is None and row()["undone"]


def test_the_server(env, tmp_path):
    c = TestClient(create_app("tok", 48123, homes=env.homes, db_path=env.db), base_url="http://127.0.0.1:48123")
    H = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    folder = c.get("/api/memory", headers=H).json()["folders"][0]
    assert folder["moved"] is None and folder["in_git"]
    p = c.post("/api/memory/repo/preview", json={"folder": folder["id"]}, headers=H).json()
    r = c.post("/api/memory/repo/apply", json={"confirm_id": p["confirm_id"], "acknowledged": [w["code"] for w in p["warnings"]]}, headers=H).json()
    folder = c.get("/api/memory", headers=H).json()["folders"][0]
    assert folder["moved"]["undo"] == r["undo_id"]
    u = c.post("/api/memory/repo/undo/preview", json={"undo_id": r["undo_id"]}, headers=H).json()
    assert c.post("/api/memory/repo/undo/apply", json={"confirm_id": u["confirm_id"]}, headers=H).status_code == 200
    assert c.get("/api/memory", headers=H).json()["folders"][0]["moved"] is None
    assert c.post("/api/memory/repo/preview", json={"folder": "/etc"}, headers=H).status_code == 404
    c.close()


def test_a_stopped_wsl_is_never_started(env, monkeypatch):
    p = env.look()

    def stopped(path):
        raise wsl.Stopped("Ubuntu")
    monkeypatch.setattr(wsl, "check", stopped)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("started something"))
    for act in (lambda: env.look(), lambda: repo_memory.apply(env.homes, env.store, p["confirm_id"], [])):
        with pytest.raises((wsl.Stopped, StopIteration)):
            act()


# --- after /code-review -------------------------------------------------------------------------


def codes_of(env):
    return [i["code"] for i in memory_manager.build(env.homes)["issues"]]


def test_an_open_chat_at_undo_needs_a_tick(env):
    uid = env.move()
    p, before = repo_memory.undo_preview(env.homes, env.store, uid, running("wsl", f"{SHOP}/web")), all_of(env)
    assert [w["code"] for w in p["warnings"]] == ["chat_open"]
    with pytest.raises(writes.WriteRefused) as e:
        repo_memory.undo_apply(env.homes, env.store, p["confirm_id"], [])
    assert e.value.code == "needs-ack" and all_of(env) == before

def test_notes_in_the_repo_that_no_setting_points_to_are_named(env):
    assert "repo-notes" not in codes_of(env)
    env.back(env.move())
    env.new.mkdir(parents=True)
    (env.new / "late.md").write_bytes(note("late"))
    assert "repo-notes" in codes_of(env)


def test_everything_left_behind_goes_along(env):
    env.move()
    leave(env, {"late.md": note("late")}, b"- [Late](late.md)\n- [Deep](topics/deep.md) - y\n- [Pay](pay.md) \xe2\x80\x94 Stripe\nA line of its own\n")
    (env.mem() / "topics").mkdir()
    (env.mem() / "topics/deep.md").write_bytes(note("deep"))
    (env.mem() / "more").mkdir()
    (env.mem() / "more/raw.bin").write_bytes(b"other")  # the repo has another more/raw.bin
    before = all_of(env)
    assert memory_manager.build(env.homes)["folders"][0]["moved"]["left"] == 3
    p = repo_memory.left_preview(env.homes, env.folder_id(), env.store)
    assert [(n["file"], n["as"]) for n in p["notes"]] == [("late.md", "late.md"), ("more/raw.bin", "more/raw-2.bin"), ("topics/deep.md", "topics/deep.md")]
    uid = repo_memory.left_apply(env.homes, env.store, p["confirm_id"], [])["undo_id"]
    assert (env.new / "topics/deep.md").read_bytes() == note("deep") and (env.new / "more/raw-2.bin").read_bytes() == b"other"
    index = (env.new / "MEMORY.md").read_text()
    assert index.count("pay.md") == 1 and "(topics/deep.md)" in index and index.endswith("A line of its own\n")
    env.back(uid)
    assert all_of(env) == before


def test_only_an_index_left_behind(env):
    env.move()
    leave(env, {}, b"- [Pay](pay.md) - new words\n")
    assert memory_manager.build(env.homes)["folders"][0]["moved"]["left"] == 1
    p = repo_memory.left_preview(env.homes, env.folder_id(), env.store)
    repo_memory.left_apply(env.homes, env.store, p["confirm_id"], [])
    assert b"new words" in (env.new / "MEMORY.md").read_bytes() and not env.mem().exists()


def delete(env, name):
    n = next(n for n in memory_manager.build(env.homes)["notes"] if n["file"] == name)
    p = memory_delete.preview_delete(env.homes, n["id"], env.store)
    return memory_delete.apply_delete(env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])["trash_id"]


def restore(env, tid):
    memory_delete.apply_undo(env.store, memory_delete.preview_undo(env.store, tid)["confirm_id"])


def test_a_note_deleted_before_the_move_comes_back_in_the_repo(env):
    tid = delete(env, "ship.md")
    uid = env.move()
    restore(env, tid)
    assert (env.new / "ship.md").exists() and not env.mem().exists()
    tid = delete(env, "pay.md")
    env.back(uid)
    restore(env, tid)
    assert (env.mem() / "pay.md").exists() and not env.new.exists()


def test_a_deleted_note_whose_folder_is_gone_is_refused_in_the_preview(env):
    tid = delete(env, "ship.md")
    env.move()
    shutil.rmtree(env.new)  # another branch
    with pytest.raises(writes.WriteRefused) as e:
        memory_delete.preview_undo(env.store, tid)
    assert e.value.code == "folder-gone"


def test_a_saved_note_can_be_undone_after_the_move_and_after_its_undo(env):
    first = env.save()["undo_id"]
    uid = env.move()
    env.undo(first)
    assert not (env.new / "no-paypal.md").exists() and (env.new / "pay.md").exists()
    second = env.save()["undo_id"]
    assert (env.new / "no-paypal.md").exists()
    env.back(uid)
    env.undo(second)
    assert not (env.mem() / "no-paypal.md").exists() and (env.mem() / "pay.md").exists()


def test_an_edit_can_be_undone_after_the_move(env):
    n = next(n for n in memory_manager.build(env.homes)["notes"] if n["file"] == "ship.md")
    p = global_edit.preview_note(env.homes, n["id"], n["text"] + "more\n", n["sha"], env.store)
    eid = global_edit.apply(env.homes, env.store, p["confirm_id"])["undo_id"]
    env.move()
    global_edit.undo_apply(env.homes, env.store, global_edit.undo_preview(env.homes, eid, env.store)["confirm_id"])
    assert (env.new / "ship.md").read_bytes() == note("ship", text="Fridays")


@pytest.mark.parametrize("text", ["password=letmein", "api_key=abcdefgh", "a1b2c3d4" * 4])
def test_the_scan_is_as_strict_as_save_as_note(env, text):
    (env.mem() / "keys.md").write_bytes(note("keys", text=text))
    assert "secret" in codes(env.look())


def test_a_commit_id_is_no_secret(env):
    (env.mem() / "c.md").write_bytes(note("c", text="fixed in " + "a94a8fe5cc" * 4))
    assert "secret" not in codes(env.look())


def test_ignored_notes_are_never_called_committed(env):
    env.move()
    (env.repo / ".gitignore").write_text(".claude/\n")
    assert memory_manager.build(env.homes)["folders"][0]["moved"]["uncommitted"] == 4


def test_one_note_that_git_ignores(env):
    (env.repo / ".gitignore").write_text("*secret*\n")
    (env.mem() / "secrets-policy.md").write_bytes(note("x"))
    assert "secrets-policy.md" in refused(env, "ignored")
    (env.mem() / "secrets-policy.md").unlink()
    env.move()
    leave(env, {"secret-2.md": note("y")})
    with pytest.raises(writes.WriteRefused) as e:
        repo_memory.left_preview(env.homes, env.folder_id(), env.store)
    assert e.value.code == "ignored"


@pytest.mark.parametrize("what", ["memory", "project"])
def test_a_memory_folder_that_is_a_link(env, tmp_path, what):
    src = env.mem() if what == "memory" else env.mem().parent
    shutil.move(src, tmp_path / "mynotes")
    src.symlink_to(tmp_path / "mynotes")
    refused(env, "symlink")


def test_a_memory_folder_with_its_own_git(env):
    git(env.mem(), "init", "-q")
    refused(env, "has-git")


def test_a_rule_that_keeps_the_settings_file_visible(env):
    (env.repo / ".gitignore").write_text("*.json\n!settings.local.json\n")
    assert ".gitignore" in refused(env, "not-ignored")


def test_an_ignore_line_that_does_not_work_is_rolled_back(env, monkeypatch):
    p, before = env.look(), all_of(env)
    monkeypatch.setattr(guards, "IGNORE", "something-else")
    p = env.look()
    with pytest.raises(writes.WriteRefused) as e:
        repo_memory.apply(env.homes, env.store, p["confirm_id"], [])
    assert e.value.code == "not-ignored" and all_of(env) == before


def test_save_as_note_on_a_branch_without_the_notes(env):
    env.move()
    shutil.rmtree(env.new)
    with pytest.raises(writes.WriteRefused) as e:
        env.preview()
    assert e.value.code == "branch" and not env.new.exists()


def locked(monkeypatch, name, give_back=False):
    """Another disk, and a file in the source folder that can't be removed; wellkept's own repair fails too."""
    real_tree, real_copy, on = shutil.rmtree, shutil.copy2, {"on": True}

    def rename(*a):
        raise OSError(errno.EXDEV, "x")

    def rmtree(p, *a, **k):
        if Path(p).name == "memory" and on["on"]:
            on["on"] = False
            for f in Path(p).glob("*.md"):
                if f.name != name:
                    f.unlink()
            monkeypatch.setattr(item_delete.shutil, "copy2", stuck)
            raise PermissionError("in use")
        real_tree(p, *a, **k)

    def stuck(*a, **k):  # once: the program lets go right after
        monkeypatch.setattr(item_delete.shutil, "copy2", stuck if give_back is None else real_copy)
        raise PermissionError("in use")
    monkeypatch.setattr(item_delete.os, "rename", rename)
    monkeypatch.setattr(item_delete.shutil, "rmtree", rmtree)


def test_a_move_stopped_by_a_locked_file_puts_everything_back(env, monkeypatch):
    p, before = env.look(), all_of(env)
    locked(monkeypatch, "pay.md")
    with pytest.raises(writes.WriteRefused):
        repo_memory.apply(env.homes, env.store, p["confirm_id"], [])
    assert all_of(env) == before and list(writes.trash_root().glob("*")) == []


def test_an_undo_stopped_by_a_locked_file_puts_everything_back(env, monkeypatch):
    uid = env.move()
    p, before = repo_memory.undo_preview(env.homes, env.store, uid, nobody), all_of(env)
    with monkeypatch.context() as mp:
        locked(mp, "pay.md")
        with pytest.raises(writes.WriteRefused):
            repo_memory.undo_apply(env.homes, env.store, p["confirm_id"], [])
    assert all_of(env) == before
    env.back(uid)


def test_an_undo_that_cannot_repair_keeps_the_copy_it_names(env, monkeypatch):
    uid = env.move()
    p, names = repo_memory.undo_preview(env.homes, env.store, uid, nobody), {f.name for f in env.new.glob("*.md")}
    with monkeypatch.context() as mp:
        locked(mp, "pay.md", give_back=None)
        with pytest.raises(writes.WriteRefused) as e:
            repo_memory.undo_apply(env.homes, env.store, p["confirm_id"], [])
    copy = writes.trash_root() / uid / "repo"
    assert str(copy) in str(e.value) and {f.name for f in copy.glob("*.md")} == names


def test_a_repo_without_an_info_folder(env):
    shutil.rmtree(env.exclude.parent)
    before = all_of(env)
    p = env.look()
    assert p["exclude"]["new"]
    uid = repo_memory.apply(env.homes, env.store, p["confirm_id"], [])["undo_id"]
    assert env.exclude.exists()
    env.back(uid)
    assert all_of(env) == before
