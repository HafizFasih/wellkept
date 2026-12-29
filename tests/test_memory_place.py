"""Which folder holds a project's notes (autoMemoryDirectory), as measured with Claude Code 2.1.358."""

import json
import subprocess

import pytest

from test_note_save import SID, Env
from wellkept import writes
from wellkept.features import global_edit, inventory, memory_delete, memory_manager, memory_place, note_save
from wellkept.homes import Home

SHOP = "/home/user/shop"
KEY = "autoMemoryDirectory"


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path, monkeypatch)
    e.h.claude_json.write_text(json.dumps({"projects": {SHOP: {}}}))
    (e.h.local(SHOP) / ".git").mkdir()
    return e


def put(env, value, file="settings.local.json", project=SHOP, extra=None):
    p = env.h.local(project) / ".claude" / file if file != "user" else env.h.config_dir / "settings.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({KEY: value, **(extra or {})}))


def moved(env, value=f"{SHOP}/.claude/memory"):
    put(env, value)
    d = env.h.local(SHOP) / ".claude" / "memory"
    d.mkdir(parents=True)
    (d / "pay.md").write_text("---\nname: pay\ndescription: d\nmetadata:\n  type: project\n---\n\nStripe\n")
    (d / "MEMORY.md").write_text("- [Pay](pay.md) — Stripe\n")
    return d


@pytest.mark.parametrize("value, there", [
    (f"{SHOP}/.claude/memory", True),
    (f"{SHOP}/.claude/memory/", True),
    ("~/shop/.claude/memory", True),
    (f"{SHOP}/web/../.claude/memory", True),
    (".claude/memory", False),
    ("./.claude/memory", False),
    ("${CLAUDE_PROJECT_DIR}/.claude/memory", False),
    ("C:\\x\\memory", False),
    ("", False),
    (5, False),
])
def test_which_paths_claude_code_takes(env, value, there):
    put(env, value)
    assert memory_place.folder_for(env.h, SHOP) == (env.h.local(SHOP) / ".claude" / "memory" if there else None)


def test_the_strongest_file_decides_even_when_its_path_is_no_good(env):
    put(env, "/home/user/a", "user")
    assert memory_place.folder_for(env.h, SHOP) == env.h.local("/home/user/a")
    put(env, "/home/user/b", "settings.json")
    assert memory_place.folder_for(env.h, SHOP) == env.h.local("/home/user/b")
    put(env, ".claude/memory")
    assert memory_place.folder_for(env.h, SHOP) is None  # No second try with the next file


def test_a_settings_file_that_is_off_moves_nothing(env):
    put(env, f"{SHOP}/.claude/memory", extra={"cleanupPeriodDays": "x"})
    assert memory_place.folder_for(env.h, SHOP) is None


@pytest.fixture
def win(tmp_path, monkeypatch):
    e = Env(tmp_path, monkeypatch, cwd="D:/shop", windows=True)
    e.h.claude_json.write_text(json.dumps({"projects": {"D:/shop": {}}}))
    (e.h.local("D:/shop") / ".git").mkdir()
    return e


@pytest.mark.parametrize("value, there", [
    ("D:\\shop\\.claude\\memory", "D:/shop/.claude/memory"),
    ("d:/shop/.claude/memory", "D:/shop/.claude/memory"),
    ("/mnt/d/shop/.claude/memory", "D:/mnt/d/shop/.claude/memory"),  # Windows takes it from the drive's top
    ("\\\\wsl.localhost\\Ubuntu\\home\\user\\m", None),
])
def test_on_windows(win, value, there):
    put(win, value, project="D:/shop")
    assert memory_place.folder_for(win.h, "D:/shop") == (win.h.local(there) if there else None)


def test_on_windows_a_subfolder_keeps_its_old_place(win):
    put(win, "D:/shop/.claude/memory", project="D:/shop")
    win.h.local("D:/shop/web").mkdir()
    assert memory_place.folder_for(win.h, "D:/shop/web") is None


def test_on_linux_a_subfolder_and_a_worktree_follow(env):
    d = moved(env)
    env.h.local(f"{SHOP}/web").mkdir()
    assert memory_place.folder_for(env.h, f"{SHOP}/web") == d
    wt = env.h.local("/home/user/wt")
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {SHOP}/.git/worktrees/wt\n")
    g = env.h.local(SHOP) / ".git/worktrees/wt"
    g.mkdir(parents=True)
    (g / "commondir").write_text("../..\n")
    assert memory_place.folder_for(env.h, "/home/user/wt") == d


# --- every page works on moved notes ------------------------------------------------------------


def page(env):
    return memory_manager.build(env.homes)


def test_the_memory_page_shows_moved_notes(env):
    d = moved(env)
    env.h.claude_json.write_text(json.dumps({"projects": {SHOP: {}, f"{SHOP}/web": {}}}))
    env.h.local(f"{SHOP}/web").mkdir()
    m = page(env)
    assert [n["file"] for n in m["notes"]] == ["pay.md"]
    f = next(f for f in m["folders"] if f["id"] == m["notes"][0]["folder"])
    assert f["project"] == SHOP and f["moved"]["left"] == 0 and not f["moved"]["missing"] and len(m["folders"]) == 1
    assert f["source"] == env.h.display(d)


def test_a_fresh_clone_without_chats_is_listed_too(env):
    moved(env)
    import shutil
    shutil.rmtree(env.folder(SHOP))
    assert [n["file"] for n in page(env)["notes"]] == ["pay.md"]


def test_notes_left_in_the_old_place_are_counted_not_mixed_in(env):
    moved(env)
    env.index_file(b"- [Late](late.md)\n")
    (env.mem() / "late.md").write_text("late")
    m = page(env)
    assert [n["file"] for n in m["notes"]] == ["pay.md"]
    assert m["folders"][0]["moved"]["left"] == 1


def test_another_branch_without_the_notes_says_so(env):
    put(env, f"{SHOP}/.claude/memory")
    m = page(env)
    assert m["folders"][0]["moved"]["missing"]
    assert any(i["code"] == "repo-missing" and "branch" in i["text"] for i in m["issues"])


def test_a_shared_folder_for_every_project_is_listed_once(env):
    put(env, "/home/user/all", "user")
    env.h.claude_json.write_text(json.dumps({"projects": {SHOP: {}, "/home/user/other": {}}}))
    env.h.local("/home/user/other").mkdir()
    env.h.local("/home/user/all").mkdir()
    (env.h.local("/home/user/all") / "x.md").write_text("x")
    m = page(env)
    assert [n["file"] for n in m["notes"]] == ["x.md"]


def test_edit_and_delete_work_on_a_moved_note(env):
    d = moved(env)
    before = {p.name: p.read_bytes() for p in d.iterdir()}
    n = page(env)["notes"][0]
    p = global_edit.preview_note(env.homes, n["id"], n["text"] + "more\n", n["sha"], env.store)
    u = global_edit.apply(env.homes, env.store, p["confirm_id"])
    assert (d / "pay.md").read_text().endswith("more\n")
    global_edit.undo_apply(env.homes, env.store, global_edit.undo_preview(env.homes, u["undo_id"], env.store)["confirm_id"])
    p = memory_delete.preview_delete(env.homes, n["id"], env.store)
    assert p["note"]["project"] == SHOP and "chat_open" in [w["code"] for w in p["warnings"]]  # looks at the chats, not at the repo
    r = memory_delete.apply_delete(env.store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    assert not (d / "pay.md").exists() and (d / "MEMORY.md").read_bytes() == b""
    memory_delete.apply_undo(env.store, memory_delete.preview_undo(env.store, r["trash_id"])["confirm_id"])
    assert {p.name: p.read_bytes() for p in d.iterdir()} == before


def test_save_as_note_goes_to_the_moved_folder(env):
    d = moved(env)
    r = env.save()
    assert (d / "no-paypal.md").exists() and not env.mem().exists()
    env.undo(r["undo_id"])
    assert sorted(p.name for p in d.iterdir()) == ["MEMORY.md", "pay.md"]


def test_the_inventory_counts_moved_notes(env):
    moved(env)
    i = [i for i in inventory.build(env.homes)["items"] if i["kind"] == "memory"]
    assert [(x["name"], x["detail"]["files"]) for x in i] == [(SHOP, 1)]


@pytest.mark.parametrize("start, main", [("D:/shop", "D:/shop"), ("D:/shop/web", "D:/shop"), ("D:\\shop\\web", "D:\\shop"), ("d:/shop", "d:/shop")])
def test_a_path_keeps_the_slashes_it_was_written_with(win, start, main):
    """Claude Code on Windows writes both; another style made a project look like a worktree of itself."""
    win.h.local("D:/shop/web").mkdir()
    assert memory_place.main_folder(win.h, start) == main


def test_a_move_is_found_again_whichever_way_the_path_is_written(win):
    put(win, "D:/shop/.claude/memory", project="D:/shop")
    (win.h.local("D:/shop") / ".claude/memory").mkdir()
    d = writes.new_trash_dir()
    writes.write_manifest(d, {"kind": "repo-memory", "state": "moved", "home": win.h.id, "project": "d:\\shop"})
    assert memory_manager.build(win.homes)["folders"][0]["moved"]["undo"] == d.name


def test_a_setting_only_in_a_subfolder_leaves_the_projects_notes_alone(env):
    env.mem().mkdir(parents=True)
    (env.mem() / "a.md").write_text("a")
    env.h.local("/home/user/webmem").mkdir()
    (env.h.local("/home/user/webmem") / "w.md").write_text("w")
    env.h.local(f"{SHOP}/web").mkdir()
    put(env, "/home/user/webmem", "settings.json", f"{SHOP}/web")
    env.h.claude_json.write_text(json.dumps({"projects": {SHOP: {}, f"{SHOP}/web": {}}}))
    m = page(env)
    project = {f["id"]: f["project"] for f in m["folders"]}
    assert sorted((project[n["folder"]], n["file"]) for n in m["notes"]) == [(SHOP, "a.md"), (f"{SHOP}/web", "w.md")]
    assert next(f for f in m["folders"] if f["project"] == SHOP)["moved"] is None


def test_one_folder_for_all_projects_shows_no_old_folder_as_read(env):
    env.mem().mkdir(parents=True)
    (env.mem() / "a.md").write_text("a")
    other = env.h.config_dir / "projects/-home-user-another/memory"
    other.mkdir(parents=True)
    (other / "b.md").write_text("b")
    for d in ("another", "all"):
        env.h.local(f"/home/user/{d}").mkdir()
    put(env, "/home/user/all", "user")
    env.h.claude_json.write_text(json.dumps({"projects": {SHOP: {}, "/home/user/another": {}}}))
    m = page(env)
    assert m["notes"] == [] and len(m["folders"]) == 1
    assert [i["text"] for i in m["issues"] if i["code"] == "old-notes"] == [f"1 note of {SHOP} is in its old folder, where Claude doesn't look now: a setting sends its notes here instead."]
