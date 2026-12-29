"""Version & behaviour watch. Read-only: version, model, effort, cache and advisor model per
reply, from every transcript in both homes; changes found by rules, never by a model."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wellkept import index
from wellkept.features import watch
from wellkept.homes import Home
from wellkept.parse import transcript
from wellkept.server import create_app

ACCOUNT = "9f1c2d3e-aaaa-4bbb-8ccc-0123456789ab"  # identity field: must never come out


def reply(
    ts,
    version="2.1.353",
    model="claude-opus-5-5",
    effort="medium",
    cache="1h",
    advisor="claude-opus-5-5",
    requested=None,
    **extra,
):
    d = {
        "type": "assistant",
        "uuid": f"u-{ts}",
        "timestamp": ts,
        "cwd": "/home/user/projects/app",
        "version": version,
        "requestedModel": requested or model,
        "effort": effort,
        "promptCacheRequested": cache,
        "advisorModel": advisor,
        "accountUuid": ACCOUNT,
        "message": {
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": "ok"}],
        },
    }
    d.update(extra)
    return {k: v for k, v in d.items() if v is not None}


def prompt(ts, text="hello"):
    return {
        "type": "user",
        "uuid": f"p-{ts}",
        "timestamp": ts,
        "cwd": "/home/user/projects/app",
        "version": "2.1.353",
        "message": {"role": "user", "content": text},
    }


def write(
    home: Home, session: str, lines: list, folder="-home-user-projects-app"
) -> Path:
    p = home.config_dir / "projects" / folder / f"{session}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return p


def make_home(tmp_path, hid="wsl", label="Test on WSL", windows=False) -> Home:
    root = tmp_path / hid
    (root / ".claude" / "projects").mkdir(parents=True)
    return Home(
        hid,
        label,
        root,
        "C:\\Users\\user" if windows else "/home/user",
        windows,
        root / ".claude",
    )


@pytest.fixture
def wsl(tmp_path):
    return make_home(tmp_path)


@pytest.fixture
def win(tmp_path):
    return make_home(tmp_path, "windows", "Windows", True)


def build(tmp_path, homes):
    db = tmp_path / "index.db"
    index.update(db, homes)
    return db


# --- parsing -----------------------------------------------------------------------------------


def test_runs_group_same_values_within_an_hour(wsl):
    p = write(
        wsl,
        "s1",
        [
            prompt("2026-12-01T10:00:00Z"),
            reply("2026-12-01T10:00:05Z"),
            reply("2026-12-01T10:20:00Z"),
            reply("2026-12-01T10:59:59Z"),
        ],
    )
    runs = transcript.parse(p).runs
    assert len(runs) == 1
    r = runs[0]
    assert (r.first, r.last, r.n) == (
        "2026-12-01T10:00:05.000Z",
        "2026-12-01T10:59:59.000Z",
        3,
    )
    assert (r.version, r.requested_model, r.model, r.effort, r.cache, r.advisor) == (
        "2.1.353",
        "claude-opus-5-5",
        "claude-opus-5-5",
        "medium",
        "1h",
        "claude-opus-5-5",
    )


def test_runs_break_on_a_new_hour_or_a_new_value(wsl):
    p = write(
        wsl,
        "s1",
        [
            reply("2026-12-01T10:50:00Z"),
            reply("2026-12-01T11:05:00Z"),
            reply("2026-12-01T11:06:00Z", effort="high"),
        ],
    )
    runs = transcript.parse(p).runs
    assert [(r.first[:16], r.n, r.effort) for r in runs] == [
        ("2026-12-01T10:50", 1, "medium"),
        ("2026-12-01T11:05", 1, "medium"),
        ("2026-12-01T11:06", 1, "high"),
    ]


def test_runs_skip_synthetic_sidechain_untimed_and_request_copies(wsl):
    p = write(
        wsl,
        "s1",
        [
            reply("2026-12-01T10:00:00Z", model="<synthetic>"),
            reply("2026-12-01T10:01:00Z", isSidechain=True, effort="low"),
            {k: v for k, v in reply("x").items() if k != "timestamp"},
            {
                "type": "api-request-blob",
                "hash": "h",
                "message": {"model": "claude-haiku-5-5"},
            },
            reply("2026-12-01T10:02:00Z"),
        ],
    )
    runs = transcript.parse(p).runs
    assert [(r.n, r.effort, r.model) for r in runs] == [
        (1, "medium", "claude-opus-5-5")
    ]


def test_runs_keep_only_short_plain_values(wsl):
    p = write(
        wsl,
        "s1",
        [
            reply(
                "2026-12-01T10:00:00Z",
                effort={"level": "high"},
                cache="x" * 200,
                advisor="bad\nvalue<script>",
            )
        ],
    )
    r = transcript.parse(p).runs[0]
    assert (r.effort, r.cache, r.advisor) == (None, None, None)
    assert r.model == "claude-opus-5-5"


def test_runs_from_old_versions_without_the_fields(wsl):
    old = {
        "type": "assistant",
        "uuid": "o",
        "timestamp": "2026-11-01T09:00:00Z",
        "version": "2.1.300",
        "message": {"role": "assistant", "model": "claude-opus-5-5", "content": "hi"},
    }
    r = transcript.parse(write(wsl, "s1", [old])).runs[0]
    assert (r.version, r.model, r.requested_model, r.effort, r.cache, r.advisor) == (
        "2.1.300",
        "claude-opus-5-5",
        None,
        None,
        None,
        None,
    )


# --- index -------------------------------------------------------------------------------------


def test_index_replaces_runs_when_a_chat_changes_and_drops_them_when_it_goes(
    tmp_path, wsl
):
    p = write(wsl, "s1", [reply("2026-12-01T10:00:00Z")])
    db = build(tmp_path, [wsl])
    assert watch.summary(db)["hours"][0]["n"] == 1
    write(wsl, "s1", [reply("2026-12-01T10:00:00Z"), reply("2026-12-01T10:30:00Z")])
    index.update(db, [wsl])
    assert [h["n"] for h in watch.summary(db)["hours"]] == [2]
    p.unlink()
    index.update(db, [wsl])
    s = watch.summary(db)
    assert s["hours"] == [] and s["starts"] == []


def test_missing_index_reads_as_empty(tmp_path):
    assert watch.summary(tmp_path / "nothing.db") == {
        "starts": [],
        "changes": [],
        "updates": [],
        "hours": [],
    }


# --- summary -----------------------------------------------------------------------------------


def test_what_new_chats_start_with_per_home(tmp_path, wsl, win):
    write(
        wsl,
        "a",
        [
            reply("2026-12-01T10:00:00Z", version="2.1.353"),
            reply("2026-12-03T10:00:00Z", version="2.1.355", effort="high"),  # /effort inside this chat
        ],
    )
    write(
        win,
        "b",
        [reply("2026-12-02T10:00:00Z", version="2.1.337")],
        folder="C--Users-user",
    )
    s = watch.summary(build(tmp_path, [wsl, win]))
    cur = {c["home"]: c for c in s["starts"]}
    assert (
        cur["wsl"]["version"] == "2.1.355"
        and cur["wsl"]["effort"] == "medium"
    )
    assert (
        cur["windows"]["version"] == "2.1.337"
        and cur["windows"]["home_label"] == "Windows"
    )
    assert (
        cur["wsl"]["effort"] == "medium" and cur["wsl"]["advisor"] == "claude-opus-5-5"
    )


def script(ts, **k):
    """A chat a program started: `claude -p` writes "sdk-cli"."""
    return reply(ts, entrypoint="sdk-cli", **k)


def test_a_run_from_a_script_says_nothing_about_your_settings(tmp_path, wsl):
    # Found on a real machine: three `claude -p --model haiku` runs became "Model changed to Haiku".
    write(wsl, "a", [reply("2026-12-01T10:00:00Z", entrypoint="cli")])
    write(wsl, "b", [script("2026-12-03T10:00:00Z", version="2.1.355", model="claude-haiku-5-5")])
    s = watch.summary(build(tmp_path, [wsl]))
    assert s["changes"] == [] and s["starts"][0]["requested_model"] == "claude-opus-5-5"
    assert s["starts"][0]["version"] == "2.1.355" and s["updates"][0]["to"] == "2.1.355"  # the update is real
    assert sum(h["n"] for h in s["hours"]) == 2


def test_a_home_with_only_scripts_still_says_what_they_run_on(tmp_path, wsl):
    write(wsl, "b", [script("2026-12-03T10:00:00Z", effort="low")])
    assert watch.summary(build(tmp_path, [wsl]))["starts"][0]["effort"] == "low"


def test_a_change_says_when_it_came_right_after_an_update(tmp_path, wsl):
    write(wsl, "a", [reply("2026-12-01T10:00:00Z")])
    write(wsl, "b", [reply("2026-12-03T10:00:00Z", version="2.1.355", advisor="claude-opus-5-6")])
    write(wsl, "c", [reply("2026-12-05T10:00:00Z", version="2.1.355", advisor="claude-opus-5-6", effort="high")])
    got = {c["field"]: c["update"] for c in watch.summary(build(tmp_path, [wsl]))["changes"]}
    assert got == {"advisor": "2.1.355", "effort": None}


def test_an_old_chat_opened_again_can_show_which_update_brought_it(tmp_path, wsl):
    # On one Windows side: the first new chat came with 2.1.357, but 2.1.354 had already brought the advisor.
    write(wsl, "a", [reply("2026-12-01T10:00:00Z"), reply("2026-12-03T10:00:00Z", version="2.1.354", advisor="claude-opus-5-6")])
    write(wsl, "b", [reply("2026-12-04T10:00:00Z", version="2.1.357", advisor="claude-opus-5-6")])
    [c] = watch.summary(build(tmp_path, [wsl]))["changes"]
    assert (c["at"][:10], c["update"]) == ("2026-12-04", "2.1.354")


def test_a_value_first_chosen_inside_a_chat_is_not_put_down_to_the_update(tmp_path, wsl):
    write(wsl, "a", [reply("2026-12-01T10:00:00Z")])
    write(wsl, "b", [reply("2026-12-02T10:00:00Z", version="2.1.355"), reply("2026-12-02T10:30:00Z", version="2.1.355", effort="high")])
    write(wsl, "c", [reply("2026-12-04T10:00:00Z", version="2.1.357", effort="high")])
    [c] = watch.summary(build(tmp_path, [wsl]))["changes"]
    assert (c["field"], c["update"]) == ("effort", None)


def test_a_new_value_is_a_change_with_where_it_was_first_seen(tmp_path, wsl):
    write(
        wsl,
        "a",
        [
            prompt("2026-12-01T09:59:00Z", "first chat"),
            reply("2026-12-01T10:00:00Z", effort="high"),
        ],
    )
    write(
        wsl,
        "b",
        [
            prompt("2026-12-04T08:00:00Z", "second chat"),
            reply("2026-12-04T08:00:10Z", version="2.1.355", effort="medium"),
        ],
    )
    s = watch.summary(build(tmp_path, [wsl]))
    [c] = s["changes"]
    assert (c["field"], c["kind"], c["from"], c["to"]) == (
        "effort",
        "new",
        "high",
        "medium",
    )
    assert c["at"] == "2026-12-04T08:00:10.000Z" and c["version"] == "2.1.355"
    assert c["chat"]["title"] == "second chat" and isinstance(c["chat"]["id"], int)
    assert c["mixed_until"] is None and c["home"] == "wsl" and c["label"] == "Effort"


def test_old_chats_still_running_show_as_mixed_not_as_flapping(tmp_path, wsl):
    # 2.1.353 chats kept answering with the old advisor after 2.1.355 brought the new one.
    write(
        wsl,
        "old",
        [
            reply("2026-12-22T09:00:00Z"),
            reply("2026-12-22T15:00:00Z"),
            reply("2026-12-22T18:30:00Z"),
        ],
    )
    write(
        wsl,
        "new",
        [
            reply("2026-12-22T14:00:00Z", version="2.1.355", advisor="claude-opus-5-6"),
            reply("2026-12-22T16:00:00Z", version="2.1.355", advisor="claude-opus-5-6"),
        ],
    )
    [c] = watch.summary(build(tmp_path, [wsl]))["changes"]
    assert (c["field"], c["from"], c["to"], c["kind"]) == (
        "advisor",
        "claude-opus-5-5",
        "claude-opus-5-6",
        "new",
    )
    assert c["at"] == "2026-12-22T14:00:00.000Z"
    assert c["mixed_until"] == "2026-12-22T18:30:00.000Z"


def test_a_value_back_after_a_day_away_is_a_change(tmp_path, wsl):
    write(wsl, "a", [reply("2026-12-01T10:00:00Z", cache="1h")])
    write(
        wsl,
        "b",
        [
            reply("2026-12-02T10:00:00Z", cache="5m"),
            reply("2026-12-03T09:00:00Z", cache="5m"),
        ],
    )
    write(wsl, "c", [reply("2026-12-04T10:00:00Z", cache="1h")])
    changes = watch.summary(build(tmp_path, [wsl]))["changes"]
    assert [(c["kind"], c["from"], c["to"], c["at"][:10]) for c in changes] == [
        ("back", "5m", "1h", "2026-12-04"),
        ("new", "1h", "5m", "2026-12-02"),
    ]  # newest first


def test_a_one_off_chat_on_another_value_is_not_a_change(tmp_path, wsl):
    # e.g. `claude --model sonnet` for one chat, or /effort before the first prompt: the next new chat
    # is back on the usual value within a day, so nothing changed for the home.
    write(wsl, "a", [reply("2026-12-01T10:00:00Z", effort="high")])
    write(wsl, "b", [reply("2026-12-01T12:00:00Z", effort="medium")])
    write(wsl, "c", [reply("2026-12-01T13:00:00Z", effort="high")])
    assert watch.summary(build(tmp_path, [wsl]))["changes"] == []


def test_a_switch_back_within_an_hour_that_stays_is_not_reported_as_mixed_for_weeks(
    tmp_path, wsl
):
    # Review finding: the old value from NEW chats used to stretch "kept the old value until" forever.
    write(wsl, "a", [reply("2026-12-01T09:00:00Z", effort="medium")])
    write(wsl, "b", [reply("2026-12-01T10:00:00Z", effort="high")])
    write(
        wsl,
        "c",
        [reply("2026-12-01T11:00:00Z", effort="medium")]
        + [reply(f"2026-12-{d:02d}T11:00:00Z", effort="medium") for d in range(2, 16)],
    )
    assert watch.summary(build(tmp_path, [wsl]))["changes"] == []


def test_a_switch_back_after_days_is_its_own_change_and_new_chats_dont_stretch_mixed(
    tmp_path, wsl
):
    write(wsl, "a", [reply("2026-12-01T09:00:00Z", effort="medium")])
    write(wsl, "b", [reply("2026-12-02T10:00:00Z", effort="high")])
    write(
        wsl,
        "c",
        [reply("2026-12-05T11:00:00Z", effort="medium")]
        + [reply(f"2026-12-{d:02d}T11:00:00Z", effort="medium") for d in range(6, 20)],
    )
    changes = watch.summary(build(tmp_path, [wsl]))["changes"]
    assert [
        (c["kind"], c["from"], c["to"], c["at"][:10], c["mixed_until"]) for c in changes
    ] == [
        ("back", "high", "medium", "2026-12-05", None),
        ("new", "medium", "high", "2026-12-02", None),
    ]


def test_two_chats_on_their_own_settings_resumed_in_turn_give_one_change_not_many(
    tmp_path, wsl
):
    # Review finding: per-chat choices looked like a home flipping every time a chat was reopened.
    a = [reply("2026-12-01T10:00:00Z", effort="high")] + [
        reply(f"2026-12-{d:02d}T10:00:00Z", effort="high") for d in range(3, 20, 2)
    ]
    b = [reply("2026-12-01T11:00:00Z", effort="low")] + [
        reply(f"2026-12-{d:02d}T10:00:00Z", effort="low") for d in range(2, 20, 2)
    ]
    write(wsl, "a", a)
    write(wsl, "b", b)
    changes = watch.summary(build(tmp_path, [wsl]))["changes"]
    assert len(changes) == 1 and changes[0]["to"] == "low"


def test_a_value_changed_inside_one_chat_is_that_chats_choice(tmp_path, wsl):
    write(
        wsl,
        "a",
        [
            reply("2026-12-01T10:00:00Z", effort="medium"),
            reply("2026-12-01T10:05:00Z", effort="high"),
            reply("2026-12-03T10:00:00Z", effort="high"),
        ],
    )
    write(wsl, "b", [reply("2026-12-04T10:00:00Z", effort="medium")])
    assert watch.summary(build(tmp_path, [wsl]))["changes"] == []


def test_a_new_chat_in_a_terminal_still_on_the_old_version_does_not_undo_an_update(
    tmp_path, wsl
):
    # /clear in a Claude Code started before the update opens a new chat with the old version's values.
    write(wsl, "before", [reply("2026-12-22T09:00:00Z", version="2.1.353")])
    write(
        wsl,
        "new",
        [reply("2026-12-22T14:00:00Z", version="2.1.355", advisor="claude-opus-5-6")],
    )
    write(
        wsl,
        "clear",
        [
            reply("2026-12-22T15:00:00Z", version="2.1.353"),
            reply("2026-12-22T16:30:00Z", version="2.1.353"),
        ],
    )
    [c] = watch.summary(build(tmp_path, [wsl]))["changes"]
    assert (c["to"], c["mixed_until"]) == (
        "claude-opus-5-6",
        "2026-12-22T16:30:00.000Z",
    )


def test_missing_values_never_count_as_a_change(tmp_path, wsl):
    write(wsl, "a", [reply("2026-12-01T10:00:00Z", effort="high")])
    write(
        wsl,
        "b",
        [
            reply("2026-12-05T10:00:00Z", effort=None),
            reply("2026-12-06T10:00:00Z", effort="high"),
        ],
    )
    assert watch.summary(build(tmp_path, [wsl]))["changes"] == []


def test_model_switch_is_one_change_not_two(tmp_path, wsl):
    write(wsl, "a", [reply("2026-12-01T10:00:00Z")])
    write(wsl, "b", [reply("2026-12-02T10:00:00Z", model="claude-sonnet-5-6")])
    [c] = watch.summary(build(tmp_path, [wsl]))["changes"]
    assert (c["field"], c["from"], c["to"]) == (
        "requested_model",
        "claude-opus-5-5",
        "claude-sonnet-5-6",
    )


def test_a_different_model_answering_is_a_mismatch(tmp_path, wsl):
    write(
        wsl,
        "a",
        [
            reply(
                "2026-12-01T10:00:00Z",
                requested="claude-opus-5-5[1m]",
                model="claude-opus-5-5",
            ),  # same model, long context
            reply(
                "2026-12-01T11:00:00Z",
                requested="claude-opus-5-5",
                model="claude-opus-5-5-20261101",
            ),  # dated id
            reply(
                "2026-12-02T10:00:00Z",
                requested="claude-opus-5-5",
                model="claude-sonnet-5-6",
            ),
            reply(
                "2026-12-02T10:05:00Z",
                requested="claude-opus-5-5",
                model="claude-sonnet-5-6",
            ),
            reply(
                "2026-12-02T10:06:00Z", requested="opus", model="claude-haiku-5-5"
            ),  # alias: can't judge
        ],
    )
    changes = watch.summary(build(tmp_path, [wsl]))["changes"]
    mism = [c for c in changes if c["kind"] == "mismatch"]
    assert len(mism) == 1
    m = mism[0]
    assert (m["from"], m["to"], m["count"], m["at"], m["field"]) == (
        "claude-opus-5-5",
        "claude-sonnet-5-6",
        2,
        "2026-12-02T10:00:00.000Z",
        "model",
    )


def test_versions_are_history_not_changes(tmp_path, wsl):
    write(
        wsl,
        "a",
        [
            reply("2026-12-01T10:00:00Z", version="2.1.353"),
            reply("2026-12-03T10:00:00Z", version="2.1.355"),
        ],
    )
    s = watch.summary(build(tmp_path, [wsl]))
    assert s["changes"] == []
    assert [(u["from"], u["to"], u["at"][:10]) for u in s["updates"]] == [("2.1.353", "2.1.355", "2026-12-03")]


def test_an_older_version_in_another_terminal_is_no_update(tmp_path, wsl):
    write(wsl, "a", [reply("2026-12-01T10:00:00Z", version="2.1.355"), reply("2026-12-04T10:00:00Z", version="2.1.357")])
    write(wsl, "b", [reply("2026-12-02T10:00:00Z", version="2.1.353")])
    s = watch.summary(build(tmp_path, [wsl]))
    assert [(u["from"], u["to"]) for u in s["updates"]] == [("2.1.355", "2.1.357")]
    assert s["starts"][0]["version"] == "2.1.357"


def test_hours_add_up_across_chats_and_filter_by_home(tmp_path, wsl, win):
    write(wsl, "a", [reply("2026-12-01T10:00:00Z"), reply("2026-12-01T10:10:00Z")])
    write(wsl, "b", [reply("2026-12-01T10:40:00Z")])
    write(win, "c", [reply("2026-12-01T10:41:00Z")], folder="C--Users-user")
    db = build(tmp_path, [wsl, win])
    hours = watch.summary(db)["hours"]
    assert sorted((h["home"], h["hour"], h["n"]) for h in hours) == [
        ("windows", "2026-12-01T10", 1),
        ("wsl", "2026-12-01T10", 3),
    ]
    only = watch.summary(db, home="windows")
    assert {h["home"] for h in only["hours"]} == {"windows"} and {
        c["home"] for c in only["starts"]
    } == {"windows"}


def test_changes_are_found_per_home(tmp_path, wsl, win):
    write(wsl, "a", [reply("2026-12-01T10:00:00Z", effort="high")])
    write(
        win,
        "b",
        [reply("2026-12-02T10:00:00Z", effort="medium")],
        folder="C--Users-user",
    )
    assert watch.summary(build(tmp_path, [wsl, win]))["changes"] == []


# --- API ---------------------------------------------------------------------------------------


def test_api_needs_the_token_and_never_shows_account_fields(tmp_path, wsl):
    write(wsl, "a", [reply("2026-12-01T10:00:00Z", effort="high")])
    write(wsl, "b", [reply("2026-12-04T10:00:00Z", effort="medium")])
    app = create_app("tok", 48123, homes=[wsl], db_path=tmp_path / "api.db")
    c = TestClient(app, base_url="http://127.0.0.1:48123")
    assert c.get("/api/watch").status_code in (401, 403)
    h = {"X-Wellkept-Token": "tok"}
    c.post("/api/chats/reindex", headers={**h, "Origin": "http://127.0.0.1:48123"})
    r = c.get("/api/watch", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"index", "stopped", "sides", "starts", "changes", "updates", "hours"}
    assert body["changes"][0]["to"] == "medium"
    assert ACCOUNT not in r.text and "accountUuid" not in r.text
    assert (
        c.get("/api/watch", params={"home": "windows"}, headers=h).json()["starts"]
        == []
    )


def test_mixed_until_follows_every_old_reply_not_just_the_first(tmp_path, wsl):
    write(wsl, "new", [reply("2026-12-22T14:00:00Z", advisor="claude-opus-5-6")])
    write(
        wsl,
        "old",
        [
            reply("2026-12-22T09:00:00Z"),
            reply("2026-12-22T15:00:00Z"),
            reply("2026-12-22T16:10:00Z"),
            reply("2026-12-22T17:20:00Z"),
        ],
    )
    [c] = watch.summary(build(tmp_path, [wsl]))["changes"]
    assert c["mixed_until"] == "2026-12-22T17:20:00.000Z"
