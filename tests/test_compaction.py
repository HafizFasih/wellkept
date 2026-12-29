"""What each compaction hid from Claude, on the chat page."""

import json

import pytest
from fastapi.testclient import TestClient

from test_turns import SID, asst, tool_result, tool_use, user
from wellkept import index
from wellkept.features import sessions
from wellkept.homes import Home
from wellkept.parse import compaction
from wellkept.server import create_app


def say(text, n):
    return asst([{"type": "text", "text": text}], n)


def boundary(n, keep=(), parent=None):
    meta = {"trigger": "auto", "preTokens": 367000}
    if keep:
        meta["preservedMessages"] = {"anchorUuid": f"s{n}", "uuids": list(keep), "allUuids": list(keep)}
    return {"type": "system", "subtype": "compact_boundary", "uuid": f"b{n}", "parentUuid": None, "logicalParentUuid": parent,
            "timestamp": f"2026-12-22T10:00:{n:02d}.500Z", "sessionId": SID, "compactMetadata": meta}


def summary(n):
    return {**user("This session is being continued...", n), "uuid": f"s{n}", "parentUuid": f"b{n}", "isCompactSummary": True}


def chain(lines, start=None):
    """parentUuid = the line before, as Claude Code writes a straight chat."""
    out, last = [], start
    for l in lines:
        out.append(l if "parentUuid" in l else {**l, "parentUuid": last})
        last = l["uuid"]
    return out


@pytest.fixture
def open_chat(tmp_path):
    def make(lines):
        w = tmp_path / "home"
        proj = w / ".claude/projects/-home-user-p"
        proj.mkdir(parents=True, exist_ok=True)
        (proj / f"{SID}.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines))
        homes = [Home("wsl", "Test on WSL", w, "/home/user", False, w / ".claude")]
        db = tmp_path / "index.db"
        index.update(db, homes)
        return db, sessions.list_sessions(db)[0]["id"], homes

    return make


def texts(db, chat, n):
    return [m["text"] for m in sessions.hidden(db, chat, n)["messages"]]


BEFORE = [user("first", 1), say("answer one", 2), user("second", 3), say("answer two", 4)]


def test_a_chat_without_compactions_has_none(open_chat):
    db, chat, _ = open_chat(chain(BEFORE))
    assert sessions.turns(db, chat)["compactions"] == []
    assert sessions.hidden(db, chat, 1) is None


def test_hidden_is_what_came_before_the_kept_messages(open_chat):
    # The boundary's own parent is often not in the file (15 of 39 real ones): the first kept message leads back.
    db, chat, _ = open_chat([*chain(BEFORE), boundary(5, keep=["u3", "a4"], parent="not-in-the-file"), summary(5), *chain([user("third", 6), say("answer three", 7)], "a4")])
    assert sessions.turns(db, chat)["compactions"] == [{"n": 1, "ts": "2026-12-22T10:00:05.500Z", "turn": 1, "during": False, "hidden": 2, "summary": len("This session is being continued..."), "before": 367000, "after": None}]
    assert texts(db, chat, 1) == ["first", "answer one"]


def test_a_second_compaction_lists_only_what_it_hid_itself(open_chat):
    lines = [*chain(BEFORE), boundary(5, keep=["u3", "a4"]), summary(5), *chain([user("third", 6), say("answer three", 7), user("fourth", 8), say("answer four", 9)], "a4")]
    lines += [boundary(10, keep=["u8", "a9"]), summary(10), *chain([user("fifth", 11)], "a9")]
    db, chat, _ = open_chat(lines)
    assert texts(db, chat, 1) == ["first", "answer one"]
    assert texts(db, chat, 2) == ["second", "answer two", "third", "answer three"]
    assert [(c["n"], c["turn"], c["hidden"]) for c in sessions.turns(db, chat)["compactions"]] == [(1, 1, 2), (2, 3, 4)]


def test_by_hand_nothing_is_kept_so_everything_before_is_hidden(open_chat):
    for parent in ("a4", None, "not-in-the-file"):
        db, chat, _ = open_chat([*chain(BEFORE), boundary(5, parent=parent), summary(5), *chain([user("third", 6)], "s5")])
        assert texts(db, chat, 1) == ["first", "answer one", "second", "answer two"]


def test_in_the_middle_of_a_turn(open_chat):
    lines = [*chain([*BEFORE, user("third", 5), tool_use("Bash", {"command": "ls"}, 6), tool_result("a.txt", 7)]),
             boundary(8, keep=["a6", "u7"]), summary(8), *chain([say("answer three", 9)], "u7")]  # fmt: skip
    db, chat, _ = open_chat(lines)
    assert [(c["turn"], c["during"]) for c in sessions.turns(db, chat)["compactions"]] == [(2, True)]


def test_set_off_by_a_new_prompt_it_belongs_after_the_turn_before(open_chat):
    lines = [*chain([*BEFORE, user("third", 5)]), boundary(6, keep=["u3", "a4", "u5"]), summary(6), *chain([say("answer three", 7)], "u5")]
    db, chat, _ = open_chat(lines)
    assert [(c["turn"], c["during"]) for c in sessions.turns(db, chat)["compactions"]] == [(1, False)]


def test_a_fork_whose_history_is_in_another_file(open_chat):
    db, chat, _ = open_chat([boundary(1, keep=["u3", "a4"], parent="gone"), summary(1), *chain(BEFORE[2:], "s1")])
    assert sessions.turns(db, chat)["compactions"] == [{"n": 1, "ts": "2026-12-22T10:00:01.500Z", "turn": -1, "during": False, "hidden": 0, "summary": len("This session is being continued..."), "before": 367000, "after": None}]
    assert texts(db, chat, 1) == []


def test_odd_lines_never_break_the_chat(open_chat):
    loop = [{**BEFORE[0], "parentUuid": "a2"}, {**BEFORE[1], "parentUuid": "u1"}]  # a circle
    odd = [{**boundary(5), "compactMetadata": m} for m in (None, [], {"preservedMessages": []}, {"preservedMessages": {"uuids": [7, "a2"]}})]
    db, chat, _ = open_chat([*loop, *odd, user("third", 6)])
    assert [c["n"] for c in sessions.turns(db, chat)["compactions"]] == [1, 2, 3, 4]
    assert texts(db, chat, 1) == ["first", "answer one"]


def test_the_summary_claude_continues_from(open_chat):
    key = "sk-ant-" + "a1" * 12
    first = {**summary(5), "message": {"role": "user", "content": [{"type": "text", "text": f"## 1. Intent\nNo PayPal. {key}"}]}}
    lines = [*chain(BEFORE), boundary(5), {"type": "attachment", "uuid": "x5", "parentUuid": "b5"}, first, *chain([user("third", 6)], "s5"), boundary(7)]
    db, chat, _ = open_chat(lines)
    text = sessions.summary_of(db, chat, 1)["text"]
    assert text.startswith("## 1. Intent\nNo PayPal.") and key not in text
    assert [c["summary"] for c in sessions.turns(db, chat)["compactions"]] == [len(text), 0]
    assert sessions.summary_of(db, chat, 2) is None and sessions.summary_of(db, chat, 3) is None
    assert "PayPal" not in " ".join(m["text"] for t in sessions.turns(db, chat)["turns"] for m in (t["prompt"], t["reply"]) if m)


def test_a_long_summary_is_whole(open_chat):
    long = {**summary(5), "message": {"role": "user", "content": "x " * 25_000 + "THE END"}}
    db, chat, _ = open_chat([*chain(BEFORE), boundary(5), long])
    assert sessions.summary_of(db, chat, 1)["text"].endswith("THE END")


def reply(tokens, n, **extra):
    d = say(f"reply {n}", n)
    d["message"] = {**d["message"], "usage": {"input_tokens": 10, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": tokens - 1010}}
    return {**d, **extra}


def test_how_much_a_compaction_freed(open_chat):
    lines = [*chain(BEFORE), boundary(5), summary(5), reply(9_000, 6, isSidechain=True), reply(149_000, 7), reply(200_000, 8), boundary(9), summary(9)]
    db, chat, _ = open_chat(lines)
    found = sessions.turns(db, chat)["compactions"]
    # Claude's first own reply after it counts, not a helper's or a later one; none yet: not known.
    assert [(c["before"], c["after"]) for c in found] == [(367_000, 149_000), (367_000, None)]


def test_a_fork_copies_the_kept_messages_after_the_summary(open_chat):
    # Their old sizes are from before the compaction: only a reply made after it counts.
    kept = [{**user("second", 3), "parentUuid": "s5"}, {**reply(360_000, 4), "parentUuid": "u3"}]
    db, chat, _ = open_chat([boundary(5, keep=["u3", "a4"]), summary(5), *kept, reply(81_000, 7)])
    assert [(c["before"], c["after"]) for c in sessions.turns(db, chat)["compactions"]] == [(367_000, 81_000)]
    db, chat, _ = open_chat([boundary(5, keep=["u3", "a4"]), summary(5), *kept])
    assert sessions.turns(db, chat)["compactions"][0]["after"] is None


def test_a_key_across_the_end_of_a_long_summary_is_hidden(open_chat):
    key = "sk-ant-" + "a1" * 12
    long = {**summary(5), "message": {"role": "user", "content": "x" * (compaction.CAP - 11) + " " + key}}
    db, chat, _ = open_chat([*chain(BEFORE), boundary(5), long])
    assert "sk-ant" not in sessions.summary_of(db, chat, 1)["text"]


@pytest.mark.parametrize("odd", [None, "367000", True, -5])
def test_an_odd_size_is_not_known(open_chat, odd):
    b = boundary(5)
    b["compactMetadata"]["preTokens"] = odd
    db, chat, _ = open_chat([*chain(BEFORE), b, summary(5), reply(149_000, 7)])
    assert sessions.turns(db, chat)["compactions"][0]["before"] is None


def test_api(open_chat, tmp_path):
    db, chat, homes = open_chat([*chain(BEFORE), boundary(5, keep=["u3", "a4"]), summary(5)])
    c = TestClient(create_app("tok", 8111, homes=homes, db_path=db), base_url="http://127.0.0.1:8111", headers={"X-Wellkept-Token": "tok"})
    assert [m["text"] for m in c.get(f"/api/chats/hidden?chat={chat}&n=1").json()["messages"]] == ["first", "answer one"]
    assert "continued" in c.get(f"/api/chats/summary?chat={chat}&n=1").json()["text"]
    assert c.get(f"/api/chats/summary?chat={chat}&n=2").status_code == 404
    assert c.get(f"/api/chats/hidden?chat={chat}&n=2").status_code == 404
    assert c.get("/api/chats/hidden?chat=999&n=1").status_code == 404
