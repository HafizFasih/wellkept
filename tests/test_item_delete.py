"""Deleting the user's own skills, agents and commands from the Inventory: preview -> confirm ->
move to wellkept's trash -> undo puts it back byte for byte.

Measured with Claude Code 2.1.356: after the skill folder (with a scripts/ subfolder), the
agent file and the command file moved out, the next chat sent none of them; nothing was recreated;
moving them back was byte-identical and the next chat saw all three again.
"""

import errno
import hashlib
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wellkept import writes
from wellkept.features import inventory, item_delete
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


def tree(p: Path) -> dict:
    """Every file under p (or p itself) -> sha256, plus empty folders: the exact state to restore."""
    if p.is_file():
        return {".": hashlib.sha256(p.read_bytes()).hexdigest()}
    return {
        str(f.relative_to(p)): (
            hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else "dir"
        )
        for f in sorted(p.rglob("*"))
    }


def find(homes, **kw):
    return next(
        i
        for i in inventory.build(homes)["items"]
        if all(i.get(k) == v for k, v in kw.items())
    )


def wsl(homes):
    return next(h for h in homes if h.id == "wsl").config_dir


def add_agent_and_command(homes):
    c = wsl(homes)
    (c / "agents").mkdir(exist_ok=True)
    (c / "agents" / "helper.md").write_text(
        "---\nname: helper\ndescription: Helps.\n---\n\nYou help.\n"
    )
    (c / "commands").mkdir(exist_ok=True)
    (c / "commands" / "hi.md").write_text("---\ndescription: Say hi.\n---\n\nSay hi.\n")


def test_skill_folder_goes_to_trash_and_undo_is_byte_identical(homes, store):
    folder = wsl(homes) / "skills" / "retro"
    (folder / "scripts").mkdir()
    (folder / "scripts" / "x.py").write_bytes(b"print(1)\r\n")
    (folder / "empty").mkdir()
    before = tree(folder)
    it = find(homes, home="wsl", kind="skill", name="retro")
    assert it["can_delete"]
    p = item_delete.preview(homes, it["id"], store)
    assert p["name"] == "retro" and p["files"] == 2 and p["what"] == "retro/"
    assert p["reach"]["scope"] == "user"
    r = item_delete.apply(
        homes, store, p["confirm_id"], [w["code"] for w in p["warnings"]]
    )
    assert not folder.exists()
    assert not any(
        i["name"] == "retro" and i["home"] == "wsl"
        for i in inventory.build(homes)["items"]
    )
    u = item_delete.undo_preview(store, r["trash_id"])
    assert u["name"] == "retro"
    item_delete.undo_apply(store, u["confirm_id"])
    assert tree(folder) == before
    assert not (writes.trash_root() / r["trash_id"]).exists()
    assert (
        find(homes, home="wsl", kind="skill", name="retro")["id"] == it["id"]
    )  # same page again


def test_agent_and_command_files(homes, store):
    add_agent_and_command(homes)
    for kind, name, f in (
        ("agent", "helper", "agents/helper.md"),
        ("command", "hi", "commands/hi.md"),
    ):
        path = wsl(homes) / f
        before = path.read_bytes()
        it = find(homes, home="wsl", kind=kind, name=name)
        p = item_delete.preview(homes, it["id"], store)
        assert p["files"] == 1 and p["what"] == path.name
        r = item_delete.apply(
            homes, store, p["confirm_id"], [w["code"] for w in p["warnings"]]
        )
        assert not path.exists()
        item_delete.undo_apply(
            store, item_delete.undo_preview(store, r["trash_id"])["confirm_id"]
        )
        assert path.read_bytes() == before


def test_only_own_skills_agents_commands_can_be_deleted(homes, store):
    items = inventory.build(homes)["items"]
    for it in items:
        own = it["kind"] in ("skill", "agent", "command") and it["can_edit"]
        assert it["can_delete"] == own, (it["kind"], it["scope"], it["name"])
        if not own:
            with pytest.raises((writes.NotFound, writes.WriteRefused)):
                item_delete.preview(homes, it["id"], store)
    for bad in ("wsl:skill:nope", "/etc/passwd", "../../x", ""):
        with pytest.raises(writes.NotFound):
            item_delete.preview(homes, bad, store)


def test_changed_after_preview_is_refused_and_untouched(homes, store):
    folder = wsl(homes) / "skills" / "retro"
    it = find(homes, home="wsl", kind="skill", name="retro")
    p = item_delete.preview(homes, it["id"], store)
    (folder / "new.md").write_text("Claude added this.\n")
    before = tree(folder)
    with pytest.raises(writes.WriteRefused) as e:
        item_delete.apply(
            homes, store, p["confirm_id"], [w["code"] for w in p["warnings"]]
        )
    assert e.value.code == "changed" and tree(folder) == before


def test_links_inside_a_skill_folder_are_refused(homes, store):
    folder = wsl(homes) / "skills" / "retro"
    (folder / "link").symlink_to(folder / "SKILL.md")
    it = find(homes, home="wsl", kind="skill", name="retro")
    with pytest.raises(writes.WriteRefused) as e:
        item_delete.preview(homes, it["id"], store)
    assert e.value.code == "link"


def test_warnings_need_a_tick(homes, store, monkeypatch):
    monkeypatch.setattr(item_delete, "TESTED_VERSIONS", {"0.0.0"})
    it = find(homes, home="wsl", kind="skill", name="retro")
    p = item_delete.preview(homes, it["id"], store)
    assert [w["code"] for w in p["warnings"]] == ["untested_version"]
    with pytest.raises(writes.WriteRefused) as e:
        item_delete.apply(homes, store, p["confirm_id"], [])
    assert e.value.code == "needs-ack"
    assert (wsl(homes) / "skills" / "retro").exists()


def test_undo_refused_when_the_name_is_taken_again(homes, store):
    folder = wsl(homes) / "skills" / "retro"
    it = find(homes, home="wsl", kind="skill", name="retro")
    p = item_delete.preview(homes, it["id"], store)
    r = item_delete.apply(
        homes, store, p["confirm_id"], [w["code"] for w in p["warnings"]]
    )
    folder.mkdir()
    (folder / "SKILL.md").write_text("---\nname: retro\ndescription: new one\n---\n")
    with pytest.raises(writes.WriteRefused) as e:
        item_delete.undo_preview(store, r["trash_id"])
    assert e.value.code == "exists"
    assert (writes.trash_root() / r["trash_id"]).exists()  # still in the trash


def test_api_delete_and_undo(homes, tmp_path):
    c = TestClient(
        create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db"),
        base_url="http://127.0.0.1:48123",
    )
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    it = find(homes, home="wsl", kind="skill", name="retro")
    body = {"item": it["id"]}
    assert (
        c.post(
            "/api/inventory/delete/preview", json=body, headers={"Origin": h["Origin"]}
        ).status_code
        == 401
    )
    assert (
        c.post(
            "/api/inventory/delete/preview",
            json=body,
            headers={**h, "Origin": "http://evil.example"},
        ).status_code
        == 403
    )
    p = c.post("/api/inventory/delete/preview", json=body, headers=h).json()
    assert str(tmp_path) not in str(p)
    r = c.post(
        "/api/inventory/delete/apply",
        json={
            "confirm_id": p["confirm_id"],
            "acknowledged": [w["code"] for w in p["warnings"]],
        },
        headers=h,
    )
    assert r.status_code == 200 and not (wsl(homes) / "skills" / "retro").exists()
    tid = r.json()["trash_id"]
    u = c.post("/api/inventory/undo/preview", json={"trash_id": tid}, headers=h).json()
    assert (
        c.post(
            "/api/inventory/undo/apply", json={"confirm_id": u["confirm_id"]}, headers=h
        ).status_code
        == 200
    )
    assert (wsl(homes) / "skills" / "retro" / "SKILL.md").exists()
    assert (
        c.post(
            "/api/inventory/undo/preview", json={"trash_id": "../../etc"}, headers=h
        ).status_code
        == 404
    )
    assert (
        c.post(
            "/api/inventory/delete/preview", json={"item": "/etc/passwd"}, headers=h
        ).status_code
        == 404
    )


# --- Files another program holds open (Windows refuses to move or remove those) -----------------


def across_the_border(monkeypatch):
    def rename(a, b):
        raise OSError(errno.EXDEV, "cross-device")

    monkeypatch.setattr(item_delete.os, "rename", rename)


def test_a_locked_file_never_costs_the_rest_of_the_skill(homes, store, monkeypatch):
    """Windows <-> WSL a delete is copy, then remove. Removing can fail halfway on a file that is open;
    the only full copy is then the one in the trash, so it must be put back, not thrown away."""
    it = find(homes, kind="skill", home="wsl", scope="user", can_delete=True)
    src = item_delete._target(homes, it["id"])[2]
    (src / "z-open.txt").write_text("held open")
    before = tree(src)
    p = item_delete.preview(homes, it["id"], store)
    across_the_border(monkeypatch)
    real = shutil.rmtree

    def rmtree(path, *a, **k):
        if Path(path) == src:
            (src / "SKILL.md").unlink()  # gone already when it meets the open file
            raise PermissionError(errno.EACCES, "in use")
        return real(path, *a, **k)

    monkeypatch.setattr(item_delete.shutil, "rmtree", rmtree)
    with pytest.raises(writes.WriteRefused) as e:
        item_delete.apply(homes, store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    assert e.value.code == "in-use"
    assert tree(src) == before
    assert not list(writes.trash_root().glob("*"))


def test_when_it_cant_be_put_back_the_trash_copy_stays(homes, store, monkeypatch):
    it = find(homes, kind="skill", home="wsl", scope="user", can_delete=True)
    src = item_delete._target(homes, it["id"])[2]
    before = tree(src)
    p = item_delete.preview(homes, it["id"], store)
    across_the_border(monkeypatch)
    real, copy2 = shutil.rmtree, shutil.copy2

    def rmtree(path, *a, **k):
        if Path(path) == src:
            (src / "SKILL.md").unlink()
            raise PermissionError(errno.EACCES, "in use")
        return real(path, *a, **k)

    def no_copy_back(a, b, *r, **k):
        if Path(b).is_relative_to(src):
            raise PermissionError(errno.EACCES, "in use")
        return copy2(a, b, *r, **k)

    monkeypatch.setattr(item_delete.shutil, "rmtree", rmtree)
    monkeypatch.setattr(item_delete.shutil, "copy2", no_copy_back)
    with pytest.raises(writes.WriteRefused) as e:
        item_delete.apply(homes, store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    kept = list(writes.trash_root().glob(f"*/{src.name}"))
    assert len(kept) == 1 and tree(kept[0]) == before
    assert str(kept[0]) in str(e.value)  # says where the full copy is


def test_a_file_in_use_is_explained_not_a_server_error(homes, tmp_path, monkeypatch):
    c = TestClient(create_app("tok", 1234, homes=homes, db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:1234")
    hdr = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"}
    it = find(homes, kind="skill", home="wsl", scope="user", can_delete=True)
    p = c.post("/api/inventory/delete/preview", json={"item": it["id"]}, headers=hdr).json()

    def rename(a, b):
        raise PermissionError(errno.EACCES, "Access is denied", r"C:\secret\path")

    monkeypatch.setattr(item_delete.os, "rename", rename)
    r = c.post("/api/inventory/delete/apply", json={"confirm_id": p["confirm_id"], "acknowledged": [w["code"] for w in p["warnings"]]}, headers=hdr)
    assert r.status_code == 409 and r.json()["code"] == "in-use"
    assert "open" in r.json()["detail"] and "secret" not in r.text


def test_a_copy_that_fails_leaves_no_half_copy_behind(homes, store, monkeypatch):
    it = find(homes, kind="skill", home="wsl", scope="user", can_delete=True)
    src = item_delete._target(homes, it["id"])[2]
    before = tree(src)
    p = item_delete.preview(homes, it["id"], store)
    across_the_border(monkeypatch)

    def copytree(a, b, **k):
        Path(b).mkdir()
        raise PermissionError(errno.EACCES, "in use")

    monkeypatch.setattr(item_delete.shutil, "copytree", copytree)
    with pytest.raises(PermissionError):
        item_delete.apply(homes, store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    assert tree(src) == before and not list(writes.trash_root().glob("*"))
