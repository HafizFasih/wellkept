"""Is an agent on, and where can it be switched? One deny rule, `Agent(<name>)` (Claude Code 2.1.358):

- The name is the `name:` in the agent's header, exact capitals; a plugin's agent is `plugin:name`.
- A denied agent leaves the list Claude gets, and Claude Code refuses to start it, also in an open chat.
- `Agent` and `Agent(*)` turn all of them off; a pattern (`Agent(mi*)`) does nothing.
- Deny rules of all files add up, so an agent is on only when no file denies it.
"""

import copy
import re
from pathlib import Path

from wellkept import writes
from wellkept.features import retention
from wellkept.features.permissions import OFF
from wellkept.homes import Home
from wellkept.parse import permissions as rules, settings_check
from wellkept.parse.common import read_json


def rule(i: dict) -> str:
    plugin = i["detail"].get("plugin")
    return f"Agent({plugin.split('@')[0] + ':' if plugin else ''}{i['name']})"


def _denies(h: Home, proj: str | None) -> tuple[list[tuple[Path, list[str]]], bool]:
    """Every settings file that counts there with its deny rules, and whether only an organisation's rules count."""
    out, only = [], False
    for scope, path in retention.settings_files(h, proj):
        data, error = read_json(path, bom_ok=True)
        if not isinstance(data, dict) or scope != "managed" and (only or settings_check.is_off(data, error)):
            continue
        only = only or scope == "managed" and data.get("allowManagedPermissionRulesOnly") is True
        perms = data.get("permissions")
        deny = perms.get("deny") if isinstance(perms, dict) else None
        out.append((path, [r for r in deny if isinstance(r, str) and not rules.problem("deny", r)] if isinstance(deny, list) else []))
    return out, only


def mark(h: Home, proj: str | None, items: list[dict]) -> None:
    """Give a home's or project's agents their state, and the file a switch would write."""
    mine = [i for i in items if i["kind"] == "agent" and i.get("_path") and not i["detail"]["skipped"]]
    if not mine:
        return
    found, only = _denies(h, proj)
    for i in mine:
        own = rule(i)
        by = [(path, r) for path, denied in found for r in denied if rules.covers("deny", r, own)]
        i["detail"]["state"] = "off" if by else "on"
        if by:
            i["detail"]["tokens"], i["detail"]["set_in"] = 0, h.display(by[0][0])
        # Its own project: only for this user. Everything else: the user's file, so every project.
        target = Path(i["_path"]).parents[1] / "settings.local.json" if proj else h.config_dir / "settings.json"
        if only or i["detail"].get("plugin_on") is False or re.search(r"[()*\\]", i["name"]):
            continue
        if all(path == target and rules.plain(r) == rules.plain(own) for path, r in by):
            i["_off_file"] = str(target)  # else another rule keeps it off: no switch that does nothing


def actions(i: dict) -> list[str]:
    return [] if not i.get("_off_file") else ["agent-on"] if i["detail"]["state"] == "off" else ["agent-off"]


def _drop(data: dict, group: str, own: str) -> None:
    values = data[group].get("deny") if isinstance(data.get(group), dict) else None
    if not isinstance(values, list):
        return
    left = [r for r in values if not isinstance(r, str) or rules.plain(r) != rules.plain(own)]
    if len(left) == len(values):
        return
    data[group]["deny"] = left
    if not left:
        del data[group]["deny"]
    if not data[group]:
        del data[group]


def change(i: dict, on: bool, data: dict) -> dict:
    new, own = copy.deepcopy(data), rule(i)
    for group in ("permissions", OFF):
        if not isinstance(new.get(group, {}), dict) or not isinstance(new.get(group, {}).get("deny", []), list):
            raise writes.WriteRefused(f'"{group}" isn\'t the shape wellkept knows. Change it by hand.', "shape")
    _drop(new, "permissions", own)
    if not on:
        _drop(new, OFF, own)  # turned off under Permissions before: not in both lists
        new.setdefault("permissions", {}).setdefault("deny", []).append(own)
    return new


def same_name(i: dict, items: list[dict]) -> list[dict]:
    """Other agents that an "off" for this one turns off as well."""
    return [
        x for x in items
        if x["kind"] == "agent" and x["home"] == i["home"] and x["id"] != i["id"] and not x["detail"]["skipped"]
        and rule(x) == rule(i) and (i["project"] is None or x["project"] in (None, i["project"]))
    ]  # fmt: skip
