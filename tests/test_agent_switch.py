"""Turn an agent off / on with one deny rule, `Agent(<name>)` (Claude Code 2.1.358): the `name:` in its header
counts, exact capitals; a plugin's agent is `Agent(plugin:name)`; it leaves the list Claude gets, and an open
chat refuses it. And what each agent and instruction file adds to a new chat."""

import json

import pytest

from test_settings_edit import do, find, homes, items, store, undo, user_settings  # noqa: F401
from wellkept import writes
from wellkept.features import inventory, settings_edit

P = "/home/user/projects/shop"


def agent(folder, name, file=None, head="", about="Reviews the code."):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{file or name}.md").write_text(f"---\nname: {name}\ndescription: {about}\n{head}---\nHi\n")


@pytest.fixture
def shop(homes):
    h = homes[0]
    data = json.loads(h.claude_json.read_text())
    data["projects"] = {**data.get("projects", {}), P: {}}
    h.claude_json.write_text(json.dumps(data))
    agent(h.config_dir / "agents", "helper", "a-file")
    agent(h.local(P) / ".claude" / "agents", "reviewer")
    return h.local(P) / ".claude"


def of(homes, name, **kw):
    return find(homes, home="wsl", kind="agent", name=name, **kw)


def deny(path, *rules):
    data = json.loads(path.read_text()) if path.exists() else {}
    data["permissions"] = {"deny": list(rules)}
    path.write_text(json.dumps(data, indent=2) + "\n")


def denied(path):
    return json.loads(path.read_text()).get("permissions", {}).get("deny", [])


def test_your_own_agent_off_on_and_undo(homes, store, shop):
    f = user_settings(homes)
    before, had = f.read_bytes(), denied(f)
    it = of(homes, "helper")
    assert (it["detail"]["state"], it["actions"]) == ("on", ["agent-off"])
    _, r = do(homes, store, it["id"], "agent-off")
    assert denied(f) == [*had, "Agent(helper)"]  # its name, not its file's
    it = of(homes, "helper")
    assert (it["detail"]["state"], it["actions"], it["detail"]["tokens"]) == ("off", ["agent-on"], 0)
    assert it["detail"]["set_in"] == "~/.claude/settings.json"
    undo(homes, store, r["undo_id"])
    assert f.read_bytes() == before
    do(homes, store, it["id"], "agent-off")
    do(homes, store, it["id"], "agent-on")
    assert json.loads(f.read_bytes()) == json.loads(before) and of(homes, "helper")["detail"]["state"] == "on"


def test_a_projects_agent_goes_off_only_for_you(homes, store, shop):
    do(homes, store, of(homes, "reviewer")["id"], "agent-off")
    assert denied(shop / "settings.local.json") == ["Agent(reviewer)"] and not (shop / "settings.json").exists()
    do(homes, store, of(homes, "reviewer")["id"], "agent-on")
    assert json.loads((shop / "settings.local.json").read_text()) == {}


def test_a_plugins_agent_has_the_plugins_name_in_front(homes, store):
    from wellkept.features import agent_switch

    i = {"kind": "agent", "name": "helper", "detail": {"plugin": "kit@market"}}
    assert agent_switch.rule(i) == "Agent(kit:helper)"


@pytest.mark.parametrize("wide", ["Agent", "Agent(*)", "Task(helper)"])
def test_a_wider_rule_turns_it_off_too(homes, shop, wide):
    deny(shop / "settings.json", wide)  # a team's file: no button that would do nothing
    deny(user_settings(homes), "Agent(mi*)", "Agent(Helper)")  # these two do nothing (measured)
    agent(shop / "agents", "helper")
    it = of(homes, "helper", scope="project")
    assert (it["detail"]["state"], it["actions"]) == ("off", []) and it["detail"]["set_in"].endswith("shop/.claude/settings.json")
    assert of(homes, "helper", scope="user")["detail"]["state"] == "on"


def test_no_button_when_another_file_keeps_it_off(homes, shop):
    deny(user_settings(homes), "Agent(reviewer)")
    deny(shop / "settings.local.json", "Agent(reviewer)")
    it = of(homes, "reviewer")
    assert it["detail"]["state"] == "off" and it["actions"] == []


def test_a_settings_file_that_is_off_doesnt_count(homes, shop):
    f = user_settings(homes)
    f.write_text(json.dumps({"permissions": {"deny": ["Agent(helper)"]}, "cleanupPeriodDays": "x"}))
    assert of(homes, "helper")["detail"]["state"] == "on"


def test_an_agent_claude_code_skips_has_no_switch(homes, shop):
    (shop / "agents" / "bad.md").write_text("---\nname: bad\n---\nHi\n")
    (shop / "agents" / "README.md").write_text("Notes about our agents.\n")
    for name in ("bad", "README"):
        it = of(homes, name)
        assert it["detail"]["skipped"] and it["actions"] == [] and it["detail"]["tokens"] == 0 and "state" not in it["detail"]


def test_another_agent_of_that_name_is_named_first(homes, store, shop):
    agent(shop / "agents", "helper")
    p = settings_edit.preview(homes, of(homes, "helper", scope="user")["id"], "agent-off", store)
    assert any("also turns off another agent named helper" in w and P in w for w in p["warnings"])
    p = settings_edit.preview(homes, of(homes, "reviewer")["id"], "agent-off", store)
    assert not any("another agent" in w for w in p["warnings"])


def test_a_rule_turned_off_under_permissions_comes_back_from_our_list(homes, store, shop):
    f = shop / "settings.local.json"
    f.write_text(json.dumps({"wellkept-off": {"deny": ["Agent(reviewer)"]}}))
    assert of(homes, "reviewer")["detail"]["state"] == "on"
    do(homes, store, of(homes, "reviewer")["id"], "agent-off")
    assert json.loads(f.read_text()) == {"permissions": {"deny": ["Agent(reviewer)"]}}


def test_a_list_of_another_shape_is_refused(homes, store, shop):
    (shop / "settings.local.json").write_text(json.dumps({"wellkept-off": "x"}))
    i = of(homes, "reviewer")
    with pytest.raises(writes.WriteRefused):
        settings_edit.preview(homes, i["id"], "agent-off", store)


def test_tokens_follow_the_whole_line_claude_gets(homes, shop):
    d = shop / "agents"
    long = "word " * 700  # not cut, unlike a skill's
    agent(d, "long", about=long.strip())
    agent(d, "tools", head="tools: Read, Grep\n")
    agent(d, "less", head="disallowedTools: Write, Edit\n")
    n = {x: of(homes, x)["detail"]["tokens"] for x in ("reviewer", "long", "tools", "less")}
    assert n["long"] == round(len("long") / 1.83 + len(f": {long.strip()} (Tools: All tools)") / 3.07)
    assert n["tools"] == round(len("tools") / 1.83 + len(": Reviews the code. (Tools: Read, Grep)") / 3.07)
    assert n["less"] == round(len("less") / 1.83 + len(": Reviews the code. (Tools: All tools except Write, Edit)") / 3.07)


# --- instruction files: the same numbers as "What loads"


def ins(homes, name, **kw):
    return next(i for i in items(homes) if i["kind"] == "instructions" and i["home"] == "wsl" and i["name"] == name and i["project"] == kw.get("project", P))["detail"]


def test_an_instruction_file_has_the_number_what_loads_has(homes, shop):
    root = shop.parent
    (root / "CLAUDE.md").write_text("Use simple words.\n" * 40 + "@more.md\n")
    (root / "more.md").write_text("More.\n" * 100)
    (root / "AGENTS.md").write_text("Never read.\n" * 10)
    (shop / "rules").mkdir()
    (shop / "rules" / "py.md").write_text("---\npaths: ['*.py']\n---\nTypes.\n")
    (shop / "rules" / "all.md").write_text("Always.\n")
    start = find(homes, home="wsl", kind="start", project=P)["detail"]["files"]
    own = next(f["tokens"] for f in start if f["path"].endswith("shop/CLAUDE.md"))
    assert ins(homes, "CLAUDE.md")["load"] == "yes" and ins(homes, "CLAUDE.md")["tokens"] == own > 0  # without more.md
    assert (ins(homes, "AGENTS.md")["load"], ins(homes, "AGENTS.md")["tokens"]) == ("no", 0)
    assert (ins(homes, "py.md")["load"], ins(homes, "py.md")["tokens"]) == ("later", 0)
    assert ins(homes, "all.md")["load"] == "yes"


def test_your_global_file_too(homes, shop):
    f = homes[0].config_dir / "CLAUDE.md"
    f.write_text("Be kind.\n" * 50)
    assert ins(homes, "CLAUDE.md", project=None)["tokens"] > 50


def test_a_link_to_a_file_that_loads_already_counts_once(homes, shop):
    root = shop.parent
    (root / "CLAUDE.md").write_text("Rules.\n" * 40)
    (root / "AGENTS.md").symlink_to(root / "CLAUDE.md")
    assert (ins(homes, "AGENTS.md")["load"], ins(homes, "AGENTS.md")["tokens"]) == ("twin", 0)
