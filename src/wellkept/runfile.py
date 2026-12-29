"""~/.wellkept/run.json: pid, port and token of the running server (owner-only)."""

import json
import os
import time
from pathlib import Path


def home() -> Path:
    """wellkept's data folder. WELLKEPT_HOME overrides it (used by tests)."""
    return Path(os.environ.get("WELLKEPT_HOME") or Path.home() / ".wellkept")


def path() -> Path:
    return home() / "run.json"


def write(data: dict) -> None:
    d = home()
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    tmp = d / "run.json.tmp"
    # Create with 600 from the start so the token is never world-readable, even briefly.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path())


def _patient(look):
    """Windows refuses while another program (`stop` itself, a virus scanner) has the file open, for a moment."""
    for _ in range(20):
        try:
            return look()
        except PermissionError:
            time.sleep(0.1)
    return look()


def read() -> dict | None:
    try:
        return json.loads(_patient(lambda: path().read_text(encoding="utf-8")))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def process(folder: Path) -> tuple[int, str] | None:
    """Pid and start time of the server that another install's folder names. Never its token. None: not sure."""
    try:
        got = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        pid, start = got["pid"], got["started"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return (pid, start) if type(pid) is int and isinstance(start, str) and start else None


def remove() -> None:
    _patient(lambda: path().unlink(missing_ok=True))
