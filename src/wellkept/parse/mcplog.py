"""What Claude Code writes into a chat about MCP servers: the tools and instructions it was sent, which
servers failed or need a login, and the calls.

Measured with Claude Code 2.1.327-2.1.358:
- `deferred_tools_delta`: the names of tools that joined (`addedNames`, as sent in `addedLines`) or left;
  the few sent whole (`surfacedDefinitions`); servers by name in `failedMcpServers`, `needsAuthMcpServers`
  (newer versions only) and `pendingMcpServers`.
- `mcp_instructions_delta`: each server's instructions.
- `api-request-shape`: the tools sent whole with every request. Its `defer_loading` ones are not sent.
- A chat without tool search (`toolSearchAbsent`) sends every tool whole, so it says nothing about the
  usual cost: only the names are counted.
- A server turned off while a chat is open is listed as failed, "Blocked by enterprise managed policy".

Of a server only names and lengths are kept, never its instructions or the address in its error. Of a tool
that was sent whole, its description and inputs are kept too, for its drawer."""

import json
from dataclasses import dataclass

from wellkept.parse.common import no_passwords

SHAPE = b'{"type":"api-request-shape"'
DESCRIPTION, SHORT, MOST = 20_000, 2_000, 100  # letters of a tool's text, of an input's; inputs, choices


@dataclass
class Call:
    key: str  # the call's id: the same in a fork's copy
    ts: str
    copied: bool
    tool: str  # as Claude Code names it: mcp__<server>__<tool>


def _texts(v) -> list[str]:
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def _dicts(v) -> list[dict]:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _ours(names) -> list[str]:
    return [n for n in _texts(names) if n.startswith("mcp__")]


def _server(tool: str) -> str:
    return tool.split("__")[1]


def calls(d: dict, ts: str | None, copied: bool) -> list[Call]:
    msg = d.get("message")
    if d.get("type") != "assistant" or not ts or not isinstance(msg, dict):
        return []
    return [
        Call(b["id"], ts, copied, b["name"])
        for b in _dicts(msg.get("content"))
        if b.get("type") == "tool_use" and isinstance(b.get("id"), str) and isinstance(b.get("name"), str) and b["name"].startswith("mcp__")
    ]


def _clean(v, cap: int) -> str:
    return no_passwords(v[: cap + 10_000])[:cap].strip() if isinstance(v, str) else ""


def described(t: dict) -> dict | None:
    """A tool as it was sent whole: the server's own words, with known keys hidden."""
    if not (text := _clean(t.get("description"), DESCRIPTION)):
        return None
    schema = t.get("input_schema")
    props = schema.get("properties") if isinstance(schema, dict) else None
    needed = _texts(schema.get("required")) if isinstance(schema, dict) else []
    inputs = []
    for name, p in list(props.items())[:MOST] if isinstance(props, dict) else []:
        p = p if isinstance(p, dict) else {}
        kinds = [k for k in (p.get("type") if isinstance(p.get("type"), list) else [p.get("type")]) if isinstance(k, str) and k != "null"]
        choices = p.get("enum") if isinstance(p.get("enum"), list) else []
        inputs.append({
            "name": _clean(name, SHORT), "type": _clean(kinds[0], 40) if len(kinds) == 1 else "", "required": name in needed,
            "description": _clean(p.get("description"), SHORT), "choices": [_clean(str(c), 200) for c in choices[:MOST] if c is not None],
        })  # fmt: skip
    return {"description": text, "inputs": inputs, "size": len(json.dumps(t, ensure_ascii=False))}


class McpLog:
    """Takes a chat's lines one by one."""

    def __init__(self) -> None:
        self.calls: list[Call] = []
        self._tools: dict[str, tuple[str, int]] = {}  # tool -> (when, letters its name took)
        self._loaded: dict[str, int] = {}  # tool sent whole -> letters, as the latest request had it
        self._surfaced: dict[str, int] = {}  # tool sent whole once, in the chat itself
        self._whole_tools: dict[str, tuple[str, dict]] = {}  # tool -> (when, its definition), the latest
        self._left: set[str] = set()  # servers that dropped out: the next tools they bring replace the old
        self._plain = False  # no tool search in this chat
        self._told: dict[str, tuple[str, int]] = {}  # server -> (when, letters of its instructions)
        self._state: dict[str, tuple[str, str, str | None]] = {}  # server -> (when, failed | login, code)
        self._names: set[str] = set()  # servers as Claude Code shows them

    def line(self, d: dict, ts: str | None, copied: bool) -> None:
        if not ts:
            return
        self.calls += calls(d, ts, copied)
        a = d.get("attachment")
        if d.get("type") == "attachment" and isinstance(a, dict):
            if a.get("type") == "deferred_tools_delta":
                self._delta(a, ts)
            elif a.get("type") == "mcp_instructions_delta":
                names, blocks = a.get("addedNames"), a.get("addedBlocks")
                for name, text in zip(names, blocks) if isinstance(names, list) and isinstance(blocks, list) else []:
                    if isinstance(name, str) and isinstance(text, str):
                        self._told[name] = (ts, len(text))
                        self._names.add(name)
        elif d.get("type") == "api-request-shape" and isinstance(d.get("shape"), dict):
            tools = [t for t in _dicts(d["shape"].get("tools")) if isinstance(t.get("name"), str) and t["name"].startswith("mcp__")]
            here = {_server(t["name"]) for t in tools}
            self._loaded = {n: size for n, size in self._loaded.items() if _server(n) not in here}
            for t in tools:
                self._whole_tools[t["name"]] = (ts, t)
                if not t.get("defer_loading"):
                    self._whole(self._loaded, t["name"], t, ts)

    def _whole(self, into: dict[str, int], name: str, definition, ts: str) -> None:
        into[name] = len(json.dumps(definition, ensure_ascii=False))
        self._tools.setdefault(name, (ts, 0))

    def _delta(self, a: dict, ts: str) -> None:
        self._plain = self._plain or a.get("toolSearchAbsent") is True
        self._gone(_ours(a.get("removedNames")), ts)
        self._back(_ours(a.get("addedNames")) + _ours(a.get("surfacedNames")) + _ours(a.get("readdedNames")))
        names, lines = _texts(a.get("addedNames")), _texts(a.get("addedLines"))
        lines = lines if len(lines) == len(names) else names
        for name, sent in zip(names, lines):
            if name.startswith("mcp__"):
                self._tools[name] = (ts, len(sent) + 1)
        for name in _ours(a.get("surfacedNames")) + _ours(a.get("readdedNames")):
            self._tools[name] = (ts, len(name) + 1)
        for x in _dicts(a.get("surfacedDefinitions")):
            if isinstance(x.get("name"), str) and x["name"].startswith("mcp__"):
                self._whole(self._surfaced, x["name"], x.get("definition") or x, ts)
                if isinstance(x.get("definition"), dict):
                    self._whole_tools[x["name"]] = (ts, x["definition"])
        for x in _dicts(a.get("failedMcpServers")):
            if isinstance(x.get("name"), str):
                self._names.add(x["name"])
                if "managed policy" in str(x.get("error")):
                    continue  # turned off in settings: features/mcp.py reads that there
                code = x.get("errorCode")
                self._state[x["name"]] = (ts, "failed", str(code)[:40] if isinstance(code, (str, int)) else None)
        for name in _texts(a.get("needsAuthMcpServers")):
            self._state[name] = (ts, "login", None)
        self._names.update(_texts(a.get("pendingMcpServers")))

    def _gone(self, names: list[str], ts: str) -> None:
        """Tools that left. When a whole server drops out, what it had stays: that is what it costs. Its
        loaded tools aren't in the list then, so they don't count as "some are still here"."""
        going: dict[str, set[str]] = {}
        for n in names:
            going.setdefault(_server(n), set()).add(n)
        for server, out in going.items():
            if any(_server(n) == server and n not in out and n not in self._loaded and n not in self._surfaced for n in self._tools):
                for n in out:
                    for kept in (self._tools, self._loaded, self._surfaced):
                        kept.pop(n, None)
            else:
                self._left.add(server)
                for n in out:
                    self._tools.setdefault(n, (ts, len(n) + 1))

    def _back(self, names: list[str]) -> None:
        for server in {_server(n) for n in names} & self._left:
            self._left.discard(server)
            for n in [n for n in self._tools if _server(n) == server and n not in self._loaded]:
                del self._tools[n]
                self._surfaced.pop(n, None)

    def described(self) -> list[tuple[str, str, str]]:
        """For the index: (tool, when, JSON) of each tool this chat got whole."""
        return [(name, ts, json.dumps(d, separators=(",", ":"))) for name, (ts, t) in self._whole_tools.items() if (d := described(t))]

    def seen(self) -> str | None:
        """For the index: one JSON text per chat, None when it says nothing about servers."""
        if not (self._tools or self._told or self._state or self._names):
            return None
        loaded = {} if self._plain else {**self._surfaced, **self._loaded}
        tools: dict[str, dict[str, int]] = {}  # by time: hundreds of tools share one
        for name, (ts, n) in self._tools.items():
            tools.setdefault(ts, {})[name] = n or (0 if name in loaded else len(name) + 1)
        return json.dumps({"tools": tools, "loaded": loaded, "plain": self._plain, "told": self._told, "state": self._state, "names": sorted(self._names)}, separators=(",", ":"))
