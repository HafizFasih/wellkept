"""Session finder. FTS5 index of transcripts in both homes, search, filters, context, resume."""

import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wellkept import index, wsl
from wellkept.features import sessions
from wellkept.homes import Home
from wellkept.server import create_app

FIX = Path(__file__).resolve().parent / "fixtures" / "cc-2.1.355" / "homes"
A = "aaaa1111-0000-4000-8000-000000000001"
B = "bbbb2222-0000-4000-8000-000000000002"
C = "cccc3333-0000-4000-8000-000000000003"


@pytest.fixture
def homes(tmp_path):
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
def db(tmp_path, homes):
    path = tmp_path / "index.db"
    index.update(path, homes)
    return path


def wsl_chat(homes):
    return (
        homes[0].config_dir / "projects" / "-home-user-projects-wellkept" / f"{A}.jsonl"
    )


def ids(hits):
    return {h["session"]["session_id"] for h in hits}


# --- index -----------------------------------------------------------------------------------


def test_indexes_top_level_chats_in_both_homes(db):
    found = {(s["home"], s["session_id"]) for s in sessions.list_sessions(db)}
    assert {("wsl", A), ("wsl", B), ("windows", C)} <= found
    assert (
        len(found) == 5
    )  # + the two scrubbed real chats; subagent files are not chats


def test_titles_use_last_ai_title_then_first_prompt(db):
    by = {s["session_id"]: s for s in sessions.list_sessions(db)}
    assert by[A]["title"] == "Kiln firing and cobalt glaze"
    assert by[B]["title"].startswith("Price list for teapots")
    assert by[C]["title"] == "Teapot handles"


def test_session_facts(db):
    a = next(s for s in sessions.list_sessions(db) if s["session_id"] == A)
    assert a["cwd"] == "/home/user/projects/wellkept"
    assert a["branches"] == ["feature/glaze", "main"]
    assert a["started"].startswith("2026-12-01") and a["ended"].startswith("2026-12-05")
    assert a["version_last"] == "2.1.355" and a["bad_lines"] == 1
    assert (a["messages"], a["tools"]) == (4, 1)  # what you and Claude wrote; a tool and its result are one tool


def test_scrubbed_real_chats_parse(db):
    zero = "00000000-0000-0000-0000-000000000000"  # the scrubber zeroes UUIDs in file names
    real = [s for s in sessions.list_sessions(db) if s["session_id"] == zero]
    assert {s["home"] for s in real} == {"wsl", "windows"}
    assert all(s["bad_lines"] == 0 for s in real)
    assert {s["version_last"] for s in real} <= {"2.1.321", "2.1.353", None}  # a chat with no messages has no version


# --- search ----------------------------------------------------------------------------------


def test_search_finds_messages_in_both_homes(db):
    hits = sessions.search(db, "kiln")
    assert {A, C} <= ids(hits)
    h = next(h for h in hits if h["session"]["session_id"] == C)
    assert (
        "\x02kiln\x03" in h["snippet"].lower()
        and h["role"] == "user"
        and h["message_id"]
    )


def test_prefix_and_tool_input_are_searchable(db):
    assert ids(sessions.search(db, "porcel")) == {A}
    hit = sessions.search(db, "kilnlogs")[0]
    assert hit["kind"] == "tool"


@pytest.mark.parametrize(
    "word",
    [
        "thoughtword",
        "blobword",
        "attachword",
        "metaword",
        "summaryword",
        "subagentword",
        "tailword",
    ],
)
def test_words_that_must_never_be_found(db, word):
    assert sessions.search(db, word) == []


def test_long_tool_output_is_capped(db):
    assert ids(sessions.search(db, "headword")) == {A}  # start of the output is kept


@pytest.mark.parametrize(
    "q", ['"kiln', "kiln OR", "*", "(", "NEAR(", "kiln:", "-", "AND", ""]
)
def test_search_syntax_never_errors(db, q):
    sessions.search(db, q)


# --- filters ---------------------------------------------------------------------------------


def test_filter_by_home(db):
    assert ids(sessions.search(db, "kiln", home="windows")) == {C}


def test_filter_by_project(db):
    assert ids(sessions.search(db, "glaze", project="/mnt/d/projects/shop")) == {B}


def test_filter_by_branch(db):
    hits = sessions.search(db, "glaze", branch="feature/glaze")
    assert ids(hits) == {A} and all(h["branch"] == "feature/glaze" for h in hits)


def test_filter_by_date(db):
    assert ids(sessions.search(db, "kiln", since="2026-12-02")) == {C}
    assert ids(sessions.search(db, "kiln", until="2026-12-02")) == {A}


def test_facets_list_projects_branches_homes(db):
    f = sessions.facets(db)
    assert "/mnt/d/projects/shop" in [p["cwd"] for p in f["projects"]]
    assert {"main", "feature/glaze"} <= set(f["branches"])
    assert set(f["homes"]) == {"wsl", "windows"}


def test_branch_list_follows_the_chosen_project(db):
    # Picking a project narrows the Branch list to the branches used there.
    everything = set(sessions.facets(db)["branches"])
    mine = set(sessions.facets(db, project="/home/user/projects/wellkept")["branches"])
    assert mine == {"feature/glaze", "main"}
    assert "feature/glaze" not in sessions.facets(db, project="/mnt/d/projects/shop")["branches"]
    assert mine <= everything
    assert sessions.facets(db, project="/nowhere")["branches"] == []
    # The project list itself never narrows: you can always switch to another project.
    assert sessions.facets(db, project="/nowhere")["projects"] == sessions.facets(db)["projects"]


def test_list_sessions_with_filters_and_no_query(db):
    assert [
        s["session_id"]
        for s in sessions.list_sessions(
            db, home="windows", project="D:\\projects\\shop"
        )
    ] == [C]


def test_chats_in_the_order_you_choose(tmp_path, homes):
    folder = homes[0].config_dir / "projects" / "-home-user-projects-order"
    folder.mkdir(parents=True)
    for name, day, n in (("banana", 3, 1), ("Apple", 1, 5), ("cherry", 2, 3)):
        lines = [
            {"type": "user", "uuid": f"{name}{i}", "timestamp": f"2027-01-0{day}T10:00:0{i}Z", "cwd": "/home/user/projects/order", "message": {"role": "user", "content": f"{name} zebra"}}
            for i in range(n)
        ]
        (folder / f"{name}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    db = tmp_path / "order.db"
    index.update(db, homes)

    def chats(**kw):
        return [s["session_id"] for s in sessions.list_sessions(db, project="/home/user/projects/order", **kw)]

    assert chats() == chats(sort="latest") == chats(sort="rubbish'; --") == ["banana", "cherry", "Apple"]
    assert chats(sort="messages") == ["Apple", "cherry", "banana"]
    assert chats(sort="name") == ["Apple", "banana", "cherry"]
    con = sqlite3.connect(db)  # tools don't make a long conversation
    con.executemany("INSERT INTO messages(session,seq,role,kind) SELECT id, ?, 'assistant', 'tool' FROM sessions WHERE session_id='banana'", [(n,) for n in range(50, 70)])
    con.commit()
    con.close()
    assert chats(sort="messages") == ["Apple", "cherry", "banana"]
    assert [(s["messages"], s["tools"]) for s in sessions.list_sessions(db, project="/home/user/projects/order")] == [(1, 20), (3, 0), (5, 0)]
    # The limit comes after the order: the longest of all chats, not the longest of the newest ones.
    assert chats(sort="messages", limit=1) == ["Apple"]
    hits = sessions.search(db, "zebra", sort="latest")
    assert len(hits) == 9 and [h["ts"] for h in hits] == sorted((h["ts"] for h in hits), reverse=True)
    assert sessions.search(db, "zebra", sort="latest", limit=1)[0]["session"]["session_id"] == "banana"
    assert sessions.search(db, "zebra", sort="messages") == sessions.search(db, "zebra")  # a search has no such order


# --- context and resume ----------------------------------------------------------------------


def test_context_around_a_message(db):
    hit = sessions.search(db, "cobalt", branch="feature/glaze")[0]
    ctx = sessions.context(db, hit["message_id"], around=2)
    texts = [m["text"] for m in ctx["messages"]]
    target = next(m for m in ctx["messages"] if m["target"])
    assert "cobalt" in target["text"].lower()
    assert texts.index(target["text"]) > 0  # earlier messages come first
    assert ctx["session"]["session_id"] == A


def test_context_unknown_message_is_none(db):
    assert sessions.context(db, 999_999) is None


def test_resume_command_per_home(db):
    by = {s["session_id"]: s for s in sessions.list_sessions(db)}
    assert (
        by[A]["resume"] == f"cd '/home/user/projects/wellkept' && claude --resume {A}"
    )
    assert by[C]["resume"] == f"cd 'D:\\projects\\shop'; claude --resume {C}"


def test_resume_quotes_single_quotes_in_path():
    s = {"home_windows": False, "cwd": "/home/user/it's here", "session_id": A}
    assert (
        sessions.resume_command(s)
        == f"cd '/home/user/it'\\''s here' && claude --resume {A}"
    )


# --- incremental -----------------------------------------------------------------------------


def test_second_run_reads_nothing(tmp_path, homes, db):
    stats = index.update(db, homes)
    assert stats["indexed"] == 0 and stats["unchanged"] == 5


def test_changed_file_is_reindexed_without_duplicates(homes, db):
    before = len(sessions.search(db, "kiln"))
    f = wsl_chat(homes)
    with f.open("a") as fh:
        fh.write(
            '{"type":"user","uuid":"99999999-0000-4000-8000-000000000000","timestamp":"2026-12-06T00:00:00Z",'
            f'"sessionId":"{A}","cwd":"/home/user/projects/wellkept","gitBranch":"main",'
            '"message":{"role":"user","content":"newword about the kiln"}}\n'
        )
    stats = index.update(db, homes)
    assert stats["indexed"] == 1
    assert ids(sessions.search(db, "newword")) == {A}
    assert len(sessions.search(db, "kiln")) == before + 1


def test_deleted_file_drops_its_chat(homes, db):
    os.remove(wsl_chat(homes))
    stats = index.update(db, homes)
    assert stats["removed"] == 1 and A not in ids(sessions.search(db, "kiln"))


# --- safety ----------------------------------------------------------------------------------


def test_symlinks_are_not_followed(tmp_path, homes):
    outside = tmp_path / "outside.jsonl"
    outside.write_text(
        '{"type":"user","uuid":"u1","timestamp":"2026-12-01T00:00:00Z","message":{"role":"user","content":"outsideword"}}\n'
    )
    proj = homes[0].config_dir / "projects" / "-home-user-projects-wellkept"
    (proj / "11111111-0000-4000-8000-000000000000.jsonl").symlink_to(outside)
    (proj / "22222222-0000-4000-8000-000000000000.jsonl").symlink_to(
        proj / f"{A}.jsonl"
    )
    path = tmp_path / "i.db"
    index.update(path, homes)
    assert sessions.search(path, "outsideword") == []
    assert len(sessions.list_sessions(path)) == 5


def test_secrets_are_redacted_before_indexing(tmp_path, homes):
    token = "sk-ant-" + "api03-" + "a1b2c3d4e5f6g7h8i9j0"
    proj = homes[0].config_dir / "projects" / "-home-user-projects-wellkept"
    (proj / "33333333-0000-4000-8000-000000000000.jsonl").write_text(
        '{"type":"user","uuid":"u1","timestamp":"2026-12-01T00:00:00Z","cwd":"/home/user/projects/wellkept",'
        f'"message":{{"role":"user","content":"secretword {token}"}}}}\n'
    )
    path = tmp_path / "i.db"
    index.update(path, homes)
    hit = sessions.search(path, "secretword")[0]
    assert token not in hit["snippet"]
    assert token.encode() not in path.read_bytes()


def test_identity_fields_are_never_stored(db):
    con = sqlite3.connect(db)
    dump = "\n".join(con.iterdump())
    assert "accountUuid" not in dump and "organizationUuid" not in dump


def test_db_file_is_private(db):
    if os.name != "nt":
        assert (db.stat().st_mode & 0o777) == 0o600


# --- API -------------------------------------------------------------------------------------


def test_chats_api(tmp_path, homes):
    app = create_app("tok", 48123, homes=homes, db_path=tmp_path / "api.db")
    c = TestClient(app, base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok"}
    assert c.get("/api/chats?q=kiln").status_code == 401
    assert (
        c.post(
            "/api/chats/reindex", headers={**h, "Origin": "http://127.0.0.1:48123"}
        ).status_code
        == 200
    )
    r = c.get("/api/chats", params={"q": "kiln", "home": "windows"}, headers=h).json()
    assert [x["session"]["session_id"] for x in r["hits"]] == [C]
    assert "path" not in str(r).lower()  # no file paths leave the server
    m = c.get(
        "/api/chats/message", params={"id": r["hits"][0]["message_id"]}, headers=h
    )
    assert m.status_code == 200 and m.json()["session"]["resume"].endswith(C)
    assert (
        c.get("/api/chats/message", params={"id": 999999}, headers=h).status_code == 404
    )
    assert c.get("/api/chats", headers=h).json()["sessions"]


def test_opening_a_chat_from_the_list(db):
    a = next(s for s in sessions.list_sessions(db) if s["session_id"] == A)
    ctx = sessions.opening(db, a["id"], count=3)
    assert [m["role"] for m in ctx["messages"]] == ["user", "assistant", "assistant"]
    assert ctx["has_after"] and not ctx["has_before"] and not any(m["target"] for m in ctx["messages"])
    assert sessions.opening(db, 999_999) is None


def test_context_size_is_capped_in_the_api(tmp_path, homes):
    c = TestClient(create_app("tok", 48123, homes=homes, db_path=tmp_path / "api.db"), base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok"}
    c.post("/api/chats/reindex", headers={**h, "Origin": "http://127.0.0.1:48123"})
    hit = c.get("/api/chats", params={"q": "cobalt"}, headers=h).json()["hits"][0]
    r = c.get("/api/chats/message", params={"id": hit["message_id"], "around": 10_000}, headers=h)
    assert r.status_code == 200 and len(r.json()["messages"]) <= 81
    assert c.get("/api/chats/open", params={"chat": hit["session"]["id"]}, headers=h).status_code == 200
    assert c.get("/api/chats/open", params={"chat": 999_999}, headers=h).status_code == 404


def test_conversation_ranks_above_tool_output(db):
    hits = sessions.search(db, "kiln")
    kinds = [h["kind"] for h in hits]
    assert kinds == sorted(kinds, key=lambda k: k == "tool")


# --- local timezone (dashboard sends the user's local midnight as a UTC instant) -------------


def late_chat(homes):
    """A message at 20:30 UTC on 1 Dec = 01:30 on 2 Dec for a user at UTC+5."""
    proj = homes[0].config_dir / "projects" / "-home-user-projects-wellkept"
    (proj / "44444444-0000-4000-8000-000000000000.jsonl").write_text(
        '{"type":"user","uuid":"u1","timestamp":"2026-12-01T20:30:00Z","cwd":"/home/user/projects/wellkept",'
        '"gitBranch":"main","message":{"role":"user","content":"midnightword"}}\n'
    )


def test_date_filters_follow_the_users_timezone_around_midnight(tmp_path, homes):
    late_chat(homes)
    path = tmp_path / "i.db"
    index.update(path, homes)
    # UTC+5: local 2 Dec starts at 1 Dec 19:00 UTC, local 3 Dec at 2 Dec 19:00 UTC.
    dec2 = dict(since="2026-12-01T19:00:00.000Z", until="2026-12-02T19:00:00.000Z")
    dec1 = dict(since="2026-11-30T19:00:00.000Z", until="2026-12-01T19:00:00.000Z")
    assert len(sessions.search(path, "midnightword", **dec2)) == 1
    assert sessions.search(path, "midnightword", **dec1) == []
    # The same message by bare (UTC) dates is on 1 Dec.
    assert len(sessions.search(path, "midnightword", since="2026-12-01", until="2026-12-01")) == 1
    # And a user at UTC-8 sees it on 1 Dec local (1 Dec 08:00 UTC .. 2 Dec 08:00 UTC).
    assert len(sessions.search(path, "midnightword", since="2026-12-01T08:00:00.000Z", until="2026-12-02T08:00:00.000Z")) == 1


def test_until_is_exclusive_at_the_exact_instant(tmp_path, homes):
    late_chat(homes)
    path = tmp_path / "i.db"
    index.update(path, homes)
    assert sessions.search(path, "midnightword", until="2026-12-01T20:30:00.000Z") == []
    assert len(sessions.search(path, "midnightword", since="2026-12-01T20:30:00.000Z")) == 1


def test_session_list_date_filter_uses_instants(tmp_path, homes):
    late_chat(homes)
    path = tmp_path / "i.db"
    index.update(path, homes)
    ids_dec2 = {s["session_id"] for s in sessions.list_sessions(path, since="2026-12-01T19:00:00.000Z", until="2026-12-02T19:00:00.000Z")}
    assert "44444444-0000-4000-8000-000000000000" in ids_dec2


@pytest.mark.parametrize(
    "raw, want",
    [
        ("2026-12-01T20:30:00Z", "2026-12-01T20:30:00.000Z"),
        ("2026-12-01T20:30:00.5Z", "2026-12-01T20:30:00.500Z"),
        ("2026-12-02T01:30:00+05:00", "2026-12-01T20:30:00.000Z"),
        ("not a time", None),
        (None, None),
    ],
)
def test_timestamps_are_normalised_to_utc(raw, want):
    from wellkept.parse.transcript import utc

    assert utc(raw) == want


def test_bad_date_filters_are_ignored(db):
    assert sessions.search(db, "kiln", since="garbage") == sessions.search(db, "kiln")


# --- regressions from /code-review #2 --------------------------------------------------------


@pytest.mark.parametrize(
    "cwd, windows, want_cd",
    [
        ("D:\\proj$(Start-Process calc)", True, "cd 'D:\\proj$(Start-Process calc)';"),
        ("D:\\it's `here` $env:X", True, "cd 'D:\\it''s `here` $env:X';"),
        ("/home/user/$(rm -rf ~)", False, "cd '/home/user/$(rm -rf ~)' &&"),
    ],
)
def test_resume_command_never_expands_folder_names(cwd, windows, want_cd):
    cmd = sessions.resume_command({"home_windows": windows, "cwd": cwd, "session_id": A})
    assert cmd.startswith(want_cd) and cmd.endswith(f"claude --resume {A}")


@pytest.mark.parametrize("windows", [True, False])
def test_resume_command_quotes_a_non_uuid_session_id(windows):
    cmd = sessions.resume_command({"home_windows": windows, "cwd": "/x", "session_id": "x;rm -rf ~"})
    assert cmd.endswith("claude --resume 'x;rm -rf ~'")


def test_secret_crossing_the_cap_is_redacted(tmp_path, homes):
    from wellkept.parse import transcript

    key = "Zq9" + "x7Kp2" * 8  # 43 chars, letters + digits: a generic token
    out = "y" * (transcript.TOOL_CAP - 25) + " " + key + " tail"
    proj = homes[0].config_dir / "projects" / "-home-user-projects-wellkept"
    (proj / "55555555-0000-4000-8000-000000000000.jsonl").write_text(
        '{"type":"user","uuid":"u1","timestamp":"2026-12-01T00:00:00Z","cwd":"/home/user/projects/wellkept",'
        '"message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"t","content":"' + out + '"}]}}\n'
    )
    path = tmp_path / "i.db"
    index.update(path, homes)
    assert key[:20].encode() not in path.read_bytes()


def test_one_unreadable_file_does_not_stop_the_run(tmp_path, homes, monkeypatch):
    from wellkept.parse import transcript

    real = transcript.parse

    def locked(p):
        if p.stem == B:
            raise PermissionError("locked by another process")
        return real(p)

    monkeypatch.setattr(transcript, "parse", locked)
    path = tmp_path / "i.db"
    stats = index.update(path, homes)
    assert stats["unreadable"] == 1 and stats["indexed"] == 4
    assert ids(sessions.search(path, "kiln")) == {A, C}
    monkeypatch.setattr(transcript, "parse", real)
    assert index.update(path, homes)["indexed"] == 1  # picked up once readable


def test_unreadable_changed_file_keeps_its_old_copy(tmp_path, homes, db, monkeypatch):
    from wellkept.parse import transcript

    with wsl_chat(homes).open("a") as fh:
        fh.write("\n")
    monkeypatch.setattr(transcript, "parse", lambda p: (_ for _ in ()).throw(PermissionError("locked")))
    assert index.update(db, homes)["unreadable"] == 1
    assert A in ids(sessions.search(db, "porcelain"))  # rolled back, not dropped


def test_readers_on_an_index_that_is_not_built_yet(tmp_path):
    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")  # the file exists before the tables do
    assert sessions.facets(empty) == {"projects": [], "branches": [], "homes": [], "imported": 0}
    assert sessions.list_sessions(empty) == [] and sessions.search(empty, "kiln") == []
    assert sessions.context(empty, 1) is None and sessions.opening(empty, 1) is None


def test_context_when_its_chat_was_dropped_meanwhile(db):
    hit = sessions.search(db, "cobalt")[0]
    con = sqlite3.connect(db)
    con.execute("DELETE FROM sessions WHERE id = ?", (hit["session"]["id"],))  # what a reindex does mid-way
    con.commit()
    con.close()
    assert sessions.context(db, hit["message_id"]) is None


def test_schema_change_rebuilds_in_one_step(tmp_path, homes, db):
    con = sqlite3.connect(db)
    con.execute("UPDATE meta SET value = '0' WHERE key = 'schema'")
    con.commit()
    con.close()
    stats = index.update(db, homes)
    assert stats["indexed"] == 5 and len(sessions.list_sessions(db)) == 5


# --- Desktop chats and folders that are gone -------------------------------------


def made(homes, tmp_path, entrypoints, cwd="/home/user/shop", home=0):
    """One chat whose lines carry these entry points; returns it as the Chats page gets it."""
    h = homes[home]
    d = h.config_dir / "projects" / "-made"
    d.mkdir(parents=True, exist_ok=True)
    sid = "dddd4444-0000-4000-8000-000000000004"
    lines = [
        {"type": "user" if i % 2 == 0 else "assistant", "uuid": f"u{i}", "timestamp": f"2026-12-07T10:00:0{i}Z", "cwd": cwd, "message": {"role": "user" if i % 2 == 0 else "assistant", "content": f"zebra {i}"}, **({"entrypoint": e} if e else {})}
        for i, e in enumerate(entrypoints)
    ]
    (d / f"{sid}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    db = tmp_path / "made.db"
    index.update(db, homes)
    rows = sessions.mark_gone(homes, sessions.list_sessions(db))
    return next(s for s in rows if s["session_id"] == sid)


@pytest.mark.parametrize(
    "entrypoints, app",
    [
        (["claude-desktop"] * 3, "desktop"),
        (["claude-desktop-3p"] * 3, "desktop"),
        (["claude-desktop", "claude-desktop", "cli"], "desktop"),  # went on in the terminal
        (["cli", "cli", "claude-desktop"], "desktop"),  # picked up in Desktop
        (["cli", "claude-desktop", "cli"], None),  # Claude Code looks at the first and the last line only (measured)
        (["local-agent"] * 2, "cowork"),
        (["cli", "sdk-cli"], None),
        ([None, None], None),  # an old chat that doesn't say
        ([7, ["x"]], None),
    ],
)
def test_which_app_a_chat_is_from(homes, tmp_path, entrypoints, app):
    assert made(homes, tmp_path, entrypoints)["app"] == app


def test_the_index_is_rebuilt_to_learn_the_app():
    assert index.SCHEMA >= 21


def test_a_chat_whose_folder_is_gone_resumes_without_cd(homes, tmp_path):
    s = made(homes, tmp_path, ["cli"])
    assert s["gone"] is True and s["resume"] == f"claude --resume {s['session_id']}"
    (homes[0].root / "shop").mkdir()
    s = made(homes, tmp_path, ["cli"])
    assert s["gone"] is False and s["resume"].startswith("cd '/home/user/shop' && ")


def test_a_drive_that_isnt_there_is_not_a_folder_that_is_gone(homes, tmp_path):
    drive = tmp_path / "fs" / "mnt" / "e"
    for cwd, home in (("E:\\work\\shop", 1), ("/mnt/e/work/shop", 0)):
        shutil.rmtree(drive.parent, ignore_errors=True)
        assert made(homes, tmp_path, ["cli"], cwd, home)["gone"] is False
        drive.mkdir(parents=True)  # WSL keeps an empty folder for a drive that isn't connected
        assert made(homes, tmp_path, ["cli"], cwd, home)["gone"] is False
        (drive / "music").mkdir()
        assert made(homes, tmp_path, ["cli"], cwd, home)["gone"] is True
        (homes[home].root / ".claude" / "projects" / "-made").joinpath("dddd4444-0000-4000-8000-000000000004.jsonl").unlink()


def test_a_place_wellkept_cant_look_at_is_never_called_gone(homes, tmp_path, monkeypatch):
    s = made(homes, tmp_path, ["cli"], "\\\\wsl.localhost\\Ubuntu\\home\\user\\shop", 1)  # a Windows chat in a WSL folder
    assert s["gone"] is False and s["resume"].startswith("cd ")

    def no(_):
        raise PermissionError

    monkeypatch.setattr(sessions.fs, "is_dir", no)
    assert sessions.folder_gone(homes[0], "/home/user/shop") is False


def test_a_chat_that_doesnt_say_where_it_ran_has_no_cd():
    s = {"home_windows": False, "cwd": "-home-user-shop", "session_id": A}  # its folder name under projects/
    assert sessions.resume_command(s) == f"claude --resume {A}"


def test_every_chat_answer_of_the_server_knows_the_folder_is_gone(tmp_path, homes):
    made(homes, tmp_path, ["claude-desktop"])
    app = create_app("tok", 48123, homes=homes, db_path=tmp_path / "made.db")
    c = TestClient(app, base_url="http://127.0.0.1:48123", headers={"X-Wellkept-Token": "tok"})
    hit = c.get("/api/chats", params={"q": "zebra"}).json()["hits"][0]
    chat = hit["session"]["id"]
    seen = [
        hit["session"],
        next(s for s in c.get("/api/chats").json()["sessions"] if s["id"] == chat),
        c.get("/api/chats/message", params={"id": hit["message_id"]}).json()["session"],
        c.get("/api/chats/open", params={"chat": chat}).json()["session"],
        c.get("/api/chats/turns", params={"chat": chat}).json()["session"],
    ]
    assert [(s["gone"], s["app"], s["resume"][:15]) for s in seen] == [(True, "desktop", "claude --resume")] * 5


# --- found in review, 2026-12-26


def swallows(monkeypatch):
    """Python 3.14's Path.is_dir() says False for every error; before, only for "not there"."""
    import os

    monkeypatch.setattr(Path, "is_dir", lambda p: os.path.isdir(p))
    monkeypatch.setattr(Path, "is_file", lambda p: os.path.isfile(p))
    monkeypatch.setattr(Path, "exists", lambda p: os.path.exists(p))


def test_a_network_folder_seen_from_wsl_is_never_called_gone(homes):
    for cwd in ("//wsl.localhost/Ubuntu/home/user/shop", "\\\\wsl.localhost\\Ubuntu\\home\\user", "//server/share/shop", "\\/server/share/shop"):
        assert sessions.folder_gone(homes[1], cwd) is False, cwd


def on_windows(tmp_path, monkeypatch):
    """The Windows home as wellkept on native Windows has it, with the share \\\\pc\\work at tmp/share."""
    from wellkept.homes import Home

    h = Home("windows", "Windows", tmp_path / "winhome", "C:\\Users\\user", True, tmp_path / "winhome/.claude")
    real = Home.local

    def local(self, p, extra_vars=None):
        q = p.replace("\\", "/")
        return tmp_path / "share" / q[len("//pc/work") :].strip("/") if q.startswith("//pc/work") else real(self, p, extra_vars)

    monkeypatch.setattr(Home, "local", local)
    return h


def test_on_windows_a_folder_on_a_share_is_gone_only_while_the_share_is_there(tmp_path, monkeypatch):
    h = on_windows(tmp_path, monkeypatch)
    for cwd in ("\\\\pc\\work\\shop", "//pc/work/shop"):
        shutil.rmtree(tmp_path / "share", ignore_errors=True)
        assert sessions.folder_gone(h, cwd) is False
        (tmp_path / "share" / "other").mkdir(parents=True)
        assert sessions.folder_gone(h, cwd) is True
        (tmp_path / "share" / "shop").mkdir()
        assert sessions.folder_gone(h, cwd) is False


def test_a_wsl_folder_behind_a_linux_link_is_not_gone(homes, tmp_path, monkeypatch):
    """Windows can't follow it, so there it looks as if nothing is there."""
    link = homes[0].root / "shop"
    link.symlink_to(tmp_path / "not-reachable-from-windows")
    monkeypatch.setattr(wsl, "distro_of", lambda p: "Ubuntu")
    monkeypatch.setattr(wsl, "check", lambda p: None)
    assert sessions.folder_gone(homes[0], "/home/user/shop") is False
    assert sessions.folder_gone(homes[0], "/home/user/shop/web") is False
    assert sessions.folder_gone(homes[0], "/home/user/other") is True


def test_a_folder_that_may_not_be_looked_into_is_not_gone_on_python_3_14(homes, monkeypatch):
    locked = homes[0].root / "locked"
    (locked / "shop").mkdir(parents=True)
    swallows(monkeypatch)
    locked.chmod(0)
    try:
        assert sessions.folder_gone(homes[0], "/home/user/locked/shop") is False
    finally:
        locked.chmod(0o700)


def test_a_drive_that_doesnt_answer_never_holds_up_the_chats(homes, monkeypatch):
    import threading
    import time

    real, let_go, asked = sessions.folder_gone, threading.Event(), []

    def look(h, cwd):
        if cwd.startswith("Z:"):
            asked.append(cwd)
            let_go.wait(20)
        return real(h, cwd)

    monkeypatch.setattr(sessions, "folder_gone", look)
    rows = lambda: [{"home": h, "cwd": c, "session_id": A, "home_windows": h == "windows"} for h, c in (("windows", "Z:\\work"), ("wsl", "/home/user/none"))]
    before = set(threading.enumerate())
    try:
        start = time.monotonic()
        first = sessions.mark_gone(homes, rows())
        second = sessions.mark_gone(homes, rows())
        assert time.monotonic() - start < 5
        assert [s["gone"] for s in first] == [s["gone"] for s in second] == [False, True]
        assert first[0]["resume"].startswith("cd ")
        assert len(asked) == 1  # still waiting for the first look, so no second one
    finally:
        let_go.set()
        for th in set(threading.enumerate()) - before:
            th.join(5)


def test_a_new_index_can_be_opened_by_several_at_once(tmp_path):
    """SQLite doesn't wait when two switch a new file to WAL together: one got "database is locked"."""
    import threading

    wrong = []
    for i in range(60):
        gate = threading.Barrier(4)

        def look(db=tmp_path / f"{i}.db", gate=gate):
            gate.wait()
            try:
                index.connect(db).close()
            except sqlite3.OperationalError as e:
                wrong.append(str(e))

        threads = [threading.Thread(target=look) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert wrong == []


def test_a_tool_output_without_text_keeps_its_place_and_lines_stay_lines(tmp_path):
    """Else the page shows the next output under this call, and "\\nLisbon" is searched as "nLisbon"."""
    from wellkept.parse import transcript

    f = tmp_path / "c.jsonl"
    content = [{"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "ls\nLisbon"}}]
    f.write_text("".join(json.dumps({"type": t, "uuid": u, "timestamp": "2026-12-01T10:00:00Z", "message": {"role": t, "content": c}}) + "\n" for t, u, c in [
        ("user", "1", "Go"), ("assistant", "2", content), ("user", "3", [{"type": "tool_result", "tool_use_id": "a", "content": [{"type": "image"}]}])]))
    assert [m.text for m in transcript.parse(f).messages] == ["Go", 'Bash {"command": "ls\nLisbon"}', "\u2014"]


# --- one odd chat never stops the others -----------------------------------------------------------

HALF = '{"type":"user","uuid":"u1","timestamp":"2026-12-01T00:00:00Z","cwd":"/home/user/projects/wellkept","message":{"role":"user","content":"%s"}}\n'
DEEP = '{"type":"user","message":' + "[" * 200_000 + "]" * 200_000 + "}\n"


def odd_chat(homes, text: str, name: str = "00000000-0000-4000-8000-0000000000aa"):
    """Sorted before the other chats of its folder, so an update that stops there never reaches them."""
    p = homes[0].config_dir / "projects" / "-home-user-projects-wellkept" / f"{name}.jsonl"
    p.write_text(text)
    return p


def test_half_an_emoji_does_not_stop_the_index(tmp_path, homes):
    """Output cut in the middle of an emoji leaves half a character, which SQLite can't store."""
    odd_chat(homes, HALF % r"sliced \ud83d glaze, whole \ud83d\ude00 glaze")
    path = tmp_path / "i.db"
    stats = index.update(path, homes)
    assert stats["indexed"] == 6 and stats["unreadable"] == 0
    [hit] = sessions.search(path, "sliced")
    text = next(m["text"] for m in sessions.context(path, hit["message_id"])["messages"] if m["target"])
    assert text == "sliced \ufffd glaze, whole \U0001f600 glaze"


def test_half_an_emoji_written_as_raw_bytes(tmp_path, homes):
    p = odd_chat(homes, "")
    p.write_bytes((HALF % "sliced XX glaze").encode().replace(b"XX", b"\xed\xa0\xbd"))
    path = tmp_path / "i.db"
    assert index.update(path, homes)["indexed"] == 6
    assert len(sessions.search(path, "sliced")) == 1


def test_a_line_nested_too_deep_costs_only_that_line_and_the_page_says_so(tmp_path, homes, capsys):
    p = odd_chat(homes, DEEP + HALF % "porcelain spoon")
    path = tmp_path / "i.db"
    stats = index.update(path, homes)
    assert stats["indexed"] == 6 and stats["unreadable"] == 1
    assert p.stem in capsys.readouterr().err
    again = index.update(path, homes)  # nothing is read anew, but the line is still missing
    assert again["indexed"] == 0 and again["unreadable"] == 1
    assert index.skipped(path) == {"wsl": 1}
    [chat] = [s for s in sessions.list_sessions(path) if s["session_id"].endswith("aa")]
    assert chat["bad_lines"] == 1 and chat["messages"] == 1


def test_a_chat_that_trips_the_reader_is_skipped_and_counted(tmp_path, homes, monkeypatch, capsys):
    from wellkept.parse import transcript

    real = transcript.parse
    monkeypatch.setattr(transcript, "parse", lambda p: {}["secret words"] if p.stem == A else real(p))
    path = tmp_path / "i.db"
    stats = index.update(path, homes)
    assert stats["unreadable"] == 1 and stats["indexed"] == 4
    err = capsys.readouterr().err
    assert A in err and "KeyError" in err  # which one, for the log
    assert "secret words" not in err  # but never what it says


def test_an_index_that_cant_be_written_is_an_error_not_a_skipped_chat(tmp_path, homes, monkeypatch):
    monkeypatch.setattr(index, "_add", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("database or disk is full")))
    with pytest.raises(sqlite3.OperationalError):
        index.update(tmp_path / "i.db", homes)


def test_a_chat_deleted_meanwhile_or_in_a_stopped_wsl_is_not_counted(tmp_path, homes, monkeypatch):
    from wellkept.parse import transcript

    real = transcript.parse
    why = {A: FileNotFoundError("gone"), B: wsl.Stopped("Ubuntu")}

    def parse(p):
        if p.stem in why:
            raise why[p.stem]
        return real(p)

    monkeypatch.setattr(transcript, "parse", parse)
    stats = index.update(tmp_path / "i.db", homes)
    assert stats["unreadable"] == 0 and stats["indexed"] == 3


def test_an_odd_subagent_file_counts_its_chat_once(tmp_path, homes, monkeypatch):
    from wellkept.parse import usage

    side = wsl_chat(homes).with_suffix("") / "subagents"
    side.mkdir(parents=True, exist_ok=True)
    for n in "xyz":
        (side / f"agent-{n}.jsonl").write_text(HALF % "hi")
    real = usage.subagent

    def subagent(f, chat):
        if f.stem in ("agent-x", "agent-y"):
            raise TypeError("odd")
        return real(f, chat)

    monkeypatch.setattr(usage, "subagent", subagent)
    stats = index.update(tmp_path / "i.db", homes)
    assert stats["unreadable"] == 1 and stats["indexed"] == 5
    monkeypatch.setattr(usage, "subagent", real)
    assert index.update(tmp_path / "i.db", homes)["unreadable"] == 0  # tried again, and all is well


def test_a_subagent_line_nested_too_deep_counts_its_chat(tmp_path, homes):
    side = wsl_chat(homes).with_suffix("") / "subagents"
    side.mkdir(parents=True, exist_ok=True)
    (side / "agent-x.jsonl").write_text(DEEP.replace('"user"', '"assistant"'))
    for _ in range(2):
        assert index.update(tmp_path / "i.db", homes)["unreadable"] == 1


def test_half_a_last_line_is_no_lost_line(tmp_path, homes):
    """Claude Code is writing it right now."""
    odd_chat(homes, HALF % "porcelain spoon" + '{"type":"assis')
    assert index.update(tmp_path / "i.db", homes)["unreadable"] == 0


def test_the_page_is_told_how_many_chats_were_skipped(tmp_path, homes, monkeypatch):
    from wellkept.parse import transcript

    real = transcript.parse
    monkeypatch.setattr(transcript, "parse", lambda p: {}["x"] if p.stem == A else real(p))
    c = TestClient(create_app(token="t", port=48123, homes=homes, db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:48123")
    head = {"X-Wellkept-Token": "t", "Origin": "http://127.0.0.1:48123"}
    c.post("/api/chats/reindex", headers=head)
    assert c.get("/api/chats", headers=head).json()["index"]["last"]["unreadable"] == 1
