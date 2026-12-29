"""settings.json / settings.local.json, their hooks, and hook-script checks."""

import re
import shlex
from pathlib import Path

from wellkept import fs
from wellkept.parse import hook_script, settings_check
from wellkept.parse.common import badge, item, missing, read_json, read_text, redact
from wellkept.parse.hooklog import hashed

# Tokens in a command that point at a file we can check.
PATHLIKE = re.compile(
    r"^(?:[~/]|\$\{?HOME\}?|%USERPROFILE%|\$\{?CLAUDE_(?:PLUGIN_ROOT|PROJECT_DIR)\}?|[A-Za-z]:[\\/])"
)


def settings_file(
    home, path: Path, scope: str, project: str | None = None
) -> tuple[dict | None, list[dict]]:
    """(parsed settings or None, inventory items for the file and its hooks)."""
    data, err = read_json(path, bom_ok=True)
    if data is None and err is None:
        return None, []
    it = item(home, "settings", scope, path.name, path, project, own_settings=True)
    if err or not isinstance(data, dict):
        it["detail"]["off"] = {"hooks": None, "rules": None}  # what is in it can't be read
        return None, [badge(it, settings_check.OFF + err if err else settings_check.problems(data)[0]["text"])]
    it["detail"] |= {
        "keys": sorted(data),
        "env_names": sorted(data.get("env") or {})
        if isinstance(data.get("env"), dict)
        else [],  # names only
    }
    found = settings_check.problems(data)
    for p in found:
        if p["level"] == "error":
            badge(it, p["text"])
    it["detail"]["notes"] = [p["text"] for p in found if p["level"] == "note"]
    it["detail"]["fixes"] = [{"key": p["key"], "text": p["text"], "fix": p["fix"], "to": p.get("to")} for p in found if p["fix"]]
    own = hooks(home, data.get("hooks"), path, scope, project)
    if any(p["off"] for p in found):
        perms = data.get("permissions")
        lists = [perms.get(k) for k in ("allow", "ask", "deny")] if isinstance(perms, dict) else []
        it["detail"]["off"] = {"hooks": len(own), "rules": sum(len(x) for x in lists if isinstance(x, list))}
        for h in own:  # the file is the one thing to fix, so these get no badge of their own
            h["detail"]["off"] = settings_check.not_active(home.display(path))
            h["badges"] = []
    return data, [it] + own


def hooks(
    home,
    cfg,
    source: Path,
    scope: str,
    project: str | None,
    plugin_root: Path | None = None,
) -> list[dict]:
    items = []
    if not isinstance(cfg, dict):
        return items
    for event, groups in cfg.items():
        for gi, g in enumerate(groups if isinstance(groups, list) else []):
            if not isinstance(g, dict):
                continue
            for hi, h in enumerate(g["hooks"] if isinstance(g.get("hooks"), list) else []):
                if not isinstance(h, dict):
                    continue
                cmd = shown_command(h)
                it = item(
                    home,
                    "hook",
                    scope,
                    redact(f"{event} · {g.get('matcher') or '*'}"),
                    source,
                    project,
                    uid=f"{event}|{gi}|{hi}",
                    event=event,
                    matcher=redact(str(g.get("matcher") or "*")),
                    type=h.get("type"),
                    command=redact(cmd),
                    timeout=h.get("timeout"),
                )
                it["_command"] = hashed(" ".join([str(h.get("command") or ""), *_args(h)]))  # as chats name it (hooklog)
                it["_matcher"], it["_plugin"] = g.get("matcher"), str(plugin_root) if plugin_root else None
                it["_program"] = str(h.get("command") or "")
                it["_async"] = in_background(h)
                it["_loc"] = [event, gi, hi]  # where it sits in the file (server-side, for Remove)
                if guard := guard_script(h):  # one of wellkept's own: managed under Guards
                    it["detail"]["guard"] = guard.replace("\\", "/").rsplit("/", 1)[-1]
                it["detail"] |= about(home, h, project, plugin_root)
                for missing in missing_paths(home, h, project, plugin_root):
                    badge(it, redact(f"script not found: {missing}"))
                if why := costly(h):
                    badge(it, why, "warn")
                items.append(it)
    return items


def about(home, h: dict, project: str | None, plugin_root: Path | None) -> dict:
    """Its script's name and note, and its own condition (`if`). Only what is there."""
    out = {"only": redact(h["if"])} if isinstance(h.get("if"), str) and h["if"] else {}
    if not (word := hook_script.script(_words(home, h))) or guard_script(h):
        return out
    out["script"] = redact(re.split(r"[\\/]", word)[-1])
    try:
        p = _path(home, word, project, plugin_root)
        text = read_text(p, limit=20_000) if p and fs.is_file(p) else None
    except OSError:  # a stopped WSL, or a link to the login file
        text = None
    if text and (note := hook_script.note(p.name, text)):
        out["about"] = note
    return out


GUARD = re.compile(r"[\\/]hooks[\\/]wellkept-[a-z0-9-]{1,60}\.sh$")


def _args(h: dict) -> list[str]:
    args = h.get("args")
    return [a for a in args if isinstance(a, str)] if isinstance(args, list) else []


def guard_script(h: dict) -> str | None:
    """The script of a guard wellkept made, as its hook names it."""
    return next((a for a in _args(h) if GUARD.search(a)), None)


SPLIT = re.compile(r"[;&|()\n]+")
WRAPPERS = ("env", "timeout", "time", "exec", "nohup", "sudo", "command", "nice", "xargs", "if", "then", "else", "do", "while", "!", "{")
SHELLS = ("sh", "bash", "dash", "zsh", "powershell", "pwsh", "cmd")
WEB = ("curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm")


def in_background(h: dict) -> bool:
    return h.get("async") is True or h.get("asyncRewake") is True


def costly(h: dict) -> str | None:
    """What makes every run of this hook wait: npx, or a call to another machine. Read from the text of
    the command (never run), and only when that says it plainly. Not for hooks in the background."""
    if in_background(h):
        return None
    if h.get("type") == "http":
        host = _other_machine([h["url"]]) if isinstance(h.get("url"), str) else None
        return _calls(host) if host else None
    cmd = h.get("command")
    if not isinstance(cmd, str):
        return None
    return _costly_words([cmd, *_args(h)]) if h.get("args") else _costly_line(cmd)


def _calls(host: str) -> str:
    return f"Calls another machine ({redact(host)}) on every run, so Claude waits for the network"


def _costly_line(cmd: str) -> str | None:
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|()<>")
    lex.whitespace_split = True
    try:
        words = list(lex)
    except ValueError:
        return None
    part, skip = [], False
    for w in [*words, ";"]:
        if skip:
            skip = False  # the file of a redirect
        elif SPLIT.fullmatch(w):
            if why := _costly_words(part):
                return why
            part = []
        elif re.fullmatch(r"[<>&|]+", w):
            skip = True
        else:
            part.append(w)
    return None


def _costly_words(words: list[str]) -> str | None:
    """One command and its arguments."""
    n = 0
    if words[:1] == ["if"]:
        words = words[1:]
    if words[:1] == ["command"] and re.match(r"-\w*[vV]", "".join(words[1:2])):
        return None  # only asks whether it is there
    while n < len(words) and (re.match(r"\w+=", words[n]) or words[n] in WRAPPERS):
        n += 1
        while n < len(words) and words[n - 1] in WRAPPERS and re.match(r"-|\d", words[n]):  # its options, or the seconds
            words = [*words[: n], *words[n + 1 :]]
    if n == len(words):
        return None
    program = re.sub(r"\.(exe|cmd)$", "", re.split(r"[\\/]", words[n])[-1].lower())
    rest = words[n + 1 :]
    if program == "npx":
        return "Starts npx on every run: about 160 ms before it does anything, and it can download a package"
    if program in SHELLS:
        flag = next((i for i, w in enumerate(rest) if w.lower() in ("-c", "-command", "/c", "-lc")), None)
        return _costly_line(" ".join(rest[flag + 1 :] if program in ("powershell", "pwsh", "cmd") else rest[flag + 1 : flag + 2])) if flag is not None else None
    host = _other_machine(rest) if program in WEB else None
    return _calls(host) if host else None


def _other_machine(words: list[str]) -> str | None:
    for w in words:
        if m := re.match(r"https?://(?:[^/?#@\s]*@)?(\[[^\]]*\]|[^/?#:\s]+)", w):
            if "$" not in m[1] and "%" not in m[1] and not re.fullmatch(r"localhost|127\.[\d.]+|\[::1\]|0\.0\.0\.0", m[1]):
                return m[1]
    return None


def shown_command(h: dict) -> str:
    """One line for a hook, also when its parts are given one by one (`args`)."""
    if guard := guard_script(h):
        return f"wellkept guard: {guard}"
    return " ".join([str(h.get("command") or ""), *_args(h)])


def missing_paths(
    home, h: dict, project: str | None, plugin_root: Path | None
) -> list[str]:
    return [t for t in _words(home, h) if (p := _path(home, t, project, plugin_root)) and missing(p)]


def words(cmd: str, windows: bool) -> list[str]:
    try:
        found = shlex.split(cmd, posix=not windows)
    except ValueError:
        found = cmd.split()
    return [t.strip("\"'") for t in found]


def _words(home, h: dict) -> list[str]:
    cmd = str(h.get("command") or "")
    return [t.strip("\"'") for t in [cmd, *_args(h)]] if h.get("args") else words(cmd, home.windows)


def _path(home, t: str, project: str | None, plugin_root: Path | None) -> Path | None:
    """Where a word of the command points. None: it isn't a path, or where it starts isn't known."""
    if not PATHLIKE.match(t):
        return None
    if "CLAUDE_PLUGIN_ROOT" in t:
        return Path(str(plugin_root) + re.sub(r"^\$\{?CLAUDE_PLUGIN_ROOT\}?", "", t).replace("\\", "/")) if plugin_root else None
    if "CLAUDE_PROJECT_DIR" in t:
        return home.local(re.sub(r"^\$\{?CLAUDE_PROJECT_DIR\}?", lambda _: project, t)) if project else None
    return home.local(t)
