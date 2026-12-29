"""Small settings changes from the Inventory, each a JSON edit saved like a text edit (global_edit:
backup, atomic write, confirm, undo):

- remove-hook: take one hook out of the settings file that holds it (empty lists go with it).
- plugin-off / plugin-on: set enabledPlugins[<plugin>] in the user's settings.json.
- mcp-off / mcp-on: add/remove a project .mcp.json server in that project's own
  .claude/settings.local.json `disabledMcpjsonServers`: off for this user only; the shared
  .mcp.json is never touched.
- permission-off / -on / -remove: one rule, in the file it is in (permissions.py).
- agent-off / agent-on: one deny rule, Agent(<name>) (agent_switch.py): the user's settings.json, or
  for a project's agent that project's settings.local.json.
- skill-off / skill-on: one name in `skillOverrides` (skill_switch.py): the user's settings.json,
  or for a project's skill that project's own settings.local.json.
- fix:<setting>: what settings_check found wrong with it: quotes taken off, a misspelled name put
  right, or the setting removed.

With Claude Code 2.1.356, each was checked in a fresh chat, and also that putting the file back undoes it.
Servers in ~/.claude.json are never written; the page shows `claude mcp remove` instead.
The diff the page sees is masked: env/header values and token-like strings are hidden, 1 line of context.
"""

import copy
import difflib
import json
from collections.abc import Callable
from pathlib import Path

from wellkept import writes, wsl
from wellkept.features import agent_switch, global_edit, inventory, permissions, retention, skill_switch
from wellkept.homes import Home, big_drive
from wellkept.parse import settings_check
from wellkept.parse.claude_json import read_mcp
from wellkept.parse.common import redact, strict_json
from wellkept.parse.settings import shown_command
from wellkept.writes import NotFound


def _item(homes: list[Home], item_id: str) -> dict:
    it = inventory.find(homes, item_id)
    if it is None:
        raise NotFound("no such item")
    return it


def file_for(it: dict, action: str) -> Path:
    if action == "remove-hook" or action.startswith(("fix:", "permission-")):
        return Path(it["_path"])
    if action in ("plugin-off", "plugin-on"):
        return Path(it["_settings"])
    return Path(it["_off_file"])


def known_file(h: Home, path: str) -> bool:
    """A settings file an action may write: this home's own, or one of a project it knows. The server
    chose the path itself (file_for); this checks it again before every write and undo."""
    folders = [h.config_dir, *(h.local(p) / ".claude" for p in read_mcp(h.claude_json)[1])]
    if big_drive(path) in {big_drive(str(f / name)) for f in folders for name in ("settings.json", "settings.local.json")}:
        return True
    for p in read_mcp(h.claude_json)[1]:  # the repo root's own file, above a project
        try:
            if path in [str(f) for scope, f in retention.settings_files(h, p) if scope == "local"]:
                return True
        except OSError:  # its WSL is stopped
            continue
    return False


def _change(it: dict, action: str, data: dict) -> dict:
    if action.startswith("fix:"):
        p = next((p for p in settings_check.problems(data) if p["fix"] and f"fix:{p['key']}" == action), None)
        if p is None:
            raise writes.WriteRefused("This setting changed since wellkept read it. Read again, then try again.", "changed")
        return settings_check.fixed(data, p)
    if action.startswith("permission-"):
        return permissions.change(it, action, data)
    new = copy.deepcopy(data)
    if action == "remove-hook":
        event, gi, hi = it["_loc"]
        try:
            group = new["hooks"][event][gi]
            h = group["hooks"][hi]
        except (KeyError, IndexError, TypeError):
            h = None
        if not isinstance(h, dict) or redact(shown_command(h)) != it[
            "detail"
        ].get("command"):
            raise writes.WriteRefused(
                "The hooks changed since wellkept read them. Read again, then try again.",
                "changed",
            )
        del group["hooks"][hi]
        if not group["hooks"]:
            del new["hooks"][event][gi]
        if not new["hooks"][event]:
            del new["hooks"][event]
        if not new["hooks"]:
            del new["hooks"]
    elif action in ("plugin-off", "plugin-on"):
        plugins = new.get("enabledPlugins")
        if not isinstance(plugins, dict):
            raise writes.WriteRefused(
                "enabledPlugins isn't the shape wellkept knows. Change it by hand.",
                "shape",
            )
        plugins[it["name"]] = action == "plugin-on"
    elif action in ("agent-off", "agent-on"):
        return agent_switch.change(it, action == "agent-on", data)
    elif action in ("skill-off", "skill-on"):
        return skill_switch.change(it, action == "skill-on", data)
    else:
        off = new.get("disabledMcpjsonServers", [])
        if not isinstance(off, list):
            raise writes.WriteRefused(
                "disabledMcpjsonServers isn't a list. Change it by hand.", "shape"
            )
        if action == "mcp-off" and it["name"] not in off:
            off = off + [it["name"]]
        if action == "mcp-on":
            off = [x for x in off if x != it["name"]]
        if off:
            new["disabledMcpjsonServers"] = off
        else:
            new.pop("disabledMcpjsonServers", None)
    return new


def _dump(data: dict, ascii: bool = False) -> str:
    """2-space JSON: Claude Code's own style (ascii=True: non-English letters as \\u codes)."""
    return json.dumps(data, indent=2, ensure_ascii=ascii) + "\n"


SECRET = ("env", "headers", "environment")


def _mask(v, key: str = ""):
    if isinstance(v, dict):
        if key in SECRET or settings_check.near(key.lower(), SECRET):  # also misspelled: a fix shows it
            return {k: "•••" for k in v}
        return {k: _mask(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [_mask(x) for x in v]
    return redact(v) if isinstance(v, str) else v


def masked(data: dict) -> str:
    """A part of a settings file to read, keys hidden."""
    return _dump(_mask(data)).rstrip("\n")


def masked_diff(old: dict | None, new: dict | None) -> list[str]:
    a = _dump(_mask(old)).splitlines() if old is not None else []
    b = _dump(_mask(new)).splitlines() if new is not None else []
    return [
        ln
        for ln in difflib.unified_diff(a, b, n=1, lineterm="")
        if not ln.startswith(("---", "+++"))
    ]


def masked_bytes_diff(old: bytes, new: bytes) -> list[str]:
    """A diff of two versions of a settings file, masked (for undo). Never the raw lines."""
    try:
        parse = lambda b: json.loads(b.decode("utf-8-sig")) if b else None
        return masked_diff(parse(old), parse(new))
    except (UnicodeDecodeError, ValueError):
        return ["@@ the file isn't valid JSON now, so its lines aren't shown (they can hold keys) @@"]


def preview(
    homes: list[Home], item_id: str, action: str, store: writes.ConfirmStore
) -> dict:
    it = _item(homes, item_id)
    if action not in inventory.actions(it):
        raise NotFound("no such action for this item")
    path = file_for(it, action)
    out, item = plan_change(homes, it["home"], path, lambda data: _change(it, action, data), store)
    if action == "agent-off":
        for x in agent_switch.same_name(it, inventory.known(homes)):
            where = f"in {x['project']}" if x["project"] else "of your own"
            out["warnings"].append(f"This also turns off another agent named {it['name']}: the one {where}.")
    if action == "skill-off":
        for x in skill_switch.same_name(it, inventory.known(homes)):
            where = f"in {x['project']}" if x["project"] else "from claude.ai" if x["scope"] == "claude.ai" else "of your own"
            out["warnings"].append(f"This also turns off another skill named {skill_switch.folder(it)}: the one {where}.")
    if path.name == "settings.local.json" and it["project"] and not action.startswith("permission-") and (action.endswith("-off") or not path.exists()):
        _keep_out_of_git(homes, it, item, out, store)
    return out


def _keep_out_of_git(homes: list[Home], it: dict, item: dict, out: dict, store: writes.ConfirmStore) -> None:
    """The project's own file is only for this user, so git must ignore it: one more line, in the same save."""
    from wellkept.features import guards  # it builds on this module

    h = next(h for h in homes if h.id == it["home"])
    line, shown, warnings = guards._line_for_git(h, it["project"], "so a commit would turn it off for your teammates too")
    out["warnings"] += [w["text"] for w in warnings]
    if line:
        out["confirm_id"] = store.issue(global_edit.KIND, {"files": [line, item]})
        out["diff"] += [f"@@ {shown['name']}: git ignores this file, it's only for you @@", *(x for x in shown["diff"] if x.startswith("+"))]


def preview_change(homes: list[Home], home_id: str, path: Path, change: Callable[[dict], dict], store: writes.ConfirmStore) -> dict:
    """One change to a settings file, chosen by the server: the masked diff and the id to confirm it with."""
    return plan_change(homes, home_id, path, change, store)[0]


def plan_change(homes: list[Home], home_id: str, path: Path, change: Callable[[dict], dict], store: writes.ConfirmStore) -> tuple[dict, dict]:
    """preview_change, and the item that global_edit saves."""
    wsl.check(path)
    raw = path.read_bytes() if path.is_file() else b""
    try:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
        data = strict_json(text) if raw else {}
    except (UnicodeDecodeError, ValueError):
        raise writes.WriteRefused(
            f"{path.name} isn't valid JSON, so wellkept won't change it. Fix it by hand first.",
            "not-json",
        ) from None
    if not isinstance(data, dict):
        raise writes.WriteRefused(
            f"{path.name} isn't a JSON object. Change it by hand.", "shape"
        )
    new = change(data)
    # Keep the file's own style when it's one of the two standard ones; else say spacing changes.
    ascii = bool(raw) and text == _dump(data, ascii=True) and text != _dump(data)
    standard = not raw or text in (_dump(data), _dump(data, ascii=True))
    ref = {"settings": str(path), "home": home_id}
    out, _, item = global_edit._preview(
        homes, ref, _dump(new, ascii), global_edit.basis_of(raw), store
    )
    out["diff"] = masked_diff(
        data if raw else None, new
    )  # never the raw bytes: they can hold keys
    out["file"] = path.name
    still = next((p["text"] for p in settings_check.problems(new) if p["off"]), None)
    out["warnings"] = ([f"{path.name} stays turned off, so this has no effect until that is fixed too. {still}."] if still else []) + (
        [
            f"{path.name} is spaced differently from Claude Code's usual style, so saving rewrites its spacing (the settings stay the same)."
        ]
        if not standard
        else []
    )
    return out, item
