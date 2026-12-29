"""What one save changed in a settings file, for the Trash page: {"what": "mcp", "name": "github", "did": "turned off"}.

Only when it is exactly one change that wellkept knows for sure; else None, and the page says "edited". Names only,
with keys hidden: never a value.
"""

import json
import re

from wellkept.features.permissions import OFF
from wellkept.parse.common import capped

NAME_CAP = 120
_TOOL = re.compile(r"mcp__(.+?)__(.+)")
_AGENT = re.compile(r"Agent\((.+)\)")


def _names(data: dict, key: str) -> set[str]:
    """The servers in one of the two lists of switched-off MCP servers."""
    names = [e["serverName"] if key == "deniedMcpServers" else e for e in data.get(key, [])]
    if not all(isinstance(n, str) for n in names):
        raise TypeError(key)
    return set(names)


def _rules(data: dict, group: str) -> set[tuple[str, str]]:
    return {(lst, r) for lst, rules in data.get(group, {}).items() if isinstance(rules, list) for r in rules if isinstance(r, str)}


def _rest(data: dict) -> dict:
    """What `permissions` holds besides its rules, such as defaultMode."""
    return {k: v for k, v in data.get("permissions", {}).items() if not isinstance(v, list)}


def _hooks(data: dict) -> list[tuple[str, str]]:
    return [(event, json.dumps(h, sort_keys=True)) for event, groups in data.get("hooks", {}).items() for g in groups for h in g["hooks"]]


def _permissions(a: dict, b: dict) -> list[tuple]:
    on_a, on_b, off_a, off_b = _rules(a, "permissions"), _rules(b, "permissions"), _rules(a, OFF), _rules(b, OFF)
    out: list[tuple] = []
    for lst, rule in on_a ^ on_b | off_a ^ off_b:
        r = (lst, rule)
        if r in on_a and r in off_b - off_a:
            out.append(("permission", rule, "turned off"))
        elif r in off_a and r in on_b - on_a:
            out.append(("permission", rule, "turned on"))
        elif lst == "deny" and (m := _TOOL.fullmatch(rule)) and r not in off_a | off_b:
            out.append(("mcp", f"{m[1]}: {m[2]}", "blocked" if r in on_b else "allowed again"))
        elif lst == "deny" and (m := _AGENT.fullmatch(rule)) and r not in off_a | off_b:
            out.append(("agent", m[1], "turned off" if r in on_b else "turned on"))
        else:
            out.append(("permission", rule, "added" if r in on_b | off_b else "removed"))
    if _rest(a) != _rest(b):
        out.append(("setting", "permissions", "changed"))
    return out


def _changes(a: dict, b: dict) -> list[tuple]:
    out: list[tuple] = []
    if any(a.get(k) != b.get(k) for k in ("permissions", OFF)):
        out += _permissions(a, b)
    for key in a.keys() | b.keys():
        if key in ("permissions", OFF) or (key in a and key in b and a[key] == b[key]):
            continue
        if key in ("deniedMcpServers", "disabledMcpjsonServers"):
            x, y = _names(a, key), _names(b, key)
            out += [("mcp", n, "turned off" if n in y else "turned on") for n in x ^ y]
        elif key == "enabledPlugins":
            x, y = a.get(key, {}), b.get(key, {})
            out += [("plugin", n, "turned on" if y.get(n) else "turned off") for n in x.keys() | y.keys() if x.get(n) != y.get(n)]
        elif key == "skillOverrides":
            x, y = a.get(key, {}), b.get(key, {})
            out += [("skill", n, "turned off" if y.get(n) == "off" else "turned on") for n in x.keys() | y.keys() if x.get(n) != y.get(n)]
        elif key == "hooks":
            x, y = _hooks(a), _hooks(b)
            gone, new = [h for h in x if h not in y], [h for h in y if h not in x]
            out += [("hook", f"{event} hook", "removed") for event, _ in gone] + [("hook", f"{event} hook", "added") for event, _ in new]
        else:
            out.append(("setting", key, "added" if key not in a else "removed" if key not in b else "changed"))
    return out


def only(files: list[dict]) -> int | None:
    """Which file of a save is the settings file it is about: its only one, not counting the line that tells git."""
    at = [i for i, f in enumerate(files) if "exclude" not in f["ref"]]
    return at[0] if len(at) == 1 and "settings" in files[at[0]]["ref"] else None


def about(old: bytes | None, new: bytes | None) -> dict | None:
    try:
        a, b = (json.loads((raw or b"{}").decode("utf-8-sig")) for raw in (old, new))
        found = _changes(a, b) if new is not None else []
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError):  # a shape wellkept doesn't know
        return None
    if len(found) != 1:
        return None
    what, name, did = found[0]
    return {"what": what, "name": capped(name, NAME_CAP), "did": did}
