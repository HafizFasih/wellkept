"""What one save changed in a settings file, in a word or two, for the Trash page. Names only, never values."""

import json

import pytest

from wellkept.features.settings_words import about


def b(d):
    return json.dumps(d).encode()


@pytest.mark.parametrize(
    "old, new, said",
    [
        ({}, {"deniedMcpServers": [{"serverName": "github"}]}, ("mcp", "github", "turned off")),
        ({"deniedMcpServers": [{"serverName": "github"}, {"serverName": "x"}]}, {"deniedMcpServers": [{"serverName": "x"}]}, ("mcp", "github", "turned on")),
        ({"disabledMcpjsonServers": ["a"]}, {"disabledMcpjsonServers": ["a", "b"]}, ("mcp", "b", "turned off")),
        ({}, {"permissions": {"deny": ["mcp__github__push"]}}, ("mcp", "github: push", "blocked")),
        ({"permissions": {"deny": ["mcp__github__push"]}}, {}, ("mcp", "github: push", "allowed again")),
        ({"enabledPlugins": {"p@m": True}}, {"enabledPlugins": {"p@m": False}}, ("plugin", "p@m", "turned off")),
        ({"enabledPlugins": {"p@m": False}}, {"enabledPlugins": {"p@m": True}}, ("plugin", "p@m", "turned on")),
        ({}, {"skillOverrides": {"tidy": "off"}}, ("skill", "tidy", "turned off")),
        ({"skillOverrides": {"tidy": "off"}}, {}, ("skill", "tidy", "turned on")),
        ({}, {"permissions": {"deny": ["Agent(helper)"]}}, ("agent", "helper", "turned off")),
        ({"permissions": {"deny": ["Agent(helper)"]}}, {"permissions": {}}, ("agent", "helper", "turned on")),
        ({"permissions": {"allow": ["Bash(ls)"]}}, {"wellkept-off": {"allow": ["Bash(ls)"]}}, ("permission", "Bash(ls)", "turned off")),
        ({"wellkept-off": {"allow": ["Bash(ls)"]}}, {"permissions": {"allow": ["Bash(ls)"]}}, ("permission", "Bash(ls)", "turned on")),
        ({"permissions": {"allow": ["Bash(ls)", "Read"]}}, {"permissions": {"allow": ["Read"]}}, ("permission", "Bash(ls)", "removed")),
        ({"hooks": {"Stop": [{"hooks": [{"command": "x"}]}]}}, {}, ("hook", "Stop hook", "removed")),
        ({"cleanupPeriodDays": 30}, {"cleanupPeriodDays": 365}, ("setting", "cleanupPeriodDays", "changed")),
        ({}, {"model": "opus"}, ("setting", "model", "added")),
        ({"modle": "opus"}, {}, ("setting", "modle", "removed")),
    ],
)
def test_one_change_is_named(old, new, said):
    assert about(b(old), b(new)) == dict(zip(("what", "name", "did"), said))


def test_a_new_file_counts_as_empty():
    assert about(None, b({"disabledMcpjsonServers": ["a"]}))["did"] == "turned off"


@pytest.mark.parametrize(
    "old, new",
    [
        (b({"model": "a"}), b({"model": "a"})),
        (b({}), b({"model": "a", "effortLevel": "low"})),  # two changes: no single name is true
        (b({}), b({"deniedMcpServers": [{"serverName": "a"}, {"serverName": "b"}]})),
        (b"not json", b({})),
        (b"[1]", b({})),
        (b({"permissions": 5}), b({"permissions": {"deny": ["x"]}})),
        (b({"hooks": []}), b({"hooks": {"Stop": 3}})),
        (b({}), b({"deniedMcpServers": [{"serverCommand": ["x"]}]})),
        (b({}), None),
    ],
)
def test_what_isnt_sure_gets_no_name(old, new):
    assert about(old, new) is None


def test_no_value_and_no_key_comes_out():
    key = "ghp_" + "a1B2" * 9
    assert key not in json.dumps(about(b({"permissions": {"allow": [f"Bash(curl -H token={key})"]}}), b({})))
    assert about(b({"env": {"A": "s1"}}), b({"env": {"A": "s2"}})) == {"what": "setting", "name": "env", "did": "changed"}
    long = about(b({"permissions": {"allow": ["Bash(" + "x y " * 200 + ")"]}}), b({}))
    assert len(long["name"]) <= 120
