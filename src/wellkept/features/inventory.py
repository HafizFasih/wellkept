"""The live inventory, read-only, for every home."""

import re
import time
from pathlib import Path

from wellkept import fs, writes, wsl
from wellkept.homes import DRIVE, Home, big_drive
from wellkept.features import agent_switch, memory_place, permissions, sessions, skill_switch, watch
from wellkept.parse import agents_skills, instructions, memory, plugins, settings, settings_check
from wellkept.parse.claude_json import read_mcp
from wellkept.parse.settings_check import LIST
from wellkept.parse.common import badge, is_folder, item, read_json, safe_dir, read_text

KINDS = [
    "mcp",
    "skill",
    "plugin",
    "hook",
    "agent",
    "instructions",
    "memory",
    "settings",
    "command",
    "permission",
    "start",
]


# The last full read, real paths included: only to find where an item is (find). In memory, never on disk.
_kept: dict[tuple[Home, ...], list[dict]] = {}


def build(homes: list[Home], keep_paths: bool = False, newest: str | None = None) -> dict:
    """`newest`: the newest Claude Code seen in the chats, to say when the list of settings may be older."""
    with fs.one_read():
        with wsl.noting() as seen:
            out = _build(homes)
        out["stopped"] = wsl.notes(seen)
    _kept.clear()  # one set of homes per run
    _kept[tuple(homes)] = out["items"]
    if keep_paths:
        return out
    # Real paths and positions stay on the server.
    return {**out, "items": [_dated({k: v for k, v in i.items() if not k.startswith("_")}, newest) for i in out["items"]]}


def _dated(i: dict, newest: str | None) -> dict:
    if not i["detail"].get("notes") or not watch.older(LIST["version"], newest):
        return i
    late = f" You already use {newest}, so this list may be out of date."
    return {**i, "detail": {**i["detail"], "notes": [n + late for n in i["detail"]["notes"]]}}


def _build(homes: list[Home]) -> dict:
    # A project opened in a home folder (e.g. C:\Users\user) has the *user* config as its
    # .claude/, so project-level scans must skip every home's config folder.
    config_dirs = {_real(h.config_dir) for h in homes}
    items, home_info = [], []
    for h in homes:
        nothing = [], _info(h)
        home_items, info = wsl.last_known(("inventory", h.id), h.root, lambda: _home(h, config_dirs), nothing)
        items += home_items
        home_info.append(info)
    return {
        "generated_at": time.time(),
        "homes": home_info,
        "items": items,
        "summary": {
            h.id: {
                "counts": {
                    k: sum(1 for i in items if i["home"] == h.id and i["kind"] == k)
                    for k in KINDS
                },
                "badges": sum(len(i["badges"]) for i in items if i["home"] == h.id),
            }
            for h in homes
        },
    }


TEXT_KINDS = {"skill", "agent", "command", "instructions"}
DATED = TEXT_KINDS | {"settings"}  # one file each


def _changed(i: dict) -> int | None:
    path = Path(i["_path"]) if i.get("_path") else None
    if path and i["kind"] in DATED:
        return fs.mtime(path)
    if path and i["kind"] == "memory":  # its newest note
        return max((t for f in safe_dir(path) if f.suffix == ".md" and f.name != "MEMORY.md" and (t := fs.mtime(f))), default=None)
    return i["changed"]


def _finish(i: dict) -> dict:
    """What the page may offer for an item."""
    i["changed"] = _changed(i)
    i["can_reveal"] = _showable(i.get("_path")) is not None  # "Show in folder" only then
    i["can_read"] = _readable(i) is not None  # and the file's text only then
    i["edit_note"] = _read_only_reason(i)
    i["can_edit"] = i["can_read"] and i["edit_note"] is None
    i["can_delete"] = i["can_edit"] and i["kind"] in ("skill", "agent", "command")  # to wellkept's trash
    i["actions"] = actions(i)  # small settings changes (measured)
    if i["kind"] == "mcp" and i["source"] == "~/.claude.json":  # never written: a command
        i["detail"]["remove_cmd"] = remove_command(i)
    return i


def _info(h: Home, exists: bool = True) -> dict:
    return {
        "id": h.id,
        "label": h.label,
        "config_dir": h.display(h.config_dir),
        "exists": exists,
        "custom_config_dir": h.config_dir != h.root / ".claude",
        "projects_total": 0,
        "empty_memory": 0,  # memory folders without a note: counted, not listed
        "gone": [],  # projects whose folder is no longer there, and what is left of them
    }


def _home(h: Home, config_dirs: set[Path]) -> tuple[list[dict], dict]:
    cfg = h.config_dir
    info = _info(h, fs.is_dir(cfg))
    if not info["exists"]:
        return [], info

    out: list[dict] = []
    # User scope: settings + hooks, CLAUDE.md, skills, agents, commands.
    user_settings, its = settings.settings_file(h, cfg / "settings.json", "user")
    out += its
    out += settings.settings_file(h, cfg / "settings.local.json", "user")[1]
    out += memory.instruction_file(h, cfg / "CLAUDE.md", "user")
    out += [i for f in instructions.rules(cfg / "rules") for i in memory.instruction_file(h, f, "user")]
    out += [start := _start(h, None)]
    _loaded(h, out, start)
    out += agents_skills.skills(h, cfg / "skills", "user")
    out += agents_skills.synced_skills(h, cfg / "skills" / "synced")
    out += agents_skills.agents(h, cfg / "agents", "user")
    out += [
        item(h, "command", "user", f.stem, f)
        for f in safe_dir(cfg / "commands")
        if f.suffix == ".md"
    ]

    # Plugins (cards + what they add).
    enabled = (user_settings or {}).get("enabledPlugins")
    for it in plugins.plugins(h, enabled if isinstance(enabled, dict) else {}):
        if it["kind"] == "plugin" and user_settings is not None:
            it["_settings"] = str(cfg / "settings.json")  # where Turn off / on writes
            it["detail"]["off"] = _plugin_off(h, it)
        if it["kind"] in ("skill", "agent"):
            _with_plugin(it, enabled)
        out.append(it)

    # ~/.claude.json: user + per-project ("local") MCP servers, via the allowlist.
    user_mcp, projects, err = read_mcp(h.claude_json)
    if err:
        out.append(
            badge(item(h, "settings", "user", ".claude.json", h.claude_json), err)
        )
    out += agents_skills.mcp_servers(h, user_mcp, "~/.claude.json", "user")

    # Project scope, for every project Claude Code knows about that still exists.
    info["projects_total"] = len(projects)

    def project(proj: str) -> tuple[list[dict], bool]:
        local = agents_skills.mcp_servers(h, projects[proj], "~/.claude.json", "local", project=proj)
        root = h.local(proj)

        def read() -> tuple[list[dict], bool]:
            if not is_folder(root):
                return [], True
            own_claude = _real(root / ".claude") not in config_dirs
            own = _project(h, proj, root, own_claude)
            skill_switch.mark(h, proj, own)
            agent_switch.mark(h, proj, own)
            found = skill_switch.levels(h, proj) if own_claude else []
            if any(over for scope, _, over in found if scope != "user"):
                overrides[proj] = found
            _loaded(h, own, start := _start(h, proj))
            if start["detail"]["own"]:
                own.append(start)
            return [_finish(i) for i in own], False

        # A Windows home can know a project inside WSL.
        own, gone = wsl.last_known(("project", h.id, proj), root, read, ([], False))
        for i in local if local and gone and sessions.folder_gone(h, proj) else []:
            i["detail"]["folder_gone"] = True
        return [_finish(i) for i in local] + own, gone

    overrides: dict[str, list] = {}  # projects that turn skills off or on themselves
    in_projects, gone = [], []
    for proj, (items, missing) in zip(projects, fs.each(project, projects)):
        in_projects += items
        gone += [proj] if missing else []
    info["gone"] = _left(h, projects, gone)

    # Auto-memory folders, named by the real project path when we know it.
    folders, info["empty_memory"] = memory.memory_folders(h, memory_place.places(h, projects))
    allowed = permissions.items(h, sorted(projects), config_dirs)
    skill_switch.mark(h, None, out)
    agent_switch.mark(h, None, out)
    for i in out:
        if "state" in i["detail"] and (others := skill_switch.differs(i, overrides)):
            i["detail"]["differs"] = sorted(others)
    fs.each(_finish, out + folders + allowed)
    return out + in_projects + folders + allowed, info


def _left(h: Home, projects: dict, gone: list[str]) -> list[dict]:
    """What Claude Code still keeps of projects whose folder is gone. One row per folder, however its drive is written."""
    dir_of = memory.project_dirs(h)
    taken = {memory.encode(p) for p in projects if p not in gone}  # /a/b and /a-b share one folder: it's the living one's
    out = {}
    for p in sorted(p for p in gone if sessions.folder_gone(h, p)):  # surely gone, not only out of reach
        path = big_drive(p).replace("\\", "/") if DRIVE.match(p) else p
        row = out.setdefault(path, {"project": big_drive(p), "chats": 0, "notes": 0, "servers": 0})
        row["servers"] += len(projects[p] or {})
        if memory.encode(p) not in taken:
            folder = dir_of(p)
            row["chats"] = sum(f.suffix == ".jsonl" for f in safe_dir(folder))
            row["notes"] = sum(f.suffix == ".md" and f.name != "MEMORY.md" for f in safe_dir(folder / "memory"))
    return list(out.values())


def _with_plugin(it: dict, enabled) -> None:
    """A plugin's skill or agent is on or off with its plugin. None: the user's settings don't say."""
    on = enabled.get(it["detail"]["plugin"]) if isinstance(enabled, dict) else None
    it["detail"]["plugin_on"] = on if isinstance(on, bool) else None
    if on is False:
        it["detail"]["tokens"] = 0


def _plugin_off(h: Home, it: dict) -> str | None:
    """Turned on, but in a settings file that doesn't count."""
    path = Path(it["_settings"])
    on = it["detail"].get("enabled") is True
    return settings_check.not_active(h.display(path)) if on and settings_check.is_off(*read_json(path, bom_ok=True)) else None


def _project(h: Home, proj: str, root: Path, own_claude: bool) -> list[dict]:
    out = []
    for f in ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"):
        out += memory.instruction_file(h, root / f, "project", proj)

    data, err = read_json(root / ".mcp.json")
    if err:
        out.append(
            badge(
                item(h, "settings", "project", ".mcp.json", root / ".mcp.json", proj),
                err,
            )
        )
    elif isinstance(data, dict):
        out += _project_mcp(h, proj, root, own_claude, data)

    if own_claude:
        dot = root / ".claude"
        out += memory.instruction_file(h, dot / "CLAUDE.md", "project", proj)
        out += [i for f in instructions.rules(dot / "rules") for i in memory.instruction_file(h, f, "project", proj)]
        out += settings.settings_file(h, dot / "settings.json", "project", proj)[1]
        out += settings.settings_file(h, dot / "settings.local.json", "local", proj)[1]
        out += agents_skills.skills(h, dot / "skills", "project", proj)
        out += agents_skills.agents(h, dot / "agents", "project", proj)
    return out


def _start(h: Home, proj: str | None) -> dict:
    """What Claude Code loads when started in a project (None: in any folder without files of its own)."""
    got = instructions.loads(h, proj)
    for f in got["ignored"]:  # the fix: this line, added to this instruction file through its normal save
        file, line = f.pop("_beside"), f.pop("line")
        # Not for a file above this folder (it counts for others, and the import would be left out here),
        # and not for a link (a save never writes through one).
        own = file and h.local(proj) in (file.parent, file.parent.parent if file.parent.name == ".claude" else None)
        can = own and _readable({"kind": "instructions", "_path": str(file)})
        f["fix"] = {"item": item(h, "instructions", "project", file.name, file, proj)["id"], "line": line} if can else None
        f["why"] = None if can or not f["because"] else "link" if own else "above"
    newest = max((t for f in got["files"] if (t := fs.mtime(f["_file"]))), default=None)
    for part in LISTED:
        got[part] = [_shown(f) for f in got[part]]
    root = h.local(proj) if proj else "every other folder"
    name = re.split(r"[\\/]", proj.rstrip("\\/"))[-1] if proj else "Projects with no own instructions" + (" (only your global file)" if got["files"] else "")
    it = item(h, "start", "project" if proj else "user", name, root, proj, **got)
    it["changed"] = newest
    if n := len(got["dropped"]):
        badge(it, f"""{n} import{'s' if n > 1 else ''} can be dropped: {"they're" if n > 1 else "it's"} outside this folder""", "warn")
    for f in got["ignored"]:
        last = lambda p: p.rsplit("/", 1)[-1]
        why = f"{last(f['because'])} is there and doesn't import it" if f["because"] else "your settings leave it out"
        badge(it, f"{last(f['path'])} isn't loaded: {why}", "warn")
    return it


def _loaded(h: Home, items: list[dict], start: dict) -> None:
    """Give instruction files the tokens they add to a new chat here, as "What loads" counts them (each file alone)."""
    d = start["detail"]
    tokens = {f["path"]: f["tokens"] for f in d["files"]}
    no, later = ({f["path"] for f in d[part]} for part in ("ignored", "later"))
    twin = lambda p: _real(p) in {_real(h.local(f)) for f in tokens}  # a link to a file that loads already
    for i in items:
        if i["kind"] != "instructions":
            continue
        at = i["source"]
        load = "yes" if at in tokens else "no" if at in no else "later" if at in later else "twin" if twin(Path(i["_path"])) else None
        i["detail"] |= {"load": load, "tokens": tokens.get(at, None if load is None else 0)}


LISTED = ("files", "dropped", "ignored", "later")


def _shown(f: dict) -> dict:
    return {k: v for k, v in f.items() if k != "_file"}


def _started(homes: list[Home], item_id: str) -> tuple[Home, str | None]:
    """The home and project behind a "start" item."""
    i = find(homes, item_id)
    if i is None or i["kind"] != "start":
        raise writes.NotFound("no such project")
    return next(h for h in homes if h.id == i["home"]), i["project"]


def below(homes: list[Home], item_id: str) -> dict:
    """Instruction files further down in a project, for its "start" item."""
    h, proj = _started(homes, item_id)
    with fs.one_read():
        got = instructions.below(h, proj) if proj else {"files": [], "whole": True}
    return {**got, "files": [_shown(f) for f in got["files"]]}


def listed_text(homes: list[Home], item_id: str, shown: str) -> str | None:
    """The text of a file that a "start" item lists, named as the page shows it. The name is only looked
    up in that list, never opened as a path. An import can point at anything, so the file must be
    Markdown like any other shown file, also behind a link."""
    h, proj = _started(homes, item_id)
    with fs.one_read():
        got = instructions.loads(h, proj)
        file = next((f["_file"] for part in LISTED for f in got[part] if f["path"] == shown), None)
        if file is None and proj:
            file = next((f["_file"] for f in instructions.below(h, proj)["files"] if f["path"] == shown), None)
        p = _readable({"kind": "instructions", "_path": str(_real(file))}) if file else None
        return read_text(p) if p else None


def _project_mcp(h: Home, proj: str, root: Path, own_claude: bool, data: dict) -> list[dict]:
    # "Turn off for me": the project's own settings.local.json (never the shared .mcp.json).
    local = root / ".claude" / "settings.local.json"
    ldata, error = read_json(local, bom_ok=True)
    ignored = settings_check.is_off(ldata, error)  # Claude Code starts the server all the same
    off = (ldata or {}).get("disabledMcpjsonServers") if isinstance(ldata, dict) else None
    off = off if isinstance(off, list) else []
    out = agents_skills.mcp_servers(h, data.get("mcpServers") or {}, root / ".mcp.json", "project", project=proj)
    for it in out:
        it["detail"]["off_for_me"] = it["name"] in off and not ignored
        if it["name"] in off and ignored:
            it["detail"]["off_ignored"] = settings_check.not_active(h.display(local))
        if not ignored and own_claude and is_folder(local.parent):  # offered only where the project has its .claude/
            it["_off_file"] = str(local)
    return out


def _real(p: Path) -> Path:
    try:
        return fs.resolve(p)
    except OSError:
        return p


def _is(i: dict, item_id: str) -> bool:
    return i["id"] == item_id or item_id in i["_old_ids"]


def find(homes: list[Home], item_id: str) -> dict | None:
    """One item as it is on disk now. The last full read only says where it is; its file is read again.
    Not known there, gone or moved: everything is read again."""
    known = next((i for i in _kept.get(tuple(homes), []) if _is(i, item_id)), None)
    if known and (now := again(homes, known)):
        return now
    found = next((i for i in build(homes, keep_paths=True)["items"] if _is(i, item_id)), None)
    if found:
        _awake(homes, found)  # build() also lists what it last knew of a stopped distro
    return found


def _awake(homes: list[Home], i: dict) -> None:
    wsl.check(next(h for h in homes if h.id == i["home"]).root)
    wsl.check(i.get("_path") or "")


def known(homes: list[Home]) -> list[dict]:
    """The items of the last full read (or of one now): check one with again() before relying on it."""
    return _kept.get(tuple(homes)) or build(homes, keep_paths=True)["items"]


def again(homes: list[Home], i: dict) -> dict | None:
    """Read one known item's own file(s) from disk. None: it isn't there any more."""
    _awake(homes, i)
    h = next(h for h in homes if h.id == i["home"])
    kind, scope, proj, plugin = i["kind"], i["scope"], i["project"], i["detail"].get("plugin")
    path = Path(i["_path"]) if i.get("_path") else None
    with fs.one_read():
        if kind in TEXT_KINDS and (path is None or not fs.is_file(path)):
            return None
        if kind == "skill":
            got = [agents_skills.skill(h, path.parent, scope, proj, plugin)]
            if scope == "plugin":
                data, _ = read_json(h.config_dir / "settings.json", bom_ok=True)
                _with_plugin(got[0], data.get("enabledPlugins") if isinstance(data, dict) else None)
            skill_switch.mark(h, proj, got)
            if "differs" in i["detail"]:  # what other projects say is only read with everything
                got[0]["detail"]["differs"] = i["detail"]["differs"]
        elif kind == "agent":
            got = [agents_skills.agent(h, path, scope, proj, plugin)]
            if scope == "plugin":
                data, _ = read_json(h.config_dir / "settings.json", bom_ok=True)
                _with_plugin(got[0], data.get("enabledPlugins") if isinstance(data, dict) else None)
            agent_switch.mark(h, proj, got)
        elif kind == "instructions":
            got = memory.instruction_file(h, path, scope, proj)
            _loaded(h, got, _start(h, proj))
        elif scope != "plugin" and (kind == "hook" or i["detail"].get("own_settings")):
            got = settings.settings_file(h, path, scope, proj)[1]
        elif kind == "mcp" and scope == "project":
            root = path.parent
            data, _ = read_json(path)
            own = _real(root / ".claude") not in {_real(x.config_dir) for x in homes}
            got = _project_mcp(h, proj, root, own, data) if isinstance(data, dict) else []
        else:  # shown or switched, never edited itself: only that it's there, and for a plugin whether it's on
            if path is not None and not i["badges"] and not fs.exists(path):
                return None
            now = {k: v for k, v in i.items()}
            if i.get("_settings"):
                data, _ = read_json(Path(i["_settings"]), bom_ok=True)
                enabled = data.get("enabledPlugins") if isinstance(data, dict) else None
                now["detail"] = {**i["detail"], "enabled": enabled.get(i["name"]) if isinstance(enabled, dict) else None}
                now["detail"]["off"] = _plugin_off(h, now)
            got = [now]
        now = next((x for x in got if x["id"] == i["id"]), None)
        return _finish(now) if now else None


def locate(homes: list[Home], item_id: str) -> Path | None:
    """The real file or folder behind an inventory item id, if it has one on disk."""
    i = find(homes, item_id)
    return _showable(i.get("_path")) if i else None


# Kinds whose file is plain instructions, safe to show whole. Settings, hooks, plugins and MCP
# servers are never shown raw: their files can hold API keys.
TEXT_LIMIT = 256_000


def text_of(homes: list[Home], item_id: str) -> str | None:
    """The whole text of an instruction-like item's .md file, by id only; None if not shown."""
    got = read_item(homes, item_id)
    return got[0] if got else None


def read_item(homes: list[Home], item_id: str) -> tuple[str, str] | None:
    """(text, sha of those same bytes): one read, so a save can't be based on a mix of versions."""
    i = find(homes, item_id)
    p = _readable(i) if i else None
    if p is None:
        return None
    try:
        wsl.check(p)
        raw = p.read_bytes()
        return raw.decode("utf-8"), writes.sha(raw)
    except (OSError, UnicodeDecodeError):
        return None


def actions(i: dict) -> list[str]:
    """The settings changes the page may offer for an item (settings_edit does them)."""
    if i["kind"] == "hook" and i.get("_loc") and i["scope"] != "plugin" and str(i.get("_path") or "").endswith((
        "settings.json",
        "settings.local.json",
    )):
        return [] if i["detail"].get("guard") else ["remove-hook"]  # a guard also has a script: removed under Guards
    if i["detail"].get("own_settings"):
        return [f"fix:{f['key']}" for f in i["detail"].get("fixes", [])]
    if i["kind"] == "plugin" and i.get("_settings") and i["detail"].get("enabled") in (True, False):
        return ["plugin-off" if i["detail"]["enabled"] else "plugin-on"]
    if i["kind"] == "mcp" and i["scope"] == "project" and i.get("_off_file"):
        return ["mcp-on" if i["detail"].get("off_for_me") else "mcp-off"]
    if i["kind"] == "permission":
        return permissions.actions(i)
    if i["kind"] == "agent":
        return agent_switch.actions(i)
    if i["kind"] == "skill":
        return skill_switch.actions(i)
    return []


def remove_command(i: dict) -> str:
    """Claude Code's own command to remove a server kept in ~/.claude.json (wellkept never writes it)."""
    q = lambda s: '"' + str(s).replace('"', '\\"') + '"'  # Windows paths keep their backslashes
    cmd = f"claude mcp remove {q(i['name'])} -s {i['scope']}"
    if i["scope"] != "local" or not i.get("project"):
        return cmd
    # It only finds the server from that very folder. Gone (moved, deleted)? An empty one there will do.
    at = q(i["project"])
    make = f"mkdir {'' if i['home'] == 'windows' else '-p '}{at} && " if i["detail"].get("folder_gone") else ""
    return f"{make}cd {at} && {cmd}"


def sha_of(homes: list[Home], item_id: str) -> str:
    """The hash of the item's file as it is now: the page sends it back when saving."""
    got = read_item(homes, item_id)
    return got[1] if got else ""


def editable(homes: list[Home], item_id: str) -> tuple[Path, Home]:
    """The file a save may write, for an editable item named by id. Raises NotFound for an
    unknown id or a kind wellkept never edits; WriteRefused (read-only) when it's someone else's."""
    i = find(homes, item_id)
    p = _readable(i) if i else None
    if p is None:
        raise writes.NotFound("no such item")
    if (why := _read_only_reason(i)) is not None:
        raise writes.WriteRefused(why, "read-only")
    return p, next(h for h in homes if h.id == i["home"])


def _read_only_reason(i: dict) -> str | None:
    """Why a shown file isn't edited here: someone else rewrites it, so an edit would vanish."""
    if i["kind"] == "memory":  # notes have one place where they are changed, with their line in MEMORY.md
        return "To edit or delete a note, open its own page."
    if i["kind"] not in TEXT_KINDS:
        return None
    if i["scope"] == "claude.ai":
        return "Synced from claude.ai: claude.ai replaces this file on its next sync, so edit it in claude.ai."
    if i["scope"] == "plugin" or (i.get("detail") or {}).get("plugin"):
        return "Comes with a plugin: the next plugin update replaces this file, so an edit here wouldn't last."
    return None


def _readable(i: dict) -> Path | None:
    p = _showable(i.get("_path"))
    if i["kind"] == "memory":  # a folder: the text is its MEMORY.md, the list Claude starts from
        p = _showable(str(p / "MEMORY.md")) if p else None
    elif i["kind"] not in TEXT_KINDS:
        return None
    if p is None or not fs.is_file(p) or p.suffix.lower() != ".md":
        return None
    try:
        raw = fs.read_bytes(p, TEXT_LIMIT + 1)
        if len(raw) > TEXT_LIMIT:
            return None
        raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return p


def _showable(path: str | None) -> Path | None:
    """The item's own file or folder, if it has one on disk (not a link)."""
    if not path:
        return None
    p = Path(path)
    try:
        return p if fs.exists(p) and not fs.is_symlink(p) else None
    except OSError:
        return None
