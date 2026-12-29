"""What is wrong in a settings file, by what Claude Code itself does with it (measured).

- off: the whole file is left out, with its hooks, guards and permission rules, for one wrong value.
- a misspelled or unknown setting is ignored without a word, also by `claude doctor`.
- a broken hook is left out alone, except on the events that can stop something (GATES): there the
  whole file goes.

The list of settings and what each refuses is assets/settings-keys.json. wellkept never goes online for it,
so an unknown name that isn't one slip from a known one is only a quiet note with the list's date."""

import copy
import json
import math
from difflib import get_close_matches
from pathlib import Path

from wellkept.parse.common import read_json, redact

LIST = json.loads((Path(__file__).parents[1] / "assets" / "settings-keys.json").read_text(encoding="utf-8"))
KEYS: dict[str, dict] = LIST["keys"]
GROUPS = ("permissions", "sandbox", "sandbox.filesystem", "sandbox.network", "sandbox.credentials", "worktree", "attribution")  # whose names are all listed
GATES = ("PreToolUse", "PermissionRequest", "PreSkillShellCommand")
HOOK_TYPES = ("command", "prompt", "agent", "http", "mcp_tool")
KEEP = ("permissions", "sandbox", "hooks")  # never removed by a fix: that could drop protection
SAY = {"boolean": "true or false", "number": "a number", "array": "a list", "object": "a group ({ ... })", "string": "text"}
OFF = "Whole file is off: "


def kind(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    return {str: "string", int: "number", float: "number", list: "array", dict: "object"}[type(v)]


def _must(key: str, v) -> str | None:
    """What this value must be, when Claude Code refuses it."""
    e, k = KEYS[key], kind(v)
    if "one_of" in e and (k in e.get("no", ()) or k == "string" and v not in e["one_of"]):
        return "one of " + ", ".join(f'"{x}"' for x in e["one_of"])
    if k in e.get("no", ()):
        return " or ".join(SAY[w] for w in e["want"])
    if k == "number" and (isinstance(v, float) and not math.isfinite(v) or v < e.get("min", v) or v > e.get("max", v) or v <= e.get("above", v - 1) or e.get("whole") and v != int(v)):
        if "max" in e:
            return "a number from 0 to 1" if "min" in e else "a number above 0, at most 1"
        return f"a whole number, {e['min']} or more"
    if k == "array" and "items" in e and any(kind(x) != e["items"] for x in v):
        return "a list of texts" if e["items"] == "string" else "a list of groups ({ ... })"
    if k == "object" and "values" in e and any(kind(x) not in e["values"] for x in v.values()):
        return "true or false for each plugin"
    if k == "object" and "values_of" in e and any(x not in e["values_of"] for x in v.values()):
        return "one of " + ", ".join(f'"{x}"' for x in e["values_of"]) + " for each skill"
    return None


def _unquoted(key: str, v):
    """The value without its quotes, when that makes it right. Else None."""
    try:
        new = json.loads(v) if isinstance(v, str) else None
    except ValueError:
        return None
    return new if isinstance(new, (bool, int, float)) and _must(key, new) is None else None


def near(name: str, known) -> str | None:
    """The known name this one is a slip away from."""
    return next((k for k in get_close_matches(name, known, 1, 0.85) if abs(len(k) - len(name)) < 2), None)


def _row(key: str, text: str, off: bool = False, level: str = "error", **more) -> dict:
    return {"key": key, "level": level, "off": off, "text": text, "fix": None, **more}


def _unknown(what: str) -> str:
    return f"{what} isn't in wellkept's list of settings (Claude Code {LIST['version']}, {LIST['date']})."


def problems(data) -> list[dict]:
    """What is wrong, the worst first; `fix`: what one click may do about it (fixed())."""
    if not isinstance(data, dict):
        return [_row("", OFF + "it must be a group of settings ({ ... })", True)]
    out = _found(data)
    now = {p["text"] for p in out if p["off"]}
    for p in out:
        if p["fix"] == "rename" and any(q["off"] and q["text"] not in now for q in _found(fixed(data, p))):
            # Under its right name it would turn the whole file off, which is worse than being ignored.
            p["fix"] = None if p["keep"] else "remove"
    return out


def _found(data: dict) -> list[dict]:
    out: list[dict] = []
    _look(data, "", [], out)
    if isinstance(data.get("hooks"), dict):
        out += _hooks(data["hooks"])
    return sorted(out, key=lambda p: (not p["off"], p["level"] != "error"))


def _look(data: dict, group: str, path: list[str], out: list[dict]) -> None:
    for name, v in data.items():
        if not group and name == "wellkept-off":  # permission rules we turned off (features/permissions.py)
            continue
        key, at = f"{group}.{name}" if group else name, [*path, name]
        if "." in name or key not in KEYS:  # a dot in a name isn't a way into a group
            if not group or group in GROUPS:
                out.append(_misnamed(data, group, name, v, at))
            continue
        e = KEYS[key]
        if e.get("managed"):
            out.append(_row(key, f'"{key}" is left out: it only counts in your organisation\'s settings', fix="remove", path=at))
        elif must := _must(key, v):
            plain = _unquoted(key, v)
            off = not e.get("entry")
            text = f'"{key}" must be {must}' + (", without quotes" if plain is not None else "")
            fix = "unquote" if plain is not None else None if key.split(".")[0] in KEEP else "remove"
            out.append(_row(key, OFF + text if off else f"Left out: {text}", off, fix=fix, path=at))
        elif isinstance(v, dict):
            _look(v, key, at, out)
            for child in KEYS:
                if child.rpartition(".")[0] == key and KEYS[child].get("required") and child.rpartition(".")[2] not in v:
                    out.append(_row(child, f'{OFF}"{child}" is missing', True))


def _misnamed(data: dict, group: str, name: str, v, at: list[str]) -> dict:
    if "." in name and name in KEYS and not group:
        inside, _, last = name.rpartition(".")
        return _row(name, f'Claude Code ignores "{name}". Write "{last}" inside "{inside}" instead.', typo=True)
    known = [k.rpartition(".")[2] for k in KEYS if k.rpartition(".")[0] == group]
    if not (right := near(name, known)):
        return _row(redact(".".join(at)), _unknown(f'"{redact(".".join(at))}"'), level="note")
    key = f"{group}.{right}" if group else right
    keep = key.split(".")[0] in KEEP
    fix = "rename" if right not in data and _must(key, v) is None else None if keep else "remove"
    return _row(".".join(at), f'Claude Code ignores "{".".join(at)}". Did you mean "{key}"?', typo=True, fix=fix, path=at, to=right, keep=keep)


def _hooks(hooks: dict) -> list[dict]:
    out, seen = [], set()
    for event, groups in hooks.items():
        key = f"hooks.{redact(event)}"
        if event not in LIST["events"]:
            right = near(event, LIST["events"])
            if right:
                out.append(_row(key, f'Claude Code ignores the hooks under "{event}". Did you mean "{right}"?', typo=True))
            else:
                out.append(_row(key, _unknown(f'The hook event "{redact(event)}"'), level="note"))
            continue
        off = event in GATES
        for why in _broken_hooks(groups):
            if (event, why) not in seen:
                seen.add((event, why))
                out.append(_row(key, f"{OFF}a {event} hook is broken: {why}" if off else f"A {event} hook is left out: {why}", off))
    return out


def _broken_hooks(groups) -> list[str]:
    if not isinstance(groups, list):
        return ["the event must hold a list"]
    out = []
    for g in groups:
        if not isinstance(g, dict):
            out.append("each entry must be a group ({ ... })")
        elif "matcher" in g and not isinstance(g["matcher"], str):
            out.append("its matcher must be text")
        elif not isinstance(g.get("hooks"), list):
            out.append('it needs a "hooks" list')
        else:
            out += [why for h in g["hooks"] if (why := _broken_hook(h))]
    return out


def _broken_hook(h) -> str | None:
    if not isinstance(h, dict):
        return "each hook must be a group ({ ... })"
    if h.get("type") not in HOOK_TYPES:
        return "its type must be one of " + ", ".join(HOOK_TYPES)
    if h["type"] != "command":
        return None  # not tried
    if not isinstance(h.get("command"), str):
        return "it has no command"
    if "args" in h and not (isinstance(h["args"], list) and all(isinstance(a, str) for a in h["args"])):
        return "its args must be a list of texts"
    if "timeout" in h and (kind(h["timeout"]) != "number" or h["timeout"] <= 0):
        return "its timeout must be a number above 0" + (", without quotes" if isinstance(h["timeout"], str) else "")
    for name in ("async", "asyncRewake"):
        if name in h and not isinstance(h[name], bool):
            return f"its {name} must be true or false"
    return None


def is_off(data, error: str | None = None) -> bool:
    """Does Claude Code leave this whole file out? (data, error) as read_json() gives them; a file that
    isn't there is (None, None). Not for managed settings: there the rest always counts."""
    if data is None:
        return error is not None
    return any(p["off"] for p in problems(data))


def in_effect(path: Path, managed: bool = False) -> dict:
    """The settings Claude Code takes from this file: none when it is off or not there. Of an
    administrator's file it keeps the rest."""
    data, error = read_json(path, bom_ok=True)
    return data if isinstance(data, dict) and (managed or not is_off(data, error)) else {}


def not_active(shown: str) -> str:
    return f"Not active: {shown} is turned off by an error"


def fixed(data: dict, p: dict) -> dict:
    """The settings with this one problem's fix applied; every other setting stays, in its order."""
    new = copy.deepcopy(data)
    group = new
    for name in p["path"][:-1]:
        group = group[name]
    name = p["path"][-1]
    if p["fix"] == "unquote":
        group[name] = _unquoted(p["key"], group[name])
    elif p["fix"] == "remove":
        del group[name]
    elif p["fix"] == "rename":
        renamed = {p["to"] if k == name else k: v for k, v in group.items()}
        group.clear()
        group.update(renamed)
    return new
