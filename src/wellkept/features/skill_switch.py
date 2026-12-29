"""Is a skill on, and where can it be switched? Claude Code's own `skillOverrides` (Claude Code 2.1.358):

- The key is the skill's folder name, exact capitals; the `name:` inside the file does nothing. A skill
  from claude.ai answers to `anthropic-skills:<folder>` and to `<folder>`. Plugin skills don't answer.
- The settings files are merged name by name, the strongest first (a project's own file, its shared one,
  the user's). Then the full name beats the short one, whichever file it is in.
- Open chats follow within seconds. A file with one wrong value is left out whole (settings_check).
"""

import copy
from pathlib import Path

from wellkept import writes
from wellkept.features import retention
from wellkept.homes import Home
from wellkept.parse import settings_check
from wellkept.parse.agents_skills import SYNCED, listed
from wellkept.parse.common import read_json

KEY = "skillOverrides"


def folder(i: dict) -> str:
    return Path(i["_path"]).parent.name


def key(i: dict) -> str:
    return SYNCED + folder(i) if i["scope"] == "claude.ai" else folder(i)


def levels(h: Home, proj: str | None) -> list[tuple[str, Path, dict]]:
    """(scope, file, its overrides) of every settings file that counts there, the strongest first."""
    out = []
    for scope, path in retention.settings_files(h, proj):
        data, error = read_json(path, bom_ok=True)
        off = not isinstance(data, dict) or scope != "managed" and settings_check.is_off(data, error)
        own = {} if off else data.get(KEY)
        out.append((scope, path, own if isinstance(own, dict) else {}))
    return out


def decided(name: str, files: list[dict]) -> tuple[str, int | None]:
    """(state, which of the files says so). Nothing said means on."""
    for n in dict.fromkeys((name, name.removeprefix(SYNCED))):
        for at, own in enumerate(files):
            if n in own:
                return str(own[n]), at
    return "on", None


def mark(h: Home, proj: str | None, items: list[dict]) -> None:
    """Give a home's or project's skills their state, and the file a switch would write."""
    mine = [i for i in items if i["kind"] == "skill" and i["scope"] != "plugin" and i.get("_path")]
    if not mine:
        return
    found = levels(h, proj)
    files = [own for _, _, own in found]
    for i in mine:
        i["detail"]["state"], at = decided(key(i), files)
        if i["detail"]["state"] in ("off", "user-invocable-only"):
            i["detail"]["tokens"] = 0
        elif i["detail"]["state"] == "name-only" and not i["detail"]["typed"]:
            i["detail"]["tokens"] = listed(key(i))
        if at is not None:
            i["detail"]["set_in"] = h.display(found[at][1])
        # Its own project: only for this user. Everything else: the user's file, so every project.
        target = Path(i["_path"]).parents[2] / "settings.local.json" if proj else h.config_dir / "settings.json"
        own = next((n for n, (_, path, _) in enumerate(found) if path == target), None)
        if own is None or decided(key(i), files[:own])[1] is not None:
            continue  # a stronger file decides (an organisation's, or the main folder's): no switch that does nothing
        i["_off_file"], i["_around"] = str(target), (files[:own], files[own + 1 :])


def differs(i: dict, projects: dict[str, list]) -> list[str]:
    """For a skill of every project: those whose own settings say otherwise. projects: {path: levels()}."""
    off = i["detail"]["state"] == "off"
    return [p for p, found in projects.items() if (decided(key(i), [own for _, _, own in found])[0] == "off") != off]


def actions(i: dict) -> list[str]:
    if not i.get("_off_file") or not i["can_read"]:  # without its SKILL.md there is nothing to switch
        return []
    return {"on": ["skill-off"], "off": ["skill-on"]}.get(i["detail"]["state"], ["skill-on", "skill-off"])


def change(i: dict, on: bool, data: dict) -> dict:
    new = copy.deepcopy(data)
    own = new.get(KEY, {})
    if not isinstance(own, dict):
        raise writes.WriteRefused(f"{KEY} isn't the shape wellkept knows. Change it by hand.", "shape")
    name, (stronger, weaker) = key(i), i["_around"]
    own.pop(name, None)
    if not on:
        own[name] = "off"
    elif decided(name, [*stronger, own, *weaker])[0] != "on":  # a weaker file, or its short name, still says off
        own[name] = "on"
    if own:
        new[KEY] = own
    else:
        new.pop(KEY, None)
    return new


def same_name(i: dict, items: list[dict]) -> list[dict]:
    """Other skills that an "off" for this one turns off as well."""
    if i["scope"] == "claude.ai":
        return []  # its full name is its own
    return [
        x for x in items
        if x["kind"] == "skill" and x["home"] == i["home"] and x["scope"] != "plugin" and x["id"] != i["id"] and x.get("_path")
        and folder(x) == folder(i) and (i["project"] is None or x["project"] in (None, i["project"]))
    ]  # fmt: skip
