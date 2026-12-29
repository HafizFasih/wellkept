"""What hooks did: how often each guard stopped Claude, and how long each hook takes.

Reads only the chat index (parse/hooklog.py fills it). A hook is never started to time it: it could
change something. For one without a recorded time the page shows how long its program alone takes to
start, measured with an empty program."""

import os
import re
import shlex
import shutil
import sqlite3
import statistics
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from wellkept import wsl
from wellkept.features import inventory, retention
from wellkept.features.sessions import _read
from wellkept.homes import Home, _no_window, big_drive

EMPTY = {  # program -> (its name, arguments that do nothing and read no settings)
    "python3": ("Python", ["-I", "-c", ""]),
    "python": ("Python", ["-I", "-c", ""]),
    "node": ("Node", ["-e", ""]),
    "bash": ("Bash", ["--norc", "--noprofile", "-c", ":"]),
    "sh": ("the shell", ["-c", ":"]),
}
SLOW_MS = 500
LISTED = 100  # stops of one guard
NOT_ON_WINDOWS = ("bash", "sh")  # there `bash` can be the one that starts WSL


def build(homes: list[Home], db: Path, busy: bool = False) -> dict:
    """The hooks as the Inventory last listed them, with what the index knows of each. `busy`: chats are
    being read, so a start time measured now would be too high."""
    found = _read(db, _found, [])
    return {"blocks": _blocks(found, {h.id for h in homes}), "speeds": _speeds(found, {h.id: h for h in homes}, inventory.known(homes), busy)}


def _found(con: sqlite3.Connection) -> list[sqlite3.Row]:
    """Each call once, the original before its copies in forks."""
    rows = con.execute(
        "SELECT k.*, s.home, s.cwd, s.session_id, s.title, s.first_prompt FROM hooks k LEFT JOIN subagents b ON b.id = k.sub "
        "JOIN sessions s ON s.id = COALESCE(k.session, (SELECT id FROM sessions WHERE path = b.parent)) ORDER BY k.copied, k.id"
    )
    once = {}
    for r in rows:
        once.setdefault((r["home"], r["kind"], r["key"]), r)
    return list(once.values())


def _blocks(found: list[sqlite3.Row], homes: set[str]) -> list[dict]:
    """Per guard, and once for all other hooks: how many, and the newest `LISTED` with their chat."""
    by: dict[tuple, list] = {}
    for r in found:
        if r["kind"] == "block" and r["home"] in homes:
            by.setdefault((r["home"], r["script"]), []).append(r)
    out = []
    for (home, script), rows in by.items():
        rows.sort(key=lambda r: r["ts"], reverse=True)
        # session: not the index's own number, which changes when the chat is read again
        stops = [{"at": r["ts"], "session": r["session_id"], "title": r["title"] or r["first_prompt"] or "Untitled chat"} for r in rows[:LISTED]]
        out.append({"home": home, "script": script, "n": len(rows), "last": rows[0]["ts"], "session": rows[0]["session_id"], "all": stops})
    return out


def _speeds(found: list[sqlite3.Row], homes: dict[str, Home], items: list[dict], busy: bool) -> dict[str, dict]:
    runs: dict[tuple, list] = {}
    for r in found:
        if r["kind"] == "run":
            runs.setdefault((r["home"], r["event"], r["command"]), []).append(r)
    hooks: dict[tuple, list] = {}  # the same key -> the listed hooks it can mean
    for i in items:
        if i["kind"] == "hook" and i["home"] in homes and "guard" not in i["detail"]:  # guards: timed on their own page
            hooks.setdefault((i["home"], i["detail"]["event"], i["_command"]), []).append(i)
    starts = lru_cache(maxsize=None)(_counts_in)
    out = {}
    for key, same in hooks.items():
        h = homes[key[0]]
        for i in same:
            mine = [r for r in runs.get(key, []) if _takes(i["_matcher"], r["matched"]) and starts(h, i["scope"], i["project"], r["cwd"])]
            # Chats name a plugin's hook without the plugin, so two plugins can look like one.
            rivals = [o for o in same if i["_plugin"] and o["_plugin"] not in (None, i["_plugin"])]
            shared = any(_takes(o["_matcher"], r["matched"]) for o in rivals for r in mine)
            mine = [] if shared else mine
            ms = [r["ms"] for r in mine]
            name, start = (None, None) if ms else _program(h, i["_program"], busy)
            out[i["id"]] = {
                "ms": round(statistics.median(ms)) if ms else None, "runs": len(ms),
                "min": min(ms, default=None), "max": max(ms, default=None),
                "timeouts": sum(r["timed_out"] for r in mine), "every_run": key[1] == "Stop",
                "slow": slow(round(statistics.median(ms)) if ms else None, sum(r["timed_out"] for r in mine), i["_async"]),
                "shared": shared, "program": name, "start_ms": start,
            }  # fmt: skip
    return out


def slow(ms: int | None, timeouts: int, in_background: bool) -> str | None:
    """A badge, from times Claude Code recorded."""
    if in_background:
        return None  # Claude doesn't wait for it
    if timeouts:
        return f"Hit its time limit {'once' if timeouts == 1 else f'{timeouts} times'}, so Claude waited for nothing"
    return f"Slow: usually {ms} ms, and Claude waits for it each time" if ms is not None and ms >= SLOW_MS else None


def _takes(matcher, on: str | None) -> bool:
    """Claude Code's own rule (docs: hooks, "Matcher patterns"). `on` None: this event has no matcher."""
    if on is None or matcher in (None, "", "*"):
        return True
    if not isinstance(matcher, str):
        return False
    if re.fullmatch(r"[\w\- ,|]+", matcher, re.ASCII):
        return on in (m.strip() for m in re.split(r"[|,]", matcher))
    try:
        return re.search(matcher, on) is not None
    except re.error:
        return False


def _counts_in(h: Home, scope: str, project: str | None, cwd: str | None) -> bool:
    """Does this project's settings file count for a chat started in `cwd`? settings.json only in exactly
    that folder; settings.local.json also below it, where Claude Code reads the repo's own."""
    if project is None:
        return True
    a, b = (big_drive(p).replace("\\", "/").rstrip("/") for p in (cwd or "?", project))
    if a == b or scope != "local" or not a.startswith(b + "/"):
        return a == b
    try:
        return h.local(project) / ".claude" / "settings.local.json" in [f for _, f in retention.settings_files(h, cwd)]
    except OSError:  # its WSL is stopped
        return False


def _program(h: Home, command: str, busy: bool) -> tuple[str | None, int | None]:
    """(what starts this hook, ms for that alone). Only known names, and only on wellkept's own side."""
    try:
        first = next(iter(shlex.split(command)), "")
    except ValueError:
        first = ""
    if first not in EMPTY:
        return None, None
    here = h.windows == (os.name == "nt") and not wsl.distro_of(h.root)
    return EMPTY[first][0], start_ms(first) if here and not busy else None


@lru_cache
def start_ms(program: str) -> int | None:
    """Once per run of wellkept. The page calls it a lower limit, so the fastest of 5."""
    path = shutil.which(program)
    if not path or not os.path.isabs(path) or (os.name == "nt" and program in NOT_ON_WINDOWS):
        return None
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP") if k in os.environ}
    took = []
    for _ in range(5):
        began = time.perf_counter()
        try:
            r = subprocess.run([path, *EMPTY[program][1]], stdin=subprocess.DEVNULL, capture_output=True, timeout=5, env=env, **_no_window())
        except (OSError, subprocess.SubprocessError):
            return None
        if r.returncode != 0:  # e.g. Windows' stand-in for a Python that isn't installed
            return None
        took.append((time.perf_counter() - began) * 1000)
    return max(1, round(min(took)))
