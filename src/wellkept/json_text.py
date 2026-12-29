"""Put one entry into a list inside a JSON file, or one setting at its top, or take it out, as a text edit:
every other byte stays.

Settings files are also written by hand, so rewriting one with json.dumps would change its spacing.
The text is only searched for where things are; the result is parsed again and must be exactly the
expected data, or nothing is changed (ValueError)."""

import copy
import json
import re

_WS = re.compile(r"[ \t\r\n]*")
_DECODER = json.JSONDecoder()


def _skip(s: str, i: int) -> int:
    return _WS.match(s, i).end()


def _children(s: str, i: int) -> tuple[list[tuple[str | None, int, int, int]], int]:
    """Of the object or list that starts at i: [(key, where the member starts, its value, its end)], and
    where the closing bracket is."""
    is_obj, out = s[i] == "{", []
    j = _skip(s, i + 1)
    while s[j] not in "}]":
        start, key = j, None
        if is_obj:
            key, j = _DECODER.raw_decode(s, j)
            j = _skip(s, _skip(s, j) + 1)  # past the colon
        _, end = _DECODER.raw_decode(s, j)
        out.append((key, start, j, end))
        j = _skip(s, end)
        if s[j] == ",":
            j = _skip(s, j + 1)
    return out, j


def _line_indent(s: str, i: int) -> str | None:
    """The white space before position i when it is the first thing on its line, else None."""
    head = s[s.rfind("\n", 0, i) + 1 : i]
    return head if head.strip(" \t") == "" and "\n" in s[:i] else None


def _parse(text: str) -> dict:
    def once(pairs):  # with a name used twice, an edit could land in the one that doesn't count
        d = dict(pairs)
        if len(d) != len(pairs):
            raise ValueError("a name is used twice")
        return d

    data = json.loads(text, object_pairs_hook=once)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def add(text: str, path: list[str], entry: dict) -> str:
    """`entry` as the last one of the list at `path` (names of objects inside each other; made when missing)."""
    want = _parse(text)
    d = want
    for k in path[:-1]:
        d = d.setdefault(k, {})
        if not isinstance(d, dict):
            raise ValueError(f"{k} isn't an object")
    last = d.setdefault(path[-1], [])
    if not isinstance(last, list):
        raise ValueError(f"{path[-1]} isn't a list")
    last.append(entry)

    at = _skip(text, 0)
    outer, _ = _children(text, at)
    unit = next((x for _, start, _, _ in outer[:1] if (x := _line_indent(text, start))), "  ")
    value, left = entry, list(path)
    while left:  # go down as far as the names exist
        found = next((m for m in _children(text, at)[0] if m[0] == left[0]), None)
        if found is None:
            break
        at = found[2]
        left.pop(0)
    if left:  # build the missing part around the entry
        value = [entry]
        for k in reversed(left[1:]):
            value = {k: value}
    name = json.dumps(left[0]) + ": " if left else ""

    members, close = _children(text, at)
    nl = "\r\n" if "\r\n" in text else "\n"
    if members:
        ind = _line_indent(text, members[-1][1])
        where, before, after = members[-1][3], ",", ""
        if ind is None:
            before += " "
    else:  # {} or []: opened up, unless the file is one line
        depth = len(path) - len(left)
        ind = unit * (depth + 1) if "\n" in text or text.strip() == "{}" else None
        where, before, after = at + 1, "", ""
        if ind is not None:
            after, close_at = nl + unit * depth, close
            text = text[:where] + text[close_at:] if text[where:close_at].strip(" \t\r\n") == "" else text
    if ind is None:
        body = json.dumps(value, ensure_ascii=False)
    else:
        body = json.dumps(value, ensure_ascii=False, indent=unit).replace("\n", nl + ind)
        before += nl + ind
    new = text[:where] + before + name + body + after + text[where:]
    if _parse(new) != want:
        raise ValueError("the change didn't come out right")
    return new


def take_out(text: str, path: list[str], entry: dict) -> str | None:
    """Without `entry` (the last equal one); lists and objects left empty by that go too. None: not there."""
    data = _parse(text)
    want, d = copy.deepcopy(data), data
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    if not isinstance(d, list) or entry not in d:
        return None
    index = len(d) - 1 - d[::-1].index(entry)

    spots = [_skip(text, 0)]  # where each object or list on the way starts
    for k in path:
        spots.append(next(m for m in _children(text, spots[-1])[0] if m[0] == k)[2])
    target: str | int = index
    for depth in range(len(path), -1, -1):
        members, close = _children(text, spots[depth])
        n = target if isinstance(target, int) else next(i for i, m in enumerate(members) if m[0] == target)
        if len(members) > 1 or depth == 0:
            break
        target = path[depth - 1]
    if n > 0:
        a, b = members[n - 1][3], members[n][3]  # with the comma before it
    elif len(members) > 1:
        a, b = members[0][1], members[1][1]
    else:
        a, b = spots[depth] + 1, close

    d = want
    for k in path[:depth]:
        d = d[k]
    del d[target]
    new = text[:a] + text[b:]
    if _parse(new) != want:
        raise ValueError("the change didn't come out right")
    return new


def change(text: str, path: list[str], entry: dict, key: str, value) -> str | None:
    """`entry` (the last equal one) with another `value` for its `key`. None: not there."""
    want = _parse(text)
    d = want
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    if not isinstance(d, list) or entry not in d:
        return None
    index = len(d) - 1 - d[::-1].index(entry)
    d[index] = {**entry, key: value}
    at = _skip(text, 0)
    for k in path:
        at = next(m for m in _children(text, at)[0] if m[0] == k)[2]
    _, _, start, end = next(m for m in _children(text, _children(text, at)[0][index][2])[0] if m[0] == key)
    new = text[:start] + json.dumps(value, ensure_ascii=False) + text[end:]
    if _parse(new) != want:
        raise ValueError("the change didn't come out right")
    return new


def put(text: str, key: str, value) -> str:
    """`key` as the last setting at the top level. It must not be there yet."""
    want = _parse(text)
    if key in want:
        raise ValueError(f"{key} is there already")
    members, _ = _children(text, _skip(text, 0))
    one = json.dumps(key) + ": " + json.dumps(value, ensure_ascii=False)
    if members:
        at, ind = members[-1][3], _line_indent(text, members[-1][1])
        one = "," + (" " if ind is None else ("\r\n" if "\r\n" in text else "\n") + ind) + one
    else:
        at = _skip(text, 0) + 1
    new = text[:at] + one + text[at:]
    if _parse(new) != {**want, key: value}:
        raise ValueError("the change didn't come out right")
    return new


def drop(text: str, key: str) -> str:
    """Without the top-level setting `key`, which must be there."""
    want = _parse(text)
    del want[key]
    members, _ = _children(text, _skip(text, 0))
    i = next(i for i, m in enumerate(members) if m[0] == key)
    if i:
        a, b = members[i - 1][3], members[i][3]  # with the comma before it
    else:
        a, b = members[0][1], members[1][1] if len(members) > 1 else members[0][3]
    new = text[:a] + text[b:]
    if _parse(new) != want:
        raise ValueError("the change didn't come out right")
    return new
