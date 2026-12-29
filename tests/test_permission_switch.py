"""Removing a permission rule, and turning one off and on (measured). Off: the rule moves to our own list,
"wellkept-off", in the same settings file. Claude Code leaves that list alone, also when it saves the file."""

import json

import pytest
from test_permissions import World, one, put, rules

from wellkept import writes
from wellkept.features import global_edit, inventory, retention, settings_edit, sync, uninstall
from wellkept.parse import settings_check


@pytest.fixture(autouse=True)
def own_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    f = tmp_path / "managed" / "managed-settings.json"
    monkeypatch.setattr(retention, "MANAGED", dict.fromkeys(("windows", "macos", "linux"), str(f)))
    return f


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


@pytest.fixture
def store():
    return writes.ConfirmStore()


def user(w):
    return w.root / ".claude" / "settings.json"


def data(path):
    return json.loads(path.read_text())


def do(w, store, i, action):
    p = settings_edit.preview([w.home], i["id"], action, store)
    return p, global_edit.apply([w.home], store, p["confirm_id"])["undo_id"]


def undo(w, store, undo_id):
    global_edit.undo_apply([w.home], store, global_edit.undo_preview([w.home], undo_id, store)["confirm_id"])


def test_off_moves_the_rule_and_on_moves_it_back(w, store):
    put(user(w), json.dumps({"model": "opus", "permissions": {"deny": ["Read(./x)"], "allow": ["Bash(ls *)", "Bash(curl *)"]}}, indent=2) + "\n")
    before = user(w).read_bytes()
    i = one(rules(w), "Bash(curl *)")
    assert i["actions"] == ["permission-off", "permission-remove"] and not i["detail"]["paused"]
    _, u = do(w, store, i, "permission-off")
    assert data(user(w)) == {"model": "opus", "permissions": {"deny": ["Read(./x)"], "allow": ["Bash(ls *)"]}, "wellkept-off": {"allow": ["Bash(curl *)"]}}
    off = one(rules(w), "Bash(curl *)")
    assert off["id"] == i["id"]  # its page stays open
    assert off["detail"]["paused"] and off["detail"]["list"] == "allow" and off["actions"] == ["permission-on", "permission-remove"]
    do(w, store, off, "permission-on")
    assert user(w).read_bytes() == before
    undo(w, store, do(w, store, one(rules(w), "Bash(curl *)"), "permission-off")[1])
    assert user(w).read_bytes() == before


@pytest.mark.parametrize("lst", ["allow", "ask", "deny"])
def test_remove_a_rule_and_undo(w, store, lst):
    w.user(**{lst: ["Bash(curl *)"]})
    before = user(w).read_bytes()
    _, u = do(w, store, one(rules(w), "Bash(curl *)"), "permission-remove")
    assert data(user(w)) == {} and rules(w) == []  # no empty list is left behind
    undo(w, store, u)
    assert user(w).read_bytes() == before


def test_remove_one_that_is_off(w, store):
    put(user(w), {"permissions": {"allow": []}, "wellkept-off": {"deny": ["Read(./x)"], "allow": ["WebSearch"]}})
    do(w, store, one(rules(w), "Read(./x)"), "permission-remove")
    assert data(user(w)) == {"permissions": {"allow": []}, "wellkept-off": {"allow": ["WebSearch"]}}


def test_a_projects_own_rule(w, store):
    w.project("app", allow=["Bash(npm test)"])
    f = w.root / "app" / ".claude" / "settings.local.json"
    do(w, store, one(rules(w), "Bash(npm test)"), "permission-off")
    assert data(f) == {"wellkept-off": {"allow": ["Bash(npm test)"]}}


def test_a_shared_rule_can_only_be_removed_and_an_organisations_not_at_all(w, store, own_data):
    put(own_data, {"permissions": {"deny": ["WebSearch"]}})
    w.project("app", file="settings.json", allow=["Bash(npm test)"])
    assert one(rules(w), "WebSearch")["actions"] == []
    i = one(rules(w), "Bash(npm test)")
    assert i["actions"] == ["permission-remove"]
    with pytest.raises(writes.NotFound):
        settings_edit.preview([w.home], i["id"], "permission-off", store)
    do(w, store, i, "permission-remove")
    assert data(w.root / "app" / ".claude" / "settings.json") == {}


def test_allowed_again_while_it_was_off(w, store):
    put(user(w), {"permissions": {"allow": ["Bash(curl *)"]}, "wellkept-off": {"allow": ["Bash(curl *)"]}})
    got = [i for i in rules(w) if i["name"] == "Bash(curl *)"]
    assert sorted(i["detail"]["paused"] for i in got) == [False, True] and len({i["id"] for i in got}) == 2
    do(w, store, next(i for i in got if i["detail"]["paused"]), "permission-on")
    assert data(user(w)) == {"permissions": {"allow": ["Bash(curl *)"]}}  # not twice


def test_a_rule_that_is_off_is_not_judged_and_judges_nobody(w):
    put(user(w), {"permissions": {"allow": ["Bash(curl *)", "Bash(ls -a)"]}, "wellkept-off": {"deny": ["Bash(curl *)"], "allow": ["Bash(ls *)", "Bsh"]}})
    got = rules(w)
    assert len(got) == 5 and all(not i["badges"] and not i["detail"]["note"] for i in got)


def test_it_says_which_other_rule_still_does_the_same(w):
    w.user(allow=["Bash(curl *)"], deny=["Read(./x)"])
    w.project("app", allow=["Bash(curl example.com)", "Bash(curl *)"])
    got = rules(w)
    assert one(got, "Bash(curl example.com)")["detail"]["also"] == "Bash(curl *) (~/.claude/settings.json)"
    assert one(got, "Bash(curl *)", scope="local")["detail"]["also"] == "Bash(curl *) (~/.claude/settings.json)"
    assert one(got, "Bash(curl *)", scope="user")["detail"]["also"] is None  # the project's own counts only there
    assert one(got, "Read(./x)")["detail"]["also"] is None


def test_a_value_that_is_no_text_can_be_removed_only(w, store):
    w.user(allow=[5, "WebSearch"])
    i = one(rules(w), "5")
    assert i["actions"] == ["permission-remove"]
    do(w, store, i, "permission-remove")
    assert data(user(w)) == {"permissions": {"allow": ["WebSearch"]}}


def test_a_secret_in_a_rule_stays_masked(w, store):
    key = "sk-" + "ant-api03-" + "SECRET" * 4
    w.user(allow=[f"Bash(curl -H {key} *)", "WebSearch"])
    i = next(i for i in rules(w) if i["name"] != "WebSearch")
    p, _ = do(w, store, i, "permission-off")
    assert key not in json.dumps(p) and key not in json.dumps(inventory.build([w.home])) and key in user(w).read_text()


def test_a_list_of_another_shape_is_left_alone(w, store):
    for bad in ("x", ["x"], {"allow": "x"}):
        put(user(w), {"permissions": {"allow": ["WebSearch"]}, "wellkept-off": bad})
        [i] = rules(w)
        with pytest.raises(writes.WriteRefused, match="wellkept-off"):
            settings_edit.preview([w.home], i["id"], "permission-off", store)


def test_our_list_is_no_unknown_setting(w):
    assert settings_check.problems({"wellkept-off": {"allow": ["WebSearch"]}}) == []


def test_sync_and_uninstall_know_our_list(w, tmp_path):
    put(user(w), {"model": "opus", "wellkept-off": {"allow": ["WebSearch"], "deny": ["Read(./x)"]}})
    assert [t.name for t in sync._settings(w.home)[0]] == ["model"]
    notes = uninstall.find([w.home], lambda *a: None).notes
    assert any("2 permission rules" in n and "~/.claude/settings.json" in n and "wellkept-off" in n for n in notes)
