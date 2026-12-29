"""The --- header of a skill or an agent, read the way Claude Code reads it (measured).

It isn't plain YAML: Claude Code puts quotes around many values that YAML would refuse ("Use when: ..."),
so a YAML reader would raise false alarms. The rules here give the same answer as Claude Code 2.1.358 for
206 test files (tests/fixtures/headers-2.1.358.json). When a form wasn't tried, nothing is said."""

import re

KEY = re.compile(r"""^(["']?)([^\s:#"'][^:"']*?)\1\s*:(?:\s+(.*))?$""")
BLOCK = re.compile(r"[|>][-+\d]*(\s+#.*)?")
BAD_ESCAPE = re.compile(r'\\[^0abtnvfre "/\\N_LPxuU\t]')
QUOTES = {'"': re.compile(r'"((?:[^"\\]|\\.)*)"(.*)', re.S), "'": re.compile(r"'((?:[^']|'')*)'(.*)", re.S)}
NOT_TEXT = re.compile(r"true|false|[-+]?[\d.]+(e[-+]?\d+)?", re.I)


def lines_of(text: str) -> list[str]:
    return re.split(r"\r\n|\n|\r", text.removeprefix("\ufeff"))


def read(text: str) -> tuple[dict[str, str], str | None, dict[str, str]]:
    """(fields, why Claude Code can't read the header, the fields that aren't text, as text)."""
    lines = lines_of(text)
    if not re.fullmatch(r"---[ \t]*", lines[0]):
        late = any(ln.strip() == "---" for ln in lines[1:5])
        return {}, "the --- must be on line 1" if late else "it has no --- header", {}
    end = next((i for i, ln in enumerate(lines) if i and ln.strip() == "---"), None)
    if end is None:
        return {}, "its --- header isn't closed", {}
    out, other, n = {}, {}, 1
    while n < end:
        at, ln = n + 1, lines[n]  # counted from 1, as an editor shows it
        n += 1
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        m = KEY.match(ln)
        if not m:
            return {}, f"line {at} of its header isn't `name: value`", {}
        key, value, more = m[2], (m[3] or "").strip(), []
        empty = not value or value.startswith("#")
        while n < end and (not lines[n].strip() or lines[n][0] in " \t" or (empty and lines[n].startswith("- "))):
            more.append(lines[n])
            n += 1
        got, why = _value("" if empty else value, more)
        if why:
            return {}, f"line {at} of its header {why}", {}
        other.pop(key, None)
        if got is None:
            other[key] = ", ".join(ln.strip().removeprefix("- ") for ln in more if ln.strip())
        elif NOT_TEXT.fullmatch(got) and (not value or value[0] not in "\"'|>"):
            other[key] = got
        out[key] = got or ""
    return out, None, other


def _value(value: str, more: list[str]) -> tuple[str | None, str | None]:
    """(the value, or None for a list or a group; what is wrong with it)."""
    joined = " ".join(ln.strip() for ln in more if ln.strip())
    if BLOCK.fullmatch(value):
        return joined, None
    if not value:
        first = next((ln.strip() for ln in more if ln.strip() and not ln.strip().startswith("#")), "")
        if first.startswith("- ") or KEY.match(first):
            return None, _nested(more)
        return joined, None
    if value[0] in QUOTES:
        m = QUOTES[value[0]].match(f"{value} {joined}")
        if not m:
            return None, "has a quote that isn't closed"
        if m[2].strip() and not m[2].lstrip().startswith("#"):
            return None, "has text after its closing quote"
        if value[0] == "'":
            return m[1].replace("''", "'"), None
        if BAD_ESCAPE.search(m[1].replace("\\\\", "")):
            return None, "has a \\ inside double quotes that isn't allowed there"
        return re.sub(r"\\(.)", lambda e: {"n": "\n", "t": "\t"}.get(e[1], e[1]), m[1]), None
    if re.match(r"[-?](\s|$)", value):
        return None, f'starts with "{value[0]} ": put the text in quotes'
    plain = re.split(r"\s#", value, maxsplit=1)[0].rstrip()
    if plain.endswith(":"):
        return None, 'ends with ":": put the text in quotes'
    if plain in ("~", "null", "Null", "NULL"):
        return "", None
    return f"{plain} {joined}".strip(), None


def _nested(more: list[str]) -> str | None:
    """Inside a list or a group Claude Code adds no quotes, so `a: b: c` breaks the whole header."""
    skip = None  # the indent of a `key: |` whose text follows
    for ln in more:
        indent = len(ln) - len(ln.lstrip())
        if not ln.strip() or (skip is not None and indent > skip):
            continue
        m = KEY.match(re.sub(r"^(- )+", "", ln.strip()))
        value = (m[3] or "").strip() if m else ""
        skip = indent if BLOCK.fullmatch(value) else None
        if value and value[0] not in "\"'[{#" and re.search(r":\s", value.split(" #")[0]):
            return 'has a second ":" further down: put that text in quotes'
    return None


def problem(kind: str, text: str, plugin: bool = False) -> str | None:
    """Why Claude never picks this skill or agent, in one line. None: nothing we know of."""
    fields, broken, other = read(text)
    if kind == "skill":
        if fields.get("disable-model-invocation", "").lower() not in ("", "false"):
            return None  # only you start it, so Claude needs no description
        if broken:
            return f"Claude can't see its description: {broken}"
        if not fields.get("description", "").strip():
            return "It has no description, so Claude only sees the first line of its text"
    if kind == "agent" and not plugin:  # a plugin's agent loads under its file name
        top = lines_of(text)[:20]
        if broken and not (any(ln.startswith("---") for ln in top) and any(ln.startswith("name") for ln in top)):
            return None  # notes kept beside the agents: Claude Code calls that documentation
        if broken:
            return f"Claude Code skips this agent: {broken}"
        name = fields.get("name", "").strip()
        for key in ("name", "description"):
            if not fields.get(key, "").strip():
                return f"Claude Code skips this agent: it has no {key}"
            if key in other:
                return f"Claude Code skips this agent: its {key} must be text, so put it in quotes"
        if name.startswith("-") or ":" in name or len(name) > 256:
            return 'Claude Code skips this agent: its name can\'t start with "-", hold ":" or be over 256 characters'
    return None
