"""Save a decision from a compacted chat as a memory note, and undo it (measured)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from test_turns import SID, asst, user
from wellkept import index, writes
from wellkept.features import memory_manager, note_save, sessions
from wellkept.features import trash as trash_list
from wellkept.homes import Home
from wellkept.server import create_app

LINE = "No PayPal: it doesn't work in our country"
WHY = "We tried it on Monday.\nStripe works."
ENTRY = "- [No PayPal](no-paypal.md) — it doesn't work in our country"


class Env:
    def __init__(self, tmp, monkeypatch, cwd="/home/user/shop", windows=False):
        monkeypatch.setenv("HOME", str(tmp / "nohome"))
        monkeypatch.setenv("WELLKEPT_HOME", str(tmp / "wk"))
        self.w = tmp / "home"
        self.cwd, self.db = cwd, tmp / "index.db"
        if windows:
            self.h = Home("windows", "Windows", self.w, "C:\\Users\\user", True, self.w / ".claude", drive_prefix=str(tmp / "mnt"))
        else:
            self.h = Home("wsl", "Test on WSL", self.w, "/home/user", False, self.w / ".claude", posix_prefix=str(tmp / "fs"))
        self.homes = [self.h]
        self.store = writes.ConfirmStore()
        self.h.local(cwd).mkdir(parents=True)
        d = self.folder(cwd)
        d.mkdir(parents=True)
        self.version = "2.1.358"
        self.chat_file = d / f"{SID}.jsonl"
        self.write_chat()

    def write_chat(self):
        lines = [user("first", 1), asst([{"type": "text", "text": "ok"}], 2)]
        self.chat_file.write_text("".join(json.dumps({**l, "cwd": self.cwd, "version": self.version}) + "\n" for l in lines))
        index.update(self.db, self.homes)

    def folder(self, project) -> Path:
        return self.h.config_dir / "projects" / "".join(c if c.isalnum() else "-" for c in project)

    def mem(self, project=None) -> Path:
        return self.folder(project or self.cwd) / "memory"

    def index_file(self, data: bytes, project=None) -> Path:
        self.mem(project).mkdir(parents=True, exist_ok=True)
        p = self.mem(project) / "MEMORY.md"
        p.write_bytes(data)
        return p

    def preview(self, line=LINE, text=WHY):
        return note_save.preview(self.homes, self.db, self.h.id, SID, line, text, self.store)

    def save(self, line=LINE, text=WHY):
        p = self.preview(line, text)
        return note_save.apply(self.store, p["confirm_id"], [w["code"] for w in p["warnings"]])

    def undo(self, undo_id):
        return note_save.undo_apply(self.store, note_save.undo_preview(self.store, undo_id)["confirm_id"])


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Env(tmp_path, monkeypatch)


def tree(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() if p.is_file() else None for p in sorted(root.rglob("*"))}


# --- what is written ---------------------------------------------------------------------------


def test_the_preview_says_what_will_be_written_and_writes_nothing(env):
    env.index_file(b"- [Old](old.md) \xe2\x80\x94 x\n")
    before = tree(env.w)
    p = env.preview()
    assert (p["file"], p["project"], p["home_label"], p["warnings"]) == ("no-paypal.md", "/home/user/shop", "Test on WSL", [])
    assert "+" + ENTRY in p["diff"] and WHY in p["note"]
    assert tree(env.w) == before and not writes.trash_root().exists()


def test_the_note_and_its_line(env):
    md = env.index_file(b"- [Old](old.md) \xe2\x80\x94 x\n")
    env.save()
    assert md.read_text() == f"- [Old](old.md) — x\n{ENTRY}\n"
    built = memory_manager.build(env.homes)
    note = next(n for n in built["notes"] if n["file"] == "no-paypal.md")
    assert note["name"] == "no-paypal" and note["description"] == LINE  # its colon doesn't break the header
    assert (env.mem() / "no-paypal.md").read_text().endswith(f"---\n\n{WHY}\n")
    assert "type: project" in (env.mem() / "no-paypal.md").read_text()


@pytest.mark.parametrize(("line", "file", "entry"), [
    ("We use Postgres for everything", "we-use-postgres-for-everything.md", "- [We use Postgres for everything](we-use-postgres-for-everything.md)"),
    ("  Two\n lines [here]  ", "two-lines-here.md", "- [Two lines (here)](two-lines-here.md)"),
    ("لا نستخدم باي بال", "decision.md", "- [لا نستخدم باي بال](decision.md)"),
    ("Memory", "memory-2.md", "- [Memory](memory-2.md)"),  # one file with MEMORY.md on Windows
    ("Con: a name Windows keeps", "note-con.md", "- [Con](note-con.md) — a name Windows keeps"),
    ("See https://a.b: it's slow", "see-https-a-b.md", "- [See https://a.b](see-https-a-b.md) — it's slow"),
])
def test_names_and_lines(env, line, file, entry):
    env.save(line, "")
    assert (env.mem() / "MEMORY.md").read_text() == entry + "\n"
    assert (env.mem() / file).read_text().rstrip().endswith(" ".join(line.split()))  # no details: the decision itself


def test_a_note_is_never_overwritten(env):
    env.index_file(b"- [Gone](no-paypal-2.md)\n")
    (env.mem() / "No-PayPal.md").write_text("mine")
    env.save()
    assert (env.mem() / "No-PayPal.md").read_text() == "mine"
    assert (env.mem() / "no-paypal-3.md").is_file()  # -2 has a line already


@pytest.mark.parametrize("line", ["", "  \n ", "x" * 301])
def test_a_line_is_needed_and_short(env, line):
    with pytest.raises(writes.WriteRefused):
        env.preview(line)


# --- which folder (measured) ------------------------------------------------------------------------


def repo(env, root="/home/user/shop"):
    (env.h.local(root) / ".git").mkdir(parents=True)


def test_a_chat_in_a_subfolder_uses_the_repos_memory(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, "/home/user/shop/web/app")
    repo(env)
    assert env.preview()["project"] == "/home/user/shop"
    env.save()
    assert (env.mem("/home/user/shop") / "no-paypal.md").is_file() and not env.mem().exists()


def test_without_git_each_folder_has_its_own(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, "/home/user/shop/web")
    env.save()
    assert (env.mem() / "no-paypal.md").is_file()


def test_a_worktree_uses_the_main_folders_memory(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, "/home/user/wt/web")
    repo(env)
    tree_dir = env.h.local("/home/user/shop/.git/worktrees/wt")
    tree_dir.mkdir(parents=True)
    (tree_dir / "commondir").write_text("../..\n")
    (env.h.local("/home/user/wt") / ".git").write_text("gitdir: /home/user/shop/.git/worktrees/wt\n")
    assert env.preview()["project"] == "/home/user/shop"


def test_a_submodule_is_its_own_project(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, "/home/user/shop/lib")
    repo(env)
    env.h.local("/home/user/shop/.git/modules/lib").mkdir(parents=True)
    (env.h.local(env.cwd) / ".git").write_text("gitdir: ../.git/modules/lib\n")
    assert env.preview()["project"] == "/home/user/shop/lib"


def test_a_windows_worktree(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, "D:\\wt\\web", windows=True)
    tree_dir = env.h.local("D:\\shop\\.git\\worktrees\\wt")
    tree_dir.mkdir(parents=True)
    (tree_dir / "commondir").write_text("../..\r\n")
    (env.h.local("D:\\wt") / ".git").write_text("gitdir: D:/shop/.git/worktrees/wt\r\n")
    env.save()
    assert (env.h.config_dir / "projects/D--shop/memory/no-paypal.md").is_file()


def test_a_small_drive_letter_keeps_its_folder(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, "d:\\shop", windows=True)
    env.save()
    assert [d.name for d in (env.h.config_dir / "projects").iterdir()] == ["d--shop"]
    assert (env.mem() / "no-paypal.md").is_file()


# --- refused, with the reason ------------------------------------------------------------------


def refused(env, code):
    before = tree(env.w)
    with pytest.raises(writes.WriteRefused) as e:
        env.preview()
    assert e.value.code == code and tree(env.w) == before


def test_a_project_folder_that_is_gone(env):
    env.h.local(env.cwd).rmdir()
    refused(env, "project-gone")


@pytest.mark.parametrize(("settings", "code"), [
    ({"autoMemoryEnabled": False}, "memory-off"),
    ({"env": {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}}, "memory-off"),
])
def test_memory_switched_off(env, settings, code):
    (env.h.config_dir / "settings.json").write_text(json.dumps(settings))
    refused(env, code)
    (env.h.config_dir / "settings.json").unlink()
    (env.h.local(env.cwd) / ".claude").mkdir()
    (env.h.local(env.cwd) / ".claude/settings.local.json").write_text(json.dumps(settings))
    refused(env, code)


def test_the_stronger_setting_wins(env):
    (env.h.config_dir / "settings.json").write_text('{"autoMemoryEnabled": false}')
    (env.h.local(env.cwd) / ".claude").mkdir()
    (env.h.local(env.cwd) / ".claude/settings.json").write_text('{"autoMemoryEnabled": true}')
    assert env.preview()["file"] == "no-paypal.md"


@pytest.mark.parametrize("what", ["memory", "MEMORY.md"])
def test_links_are_refused(env, tmp_path, what):
    (tmp_path / "out").mkdir()
    (tmp_path / "out/MEMORY.md").write_text("private\n")
    if what == "memory":
        env.mem().symlink_to(tmp_path / "out")
    else:
        env.mem().mkdir()
        (env.mem() / "MEMORY.md").symlink_to(tmp_path / "out/MEMORY.md")
    refused(env, "symlink")


def test_an_unknown_chat(env):
    with pytest.raises(writes.NotFound):
        note_save.preview(env.homes, env.db, env.h.id, "no-such-chat", LINE, WHY, env.store)


# --- warnings ----------------------------------------------------------------------------------


def codes(p):
    return [w["code"] for w in p["warnings"]]


def test_a_key_needs_a_tick(env):
    p = env.preview(text="the key is sk-ant-" + "a1" * 12)
    assert codes(p) == ["secret"]
    with pytest.raises(writes.WriteRefused):
        note_save.apply(env.store, p["confirm_id"], [])
    assert not env.mem().exists()


@pytest.mark.parametrize(("lines", "size", "warned"), [(100, 10, False), (192, 10, True), (250, 10, True), (100, 245, True)])
def test_an_index_that_is_nearly_full(env, lines, size, warned):
    env.index_file((b"- " + b"x" * size + b"\n") * lines)
    assert codes(env.preview()) == (["index_full"] if warned else [])


def test_an_untested_version(env):
    env.version = "9.9.9"
    env.write_chat()
    assert codes(env.preview()) == ["untested_version"]


# --- something changed meanwhile ---------------------------------------------------------------


def test_an_index_that_changed_since_the_preview(env):
    md = env.index_file(b"- [Old](old.md)\n")
    p = env.preview()
    md.write_bytes(b"- [Old](old.md)\n- [New](new.md)\n")
    before = tree(env.w)
    with pytest.raises(writes.WriteRefused) as e:
        note_save.apply(env.store, p["confirm_id"], [])
    assert e.value.code == "changed" and tree(env.w) == before


def test_a_note_that_appeared_since_the_preview(env):
    p = env.preview()
    env.mem().mkdir()
    (env.mem() / "no-paypal.md").write_text("mine")
    with pytest.raises(writes.WriteRefused):
        note_save.apply(env.store, p["confirm_id"], [])
    assert tree(env.mem()) == {"no-paypal.md": b"mine"}


@pytest.mark.parametrize("index", [None, b"- [Old](old.md)\n"])
def test_a_failed_index_write_leaves_nothing_behind(env, monkeypatch, index):
    if index:
        env.index_file(index)
    before = tree(env.w)

    def fail(*a, **k):
        raise PermissionError("open elsewhere")

    p = env.preview()
    real = writes.create_new
    monkeypatch.setattr(writes, "atomic_write", fail)
    monkeypatch.setattr(writes, "create_new", lambda path, data: fail() if path.name == "MEMORY.md" else real(path, data))
    with pytest.raises((writes.WriteRefused, PermissionError)):
        note_save.apply(env.store, p["confirm_id"], [])
    assert tree(env.w) == before and not list(writes.trash_root().iterdir())


# --- undo --------------------------------------------------------------------------------------

STYLES = [b"- [Old](old.md)\n", b"- [Old](old.md)\r\n- [B](b.md)\r\n", b"\xef\xbb\xbf- [Old](old.md)\r\n", b"- [Old](old.md)", b"# Notes\r\n\r\n- [Old](old.md)", b""]


@pytest.mark.parametrize("data", STYLES)
def test_undo_is_byte_for_byte(env, data):
    md = env.index_file(data)
    before = tree(env.w)
    done = env.save()
    after = md.read_bytes()
    assert after.startswith(data) and ENTRY.encode() in after
    if b"\r\n" in data:
        assert b"\n" not in after.replace(b"\r\n", b"")
    env.undo(done["undo_id"])
    assert tree(env.w) == before


def test_undo_of_a_projects_first_note_removes_the_folder_too(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, "/home/user/shop/web")
    repo(env)
    before = tree(env.w)
    env.undo(env.save()["undo_id"])
    assert tree(env.w) == before


def test_undo_keeps_lines_added_since(env):
    md = env.index_file(b"- [Old](old.md)\n")
    done = env.save()
    with md.open("ab") as f:
        f.write(b"- [New](new.md)\n")
    p = note_save.undo_preview(env.store, done["undo_id"])
    assert p["exact"] is False and "-" + ENTRY in p["diff"]
    note_save.undo_apply(env.store, p["confirm_id"])
    assert md.read_bytes() == b"- [Old](old.md)\n- [New](new.md)\n"
    assert not (env.mem() / "no-paypal.md").exists()


def test_undo_refuses_a_note_that_was_changed(env):
    done = env.save()
    (env.mem() / "no-paypal.md").write_text("Claude added to it")
    before = tree(env.w)
    with pytest.raises(writes.WriteRefused) as e:
        note_save.undo_preview(env.store, done["undo_id"])
    assert e.value.code == "changed" and tree(env.w) == before


def test_an_undo_that_fails_can_be_tried_again(env, monkeypatch):
    env.index_file(b"- [Old](old.md)\n")
    before = tree(env.w)
    done = env.save()
    saved = tree(env.w)
    with monkeypatch.context() as m:
        m.setattr(writes, "atomic_write", lambda *a, **k: (_ for _ in ()).throw(PermissionError("open")))
        with pytest.raises(PermissionError):
            env.undo(done["undo_id"])
    assert tree(env.w) == saved
    env.undo(done["undo_id"])
    assert tree(env.w) == before


def test_undo_works_once_and_only_on_its_own_kind(env):
    done = env.save()
    env.undo(done["undo_id"])
    for bad in (done["undo_id"], "../x", "20260101-000000-abcdef"):
        with pytest.raises(writes.NotFound):
            note_save.undo_preview(env.store, bad)


def test_the_trash_page_lists_it(env):
    done = env.save()
    row = trash_list.listing(env.homes, env.db)[0]
    assert (row["kind"], row["title"], row["where"], row["undo"], row["undone"]) == ("new-note", "no-paypal", "/home/user/shop", "new-note", False)
    env.undo(done["undo_id"])
    row = trash_list.listing(env.homes, env.db)[0]
    assert (row["undo"], row["undone"]) == (None, True)


# --- /code-review, 2026-12-24 --------------------------------------------------------------------


def test_undo_when_the_index_is_gone(env):
    md = env.index_file(b"- [Old](old.md)\n")
    done = env.save()
    md.unlink()
    p = note_save.undo_preview(env.store, done["undo_id"])
    assert (p["exact"], p["diff"]) == (False, [])
    note_save.undo_apply(env.store, p["confirm_id"])
    assert not list(env.mem().iterdir())


def test_undo_keeps_a_line_written_at_the_same_moment(env, monkeypatch):
    md = env.index_file(b"- [Old](old.md)\n")
    done = env.save()
    note = env.mem() / "no-paypal.md"
    real, late = writes.move, md.read_bytes() + b"- [New](new.md)\n"

    def move(src, dst):
        how = real(src, dst)
        if src == note:
            md.write_bytes(late)  # Claude Code, while the note was being moved
        return how

    with monkeypatch.context() as m:
        m.setattr(writes, "move", move)
        with pytest.raises(writes.WriteRefused) as e:
            env.undo(done["undo_id"])
    assert e.value.code == "changed" and md.read_bytes() == late and note.is_file()
    env.undo(done["undo_id"])
    assert md.read_bytes() == b"- [Old](old.md)\n- [New](new.md)\n"
    assert (writes.trash_root() / done["undo_id"] / "MEMORY.md.undone").read_bytes() == late  # backup first


def test_a_chat_keeps_its_name_when_it_is_read_again(env):
    old = sessions.list_sessions(env.db)[0]["id"]
    other = env.chat_file.with_name("bbbb1111-0000-4000-8000-000000000001.jsonl")
    other.write_text(env.chat_file.read_text())
    env.chat_file.write_text(env.chat_file.read_text() + json.dumps({**user("more", 3), "cwd": env.cwd}) + "\n")
    index.update(env.db, env.homes)
    assert next(s["id"] for s in sessions.list_sessions(env.db) if s["session_id"] == SID) != old
    assert env.preview()["file"] == "no-paypal.md"


def test_a_chat_that_doesnt_record_its_folder(env):
    (env.w / ".claude.json").write_text(json.dumps({"projects": {env.cwd: {}}}))
    env.chat_file.write_text(json.dumps({k: v for k, v in user("first", 1).items() if k != "cwd"}) + "\n")
    index.update(env.db, env.homes)
    assert sessions.list_sessions(env.db)[0]["cwd"] == "-home-user-shop"
    assert env.preview()["project"] == "/home/user/shop"


def test_a_windows_chat_in_a_wsl_folder_says_why(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, cwd="C:\\Users\\user\\shop", windows=True)
    env.cwd = "\\\\wsl.localhost\\Ubuntu\\home\\user\\shop"
    env.chat_file.unlink()
    env.chat_file = env.folder(env.cwd) / f"{SID}.jsonl"
    env.chat_file.parent.mkdir()
    env.write_chat()
    refused(env, "other-side")


@pytest.mark.parametrize(("line", "entry"), [(": foo bar", "- [foo bar](foo-bar.md)"), (": Rule: be kind", "- [Rule](rule.md) — be kind")])
def test_a_line_that_starts_with_a_colon(env, line, entry):
    done = env.save(line, "why")
    md = env.mem() / "MEMORY.md"
    assert md.read_text() == entry + "\n"
    md.write_text(md.read_text() + "- [New](new.md)\n")
    env.undo(done["undo_id"])
    assert md.read_text() == "- [New](new.md)\n"


@pytest.mark.parametrize("killed", [False, True])
def test_a_save_cut_short_at_the_very_end_can_be_undone(env, monkeypatch, killed):
    env.index_file(b"- [Old](old.md)\n")
    before = tree(env.w)
    real = writes.write_private

    def full(path, data):
        if b'"saved"' in data:
            path.write_bytes(b"")  # what a full disk leaves behind
            raise KeyboardInterrupt if killed else OSError(28, "No space left on device")
        real(path, data)

    with monkeypatch.context() as m:
        m.setattr(writes, "write_private", full)
        if killed:
            with pytest.raises(KeyboardInterrupt):
                env.save()
        else:
            assert env.save()["name"] == "no-paypal"  # both files are written: it is saved
    row = trash_list.listing(env.homes, env.db)[0]
    assert (row["kind"], row["undo"]) == ("new-note", "new-note")
    env.undo(row["id"])
    assert tree(env.w) == before


def test_api(env):
    app = create_app("tok", 1234, homes=env.homes, db_path=env.db)
    c = TestClient(app, base_url="http://127.0.0.1:1234", headers={"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"})
    p = c.post("/api/chats/note/preview", json={"home": env.h.id, "session": SID, "line": LINE, "text": WHY}).json()
    done = c.post("/api/chats/note/apply", json={"confirm_id": p["confirm_id"]}).json()
    assert (env.mem() / "no-paypal.md").is_file() and done["name"] == "no-paypal"
    assert any(n["file"] == "no-paypal.md" for n in c.get("/api/memory").json()["notes"])
    u = c.post("/api/chats/note/undo/preview", json={"trash_id": done["undo_id"]}).json()
    assert c.post("/api/chats/note/undo/apply", json={"confirm_id": u["confirm_id"]}).status_code == 200
    assert not (env.mem() / "no-paypal.md").exists()
    assert c.post("/api/chats/note/apply", json={"confirm_id": p["confirm_id"]}).status_code == 409
    # Without the token, or from another page: refused.
    assert c.post("/api/chats/note/preview", json={"home": env.h.id, "session": SID, "line": LINE}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert TestClient(app, base_url="http://127.0.0.1:1234").post("/api/chats/note/preview", json={"home": env.h.id, "session": SID, "line": LINE, "text": ""}).status_code in (401, 403)
