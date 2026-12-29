"""Instruction files (CLAUDE.md layers, AGENTS.md) and auto-memory folders."""

import re
from collections.abc import Callable
from pathlib import Path

from wellkept import fs
from wellkept.parse import instructions
from wellkept.parse.common import badge, chat_line, item, missing, read_text, safe_dir


def instruction_file(
    home, path: Path, scope: str, project: str | None = None
) -> list[dict]:
    try:
        text = read_text(path) if fs.is_file(path) else None
    except PermissionError:  # a link to the login file: never opened, and no instructions
        return []
    if text is None:
        return []
    imports = instructions.named(home, path, text)
    it = item(
        home,
        "instructions",
        scope,
        path.name,
        path,
        project,
        lines=text.count("\n") + 1,
        bytes=len(text.encode()),
        imports=imports,
    )
    for imp in imports:
        if missing(instructions.target(home, path, imp)):
            badge(it, f"@import not found: {imp}")
    return [it]


def ran_in(chats: Path) -> str | None:
    """The real path behind a folder under projects/, from the start of its chats: "-home-user-a-b"
    can be /home/user/a/b or /home/user/a.b. Only for showing: a write needs a project Claude Code knows."""
    found = [f for f in safe_dir(chats) if f.suffix == ".jsonl" and fs.is_file(f)]
    for f in found[:3]:
        try:
            raw = fs.read_bytes(f, 256_000)
        except OSError:
            continue
        for line in raw.split(b"\n"):
            try:
                d = chat_line(line)
            except ValueError:  # also the last one, cut by the limit
                continue
            cwd = d.get("cwd") if isinstance(d, dict) else None
            if isinstance(cwd, str) and encode(cwd) == _big_drive(chats.name):
                return cwd
    return None


def memory_folders(home, places: list) -> tuple[list[dict], int]:
    """One row per project that has auto-memory, and how many folders are empty: Claude Code makes one for
    each place a chat starts in. `places`: see features/memory_place.py."""

    def row(place) -> dict | bool:
        if not fs.is_dir(place.mem):
            return False
        files = [
            f for f in safe_dir(place.mem) if f.suffix == ".md" and f.name != "MEMORY.md"
        ]
        index = place.mem / "MEMORY.md"
        index_text = read_text(index) if fs.is_file(index) else None
        if not files and index_text is None:
            return True
        project = place.project or ran_in(place.chats)
        return item(
            home,
            "memory",
            "project",
            project or place.name,
            place.mem,
            project,
            files=len(files),
            has_index=index_text is not None,
            index_lines=index_text.count("\n") if index_text else 0,
        )

    got = fs.each(row, places)
    return [r for r in got if isinstance(r, dict)], got.count(True)


def encode(path: str) -> str:
    """Claude Code's project folder name: every non-alphanumeric char becomes '-' (measured)."""
    return _big_drive(re.sub(r"[^A-Za-z0-9]", "-", path))


def _big_drive(folder: str) -> str:
    """C:\\x and c:\\x are one folder. A Linux path starts with "-", so it is never touched."""
    return folder[:1].upper() + folder[1:] if folder[1:3] == "--" else folder


def project_dirs(home) -> Callable[[str], Path]:
    """From a project's path to its folder under projects/ (there or not). Claude Code writes c--x too."""
    base = home.config_dir / "projects"
    folders = {_big_drive(d.name): d for d in safe_dir(base)}
    return lambda p: folders.get(encode(p), base / encode(p))


def project_of(names: dict[str, str], folder: str) -> str | None:
    """The project a folder under projects/ belongs to. names: {encode(path): path}."""
    return names.get(_big_drive(folder))
