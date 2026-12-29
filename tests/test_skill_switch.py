"""Turn a skill off / on with Claude Code's own `skillOverrides` (Claude Code 2.1.358): the folder's name counts,
also in open chats; files are merged name by name (own project file, shared one, user); then the full
name of a claude.ai skill beats its short one; one wrong value turns the whole file off."""

import json
import subprocess

import pytest

from test_settings_edit import do, find, homes, items, store, undo, user_settings  # noqa: F401
from wellkept import writes
from wellkept.features import inventory, settings_edit

P = "/home/user/projects/shop"
SYNCED = "anthropic-skills:android-widget-builder"


def skill(folder, name=None):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name or folder.name}\ndescription: Use when testing.\n---\nHi\n")


@pytest.fixture
def shop(homes):
    h = homes[0]
    data = json.loads(h.claude_json.read_text())
    data["projects"] = {**data.get("projects", {}), P: {}}
    h.claude_json.write_text(json.dumps(data))
    dot = h.local(P) / ".claude"
    skill(dot / "skills" / "deploy", "Ship it")
    return dot


def over(path, **skills):
    data = json.loads(path.read_text()) if path.exists() else {}
    data["skillOverrides"] = skills
    path.write_text(json.dumps(data, indent=2) + "\n")


def get(path):
    return json.loads(path.read_text()).get("skillOverrides")


def of(homes, name, **kw):
    return find(homes, home="wsl", kind="skill", name=name, **kw)


def test_own_skill_off_on_and_undo(homes, store):
    f = user_settings(homes)
    before = f.read_bytes()
    it = of(homes, "retro")
    assert (it["detail"]["state"], it["actions"]) == ("on", ["skill-off"])
    p, r = do(homes, store, it["id"], "skill-off")
    assert any('"retro": "off"' in ln for ln in p["diff"]) and not [w for w in p["warnings"] if "spaced" not in w]
    assert get(f) == {"retro": "off"}
    it = of(homes, "retro")
    assert (it["detail"]["state"], it["actions"]) == ("off", ["skill-on"])
    do(homes, store, it["id"], "skill-on")
    assert get(f) is None  # nothing of ours stays behind
    assert of(homes, "retro")["detail"]["state"] == "on"
    r = do(homes, store, of(homes, "retro")["id"], "skill-off")[1]
    undo(homes, store, r["undo_id"])
    assert json.loads(f.read_bytes()) == json.loads(before)


def test_the_folders_name_counts_not_the_one_inside(homes, store, shop):
    it = of(homes, "Ship it")
    do(homes, store, it["id"], "skill-off")
    assert get(shop / "settings.local.json") == {"deploy": "off"}  # only for me, in this project
    assert not (shop / "settings.json").exists() and get(user_settings(homes)) is None
    assert of(homes, "Ship it")["detail"]["state"] == "off"


def test_a_claude_ai_skill_is_turned_off_by_its_full_name(homes, store):
    it = of(homes, "android-widget-builder", scope="claude.ai")
    assert it["actions"] == ["skill-off"] and not it["can_edit"]
    do(homes, store, it["id"], "skill-off")
    assert get(user_settings(homes)) == {SYNCED: "off"}


def test_a_claude_ai_skill_off_by_its_short_name_can_be_turned_on(homes, store):
    f = user_settings(homes)
    over(f, **{"android-widget-builder": "off"})
    it = of(homes, "android-widget-builder")
    assert it["detail"]["state"] == "off"
    do(homes, store, it["id"], "skill-on")
    assert get(f) == {"android-widget-builder": "off", SYNCED: "on"}
    assert of(homes, "android-widget-builder")["detail"]["state"] == "on"


def test_a_plugins_skill_has_no_switch(homes):
    mine = [i for i in items(homes) if i["kind"] == "skill" and i["scope"] == "plugin"]
    assert mine and all(i["actions"] == [] and "state" not in i["detail"] for i in mine)


def test_the_strongest_file_wins(homes, store, shop):
    over(user_settings(homes), deploy="off")
    assert of(homes, "Ship it")["detail"]["state"] == "off"
    over(shop / "settings.json", deploy="on")
    assert of(homes, "Ship it")["detail"]["state"] == "on"
    over(shop / "settings.local.json", deploy="off")
    it = of(homes, "Ship it")
    assert it["detail"]["state"] == "off" and it["detail"]["set_in"].endswith("settings.local.json")


def test_turning_on_beats_a_weaker_off(homes, store, shop):
    over(shop / "settings.json", deploy="off")  # the team's file: never written
    do(homes, store, of(homes, "Ship it")["id"], "skill-on")
    assert get(shop / "settings.local.json") == {"deploy": "on"} and get(shop / "settings.json") == {"deploy": "off"}
    assert of(homes, "Ship it")["detail"]["state"] == "on"


def test_the_two_values_in_between_can_go_both_ways(homes):
    over(user_settings(homes), retro="user-invocable-only")
    it = of(homes, "retro")
    assert it["detail"]["state"] == "user-invocable-only" and it["actions"] == ["skill-on", "skill-off"]


def test_a_file_turned_off_by_an_error_doesnt_count_and_warns(homes, store):
    f = user_settings(homes)
    over(f, retro="off", other="nope")
    it = of(homes, "retro")
    assert it["detail"]["state"] == "on"
    p = settings_edit.preview(homes, of(homes, "claude-code-coach")["id"], "skill-off", store)
    assert "no effect" in p["warnings"][0]


def test_an_unknown_shape_is_left_alone(homes, store):
    f = user_settings(homes)
    data = json.loads(f.read_text())
    f.write_text(json.dumps({**data, "skillOverrides": ["retro"]}))
    with pytest.raises(writes.WriteRefused) as e:
        settings_edit.preview(homes, of(homes, "retro")["id"], "skill-off", store)
    assert e.value.code == "shape"


def test_another_skill_of_the_same_name_is_named_first(homes, store, shop):
    skill(shop / "skills" / "retro")
    p = settings_edit.preview(homes, of(homes, "retro", scope="user")["id"], "skill-off", store)
    [w] = [w for w in p["warnings"] if "spaced" not in w]
    assert "also" in w and "shop" in w


def test_a_project_that_says_otherwise_is_named(homes, shop):
    assert not of(homes, "retro")["detail"].get("differs")
    over(shop / "settings.local.json", retro="off")
    it = of(homes, "retro")
    assert it["detail"]["state"] == "on" and it["detail"]["differs"] == [P]
    over(user_settings(homes), retro="off")
    assert not of(homes, "retro")["detail"].get("differs")
    over(shop / "settings.local.json", retro="on")
    assert of(homes, "retro")["detail"]["differs"] == [P]


def test_one_item_read_again_keeps_its_state(homes, shop):
    over(shop / "settings.local.json", retro="off", deploy="off")
    all_ = inventory.build(homes, keep_paths=True)["items"]
    for name in ("retro", "Ship it"):
        i = next(x for x in all_ if x["name"] == name and x["home"] == "wsl")
        again = inventory.again(homes, i)
        assert again["detail"] == i["detail"] and again["actions"] == i["actions"]


def test_git_is_told_to_ignore_the_private_file(homes, store, shop):
    root = shop.parent
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    p, r = do(homes, store, of(homes, "Ship it")["id"], "skill-off")
    line = "+.claude/settings.local.json"
    assert line in [x.replace("+**/", "+").replace("+/", "+") for x in p["diff"]]
    assert "settings.local.json" in (root / ".git/info/exclude").read_text()
    assert subprocess.run(["git", "-C", str(root), "check-ignore", "-q", ".claude/settings.local.json"]).returncode == 0
    undo(homes, store, r["undo_id"])
    assert not (shop / "settings.local.json").exists()
    assert "settings.local.json" not in (root / ".git/info/exclude").read_text()


def test_a_private_file_that_is_in_git_warns(homes, store, shop):
    root = shop.parent
    (shop / "settings.local.json").write_text("{}\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-f", ".claude/settings.local.json"], check=True)
    p = settings_edit.preview(homes, of(homes, "Ship it")["id"], "skill-off", store)
    assert any("teammates" in w for w in p["warnings"])


# --- tokens per chat: what a skill adds to the list Claude Code sends with each chat (name + description)


def listed(folder, *lines):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text("\n".join(["---", *lines, "---", "A long text that costs nothing until it is used. " * 50]) + "\n")


def about(name, told):
    return round(len(name) / 1.83 + told / 3.07)


def test_a_skill_costs_its_name_and_its_description(homes):
    root = homes[0].config_dir / "skills"
    listed(root / "invoices", "name: Shown name", "description: " + "x" * 300)
    listed(root / "long", "description: " + "x" * 1200, "when_to_use: " + "y" * 900)
    listed(root / "typed", "description: " + "x" * 300, "disable-model-invocation: true")
    listed(root / "vague", "name: vague")
    (root / "broken").mkdir()
    (root / "broken" / "SKILL.md").write_text("no header at all\n")
    got = lambda n: of(homes, n)["detail"]["tokens"]  # noqa: E731
    assert got("Shown name") == about("invoices", 300)  # listed under its folder's name
    assert got("long") == about("long", 1536)  # Claude Code cuts it there
    assert got("typed") == 0 and of(homes, "typed")["detail"]["typed"] is True
    assert got("vague") is None and got("broken") is None  # Claude Code takes some of its text: not known


def test_the_cost_follows_the_switch(homes, shop):
    f = user_settings(homes)
    listed(homes[0].config_dir / "skills" / "invoices", "description: " + "x" * 300)
    for state, cost in (("off", 0), ("user-invocable-only", 0), ("name-only", about("invoices", 0)), ("on", about("invoices", 300))):
        over(f, invoices=state)
        assert of(homes, "invoices")["detail"]["tokens"] == cost, state
    over(shop / "settings.local.json", deploy="off")
    assert of(homes, "Ship it", project=P)["detail"]["tokens"] == 0


def test_a_claude_ai_skill_is_listed_with_its_long_name(homes):
    listed(homes[0].config_dir / "skills" / "synced" / "acc" / "pdf", "description: " + "x" * 100)
    assert of(homes, "pdf", scope="claude.ai")["detail"]["tokens"] == about("anthropic-skills:pdf", 100)


def test_a_plugins_skill_costs_nothing_while_the_plugin_is_off(homes):
    f = user_settings(homes)
    mine = [i for i in items(homes) if i["kind"] == "skill" and i["scope"] == "plugin" and i["home"] == "wsl"]
    assert mine
    name = mine[0]["detail"]["plugin"]
    for on in (True, False):
        data = json.loads(f.read_text())
        data["enabledPlugins"] = {**data.get("enabledPlugins", {}), name: on}
        f.write_text(json.dumps(data, indent=2) + "\n")
        whole = next(i for i in inventory.build(homes, keep_paths=True)["items"] if i["id"] == mine[0]["id"])
        assert inventory.again(homes, whole) == whole  # its own page says the same
        now = whole["detail"]
        assert now["plugin_on"] is on
        assert now["tokens"] == 0 if not on else now["tokens"] != 0
