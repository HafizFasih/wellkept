"""Kept page results: shown at once, refreshed behind the page, never in the way of a write."""

import shutil
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wellkept import index, kept, writes
from wellkept.features import global_edit, hook_log, inventory, item_delete, mcp, memory_delete, memory_manager, settings_edit, usage
from wellkept.homes import Home
from wellkept.server import create_app

FIX = Path(__file__).resolve().parent / "fixtures" / "cc-2.1.355" / "homes"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def wait(until, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if until():
            return True
        time.sleep(0.01)
    return False


def make(build, clock=None):
    from wellkept.kept import Kept

    return Kept(build, now=clock or Clock())


# --- the rules ---------------------------------------------------------------------------------


def test_the_first_read_waits_and_the_next_one_is_instant():
    calls = []
    k = make(lambda: {"n": calls.append(1) or len(calls)})
    assert k.get()["n"] == 1
    got = k.get()
    assert got["n"] == 1 and got["read"] == {"age": 0.0, "refreshing": False, "failed": False} and len(calls) == 1


def test_an_old_result_is_shown_at_once_and_refreshed_behind():
    clock, go, calls = Clock(), threading.Event(), []

    def build():
        calls.append(1)
        if len(calls) > 1:
            go.wait(5)
        return {"n": len(calls)}

    k = make(build, clock)
    k.get()
    clock.t += 60
    got = k.get()  # doesn't wait for the second read, which is stuck
    assert got["n"] == 1 and got["read"]["age"] == 60 and got["read"]["refreshing"] is True
    for _ in range(5):
        k.get()
    assert len(calls) == 2  # one refresh at a time, however often the page asks
    go.set()
    assert wait(lambda: k.get()["n"] == 2)
    assert k.get()["read"] == {"age": 0.0, "refreshing": False, "failed": False}


def test_a_failed_refresh_keeps_the_old_result_and_says_so():
    clock, broken = Clock(), []

    def build():
        if broken:
            raise OSError("no disk")
        return {"n": 1}

    k = make(build, clock)
    k.get()
    broken.append(1)
    clock.t += 60
    k.get()
    assert wait(lambda: k.get()["read"]["failed"])
    got = k.get()
    assert got["n"] == 1 and got["read"]["refreshing"] is False  # and not retried at every look
    broken.clear()
    clock.t += 60
    k.get()
    assert wait(lambda: not k.get()["read"]["failed"])


def test_a_first_read_that_fails_raises_and_the_next_look_tries_again():
    calls = []

    def build():
        calls.append(1)
        if len(calls) == 1:
            raise OSError("no disk")
        return {"n": 2}

    k = make(build)
    with pytest.raises(OSError):
        k.get()
    assert k.get()["n"] == 2


def test_after_a_write_the_old_result_is_never_shown_again():
    disk = {"n": 1}
    k = make(lambda: dict(disk))
    k.get()
    disk["n"] = 2
    k.changed()
    assert k.get()["n"] == 2


def test_a_read_that_began_before_a_write_doesnt_count_as_fresh():
    disk, started, go, first = {"n": 1}, threading.Event(), threading.Event(), [True]

    def build():
        seen = dict(disk)
        if first:
            first.clear()
            started.set()
            go.wait(5)
        return seen

    k = make(build)
    results = []
    a = threading.Thread(target=lambda: results.append(k.get()["n"]))
    a.start()
    started.wait(5)
    disk["n"] = 2
    k.changed()
    b = threading.Thread(target=lambda: results.append(k.get()["n"]))
    b.start()
    go.set()
    a.join(5), b.join(5)
    assert results == [2, 2]


def test_read_again_waits_for_a_read_that_starts_now():
    disk = {"n": 1}
    k = make(lambda: dict(disk))
    k.get()
    disk["n"] = 2
    assert k.get()["n"] == 1 and k.get(fresh=True)["n"] == 2


def test_due_shows_the_old_result_but_refreshes_it():
    disk = {"n": 1}
    k = make(lambda: dict(disk))
    k.get()
    disk["n"] = 2
    k.due()
    got = k.get()
    assert got["n"] == 1 and got["read"]["refreshing"] is True
    assert wait(lambda: k.get()["n"] == 2)


def test_a_clock_set_back_never_gives_a_negative_age():
    clock = Clock()
    k = make(lambda: {}, clock)
    k.get()
    clock.t -= 2
    assert k.get()["read"]["age"] == 0


# --- in the server -----------------------------------------------------------------------------

ORIGIN = "http://127.0.0.1:48123"
HEAD = {"X-Wellkept-Token": "tok", "Origin": ORIGIN}


@pytest.fixture
def homes(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    shutil.copytree(FIX, tmp_path / "homes")
    fs = tmp_path / "fs"
    fs.mkdir()
    w, win = tmp_path / "homes" / "wsl", tmp_path / "homes" / "windows"
    return [
        Home("wsl", "Test on WSL", w, "/home/user", False, w / ".claude", posix_prefix=str(fs)),
        Home("windows", "Windows", win, "C:\\Users\\user", True, win / ".claude", posix_prefix=str(fs), drive_prefix=str(fs / "mnt")),
    ]


@pytest.fixture
def client(homes, tmp_path):
    return TestClient(create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db"), base_url=ORIGIN)


def counted(monkeypatch, module):
    calls, real = [], module.build
    monkeypatch.setattr(module, "build", lambda *a, **k: calls.append(1) or real(*a, **k))
    return calls


def test_pages_come_from_memory_the_second_time(client, homes, tmp_path, monkeypatch):
    index.update(tmp_path / "i.db", homes)  # else a chat index that ends in between makes Retention due
    calls = counted(monkeypatch, inventory) + counted(monkeypatch, memory_manager)
    for path in ("inventory", "memory", "retention"):
        first = client.get(f"/api/{path}", headers=HEAD).json()
        n = len(calls)
        again = client.get(f"/api/{path}", headers=HEAD).json()
        assert again["read"]["refreshing"] is False and again["generated_at"] == first["generated_at"] and len(calls) == n


def test_a_deleted_note_is_never_shown_again(client):
    notes = client.get("/api/memory", headers=HEAD).json()["notes"]
    nid = notes[0]["id"]
    p = client.post("/api/memory/delete/preview", json={"note": nid}, headers=HEAD).json()
    r = client.post("/api/memory/delete/apply", json={"confirm_id": p["confirm_id"], "acknowledged": [w["code"] for w in p["warnings"]]}, headers=HEAD)
    assert r.status_code == 200, r.text
    assert nid not in [n["id"] for n in client.get("/api/memory", headers=HEAD).json()["notes"]]


def test_a_preview_doesnt_throw_the_kept_pages_away(client):
    first = client.get("/api/memory", headers=HEAD).json()
    client.post("/api/memory/delete/preview", json={"note": first["notes"][0]["id"]}, headers=HEAD)
    assert client.get("/api/memory", headers=HEAD).json()["generated_at"] == first["generated_at"]


def test_a_write_that_fails_halfway_also_ends_the_kept_pages(client, monkeypatch):
    first = client.get("/api/memory", headers=HEAD).json()

    def boom(*a, **k):
        raise RuntimeError("half done")

    monkeypatch.setattr(memory_delete, "apply_delete", boom)
    with pytest.raises(RuntimeError):
        client.post("/api/memory/delete/apply", json={"confirm_id": "x"}, headers=HEAD)
    assert client.get("/api/memory", headers=HEAD).json()["generated_at"] != first["generated_at"]


def test_read_again_reads_again(client):
    first = client.get("/api/inventory", headers=HEAD).json()
    assert client.get("/api/inventory?fresh=true", headers=HEAD).json()["generated_at"] != first["generated_at"]


def test_nothing_kept_is_written_to_disk(client, tmp_path):
    client.get("/api/inventory", headers=HEAD)
    client.get("/api/memory", headers=HEAD)
    assert not (tmp_path / "wk").exists() or [p.name for p in (tmp_path / "wk").rglob("*") if p.is_file()] == []


def test_the_page_can_say_what_the_first_read_is_waiting_for(client):
    r = client.get("/api/reading", headers=HEAD).json()
    assert r == {"far": None, "first": {"inventory": True, "guards": True, "memory": True, "retention": True, "sync": True}}
    client.get("/api/memory", headers=HEAD)
    assert client.get("/api/reading", headers=HEAD).json()["first"]["memory"] is False


def test_which_files_are_far_away():
    from wellkept.server import far

    h = lambda i: Home(i, i, Path("/x"), "/x", i == "windows", Path("/x/.claude"))
    assert far([h("windows"), h("wsl:Ubuntu")]) == "WSL"
    assert far([h("wsl"), h("windows")]) == "Windows"
    assert far([h("windows")]) is None and far([h("wsl")]) is None and far([h("local")]) is None


# --- one item: found in the kept list, read fresh from disk -----------------------------------------


def one(homes, **kw):
    return next(i for i in inventory.build(homes)["items"] if all(i.get(k) == v for k, v in kw.items()))


def no_full_read(monkeypatch):
    def full(*a, **k):
        raise AssertionError("the whole setup was read again")

    monkeypatch.setattr(inventory, "build", full)
    monkeypatch.setattr(memory_manager, "build", full)


def test_opening_editing_and_undoing_one_item_reads_only_that_item(homes, monkeypatch):
    store = writes.ConfirmStore()
    it = one(homes, home="wsl", kind="skill", scope="user", name="retro")
    f = inventory.locate(homes, it["id"])
    before = f.read_bytes()
    no_full_read(monkeypatch)
    text, sha = inventory.read_item(homes, it["id"])
    p = global_edit.preview_item(homes, it["id"], text + "\nmine\n", sha, store)
    r = global_edit.apply(homes, store, p["confirm_id"])
    assert inventory.read_item(homes, it["id"])[0].endswith("mine\n")  # the disk, not the kept list
    global_edit.undo_apply(homes, store, global_edit.undo_preview(homes, r["undo_id"], store)["confirm_id"])
    assert f.read_bytes() == before


def test_deleting_one_item_reads_only_that_item(homes, monkeypatch):
    store = writes.ConfirmStore()
    it = one(homes, home="wsl", kind="skill", scope="user", name="retro")
    folder = inventory.locate(homes, it["id"]).parent
    no_full_read(monkeypatch)
    p = item_delete.preview(homes, it["id"], store)
    item_delete.apply(homes, store, p["confirm_id"], [w["code"] for w in p["warnings"]])
    assert not folder.exists()


def test_a_settings_change_reads_only_that_file_and_undoes(homes, monkeypatch):
    store = writes.ConfirmStore()
    hook = one(homes, home="wsl", kind="hook", scope="user")
    plugin = one(homes, home="wsl", kind="plugin")
    server = one(homes, home="wsl", kind="mcp", scope="project")
    f = homes[0].config_dir / "settings.json"
    before = f.read_bytes()
    no_full_read(monkeypatch)
    for it in (hook, plugin, server):
        if not it["actions"]:
            continue
        p = settings_edit.preview(homes, it["id"], it["actions"][0], store)
        r = global_edit.apply(homes, store, p["confirm_id"])
        global_edit.undo_apply(homes, store, global_edit.undo_preview(homes, r["undo_id"], store)["confirm_id"])
    assert f.read_bytes() == before


def test_every_kind_read_alone_is_the_same_as_in_a_full_read(homes):
    items = inventory.build(homes, keep_paths=True)["items"]
    assert len({i["kind"] for i in items}) >= 7
    for i in items:
        assert inventory.again(homes, i) == i, (i["kind"], i["scope"], i["name"])


def test_an_item_changed_on_disk_is_seen_as_it_is_now(homes):
    it = one(homes, home="wsl", kind="skill", scope="user", name="retro")
    f = inventory.locate(homes, it["id"])
    f.write_text("---\nname: renamed\ndescription: New.\n---\nbody\n")
    now = inventory.find(homes, it["id"])
    assert (now["name"], now["detail"]["description"]) == ("renamed", "New.")


def test_a_hook_that_moved_is_never_mistaken_for_another(homes):
    store = writes.ConfirmStore()
    hook = one(homes, home="wsl", kind="hook", scope="user")
    f = homes[0].config_dir / "settings.json"
    f.write_text("{}\n")
    with pytest.raises((writes.NotFound, writes.WriteRefused)):
        settings_edit.preview(homes, hook["id"], "remove-hook", store)
    assert f.read_text() == "{}\n"


def test_a_gone_item_falls_back_to_a_full_read_then_says_no(homes, monkeypatch):
    it = one(homes, home="wsl", kind="skill", scope="user", name="retro")
    shutil.rmtree(inventory.locate(homes, it["id"]).parent)
    calls = counted(monkeypatch, inventory)
    assert inventory.read_item(homes, it["id"]) is None and calls == [1]


def test_an_item_that_appeared_later_is_found_by_a_full_read(homes, monkeypatch):
    inventory.build(homes)
    d = homes[0].config_dir / "skills" / "brand-new"
    d.mkdir()
    (d / "SKILL.md").write_text("---\nname: brand-new\ndescription: x\n---\nhi\n")
    other = [Home(**{**vars(homes[0]), "label": "again"}), homes[1]]  # its id, without telling `homes`
    new = one(other, kind="skill", name="brand-new")
    inventory._kept.pop(tuple(other), None)
    inventory.build(homes)
    calls = counted(monkeypatch, inventory)
    assert inventory.read_item(homes, new["id"])[0].endswith("hi\n") and len(calls) <= 1


def test_a_file_swapped_for_a_link_is_not_followed(homes, tmp_path):
    store = writes.ConfirmStore()
    it = one(homes, home="wsl", kind="skill", scope="user", name="retro")
    f = inventory.locate(homes, it["id"])
    text, sha = inventory.read_item(homes, it["id"])
    (tmp_path / "other.md").write_text(text)
    f.unlink()
    f.symlink_to(tmp_path / "other.md")
    assert inventory.read_item(homes, it["id"]) is None
    with pytest.raises((writes.NotFound, writes.WriteRefused)):
        global_edit.preview_item(homes, it["id"], text + "x", sha, store)


def test_only_settings_files_of_this_home_and_its_projects_may_be_written(homes, tmp_path):
    h = homes[0]
    assert settings_edit.known_file(h, str(h.config_dir / "settings.json"))
    for bad in (tmp_path / "x" / "settings.json", h.config_dir / ".credentials.json", h.claude_json, h.config_dir / "x" / ".." / "settings.json"):
        assert not settings_edit.known_file(h, str(bad))


def test_a_note_is_edited_and_deleted_without_a_full_read(homes, monkeypatch):
    store = writes.ConfirmStore()
    built = memory_manager.build(homes)
    n = next(n for n in built["notes"] if n["same_text_as"])
    no_full_read(monkeypatch)
    listed = []
    real = memory_delete.safe_dir
    monkeypatch.setattr(memory_delete, "safe_dir", lambda p: listed.append(p) or real(p))
    p = global_edit.preview_note(homes, n["id"], n["text"] + "\nmine\n", n["sha"], store)
    assert len(p["copies"]) == len(n["same_text_as"]) and p["confirm_all"] and listed == []
    global_edit.apply(homes, store, p["confirm_id"])
    assert memory_delete.preview_delete(homes, n["id"], store)["note"]["file"] == n["file"]


def test_a_copy_that_changed_since_is_not_offered_as_a_copy(homes):
    store = writes.ConfirmStore()
    built = memory_manager.build(homes)
    n = next(n for n in built["notes"] if n["same_text_as"])
    loc = memory_delete.locate(homes, n["same_text_as"][0])
    (loc["mem"] / loc["file"]).write_text("---\nname: x\ndescription: y\n---\n\nSomething else now.\n")
    p = global_edit.preview_note(homes, n["id"], n["text"] + "\nmine\n", n["sha"], store)
    assert n["same_text_as"][0] not in [c["id"] for c in p["copies"]]


def test_a_home_that_appears_later_joins_every_page(homes, tmp_path):
    """Wellkept started while Ubuntu was stopped, and showed only Windows until it was restarted."""
    wsl, win = homes
    appeared = []
    app = create_app("tok", 1234, homes=[win], db_path=tmp_path / "i.db", look_for_homes=lambda found: [h for h in appeared if h not in found])
    c = TestClient(app, base_url="http://127.0.0.1:1234", headers={"X-Wellkept-Token": "tok"})
    index.update(tmp_path / "i.db", [win])
    ids = lambda path, key="id": [h[key] for h in c.get(path).json()["homes"]]
    app.add_new_homes()
    assert ids("/api/inventory") == ids("/api/trash") == ["windows"]
    c.get("/api/retention"), c.get("/api/memory")
    appeared.append(wsl)
    app.add_new_homes()
    assert c.get("/api/inventory").json()["read"]["refreshing"] is True  # the old list at once, the new one behind it
    assert wait(lambda: ids("/api/inventory") == ["windows", "wsl"])
    assert wait(lambda: ids("/api/retention", "home") == ["windows", "wsl"])
    assert wait(lambda: any(n["home"] == "wsl" for n in c.get("/api/memory").json()["notes"]))
    assert ids("/api/trash") == ["windows", "wsl"]
    assert wait(lambda: any(s["home"] == "wsl" for s in c.get("/api/chats").json()["sessions"]))  # its chats are read too
    assert c.get("/api/reading").json()["far"] == "WSL"
    app.add_new_homes()
    assert ids("/api/trash") == ["windows", "wsl"]  # once


def test_looking_for_homes_never_changes_a_list_someone_is_reading(homes, tmp_path):
    wsl, win = homes
    seen = []
    app = create_app("tok", 1234, homes=[win], db_path=tmp_path / "i.db", look_for_homes=lambda found: seen.append(found) or [wsl])
    app.add_new_homes()
    assert seen == [[win]]  # the list handed out before is as it was


# --- several tabs: the same question at the same time is worked out once


@pytest.fixture
def joined(monkeypatch):
    """Released once by every caller that waits for somebody else's answer."""
    seen = threading.Semaphore(0)

    class Seen(kept.Future):
        def result(self, timeout=None):
            seen.release()
            return super().result(timeout)

    monkeypatch.setattr(kept, "Future", Seen)
    return seen


def together(n, ask):
    got = []
    threads = [threading.Thread(target=lambda: got.append(ask())) for _ in range(n)]
    for t in threads:
        t.start()
    return got, threads


def test_the_same_question_at_the_same_time_is_worked_out_once(joined):
    shared, go, built = kept.Shared(), threading.Event(), []

    def build():
        built.append(1)
        assert go.wait(5)
        return {"n": len(built)}

    got, threads = together(4, lambda: shared.get("a", build))
    for _ in range(3):
        assert joined.acquire(timeout=5)
    assert shared.get("b", lambda: "another question") == "another question"
    go.set()
    for t in threads:
        t.join(5)
    assert got == [{"n": 1}] * 4
    assert shared.get("a", build) == {"n": 2}  # nothing is kept: a later question gets a new answer


def test_a_shared_answer_that_fails_fails_for_all_and_the_next_one_tries_again(joined):
    shared, go = kept.Shared(), threading.Event()

    def build():
        assert go.wait(5)
        raise ValueError("no")

    def ask():
        try:
            return shared.get("a", build)
        except ValueError as e:
            return str(e)

    got, threads = together(2, ask)
    assert joined.acquire(timeout=5)
    go.set()
    for t in threads:
        t.join(5)
    assert got == ["no", "no"] and shared.get("a", lambda: 1) == 1


@pytest.mark.parametrize("path, where, name", [("/api/usage", usage, "summary"), ("/api/hooks", hook_log, "build"), ("/api/mcp", mcp, "build")])
def test_tabs_share_the_slow_answers_from_the_chats(client, monkeypatch, joined, path, where, name):
    go, built, real = threading.Event(), [], getattr(where, name)
    client.post("/api/reindex", headers=HEAD)
    assert wait(lambda: not client.get("/api/chats", headers=HEAD).json()["index"]["running"])

    def slow(*a, **k):
        built.append(1)
        assert go.wait(5)
        return real(*a, **k)

    monkeypatch.setattr(where, name, slow)
    got, threads = together(3, lambda: client.get(path, headers=HEAD).status_code)
    assert joined.acquire(timeout=5) and joined.acquire(timeout=5)
    go.set()
    for t in threads:
        t.join(5)
    assert got == [200] * 3 and len(built) == 1


def test_an_answer_begun_before_a_write_isnt_shared_after_it(client, homes, monkeypatch):
    began, go, built, real = threading.Event(), threading.Event(), [], mcp.build
    client.post("/api/reindex", headers=HEAD)
    assert wait(lambda: not client.get("/api/chats", headers=HEAD).json()["index"]["running"])

    def slow(*a, **k):
        built.append(1)
        if len(built) == 1:
            began.set()
            assert go.wait(5)
        return real(*a, **k)

    monkeypatch.setattr(mcp, "build", slow)
    _, [first] = together(1, lambda: client.get("/api/mcp", headers=HEAD))
    assert began.wait(5)
    client.post("/api/global/apply", json={"confirm_id": "none", "acknowledged": []}, headers=HEAD)  # a write, though a failed one
    assert client.get("/api/mcp", headers=HEAD).status_code == 200 and len(built) == 2  # didn't wait for the first
    go.set()
    first.join(5)
