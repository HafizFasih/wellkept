"""Small defensive helpers shared by the parsers: never crash on a bad file."""

import io
import json
import os
import re
from pathlib import Path

from wellkept import fs, wsl
from wellkept.homes import DRIVE, big_drive

NEVER_OPEN = {".credentials.json"}  # never the login file

# scheme://user:password@host. Left alone: placeholders ($DB_PW, ${pw}, %PW%, <password>), a port, and a line
# break inside JSON (a backslash and an n). A quote or a / may be part of a password, up to the first @host.
_PLAIN = r"""(?:\\(?![nrt])|[^\s\\/'"<>`])"""
_ANY = r"""(?:\\(?![nrt])|[^\s\\"<>`])"""
URL_PASSWORD = re.compile(
    r"""(://[^\s/:@"'<>`]*:)"""
    r"""(?!(?:\$\{\w+\}|\$[A-Z][A-Z0-9_]*|%\w+%)(?:[@/?#\\'",]|\s|$))"""
    r"""(?!\d{1,5}(?:[/?#\\'",;)\]]|\s|$))"""
    rf"""(?:{_PLAIN}+(?=@)|{_ANY}+?(?:@{_PLAIN[:-2]}@])+)*(?=@[\w\[$]))"""
)
# Where a key can start: not inside a word. In JSON text a line break is a backslash and an n, which is no word.
_START = r"(?:(?<![A-Za-z0-9])|(?<=\\[nrt])|(?<=\\u[0-9a-fA-F]{4}))"
# Keys with a shape of their own: safe to look for in any text. The letters before each are what makes it one.
_KEY = re.compile(
    r"""sk-ant-[a-z]{3,8}\d\d-[\w-]{8,}|"""  # Anthropic: its start is enough, also inside a word
    + _START
    + r"""(?:sk-(?:ant|proj|svcacct|admin)-[\w-]{8,}"""  # Anthropic, OpenAI
    r"""|sk-(?=[\w-]*\d)[\w-]{20,}"""
    r"""|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|glpat-[\w-]{16,}"""
    r"""|(?:AKIA|ASIA)[A-Z0-9]{16}\b"""  # AWS key id
    r"""|AIza[\w-]{30,}|GOCSPX-[\w-]{20,}|ya29\.[\w-]{20,}"""  # Google
    r"""|[sr]k_(?:live|test)_\w{10,}|whsec_\w{20,}"""  # Stripe (pk_ is public)
    r"""|xox[abeoprs]-[\w-]{10,}|xapp-[\w-]{10,}|hooks\.slack\.com/services/[\w/]{10,}"""
    r"""|eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,}"""  # JWT
    r"""|\d{8,10}:AA[\w-]{30,}"""  # Telegram bot
    r"""|(?:npm|hf|gsk|sbp|sb_secret|npg|vcp|dop_v1|shpat)_(?=\w*\d)[A-Za-z0-9]{10,}\w*|SG\.[\w-]{16,}\.[\w-]{16,})"""
)
_HINT = re.compile(r"sk-|gh[pousr]_|github_pat_|glpat-|AKIA|ASIA|AIza|GOCSPX-|ya29|k_live_|k_test_|whsec_|xox|xapp-|hooks\.slack|eyJ|:AA|npm_|hf_|gsk_|sbp_|sb_secret_|npg_|vcp_|dop_v1_|shpat_|SG\.")
# A name, then its value. Only a value with a digit counts, or prose and code would lose words ("token: string").
_VALUE = r"""(?!\$|%|[<{(]|process\.|os\.|env\.|import\.)(?=[^\s"'`,;)}<>\\]*\d)[^\s"'`,;)}<>\\]{6,}"""
_NAMED = [
    re.compile(rf"""((?:password|passwd|passphrase)\\?["'`*]{{0,3}}[ \t]{{0,3}}[:=][ \t]{{0,3}}\\?["'`*]{{0,3}}){_VALUE}""", re.IGNORECASE),
    re.compile(rf"""((?:secret|token|api[ _-]?key|access[ _-]?key)\\?["'`*]{{0,3}}[ \t]{{0,3}}[:=][ \t]{{0,3}}\\?["'`*]{{0,3}})(?=[^\s"'`,;)}}<>\\]*[A-Za-z]){_VALUE}""", re.IGNORECASE),
    re.compile(rf"""((?:password|passwd|passphrase|token|secret|api[ _-]?key)[ \t]+is[ \t]+(?=["'`*]|[^\s]*[A-Za-z])\\?["'`*]{{0,3}}){_VALUE}""", re.IGNORECASE),
]
_NAME = re.compile(r"(?:passw|passphrase|secret|token|api[ _-]?key|access[ _-]?key)[\w\\\"'`* \t]{0,20}?(?:[:=]|is\b)", re.IGNORECASE)
_BEARER = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/-]{16,}")
# A private key, up to its END line if there is one. Hidden line by line, so that the text keeps its lines.
_PRIVATE = re.compile(r"(-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----)(.*?)(?=(-----END )|-----BEGIN |\Z)", re.DOTALL)
_BREAK = re.compile(r"(\\[nr]|\r|\n)")
_BEFORE = re.compile(r"""(?:[\s"'+,]|\\[t"])*(?:\d+(?:→|\t|\\t|[:|]))?(?:[\s"'+,>]|\\[t"])*""")  # indent, line number, quote marks
_KEY_LINE = re.compile(r"""(?:[A-Za-z0-9+/=]{20,}\s*)+[A-Za-z0-9+/=]*|[A-Z][A-Za-z-]+: .*|[A-Za-z0-9+/]*=|•••""")
_LONGEST = 16_000  # an 8,192-bit key with line numbers. More than that between BEGIN and END isn't one key
# An AWS secret has no letters of its own: exactly 40 characters that don't look like a path or a name.
_FORTY = re.compile(r"(?:(?<![\w/+.-])|(?<=\\[nrt])|(?<=\\u[0-9a-fA-F]{4}))[A-Za-z0-9+][A-Za-z0-9/+]{39}(?![\w/+=-]|\.\w)")
_LONG = re.compile(r"\b(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{32,}\b")
_ASSIGNED = re.compile(r"((?:api[_-]?key|token|secret|password)=)(?:\\(?![nrt])|[^\s&\"'\\])+", re.IGNORECASE)


# Letters per token, from leaving one server at a time out of the same chat (measured). Names are full of
# hyphens and underscores, so they take far more tokens than prose.
NAMES, TOLD = 1.83, 3.07

def _private(m: re.Match) -> str:
    whole = m[3] and len(m[2]) <= _LONGEST
    out, parts = [m[1]], _BREAK.split(m[2])
    for i, part in enumerate(parts):
        before = _BEFORE.match(part).group()
        rest = part[len(before) :]
        if i % 2 or not rest:
            out.append(part)
        elif whole or _KEY_LINE.fullmatch(rest.rstrip(" \t\"'+,\\")):
            out.append(before + "•••")
        else:  # no END line, and this is ordinary text again
            return "".join([*out, *parts[i:]])
    return "".join(out)


def _forty(m: re.Match) -> str:
    s = m.group()
    changes = len(re.findall(r"(?<=[a-z])[A-Z0-9]|(?<=[A-Z])[a-z0-9]|(?<=[0-9])[A-Za-z]", s))
    random = re.search(r"\d", s) and re.search(r"[a-z]", s) and re.search(r"[A-Z]", s) and changes >= 8 and not re.search(r"[a-z]{6}", s)
    return "•••" if random else s


def _never_open(path: Path) -> bool:
    if path.name.lower() in NEVER_OPEN:
        return True
    # Working out a real path is the slowest look there is, so only where the name can differ from the
    # real one: a link, or a Windows short name (CREDEN~1.JSO), stream (x:y) or ignored ending ("x. ").
    if fs.plain(path) and not re.search(r"[~:]|[. ]$", path.name):
        return False
    return Path(os.path.realpath(path)).name.lower() in NEVER_OPEN


def read_text(path: Path, limit: int = 2_000_000, keep: bool = True) -> str | None:
    """keep=False: not remembered during a page read either (a file that also holds account data)."""
    wsl.check(path)
    if _never_open(path):
        raise PermissionError("wellkept never opens credentials files")
    try:
        if keep:
            raw = fs.read_bytes(path, limit * 4)  # a character is at most 4 bytes
        else:
            with path.open("rb") as f:
                raw = f.read(limit * 4)
    except OSError:
        return None
    return io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="replace").read(limit)


def strict_json(text: str):
    """Like json.loads, but NaN and Infinity are errors, as they are for Claude Code."""

    def refuse(name: str):
        raise ValueError(f"{name} isn't JSON")

    return json.loads(text, parse_constant=refuse)


# Text cut in the middle of an emoji leaves half a character. Nothing that wants UTF-8 takes it: not SQLite, not
# the page. In a file it is an escape or, rarely, three bytes that no valid UTF-8 has.
_HALF = re.compile("[\ud800-\udfff]")


def whole(s: str) -> str:
    """The text with a replacement character for each half one."""
    return _HALF.sub("\ufffd", s)


class TooDeep(ValueError):
    """A line Python can't read, though it is whole: something in it is missing from what we show."""


def chat_line(raw: bytes, exact: bool = False):
    """One line of a chat file. Every way it can be unusable is a ValueError, also nested too deep.
    exact: half characters stay as they are, for a line that is written again (a fork)."""
    try:
        d = json.loads(raw)
        if not exact and (b"\\ud" in raw or b"\\uD" in raw or b"\xed" in raw):
            s = json.dumps(d, ensure_ascii=False)
            d = json.loads(whole(s)) if _HALF.search(s) else d
        return d
    except RecursionError:
        raise TooDeep("nested too deep") from None


def read_json(path: Path, bom_ok: bool = False) -> tuple[object | None, str | None]:
    """(data, None) / (None, "broken JSON: ...") / (None, None) when the file is absent.
    bom_ok: for settings files, where Claude Code accepts a BOM (measured)."""
    if not fs.is_file(path):
        return None, None
    text = read_text(path)
    if text is None:
        return None, "unreadable"
    try:
        return strict_json(text.removeprefix("\ufeff") if bom_ok else text), None
    except json.JSONDecodeError as e:
        return None, f"broken JSON (line {e.lineno}, column {e.colno})"
    except ValueError as e:
        return None, f"broken JSON ({e})"


def frontmatter(text: str) -> dict[str, str]:
    """Top-level `key: value` pairs of a --- block. Folded values (>, |) are joined."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out: dict[str, str] = {}
    key = None
    for ln in lines[1:]:
        if ln.strip() == "---":
            break
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", ln)
        if m:
            key, val = m.group(1), m.group(2).strip()
            out[key] = "" if val in (">", "|", ">-", "|-") else _scalar(val)
        elif key and ln.startswith((" ", "\t", "- ")):  # YAML also allows a list that isn't indented
            out[key] = (out[key] + " " + ln.strip()).strip()
    return out


def _scalar(val: str) -> str:
    """A one-line YAML value: "double" quotes undo \\ and \\" escapes, 'single' quotes undo ''."""
    if len(val) >= 2 and val[0] == val[-1] == '"':
        return re.sub(r'\\(.)', lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), val[1:-1])
    if len(val) >= 2 and val[0] == val[-1] == "'":
        return val[1:-1].replace("''", "'")
    return val


def no_passwords(s: str) -> str:
    """Passwords and keys, for a whole file on show. Not every long code: that would also hide its commit ids."""
    if "PRIVATE KEY" in s:
        s = _PRIVATE.sub(_private, s)
    if _HINT.search(s):  # one quick look first: most text has none of these
        s = _KEY.sub("•••", s)
    s = _FORTY.sub(_forty, s)
    if "earer" in s:
        s = _BEARER.sub(r"\1•••", s)
    if _NAME.search(s):
        for rx in _NAMED:
            s = rx.sub(r"\1•••", s)
    return URL_PASSWORD.sub(r"\1•••", s) if "://" in s else s


def redact(s: str) -> str:
    """The same, and any long code or key=value, in text that isn't a file (commands, chats, settings)."""
    return _LONG.sub("•••", _ASSIGNED.sub(r"\1•••", no_passwords(s)))


def capped(s: str, n: int) -> str:
    """Redact, then cut. Redacting a window well past the cap means a secret that crosses the
    cut is still matched whole (a cut token can be too short for the token patterns)."""
    return redact(s[: n + 10_000])[:n]


def missing(path: Path) -> bool:
    """True only when the file is surely not there. Windows refuses to follow a Linux link on C: (error
    1920), though the file works in WSL: a path that can't be checked is never called missing. Nor one in
    WSL behind a link (/bin is one): from Windows that just looks like no file."""
    try:
        return not fs.exists(path) and not behind_link(path)
    except OSError:
        return False


def behind_link(path: Path) -> bool:
    """In WSL, seen from Windows, and behind a link that Windows may not be able to follow."""
    return bool(wsl.distro_of(path)) and any(fs.is_link(p) for p in (path, *path.parents))


def is_folder(path: Path) -> bool:
    try:
        return fs.is_dir(path)
    except OSError:
        return False


def safe_dir(path: Path) -> list[Path]:
    try:
        return fs.children(path)
    except OSError:
        return []


def item(home, kind: str, scope: str, name: str, source: Path | str, project: str | None = None, uid: str = "", **detail) -> dict:
    """One inventory row. `source` is a display string or a path inside `home`."""
    import hashlib

    src = home.display(source) if isinstance(source, Path) else source
    # A file-per-item kind is named by its file alone, so renaming it in its header (an edit)
    # keeps its id: the page and undo still find it. Other kinds share a file (hooks, MCP servers).
    own_file = kind in ("skill", "agent", "command", "instructions") and isinstance(source, Path)
    # `uid` tells apart items that share a file and a name (two hooks in one group).
    tail = ("" if own_file else f"|{name}") + (f"|{uid}" if uid else "")

    def id_for(project: str | None, src: str) -> str:
        key = f"{home.id}|{kind}|{scope}|{project}|{src}" + tail
        return f"{home.id}:{kind}:{hashlib.sha1(key.encode()).hexdigest()[:12]}"

    # Claude Code can record one folder as c:/x and later as C:/x: the id is the same for both. Saves
    # made before that hold an id with the small letter, so Undo must still find the item by it.
    big_p, big_s = big_drive(project) if project else project, big_drive(src)
    small_p, small_s = (s[0].lower() + s[1:] if s and DRIVE.match(s) else s for s in (big_p, big_s))
    me = id_for(big_p, big_s)
    return {
        "id": me,
        "_old_ids": {id_for(small_p, big_s), id_for(small_p, small_s)} - {me},
        "home": home.id,
        "kind": kind,
        "scope": scope,
        "project": project,
        "name": name,
        "source": src,
        "detail": detail,
        "changed": None,  # seconds; only for what has a file (or a date) of its own
        "badges": [],
        # The real file, for "Show in folder". Server-side only: build() strips it from the API.
        "_path": str(source) if isinstance(source, Path) else None,
    }


def badge(it: dict, text: str, level: str = "error") -> dict:
    it["badges"].append({"level": level, "text": text})
    return it
