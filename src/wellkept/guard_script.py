"""The script a guard is: plain `sh` with one awk program, written from two kinds of rule.

How it starts (`argv`) matters more than what it does. In Claude Code exit code 2 blocks the call, and a
shell also ends with 2 when a script is missing or has a syntax error: then every Bash command would be
blocked. So only our own code 42 becomes 2, and anything else lets the command through."""

import hashlib
import json
import re
import shlex
from pathlib import Path

# Without its comments and indentation: on Windows the comments alone made awk start 50 ms later.
_LINES = (ln.strip() for ln in (Path(__file__).parent / "guard.awk").read_text(encoding="utf-8").splitlines())
AWK = "\n".join(ln for ln in _LINES if ln and not ln.startswith("#"))
STARTER = "trap '[ $? = 42 ] && exit 2; exit 0' EXIT; [ -f \"$0\" ] && [ -r \"$0\" ] && . \"$0\""
HEAD = "# wellkept guard: "
CHECK = "# check: "
WORD = re.compile(r"[A-Za-z0-9_@%+=:,./~^*?-]+")
MAX_STOPS = 10

SAY_ENV = "Don't print or commit .env files. Use .env.example for the names. To load one: set -a; . ./.env; set +a"

# Shown on the confirm screen. The tests run every `try`: it must really pass.
_GAPS = {
    "env": [
        {"show": "source .env; env", "note": "shows the values after loading", "try": "source .env; env"},
        {"show": "grep -r x .", "note": "searching a whole folder", "try": "grep -r KEY ."},
        {"show": "git add .", "note": "adds .env too when git doesn't ignore it", "try": "git add ."},
        {"show": "git commit -a", "note": "commits a .env that is already in git", "try": "git commit -am x"},
        {"show": "git log -p", "note": "old versions in git", "try": "git log -p"},
        {"show": "python app.py", "note": "a script that opens the file", "try": "python3 app.py"},
        {"show": 'f=.env; cat "$f"', "note": "a name kept in a variable", "try": 'f=.env; cat "$f"'},
    ],
    "command": [
        {"show": "./build.sh", "note": "a script that runs it", "try": "./build.sh"},
        {"show": "x=…; $x", "note": "a name kept in a variable", "try": "x=npm; $x install"},
        {"show": "python -c …", "note": "another program that starts it", "try": "python3 -c \"import os; os.system('npm i')\""},
        # `stop`: shown only when the guard has an option in it.
        {"show": "docker rm --force", "note": "another name for an option, here -f", "try": "docker rm --force x", "stop": ["docker rm -f"]},
    ],
}
ALLOWED = {"env": ["source .env", "KEY=$(grep KEY .env | cut -d= -f2)", "cut -d= -f1 .env"], "command": []}


def gaps(kind: str, stop: list[str] | None = None) -> list[dict]:
    """What the page says a guard can't stop. `stop`: only what goes for these commands."""
    option = stop is None or any(w.startswith("-") for s in stop for w in s.split())
    return [g for g in _GAPS[kind] if option or "stop" not in g]


def clean(kind: str, stop: list[str], say: str) -> tuple[list[str], str]:
    """The words as they go into the script. ValueError says what's wrong with them, for the page."""
    if kind not in _GAPS:
        raise ValueError("Pick what the guard is for.")
    say = say.strip()
    if not say or len(say) > 500 or not say.isprintable():
        raise ValueError("Write one line for Claude, up to 500 characters.")
    if kind == "env":
        return [], say
    stop = [" ".join(s.split(" ")).strip() for s in stop]
    if not stop or len(stop) > MAX_STOPS:
        raise ValueError(f"Name the command to stop (up to {MAX_STOPS}, with a comma between them).")
    for s in stop:
        words = s.split()
        if not words or len(s) > 200 or "\n" in s or not all(WORD.fullmatch(w) for w in words) or words[0].startswith("-"):
            raise ValueError("Write a plain command, like npm or git add -A: no quotes, pipes, ; or $.")
    return [" ".join(s.split()) for s in stop], say


def script(kind: str, stop: list[str], say: str) -> bytes:
    stop, say = clean(kind, stop, say)
    about = json.dumps({"kind": kind, "stop": stop, "say": say})  # one line, plain ASCII
    body = (
        f"{HEAD}{about}\n"
        "# Made by wellkept. Ends with 42 to stop a command; the settings entry turns that into a block.\n"
        "# Change or remove it in wellkept (Inventory, Guards): an edit here switches its check off.\n"
        f"LC_ALL=C KIND={kind} STOP={shlex.quote(chr(10).join(stop))} awk {shlex.quote(AWK)}\n"
        "[ $? = 42 ] || exit 0\n"
        f"printf '%s\\n' {shlex.quote(say)} >&2\n"
        "exit 42\n"
    ).encode()
    return b"#!/bin/sh\n" + f"{CHECK}{hashlib.sha256(body).hexdigest()}\n".encode() + body


def read(raw: bytes) -> dict | None:
    """What a script says it is. `whole`: every byte is as wellkept wrote it. None: not a guard of ours."""
    head = raw[:20_000].decode("utf-8", errors="replace").splitlines()[:3]
    if len(head) < 3 or not head[2].startswith(HEAD):
        return None
    try:
        about = json.loads(head[2][len(HEAD) :])
        out = {"kind": str(about["kind"]), "stop": [str(s) for s in about["stop"]], "say": str(about["say"])}
    except (ValueError, KeyError, TypeError):
        return None
    body = raw.split(b"\n", 2)[2]
    return {**out, "whole": raw.startswith(f"#!/bin/sh\n{CHECK}{hashlib.sha256(body).hexdigest()}\n".encode())}


def stale(raw: bytes, about: dict) -> bool:
    """Whole, but not what wellkept would write today: an older version made it."""
    try:
        return about["whole"] and raw != script(about["kind"], about["stop"], about["say"])
    except ValueError:
        return False


def argv(shell: str, path: str, windows: bool) -> list[str]:
    """How Claude Code starts it: no quoting is needed, because each part is its own argument."""
    return [shell, "-c", ("PATH=/usr/bin; " if windows else "") + STARTER, path]


def sample(about: dict) -> str:
    """A command this guard must stop: to see that it works."""
    return "cat .env" if about["kind"] == "env" else about["stop"][0]
