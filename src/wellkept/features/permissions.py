"""Permissions. Every allow, ask and deny rule of a home, as Inventory items.

How Claude Code combines them (docs: permissions; tested with 2.1.358): the rules of all files are added
together; deny is looked at first, then ask, then allow. Neither a more specific rule nor a stronger file
changes that. So a rule is judged among the rules that count together with it: those of each folder
Claude Code was started in (`settings_files`), never across projects or homes.

- badge: it can never do anything (it can't match, or a stronger rule always wins).
- detail.note: worth knowing (covered by a wider rule, set aside in auto mode, ...).
- detail.paused: turned off by us. It is in our own list, OFF, which Claude Code leaves alone (measured).
"""

import copy
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from wellkept import fs, writes, wsl
from wellkept.features.retention import managed_files, settings_files
from wellkept.features.sessions import _read
from wellkept.homes import Home
from wellkept.parse import permissions as rules, settings, settings_check
from wellkept.parse.common import badge, item, read_json, redact

OFF = "wellkept-off"  # {"deny": [...], ...} at the top of the settings file the rule came from
LISTS = ("deny", "ask", "allow")  # the order Claude Code looks at them
TRUST = "Counts only once you have trusted this folder in Claude Code."


class _File:
    def __init__(self, h: Home, scope: str, path: Path, project: str | None, data, error: str | None) -> None:
        self.scope, self.path, self.project = scope, path, project
        self.show = h.display(path)
        self.error = error
        self.data = data if isinstance(data, dict) else {}
        # Managed files: Claude Code keeps enforcing what it can read of them.
        self.off = settings_check.not_active(self.show) if scope != "managed" and settings_check.is_off(data, error) else None
        perms = self.data.get("permissions")
        self.rules: list[tuple[str, str]] = []  # (list, the rule exactly as written)
        self.usable: dict[str, list[tuple[int, str]]] = {lst: [] for lst in LISTS}  # those that can match: (place in rules, rule)
        self.items: list[dict] = []
        times: dict[tuple[str, str], int] = {}
        for lst in LISTS:
            values = perms.get(lst) if isinstance(perms, dict) else None
            for v in values if isinstance(values, list) else []:
                text = v if isinstance(v, str) else json.dumps(v)
                name = redact(text)
                n = times[lst, name] = times.get((lst, name), -1) + 1  # twins in one file; not its place in the
                i = item(h, "permission", scope, name, path, project, uid=f"{lst}|{n}", list=lst, note=None, also=None, paused=False)  # list
                i["_rule"], i["_text"] = v, isinstance(v, str)
                if self.off:
                    i["detail"]["off"] = self.off
                elif not isinstance(v, str):
                    badge(i, "Never matches: this isn't text, so Claude Code leaves it out.")
                elif why := rules.problem(lst, v):
                    badge(i, redact(why))
                else:
                    i["detail"]["note"] = redact(rules.note(lst, v) or "") or None
                if scope == "project" and lst == "allow":
                    i["detail"]["trust"] = TRUST
                if not self.off and not any(b["text"].startswith("Never matches") for b in i["badges"]):
                    self.usable[lst].append((len(self.rules), text))
                self.rules.append((lst, text))
                self.items.append(i)
        self.paused: list[dict] = []  # not judged, and they judge nobody
        off = self.data.get(OFF) if scope != "managed" else None
        for lst in LISTS:
            values = off.get(lst) if isinstance(off, dict) else None
            for v in values if isinstance(values, list) else []:
                if isinstance(v, str):
                    name = redact(v)
                    n = times[lst, name] = times.get((lst, name), -1) + 1  # the id it had while it was on
                    i = item(h, "permission", scope, name, path, project, uid=f"{lst}|{n}", list=lst, note=None, also=None, paused=True)
                    i["_rule"], i["_text"] = v, True
                    self.paused.append(i)


def bypassed(db: Path, now: str | None = None) -> list[dict]:
    """Chats where Claude worked without permission checks (bypass mode) in the last 7 days, newest first."""
    at = datetime.fromisoformat(now.replace("Z", "+00:00")) if now else datetime.now(timezone.utc)
    since = (at - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    rows = _read(db, lambda con: con.execute("SELECT id, home, title, first_prompt, session_id, bypass FROM sessions WHERE bypass >= ? ORDER BY bypass DESC", (since,)).fetchall(), [])
    return [{"id": r["id"], "home": r["home"], "title": r["title"] or r["first_prompt"] or r["session_id"], "at": r["bypass"]} for r in rows]


def _load(p: Path) -> tuple:
    try:
        return read_json(p, bom_ok=True)
    except wsl.Stopped:
        raise
    except OSError:
        return None, "unreadable"


def items(h: Home, projects: list[str], skip: set[Path]) -> list[dict]:
    """`skip`: every home's config folder. Its settings.json is the user's own, also when Claude Code was
    started in the home folder itself; a settings.local.json there counts only in that folder."""
    files: dict[Path, _File] = {}

    def folder(proj: str) -> list[tuple]:
        def look() -> list[tuple]:
            root = h.local(proj)
            if not fs.is_dir(root):
                return []
            return [(s, p, _project(proj, root, p), fs.resolve(p), _load(p)) for s, p in settings_files(h, proj) if (s == "local" or s == "project" and fs.resolve(p.parent) not in skip) and fs.is_file(p)]

        try:
            return wsl.last_known(("permissions", h.id, proj), h.local(proj), look, [])
        except OSError:
            return []

    def add(scope: str, path: Path, project: str | None, key: Path, read: tuple) -> _File:
        if key not in files:
            files[key] = _File(h, scope, path, project, *read)
        return files[key]

    first = [("managed", p) for p in managed_files(h)] + [("user", h.config_dir / "settings.json")]
    everywhere = [add(s, p, None, fs.resolve(p), _load(p)) for s, p in first]
    groups = [(proj, [add(*f) for f in found]) for proj, found in zip(projects, fs.each(folder, projects)) if found]

    only = any(f.scope == "managed" and f.data.get("allowManagedPermissionRulesOnly") is True for f in everywhere)
    if only:  # the other files' rules don't count, so they can't beat anything either
        _judge([f for f in everywhere if f.scope == "managed"], [])
    else:
        _judge(everywhere, groups)
    out = []
    for f in files.values():
        if f.scope == "managed" and f.error:
            out.append(badge(item(h, "settings", "managed", f.path.name, f.path), f.error))
        if f.off and f.project and f.project not in projects:  # a repo's own file above the folders you use
            out += settings.settings_file(h, f.path, f.scope, f.project)[1][:1]
        for i in f.items:
            if only and f.scope != "managed" and not f.off:
                i["badges"] = []
                badge(i, "Never counts: your organisation allows only its own rules.")
        out += f.items + f.paused
    return out


def _project(proj: str, root: Path, settings: Path) -> str:
    """The folder a settings file belongs to, as Claude Code writes it: the project, or the repo root above it."""
    up = len(root.relative_to(settings.parent.parent).parts)
    for _ in range(up):
        proj = re.sub(r"[\\/][^\\/]+[\\/]*$", "", proj)
    return proj


def _judge(everywhere: list[_File], groups: list[tuple[str, list[_File]]]) -> None:
    """Which rules never get their turn, and which ones a wider rule makes unneeded.

    `everywhere`: the files that count in every project. `groups`: each project's own files."""
    where: dict[int, list[tuple[str, list[_File]]]] = {id(f): groups for f in everywhere}
    for group in groups:
        for f in group[1]:
            where.setdefault(id(f), []).append(group)
    for f in {id(f): f for f in [*everywhere, *(f for _, own in groups for f in own)]}.values():
        mine = where[id(f)]
        # The files that count wherever f does.
        always = everywhere if f in everywhere else everywhere + [o for o in mine[0][1] if all(o in own for _, own in mine)]
        for n, (lst, rule) in enumerate(f.rules):
            i = f.items[n]
            if i["badges"] or f.off:
                continue
            i["detail"]["also"] = _same(f, n, always)
            lost = []
            if not (sure := _beaten(f, lst, rule, always)):
                lost = [(proj, b) for proj, own in mine if (b := _beaten(f, lst, rule, own))]
                if lost and len(lost) == len(mine) and f not in everywhere:
                    sure = lost[0][1]
            if sure:
                other, strong, wide = sure
                badge(i, f"Never counts: the {strong} rule {redact(wide)} wins ({other.show}).")
            elif lost:
                proj, (other, strong, wide) = lost[0]
                more = f" and {len(lost) - 1} more" if len(lost) > 1 else ""
                name = re.split(r"[\\/]", proj.rstrip("\\/"))[-1]
                i["detail"]["note"] = f"In {name}{more}, the {strong} rule {redact(wide)} wins ({other.show})."
            elif spare := _unneeded(f, n, always):
                i["detail"]["note"] = spare


def _covers(lst: str, a: _File, wide: str, b: _File, rule: str) -> bool:
    """Like rules.covers(), for rules in files: /x starts at the folder of the file it is written in."""
    if rules.from_its_folder(wide) and a.path.parent != b.path.parent:
        return False
    return rules.covers(lst, wide, rule)


def _beaten(f: _File, lst: str, rule: str, group: list[_File]) -> tuple[_File, str, str] | None:
    for strong in LISTS[: LISTS.index(lst)]:
        for other in group:
            for _, wide in other.usable[strong]:
                if _covers(strong, other, wide, f, rule):
                    return other, strong, wide
    return None


def _same(f: _File, n: int, group: list[_File]) -> str | None:
    """Another rule that does the same wherever this one counts, so taking this one away changes nothing."""
    lst, rule = f.rules[n]
    for other in group:
        for k, wide in other.usable[lst]:
            if not (other is f and k == n) and _covers(lst, other, wide, f, rule):
                return f"{redact(wide)} ({other.show})"
    return None


def actions(i: dict) -> list[str]:
    if i["scope"] == "managed" or not i.get("_path"):
        return []
    if i["scope"] == "project" or not i["_text"]:  # a team's file never gets our list; what isn't text can't come back
        return ["permission-remove"]
    return ["permission-on" if i["detail"]["paused"] else "permission-off", "permission-remove"]


def change(i: dict, action: str, data: dict) -> dict:
    """The settings with this rule taken out, or moved between Claude Code's list and ours."""
    new, lst, rule = copy.deepcopy(data), i["detail"]["list"], i["_rule"]
    here, there = (OFF, "permissions") if i["detail"]["paused"] else ("permissions", OFF)
    values = new[here].get(lst) if isinstance(new.get(here), dict) else None
    if not isinstance(values, list) or rule not in values:
        raise writes.WriteRefused("The rules changed since wellkept read them. Read again, then try again.", "changed")
    del values[len(values) - 1 - values[::-1].index(rule)]
    if not values:
        del new[here][lst]
    if not new[here]:
        del new[here]
    if action != "permission-remove":
        to = new.setdefault(there, {})
        to = to.setdefault(lst, []) if isinstance(to, dict) else None
        if not isinstance(to, list):
            raise writes.WriteRefused(f'"{there}" isn\'t the shape wellkept knows. Change it by hand.', "shape")
        if rule not in to:
            to.append(rule)
    return new


def _unneeded(f: _File, n: int, group: list[_File]) -> str | None:
    lst, rule = f.rules[n]
    kept = lst == "allow" and not rules.auto_mode_drops(rule)
    for other in group:
        if other is not f and other.scope == "project":
            continue  # shared with a team: it waits for trust, and someone else can change it
        if other is not f and f.scope == "project" and other.scope != "managed":
            continue  # the team doesn't have your own rules
        for k, wide in other.usable[lst]:
            if (other is f and k == n) or not _covers(lst, other, wide, f, rule):
                continue
            if kept and rules.auto_mode_drops(wide):
                continue  # in auto mode only the narrow one works
            if not _covers(lst, f, rule, other, wide):
                return f"Not needed: {redact(wide)} already covers it" + ("." if other is f else f" ({other.show}).")
            # The same rule twice: only the later one is spare.
            if (group.index(other), k) < (group.index(f), n):
                return "Not needed: the same rule is already " + ("in this file." if other is f else f"in {other.show}.")
    return None
