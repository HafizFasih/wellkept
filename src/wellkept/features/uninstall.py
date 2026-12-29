"""What wellkept put outside its own folder, and what is in that folder. The dialogue is wellkept/uninstall.py.

Only what wellkept can prove is its own is offered:
- a guard: its script says so, byte for byte, and its settings entry is the one wellkept writes;
- a switch in a settings file: a save in wellkept's trash keeps the file from before and a hash of the file after
  it. Doing the change again on the first must give the second. The newest such save decides;
- notes in a repo and git's ignore line: the record of that move or save.
What you edited, copied with Sync, saved, forked or restored is your own content and is never offered.

Everything is taken out by the feature that put it there, with its checks, backup and Undo."""

import contextlib
import copy
import os
import re
import shutil
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from wellkept import guard_script, popup, popup_sender, runfile, writes, wsl
from wellkept.features import archive, claude_ai, global_edit, guards, memory_place, permissions, pins, repo_memory, retention, settings_edit
from wellkept.features.mcp import _deny, _denied, _list
from wellkept.features.memory_delete import Running
from wellkept.homes import Home
from wellkept.parse.common import strict_json

STORE = writes.ConfirmStore()


@dataclass
class Thing:
    title: str
    where: str
    places: list[str]
    effect: str  # what happens if it goes
    diff: Callable[[], list[str]]
    remove: Callable[[], object]
    yes: str = "[r]emove"
    warnings: list[str] = field(default_factory=list)
    script: str | None = None  # a guard's: git's ignore line may only be there for it
    exclude: Path | None = None  # the ignore line goes along with this one
    notes: Path | None = None  # the settings file that sends Claude to these notes


@dataclass
class Found:
    things: list[Thing]
    notes: list[str]  # left alone, and why


def stopped(distro: str) -> str:
    return f"{distro} is stopped, so wellkept didn't look there. Start it and run this again."


def find(homes: list[Home], running: Running) -> Found:
    out = Found([], [])
    awake = []
    for h in homes:
        try:
            wsl.check(h.root)
            awake.append(h)
        except wsl.Stopped as e:
            out.notes.append(stopped(e.distro))
    for h in awake:
        try:
            _guards(h, homes, out)
        except wsl.Stopped as e:  # it was running a moment ago
            out.notes.append(stopped(e.distro))
    _switches(awake, out)
    _notes(awake, running, out)
    _popup(out)
    out.notes = list(dict.fromkeys(out.notes))
    return out


def _same(path: Path) -> object:
    """One file, whatever it is called: a project can be known by a link too, or on Windows in other capitals."""
    try:
        wsl.check(path)
        at = path.stat()
    except OSError:
        return str(path)
    return (at.st_dev, at.st_ino) if at.st_ino else str(path)


def _why(e: Exception) -> str:
    return str(e) if isinstance(e, (writes.WriteRefused, wsl.Stopped, wsl.Failed)) else type(e).__name__


# ---- guards


def _guards(h: Home, homes: list[Home], out: Found) -> None:
    seen = set()
    for g in guards._guards(h, test=False):
        name, file = g["_name"], g["file"]
        if (key := (name, file and _same(Path(g["_settings"])))) in seen:
            continue
        seen.add(key)
        if file is None and g["state"] == "unknown":
            out.notes.append(f"{h.label}: the guard {name}: {g['problem']}. Start it and run this again.")
            continue
        try:
            raw = guards.file_of(h, {"guard": name}).read_bytes()
        except FileNotFoundError:
            raw = None
        except (OSError, writes.WriteRefused) as e:
            out.notes.append(f"{h.label}: the guard {name} can't be read ({_why(e)}).")
            continue
        about = guard_script.read(raw) if raw is not None else None
        if raw is not None and not (about and about["whole"]):
            out.notes.append(f"{h.label}: the script of the guard {name} was changed. Remove it by hand, or under Guards.")
        elif file and g["_entry"] is None:
            out.notes.append(f"{h.label}: {file} isn't valid JSON, so the guard {name} in it can't be taken out. Fix the file first.")
        elif file and g["_entry"] != guards._entry(h, name, guards._shell(h) or "") and not guards.is_off(h, name, g["_entry"]):
            out.notes.append(f"{h.label}: the settings entry of the guard {name} was changed. Remove it by hand, or under Guards.")
        else:
            out.things.append(_guard(h, homes, g, raw is not None))


def _guard(h: Home, homes: list[Home], g: dict, there: bool) -> Thing:
    script, file = h.display(h.config_dir / "hooks" / g["_name"]), g["file"]

    def ask() -> dict:
        return guards.remove_preview([h], g["id"], STORE)

    return Thing(
        f"Guard: {g['name']}", f"{h.label}, {g['project'] or 'all projects'}", ([script] if there else []) + ([f"{file}   1 hook entry"] if file else []),
        "it's turned off now, so it stops nothing." if g["state"] == "paused" else "it no longer stops Claude. It works without wellkept, so you can keep it.",
        lambda: [ln for f in ask()["files"] for ln in f["diff"]] + ([f"-{script}"] if there else []),
        lambda: global_edit.apply(homes, STORE, ask()["confirm_id"]), script=g["_name"],
    )  # fmt: skip


# ---- switches in settings files


@dataclass(frozen=True)
class Kind:
    title: str
    place: str
    effect: str
    names: Callable[[dict], list[str]]
    put: Callable[[dict, str], None]
    back: Callable[[dict, str, dict], None]  # (settings now, name, settings before wellkept's change)


def _plugins_off(d: dict) -> list[str]:
    plugins = d.get("enabledPlugins")
    return [k for k, v in plugins.items() if v is False] if isinstance(plugins, dict) else []


def _plugin_off(d: dict, name: str) -> None:
    d["enabledPlugins"][name] = False


def _plugin_back(d: dict, name: str, before: dict) -> None:
    was = before["enabledPlugins"]
    if name in was:
        d["enabledPlugins"][name] = was[name]
    else:
        del d["enabledPlugins"][name]


def _rules(d: dict) -> dict:
    return d.setdefault("permissions", {})


def _unblock(d: dict, name: str, before: dict) -> None:
    _list(_rules(d), "deny", "permissions.deny", name, add=False)
    if not d["permissions"]:
        del d["permissions"]


KINDS = (
    Kind("MCP server turned off", "1 entry in deniedMcpServers", "new chats load this server again.", _denied,
         lambda d, n: _list(d, "deniedMcpServers", "deniedMcpServers", {"serverName": n}, add=True),
         lambda d, n, _: _list(d, "deniedMcpServers", "deniedMcpServers", {"serverName": n}, add=False)),
    Kind("MCP tool blocked", "1 deny rule", "Claude can use this tool again.", lambda d: [r for r in _deny(d) if r.startswith("mcp__")],
         lambda d, n: _list(_rules(d), "deny", "permissions.deny", n, add=True), _unblock),
    Kind("MCP server of a project turned off for you", "1 entry in disabledMcpjsonServers", "new chats in this project load it again.",
         lambda d: [x for x in d["disabledMcpjsonServers"] if isinstance(x, str)] if isinstance(d.get("disabledMcpjsonServers"), list) else [],
         lambda d, n: _list(d, "disabledMcpjsonServers", "disabledMcpjsonServers", n, add=True),
         lambda d, n, _: _list(d, "disabledMcpjsonServers", "disabledMcpjsonServers", n, add=False)),
    Kind("Plugin turned off", "1 entry in enabledPlugins", "new chats load this plugin again.", _plugins_off, _plugin_off, _plugin_back),
)  # fmt: skip


def _records() -> Iterator[tuple[Path, dict]]:
    """wellkept's saves, oldest first."""
    found = [(d, m) for d in writes.trash_root().glob("*") if isinstance(m := writes.read_manifest(d), dict)]
    yield from sorted(found, key=lambda x: (writes.made_at(x[1]), x[0].name))


def _parse(raw: bytes) -> dict | None:
    try:
        data = strict_json(raw.decode("utf-8-sig")) if raw else {}
    except (UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _made(raw: bytes, before: dict, change: Callable[[dict], None], written: str) -> bool:
    """Does this change, saved the way settings_edit saves it, give exactly the file that was written?"""
    new = copy.deepcopy(before)
    try:
        change(new)
    except (writes.WriteRefused, KeyError, TypeError, AttributeError):
        return False
    return new != before and any(writes.sha(global_edit.to_disk(settings_edit._dump(new, a), raw)) == written for a in (False, True))


def _proven(now: dict[Path, dict]) -> dict:
    """{(file, kind, name): settings before} for the switches that are on record as ours."""
    ours, known = {}, {_same(p): p for p in now}
    for d, m in _records():
        if m.get("kind") != global_edit.KIND or m.get("state") != "saved" or "sync" in m or not isinstance(m.get("files"), list):
            continue
        for i, f in enumerate(m["files"]):
            ref = f.get("ref") if isinstance(f.get("ref"), dict) else {}
            path = known.get(_same(Path(ref["settings"]))) if ref.get("settings") else None
            if path is None or "ours" in f or not f.get("written"):
                continue
            try:
                raw = (d / global_edit._backup_name(i)).read_bytes() if f.get("existed") else b""
            except OSError:
                continue
            if (before := _parse(raw)) is None:
                continue
            for k in KINDS:
                for name in {*k.names(now[path]), *k.names(before)}:
                    if _made(raw, before, lambda new: k.put(new, name), f["written"]):
                        ours[path, k, name] = before
                    elif name in k.names(before) and _turned_back(raw, before, k, name, f["written"]):
                        ours.pop((path, k, name), None)
    return ours


def _turned_back(raw: bytes, before: dict, k: Kind, name: str, written: str) -> bool:
    on = {"enabledPlugins": {name: True}}  # wellkept's "on" for a plugin
    return _made(raw, before, lambda new: k.back(new, name, on), written)


def _settings_files(homes: list[Home], notes: list[str]) -> dict[Path, tuple[Home, str | None]]:
    out: dict[object, tuple[Path, Home, str | None]] = {}
    for h in homes:
        try:
            wsl.check(h.root)
            for p in [None, *guards._projects(h)]:
                path = guards._settings(h, p)
                out.setdefault(_same(path), (path, h, p))
        except wsl.Stopped as e:
            notes.append(stopped(e.distro))
    return {path: (h, p) for path, h, p in out.values()}


def _switches(homes: list[Home], out: Found) -> None:
    where, now = _settings_files(homes, out.notes), {}
    for path, (h, _) in where.items():
        try:
            wsl.check(path)
            raw = path.read_bytes()
        except (OSError, wsl.Stopped):
            continue
        if (data := _parse(raw)) is None:
            out.notes.append(f"{h.label}: {h.display(path)} isn't valid JSON now, so wellkept leaves it alone.")
        else:
            now[path] = data
            off = data.get(permissions.OFF)
            if n := sum(len(v) for v in off.values() if isinstance(v, list)) if isinstance(off, dict) else 0:
                out.notes.append(f"{h.label}: {n} permission rule{'s' * (n > 1)} you turned off {'stay' if n > 1 else 'stays'} in {h.display(path)}, under \"{permissions.OFF}\", and {'do' if n > 1 else 'does'} nothing there. To change that, turn {'them' if n > 1 else 'it'} on or remove {'them' if n > 1 else 'it'} under Permissions first.")
    ours = _proven(now)
    for path, data in now.items():
        h, project = where[path]
        mine = [(k, n) for k in KINDS for n in k.names(data) if (path, k, n) in ours]
        for k, name in mine:
            out.things.append(_switch(homes, h, project, path, k, name, ours[path, k, name]))
        if others := [n for n in _denied(data) if (path, KINDS[0], n) not in ours]:
            out.notes.append(
                f"{h.label}: MCP servers turned off: {', '.join(others)}. This wellkept has no record of doing that. "
                "If you did it with wellkept on the other side (WSL or Windows), run `wellkept uninstall` there."
            )


def _switch(homes: list[Home], h: Home, project: str | None, path: Path, k: Kind, name: str, before: dict) -> Thing:
    def change(data: dict) -> dict:
        new = copy.deepcopy(data)
        if name in k.names(new):
            k.back(new, name, before)
        return new

    def plan() -> tuple[dict, dict]:
        return settings_edit.plan_change(homes, h.id, path, change, STORE)

    def remove() -> None:
        new, item = plan()
        if set(new["warnings"]) - set(warnings):
            raise writes.WriteRefused(f"{' '.join(new['warnings'])} That is new since the question, so run this again.", "changed")
        global_edit.save(homes, {"files": [item], "title": f"Uninstall: {k.title}: {name}"})

    try:
        warnings = plan()[0]["warnings"]
    except (OSError, writes.WriteRefused):
        warnings = []  # taking it out will say why
    return Thing(f"{k.title}: {name}", f"{h.label}, {project}" if project else h.label, [f"{h.display(path)}   {k.place}"], k.effect, lambda: plan()[0]["diff"], remove, warnings=warnings)


# ---- notes in a repo


def _notes(homes: list[Home], running: Running, out: Found) -> None:
    known = set()
    for d, m in _records():
        h = next((h for h in homes if h.id == m.get("home")), None)
        if m.get("kind") != repo_memory.KIND or m.get("state") not in ("moved", "moving") or h is None:
            continue
        path = Path(m["settings"])
        with contextlib.suppress(OSError, wsl.Stopped):
            wsl.check(path)
            if (_parse(path.read_bytes()) or {}).get(memory_place.KEY) != m["value"]:
                continue
            known.add(_same(path))
            try:
                p = repo_memory.undo_preview(homes, STORE, d.name, running)
            except (writes.WriteRefused, writes.NotFound) as e:
                out.notes.append(f"{h.label}: the notes of {m['name']} are kept in its repo, and wellkept can't bring them back now: {e}")
                continue
            codes = [w["code"] for w in p["warnings"]]

            def back(uid: str = d.name, codes: list[str] = codes) -> None:
                again = repo_memory.undo_preview(homes, STORE, uid, running)
                repo_memory.undo_apply(homes, STORE, again["confirm_id"], codes)  # a new warning is refused

            out.things.append(Thing(
                f"Notes kept in the repo: {m['name']}", f"{h.label}, {m['project']}",
                [f"{h.display(path)}   {memory_place.KEY}", *([".git/info/exclude   1 line, if nothing else needs it"] if m["exclude"] else [])],
                "the notes move out of the repo, back to Claude's own folder. Without wellkept, Claude keeps reading them in the repo.",
                lambda p=p: p["diff"] + [f"-{repo_memory.TO}/", "+the notes in Claude's own folder"], back, yes="[b]ring the notes back",
                warnings=[w["text"] for w in p["warnings"]], exclude=Path(m["exclude"]) if m["exclude"] else None, notes=path,
            ))  # fmt: skip
    for path, (h, project) in _settings_files(homes, out.notes).items():
        with contextlib.suppress(OSError, wsl.Stopped):
            wsl.check(path)
            value = (_parse(path.read_bytes()) or {}).get(memory_place.KEY)
            if project and _same(path) not in known and isinstance(value, str) and value.replace("\\", "/").endswith("/" + repo_memory.TO):
                out.notes.append(f"{h.label}: {project} keeps its notes in the repo, but this wellkept has no record of moving them.")


# ---- git's ignore line


def ignore_lines(homes: list[Home], picked: list[Thing]) -> list[Thing]:
    """The lines wellkept added that nothing needs any more, once what was picked is gone."""
    gone, along = {t.script for t in picked if t.script}, {_same(t.exclude) for t in picked if t.exclude}
    back = {_same(t.notes) for t in picked if t.notes}
    out: dict[object, Thing] = {}
    for _, m in _records():
        refs = []
        if m.get("kind") == global_edit.KIND and m.get("state") == "saved":
            refs = [(f["ref"]["home"], f["ref"]["exclude"]) for f in m.get("files") or [] if "line" in (f.get("ours") or {})]
        elif m.get("kind") == repo_memory.KIND and m.get("state") in ("moved", "moving") and m.get("exclude"):
            refs = [(m["home"], m["project"])]
        for home, project in refs:
            h = next((h for h in homes if h.id == home), None)
            with contextlib.suppress(OSError, wsl.Stopped, writes.NotFound):
                path = guards.file_of(h, {"exclude": project}) if h else None
                if path is None or (key := _same(path)) in out or key in along:
                    continue
                if guards.IGNORE.encode() in [ln.strip() for ln in path.read_bytes().splitlines()] and not _needed(h, project, gone, back):
                    out[key] = _line(homes, h, project, path)
    return list(out.values())


def _needed(h: Home, project: str, gone: set[str], back: set[object]) -> bool:
    root = retention._repo_root(h.local(project))
    for p in guards._projects(h):
        path = guards._settings(h, p)
        if root and h.local(p).is_relative_to(root) and path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            if (memory_place.KEY in text and _same(path) not in back) or set(re.findall(rf"(?<=/hooks/){guards.NAME.pattern}", text)) - gone:
                return True
    return False


def _line(homes: list[Home], h: Home, project: str, path: Path) -> Thing:
    def remove() -> None:
        old = global_edit._read(path)
        item = global_edit._item({"exclude": project, "home": h.id}, global_edit.basis_of(old), guards.without_ours({"line": guards.IGNORE}, old, None))
        global_edit.save(homes, {"files": [item], "title": "Uninstall: git ignore line"})

    return Thing(
        f"Git ignore line: {project.replace(chr(92), '/').rstrip('/').rpartition('/')[2]}", f"{h.label}, {project}", [f"{h.display(path)}   1 line"],
        f"git shows {guards.LOCAL} in this repo as a new file again, if it is there.", lambda: ["-" + guards.IGNORE], remove,
    )  # fmt: skip


def empty_files(homes: list[Home]) -> list[str]:
    """Last: settings files that wellkept made and that hold nothing any more go too. Returns their names."""
    made: set[object] = set()
    for _, m in _records():
        if m.get("kind") == global_edit.KIND and isinstance(m.get("files"), list):
            made |= {_same(Path(f["ref"]["settings"])) for f in m["files"] if "settings" in (f.get("ref") or {}) and f.get("existed") is False}
        elif m.get("kind") == repo_memory.KIND and m.get("settings_before") is None and m.get("settings"):
            made.add(_same(Path(m["settings"])))
    gone = []
    for path, (h, _) in _settings_files(homes, []).items():
        if _same(path) in made:
            with contextlib.suppress(OSError, wsl.Stopped):
                wsl.check(path)
                raw = path.read_bytes()
                if raw and _parse(raw) == {}:
                    item = {**global_edit._item({"settings": str(path), "home": h.id}, global_edit.basis_of(raw), b""), "new": None}
                    global_edit.save(homes, {"files": [item], "title": "Uninstall: empty settings file"})
                    gone.append(h.display(path))
    return gone


# ---- the popup's sender


def _popup(out: Found) -> None:
    now = popup_sender._ask("read") if popup.supported() else None
    if popup.supported() and now is None:
        out.notes.append("Windows didn't answer, so wellkept can't say whether popups come from its own name.")
    if not now:
        return
    if now["state"] == "other":
        out.notes.append(str(popup_sender._foreign()))
        return
    keys = ([popup.key()] if now["key"] else []) + now["made"]
    places = [popup_sender._shown(k) for k in keys] + now["logos"]
    if places:
        effect = 'a wellkept on the other side (WSL or Windows) shows its popups as "Windows PowerShell" again.'
        out.things.append(Thing("Popup name and logo", "Windows", places, effect, lambda: ["-" + p for p in [*places, *now["has"]]], popup_sender.remove_traces))


# ---- wellkept's own folder

OWN = re.compile(r"archive|claude-ai|forks|sounds|trash|index\.db(-shm|-wal|-journal)?|log\.txt|(pins|settings|sync|told|run)\.json|run\.json\.tmp|popup-logo-[0-9a-f]{8}\.png(\.\d+\.tmp)?")


@dataclass
class Folder:
    path: Path
    ours: list[str]
    others: list[str]
    lines: list[str]
    problem: str | None = None


def _n(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _size(p: Path) -> int:
    total = 0
    for top, _, names in os.walk(p) if p.is_dir() and not p.is_symlink() else [(str(p.parent), [], [p.name])]:
        for n in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(top, n)).st_size
    return total


def _mb(n: int) -> str:
    return f"{n / 1e6:,.0f} MB" if n >= 1e6 else f"{max(1, round(n / 1e3)):,} KB"


def _only_copies(homes: list[Home], chats: list[dict | None]) -> list[str]:
    """For copies of chats, by their pins: which ones are the last."""
    gone = unsure = 0
    for pin in chats:
        h = next((h for h in homes if pin and h.id == pin.get("home")), None)
        try:
            if h is None:
                unsure += 1
            else:
                wsl.check(h.root)
                gone += pins.is_gone(h, pin)
        except OSError:
            unsure += 1
    out = []
    if gone:
        out.append(f"   {gone} {'is' if gone == 1 else 'are'} gone from Claude Code: THE ONLY COPY")
    if unsure:
        out.append(f"   {unsure} couldn't be checked, and may be the only copy")
    return out


def _kept(homes: list[Home]) -> list[str]:
    by_folder = {pins.archive_dir(cid).name: (cid, p) for cid, p in (pins.read() or {}).items()}
    names = [d.name for d in (runfile.home() / "archive").glob("*") if d.is_dir()]
    kept = [by_folder.get(n, (None, None)) for n in names]
    whole = [pin if cid and archive.manifest(cid) is not None else None for cid, pin in kept]
    # "Stop keeping" moves the copy to the trash, and that can be the last one too.
    left = {m.get("chat"): m.get("pin") for d, m in _records() if m.get("kind") == "archive" and (d / "archive").is_dir()}
    trashed = [pin if isinstance(pin, dict) else None for cid, pin in left.items() if cid not in {c for c, _ in kept}]
    deleted = sum(m.get("kind") == claude_ai.DELETED for _, m in _records())
    return ([f"{_n(deleted, 'chat')} you deleted, still in the trash: THE ONLY COPY"] if deleted else []) + ([_n(len(names), "kept chat"), *_only_copies(homes, whole)] if names else []) + (
        [f"{_n(len(trashed), 'chat')} you stopped keeping, still in the trash", *_only_copies(homes, trashed)] if trashed else []
    )


def folder(homes: list[Home]) -> Folder:
    top = runfile.home()
    if not top.is_dir():
        return Folder(top, [], [], [])
    if top.is_symlink():
        return Folder(top, [], [], [], "It is a link to another folder, so wellkept won't empty it.")
    if Path.home().is_relative_to(top):
        return Folder(top, [], [], [], "It holds your home folder, so wellkept won't empty it.")
    names = sorted(p.name for p in top.iterdir())
    ours = [n for n in names if OWN.fullmatch(n)]
    has = lambda n, pattern="*": len(list((top / n).glob(pattern))) if n in ours else 0
    lines = _kept(homes)
    if n := has("trash"):
        lines.append(f"{_n(n, 'trash item')}: your backups, and every Undo")
    if n := has("claude-ai", "*.json"):
        lines.append(f"{_n(n, 'claude.ai chat')} you imported")
    if n := len(pins.read() or {}):
        lines.append(_n(n, "pin"))
    if n := has("sounds"):
        lines.append(_n(n, "own popup sound"))
    if any(n.startswith("index.db") for n in ours):
        lines.append(f"the search index, {_mb(sum(_size(top / n) for n in ours if n.startswith('index.db')))}: can be made again")
    if set(ours) & {"settings.json", "sync.json", "forks", "log.txt"}:
        lines.append("settings, the list of forks, what Sync copied, and the log")
    return Folder(top, ours, [n for n in names if n not in ours], lines)


def delete_folder(homes: list[Home]) -> list[str]:
    """Only names wellkept uses. Links are removed, never followed. Returns what couldn't be deleted."""
    f, failed = folder(homes), []
    for name in f.ours:
        p = f.path / name
        try:
            if p.is_symlink() or not p.is_dir():
                p.unlink()
                continue
            for top, dirs, names in os.walk(p):  # a kept file can be read-only
                for x in [top, *(os.path.join(top, n) for n in names)]:
                    if not os.path.islink(x):
                        os.chmod(x, 0o700)
            shutil.rmtree(p)
        except OSError as e:
            failed.append(f"{name} ({e.strerror or type(e).__name__})")
    if f.ours and not failed:
        with contextlib.suppress(OSError):  # something that isn't ours is still in it
            f.path.rmdir()
    return failed
