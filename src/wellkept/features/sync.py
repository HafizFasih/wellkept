"""What differs between the WSL home and the Windows home. It only reads; copying is sync_copy.py.

One row per thing: your instruction files, skills, agents, commands, output styles, settings, hooks,
MCP servers, plugins, and the notes of folders that both sides use. A row says where it is, whether
both are the same, what wouldn't work on the other side (parse/elsewhere.py) and whether it is a
thing wellkept may copy:
- copy: as it is. look: only shown, because it names one side's places or can't be copied safely.
- never: hooks, MCP servers in ~/.claude.json, and settings that can hold keys.

Line endings and a BOM are no difference: Claude Code reads every combination on both sides (measured).
Which side changed: only for a row wellkept copied before. It then keeps a hash of the last version that
was the same on both sides (~/.wellkept/sync.json), a common ancestor as in a three-way merge. wellkept on
Windows and in WSL each keep their own. A list that is missing, broken or not for exactly these two homes
is no evidence: the row only says "different"."""

import difflib
import hashlib
import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from wellkept import fs, guard_script, runfile, writes, wsl
from wellkept.features import guards, memory_place, moved, permissions
from wellkept.features.settings_edit import masked, masked_diff
from wellkept.homes import Home
from wellkept.parse import elsewhere, settings_check
from wellkept.parse.claude_json import read_mcp
from wellkept.parse.common import _never_open, is_folder, no_passwords, read_json, redact, safe_dir
from wellkept.parse.settings import _args, guard_script as guard_path

BOM = b"\xef\xbb\xbf"
MAX_TEXT = 256_000  # of one file on show, as in the Inventory
MAX_FILES, MAX_BYTES = 500, 5_000_000  # of one skill: more isn't compared
MADE = ("__pycache__", ".DS_Store", ".git", "node_modules", ".venv")  # made by using it, not a part of it
HOLDS_KEYS = re.compile(r"(?:^|/)(?:\.env(?:\..*)?|\.npmrc|\.netrc|[^/]*(?:credential|secret)[^/]*|[^/]*\.(?:pem|key|p12|pfx))$", re.IGNORECASE)  # never shown, only "differs"
FOLDERS = {"rules": "instructions", "agents": "agent", "commands": "command", "output-styles": "style"}
KINDS = ("instructions", "skill", "agent", "command", "style", "setting", "hook", "mcp", "plugin", "memory")
DEFAULT_DAYS = 30


@dataclass
class Thing:
    """One thing in one home. `files`: what it consists of; `value`: what is compared when it isn't files."""

    kind: str
    name: str
    where: str  # as the page shows it
    files: dict[str, Path] = field(default_factory=dict)
    value: object = None
    links: list[str] = field(default_factory=list)
    big: bool = False
    link: bool = False  # it is a link itself, or behind one


def pair(homes: list[Home]) -> tuple[Home, Home] | None:
    """The WSL home and the Windows home."""
    lin = next((h for h in homes if h.id.startswith("wsl")), None)
    win = next((h for h in homes if h.windows), None)
    return (lin, win) if lin and win else None


# --- what a home has ------------------------------------------------------------------------------


def _files(top: Path, follow: bool = False) -> tuple[dict[str, Path], list[str], bool]:
    """(files by their path in there, links, too big?). `follow`: also into links, as Claude Code does for
    rules; a link that can't be followed (a Linux one, from Windows) is only in `links`."""
    files, links, folders, seen = {}, [], [top], {_real(top)}
    while folders:
        d = folders.pop()
        for p in safe_dir(d):
            rel = p.relative_to(top).as_posix()
            if p.name in MADE or p.name.startswith(".trash"):
                continue
            if link := fs.is_link(p):
                links.append(rel)
            if link and not (follow and (fs.is_file(p) or fs.is_dir(p) and _real(p) not in seen)):
                continue
            if link:
                seen.add(_real(p))
            if fs.is_dir(p):
                folders.append(p)
            else:
                files[rel] = p
        if not follow and len(files) > MAX_FILES:
            return files, links, True
    return files, links, False


def _real(p: Path) -> Path:
    try:
        return fs.resolve(p)
    except OSError:
        return p


def _md(folder: Path) -> list[tuple[str, dict[str, Path], bool]]:
    """(name, its file, behind a link?) of every .md in there. No file: a link that can't be followed."""
    files, links, _ = _files(folder, follow=True)
    linked = lambda rel: any(rel == x or rel.startswith(x + "/") for x in links)
    found = [(rel, {rel: p}, linked(rel)) for rel, p in files.items() if rel.endswith(".md")]
    return found + [(rel, {}, True) for rel in links if rel.endswith(".md") and rel not in files]


def _user_files(h: Home) -> list[Thing]:
    cfg, out = h.config_dir, []
    top = cfg / "CLAUDE.md"
    if fs.is_link(top) or fs.is_file(top):
        out.append(Thing("instructions", "CLAUDE.md", h.display(top), {"CLAUDE.md": top} if fs.is_file(top) else {}, link=fs.is_link(top)))
    for d in safe_dir(cfg / "skills"):
        if d.name.startswith(".") or d.name == "synced" or not (is_folder(d) or fs.is_link(d)):
            continue
        files, links, big = _files(d)
        out.append(Thing("skill", d.name, h.display(d), files, links=links, big=big, link=fs.is_link(d)))
    for folder, kind in FOLDERS.items():
        for rel, files, link in _md(cfg / folder):
            out.append(Thing(kind, f"rules/{rel}" if folder == "rules" else rel[:-3], h.display(cfg / folder / rel), files, link=link))
    return out


def _settings(h: Home) -> tuple[list[Thing], dict | None, str | None]:
    """(things, all settings, what is wrong with the file)"""
    path = h.config_dir / "settings.json"
    data, err = read_json(path, bom_ok=True)
    if err or data is not None and not isinstance(data, dict):
        return [], None, f"settings.json on {elsewhere.side(h)} can't be read ({err or 'not a group of settings'}), so settings and hooks aren't compared."
    data, where, out = data or {}, h.display(path), []
    problem = f"settings.json on {elsewhere.side(h)} is turned off by an error in it, so nothing in it counts there now. The Inventory shows the error." if settings_check.is_off(data) else None
    for key, v in data.items():
        if key == "permissions" and isinstance(v, dict):
            out += [Thing("setting", f"permissions.{k}", where, value=x) for k, x in v.items()]
        elif key not in ("$schema", "hooks", permissions.OFF):
            out.append(Thing("setting", redact(key), where, value=v))
    return out + _hooks(h, data.get("hooks"), where), data, problem


def _hooks(h: Home, cfg, where: str) -> list[Thing]:
    out = []
    for event, groups in cfg.items() if isinstance(cfg, dict) else ():
        for g in groups if isinstance(groups, list) else []:
            for hook in g["hooks"] if isinstance(g, dict) and isinstance(g.get("hooks"), list) else []:
                if isinstance(hook, dict):
                    out.append(Thing("hook", _hook_name(h, hook), f"{where} · {redact(event)}", value={"event": event, "matcher": g.get("matcher"), "hook": hook, "guard": _guard(h, hook)}))
    return out


def _guard(h: Home, hook: dict) -> list | None:
    """[kind, words] of a guard wellkept made: its file has another name on each side."""
    if not (path := guard_path(hook)):
        return None
    if _stray(h, hook):  # from WSL the path leads to the other home's own file: it isn't this one's guard
        return [path.replace("\\", "/").rsplit("/", 1)[-1]]
    try:
        about = guard_script.read(fs.read_bytes(h.local(path)))
    except OSError:
        about = None
    return [about["kind"], sorted(about["stop"])] if about else [path.replace("\\", "/").rsplit("/", 1)[-1]]


def _stray(h: Home, hook: dict) -> str | None:
    """The script of a guard that was copied here with the path of the other side."""
    path = guard_path(hook)
    return path if path and elsewhere.foreign(h).match(path) else None


def _hook_name(h: Home, hook: dict) -> str:
    """Short: the script it runs, else the start of its command."""
    if guard := _guard(h, hook):
        return f"Guard: {guards._title(*guard)}" if len(guard) == 2 else guard[0]
    words = " ".join([str(hook.get("command") or hook.get("url") or hook.get("type") or "hook"), *_args(hook)])
    scripts = re.findall(r"[\w.-]+\.(?:py|sh|bash|js|mjs|ts|ps1|cmd|bat|exe)\b", words)
    script = next((s for s in reversed(scripts) if not s.endswith(".exe")), None)
    return redact(script or words)[:60]


def _servers(h: Home) -> tuple[list[Thing], str | None]:
    found, _, err = read_mcp(h.claude_json)
    problem = f"~/.claude.json on {elsewhere.side(h)} can't be read ({err}), so MCP servers aren't compared." if err else None
    return [Thing("mcp", redact(name), "~/.claude.json", value=cfg) for name, cfg in found.items() if isinstance(cfg, dict)], problem


def _plugins(h: Home) -> tuple[list[Thing], str | None]:
    """Those installed for you. One that is installed for a single project belongs to that project."""
    data, err = read_json(h.config_dir / "plugins" / "installed_plugins.json")
    if err:
        return [], f"The list of plugins on {elsewhere.side(h)} can't be read ({err}), so plugins aren't compared."
    found = data.get("plugins") if isinstance(data, dict) else None
    out = []
    for name, entries in found.items() if isinstance(found, dict) else ():
        if any(isinstance(e, dict) and e.get("scope", "user") == "user" for e in (entries if isinstance(entries, list) else [entries])):
            out.append(Thing("plugin", name, h.display(h.config_dir / "plugins"), value=True))
    return out, None


def _main(h: Home, p: str) -> str:
    """The folder whose notes a chat started in `p` uses: in a repo its main folder."""
    try:
        return memory_place.main_folder(h, p)
    except (writes.WriteRefused, OSError):  # also a project in a stopped WSL
        return p


def _notes(a: Home, b: Home, db: Path) -> tuple[list[Thing], list[Thing]]:
    """Notes of folders that both sides were started in. A project that moved is another job (part C)."""
    known = [{str(h.local(p)).lower(): p for p in fs.each(lambda p: _main(h, p), moved._known(h, db))} for h in (a, b)]
    both = [k for k in known[0] if k in known[1] and is_folder(a.local(known[0][k]))]
    out = []
    for h, names in zip((a, b), known):
        mine = {names[k]: k for k in both}
        things = []
        for place in memory_place.places(h, list(mine)) if mine else []:
            if place.project not in mine:
                continue
            title = elsewhere.shown_name(known[0][mine[place.project]])
            things += [
                Thing("memory", f"{title}/{rel}", h.display(place.mem / rel), files, value=(mine[place.project], rel), link=link)
                for rel, files, link in _md(place.mem) if rel != "MEMORY.md"
            ]  # fmt: skip
        out.append(things)
    return out[0], out[1]


# --- comparing ----------------------------------------------------------------------------------


def _bytes(p: Path) -> bytes | None:
    """What counts of a file: of text not its line endings and BOM. None: it can't be read."""
    if _never_open(p):  # never the login file
        return None
    try:
        raw = fs.read_bytes(p, MAX_BYTES + 1)
    except wsl.Stopped:
        raise
    except OSError:
        return None
    if len(raw) > MAX_BYTES:
        return None
    return _plain(raw)


def _plain(raw: bytes) -> bytes:
    return raw if b"\0" in raw else raw.removeprefix(BOM).replace(b"\r\n", b"\n")


def _text(p: Path) -> str:
    raw = _bytes(p) or b""
    return "" if b"\0" in raw else raw.decode("utf-8", errors="replace")


def _shape(t: Thing) -> object:
    """Equal for two things that are the same. None: can't tell."""
    if not t.files and not t.links and not t.link:
        if t.kind == "hook" and t.value["guard"]:
            return "guard, off" if t.value["matcher"] == guards.OFF else "guard"
        return json.dumps({k: v for k, v in t.value.items() if k != "guard"} if t.kind == "hook" else t.value, sort_keys=True)
    if t.big or not t.files:
        return None
    # A single file can have another name in capitals; its row is already the same one.
    parts = {(rel if t.kind == "skill" else ""): _bytes(p) for rel, p in t.files.items() if not _never_open(p) and not (t.kind == "skill" and HOLDS_KEYS.search(rel))}
    return None if None in parts.values() else (sorted(parts.items()), sorted(t.links))


WHICH = ("type", "command", "args", "url", "prompt", "server", "tool", "if")  # what a hook is; the rest is how (its time limit)


def _key(t: Thing) -> tuple:
    """What makes two things of two homes the same thing."""
    if t.kind == "hook":
        v = t.value
        return t.kind, json.dumps(v["guard"] or [v["event"], v["matcher"], *(v["hook"].get(k) for k in WHICH)])
    if t.kind == "memory":
        return t.kind, *t.value
    return t.kind, t.name


def _join(a: list[Thing], b: list[Thing]) -> list[tuple[Thing | None, Thing | None]]:
    """Things of both homes, matched; for files also when only the capitals differ (Windows has one name for both)."""
    left = list(b)
    loose = lambda t: tuple(str(x).lower() for x in _key(t))
    is_file = lambda t: t.kind == "memory" or bool(t.files or t.links or t.link)

    def take(fits) -> Thing | None:  # the same hook can be there twice, so each is taken once, in order
        i = next((i for i, t in enumerate(left) if fits(t)), None)
        return None if i is None else left.pop(i)

    twins = [(t, take(lambda o: _key(o) == _key(t))) for t in a]
    out = [(t, twin or (take(lambda o: is_file(o) and loose(o) == loose(t)) if is_file(t) else None)) for t, twin in twins]
    return out + [(None, t) for t in left]


def _flags(t: Thing, src: Home, dst: Home, there: bool) -> list[dict]:
    """What wouldn't work if it were used in `dst`."""
    note = lambda text: {"to": dst.id, "level": "note", "effect": "names", "text": text}
    if t.kind == "hook":
        got = elsewhere.hook(t.value["hook"], t.value["event"], src, dst, there)
        return [{"to": dst.id, **got}] if got else []
    if t.kind == "mcp":
        why = elsewhere.server(t.value, dst)
        return [{"to": dst.id, "level": "bad", "effect": "server", "text": f"It can't start on {elsewhere.side(dst)}: {no_passwords(why)}."}] if why else []
    out = {}
    for rel, p in t.files.items():
        if HOLDS_KEYS.search(rel):
            continue
        script = t.kind == "skill" and not rel.endswith(".md")
        for text in elsewhere.text(_text(p), src, dst, commands=not script and t.kind != "memory"):
            out.setdefault(text, rel)
        if script and rel.endswith((".ps1", ".cmd", ".bat")) and not dst.windows:
            out.setdefault("Has a script for Windows, which WSL can't run by itself.", rel)
    return [note(text if t.kind != "skill" or rel == "SKILL.md" else f"{rel}: {text}") for text, rel in out.items()]


def _may_copy(t: Thing) -> tuple[str, str | None]:
    if t.kind == "hook":
        return "never", "wellkept never copies hooks: one that can't start protects nothing, or blocks every command."
    if t.kind == "mcp":
        return "never", "It is set up in ~/.claude.json, which also holds your account, so wellkept never writes there."
    if t.kind == "plugin":
        return "look", "Install it with /plugin on the other side."
    if t.kind == "setting":
        return elsewhere.setting(t.name, t.value)
    if t.links or t.link:
        return "look", f"{no_passwords(t.links[0]) if t.links else 'It'} is a link, and links don't work across the two sides."
    if bad := next((rel for rel in t.files if elsewhere.bad_name(rel)), None):
        return "look", f"Windows can't have a file with the name {no_passwords(bad)}."
    if t.kind != "skill" and any(HOLDS_KEYS.search(rel) for rel in t.files):
        return "look", "Its name says that it can hold keys, so wellkept doesn't copy it. Do that by hand."
    if t.big:
        return "look", "It is too big for wellkept to compare."
    if any(_bytes(p) is None for p in t.files.values()):
        return "look", "A file in it can't be read, or is a login file."
    return "copy", None


def _command(t: Thing) -> str | None:
    """`claude mcp add` for a server that is only an address, and only when nothing in it can be a key."""
    url, name = t.value.get("url"), t.name
    kind = t.value.get("type", "http")
    plain = isinstance(url, str) and not _may_be_key(url) and re.fullmatch(r"https?://[\w.:-]+(?:/[\w./~-]*)?", url) and redact(url) == url
    if t.kind != "mcp" or not plain or kind not in ("http", "sse") or set(t.value) - {"type", "url"} or not re.fullmatch(r"[\w .()-]+", name):
        return None
    return f'claude mcp add --transport {kind} --scope user "{name}" "{url}"'


def _may_be_key(url: str) -> bool:
    """Some servers are protected only by an address nobody can guess: a long part, or one with digits."""
    return any(len(x) >= 10 and re.search(r"\d", x) or len(x) >= 20 and not re.search("[-_]", x) for x in re.split(r"[/.:]", url))


def _desktop_days(settings: dict | None) -> float:
    """After how many days Desktop chats go. Not set, or 0: never."""
    v = (settings or {}).get("desktopSessionCleanupPeriodDays")
    return max(v, _days(settings)) if isinstance(v, int) and not isinstance(v, bool) and v > 0 else math.inf


def _days(settings: dict | None) -> int:
    v = (settings or {}).get("cleanupPeriodDays")
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else DEFAULT_DAYS


def _shorter(key: str, h: Home, o: Home, settings: dict[str, dict | None]) -> list[dict]:
    """Would this setting of `h` make chats go sooner in `o`?"""
    many = {"cleanupPeriodDays": _days, "desktopSessionCleanupPeriodDays": _desktop_days}.get(key)
    if not many or many(settings[h.id]) >= many(settings[o.id]):
        return []
    here, now = many(settings[h.id]), many(settings[o.id])
    if many is _desktop_days:  # it counts there together with that home's own days
        here = max(settings[h.id][key], _days(settings[o.id]))
    what, instead = ("chats" if many is _days else "Desktop chats"), ("Now they stay for good." if now == math.inf else f"Now it is {now}.")
    return [{"to": o.id, "level": "bad", "effect": "retention", "text": f"On {elsewhere.side(o)} it would let {what} be deleted after {here} days. {instead}"}] if here < now else []


def _own_keys(here: list, x: Thing | None, y: Thing | None) -> list[dict]:
    """Files of a skill that stay on their side, when the other side hasn't the same."""
    out = []
    for h, o, t in here:
        other = y if t is x else x
        mine = [rel for rel, p in t.files.items() if t.kind == "skill" and HOLDS_KEYS.search(rel) and not (other and rel in other.files and _bytes(other.files[rel]) == _bytes(p))]
        if mine:
            out.append({"to": o.id, "level": "note", "effect": "keys", "text": f"{no_passwords(', '.join(mine[:3]))} can hold keys, so wellkept never copies it. Set it up by hand on {elsewhere.side(o)}."})
    return out


def _sum(shape: object) -> str | None:
    if shape is None:
        return None
    h = hashlib.sha256()
    if isinstance(shape, str):
        h.update(shape.encode("utf-8", "surrogatepass"))
    else:
        for rel, raw in shape[0]:
            h.update(f"{rel}\0{len(raw)}\0".encode("utf-8", "surrogatepass") + raw)
        h.update(repr(shape[1]).encode("utf-8", "surrogatepass"))
    return h.hexdigest()


def _row(a: Home, b: Home, x: Thing | None, y: Thing | None, settings: dict[str, dict | None]) -> dict:
    here = [(h, o, t) for h, o, t in ((a, b, x), (b, a, y)) if t]
    first = here[0][2]
    if x and y:
        shapes = _shape(x), _shape(y)
        state = "unsure" if None in shapes else "same" if shapes[0] == shapes[1] else "different"
    else:
        state = "only"
    guard = first.kind == "hook" and first.value["guard"]
    there = state == "same" or first.kind == "hook" and state != "only"  # hooks are matched by what they run
    stray = first.kind == "hook" and state == "only" and _stray(here[0][0], first.value["hook"])
    if stray:
        h, at = here[0][0], elsewhere.side(here[0][0])
        flags = [{"to": h.id, "level": "bad", "effect": "silent", "text": f"On {at} it protects nothing, without an error: its script {redact(stray)} isn't a place on {at}. Remove it, and make the guard there instead."}]
    else:
        flags = [
            {"to": h.id, "level": "note", "effect": "guard", "text": f"On {elsewhere.side(h)} this guard is turned off. You can turn it on under Guards."}
            for h, _, t in here if state == "different" and t.value["matcher"] == guards.OFF
        ] if guard and state != "only" else [f for h, o, t in here for f in _flags(t, h, o, there)]
    if first.kind == "setting" and state != "same":
        flags += [f for h, o, _ in here for f in _shorter(first.name, h, o, settings)]
    if keys := _own_keys(here, x, y):
        flags += keys
    may = [_may_copy(t) for _, _, t in here]
    can, why = next((m for want in ("never", "look") for m in may if m[0] == want), may[0])
    only = here[0][0].id if state == "only" else None
    command = _command(first) if first.kind == "mcp" and only else None
    if first.kind == "mcp" and only and not command:
        why += " Add it there by hand with claude mcp add: its setup holds more than a plain address, so wellkept doesn't write the command for you."
    return {
        "id": hashlib.sha1("|".join(map(str, _key(first))).encode("utf-8", "surrogatepass")).hexdigest()[:16],
        "kind": first.kind, "name": no_passwords(first.name), "state": state, "only": only,
        "can": can, "why": why if state != "same" else None, "flags": flags,
        "make": (only if stray else here[0][1].id) if guard and only else None,
        "command": command,
        "sides": [{"home": h.id, "where": no_passwords(t.where)} for h, _, t in here],
        "copy_to": [] if can != "copy" else [here[0][1].id] if only else [a.id, b.id] if state == "different" else [],
        "changed": None, "since": None,  # set by _since()
        "_things": (x, y), "_sums": [_sum(s) for s in shapes] if x and y else None,
    }  # fmt: skip


def _capitals(rows: list[dict], win: Home) -> None:
    """Two things in WSL whose names differ only in capital letters are one file on Windows."""
    seen: dict[tuple, dict] = {}
    for r in rows:
        if not (r["_things"][0] or r["_things"][1]).files:
            continue
        other = seen.setdefault(tuple(str(x).lower() for x in _key(r["_things"][0] or r["_things"][1])), r)
        if other is not r:
            for one in (r, other):
                one["can"], one["why"] = "look", "Its name clashes with another one on Windows."
                one["flags"].append({"to": win.id, "level": "bad", "effect": "name", "text": f"{other['name']} and {r['name']} differ only in capital letters, and Windows can't keep both."})


def _compare(a: Home, b: Home, db: Path) -> dict:
    things, settings, problems, unknown = [], {}, [], []
    for h in (a, b):
        found, settings[h.id], problem = _settings(h)
        if problem:
            problems.append({"home": h.id, "text": problem})
        servers, no_servers = _servers(h)
        plugins, no_plugins = _plugins(h)
        for text, kinds in ((no_servers, ["mcp"]), (no_plugins, ["plugin"]), (settings[h.id] is None, ["setting", "hook"])):
            if text:
                unknown += kinds
        problems += [{"home": h.id, "text": x} for x in (no_servers, no_plugins) if x]
        things.append([*_user_files(h), *found, *servers, *plugins])
    things = [[t for t in side if t.kind not in unknown] for side in things]  # what can't be read is unknown, not missing
    for side, notes in zip(things, _notes(a, b, db)):
        side += notes
    rows = list(fs.each(lambda p: _row(a, b, *p, settings), _join(*things)))
    seen: dict[str, int] = {}
    for r in rows:  # the same hook twice: two rows, two ids
        seen[r["id"]] = seen.get(r["id"], 0) + 1
        r["id"] += f"-{seen[r['id']]}" if seen[r["id"]] > 1 else ""
    _capitals(rows, b)
    rows.sort(key=lambda r: (KINDS.index(r["kind"]), r["name"].lower()))
    return {"rows": rows, "problems": problems}


# --- which side changed -------------------------------------------------------------------------

FORMAT = 1
_lock = threading.Lock()  # of sync.json


def _load(two: tuple[Home, Home]) -> dict[str, dict]:
    """{row: {"sum", "at"}} of the last version that was the same on both sides. {} when in doubt."""
    try:
        data = json.loads((runfile.home() / "sync.json").read_text(encoding="utf-8"))
        if data["format"] != FORMAT or data["pair"] != _pair_id(two):
            return {}
        return {k: v for k, v in data["rows"].items() if isinstance(v, dict) and isinstance(v.get("sum"), str) and isinstance(v.get("at"), (int, float))}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _pair_id(two: tuple[Home, Home]) -> list:
    """The same two homes have other ids and paths for wellkept on Windows than for wellkept in WSL."""
    return [[h.id, str(h.config_dir)] for h in two]


def _store(two: tuple[Home, Home], rows: dict[str, dict]) -> None:
    file = runfile.home() / "sync.json"
    file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = file.with_name("sync.json.new")
    writes.write_private(tmp, json.dumps({"format": FORMAT, "pair": _pair_id(two), "rows": rows}, indent=1).encode())
    os.replace(tmp, file)


def _since(two: tuple[Home, Home], rows: list[dict]) -> None:
    """Fill in `changed`. A row that is the same again, however that came, is the new common version."""
    with _lock:
        known, moved_on = _load(two), False
        for r in rows:
            r["changed"] = r["since"] = None  # a stopped Ubuntu's rows are shown again
            old, sums = known.get(r["id"]), r["_sums"]
            if not old or not sums or None in sums:
                continue
            if r["state"] == "same" and sums[0] != old["sum"]:
                known[r["id"]], moved_on = {"sum": sums[0], "at": time.time()}, True
            elif r["state"] == "different":
                new = [h.id for h, s in zip(two, sums) if s != old["sum"]]
                r["changed"], r["since"] = "both" if len(new) == 2 else new[0], old["at"]
        if moved_on:
            try:
                _store(two, known)
            except OSError:
                pass  # a full disk: asked again at the next look


def last_same(homes: list[Home], row: str) -> dict | None:
    return _load(pair(homes)).get(row)


def remember(homes: list[Home], db: Path, row: str) -> None:
    """After a copy: this version is on both sides now. Looked at, not assumed."""
    got, _ = _read(homes, db)
    r = next((r for r in got["rows"] if r["id"] == row), None)
    same = r and r["state"] == "same" and r["_sums"] and r["_sums"][0]
    _set(homes, row, {"sum": same, "at": time.time()} if same else None)


def forget(homes: list[Home], what: dict) -> None:
    """After an undo: what was known before that copy."""
    _set(homes, what["row"], what["before"])


def _set(homes: list[Home], row: str, value: dict | None) -> None:
    if not (two := pair(homes)):
        return
    with _lock:
        rows = {k: v for k, v in _load(two).items() if k != row}
        try:
            _store(two, {**rows, row: value} if value else rows)
        except OSError:
            pass  # the copy itself is done; without this the page only says "different"


# --- the page -----------------------------------------------------------------------------------

_kept: dict[str, tuple[Thing | None, Thing | None]] = {}  # row -> its two sides, real paths included. In memory only


def _read(homes: list[Home], db: Path) -> tuple[dict, list[dict]]:
    two = pair(homes)
    if not two:
        return {"rows": [], "problems": []}, []
    a, b = two
    inside = next((h for h in two if wsl.distro_of(h.root)), a)
    with fs.one_read(), wsl.noting() as seen:
        got = wsl.last_known(("sync", a.id, b.id), inside.root, lambda: _compare(a, b, db), {"rows": [], "problems": []})
    global _kept
    _kept = {r["id"]: r["_things"] for r in got["rows"]}  # in one step: another request may be looking
    _since(two, got["rows"])
    return got, wsl.notes(seen)


def build(homes: list[Home], db: Path) -> dict:
    got, stopped = _read(homes, db)
    two = pair(homes) or ()
    return {
        "generated_at": time.time(),
        "homes": [{"id": h.id, "label": h.label} for h in two],
        "left_out": [h.label for h in homes if two and h not in two],
        "stopped": stopped,
        "problems": got["problems"],
        "rows": [{k: v for k, v in r.items() if not k.startswith("_")} for r in got["rows"]],
    }


def _both(homes: list[Home], db: Path, row: str) -> tuple[tuple[Home, Home], tuple[Thing | None, Thing | None]]:
    """The two homes and what each has of a row. Raises when there is no such row, or a home is stopped."""
    if row not in _kept:
        _read(homes, db)
    if row not in _kept or not (two := pair(homes)):
        raise writes.NotFound("no such row")
    for h in two:
        wsl.check(h.root)
    return two, _kept[row]


def _parts(t: Thing | None) -> dict[str, Path]:
    """A thing's files by the name that both sides have in common: "" for the one file of anything but a skill."""
    return {(rel if t.kind == "skill" else ""): p for rel, p in t.files.items() if not _never_open(p)} if t else {}


def item(homes: list[Home], db: Path, row: str) -> dict:
    """What there is to read of a row: its files, or for a setting or hook its entry on each side, keys hidden."""
    two, things = _both(homes, db, row)
    first = things[0] or things[1]
    left, right = _parts(things[0]), _parts(things[1])
    files = [
        {
            "name": no_passwords(rel or (left.get(rel) or right[rel]).name),
            "homes": [h.id for h, side in zip(two, (left, right)) if rel in side],
            "same": rel in left and rel in right and _bytes(left[rel]) is not None and _bytes(left[rel]) == _bytes(right[rel]),
            "keys": bool(HOLDS_KEYS.search(rel or (left.get(rel) or right[rel]).name)),
        }
        for rel in sorted({*left, *right}, key=lambda rel: (rel != "SKILL.md", rel))
    ]
    shown = first.kind == "hook" or first.kind == "setting" and all(elsewhere.setting(t.name, t.value)[0] != "never" for t in things if t)
    entry = lambda t: {t.name: _sorted(t.value)} if t.kind == "setting" else {k: v for k, v in t.value.items() if k != "guard"}
    return {"files": files, "values": [{"home": h.id, "text": masked(entry(t))} for h, t in zip(two, things) if t] if shown else []}


def text(homes: list[Home], db: Path, row: str, home: str, name: str) -> dict:
    """One file of a row as text, keys hidden. `name` is only looked up among that row's own files, never opened as a path."""
    two, things = _both(homes, db, row)
    t = next((t for h, t in zip(two, things) if h.id == home), None)
    p = next((p for rel, p in _parts(t).items() if no_passwords(rel or p.name) == name), None)
    if p is None:
        raise writes.NotFound("no such file")
    if HOLDS_KEYS.search(name):
        raise writes.WriteRefused("This file can hold keys, so wellkept doesn't show it.", "keys")
    try:
        raw = fs.read_bytes(p, MAX_TEXT + 1)
    except wsl.Stopped:
        raise
    except OSError:
        raise writes.WriteRefused("This file can't be read. It may have moved: try Read again.", "unreadable") from None
    if len(raw) > MAX_TEXT:
        raise writes.WriteRefused("This file is too big to show here (over 256 KB).", "too-big")
    try:
        if b"\0" in raw:
            raise ValueError
        shown = raw.removeprefix(BOM).decode("utf-8")
    except ValueError:
        raise writes.WriteRefused("This isn't a text file, so there is nothing to read here.", "not-text") from None
    return {"text": _hide(t, name)(shown)}


def _hide(t: Thing, rel: str):
    """Scripts and data of a skill: also any long code. In text that would hide its commit ids too."""
    return redact if t.kind == "skill" and not rel.endswith(".md") else no_passwords


def compare(homes: list[Home], db: Path, row: str) -> dict:
    """The differences of one row, WSL's lines as "-" and Windows' as "+". Keys are hidden."""
    two, (x, y) = _both(homes, db, row)
    if not x or not y:
        return {"files": []}
    if x.kind == "setting":
        if elsewhere.setting(x.name, x.value)[0] == "never" or elsewhere.setting(y.name, y.value)[0] == "never":
            return {"files": []}
        return {
            "files": [{"name": "settings.json", "only": None, "hidden": False, "diff": masked_diff({x.name: _sorted(x.value)}, {y.name: _sorted(y.value)})}],
            "names": _names_apart(two, x.value, y.value),
        }
    left, right, out = _parts(x), _parts(y), []
    for rel in sorted({*left, *right}):
        p, q = left.get(rel), right.get(rel)
        if not p or not q:
            out.append({"name": no_passwords(rel), "only": two[0].id if p else two[1].id, "hidden": False, "diff": []})
        elif _bytes(p) != _bytes(q):
            hide = _hide(x, rel)
            lines = [] if HOLDS_KEYS.search(rel) else _diff(hide(_text(p)), hide(_text(q)))
            out.append({"name": no_passwords(rel or p.name), "only": None, "hidden": not lines and bool(_diff(_text(p), _text(q))), "diff": lines})
    return {"files": out}


def _names_apart(two: tuple[Home, Home], a: object, b: object) -> list[dict] | None:
    """For two lists of names or rules: what only one of them has. None: they hold something else."""

    def names(v: object) -> list[str] | None:
        got = [e.get("serverName") if isinstance(e, dict) and len(e) == 1 else e for e in v] if isinstance(v, list) else [None]
        return got if all(isinstance(n, str) for n in got) else None

    x, y = names(a), names(b)
    if x is None or y is None:
        return None
    return [{"home": h.id, "only": [redact(n) for n in dict.fromkeys(mine) if n not in other]} for h, mine, other in zip(two, (x, y), (y, x))]


def _sorted(v):
    """Groups by name: their order means nothing, and it would show as a difference. Lists stay."""
    if isinstance(v, dict):
        return {k: _sorted(v[k]) for k in sorted(v)}
    return [_sorted(x) for x in v] if isinstance(v, list) else v


def _diff(a: str, b: str) -> list[str]:
    lines = difflib.unified_diff(a.splitlines(), b.splitlines(), n=2, lineterm="")
    return list(lines)[2:]
