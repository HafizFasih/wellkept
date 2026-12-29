"""Memory delete to trash + undo (measured). Every file here lives in tmp_path."""

import errno
import json
import os
import shutil
import time
from pathlib import Path

import pytest
from conftest import posix
from fastapi.testclient import TestClient

from wellkept import writes
from wellkept.features import memory_delete as md
from wellkept.features import memory_manager
from wellkept.homes import Home
from wellkept.parse.live import Status
from wellkept.server import create_app

FIX = Path(__file__).resolve().parent / "fixtures" / "cc-2.1.355" / "homes"
A = "aaaa1111-0000-4000-8000-000000000001"
C = "cccc3333-0000-4000-8000-000000000003"


@pytest.fixture
def homes(tmp_path, monkeypatch):
    # Nothing in these tests may reach the real home: both HOME and wellkept's folder point into tmp.
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    shutil.copytree(FIX, tmp_path / "homes")
    fs = tmp_path / "fs"
    fs.mkdir()
    w, win = tmp_path / "homes" / "wsl", tmp_path / "homes" / "windows"
    # Newest transcript per home is a 2.1.355 chat from yesterday: tested version, no open chat.
    old, recent = time.time() - 7 * 86400, time.time() - 86400
    for t in (tmp_path / "homes").rglob("*.jsonl"):
        os.utime(t, (old, old))
    for t in (
        w / ".claude/projects/-home-user-projects-wellkept" / f"{A}.jsonl",
        win / ".claude/projects/D--projects-shop" / f"{C}.jsonl",
    ):
        os.utime(t, (recent, recent))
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


def mem_dir(homes, home="wsl", folder="-home-user-projects-wellkept") -> Path:
    h = next(h for h in homes if h.id == home)
    return h.config_dir / "projects" / folder / "memory"


def note_id(homes, file, home="wsl", folder="-home-user-projects-wellkept") -> str:
    built = memory_manager.build(homes)
    f = next(
        f
        for f in built["folders"]
        if f["home"] == home and f["source"].endswith(f"/{folder}/memory")
    )
    return next(
        n["id"] for n in built["notes"] if n["folder"] == f["id"] and n["file"] == file
    )


def snapshot(mem: Path) -> dict:
    return {p.name: p.read_bytes() for p in sorted(mem.iterdir()) if p.is_file()}


def delete(homes, store, file, **kw) -> dict:
    p = md.preview_delete(homes, note_id(homes, file, **kw), store)
    return md.apply_delete(store, p["confirm_id"], [w["code"] for w in p["warnings"]])


def undo(store, trash_id) -> dict:
    p = md.preview_undo(store, trash_id)
    return md.apply_undo(store, p["confirm_id"])


@posix
def test_everything_stays_in_tmp(tmp_path, homes):
    assert str(writes.trash_root()).startswith(str(tmp_path))
    assert str(Path.home()).startswith(str(tmp_path))
    assert all(str(h.config_dir).startswith(str(tmp_path)) for h in homes)


# --- preview ------------------------------------------------------------------------------------


def test_preview_shows_note_and_diff_and_changes_nothing(homes, store):
    mem = mem_dir(homes)
    before = snapshot(mem)
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    assert p["note"]["name"] == "note-b" and p["lines"] == [2] and p["warnings"] == []
    assert "-- [Note B](note-b.md) — synthetic" in p["diff"]
    assert (
        p["confirm_id"] and snapshot(mem) == before and not writes.trash_root().exists()
    )


def test_preview_lists_every_line_for_the_note(homes, store):
    p = md.preview_delete(
        homes, note_id(homes, "profile.md", folder="-mnt-d-projects-shop"), store
    )
    assert p["lines"] == [3, 5]  # listed twice in that MEMORY.md


def test_unknown_or_symlinked_note_is_not_found(homes, store, tmp_path):
    with pytest.raises(md.NotFound):
        md.preview_delete(homes, "wsl:note:000000000000", store)
    (tmp_path / "outside.md").write_text("private")
    (mem_dir(homes) / "link.md").symlink_to(tmp_path / "outside.md")
    ids = [n["id"] for n in memory_manager.build(homes)["notes"]]
    assert not any(
        md.locate(homes, i) and md.locate(homes, i)["file"] == "link.md" for i in ids
    )


def test_symlinked_memory_index_is_refused(homes, store, tmp_path):
    mem = mem_dir(homes)
    (tmp_path / "target.txt").write_text("- [Note B](note-b.md) — secret elsewhere\n")
    (mem / "MEMORY.md").unlink()
    (mem / "MEMORY.md").symlink_to(tmp_path / "target.txt")
    with pytest.raises(writes.WriteRefused):
        md.preview_delete(homes, note_id(homes, "note-b.md"), store)


# --- apply --------------------------------------------------------------------------------------


def test_delete_moves_note_to_trash_and_drops_its_line(homes, store):
    mem = mem_dir(homes)
    before = snapshot(mem)
    r = delete(homes, store, "note-b.md")
    assert not (mem / "note-b.md").exists()
    assert (
        mem / "MEMORY.md"
    ).read_bytes() == b"- [Note A](note-a.md) \xe2\x80\x94 synthetic\n"
    t = writes.trash_root() / r["trash_id"]
    assert (t / "note-b.md").read_bytes() == before["note-b.md"]
    assert (t / "MEMORY.md.before").read_bytes() == before["MEMORY.md"]  # backup first
    if os.name != "nt":
        assert (t.stat().st_mode & 0o777) == 0o700 and (
            (t / "manifest.json").stat().st_mode & 0o777
        ) == 0o600


def test_confirm_id_is_one_time_and_expires(homes, store, monkeypatch):
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    md.apply_delete(store, p["confirm_id"], [])
    with pytest.raises(writes.WriteRefused):
        md.apply_delete(store, p["confirm_id"], [])
    with pytest.raises(writes.WriteRefused):
        md.apply_delete(store, "made-up", [])
    p = md.preview_delete(homes, note_id(homes, "note-a.md"), store)
    real = time.monotonic
    monkeypatch.setattr(time, "monotonic", lambda: real() + writes.CONFIRM_TTL + 1)
    with pytest.raises(writes.WriteRefused, match="expired"):
        md.apply_delete(store, p["confirm_id"], [])


def test_memory_index_changed_between_preview_and_apply(homes, store):
    mem = mem_dir(homes)
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    with open(mem / "MEMORY.md", "ab") as f:
        f.write(b"- [D](d.md) \xe2\x80\x94 written by Claude meanwhile\n")
    with pytest.raises(writes.WriteRefused, match="changed since the preview"):
        md.apply_delete(store, p["confirm_id"], [])
    assert (
        (mem / "note-b.md").exists() and not list(writes.trash_root().glob("*"))
        if writes.trash_root().exists()
        else True
    )
    delete(
        homes, store, "note-b.md"
    )  # preview again, then it works and keeps the new line
    assert (
        b"d.md" in (mem / "MEMORY.md").read_bytes()
        and b"note-b.md" not in (mem / "MEMORY.md").read_bytes()
    )


def test_note_changed_between_preview_and_apply(homes, store):
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    (mem_dir(homes) / "note-b.md").write_text("edited meanwhile")
    with pytest.raises(writes.WriteRefused, match="note changed"):
        md.apply_delete(store, p["confirm_id"], [])


def test_index_changed_in_the_gap_after_the_move(homes, store, monkeypatch):
    mem = mem_dir(homes)
    before = snapshot(mem)
    real = writes.move

    def racing(src, dst):
        how = real(src, dst)
        if "trash" in str(dst):
            with open(mem / "MEMORY.md", "ab") as f:
                f.write(b"- [E](e.md) \xe2\x80\x94 race\n")
        return how

    monkeypatch.setattr(writes, "move", racing)
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    with pytest.raises(writes.WriteRefused, match="put back"):
        md.apply_delete(store, p["confirm_id"], [])
    assert (mem / "note-b.md").read_bytes() == before["note-b.md"]
    assert md.list_trash() == []


def test_orphan_note_without_index_line(homes, store):
    mem = mem_dir(homes, folder="-mnt-d-projects-shop")
    before = snapshot(mem)
    r = delete(homes, store, "orphan.md", folder="-mnt-d-projects-shop")
    assert (
        r["lines_removed"] == 0
        and (mem / "MEMORY.md").read_bytes() == before["MEMORY.md"]
    )
    undo(store, r["trash_id"])
    assert snapshot(mem) == before


# --- warnings that need an extra confirm --------------------------------------------------------


def test_open_chat_warning_needs_extra_confirm(homes, store):
    chat = mem_dir(homes).parent / f"{A}.jsonl"
    os.utime(chat, None)  # changed just now
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    assert [w["code"] for w in p["warnings"]] == ["chat_open"]
    with pytest.raises(writes.WriteRefused, match="Confirm the warnings"):
        md.apply_delete(store, p["confirm_id"], [])
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    md.apply_delete(store, p["confirm_id"], ["chat_open"])
    assert not (mem_dir(homes) / "note-b.md").exists()


def test_chat_older_than_five_minutes_is_not_open(homes, store):
    chat = mem_dir(homes).parent / f"{A}.jsonl"
    t = time.time() - md.OPEN_CHAT_SECONDS - 5
    os.utime(chat, (t, t))
    assert (
        md.preview_delete(homes, note_id(homes, "note-b.md"), store)["warnings"] == []
    )


def test_untested_claude_code_version_needs_extra_confirm(homes, store):
    newer = (
        homes[0].config_dir
        / "projects"
        / "-mnt-d-projects-shop"
        / "99999999-0000-4000-8000-000000000000.jsonl"
    )
    newer.write_text(
        '{"type":"user","version":"2.9.0","message":{"role":"user","content":"x"}}\n'
    )
    t = time.time() - 3600
    os.utime(newer, (t, t))
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    assert [w["code"] for w in p["warnings"]] == ["untested_version"] and "2.9.0" in p[
        "warnings"
    ][0]["text"]
    with pytest.raises(writes.WriteRefused):
        md.apply_delete(store, p["confirm_id"], ["chat_open"])


# --- undo ---------------------------------------------------------------------------------------


def test_undo_is_byte_identical_when_index_unchanged(homes, store):
    mem = mem_dir(homes)
    before = snapshot(mem)
    r = delete(homes, store, "note-b.md")
    p = md.preview_undo(store, r["trash_id"])
    assert p["exact"] and p["diff"] and p["diff"][-1].startswith("+- [Note B]")
    md.apply_undo(store, p["confirm_id"])
    assert snapshot(mem) == before and md.list_trash() == []


def test_undo_after_claude_added_a_line_goes_back_to_its_old_spot(homes, store):
    mem = mem_dir(homes)
    r = delete(homes, store, "note-a.md")  # first line
    with open(mem / "MEMORY.md", "ab") as f:
        f.write(b"- [New](new.md) \xe2\x80\x94 added later\n")
    p = md.preview_undo(store, r["trash_id"])
    assert not p["exact"] and p["placed"] == ["top"]
    md.apply_undo(store, p["confirm_id"])
    assert (mem / "MEMORY.md").read_bytes().splitlines() == [
        b"- [Note A](note-a.md) \xe2\x80\x94 synthetic",
        b"- [Note B](note-b.md) \xe2\x80\x94 synthetic",
        b"- [New](new.md) \xe2\x80\x94 added later",
    ]
    assert (mem / "note-a.md").exists()


def test_undo_puts_line_after_its_old_neighbour(homes, store):
    mem = mem_dir(homes)
    (mem / "MEMORY.md").write_bytes(
        b"- [Note A](note-a.md) - a\n- [Note B](note-b.md) - b\n- [Z](z.md) - z\n"
    )
    r = delete(homes, store, "note-b.md")
    (mem / "MEMORY.md").write_bytes(
        b"- [Top](top.md) - new\n- [Note A](note-a.md) - a\n- [Z](z.md) - z\n"
    )
    p = md.preview_undo(store, r["trash_id"])
    assert p["placed"] == ["old spot"]
    md.apply_undo(store, p["confirm_id"])
    assert (
        (mem / "MEMORY.md").read_bytes()
        == b"- [Top](top.md) - new\n- [Note A](note-a.md) - a\n- [Note B](note-b.md) - b\n- [Z](z.md) - z\n"
    )


def test_undo_goes_to_the_end_when_its_neighbour_is_gone(homes, store):
    mem = mem_dir(homes)
    r = delete(homes, store, "note-b.md")
    (mem / "MEMORY.md").write_bytes(
        b"- [Other](other.md) - rewritten index"
    )  # no final newline
    p = md.preview_undo(store, r["trash_id"])
    assert p["placed"] == ["end"]
    md.apply_undo(store, p["confirm_id"])
    assert (
        (mem / "MEMORY.md").read_bytes()
        == b"- [Other](other.md) - rewritten index\n- [Note B](note-b.md) \xe2\x80\x94 synthetic\n"
    )


def test_undo_does_not_duplicate_a_line_that_is_back(homes, store):
    mem = mem_dir(homes)
    r = delete(homes, store, "note-b.md")
    with open(mem / "MEMORY.md", "ab") as f:
        f.write("- [Note B](note-b.md) — synthetic\n".encode())
    p = md.preview_undo(store, r["trash_id"])
    assert p["placed"] == ["already there"]
    md.apply_undo(store, p["confirm_id"])
    assert (mem / "MEMORY.md").read_bytes().count(b"note-b.md") == 1 and (
        mem / "note-b.md"
    ).exists()


def test_undo_recreates_a_deleted_index(homes, store):
    mem = mem_dir(homes)
    r = delete(homes, store, "note-b.md")
    (mem / "MEMORY.md").unlink()
    undo(store, r["trash_id"])
    assert (
        mem / "MEMORY.md"
    ).read_bytes() == "- [Note B](note-b.md) — synthetic\n".encode()


def test_undo_refused_when_name_taken_or_trash_copy_changed(homes, store):
    mem = mem_dir(homes)
    r = delete(homes, store, "note-b.md")
    (mem / "note-b.md").write_text("a new note with the same name")
    with pytest.raises(writes.WriteRefused, match="exists again"):
        md.preview_undo(store, r["trash_id"])
    (mem / "note-b.md").unlink()
    (writes.trash_root() / r["trash_id"] / "note-b.md").write_text("tampered")
    with pytest.raises(writes.WriteRefused, match="trash changed"):
        md.preview_undo(store, r["trash_id"])


def test_undo_refused_when_index_changes_after_undo_preview(homes, store):
    mem = mem_dir(homes)
    r = delete(homes, store, "note-b.md")
    p = md.preview_undo(store, r["trash_id"])
    with open(mem / "MEMORY.md", "ab") as f:
        f.write(b"- [Late](late.md) - x\n")
    with pytest.raises(writes.WriteRefused, match="since the undo preview"):
        md.apply_undo(store, p["confirm_id"])
    assert not (mem / "note-b.md").exists() and len(md.list_trash()) == 1


def test_bad_trash_ids_are_not_found(homes, store):
    for bad in [
        "../../etc",
        "",
        "20261222-203556-5ea47f/../x",
        "20261222-203556-zzzzzz",
    ]:
        with pytest.raises(md.NotFound):
            md.preview_undo(store, bad)


# --- bytes: edge cases ----------------------------------------------------------------------

BYTE_CASES = {
    "BOM + CRLF, first line": (
        b"\xef\xbb\xbf- [Note A](note-a.md) - a\r\n- [Note B](note-b.md) - b\r\n- [Z](z.md) - z",
        "note-a.md",
    ),
    "BOM + CRLF, last line, no final newline": (
        b"\xef\xbb\xbf- [Z](z.md) - z\r\n- [Note A](note-a.md) - a\r\n- [Note B](note-b.md) - b",
        "note-b.md",
    ),
    "heading + two lines for one note": (
        b"# Memory Index\n\n- [Note B](note-b.md) - b\n- [Note A](note-a.md) - a\n- [B again](./note-b.md) - dup\n",
        "note-b.md",
    ),
}


@pytest.mark.parametrize("case", list(BYTE_CASES))
def test_byte_exact_round_trip(homes, store, case):
    content, file = BYTE_CASES[case]
    mem = mem_dir(homes)
    (mem / "MEMORY.md").write_bytes(content)
    before = snapshot(mem)
    r = delete(homes, store, file)
    after = (mem / "MEMORY.md").read_bytes()
    assert (
        after.startswith(md.BOM) == content.startswith(md.BOM)
        and file.encode() not in after
    )
    undo(store, r["trash_id"])
    assert snapshot(mem) == before


def test_windows_home_note_with_bom_index(homes, store):
    mem = mem_dir(homes, home="windows", folder="D--projects-shop")
    before = snapshot(mem)
    r = delete(homes, store, "profile.md", home="windows", folder="D--projects-shop")
    assert (mem / "MEMORY.md").read_bytes() == md.BOM
    undo(store, r["trash_id"])
    assert snapshot(mem) == before


# --- across filesystems -------------------------------------------------------------------------


def test_cross_filesystem_copy_fallback(homes, store, monkeypatch):
    def no_rename(src, dst):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(os, "rename", no_rename)
    mem = mem_dir(homes)
    before = snapshot(mem)
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    md.apply_delete(store, p["confirm_id"], [])
    m = writes.read_manifest(next(writes.trash_root().iterdir()))
    assert m["move"] == "copy" and not (mem / "note-b.md").exists()
    undo(store, m["id"])
    assert snapshot(mem) == before


def test_failed_copy_check_keeps_the_original(homes, store, monkeypatch):
    monkeypatch.setattr(
        os, "rename", lambda s, d: (_ for _ in ()).throw(OSError(errno.EXDEV, "x"))
    )
    monkeypatch.setattr(shutil, "copy2", lambda s, d: Path(d).write_bytes(b"corrupted"))
    mem = mem_dir(homes)
    before = snapshot(mem)
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    with pytest.raises(writes.WriteRefused, match="Copy check failed"):
        md.apply_delete(store, p["confirm_id"], [])
    assert snapshot(mem) == before and md.list_trash() == []


# --- trash list + API ---------------------------------------------------------------------------


def test_trash_list_newest_first_without_paths(homes, store, tmp_path):
    delete(homes, store, "note-b.md")
    delete(homes, store, "note-a.md")  # same second: order comes from the exact delete time
    t = md.list_trash()
    assert [x["name"] for x in t] == ["note-a", "note-b"]
    assert str(tmp_path) not in str(t) and "mem" not in t[0]


def test_api_delete_and_undo(homes, tmp_path):
    app = create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db")
    c = TestClient(app, base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    nid = note_id(homes, "note-b.md")
    assert (
        c.post(
            "/api/memory/delete/preview",
            json={"note": nid},
            headers={"Origin": h["Origin"]},
        ).status_code
        == 401
    )
    assert (
        c.post(
            "/api/memory/delete/preview",
            json={"note": nid},
            headers={"X-Wellkept-Token": "tok", "Origin": "http://evil.example"},
        ).status_code
        == 403
    )
    p = c.post("/api/memory/delete/preview", json={"note": nid}, headers=h).json()
    assert str(tmp_path) not in str(p)
    r = c.post(
        "/api/memory/delete/apply",
        json={"confirm_id": p["confirm_id"], "acknowledged": []},
        headers=h,
    )
    assert r.status_code == 200
    again = c.post(
        "/api/memory/delete/apply",
        json={"confirm_id": p["confirm_id"], "acknowledged": []},
        headers=h,
    )
    assert again.status_code == 409 and again.json()["code"] == "stale"
    trash = c.get("/api/memory/trash", headers=h).json()["items"]
    assert [x["name"] for x in trash] == ["note-b"] and str(tmp_path) not in str(trash)
    u = c.post(
        "/api/memory/undo/preview", json={"trash_id": trash[0]["id"]}, headers=h
    ).json()
    assert (
        c.post(
            "/api/memory/undo/apply", json={"confirm_id": u["confirm_id"]}, headers=h
        ).status_code
        == 200
    )
    assert (
        c.post(
            "/api/memory/delete/preview",
            json={"note": "wsl:note:000000000000"},
            headers=h,
        ).status_code
        == 404
    )
    assert (
        c.post(
            "/api/memory/undo/preview", json={"trash_id": "../x"}, headers=h
        ).status_code
        == 404
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_trash_copy_is_private_and_undo_restores_the_mode(homes, store):
    mem = mem_dir(homes)
    os.chmod(mem / "note-b.md", 0o644)
    r = delete(homes, store, "note-b.md")
    assert ((writes.trash_root() / r["trash_id"] / "note-b.md").stat().st_mode & 0o777) == 0o600
    undo(store, r["trash_id"])
    assert ((mem / "note-b.md").stat().st_mode & 0o777) == 0o644


# --- review fixes: failures part-way must never lose the note --------------------------------------

def test_chmod_failure_after_the_move_keeps_the_note(homes, store, monkeypatch):
    mem = mem_dir(homes)
    before = snapshot(mem)
    real = os.chmod

    def picky(path, mode, *a, **kw):
        if "trash" in str(path):
            raise PermissionError(errno.EPERM, "chmod refused")
        return real(path, mode, *a, **kw)

    monkeypatch.setattr(os, "chmod", picky)
    r = delete(homes, store, "note-b.md")  # chmod is best effort: the delete still completes
    assert (writes.trash_root() / r["trash_id"] / "note-b.md").read_bytes() == before["note-b.md"]
    undo(store, r["trash_id"])
    assert snapshot(mem) == before


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_put_back_after_race_keeps_the_note_mode(homes, store, monkeypatch):
    mem = mem_dir(homes)
    os.chmod(mem / "note-b.md", 0o644)
    real = writes.move

    def racing(src, dst):
        how = real(src, dst)
        if "trash" in str(dst):
            with open(mem / "MEMORY.md", "ab") as f:
                f.write(b"- [E](e.md) - race\n")
        return how

    monkeypatch.setattr(writes, "move", racing)
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    with pytest.raises(writes.WriteRefused):
        md.apply_delete(store, p["confirm_id"], [])
    assert ((mem / "note-b.md").stat().st_mode & 0o777) == 0o644


def test_index_rewrite_failure_puts_the_note_back(homes, store, monkeypatch):
    mem = mem_dir(homes)
    before = snapshot(mem)

    def locked(path, data, mode=None, was=None):
        raise PermissionError(errno.EACCES, "file is locked")

    monkeypatch.setattr(writes, "atomic_write", locked)
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    with pytest.raises(writes.WriteRefused, match="put back"):
        md.apply_delete(store, p["confirm_id"], [])
    assert snapshot(mem) == before and md.list_trash() == []


def test_server_bugs_are_not_reported_as_not_found(homes, tmp_path, monkeypatch):
    app = create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db")
    c = TestClient(app, base_url="http://127.0.0.1:48123", raise_server_exceptions=False)
    monkeypatch.setattr(md, "list_trash", lambda: {}["deleted_at"])  # a KeyError deep inside
    r = c.get("/api/memory/trash", headers={"X-Wellkept-Token": "tok"})
    assert r.status_code == 500 and "deleted_at" not in r.text


def test_api_show_note_in_folder(homes, tmp_path, monkeypatch):
    # "Show in folder": the page names a note by id; the server finds its file and opens the
    # file manager there. Never a path from the client, never an unknown id.
    from wellkept import reveal

    opened = []
    monkeypatch.setattr(reveal, "launch", lambda path: opened.append(path) or "test")
    app = create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db")
    c = TestClient(app, base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    nid = note_id(homes, "note-b.md")
    assert c.post("/api/memory/reveal", json={"note": nid}, headers={"Origin": h["Origin"]}).status_code == 401
    assert c.post("/api/memory/reveal", json={"note": nid}, headers={**h, "Origin": "http://evil.example"}).status_code == 403
    assert opened == []
    r = c.post("/api/memory/reveal", json={"note": nid}, headers=h)
    assert r.status_code == 200 and str(tmp_path) not in r.text
    assert len(opened) == 1 and opened[0].name == "note-b.md" and opened[0].is_file()
    assert c.post("/api/memory/reveal", json={"note": "wsl:note:nope"}, headers=h).status_code == 404
    assert c.post("/api/memory/reveal", json={"note": "/etc/passwd"}, headers=h).status_code == 404
    assert len(opened) == 1


def test_home_version_works_out_only_the_newest_chats_real_path(homes, monkeypatch, tmp_path):
    """From Windows each real path in WSL takes ~15 ms, and only the newest chat is read."""
    import os

    h = homes[0]
    for i, v in enumerate(("2.1.1", "2.1.2", "2.1.3")):
        f = h.config_dir / "projects" / f"-p{i}" / "c.jsonl"
        f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"version": v}, separators=(",", ":")) + "\n")
        os.utime(f, (4e9 + i, 4e9 + i))
    outside = tmp_path / "outside.jsonl"
    outside.write_text('{"version":"9.9.9"}\n')
    os.utime(outside, (5e9, 5e9))
    (h.config_dir / "projects" / "-p0" / "link.jsonl").symlink_to(outside)  # never followed
    seen, real = [], Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, *a, **k: seen.append(self.name) or real(self, *a, **k))
    assert md.home_version(h) == "2.1.3"
    assert len([n for n in seen if n.endswith(".jsonl")]) == 1


def test_home_version_is_found_before_a_long_last_line(homes):
    import os

    f = homes[0].config_dir / "projects" / "-long" / "c.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text('{"version":"2.1.7"}\n{"text":"' + "x" * 100_000 + '"}\n')
    os.utime(f, (4e9, 4e9))
    assert md.home_version(homes[0]) == "2.1.7"


def test_undo_with_a_locked_index_puts_everything_back_and_works_the_second_time(homes, store, monkeypatch):
    """Found in review: the note was back, its line wasn't, and "try again" could never work."""
    mem = mem_dir(homes)
    before = snapshot(mem)
    r = delete(homes, store, "note-b.md")
    deleted = snapshot(mem)
    real = writes.atomic_write

    def locked(path, data, mode=None, was=None):
        if path.name == "MEMORY.md":
            raise PermissionError("open in another program")
        real(path, data)

    monkeypatch.setattr(writes, "atomic_write", locked)
    with pytest.raises((PermissionError, writes.WriteRefused)):
        undo(store, r["trash_id"])
    assert snapshot(mem) == deleted
    monkeypatch.setattr(writes, "atomic_write", real)
    undo(store, r["trash_id"])
    assert snapshot(mem) == before


@pytest.mark.parametrize(("version", "warned"), [("2.1.355", False), ("2.1.358", False), ("2.1.359", True)])
def test_only_an_untested_version_asks_for_a_tick(homes, store, version, warned):
    t = homes[0].config_dir / "projects/-home-user-projects-wellkept" / f"{A}.jsonl"
    when = t.stat().st_mtime
    t.write_text(t.read_text().replace("2.1.355", version))
    os.utime(t, (when, when))
    p = md.preview_delete(homes, note_id(homes, "note-b.md"), store)
    assert [w["code"] for w in p["warnings"]] == (["untested_version"] if warned else [])


def test_a_chat_that_just_ended_is_no_warning(homes, store):
    chat = mem_dir(homes).parent / f"{A}.jsonl"
    os.utime(chat, None)  # changed just now
    codes = lambda run: [w["code"] for w in md.preview_delete(homes, note_id(homes, "note-b.md"), store, run)["warnings"]]
    assert codes(lambda h: ([], True)) == []
    assert codes(lambda h: ([], False)) == ["chat_open"]  # wellkept couldn't check
    os.utime(chat, (time.time() - 9e4,) * 2)
    assert codes(lambda h: ([Status(1, session_id=A, cwd="/elsewhere")], True)) == ["chat_open"]


# --- the confirm window shows every change


@pytest.mark.parametrize(
    "old,new,said",
    [
        (b"---\nname: x\n---\nbody\n", b"name: x\nbody\n", ["----", "----"]),
        (b"a\n-- old\nb\n", b"a\n++ new\nb\n", ["--- old", "+++ new"]),
    ],
)
def test_a_changed_line_that_looks_like_a_diffs_own_header_is_shown(old, new, said):
    assert [ln for ln in md.diff(old, new) if ln[0] in "+-"] == said


@pytest.mark.parametrize(
    "old,new,said",
    [
        (b"a\nb", b"a\nb\n", "Only the line break at the end of the file changes."),
        (b"a\r\nb\r\n", b"a\nb\n", "Only line endings change (Windows or Linux style)."),
        (b"a\nb\r\nc\n", b"a\nb\nX\n", "Line endings change too (Windows or Linux style)."),
    ],
)
def test_a_change_you_cant_see_is_said_in_words(old, new, said):
    assert md.diff(old, new)[-1] == f"@@ {said} @@"


@pytest.mark.parametrize("old,new", [(b"a\n", b"a\n"), (None, b"a\n"), (b"a\n", b"b\n"), (b"a\r\n", b"a\r\nb\r\n"), (b"a", b"a\nb\n")])
def test_nothing_is_said_about_line_endings_when_they_stay(old, new):
    assert not [ln for ln in md.diff(old, new) if "line" in ln]
