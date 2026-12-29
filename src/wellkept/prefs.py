"""wellkept's own settings, in ~/.wellkept/settings.json. Nothing of Claude Code's."""

import json
import os
import threading
from pathlib import Path

from wellkept import own_sound, runfile
from wellkept.writes import WriteRefused, atomic_write

SOUNDS = ("knock", "doorbell", "chime", "bell", "drop", "low", "windows", "yours", "off")
KINDS = {  # each popup: is it on, and its sound, until you choose otherwise
    "approval": ("on", "knock"),  # a chat needs your approval
    "answer": ("on", "doorbell"),  # a chat asks you a question
    "still": ("off", "knock"),  # it still waits
    "finished": ("off", "chime"),  # a long turn is over
    "error": ("off", "low"),  # an error or a usage limit ended a turn
    "compact": ("on", "knock"),  # a chat will be compacted soon
    "pinned": ("off", "knock"),  # Claude Code will delete a pinned chat soon
    "guard": ("off", "low"),  # a guard stopped working
}
AFTER = {"still": ("10", "5", "15", "30"), "finished": ("5", "0", "1", "2", "10", "30")}  # minutes


def _first(default: str, choices: tuple[str, ...]) -> tuple[str, ...]:
    return (default, *(c for c in choices if c != default))


CHOICES = {  # the first is the default
    **{f"popup_{k}": _first(on, ("on", "off")) for k, (on, _) in KINDS.items()},
    **{f"sound_{k}": _first(sound, SOUNDS) for k, (_, sound) in KINDS.items()},
    **{f"after_{k}": minutes for k, minutes in AFTER.items()},
    "updates": ("off", "on"),  # ask pypi.org for a new wellkept (updates.py)
}
_lock = threading.Lock()


def path() -> Path:
    return runfile.home() / "settings.json"


def _saved() -> dict | None:
    """None: the file exists but can't be used (so it must not be overwritten)."""
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def get(name: str) -> str:
    value = (_saved() or {}).get(name)
    return value if value in CHOICES[name] else CHOICES[name][0]


def save(**changes: str | None) -> None:
    """None takes a setting out."""
    with _lock:
        data = _saved()
        if data is None:
            raise WriteRefused(f"wellkept can't read its own {path().name}, so it won't overwrite it.")
        runfile.home().mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(path(), (json.dumps({k: v for k, v in {**data, **changes}.items() if v is not None or k not in changes}, indent=2) + "\n").encode())
        os.chmod(path(), 0o600)


def migrate() -> None:
    """Until 2026-12-28 there was one sound for all popups, and one switch for approval and questions."""
    data = _saved() or {}
    old = {k: data[k] for k in ("popup_sound", "popup_waiting") if k in data}
    if not old:
        return
    new = {}
    if old.get("popup_waiting") == "off":
        new |= {"popup_approval": "off", "popup_answer": "off"}
    if old.get("popup_sound") in SOUNDS:
        new |= {f"sound_{k}": old["popup_sound"] for k in ("approval", "answer", "compact")}
    file = own_sound.path("yours")
    if file.is_file():
        for k in ("approval", "answer", "compact"):
            own_sound.write(k, file.read_bytes())
    save(**{**new, **{k: v for k, v in data.items() if k in new}, **dict.fromkeys(old)})
    file.unlink(missing_ok=True)
