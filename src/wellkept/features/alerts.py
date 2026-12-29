"""Two popups about things that go wrong slowly: Claude Code will delete a pinned chat soon, and a guard
stopped working. They say what the Retention page and Guards say, by the same rules.

Each is told once. What was told is kept in ~/.wellkept/told.json, so a restart doesn't repeat it, and
forgotten when it is over, so the next time it is told again."""

import json
import os
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path, PureWindowsPath

from wellkept import prefs, runfile
from wellkept.features import retention as rules
from wellkept.writes import atomic_write

EVERY = 900  # seconds between looks; one takes about a second for each page
AGAIN = 10  # seconds until the second look, before anything new is told
TRIES = 3  # then it counts as told: perhaps the popup comes and only its sound fails
KINDS = ("pinned", "guard")
EXAMPLES = {  # as in live.py
    "pinned": ("Fix the login page", "This pinned chat will be deleted in 3 days · Example"),
    "guard": ("Block reading .env files", "This guard stopped working: script missing · Example"),
}


def path() -> Path:
    return runfile.home() / "told.json"


class Alerts:
    def __init__(
        self,
        tell: Callable[[str, str, str, str], bool | None],  # True: shown, False: it failed, None: not ours to show
        retention: Callable[[], dict],
        guards: Callable[[], dict],
        pause: Callable[[float], object],  # True: wellkept is being stopped
        now: Callable[[], float] = time.time,
    ) -> None:
        self.tell, self.retention, self.guards, self.pause, self.now = tell, retention, guards, pause, now
        self._lock = threading.Lock()  # one look at a time
        self._failed = dict.fromkeys(KINDS, 0)  # popups in a row that could not be shown

    def look(self) -> None:
        with self._lock:
            for kind, find in (("pinned", self._pinned), ("guard", self._guards)):
                try:
                    if prefs.get(f"popup_{kind}") == "on":
                        self._one(kind, find)
                    elif _read()[kind]:
                        _save(kind, {})  # nobody looks now, so what was told may be over when it is switched on
                except Exception:
                    traceback.print_exc()  # goes to ~/.wellkept/log.txt

    def _one(self, kind: str, find: Callable[[], tuple]) -> None:
        before = _read()[kind]
        wrong, unsure, several = find()
        if first := {x["id"] for x in wrong} - before.keys():
            # One look can be wrong: a guard is just being made, a file is half written, WSL is shutting down.
            if self.pause(AGAIN):
                return
            wrong, unsure, several = find()
            wrong = [x for x in wrong if x["id"] in first or x["id"] in before]
        if new := [x for x in wrong if x["id"] not in before]:
            title, text = several(new) if len(new) > 1 else (new[0]["title"], new[0]["text"])
            shown = self.tell(kind, title, text, new[0]["home_label"] if len(new) == 1 else "wellkept")
            if shown is None:
                return
            self._failed[kind] = 0 if shown else self._failed[kind] + 1
            if 0 < self._failed[kind] < TRIES:
                return
            self._failed[kind] = 0
        after = {i: h for i, h in before.items() if unsure(i, h)} | {x["id"]: x["home"] for x in wrong}
        if after != before:
            _save(kind, after)

    def _pinned(self) -> tuple[list[dict], Callable[[str, str], bool], Callable]:
        got, now = self.retention(), self.now()
        wrong = [
            {**c, "title": c["title"] or "A pinned chat", "text": f"This pinned chat {_when(c['expires'] - now)}"}
            for c in got["chats"] if c["pinned"] and rules.lost_soon(c, now)
        ]  # fmt: skip
        projects = [{**s, "id": f"{s['home']}|{s['project']}|{s['file']}"} for s in got["shorteners"]]
        for s in projects:
            if s["pinned"]:
                many = "a pinned chat" if s["pinned"] == 1 else f"{s['pinned']} pinned chats"
                wrong.append({**s, "title": PureWindowsPath(s["project"]).name or s["project"], "text": f"Starting Claude Code in this project will delete {many}"})

        def several(new: list[dict]) -> tuple[str, str]:
            if any("expires" not in x for x in new):
                return "Pinned chats", "Some will be deleted soon. See Retention"
            return f"{len(new)} pinned chats", f"Will be deleted soon, the first {_in(min(x['expires'] for x in new) - now)}. See Retention"

        return wrong, _unsure({x["id"]: None for x in got["chats"] + projects}, got["homes"], got["stopped"]), several

    def _guards(self) -> tuple[list[dict], Callable[[str, str], bool], Callable]:
        got = self.guards()
        wrong = [{**g, "title": g["name"], "text": f"This guard stopped working: {g['problem']}"} for g in got["guards"] if g["state"] in ("broken", "off")]
        several = lambda new: (f"{len(new)} guards", "They stopped working. See Guards in the Inventory")  # noqa: E731
        return wrong, _unsure({g["id"]: g["state"] for g in got["guards"]}, got["places"], got["stopped"]), several


def _unsure(seen: dict[str, str | None], homes: list[dict], stopped: list) -> Callable[[str, str], bool]:
    """Can't this look say whether it is over? Then what was told stays."""
    there = {h["home"] for h in homes}
    return lambda i, home: seen[i] == "unknown" if i in seen else bool(stopped) or home not in there


def _save(kind: str, told: dict[str, str]) -> None:
    runfile.home().mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_write(path(), (json.dumps({**_read(), kind: told}, indent=2) + "\n").encode())
    os.chmod(path(), 0o600)


def _read() -> dict[str, dict[str, str]]:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    data = data if isinstance(data, dict) else {}
    return {k: data[k] if isinstance(data.get(k), dict) else {} for k in KINDS}


def _in(seconds: float) -> str:
    days = int(seconds // rules.DAY)
    return "any time now" if seconds <= 0 else "within a day" if days < 1 else f"in {days} day{'' if days == 1 else 's'}"


def _when(seconds: float) -> str:
    return "can be deleted any time now" if seconds <= 0 else f"will be deleted {_in(seconds)}"
