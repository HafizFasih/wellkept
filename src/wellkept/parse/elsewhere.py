"""What of one home wouldn't work in the other: WSL -> Windows and back (measured with Claude Code 2.1.358).

Read from the text, never run. When it isn't certain, nothing is said. Paths and commands are named,
never rewritten. What was measured, for a hook that is meant to stop something:
- `python3` on Windows is a Microsoft Store placeholder (it ends with 49): the hook protects nothing.
- Python ends with 2 for a script that isn't there, and sh and bash for a script with Windows line
  endings on Linux. Claude Code takes 2 as "stop": every command it checks is blocked.
- anything else that can't start is let through without a word."""

import re
import shlex
from pathlib import Path, PurePosixPath, PureWindowsPath

from wellkept import fs, wsl
from wellkept.homes import Home
from wellkept.parse import header
from wellkept.parse.common import _never_open, missing, no_passwords, redact
from wellkept.parse.settings import _args, guard_script
from wellkept.parse.settings_check import GATES, KEYS

# A full path of the other system. Not a part of an address (https://x/home/y) or of a relative path (a/home/y).
LINUX = re.compile(r"(?<![\w.~:/$}%@-])/{1,2}(?:home|mnt|root|opt|srv|media)/[^\s\"'`<>()\[\]{},;|*]*")
WINDOWS = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:(?:\\|/(?!/))[^\s\"'`<>()\[\]{},;|*]*")
OWN = re.compile(r"~/\.claude/[\w./-]*[\w-]")
LISTED = ("CLAUDE.md", "skills", "agents", "commands", "output-styles", "rules", "hooks", "settings.json", "projects")  # have rows of their own
PYTHON3 = re.compile(r"(?:^|[\s`(>$;&|])python3(?=[\s`]|$)", re.MULTILINE)
SHELL = re.compile(r"\bpowershell +-\w|^ *```(?:powershell|ps1)\b|\$env:\w|%USERPROFILE%|\bcmd /c\b", re.IGNORECASE | re.MULTILINE)  # used, not only mentioned
RUNS = re.compile(r"\b(?:powershell|pwsh|cmd)\.exe\b", re.IGNORECASE)  # these start from WSL too
STORE = "python3 on Windows usually only opens the Microsoft Store; Python is called python there"
RESERVED = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)", re.IGNORECASE)


def side(h: Home) -> str:
    return "Windows" if h.windows else "WSL"


def foreign(dst: Home) -> re.Pattern:
    """Full paths that lead nowhere in this home."""
    return LINUX if dst.windows else WINDOWS


def _names(found: list[str]) -> str:
    found = list(dict.fromkeys(redact(x.rstrip(".:")) for x in found))
    return ", ".join(found[:2]) + (f" and {len(found) - 2} more" if len(found) > 2 else "")


def bad_name(rel: str) -> bool:
    """A file name Windows can't have. (Written from WSL it gets other letters there.)"""
    return any(re.search(r'[<>:"|?*\\\x00-\x1f]|[. ]$', part) or RESERVED.match(part) for part in rel.split("/"))


# --- hooks --------------------------------------------------------------------------------------


def _hook(h: dict, src: Home, dst: Home) -> tuple[str, str] | None:
    """(what happens, why)"""
    cmd = h.get("command")
    if h.get("type", "command") != "command" or not isinstance(cmd, str):
        return None
    if guard_script(h):
        return "guard", "one of wellkept's own guards, made for its own side"
    if h.get("shell") == "powershell":
        if not dst.windows:
            return "silent", "it runs in PowerShell, which WSL doesn't have"
        return ("silent", f"it names {_names(LINUX.findall(cmd))}") if LINUX.search(cmd) else None
    direct = isinstance(h.get("args"), list)  # started as a program, without a shell
    try:
        words = [cmd, *_args(h)] if direct else shlex.split(cmd)  # Claude Code uses a Bash-like shell on both sides
    except ValueError:
        return None
    if not direct and _several(cmd):
        return None  # a later part can still do the job, or change how it ends
    while words and re.match(r"\w+=", words[0]):
        words = words[1:]
    if not words:
        return None
    first, rest = words[0], words[1:]
    program = re.split(r"[\\/]", first)[-1].lower()
    script = next((w for w in rest if not w.startswith("-")), None)
    if dst.windows:
        if re.fullmatch(r"python3(\.\d+)?", program):
            return "silent", STORE
        if first.startswith("/") and (direct or LINUX.match(first)):
            return "silent", f"{redact(first)} isn't a program on Windows"
    else:
        if WINDOWS.match(first):
            return "silent", f"{redact(first)} isn't a program on WSL, where C:\\ is /mnt/c/"
        if program in ("cmd", "powershell", "py"):
            return "silent", f"{program} isn't a program on WSL"
        if program == "python":
            return "silent", "python is often not a program on WSL; it is called python3 there"
        if program.endswith(".exe"):
            return None  # Windows programs run from WSL too, and take Windows paths
    python, shell = re.fullmatch(r"python[\d.]*", program), program in ("sh", "bash", "dash")
    if (python or shell) and script and not (shell and "-c" in rest):
        ends = "blocks" if python else "silent"
        if foreign(dst).match(script) or not dst.windows and re.search(r"%\w+%", script):
            return ends, f"its script {redact(script)} isn't a place on {side(dst)}"
        if own := _own_script(script, src, dst):
            return (ends if own[0] == "gone" else "blocks" if shell else ""), own[1]
    elif own := _own_script(first, src, dst):
        return "silent", own[1]
    return None


def _several(cmd: str) -> bool:
    """More than one command: a; b, a || b, a | b, or two lines."""
    parts = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    parts.whitespace_split, parts.commenters = True, ""
    return "\n" in cmd.strip() or any(set(x) <= set(";|&()") for x in parts if x)


def _own_script(word: str, src: Home, dst: Home) -> tuple[str, str] | None:
    """A script in the home folder: is it on the other side too, and could it run there?"""
    if not re.match(r"~/|\$\{?HOME\}?/|%USERPROFILE%", word):
        return None
    gone = missing(dst.local(word))
    if not dst.windows and word.endswith((".sh", ".bash")) and _windows_lines((src if gone else dst).local(word)):
        return "crlf", f"its script {redact(word)} has Windows line endings, which Linux can't run"
    if gone:
        return "gone", f"its script {redact(word)} isn't there"
    return None


def _windows_lines(p: Path) -> bool:
    if _never_open(p):  # never the login file
        return False
    try:
        return b"\r\n" in fs.read_bytes(p, 2_000_000)
    except wsl.Stopped:
        raise
    except OSError:
        return False


SAYS = {  # (can it stop something?, what happens): (if it were there, it is there)
    (True, "blocks"): ("would block every command it checks", "blocks every command it checks"),
    (True, "silent"): ("would protect nothing, without an error", "protects nothing, without an error"),
    (False, "blocks"): ("would fail every time", "fails every time"),
    (False, "silent"): ("wouldn't run", "doesn't run"),
}


def hook(h: dict, event: str, src: Home, dst: Home, there: bool = False) -> dict | None:
    """What a hook of `src` would do in `dst`: {effect, level, text}. None: no reason found against it.
    `there`: `dst` has it already."""
    got = _hook(h, src, dst)
    if not got or not got[0]:
        return None
    effect, why = got
    if effect == "guard":
        return {"effect": effect, "level": "note", "text": f"This is one of wellkept's own guards. A copy would protect nothing on {side(dst)}, so make it there instead."}
    what = SAYS[event in GATES, effect][there]
    return {"effect": effect, "level": "bad", "text": f"On {side(dst)} it {what}: {why}."}


# --- MCP servers --------------------------------------------------------------------------------


def server(cfg: dict, dst: Home) -> str | None:
    """Why this MCP server can't start there."""
    cmd = cfg.get("command")
    if not isinstance(cmd, str) or not cmd:
        return None  # an address works from both sides
    program = re.split(r"[\\/]", cmd)[-1].lower()
    if dst.windows:
        if cmd.startswith(("/", "~")):
            return f"{redact(cmd)} is a Linux program"
        if re.fullmatch(r"python3(\.\d+)?", program):
            return STORE
    else:
        if WINDOWS.match(cmd):
            return f"{redact(cmd)} isn't a program on WSL, where C:\\ is /mnt/c/"
        if program in ("cmd", "powershell", "py"):
            return f"{program} isn't a program on WSL ({program}.exe is)" if program != "py" else "py isn't a program on WSL"
        if program.endswith(".exe"):
            return None
    named = [m for a in _args(cfg) for m in foreign(dst).findall(a)]
    return f"it is started with {_names(named)}, which leads nowhere on {side(dst)}" if named else None


# --- text ---------------------------------------------------------------------------------------


def text(t: str, src: Home, dst: Home, commands: bool = True) -> list[str]:
    """What a skill, agent, command, instruction file or note names that isn't in `dst`."""
    out = []
    if paths := foreign(dst).findall(t):
        out.append(f"Names {_names(paths)}, which leads nowhere on {side(dst)}.")
    own = [p for p in dict.fromkeys(OWN.findall(t)) if p.split("/")[2] not in LISTED]
    if gone := [p for p in own if not missing(src.local(p)) and missing(dst.local(p))]:
        out.append(f"Names {_names(gone)}, which {'is' if len(gone) == 1 else 'are'}n't on {side(dst)}.")
    if commands:
        if dst.windows and PYTHON3.search("\n".join(ln for ln in t.splitlines() if not ln.startswith("#!"))):
            out.append(f"Uses {STORE.replace('python3 on', 'python3, which on', 1)}.")
        if not dst.windows and SHELL.search("\n".join(ln for ln in t.splitlines() if not RUNS.search(ln))):
            out.append("Uses PowerShell or cmd, which WSL doesn't have.")
        if "hooks" in header.read(t)[0] or re.search(r"\A---\r?\n(?:.*\n)*?hooks:", t.split("\n---", 1)[0] + "\n"):
            out.append(f"Sets up hooks in its header. Check that they work on {side(dst)}.")
    return [no_passwords(x) for x in out]


# --- settings -----------------------------------------------------------------------------------

NEVER = re.compile(r"env|pluginConfigs|sshConfigs|sshHost\w+|inferenceIdpOidc|forceLogin\w+|processWrapper|\w*Helper|aws\w+|gcp\w+|claudeMd|httpHookAllowedEnvVars")
RISKY = ("skipDangerousModePermissionPrompt", "skipAutoPermissionPrompt", "enableAllProjectMcpServers", "disableAllHooks", "permissions.allow")
ONE_SIDE = ("defaultShell", "wslInheritsWindowsSettings", "disableWindowsBashCommandSplit")
# Text, lists and groups that mean the same everywhere. Settings that are only true/false, a number or a fixed word are taken from the list.
PLAIN = {
    "theme", "model", "advisorModel", "fallbackModel", "availableModels", "modelSettings", "modelOverrides", "modelPicker", "modelPricing", "teammateDefaultModel", "effortLevel", "maxEffortLevel",
    "language", "outputStyle", "agent", "attribution", "editorMode", "keybindingFlavor", "vimInsertModeRemaps", "viewMode", "timeFormat", "timeZone", "spellcheck", "spinnerVerbs", "spinnerTipsOverride",
    "autoCompactWindow", "promptCacheTtl", "subagentPromptCacheTtl", "bashOutputMaxChars", "taskOutputMaxChars", "maxProseWidth", "copyOnSelect", "copyFullResponse", "voice", "skillOverrides", "deniedMcpServers",
    "permissions.ask", "permissions.deny", "permissions.defaultMode",
}  # fmt: skip


def _strings(v) -> list[str]:
    if isinstance(v, dict):
        return [s for k, x in v.items() for s in (str(k), *_strings(x))]
    if isinstance(v, list):
        return [s for x in v for s in _strings(x)]
    return [v] if isinstance(v, str) else []


def setting(key: str, value) -> tuple[str, str | None]:
    """("copy", None), ("look", why) or ("never", why). `key`: "theme", or "permissions.deny"."""
    top, known = key.split(".")[0], KEYS.get(key, {})
    if NEVER.fullmatch(top) or known.get("managed"):
        return "never", "It can hold keys or a login, so wellkept shows no values and never copies it."
    if top in ("enabledPlugins", "extraKnownMarketplaces"):
        return "look", "Claude Code downloads what is named here. Install plugins with /plugin on the other side."
    if key in ONE_SIDE:
        return "look", "It is about one system only."
    if key in RISKY or key == "permissions.defaultMode" and value not in ("default", "manual", "plan"):
        return "look", "It lets Claude do more without asking, so set it by hand."
    words = _strings(value)
    if paths := [m for s in words for rx in (LINUX, WINDOWS) for m in rx.findall(s)]:
        return "look", f"It names {_names(paths)}, a place on one side only."
    want = set(known.get("want", ()))
    if key in PLAIN or want and (want <= {"boolean", "number"} or "one_of" in known):
        return "copy", None
    return "look", "It can hold paths or commands, so change it by hand."


def shown_name(p: str) -> str:
    """The last part of a path of either system."""
    return (PureWindowsPath(p) if "\\" in p or WINDOWS.match(p) else PurePosixPath(p)).name or p
