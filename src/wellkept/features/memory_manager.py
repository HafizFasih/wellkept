"""Every auto-memory note in every home, and its health.

Health is rules and counts, no AI:
  MEMORY.md index  <->  note files  <->  [[links]] between notes,
plus duplicates (same name in a folder, same text anywhere) and the load limit.
"""

import hashlib
import json
import re
import time
from pathlib import Path

from wellkept import fs, gitcheck, writes, wsl
from wellkept.features import memory_place
from wellkept.homes import Home
from wellkept.parse.claude_json import read_mcp
from wellkept.parse.common import missing, no_passwords, read_text, safe_dir
from wellkept.parse.instructions import named, strip_code, target as import_target
from wellkept.parse.memory import encode, ran_in  # noqa: F401  (encode: used through this module)

INDEX_LINE = re.compile(r"^\s*[-*]\s*\[([^\]]+)\]\(([^)\s]+)\)\s*(?:[—–-]+\s*(.*))?$")
LINK = re.compile(r"\[\[([^\]|#\n]+)(?:[|#][^\]\n]*)?\]\]")
MAX_LINES, MAX_BYTES = 200, 25_000  # what Claude Code loads of MEMORY.md


def _id(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:12]


def inside(mem: Path, p: Path) -> bool:
    """A real file in this memory folder: no symlinks, no paths that leave the folder."""
    try:
        return fs.is_file(p) and not fs.is_symlink(p) and fs.resolve(p).parent == fs.resolve(mem)
    except OSError:
        return False


def _unquote(v: str) -> str:
    """A YAML scalar as written: "double" quotes use backslash escapes, 'single' quotes double a '."""
    if len(v) >= 2 and v[0] == v[-1] == '"':
        try:
            return json.loads(v)  # YAML's double-quoted escapes match JSON's for the common ones
        except ValueError:
            return v[1:-1]
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    return v


def front_matter(text: str) -> tuple[dict[str, str] | None, str]:
    """(fields, body). Nested keys one level deep become 'parent.child'. None if no front matter."""
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None, text
    out: dict[str, str] = {}
    parent = key = None
    folded = False
    for ln in lines[1:end]:
        top = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", ln)
        sub = re.match(r"^\s+([A-Za-z0-9_-]+):\s*(.*)$", ln)
        if top:
            key, val = top.group(1), top.group(2).strip()
            folded = val in (">", "|", ">-", "|-")
            parent = key if val == "" else None
            out[key] = "" if folded else _unquote(val)
        elif sub and parent and not folded:
            key = f"{parent}.{sub.group(1)}"
            out[key] = _unquote(sub.group(2).strip())
        elif key and ln.startswith((" ", "\t")):
            out[key] = (out[key] + " " + ln.strip()).strip()
    return out, "\n".join(lines[end + 1 :]).lstrip("\n")


def canonical(folder_name: str) -> str:
    """Same project seen from WSL (-mnt-d-x) and Windows (D--x) gets the same key."""
    return re.sub(r"^-mnt-([a-zA-Z])-", r"\1--", folder_name).lower()


IMPORT_CAP = 64_000


def _inside(path: Path, root: Path) -> bool:
    try:
        fs.resolve(path).relative_to(fs.resolve(root))
        return True
    except (OSError, ValueError):
        return False


def _file_sha(p: Path) -> str:
    try:
        return hashlib.sha256(fs.read_bytes(p)).hexdigest()
    except OSError:
        return ""


def global_instructions(h: Home) -> dict:
    """What Claude Code loads in every project of this home: its global CLAUDE.md and @imports.

    An import's text is shown only for a .md file inside this home, under 64 KB; any other
    target (a key, a credentials file, a file elsewhere) is listed by its reference only.
    """
    path = h.config_dir / "CLAUDE.md"
    default = fs.resolve(h.config_dir) == fs.resolve(h.root / ".claude")
    out = {
        "home": h.id,
        "home_label": h.label,
        "file": "~/.claude/CLAUDE.md" if default else "CLAUDE.md in CLAUDE_CONFIG_DIR",
        "exists": False,
        "text": None,  # exact, for the editor
        "shown": None,
        "sha": "",  # hash of the file as read: an edit must name it (global_edit.preview)
        "lines": 0,
        "imports": [],
    }
    text = read_text(path) if fs.is_file(path) else None
    if text is None:
        return out
    try:
        raw = fs.read_bytes(path)
    except OSError:
        raw = b""
    out.update(exists=True, text=text, shown=no_passwords(text), lines=len(text.splitlines()), sha=hashlib.sha256(raw).hexdigest() if raw else "")
    for ref in named(h, path, text):
        target = import_target(h, path, ref)
        found = not missing(target)
        shown = None
        if found and target.suffix == ".md":
            try:
                if fs.is_file(target) and _inside(target, h.root) and target.stat().st_size <= IMPORT_CAP:
                    shown = read_text(target)
            except (OSError, PermissionError):
                shown = None
        out["imports"].append({"ref": ref, "found": found, "text": shown and no_passwords(shown)})
    return out


# The last full read, and where each of its notes is. In memory, never on disk: only to find a note
# without reading every folder again (memory_delete.locate, global_edit.preview_note).
_kept: dict[tuple[Home, ...], tuple[dict, dict[str, tuple[Home, Path]]]] = {}


def kept(homes: list[Home]) -> dict | None:
    return _kept.get(tuple(homes), (None, {}))[0]


def where(homes: list[Home], note_id: str) -> tuple[Home, Path, memory_place.Place] | None:
    """(home, file, its folder) of a note as last read. The caller checks the disk."""
    return _kept.get(tuple(homes), (None, {}))[1].get(note_id)


def build(homes: list[Home]) -> dict:
    at: dict[str, tuple[Home, Path, memory_place.Place]] = {}
    with fs.one_read():
        with wsl.noting() as seen:
            out = _build(homes, at)
        out["stopped"] = wsl.notes(seen)
    _kept.clear()  # one set of homes per run
    _kept[tuple(homes)] = (out, at)
    return out


def _build(homes: list[Home], at: dict) -> dict:
    def one(h: Home) -> tuple[list, list, list, dict, dict]:
        folders, notes, issues, mine = [], [], [], {}
        _, projects, _ = read_mcp(
            h.claude_json
        )  # project paths only, via the allowlist
        moves = _moves(h)

        def read(place: memory_place.Place) -> tuple[list, list, list]:
            got = ([], [], [])
            _folder(h, place, moves, *got, mine)
            return got

        for f, n, i in fs.each(read, memory_place.places(h, projects)):
            folders += f
            notes += n
            issues += i
        return folders, notes, issues, mine, global_instructions(h)

    folders, notes, issues, everywhere = [], [], [], []
    for h in homes:
        nothing = [], [], [], {}, None
        f, n, i, mine, text = wsl.last_known(("memory", h.id), h.root, lambda: one(h), nothing)
        # Copies: what follows writes into them, and the same ones may be needed again.
        folders += [dict(x) for x in f]
        notes += [{**x, "same_text_as": []} for x in n]
        issues += i
        at.update(mine)
        everywhere += [text] if text else []

    # Same project, memory in more than one home.
    by_key: dict[str, list[dict]] = {}
    for f in folders:
        by_key.setdefault(f["key"], []).append(f)
    has_notes = {n["folder"] for n in notes}
    for group in by_key.values():
        for f in group:
            f["twin_folders"] = [g["id"] for g in group if g is not f]
            if not any(g["id"] in has_notes for g in group):
                continue  # nothing to keep in sync
            for g in group:
                if g is not f:
                    issues.append(
                        _issue(
                            "info",
                            "twin-home",
                            f,
                            None,
                            f"This project also keeps memory in {g['home_label']}. The two don't sync.",
                        )
                    )

    # Same text in more than one note (anywhere, ignoring whitespace).
    by_text: dict[str, list[dict]] = {}
    for n in notes:
        norm = " ".join(front_matter(n["text"])[1].split())  # not n["body"]: passwords are hidden there
        if norm:
            by_text.setdefault(hashlib.sha1(norm.encode()).hexdigest(), []).append(n)
    for group in by_text.values():
        for n in group:
            n["same_text_as"] = [m["id"] for m in group if m is not n]
            if len(group) > 1:
                f = next(x for x in folders if x["id"] == n["folder"])
                issues.append(
                    _issue(
                        "info",
                        "same-text",
                        f,
                        n,
                        f"Same text as {len(group) - 1} other note{'s' if len(group) > 2 else ''}.",
                    )
                )

    levels = ("error", "warn", "info")
    return {
        "generated_at": time.time(),
        "folders": folders,
        "notes": notes,
        "issues": issues,
        "global": everywhere,
        "summary": {
            "folders": len(folders),
            "notes": len(notes),
            "issues": {lv: sum(1 for i in issues if i["level"] == lv) for lv in levels},
        },
    }


def _issue(level: str, code: str, folder: dict, note: dict | None, text: str) -> dict:
    return {
        "level": level,
        "code": code,
        "folder": folder["id"],
        "note": note["id"] if note else None,
        "text": text,
    }


def _moves(h: Home) -> dict[Path, str]:
    """{project folder: the newest move into its repo that can be undone}."""
    out = {}
    for d in sorted(safe_dir(writes.trash_root()), key=lambda d: d.name):
        m = writes.read_manifest(d)
        if isinstance(m, dict) and m.get("kind") == "repo-memory" and m.get("state") == "moved" and m.get("home") == h.id:
            out[h.local(str(m.get("project")))] = d.name
    return out


def _moved(h: Home, place: memory_place.Place, moves: dict) -> dict | None:
    if not place.moved:
        return None
    try:
        rel = place.mem.relative_to(h.local(place.project)).as_posix() if place.project else None
    except ValueError:
        rel = None  # outside the project
    return {
        "missing": not fs.is_dir(place.mem),
        "left": len(memory_place.left_in(place.old)) if place.old != place.mem else 0,
        "uncommitted": gitcheck.uncommitted(h, place.project, rel) if rel else None,
        "in_repo": rel,
        "undo": moves.get(h.local(place.project)) if place.project else None,
    }


def _folder(
    h: Home, place: memory_place.Place, moves: dict, folders: list, notes: list, issues: list, at: dict
) -> None:
    mem, name = place.mem, place.name
    project = place.project or ran_in(place.chats) or name
    f = {
        "id": f"{h.id}:mem:{_id(h.id, name)}",
        "home": h.id,
        "home_label": h.label,
        "project": project,
        "known_project": place.project is not None,
        "in_git": bool(place.project) and missing(h.local(place.project) / ".git") is False,
        "moved": _moved(h, place, moves),
        "key": canonical(name),
        "source": h.display(mem),
        "twin_folders": [],
    }
    index_path = mem / "MEMORY.md"
    index_text = read_text(index_path) if inside(mem, index_path) else None
    entries = []
    if index_text is not None:
        for n, ln in enumerate(index_text.lstrip("\ufeff").splitlines(), 1):
            m = INDEX_LINE.match(ln)
            if m:
                entries.append(
                    {
                        "line": n,
                        "title": no_passwords(m.group(1)),
                        "file": m.group(2).removeprefix("./"),
                        "hook": no_passwords((m.group(3) or "").strip()),
                        "found": inside(mem, mem / m.group(2)),
                    }
                )
    f["index"] = {
        "exists": index_text is not None,
        "lines": index_text.count("\n") + (0 if index_text.endswith("\n") else 1)
        if index_text
        else 0,
        "bytes": len(index_text.encode()) if index_text else 0,
        "entries": entries,
    }
    folders.append(f)

    files = [
        p
        for p in safe_dir(mem)
        if inside(mem, p) and p.suffix == ".md" and p.name != "MEMORY.md"
    ]
    if f["moved"] and (left := f["moved"]["left"]):
        issues.append(_issue("warn", "left-notes", f, None, f"{left} {'note is' if left == 1 else 'notes are'} still in this project's old folder, where Claude doesn't look now. A chat that was open while the notes moved saved {'it' if left == 1 else 'them'} there."))
    for other, old in place.unread:
        if n := len(memory_place.left_in(old)):
            issues.append(_issue("warn", "old-notes", f, None, f"{n} {'note' if n == 1 else 'notes'} of {other} {'is' if n == 1 else 'are'} in its old folder, where Claude doesn't look now: a setting sends its notes here instead."))
    if not place.moved and f["in_git"] and (n := sum(p.suffix == ".md" and p.name != "MEMORY.md" for p in safe_dir(h.local(place.project) / ".claude" / "memory"))):
        issues.append(_issue("warn", "repo-notes", f, None, f"{n} {'note is' if n == 1 else 'notes are'} in this repo's .claude/memory, but no setting points there, so Claude doesn't read {'it' if n == 1 else 'them'}."))
    if f["moved"] and f["moved"]["missing"]:
        issues.append(_issue("warn", "repo-missing", f, None, "A setting says this project's notes are in this folder, but it isn't there. Is the repo on another git branch?"))
        return
    if not files and index_text is None:
        issues.append(_issue("info", "empty", f, None, "Empty memory folder."))
        return
    if files and index_text is None:
        issues.append(
            _issue(
                "warn",
                "no-index",
                f,
                None,
                "No MEMORY.md, so Claude Code won't find these notes.",
            )
        )

    # Index checks.
    if f["index"]["lines"] > MAX_LINES or f["index"]["bytes"] > MAX_BYTES:
        issues.append(
            _issue(
                "warn",
                "index-too-long",
                f,
                None,
                f"MEMORY.md has {f['index']['lines']} lines ({f['index']['bytes']:,} bytes). "
                f"Claude Code loads only the first {MAX_LINES} lines or 25 KB.",
            )
        )
    seen = set()
    for e in entries:
        if not e["found"]:
            issues.append(
                _issue(
                    "error",
                    "index-missing-file",
                    f,
                    None,
                    f"MEMORY.md line {e['line']} lists {e['file']}, but that file isn't in this memory folder.",
                )
            )
        if e["file"] in seen:
            issues.append(
                _issue(
                    "warn",
                    "index-duplicate",
                    f,
                    None,
                    f"MEMORY.md lists {e['file']} more than once.",
                )
            )
        seen.add(e["file"])

    # Notes.
    folder_notes = []
    for p in files:
        at[f"{h.id}:note:{_id(h.id, name, p.name)}"] = (h, p, place)
        text = read_text(p) or ""
        fm, body = front_matter(text)
        fm = fm or {}
        folder_notes.append(
            {
                "id": f"{h.id}:note:{_id(h.id, name, p.name)}",
                "home": h.id,
                "folder": f["id"],
                "file": p.name,
                "source": h.display(p),
                "name": no_passwords(fm.get("name") or p.stem),
                "description": no_passwords(fm.get("description", "")),
                "type": fm.get("metadata.type") or fm.get("type") or "",
                "modified": fm.get("metadata.modified") or fm.get("modified") or "",
                "lines": text.count("\n") + 1,
                "bytes": len(text.encode()),
                "body": no_passwords(body),
                "text": text,  # the whole file, for the editor
                "sha": _file_sha(p),  # a save names it, so a newer note is never overwritten
                "in_index": p.name in seen,
                "links": [],
                "same_text_as": [],
                "_has_fm": bool(fm),
            }
        )

    by_name: dict[str, dict] = {}
    for n in folder_notes:
        by_name.setdefault(n["name"].lower(), n)
        by_name.setdefault(Path(n["file"]).stem.lower(), n)

    first_with_name: dict[str, dict] = {}
    for n in folder_notes:
        if not n.pop("_has_fm"):
            issues.append(
                _issue(
                    "warn",
                    "no-front-matter",
                    f,
                    n,
                    "No front matter (name, description), so its index line is the only description.",
                )
            )
        elif not n["description"]:
            issues.append(
                _issue(
                    "warn", "missing-fields", f, n, "Front matter has no description."
                )
            )
        if not n["in_index"]:
            issues.append(
                _issue(
                    "warn",
                    "orphan",
                    f,
                    n,
                    "Not listed in MEMORY.md, so Claude Code won't find it.",
                )
            )
        key = n["name"].lower()
        if key in first_with_name:
            issues.append(
                _issue(
                    "warn",
                    "duplicate-name",
                    f,
                    n,
                    f'Same name as {first_with_name[key]["file"]}; links to "{n["name"]}" can\'t tell them apart.',
                )
            )
        else:
            first_with_name[key] = n
        for target in dict.fromkeys(
            t.strip() for t in LINK.findall(strip_code(n["body"]))
        ):
            hit = by_name.get(target.lower())
            n["links"].append({"target": target, "note": hit["id"] if hit else None})
            if not hit:
                issues.append(
                    _issue(
                        "info",
                        "unwritten-link",
                        f,
                        n,
                        f"Links to [[{target}]], which isn't written yet. That's fine: it marks a note worth writing later.",
                    )
                )
    notes.extend(folder_notes)
