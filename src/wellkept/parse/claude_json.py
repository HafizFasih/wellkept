"""~/.claude.json through a key allowlist.

The file also holds oauthAccount and other account data. This module is the only
reader: it keeps `mcpServers` (user level) and `projects.<path>.mcpServers`, and
the full object never leaves the function and is never logged.
"""

import json
from pathlib import Path

from wellkept import fs
from wellkept.homes import big_drive
from wellkept.parse.common import read_text


def read_mcp(path: Path) -> tuple[dict, dict[str, dict], str | None]:
    """(user mcpServers, {project path: mcpServers}, error). Projects without servers map to {}."""
    if not fs.is_file(path):
        return {}, {}, None
    text = read_text(path, limit=50_000_000, keep=False)
    try:
        raw = json.loads(text or "")
    except json.JSONDecodeError as e:
        return {}, {}, f"broken JSON (line {e.lineno}, column {e.colno})"
    if not isinstance(raw, dict):
        return {}, {}, "unexpected shape"
    user = raw.get("mcpServers") if isinstance(raw.get("mcpServers"), dict) else {}
    projects = {}
    for p, v in (
        (raw.get("projects") or {}).items()
        if isinstance(raw.get("projects"), dict)
        else []
    ):
        servers = v.get("mcpServers") if isinstance(v, dict) else None
        projects[p] = servers if isinstance(servers, dict) else {}
    del raw, text
    return user, _one_per_folder(projects), None


def _one_per_folder(projects: dict[str, dict]) -> dict[str, dict]:
    """Claude Code can record one Windows folder twice, as C:/x and c:/x. Keep C:/x."""
    out = dict(projects)
    for p in projects:
        big = big_drive(p)
        if p != big and big in out:
            out[big] = {**out.pop(p), **out[big]}
    return out
