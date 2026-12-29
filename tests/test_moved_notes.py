"""A project that moved to the other side. Its notes are copied there; the originals stay."""

import json
import shutil

import pytest
from conftest import posix

from test_repo_memory import git, nobody, note, running, tree
from test_sync import KEY, Two
from wellkept import writes, wsl
from wellkept.features import global_edit, moved, moved_notes, trash
from wellkept.parse.memory import encode

OLD, NEW = "D:\\projects\\bits\\shop", "/home/user/projects/bits/shop"
LINE = b"- [Pay](pay.md) \xe2\x80\x94 Stripe\n"


class Moved(Two):
    """Windows Claude Code knew D:\\projects\\bits\\shop. The folder is in WSL now, beside one WSL knows."""

    def __init__(self, tmp):
        super().__init__(tmp)
        self.store = writes.ConfirmStore()
        (self.tmp / "mnt/d/projects").mkdir(parents=True)
        self.folder(self.lin, NEW)
        self.folder(self.lin, "/home/user/projects/blog")
        self.knows(self.win, OLD)
        self.knows(self.lin, "/home/user/projects/blog")
        self.src = self.notes(self.win, OLD, {"pay.md": note("pay"), "ship.md": note("ship")}, b"# Memory Index\n\n" + LINE + b"- [Ship](ship.md) - Fridays\n")
        self.mem = self.at(self.lin, NEW)

    def folder(self, h, p):
        h.local(p).mkdir(parents=True, exist_ok=True)

    def knows(self, h, *paths):
        h.claude_json.write_text(json.dumps({"projects": {p.replace("\\", "/"): {} for p in paths}}))

    def at(self, h, project):
        return h.config_dir / "projects" / encode(project) / "memory"

    def notes(self, h, project, files, index=None):
        mem = self.at(h, project)
        mem.mkdir(parents=True, exist_ok=True)
        for n, b in {**files, **({"MEMORY.md": index} if index else {})}.items():
            (mem / n).parent.mkdir(parents=True, exist_ok=True)
            (mem / n).write_bytes(b)
        return mem

    def list(self):
        return moved_notes.listing(self.homes, self.db)

    def copies(self):
        return [r for r in self.list() if r["to"]]

    def look(self, chats=nobody, row=0):
        return moved_notes.preview(self.homes, self.db, self.copies()[row]["id"], self.store, chats)

    def go(self, chats=nobody):
        p = self.look()
        return moved_notes.apply(self.homes, self.db, self.store, p["confirm_id"], [w["code"] for w in p["warnings"]], chats)["undo_id"]

    def undo(self, uid):
        p = global_edit.undo_preview(self.homes, uid, self.store)
        global_edit.undo_apply(self.homes, self.store, p["confirm_id"])
        return p

    def reconnect(self):
        [r] = [r for r in self.list() if not r["to"]]
        p = moved.preview(self.homes, self.db, r["id"], self.store, nobody)
        return moved.apply(self.homes, self.db, self.store, p["confirm_id"], [w["code"] for w in p["warnings"]], nobody)["undo_id"]

    def disconnect(self, uid):
        p = moved.undo_preview(self.homes, self.store, uid, nobody)
        moved.undo_apply(self.homes, self.store, p["confirm_id"], [], nobody)

    def names(self):
        return sorted(p.name for p in self.mem.glob("*"))


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    return Moved(tmp_path)


def refused(m, code, do=None):
    before = tree(m.tmp)
    with pytest.raises(writes.WriteRefused) as e:
        (do or m.go)()
    assert e.value.code == code, e.value
    assert tree(m.tmp) == before


# --- finding them -------------------------------------------------------------------------------


def test_a_project_that_moved_to_wsl(m):
    [r] = m.list()
    assert {k: r[k] for k in ("home", "to", "old", "new", "notes", "chats")} == {"home": "windows", "to": "wsl", "old": OLD, "new": NEW, "notes": 2, "chats": 0}


def test_a_project_that_moved_to_windows(m):
    shutil.rmtree(m.src.parent)
    (m.tmp / "mnt/d/projects/web/blog").mkdir(parents=True)
    (m.tmp / "mnt/d/projects/web/api").mkdir()
    shutil.rmtree(m.lin.local("/home/user/projects/blog"))
    m.knows(m.win, "D:\\projects\\web\\api")
    m.notes(m.lin, "/home/user/projects/blog", {"a.md": note("a")}, b"- [A](a.md) - a\n")
    [r] = m.list()
    assert (r["home"], r["to"], r["new"]) == ("wsl", "windows", "D:\\projects\\web\\blog")
    uid = m.go()
    mem = m.at(m.win, "D:\\projects\\web\\blog")
    assert (mem / "a.md").read_bytes() == note("a") and b"(a.md)" in (mem / "MEMORY.md").read_bytes()
    m.undo(uid)
    assert not mem.exists()


def test_a_folder_that_is_still_there_has_not_moved(m):
    m.folder(m.win, OLD)
    (m.win.local(OLD) / "x").write_text("x")
    assert m.list() == []


def test_a_move_inside_one_home_wins(m):
    (m.tmp / "mnt/d/code/bits/shop").mkdir(parents=True)
    (m.tmp / "mnt/d/code/blog").mkdir()
    m.knows(m.win, OLD, "D:\\code\\blog")
    [r] = m.list()
    assert r["to"] is None and r["new"] == "D:\\code\\bits\\shop"


def test_two_folders_that_fit_equally_well_and_one_copy_settles_it(m):
    m.folder(m.lin, "/home/user/work/projects/bits/shop")
    m.folder(m.lin, "/home/user/work/x")
    m.knows(m.lin, "/home/user/projects/blog", "/home/user/work/x")
    assert sorted(r["new"] for r in m.list()) == [NEW, "/home/user/work/projects/bits/shop"]
    m.go()
    assert m.list() == []


def test_nothing_without_notes_or_with_one_home(m):
    assert moved_notes.listing([m.win], m.db) == []
    for f in ("pay.md", "ship.md"):
        (m.src / f).unlink()
    assert m.list() == []


# --- the copy -----------------------------------------------------------------------------------


def test_the_preview_changes_nothing_and_asks_whether_it_is_the_same_project(m):
    (m.src / "pay.md").write_bytes(note("pay", text="See D:\\projects\\bits\\shop\\pay.ts and " + KEY))
    before = tree(m.tmp)
    p = m.look()
    assert tree(m.tmp) == before
    assert (p["old"], p["new"], p["to"], p["joined"]) == (OLD, NEW, "wsl", False)
    assert [(f["name"], f["what"]) for f in p["files"]] == [("pay.md", "new"), ("ship.md", "new"), ("MEMORY.md", "new")]
    assert "match" in [w["code"] for w in p["warnings"]] and KEY not in json.dumps(p)
    assert any(n.startswith("pay.md names D:\\projects\\bits\\shop") and n.endswith("leads nowhere on WSL.") for n in p["notes"])
    with pytest.raises(writes.WriteRefused) as e:
        moved_notes.apply(m.homes, m.db, m.store, p["confirm_id"], [], nobody)
    assert e.value.code == "needs-ack" and tree(m.tmp) == before


def test_the_first_notes_there_the_originals_stay_and_undo_is_exact(m):
    before, src = tree(m.tmp), tree(m.src)
    uid = m.go()
    assert tree(m.src) == src
    assert (m.mem / "pay.md").read_bytes() == note("pay") and m.names() == ["MEMORY.md", "pay.md", "ship.md"]
    assert LINE in (m.mem / "MEMORY.md").read_bytes()
    [t] = trash.listing(m.homes, m.db)
    assert (t["kind"], t["title"], t["home"], t["undo"]) == ("copy", "shop", "wsl", "edit")
    m.undo(uid)
    assert tree(m.tmp) == before


def test_notes_that_are_there_already_stay_as_they_are(m):
    m.notes(m.lin, NEW, {"own.md": note("own")}, b"# Mine\n- [Own](own.md) - o\n")
    before = tree(m.tmp)
    uid = m.go()
    index = (m.mem / "MEMORY.md").read_bytes()
    assert index.startswith(b"# Mine\n- [Own](own.md) - o\n") and LINE in index and b"# Memory Index" not in index
    m.undo(uid)
    assert tree(m.tmp) == before


def test_a_taken_name_keeps_both_notes_and_both_lines(m):
    m.notes(m.lin, NEW, {"pay.md": note("pay", text="PayPal")}, b"- [Pay](pay.md) - PayPal\n")
    before = tree(m.tmp)
    p = m.look()
    assert "pay-2.md" in [f["name"] for f in p["files"]] and p["joined"]
    uid = m.go()
    index = (m.mem / "MEMORY.md").read_bytes()
    assert b"- [Pay](pay.md) - PayPal\n" in index and b"[Pay](pay-2.md)" in index
    assert b"PayPal" in (m.mem / "pay.md").read_bytes() and (m.mem / "pay-2.md").read_bytes() == note("pay")
    assert m.list() == []
    m.undo(uid)
    assert tree(m.tmp) == before


def test_the_same_text_is_not_doubled(m):
    m.notes(m.lin, NEW, {"pay.md": note("pay").replace(b"\n", b"\r\n")}, LINE)
    assert m.list()[0]["notes"] == 1
    m.go()
    assert m.names() == ["MEMORY.md", "pay.md", "ship.md"] and (m.mem / "MEMORY.md").read_bytes().count(b"pay.md") == 1


def test_notes_that_live_in_the_repo(m):
    repo = m.lin.local(NEW)
    (repo / ".claude/memory").mkdir(parents=True)
    (repo / ".claude/settings.local.json").write_text(json.dumps({"autoMemoryDirectory": f"{NEW}/.claude/memory"}))
    uid = m.go()
    assert (repo / ".claude/memory/pay.md").exists() and not m.mem.exists()
    m.undo(uid)
    assert not list((repo / ".claude/memory").iterdir())
    shutil.rmtree(repo / ".claude/memory")
    refused(m, "branch")


def test_a_note_named_after_keys_is_left_out_by_name(m):
    (m.src / "secret-rules.md").write_bytes(note("s"))
    p = m.look()
    assert p["left_out"] == ["secret-rules.md"] and "secret-rules.md" not in [f["name"] for f in p["files"]]
    m.go()
    assert m.list() == []  # nothing left that wellkept can copy


# --- refused ------------------------------------------------------------------------------------


@pytest.mark.parametrize("home, cwd", [("windows", "D:/projects/bits/shop"), ("wsl", NEW), ("wsl", NEW + "/api")])
def test_a_chat_open_on_either_side(m, home, cwd):
    p = m.look()
    refused(m, "chat-open", lambda: m.look(running(home, cwd)))
    refused(m, "chat-open", lambda: moved_notes.apply(m.homes, m.db, m.store, p["confirm_id"], [w["code"] for w in p["warnings"]], running(home, cwd)))


def test_a_link(m, tmp_path):
    m.mem.parent.mkdir(parents=True)
    (tmp_path / "else").mkdir()
    m.mem.symlink_to(tmp_path / "else")
    refused(m, "symlink")


def test_memory_switched_off(m):
    m.settings(m.lin, autoMemoryEnabled=False)
    refused(m, "memory-off")


@pytest.mark.parametrize("change", ["source", "target", "index"])
def test_something_changed_since_the_preview(m, change):
    m.notes(m.lin, NEW, {}, b"- [Own](own.md) - o\n")
    p = m.look()
    if change == "source":
        (m.src / "pay.md").write_bytes(b"other")
    elif change == "target":
        (m.mem / "pay.md").write_bytes(b"other")
    else:
        (m.mem / "MEMORY.md").write_bytes(b"new\n")
    refused(m, "changed", lambda: moved_notes.apply(m.homes, m.db, m.store, p["confirm_id"], [w["code"] for w in p["warnings"]], nobody))


def test_a_stopped_ubuntu_is_not_touched(m, monkeypatch):
    p, rid = m.look(), m.copies()[0]["id"]
    inside = str(m.lin.root)

    def check(path):
        if str(path).startswith(inside):
            raise wsl.Stopped("Ubuntu")

    monkeypatch.setattr(wsl, "check", check)
    assert m.copies() == []
    for do in (lambda: moved_notes.preview(m.homes, m.db, rid, m.store, nobody), lambda: moved_notes.apply(m.homes, m.db, m.store, p["confirm_id"], ["match", "untested_version"], nobody)):
        with pytest.raises(wsl.Stopped):
            do()


def test_an_unknown_id(m):
    with pytest.raises(writes.NotFound):
        moved_notes.preview(m.homes, m.db, "windows:notes:000000000000", m.store, nobody)


# --- undo ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("had", [None, b"- [Own](own.md) - o\n"])
def test_undo_keeps_the_lines_claude_added_since(m, had):
    m.notes(m.lin, NEW, {}, had) if had else None
    uid = m.go()
    index = m.mem / "MEMORY.md"
    index.write_bytes(index.read_bytes() + b"- [New](new.md) - n\n")
    (m.mem / "new.md").write_bytes(note("new"))
    m.undo(uid)
    assert index.read_bytes() == (had or b"") + b"- [New](new.md) - n\n" and m.names() == ["MEMORY.md", "new.md"]


def test_undo_takes_out_a_line_claude_reworded(m):
    m.notes(m.lin, NEW, {}, b"- [Own](own.md) - o\n")
    uid = m.go()
    index = m.mem / "MEMORY.md"
    index.write_bytes(index.read_bytes().replace(b"Fridays", b"on Fridays, never Mondays"))
    m.undo(uid)
    assert index.read_bytes() == b"- [Own](own.md) - o\n"


def test_undo_when_a_copied_note_was_edited(m):
    uid = m.go()
    (m.mem / "pay.md").write_bytes(b"better")
    refused(m, "changed", lambda: m.undo(uid))


@pytest.fixture
def both(m):
    """Moved twice: WSL Claude Code knew the folder under /mnt/d, too."""
    m.knows(m.lin, "/home/user/projects/blog", "/mnt/d/projects/bits/shop")
    m.notes(m.lin, "/mnt/d/projects/bits/shop", {"early.md": note("early")}, b"- [Early](early.md) - e\n")
    return m


ALL = ["MEMORY.md", "early.md", "pay.md", "ship.md"]


@pytest.mark.parametrize("own", [False, True])
@pytest.mark.parametrize("order", ["reconnect, copy", "copy, reconnect"])
@pytest.mark.parametrize("first", ["reconnect", "copy"])
def test_with_a_reconnect_in_any_order_and_undone_in_any_order(both, own, order, first):
    m = both
    if own:
        m.notes(m.lin, NEW, {"own.md": note("own")}, b"- [Own](own.md) - o\n")
    before = tree(m.tmp)
    assert sorted(str(r["to"]) for r in m.list()) == ["None", "wsl"]
    ids = {}
    for step in order.split(", "):
        ids[step] = m.reconnect() if step == "reconnect" else m.go()
    assert m.names() == sorted([*ALL, *(["own.md"] if own else [])]) and m.list() == []
    index = (m.mem / "MEMORY.md").read_text()
    assert all(f"({n})" in index for n in m.names() if n != "MEMORY.md")
    undo = {"reconnect": m.disconnect, "copy": m.undo}
    undo[first](ids[first])
    second = "copy" if first == "reconnect" else "reconnect"
    undo[second](ids[second])
    assert tree(m.tmp) == before


# --- the row ------------------------------------------------------------------------------------


def test_the_row_goes_and_comes_back_only_for_what_is_new(m):
    uid = m.go()
    assert m.list() == []
    (m.mem / "ship.md").unlink()  # deleted there on purpose: not offered again
    index = m.mem / "MEMORY.md"
    index.write_bytes(LINE)
    assert m.list() == []
    (m.src / "tax.md").write_bytes(note("tax"))
    (m.src / "MEMORY.md").write_bytes((m.src / "MEMORY.md").read_bytes() + b"- [Tax](tax.md) - t\n")
    [r] = m.list()
    assert r["notes"] == 1
    assert [f["name"] for f in m.look()["files"]] == ["tax.md", "MEMORY.md"]
    m.go()
    assert index.read_bytes() == LINE + b"- [Tax](tax.md) - t\n" and not (m.mem / "ship.md").exists()
    (m.src / "pay.md").write_bytes(note("pay", text="Stripe and Wise"))
    assert m.list()[0]["notes"] == 1
    assert uid


def test_after_undo_the_row_is_back(m):
    m.undo(m.go())
    assert m.list()[0]["notes"] == 2


def test_the_api_end_to_end(m):
    before = tree(m.tmp)
    c = m.client()
    [r] = c.get("/api/memory", params={"fresh": True}).json()["moved"]
    p = c.post("/api/moved/notes/preview", json={"id": r["id"]}).json()
    done = c.post("/api/moved/notes/apply", json={"confirm_id": p["confirm_id"], "acknowledged": [w["code"] for w in p["warnings"]]})
    assert done.status_code == 200 and done.json()["notes"] == 2
    got = c.get("/api/memory").json()
    assert got["moved"] == [] and any(n["file"] == "pay.md" and n["home"] == "wsl" for n in got["notes"])
    u = c.post("/api/global/undo/preview", json={"undo_id": done.json()["undo_id"]}).json()
    assert c.post("/api/global/undo/apply", json={"confirm_id": u["confirm_id"]}).status_code == 200
    c.app.close()
    assert tree(m.tmp) == before



# --- /code-review -------------------------------------------------------------------------------


def moved_on(m, files=None, index=None):
    """The project moves once more inside WSL, to a place that may have notes; its notes are reconnected."""
    code = "/home/user/code/bits/shop"
    m.folder(m.lin, "/home/user/code/bits")
    shutil.move(m.lin.local(NEW), m.lin.local(code))
    m.folder(m.lin, "/home/user/code/blog")
    m.knows(m.lin, "/home/user/projects/blog", "/home/user/code/blog", NEW)
    m.mem = m.notes(m.lin, code, files, index) if files else m.at(m.lin, code)
    [r] = [r for r in moved.listing(m.homes, m.db) if r["home"] == "wsl"]
    p = moved.preview(m.homes, m.db, r["id"], m.store, nobody)
    moved.apply(m.homes, m.db, m.store, p["confirm_id"], [w["code"] for w in p["warnings"]], nobody)


def test_undo_leaves_the_same_note_the_new_place_had_itself(m):
    uid = m.go()
    moved_on(m, {"pay.md": note("pay")}, b"- [Mine](pay.md) - mine\n")
    m.undo(uid)
    assert (m.mem / "pay.md").read_bytes() == note("pay") and b"[Mine](pay.md)" in (m.mem / "MEMORY.md").read_bytes()
    assert m.names() == ["MEMORY.md", "pay.md"] and b"ship.md" not in (m.mem / "MEMORY.md").read_bytes()


def test_undo_follows_a_copy_that_got_another_name(m):
    uid = m.go()
    moved_on(m, {"pay.md": note("pay", text="PayPal")}, b"- [Mine](pay.md) - mine\n")
    assert "pay-2.md" in m.names()
    m.undo(uid)
    assert m.names() == ["MEMORY.md", "pay.md"] and b"PayPal" in (m.mem / "pay.md").read_bytes()
    index = (m.mem / "MEMORY.md").read_bytes()
    assert b"[Mine](pay.md)" in index and b"pay-2.md" not in index and b"ship.md" not in index


@pytest.mark.parametrize("line", [LINE, b"- [Pay](pay.md) - from WSL\n"])
def test_undo_leaves_a_note_that_a_reconnect_found_there(m, line):
    m.knows(m.lin, "/home/user/projects/blog", "/mnt/d/projects/bits/shop")
    m.notes(m.lin, "/mnt/d/projects/bits/shop", {"pay.md": note("pay")}, line)
    copy = m.go()
    back = m.reconnect()
    m.undo(copy)
    assert m.names() == ["MEMORY.md", "pay.md"] and line in (m.mem / "MEMORY.md").read_bytes()
    assert b"ship.md" not in (m.mem / "MEMORY.md").read_bytes()
    m.disconnect(back)
    assert (m.at(m.lin, "/mnt/d/projects/bits/shop") / "pay.md").is_file()


def test_undo_keeps_a_line_that_was_there_before_the_note(m):
    own = b"- [Old](pay.md) - my own line\n"
    m.notes(m.lin, NEW, {}, own)
    uid = m.go()
    index = m.mem / "MEMORY.md"
    index.write_bytes(index.read_bytes() + b"- [New](new.md) - n\n")
    m.undo(uid)
    assert index.read_bytes() == own + b"- [New](new.md) - n\n"


def test_undo_after_a_copied_note_was_deleted(m):
    uid = m.go()
    (m.mem / "ship.md").unlink()
    m.undo(uid)
    assert not m.mem.exists()


def repo_notes(m):
    repo = m.lin.local(NEW)
    git(repo, "init", "-q")
    (repo / ".claude/memory").mkdir(parents=True)
    (repo / ".claude/settings.local.json").write_text(json.dumps({"autoMemoryDirectory": f"{NEW}/.claude/memory"}))
    return repo


def test_notes_that_go_into_a_repo_are_looked_at_first(m):
    repo_notes(m)
    (m.src / "pay.md").write_bytes(note("pay", kind="user", text=KEY))
    p = m.look()
    assert {"secret", "personal", "match"} <= {w["code"] for w in p["warnings"]} and KEY not in json.dumps(p)


def test_notes_that_git_would_ignore(m):
    (repo_notes(m) / ".gitignore").write_text("pay*\n")
    refused(m, "ignored")


@pytest.fixture
def one_folder(m):
    """All WSL projects keep their notes in ~/notes."""
    m.settings(m.lin, autoMemoryDirectory="~/notes")
    return m.lin.local("/home/user/notes")


def test_one_folder_for_all_projects(m, one_folder, monkeypatch):
    one_folder.mkdir()
    m.folder(m.lin, "/home/user/projects/a")
    monkeypatch.setattr(moved_notes.memory_place, "reconnected", lambda h: ["/home/user/projects/a"])
    m.go()
    assert (one_folder / "pay.md").is_file() and not m.mem.exists()


def test_a_folder_outside_the_repo_that_is_not_there_yet(m, one_folder):
    before = tree(m.tmp)
    uid = m.go()
    assert (one_folder / "pay.md").is_file()
    m.undo(uid)
    assert tree(m.tmp) == before


def test_a_subfolder_with_its_own_place_for_notes(m):
    api = m.lin.local(NEW) / "api"
    git(m.lin.local(NEW), "init", "-q")
    (api / ".claude/memory").mkdir(parents=True)
    (api / ".claude/settings.local.json").write_text(json.dumps({"autoMemoryDirectory": f"{NEW}/api/.claude/memory"}))
    shutil.rmtree(m.src.parent)
    m.knows(m.win, OLD + "\\api")
    m.notes(m.win, OLD + "\\api", {"a.md": note("a")}, b"- [A](a.md) - a\n")
    m.go()
    assert (api / ".claude/memory/a.md").is_file() and not m.mem.exists()


def test_a_name_that_differs_only_in_capitals(m):
    m.notes(m.lin, NEW, {"Pay.md": note("pay"), "Ship.md": note("ship", text="Mondays")}, b"- [P](Pay.md) - p\n")
    assert m.list()[0]["notes"] == 1
    m.go()
    assert m.names() == ["MEMORY.md", "Pay.md", "Ship.md", "ship-2.md"] and b"(pay.md)" not in (m.mem / "MEMORY.md").read_bytes()
    for f in ("Ship.md", "ship-2.md"):
        (m.mem / f).unlink()


@posix
def test_a_name_windows_cannot_have_is_left_out_by_name(m):
    shutil.rmtree(m.src.parent)
    (m.tmp / "mnt/d/projects/web/blog").mkdir(parents=True)
    (m.tmp / "mnt/d/projects/web/api").mkdir()
    shutil.rmtree(m.lin.local("/home/user/projects/blog"))
    m.knows(m.win, "D:\\projects\\web\\api")
    m.notes(m.lin, "/home/user/projects/blog", {"a.md": note("a"), "api: v2.md": note("v2")}, b"- [A](a.md) - a\n- [V](api: v2.md) - v\n")
    p = m.look()
    assert p["bad_names"] == ["api: v2.md"] and [f["name"] for f in p["files"]] == ["a.md", "MEMORY.md"]
    m.go()
    mem = m.at(m.win, "D:\\projects\\web\\blog")
    assert (mem / "MEMORY.md").read_bytes() == b"- [A](a.md) - a\n" and m.list() == []


def test_a_long_index_warns(m):
    m.notes(m.lin, NEW, {}, b"".join(b"- [N%d](n%d.md) - n\n" % (i, i) for i in range(205)))
    assert "index_full" in [w["code"] for w in m.look()["warnings"]]


def test_a_line_of_a_note_that_was_deleted_stays_behind(m):
    (m.src / "ship.md").unlink()
    index = m.src / "MEMORY.md"
    index.write_bytes(index.read_bytes() + b"- [Docs](../../docs/x.md) - kept\nPlain words.\n")
    m.notes(m.lin, NEW, {"ship.md": note("ship")}, b"- [Ship](ship.md) - Mondays\n")
    m.go()
    after = (m.mem / "MEMORY.md").read_bytes()
    assert b"Fridays" not in after and b"docs/x.md" in after and b"Plain words." in after
