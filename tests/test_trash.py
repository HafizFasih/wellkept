"""The Trash page: everything in ~/.wellkept/trash in one list. It only reads; undo uses each feature's own path."""

import json
import os
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from test_archive import Env, own_data, wsl  # noqa: F401  (fixtures)
from wellkept import writes
from wellkept.features import archive, trash
from wellkept.server import create_app

HEAD = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"}


@pytest.fixture
def env(tmp_path, wsl):  # noqa: F811
    return Env(tmp_path, wsl)


@pytest.fixture
def post(env):
    c = TestClient(create_app("tok", 1234, homes=[env.h], db_path=env.db), base_url="http://127.0.0.1:1234")

    def run(path, body=None):
        r = c.post(path, json=body, headers=HEAD) if body is not None else c.get(path, headers=HEAD)
        assert r.status_code == 200, (path, r.text)
        return r.json()

    return run


def put(tmp_path, tid, manifest, **files):
    d = tmp_path / "wk" / "trash" / tid
    d.mkdir(parents=True)
    if manifest is not None:
        (d / "manifest.json").write_text(json.dumps({"id": tid, **manifest}))
    for name, text in files.items():
        (d / name.replace("_", ".")).write_text(text)
    return d


def test_every_kind_is_listed_newest_first_with_what_where_size_and_action(tmp_path, env):
    home = {"home": "wsl", "home_label": "Test on WSL"}
    root = env.h.root
    put(tmp_path, "20261201-000001-aaaaaa", {"kind": "memory-delete", "state": "deleted", "deleted_at": "2026-12-01T10:00:00+0500", **home, "name": "My note", "file": "n.md", "project": "/home/user/app"}, n_md="12345")
    put(tmp_path, "20261201-000002-aaaaaa", {"kind": "item-delete", "state": "deleted", "deleted_at": "2026-12-02T10:00:00+0500", **home, "item_kind": "skill", "name": "tidy", "entry": "tidy", "path": str(root / ".claude/skills/tidy")})
    put(tmp_path, "20261201-000003-aaaaaa", {"kind": "fork", "state": "deleted", "deleted_at": "2026-12-03T10:00:00+0500", "record": {**home, "title": "My fork", "path": str(env.folder / "x.jsonl")}})
    put(tmp_path, "20261201-000004-aaaaaa", {"kind": "chat-restore", "deleted_at": "2026-12-04T10:00:00+0500", "home": "wsl", "folder": env.folder.name, "title": "Restored one", "files": []})
    (env.h.config_dir / "CLAUDE.md").write_text("now")
    put(tmp_path, "20261201-000005-aaaaaa", {"kind": "global-edit", "state": "saved", "saved_at": "2026-12-05T10:00:00+0500", "files": [{"ref": {"home": "wsl"}, "existed": True, "written": writes.sha(b"now")}]})
    put(tmp_path, "20261201-000006-aaaaaa", {"kind": "global-edit", "state": "undone", "saved_at": "2026-12-06T10:00:00+0500", "files": [{"ref": {"home": "wsl"}, "existed": True, "written": "x"}]})
    (tmp_path / "wk" / "trash" / "20261201-000007-aaaaaa").mkdir()
    (tmp_path / "wk" / "trash" / "20261201-000007-aaaaaa" / "archive").mkdir()
    put_archive = {"kind": "archive", "deleted_at": "2026-12-07T10:00:00+0500", "chat": "wsl:1", "pin": {**home, "title": "Kept one", "file": [env.folder.name, "y.jsonl"]}}
    (tmp_path / "wk" / "trash" / "20261201-000007-aaaaaa" / "manifest.json").write_text(json.dumps({"id": "x", **put_archive}))
    got = trash.listing([env.h], env.db)
    assert [(i["kind"], i["title"], i["where"], i["undo"]) for i in got] == [
        ("archive", "Kept one", "/home/user/app", "archive"),
        ("edit", "CLAUDE.md", "~/.claude/CLAUDE.md", None),
        ("edit", "CLAUDE.md", "~/.claude/CLAUDE.md", "edit"),
        ("restored-chat", "Restored one", "/home/user/app", None),
        ("fork", "My fork", "/home/user/app", None),
        ("skill", "tidy", "~/.claude/skills/tidy", "item"),
        ("note", "My note", "/home/user/app", "memory"),
    ]
    assert got[1]["undone"] is True and got[-1]["size"] == 5 and all(i["home"] == "wsl" for i in got)
    assert got[-1]["at"] == pytest.approx(1796101200)
    assert str(tmp_path) not in json.dumps(got)


def test_broken_or_unknown_folders_are_shown_not_fatal(tmp_path, env):
    put(tmp_path, "20261201-000001-aaaaaa", None, x_md="abc")
    put(tmp_path, "20261201-000002-aaaaaa", {"kind": "from-the-future"})
    put(tmp_path, "20261201-000003-aaaaaa", {"kind": "memory-delete", "state": "deleted", "name": 5, "deleted_at": 7})
    put(tmp_path, "20261201-000004-aaaaaa", {"kind": "global-edit", "state": "saved", "files": "no"})
    put(tmp_path, "20261201-000005-aaaaaa", {"kind": "memory-delete", "state": "moving", "name": "cut short"})
    (tmp_path / "wk" / "trash" / "stray.txt").write_text("x")
    got = trash.listing([env.h], env.db)
    assert len(got) == 5 and all(i["at"] > 0 for i in got)  # the folder's own name says when
    assert [i["undo"] for i in got if i["kind"] == "unknown"] == [None] * 4
    assert next(i for i in got if i["title"] == "cut short")["undo"] is None


def test_no_trash_is_an_empty_list(env):
    assert trash.listing([env.h], env.db) == []


def test_an_edit_remembers_which_file_it_was_even_when_that_is_gone(tmp_path, env, post):
    md = env.h.config_dir / "CLAUDE.md"
    md.write_text("old\n")
    p = post("/api/global/preview", {"home": "wsl", "text": "new\n", "basis": writes.file_sha(md)})
    post("/api/global/apply", {"confirm_id": p["confirm_id"], "acknowledged": []})
    (i,) = trash.listing([env.h], env.db)
    assert (i["title"], i["where"], i["undo"]) == ("CLAUDE.md", "~/.claude/CLAUDE.md", "edit")
    d = tmp_path / "wk" / "trash" / i["id"]
    assert json.loads((d / "manifest.json").read_text())["files"][0]["where"] == "~/.claude/CLAUDE.md"
    p = post("/api/global/undo/preview", {"undo_id": i["id"]})
    post("/api/global/undo/apply", {"confirm_id": p["confirm_id"], "acknowledged": []})
    assert md.read_text() == "old\n" and trash.listing([env.h], env.db)[0]["undone"]


def test_api_lists_and_the_existing_undo_works_from_the_id(tmp_path, env, post):
    cid = env.keep()
    p = archive.unkeep_preview([env.h], cid, env.store)
    archive.unkeep_apply(env.store, p["confirm_id"])
    (i,) = post("/api/trash")["items"]
    assert i["kind"] == "archive" and i["undo"] == "archive" and i["title"] == "my important chat" and i["size"] > 0
    post("/api/retention/unkeep/undo", {"trash_id": i["id"]})
    assert post("/api/trash")["items"] == []


def test_listing_changes_nothing(tmp_path, env):
    d = put(tmp_path, "20261201-000001-aaaaaa", {"kind": "fork", "record": {}})
    before = [(p, p.stat().st_mtime_ns) for p in [d, *d.iterdir()]]
    trash.listing([env.h], env.db)
    assert before == [(p, p.stat().st_mtime_ns) for p in [d, *d.iterdir()]]


def test_a_note_whose_project_was_only_known_by_folder_name_is_readable(tmp_path, env):
    base = {"kind": "memory-delete", "state": "deleted", "home": "wsl", "home_label": "Test on WSL", "name": "n", "file": "n.md"}
    put(tmp_path, "20261201-000002-aaaaaa", {**base, "project": env.folder.name})
    put(tmp_path, "20261201-000001-aaaaaa", {**base, "project": "-no-such-place"})
    assert [i["where"] for i in trash.listing([env.h], env.db)] == ["/home/user/app", None]


def test_a_save_that_failed_and_was_put_back_leaves_nothing_in_the_trash(tmp_path, env, monkeypatch):
    from wellkept.features import global_edit

    md = env.h.config_dir / "CLAUDE.md"
    md.write_text("old\n")
    p = global_edit.preview([env.h], "wsl", "new\n", writes.file_sha(md), env.store)

    def locked(*a):
        raise PermissionError("locked")

    monkeypatch.setattr(writes, "atomic_write", locked)
    with pytest.raises(PermissionError):
        global_edit.apply([env.h], env.store, p["confirm_id"])
    assert md.read_text() == "old\n" and trash.listing([env.h], env.db) == []


def test_a_save_that_couldnt_be_put_back_keeps_its_backup(tmp_path, env, monkeypatch):
    from wellkept.features import global_edit

    md = env.h.config_dir / "CLAUDE.md"
    md.write_text("old\n")
    ref = {"home": "wsl"}
    item = global_edit._item(ref, writes.file_sha(md), b"new\n")
    cid = env.store.issue(global_edit.KIND, {"files": [item, item]})
    real, n = writes.atomic_write, []

    def once(*a):
        n.append(1)
        if len(n) > 1:
            raise PermissionError("locked")
        real(*a)

    monkeypatch.setattr(writes, "atomic_write", once)
    with pytest.raises(writes.WriteRefused, match="couldn't put every file back"):
        global_edit.apply([env.h], env.store, cid)
    (i,) = trash.listing([env.h], env.db)
    assert (tmp_path / "wk" / "trash" / i["id"] / "before.md").read_text() == "old\n"


def test_a_folder_with_a_small_drive_letter_keeps_its_project(tmp_path, monkeypatch):
    """Found in review: Claude Code writes c--Users-... too; the row lost its project."""
    import json

    from wellkept import writes
    from wellkept.features import memory_manager, trash
    from wellkept.homes import Home

    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    h = Home("windows", "Windows", tmp_path / "c", "C:\\Users\\user", True, tmp_path / "c/.claude", drive_prefix=str(tmp_path / "mnt"))
    mem = h.config_dir / "projects/c--Users-user-x/memory"
    mem.mkdir(parents=True)
    (mem / "n.md").write_text("hi\n")
    h.claude_json.write_text(json.dumps({"projects": {"c:/Users/user/x": {}}}))
    d = writes.new_trash_dir()
    writes.write_manifest(d, {"kind": "chat-restore", "home": "windows", "folder": "c--Users-user-x", "title": "t"})
    [row] = trash.listing([h], tmp_path / "none.db")
    assert (row["where"] or "").lower().replace("\\", "/") == "c:/users/user/x"
    [f] = memory_manager.build([h])["folders"]
    assert f["known_project"] is True


def test_a_settings_edit_says_what_it_did(tmp_path, env):
    """A real trash had 13 rows that all said "settings.json, before an edit"."""
    f = env.h.config_dir / "settings.json"
    ref = {"settings": str(f), "home": "wsl"}
    texts = [json.dumps(d) for d in ({}, {"deniedMcpServers": [{"serverName": "github"}]}, {}, {"model": "opus"})]
    for n in range(3):  # saved before wellkept noted it: the next save's backup, or the file now, is the version after
        rec = {"ref": ref, "existed": True, "written": writes.sha(texts[n + 1].encode()), "where": "~/.claude/settings.json", "home": "wsl"}
        put(tmp_path, f"20261201-00000{n}-aaaaaa", {"kind": "global-edit", "state": "saved", "files": [rec]}, before_md=texts[n])
    f.write_text(texts[3])
    said = [(i["about"] or {}).get("name", "-") + " " + (i["about"] or {}).get("did", "-") for i in trash.listing([env.h], env.db)]
    assert said == ["model added", "github turned on", "github turned off"]
    f.write_text("{}")  # changed by hand since: the last one isn't known any more
    assert trash.listing([env.h], env.db)[0]["about"] is None


def test_an_edit_whose_file_changed_since_offers_no_undo(tmp_path, env):
    """On a real machine 12 of 26 Undo buttons would only have said no."""
    from wellkept.features import global_edit, settings_edit

    f = env.h.config_dir / "settings.json"
    f.write_text("{}")
    for model in ("opus", "sonnet"):
        p = settings_edit.preview_change([env.h], "wsl", f, lambda d: {**d, "model": model}, env.store)
        global_edit.apply([env.h], env.store, p["confirm_id"])
    first, last = sorted(trash.listing([env.h], env.db), key=lambda i: i["about"]["did"])  # added, then changed
    assert (last["undo"], last["blocked"]) == ("edit", False) and (first["undo"], first["blocked"]) == (None, True)
    p = global_edit.undo_preview([env.h], last["id"], env.store)
    global_edit.undo_apply([env.h], env.store, p["confirm_id"])
    got = {i["id"]: i for i in trash.listing([env.h], env.db)}
    assert got[first["id"]]["undo"] == "edit" and got[last["id"]]["undone"] and not got[last["id"]]["blocked"]


def test_a_switch_that_also_told_git_is_named_by_the_switch(tmp_path, env):
    """/code-review: that save holds two files, and the row said "exclude edited, with 1 copy"."""
    from wellkept.features import global_edit

    f = env.h.config_dir / "settings.json"
    f.write_text("{}")
    git = tmp_path / "exclude"
    git.write_text("# x\n")
    new = json.dumps({"disabledMcpjsonServers": ["github"]}).encode()
    line = {**global_edit._item({"exclude": "/home/user/app", "home": "wsl"}, writes.file_sha(git), b"# x\ny\n"), "ours": {"line": "y"}}
    item = global_edit._item({"settings": str(f), "home": "wsl"}, writes.file_sha(f), new)
    real = global_edit._target
    try:
        global_edit._target = lambda homes, ref: (git, env.h) if "exclude" in ref else real(homes, ref)
        done = global_edit.save([env.h], {"files": [line, item]})
        for noted in (True, False):  # also saves from before wellkept noted it
            (i,) = trash.listing([env.h], env.db)
            assert (i["title"], i["where"], i["more"], i["undo"]) == ("settings.json", "~/.claude/settings.json", 0, "edit")
            assert i["about"] == {"what": "mcp", "name": "github", "did": "turned off"}
            d = writes.trash_root() / i["id"]
            m = writes.read_manifest(d)
            assert ("about" in m) is noted
            m.pop("about", None)
            writes.write_manifest(d, m)
    finally:
        global_edit._target = real
    assert done


def test_edits_of_things_that_are_gone_dont_read_the_whole_inventory(tmp_path, env, monkeypatch):
    """/code-review: each such row read both homes once more."""
    from wellkept.features import inventory

    built = []
    real = inventory.build
    monkeypatch.setattr(inventory, "build", lambda *a, **k: built.append(1) or real(*a, **k))
    skill = env.h.config_dir / "skills" / "tidy" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("now\n")
    rec = {"ref": {"item": "x"}, "existed": True, "home": "wsl", "where": "~/.claude/skills/tidy/SKILL.md"}
    for n, (where, written) in enumerate([(rec["where"], "now\n"), (rec["where"], "then\n"), ("~/.claude/skills/gone/SKILL.md", "x\n")]):
        put(tmp_path, f"20261201-00000{n}-aaaaaa", {"kind": "global-edit", "state": "saved", "files": [{**rec, "where": where, "written": writes.sha(written.encode())}]}, before_md="old")
    got = trash.listing([env.h], env.db)
    assert [(i["undo"], i["blocked"]) for i in got] == [(None, True), (None, True), ("edit", False)] and built == []  # gone, changed, and as it was saved


def test_a_new_settings_edit_notes_what_it_did(tmp_path, env):
    from wellkept.features import global_edit, settings_edit

    f = env.h.config_dir / "settings.json"
    f.write_text('{"model": "opus"}')
    p = settings_edit.preview_change([env.h], "wsl", f, lambda d: {**d, "model": "sonnet"}, env.store)
    global_edit.apply([env.h], env.store, p["confirm_id"])
    f.write_text("{}")
    (i,) = trash.listing([env.h], env.db)
    assert i["about"] == {"what": "setting", "name": "model", "did": "changed"}


def test_other_rows_have_no_such_words(tmp_path, env):
    put(tmp_path, "20261201-000001-aaaaaa", {"kind": "global-edit", "state": "saved", "about": {"what": 5}, "files": [{"ref": {"home": "wsl"}, "where": "~/.claude/CLAUDE.md", "home": "wsl"}]}, before_md="x")
    put(tmp_path, "20261201-000002-aaaaaa", {"kind": "fork", "record": {}})
    assert [i["about"] for i in trash.listing([env.h], env.db)] == [None, None]
