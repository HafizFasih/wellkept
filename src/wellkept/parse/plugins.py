"""Installed plugins: what each adds, plus a simple network-call hint (never "safe")."""

import contextlib
import re
from datetime import datetime
from pathlib import Path

from wellkept import fs, wsl
from wellkept.parse import agents_skills
from wellkept.parse.common import badge, item, read_json, read_text, safe_dir
from wellkept.parse.settings import hooks

SCRIPT_SUFFIXES = {
    ".sh",
    ".bash",
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".ps1",
    ".bat",
    ".cmd",
    ".json",
}
NETWORK = re.compile(
    r"\b(curl|wget|Invoke-WebRequest|Invoke-RestMethod|urllib|requests\.(get|post|put)|http\.client|axios|fetch\s*\(|net\.connect)\b|https?://",
)


def _updated(entries: list[dict]) -> int | None:
    """The last update of any of its installs."""
    out = []
    for e in entries:
        with contextlib.suppress(TypeError, ValueError):
            out.append(int(datetime.fromisoformat(e.get("lastUpdated")).timestamp()))
    return max(out, default=None)


def plugins(home, enabled: dict) -> list[dict]:
    """Plugin cards + the skills, agents, hooks and MCP servers they add."""
    path = home.config_dir / "plugins" / "installed_plugins.json"
    data, err = read_json(path)
    if err:
        return [badge(item(home, "settings", "user", path.name, path), err)]
    installed = (data or {}).get("plugins") if isinstance(data, dict) else None
    installed = installed if isinstance(installed, dict) else {}

    out = []
    for name, entries in installed.items():
        entries = [
            e
            for e in (entries if isinstance(entries, list) else [entries])
            if isinstance(e, dict)
        ]
        if not entries:
            continue
        e = entries[0]
        root = home.local(str(e.get("installPath") or ""))
        card = item(
            home,
            "plugin",
            "plugin",
            name,
            root,
            None,
            version=e.get("version"),
            installs=[
                {"scope": x.get("scope"), "project": x.get("projectPath")}
                for x in entries
            ],
            enabled=enabled.get(name),
        )
        card["changed"] = _updated(entries)
        try:
            there = fs.is_dir(root)
        except wsl.Stopped:  # a Windows plugin kept inside WSL
            out.append(card)
            continue
        if not there:
            out.append(badge(card, "install folder missing"))
            continue
        _, perr = read_json(root / ".claude-plugin" / "plugin.json")
        if perr:
            badge(card, f"plugin.json: {perr}")
        added = _contents(home, root, name)
        card["detail"]["adds"] = {k: [i["name"] for i in v] for k, v in added.items()}
        hits = _network_hint(root)
        card["detail"]["network"] = {
            "summary": f"network calls found in {len(hits)} file(s) by a simple scan"
            if hits
            else "none found by a simple scan",
            "files": hits,
        }
        out.append(card)
        for v in added.values():
            out.extend(v)

    for name, on in enabled.items():
        if on and name not in installed:
            out.append(
                badge(
                    item(
                        home,
                        "plugin",
                        "plugin",
                        name,
                        "settings.json enabledPlugins",
                        None,
                        enabled=True,
                    ),
                    "enabled in settings but not installed",
                )
            )
    return out


def _contents(home, root: Path, name: str) -> dict[str, list[dict]]:
    mcp_cfg, merr = read_json(root / ".mcp.json")
    hooks_cfg, herr = read_json(root / "hooks" / "hooks.json")
    added = {
        "skills": agents_skills.skills(home, root / "skills", "plugin", plugin=name),
        "agents": agents_skills.agents(home, root / "agents", "plugin", plugin=name),
        "commands": [
            item(home, "command", "plugin", f.stem, f, plugin=name)
            for f in safe_dir(root / "commands")
            if f.suffix == ".md"
        ],
        "hooks": hooks(
            home,
            (hooks_cfg or {}).get("hooks") if isinstance(hooks_cfg, dict) else None,
            root / "hooks" / "hooks.json",
            "plugin",
            None,
            plugin_root=root,
        ),
        "mcp": agents_skills.mcp_servers(
            home,
            (mcp_cfg or {}).get("mcpServers", mcp_cfg)
            if isinstance(mcp_cfg, dict)
            else {},
            root / ".mcp.json",
            "plugin",
            plugin_root=root,
            plugin=name,
        ),
    }
    for f, err in ((root / ".mcp.json", merr), (root / "hooks" / "hooks.json", herr)):
        if err:
            added.setdefault("settings", []).append(
                badge(item(home, "settings", "plugin", f.name, f), err)
            )
    for v in added["hooks"]:
        v["detail"]["plugin"] = name
    return added


def _network_hint(root: Path) -> list[str]:
    scripts = []

    def walk(folder: Path) -> None:
        for f in safe_dir(folder):
            if f.name == ".git":
                continue
            if fs.is_dir(f):
                if not fs.is_symlink(f):
                    walk(f)
            elif f.suffix in SCRIPT_SUFFIXES and f.name != "plugin.json" and fs.is_file(f):
                scripts.append(f)

    walk(root)
    scripts.sort()
    calls = fs.each(lambda f: bool(NETWORK.search(read_text(f, limit=500_000) or "")), scripts)
    return [f.relative_to(root).as_posix() for f, found in zip(scripts, calls) if found]
