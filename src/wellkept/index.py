"""SQLite + FTS5 index of chat transcripts from every home. Ours alone: ~/.wellkept/index.db.

Incremental: a transcript is re-read only when its (size, mtime) changed; a changed file is
re-indexed whole (simple, and correct when Claude Code rewrites a file). Only real files directly
in `projects/<folder>/` are read: no symlinks, nothing that resolves outside that home's projects.
"""

import json
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

from wellkept import fs, wsl
from wellkept.features import claude_ai
from wellkept.homes import Home
from wellkept.parse import hooklog, mcplog, transcript, usage

SCHEMA = 26  # 26: chats that a program started  # 25: what MCP tools do  # 24: chats that couldn't be read completely  # 23: every tool output, real line breaks in tool calls  # 22: claude.ai chats, earlier versions of a message  # 21: the app a chat is from  # 20: MCP servers  # 18: keys at the start of a line  # 17: more kinds of keys hidden  # 16: hooks  # 14: passwords in URLs, better  # 13: bypass  # 12: passwords in URLs hidden  # 11: sizes after a compaction in forks  # 10: compactions, their summaries and sizes  # 7: effort, rules, auto, after per reply  # 5: usage + subagents tables  # 4: watch table  # 3: custom-title lines name chats  # 2: timestamps normalised to UTC with milliseconds
DDL = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS sessions(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, size INTEGER, mtime_ns INTEGER,
  home TEXT, home_label TEXT, home_windows INTEGER, session_id TEXT, project_dir TEXT, cwd TEXT,
  title TEXT, first_prompt TEXT, started TEXT, ended TEXT, messages INTEGER, branches TEXT,
  version_first TEXT, version_last TEXT, bad_lines INTEGER, lines INTEGER, bypass TEXT, app TEXT, lost INTEGER, script INTEGER);
CREATE TABLE IF NOT EXISTS skipped(path TEXT PRIMARY KEY, home TEXT);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY, session INTEGER NOT NULL, seq INTEGER, uuid TEXT,
  role TEXT, kind TEXT, ts TEXT, branch TEXT, gone INTEGER, older INTEGER);
CREATE TABLE IF NOT EXISTS compactions(session INTEGER NOT NULL, n INTEGER, ts TEXT, turn INTEGER, during INTEGER, summary TEXT, before INTEGER, after INTEGER);
CREATE TABLE IF NOT EXISTS watch(
  session INTEGER NOT NULL, first TEXT, last TEXT, n INTEGER, version TEXT, requested_model TEXT,
  model TEXT, effort TEXT, cache TEXT, advisor TEXT);
CREATE TABLE IF NOT EXISTS subagents(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, parent TEXT NOT NULL, size INTEGER, mtime_ns INTEGER, lost INTEGER);
CREATE TABLE IF NOT EXISTS usage(
  id INTEGER PRIMARY KEY, session INTEGER, sub INTEGER, msg TEXT, ts TEXT, model TEXT, turn INTEGER, input INTEGER,
  read INTEGER, w5 INTEGER, w1h INTEGER, out INTEGER, fast INTEGER, compacted INTEGER, copied INTEGER, side INTEGER,
  effort TEXT, rules INTEGER, auto INTEGER, after TEXT);
CREATE TABLE IF NOT EXISTS hooks(
  id INTEGER PRIMARY KEY, session INTEGER, sub INTEGER, key TEXT, ts TEXT, kind TEXT, copied INTEGER, event TEXT,
  command TEXT, ms INTEGER, timed_out INTEGER, script TEXT, matched TEXT);
CREATE TABLE IF NOT EXISTS mcp_calls(id INTEGER PRIMARY KEY, session INTEGER, sub INTEGER, key TEXT, ts TEXT, copied INTEGER, tool TEXT);
CREATE TABLE IF NOT EXISTS mcp_seen(session INTEGER NOT NULL, data TEXT);
CREATE TABLE IF NOT EXISTS mcp_tools(session INTEGER NOT NULL, tool TEXT, ts TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS mcp_tools_by_session ON mcp_tools(session);
CREATE INDEX IF NOT EXISTS mcp_tools_by_tool ON mcp_tools(tool);
CREATE INDEX IF NOT EXISTS mcp_calls_by_session ON mcp_calls(session);
CREATE INDEX IF NOT EXISTS mcp_calls_by_sub ON mcp_calls(sub);
CREATE INDEX IF NOT EXISTS mcp_seen_by_session ON mcp_seen(session);
CREATE INDEX IF NOT EXISTS hooks_by_session ON hooks(session);
CREATE INDEX IF NOT EXISTS hooks_by_sub ON hooks(sub);
CREATE INDEX IF NOT EXISTS usage_by_session ON usage(session);
CREATE INDEX IF NOT EXISTS usage_by_sub ON usage(sub);
CREATE INDEX IF NOT EXISTS compactions_by_session ON compactions(session);
CREATE INDEX IF NOT EXISTS watch_by_session ON watch(session);
CREATE INDEX IF NOT EXISTS messages_by_session ON messages(session, seq);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(text, tokenize='unicode61 remove_diacritics 2');
"""


_opening = threading.Lock()  # SQLite doesn't wait when two switch a new file to WAL at once: one just fails


def connect(db: Path) -> sqlite3.Connection:
    with _opening:
        return _connect(db)


def _connect(db: Path) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    if not db.exists():
        os.close(
            os.open(db, os.O_CREAT | os.O_WRONLY, 0o600)
        )  # private from the first byte
    con = sqlite3.connect(db, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    v = (
        con.execute("SELECT name FROM sqlite_master WHERE name='meta'").fetchone()
        and con.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
    )
    if not v or v[0] != str(SCHEMA):
        con.isolation_level = None  # explicit transaction: DDL included
        con.execute("BEGIN IMMEDIATE")
        try:
            if v:  # format changed: rebuild from the transcripts
                for t in ("messages_fts", "messages", "watch", "usage", "subagents", "compactions", "hooks", "mcp_calls", "mcp_seen", "mcp_tools", "skipped", "sessions", "meta"):
                    con.execute(f"DROP TABLE IF EXISTS {t}")
            for stmt in filter(str.strip, DDL.split(";")):
                con.execute(stmt)
            con.execute("INSERT OR REPLACE INTO meta VALUES('schema', ?)", (str(SCHEMA),))
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        finally:
            con.isolation_level = ""
    return con


def transcripts(h: Home) -> list[Path]:
    """Real top-level transcript files of one home (resolved paths)."""
    root = h.config_dir / "projects"
    with fs.one_read():
        return [f for f in fs.each(fs.resolve, _files(root)) if f.parent.parent == fs.resolve(root)]


def subagents(chats: list[Path]) -> list[tuple[Path, Path]]:
    """(file, its chat's transcript) for every subagent file of these chats: <chat id>/subagents/**.
    Links are never followed."""

    def below(d: Path) -> list[Path]:
        try:
            inside = [p for p in fs.children(d) if not fs.is_symlink(p)]
        except OSError:
            return []
        files = [p for p in inside if p.suffix == ".jsonl" and fs.is_file(p)]
        return files + [f for p in inside if fs.is_dir(p) for f in below(p)]

    def of(chat: Path) -> list[tuple[Path, Path]]:
        d = chat.with_suffix("")
        try:
            if d not in fs.children(chat.parent) or fs.is_symlink(d) or not fs.is_dir(d):
                return []
            sub = d / "subagents"
            if sub not in fs.children(d) or fs.is_symlink(sub):
                return []
        except OSError:
            return []
        return [(f, chat) for f in below(sub)]

    with fs.one_read():
        return [x for found in fs.each(of, chats) for x in found]


def newest(h: Home) -> Path | None:
    """The transcript changed last. Only its own real path is worked out: from Windows each one is slow."""
    root = h.config_dir / "projects"

    def changed(f: Path) -> float:
        try:
            wsl.check(f)
            return f.stat().st_mtime
        except OSError:
            return 0

    with fs.one_read():
        files = _files(root)
        for _, f in sorted(zip(fs.each(changed, files), files), reverse=True):
            if fs.resolve(f).parent.parent == fs.resolve(root):
                return f
    return None


def _files(root: Path) -> list[Path]:
    try:
        dirs = fs.children(root)
    except OSError:
        return []

    def folder(d: Path) -> list[Path]:
        if fs.is_symlink(d) or not fs.is_dir(d):
            return []
        try:
            files = [f for f in fs.children(d) if f.match("*.jsonl")]
        except OSError:
            return []
        return [f for f in files if not fs.is_symlink(f) and fs.is_file(f)]

    return [f for files in fs.each(folder, dirs) for f in files]


def _drop(con: sqlite3.Connection, session: int) -> None:
    con.execute(
        "DELETE FROM messages_fts WHERE rowid IN (SELECT id FROM messages WHERE session=?)",
        (session,),
    )
    con.execute("DELETE FROM messages WHERE session=?", (session,))
    con.execute("DELETE FROM watch WHERE session=?", (session,))
    con.execute("DELETE FROM usage WHERE session=?", (session,))
    con.execute("DELETE FROM hooks WHERE session=?", (session,))
    con.execute("DELETE FROM mcp_calls WHERE session=?", (session,))
    con.execute("DELETE FROM mcp_seen WHERE session=?", (session,))
    con.execute("DELETE FROM mcp_tools WHERE session=?", (session,))
    con.execute("DELETE FROM compactions WHERE session=?", (session,))
    con.execute("DELETE FROM sessions WHERE id=?", (session,))


def forget(db: Path, path: Path) -> None:
    """A chat that was just deleted leaves the pages at once. When the index is busy, the next update does it."""
    try:
        con = connect(db)
    except sqlite3.OperationalError:
        return
    try:
        with con:
            for (i,) in con.execute("SELECT id FROM subagents WHERE parent=?", (str(path),)).fetchall():
                _drop_subagent(con, i)
            for (i,) in con.execute("SELECT id FROM sessions WHERE path=?", (str(path),)).fetchall():
                _drop(con, i)
    except sqlite3.OperationalError:
        pass
    finally:
        con.close()


class _ClaudeAi:
    """Where imported claude.ai chats "live": no home of Claude Code's (features/claude_ai.py)."""

    id, label, windows = "claude-ai", "claude.ai", False


def _add(con: sqlite3.Connection, h: Home | _ClaudeAi, path: Path, st: os.stat_result) -> int:
    """Returns how many of its lines are lost."""
    tr = claude_ai.parse(path) if isinstance(h, _ClaudeAi) else transcript.parse(path)
    msgs = tr.messages
    stamps = sorted(m.ts for m in msgs if m.ts)
    branches = sorted({m.branch for m in msgs if m.branch})
    cur = con.execute(
        "INSERT INTO sessions(path,size,mtime_ns,home,home_label,home_windows,session_id,project_dir,cwd,title,"
        "first_prompt,started,ended,messages,branches,version_first,version_last,bad_lines,lines,bypass,app,lost,script)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            str(path),
            st.st_size,
            st.st_mtime_ns,
            h.id,
            h.label,
            int(h.windows),
            path.stem,
            path.parent.name,
            path.parent.name if tr.cwd is None else tr.cwd,
            tr.custom_title or tr.title,
            tr.first_prompt,
            stamps[0] if stamps else None,
            stamps[-1] if stamps else None,
            len(msgs),
            json.dumps(branches),
            tr.versions[0] if tr.versions else None,
            tr.versions[-1] if tr.versions else None,
            tr.bad_lines,
            tr.lines,
            tr.bypass,
            tr.app,
            tr.lost,
            tr.script,
        ),
    )
    sid = cur.lastrowid
    con.executemany(
        "INSERT INTO watch(session,first,last,n,version,requested_model,model,effort,cache,advisor) VALUES(?,?,?,?,?,?,?,?,?,?)",
        [(sid, r.first, r.last, r.n, *r.values()) for r in tr.runs],
    )
    con.executemany(
        "INSERT INTO compactions(session,n,ts,turn,during,summary,before,after) VALUES(?,?,?,?,?,?,?,?)",
        [(sid, n, c.ts, c.turn, c.during, c.summary, c.before, c.after) for n, c in enumerate(tr.compactions, 1)],
    )
    for seq, m in enumerate(msgs):
        mid = con.execute(
            "INSERT INTO messages(session,seq,uuid,role,kind,ts,branch,gone,older) VALUES(?,?,?,?,?,?,?,?,?)",
            (sid, seq, m.uuid, m.role, m.kind, m.ts, m.branch, m.gone, m.older),
        ).lastrowid
        con.execute("INSERT INTO messages_fts(rowid, text) VALUES(?,?)", (mid, m.text))

    _add_usage(con, tr.replies, session=sid)
    _add_hooks(con, tr.hooks, session=sid)
    _add_calls(con, tr.mcp_calls, session=sid)
    if tr.mcp_seen:
        con.execute("INSERT INTO mcp_seen(session,data) VALUES(?,?)", (sid, tr.mcp_seen))
    con.executemany("INSERT INTO mcp_tools(session,tool,ts,data) VALUES(?,?,?,?)", [(sid, *t) for t in tr.mcp_tools])
    return tr.lost


def _add_usage(con: sqlite3.Connection, replies: list[usage.Reply], session: int | None = None, sub: int | None = None) -> None:
    con.executemany(
        "INSERT INTO usage(session,sub,msg,ts,model,turn,input,read,w5,w1h,out,fast,compacted,copied,side,effort,rules,auto,after) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(session, sub, r.msg, r.ts, r.model, r.turn, r.input, r.read, r.w5, r.w1h, r.out, r.fast, r.compacted, r.copied, r.side, r.effort, r.rules, r.auto, r.after) for r in replies],
    )


def _add_hooks(con: sqlite3.Connection, hooks: list[hooklog.Hook], session: int | None = None, sub: int | None = None) -> None:
    con.executemany(
        "INSERT INTO hooks(session,sub,key,ts,kind,copied,event,command,ms,timed_out,script,matched) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        [(session, sub, k.key, k.ts, k.kind, k.copied, k.event, k.command, k.ms, k.timed_out, k.script, k.on) for k in hooks],
    )


def _add_calls(con: sqlite3.Connection, calls: list[mcplog.Call], session: int | None = None, sub: int | None = None) -> None:
    con.executemany("INSERT INTO mcp_calls(session,sub,key,ts,copied,tool) VALUES(?,?,?,?,?,?)", [(session, sub, c.key, c.ts, c.copied, c.tool) for c in calls])


def _drop_subagent(con: sqlite3.Connection, sub: int) -> None:
    con.execute("DELETE FROM usage WHERE sub=?", (sub,))
    con.execute("DELETE FROM hooks WHERE sub=?", (sub,))
    con.execute("DELETE FROM mcp_calls WHERE sub=?", (sub,))
    con.execute("DELETE FROM subagents WHERE id=?", (sub,))


def _skipped(e: Exception, path: Path) -> bool:
    """A chat's file couldn't be read. One odd chat must never stop the others, so whatever it was, the next one
    comes. Raises only when the index itself is the problem. False: nothing is missing (the file was deleted
    meanwhile, or its WSL is stopped, which the page says itself). It is tried again at every update."""
    if isinstance(e, sqlite3.OperationalError) or type(e) is sqlite3.DatabaseError:  # disk full, locked, damaged
        raise e
    if isinstance(e, (FileNotFoundError, wsl.Stopped)):
        return False
    print(f"wellkept: this chat file couldn't be read ({type(e).__name__}): {path}", file=sys.stderr, flush=True)  # never what it says
    return True


def _say_lost(path: Path) -> None:
    print(f"wellkept: a line of this chat file is nested too deep to read, so it was left out: {path}", file=sys.stderr, flush=True)


def _update_subagents(con: sqlite3.Connection, files: list[tuple[Path, Path]], failed: set[str]) -> tuple[dict, set[str]]:
    """Like the chats: only files whose size or time changed are read. Returns counts and every path seen.
    The chat of a file that can't be read is added to `failed`."""

    def look(p: Path) -> os.stat_result | None:
        try:
            wsl.check(p)
            return p.stat()
        except OSError:
            return None

    files = list({str(f): (f, chat) for f, chat in files}.values())  # two homes can share one folder
    known = {p: (i, s, m) for i, p, s, m in con.execute("SELECT id, path, size, mtime_ns FROM subagents")}
    with fs.one_read():
        stats = fs.each(look, [f for f, _ in files])
    indexed = 0
    for (f, chat), st in zip(files, stats):
        old = known.get(str(f))
        if st is None or (old and old[1:] == (st.st_size, st.st_mtime_ns)):
            continue
        try:
            wsl.check(f)
            replies, hooks, calls, lost = usage.subagent(f, chat.stem)
            with con:
                if old:
                    _drop_subagent(con, old[0])
                row = con.execute("INSERT INTO subagents(path,parent,size,mtime_ns,lost) VALUES(?,?,?,?,?)", (str(f), str(chat), st.st_size, st.st_mtime_ns, lost))
                _add_usage(con, replies, sub=row.lastrowid)
                _add_hooks(con, hooks, sub=row.lastrowid)
                _add_calls(con, calls, sub=row.lastrowid)
            if lost:
                _say_lost(f)
        except Exception as e:
            if _skipped(e, f):
                failed.add(str(chat))
            continue
        indexed += 1
    return {"files": len(files), "indexed": indexed}, {str(f) for f, _ in files}


def skipped(db: Path) -> dict[str, int]:
    """home -> how many of its chats couldn't be read, or only in part. While there are any, "never used" isn't known."""
    if not db.exists():
        return {}
    con = connect(db)
    try:
        return dict(con.execute("SELECT home, COUNT(*) FROM skipped GROUP BY home").fetchall())
    finally:
        con.close()


def _note_skipped(con: sqlite3.Connection, failed: set[str], home_of: dict[str, str], homes: list[str]) -> None:
    """Of the homes read just now: the chats that failed, and those with a line that was lost when they were last read."""
    con.executemany("DELETE FROM skipped WHERE home = ?", [(h,) for h in homes])
    lost = con.execute("SELECT path FROM sessions WHERE lost > 0 UNION SELECT parent FROM subagents WHERE lost > 0").fetchall()
    paths = failed | {p for p, in lost}
    con.executemany("INSERT OR REPLACE INTO skipped VALUES(?,?)", [(p, home_of[p]) for p in paths if home_of.get(p) in homes])


def read_whole(db: Path, home: str) -> bool:
    """Has the index gone through every chat of this home at least once? Until then "never used" isn't known.
    What it couldn't read is in skipped()."""
    if not db.exists():
        return False
    con = connect(db)
    try:
        return con.execute("SELECT 1 FROM meta WHERE key = ?", (f"read:{home}",)).fetchone() is not None
    finally:
        con.close()


def update(db: Path, homes: list[Home], progress=lambda done, total: None) -> dict:
    """Bring the index in line with the transcripts on disk. Returns counts and seconds."""
    t0 = time.monotonic()
    con = connect(db)
    stats = {"indexed": 0, "unchanged": 0, "removed": 0, "unreadable": 0, "files": 0, "bytes_read": 0, "read": []}
    try:
        known = {
            p: (i, s, m)
            for i, p, s, m in con.execute(
                "SELECT id, path, size, mtime_ns FROM sessions"
            )
        }
        before = {h.id: wsl.refusals(h.root) for h in homes}
        work, subs = [], []
        for h in homes:
            try:
                with fs.one_read():
                    found = transcripts(h)
                    subs += subagents(found)
                work += [(h, p) for p in found]
            except wsl.Stopped:
                pass  # its chats stay as they were read last
        imported = claude_ai.folder(db).resolve()
        work += [(_ClaudeAi(), p) for p in claude_ai.files(db.resolve())]
        seen, failed = set(), set()  # failed: chats that couldn't be read, or only in part
        stats["files"] = len(work)
        for n, (h, p) in enumerate(work):
            key = str(p)
            if key in seen:
                continue
            seen.add(key)
            try:
                wsl.check(p)
                st = p.stat()
            except OSError as e:
                if _skipped(e, p):
                    failed.add(key)
                continue
            old = known.get(key)
            if old and old[1] == st.st_size and old[2] == st.st_mtime_ns:
                stats["unchanged"] += 1
                continue
            try:
                with con:  # rolls back on error: the old copy of this chat stays searchable
                    if old:
                        _drop(con, old[0])
                    lost = _add(con, h, p, st)
                if lost:
                    _say_lost(p)
            except Exception as e:
                if _skipped(e, p):
                    failed.add(key)
                continue
            stats["indexed"] += 1
            stats["bytes_read"] += st.st_size
            progress(n + 1, len(work))
        stats["subagents"], seen_subs = _update_subagents(con, subs, failed)
        scanned = set()
        for h in homes:
            try:
                wsl.check(h.root)
                if wsl.refusals(h.root) != before[h.id]:
                    continue  # it stopped halfway, so a chat that wasn't seen may well be there
                stats["read"].append(h.id)
                scanned.add((h.config_dir / "projects").resolve(strict=True))
            except OSError:
                pass  # a home we can't reach now keeps its chats in the index
        with con:
            for key, (i, _, _) in known.items():
                if key not in seen and (Path(key).parent.parent in scanned or Path(key).parent == imported):
                    _drop(con, i)
                    stats["removed"] += 1
            for i, path, parent in con.execute("SELECT id, path, parent FROM subagents").fetchall():
                if path not in seen_subs and Path(parent).parent.parent in scanned:
                    _drop_subagent(con, i)
            con.executemany("INSERT OR REPLACE INTO meta VALUES(?, '1')", [(f"read:{h}",) for h in stats["read"]])
            _note_skipped(con, failed, {str(p): h.id for h, p in work}, [*stats["read"], _ClaudeAi.id])
            stats["unreadable"] = con.execute("SELECT COUNT(*) FROM skipped").fetchone()[0]
        if stats["indexed"] or stats["removed"] or stats["subagents"]["indexed"]:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        con.close()
    stats["seconds"] = round(time.monotonic() - t0, 2)
    return stats
