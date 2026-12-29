"""Linux permissions of files in WSL that wellkept on Windows changes: a file keeps the ones it has, a new
one is private. Windows can't see or set them (measured), so here a folder plays the share: whatever is written
into it gets 644, chmod does nothing, and only `wsl.exe` tells the truth."""

import errno
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import posix

import test_archive
import test_moved
import test_note_save
import test_repo_memory
from test_repo_memory import nobody, note, tree
from wellkept import homes as homes_mod
from wellkept import writes, wsl
from wellkept.features import archive, fork, global_edit, guards, item_delete, memory_delete, memory_manager, note_save, repo_memory, sessions

pytestmark = posix  # the folder that plays the share needs real permissions


class Share:
    """Seen from Windows from here on."""

    def __init__(self, monkeypatch, h, *roots):
        self.h, self.roots, self.ran, self.fail = h, roots, [], False
        self.real = {n: getattr(os, n) for n in ("open", "chmod", "rename", "replace", "mkdir")}
        self.run = subprocess.run
        monkeypatch.setattr(wsl, "distro_of", lambda p: "Ubuntu" if self.has(p) else None)
        monkeypatch.setattr(homes_mod, "running_distros", lambda: ["Ubuntu"])
        monkeypatch.setattr(subprocess, "run", self.wsl_exe)
        monkeypatch.setattr(os, "open", self.open)
        monkeypatch.setattr(os, "chmod", lambda *a, **k: None)
        monkeypatch.setattr(os, "mkdir", lambda p, mode=0o777, **k: self.real["mkdir"](p, 0o755, **k))
        for n in ("rename", "replace"):
            monkeypatch.setattr(os, n, self.moving(n))
        wsl.forget_all()

    def has(self, p):
        return any(Path(str(p)).is_relative_to(r) for r in self.roots)

    def open(self, p, flags, mode=0o777, **k):
        return self.real["open"](p, flags, 0o644, **k)

    def moving(self, name):
        def go(a, b, **k):
            if self.has(a) != self.has(b):
                raise OSError(errno.EXDEV, "another disk")
            return self.real[name](a, b, **k)

        return go

    def wsl_exe(self, argv, **k):
        if argv[0] != "wsl.exe":
            return self.run(argv, **k)
        assert argv[1:4] == ["-d", "Ubuntu", "-e"]
        self.ran.append(argv[4:])
        if self.fail and argv[4] in ("chmod", "stat"):
            return subprocess.CompletedProcess(argv, 1, b"", b"no")
        return self.run([str(self.h.local(a)) if a.startswith("/home/user") else a for a in argv[4:]], **k)

    def modes(self):
        return {str(p): oct(p.stat().st_mode & 0o777) for r in self.roots for p in sorted(r.rglob("*")) if p.is_file() and ".git/" not in str(p)}

    def set(self, path, mode):
        self.real["chmod"](path, mode)

    def all_different(self):
        """Every file gets permissions Windows would never give it."""
        for i, p in enumerate(p for r in self.roots for p in sorted(r.rglob("*")) if p.is_file() and ".git/" not in str(p)):
            self.set(p, (0o600, 0o640, 0o755)[i % 3])
        return self.modes()


def mode(p):
    return oct(p.stat().st_mode & 0o777)


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = test_note_save.Env(tmp_path, monkeypatch)
    (tmp_path / "fs").mkdir(exist_ok=True)
    e.share = Share(monkeypatch, e.h, e.w, tmp_path / "fs")
    return e


def same_after(before, after):
    return {p: (m, after[p]) for p, m in before.items() if p in after and after[p] != m}


# --- the two writes everything goes through -------------------------------------------------------


@pytest.mark.parametrize("was", [0o600, 0o640, 0o644, 0o755])
def test_a_changed_file_keeps_its_permissions(env, was):
    f = env.w / "a file's.json"
    f.write_text("old")
    env.share.set(f, was)
    writes.atomic_write(f, b"new")
    assert f.read_bytes() == b"new" and mode(f) == oct(was)


def test_a_new_file_is_private(env):
    writes.create_new(env.w / "a.md", b"x")
    writes.atomic_write(env.w / "b.md", b"x")
    assert mode(env.w / "a.md") == mode(env.w / "b.md") == "0o600"


def test_nothing_is_in_the_file_before_it_is_private(env, monkeypatch):
    f = env.w / "a.json"
    f.write_text("old")
    env.share.set(f, 0o600)
    seen, real = [], env.share.wsl_exe

    def look(argv, **k):
        if "chmod" in argv:
            seen.extend(p.stat().st_size for p in env.w.iterdir() if p.is_file() and p != f)
        return real(argv, **k)

    monkeypatch.setattr(subprocess, "run", look)
    writes.atomic_write(f, b"a key")
    writes.create_new(env.w / "b.json", b"a key")
    assert seen == [0, 0]


def test_when_the_permissions_cant_be_set_nothing_changes(env):
    f = env.w / "a.json"
    f.write_text("old")
    before = tree(env.w)
    env.share.fail = True
    for do in (lambda: writes.atomic_write(f, b"new"), lambda: writes.create_new(env.w / "b.json", b"x")):
        with pytest.raises(OSError, match="permissions"):
            do()
    assert tree(env.w) == before


def test_in_wsl_itself_a_private_file_is_never_readable_while_it_is_written(tmp_path, monkeypatch):
    f = tmp_path / "a.json"
    f.write_text("old")
    f.chmod(0o600)
    seen, real = [], os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (seen.append(oct(os.fstat(fd).st_mode & 0o777)), real(fd))[1])
    writes.atomic_write(f, b"new")
    assert seen == ["0o600"] and mode(f) == "0o600"


# --- every save path ----------------------------------------------------------------------------


def save(env, ref, text):
    path, _ = global_edit._target(env.homes, ref)
    item = global_edit._item(ref, global_edit.basis_of(path.read_bytes() if path.exists() else b""), text)
    return global_edit.apply(env.homes, env.store, env.store.issue(global_edit.KIND, {"files": [item]}))["undo_id"]


def undo_save(env, uid):
    global_edit.undo_apply(env.homes, env.store, global_edit.undo_preview(env.homes, uid, env.store)["confirm_id"])


def test_an_edit_and_its_undo(env):
    f = env.h.config_dir / "CLAUDE.md"
    f.write_text("old\n")
    env.share.set(f, 0o600)
    uid = save(env, {"home": env.h.id}, b"new\n")
    assert f.read_text() == "new\n" and mode(f) == "0o600"
    undo_save(env, uid)
    assert f.read_text() == "old\n" and mode(f) == "0o600"


def test_a_guard_and_its_undo(env):
    f = env.h.config_dir / "settings.json"
    f.write_text('{\n  "env": {"A": "x"}\n}\n')
    env.share.set(f, 0o600)
    p = guards.preview(env.homes, env.h.id, None, "env", [], "No.", env.store)
    uid = global_edit.apply(env.homes, env.store, p["confirm_id"])["undo_id"]
    [script] = (env.h.config_dir / "hooks").iterdir()
    assert mode(f) == "0o600" and mode(script) == "0o600"
    env.share.set(script, 0o755)
    [g] = guards.build(env.homes)["guards"]
    p = guards.remove_preview(env.homes, g["id"], env.store)
    gone = global_edit.apply(env.homes, env.store, p["confirm_id"])["undo_id"]
    assert not script.exists() and mode(f) == "0o600"
    undo_save(env, gone)
    assert mode(script) == "0o755" and mode(f) == "0o600"
    undo_save(env, uid)
    assert not script.exists() and mode(f) == "0o600"


def test_save_as_note_and_its_undo(env):
    index_md = env.index_file(b"- [A](a.md) - a\n")
    env.share.set(index_md, 0o640)
    uid = env.save()["undo_id"]
    assert mode(index_md) == "0o640" and mode(env.mem() / "no-paypal.md") == "0o600"
    env.undo(uid)
    assert mode(index_md) == "0o640"


@pytest.mark.parametrize("was", [0o600, 0o640, 0o400])
def test_a_deleted_note_comes_back_as_it_was(env, was):
    index_md = env.index_file(b"- [Pay](pay.md) - Stripe\n- [B](b.md) - b\n")
    f = env.mem() / "pay.md"
    f.write_bytes(note("pay"))
    (env.mem() / "b.md").write_bytes(note("b"))
    env.share.set(f, was)
    env.share.set(index_md, 0o640)
    n = next(n for n in memory_manager.build(env.homes)["notes"] if n["file"] == "pay.md")
    p = memory_delete.preview_delete(env.homes, n["id"], env.store)
    tid = memory_delete.apply_delete(env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])["trash_id"]
    assert not f.exists() and mode(index_md) == "0o640"
    memory_delete.apply_undo(env.store, memory_delete.preview_undo(env.store, tid)["confirm_id"])
    assert mode(f) == oct(was) and mode(index_md) == "0o640"


def test_a_deleted_skill_comes_back_as_it_was(env):
    top = env.h.config_dir / "skills" / "mine"
    (top / "scripts").mkdir(parents=True)
    (top / "SKILL.md").write_text("---\nname: mine\ndescription: d\n---\n")
    (top / "scripts" / "it's run.sh").write_text("#!/bin/sh\n")
    before = env.share.all_different()
    folder = env.share.set(top / "scripts", 0o700) or mode(top / "scripts")
    from wellkept.features import inventory

    it = next(i for i in inventory.build(env.homes)["items"] if i["name"] == "mine")
    p = item_delete.preview(env.homes, it["id"], env.store)
    tid = item_delete.apply(env.homes, env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])["trash_id"]
    item_delete.undo_apply(env.store, item_delete.undo_preview(env.store, tid)["confirm_id"])
    assert env.share.modes() == before and mode(top / "scripts") == folder


def test_something_deleted_by_an_older_wellkept_comes_back_private(env):
    """Its trash doesn't know the permissions."""
    tdir = writes.new_trash_dir()
    (tdir / "a.md").write_text("x")
    writes.move(tdir / "a.md", env.w / "a.md")
    assert mode(env.w / "a.md") == "0o600"


def test_a_fork_is_as_private_as_its_chat(env):
    env.share.set(env.chat_file, 0o600)
    [c] = sessions.list_sessions(env.db)
    t = next(x for x in fork.timeline(env.homes, env.db, c["id"])["items"] if x["cut"])
    p = fork.preview(env.homes, env.db, c["id"], t["cut"], env.store)
    fork.apply(env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    [new] = [f for f in env.chat_file.parent.glob("*.jsonl") if f != env.chat_file]
    assert mode(new) == "0o600"


def test_notes_into_the_repo_and_back(tmp_path, monkeypatch):
    e = test_repo_memory.Repo(tmp_path, monkeypatch)
    e.settings.parent.mkdir()
    e.settings.write_text("{}\n")
    e.share = Share(monkeypatch, e.h, e.w, tmp_path / "fs")
    before = e.share.all_different()
    was = {str(p.relative_to(e.mem())): mode(p) for p in e.mem().rglob("*") if p.is_file()}
    uid = e.move()
    assert {str(p.relative_to(e.new)): mode(p) for p in e.new.rglob("*") if p.is_file()} == was
    assert mode(e.settings) == before[str(e.settings)]
    # notes an open chat left in the old place
    test_repo_memory.leave(e, {"late.md": note("late")}, b"- [Late](late.md) - l\n")
    e.share.set(e.mem() / "late.md", 0o640)
    p = repo_memory.left_preview(e.homes, e.folder_id(), e.store)
    left = repo_memory.left_apply(e.homes, e.store, p["confirm_id"], [w["code"] for w in p["warnings"]])["undo_id"]
    assert mode(e.new / "late.md") == "0o640"
    e.back(left)
    assert mode(e.mem() / "late.md") == "0o640"
    shutil.rmtree(e.mem())
    e.back(uid)
    assert e.share.modes() == before


def test_a_move_that_fails_leaves_the_permissions_alone(tmp_path, monkeypatch):
    e = test_repo_memory.Repo(tmp_path, monkeypatch)
    e.share = Share(monkeypatch, e.h, e.w, tmp_path / "fs")
    before = e.share.all_different()
    real = item_delete._move
    monkeypatch.setattr(item_delete, "_move", lambda *a: (real(*a), (_ for _ in ()).throw(PermissionError("in use")))[1])
    with pytest.raises(PermissionError):
        e.move()
    assert e.share.modes() == before


@pytest.mark.parametrize("joined", [False, True])
def test_a_moved_project_and_back(tmp_path, monkeypatch, joined):
    e = test_moved.Move(tmp_path, monkeypatch)
    if joined:
        e.beside_notes()
    (e.old / "sessions-index.json").write_text("{}")
    e.share = Share(monkeypatch, e.h, e.w, tmp_path / "fs")
    before = e.share.all_different()
    was = mode(e.mem() / "pay.md")
    uid = e.go()
    assert mode(e.new / "memory" / "pay.md") == was
    e.back(uid)
    assert e.share.modes() == before


def test_a_restored_chat_is_private(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    root = tmp_path / "wsl"
    (root / ".claude" / "projects").mkdir(parents=True)
    h = homes_mod.Home("wsl", "Test on WSL", root, "/home/user", False, root / ".claude")
    e = test_archive.Env(tmp_path, h)
    e.keep()
    cid = e.id
    shutil.rmtree(e.folder)
    share = Share(monkeypatch, h, root)
    p = archive.restore_preview([h], cid, e.store)
    archive.restore_apply([h], e.store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    got = {p for p in e.folder.rglob("*")}
    assert len(got) > 4 and {mode(p) for p in got if p.is_file()} == {"0o600"} and {mode(p) for p in [*got, e.folder] if p.is_dir()} == {"0o700"}
    assert len(share.ran) < 8  # not one call for each file
    n = len(share.ran)
    p = archive.restore_undo_preview([h], cid, e.store)
    archive.restore_undo_apply([h], e.store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    assert not e.chat.exists() and len(share.ran) - n < 4


def test_the_page_gets_the_reason(env):
    from fastapi.testclient import TestClient

    from wellkept.server import create_app

    f = env.h.config_dir / "CLAUDE.md"
    f.write_text("old\n")
    app = create_app("tok", 1234, homes=env.homes, db_path=env.db)
    c = TestClient(app, base_url="http://127.0.0.1:1234", headers={"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"})
    p = c.post("/api/global/preview", json={"home": env.h.id, "text": "new\n", "basis": writes.sha(b"old\n")}).json()
    env.share.fail = True
    r = c.post("/api/global/apply", json={"confirm_id": p["confirm_id"]})
    app.close()
    assert r.status_code == 409 and "permissions" in r.json()["detail"] and f.read_text() == "old\n"


def test_the_path_inside_the_distro():
    assert wsl.linux("\\\\wsl.localhost\\Ubuntu\\home\\user\\a b\\c.md") == "/home/user/a b/c.md"
    assert wsl.linux("//wsl$/Ubuntu/home/user") == "/home/user"
    assert wsl.linux("\\\\wsl.localhost\\Ubuntu\\home\\a\uf03ab.md") == "/home/a:b.md"  # a name Windows can't show


# --- /code-review -------------------------------------------------------------------------------


def fails_from(env, monkeypatch, n):
    """wsl.exe stops working at the nth question about permissions."""
    real, asked = env.share.wsl_exe, []

    def go(argv, **k):
        if argv[0] == "wsl.exe" and argv[4] in ("stat", "chmod"):
            asked.append(1)
            env.share.fail = len(asked) >= n
        return real(argv, **k)

    monkeypatch.setattr(subprocess, "run", go)


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_wsl_failing_halfway_through_a_save_puts_everything_back(env, monkeypatch, n):
    a, b = env.h.config_dir / "CLAUDE.md", env.h.config_dir / "settings.json"
    a.write_text("old\n")
    b.write_text("{}\n")
    before = env.share.all_different()
    was = tree(env.w)
    items = [global_edit._item({"home": env.h.id}, writes.sha(b"old\n"), b"new\n"), global_edit._item({"settings": str(b), "home": env.h.id}, writes.sha(b"{}\n"), b'{"a": 1}\n')]
    monkeypatch.setattr(global_edit, "_target", lambda homes, ref: (b if "settings" in ref else a, env.h))
    fails_from(env, monkeypatch, n)
    with pytest.raises(wsl.Failed):
        global_edit.apply(env.homes, env.store, env.store.issue(global_edit.KIND, {"files": items}))
    assert tree(env.w) == was and env.share.modes() == before


@pytest.mark.parametrize("n", [1, 2, 3])
def test_wsl_failing_during_a_delete_never_loses_the_note(env, monkeypatch, n):
    env.index_file(b"- [Pay](pay.md) - Stripe\n")
    (env.mem() / "pay.md").write_bytes(note("pay"))
    was = tree(env.w)
    [x] = [x for x in memory_manager.build(env.homes)["notes"] if x["file"] == "pay.md"]
    p = memory_delete.preview_delete(env.homes, x["id"], env.store)
    fails_from(env, monkeypatch, n)
    with pytest.raises((wsl.Failed, writes.WriteRefused)):
        memory_delete.apply_delete(env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    assert tree(env.w) == was


@pytest.mark.parametrize("n", range(1, 8))
def test_wsl_failing_during_a_move_into_the_repo_loses_nothing(tmp_path, monkeypatch, n):
    e = test_repo_memory.Repo(tmp_path, monkeypatch)
    e.settings.parent.mkdir()
    e.settings.write_text("{}\n")
    e.share = Share(monkeypatch, e.h, e.w, tmp_path / "fs")
    was = tree(e.w, tmp_path / "fs")
    p = e.look()
    fails_from(e, monkeypatch, n)
    try:
        repo_memory.apply(e.homes, e.store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    except OSError:
        assert tree(e.w, tmp_path / "fs") == was
    else:
        assert n > 5 and (e.new / "pay.md").exists()


def writes_meanwhile(monkeypatch, path, line):
    """Claude Code writes the file while wellkept is asking wsl.exe."""
    real, once = subprocess.run, []

    def go(argv, **k):
        if "chmod" in argv and not once:
            once.append(1)
            path.write_bytes(path.read_bytes() + line)
        return real(argv, **k)

    monkeypatch.setattr(subprocess, "run", go)


def test_a_line_claude_adds_while_wellkept_saves_is_never_lost(env, monkeypatch):
    f = env.h.config_dir / "CLAUDE.md"
    f.write_text("old\n")
    writes_meanwhile(monkeypatch, f, b"from claude\n")
    with pytest.raises(writes.WriteRefused) as e:
        save(env, {"home": env.h.id}, b"new\n")
    assert e.value.code == "changed" and f.read_text() == "old\nfrom claude\n"


@pytest.mark.parametrize("what", ["save", "undo", "delete"])
def test_a_line_claude_adds_to_the_index_is_never_lost(env, monkeypatch, what):
    index_md = env.index_file(b"- [A](a.md) - a\n- [B](b.md) - b\n")
    (env.mem() / "a.md").write_bytes(note("a"))
    uid = env.save()["undo_id"] if what == "undo" else None
    if what == "undo":
        index_md.write_bytes(index_md.read_bytes() + b"- [C](c.md) - c\n")
    notes, now = {p.name for p in env.mem().iterdir()}, index_md.read_bytes()
    if what == "save":
        p = env.preview()
        go = lambda: note_save.apply(env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    elif what == "undo":
        p = note_save.undo_preview(env.store, uid)
        go = lambda: note_save.undo_apply(env.store, p["confirm_id"])
    else:
        [x] = [x for x in memory_manager.build(env.homes)["notes"] if x["file"] == "a.md"]
        p = memory_delete.preview_delete(env.homes, x["id"], env.store)
        go = lambda: memory_delete.apply_delete(env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    real, line = writes.create_new, b"- [New](new.md) - n\n"

    def then(path, *a, **k):  # the temporary file is ready; Claude Code writes now
        real(path, *a, **k)
        if "MEMORY.md" in path.name:
            index_md.write_bytes(index_md.read_bytes() + line)

    monkeypatch.setattr(writes, "create_new", then)
    with pytest.raises(writes.WriteRefused) as e:
        go()
    assert e.value.code == "changed" and index_md.read_bytes() == now + line
    assert {p.name for p in env.mem().iterdir()} == notes
