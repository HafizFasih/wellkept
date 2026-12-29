"""Skills (SKILL.md folders), agents (*.md) and MCP server entries."""

from pathlib import Path
from urllib.parse import urlsplit

from wellkept import fs
from wellkept.parse import header
from wellkept.parse.common import NAMES, TOLD, badge, capped, item, missing, read_text, redact, safe_dir


SYNCED = "anthropic-skills:"  # reserved by Claude Code for skills from claude.ai
DESCRIBED = 1536  # letters: Claude Code cuts description + when_to_use here


def listed(name: str, told: int = 0) -> int:
    """Tokens of a line in the list each chat starts with: its name and its description. The rest is
    read only when Claude uses it. On 2026-12-28 these lines were as long as the recorded ones, 21 of 21."""
    return round(len(name) / NAMES + told / TOLD)


def _cost(name: str, fields: dict[str, str]) -> int | None:
    """None: Claude Code takes the first line of its text instead, so we don't know."""
    if typed(fields):
        return 0
    about = fields.get("description", "").strip()
    more = fields.get("when_to_use", "").strip()
    return listed(name, min(len(about) + (len(more) + 3 if more else 0), DESCRIBED)) if about else None


def typed(fields: dict[str, str]) -> bool:
    """Only you start it: Claude never hears of it."""
    return fields.get("disable-model-invocation", "").lower() not in ("", "false")


def full_name(scope: str, folder: str, plugin: str | None) -> str:
    """As the list has it."""
    return (SYNCED if scope == "claude.ai" else f"{plugin.split('@')[0]}:" if plugin else "") + folder


def skills(
    home,
    folder: Path,
    scope: str,
    project: str | None = None,
    plugin: str | None = None,
) -> list[dict]:
    found = [
        d
        for d in safe_dir(folder)
        if fs.is_dir(d) and not d.name.startswith(".") and not (d.name == "synced" and scope == "user")
    ]
    return fs.each(lambda d: skill(home, d, scope, project, plugin), found)


def synced_skills(home, folder: Path) -> list[dict]:
    """Skills synced from claude.ai live under skills/synced/<account ids>/. Never show those ids."""
    real = lambda d: fs.is_dir(d) and not d.name.startswith(".")
    found = [d for bucket in safe_dir(folder) if real(bucket) for d in safe_dir(bucket) if real(d)]
    return fs.each(lambda d: skill(home, d, "claude.ai"), found)


def skill(home, d: Path, scope: str, project=None, plugin=None) -> dict:
    md = d / "SKILL.md"
    text = read_text(md) if fs.is_file(md) else None
    fm = header.read(text or "")[0]
    it = item(
        home,
        "skill",
        scope,
        fm.get("name") or d.name,
        md,
        project,
        description=capped(fm.get("description") or "", 1024),  # Claude Code's own limit
        plugin=plugin,
        typed=typed(fm),
        tokens=_cost(full_name(scope, d.name, plugin), fm),
    )
    if scope == "claude.ai":
        it["source"] = f"~/.claude/skills/synced/…/{d.name}/SKILL.md"
    if text is None:
        badge(it, "SKILL.md missing")
    elif why := header.problem("skill", text):
        badge(it, why)
    return it


def agents(
    home,
    folder: Path,
    scope: str,
    project: str | None = None,
    plugin: str | None = None,
) -> list[dict]:
    found = [f for f in safe_dir(folder) if f.suffix == ".md" and fs.is_file(f)]
    out = fs.each(lambda f: agent(home, f, scope, project, plugin), found)
    names: dict[str, list[dict]] = {}
    for it in out:
        if it["_named"] and not it["badges"]:
            names.setdefault(it["name"], []).append(it)
    for same in names.values():
        for it in same if len(same) > 1 else []:
            other = next(o for o in same if o is not it)
            badge(it, f'Another agent here is also named "{redact(it["name"])}" ({Path(other["_path"]).name}): Claude Code loads only one of them')
    return out


def agent(home, f: Path, scope: str, project=None, plugin=None) -> dict:
    text = read_text(f) or ""
    fm, _, other = header.read(text)
    it = item(
        home,
        "agent",
        scope,
        fm.get("name") or f.stem,
        f,
        project,
        description=capped(fm.get("description") or "", 1024),
        tools=fm.get("tools") or other.get("tools"),
        model=fm.get("model"),
        plugin=plugin,
    )
    it["_named"] = bool(fm.get("name"))
    why = header.problem("agent", text, plugin is not None)
    # Without a name it is no agent, also when nothing is wrong: notes kept beside the agents.
    it["detail"]["skipped"] = bool(why) or not plugin and not it["_named"]
    it["detail"]["tokens"] = 0 if it["detail"]["skipped"] else _agent_cost(f"{plugin.split('@')[0]}:{it['name']}" if plugin else it["name"], {**other, **fm})
    return badge(it, why) if why else it


def _agent_cost(name: str, fields: dict[str, str]) -> int | None:
    """Tokens of an agent's line in the list each chat starts with: `- name: description (Tools: ...)`. The
    description is never cut (3,500 letters tried). The rest is read only by the agent itself."""
    about = fields.get("description", "").strip()
    without = fields.get("disallowedTools")
    tools = fields.get("tools") or (f"All tools except {without}" if without else "All tools")
    return listed(name, len(f": {about} (Tools: {tools})")) if about else None


def mcp_servers(
    home,
    servers: dict,
    source: Path | str,
    scope: str,
    project: str | None = None,
    plugin_root: Path | None = None,
    plugin: str | None = None,
) -> list[dict]:
    """One item per server. env/headers: names only (values can be API keys)."""
    out = []
    for name, cfg in (servers or {}).items():
        if not isinstance(cfg, dict):
            continue
        url = cfg.get("url")
        transport = cfg.get("type") or ("http" if url else "stdio")
        cmd = str(cfg.get("command") or "")
        it = item(
            home,
            "mcp",
            scope,
            name,
            source,
            project,
            transport=transport,
            command=redact(cmd) if cmd else None,
            args_count=len(cfg.get("args") or []),
            url=_origin(url)
            if url
            else None,  # scheme://host only: paths and queries can hold tokens
            env_names=sorted(cfg.get("env") or {})
            if isinstance(cfg.get("env"), dict)
            else [],
            header_names=sorted(cfg.get("headers") or {})
            if isinstance(cfg.get("headers"), dict)
            else [],
            plugin=plugin,
        )
        if cmd and ("/" in cmd or "\\" in cmd):
            if "CLAUDE_PLUGIN_ROOT" in cmd:
                p = (
                    Path(
                        str(plugin_root)
                        + cmd.split("}", 1)[-1].replace("$CLAUDE_PLUGIN_ROOT", "")
                    )
                    if plugin_root
                    else None
                )
            else:
                p = home.local(cmd)
            if p is not None and missing(p):
                badge(it, f"command not found: {redact(cmd)}")
        out.append(it)
    return out


def _origin(url: str) -> str:
    try:
        u = urlsplit(url)
        return f"{u.scheme}://{u.hostname}" + (f":{u.port}" if u.port else "")
    except ValueError:
        return "(invalid URL)"
