"""The official claude.ai export, read into wellkept's own index. Made-up data in the real shape
(measured on a real export, 2026-12-26)."""

import io
import json
import os
import stat
import threading
import zipfile

import pytest
from fastapi.testclient import TestClient

from wellkept import index, writes
from wellkept.features import archive, claude_ai, sessions, usage
from wellkept.server import create_app

EMPTY = "(no text)"  # stands for a message or an output without text

TOK = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:46189"}
A, B = "aaaa0000-0000-4000-8000-000000000001", "bbbb0000-0000-4000-8000-000000000002"
NOTICE = "This block is not supported on your current device yet."


def msg(n, sender, *content, parent=None, text=None, at=None, **k):
    blocks = [{"type": "text", "text": c, "citations": []} if isinstance(c, str) else c for c in content]
    joined = "\n".join(b.get("text") or NOTICE for b in blocks)
    return {"uuid": f"m{n}", "text": joined if text is None else text, "content": blocks, "sender": sender, "created_at": at or f"2026-03-03T10:00:{n:02d}.123456Z",
            "attachments": [], "files": [], "parent_message_uuid": f"m{parent if parent is not None else n - 1}", **k}  # fmt: skip


def chat(uuid=A, name="Trip ideas", messages=None, updated="2026-03-03T11:00:00Z"):
    messages = [msg(1, "human", "Where to in spring?"), msg(2, "assistant", "Try Lisbon.")] if messages is None else messages
    return {"uuid": uuid, "name": name, "summary": "never read", "created_at": "2026-03-03T10:00:00Z", "updated_at": updated, "account": {"uuid": "never-read"}, "chat_messages": messages}


def zipped(*chats, raw=None, **others):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in others.items():
            z.writestr(name.replace("__", "."), data)
        if chats or raw is not None:
            z.writestr("conversations.json", json.dumps(list(chats)) if raw is None else raw)
    return out.getvalue()


@pytest.fixture
def db(tmp_path):
    return tmp_path / "wk" / "index.db"


def put(db, *chats, name="conversations-000.zip", **k):
    r = claude_ai.save(db, name, io.BytesIO(zipped(*chats, **k)))
    index.update(db, [])
    return r


def turns(db, n=0):
    return sessions.turns(db, sessions.list_sessions(db)[n]["id"])["turns"]


def test_a_chat_is_listed_searched_and_read_only(db):
    assert put(db, chat()) == {"new": 1, "updated": 0, "same": 0, "empty": 0, "deleted": 0}
    [s] = sessions.list_sessions(db)
    assert (s["home"], s["home_label"], s["title"], s["messages"], s["read_only"], s["resume"], s["cwd"]) == ("claude-ai", "claude.ai", "Trip ideas", 2, True, "", "")
    assert s["started"] == "2026-03-03T10:00:01.123Z"
    [hit] = sessions.search(db, "lisbon")
    assert hit["role"] == "assistant" and hit["session"]["read_only"]
    [t] = turns(db)
    assert (t["prompt"]["text"], t["reply"]["text"]) == ("Where to in spring?", "Try Lisbon.")


def test_no_name_uses_the_first_prompt_and_empty_chats_are_left_out(db):
    assert put(db, chat(name=""), chat(B, messages=[]))["empty"] == 1
    assert [s["title"] for s in sessions.list_sessions(db)] == ["Where to in spring?"]


def test_the_text_comes_from_the_parts_in_their_order(db):
    use = {"type": "tool_use", "name": "WebSearch", "input": {"q": "surf"}}
    result = {"type": "tool_result", "name": "WebSearch", "content": [{"type": "text", "text": "big waves"}, {"type": "image", "file_uuid": "x"}]}
    put(db, chat(messages=[msg(1, "human", "Surf?"), msg(2, "assistant", {"type": "thinking", "thinking": "", "summaries": [{"summary": "hidden thought"}]}, "Let me look.", use, result, "Go to Ericeira.")]))
    [t] = turns(db)
    assert (t["reply"]["text"], t["steps"], t["tools"]) == ("Go to Ericeira.", 3, 1)
    steps = sessions.turn_steps(db, sessions.list_sessions(db)[0]["id"], 0)["steps"]
    assert [(s["role"], s["kind"], s["text"]) for s in steps] == [("assistant", "text", "Let me look."), ("assistant", "tool", 'WebSearch {"q": "surf"}'), ("user", "tool", "big waves")]
    for word in ("supported", "hidden", "never"):
        assert sessions.search(db, word) == []


def test_what_claude_ai_added_itself_is_never_yours(db):
    added = {"type": "injected_prompt_block", "prompt": "<memory>secretplan</memory>", "text": "secretplan", "injection_source": "memory_block_head"}
    quiet = {"type": "text", "text": "secretplan", "hidden_in_chat": True}
    put(db, chat(messages=[msg(1, "human", added, quiet, "Hello"), msg(2, "assistant", "Hi", {"type": "token_budget", "remaining": None})]))
    assert turns(db)[0]["prompt"]["text"] == "Hello"
    assert sessions.search(db, "secretplan") == []


def test_attached_files_are_named_and_pasted_text_can_be_found(db):
    m = msg(1, "human", text="", files=[{"file_uuid": "f", "file_name": "map.png"}, {"file_uuid": "g", "file_name": ""}], attachments=[{"file_name": "", "file_type": "txt", "file_size": 9, "extracted_content": "pasted harbour text"}])
    put(db, chat(messages=[m, msg(2, "assistant", "Nice map.")]))
    [t] = turns(db)
    assert t["prompt"]["text"] == "Attached: map.png, pasted text"
    [hit] = sessions.search(db, "harbour")
    assert (hit["role"], hit["kind"]) == ("user", "file")


def test_an_edited_prompt_and_a_retried_answer_are_kept_and_marked(db):
    put(db, chat(messages=[
        msg(1, "human", "Where to?", parent=0), msg(2, "assistant", "Oslo.", parent=1),
        msg(3, "human", "Where to in spring?", parent=0), msg(4, "assistant", "Porto.", parent=3), msg(5, "assistant", "Lisbon.", parent=3),
    ]))  # fmt: skip
    first, now = turns(db)
    assert (first["prompt"]["older"], first["reply"]["older"], first["reply"]["text"]) == (True, True, "Oslo.")
    assert (now["prompt"]["older"], now["reply"]["older"], now["reply"]["text"], now["steps"]) == (False, False, "Lisbon.", 1)
    assert [(h["snippet"].strip("\x02\x03."), h["older"]) for h in sessions.search(db, "Porto")] == [("Porto", True)]
    assert not sessions.search(db, "Lisbon")[0]["older"]


def test_importing_twice_adds_nothing_and_a_newer_export_updates(db):
    put(db, chat(), chat(B, "Other"))
    assert put(db, chat(), chat(B, "Other")) == {"new": 0, "updated": 0, "same": 2, "empty": 0, "deleted": 0}
    newer = chat(messages=[msg(1, "human", "Where to in autumn?")], updated="2026-04-01T00:00:00Z")
    assert put(db, newer)["updated"] == 1
    assert put(db, chat())["same"] == 1  # an older export doesn't take the newer chat back
    assert len(sessions.list_sessions(db)) == 2 and sessions.search(db, "autumn") and not sessions.search(db, "lisbon")[1:]


def test_several_zips(db):
    put(db, chat())
    put(db, chat(B, "Other"), name="conversations-001.zip")
    assert len(sessions.list_sessions(db)) == 2


def test_a_rebuilt_index_keeps_the_import(db):
    put(db, chat())
    db.unlink()
    index.update(db, [])
    assert sessions.search(db, "lisbon")


def test_it_is_private_and_keys_are_hidden(db):
    key = "sk-" + "ant-api03-" + "Ab1" * 20
    put(db, chat(name=f"use {key}", messages=[msg(1, "human", f"my key is {key}")]))
    files = list((db.parent / "claude-ai").iterdir())
    assert [f.name for f in files] == [f"{A}.json"]
    assert key not in files[0].read_text() and "never" not in files[0].read_text()
    if os.name != "nt":
        assert stat.S_IMODE(files[0].stat().st_mode) == 0o600 and stat.S_IMODE(files[0].parent.stat().st_mode) == 0o700


def test_remove_takes_only_our_copies(db):
    put(db, chat())
    claude_ai.remove(db)
    index.update(db, [])
    assert sessions.list_sessions(db) == [] and sessions.search(db, "lisbon") == []


# --- what is never opened, and what is refused -------------------------------------------------------


class Untouchable:
    def __getattr__(self, name):
        raise AssertionError(f"opened: {name}")


@pytest.mark.parametrize("name", ["light_metadata-000.zip", "LIGHT_METADATA-000.ZIP", "memories-000.zip", "projects-000.zip", "x/conversations-000.zip", "conversations-000.zip.exe", "users.json", ""])
def test_any_other_file_is_refused_by_its_name_and_never_opened(db, monkeypatch, name):
    monkeypatch.setattr(zipfile, "ZipFile", Untouchable())
    with pytest.raises(writes.WriteRefused) as e:
        claude_ai.save(db, name, Untouchable())
    assert e.value.code == "wrong-name"
    assert not db.parent.exists()


@pytest.mark.parametrize("name", ["conversations-000.zip", "conversations.zip", "conversations-012 (1).zip", "Conversations-000.zip"])
def test_names_a_browser_gives_the_export(db, name):
    assert put(db, chat(), name=name)["new"] == 1


def test_only_the_manifest(db):
    with pytest.raises(writes.WriteRefused) as e:
        claude_ai.save(db, "manifest.json", Untouchable())
    assert e.value.code == "manifest"
    assert "Download each link from the manifest in your browser, then pick the zips here." in str(e.value)


def test_other_files_inside_the_zip_are_never_read(db, monkeypatch):
    opened, real = [], zipfile.ZipFile.open
    monkeypatch.setattr(zipfile.ZipFile, "open", lambda self, name, *a, **k: opened.append(getattr(name, "filename", name)) or real(self, name, *a, **k))
    claude_ai.save(db, "conversations-000.zip", io.BytesIO(zipped(chat(), users__json='[{"email": "x"}]')))
    assert opened[-1] == "conversations.json" and "users.json" not in opened[1:]


@pytest.mark.parametrize("data", [b"not a zip", zipped(users__json="[]"), zipped(raw="[{"), zipped(raw='{"a": 1}'), zipped(raw='[{"a": 1}]'), zipped(raw=b"\xff\xfe"), zipped(chat())[:-40]])
def test_a_broken_or_other_zip_imports_nothing(db, data):
    put(db, chat(B, "Before"))
    with pytest.raises(writes.WriteRefused) as e:
        claude_ai.save(db, "conversations-000.zip", io.BytesIO(data))
    assert e.value.code == "not-export"
    assert [f.name for f in (db.parent / "claude-ai").iterdir()] == [f"{B}.json"]


def test_broken_after_good_chats_imports_nothing(db):
    with pytest.raises(writes.WriteRefused):
        claude_ai.save(db, "conversations-000.zip", io.BytesIO(zipped(raw=json.dumps([chat()])[:-1] + ', {"uuid": ')))
    index.update(db, [])
    assert sessions.list_sessions(db) == []


def test_too_big_is_refused_even_when_the_zip_lies_about_its_size(db, monkeypatch):
    monkeypatch.setattr(claude_ai, "MAX_JSON", 5000)
    big = zipped(chat(messages=[msg(1, "human", "a" * 9000)]))
    with pytest.raises(writes.WriteRefused) as e:
        claude_ai.save(db, "conversations-000.zip", io.BytesIO(big))
    assert e.value.code == "too-big"
    monkeypatch.setattr(claude_ai, "_declared", lambda info: 10)
    with pytest.raises(writes.WriteRefused) as e:
        claude_ai.save(db, "conversations-000.zip", io.BytesIO(big))
    assert e.value.code == "too-big"


def test_an_id_is_never_a_path(db):
    claude_ai.save(db, "conversations-000.zip", io.BytesIO(zipped(chat("../../evil"), chat())))
    assert [p.name for p in db.parent.rglob("*.json")] == [f"{A}.json"]


def test_a_long_export_is_read_piece_by_piece(db, monkeypatch):
    monkeypatch.setattr(claude_ai, "PIECE", 64)
    many = [chat(f"aaaa0000-0000-4000-8000-{n:012d}", f"Chat é {n}") for n in range(30)]
    assert put(db, *many)["new"] == 30


# --- the pages ------------------------------------------------------------------------------------------


@pytest.fixture
def web(tmp_path, monkeypatch, db):
    monkeypatch.setenv("WELLKEPT_HOME", str(db.parent))
    app = create_app("tok", 46189, homes=[], db_path=db)
    yield TestClient(app, base_url="http://127.0.0.1:46189", headers=TOK)
    app.close()


def test_the_api(web, db):
    url = "/api/import/claude-ai"
    r = web.post(url, params={"name": "conversations-000.zip"}, content=zipped(chat()))
    assert r.status_code == 200 and r.json()["new"] == 1
    web.post("/api/chats/reindex")
    got = web.get("/api/chats").json()
    assert (got["facets"]["imported"], got["facets"]["homes"], got["facets"]["projects"]) == (1, [], [])
    assert [s["title"] for s in got["sessions"]] == ["Trip ideas"]
    assert [len(web.get("/api/chats", params={"source": s}).json()["sessions"]) for s in ("claude-ai", "code")] == [1, 0]
    assert len(web.get("/api/chats", params={"q": "lisbon", "source": "code"}).json()["hits"]) == 0
    cid = got["sessions"][0]["id"]
    assert web.post("/api/chats/fork/preview", json={"chat": cid, "cut": "m1"}).status_code in (404, 409)
    assert web.post(url, params={"name": "light_metadata-000.zip"}, content=b"x").status_code == 409
    assert web.post(url, params={"name": "conversations-000.zip"}, content=b"x").json()["code"] == "not-export"
    assert web.post(url + "/remove").json() == {"removed": 1}
    web.post("/api/chats/reindex")
    assert web.get("/api/chats").json()["sessions"] == []


def test_a_refused_name_is_refused_before_its_body_is_read(web, monkeypatch):
    monkeypatch.setattr(claude_ai, "save", lambda *a: pytest.fail("saved"))
    from starlette.requests import Request

    monkeypatch.setattr(Request, "stream", lambda self: pytest.fail("read"))
    assert web.post("/api/import/claude-ai", params={"name": "light_metadata-000.zip"}, content=b"x").json()["code"] == "wrong-name"


def test_other_pages_dont_count_imported_chats(db):
    put(db, chat())
    assert usage.summary(db)["homes"] == []


# --- /code-review ------------------------------------------------------------------------------------


def use(n, name="Bash", **given):
    return {"type": "tool_use", "id": n, "name": name, "input": given}


def result(n, *content):
    return {"type": "tool_result", "tool_use_id": n, "content": [{"type": "text", "text": c} if isinstance(c, str) else c for c in content]}


def steps(db):
    return [(s["role"], s["text"]) for s in sessions.turn_steps(db, sessions.list_sessions(db)[0]["id"], 0)["steps"]]


def test_each_output_follows_its_own_call(db):
    """The page gives an output to the oldest call that still waits, so none may be missing."""
    put(db, chat(messages=[msg(1, "human", "Go"), msg(2, "assistant", use("a", "Look"), use("b", "Lost"), use("c", "Run"), result("c", "bash says hi"), result("a", {"type": "image"}), "Done.")]))
    assert steps(db) == [("assistant", "Look {}"), ("user", EMPTY), ("assistant", "Lost {}"), ("user", EMPTY), ("assistant", "Run {}"), ("user", "bash says hi")]


def test_a_hidden_output_doesnt_come_in_through_its_call(db):
    put(db, chat(messages=[msg(1, "human", "Go"), msg(2, "assistant", use("a", "Look"), {**result("a", "secretplan"), "hidden_in_chat": True}, "Done.")]))
    assert steps(db) == [("assistant", "Look {}"), ("user", EMPTY)]


def test_outputs_without_an_id_go_to_the_calls_in_order(db):
    put(db, chat(messages=[msg(1, "human", "Go"), msg(2, "assistant", use(None, "One"), use(None, "Two"), result(None, "first"), result(None, "second"), "Done.")]))
    assert [t for _, t in steps(db)] == ["One {}", "first", "Two {}", "second"]


def test_what_a_web_search_found_is_kept(db):
    found = [{"type": "knowledge", "title": f"Page {n}", "url": f"https://example.com/{n}", "text": "x" * 1500 + f" harbour{n}"} for n in range(5)]
    put(db, chat(messages=[msg(1, "human", "Go"), msg(2, "assistant", use("a", "web_search"), result("a", *found), "Done.")]))
    [hit] = sessions.search(db, "harbour4")
    assert hit["kind"] == "tool"
    assert "Page 4\nhttps://example.com/4\n" in steps(db)[1][1]


def test_the_first_word_of_a_line_in_a_document_is_found(db):
    put(db, chat(messages=[msg(1, "human", "Go"), msg(2, "assistant", use("a", "artifacts", content='Intro\nLisbon guide\tPorto C:\\new'), "Done.")]))
    assert sessions.search(db, "lisbon") and sessions.search(db, "porto") and sessions.search(db, "new")
    assert steps(db)[0][1] == 'artifacts {"content": "Intro\nLisbon guide\tPorto C:\\\\new"}'


def test_a_newer_wellkept_writes_the_same_chats_again(db):
    put(db, chat())
    f = db.parent / "claude-ai" / f"{A}.json"
    f.write_text(json.dumps({**json.loads(f.read_text()), "format": 1}))
    assert put(db, chat())["updated"] == 1


def test_a_zip_damaged_in_the_middle_is_no_export(db):
    data = bytearray(zipped(chat(messages=[msg(1, "human", os.urandom(3000).hex())])))
    data[200:300] = bytes(b ^ 0xFF for b in data[200:300])
    with pytest.raises(writes.WriteRefused) as e:
        claude_ai.save(db, "conversations-000.zip", io.BytesIO(bytes(data)))
    assert e.value.code == "not-export"


@pytest.mark.parametrize("parent", [None, "elsewhere"])
def test_messages_that_dont_name_their_parent_are_no_earlier_versions(db, parent):
    ms = [msg(1, "human", "One"), msg(2, "assistant", "Two"), msg(3, "human", "Three"), msg(4, "assistant", "Four")]
    for n, m in enumerate(ms):
        m.pop("parent_message_uuid") if parent is None else m.update(parent_message_uuid=f"{parent}{n}")
    put(db, chat(messages=ms))
    assert not any(t[k]["older"] for t in turns(db) for k in ("prompt", "reply"))


def test_a_parent_of_another_kind_doesnt_break_the_line(db):
    put(db, chat(messages=[msg(1, "human", "One"), msg(2, "system", "x"), msg(3, "assistant", "Two")]))
    [t] = turns(db)
    assert (t["prompt"]["older"], t["reply"]["older"]) == (False, False)


def test_a_message_with_only_its_text(db):
    ms = [msg(1, "human", "Where to?"), msg(2, "assistant", "Lisbon.")]
    ms[0].pop("content")
    ms[1]["content"] = None
    assert put(db, chat(messages=ms))["new"] == 1
    assert (turns(db)[0]["prompt"]["text"], turns(db)[0]["reply"]["text"]) == ("Where to?", "Lisbon.")


@pytest.mark.parametrize("m, shown", [
    (msg(3, "human", files=[{"file_uuid": "f", "file_name": ""}]), "Attached: a file"),
    (msg(3, "human", {"type": "image", "file_uuid": "f"}), "Attached: a file"),
    (msg(3, "human"), EMPTY),
])  # fmt: skip
def test_a_prompt_without_words_still_starts_its_own_turn(db, m, shown):
    put(db, chat(messages=[msg(1, "human", "Q1"), msg(2, "assistant", "A1"), m, msg(4, "assistant", "A2")]))
    assert [(t["prompt"]["text"], t["reply"]["text"]) for t in turns(db)] == [("Q1", "A1"), (shown, "A2")]


def test_a_file_in_use_puts_everything_back(db, monkeypatch):
    put(db, chat(), chat(B, "Other"))
    where = db.parent / "claude-ai"
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in where.iterdir()}
    real, n = os.replace, []

    def locked(a, b):
        n.append(1)
        if len(n) == 4:
            raise PermissionError(13, "in use")
        real(a, b)

    later = "2027-01-01T00:00:00Z"
    new = chat("cccc0000-0000-4000-8000-000000000003", "Third", updated=later)
    monkeypatch.setattr(claude_ai.os, "replace", locked)
    with pytest.raises(PermissionError):
        claude_ai.save(db, "conversations-000.zip", io.BytesIO(zipped(new, chat(name="x", updated=later), chat(B, "y", updated=later))))
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in where.iterdir()} == before


def test_the_page_keeps_asking_while_another_read_is_due(web, monkeypatch):
    """Two zips: the second is saved while the first read is busy with its last part."""
    busy, go = threading.Event(), threading.Event()

    def refresh(*a):
        busy.set()
        assert go.wait(20)

    monkeypatch.setattr(archive, "refresh", refresh)
    try:
        for uuid in (A, B):
            web.post("/api/import/claude-ai", params={"name": "conversations-000.zip"}, content=zipped(chat(uuid)))
            assert busy.wait(20)
        assert web.get("/api/chats").json()["index"]["running"]
    finally:
        go.set()


def test_a_removal_that_stops_halfway_is_still_read_again(web, db, monkeypatch):
    put(db, chat(), chat(B, "Other"))
    monkeypatch.setattr(claude_ai, "remove", lambda db: (claude_ai.files(db)[0].unlink(), (_ for _ in ()).throw(PermissionError(13, "in use"))))
    assert web.post("/api/import/claude-ai/remove").status_code == 409
    for _ in range(200):
        got = web.get("/api/chats").json()
        if not got["index"]["running"]:
            break
        threading.Event().wait(0.02)
    assert len(got["sessions"]) == 1
