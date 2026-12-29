"""Session finder: search, filters, message context and the resume command. Read-only.

No file path ever leaves this module: sessions and messages are addressed by index ids.
"""

import json
import re
import sqlite3
import threading
import time
from contextvars import copy_context
from datetime import date, timedelta
from pathlib import Path

from wellkept import fs
from wellkept.homes import DRIVE, Home
from wellkept.parse.common import behind_link, safe_dir
from wellkept.parse.transcript import EMPTY, utc

IMPORTED = "claude-ai"  # claude.ai chats (features/claude_ai.py) live here, not in a home
HL = ("\x02", "\x03")  # highlight markers in snippets (never appear in chat text)
_WORD = re.compile(r"\w+", re.UNICODE)
_SESSION_COLS = (
    "s.id, s.home, s.home_label, s.home_windows, s.session_id, s.cwd, s.title, s.first_prompt, "
    "s.started, s.ended, s.branches, s.version_last, s.bad_lines, s.app"
)
# What you and Claude wrote, and the tools Claude used. Not in a search: it would count for every match.
_COUNTED = (
    _SESSION_COLS + ", (SELECT COUNT(*) FROM messages x WHERE x.session = s.id AND x.kind = 'text') AS said"
    ", (SELECT COUNT(*) FROM messages x WHERE x.session = s.id AND x.kind = 'tool' AND x.role = 'assistant') AS tools"
)


def _read(db: Path, fn, default):
    """Run fn(con) inside one read transaction, so every SELECT sees the same index state even
    while a reindex writes (WAL snapshot). An index that is missing, not built yet, or being
    rebuilt reads as `default`, never as an error."""
    if not Path(db).exists():
        return default
    con = sqlite3.connect(db, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("BEGIN")
        return fn(con)
    except sqlite3.OperationalError:
        return default
    finally:
        con.close()


def fts_query(q: str) -> str | None:
    """User words -> a safe FTS5 query: every word must match, the last one as a prefix."""
    words = _WORD.findall(q or "")[:12]
    if not words:
        return None
    return (
        " ".join(f'"{w}"' for w in words[:-1])
        + (" " if len(words) > 1 else "")
        + f'"{words[-1]}"*'
    )


_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _quote(text: str, windows: bool) -> str:
    """Single quotes in both shells: no $(...), $var, backtick or ; expansion inside."""
    if windows:  # PowerShell: '' is a literal '
        return "'" + text.replace("'", "''") + "'"
    return "'" + text.replace("'", "'\\''") + "'"


def resume_command(s: dict) -> str:
    """The command the user pastes. Folder names and file names come from disk, so both are
    quoted; a session id that isn't a plain UUID is quoted too."""
    win = bool(s.get("home_windows"))
    sid = s["session_id"]
    sid = sid if _UUID.fullmatch(sid) else _quote(sid, win)
    cwd = s.get("cwd") or ""
    if s.get("gone") or not cwd.startswith(("/", "\\\\")) and not DRIVE.match(cwd):  # no folder to go to; the id is enough (measured)
        return f"claude --resume {sid}"
    if win:
        return f"cd {_quote(cwd, True)}; claude --resume {sid}"  # PowerShell
    return f"cd {_quote(cwd, False)} && claude --resume {sid}"


# Places that can be unplugged: a folder there is gone only while the place itself is there.
_NETWORK = re.compile(r"[\\/]{2}[^\\/]+[\\/][^\\/]+")
_PLUGGED = re.compile(_NETWORK.pattern + r"|/(?:mnt|Volumes|media/[^/]+|run/media/[^/]+)/[^/]+|[A-Za-z]:[\\/]")


def folder_gone(h: Home, cwd: str | None) -> bool:
    """Is the folder a chat ran in surely gone? False too when wellkept can't tell."""
    if not cwd or not (cwd.startswith(("/", "\\\\")) or DRIVE.match(cwd)):
        return False
    if h.windows and h.drive_prefix is not None and _NETWORK.match(cwd):  # a Windows path that WSL can't open
        return False
    try:
        path = h.local(cwd)
        if fs.is_dir(path) or behind_link(path):
            return False
        place = _PLUGGED.match(cwd)
        return place is None or bool(safe_dir(h.local(place[0])))
    except OSError:
        return False


WAIT = 0.5  # seconds a page waits for these looks: a network drive that is off can take many
_slow: set[tuple[str, str]] = set()  # still being looked at, after a page stopped waiting for it
_slow_lock = threading.Lock()


def mark_gone(homes: list[Home], rows: list[dict]) -> list[dict]:
    """The index can't know that a folder is gone, so this looks: once per folder, however many chats.
    A folder that doesn't answer in time isn't called gone."""
    by = {h.id: h for h in homes}
    with _slow_lock:
        places = list({(s["home"], s["cwd"]) for s in rows if s["home"] in by} - _slow)
    todo, gone = list(places), {}

    def work() -> None:
        while True:
            try:
                p = todo.pop()
            except IndexError:
                return
            answer = False
            try:
                answer = folder_gone(by[p[0]], p[1])
            finally:
                with _slow_lock:
                    gone[p] = answer
                    _slow.discard(p)

    with fs.one_read():  # threads of our own: a pool's would keep `wellkept stop` waiting for that drive
        threads = [threading.Thread(target=copy_context().run, args=(work,), daemon=True) for _ in range(min(fs.WORKERS, len(places)))]
        for t in threads:
            t.start()
        end = time.monotonic() + WAIT
        for t in threads:
            t.join(max(0, end - time.monotonic()))
    with _slow_lock:
        _slow.update(p for p in places if p not in gone)
        gone = dict(gone)
    for s in rows:
        if s.get("read_only"):
            continue
        s["gone"] = gone.get((s["home"], s["cwd"]), False)
        s["resume"] = resume_command(s)
    return rows


def chat_row(db: Path, chat: int) -> dict | None:
    """The index row of one chat (with its file path: for the server's own use, never sent out)."""

    def run(con):
        r = con.execute("SELECT * FROM sessions WHERE id = ?", (chat,)).fetchone()
        return dict(r) if r else None

    return _read(db, run, None)


def _session(r: sqlite3.Row) -> dict:
    s = {
        "id": r["id"],
        "home": r["home"],
        "home_label": r["home_label"],
        "home_windows": bool(r["home_windows"]),
        "session_id": r["session_id"],
        "cwd": r["cwd"],
        "title": r["title"] or r["first_prompt"] or "Untitled chat",
        "started": r["started"],
        "ended": r["ended"],
        "branches": json.loads(r["branches"] or "[]"),
        "version_last": r["version_last"],
        "bad_lines": r["bad_lines"],
        "app": r["app"],
        "gone": False,  # see mark_gone
        "read_only": r["home"] == IMPORTED,  # nothing to resume or fork
    }
    if "said" in r.keys():
        s |= {"messages": r["said"], "tools": r["tools"]}
    s["resume"] = "" if s["read_only"] else resume_command(s)
    return s


def bound(value: str | None, end: bool = False) -> str | None:
    """A date filter -> a UTC instant. The dashboard sends exact instants (the user's local
    midnight, so filters follow their timezone); a bare date means that UTC day. `until` is
    exclusive: a bare date D becomes the start of D + 1."""
    if not value:
        return None
    if "T" in value:
        return utc(value)
    try:
        d = date.fromisoformat(value[:10])
    except ValueError:
        return None
    return (d + timedelta(days=1 if end else 0)).isoformat() + "T00:00:00.000Z"


def _filters(home, project, branch, since, until, msg=True, source=None) -> tuple[str, list]:
    since, until = bound(since), bound(until, end=True)
    where, args = [], []
    if source:
        where.append("s.home = ?" if source == IMPORTED else "s.home != ?")
        args.append(IMPORTED)
    if home:
        where.append("s.home = ?")
        args.append(home)
    if project:
        where.append("s.cwd = ?")
        args.append(project)
    if branch:
        where.append(
            "m.branch = ?"
            if msg
            else "EXISTS (SELECT 1 FROM messages b WHERE b.session = s.id AND b.branch = ?)"
        )
        args.append(branch)
    if since:
        where.append("m.ts >= ?" if msg else "s.ended >= ?")
        args.append(since)
    if until:
        where.append("m.ts < ?" if msg else "s.started < ?")
        args.append(until)
    return "".join(f" AND {w}" for w in where), args


# What the page's sort switch may ask for. Anything else is the usual order, the first one.
_LIST_BY = {
    "latest": "s.ended DESC",
    "messages": "said DESC, s.ended DESC",
    "name": "coalesce(nullif(s.title, ''), nullif(s.first_prompt, ''), 'Untitled chat') COLLATE NOCASE, s.ended DESC",
}
_HITS_BY = {"match": "m.kind = 'tool', rank", "latest": "m.ts DESC, m.id DESC"}  # match: conversation first


def search(
    db: Path,
    q: str,
    home=None,
    project=None,
    branch=None,
    since=None,
    until=None,
    limit=60,
    sort="",
    source=None,
) -> list[dict]:
    query = fts_query(q)
    if not query:
        return []
    extra, args = _filters(home, project, branch, since, until, source=source)

    def run(con):
        return con.execute(
            f"SELECT m.id AS mid, m.role, m.kind, m.ts, m.branch, m.older, "
            f"snippet(messages_fts, 0, '{HL[0]}', '{HL[1]}', '…', 24) AS snip, {_SESSION_COLS} "
            "FROM messages_fts JOIN messages m ON m.id = messages_fts.rowid JOIN sessions s ON s.id = m.session "
            f"WHERE messages_fts MATCH ?{extra} ORDER BY {_HITS_BY.get(sort) or _HITS_BY['match']} LIMIT ?",
            [query, *args, limit],
        ).fetchall()

    return [
        {
            "message_id": r["mid"],
            "role": r["role"],
            "kind": r["kind"],
            "ts": r["ts"],
            "branch": r["branch"],
            "older": bool(r["older"]),
            "snippet": r["snip"],
            "session": _session(r),
        }
        for r in _read(db, run, [])
    ]


def list_sessions(
    db: Path, home=None, project=None, branch=None, since=None, until=None, limit=500, source=None, sort=""
) -> list[dict]:
    extra, args = _filters(home, project, branch, since, until, msg=False, source=source)
    rows = _read(
        db,
        lambda con: con.execute(
            f"SELECT {_COUNTED} FROM sessions s WHERE 1=1{extra} ORDER BY {_LIST_BY.get(sort) or _LIST_BY['latest']} LIMIT ?",
            [*args, limit],
        ).fetchall(),
        [],
    )
    return [_session(r) for r in rows]


def _window(
    con, session: int, center: int | None, around: int, target: int | None
) -> dict | None:
    """Messages seq in [center - around, center + around] of one chat, read on `con`."""
    s = con.execute(
        f"SELECT {_COUNTED}, s.messages AS total FROM sessions s WHERE s.id = ?", (session,)
    ).fetchone()
    if s is None:  # dropped by a reindex since the caller looked it up
        return None
    info = _session(s)
    if center is None:  # a chat with no messages
        return {
            "session": info,
            "has_before": False,
            "has_after": False,
            "messages": [],
        }
    rows = con.execute(
        "SELECT m.id, m.seq, m.role, m.kind, m.ts, m.branch, f.text FROM messages m "
        "JOIN messages_fts f ON f.rowid = m.id WHERE m.session = ? AND m.seq BETWEEN ? AND ? ORDER BY m.seq",
        (session, center - around, center + around),
    ).fetchall()
    return {
        "session": info,
        "has_before": center - around > 0,
        "has_after": center + around < s["total"] - 1,
        "messages": [
            {
                "id": r["id"],
                "role": r["role"],
                "kind": r["kind"],
                "ts": r["ts"],
                "branch": r["branch"],
                "text": r["text"],
                "target": r["id"] == target,
            }
            for r in rows
        ],
    }


def context(db: Path, message_id: int, around: int = 4) -> dict | None:
    def run(con):
        m = con.execute(
            "SELECT session, seq FROM messages WHERE id = ?", (message_id,)
        ).fetchone()
        return _window(con, m["session"], m["seq"], around, message_id) if m else None

    return _read(db, run, None)


def opening(db: Path, session: int, count: int = 8) -> dict | None:
    """The first `count` messages of a chat (index id), for opening it from the list."""

    def run(con):
        first = con.execute(
            "SELECT 1 FROM messages WHERE session = ? LIMIT 1", (session,)
        ).fetchone()
        # Centre on message 0 with a reach of count - 1: messages 0 .. count - 1.
        return _window(con, session, 0 if first else None, count - 1, None)

    return _read(db, run, None)


# --- turns: the chat as a tree ------------------------------------------------------------
# Level 1 is each prompt you typed and Claude's final reply; level 2 is the steps between
# (Claude's notes on the way, tool calls, tool output). A turn starts at each user text message;
# its reply is the last assistant text in it, unless a step comes after that text.


def _turn_groups(con, session: int) -> list[list[sqlite3.Row]]:
    rows = con.execute(
        "SELECT id, seq, role, kind FROM messages WHERE session = ? ORDER BY seq", (session,)
    ).fetchall()
    groups: list[list[sqlite3.Row]] = []
    for r in rows:
        if not groups or (r["role"] == "user" and r["kind"] == "text"):
            groups.append([])
        groups[-1].append(r)
    return groups


def _split_turn(group: list[sqlite3.Row]) -> tuple:
    """(prompt row | None, reply row | None, step rows)."""
    prompt = group[0] if group[0]["role"] == "user" and group[0]["kind"] == "text" else None
    rest = group[1:] if prompt else group
    last = rest[-1] if rest else None
    reply = last if last is not None and last["role"] == "assistant" and last["kind"] == "text" else None
    return prompt, reply, rest[:-1] if reply else rest


def _shown(text: str) -> str:
    return "(no text)" if text == EMPTY else text


def _full(con, ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {
        r["id"]: {"id": r["id"], "role": r["role"], "kind": r["kind"], "ts": r["ts"], "branch": r["branch"], "older": bool(r["older"]), "text": _shown(r["text"])}
        for r in con.execute(
            f"SELECT m.id, m.role, m.kind, m.ts, m.branch, m.older, f.text FROM messages m "
            f"JOIN messages_fts f ON f.rowid = m.id WHERE m.id IN ({marks})",
            ids,
        )
    }


def _tokens(con, session: int) -> dict[int, dict]:
    """Turn -> what Claude read and wrote in it, from Claude Code's own counts. A helper (subagent)
    counts for the turn that ran when it started."""
    out: dict[int, dict] = {}
    began: list[tuple[str, int]] = []

    def at(turn: int) -> dict:
        return out.setdefault(turn, {"read": 0, "wrote": 0, "times": 0, "helpers_read": 0, "helpers_wrote": 0})

    for r in con.execute("SELECT turn, ts, input + read + w5 + w1h AS sent, out, side FROM usage WHERE session = ?", (session,)):
        t = at(r["turn"])
        if r["side"]:
            t["helpers_read"] += r["sent"]
            t["helpers_wrote"] += r["out"]
        else:
            t["read"] += r["sent"]
            t["wrote"] += r["out"]
            t["times"] += 1
            began.append((r["ts"], r["turn"]))
    for r in con.execute(
        "SELECT min(u.ts) AS ts, sum(u.input + u.read + u.w5 + u.w1h) AS sent, sum(u.out) AS out FROM subagents a "
        "JOIN sessions s ON s.path = a.parent JOIN usage u ON u.sub = a.id WHERE s.id = ? GROUP BY a.id", (session,)
    ):  # fmt: skip
        t = at(max((turn for ts, turn in began if ts <= r["ts"]), default=0))
        t["helpers_read"] += r["sent"]
        t["helpers_wrote"] += r["out"]
    return out


def turns(db: Path, session: int, start: int = 0, count: int = 10) -> dict | None:
    """One page of turns: prompt, final reply, and how many steps (and tool calls) lie between."""

    def run(con):
        s = con.execute(f"SELECT {_COUNTED} FROM sessions s WHERE s.id = ?", (session,)).fetchone()
        if s is None:
            return None
        groups = _turn_groups(con, session)
        page = []
        for i in range(max(0, start), min(len(groups), max(0, start) + count)):
            prompt, reply, steps = _split_turn(groups[i])
            page.append((i, prompt, reply, steps))
        full = _full(con, [r["id"] for _, p, rp, _ in page for r in (p, rp) if r is not None])
        tokens = _tokens(con, session)
        return {
            "session": _session(s),
            "total": len(groups),
            "start": max(0, start),
            "compactions": _compactions(con, session),
            "turns": [
                {
                    "index": i,
                    "prompt": full.get(p["id"]) if p else None,
                    "reply": full.get(rp["id"]) if rp else None,
                    "steps": len(st),
                    "tools": sum(1 for r in st if r["role"] == "assistant" and r["kind"] == "tool"),
                    "tokens": tokens.get(i),
                }
                for i, p, rp, st in page
            ],
        }

    return _read(db, run, None)


def _compactions(con, session: int) -> list[dict]:
    """Every compaction of a chat, with how many messages it hid from Claude."""
    hidden = dict(con.execute("SELECT gone, COUNT(*) FROM messages WHERE session = ? AND gone IS NOT NULL GROUP BY gone", (session,)).fetchall())
    return [
        {"n": r["n"], "ts": r["ts"], "turn": r["turn"], "during": bool(r["during"]), "hidden": hidden.get(r["n"], 0), "summary": r["letters"], "before": r["before"], "after": r["after"]}
        for r in con.execute("SELECT n, ts, turn, during, coalesce(length(summary), 0) AS letters, before, after FROM compactions WHERE session = ? ORDER BY n", (session,))
    ]


def hidden(db: Path, session: int, n: int) -> dict | None:
    """The messages the chat's nth compaction hid from Claude, in full."""

    def run(con):
        if con.execute("SELECT 1 FROM compactions WHERE session = ? AND n = ?", (session, n)).fetchone() is None:
            return None
        rows = con.execute(
            "SELECT m.id, m.role, m.kind, m.ts, m.branch, f.text FROM messages m JOIN messages_fts f ON f.rowid = m.id "
            "WHERE m.session = ? AND m.gone = ? ORDER BY m.seq", (session, n)
        )  # fmt: skip
        return {"messages": [{**dict(r), "text": _shown(r["text"])} for r in rows]}

    return _read(db, run, None)


def summary_of(db: Path, session: int, n: int) -> dict | None:
    """What Claude continues from after the chat's nth compaction."""
    r = _read(db, lambda con: con.execute("SELECT summary FROM compactions WHERE session = ? AND n = ?", (session, n)).fetchone(), None)
    return {"text": r["summary"]} if r and r["summary"] else None


def turn_steps(db: Path, session: int, turn: int) -> dict | None:
    def run(con):
        groups = _turn_groups(con, session)
        if not 0 <= turn < len(groups):
            return None
        steps = _split_turn(groups[turn])[2]
        full = _full(con, [r["id"] for r in steps])
        return {"turn": turn, "steps": [full[r["id"]] for r in steps if r["id"] in full]}

    return _read(db, run, None)


def locate(db: Path, message_id: int) -> dict | None:
    """Which chat and turn a message (e.g. a search hit) belongs to, and whether it is a step."""

    def run(con):
        m = con.execute("SELECT session FROM messages WHERE id = ?", (message_id,)).fetchone()
        if m is None:
            return None
        for i, g in enumerate(_turn_groups(con, m["session"])):
            if any(r["id"] == message_id for r in g):
                prompt, reply, _ = _split_turn(g)
                return {"chat": m["session"], "turn": i, "step": message_id not in {r["id"] for r in (prompt, reply) if r is not None}}
        return None

    return _read(db, run, None)


def locate_session(db: Path, home: str, session: str) -> dict | None:
    """The start of a chat, by its home and the id Claude Code gave it."""
    row = _read(db, lambda con: con.execute("SELECT id FROM sessions WHERE home = ? AND session_id = ? ORDER BY ended DESC", (home, session)).fetchone(), None)
    return None if row is None else {"chat": row["id"], "turn": 0, "step": False}


def locate_uuid(db: Path, chat: int, uuid: str) -> dict | None:
    """Like locate, for a Claude Code line id in one chat (the fork list's "View in chat")."""
    m = _read(db, lambda con: con.execute("SELECT id FROM messages WHERE session = ? AND uuid = ? ORDER BY seq LIMIT 1", (chat, uuid)).fetchone(), None)
    if m is None:
        return None
    where = locate(db, m["id"])
    return None if where is None else {**where, "message": m["id"]}


_TAG_DROP = re.compile(r"<(command-message|command-args|task-id|tool-use-id|output-file|status)>[\s\S]*?</\1>")
_TAG = re.compile(r"</?[a-zA-Z][\w-]*(?:\s[^>]*)?>")


def outline_title(text: str, cap: int = 100) -> str:
    """A prompt as one short line for the outline: tags gone, first non-empty line, spaces collapsed."""
    plain = _TAG.sub("\n", _TAG_DROP.sub("", text or ""))
    line = next((" ".join(l.split()) for l in plain.splitlines() if l.strip()), "")
    return line if len(line) <= cap else line[: cap - 1] + "…"


def outline(db: Path, session: int) -> dict | None:
    """Every turn of a chat with a one-line title (its prompt), for the page's outline strip."""

    def run(con):
        if con.execute("SELECT 1 FROM sessions WHERE id = ?", (session,)).fetchone() is None:
            return None
        groups = _turn_groups(con, session)
        prompts = [(i, _split_turn(g)[0]) for i, g in enumerate(groups)]
        full = _full(con, [p["id"] for _, p in prompts if p is not None])
        return {
            "turns": [
                {"index": i, "title": outline_title(full[p["id"]]["text"]) if p is not None and p["id"] in full else ""}
                for i, p in prompts
            ]
        }

    return _read(db, run, None)


def facets(db: Path, home: str | None = None, project: str | None = None) -> dict:
    """Filter choices. Branches follow the chosen home and project; projects never narrow."""
    where, args = "", []
    if home:
        where += " AND s.home = ?"
        args.append(home)
    if project:
        where += " AND s.cwd = ?"
        args.append(project)

    def run(con):
        return {
            "projects": [
                {"cwd": r[0], "home": r[1], "chats": r[2]}
                for r in con.execute(
                    "SELECT cwd, home, COUNT(*) FROM sessions WHERE home != ? GROUP BY cwd, home ORDER BY MAX(ended) DESC", (IMPORTED,)
                )
            ],
            "branches": [
                r[0]
                for r in con.execute(
                    "SELECT DISTINCT m.branch FROM messages m JOIN sessions s ON s.id = m.session"
                    f" WHERE m.branch IS NOT NULL{where} ORDER BY m.branch",
                    args,
                )
            ],
            "homes": [
                r[0]
                for r in con.execute("SELECT DISTINCT home FROM sessions WHERE home != ? ORDER BY home", (IMPORTED,))
            ],
            "imported": con.execute("SELECT COUNT(*) FROM sessions WHERE home = ?", (IMPORTED,)).fetchone()[0],
        }

    return _read(db, run, {"projects": [], "branches": [], "homes": [], "imported": 0})
