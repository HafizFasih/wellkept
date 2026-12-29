"""How close an open chat is to being compacted (measured)."""

import json

import pytest

from test_live import SID
from test_live_poll import World, windows_runs
from wellkept import index, wsl
from wellkept.features import context
from wellkept.homes import Home

OPUS = "claude-opus-5-6"


def reply(tokens, model=OPUS, **more):
    u = {"input_tokens": 3, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": tokens - 1003, "output_tokens": 900}
    return {"type": "assistant", "message": {"id": f"m{tokens}", "model": model, "usage": u}, **more}


BOUNDARY = {"type": "system", "subtype": "compact_boundary"}


def write(path, *lines, mode="w"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open(mode) as f:
        f.writelines(json.dumps(l) + "\n" for l in lines)
    return path


# --- how full: the last reply in the transcript


def test_the_last_replys_tokens_and_model(tmp_path):
    f = write(tmp_path / "c.jsonl", reply(1000), {"type": "user"}, reply(50_000), reply(9_000, isSidechain=True), reply(1003, model="<synthetic>"))
    assert context.Reader().look(f) == (50_000, OPUS)


def test_a_1m_window_is_only_in_the_model_asked_for(tmp_path):
    f = write(tmp_path / "c.jsonl", reply(150_000, model="claude-opus-4-6", requestedModel="claude-opus-4-6[1m]"))
    assert context.Reader().look(f) == (150_000, "claude-opus-4-6[1m]")
    write(f, reply(150_000, model="claude-opus-4-6", requestedModel="claude-opus-5-6[1m]"))  # another model answered
    assert context.Reader().look(f) == (150_000, "claude-opus-4-6")


def test_after_a_compaction_it_is_empty_until_the_next_reply(tmp_path):
    f = write(tmp_path / "c.jsonl", reply(360_000), BOUNDARY)
    r = context.Reader()
    assert r.look(f) == (0, None)
    write(f, reply(70_000), mode="a")
    assert r.look(f) == (70_000, OPUS)


def test_only_the_new_part_of_a_file_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr(context, "FIRST", 2_000)
    f = write(tmp_path / "c.jsonl", reply(5000), *[{"type": "user", "x": "y" * 900}] * 5)
    r = context.Reader()
    assert r.look(f) == (5000, OPUS)  # further back than the first piece
    with f.open("a") as h:
        h.write(json.dumps(reply(2000))[:40])  # half a line
    assert r.look(f) == (5000, OPUS)
    with f.open("a") as h:
        h.write(json.dumps(reply(2000))[40:] + "\n")
    assert r.look(f) == (2000, OPUS)
    write(f, reply(3000))  # written anew, shorter
    assert r.look(f) == (3000, OPUS)


def test_odd_files_say_nothing(tmp_path):
    r = context.Reader()
    assert r.look(tmp_path / "missing.jsonl") is None
    f = tmp_path / "c.jsonl"
    f.write_text('{"broken "usage"\n[1,"usage"]\n{"type":"assistant","message":{"usage":7}}\n{"type":"assistant","message":{"model":"x","usage":{"input_tokens":"7"}}}\n')
    assert r.look(f) is None


# --- where it is compacted: model and settings


@pytest.fixture
def home(tmp_path):
    w = tmp_path / "w"
    (w / "app/.claude").mkdir(parents=True)
    (w / ".claude").mkdir()
    return Home("wsl", "Test on WSL", w, "/home/user", False, w / ".claude", posix_prefix=str(tmp_path / "fs"))


def user_settings(home, **d):
    (home.config_dir / "settings.json").write_text(json.dumps(d))


def point(home, model=OPUS):
    return context.cutoff(home, "/home/user/app", model)


@pytest.mark.parametrize(
    "model, at",
    [
        ("claude-opus-5-6", 367_000), ("claude-opus-4-7", 367_000), ("claude-sonnet-5", 367_000), ("claude-haiku-5-5", 367_000), ("claude-fable-5-2", 367_000),
        ("claude-mythos-5", 367_000), ("claude-mythos-5-2", 367_000), ("claude-opus-5-6-20261101", 367_000),
        ("claude-opus-4-6[1m]", 967_000), ("claude-sonnet-4-6[1m]", 967_000), ("claude-opus-5-6[1m]", 967_000),  # asked for: the whole 1M (tried in a sandbox)
        ("claude-opus-4-6", 167_000), ("claude-sonnet-4-5-20250929", 167_000), ("claude-haiku-4-5", 167_000),
        ("some-gateway-model", None), (None, None),
    ],
)  # fmt: skip
def test_without_settings_the_model_decides(home, model, at):
    assert point(home, model) == at


def test_settings_change_it(home):
    user_settings(home, autoCompactWindow=200_000)
    assert point(home) == 167_000
    user_settings(home, autoCompactWindow=200_000, modelSettings={OPUS: {"autoCompactWindow": 1_000_000}})
    assert point(home) == 967_000  # the model's own wins in one file
    assert point(home, "claude-sonnet-5") == 167_000
    assert point(home, "claude-opus-4-6") == 167_000  # never more than the model holds
    user_settings(home, autoCompactWindow=200_000, modelSettings={OPUS: {"autoCompactWindow": "auto"}})
    assert point(home) == 367_000


def test_the_projects_settings_beat_the_users(home):
    user_settings(home, modelSettings={OPUS: {"autoCompactWindow": 1_000_000}})
    (home.root / "app/.claude/settings.json").write_text('{"autoCompactWindow": 300000}')
    assert point(home) == 267_000
    (home.root / "app/.claude/settings.local.json").write_text('{"autoCompactWindow": 100000}')
    assert point(home) == 67_000


def test_environment_in_the_settings(home):
    user_settings(home, autoCompactWindow=300_000, env={"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "200k"})
    assert point(home) == 167_000
    user_settings(home, autoCompactWindow=300_000, env={"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "200"})  # Claude Code ignores it
    assert point(home) == 267_000


@pytest.mark.parametrize("off", [{"autoCompactEnabled": False}, {"env": {"DISABLE_AUTO_COMPACT": "1"}}, {"env": {"DISABLE_COMPACT": "1"}}, {"env": {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50"}}])
def test_off_or_moved_by_a_percentage_there_is_nothing_to_warn_about(home, off):
    user_settings(home, **off)
    assert point(home) is None


def test_odd_settings_count_as_not_set(home):
    for bad in ("{broken", "[]", '{"autoCompactWindow": true, "modelSettings": 5, "env": []}', '{"autoCompactWindow": 5}'):
        (home.config_dir / "settings.json").write_text(bad)
        assert point(home) == 367_000


# --- in the bell, and one popup


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))  # not the real popup settings
    return World(tmp_path)


def transcript(w, *lines, mode="a", sid=SID):
    write(w.homes[0].config_dir / f"projects/-home-user-app/{sid}.jsonl", *lines, mode=mode)


def soon(w):
    return [c["soon"] for c in w.poll(6)]


def test_the_bell_says_so_from_85_percent_of_the_way(w):
    w.chat(1, status="busy")
    transcript(w, reply(311_000))
    assert soon(w) == [None]
    transcript(w, reply(323_000))
    assert soon(w) == [88]
    transcript(w, reply(368_000))  # it can pass the point within a step
    assert soon(w) == [99]
    transcript(w, BOUNDARY)
    assert soon(w) == [None]


def test_far_past_the_point_we_have_the_window_wrong(w):
    w.chat(1, status="busy")
    transcript(w, reply(500_000))  # e.g. resumed past 400k: Claude Code then uses 1M
    assert soon(w) == [None]


def test_no_compaction_popup_when_wellkept_on_windows_shows_it(w):
    windows_runs(w)
    w.chat(1, status="busy")
    transcript(w, reply(100_000))
    w.poll(6)
    transcript(w, reply(330_000))
    assert soon(w) != [None]  # the bell still says so
    assert w.sent == []


def test_one_popup_per_time_it_fills_up(w):
    w.chat(1, status="busy")
    transcript(w, reply(100_000))
    w.poll(6)
    transcript(w, reply(330_000))
    w.poll(6)
    transcript(w, reply(350_000))
    w.poll(6)
    assert w.sent == [("app · Will be compacted soon", "Type /compact with what to keep, or start a new chat. · WSL")]
    transcript(w, BOUNDARY, reply(80_000))
    w.poll(6)
    transcript(w, reply(340_000))
    w.poll(6)
    assert len(w.sent) == 2


def test_no_popup_for_a_chat_that_was_already_there_at_the_start(w):
    w.chat(1, status="busy")
    transcript(w, reply(330_000))
    assert soon(w) == [89]
    w.poll(6)
    assert w.sent == []


def test_nor_when_its_size_is_first_known_a_little_later(w):
    w.chat(1, status="busy")
    transcript(w, reply(330_000))
    w.procs.fail = True
    w.poll(6)
    w.procs.fail = False
    assert soon(w) == [89]
    assert w.sent == []


def test_nor_for_a_home_that_is_found_between_two_checks(w):
    late, w.homes[:] = w.homes[0], w.homes[1:]
    w.poll(6)
    w.homes.append(late)
    w.chat(1, status="busy")
    write(late.config_dir / f"projects/-home-user-app/{SID}.jsonl", reply(330_000))
    w.poll(2)
    w.poll(6)
    assert w.sent == [] and [c["soon"] for c in w.live.snapshot()["chats"]] == [89]


def test_a_changed_setting_counts_without_a_new_reply(w):
    w.chat(1, status="idle")
    transcript(w, reply(330_000))
    assert soon(w) == [89]
    user_settings(w.homes[0], autoCompactWindow=1_000_000)
    assert [c["soon"] for c in w.poll(context.AGAIN)] == [None]
    user_settings(w.homes[0], autoCompactWindow=390_000)
    assert [c["soon"] for c in w.poll(context.AGAIN)] == [92]
    assert len(w.sent) == 1


@pytest.mark.parametrize("error", [wsl.Stopped("Ubuntu"), PermissionError("no")])
def test_a_folder_that_cant_be_checked_only_silences_its_own_chat(w, monkeypatch, error):
    other = "99999999-0000-4000-8000-000000000009"
    w.chat(1, status="busy", cwd="/home/user/locked", sessionId=other)
    w.chat(2, status="busy")
    write(w.homes[0].config_dir / f"projects/-home-user-locked/{other}.jsonl", reply(330_000))
    transcript(w, reply(330_000))
    real = context.settings_files

    def files(h, cwd):
        if "locked" in cwd:
            raise error
        return real(h, cwd)

    monkeypatch.setattr(context, "settings_files", files)
    assert {c["pid"]: c["soon"] for c in w.poll(6)} == {1: None, 2: 89}


def test_no_popup_for_a_killed_chat(w):
    w.chat(1, status="busy")
    transcript(w, reply(100_000))
    w.poll(6)
    transcript(w, reply(330_000))
    w.procs.table.clear()
    assert soon(w) == [] and w.sent == []


def test_a_home_that_is_stopped_is_not_touched(w, monkeypatch):
    w.chat(1, status="busy")
    transcript(w, reply(330_000))
    assert soon(w) == [89]
    monkeypatch.setattr(context.Reader, "look", lambda *a: pytest.fail("looked into a stopped home"))
    w.procs.unsure.add("wsl")
    w.poll(6)


def test_a_session_id_is_never_used_as_a_path(w):
    w.chat(1, status="busy", sessionId="../../secret")
    write(w.homes[0].config_dir / "projects/secret.jsonl", reply(330_000))
    assert soon(w) == [None]


def test_a_chat_that_moved_to_another_folder_is_found_through_the_index(w):
    w.chat(1, status="busy", cwd="/home/user/app/deep")  # started in /home/user/app
    transcript(w, {**reply(330_000), "cwd": "/home/user/app", "timestamp": "2026-12-22T10:00:00.000Z"})
    assert soon(w) == [None]
    index.update(w.db, w.homes)
    assert soon(w) == [89]


def test_only_a_row_known_to_be_open_carries_the_warning(w):
    w.chat(1, status="busy")
    w.chat(2, status="idle", start=None)  # the same chat, from a process that can't be checked
    w.dated(w.wsl / "2.json")
    w.procs.table["wsl", 2] = ""
    transcript(w, reply(330_000))
    assert {(c["pid"], c["state"], c["soon"]) for c in w.poll(6)} == {(1, "working", 89), (2, "unknown", None)}


def test_a_line_nested_too_deep_is_passed_over(tmp_path):
    """It used to end the look at every open chat, so no popup came for any of them."""
    f = write(tmp_path / "c.jsonl", reply(5000))
    with f.open("a") as h:
        h.write('{"type":"assistant","usage":0,"x":' + "[" * 100_000 + "]" * 100_000 + "}\n")
    assert context.Reader().look(f) == (5000, OPUS)
