"""Usage explainer. Read-only, from the index's `usage` table (see parse/usage.py).

Shares are weighted by API price (prices.py), because raw tokens mislead: re-read cache is nearly all
of them and costs the least. Your plan's own limit isn't published, so nothing here is "tokens left".

The "why" is seven rules, no model calls. A reason shows on a chat only from MIN_SHARE of its usage.
Reasons overlap (a long chat is also what gets rebuilt), so they are never added up.
- long: LONG_REPLIES or more replies, each with over LONG_CONTEXT tokens of context. What it cost =
  reading that context again.
- rebuild: your pause (not a slow command, not a background job coming back) longer than the cache lasts (5 minutes or 1 hour, whichever the chat used) after
  which over half the context was written again. What it cost = writing instead of reading. Not when
  a compaction or another model explains it.
- subagents: SUBAGENTS or more, or over SUBAGENT_SHARE of the chat's usage. `strong` names the model
  most of it ran on, when that is one of the expensive ones.
- instructions: reading CLAUDE.md, its imports and the memory index before every answer. Claude Code
  records their text, not their tokens: LETTERS_PER_TOKEN is an estimate.
- switch: another model or speed while the chat was still ready, so all of it was written again.
- effort: what Claude wrote at high effort or above (thinking is part of that). Whether the work was
  easy can't be known. A helper's effort isn't counted.
- auto: turns you didn't start: background jobs and helpers reporting back, schedules.
The last four also count in the totals when they are small on every chat (SMALL_TOO).
"""

import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from wellkept import prices
from wellkept.features.sessions import _full, _read, _split_turn, _turn_groups, bound, outline_title
from wellkept.homes import big_drive

LONG_CONTEXT, LONG_REPLIES = 200_000, 20
SUBAGENTS, SUBAGENT_SHARE = 5, 0.25
MIN_SHARE = 0.05
NO_COMMAND = 60  # minutes: none runs that long in a turn, so it was waiting for your approval
MIN_CONTEXT = 20_000  # a smaller chat has little to rebuild
TOP_TURNS = 3
LETTERS_PER_TOKEN = 4
HIGH = ("high", "xhigh", "max")
STRONG = {"opus": "Opus", "fable": "Fable", "mythos": "Mythos"}
SMALL_TOO = ("instructions", "switch", "effort", "auto")

_COLS = (
    "u.id, u.sub, u.side, u.msg, u.ts, u.model, u.turn, u.input, u.read, u.w5, u.w1h, u.out, u.fast, u.compacted, u.copied, u.effort, u.rules, u.auto, u.after, "
    "s.id AS chat, s.home, s.cwd, s.title, s.first_prompt, s.session_id, s.ended"
)
_ROWS = (
    f"SELECT {_COLS} FROM usage u JOIN sessions s ON s.id = u.session "
    f"UNION ALL SELECT {_COLS} FROM usage u JOIN subagents a ON a.id = u.sub JOIN sessions s ON s.path = a.parent ORDER BY 1"
)


_NAMES = [c.split(" AS ")[-1].split(".")[-1] for c in _COLS.split(", ")]
_IN_ONE = "SELECT json_group_array(json_object(" + ", ".join(f"'{c}', {c}" for c in _NAMES) + f")) FROM ({_ROWS})"


def _rows(con: sqlite3.Connection) -> list[dict]:
    """Every reply, in one step. Row by row, SQLite lets another thread go first each time: with 9,000
    replies that took 33 s while chats were being read, and 0.3 s otherwise (measured 2026-12-28)."""
    return sorted(json.loads(next(iter(con.execute(_IN_ONE)))[0]), key=lambda r: r["id"])


def _cost(r: dict, **other) -> float:
    k = {c: r[c] for c in ("input", "read", "w5", "w1h", "out")} | other
    return prices.cost(r["model"], **k, fast=bool(r["fast"]), context=_context(r)) or 0.0


def _context(r: dict) -> int:
    return r["input"] + r["read"] + r["w5"] + r["w1h"]


def _minutes(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60


def _rebuilt(main: list[dict]) -> tuple[dict[int, float], set[int]]:
    """Replies that wrote the context again: after a pause (-> its minutes), or after a change of model
    or speed while the chat was still ready. Never both, and neither when a pause and a change came together."""
    out: dict[int, float] = {}
    switched: set[int] = set()
    lasts, prev = 60, None  # minutes
    for r in main:
        if prev is not None and not r["compacted"]:
            same = prices.base(r["model"]) == prices.base(prev["model"])
            had = _context(prev)
            gap = _minutes(prev["ts"], r["ts"])
            if had > MIN_CONTEXT and r["read"] < had / 2 < r["w5"] + r["w1h"]:
                if gap > lasts and same and (r["after"] == "you" or (r["after"] == "tool" and gap > NO_COMMAND)):
                    out[r["id"]] = gap
                elif gap <= lasts and not (same and r["fast"] == prev["fast"]):
                    switched.add(r["id"])
        if r["w5"] or r["w1h"]:
            lasts = 60 if r["w1h"] else 5
        prev = r
    return out, switched


def _again(r: dict) -> float:
    """What writing the context cost over reading it."""
    return _cost(r) - _cost(r, w5=0, w1h=0, read=r["read"] + r["w5"] + r["w1h"])


def _rules(r: dict) -> tuple[int, float]:
    """The instruction files in one reply: about how many tokens, and what they cost. They sit at the
    start of the context, so they were written only if most of the context was."""
    tokens = min(r["rules"] // LETTERS_PER_TOKEN, _context(r))
    only = {"input": 0, "read": 0, "w5": 0, "w1h": 0, "out": 0}
    written = r["w5"] + r["w1h"] > _context(r) / 2
    only["read" if not written else "w1h" if r["w1h"] else "w5"] = tokens
    return tokens, _cost(r, **only)


def _strong(models: Counter[str]) -> str | None:
    top = max(models, key=models.__getitem__, default="")
    return STRONG.get(top) if models[top] * 2 > models.total() else None


def _reasons(rows: list[dict], mine: list[dict], total: float) -> list[dict]:
    """rows: the whole chat; mine: its own replies in the period."""
    main = [r for r in mine if not r["side"]]
    long = [r for r in main if _context(r) > LONG_CONTEXT]
    pauses, switched = _rebuilt([r for r in rows if not r["side"]])
    rebuilt = [r for r in main if r["id"] in pauses]
    side = [r for r in mine if r["side"]]
    agents, side_cost = len({r["sub"] for r in side}), sum(map(_cost, side))
    found = []
    if len(long) >= LONG_REPLIES:
        found.append({"kind": "long", "count": len(long), "cost": sum(_cost(r) - _cost(r, read=0) for r in long)})
    if rebuilt:
        found.append({"kind": "rebuild", "count": len(rebuilt), "over_hour": sum(pauses[r["id"]] > 60 for r in rebuilt), "cost": sum(map(_again, rebuilt))})
    if agents >= SUBAGENTS or side_cost > SUBAGENT_SHARE * total:
        models: Counter[str] = Counter()
        for r in side:
            models[(prices.base(r["model"]).split("-") + ["", ""])[1]] += _cost(r)
        found.append({"kind": "subagents", "count": agents, "cost": side_cost, "models": models})
    rules = [_rules(r) for r in main]
    found.append({"kind": "instructions", "count": max((t for t, _ in rules), default=0), "cost": sum(c for _, c in rules)})
    changed = [r for r in main if r["id"] in switched]
    found.append({"kind": "switch", "count": len(changed), "cost": sum(map(_again, changed))})
    high = [r for r in main if r["effort"] in HIGH]
    found.append({"kind": "effort", "count": len(high), "cost": sum(_cost(r) - _cost(r, out=0) for r in high)})
    auto = [r for r in main if r["auto"]]
    found.append({"kind": "auto", "count": len({r["auto"] for r in auto}), "cost": sum(map(_cost, auto))})
    return sorted((f for f in found if f["cost"] > 0), key=lambda f: -f["cost"])


def _shown(why: list[dict], total: float) -> list[dict]:
    """The reasons worth naming on one chat."""
    return [{k: v for k, v in f.items() if k not in ("cost", "models")} | {"share": f["cost"] / total} | ({"strong": _strong(f["models"])} if "models" in f else {}) for f in why if f["cost"] >= MIN_SHARE * total]


def _totals(chats: list[tuple[list[dict], float]], everything: float) -> list[dict]:
    """The reasons of several chats together, as shares of everything. chats: (reasons, the chat's cost)."""
    out: dict[str, dict] = {}
    for why, total in chats:
        for f in why:
            if f["cost"] < MIN_SHARE * total and f["kind"] not in SMALL_TOO:
                continue
            r = out.setdefault(f["kind"], {"kind": f["kind"], "chats": 0, "count": 0, "over_hour": 0, "cost": 0.0, "models": Counter()})
            r["chats"] += 1
            r["count"] = max(r["count"], f["count"]) if f["kind"] == "instructions" else r["count"] + f["count"]
            r["over_hour"] += f.get("over_hour", 0)
            r["cost"] += f["cost"]
            r["models"] += f.get("models", Counter())
    ranked = sorted(out.values(), key=lambda r: -r["cost"])
    return [{**r, "share": r.pop("cost") / everything, "strong": _strong(r.pop("models"))} for r in ranked]


def _turns(con: sqlite3.Connection, chat: int, rows: list[dict], mine: list[dict], total: float) -> list[dict]:
    """The costliest turns. A subagent counts for the turn that ran when it started."""
    main = [r for r in rows if not r["side"]]
    first: dict[int, str] = {}
    for r in rows:
        if r["sub"] is not None:
            first[r["sub"]] = min(first.get(r["sub"], r["ts"]), r["ts"])
    started = {s: max((r["turn"] for r in main if r["ts"] <= ts), default=0) for s, ts in first.items()}
    by_turn: Counter[int] = Counter()
    for r in mine:
        by_turn[started[r["sub"]] if r["sub"] is not None else r["turn"]] += _cost(r)
    top = [(t, c) for t, c in by_turn.most_common(TOP_TURNS) if c]
    groups = _turn_groups(con, chat) if top else []
    prompts = {t: _split_turn(groups[t])[0] for t, _ in top if t < len(groups)}
    text = _full(con, [p["id"] for p in prompts.values() if p is not None])
    return [{"index": t, "share": c / total, "title": outline_title(text[p["id"]]["text"]) if (p := prompts.get(t)) is not None and p["id"] in text else ""} for t, c in top]


def _empty() -> dict:
    return {"homes": [], "starts": [], "replies": 0, "projects": [], "reasons": [], "unknown": [], "prices": {"date": prices.DATE, "source": prices.SOURCE}}


def _starts(chats: dict[int, list[dict]], counted: set[int]) -> list[dict]:
    """How full the chats of this period were at Claude's first reply, per home: the smallest and the largest.
    Everything is in it: Claude Code's own part, the user's setup, the project's files, the first message.
    A fork or a continued chat didn't start here."""
    sizes: dict[str, list[int]] = defaultdict(list)
    for rows in chats.values():
        first = next((r for r in rows if not r["side"]), None)
        if first and first["id"] in counted and not first["copied"] and not first["compacted"] and _context(first):
            sizes[first["home"]].append(_context(first))
    return [{"home": h, "low": min(n), "high": max(n), "chats": len(n)} for h, n in sorted(sizes.items())]


def summary(db: Path, home: str | None = None, since: str | None = None, until: str | None = None) -> dict:
    since, until = bound(since), bound(until, end=True)

    def run(con: sqlite3.Connection) -> dict:
        out = _empty()
        out["homes"] = [{"id": r[0], "label": r[1]} for r in con.execute("SELECT DISTINCT home, home_label FROM sessions WHERE home != 'claude-ai' ORDER BY home = 'windows', home")]
        chats: dict[int, list] = defaultdict(list)
        owner: dict[str, dict] = {}  # message id -> the one row that counts: the original if it's still there
        for r in _rows(con):
            chats[r["chat"]].append(r)
            if r["msg"] not in owner or (owner[r["msg"]]["copied"] and not r["copied"]):
                owner[r["msg"]] = r
        counted = {r["id"] for r in owner.values() if (not home or r["home"] == home) and (not since or r["ts"] >= since) and (not until or r["ts"] < until)}
        own = {c: mine for c, rows in chats.items() if (mine := [r for r in rows if r["id"] in counted])}
        unknown = {c: Counter(r["model"] or "not recorded" for r in mine if prices.cost(r["model"], 0, 0, 0, 0, 0, bool(r["fast"])) is None) for c, mine in own.items()}

        def named(cs) -> list[dict]:
            return [{"model": m, "replies": n} for m, n in sum((unknown[c] for c in cs), Counter()).most_common()]

        costs = {c: sum(map(_cost, mine)) for c, mine in own.items()}
        everything = sum(costs.values())

        def share(cost: float) -> float | None:
            return cost / everything if cost else None  # None: no price known for any of it

        projects: dict[tuple, dict] = {}
        whys: dict[int, list[dict]] = {}
        for c in sorted(own, key=lambda c: -costs[c]):
            rows, mine, s = chats[c], own[c], chats[c][0]
            why = _reasons(rows, mine, costs[c])
            whys[c] = why
            side = [r for r in mine if r["side"]]
            cwd = big_drive(s["cwd"])
            p = projects.setdefault((s["home"], cwd), {"home": s["home"], "cwd": cwd, "name": cwd.replace("\\", "/").rstrip("/").split("/")[-1] or cwd, "cost": 0.0, "chats": []})
            p["cost"] += costs[c]
            p["chats"].append({
                "id": c,
                "session": s["session_id"],  # stays the same when the chat is read again; the id doesn't
                "title": s["title"] or s["first_prompt"] or "Untitled chat",
                "share": share(costs[c]),
                "last": max(r["ts"] for r in mine),  # in the period
                "replies": len(mine),
                "subagents": len({r["sub"] for r in side}),
                "subagent_share": sum(map(_cost, side)) / costs[c] if costs[c] else 0,
                "reasons": _shown(why, costs[c]),
                "turns": _turns(con, c, rows, mine, everything) if costs[c] else [],
            })  # fmt: skip
        out["starts"] = _starts(chats, counted)
        out["replies"] = len(counted)
        out["projects"] = [{**p, "last": max(c["last"] for c in p["chats"]), "share": share(p.pop("cost")), "reasons": _totals([(whys[c["id"]], costs[c["id"]]) for c in p["chats"]], everything), "unknown": named(c["id"] for c in p["chats"])} for p in sorted(projects.values(), key=lambda p: -p["cost"])]
        out["reasons"] = _totals([(whys[c], costs[c]) for c in own], everything)
        out["unknown"] = named(own)
        return out

    return _read(db, run, _empty())
