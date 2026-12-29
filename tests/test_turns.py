"""Chat drawer as a tree: level 1 = your prompt + Claude's final reply, level 2 = the steps between."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wellkept import index
from wellkept.features import sessions
from wellkept.homes import Home
from wellkept.server import create_app

SID = "dddd4444-0000-4000-8000-000000000004"


def user(text, n):
    return {"type": "user", "uuid": f"u{n}", "timestamp": f"2026-12-22T10:00:{n:02d}.000Z", "cwd": "/home/user/p",
            "sessionId": SID, "message": {"role": "user", "content": text}}


def asst(content, n):
    return {"type": "assistant", "uuid": f"a{n}", "timestamp": f"2026-12-22T10:00:{n:02d}.000Z", "cwd": "/home/user/p",
            "sessionId": SID, "message": {"role": "assistant", "content": content}}


def tool_use(name, inp, n):
    return asst([{"type": "tool_use", "id": f"t{n}", "name": name, "input": inp}], n)


def tool_result(text, n):
    return user([{"type": "tool_result", "tool_use_id": f"t{n}", "content": text}], n)


LINES = [
    asst([{"type": "text", "text": "Leftover before any prompt"}], 0),  # turn 0 has no prompt
    user("first question", 1),
    asst([{"type": "text", "text": "Let me look."}], 2),
    tool_use("Bash", {"command": "ls", "description": "List files"}, 3),
    tool_result("a.txt\nb.txt", 4),
    asst([{"type": "text", "text": "Final answer one"}], 5),
    user("second question", 6),
    asst([{"type": "text", "text": "Final answer two"}], 7),
    user("third question, interrupted", 8),
    tool_use("Read", {"file_path": "/x"}, 9),
    tool_result("contents", 10),
]


@pytest.fixture
def homes(tmp_path):
    w = tmp_path / "home"
    proj = w / ".claude" / "projects" / "-home-user-p"
    proj.mkdir(parents=True)
    (proj / f"{SID}.jsonl").write_text("".join(json.dumps(l) + "\n" for l in LINES))
    return [Home("wsl", "Test on WSL", w, "/home/user", False, w / ".claude", posix_prefix=str(tmp_path / "fs"))]


@pytest.fixture
def db(tmp_path, homes):
    path = tmp_path / "index.db"
    index.update(path, homes)
    return path


def chat_id(db):
    return next(s["id"] for s in sessions.list_sessions(db) if s["session_id"] == SID)


def test_turns_pair_each_prompt_with_its_final_reply(db):
    page = sessions.turns(db, chat_id(db), start=0, count=10)
    assert page["total"] == 4 and page["start"] == 0
    t0, t1, t2, t3 = page["turns"]
    assert t0["prompt"] is None and t0["reply"]["text"] == "Leftover before any prompt" and t0["steps"] == 0
    assert t1["prompt"]["text"] == "first question" and t1["reply"]["text"] == "Final answer one"
    assert t1["steps"] == 3 and t1["tools"] == 1  # "Let me look.", the Bash call, its output
    assert t2["prompt"]["text"] == "second question" and t2["reply"]["text"] == "Final answer two" and t2["steps"] == 0
    # A turn that ends on a tool step has no final reply; its steps still count.
    assert t3["prompt"]["text"].startswith("third") and t3["reply"] is None and t3["steps"] == 2 and t3["tools"] == 1
    assert [t["index"] for t in page["turns"]] == [0, 1, 2, 3]


def test_turn_pages(db):
    c = chat_id(db)
    page = sessions.turns(db, c, start=1, count=2)
    assert [t["index"] for t in page["turns"]] == [1, 2] and page["total"] == 4
    assert sessions.turns(db, c, start=10, count=5)["turns"] == []
    assert sessions.turns(db, 999_999, start=0, count=5) is None


def test_steps_of_a_turn_in_order(db):
    steps = sessions.turn_steps(db, chat_id(db), 1)["steps"]
    assert [(s["role"], s["kind"]) for s in steps] == [("assistant", "text"), ("assistant", "tool"), ("user", "tool")]
    assert steps[0]["text"] == "Let me look." and steps[1]["text"].startswith("Bash ") and steps[2]["text"] == "a.txt\nb.txt"
    assert sessions.turn_steps(db, chat_id(db), 2)["steps"] == []
    assert sessions.turn_steps(db, chat_id(db), 99) is None


def test_locate_finds_the_turn_of_any_message(db):
    c = chat_id(db)
    hit = sessions.search(db, "contents")[0]  # the last tool output: a step of turn 3
    assert sessions.locate(db, hit["message_id"]) == {"chat": c, "turn": 3, "step": True}
    hit = sessions.search(db, "second")[0]
    assert sessions.locate(db, hit["message_id"]) == {"chat": c, "turn": 2, "step": False}
    assert sessions.locate(db, 999_999) is None


def test_locate_by_uuid_within_one_chat(db):
    c = chat_id(db)
    assert sessions.locate_uuid(db, c, "u6") == {"chat": c, "turn": 2, "step": False, "message": sessions.search(db, "second")[0]["message_id"]}
    assert sessions.locate_uuid(db, c, "nope") is None
    assert sessions.locate_uuid(db, 999_999, "u6") is None


def test_turn_endpoints(tmp_path, homes):
    c = TestClient(create_app("tok", 48123, homes=homes, db_path=tmp_path / "api.db"), base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok"}
    c.post("/api/chats/reindex", headers={**h, "Origin": "http://127.0.0.1:48123"})
    chat = c.get("/api/chats", headers=h).json()["sessions"][0]["id"]
    r = c.get("/api/chats/turns", params={"chat": chat, "start": 0, "count": 10_000}, headers=h)
    assert r.status_code == 200 and r.json()["total"] == 4
    assert c.get("/api/chats/turns", params={"chat": 999_999}, headers=h).status_code == 404
    assert c.get("/api/chats/steps", params={"chat": chat, "turn": 1}, headers=h).json()["steps"][1]["kind"] == "tool"
    assert c.get("/api/chats/steps", params={"chat": chat, "turn": 99}, headers=h).status_code == 404
    hit = c.get("/api/chats", params={"q": "contents"}, headers=h).json()["hits"][0]
    assert c.get("/api/chats/locate", params={"message": hit["message_id"]}, headers=h).json()["turn"] == 3
    assert c.get("/api/chats/locate", params={"message": 999_999}, headers=h).status_code == 404
    assert c.get("/api/chats/locate", params={"chat": chat, "uuid": "u8"}, headers=h).json()["turn"] == 3
    assert c.get("/api/chats/locate", params={"chat": chat, "uuid": "nope"}, headers=h).status_code == 404
    assert c.get("/api/chats/locate", headers=h).status_code == 404
    assert c.get("/api/chats/turns", params={"chat": chat}).status_code == 401  # token required


def test_outline_lists_every_turn_by_its_prompt(db):
    out = sessions.outline(db, chat_id(db))
    assert [t["index"] for t in out["turns"]] == [0, 1, 2, 3]
    assert [t["title"] for t in out["turns"]] == ["", "first question", "second question", "third question, interrupted"]
    assert sessions.outline(db, 999_999) is None


def test_outline_titles_are_short_plain_text():
    t = sessions.outline_title
    assert t("<command-name>/clear</command-name>\n  <command-message>clear</command-message>\n  <command-args></command-args>") == "/clear"
    assert t('<pasted_content id="d643">\nI removed both test forks\nmore</pasted_content id="d643">') == "I removed both test forks"
    assert t("\n\n  hello   world  \nsecond line") == "hello world"
    assert len(t("x" * 500)) <= 100


def test_outline_endpoint(tmp_path, homes):
    c = TestClient(create_app("tok", 48123, homes=homes, db_path=tmp_path / "api.db"), base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok"}
    c.post("/api/chats/reindex", headers={**h, "Origin": "http://127.0.0.1:48123"})
    chat = c.get("/api/chats", headers=h).json()["sessions"][0]["id"]
    assert len(c.get("/api/chats/outline", params={"chat": chat}, headers=h).json()["turns"]) == 4
    assert c.get("/api/chats/outline", params={"chat": 999_999}, headers=h).status_code == 404
