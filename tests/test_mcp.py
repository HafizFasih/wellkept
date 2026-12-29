"""MCP servers as the chats saw them: what each costs, when it was last used, whether it
needs a login, and turning one off.

Measured with Claude Code 2.1.358: a chat gets every tool's name and each server's
instructions, not the tools' definitions, except for a few that are always loaded. The exact costs below
were measured by leaving one server out of the same small chat."""

import json
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient

from wellkept import index, writes
from wellkept.features import global_edit, inventory, mcp, retention
from wellkept.homes import Home
from wellkept.server import create_app

APP = "/home/user/projects/app"
EL, EL2 = "claude.ai ElevenLabs", "claude.ai ElevenLabs (2)"


@pytest.fixture(autouse=True)
def own_data(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr(retention, "MANAGED", dict.fromkeys(("windows", "macos", "linux"), str(tmp_path / "managed.json")))


def make_home(tmp_path, hid="wsl") -> Home:
    root, win = tmp_path / hid, hid == "windows"
    (root / ".claude" / "projects").mkdir(parents=True)
    return Home(hid, "Windows" if win else "Test on WSL", root, "C:\\Users\\user" if win else "/home/user", win, root / ".claude")


@pytest.fixture
def wsl(tmp_path):
    return make_home(tmp_path)


def at(day, minute=0):
    return f"2026-12-{day:02d}T10:{minute:02d}:00.000Z"


def line(kind, ts, **more):
    return {"type": kind, "uuid": f"{kind}-{ts}-{len(str(more))}", "timestamp": ts, "cwd": APP, "version": "2.1.358", **more}


def asked(day=20):
    return line("user", at(day), message={"role": "user", "content": "hi"})


def listed(day, *tools, minute=1, **more):
    a = {"type": "deferred_tools_delta", "addedNames": list(tools), "addedLines": list(tools), "removedNames": [], **more}
    return line("attachment", at(day, minute), attachment=a)


def told(day, **blocks):
    return line("attachment", at(day, 1), attachment={"type": "mcp_instructions_delta", "addedNames": list(blocks), "addedBlocks": list(blocks.values()), "removedNames": []})


def used(tool, call, day=20, minute=5, **more):
    block = {"type": "tool_use", "id": call, "name": tool, "input": {"q": "x"}}
    return line("assistant", at(day, minute), message={"id": f"m-{call}", "role": "assistant", "model": "claude-opus-5-6", "content": [block]}, **more)


def write(home, chat, lines, sub=None):
    p = home.config_dir / "projects" / "-home-user-projects-app" / (f"{chat}/subagents/agent-{sub}.jsonl" if sub else f"{chat}.jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in lines))
    return p


def configure(home, **servers):
    home.claude_json.write_text(json.dumps({"mcpServers": servers, "oauthAccount": {"emailAddress": "never-shown"}}))


def settings(home, data):
    p = home.config_dir / "settings.json"
    p.write_text(data if isinstance(data, str) else json.dumps(data, indent=2) + "\n")
    return p


def look(tmp_path, *homes):
    db = tmp_path / "i.db"
    index.update(db, list(homes))
    inventory.build(list(homes))
    return mcp.build(list(homes), db)


def by_name(tmp_path, *homes):
    return {s["name"]: s for s in look(tmp_path, *homes)["servers"]}


def change(tmp_path, home, server, action, tool=None):
    store = writes.ConfirmStore()
    key = by_name(tmp_path, home)[server]["key"]
    p = mcp.preview([home], tmp_path / "i.db", home.id, key, action, tool, store)
    return p, lambda: global_edit.apply([home], store, p["confirm_id"])


# ---- counting calls


def test_a_call_copied_by_a_fork_counts_once(tmp_path, wsl):
    write(wsl, "a-fork", [asked(), used("mcp__veo__list", "t1", forkedFrom={"sessionId": "s1", "messageUuid": "x"})])
    write(wsl, "s1", [asked(), used("mcp__veo__list", "t1"), used("mcp__veo__make", "t2", day=22)])
    s = by_name(tmp_path, wsl)["veo"]
    assert (s["calls"], s["last"]) == (2, at(22, 5))
    assert {t["name"]: (t["calls"], t["last"]) for t in s["tools"]} == {"list": (1, at(20, 5)), "make": (1, at(22, 5))}


def test_a_line_repeated_in_one_chat_counts_once(tmp_path, wsl):
    write(wsl, "s1", [asked(), used("mcp__veo__list", "t1"), used("mcp__veo__list", "t1")])
    assert by_name(tmp_path, wsl)["veo"]["calls"] == 1


def test_subagent_calls_count_and_go_when_their_file_goes(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, "mcp__veo__list")])
    sub = write(wsl, "s1", [used("mcp__veo__list", "t9", isSidechain=True)], sub="a1")
    assert by_name(tmp_path, wsl)["veo"]["calls"] == 1
    sub.unlink()
    assert by_name(tmp_path, wsl)["veo"]["calls"] == 0


def test_each_home_has_its_own_row(tmp_path, wsl):
    win = make_home(tmp_path, "windows")
    write(wsl, "s1", [asked(), listed(20, "mcp__veo__list")])
    write(win, "s2", [asked(), used("mcp__veo__list", "t1")])
    assert {(s["home"], s["calls"]) for s in look(tmp_path, wsl, win)["servers"]} == {("wsl", 0), ("windows", 1)}


# ---- which server a tool belongs to


@pytest.mark.parametrize("shown, prefix", [
    (EL, "claude_ai_ElevenLabs"), (EL2, "claude_ai_ElevenLabs_2"), ("claude.ai Windsor.ai for Social Media", "claude_ai_Windsor_ai_for_Social_Media"),
    ("claude.ai tea-reel", "claude_ai_tea-reel"), ("plugin:claude-platform:docs", "plugin_claude-platform_docs"), ("my.server", "my_server"),
])  # fmt: skip
def test_a_name_as_claude_code_writes_it_in_tools(shown, prefix):
    assert mcp.prefix(shown) == prefix


def test_two_connectors_with_nearly_the_same_name_stay_apart(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, "mcp__claude_ai_ElevenLabs__a", "mcp__claude_ai_ElevenLabs_2__a", "mcp__claude_ai_ElevenLabs_2__b"), told(20, **{EL: "x" * 10, EL2: "y" * 20}), used("mcp__claude_ai_ElevenLabs_2__a", "t1")])
    got = by_name(tmp_path, wsl)
    assert {n: (len(got[n]["tools"]), got[n]["calls"]) for n in (EL, EL2)} == {EL: (1, 0), EL2: (2, 1)}


def test_a_server_name_with_two_underscores(tmp_path, wsl):
    configure(wsl, reports__v2={"command": "x"})
    write(wsl, "s1", [asked(), listed(20, "mcp__reports__v2__run"), used("mcp__reports__v2__run", "t1")])
    got = by_name(tmp_path, wsl)
    assert list(got) == ["reports__v2"]
    assert [t["name"] for t in got["reports__v2"]["tools"]] == ["run"]


def test_a_configured_server_is_tied_to_its_inventory_row_and_others_bring_their_own(tmp_path, wsl):
    configure(wsl, veo={"command": "x"}, quiet={"command": "y"})
    write(wsl, "s1", [asked(), listed(20, "mcp__veo__list", "mcp__claude_ai_ElevenLabs__a"), told(20, **{EL: "x"})])
    got = by_name(tmp_path, wsl)
    veo = next(i["id"] for i in inventory.build([wsl])["items"] if i["name"] == "veo")
    assert (got["veo"]["items"], got["veo"]["item"]) == ([veo], None)
    assert got[EL]["items"] == [got[EL]["item"]["id"]] and got[EL]["item"]["scope"] == "claude.ai"
    assert (got["quiet"]["tokens"], got["quiet"]["status"]) == (None, None)  # never in a chat: nothing is claimed


# ---- cost


@pytest.mark.parametrize("names, told_, exact", [(14791, 3801, 9310), (13814, 3075, 8770), (681, 1918, 924), (141, 976, 412), (69, 0, 35)])
def test_the_estimate_is_within_ten_percent_of_what_was_measured(names, told_, exact):
    assert abs(mcp.tokens(names, told_, 0)["total"] - exact) <= exact * 0.1


def test_tools_that_are_not_loaded_cost_only_their_names(tmp_path, wsl):
    big = {"name": "mcp__veo__list", "description": "d" * 9000, "input_schema": {}}
    record = line("attachment", at(20, 2), attachment={"type": "deferred_tools_record", "entries": [{**big, "defer_loading": True}]})
    shape = line("api-request-shape", at(20, 3), shape={"tools": [{**big, "defer_loading": True}]})
    write(wsl, "s1", [asked(), listed(20, "mcp__veo__list"), record, shape])
    t = by_name(tmp_path, wsl)["veo"]["tokens"]
    assert t["loaded"] == 0 and t["total"] < 20


def test_tools_that_are_always_loaded_count_whole(tmp_path, wsl):
    d = {"name": "mcp__x__a", "description": "d" * 2200}
    write(wsl, "s1", [asked(), line("api-request-shape", at(20, 1), shape={"tools": [d, {"name": "Bash"}]}), listed(20, "mcp__x__b", surfacedNames=["mcp__x__c"], surfacedDefinitions=[{"name": "mcp__x__c", "definition": {**d, "name": "mcp__x__c"}}])])
    s = by_name(tmp_path, wsl)["x"]
    assert 1900 < s["tokens"]["loaded"] < 2200
    assert [t["name"] for t in s["tools"]] == ["a", "b", "c"]


def test_the_newest_chat_decides_the_cost(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, *[f"mcp__veo__t{n}" for n in range(50)])])
    write(wsl, "s2", [asked(21), listed(21, "mcp__veo__t1")])
    assert len(by_name(tmp_path, wsl)["veo"]["tools"]) == 1


def test_a_server_that_drops_out_during_a_chat_keeps_what_was_seen(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, "mcp__veo__a", "mcp__veo__b"), listed(20, minute=2, removedNames=["mcp__veo__a", "mcp__veo__b"])])
    assert len(by_name(tmp_path, wsl)["veo"]["tools"]) == 2
    write(wsl, "s2", [asked(21), listed(21, "mcp__veo__a", "mcp__veo__b"), listed(21, minute=2, removedNames=["mcp__veo__a"])])
    assert [t["name"] for t in by_name(tmp_path, wsl)["veo"]["tools"]] == ["b"]


def test_totals_count_servers_that_are_on_and_name_the_unused(tmp_path, wsl):
    configure(wsl, veo={"command": "x"})
    many = [f"mcp__claude_ai_ElevenLabs__tool_number_{n}" for n in range(100)]
    write(wsl, "s0", [asked(1), listed(1, *[f"mcp__gone__tool_number_{n}" for n in range(100)])])  # not in any chat for weeks
    write(wsl, "s1", [asked(), listed(20, *many, "mcp__veo__list"), told(20, **{EL: "x" * 900}), used("mcp__veo__list", "t1")])
    out = look(tmp_path, wsl)
    got = {s["name"]: s for s in out["servers"]}
    [t] = out["totals"]
    assert t["tokens"] == got[EL]["tokens"]["total"] + got["veo"]["tokens"]["total"]
    assert (t["unused"], t["unused_tokens"]) == ([EL], got[EL]["tokens"]["total"])
    settings(wsl, {"deniedMcpServers": [{"serverName": EL}]})
    [t] = look(tmp_path, wsl)["totals"]
    assert (t["tokens"], t["unused"]) == (got["veo"]["tokens"]["total"], [])


# ---- status


def failed(day, name, code="404"):
    return listed(day, failedMcpServers=[{"name": name, "errorCode": code, "error": "https://secret-host.example/abc"}])


LOGIN = [f"mcp__claude_ai_Gmail__{x}" for x in ("authenticate", "complete_authentication")]


def test_a_server_that_needs_a_login(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, *LOGIN, needsAuthMcpServers=["claude.ai Gmail"])])
    assert by_name(tmp_path, wsl)["claude.ai Gmail"]["status"] == "login"


def test_older_records_show_it_only_by_the_login_tools(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, *LOGIN)])
    [s] = look(tmp_path, wsl)["servers"]
    assert (s["key"], s["status"]) == ("claude_ai_Gmail", "login")


def test_logging_in_clears_it(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, *LOGIN, needsAuthMcpServers=["claude.ai Gmail"])])
    write(wsl, "s2", [asked(21), listed(21, "mcp__claude_ai_Gmail__search")])
    assert by_name(tmp_path, wsl)["claude.ai Gmail"]["status"] == "connected"


def test_failed_servers_say_the_code_and_never_the_address(tmp_path, wsl):
    write(wsl, "s1", [asked(), failed(20, "claude.ai tea-reel")])
    out = look(tmp_path, wsl)
    [s] = out["servers"]
    assert (s["status"], s["code"], s["seen"], s["tokens"]) == ("failed", "404", at(20, 1), None)
    assert "secret-host" not in json.dumps(out)


def test_the_newest_chat_wins_also_when_it_was_read_first(tmp_path, wsl):
    write(wsl, "a", [asked(22), listed(22, "mcp__veo__list")])
    write(wsl, "b", [asked(), failed(20, "veo", "CONNECT_TIMEOUT")])
    assert by_name(tmp_path, wsl)["veo"]["status"] == "connected"


@pytest.mark.parametrize("a", [
    {"type": "deferred_tools_delta"}, {"type": "deferred_tools_delta", "addedNames": "x", "failedMcpServers": [7, {"name": None}], "needsAuthMcpServers": {"a": 1}, "surfacedDefinitions": [None, {"name": 3}]},
    {"type": "mcp_instructions_delta", "addedNames": ["a"], "addedBlocks": None}, {"type": "mcp_instructions_delta", "addedNames": [None, "b"], "addedBlocks": ["x"]},
])  # fmt: skip
def test_odd_records_are_skipped(tmp_path, wsl, a):
    write(wsl, "s1", [asked(), line("attachment", at(20, 1), attachment=a), line("api-request-shape", at(20, 1), shape=[1]), used("mcp__veo__list", "t1")])
    assert "veo" in by_name(tmp_path, wsl)


def test_the_text_of_instructions_is_never_kept(tmp_path, wsl):
    write(wsl, "s1", [asked(), told(20, **{EL: "KIWI-SECRET " * 40})])
    assert "KIWI" not in json.dumps(look(tmp_path, wsl))
    import sqlite3

    assert "KIWI" not in "\n".join(sqlite3.connect(tmp_path / "i.db").iterdump())


# ---- turning a server off and on


@pytest.fixture
def eleven(wsl):
    write(wsl, "s1", [asked(), listed(20, "mcp__claude_ai_ElevenLabs__make", "mcp__claude_ai_ElevenLabs__list", "mcp__claude_ai_ElevenLabs_2__make"), told(20, **{EL: "x", EL2: "y"})])
    return wsl


def test_off_adds_the_exact_name_and_keeps_everything_else(tmp_path, eleven):
    f = settings(eleven, {"theme": "dark", "deniedMcpServers": [{"serverUrl": "https://x.example/*"}], "permissions": {"deny": ["Read(x)"]}})
    before = f.read_bytes()
    p, save = change(tmp_path, eleven, EL, "off")
    assert any("claude.ai ElevenLabs" in x for x in p["diff"] if x.startswith("+"))
    assert f.read_bytes() == before  # a preview writes nothing
    done = save()
    assert json.loads(f.read_text()) == {"theme": "dark", "deniedMcpServers": [{"serverUrl": "https://x.example/*"}, {"serverName": EL}], "permissions": {"deny": ["Read(x)"]}}
    got = by_name(tmp_path, eleven)
    assert (bool(got[EL]["off"]), got[EL]["can"], bool(got[EL2]["off"]), got[EL2]["can"]) == (True, "on", False, "off")
    store = writes.ConfirmStore()
    global_edit.undo_apply([eleven], store, global_edit.undo_preview([eleven], done["undo_id"], store)["confirm_id"])
    assert f.read_bytes() == before


def test_on_takes_only_that_entry_out(tmp_path, eleven):
    f = settings(eleven, {"deniedMcpServers": [{"serverName": EL}, {"serverName": EL2}]})
    change(tmp_path, eleven, EL, "on")[1]()
    assert json.loads(f.read_text()) == {"deniedMcpServers": [{"serverName": EL2}]}
    change(tmp_path, eleven, EL2, "on")[1]()
    assert json.loads(f.read_text()) == {}  # no empty list left behind


def test_a_server_that_is_off_stays_listed_when_no_chat_knows_it_any_more(tmp_path, wsl):
    settings(wsl, {"deniedMcpServers": [{"serverName": EL}]})
    write(wsl, "s1", [asked()])
    [s] = look(tmp_path, wsl)["servers"]
    assert (s["name"], s["can"], s["tokens"], s["item"]["scope"]) == (EL, "on", None, "claude.ai")


def test_off_makes_the_settings_file_when_there_is_none(tmp_path, eleven):
    p, save = change(tmp_path, eleven, EL, "off")
    assert p["created"]
    save()
    assert json.loads((eleven.config_dir / "settings.json").read_text()) == {"deniedMcpServers": [{"serverName": EL}]}


@pytest.mark.parametrize("text, code", [("{broken", "not-json"), ("[]", "shape"), ('{"deniedMcpServers": "x"}', "shape")])
def test_refused_when_the_file_is_not_what_it_should_be(tmp_path, eleven, text, code):
    f = settings(eleven, text)
    with pytest.raises(writes.WriteRefused) as e:
        change(tmp_path, eleven, EL, "off")
    assert e.value.code == code
    assert f.read_text() == text


def test_refused_when_the_file_changed_after_the_preview(tmp_path, eleven):
    f = settings(eleven, {"theme": "dark"})
    _, save = change(tmp_path, eleven, EL, "off")
    settings(eleven, {"theme": "light"})
    with pytest.raises(writes.WriteRefused):
        save()
    assert json.loads(f.read_text()) == {"theme": "light"}


def test_a_settings_file_that_is_off_turns_nothing_off(tmp_path, eleven):
    settings(eleven, {"deniedMcpServers": [{"serverName": EL}], "permissions": {"deny": ["mcp__claude_ai_ElevenLabs_2__make"]}, "cleanupPeriodDays": "x"})
    got = by_name(tmp_path, eleven)
    assert got[EL]["off"] is None
    assert got[EL]["ignored"].startswith("Not active: ")
    assert got[EL2]["tools"][0]["blocked"] is None
    p, _ = change(tmp_path, eleven, EL2, "off")
    assert "stays turned off" in p["warnings"][0]


def test_keys_beside_the_change_are_hidden(tmp_path, eleven):
    key = "sk-" + "ant-api03-" + "SECRET" * 4
    settings(eleven, {"env": {"A": key}})
    assert "SECRET" not in json.dumps(change(tmp_path, eleven, EL, "off")[0])


@pytest.mark.parametrize("name", ["claude-artifacts", "ide", "claude-in-chrome"])
def test_built_in_servers_are_not_offered_unless_tried(tmp_path, wsl, name):
    write(wsl, "s1", [asked(), listed(20, f"mcp__{name}__a"), told(20, **{name: "x"})])
    s = by_name(tmp_path, wsl)[name]
    assert s["can"] is None and s["why"]
    assert ("bigger" in s["why"]) == (name == "claude-artifacts")  # measured: Claude Code adds larger tools instead
    assert s["tools"][0]["can"] is None
    for action, tool in (("off", None), ("block", "a")):
        with pytest.raises(writes.NotFound):
            mcp.preview([wsl], tmp_path / "i.db", "wsl", name, action, tool, writes.ConfirmStore())


def test_a_connector_whose_exact_name_is_unknown_is_not_offered(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, "mcp__claude_ai_My_Thing__a")])
    [s] = look(tmp_path, wsl)["servers"]
    assert s["can"] is None and "exact name" in s["why"]


def test_the_other_home_can_supply_the_exact_name(tmp_path, wsl):
    win = make_home(tmp_path, "windows")
    write(wsl, "s1", [asked(), listed(20, "mcp__claude_ai_My_Thing__a")])
    write(win, "s2", [asked(), listed(20, pendingMcpServers=["claude.ai My Thing"])])
    [s] = [s for s in look(tmp_path, wsl, win)["servers"] if s["home"] == "wsl"]
    assert (s["name"], s["can"]) == ("claude.ai My Thing", "off")


def test_all_connectors_off_by_one_setting(tmp_path, eleven):
    settings(eleven, {"disableClaudeAiConnectors": True})
    s = by_name(tmp_path, eleven)[EL]
    assert "disableClaudeAiConnectors" in s["off"] and s["can"] is None


def test_off_by_the_administrator_has_no_switch(tmp_path, eleven):
    (tmp_path / "managed.json").write_text(json.dumps({"deniedMcpServers": [{"serverName": EL}]}))
    s = by_name(tmp_path, eleven)[EL]
    assert "organisation" in s["off"] and s["can"] is None


def test_a_project_server_keeps_its_own_switch(tmp_path, wsl):
    d = wsl.local(APP)
    (d / ".claude").mkdir(parents=True)
    (d / ".mcp.json").write_text(json.dumps({"mcpServers": {"reel": {"command": "x"}}}))
    wsl.claude_json.write_text(json.dumps({"projects": {APP: {}}}))
    write(wsl, "s1", [asked(), listed(20, "mcp__reel__a")])
    s = by_name(tmp_path, wsl)["reel"]
    assert s["can"] is None
    [i] = [i for i in inventory.build([wsl])["items"] if i["kind"] == "mcp"]
    assert i["actions"] == ["mcp-off"] and s["items"] == [i["id"]]


# ---- one tool


def test_block_and_unblock_one_tool(tmp_path, eleven):
    f = settings(eleven, {"permissions": {"allow": ["Bash(ls)"]}})
    before = f.read_bytes()
    change(tmp_path, eleven, EL, "block", "make")[1]()
    assert json.loads(f.read_text())["permissions"] == {"allow": ["Bash(ls)"], "deny": ["mcp__claude_ai_ElevenLabs__make"]}
    tools = {t["name"]: t for t in by_name(tmp_path, eleven)[EL]["tools"]}
    assert (tools["make"]["can"], tools["list"]["can"]) == ("unblock", "block")
    assert by_name(tmp_path, eleven)[EL2]["tools"][0]["blocked"] is None
    change(tmp_path, eleven, EL, "unblock", "make")[1]()
    assert f.read_bytes() == before


def test_a_tool_blocked_by_a_wider_rule_has_no_unblock(tmp_path, eleven):
    settings(eleven, {"permissions": {"deny": ["mcp__claude_ai_ElevenLabs__*"]}})
    [a, _] = by_name(tmp_path, eleven)[EL]["tools"]
    assert (a["blocked"], a["can"]) == ("mcp__claude_ai_ElevenLabs__*", None)


@pytest.mark.parametrize("deny", ["x", {"a": 1}])
def test_block_refuses_a_shape_it_does_not_know(tmp_path, eleven, deny):
    settings(eleven, {"permissions": deny if isinstance(deny, str) else {"deny": deny}})
    with pytest.raises(writes.WriteRefused):
        change(tmp_path, eleven, EL, "block", "make")


def test_a_tool_no_chat_listed_is_refused(tmp_path, eleven):
    with pytest.raises(writes.NotFound):
        change(tmp_path, eleven, EL, "block", "nope")


# ---- the page's requests


def test_the_api(tmp_path, eleven):
    app = create_app("tok", 46189, homes=[eleven], db_path=tmp_path / "i.db")
    c = TestClient(app, base_url="http://127.0.0.1:46189", headers={"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:46189"})
    index.update(tmp_path / "i.db", [eleven])
    try:
        got = c.get("/api/mcp").json()
        assert {s["name"] for s in got["servers"]} == {EL, EL2} and "running" in got
        assert not any(k.startswith("_") for s in got["servers"] for k in s["item"])
        body = {"home": "wsl", "server": "claude_ai_ElevenLabs", "action": "off"}
        p = c.post("/api/mcp/preview", json=body).json()
        assert p["file"] == "settings.json"
        assert c.post("/api/global/apply", json={"confirm_id": p["confirm_id"], "acknowledged": []}).status_code == 200
        assert next(s for s in c.get("/api/mcp").json()["servers"] if s["name"] == EL)["can"] == "on"
        assert c.post("/api/mcp/preview", json={**body, "server": "nope"}).status_code == 404
        assert c.post("/api/mcp/preview", json={**body, "action": "nope"}).status_code == 404
    finally:
        app.close()


def test_a_stopped_wsl_or_unreadable_settings_does_not_break_the_page(tmp_path, eleven, monkeypatch):
    look(tmp_path, eleven)
    from wellkept import wsl as gate

    def no(*a, **k):
        raise gate.Stopped("Ubuntu") if a else OSError()

    monkeypatch.setattr(mcp, "read_json", no)
    [s, _] = mcp.build([eleven], tmp_path / "i.db")["servers"]
    assert (s["calls"], s["can"]) == (0, None)


# ---- /code-review of 2026-12-25


GMAIL = [f"mcp__claude_ai_Gmail__{x}" for x in ("search", "send")]
BLOCKED = {"error": "Blocked by enterprise managed policy"}


def names_of(s):
    return [t["name"] for t in s["tools"]]


def test_a_server_you_turned_off_yourself_is_not_a_failed_one(tmp_path, eleven):
    before = by_name(tmp_path, eleven)[EL]["tokens"]
    write(eleven, "s2", [asked(21), listed(21, "mcp__claude_ai_ElevenLabs__make", "mcp__claude_ai_ElevenLabs__list"), told(21, **{EL: "x"}),
                         listed(21, minute=3, removedNames=["mcp__claude_ai_ElevenLabs__make", "mcp__claude_ai_ElevenLabs__list"], failedMcpServers=[{"name": EL, **BLOCKED}])])  # fmt: skip
    s = by_name(tmp_path, eleven)[EL]
    assert (s["status"], s["tokens"], names_of(s)) == ("connected", before, ["list", "make"])


def test_a_blocked_tool_stays_listed_when_new_chats_no_longer_have_it(tmp_path, eleven):
    settings(eleven, {"permissions": {"deny": ["mcp__claude_ai_ElevenLabs__make", "mcp__claude_ai_ElevenLabs__*x"]}})
    write(eleven, "s2", [asked(21), listed(21, "mcp__claude_ai_ElevenLabs__list")])
    s = by_name(tmp_path, eleven)[EL]
    assert {t["name"]: t["can"] for t in s["tools"]} == {"list": "block", "make": "unblock"}
    assert s["listed"] == 1  # what the cost is about
    change(tmp_path, eleven, EL, "unblock", "make")


def test_every_chat_leaves_out_servers_of_one_project_and_the_ones_off_for_me(tmp_path, wsl):
    d = wsl.local(APP)
    (d / ".claude").mkdir(parents=True)
    (d / ".mcp.json").write_text(json.dumps({"mcpServers": {"reel": {"command": "x"}}}))
    wsl.claude_json.write_text(json.dumps({"projects": {APP: {"mcpServers": {"canva": {"command": "y"}}}}}))
    write(wsl, "s1", [asked(), listed(20, *[f"mcp__reel__tool_number_{n}" for n in range(200)], "mcp__canva__a")])
    out = look(tmp_path, wsl)
    assert out["totals"][0]["tokens"] == 0
    assert all(s["tokens"] and not s["off"] for s in out["servers"])
    (d / ".claude" / "settings.local.json").write_text(json.dumps({"disabledMcpjsonServers": ["reel"]}))
    got = by_name(tmp_path, wsl)
    assert "this project" in got["reel"]["off"] and got["reel"]["can"] is None and not got["canva"]["off"]


def test_the_page_knows_when_a_home_was_never_read_whole(tmp_path, wsl, monkeypatch):
    db = tmp_path / "i.db"
    write(wsl, "s1", [asked(), listed(20, "mcp__veo__list")])
    assert not index.read_whole(db, "wsl")
    real, broken = index._add, {"on": True}

    def stops(*a, **k):
        if broken["on"]:
            raise sqlite3.OperationalError("disk full")  # one odd chat is only skipped; this ends the update
        return real(*a, **k)

    monkeypatch.setattr(index, "_add", stops)
    with pytest.raises(sqlite3.OperationalError):
        index.update(db, [wsl])
    assert not index.read_whole(db, "wsl")
    broken["on"] = False
    index.update(db, [wsl])
    assert index.read_whole(db, "wsl") and not index.read_whole(db, "windows")
    with sqlite3.connect(db) as con:
        con.execute("UPDATE meta SET value = '1' WHERE key = 'schema'")  # an older index: everything is read again
    index.connect(db).close()
    assert not index.read_whole(db, "wsl")


def test_the_api_names_the_homes_that_are_still_being_read(tmp_path, eleven, monkeypatch):
    go, real = threading.Event(), index.update
    monkeypatch.setattr(index, "update", lambda *a, **k: (go.wait(10), real(*a, **k))[1])  # it reads until we say so
    app = create_app("tok", 46189, homes=[eleven], db_path=tmp_path / "i.db")
    c = TestClient(app, base_url="http://127.0.0.1:46189", headers={"X-Wellkept-Token": "tok"})
    try:
        got = c.get("/api/mcp").json()
        assert (got["running"], got["reading"]) == (True, ["wsl"])
        go.set()
        c.post("/api/chats/reindex", headers={"Origin": "http://127.0.0.1:46189"}).raise_for_status()  # waits for the one that runs
        assert c.get("/api/mcp").json()["reading"] == []
    finally:
        go.set()
        app.close()


def test_a_stopped_wsl_keeps_what_was_off(tmp_path, eleven, monkeypatch):
    from wellkept import wsl as gate

    settings(eleven, {"deniedMcpServers": [{"serverName": EL}, {"serverName": EL2}]})
    db, up = tmp_path / "i.db", {"on": True}

    def check(p):
        if not up["on"]:
            raise gate.Stopped("Ubuntu")

    monkeypatch.setattr(gate, "distro_of", lambda p: "Ubuntu")
    monkeypatch.setattr(gate, "check", check)
    index.update(db, [eleven])
    first = mcp.build([eleven], db)
    assert first["totals"][0]["tokens"] == 0
    up["on"] = False
    again = mcp.build([eleven], db)
    assert (again["totals"], [bool(s["off"]) for s in again["servers"]]) == (first["totals"], [True, True])
    monkeypatch.setattr(gate, "_last", {})  # wellkept started while Ubuntu was stopped
    [total] = mcp.build([eleven], db)["totals"]
    assert (total["tokens"], total["unused"]) == (None, [])


def test_settings_that_cannot_be_read_now_give_no_total(tmp_path, eleven, monkeypatch):
    look(tmp_path, eleven)
    monkeypatch.setattr(mcp, "read_json", lambda *a, **k: (None, "unreadable"))
    out = mcp.build([eleven], tmp_path / "i.db")
    assert out["totals"][0]["tokens"] is None
    assert [(s["can"], s["ignored"], s["why"]) for s in out["servers"]] == [(None, None, "Its settings can't be read now.")] * 2


def test_the_server_of_a_plugin_that_is_off_is_off_too(tmp_path, wsl):
    d = wsl.config_dir / "plugins" / "cache" / "m" / "pl" / "1.0"
    d.mkdir(parents=True)
    (d / ".mcp.json").write_text(json.dumps({"mcpServers": {"docs": {"command": "x"}}}))
    (wsl.config_dir / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"pl@m": [{"scope": "user", "installPath": wsl.native(d) if hasattr(wsl, "native") else str(d), "version": "1.0"}]}}))
    write(wsl, "s1", [asked(), listed(20, *[f"mcp__plugin_pl_docs__tool_number_{n}" for n in range(200)])])
    settings(wsl, {"enabledPlugins": {"pl@m": True}})
    s = by_name(tmp_path, wsl)["plugin:pl:docs"]
    assert (s["off"], s["can"]) == (None, "off") and s["item"] is None  # tied to the plugin's own row
    settings(wsl, {"enabledPlugins": {"pl@m": False}})
    out = look(tmp_path, wsl)
    s = next(s for s in out["servers"] if s["name"] == "plugin:pl:docs")
    assert "plugin is turned off" in s["off"] and s["can"] is None
    assert (out["totals"][0]["tokens"], out["totals"][0]["unused"]) == (0, [])


def test_a_login_that_runs_out_during_a_chat(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, *GMAIL), listed(20, *LOGIN, minute=3, removedNames=GMAIL)])
    s = by_name(tmp_path, wsl)["claude_ai_Gmail"]
    assert (s["status"], names_of(s)) == ("login", ["authenticate", "complete_authentication"])


def test_logging_in_during_a_chat(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, *LOGIN), listed(20, minute=2, removedNames=LOGIN), listed(20, *GMAIL, minute=3)])
    s = by_name(tmp_path, wsl)["claude_ai_Gmail"]
    assert (s["status"], names_of(s)) == ("connected", ["search", "send"])


def test_a_server_that_leaves_keeps_the_tools_that_were_loaded_apart(tmp_path, wsl):
    # d8cc05c4, 2026-12-21: 35 of claude-artifacts' tools leave by name; its 7 loaded ones aren't in that list
    names = [f"mcp__claude-artifacts__t{n}" for n in range(35)]
    shape = line("api-request-shape", at(20, 1), shape={"tools": [{"name": f"mcp__claude-artifacts__big{n}", "description": "d" * 900} for n in range(7)]})
    write(wsl, "s1", [asked(), shape, listed(20, *names, minute=2)])
    whole = by_name(tmp_path, wsl)["claude-artifacts"]
    write(wsl, "s1", [asked(), shape, listed(20, *names, minute=2), listed(20, minute=3, removedNames=names)])
    left = by_name(tmp_path, wsl)["claude-artifacts"]
    assert len(left["tools"]) == 42 and left["tokens"] == whole["tokens"]


def test_a_removal_says_what_was_there(tmp_path, wsl):
    names = [f"mcp__veo__t{n}" for n in range(9)]
    write(wsl, "s1", [asked(), listed(20, *names), listed(20, minute=2, removedNames=names), listed(20, names[0], minute=3), listed(20, minute=4, removedNames=names)])
    assert len(by_name(tmp_path, wsl)["veo"]["tools"]) == 9


def test_a_chat_without_tool_search_does_not_set_the_usual_cost(tmp_path, wsl):
    names = ["mcp__veo__a", "mcp__veo__b"]
    write(wsl, "s1", [asked(), listed(20, *names)])
    usual = by_name(tmp_path, wsl)["veo"]["tokens"]
    whole = line("api-request-shape", at(21, 2), shape={"tools": [{"name": n, "description": "d" * 9000} for n in names]})
    write(wsl, "s2", [asked(21), listed(21, toolSearchAbsent=True), whole])
    s = by_name(tmp_path, wsl)["veo"]
    assert (s["tokens"], s["seen"], s["status"]) == (usual, at(21, 2), "connected")


def test_such_a_chat_alone_counts_the_names(tmp_path, wsl):
    whole = line("api-request-shape", at(21, 2), shape={"tools": [{"name": "mcp__veo__a", "description": "d" * 9000}]})
    write(wsl, "s2", [asked(21), listed(21, toolSearchAbsent=True), whole])
    t = by_name(tmp_path, wsl)["veo"]["tokens"]
    assert t["loaded"] == 0 and 0 < t["total"] < 20


def test_the_latest_request_decides_which_tools_are_loaded(tmp_path, wsl):
    d = {"name": "mcp__veo__a", "description": "d" * 9000}
    write(wsl, "s1", [asked(), line("api-request-shape", at(20, 1), shape={"tools": [d]}), line("api-request-shape", at(20, 2), shape={"tools": [{**d, "defer_loading": True}]})])
    t = by_name(tmp_path, wsl)["veo"]["tokens"]
    assert t["loaded"] == 0 and 0 < t["total"] < 20


def test_a_server_no_file_sets_up_does_not_come_with_claude_code(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, *[f"mcp__old__tool_number_{n}" for n in range(200)], "mcp__ide__run")])
    out = look(tmp_path, wsl)
    got = {s["name"]: s for s in out["servers"]}
    assert (got["old"]["from"], got["old"]["item"]["scope"], got["old"]["can"], got["old"]["why"]) == ("elsewhere", "elsewhere", "off", None)
    assert got["ide"]["from"] == "built-in"
    assert out["totals"][0]["tokens"] == got["ide"]["tokens"]["total"]  # a removed server is in no new chat


@pytest.mark.parametrize("mine, managed, by", [
    (["mcp__claude_ai_ElevenLabs", "mcp__claude_ai_ElevenLabs__make"], [], "mcp__claude_ai_ElevenLabs"),
    (["mcp__claude_ai_ElevenLabs__make"], ["mcp__claude_ai_ElevenLabs__make"], "mcp__claude_ai_ElevenLabs__make"),
])  # fmt: skip
def test_no_unblock_while_another_rule_blocks_it_too(tmp_path, eleven, mine, managed, by):
    settings(eleven, {"permissions": {"deny": mine}})
    (tmp_path / "managed.json").write_text(json.dumps({"permissions": {"deny": managed}}))
    make = next(t for t in by_name(tmp_path, eleven)[EL]["tools"] if t["name"] == "make")
    assert (make["blocked"], make["can"]) == (by, None)


def test_servers_blocked_by_address_or_command_are_not_judged(tmp_path, eleven):
    configure(eleven, veo={"command": "x"}, web={"type": "http", "url": "https://web.example/mcp"})
    write(eleven, "s2", [asked(), listed(20, "mcp__veo__a", "mcp__web__a", "mcp__ide__run")])
    assert not any(s["unclear"] for s in look(tmp_path, eleven)["servers"])
    settings(eleven, {"deniedMcpServers": [{"serverCommand": ["x"]}]})
    assert {n for n, s in by_name(tmp_path, eleven).items() if s["unclear"]} == {"veo"}
    settings(eleven, {})
    (tmp_path / "managed.json").write_text(json.dumps({"deniedMcpServers": [{"serverUrl": "https://web.example/*"}]}))
    assert {n for n, s in by_name(tmp_path, eleven).items() if s["unclear"]} == {"web", EL, EL2}


def test_what_may_be_blocked_is_not_called_unused(tmp_path, wsl):
    configure(wsl, veo={"command": "x"})
    write(wsl, "s1", [asked(), listed(20, *[f"mcp__veo__tool_number_{n}" for n in range(200)])])
    assert look(tmp_path, wsl)["totals"][0]["unused"] == ["veo"]
    settings(wsl, {"deniedMcpServers": [{"serverCommand": ["x"]}]})
    assert look(tmp_path, wsl)["totals"][0]["unused"] == []


def test_never_used_is_not_said_while_a_chat_is_missing(tmp_path, wsl, monkeypatch):
    """The only call may be in the chat that couldn't be read."""
    from wellkept.parse import transcript

    big = [f"mcp__veo__tool_{n}_{'x' * 60}" for n in range(200)]
    write(wsl, "s1", [asked(), listed(20, *big)])
    write(wsl, "s2", [asked()])
    db = tmp_path / "i.db"
    settings = wsl.config_dir.parent / ".claude.json"
    settings.write_text(json.dumps({"mcpServers": {"veo": {"command": "veo"}}}))

    def total():
        index.update(db, [wsl])
        got = mcp.build([wsl], db)
        return got["totals"][0], got["servers"][0]

    t, s = total()
    assert (t["unused"], t["skipped"], s["missed"]) == (["veo"], 0, 0)
    real = transcript.parse
    monkeypatch.setattr(transcript, "parse", lambda p: {}["x"] if p.stem.endswith("s3") or p.stem == "s3" else real(p))
    write(wsl, "s3", [asked()])
    t, s = total()
    assert (t["unused"], t["unused_tokens"], t["skipped"], s["missed"]) == ([], 0, 1, 1)
    assert t["tokens"]  # what a chat costs is still known


# ---- one tool, for its drawer (2026-12-27)


def definition(name, text="Finds mail.", **more):
    props = {"q": {"type": "string", "description": "Words to look for"}, "max": {"type": ["integer", "null"]}, "sort": {"enum": ["new", "old"]}, "odd": 7}
    return {"name": name, "description": text, "input_schema": {"type": "object", "properties": props, "required": ["q"]}, **more}


def shape(day, *tools, minute=2):
    return line("api-request-shape", at(day, minute), shape={"tools": list(tools)})


def one(tmp_path, *homes, home="wsl", server="claude_ai_Gmail", tool="search"):
    index.update(tmp_path / "i.db", list(homes))
    return mcp.tool(list(homes), tmp_path / "i.db", home, server, tool)


def test_a_loaded_tool_has_its_description_and_inputs(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, *GMAIL), shape(20, definition(GMAIL[0], "Old words.")), shape(21, definition(GMAIL[0], defer_loading=True))])
    got = one(tmp_path, wsl)
    assert (got["full"], got["description"], got["seen"]) == (GMAIL[0], "Finds mail.", at(21, 2))
    assert got["inputs"] == [
        {"name": "q", "type": "string", "required": True, "description": "Words to look for", "choices": []},
        {"name": "max", "type": "integer", "required": False, "description": "", "choices": []},
        {"name": "sort", "type": "", "required": False, "description": "", "choices": ["new", "old"]},
        {"name": "odd", "type": "", "required": False, "description": "", "choices": []},
    ]
    assert got["tokens"] > 50


def test_a_tool_that_joined_during_the_chat(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, surfacedDefinitions=[{"name": GMAIL[0], "listing": "x", "definition": definition(GMAIL[0])}])])
    assert one(tmp_path, wsl)["description"] == "Finds mail."


def test_a_tool_known_only_by_name_says_so(tmp_path, wsl):
    write(wsl, "s1", [asked(), listed(20, *GMAIL)])
    got = one(tmp_path, wsl)
    assert (got["description"], got["inputs"], got["tokens"], got["seen"], got["chats"], got["more"]) == (None, [], None, None, [], 0)


def test_the_other_home_describes_an_account_server_but_not_one_of_yours(tmp_path, wsl):
    win = make_home(tmp_path, "windows")
    write(win, "w1", [asked(), shape(20, definition(GMAIL[0]), definition("mcp__veo__make"))])
    write(wsl, "s1", [asked(), listed(20, GMAIL[0], "mcp__veo__make")])
    assert one(tmp_path, wsl, win)["description"] == "Finds mail."
    assert one(tmp_path, wsl, win, server="veo", tool="make")["description"] is None  # may be another program there


def test_keys_in_a_description_are_hidden_and_a_huge_one_is_cut(tmp_path, wsl):
    key = "sk-ant-" + "api03-" + "A1b2C3d4" * 6
    write(wsl, "s1", [asked(), shape(20, definition(GMAIL[0], f"Use {key} here. " + "x " * 30_000))])
    got = one(tmp_path, wsl)
    assert key not in got["description"] and "•••" in got["description"] and len(got["description"]) <= 20_000
    assert key not in "\n".join(sqlite3.connect(tmp_path / "i.db").iterdump())


def test_where_a_tool_was_used_one_row_per_chat_at_its_last_call(tmp_path, wsl):
    a, b = used(GMAIL[0], "c1", minute=5), used(GMAIL[0], "c2", minute=9)
    write(wsl, "s1", [asked(), listed(20, *GMAIL), a, b, used(GMAIL[1], "c3", minute=11)])
    write(wsl, "s2", [asked(21), used(GMAIL[0], "c4", day=21)])
    write(wsl, "s3", [asked(22)])
    write(wsl, "s3", [used(GMAIL[0], "c5", day=22)], sub="x1")
    got = one(tmp_path, wsl)
    assert [(c["last"], c["calls"]) for c in got["chats"]] == [(at(22, 5), 1), (at(21, 5), 1), (at(20, 9), 2)]
    assert got["chats"][0]["message"] is None  # a helper made it: only its chat can be opened
    con = sqlite3.connect(tmp_path / "i.db")
    assert con.execute("SELECT uuid FROM messages WHERE id=?", (got["chats"][2]["message"],)).fetchone()[0] == b["uuid"]


def test_a_copied_call_counts_for_the_first_chat_only(tmp_path, wsl):
    call = used(GMAIL[0], "c1")
    write(wsl, "s1", [asked(), call])
    write(wsl, "s2", [asked(), {**call, "forkedFrom": {"sessionId": "s1", "messageUuid": call["uuid"]}}])
    assert [c["calls"] for c in one(tmp_path, wsl)["chats"]] == [1]


def test_many_chats_are_cut_and_counted(tmp_path, wsl):
    for n in range(1, 13):
        write(wsl, f"s{n}", [asked(n), used(GMAIL[0], f"c{n}", day=n)])
    got = one(tmp_path, wsl)
    assert (len(got["chats"]), got["more"]) == (8, 4)


@pytest.mark.parametrize("tool", [{"name": GMAIL[0], "description": 5, "input_schema": [1]}, {"name": GMAIL[0], "description": "x", "input_schema": {"properties": [1], "required": 3}}, {"name": GMAIL[0]}])
def test_odd_definitions_are_no_error(tmp_path, wsl, tool):
    write(wsl, "s1", [asked(), shape(20, tool)])
    assert one(tmp_path, wsl)["inputs"] == []


def test_the_api_of_one_tool(tmp_path, wsl):
    write(wsl, "s1", [asked(), shape(20, definition(GMAIL[0]))])
    index.update(tmp_path / "i.db", [wsl])
    app = create_app("tok", 46189, homes=[wsl], db_path=tmp_path / "i.db")
    c = TestClient(app, base_url="http://127.0.0.1:46189", headers={"X-Wellkept-Token": "tok"})
    try:
        q = {"home": "wsl", "server": "claude_ai_Gmail", "tool": "search"}
        assert c.get("/api/mcp/tool", params=q).json()["description"] == "Finds mail."
        assert c.get("/api/mcp/tool", params={**q, "home": "nope"}).status_code == 404
    finally:
        app.close()
