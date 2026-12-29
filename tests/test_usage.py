"""Usage explainer. Read-only: tokens per reply from every transcript (subagents too), shares
weighted by API price, and seven plain rules for the "why"."""

import json
import os
import sqlite3
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wellkept import ccusage, index, prices
from wellkept.features import sessions, usage
from wellkept.homes import Home
from wellkept.parse import transcript
from wellkept.server import create_app

OPUS = "claude-opus-5-5"


def said(mid, ts, inp=0, read=0, w5=0, w1h=0, out=0, model=OPUS, speed="standard", **extra):
    return {
        "type": "assistant", "uuid": f"u-{mid}-{ts}", "timestamp": ts, "cwd": "/home/user/projects/app", "version": "2.1.355",
        "message": {
            "id": mid, "role": "assistant", "model": model, "content": [{"type": "text", "text": "ok"}],
            "usage": {
                "input_tokens": inp, "cache_read_input_tokens": read, "cache_creation_input_tokens": w5 + w1h, "output_tokens": out,
                "cache_creation": {"ephemeral_5m_input_tokens": w5, "ephemeral_1h_input_tokens": w1h}, "speed": speed,
            },
        },
        **extra,
    }  # fmt: skip


def ask(ts, text="hello", cwd="/home/user/projects/app"):
    return {"type": "user", "uuid": f"p-{ts}", "timestamp": ts, "cwd": cwd, "message": {"role": "user", "content": text}}


def at(minute, day=1):
    """Minute n of a day in December."""
    return f"2026-12-{day:02d}T{minute // 60:02d}:{minute % 60:02d}:00Z"


def make_home(tmp_path, hid="wsl") -> Home:
    root, win = tmp_path / hid, hid == "windows"
    (root / ".claude" / "projects").mkdir(parents=True)
    return Home(hid, "Windows" if win else "Test on WSL", root, "C:\\Users\\user" if win else "/home/user", win, root / ".claude")


def write(home, session, lines, folder="-home-user-projects-app") -> Path:
    p = home.config_dir / "projects" / folder / f"{session}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return p


def write_sub(home, session, agent, lines, folder="-home-user-projects-app", deeper="") -> Path:
    p = home.config_dir / "projects" / folder / session / "subagents" / deeper / f"agent-{agent}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps({"isSidechain": True, "sessionId": session, **x}) + "\n" for x in lines))
    return p


@pytest.fixture
def wsl(tmp_path):
    return make_home(tmp_path)


@pytest.fixture
def win(tmp_path):
    return make_home(tmp_path, "windows")


def summary(tmp_path, homes, **kw):
    index.update(tmp_path / "index.db", homes)
    return usage.summary(tmp_path / "index.db", **kw)


def chats(s):
    return {c["title"]: c for p in s["projects"] for c in p["chats"]}


def why(s, title):
    return {r["kind"]: r for r in chats(s)[title]["reasons"]}


# --- counting ------------------------------------------------------------------------------------


def test_a_reply_on_several_lines_counts_once_with_its_highest_output(wsl):
    p = write(wsl, "s1", [ask(at(0)), said("m1", at(1)), said("m1", at(1), 2, 100, 0, 50, 700), said("m1", at(1), 2, 100, 0, 50, 700), said("m2", at(2), out=5)])
    got = transcript.parse(p).replies
    assert [(r.msg, r.input, r.read, r.w5, r.w1h, r.out) for r in got] == [("m1", 2, 100, 0, 50, 700), ("m2", 0, 0, 0, 0, 5)]


def test_placeholder_replies_and_replies_without_usage_dont_count(wsl):
    bare = said("m1", at(1))
    del bare["message"]["usage"]
    p = write(wsl, "s1", [ask(at(0)), bare, said("m2", at(2), out=9, model="<synthetic>"), said("m3", at(3), out=1)])
    assert [r.msg for r in transcript.parse(p).replies] == ["m3"]


def test_wrong_types_read_as_zero_and_an_unsplit_cache_write_counts_as_5_minutes(wsl):
    odd = said("m1", at(1), out=5)
    odd["message"]["usage"].update(input_tokens="12", cache_read_input_tokens=None, output_tokens=True, cache_creation_input_tokens=-4)
    old = said("m2", at(2), w5=300)
    del old["message"]["usage"]["cache_creation"]
    a, b = transcript.parse(write(wsl, "s1", [ask(at(0)), odd, old])).replies
    assert (a.input, a.read, a.out, a.w5, a.w1h) == (0, 0, 0, 0, 0)
    assert (b.w5, b.w1h) == (300, 0)


@pytest.mark.parametrize("mark", [{"forkedFrom": {"sessionId": "old", "messageUuid": "x"}}, {"requestSessionId": "old"}])
def test_a_copied_reply_counts_once_for_its_own_chat(tmp_path, wsl, mark):
    """/branch, a wellkept fork (forkedFrom) and a chat Claude Code continued in a new file (requestSessionId)."""
    write(wsl, "copy", [ask(at(0), "copy"), said("m1", at(1), out=100, **mark), said("m2", at(50), out=300)])
    old = write(wsl, "old", [ask(at(0), "old"), said("m1", at(1), out=100)])
    s = summary(tmp_path, [wsl])
    assert s["replies"] == 2
    assert {t: round(c["share"], 2) for t, c in chats(s).items()} == {"copy": 0.75, "old": 0.25}
    old.unlink()  # its copy is all that is left
    assert summary(tmp_path, [wsl])["replies"] == 2


def test_subagents_count_for_the_chat_that_started_them(tmp_path, wsl):
    write(wsl, "a", [ask(at(0), "first"), said("m1", at(1), out=100), ask(at(10), "go"), said("m2", at(11), out=100)])
    write(wsl, "b", [ask(at(0), "other"), said("m3", at(1), out=100)])
    write_sub(wsl, "a", "x", [ask(at(2)), said("s1", at(3), out=100)])
    write_sub(wsl, "a", "y", [said("s2", at(3), out=100)], deeper="workflows/w1")
    s = summary(tmp_path, [wsl])
    first = chats(s)["first"]
    assert (first["share"], first["subagents"], first["subagent_share"]) == (0.8, 2, 0.5)
    assert [(t["index"], t["share"]) for t in first["turns"]] == [(0, pytest.approx(0.6)), (1, pytest.approx(0.2))]  # the turn that ran when they started
    assert first["turns"][0]["title"] == "first"


def test_a_copied_subagent_file_counts_once(tmp_path, wsl):
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), out=100)])
    write(wsl, "b", [ask(at(0), "b"), said("m2", at(60), out=100)])
    write_sub(wsl, "a", "x", [said("s1", at(3), out=200)])
    write_sub(wsl, "b", "x", [said("s1", at(3), out=200, sessionId="a")])
    assert {t: c["share"] for t, c in chats(summary(tmp_path, [wsl])).items()} == {"a": 0.75, "b": 0.25}


def test_a_changed_subagent_file_is_read_again_and_a_deleted_one_goes(tmp_path, wsl):
    chat = write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), out=100)])
    sub = write_sub(wsl, "a", "x", [said("s1", at(3), out=100)])
    assert summary(tmp_path, [wsl])["replies"] == 2
    write_sub(wsl, "a", "x", [said("s1", at(3), out=100), said("s2", at(4), out=100)])
    assert summary(tmp_path, [wsl])["replies"] == 3
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), out=100), said("m2", at(9), out=1)])  # only the chat changed
    assert summary(tmp_path, [wsl])["replies"] == 4
    sub.unlink()
    assert summary(tmp_path, [wsl])["replies"] == 2
    chat.unlink()
    assert summary(tmp_path, [wsl])["replies"] == 0


def test_an_unchanged_index_reads_no_subagent_file_again(tmp_path, wsl):
    write(wsl, "a", [said("m1", at(1), out=1)])
    write_sub(wsl, "a", "x", [said("s1", at(3), out=1)])
    db = tmp_path / "index.db"
    assert index.update(db, [wsl])["subagents"] == {"files": 1, "indexed": 1}
    assert index.update(db, [wsl])["subagents"] == {"files": 1, "indexed": 0}


@pytest.mark.skipif(os.name == "nt", reason="needs symlinks")
def test_linked_subagent_folders_are_not_followed(tmp_path, wsl):
    write(wsl, "a", [said("m1", at(1), out=1)])
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "agent-x.jsonl").write_text(json.dumps(said("s1", at(2), out=1)) + "\n")
    d = wsl.config_dir / "projects" / "-home-user-projects-app" / "a"
    d.mkdir()
    (d / "subagents").symlink_to(other)
    assert summary(tmp_path, [wsl])["replies"] == 1


# --- period and homes ----------------------------------------------------------------------------


def test_the_period_starts_and_ends_at_exact_instants(tmp_path, wsl):
    """The browser sends local midnight: 19:00 UTC the day before, for UTC+5."""
    write(wsl, "a", [ask(at(0), "a"), said("m1", "2026-12-01T18:59:59Z", out=1), said("m2", "2026-12-01T19:00:00Z", out=1), said("m3", "2026-12-02T18:59:59Z", out=1), said("m4", "2026-12-02T19:00:00Z", out=1)])
    s = summary(tmp_path, [wsl], since="2026-12-01T19:00:00.000Z", until="2026-12-02T19:00:00.000Z")
    assert s["replies"] == 2


def test_both_homes_together_or_one(tmp_path, wsl, win):
    write(wsl, "a", [ask(at(0), "in wsl"), said("m1", at(1), out=300)])
    write(win, "b", [ask(at(0), "in windows", "c:/work"), said("m2", at(1), out=50, cwd="c:/work")], "c--work")
    write(win, "c", [ask(at(0), "same folder", "C:/work"), said("m3", at(1), out=50, cwd="C:/work")], "C--work")
    s = summary(tmp_path, [wsl, win])
    assert [(p["home"], p["name"], p["share"], len(p["chats"])) for p in s["projects"]] == [("wsl", "app", 0.75, 1), ("windows", "work", 0.25, 2)]
    assert [h["id"] for h in s["homes"]] == ["wsl", "windows"]
    only = summary(tmp_path, [wsl, win], home="windows")
    assert only["replies"] == 2 and [h["id"] for h in only["homes"]] == ["wsl", "windows"]


def test_no_index_or_nothing_in_the_period(tmp_path, wsl):
    empty = usage.summary(tmp_path / "none.db")
    assert empty["projects"] == [] and empty["reasons"] == [] and empty["replies"] == 0
    write(wsl, "a", [said("m1", at(1), out=1)])
    assert summary(tmp_path, [wsl], since="2027-01-01T00:00:00.000Z")["projects"] == []


# --- prices --------------------------------------------------------------------------------------


def cost(model, **k):
    return prices.cost(model, **{"input": 0, "read": 0, "w5": 0, "w1h": 0, "out": 0, "fast": False, **k})


def test_prices_match_what_claude_code_itself_recorded():
    # Two cost-state lines from real chats, Claude Code 2.1.357.
    assert cost("claude-opus-5-6", input=2, out=89, read=19226, w1h=35005) == pytest.approx(0.2856732)
    assert cost("claude-haiku-5-5", input=1206, out=18) == pytest.approx(0.0001296)


@pytest.mark.parametrize("model, usd", [(OPUS, 0.20), ("claude-opus-5", 0.50), ("claude-fable-5-2", 0.20), ("claude-sonnet-5", 0.20), ("claude-sonnet-5-5", 0.10), ("claude-haiku-4-5", 0.10)])
def test_cache_reads_have_their_own_price_per_model(model, usd):
    assert cost(model, read=1_000_000) == pytest.approx(usd)


def test_cache_writes_haiku_over_100k_and_fast_mode():
    assert cost(OPUS, w5=1_000_000) == pytest.approx(5) and cost(OPUS, w1h=1_000_000) == pytest.approx(8)
    assert cost("claude-haiku-5-5", read=100_000) == pytest.approx(0.001)
    assert cost("claude-haiku-5-5", read=100_000, input=1) == pytest.approx(0.0050005)  # the whole request costs more
    assert cost("claude-opus-5-6", out=1_000_000, fast=True) == pytest.approx(40)


def test_same_model_under_other_names():
    assert cost("claude-opus-5-5[1m]", out=10) == cost("claude-opus-5-5-20261101", out=10) == cost(OPUS, out=10)


@pytest.mark.parametrize("model, fast", [("claude-opus-9", False), ("gpt-9", False), (None, False), ("claude-haiku-5-5", True)])
def test_an_unknown_price_is_never_guessed(model, fast):
    assert cost(model, out=10, fast=fast) is None


def test_unknown_models_are_named_and_kept_out_of_the_shares(tmp_path, wsl):
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), out=10), said("m2", at(2), out=999, model="claude-opus-9"), said("m3", at(3), out=1, model="claude-opus-9")])
    write(wsl, "b", [ask(at(0), "b"), said("m4", at(2), out=5, model="claude-opus-9")])
    s = summary(tmp_path, [wsl])
    assert s["unknown"] == [{"model": "claude-opus-9", "replies": 3}]
    assert chats(s)["a"]["share"] == 1 and s["replies"] == 4
    assert chats(s)["b"]["share"] is None  # shown, as unknown
    assert s["prices"] == {"date": prices.DATE, "source": prices.SOURCE}


# --- why -----------------------------------------------------------------------------------------


def long_chat(n, ctx, out=0):
    return [ask(at(0), "long")] + [said(f"m{i}", at(i + 1), read=ctx, out=out) for i in range(n)]


@pytest.mark.parametrize("n, ctx, fires", [(20, 200_001, True), (19, 200_001, False), (20, 200_000, False)])
def test_long_chat_threshold(tmp_path, wsl, n, ctx, fires):
    write(wsl, "a", long_chat(n, ctx))
    got = why(summary(tmp_path, [wsl]), "long")
    assert ("long" in got) == fires
    if fires:
        assert got["long"]["count"] == 20 and got["long"]["share"] == 1


def test_a_reason_needs_5_percent_of_the_chat(tmp_path, wsl):
    # Re-reading 20 x 200,001 tokens costs 0.8 dollars; output at 20 dollars a million is the rest.
    write(wsl, "a", long_chat(20, 200_001, out=42_000))  # 4.5%
    assert why(summary(tmp_path, [wsl]), "long") == {}
    write(wsl, "a", long_chat(20, 200_001, out=36_000))  # 5.3%
    assert "long" in why(summary(tmp_path, [wsl]), "long")


def pause(minutes, w="w1h", read=0, model=OPUS, between=()):
    return [ask(at(0), "pause"), said("p1", at(1), **{w: 100_000}), *between, said("p2", at(1 + minutes), read=read, **{w: 100_000 - read}, model=model)]


@pytest.mark.parametrize("lines, fires", [
    (pause(61), True), (pause(60), False),  # the 1-hour cache
    (pause(6, "w5"), True), (pause(5, "w5"), False),  # the 5-minute cache
    (pause(61, read=51_000), False),  # most of it was still cached
])  # fmt: skip
def test_rebuild_threshold(tmp_path, wsl, lines, fires):
    write(wsl, "a", lines)
    assert ("rebuild" in why(summary(tmp_path, [wsl]), "pause")) == fires


def test_a_rebuild_counts_only_what_it_cost_extra_and_how_many_pauses_no_cache_survives(tmp_path, wsl):
    write(wsl, "a", pause(90))
    r = why(summary(tmp_path, [wsl]), "pause")["rebuild"]
    assert (r["count"], r["over_hour"]) == (1, 1)
    assert r["share"] == pytest.approx((8 - 0.2) / 16)  # written again instead of read


@pytest.mark.parametrize("lines", [
    pause(90, between=[{"type": "system", "subtype": "compact_boundary", "timestamp": at(80)}]),
    pause(90, model="claude-opus-5-6"),  # another model never shares the cache
])  # fmt: skip
def test_a_rebuild_with_another_cause_is_not_blamed_on_the_pause(tmp_path, wsl, lines):
    write(wsl, "a", lines)
    assert why(summary(tmp_path, [wsl]), "pause") == {}


def test_a_pause_that_began_before_the_period_still_counts(tmp_path, wsl):
    write(wsl, "a", pause(90))
    s = summary(tmp_path, [wsl], since="2026-12-01T01:00:00.000Z")
    assert s["replies"] == 1 and "rebuild" in why(s, "pause")


@pytest.mark.parametrize("subs, out, fires", [(5, 10, True), (4, 10, False), (1, 400, True), (1, 330, False)])
def test_subagents_threshold(tmp_path, wsl, subs, out, fires):
    write(wsl, "a", [ask(at(0), "subs"), said("m1", at(1), out=1000 if subs == 1 else 100)])
    for i in range(subs):
        write_sub(wsl, "a", f"x{i}", [said(f"s{i}", at(2), out=out if subs == 1 else 8)])
    assert ("subagents" in why(summary(tmp_path, [wsl]), "subs")) == fires


def test_reasons_over_all_chats_biggest_first(tmp_path, wsl):
    write(wsl, "a", long_chat(20, 300_000))
    write(wsl, "b", pause(90))
    s = summary(tmp_path, [wsl])
    total = 20 * 0.06 + 1.6
    assert [(r["kind"], r["chats"]) for r in s["reasons"]] == [("long", 1), ("rebuild", 1)]
    assert s["reasons"][0]["share"] == pytest.approx(1.2 / total)


# --- four more causes ------------------------------------------------------------------------------


def total(s, kind):
    return {r["kind"]: r for r in s["reasons"]}.get(kind)


def rules(ts, *sizes):
    """Claude Code notes which instruction files it loaded, with their text."""
    return {"type": "attachment", "uuid": f"i-{ts}", "timestamp": ts, "attachment": {"type": "instructions", "files": [{"path": f"/f{i}", "type": "Project", "content": "x" * n} for i, n in enumerate(sizes)]}}


def test_instruction_files_cost_what_reading_them_again_costs(tmp_path, wsl):
    # 40,000 letters are about 10,000 tokens: written once at 8 dollars a million, then read at 0.20.
    write(wsl, "a", [ask(at(0), "a"), rules(at(0), 30_000, 10_000), said("m1", at(1), w1h=20_000), said("m2", at(2), read=20_000)])
    s = summary(tmp_path, [wsl])
    r = total(s, "instructions")
    assert r["share"] == pytest.approx((0.08 + 0.002) / (0.16 + 0.004))
    assert (r["count"], r["chats"]) == (10_000, 1)
    assert why(s, "a")["instructions"]["count"] == 10_000


def test_a_reloaded_instruction_file_replaces_itself_and_never_exceeds_what_was_sent(tmp_path, wsl):
    write(wsl, "a", [ask(at(0), "a"), rules(at(0), 40_000), rules(at(1), 40_000), said("m1", at(1), read=20_000)])
    assert total(summary(tmp_path, [wsl]), "instructions")["count"] == 10_000
    write(wsl, "a", [ask(at(0), "a"), rules(at(0), 400_000), said("m1", at(1), read=20_000)])
    assert total(summary(tmp_path, [wsl]), "instructions")["share"] == 1


def test_a_small_cause_still_counts_in_the_total_but_not_on_the_chat(tmp_path, wsl):
    write(wsl, "a", [ask(at(0), "a"), rules(at(0), 4_000), said("m1", at(1), read=100_000)])
    s = summary(tmp_path, [wsl])
    assert total(s, "instructions")["share"] == pytest.approx(0.01) and why(s, "a") == {}


@pytest.mark.parametrize("line", [
    {"type": "attachment", "attachment": None}, {"type": "attachment", "attachment": {"type": "instructions"}},
    {"type": "attachment", "attachment": {"type": "instructions", "files": ["x", {"path": 3, "content": "xx"}, {"path": "/a", "content": 7}]}},
    {"type": "user", "origin": 5, "promptSource": 7, "message": "x"},
])  # fmt: skip
def test_odd_lines_for_the_new_causes_are_skipped(tmp_path, wsl, line):
    write(wsl, "a", [ask(at(0), "a"), {"timestamp": at(0), **line}, said("m1", at(1), out=10)])
    s = summary(tmp_path, [wsl])
    assert s["replies"] == 1 and s["reasons"] == []


@pytest.mark.parametrize("model, speed, count", [("claude-opus-5-6", "standard", 1), (OPUS, "fast", 1), (OPUS, "standard", None), (f"{OPUS}-20261101", "standard", None)])
def test_a_change_of_model_or_speed_loads_the_chat_again(tmp_path, wsl, model, speed, count):
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), w1h=100_000), said("m2", at(5), w1h=100_000, model=model, speed=speed)])
    r = total(summary(tmp_path, [wsl]), "switch")
    assert (r and r["count"]) == count
    if model == "claude-opus-5-6":
        assert r["share"] == pytest.approx((0.8 - 0.02) / 1.6)  # written again instead of read


@pytest.mark.parametrize("lines", [
    [said("m2", at(90), w1h=100_000, model="claude-opus-5-6")],  # after the pause it had to be loaded anyway
    [{"type": "system", "subtype": "compact_boundary", "timestamp": at(3)}, said("m2", at(5), w1h=100_000, model="claude-opus-5-6")],
    [said("m2", at(5), read=100_000, model="claude-opus-5-6")],  # nothing was loaded again
])  # fmt: skip
def test_a_change_that_cost_nothing_extra_is_not_blamed(tmp_path, wsl, lines):
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), w1h=100_000), *lines])
    assert total(summary(tmp_path, [wsl]), "switch") is None


@pytest.mark.parametrize("effort, fires", [("high", True), ("xhigh", True), ("max", True), ("medium", False), ("low", False), (None, False), (3, False)])
def test_high_effort_counts_what_claude_wrote(tmp_path, wsl, effort, fires):
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), read=100_000, out=1000, effort=effort)])
    write_sub(wsl, "a", "x", [said("s1", at(2), out=1000, effort="high")])  # a helper's effort isn't yours
    r = total(summary(tmp_path, [wsl]), "effort")
    assert bool(r) == fires
    if fires:
        assert r["count"] == 1 and r["share"] == pytest.approx(0.02 / 0.06)


SYSTEM = {"origin": {"kind": "task-notification"}, "promptSource": "system"}


def test_work_that_started_by_itself_lasts_until_you_write_again(tmp_path, wsl):
    result = {**ask(at(4)), "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "done"}]}}
    write(wsl, "a", [
        {**ask(at(0), "a"), "origin": {"kind": "human"}, "promptSource": "typed"}, said("m1", at(1), out=100),
        {**ask(at(2), "<task-notification>"), **SYSTEM}, said("m2", at(3), out=100), result, said("m3", at(5), out=100),
        {**ask(at(6), "x"), "isMeta": True, "origin": {"kind": "peer"}}, said("m4", at(7), out=100),
        {**ask(at(8), "x"), "isMeta": True}, said("m5", at(9), out=100),  # a note, not a new start
        ask(at(10), "me again"), said("m6", at(11), out=100),
        {**ask(at(12), "x"), "promptSource": "system"}, said("m7", at(13), out=100),
    ])  # fmt: skip
    r = total(summary(tmp_path, [wsl]), "auto")
    assert r["count"] == 3 and r["share"] == pytest.approx(5 / 7)


def test_the_model_most_helpers_ran_on_is_named_only_when_it_is_a_strong_one(tmp_path, wsl):
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), out=10)])
    write_sub(wsl, "a", "x", [said("s1", at(2), out=100)])
    assert total(summary(tmp_path, [wsl]), "subagents")["strong"] == "Opus"
    write_sub(wsl, "a", "y", [said("s2", at(2), out=300, model="claude-sonnet-5-6")])
    s = summary(tmp_path, [wsl])
    assert total(s, "subagents")["strong"] is None and why(s, "a")["subagents"]["strong"] is None


def test_each_project_has_its_own_reasons_as_shares_of_everything(tmp_path, wsl):
    write(wsl, "a", long_chat(20, 300_000))
    write(wsl, "b", [ask(at(0), "b", cwd="/home/user/projects/other"), *[{**x, "cwd": "/home/user/projects/other"} for x in pause(90)[1:]]], folder="-home-user-projects-other")
    s = summary(tmp_path, [wsl])
    got = {p["name"]: [(r["kind"], r["chats"], round(r["share"], 3)) for r in p["reasons"]] for p in s["projects"]}
    assert got == {"app": [("long", 1, round(1.2 / 2.8, 3))], "other": [("rebuild", 1, round(0.78 / 2.8, 3))]}


# --- found by /code-review -----------------------------------------------------------------------


def test_a_chat_keeps_its_name_in_the_address_when_it_is_read_again(tmp_path, wsl):
    write(wsl, "s-a", [ask(at(0), "a"), said("m1", at(1), out=10)])
    write(wsl, "s-b", [ask(at(0), "b"), said("m2", at(1), out=10)])
    before = {t: c["session"] for t, c in chats(summary(tmp_path, [wsl])).items()}
    write(wsl, "s-a", [ask(at(0), "a"), said("m1", at(1), out=10), said("m3", at(2), out=10)])
    assert {t: c["session"] for t, c in chats(summary(tmp_path, [wsl])).items()} == before == {"a": "s-a", "b": "s-b"}


def test_two_homes_on_one_folder_read_its_subagents_once(tmp_path, wsl):
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), out=10)])
    write_sub(wsl, "a", "x", [said("s1", at(2), out=10)])
    twin = Home("windows", "Windows", wsl.root, "C:\\Users\\user", True, wsl.config_dir)
    assert summary(tmp_path, [wsl, twin])["replies"] == 2


def test_haiku_over_100k_keeps_its_price_when_only_a_part_is_counted(tmp_path, wsl):
    haiku = "claude-haiku-5-5"
    write(wsl, "a", [ask(at(0), "a"), rules(at(0), 40_000), *[said(f"m{i}", at(i + 1), read=290_000, w1h=20_000, out=1000, model=haiku) for i in range(20)]])
    s = summary(tmp_path, [wsl])
    one = 0.50 * 2 * 0.02 + 0.05 * 0.29 + 2.5 * 0.001
    assert total(s, "long")["share"] == pytest.approx(0.05 * 0.29 / one)
    assert total(s, "instructions")["share"] == pytest.approx(0.05 * 0.01 / one)


def gap(minutes, *between, w="w1h", first=()):
    return [ask(at(0), "gap"), *first, said("p1", at(1), **{w: 100_000}), *between, said("p2", at(1 + minutes), **{w: 100_000})]


def result(tool="t"):
    return {**ask(at(2)), "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool, "content": "done"}]}}


def calls(name):
    """A reply that starts a tool."""
    x = said("p0", at(1), read=100_000, out=1)
    x["message"]["content"] = [{"type": "tool_use", "id": "t", "name": name, "input": {}}]
    return x


@pytest.mark.parametrize("lines, fires", [
    (gap(7, result(), w="w5"), False),  # a 7-minute test run isn't your break
    (gap(7, ask(at(7), "next"), w="w5"), True),
    (gap(90, result()), True),  # no command runs that long: it waited for your approval
    (gap(7, calls("AskUserQuestion"), result(), w="w5"), True),  # it waited for your answer
    (gap(7, calls("Bash"), result(), w="w5"), False),
    (gap(90, {**ask(at(80), "x"), **SYSTEM}), False),  # a background job came back, not you
])  # fmt: skip
def test_only_your_own_pause_is_called_a_break(tmp_path, wsl, lines, fires):
    write(wsl, "a", lines)
    assert ("rebuild" in why(summary(tmp_path, [wsl]), "gap")) == fires


def queued(kind):
    return {"type": "attachment", "timestamp": at(4), "attachment": {"type": "queued_command", "prompt": "x", "origin": {"kind": kind}}}


@pytest.mark.parametrize("line, by_itself", [
    ({**ask(at(4), "summary"), "isCompactSummary": True}, 2),  # a compaction in the middle changes nothing
    (queued("human"), 1),  # you typed while it worked: what follows is yours
    (queued("task-notification"), 2),
])  # fmt: skip
def test_what_changes_who_started_the_work(tmp_path, wsl, line, by_itself):
    write(wsl, "a", [{**ask(at(0), "a"), **SYSTEM}, said("m1", at(1), out=100), line, said("m2", at(5), out=100)])
    assert total(summary(tmp_path, [wsl]), "auto")["share"] == pytest.approx(by_itself / 2)


@pytest.mark.parametrize("removed, left", [(["/f0"], 25), ("/f0", 10_025), ([5, None], 10_025)])
def test_an_instruction_file_that_is_gone_stops_counting(tmp_path, wsl, removed, left):
    gone = {"type": "attachment", "timestamp": at(2), "attachment": {"type": "instructions", "files": [], "removed": removed}}
    write(wsl, "a", [ask(at(0), "a"), rules(at(0), 40_000, 100), gone, said("m1", at(3), read=50_000)])
    assert total(summary(tmp_path, [wsl]), "instructions")["count"] == left


def test_a_project_names_its_own_unknown_models(tmp_path, wsl):
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), out=10, model="claude-opus-9")])
    p = summary(tmp_path, [wsl])["projects"][0]
    assert p["share"] is None and p["unknown"] == [{"model": "claude-opus-9", "replies": 1}]


# --- ccusage -------------------------------------------------------------------------------------


def fake(tmp_path, body) -> str:
    p = tmp_path / "ccusage"
    p.write_text(f"#!{sys.executable}\nimport json, os, sys, time\n{body}\n")
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return str(p)


def test_without_ccusage_on_path_nothing_runs(monkeypatch, wsl):
    monkeypatch.setattr(ccusage.shutil, "which", lambda name: None)
    monkeypatch.setattr(ccusage.subprocess, "run", lambda *a, **k: pytest.fail("ran something"))
    assert ccusage.build([wsl]) == {"found": False, "days": {}, "failed": [], "unpriced": {}}


@pytest.mark.skipif(os.name == "nt", reason="a fake program needs a shebang")
def test_ccusage_runs_offline_without_its_ping_once_per_home(tmp_path, monkeypatch, wsl, win):
    body = f"""
open({str(tmp_path / "calls")!r}, "a").write(json.dumps([sys.argv[1:], os.environ["DO_NOT_TRACK"], os.environ["CLAUDE_CONFIG_DIR"]]) + "\\n")
print(json.dumps({{"daily": [{{"date": "2026-12-01", "totalCost": 1.5}}, {{"period": "2026-12-02", "totalCost": 2}}, {{"date": "x", "totalCost": "no"}}, 7]}}))"""
    monkeypatch.setattr(ccusage.shutil, "which", lambda name: fake(tmp_path, body) if name == "ccusage" else pytest.fail(f"looked for {name}"))
    got = ccusage.build([wsl, win])
    assert got == {"found": True, "days": {h: {"2026-12-01": 1.5, "2026-12-02": 2.0} for h in ("wsl", "windows")}, "failed": [], "unpriced": {}}
    calls = [json.loads(x) for x in (tmp_path / "calls").read_text().splitlines()]
    assert calls == [[["claude", "daily", "--json", "--offline", "--timezone", "local"], "1", str(h.config_dir)] for h in (wsl, win)]


@pytest.mark.skipif(os.name == "nt", reason="a fake program needs a shebang")
@pytest.mark.parametrize("body", ["print('not json')", "sys.exit(3)", "print('[]')", "time.sleep(30)"])
def test_a_ccusage_that_fails_or_hangs_is_said_so(tmp_path, monkeypatch, wsl, body):
    monkeypatch.setattr(ccusage.shutil, "which", lambda name: fake(tmp_path, body))
    monkeypatch.setattr(ccusage, "TIMEOUT", 1)
    assert ccusage.build([wsl]) == {"found": True, "days": {}, "failed": ["wsl"], "unpriced": {}}


@pytest.mark.skipif(os.name == "nt", reason="a fake program needs a shebang")
@pytest.mark.parametrize("extra, days", [
    ('"daily": [{"date": "2026-12-01", "totalCost": 0, "modelBreakdowns": [{"modelName": "x", "missingPricing": True}]}, {"date": "2026-12-02", "totalCost": 1, "modelBreakdowns": [{"modelName": "y"}, 3]}]', ["2026-12-01"]),
    ('"daily": [{"date": "2026-12-01", "totalCost": 0}], "totals": {"unpricedModels": ["x"]}', ["2026-12-01"]),  # it doesn't say which day
    ('"daily": [{"date": "2026-12-01", "totalCost": 0}], "totals": {"unpricedModels": []}', None),
])  # fmt: skip
def test_days_ccusage_has_no_price_for_are_named(tmp_path, monkeypatch, wsl, extra, days):
    monkeypatch.setattr(ccusage.shutil, "which", lambda name: fake(tmp_path, f"print(json.dumps({{{extra}}}))"))
    assert ccusage.build([wsl])["unpriced"] == ({"wsl": days} if days else {})


def test_npx_is_never_used():
    src = Path(__file__).resolve().parent.parent / "src" / "wellkept"
    hits = [p.name for p in (src / "ccusage.py", src / "features" / "usage.py") if '"npx' in p.read_text() or "'npx" in p.read_text()]
    assert hits == [] and subprocess  # the word may be in a comment, never in a command


# --- API -----------------------------------------------------------------------------------------


def test_api(tmp_path, monkeypatch, wsl):
    monkeypatch.setattr(ccusage.shutil, "which", lambda name: None)
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), out=10, accountUuid="9f1c2d3e-aaaa-4bbb-8ccc-0123456789ab")])
    app = create_app("tok", 48123, homes=[wsl], db_path=tmp_path / "api.db")
    c = TestClient(app, base_url="http://127.0.0.1:48123")
    assert c.get("/api/usage").status_code in (401, 403) and c.get("/api/usage/dollars").status_code in (401, 403)
    h = {"X-Wellkept-Token": "tok"}
    c.post("/api/chats/reindex", headers={**h, "Origin": "http://127.0.0.1:48123"})
    r = c.get("/api/usage", headers=h)
    assert r.status_code == 200 and r.json()["replies"] == 1
    assert {"index", "stopped", "homes", "projects", "reasons", "unknown", "prices"} <= set(r.json())
    assert "9f1c2d3e" not in r.text and str(tmp_path) not in r.text  # no account, no file path
    assert c.get("/api/usage", params={"until": "2026-11-01T00:00:00.000Z"}, headers=h).json()["replies"] == 0
    d = c.get("/api/usage/dollars", headers=h).json()
    assert d["found"] is False and d["days"] == {}


def client(tmp_path, wsl):
    app = create_app("tok", 48123, homes=[wsl], db_path=tmp_path / "api.db")
    return TestClient(app, base_url="http://127.0.0.1:48123", headers={"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"})


def settled(c):
    """The page's own way of waiting: ask again while the index is being read."""
    for _ in range(500):
        r = c.get("/api/usage").json()
        if not r["index"]["running"]:
            return r
        threading.Event().wait(0.01)
    pytest.fail("the index never finished")


def test_opening_the_page_reads_new_chats_when_the_last_read_is_old(tmp_path, monkeypatch, wsl):
    clock = [1_000_000.0]
    monkeypatch.setattr("wellkept.server.usage_clock", lambda: clock[0])
    c = client(tmp_path, wsl)
    write(wsl, "a", [ask(at(0), "a"), said("m1", at(1), out=10)])
    c.post("/api/chats/reindex")
    write(wsl, "b", [ask(at(0), "b"), said("m2", at(1), out=10)])
    clock[0] += 30
    assert settled(c)["replies"] == 1  # just read: not again on every visit
    clock[0] += 60
    c.get("/api/usage")
    assert settled(c)["replies"] == 2
    monkeypatch.setattr(index, "update", lambda *a, **k: pytest.fail("read again at once"))
    assert settled(c)["replies"] == 2


def test_read_again_waits_for_new_dollars(tmp_path, monkeypatch, wsl):
    amounts = iter([1.0, 2.0])
    monkeypatch.setattr(ccusage, "build", lambda homes: {"found": True, "days": {"wsl": {"2026-12-01": next(amounts)}}, "failed": [], "unpriced": {}})
    c = client(tmp_path, wsl)
    got = lambda q="": c.get("/api/usage/dollars" + q).json()["days"]["wsl"]["2026-12-01"]  # noqa: E731
    assert (got(), got(), got("?fresh=true")) == (1.0, 1.0, 2.0)


# --- tokens on the chat page -----------------------------------------------------------------------


def turn_tokens(tmp_path, homes, session="a"):
    db = tmp_path / "index.db"
    index.update(db, homes)
    chat = next(c for p in usage.summary(db)["projects"] for c in p["chats"] if c["session"] == session)
    return [t["tokens"] for t in sessions.turns(db, chat["id"])["turns"]]


def test_each_turn_says_what_claude_read_and_wrote(tmp_path, wsl):
    write(wsl, "a", [
        ask(at(0), "one"), said("m1", at(1), 2, 100, 30, 40, 50), said("m1", at(1), 2, 100, 30, 40, 50), said("m2", at(2), read=200, out=5),
        ask(at(3), "two"), said("m3", at(4), read=300, out=7), ask(at(5), "nothing yet"),
    ])  # fmt: skip
    none = {"helpers_read": 0, "helpers_wrote": 0}
    assert turn_tokens(tmp_path, [wsl]) == [{"read": 372, "wrote": 55, "times": 2, **none}, {"read": 300, "wrote": 7, "times": 1, **none}, None]


def test_helpers_count_for_the_turn_that_started_them_and_stay_apart(tmp_path, wsl):
    write(wsl, "a", [ask(at(0), "one"), said("m1", at(1), read=10, out=1), ask(at(5), "two"), said("m2", at(6), read=20, out=2)])
    write_sub(wsl, "a", "x", [said("s1", at(2), read=100, out=9), said("s2", at(8), read=200, out=8)])  # still running in turn two
    write(wsl, "b", [ask(at(0), "other"), said("m9", at(1), read=1, out=1)])
    write_sub(wsl, "b", "y", [said("s9", at(2), read=999, out=999)])
    got = turn_tokens(tmp_path, [wsl])
    assert [(t["read"], t["wrote"], t["helpers_read"], t["helpers_wrote"]) for t in got] == [(10, 1, 300, 17), (20, 2, 0, 0)]


def test_a_forked_chat_shows_the_tokens_of_its_copied_turns_too(tmp_path, wsl):
    write(wsl, "a", [ask(at(0), "one"), said("m1", at(1), read=10, out=1, forkedFrom={"sessionId": "old", "messageUuid": "x"})])
    assert turn_tokens(tmp_path, [wsl])[0]["wrote"] == 1


# --- answers stay quick while chats are being read: SQLite lets other threads go first after every row


def test_all_replies_come_from_the_database_in_one_step(tmp_path):
    h = make_home(tmp_path)
    write(h, "a", [ask(at(0)), *(said(f"m{n}", at(n), inp=10, out=n) for n in range(1, 30))])
    db = tmp_path / "i.db"
    index.update(db, [h])
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    plain = [dict(r) for r in con.execute(usage._ROWS)]
    asked = []

    class Counting:
        def execute(self, sql, *a):
            got = con.execute(sql, *a).fetchall()
            asked.append(len(got))
            return iter(got)

    assert usage._rows(Counting()) == plain and len(plain) == 29
    assert asked == [1]


def test_a_page_doesnt_wait_long_for_the_thread_that_reads_chats(tmp_path):
    before = sys.getswitchinterval()
    try:
        sys.setswitchinterval(0.005)
        create_app(token="t", port=48123, homes=[], db_path=tmp_path / "i.db")
        assert sys.getswitchinterval() < 0.001
    finally:
        sys.setswitchinterval(before)


# --- what chats really started with: everything in Claude's first reply, as recorded


def test_what_chats_started_with_per_side(tmp_path, wsl, win):
    write(wsl, "small", [ask(at(0)), said("m1", at(1), inp=10, read=15_000, w5=90, w1h=9_000), said("m2", at(2), read=90_000)])
    write(wsl, "big", [ask(at(5)), said("m3", at(6), read=70_000)])
    write(wsl, "copy", [ask(at(5)), said("m0", at(6), read=200_000, forkedFrom={"sessionId": "gone", "messageUuid": "x"}), said("m4", at(7), read=1)])
    write(wsl, "old", [ask(at(0, 1)), said("m5", at(1, 1), read=5), said("m6", at(1, 3), read=300_000)])  # goes on, didn't start, on day 3
    write(win, "w", [ask(at(9)), said("m7", at(10), read=16_000)])
    write_sub(wsl, "small", "x", [ask(at(1)), said("s1", at(1), read=3)])
    s = summary(tmp_path, [wsl, win])
    assert s["starts"] == [{"home": "windows", "low": 16_000, "high": 16_000, "chats": 1}, {"home": "wsl", "low": 5, "high": 70_000, "chats": 3}]
    assert summary(tmp_path, [wsl, win], since=at(0, 2))["starts"] == []
    assert [x["home"] for x in summary(tmp_path, [wsl, win], home="windows")["starts"]] == ["windows"]


def test_says_when_each_was_last_used_in_the_period(tmp_path, wsl):
    write(wsl, "s1", [ask(at(0)), said("a", at(1), inp=10), said("b", at(5, day=3), inp=10)])
    write(wsl, "s2", [ask(at(0, day=2)), said("c", at(1, day=2), inp=10)])
    index.update(tmp_path / "index.db", [wsl])
    p = usage.summary(tmp_path / "index.db")["projects"][0]
    last = {c["session"]: c["last"] for c in p["chats"]}
    assert last["s1"][:16] == "2026-12-03T00:05" and last["s2"][:16] == "2026-12-02T00:01"
    assert p["last"] == last["s1"]
    early = usage.summary(tmp_path / "index.db", until="2026-12-02T00:00:00Z")["projects"][0]
    assert early["last"][:16] == "2026-12-01T00:01"  # inside the period, not ever
