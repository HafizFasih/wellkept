"""MCP servers as your chats saw them: what each adds to a chat, when it was last used,
whether it works, and the switches.

Everything comes from the chat index (parse/mcplog.py) and each home's own settings.json; wellkept never
connects to a server, and never reads a login or more of ~/.claude.json than its servers.

- Off = `deniedMcpServers` in that home's settings.json: Claude Code then sends neither the server's tools
  nor its instructions. Tried with a claude.ai connector on WSL and native Windows (Claude Code 2.1.358).
- Block one tool = a `deny` rule. It hides the tool and stops the call, but saves only its name; blocking
  all of a server's tools still leaves its instructions."""

import copy
import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from wellkept import index, writes, wsl
from wellkept.features import inventory, retention, settings_edit
from wellkept.features.sessions import _read
from wellkept.homes import Home
from wellkept.parse import settings_check
from wellkept.parse.common import NAMES, TOLD, item, read_json
from wellkept.parse.permissions import covers
from wellkept.writes import NotFound

LOADED = 2.2  # letters per token of a whole tool, the least exact of the three (measured)
CURRENT = timedelta(days=7)  # a server no chat had in the last week before the newest one isn't counted
CHATS = 8  # in a tool's drawer
UNUSED = 1000  # tokens: a cheaper server isn't worth a sentence at the top

BUILT_IN = ("claude-artifacts", "claude-code-remote", "claude-in-chrome", "ide")  # Claude Code's own
TRIED = ("claude-code-remote",)  # of those: the switch was tried and saves something
BIGGER = "Turning this one off makes chats bigger: Claude Code then loads larger tools of its own instead (about 3,000 tokens more, measured on 2.1.358)."
UNTRIED = "Comes with Claude Code. wellkept hasn't tried turning it off, so it doesn't offer to."
UNNAMED = "No chat has recorded this server's exact name, and the switch needs it. Use /mcp in Claude Code."


def prefix(shown: str) -> str:
    """A server's name as Claude Code writes it inside tool names."""
    if shown.startswith("claude.ai "):
        return "claude_ai_" + re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9_-]", "_", shown[10:])).strip("_")
    return re.sub(r"[^A-Za-z0-9_-]", "_", shown)


def tokens(names: int, told: int, loaded: int) -> dict:
    """What a server adds to each chat, estimated from the letters that were sent."""
    parts = {"names": round(names / NAMES), "instructions": round(told / TOLD), "loaded": round(loaded / LOADED)}
    return {**parts, "total": sum(parts.values())}


def build(homes: list[Home], db: Path) -> dict:
    seen, calls = _read(db, _found, ([], []))
    chats = [(r["home"], json.loads(r["data"])) for r in seen]
    rows = [i for i in inventory.known(homes) if i["kind"] == "mcp"]
    names = {prefix(n): n for _, c in chats for n in (*c["names"], *c["told"], *c["state"])}
    out, totals, skipped = [], [], index.skipped(db)
    for h in homes:
        mine: dict[str, list[dict]] = {}
        for i in rows:
            if i["home"] == h.id:
                mine.setdefault(prefix(_own_name(i)), []).append(i)
        rules = wsl.last_known(("mcp", h.id), h.root, lambda h=h: _Settings(h)) or _Settings(h, known=False)
        servers = _home(h, rules, [c for home, c in chats if home == h.id], [r for r in calls if r["home"] == h.id], mine, names)
        missed = skipped.get(h.id, 0)  # the only call may be in one of these
        out += [{**s, "missed": missed} for s in servers]
        # In every chat: not a server of one project, or one that no file here sets up any more.
        every = [s for s in servers if s["from"] != "elsewhere" and not (s["key"] in mine and all(i["scope"] in ("project", "local") for i in mine[s["key"]]))]
        on = [s for s in every if s["current"] and not s["off"] and s["tokens"]] if rules.readable else []
        unused = [s for s in on if not missed and not s["calls"] and s["can"] == "off" and not s["unclear"] and s["tokens"]["total"] >= UNUSED]
        totals.append({
            "home": h.id, "tokens": sum(s["tokens"]["total"] for s in on) if rules.readable else None,
            "unused": [s["name"] for s in unused], "unused_tokens": sum(s["tokens"]["total"] for s in unused), "skipped": missed,
        })  # fmt: skip
    return {"servers": out, "totals": totals}


def tool(homes: list[Home], db: Path, home: str, server: str, name: str) -> dict:
    """Everything the chats say about one tool. A tool Claude only knew by name has no description."""
    if not any(h.id == home for h in homes):
        raise NotFound("no such home")
    full = f"mcp__{server}__{name}"
    # Your own server can be another program on the other side; an account's, a plugin's or a built-in one isn't.
    shared = server.startswith(("claude_ai_", "plugin_")) or server in BUILT_IN

    def run(con: sqlite3.Connection) -> tuple:
        told = con.execute(
            "SELECT t.ts, t.data FROM mcp_tools t JOIN sessions s ON s.id = t.session WHERE t.tool = ? AND (s.home = ? OR ?) ORDER BY s.home = ? DESC, t.ts DESC LIMIT 1",
            (full, home, shared, home),
        ).fetchone()
        calls = con.execute(
            "SELECT k.key, k.ts, k.sub, s.id, s.title FROM mcp_calls k LEFT JOIN subagents b ON b.id = k.sub "
            "JOIN sessions s ON s.id = COALESCE(k.session, (SELECT id FROM sessions WHERE path = b.parent)) WHERE k.tool = ? AND s.home = ? ORDER BY k.copied, k.id",
            (full, home),
        ).fetchall()
        once: dict[str, sqlite3.Row] = {}
        for r in calls:
            once.setdefault(r["key"], r)
        chats: dict[int, list[sqlite3.Row]] = {}
        for r in sorted(once.values(), key=lambda r: r["ts"], reverse=True):
            chats.setdefault(r["id"], []).append(r)
        rows = [{"chat": c, "title": rs[0]["title"], "last": rs[0]["ts"], "calls": len(rs), "message": _message(con, rs[0], full)} for c, rs in list(chats.items())[:CHATS]]
        return told, rows, max(0, len(chats) - CHATS)

    told, rows, more = _read(db, run, (None, [], 0))
    d = json.loads(told["data"]) if told else {}
    return {
        "full": full, "description": d.get("description"), "inputs": d.get("inputs", []), "seen": told["ts"] if told else None,
        "tokens": round(d["size"] / LOADED) if d else None, "chats": rows, "more": more,
    }  # fmt: skip


def _message(con: sqlite3.Connection, call: sqlite3.Row, full: str) -> int | None:
    """The line of a chat that made this call; a helper's lines aren't in the index."""
    if call["sub"] is not None:
        return None
    m = con.execute(
        "SELECT m.id FROM messages m JOIN messages_fts f ON f.rowid = m.id WHERE m.session = ? AND m.ts = ? AND m.kind = 'tool' AND substr(f.text, 1, ?) = ? LIMIT 1",
        (call["id"], call["ts"], len(full) + 1, full + " "),
    ).fetchone()
    return m["id"] if m else None


def _found(con: sqlite3.Connection) -> tuple[list, list]:
    """What each chat was sent, and each call once: the original before its copies in forks."""
    seen = con.execute("SELECT s.home, m.data FROM mcp_seen m JOIN sessions s ON s.id = m.session").fetchall()
    once = {}
    for r in con.execute(
        "SELECT k.key, k.ts, k.tool, s.home FROM mcp_calls k LEFT JOIN subagents b ON b.id = k.sub "
        "JOIN sessions s ON s.id = COALESCE(k.session, (SELECT id FROM sessions WHERE path = b.parent)) ORDER BY k.copied, k.id"
    ):
        once.setdefault((r["home"], r["key"]), r)
    return seen, list(once.values())


def _own_name(i: dict) -> str:
    plugin = i["detail"].get("plugin")
    return f"plugin:{plugin.split('@')[0]}:{i['name']}" if plugin else i["name"]


def _split(tool: str, known: list[str]) -> tuple[str, str]:
    """(server, tool). `known`: the longest first, because a server's own name can hold two underscores."""
    rest = tool.removeprefix("mcp__")
    server = next((k for k in known if rest.startswith(k + "__")), None)
    return (server, rest[len(server) + 2 :]) if server else (rest.partition("__")[0], rest.partition("__")[2])


def _home(h: Home, rules: "_Settings", chats: list[dict], calls: list, mine: dict[str, list[dict]], names: dict[str, str]) -> list[dict]:
    names = {**names, **{prefix(n): n for n in rules.denied}, **{k: _own_name(i[0]) for k, i in mine.items()}}
    known = sorted(names, key=len, reverse=True)
    best: dict[str, dict] = {}  # server -> what the newest chat that had it was sent

    def newer(server: str, part: str, ts: str, value) -> None:
        old = best.setdefault(server, {}).get(part)
        if old is None or ts > old[0]:
            best[server][part] = (ts, value)

    for c in chats:
        had: dict[str, tuple[str, dict]] = {}
        for ts, tools in c["tools"].items():
            for full, n in tools.items():
                server, tool = _split(full, known)
                at, sent = had.get(server, ("", {}))
                sent[tool] = (n, c["loaded"].get(full, 0))
                had[server] = (max(at, ts), sent)
        for server, (ts, sent) in had.items():
            newer(server, "plain" if c["plain"] else "tools", ts, sent)
        for shown, (ts, n) in c["told"].items():
            newer(prefix(shown), "told", ts, n)
        for shown, (ts, state, code) in c["state"].items():
            newer(prefix(shown), "state", ts, (state, code))

    for b in best.values():  # a chat without tool search is only asked for the cost when no other one had the server
        if plain := b.pop("plain", None):
            usual = b.get("tools")
            if usual is None or plain[0] > usual[0]:
                b["tools"] = (plain[0], usual[1] if usual and _login_only(usual[1]) == _login_only(plain[1]) else plain[1])

    ran: dict[str, dict[str, list[str]]] = {}
    for r in calls:
        server, tool = _split(r["tool"], known)
        ran.setdefault(server, {}).setdefault(tool, []).append(r["ts"])

    newest = max((ts for b in best.values() for ts, _ in b.values()), default=None)
    out = []
    for key in sorted({*best, *ran, *mine, *(prefix(n) for n in rules.denied)}):
        blocked = {t for r in rules.rules if r.startswith("mcp__") and re.fullmatch(r"[\w-]+", r) for k, t in [_split(r, known)] if k == key and t}
        s = _server(h, key, names.get(key), best.get(key, {}), ran.get(key, {}), blocked, mine.get(key, []), newest, rules)
        if s["current"] or s["calls"] or s["off"] or s["ignored"] or mine.get(key):  # else: left your setup long ago
            out.append(s)
    return out


def _server(h: Home, key: str, shown: str | None, b: dict, ran: dict[str, list[str]], blocked: set[str], rows: list[dict], newest: str | None, rules: "_Settings") -> dict:
    tools_at, sent = b.get("tools", (None, {}))
    seen = max((ts for ts, _ in b.values()), default=None)
    status, code = None, None
    if tools_at:
        status = "login" if _login_only(sent) else "connected"
    elif "told" in b:
        status = "connected"
    if "state" in b and b["state"][0] >= max(tools_at or "", b.get("told", ("",))[0]):
        status, code = b["state"][1]
    cost = None
    if (sent or "told" in b) and status != "failed":
        told = b.get("told", (None, 0))[1]
        cost = tokens(sum(n for n, _ in sent.values()), told, sum(n for _, n in sent.values()))
    stamps = [ts for times in ran.values() for ts in times]
    came = "claude.ai" if key.startswith("claude_ai_") else "plugin" if key.startswith("plugin_") else "yours" if rows else "built-in" if key in BUILT_IN else "elsewhere"
    name = shown or key
    exact = bool(shown) or "_" not in key  # only other characters become underscores
    offered = came != "built-in" or key in TRIED
    off, can, why = rules.server(name, came, rows)
    if can == "off":
        if not offered:
            can, why = None, BIGGER if key == "claude-artifacts" else UNTRIED
        elif not exact:
            can, why = None, UNNAMED
        elif rows and all(i["scope"] == "project" for i in rows):
            can = None  # its own switch: off for you in that project
    own = None if rows else _row(h, name, came)
    return {
        "key": key, "home": h.id, "name": name, "from": came, "items": [i["id"] for i in rows] or [own["id"]], "item": own,
        "tokens": cost, "calls": len(stamps), "last": max(stamps, default=None), "status": status, "code": code, "seen": seen,
        "current": bool(seen and newest and _day(seen) >= _day(newest) - CURRENT),
        "listed": len(sent), "unclear": not off and rules.unclear(came, rows),
        "off": off, "ignored": rules.ignored if rules.has(name) else None, "can": can, "why": why,
        "tools": [
            {"name": t, "calls": len(ran.get(t, [])), "last": max(ran.get(t, []), default=None), **rules.tool(f"mcp__{key}__{t}", offered)}
            for t in sorted({*sent, *ran, *blocked})
        ],
    }  # fmt: skip


def _login_only(sent: dict) -> bool:
    return bool(sent) and all(t in ("authenticate", "complete_authentication") for t in sent)


def _day(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _row(h: Home, name: str, came: str) -> dict:
    """An Inventory row for a server that no file on this computer sets up."""
    source = {"claude.ai": "your claude.ai account", "plugin": "a plugin", "elsewhere": "no settings file on this computer"}.get(came, "Claude Code itself")
    i = inventory._finish(item(h, "mcp", came, name, source, seen_only=True))
    return {k: v for k, v in i.items() if not k.startswith("_")}


class _Settings:
    """What this home's settings.json, and the administrator's, say about servers and their tools."""

    def __init__(self, h: Home, known: bool = True) -> None:
        self.path = h.config_dir / "settings.json"
        self.shown = h.display(self.path)
        self.data, self.readable, error = {}, known, None
        try:
            got, error = read_json(self.path, bom_ok=True) if known else (None, None)
            self.readable = known and error != "unreadable"  # locked for a moment: not the same as broken
            self.data = got if isinstance(got, dict) else {}
        except OSError:  # its WSL is stopped, or the file is locked
            got, self.readable = None, False
        self.is_off = self.readable and settings_check.is_off(got, error)
        self.ignored = settings_check.not_active(self.shown) if self.is_off else None
        self.denied = _denied(self.data)
        self.managed: list[dict] = []
        try:
            self.managed = [settings_check.in_effect(p, managed=True) for p in retention.managed_files(h)] if known else []
        except OSError:
            pass
        self.rules = _deny(self.data) if not self.is_off else []

    def has(self, name: str) -> bool:
        return name in self.denied

    def unclear(self, came: str, rows: list[dict]) -> bool:
        """Do entries by address or command exist that may be about this server? Claude Code matches them
        with wildcards and variables, on values wellkept doesn't show, so it doesn't guess."""
        if came == "built-in":
            return False
        kinds = {k for i in rows for k, field in (("serverUrl", "url"), ("serverCommand", "command")) if i["detail"].get(field)}
        kinds = kinds or ({"serverUrl"} if came == "claude.ai" else {"serverUrl", "serverCommand"})
        lists = [d.get("deniedMcpServers") for d in ([] if self.is_off else [self.data]) + self.managed]
        return any(isinstance(e, dict) and kinds & e.keys() for entries in lists if isinstance(entries, list) for e in entries)

    def server(self, name: str, came: str, rows: list[dict]) -> tuple[str | None, str | None, str | None]:
        """(why it is off or None, what the switch would do, why there is no switch)"""
        if any(name in _denied(m) for m in self.managed):
            return "Turned off by your organisation", None, None
        if not self.readable:
            return None, None, "Its settings can't be read now."
        if came == "claude.ai" and (any(m.get("disableClaudeAiConnectors") is True for m in self.managed) or self.data.get("disableClaudeAiConnectors") is True and not self.is_off):
            return "Off with all claude.ai connectors (disableClaudeAiConnectors)", None, None
        if self.has(name):
            return None if self.is_off else f"Turned off in {self.shown}", "on", None
        if rows and all(i["detail"].get("off_for_me") for i in rows):
            return "Turned off for you in this project's settings", None, None
        plugins = self.data.get("enabledPlugins")
        if rows and not self.is_off and isinstance(plugins, dict) and all(plugins.get(i["detail"].get("plugin")) is False for i in rows):
            return "Its plugin is turned off", None, None
        return None, "off", None

    def tool(self, rule: str, offered: bool) -> dict:
        others = [r for r in self.rules if r != rule] + [r for m in self.managed for r in _deny(m)]
        mine, by = rule in self.rules, next((r for r in others if covers("deny", r, rule)), None)
        can = "unblock" if mine and not by else "block" if offered and self.readable and not by else None
        return {"blocked": by or (rule if mine else None), "can": can}


def _denied(data: dict) -> list[str]:
    entries = data.get("deniedMcpServers")
    return [e["serverName"] for e in entries if isinstance(e, dict) and isinstance(e.get("serverName"), str)] if isinstance(entries, list) else []


def _deny(data: dict) -> list[str]:
    rules = data["permissions"].get("deny") if isinstance(data.get("permissions"), dict) else None
    return [r for r in rules if isinstance(r, str)] if isinstance(rules, list) else []


def preview(homes: list[Home], db: Path, home: str, server: str, action: str, tool: str | None, store: writes.ConfirmStore) -> dict:
    """Only what build() offers right now, for a server and a tool it lists."""
    h = next((h for h in homes if h.id == home), None)
    if h is None:
        raise NotFound("no such home")
    wsl.check(h.root)
    s = next((s for s in build(homes, db)["servers"] if s["home"] == home and s["key"] == server), None)
    one = next((t for t in s["tools"] if t["name"] == tool), None) if s and tool else None
    if s is None or action != ((one or {}).get("can") if tool else s["can"]):
        raise NotFound("no such change for this server")
    rule = f"mcp__{server}__{tool}"

    def change(data: dict) -> dict:
        new = copy.deepcopy(data)
        if tool is None:
            _list(new, "deniedMcpServers", "deniedMcpServers", {"serverName": s["name"]}, add=action == "off")
            return new
        group = new.setdefault("permissions", {})
        if not isinstance(group, dict):
            raise writes.WriteRefused("permissions isn't the shape wellkept knows. Change it by hand.", "shape")
        _list(group, "deny", "permissions.deny", rule, add=action == "block")
        if not group:
            del new["permissions"]
        return new

    return settings_edit.preview_change(homes, home, h.config_dir / "settings.json", change, store)


def _list(group: dict, key: str, shown: str, entry, add: bool) -> None:
    """Puts one entry at the end of a list, or takes it out; an empty list goes too."""
    old = group.get(key, [])
    if not isinstance(old, list):
        raise writes.WriteRefused(f"{shown} isn't a list. Change it by hand.", "shape")
    new = [*(x for x in old if x != entry), *([entry] if add else [])]
    if new:
        group[key] = new
    else:
        group.pop(key, None)
