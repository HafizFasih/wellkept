"""Version & behaviour watch. Read-only, from the index's `watch` table (see parse/transcript.py).

Rules, no model calls:
- A home's settings are judged by the values each **new chat starts with**. A value changed inside
  one chat (`/effort`, `/model`) or kept by a resumed chat is that chat's choice, not a change.
- A **change** is a switch in those starting values that holds: no newer chat goes back to the old
  value within a day. A one-off chat on another value (`claude --model ...`) is not a change. A chat
  started on an *older* Claude Code version (a terminal not yet restarted after an update, `/clear`
  there) never undoes a switch.
- `mixed_until`: chats started before the switch, or on an older version, that kept answering the
  old way, until when.
- A **mismatch** is a reply from a different model than the one asked for (full ids only, so an
  alias like "opus" is never judged).
- Updates are history, not warnings: they are normal. A change first seen right after one says so (`update`).
- A chat that a program started (`claude -p`, the Agent SDK) got its settings from that program, so it is no
  evidence, only for the version.
A missing value (an older Claude Code didn't record it) never counts as a change.
"""

import re
import sqlite3
from datetime import datetime
from pathlib import Path

from wellkept.features.sessions import _read

DAY = 24 * 3600  # a switch undone by a newer chat within a day didn't hold
WATCHED = {  # field -> label; the model that answered is judged only through mismatches
    "effort": "Effort",
    "requested_model": "Model asked for",
    "cache": "Prompt cache asked for",
    "advisor": "Advisor model",
}
EMPTY = {"starts": [], "changes": [], "updates": [], "hours": []}


def _secs(ts: str) -> float:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def _base(model: str) -> str:
    """claude-opus-5-5[1m] and claude-opus-5-5-20261101 are the same model as claude-opus-5-5."""
    return re.sub(r"-\d{8}$", "", re.sub(r"\[.*\]$", "", model))


def _chat(r: sqlite3.Row) -> dict:
    return {
        "id": r["chat"],
        "title": r["title"] or r["first_prompt"] or r["session_id"],
    }


def older(a: str | None, b: str | None) -> bool:
    """Version a is older than b (both like 2.1.353; anything else is never 'older')."""
    try:
        return tuple(map(int, a.split("."))) < tuple(map(int, b.split(".")))  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        return False


def newest(db: Path) -> str | None:
    """The newest Claude Code version any chat was made with."""
    rows = _read(db, lambda con: con.execute("SELECT DISTINCT version FROM watch WHERE version IS NOT NULL").fetchall(), [])
    best = None
    for (v,) in rows:
        if older(v, v + ".0") and (best is None or older(best, v)):  # the first test: it is a version at all
            best = v
    return best


def _update(runs: list[sqlite3.Row], field: str, old: str, new: str, since: str, before: str | None) -> str | None:
    """The version `new` was first seen on, also in an older chat opened again, if it is newer than `before`, the one
    new chats had until then. None when it was chosen inside a chat: that one had `old` on the same version first."""
    r = next((r for r in runs if r[field] == new and r["first"] > since), None)
    if r is None or not older(before, r["version"]):
        return None
    chosen = any(x["chat"] == r["chat"] and x["version"] == r["version"] and x[field] == old and x["first"] < r["first"] for x in runs)
    return None if chosen else r["version"]


def _changes(runs: list[sqlite3.Row], field: str) -> tuple[list[dict], str | None]:
    """(its changes, the value new chats start with now)"""
    starts: dict[int, dict] = {}  # chat -> its first reply, version and starting value
    for r in runs:  # ordered by time
        s = starts.setdefault(r["chat"], {"row": r, "at": r["first"], "version": r["version"], "value": None})
        if s["value"] is None and r[field] is not None:
            s["value"] = r[field]
    seq = sorted((s for s in starts.values() if s["value"] is not None), key=lambda s: s["at"])
    out, usual, seen, newest, last = [], None, set(), None, ""  # last: when a chat last started with the usual value
    for i, s in enumerate(seq):
        if older(s["version"], newest):  # a terminal not restarted since an update: no evidence
            continue
        before = newest
        if newest is None or older(newest, s["version"]):
            newest = s["version"]
        v = s["value"]
        if usual is None or v == usual:
            usual, last = v, s["at"]
            seen.add(v)
            continue
        t = _secs(s["at"])
        undone = any(o["value"] == usual and _secs(o["at"]) - t < DAY and not older(o["version"], s["version"]) for o in seq[i + 1 :])
        if undone:
            continue
        old = [
            r["last"]
            for r in runs
            if r[field] == usual and r["last"] > s["at"] and (starts[r["chat"]]["at"] < s["at"] or older(r["version"], s["version"]))
        ]
        r = s["row"]
        out.append({"home": r["home"], "home_label": r["home_label"], "field": field, "label": WATCHED[field], "kind": "back" if v in seen else "new", "from": usual, "to": v, "at": s["at"], "version": s["version"], "update": _update(runs, field, usual, v, last, before), "chat": _chat(r), "mixed_until": max(old) if old else None})
        seen.add(v)
        usual, last = v, s["at"]
    return out, usual


def _updates(runs: list[sqlite3.Row]) -> list[dict]:
    """Each newer version, where it was first seen. An older one is a terminal that wasn't restarted."""
    out, now = [], None
    for r in runs:
        if now is None or older(now, r["version"]):
            if now:
                out.append({"home": r["home"], "home_label": r["home_label"], "from": now, "to": r["version"], "at": r["first"]})
            now = r["version"] or now
    return out


def _mismatches(runs: list[sqlite3.Row]) -> list[dict]:
    seen: dict[tuple, dict] = {}
    for r in runs:
        asked, got = r["requested_model"], r["model"]
        if not (
            asked and got and asked.startswith("claude-") and got.startswith("claude-")
        ):
            continue
        if _base(asked) == _base(got):
            continue
        key = (_base(asked), got)
        if key not in seen:
            seen[key] = {
                "home": r["home"],
                "home_label": r["home_label"],
                "field": "model",
                "label": "Model that answered",
                "kind": "mismatch",
                "from": _base(asked),
                "to": got,
                "at": r["first"],
                "version": r["version"],
                "update": None,
                "chat": _chat(r),
                "mixed_until": None,
                "count": 0,
                "until": r["last"],
            }
        m = seen[key]
        m["count"] += r["n"]
        m["until"] = max(m["until"], r["last"])
    return list(seen.values())


def summary(db: Path, home: str | None = None) -> dict:
    def run(con: sqlite3.Connection) -> dict:
        where, args = ("WHERE s.home=?", [home]) if home else ("", [])
        rows = con.execute(
            "SELECT w.*, s.id AS chat, s.script, s.home, s.home_label, s.title, s.first_prompt, s.session_id "
            f"FROM watch w JOIN sessions s ON s.id = w.session {where} ORDER BY w.first, s.id",
            args,
        ).fetchall()
        by_home: dict[str, list] = {}
        for r in rows:
            by_home.setdefault(r["home"], []).append(r)
        starts, changes, updates = [], [], []
        for h, runs in by_home.items():
            typed = [r for r in runs if not r["script"]] or runs
            now = {}
            for f in WATCHED:
                found, now[f] = _changes(typed, f)
                changes += found
            changes += _mismatches(runs)
            new = _updates(runs)
            updates += new
            version = new[-1]["to"] if new else next((r["version"] for r in runs if r["version"]), None)
            starts.append({"home": h, "home_label": runs[-1]["home_label"], "version": version, **now})
        hours = con.execute(
            "SELECT s.home, s.home_label, substr(w.first, 1, 13) AS hour, w.version, w.requested_model, w.model, w.effort, "
            f"w.cache, w.advisor, SUM(w.n) AS n FROM watch w JOIN sessions s ON s.id = w.session {where} "
            "GROUP BY s.home, hour, w.version, w.requested_model, w.model, w.effort, w.cache, w.advisor ORDER BY hour",
            args,
        ).fetchall()
        return {
            "starts": sorted(starts, key=lambda c: c["home"] != "wsl"),
            "changes": sorted(changes, key=lambda c: c["at"], reverse=True),
            "updates": sorted(updates, key=lambda u: u["at"], reverse=True),
            "hours": [dict(r) for r in hours],
        }

    return _read(db, run, {k: [] for k in EMPTY})
