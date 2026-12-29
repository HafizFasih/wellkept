"""Editing a home's global CLAUDE.md: preview (diff) -> confirm -> apply (backup first) -> undo.

Line endings and BOM survive, a file changed since it was opened is
refused, writes are atomic, undo is byte-identical, a fresh chat sees the edit.
"""

import hashlib
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wellkept import writes
from wellkept.features import global_edit, memory_manager
from wellkept.homes import Home
from wellkept.server import create_app

FIX = Path(__file__).resolve().parent / "fixtures" / "cc-2.1.355" / "homes"


@pytest.fixture
def homes(tmp_path, monkeypatch):
    # Nothing here may reach the real home: HOME and wellkept's folder point into tmp.
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    shutil.copytree(FIX, tmp_path / "homes")
    fs = tmp_path / "fs"
    fs.mkdir()
    w, win = tmp_path / "homes" / "wsl", tmp_path / "homes" / "windows"
    return [
        Home(
            "wsl",
            "Test on WSL",
            w,
            "/home/user",
            False,
            w / ".claude",
            posix_prefix=str(fs),
        ),
        Home(
            "windows",
            "Windows",
            win,
            "C:\\Users\\user",
            True,
            win / ".claude",
            posix_prefix=str(fs),
            drive_prefix=str(fs / "mnt"),
        ),
    ]


@pytest.fixture
def store():
    return writes.ConfirmStore()


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def path(homes, home):
    return next(h for h in homes if h.id == home).config_dir / "CLAUDE.md"


def opened(homes, home):
    """What the page holds after loading: the text as a browser sees it, and the file's hash."""
    g = next(x for x in memory_manager.build(homes)["global"] if x["home"] == home)
    return (g["text"] or "").replace("\r\n", "\n").lstrip("\ufeff"), g["sha"]


def save(homes, store, home, text, basis):
    p = global_edit.preview(homes, home, text, basis, store)
    return p, global_edit.apply(homes, store, p["confirm_id"])


def test_edit_shows_a_diff_then_saves_with_a_backup_and_undo_is_byte_identical(
    homes, store
):
    f = path(homes, "wsl")
    before = f.read_bytes()
    text, basis = opened(homes, "wsl")
    p, r = save(homes, store, "wsl", text + "- Always be kind.\n", basis)
    assert "+- Always be kind." in p["diff"] and not p["created"]
    assert f.read_bytes() == before + b"- Always be kind.\n"
    u = global_edit.undo_preview(homes, r["undo_id"], store)
    assert "-- Always be kind." in u["diff"]
    global_edit.undo_apply(homes, store, u["confirm_id"])
    assert f.read_bytes() == before


def test_crlf_and_bom_are_kept(homes, store):
    f = path(homes, "wsl")
    f.write_bytes(b"\xef\xbb\xbf# Me\r\n- one\r\n")
    text, basis = opened(homes, "wsl")
    assert "\r" not in text and not text.startswith("\ufeff")
    save(homes, store, "wsl", text.replace("one", "two"), basis)
    assert f.read_bytes() == b"\xef\xbb\xbf# Me\r\n- two\r\n"


def test_file_changed_since_opened_is_refused(homes, store):
    f = path(homes, "wsl")
    text, basis = opened(homes, "wsl")
    f.write_bytes(f.read_bytes() + b"- added by Claude\n")
    with pytest.raises(writes.WriteRefused) as e:
        global_edit.preview(homes, "wsl", text + "- mine\n", basis, store)
    assert e.value.code == "changed"


def test_file_changed_between_preview_and_apply_is_refused_and_untouched(homes, store):
    f = path(homes, "wsl")
    text, basis = opened(homes, "wsl")
    p = global_edit.preview(homes, "wsl", text + "- mine\n", basis, store)
    f.write_bytes(b"# changed meanwhile\n")
    with pytest.raises(writes.WriteRefused):
        global_edit.apply(homes, store, p["confirm_id"])
    assert f.read_bytes() == b"# changed meanwhile\n"


def test_windows_home_without_a_file_gets_one_and_undo_moves_it_to_trash(homes, store):
    f = path(homes, "windows")
    assert not f.exists()
    text, basis = opened(homes, "windows")
    assert text == "" and basis == ""
    p, r = save(homes, store, "windows", "# Me\n- founder\n", basis)
    assert p["created"] and f.read_bytes() == b"# Me\n- founder\n"
    u = global_edit.undo_preview(homes, r["undo_id"], store)
    global_edit.undo_apply(homes, store, u["confirm_id"])
    assert not f.exists()
    kept = list(writes.trash_root().glob("*/created.md"))
    assert len(kept) == 1 and kept[0].read_bytes() == b"# Me\n- founder\n"


def test_refusals(homes, store):
    text, basis = opened(homes, "wsl")
    with pytest.raises(writes.WriteRefused) as e:
        global_edit.preview(homes, "wsl", text, basis, store)
    assert e.value.code == "same"
    with pytest.raises(writes.NotFound):
        global_edit.preview(homes, "nope", "x", "", store)
    with pytest.raises(writes.WriteRefused):
        global_edit.preview(homes, "wsl", "x" * 300_000, basis, store)
    for bad in ("../../etc", "nope", ""):
        with pytest.raises(writes.NotFound):
            global_edit.undo_preview(homes, bad, store)


def test_undo_refused_when_the_file_changed_after_the_save(homes, store):
    f = path(homes, "wsl")
    text, basis = opened(homes, "wsl")
    _, r = save(homes, store, "wsl", text + "- mine\n", basis)
    f.write_bytes(f.read_bytes() + b"- Claude added this later\n")
    with pytest.raises(writes.WriteRefused):
        global_edit.undo_preview(homes, r["undo_id"], store)
    assert f.read_bytes().endswith(b"- Claude added this later\n")


def test_api_edit_and_undo(homes, tmp_path):
    c = TestClient(
        create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db"),
        base_url="http://127.0.0.1:48123",
    )
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    g = next(
        x
        for x in c.get("/api/memory", headers=h).json()["global"]
        if x["home"] == "wsl"
    )
    body = {"home": "wsl", "text": g["text"] + "- via api\n", "basis": g["sha"]}
    assert (
        c.post(
            "/api/global/preview", json=body, headers={"Origin": h["Origin"]}
        ).status_code
        == 401
    )
    assert (
        c.post(
            "/api/global/preview",
            json=body,
            headers={**h, "Origin": "http://evil.example"},
        ).status_code
        == 403
    )
    p = c.post("/api/global/preview", json=body, headers=h).json()
    assert str(tmp_path) not in str(p)
    r = c.post(
        "/api/global/apply",
        json={"confirm_id": p["confirm_id"], "acknowledged": []},
        headers=h,
    ).json()
    assert path(homes, "wsl").read_bytes().endswith(b"- via api\n")
    u = c.post(
        "/api/global/undo/preview", json={"undo_id": r["undo_id"]}, headers=h
    ).json()
    assert (
        c.post(
            "/api/global/undo/apply",
            json={"confirm_id": u["confirm_id"], "acknowledged": []},
            headers=h,
        ).status_code
        == 200
    )
    assert not path(homes, "wsl").read_bytes().endswith(b"- via api\n")
    assert (
        c.post(
            "/api/global/preview", json={**body, "basis": "stale"}, headers=h
        ).status_code
        == 409
    )


def test_a_file_that_is_not_utf8_text_is_refused(homes, store):
    # The page shows such bytes as "?"; saving would replace them for good.
    f = path(homes, "wsl")
    f.write_bytes(b"# Me\n- caf\xe9\n")
    text, basis = opened(homes, "wsl")
    with pytest.raises(writes.WriteRefused) as e:
        global_edit.preview(homes, "wsl", text + "- more\n", basis, store)
    assert e.value.code == "not-text"
    assert f.read_bytes() == b"# Me\n- caf\xe9\n"


# --- Memory notes: same save path, the note named by its id (never a path) ---


def note(homes, file="note-b.md"):
    built = memory_manager.build(homes)
    n = next(n for n in built["notes"] if n["home"] == "wsl" and n["file"] == file)
    f = next(f for f in built["folders"] if f["id"] == n["folder"])
    from wellkept.features import memory_delete

    loc = memory_delete.locate(homes, n["id"])
    return n, loc["mem"] / loc["file"], f


def test_note_edit_and_undo_byte_identical(homes, store):
    n, f, _ = note(homes)
    before = f.read_bytes()
    assert n["text"].replace("\r\n", "\n") and n["sha"] == sha(before)
    p = global_edit.preview_note(homes, n["id"], n["text"] + "\nOne more line.\n", n["sha"], store)
    assert any(ln.startswith("+One more line.") for ln in p["diff"]) and not p["index_stale"]
    r = global_edit.apply(homes, store, p["confirm_id"])
    assert f.read_bytes().endswith(b"One more line.\n")
    u = global_edit.undo_preview(homes, r["undo_id"], store)
    global_edit.undo_apply(homes, store, u["confirm_id"])
    assert f.read_bytes() == before


def test_note_description_change_says_the_memory_index_line_is_separate(homes, store):
    n, f, _ = note(homes)
    assert n["in_index"] and n["description"]
    text = n["text"].replace(n["description"], "A new summary")
    p = global_edit.preview_note(homes, n["id"], text, n["sha"], store)
    assert p["index_stale"]


def test_note_refusals(homes, store):
    n, f, _ = note(homes)
    for bad in ("wsl:note:nope", "/etc/passwd", "../../x", ""):
        with pytest.raises(writes.NotFound):
            global_edit.preview_note(homes, bad, "x", "", store)
    f.write_bytes(f.read_bytes() + b"\nClaude added this.\n")
    with pytest.raises(writes.WriteRefused) as e:
        global_edit.preview_note(homes, n["id"], n["text"] + "mine", n["sha"], store)
    assert e.value.code == "changed"


def test_note_deleted_after_preview_is_not_recreated(homes, store):
    n, f, _ = note(homes)
    p = global_edit.preview_note(homes, n["id"], n["text"] + "x", n["sha"], store)
    f.unlink()
    with pytest.raises((writes.WriteRefused, writes.NotFound)):
        global_edit.apply(homes, store, p["confirm_id"])
    assert not f.exists()


def test_api_note_edit(homes, tmp_path):
    c = TestClient(create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    n, f, _ = note(homes)
    body = {"note": n["id"], "text": n["text"] + "\nvia api\n", "basis": n["sha"]}
    assert c.post("/api/memory/edit/preview", json=body, headers={"Origin": h["Origin"]}).status_code == 401
    assert c.post("/api/memory/edit/preview", json=body, headers={**h, "Origin": "http://evil.example"}).status_code == 403
    p = c.post("/api/memory/edit/preview", json=body, headers=h).json()
    assert str(tmp_path) not in str(p)
    r = c.post("/api/global/apply", json={"confirm_id": p["confirm_id"], "acknowledged": []}, headers=h)
    assert r.status_code == 200 and f.read_bytes().endswith(b"via api\n")
    assert c.post("/api/memory/edit/preview", json={**body, "note": "/etc/passwd"}, headers=h).status_code == 404


# --- Exact copies: same body in other notes (any project, both homes); sync is opt-in ---


def plant_copies(homes):
    """note-b has two copies: one in another WSL project, one in the Windows home, each with its
    own top block, CRLF in the Windows one."""
    wsl = next(h for h in homes if h.id == "wsl").config_dir / "projects"
    win = next(h for h in homes if h.id == "windows").config_dir / "projects"
    a = wsl / "-mnt-d-projects-shop" / "memory" / "copy-b.md"
    a.write_bytes(b"---\nname: copy-b\ndescription: shop's own words\nmetadata:\n  type: feedback\n---\n\nNote   B body.\n")
    b = win / "D--projects-shop" / "memory" / "win-b.md"
    b.write_bytes(b"---\r\nname: win-b\r\ndescription: windows words\r\n---\r\n\r\nNote B body.\r\n")
    return a, b


def test_preview_lists_copies_and_saving_alone_leaves_them(homes, store):
    a, b = plant_copies(homes)
    ca, cb = a.read_bytes(), b.read_bytes()
    n, f, _ = note(homes)
    p = global_edit.preview_note(homes, n["id"], n["text"].replace("Note B body.", "Note B body, edited."), n["sha"], store)
    assert sorted(c["name"] for c in p["copies"]) == ["copy-b", "win-b"]
    assert {c["home"] for c in p["copies"]} == {"wsl", "windows"}
    assert all(c["diff"] for c in p["copies"]) and p["confirm_all"]
    assert str(a.parent) not in str(p)
    global_edit.apply(homes, store, p["confirm_id"])
    assert b"edited" in f.read_bytes() and a.read_bytes() == ca and b.read_bytes() == cb


def test_save_with_copies_updates_their_body_keeps_their_top_block_and_undo_restores_all(homes, store):
    a, b = plant_copies(homes)
    ca, cb = a.read_bytes(), b.read_bytes()
    n, f, _ = note(homes)
    before = f.read_bytes()
    p = global_edit.preview_note(homes, n["id"], n["text"].replace("Note B body.", "Note B body, edited."), n["sha"], store)
    r = global_edit.apply(homes, store, p["confirm_all"])
    assert r["files"] == 3
    assert a.read_bytes() == b"---\nname: copy-b\ndescription: shop's own words\nmetadata:\n  type: feedback\n---\n\nNote B body, edited.\n"
    assert b.read_bytes() == b"---\r\nname: win-b\r\ndescription: windows words\r\n---\r\n\r\nNote B body, edited.\r\n"
    u = global_edit.undo_preview(homes, r["undo_id"], store)
    assert len(u["copies"]) == 2
    global_edit.undo_apply(homes, store, u["confirm_id"])
    assert (f.read_bytes(), a.read_bytes(), b.read_bytes()) == (before, ca, cb)


def test_a_copy_changed_after_preview_means_nothing_is_saved(homes, store):
    a, b = plant_copies(homes)
    cb = b.read_bytes()
    n, f, _ = note(homes)
    before = f.read_bytes()
    p = global_edit.preview_note(homes, n["id"], n["text"] + "\nmore\n", n["sha"], store)
    a.write_bytes(a.read_bytes() + b"Claude added this.\n")
    with pytest.raises(writes.WriteRefused):
        global_edit.apply(homes, store, p["confirm_all"])
    assert f.read_bytes() == before and b.read_bytes() == cb


def test_only_a_top_block_change_offers_no_copy_sync(homes, store):
    plant_copies(homes)
    n, f, _ = note(homes)
    p = global_edit.preview_note(homes, n["id"], n["text"].replace("synthetic note B", "new words"), n["sha"], store)
    assert len(p["copies"]) == 2 and p["confirm_all"] is None


# --- Inventory items: skills, agents, commands, instruction files; same save path, named by id ---

from wellkept.features import inventory  # noqa: E402


def inv_item(homes, **kw):
    items = inventory.build(homes)["items"]
    return next(i for i in items if all(i.get(k) == v for k, v in kw.items()))


def opened_item(homes, item_id):
    t = inventory.text_of(homes, item_id)
    return t.replace("\r\n", "\n").lstrip("\ufeff"), inventory.sha_of(homes, item_id)


def add_agent(homes, text="---\nname: helper\ndescription: Helps.\n---\n\nYou help.\n"):
    d = next(h for h in homes if h.id == "wsl").config_dir / "agents"
    d.mkdir(exist_ok=True)
    (d / "helper.md").write_text(text)
    return d / "helper.md"


def test_skill_edit_and_undo_byte_identical_and_rename_keeps_the_id(homes, store):
    it = inv_item(homes, home="wsl", kind="skill", scope="user", name="retro")
    assert it["can_edit"] and it["edit_note"] is None
    f = inventory.locate(homes, it["id"])
    before = f.read_bytes()
    text, basis = opened_item(homes, it["id"])
    p = global_edit.preview_item(homes, it["id"], text.replace("name: retro", "name: retro-2", 1), basis, store)
    assert any(ln.startswith("+name: retro-2") for ln in p["diff"]) and p["warnings"] == []
    r = global_edit.apply(homes, store, p["confirm_id"])
    assert b"name: retro-2" in f.read_bytes()
    assert inv_item(homes, id=it["id"])["name"] == "retro-2"  # same id after a rename
    u = global_edit.undo_preview(homes, r["undo_id"], store)
    global_edit.undo_apply(homes, store, u["confirm_id"])
    assert f.read_bytes() == before


def test_agent_and_project_instructions_are_editable(homes, store):
    f = add_agent(homes)
    a = inv_item(homes, home="wsl", kind="agent", name="helper")
    text, basis = opened_item(homes, a["id"])
    global_edit.apply(homes, store, global_edit.preview_item(homes, a["id"], text + "Be brief.\n", basis, store)["confirm_id"])
    assert f.read_text().endswith("Be brief.\n")
    c = inv_item(homes, home="wsl", kind="instructions", scope="project", name="CLAUDE.md")
    assert c["can_edit"]
    text, basis = opened_item(homes, c["id"])
    global_edit.apply(homes, store, global_edit.preview_item(homes, c["id"], text + "- new rule\n", basis, store)["confirm_id"])
    assert inventory.text_of(homes, c["id"]).endswith("- new rule\n")


def test_synced_plugin_and_secret_holding_items_are_not_editable(homes, store):
    synced = inv_item(homes, kind="skill", scope="claude.ai")
    plugin = inv_item(homes, kind="skill", scope="plugin")
    assert not synced["can_edit"] and "claude.ai" in synced["edit_note"]
    assert not plugin["can_edit"] and "plugin" in plugin["edit_note"]
    for it in (synced, plugin):
        with pytest.raises(writes.WriteRefused) as e:
            global_edit.preview_item(homes, it["id"], "x", inventory.sha_of(homes, it["id"]), store)
        assert e.value.code == "read-only"
    for kind in ("settings", "hook", "mcp", "plugin", "memory"):
        it = inv_item(homes, kind=kind)
        assert not it["can_edit"]
        with pytest.raises((writes.NotFound, writes.WriteRefused)):
            global_edit.preview_item(homes, it["id"], "x", "", store)
    for bad in ("wsl:skill:nope", "/etc/passwd", ""):
        with pytest.raises(writes.NotFound):
            global_edit.preview_item(homes, bad, "x", "", store)


def test_item_changed_since_opened_is_refused(homes, store):
    it = inv_item(homes, home="wsl", kind="skill", scope="user", name="retro")
    text, basis = opened_item(homes, it["id"])
    f = inventory.locate(homes, it["id"])
    f.write_bytes(f.read_bytes() + b"\nClaude added this.\n")
    with pytest.raises(writes.WriteRefused) as e:
        global_edit.preview_item(homes, it["id"], text + "mine", basis, store)
    assert e.value.code == "changed"


def test_broken_header_warnings_from_spike_s10(homes, store):
    # A skill whose --- block isn't closed loses its description (Claude can't tell when
    # to use it); an agent without name or description is skipped by Claude Code, silently.
    sk = inv_item(homes, home="wsl", kind="skill", scope="user", name="retro")
    text, basis = opened_item(homes, sk["id"])
    head, body = global_edit.split_head(text)
    p = global_edit.preview_item(homes, sk["id"], head.rsplit("---", 1)[0] + body, basis, store)
    assert any("description" in w for w in p["warnings"])
    add_agent(homes)
    a = inv_item(homes, home="wsl", kind="agent", name="helper")
    text, basis = opened_item(homes, a["id"])
    p = global_edit.preview_item(homes, a["id"], text.replace("description: Helps.\n", ""), basis, store)
    assert any("skip" in w for w in p["warnings"])


def test_api_item_edit(homes, tmp_path):
    c = TestClient(create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    it = inv_item(homes, home="wsl", kind="skill", scope="user", name="retro")
    t = c.post("/api/inventory/text", json={"item": it["id"]}, headers=h).json()
    body = {"item": it["id"], "text": t["text"] + "\nvia api\n", "basis": t["sha"]}
    assert c.post("/api/inventory/edit/preview", json=body, headers={"Origin": h["Origin"]}).status_code == 401
    assert c.post("/api/inventory/edit/preview", json=body, headers={**h, "Origin": "http://evil.example"}).status_code == 403
    p = c.post("/api/inventory/edit/preview", json=body, headers=h).json()
    assert str(tmp_path) not in str(p)
    r = c.post("/api/global/apply", json={"confirm_id": p["confirm_id"], "acknowledged": []}, headers=h)
    assert r.status_code == 200 and inventory.text_of(homes, it["id"]).endswith("via api\n")
    assert c.post("/api/inventory/edit/preview", json={**body, "item": "/etc/passwd"}, headers=h).status_code == 404


def test_item_save_says_where_the_change_applies(homes, store):
    # User scope: every project in that home (counted from its projects folder, i.e. ones with
    # chats). A same-named item in the other home is named: it keeps its old text.
    wsl = next(h for h in homes if h.id == "wsl")
    win = next(h for h in homes if h.id == "windows")
    n = sum(1 for d in (wsl.config_dir / "projects").iterdir() if d.is_dir())
    twin = win.config_dir / "skills" / "retro"
    twin.mkdir(parents=True)
    (twin / "SKILL.md").write_text("---\nname: retro\ndescription: Windows copy.\n---\n")
    it = inv_item(homes, home="wsl", kind="skill", scope="user", name="retro")
    text, basis = opened_item(homes, it["id"])
    r = global_edit.preview_item(homes, it["id"], text + "x\n", basis, store)["reach"]
    assert r == {"scope": "user", "home_label": "Test on WSL", "projects": n, "project": None,
                 "elsewhere": [{"home_label": "Windows", "name": "retro"}]}
    # Project scope: one project, named by its folder. Another home's project CLAUDE.md is no twin.
    win_proj = win.root / "projects" / "elsewhere"
    win_proj.mkdir(parents=True, exist_ok=True)
    (win_proj / "CLAUDE.md").write_text("# other\n")
    c = inv_item(homes, home="wsl", kind="instructions", scope="project", name="CLAUDE.md")
    text, basis = opened_item(homes, c["id"])
    r = global_edit.preview_item(homes, c["id"], text + "x\n", basis, store)["reach"]
    assert r["scope"] == "project" and r["project"] == "wellkept" and r["projects"] is None and r["elsewhere"] == []


def test_header_warnings_also_for_a_wsl_item_seen_from_windows(monkeypatch):
    """Its id holds one more ":" (wsl:Ubuntu:skill:...), and the warning never came."""
    monkeypatch.setattr(global_edit, "_preview", lambda *a: ({}, b"", {}))
    monkeypatch.setattr(global_edit, "reach", lambda *a: {})
    for home in ("wsl", "wsl:Ubuntu"):
        assert global_edit.preview_item([], f"{home}:skill:0123456789ab", "no header", "", None)["warnings"]


def test_an_undo_that_fails_halfway_changes_nothing_and_works_later(homes, store, monkeypatch):
    a, b = (h.config_dir / "CLAUDE.md" for h in homes)
    a.write_bytes(b"old a\n")
    b.unlink(missing_ok=True)  # one file changed, one created
    third = homes[0].config_dir / "settings.json"
    was = third.read_bytes()
    files = [
        global_edit._item({"home": homes[0].id}, sha(b"old a\n"), b"new a\n"),
        global_edit._item({"home": homes[1].id}, "", b"new b\n"),
        global_edit._item({"home": homes[0].id, "settings": str(third)}, sha(was), b"{}\n"),
    ]
    uid = global_edit.apply(homes, store, store.issue(global_edit.KIND, {"files": files}))["undo_id"]
    real = writes.atomic_write

    def locked(path, data, mode=None, was=None):
        if path == third:
            raise PermissionError("open in another program")
        real(path, data)

    monkeypatch.setattr(writes, "atomic_write", locked)
    with pytest.raises(PermissionError):
        global_edit.undo_apply(homes, store, global_edit.undo_preview(homes, uid, store)["confirm_id"])
    assert (a.read_bytes(), b.read_bytes(), third.read_bytes()) == (b"new a\n", b"new b\n", b"{}\n")
    monkeypatch.setattr(writes, "atomic_write", real)
    global_edit.undo_apply(homes, store, global_edit.undo_preview(homes, uid, store)["confirm_id"])
    assert a.read_bytes() == b"old a\n" and not b.exists() and third.read_bytes() == was


def small_drive(homes, *projects):
    """A Windows project folder, listed in ~/.claude.json under the given spellings."""
    import json

    win = homes[1]
    folder = win.local("D:/x")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "CLAUDE.md").write_text("old\n")
    win.claude_json.write_text(json.dumps({"projects": {p: {} for p in projects}}))


@pytest.mark.parametrize("first, later", [("d:/x", "D:/x"), ("D:/x", "d:/x")])
def test_undo_still_works_when_the_drive_letter_is_recorded_again(homes, store, first, later):
    from wellkept.features import inventory

    small_drive(homes, first)
    it = next(i for i in inventory.build(homes)["items"] if i["project"] == first and i["name"] == "CLAUDE.md")
    p = global_edit.preview_item(homes, it["id"], "new\n", sha(b"old\n"), store)
    uid = global_edit.apply(homes, store, p["confirm_id"])["undo_id"]
    small_drive(homes, later) if first == "D:/x" else small_drive(homes, first, later)
    (homes[1].local("D:/x") / "CLAUDE.md").write_text("new\n")
    inventory.build(homes)
    global_edit.undo_apply(homes, store, global_edit.undo_preview(homes, uid, store)["confirm_id"])
    assert (homes[1].local("D:/x") / "CLAUDE.md").read_text() == "old\n"


def test_a_settings_file_is_known_under_either_drive_letter(tmp_path):
    import json

    from wellkept.features import settings_edit

    h = Home("windows", "Windows", tmp_path, "C:\\Users\\user", True, tmp_path / ".claude")
    h.claude_json.write_text(json.dumps({"projects": {"D:\\x": {}}}))
    saved = str(h.local("d:\\x") / ".claude" / "settings.json")
    assert settings_edit.known_file(h, saved) and not settings_edit.known_file(h, saved.replace("x", "y"))
