"""Which instruction files Claude Code loads when it is started in a folder, in order.

Measured in the requests Claude Code 2.1.358 sent:
- The administrator's file, the user's CLAUDE.md and rules, then every folder from the top down to the
  start folder: CLAUDE.md, .claude/CLAUDE.md, rules, CLAUDE.local.md. An import comes right after the
  file that names it, four deep; no file loads twice.
- AGENTS.md loads only when no CLAUDE.md or CLAUDE.local.md is in the start folder or above it, unless
  one imports it or the "Project instructions" setting says otherwise.
- An import from a project's file to outside the *start folder* is asked about once in an interactive
  chat ("No" preselected) and dropped without a word after that, or with `claude -p`. The answer is in
  ~/.claude.json, which wellkept doesn't read for this.
"""

import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

from wellkept import fs, wsl
from wellkept.homes import DRIVE, Home, system
from wellkept.parse import settings_check
from wellkept.parse.common import frontmatter, missing, read_text, safe_dir

DEEP = 4  # imports of imports
LETTERS = 4  # to a token, the same estimate as on the chat page
CLAUDE = ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md")  # any of these switches AGENTS.md off
AGENTS = ("AGENTS.md", ".claude/AGENTS.md")
MANAGED = {
    "windows": "C:\\Program Files\\ClaudeCode\\CLAUDE.md",
    "macos": "/Library/Application Support/ClaudeCode/CLAUDE.md",
    "linux": "/etc/claude-code/CLAUDE.md",
}
# Imports are chosen by their ending, whatever is in the file. Measured by importing 248 endings in one
# chat (2.1.358): these loaded, and a name without an ending does too. The rest is left out.
ENDINGS = set("""md txt text rst adoc asciidoc org tex latex json yaml yml toml xml csv ini cfg conf config env
properties lock log diff patch html htm css scss sass less vue svelte astro hbs ejs pug jade erb js mjs cjs jsx
ts mts cts tsx py pyi pyw rb rake go rs java kt kts gradle scala sbt clj cljs cljc edn ex exs erl hrl hs lhs ml
mli elm dart lua pl pm php r swift c h cc cpp cxx hpp hxx cs sh bash zsh fish ps1 bat cmd sql graphql gql proto
cmake make makefile""".split())

# Files further down (below): how far to look for them.
MOST_FOLDERS = 400
SKIP = {"node_modules", "venv", "dist", "build", "out", "target", "vendor", "__pycache__", "site-packages"}

COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
IMPORT = re.compile(r"(?:^|(?<=[\s*_]))@((?:\\ |[^\s\\])+)", re.MULTILINE)


def strip_code(text: str) -> str:
    """Claude Code ignores @imports inside code blocks, inline code and comments."""
    text = COMMENT.sub("", re.sub(r"```.*?```", "", text, flags=re.DOTALL))
    out, code, in_list, blank = [], False, False, True
    for ln in text.split("\n"):  # a block indented by 4 after an empty line is code too, except in a list
        indented = ln.startswith(("    ", "\t"))
        if ln.strip():
            code = indented and not in_list and (code or blank)
            if not indented:
                in_list = bool(re.match(r"\s*([-*+]|\d+[.)])\s", ln)) or (in_list and ln.startswith(" "))
        blank = not ln.strip()
        out.append("" if code else ln)
    return re.sub(r"`[^`\n]*`", "", "\n".join(out))


def imports(text: str) -> list[str]:
    """The paths a file imports, as written, without a #heading. Only files Claude Code takes (ENDINGS)."""
    found = (m.group(1).replace("\\ ", " ").split("#")[0].rstrip(".,;:!?)*_\"'") for m in IMPORT.finditer(strip_code(text)))
    return [x for x in dict.fromkeys(found) if x and PurePosixPath(x).suffix[1:].lower() in ENDINGS | {""}]


def target(h: Home, file: Path, imp: str) -> Path:
    """Where an import leads. A linked file's imports start at the real file's folder."""
    if imp.startswith(("~", "/")) or DRIVE.match(imp):
        return h.local(imp)
    try:
        folder = (fs.resolve(file) if fs.is_symlink(file) else file).parent
    except OSError:
        folder = file.parent
    return Path(os.path.normpath(folder / imp))


def named(h: Home, file: Path, text: str) -> list[str]:
    """imports(), without the ones that are more likely a @name: no ending and no such file."""
    return [i for i in imports(text) if re.search(r"\.\w+$", i) or not missing(target(h, file, i))]


def tokens(text: str) -> int:
    """About how much Claude reads: without comments and the --- block, which Claude Code strips."""
    if text.startswith("---"):
        text = re.sub(r"\A---\r?\n.*?\n---[ \t]*(\r?\n|\Z)", "", text, flags=re.DOTALL)
    return round(len(COMMENT.sub("", text).strip()) / LETTERS)


def rules(folder: Path, seen: set[Path] | None = None) -> list[Path]:
    """Every .md file in a rules folder and its subfolders, linked ones too, by name. Claude Code takes
    them as the disk lists them, so their order among themselves can differ."""
    seen = set() if seen is None else seen  # a link can lead back to a folder above it
    if not _dir(folder) or _real(folder) in seen:
        return []
    seen.add(_real(folder))
    out = []
    for p in safe_dir(folder):
        if p.suffix == ".md" and _file(p):
            out.append(p)
        elif _dir(p):
            out += rules(p, seen)
    return out


def _dir(p: Path) -> bool:
    try:
        return fs.is_dir(p)
    except wsl.Stopped:
        raise
    except OSError:
        return False


def _file(p: Path) -> bool:
    try:
        return fs.is_file(p)
    except wsl.Stopped:
        raise
    except OSError:
        return False


def _has(d: Path, name: str) -> bool:
    """Is this file in the folder? The folder's listing answers for the ones that aren't there."""
    first = name.split("/")[0].lower()
    try:
        if all(p.name.lower() != first for p in fs.children(d)):
            return False
    except wsl.Stopped:
        raise
    except OSError:  # a folder we may enter but not list
        pass
    return _has(d / ".claude", name.removeprefix(".claude/")) if "/" in name else (_dir if name == "rules" else _file)(d / name)


def _text(p: Path) -> str | None:
    try:
        return read_text(p) if _file(p) else None
    except PermissionError:  # a credentials file
        return None


def any_case(p: Path | str) -> bool:
    """On a Windows drive, agents.md and AGENTS.md are the same file."""
    s = str(p)
    return bool(DRIVE.match(s) or re.match(r"/mnt/[A-Za-z](/|$)", s))


def _real(p: Path) -> Path:
    """The real path, only for comparing: small letters where the disk ignores case."""
    try:
        # A plain file's folder can still be a link: asked once for all its files.
        real = fs.resolve(p.parent) / p.name if fs.plain(p) else fs.resolve(p)
    except OSError:
        real = p
    return Path(str(real).lower()) if any_case(real) else real


def folders(h: Home, start: str) -> list[Path]:
    """From the top folder down to the start folder, without the root of the disk."""
    share = start.replace("\\", "/").startswith("//")  # a Windows project inside WSL: its disk is //wsl.localhost/<distro>
    p = PureWindowsPath(start) if share or DRIVE.match(start) else PurePosixPath(start)
    return [h.local(x.as_posix() if share else str(x)) for x in [*reversed(p.parents), p] if x != x.parent]


def _mode(h: Home) -> str:
    """The "Project instructions" setting. Claude Code reads it from the user's settings only."""
    data = settings_check.in_effect(h.config_dir / "settings.json")
    for name in ("cc-plugin-agents-md@builtin", "agents-md@builtin"):
        try:
            return str(data["pluginConfigs"][name]["options"]["instructionFiles"])
        except (KeyError, TypeError):
            continue
    return ""


class _Reader:
    def __init__(self, h: Home, start: Path):
        self.h, self.start = h, _real(start)
        self.files: list[dict] = []
        self.dropped: list[dict] = []
        self.later: list[dict] = []
        self.seen: set[Path] = set()

    def add(self, p: Path, own: bool = False, by: Path | None = None, depth: int = 0) -> bool:
        """One file and what it imports. own: the user's own file, which may import from anywhere."""
        text = _text(p)
        if text is None or _real(p) in self.seen:
            return False
        self.seen.add(_real(p))
        self.files.append(self.row(p, text, by, depth))
        for imp in imports(text) if depth < DEEP else []:
            to = target(self.h, p, imp)
            if not _file(to):
                continue
            if own or _real(to).is_relative_to(self.start):
                self.add(to, own, p, depth + 1)
            elif _real(to) not in self.seen and (out := _text(to)) is not None and all(d["path"] != self.h.display(to) for d in self.dropped):
                self.dropped.append(self.row(to, out, p, depth + 1))
        return True

    def row(self, p: Path, text: str, by: Path | None = None, depth: int = 0) -> dict:
        return {"path": self.h.display(p), "_file": p, "tokens": tokens(text), "by": self.h.display(by) if by else None, "depth": depth}

    def rules(self, folder: Path, own: bool = False) -> None:
        home = _real(folder.parent.parent)
        for p in rules(folder):
            text = _text(p)
            if text is None:
                continue
            seems = home / p.relative_to(folder.parent.parent)
            linked = _real(p) != (Path(str(seems).lower()) if any_case(seems) else seems)
            if linked and not own and not _real(p).is_relative_to(self.start):  # like an import from outside
                self.dropped.append(self.row(p, text))
            elif frontmatter(text).get("paths"):  # only when Claude works on a matching file
                self.later.append(self.row(p, text))
            else:
                self.add(p, own)


def loads(h: Home, start: str | None) -> dict:
    """What Claude Code loads when started in `start` (as that home writes it; None: any other folder).

    files: loaded, in order. dropped: imports outside the start folder. ignored: AGENTS.md files that
    don't load, and because of which file. later: rules for certain files. subfolder: what the imports
    of the start folder's own files add up to; started further down, they are the ones dropped.
    A row's _file is the real path: never sent to the page."""
    mode = _mode(h)
    chain = folders(h, start) if start else []
    r = _Reader(h, chain[-1] if chain else h.config_dir)
    r.add(h.local(MANAGED[system(h)]), own=True)
    if mode != "managed-only":
        r.add(h.config_dir / "CLAUDE.md", own=True)
        r.rules(h.config_dir / "rules", own=True)

    config = _real(h.config_dir)
    # The config folder is no project's .claude/, also for a project in the home folder.
    has = lambda d, f: _has(d, f) and (not f.startswith(".claude/") or _real(d / ".claude") != config)
    blocker = next((d / f for d in reversed(chain) for f in CLAUDE if has(d, f)), None)
    agents = mode == "claude-md-and-agents-md" or (mode not in ("claude-md", "managed-only") and blocker is None)
    before = len(r.files)
    for d in chain if mode != "managed-only" else []:
        for f in CLAUDE[:2]:
            if has(d, f):
                r.add(d / f)
        if has(d, ".claude/rules"):
            r.rules(d / ".claude" / "rules")
        if has(d, CLAUDE[2]):
            r.add(d / CLAUDE[2])
        for f in AGENTS if agents else ():
            if has(d, f):
                r.add(d / f)

    # Also when it was first met as an import from outside: it loads by itself.
    r.dropped = [f for f in r.dropped if _real(f["_file"]) not in r.seen]
    ignored = []
    for d in chain if not agents else []:
        for f in AGENTS:
            if has(d, f) and _real(d / f) not in r.seen and h.display(d / f) not in {x["path"] for x in r.dropped}:
                by_setting = mode == "managed-only"  # then no import helps
                beside = None if by_setting else next((d / c for c in CLAUDE if has(d, c)), None)
                because = None if by_setting else beside or blocker
                line = "@" + Path(os.path.relpath(d / f, beside.parent)).as_posix() if beside else None
                ignored.append({**r.row(d / f, _text(d / f) or ""), "because": h.display(because) if because else None, "_beside": beside, "line": line})
    inside = [f for f in r.files[before:] if f["depth"]]
    return {
        "files": r.files,
        "dropped": r.dropped,
        "ignored": ignored,
        "later": r.later,
        "own": len(r.files) > before or bool(r.dropped or ignored or r.later),
        "agents": agents,
        "tokens": sum(f["tokens"] for f in r.files),
        "subfolder": {"files": len(inside), "tokens": sum(f["tokens"] for f in inside)},
    }


def below(h: Home, start: str) -> dict:
    """Instruction files in folders under the start folder: they load when Claude opens a file there.
    There, only a CLAUDE.md in the same folder keeps an AGENTS.md from loading, not one further up.
    rule: only for certain files. whole: False when the project was too big to look through."""
    mode = _mode(h)
    if mode == "managed-only":
        return {"files": [], "whole": True}
    agents = loads(h, start)["agents"]
    found, look, left = [], [h.local(start)], MOST_FOLDERS
    top = True
    while look and left > 0:
        now, rest = look[:left], look[left:]
        listed = fs.each(safe_dir, now)
        left -= len(now)
        if not top:
            for d, inside in zip(now, listed):
                found += _nested(h, d, {p.name for p in inside}, agents, mode == "claude-md-and-agents-md")
        top = False
        look = rest + [p for inside in listed for p in inside if not p.name.startswith(".") and p.name not in SKIP and _folder(p)]
    return {"files": sorted(found, key=lambda f: f["path"]), "whole": not look}


def _nested(h: Home, d: Path, names: set[str], agents: bool, both: bool) -> list[dict]:
    """The instruction files of one subfolder."""
    has = lambda f: f.split("/")[0] in names and _file(d / f)
    claude = [d / f for f in CLAUDE if has(f)]
    # What those files bring in: their imports, and the file itself when it's a link.
    brought = {_real(target(h, f, i)) for f in claude for i in imports(_text(f) or "")} | {_real(f) for f in claude}

    def row(p: Path, loads: bool = True, rule: bool = False) -> dict:
        return {"path": h.display(p), "_file": p, "tokens": tokens(_text(p) or ""), "loads": loads, "rule": rule}

    out = [row(f) for f in claude]
    out += [row(d / f, both or (agents and not claude) or _real(d / f) in brought) for f in AGENTS if has(f)]
    if ".claude" in names:
        out += [row(p, rule=bool(frontmatter(_text(p) or "").get("paths"))) for p in rules(d / ".claude" / "rules")]
    return out


def _folder(p: Path) -> bool:
    try:
        return fs.is_dir(p) and not fs.is_symlink(p)
    except wsl.Stopped:
        raise
    except OSError:
        return False
