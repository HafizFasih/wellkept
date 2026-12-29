"""The script a hook runs: which word of the command it is, and what its author wrote at the top.
Read as text, never run (tests/test_hook_script.py)."""

import re
from textwrap import dedent

from wellkept.parse.common import capped

SCRIPT = re.compile(r"\.(py|sh|bash|zsh|js|mjs|cjs|ts|mts|ps1|rb|pl|php|bat|cmd)$", re.I)
# What may stand before it. After any other program, a file is what that program works on.
STARTS = re.compile(
    r"python[\d.]*|uv|run|node|bun|deno|tsx|ts-node|bash|sh|zsh|dash|pwsh|powershell|cmd|ruby|perl|php"
    r"|env|exec|nohup|time|timeout|nice|sudo|command|\d+|-{1,2}\w.*|/c|bypass|\w+=.*", re.I)  # fmt: skip
CODE = re.compile(r"-c|-e|--eval|-m|-command", re.I)  # what follows is code or a module, not a file
NEXT = re.compile(r"&&|\|\|?|;|&")


def script(words: list[str]) -> str | None:
    """The word that names the script, as written. None: this command doesn't run one of its own."""
    runs, shell = True, False
    for w in words:
        w, end = (w[:-1], True) if w.endswith(";") and len(w) > 1 else (w, False)
        program = re.split(r"[\\/]", w)[-1].removesuffix(".exe").lower()
        if NEXT.fullmatch(w):
            runs, shell = True, False
            continue
        if runs and SCRIPT.search(w):
            return w
        if CODE.fullmatch(w) and not (shell and w == "-e"):  # sh -e only means: stop at an error
            runs = False
        elif not STARTS.fullmatch(program if not w.startswith("-") else w):
            runs = False
        shell = shell or program in ("sh", "bash", "zsh", "dash")
        if end:
            runs, shell = True, False
    return None


SKIP = re.compile(
    r"\s*$|#!|#.*coding[:=]|#\s*shellcheck|\s*['\"]use strict['\"];?\s*$|//\s*@ts-|(//|/\*)\s*(eslint|biome|prettier)-|@echo off|<\?php", re.I
)
SLASHES, BATCH = (r"//", r"/\*+(?P<t>.*?)(\*/|\Z)"), (r"(?:REM\b|::)", None)
STYLE = {  # how a comment line starts, and a block of them; "#" for the rest
    "py": ("#", r"[rRuU]?(\"\"\"|''')(?P<t>.*?)(\1|\Z)"),
    "ps1": ("#", r"<#(?P<t>.*?)(#>|\Z)"),
    "bat": BATCH, "cmd": BATCH,
    "js": SLASHES, "mjs": SLASHES, "cjs": SLASHES, "ts": SLASHES, "mts": SLASHES, "php": SLASHES,
}  # fmt: skip
LEGAL = re.compile(r"copyright|licen[sc]e|SPDX", re.I)


def note(name: str, text: str) -> str:
    """The comment a script starts with, in its author's words. "" when it starts with code."""
    lines = text.lstrip("\ufeff").splitlines()[:80]
    while lines and SKIP.match(lines[0]):
        lines.pop(0)
    top, kind = "\n".join(lines), name.rsplit(".", 1)[-1].lower()
    mark, block = STYLE.get(kind, ("#", None))
    if block and (m := re.match(block, top, re.S)):
        body = re.sub(r"(?m)^[ \t]*\*[ \t]?", "", m["t"]) if block.startswith("/") else m["t"]
        first, _, rest = body.partition("\n")
        body = f"{first.strip()}\n{dedent(rest)}"
    else:
        own = []
        for line in lines:
            if not (m := re.match(rf"[ \t]*{mark}+[ \t]?(.*)", line, re.I)):
                break
            own.append(m[1].rstrip())
        body = "\n".join(own)
    body = body.strip()
    if LEGAL.search(body.split("\n", 1)[0]):
        return ""
    shown = capped(body, 800)
    return shown.rstrip() + "…" if len(body) > 800 else shown
