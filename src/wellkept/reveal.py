"""Open the system file manager with one file selected ("Show in folder").

Only ever called with a path the server found itself (a memory note looked up by id); the
client never sends a path. Nothing is waited on: the file manager runs on its own.
"""

import os
import subprocess
import sys
from pathlib import Path

from wellkept import writes, wsl
from wellkept.homes import _is_wsl

QUIET = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}


def launch(path: Path) -> str:
    """Show `path` in Explorer (WSL, Windows), Finder (macOS) or the default file manager."""
    wsl.check(path)
    try:
        return _launch(path)
    except (OSError, subprocess.SubprocessError) as e:  # e.g. WSL can't start Windows programs just now
        raise writes.WriteRefused("Couldn't open the folder: the file manager didn't start.", "no-file-manager") from e


def _launch(path: Path) -> str:
    if _is_wsl():
        # Explorer needs a Windows path: \\wsl.localhost\... for WSL files, C:\... for /mnt/c.
        win = subprocess.run(["wslpath", "-w", str(path)], capture_output=True, text=True, check=True).stdout.strip()
        subprocess.Popen(["explorer.exe", f"/select,{win}"], cwd="/mnt/c", **QUIET)
        return "explorer"
    if os.name == "nt":
        subprocess.Popen(["explorer.exe", f"/select,{path}"], **QUIET)
        return "explorer"
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)], **QUIET)
        return "finder"
    subprocess.Popen(["xdg-open", str(path.parent)], **QUIET)
    return "xdg-open"
