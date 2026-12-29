"""What Claude Code writes into a chat about hooks: the calls one stopped, and how long one took.

Measured with Claude Code 2.1.358:
- A stopped call: `permissionDecision` on the tool result's line. The text starts with
  `PreToolUse:Bash hook error: [<command>]: ` when the hook ended with 2; a hook that answers in JSON
  isn't named.
- A time: an attachment, but only when the hook printed something, failed or hit its time limit. Runs
  that print nothing and runs that block leave none. A chat's Stop hooks are different: every run is in
  a `stop_hook_summary` line, so their attachments would count twice.

A command can hold a key, so only its hash is kept."""

import hashlib
import re
from dataclasses import dataclass

# Only what Claude Code itself put between the brackets, so a hook's own words can't name a guard.
OURS = re.compile(r"\w+:\w+ hook error: \[(?:(?!\]: ).)*[\\/]hooks[\\/](wellkept-[a-z0-9-]{1,60}\.sh)\]: ", re.DOTALL)
RUNS = ("hook_success", "hook_non_blocking_error")


@dataclass
class Hook:
    key: str  # the same in a fork's copy: the call's id for a block, the line's for a run
    ts: str
    kind: str  # block | run
    copied: bool
    event: str | None = None
    command: str | None = None  # its hash
    ms: int | None = None
    timed_out: bool = False
    script: str | None = None  # the guard of ours that stopped it
    on: str | None = None  # what its matcher was compared with: a tool's name, or e.g. "startup"


def hashed(command: str) -> str:
    return hashlib.sha256(command.encode("utf-8", "surrogatepass")).hexdigest()[:24]


def _ms(v) -> int | None:
    return round(v) if type(v) in (int, float) and 0 <= v < 86_400_000 else None


class HookLog:
    """Takes a file's lines one by one."""

    def __init__(self) -> None:
        self.all: list[Hook] = []
        self._late: set[tuple] = set()  # Stop hooks cut off at their time limit: said just before the summary

    def line(self, d: dict, ts: str | None) -> None:
        if not ts:
            return
        t, copied = d.get("type"), "forkedFrom" in d
        if t == "user":
            self.all += _block(d, ts, copied)
        elif t == "attachment" and isinstance(a := d.get("attachment"), dict):
            self._ran(d, a, ts, copied)
        elif t == "system" and d.get("subtype") == "stop_hook_summary" and isinstance(d.get("uuid"), str):
            for n, i in enumerate(d["hookInfos"] if isinstance(d.get("hookInfos"), list) else []):
                if isinstance(i, dict) and isinstance(i.get("command"), str) and (ms := _ms(i.get("durationMs"))) is not None:
                    h = hashed(i["command"])
                    self.all.append(Hook(f"{d['uuid']}|{n}", ts, "run", copied, "Stop", h, ms, (str(d.get("toolUseID")), h) in self._late))

    def _ran(self, d: dict, a: dict, ts: str, copied: bool) -> None:
        event, command, name, ms = a.get("hookEvent"), a.get("command"), a.get("hookName"), _ms(a.get("durationMs"))
        late = a.get("type") == "hook_cancelled" and a.get("timedOut") is True
        if ms is None or not (late or a.get("type") in RUNS) or not all(isinstance(x, str) for x in (event, command, d.get("uuid"))):
            return
        h = hashed(command)
        if event == "Stop":
            if late:
                self._late.add((str(a.get("toolUseID")), h))
            return
        on = name[len(event) + 1 :] if isinstance(name, str) and name.startswith(event + ":") else None
        self.all.append(Hook(d["uuid"], ts, "run", copied, event, h, ms, late, on=on))


def _block(d: dict, ts: str, copied: bool) -> list[Hook]:
    why, msg = d.get("permissionDecision"), d.get("message")
    if not isinstance(why, dict) or why.get("decision") != "reject" or why.get("source") != "hook":
        return []
    content = msg.get("content") if isinstance(msg, dict) else None
    out = []
    for b in content if isinstance(content, list) else []:
        if isinstance(b, dict) and b.get("type") == "tool_result" and isinstance(b.get("tool_use_id"), str):
            text = b.get("content")
            ours = OURS.match(text) if isinstance(text, str) else None
            out.append(Hook(b["tool_use_id"], ts, "block", copied, script=ours[1] if ours else None))
    return out
