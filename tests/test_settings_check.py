"""Health badges for settings files. The fixture is what Claude Code 2.1.358 itself said about each
file in a sandbox (measured): "off" = the whole file was left out, "entry" = only that setting, "ok" = no word."""

import json
from pathlib import Path

import pytest

from wellkept import writes
from wellkept.features import global_edit, inventory, retention, settings_edit
from wellkept.homes import Home
from wellkept.parse import settings_check as sc

CASES = json.loads((Path(__file__).parent / "fixtures" / "settings-2.1.358.json").read_text())
SECRET = "sk-" + "ant-api03-" + "SECRET" * 4


# A rule that isn't text has its own badge under Permissions, so the file doesn't say it too.
@pytest.mark.parametrize("c", [c for c in CASES if c["name"] != "allow|mixed"], ids=lambda c: c["name"])
def test_says_what_claude_code_said(c):
    found = [p for p in sc.problems(c["settings"]) if p["level"] == "error" and not p.get("typo")]
    got = "off" if any(p["off"] for p in found) else "entry" if found else "ok"
    assert got == c["got"], found


def one(data):
    (p,) = sc.problems(data)
    return p


def test_a_quoted_word_or_number_loses_its_quotes():
    p = one({"verbose": "true"})
    assert p["off"] and p["text"] == 'Whole file is off: "verbose" must be true or false, without quotes'
    assert sc.fixed({"verbose": "true", "model": "opus"}, p) == {"verbose": True, "model": "opus"}
    p = one({"cleanupPeriodDays": "365"})
    assert "must be a number, without quotes" in p["text"]
    assert sc.fixed({"cleanupPeriodDays": "365"}, p) == {"cleanupPeriodDays": 365}
    # Quotes around something that still wouldn't be right are no fix.
    assert one({"cleanupPeriodDays": "0"})["fix"] == "remove"


def test_another_wrong_type_is_removed_except_where_that_drops_protection():
    p = one({"model": 5, "verbose": True})
    assert p["fix"] == "remove" and sc.fixed({"model": 5, "verbose": True}, p) == {"verbose": True}
    for data in ({"permissions": {"deny": "Bash"}}, {"sandbox": {"network": {"deniedDomains": 5}}}, {"hooks": "x"}, {"hooks": {"PreToolUse": [{"hooks": 5}]}}, {"disableAllHooks": 1, "permissions": 5}):
        assert all(p["fix"] is None for p in sc.problems(data) if p["key"].split(".")[0] in ("permissions", "sandbox", "hooks"))
    p = one({"permissions": {"denyInsteadOfPrompting": "true"}})
    assert sc.fixed({"permissions": {"denyInsteadOfPrompting": "true"}}, p) == {"permissions": {"denyInsteadOfPrompting": True}}


def test_a_misspelled_key_gets_its_right_name_in_the_same_place():
    data = {"a": 1, "clenupPeriodDays": 365, "model": "opus"}
    p = next(p for p in sc.problems(data) if p["key"] == "clenupPeriodDays")
    assert (p["level"], p["off"], p["fix"]) == ("error", False, "rename")
    assert p["text"] == 'Claude Code ignores "clenupPeriodDays". Did you mean "cleanupPeriodDays"?'
    assert list(sc.fixed(data, p).items()) == [("a", 1), ("cleanupPeriodDays", 365), ("model", "opus")]
    # The right one is there too: the misspelled one only goes.
    both = {"clenupPeriodDays": 365, "cleanupPeriodDays": 90}
    p = one(both)
    assert p["fix"] == "remove" and sc.fixed(both, p) == {"cleanupPeriodDays": 90}
    # A right name with a wrong value would turn the whole file off, which is worse.
    assert one({"clenupPeriodDays": "a year"})["fix"] == "remove"
    p = one({"permissions": {"alow": ["Bash(ls)"]}})
    assert sc.fixed({"permissions": {"alow": ["Bash(ls)"]}}, p) == {"permissions": {"allow": ["Bash(ls)"]}}


def test_any_other_unknown_key_is_a_quiet_note_with_the_lists_date():
    p = one({"somethingNew": True})
    assert (p["level"], p["off"], p["fix"]) == ("note", False, None)
    assert p["text"] == '"somethingNew" isn\'t in wellkept\'s list of settings (Claude Code 2.1.358, 2026-12-25).'


def test_known_keys_and_free_ones_are_left_alone():
    assert sc.problems({"$schema": "x", "env": {"ANY": 5}, "enabledPlugins": {"a@b": True}, "effortLevel": "high", "statusLine": {"type": "command", "command": "x", "padding": 0}, "pluginConfigs": {"x": {"y": 1}}, "skillOverrides": {"x": "off"}}) == []


def test_text_never_holds_a_value_or_a_key():
    text = json.dumps(sc.problems({SECRET: 1, "verbose": SECRET, "hooks": {"PreToolUse": [{"hooks": [{"type": SECRET}]}], SECRET: []}, "teammateMode": SECRET}))
    assert SECRET not in text


# --- in the Inventory


@pytest.fixture
def h(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    root = tmp_path / "u"
    (root / ".claude").mkdir(parents=True)
    (root / "app" / ".claude").mkdir(parents=True)
    (root / ".claude.json").write_text(json.dumps({"projects": {str(root / "app"): {}}}))
    return Home("wsl", "Test on WSL", root, str(root), False, root / ".claude")


def put(h, data):
    path = h.config_dir / "settings.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data, indent=2) + "\n")
    return path


def items(h, kind):
    return [i for i in inventory.build([h])["items"] if i["kind"] == kind]


HOOK = {"SessionStart": [{"hooks": [{"type": "command", "command": "true"}]}]}


def test_a_file_that_is_off_says_so_and_so_does_everything_in_it(h):
    put(h, {"verbose": "true", "hooks": HOOK, "permissions": {"deny": ["Read(**/.env)"], "allow": ["Read(**/.env)"]}})
    (f,) = items(h, "settings")
    assert [b["text"] for b in f["badges"]] == ['Whole file is off: "verbose" must be true or false, without quotes']
    assert f["detail"]["off"] == {"hooks": 1, "rules": 2}
    off = "Not active: ~/.claude/settings.json is turned off by an error"
    (hook,) = items(h, "hook")
    assert hook["detail"]["off"] == off and hook["badges"] == []  # the file is the one thing to fix
    deny, allow = sorted(items(h, "permission"), key=lambda i: i["detail"]["list"] != "deny")
    assert deny["detail"]["off"] == allow["detail"]["off"] == off
    assert allow["badges"] == []  # a rule that isn't active can't beat another one


def test_rules_of_an_off_file_beat_nothing_elsewhere(h):
    put(h, {"verbose": 5, "permissions": {"deny": ["Bash(ls *)"]}})
    local = h.root / "app" / ".claude" / "settings.local.json"
    local.write_text(json.dumps({"permissions": {"allow": ["Bash(ls *)"]}}))
    allow = next(i for i in items(h, "permission") if i["detail"]["list"] == "allow")
    assert allow["badges"] == [] and not allow["detail"].get("off")
    put(h, {"verbose": True, "permissions": {"deny": ["Bash(ls *)"]}})
    allow = next(i for i in items(h, "permission") if i["detail"]["list"] == "allow")
    assert allow["badges"]


def test_broken_json_is_off_too(h):
    put(h, '{"model": "opus",}')
    (f,) = items(h, "settings")
    assert f["badges"][0]["text"].startswith("Whole file is off: broken JSON (line 1") and f["detail"]["off"] == {"hooks": None, "rules": None}


def test_a_broken_stop_hook_is_only_left_out_itself(h):
    put(h, {"hooks": {**HOOK, "Stop": [{"hooks": [{"type": "command", "command": "true", "timeout": "5"}]}]}})
    (f,) = items(h, "settings")
    assert "off" not in f["detail"] and len(f["badges"]) == 1
    assert not any(i["detail"].get("off") for i in items(h, "hook"))


def test_odd_shapes_never_break_the_page(h):
    for c in CASES:
        put(h, c["settings"])
        assert len(items(h, "settings")) == 1
        retention._setting(h.config_dir / "settings.json")


def test_fix_shows_a_masked_diff_and_undo_is_byte_for_byte(h):
    path = put(h, {"env": {"K": SECRET}, "verbose": "true"})
    before = path.read_bytes()
    (f,) = items(h, "settings")
    assert f["actions"] == ["fix:verbose"]
    store = writes.ConfirmStore()
    p = settings_edit.preview([h], f["id"], "fix:verbose", store)
    assert SECRET not in json.dumps(p) and any(ln.startswith("+") and "true" in ln and '"true"' not in ln for ln in p["diff"])
    done = global_edit.apply([h], store, p["confirm_id"])
    assert json.loads(path.read_text()) == {"env": {"K": SECRET}, "verbose": True}
    assert items(h, "settings")[0]["badges"] == []
    u = global_edit.undo_preview([h], done["undo_id"], store)
    global_edit.undo_apply([h], store, u["confirm_id"])
    assert path.read_bytes() == before


def test_a_fix_is_judged_on_the_file_as_it_is_now(h):
    path = put(h, {"verbose": "true"})
    (f,) = items(h, "settings")
    store = writes.ConfirmStore()
    path.write_text('{"verbose": true}')
    with pytest.raises((writes.NotFound, writes.WriteRefused)):
        settings_edit.preview([h], f["id"], "fix:verbose", store)
    path.write_text('{"verbose": "true"}')
    p = settings_edit.preview([h], f["id"], "fix:verbose", store)
    path.write_text('{"verbose": "true", "model": "opus"}')
    with pytest.raises(writes.WriteRefused):
        global_edit.apply([h], store, p["confirm_id"])
    assert "opus" in path.read_text()


def test_every_offered_fix_leaves_a_file_claude_code_loads():
    for c in CASES:
        for p in sc.problems(c["settings"]):
            if p["fix"]:
                left = sc.fixed(c["settings"], p)
                assert not any(q["key"] == p["key"] and q["level"] == "error" for q in sc.problems(left)), c["name"]


# --- the cleanup


@pytest.mark.parametrize("data, days, paused", [
    ({"cleanupPeriodDays": 10, "verbose": "true"}, None, True),
    ({"cleanupPeriodDays": 10, "hooks": {"PreToolUse": [{"matcher": ["Bash"], "hooks": []}]}}, None, True),
    ({"cleanupPeriodDays": 10, "hooks": {"Stop": [{"matcher": ["Bash"], "hooks": []}]}}, 10, False),
    ({"cleanupPeriodDays": 10, "permissions": {"allow": ["Bash(ls) x"]}}, 10, False),
    ({"cleanupPeriodDays": 10, "clenup": 1}, 10, False),
    ({"verbose": "true"}, None, False),  # no number of days in it: the default of 30 runs
    ({"clenupPeriodDays": 365}, None, False),
])  # fmt: skip
def test_cleanup_is_paused_exactly_when_it_was_in_the_sandbox(h, data, days, paused):
    got = retention._setting(put(h, data))
    assert (got[0], bool(got[1])) == (days, paused)


# --- the list's age


@pytest.mark.parametrize("seen, old", [("2.1.359", True), ("2.2.0", True), ("2.1.358", False), ("2.1.99", False), (None, False), ("odd", False)])
def test_the_quiet_note_says_when_the_list_may_be_out_of_date(h, seen, old):
    put(h, {"somethingNew": True, "clenupPeriodDays": 9})
    (f,) = [i for i in inventory.build([h], newest=seen)["items"] if i["kind"] == "settings"]
    (note,) = f["detail"]["notes"]
    assert note.endswith(f" You already use {seen}, so this list may be out of date.") == old
    assert len(f["badges"]) == 1 and "out of date" not in f["badges"][0]["text"]


# --- /code-review, 2026-12-25


def off(data):
    return any(p["off"] for p in sc.problems(data))


def test_a_name_with_a_dot_is_only_ignored():
    p = one({"permissions.deny": ["Read(**/.env)"]})
    assert (p["level"], p["off"], p["fix"]) == ("error", False, None) and 'inside "permissions"' in p["text"]
    assert not off({"sandbox.enabled": "yes"}) and not off({"env": {"A.B": 5}})


def test_no_fix_drops_rules_or_hooks_under_a_misspelled_name():
    for data in ({"permission": {"deny": ["x"]}, "permissions": {"allow": []}}, {"hook": {"Stop": []}, "hooks": {}}, {"permission": 5}, {"sandbx": {"enabled": True}, "sandbox": {}}):
        assert one(data)["fix"] is None, data
    assert one({"permission": {"deny": ["x"]}})["fix"] == "rename"


def test_a_rename_never_turns_a_working_file_off():
    for data in ({"permission": {"deny": "x"}}, {"hook": {"PreToolUse": [{"hooks": 5}]}}, {"statusLin": {"type": "command"}}):
        assert not off(data)
        for p in sc.problems(data):
            if p["fix"]:
                assert not off(sc.fixed(data, p)), data


@pytest.mark.parametrize("v", ["NaN", "Infinity", "1e999", '"NaN"', '"Infinity"', '"1e999"'])
def test_numbers_that_are_none_never_break_the_page(h, v):
    path = put(h, '{"cleanupPeriodDays": %s, "permissions": {"allow": ["x"]}}' % v)
    (f,) = items(h, "settings")
    assert f["badges"][0]["text"].startswith("Whole file is off")
    assert retention._setting(path)[1]


def test_nan_makes_the_file_unreadable_for_claude_code(h):
    path = put(h, '{"somethingNew": NaN, "cleanupPeriodDays": 9}')
    assert "broken JSON" in items(h, "settings")[0]["badges"][0]["text"]
    assert "broken JSON" in retention._setting(path)[1]


def test_a_misspelled_env_shows_no_values(h):
    put(h, {"envs": {"DB_PASSWORD": "hunter2"}, "model": "opus"})
    (f,) = items(h, "settings")
    store = writes.ConfirmStore()
    p = settings_edit.preview([h], f["id"], f["actions"][0], store)
    done = global_edit.apply([h], store, p["confirm_id"])
    u = global_edit.undo_preview([h], done["undo_id"], store)
    assert p["diff"] and u["diff"] and "hunter2" not in json.dumps([p, u])


def test_an_administrators_file_counts_although_one_value_is_wrong(tmp_path):
    f = tmp_path / "managed-settings.json"
    f.write_text(json.dumps({"disableAllHooks": True, "verbose": "true"}))
    assert sc.in_effect(f, managed=True)["disableAllHooks"] is True and sc.in_effect(f) == {}


def test_what_a_file_that_is_off_says_about_servers_and_plugins_doesnt_count(h):
    app = h.root / "app"
    (app / ".mcp.json").write_text(json.dumps({"mcpServers": {"db": {"command": "x"}}}))
    local = app / ".claude" / "settings.local.json"
    local.write_text(json.dumps({"verbose": 5, "disabledMcpjsonServers": ["db"]}))
    put(h, {"verbose": 5, "enabledPlugins": {"a@b": True}})
    (db,) = items(h, "mcp")
    assert db["detail"]["off_for_me"] is False and db["actions"] == [] and db["detail"]["off_ignored"].startswith("Not active: ")
    (plugin,) = items(h, "plugin")
    assert plugin["detail"]["off"] == "Not active: ~/.claude/settings.json is turned off by an error"
    assert inventory.find([h], plugin["id"])["detail"]["off"]
    local.write_text(json.dumps({"disabledMcpjsonServers": ["db"]}))
    put(h, {"enabledPlugins": {"a@b": True}})
    (db,), (plugin,) = items(h, "mcp"), items(h, "plugin")
    assert db["detail"]["off_for_me"] and db["actions"] == ["mcp-on"] and not plugin["detail"].get("off")


def test_the_fix_works_for_a_repos_file_above_the_folder_you_use(h):
    repo = h.root / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "sub").mkdir()
    (repo / ".claude").mkdir()
    local = repo / ".claude" / "settings.local.json"
    local.write_text(json.dumps({"verbose": "true", "permissions": {"deny": ["x"]}}, indent=2) + "\n")
    (h.root / ".claude.json").write_text(json.dumps({"projects": {str(repo / "sub"): {}}}))
    (f,) = [i for i in items(h, "settings") if i["badges"]]
    store = writes.ConfirmStore()
    p = settings_edit.preview([h], f["id"], "fix:verbose", store)
    global_edit.apply([h], store, p["confirm_id"])
    assert json.loads(local.read_text())["verbose"] is True
    assert not settings_edit.known_file(h, str(h.root / "elsewhere" / ".claude" / "settings.local.json"))
