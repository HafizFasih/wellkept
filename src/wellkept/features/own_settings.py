"""What the Settings page shows about wellkept itself. Only looks, and only in wellkept's own folder."""

import os
import sys
from pathlib import Path

from wellkept import __version__, own_sound, popup, prefs, runfile
from wellkept.homes import _is_wsl

PARTS = ("index", "archive", "claude-ai", "trash")


def held(root: Path) -> dict:
    """Bytes in wellkept's folder. A link counts as itself, not as what it leads to."""
    total, parts = 0, dict.fromkeys(PARTS, 0)
    for top, _, names in os.walk(root):
        inside = Path(top).relative_to(root).parts
        for n in names:
            try:
                size = os.lstat(os.path.join(top, n)).st_size
            except OSError:
                continue  # gone meanwhile
            total += size
            part = inside[0] if inside else "index" if n.startswith("index.db") else ""
            if part in parts:
                parts[part] += size
    return {"total": total, "parts": parts}


def system() -> str:
    return "WSL" if _is_wsl() else "Windows" if os.name == "nt" else "macOS" if sys.platform == "darwin" else "Linux"


def _popup(kind: str) -> dict:
    return {
        "on": prefs.get(f"popup_{kind}") == "on",
        "sound": prefs.get(f"sound_{kind}"),
        "yours": own_sound.path(kind).is_file(),
        "after": int(prefs.get(f"after_{kind}")) if kind in prefs.AFTER else None,  # minutes
    }


def build(windows_shows: bool) -> dict:
    return {
        "popups": popup.supported(),
        "windows": windows_shows,  # a wellkept on Windows shows them instead of us
        "popup": {kind: _popup(kind) for kind in prefs.KINDS},
        "version": __version__,
        "system": system(),
        "data": held(runfile.home()),
    }
