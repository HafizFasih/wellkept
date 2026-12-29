"""Fork a chat at the end of a turn (measured). Every file here lives in tmp_path.

A fork is a prefix of the chat's active chain (what the model sees next), written like native
/branch: uuids kept, new sessionId + forkedFrom on every line, compaction re-linked, no
api-request / session-owner / ai-title / file-history lines, a "(Fork)" custom-title.
"""

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wellkept import index, writes
from wellkept.features import fork, sessions
from wellkept.homes import Home
from wellkept.server import create_app

FIX = Path(__file__).resolve().parent / "fixtures" / "cc-2.1.355" / "fork"
REAL_DIR = "-home-user-projects-potshop"
REAL = "00000000-0000-0000-0000-000000000000"
PROJ = "-home-user-projects-demo"
SIMPLE = "11111111-0000-4000-8000-000000000001"
COMPACT = "22222222-0000-4000-8000-000000000002"
ZERO = "00000000-0000-0000-0000-000000000000"

# --- synthetic chats in the shapes Claude Code writes ----------------------------------------------------

_clock = [0]


def line(type_, uuid, parent, sid, **kw) -> dict:
    _clock[0] += 1
    return {
        "parentUuid": parent,
        "isSidechain": False,
        "userType": "external",
        "cwd": "/home/user/projects/demo",
        "sessionId": sid,
        "version": "2.1.355",
        "gitBranch": "main",
        "type": type_,
        "uuid": uuid,
        "timestamp": f"2026-12-20T10:{_clock[0] // 60:02d}:{_clock[0] % 60:02d}.000Z",
        **kw,
    }


def prompt(u, p, sid, text):
    return line(
        "user", u, p, sid, message={"role": "user", "content": text}, promptId="p-" + u
    )


def reply(u, p, sid, text):
    return line(
        "assistant",
        u,
        p,
        sid,
        message={
            "role": "assistant",
            "model": "m",
            "content": [{"type": "text", "text": text}],
        },
    )


def tool_call(u, p, sid):
    return line(
        "assistant",
        u,
        p,
        sid,
        message={
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "t-" + u,
                    "name": "Bash",
                    "input": {"command": "ls"},
                }
            ],
        },
    )


def tool_result(u, p, sid):
    return line(
        "user",
        u,
        p,
        sid,
        message={
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "t-" + p, "content": "ok"}
            ],
        },
    )


def noise(sid) -> list[dict]:
    """Lines native /branch leaves out (no uuid, account ids, request copies...)."""
    return [
        {
            "type": "session-owner",
            "accountUuid": ZERO,
            "organizationUuid": ZERO,
            "via": "login",
            "sessionId": sid,
        },
        {"type": "permission-mode", "permissionMode": "default", "sessionId": sid},
        {"type": "api-request", "id": "r1", "tail": ["h1"], "sessionId": sid},
        {
            "type": "api-request-blob",
            "hash": "h1",
            "message": {"role": "user", "content": "secret request copy"},
            "sessionId": sid,
        },
        {
            "type": "file-history-snapshot",
            "messageId": "u1",
            "snapshot": {"messageId": "u1", "trackedFileBackups": {}},
        },
        {"type": "last-prompt", "leafUuid": "a4", "sessionId": sid},
    ]


def simple_chat() -> list[dict]:
    s = SIMPLE
    return [
        *noise(s)[:2],
        prompt("u1", None, s, "first question about kilns"),
        tool_call("a1", "u1", s),
        tool_result("r1", "a1", s),
        reply("a2", "r1", s, "answer one"),
        line("system", "s1", "a2", s, subtype="turn_duration", durationMs=10),
        prompt("u2", "s1", s, "second question"),
        reply("a3", "u2", s, "answer two"),
        line(
            "user",
            "side1",
            "u2",
            s,
            isSidechain=True,
            message={"role": "user", "content": "sidechain line"},
        ),
        prompt(
            "old2", "a3", s, "a prompt that was rewound"
        ),  # abandoned branch: not on the active chain
        reply("old3", "old2", s, "rewound answer"),
        prompt("u3", "a3", s, "third question"),
        tool_call("a4", "u3", s),
        tool_result("r4", "a4", s),
        reply("a5", "r4", s, "answer three"),
        {"type": "ai-title", "aiTitle": "Kiln questions", "sessionId": s},
        *noise(s)[2:],
    ]


def compacted_chat() -> list[dict]:
    """Compaction stored in place (seen in a real 6.4 MB chat): the kept messages h..t stay before the
    boundary with their old parents, so they must be re-linked: h -> summary, c1 -> t."""
    s = COMPACT
    return [
        prompt("x1", None, s, "early prompt"),
        reply("x2", "x1", s, "early answer"),
        prompt("x3", "x2", s, "kept prompt"),
        reply("h", "x3", s, "kept answer"),
        line(
            "user",
            "t",
            "h",
            s,
            isMeta=True,
            message={"role": "user", "content": "caveat"},
        ),
        line(
            "system",
            "B",
            None,
            s,
            subtype="compact_boundary",
            content="Conversation compacted",
            level="info",
            logicalParentUuid="t",
            compactMetadata={
                "trigger": "auto",
                "preservedSegment": {
                    "headUuid": "h",
                    "anchorUuid": "S",
                    "tailUuid": "t",
                },
            },
        ),
        line("attachment", "at1", "B", s, attachment={"type": "x"}),
        line(
            "user",
            "S",
            "at1",
            s,
            isCompactSummary=True,
            message={"role": "user", "content": "summary of the chat"},
        ),
        line("attachment", "c1", "S", s, attachment={"type": "x"}),
        prompt("y1", "c1", s, "after compaction"),
        reply("y2", "y1", s, "after answer"),
        prompt("y3", "y2", s, "later question"),
        reply("y4", "y3", s, "later answer"),
        {"type": "ai-title", "aiTitle": "Compacted chat", "sessionId": s},
    ]


def write_chat(path: Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"".join(
            (json.dumps(o, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
            for o in lines
        )
    )


# --- fixtures -------------------------------------------------------------------------------------


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    root = tmp_path / "wslhome"
    cfg = root / ".claude"
    shutil.copytree(FIX / REAL_DIR, cfg / "projects" / REAL_DIR)
    write_chat(cfg / "projects" / PROJ / f"{SIMPLE}.jsonl", simple_chat())
    write_chat(cfg / "projects" / PROJ / f"{COMPACT}.jsonl", compacted_chat())
    old = time.time() - 86400
    for f in cfg.rglob("*.jsonl"):
        os.utime(f, (old, old))
    h = Home(
        "wsl",
        "Test on WSL",
        root,
        "/home/user",
        False,
        cfg,
        posix_prefix=str(tmp_path / "fs"),
    )
    db = tmp_path / "index.db"
    index.update(db, [h])
    return {
        "homes": [h],
        "db": db,
        "cfg": cfg,
        "store": writes.ConfirmStore(),
        "tmp": tmp_path,
    }


def chat_id(env, session_id: str) -> int:
    return next(s["id"] for s in sessions.list_sessions(env["db"]) if s["session_id"] == session_id)


def chat_path(env, session_id: str, folder=PROJ) -> Path:
    return env["cfg"] / "projects" / folder / f"{session_id}.jsonl"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def make_fork(
    env, session_id, cut, folder=PROJ, acks=None
) -> tuple[dict, list[dict], Path]:
    """Preview + apply; checks the original is byte-identical. Returns (result, fork lines, fork path)."""
    orig = chat_path(env, session_id, folder)
    before = sha(orig)
    p = fork.preview(
        env["homes"], env["db"], chat_id(env, session_id), cut, env["store"]
    )
    r = fork.apply(
        env["store"],
        p["confirm_id"],
        acks if acks is not None else [w["code"] for w in p["warnings"]],
    )
    assert sha(orig) == before  # original never touched
    path = orig.parent / f"{r['fork_id']}.jsonl"
    return r, [json.loads(x) for x in path.read_bytes().splitlines()], path


def check_shape(
    lines: list[dict], fork_id: str, source_id: str, title: str
) -> list[dict]:
    """Every rule of a native fork; returns the copied message lines."""
    *msgs, last = lines
    assert last == {
        "type": "custom-title",
        "customTitle": f"{title} (Fork)",
        "sessionId": fork_id,
    }
    assert all(o["sessionId"] == fork_id for o in msgs)
    assert all(
        o["forkedFrom"] == {"sessionId": source_id, "messageUuid": o["uuid"]}
        for o in msgs
    )
    ids = [o["uuid"] for o in msgs]
    assert len(ids) == len(set(ids))
    assert (
        sum(o["parentUuid"] is None for o in msgs) == 1
        and msgs[0]["parentUuid"] is None
    )
    assert all(
        o["parentUuid"] in ids[:k] for k, o in enumerate(msgs) if k
    )  # parents come first, none dangling
    assert not any(o.get("isSidechain") for o in msgs)
    banned = {
        "session-owner",
        "api-request",
        "api-request-blob",
        "api-request-shape",
        "api-request-route",
        "ai-title",
        "file-history-snapshot",
        "permission-mode",
        "last-prompt",
    }
    assert not any(o["type"] in banned for o in lines)
    assert not any("accountUuid" in o for o in lines)
    return msgs


# --- what gets copied ------------------------------------------------------------------------------


def test_simple_chat_cut_at_end_of_turn_two(env):
    r, lines, _ = make_fork(env, SIMPLE, "a3")
    msgs = check_shape(lines, r["fork_id"], SIMPLE, "Kiln questions")
    assert [o["uuid"] for o in msgs] == ["u1", "a1", "r1", "a2", "s1", "u2", "a3"]
    src = {o.get("uuid"): o for o in map(json.loads, chat_path(env, SIMPLE).read_bytes().splitlines())}  # as written on disk
    for o in msgs:  # everything else on the line is copied untouched
        assert {k: v for k, v in o.items() if k not in ("sessionId", "forkedFrom")} == {
            k: v for k, v in src[o["uuid"]].items() if k != "sessionId"
        }


def test_compacted_chat_is_relinked_like_native_branch(env):
    r, lines, _ = make_fork(env, COMPACT, "y4")
    msgs = check_shape(lines, r["fork_id"], COMPACT, "Compacted chat")
    assert [o["uuid"] for o in msgs] == [
        "B",
        "at1",
        "S",
        "h",
        "t",
        "c1",
        "y1",
        "y2",
        "y3",
        "y4",
    ]
    parents = {o["uuid"]: o["parentUuid"] for o in msgs}
    assert parents["h"] == "S" and parents["c1"] == "t"  # the two native re-links
    src = {o.get("uuid"): o for o in map(json.loads, chat_path(env, COMPACT).read_bytes().splitlines())}  # as written on disk
    assert all(
        parents[u] == src[u]["parentUuid"] for u in parents if u not in ("h", "c1")
    )
    assert (
        next(o for o in msgs if o["uuid"] == "B")["compactMetadata"]
        == src["B"]["compactMetadata"]
    )


def test_cut_right_after_compaction(env):
    r, lines, _ = make_fork(
        env, COMPACT, "h"
    )  # the kept answer: last turn end before any new prompt
    msgs = check_shape(lines, r["fork_id"], COMPACT, "Compacted chat")
    assert [o["uuid"] for o in msgs] == ["B", "at1", "S", "h"] and msgs[-1][
        "parentUuid"
    ] == "S"


def test_cut_at_first_turn_after_compaction(env):
    _, lines, _ = make_fork(env, COMPACT, "y2")
    assert [o["uuid"] for o in lines[:-1]] == [
        "B",
        "at1",
        "S",
        "h",
        "t",
        "c1",
        "y1",
        "y2",
    ]


def test_real_chat_with_subagents_matches_native_branch(env):
    native = json.loads((FIX / "native-branch.json").read_text())
    orig = chat_path(env, REAL, REAL_DIR)
    sub = orig.with_suffix("") / "subagents"
    sub_before = {p.name: sha(p) for p in sub.iterdir()}
    t = fork.timeline(env["homes"], env["db"], chat_id(env, REAL))
    cut = [i["cut"] for i in t["items"] if i["kind"] == "turn" and i["cut"]][-1]
    r, lines, path = make_fork(env, REAL, cut, folder=REAL_DIR)
    src_title = [
        json.loads(x) for x in orig.read_bytes().splitlines() if b'"ai-title"' in x
    ][-1]["aiTitle"]
    msgs = check_shape(lines, r["fork_id"], REAL, src_title)
    want = native["order"][: native["order"].index(cut) + 1]
    assert [o["uuid"] for o in msgs] == want
    src = {o.get("uuid"): o for o in map(json.loads, orig.read_bytes().splitlines())}
    assert all(
        o["parentUuid"]
        == native["relinked"].get(o["uuid"], src[o["uuid"]]["parentUuid"])
        for o in msgs
    )
    assert {
        p.name: sha(p) for p in sub.iterdir()
    } == sub_before  # subagent files untouched
    assert not path.with_suffix("").exists()  # no sidecar folder, no subagents copied


# --- which cut points are allowed ------------------------------------------------------------------


def test_timeline_lists_turns_and_cut_points(env):
    t = fork.timeline(env["homes"], env["db"], chat_id(env, SIMPLE))
    turns = [i for i in t["items"] if i["kind"] == "turn"]
    assert [i["prompt"] for i in turns] == [
        "first question about kilns",
        "second question",
        "third question",
    ]
    assert [i["cut"] for i in turns] == ["a2", "a3", "a5"] and turns[1][
        "reply"
    ] == "answer two"
    # "View in chat" finds the turn by its first line.
    assert [i["at"] for i in turns] == ["u1", "u2", "u3"]
    assert "rewound" not in json.dumps(t) and "sidechain line" not in json.dumps(t)
    assert (
        str(env["tmp"]) not in json.dumps(t) and t["chat"]["title"] == "Kiln questions"
    )


def test_timeline_marks_the_compaction(env):
    t = fork.timeline(env["homes"], env["db"], chat_id(env, COMPACT))
    kinds = [i["kind"] for i in t["items"]]
    assert kinds[0] == "compaction" and [
        i["cut"] for i in t["items"] if i["kind"] == "turn"
    ] == ["h", "y2", "y4"]


@pytest.mark.parametrize("cut", ["a1", "r1", "u2", "a4", "side1", "old3", "nope", "s1"])
def test_only_turn_ends_on_the_active_chain_can_be_cut(env, cut):
    with pytest.raises(writes.WriteRefused):
        fork.preview(env["homes"], env["db"], chat_id(env, SIMPLE), cut, env["store"])


def test_broken_chain_is_refused(env):
    p = chat_path(env, SIMPLE)
    lines = simple_chat()
    next(o for o in lines if o.get("uuid") == "u2")["parentUuid"] = "missing-line"
    write_chat(p, lines)
    with pytest.raises(writes.WriteRefused, match="broken"):
        fork.timeline(env["homes"], env["db"], chat_id(env, SIMPLE))
    with pytest.raises(writes.WriteRefused, match="broken"):
        fork.preview(env["homes"], env["db"], chat_id(env, SIMPLE), "a3", env["store"])


def test_unknown_chat_or_path_outside_the_homes_is_not_found(env, tmp_path):
    with pytest.raises(writes.NotFound):
        fork.timeline(env["homes"], env["db"], 99999)
    import sqlite3

    outside = tmp_path / "elsewhere.jsonl"
    write_chat(outside, simple_chat())
    con = sqlite3.connect(env["db"])
    con.execute(
        "UPDATE sessions SET path = ? WHERE session_id = ?", (str(outside), SIMPLE)
    )
    con.commit()
    con.close()
    with pytest.raises(writes.NotFound):
        fork.timeline(env["homes"], env["db"], chat_id(env, SIMPLE))


# --- preview -> confirm -> apply -> undo -----------------------------------------------------------


def test_preview_writes_nothing_and_confirm_is_one_time(env):
    folder = chat_path(env, SIMPLE).parent
    before = sorted(p.name for p in folder.iterdir())
    p = fork.preview(env["homes"], env["db"], chat_id(env, SIMPLE), "a3", env["store"])
    assert (
        p["title"] == "Kiln questions (Fork)"
        and p["turn"] == 2
        and p["messages"] == 7
        and p["warnings"] == []
    )
    assert sorted(x.name for x in folder.iterdir()) == before
    fork.apply(env["store"], p["confirm_id"], [])
    with pytest.raises(writes.WriteRefused):
        fork.apply(env["store"], p["confirm_id"], [])
    assert len(list(folder.glob("*.jsonl"))) == len(before) + 1


def test_original_growing_after_preview_is_fine(env):
    p = fork.preview(env["homes"], env["db"], chat_id(env, SIMPLE), "a3", env["store"])
    with open(
        chat_path(env, SIMPLE), "ab"
    ) as f:  # the chat is still open and gets a new turn
        f.write((json.dumps(prompt("u9", "a5", SIMPLE, "new")) + "\n").encode())
    r = fork.apply(env["store"], p["confirm_id"], [])
    assert r["fork_id"]


def test_original_rewritten_after_preview_is_refused(env):
    p = fork.preview(env["homes"], env["db"], chat_id(env, SIMPLE), "a3", env["store"])
    lines = simple_chat()
    next(o for o in lines if o.get("uuid") == "a2")["message"]["content"][0]["text"] = (
        "edited"
    )
    write_chat(chat_path(env, SIMPLE), lines)
    with pytest.raises(writes.WriteRefused, match="changed"):
        fork.apply(env["store"], p["confirm_id"], [])


def test_untested_version_needs_extra_confirm(env):
    newer = (
        env["cfg"] / "projects" / PROJ / "99999999-0000-4000-8000-000000000009.jsonl"
    )
    newer.write_text(
        '{"type":"user","version":"2.9.0","message":{"role":"user","content":"x"}}\n'
    )
    p = fork.preview(env["homes"], env["db"], chat_id(env, SIMPLE), "a3", env["store"])
    assert [w["code"] for w in p["warnings"]] == ["untested_version"]
    with pytest.raises(writes.WriteRefused):
        fork.apply(env["store"], p["confirm_id"], [])


def test_the_fork_of_a_chat_whose_project_is_gone_resumes_without_cd(env):
    r, _, _ = make_fork(env, SIMPLE, "a3")
    assert r["resume"] == f"claude --resume {r['fork_id']}"


def test_apply_returns_resume_command_for_the_fork(env):
    (env["homes"][0].root / "projects" / "demo").mkdir(parents=True)
    r, _, _ = make_fork(env, SIMPLE, "a3")
    assert (
        r["resume"]
        == f"cd '/home/user/projects/demo' && claude --resume {r['fork_id']}"
    )
    assert r["title"] == "Kiln questions (Fork)" and str(env["tmp"]) not in json.dumps(
        r
    )


def test_undo_moves_the_fork_to_trash(env):
    r, _, path = make_fork(env, SIMPLE, "a3")
    assert [f["id"] for f in fork.list_forks()] == [r["fork_id"]]
    u = fork.preview_undo(env["store"], r["fork_id"])
    assert u["warnings"] == []
    fork.apply_undo(env["store"], u["confirm_id"], [])
    assert not path.exists() and fork.list_forks() == []
    trashed = [
        d
        for d in writes.trash_root().iterdir()
        if (d / f"{r['fork_id']}.jsonl").exists()
    ]
    assert len(trashed) == 1 and writes.read_manifest(trashed[0])["kind"] == "fork"


def test_undo_of_a_fork_you_used_needs_extra_confirm(env):
    r, _, path = make_fork(env, SIMPLE, "a3")
    with open(path, "ab") as f:  # the user resumed the fork and chatted in it
        f.write(b'{"type":"cost-state","sessionId":"x"}\n')
    u = fork.preview_undo(env["store"], r["fork_id"])
    assert {w["code"] for w in u["warnings"]} == {"changed", "chat_open"}
    with pytest.raises(writes.WriteRefused):
        fork.apply_undo(env["store"], u["confirm_id"], ["changed"])
    u = fork.preview_undo(env["store"], r["fork_id"])
    fork.apply_undo(env["store"], u["confirm_id"], ["changed", "chat_open"])
    assert not path.exists()


def test_undo_of_unknown_fork_is_not_found(env):
    for bad in ["../x", "", "11111111-0000-4000-8000-000000000001"]:
        with pytest.raises(writes.NotFound):
            fork.preview_undo(env["store"], bad)


def test_fork_never_runs_claude(env, monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("the fork must not start a process")

    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(os, "system", boom)
    r, _, _ = make_fork(env, COMPACT, "y4")
    fork.apply_undo(
        env["store"], fork.preview_undo(env["store"], r["fork_id"])["confirm_id"], []
    )


# --- session finder with forks ---------------------------------------------------------------------


def test_same_uuid_in_two_chats_gives_two_results(env):
    r, _, _ = make_fork(env, SIMPLE, "a3")
    index.update(env["db"], env["homes"])
    hits = sessions.search(env["db"], "kilns")
    assert {h["session"]["session_id"] for h in hits} == {SIMPLE, r["fork_id"]}
    assert len({h["message_id"] for h in hits}) == 2
    for h in hits:
        assert (
            sessions.context(env["db"], h["message_id"])["session"]["session_id"]
            == h["session"]["session_id"]
        )


def test_finder_shows_the_fork_title(env):
    r, _, _ = make_fork(env, SIMPLE, "a3")
    index.update(env["db"], env["homes"])
    s = next(
        s for s in sessions.list_sessions(env["db"]) if s["session_id"] == r["fork_id"]
    )
    assert s["title"] == "Kiln questions (Fork)"


# --- API --------------------------------------------------------------------------------------------


def test_api_timeline_fork_and_undo(env):
    app = create_app("tok", 48123, homes=env["homes"], db_path=env["db"])
    c = TestClient(app, base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    cid = chat_id(env, SIMPLE)
    t = c.get(f"/api/chats/timeline?chat={cid}", headers=h)
    assert t.status_code == 200 and str(env["tmp"]) not in t.text
    assert (
        c.post(
            "/api/chats/fork/preview",
            json={"chat": cid, "cut": "a3"},
            headers={"X-Wellkept-Token": "tok", "Origin": "http://evil.example"},
        ).status_code
        == 403
    )
    p = c.post(
        "/api/chats/fork/preview", json={"chat": cid, "cut": "a3"}, headers=h
    ).json()
    a = c.post(
        "/api/chats/fork/apply",
        json={"confirm_id": p["confirm_id"], "acknowledged": []},
        headers=h,
    )
    assert a.status_code == 200 and str(env["tmp"]) not in a.text
    forks = c.get("/api/chats/forks", headers=h).json()["items"]
    assert [f["id"] for f in forks] == [a.json()["fork_id"]] and str(
        env["tmp"]
    ) not in json.dumps(forks)
    u = c.post(
        "/api/chats/fork/undo/preview", json={"fork_id": forks[0]["id"]}, headers=h
    ).json()
    assert (
        c.post(
            "/api/chats/fork/undo/apply",
            json={"confirm_id": u["confirm_id"], "acknowledged": []},
            headers=h,
        ).status_code
        == 200
    )
    assert c.get("/api/chats/timeline?chat=99999", headers=h).status_code == 404
    assert (
        c.post(
            "/api/chats/fork/preview", json={"chat": cid, "cut": "a1"}, headers=h
        ).status_code
        == 409
    )


# --- review fixes -------------------------------------------------------------------------------------


def test_chat_ending_right_after_compaction_keeps_the_kept_messages(env):
    lines = [o for o in compacted_chat() if o.get("uuid") not in ("c1", "y1", "y2", "y3", "y4")]  # file ends at the summary
    write_chat(chat_path(env, COMPACT), lines)
    t = fork.timeline(env["homes"], env["db"], chat_id(env, COMPACT))
    assert [i["cut"] for i in t["items"] if i["kind"] == "turn"] == ["h"]
    _, out, _ = make_fork(env, COMPACT, "h")
    assert [o["uuid"] for o in out[:-1]] == ["B", "at1", "S", "h"] and out[-2]["parentUuid"] == "S"


def test_chat_from_an_untested_version_needs_extra_confirm(env):
    lines = simple_chat()
    for o in lines:
        if "version" in o:
            o["version"] = "2.1.321"
    write_chat(chat_path(env, SIMPLE), lines)
    old, newer = time.time() - 7 * 86400, time.time() - 3600
    os.utime(chat_path(env, SIMPLE), (old, old))
    os.utime(chat_path(env, COMPACT), (newer, newer))  # the home itself is on the tested version
    p = fork.preview(env["homes"], env["db"], chat_id(env, SIMPLE), "a3", env["store"])
    assert [w["code"] for w in p["warnings"]] == ["untested_version"] and "2.1.321" in p["warnings"][0]["text"]


def test_failed_record_write_leaves_no_fork_behind(env, monkeypatch):
    folder = chat_path(env, SIMPLE).parent
    before = sorted(x.name for x in folder.iterdir())
    p = fork.preview(env["homes"], env["db"], chat_id(env, SIMPLE), "a3", env["store"])

    def full(path, data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(writes, "write_private", full)
    with pytest.raises(OSError):
        fork.apply(env["store"], p["confirm_id"], [])
    assert sorted(x.name for x in folder.iterdir()) == before


def test_synthetic_or_error_replies_are_not_cut_points(env):
    lines = simple_chat()
    err = line("assistant", "e1", "a3", SIMPLE, isApiErrorMessage=True,
               message={"role": "assistant", "model": "<synthetic>", "content": [{"type": "text", "text": "API Error: overloaded"}]})
    u3 = next(o for o in lines if o.get("uuid") == "u3")
    u3["parentUuid"] = "e1"
    lines.insert(lines.index(u3), err)
    write_chat(chat_path(env, SIMPLE), lines)
    turns = [i for i in fork.timeline(env["homes"], env["db"], chat_id(env, SIMPLE))["items"] if i["kind"] == "turn"]
    assert turns[1]["cut"] == "a3" and turns[1]["reply"] == "answer two"


def test_image_only_prompt_is_its_own_turn(env):
    lines = simple_chat()
    u2 = next(o for o in lines if o.get("uuid") == "u2")
    u2["message"]["content"] = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}}]
    write_chat(chat_path(env, SIMPLE), lines)
    turns = [i for i in fork.timeline(env["homes"], env["db"], chat_id(env, SIMPLE))["items"] if i["kind"] == "turn"]
    assert [i["cut"] for i in turns] == ["a2", "a3", "a5"]
    assert turns[0]["reply"] == "answer one" and turns[1]["prompt"] == "(an image or file, no text)"


def test_request_copy_lines_are_never_parsed(env, monkeypatch):
    real = json.loads
    seen = []

    def spy(s, *a, **kw):
        seen.append(s if isinstance(s, bytes) else s.encode())
        return real(s, *a, **kw)

    monkeypatch.setattr(fork.json, "loads", spy)
    fork.timeline(env["homes"], env["db"], chat_id(env, SIMPLE))
    assert seen and not any(s.startswith(b'{"type":"api-request') for s in seen)


def test_fork_list_carries_the_resume_command(env):
    r, _, _ = make_fork(env, SIMPLE, "a3")
    assert fork.list_forks()[0]["resume"] == r["resume"]


def test_a_write_during_indexing_is_indexed_afterwards(env, monkeypatch, request):
    import threading
    started, release = threading.Event(), threading.Event()
    real = index.update
    calls = []

    def slow(db, homes, progress=lambda d, t: None):
        calls.append(1)
        out = real(db, homes, progress)  # this pass has listed (and indexed) the files already
        if len(calls) == 1:
            started.set()
            release.wait(5)  # ...and is still "running" while the fork is written
        return out

    monkeypatch.setattr(index, "update", slow)
    app = create_app("tok", 48123, homes=env["homes"], db_path=env["db"], index_on_start=True)
    request.addfinalizer(app.close)
    c = TestClient(app, base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    assert started.wait(5)  # the startup index is still running
    p = c.post("/api/chats/fork/preview", json={"chat": chat_id(env, SIMPLE), "cut": "a3"}, headers=h).json()
    r = c.post("/api/chats/fork/apply", json={"confirm_id": p["confirm_id"], "acknowledged": []}, headers=h).json()
    release.set()
    for _ in range(100):
        if any(s["session_id"] == r["fork_id"] for s in sessions.list_sessions(env["db"])):
            break
        time.sleep(0.05)
    assert any(s["session_id"] == r["fork_id"] for s in sessions.list_sessions(env["db"]))


def test_kept_turn_opens_at_its_first_visible_line():
    # After a compaction the kept segment can start with a thinking-only line, which the search
    # index skips: "View in chat" must point at the first line with text or a tool call.
    chain = [
        ({"type": "system", "subtype": "compact_boundary", "uuid": "b"}, None),
        ({"type": "assistant", "uuid": "k1", "message": {"content": [{"type": "thinking", "thinking": "hm"}]}}, None),
        ({"type": "assistant", "uuid": "k2", "message": {"content": [{"type": "text", "text": "kept reply"}]}}, None),
        ({"type": "user", "uuid": "p1", "message": {"role": "user", "content": "next question"}}, None),
        ({"type": "assistant", "uuid": "k3", "message": {"content": [{"type": "text", "text": "answer"}]}}, None),
    ]
    items = [i for i in fork.turns(chain) if i["kind"] == "turn"]
    assert [i["at"] for i in items] == ["k2", "p1"]


def test_half_an_emoji_is_forked_exactly_and_shown_safely(env):
    """Text cut in the middle of an emoji. The page can't be sent half a character; the fork keeps it."""
    lines = simple_chat()
    for o in lines:
        if o.get("type") == "user" and isinstance((o.get("message") or {}).get("content"), str):
            o["message"]["content"] = "cut \ud83d here"
    p = env["cfg"] / "projects" / PROJ / f"{SIMPLE}.jsonl"
    p.write_text("".join(json.dumps(o) + "\n" for o in lines))  # json.dumps escapes it, like Claude Code
    index.update(env["db"], env["homes"])
    c = TestClient(create_app("tok", 48123, homes=env["homes"], db_path=env["db"]), base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    cid = chat_id(env, SIMPLE)
    t = c.get(f"/api/chats/timeline?chat={cid}", headers=h).json()
    assert t["items"][0]["prompt"] == "cut \ufffd here"
    p1 = c.post("/api/chats/fork/preview", json={"chat": cid, "cut": "a3"}, headers=h).json()
    a = c.post("/api/chats/fork/apply", json={"confirm_id": p1["confirm_id"], "acknowledged": []}, headers=h)
    assert a.status_code == 200
    raw = (p.parent / f"{a.json()['fork_id']}.jsonl").read_bytes()
    assert rb"cut \ud83d here" in raw
    assert json.loads(raw.splitlines()[0])["message"]["content"] == "cut \ud83d here"


def test_a_line_nested_too_deep_does_not_break_the_timeline(env):
    p = env["cfg"] / "projects" / PROJ / f"{SIMPLE}.jsonl"
    with p.open("a") as f:
        f.write('{"type":"progress","x":' + "[" * 200_000 + "]" * 200_000 + "}\n")
    assert fork.timeline(env["homes"], env["db"], chat_id(env, SIMPLE))["items"]
