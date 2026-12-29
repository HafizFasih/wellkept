"""When an item last changed, for "Latest" in the Inventory: of its own file, or nothing where it has none."""

import json
import os

from test_settings_edit import homes, items  # noqa: F401
from wellkept.features import inventory

P = "/home/user/projects/shop"


def put(path, text, at):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.utime(path, (at, at))


def test_each_kind_has_the_time_of_its_own_file(homes):
    h = homes[0]
    data = json.loads(h.claude_json.read_text())
    data["projects"] = {**data.get("projects", {}), P: {}}
    h.claude_json.write_text(json.dumps(data))
    root = h.local(P)
    put(root / ".claude/skills/deploy/SKILL.md", "---\nname: deploy\ndescription: x\n---\nHi\n", 1000)
    put(root / ".claude/agents/reviewer.md", "---\nname: reviewer\ndescription: x\n---\nHi\n", 2000)
    put(root / "CLAUDE.md", "Hi\n@more.md\n", 3000)
    put(root / "more.md", "Hi\n", 9000)
    put(root / ".claude/settings.json", '{"permissions": {"allow": ["WebSearch"]}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}}', 4000)
    os.utime(h.config_dir / "CLAUDE.md", (100, 100))
    mem = h.config_dir / "projects" / "-home-user-projects-shop" / "memory"
    for name, at in (("a.md", 5000), ("b.md", 7000), ("MEMORY.md", 6000)):
        put(mem / name, "Hi\n", at)
    got = {(i["kind"], i["name"]): i["changed"] for i in items(homes) if i["home"] == "wsl" and i["project"] == P}
    assert got["skill", "deploy"] == 1000
    assert got["agent", "reviewer"] == 2000
    assert got["instructions", "CLAUDE.md"] == 3000
    assert got["settings", "settings.json"] == 4000
    assert got["memory", P] == 7000  # its newest note
    assert got["start", "shop"] == 9000  # the newest file that loads, imports too
    # Many share one settings file: its time would say the same of all of them.
    assert {v for (kind, _), v in got.items() if kind in ("hook", "permission")} == {None}
    assert "changed" in inventory.find(homes, next(i["id"] for i in items(homes) if i["name"] == "deploy"))


def test_a_plugin_has_its_last_update(homes):
    h = homes[0]
    f = h.config_dir / "plugins" / "installed_plugins.json"
    data = json.loads(f.read_text())
    name = next(iter(data["plugins"]))
    entry = data["plugins"][name][0]
    data["plugins"][name] = [{**entry, "lastUpdated": "2026-12-01T00:00:00.000Z"}, {**entry, "lastUpdated": "2026-12-05T10:00:00.000Z"}]
    data["plugins"]["odd@x"] = [{**entry, "lastUpdated": 5}]
    f.write_text(json.dumps(data))
    got = {i["name"]: i["changed"] for i in items(homes) if i["home"] == "wsl" and i["kind"] == "plugin"}
    assert got[name] == 1796464800 and got["odd@x"] is None
