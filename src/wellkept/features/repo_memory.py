"""Keep a project's memory notes in its repo (`.claude/memory`), and take that back.

Claude Code looks where `autoMemoryDirectory` says, so a move is: copy the notes, check the copy, add that
setting to this machine's own `settings.local.json`, then put the old folder in wellkept's trash.
preview -> confirm -> apply -> undo. What Claude Code does with it: memory_place.py.

- Everything the preview looked at is compared again before the change; a failure puts everything back.
- Undo brings the notes back as they are now (new ones too) and removes only our setting.
- A chat that was open during the move keeps saving in the old place: `left_*` moves those notes too.
- wellkept never runs a git command that changes something, so it never commits.
"""

import contextlib
import json
import ntpath
import os
import posixpath
import re
import shutil
import time
from collections.abc import Callable
from pathlib import Path

from wellkept import fs, gitcheck, json_text, modes, writes, wsl
from wellkept.features import guards, item_delete, memory_place, note_save, settings_edit
from wellkept.features.memory_delete import ENTRY, TRASH_ID, Running, chat_open, diff, home_version, lines_for, split
from wellkept.features.memory_manager import _id, front_matter
from wellkept.homes import DRIVE, Home
from wellkept.parse import settings_check
from wellkept.parse.claude_json import read_mcp
from wellkept.parse.common import no_passwords, redact, strict_json

KIND = "repo-memory"
KEY = memory_place.KEY
TO = ".claude/memory"
TESTED_VERSIONS = {"2.1.358"}  # Claude Code versions this was tried on
EMAIL = re.compile(r"(?<![\w.+-])(?!git@)[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
COMMIT = re.compile(r"\b[0-9a-f]{40}\b")  # looks like a key, but is git's own name for a commit
CHANGED = "changed since the preview (Claude Code may have written to it). Nothing was moved; preview again."


def _refuse(text: str, code: str) -> writes.WriteRefused:
    return writes.WriteRefused(text, code)


def setting_value(project: str) -> str:
    """The new folder's full path, as the project's own Claude Code writes paths."""
    if project.startswith(("\\\\", "//")):
        raise _refuse("Claude Code on Windows ignores this setting for a folder inside WSL. Do this for the project in WSL instead.", "other-side")
    path = ntpath if DRIVE.match(project) and "\\" in project else posixpath
    return path.join(project, *TO.split("/"))


def _bytes(p: Path) -> bytes | None:
    wsl.check(p)
    return p.read_bytes() if p.is_file() else None


def _sha(b: bytes | None) -> str | None:
    return writes.sha(b) if b is not None else None


def _files(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): writes.file_sha(p) for p in sorted(folder.rglob("*")) if p.is_file()} if folder.is_dir() else {}


# --- what may move ------------------------------------------------------------------------------


def _find(homes: list[Home], folder: str) -> tuple[Home, memory_place.Place]:
    for h in homes:
        if folder.startswith(f"{h.id}:mem:"):
            wsl.check(h.root)
            for place in memory_place.places(h, read_mcp(h.claude_json)[1]):
                if f"{h.id}:mem:{_id(h.id, place.name)}" == folder:
                    return h, place
    raise writes.NotFound("no such memory folder")


def _shared_with(homes: list[Home], h: Home, project: str) -> tuple[str | None, list[str]]:
    """(the other home that uses this very folder, homes that couldn't be asked)."""
    here, unsure = h.local(project), []
    for o in homes:
        if o.id == h.id:
            continue
        try:
            wsl.check(o.root)
            for p in read_mcp(o.claude_json)[1]:
                there = o.local(p)
                with contextlib.suppress(FileNotFoundError, NotADirectoryError, PermissionError):
                    if not (wsl.distro_of(there) and o.windows) and os.path.samefile(here, there):
                        return o.label, unsure
        except wsl.Stopped:
            unsure.append(o.label)
        except OSError:
            continue
    return None, unsure


def _settings_with(path: Path, raw: bytes | None, value: str) -> bytes:
    if raw is None:
        return (json.dumps({KEY: value}, indent=2, ensure_ascii=False) + "\n").encode()
    try:
        text = guards._text(raw)
        data = strict_json(text)
        if not isinstance(data, dict):
            raise ValueError("not an object")
        if settings_check.is_off(data):
            raise _refuse(f"{path.name} is turned off by an error, so the setting in it wouldn't work. Open the file under Settings files in the Inventory to see what to fix first.", "off")
        return guards._raw(json_text.put(text, KEY, value), raw)
    except (UnicodeDecodeError, ValueError, TypeError, IndexError):
        raise _refuse(f"{path.name} isn't valid JSON, or isn't in the shape wellkept knows. Fix it by hand first.", "not-json") from None


def _check_project(homes: list[Home], h: Home, place: memory_place.Place) -> tuple[Path, list[str]]:
    """The repo, or a refusal with the reason."""
    if place.moved and place.project:
        raise _refuse("This project's notes are already where a setting puts them.", "already")
    if place.project is None:
        raise _refuse("wellkept doesn't know which project this memory folder belongs to.", "unknown-project")
    repo = h.local(place.project)
    wsl.check(repo)
    if not repo.is_dir():
        raise _refuse("This project's folder is gone, so there is no repo to keep the notes in.", "project-gone")
    if not fs.exists(repo / ".git"):
        raise _refuse("This folder has no git repo of its own. Notes in it wouldn't travel with your code.", "no-git")
    if h.local(memory_place.main_folder(h, place.project)) != repo:
        raise _refuse("This is a git worktree. Claude Code reads the notes of the repo's main folder.", "worktree")
    if got := memory_place.setting(h, place.project):
        raise _refuse(f"{h.display(got[2])} already has {KEY}, with a path Claude Code can't use. Take it out first.", "has-setting")
    note_save.memory_must_be_on(h, place.project)
    other, unsure = _shared_with(homes, h, place.project)
    if other:
        raise _refuse(f"Claude Code on {other} uses this same folder. Both read one settings file, but each needs its own path, so one side would lose the notes.", "shared")
    for p in (repo / ".claude", repo / TO, repo / ".claude/settings.local.json"):
        if p.is_symlink():
            raise _refuse(f"{p.name} in this repo is a link to another place; wellkept won't write through it.", "symlink")
    if (repo / TO).exists() and (not (repo / TO).is_dir() or any((repo / TO).iterdir())):
        raise _refuse(f"This repo already has something in {TO}. Joining two sets of notes isn't built yet.", "not-empty")
    for p in (place.mem.parent, place.mem):
        if p.is_symlink():
            raise _refuse(f"This project's memory is kept behind a link ({p}). Moving the link would leave the notes where they are; wellkept won't do that.", "symlink")
    if any(place.mem.rglob(".git")):
        raise _refuse("This memory folder has its own git history. Inside another repo, git would save only a pointer to it, not the notes.", "has-git")
    return repo, unsure


def _check_names(h: Home, project: str, names: list[str]) -> None:
    left_out = gitcheck.which_ignored(h, project, names)
    if left_out is None:
        raise _refuse("wellkept couldn't ask git whether it ignores these notes.", "git")
    if left_out:
        shown = _names([n.removeprefix(f"{TO}/") for n in left_out[:5]]) + ("…" if len(left_out) > 5 else "")
        raise _refuse(f"This repo's git ignores {len(left_out)} of these files, so they would never be committed: {shown}. Rename them, or change the rule in .gitignore first.", "ignored")


def _check_git(h: Home, project: str, files: list[str]) -> str:
    """Is settings.local.json ignored: "yes" or "no". Refused when git's answer would make the move wrong."""
    if any(gitcheck.ignored(h, project, f"{TO}/{n}") == "yes" for n in ("MEMORY.md", "note.md")):
        raise _refuse(f"This repo's git ignores {TO}, so the notes would never be committed. Take that rule out of .gitignore first.", "ignored")
    _check_names(h, project, [f"{TO}/{f}" for f in files])
    state = gitcheck.ignored(h, project, guards.LOCAL)
    if state == "in-git":
        raise _refuse(f"This repo has {guards.LOCAL} in git. The setting is a path on this machine, so a commit would break memory for everyone else. Take the file out of git first (git rm --cached {guards.LOCAL}).", "in-git")
    if state is None:
        raise _refuse(f"wellkept couldn't ask git whether {guards.LOCAL} is ignored.", "git")
    if state == "no" and (rule := gitcheck.kept_visible_by(h, project, guards.LOCAL)):
        raise _refuse(f"A rule in this repo keeps {guards.LOCAL} visible to git: {rule}. The setting is a path on this machine, so it must not be committed. Take that rule out first.", "not-ignored")
    return state


# --- what the notes hold ------------------------------------------------------------------------


def _names(names: list[str]) -> str:
    return ", ".join(no_passwords(n) for n in names)


def _scan(folder: Path, files: list[str] | None = None) -> list[dict]:
    """Rules, no AI. Names only: never what was found. `files`: only these."""
    secret, personal, email = [], [], []
    for p in sorted(folder.rglob("*") if files is None else (folder / f for f in files)):
        if not p.is_file():
            continue
        text = p.read_bytes().decode("utf-8", errors="replace")
        fm = front_matter(text)[0] or {}
        name = fm.get("name") or (p.name if p.name == "MEMORY.md" else p.stem)
        plain = COMMIT.sub("", text)
        if no_passwords(text) != text or redact(plain) != plain:
            secret.append(name)
        if p.suffix == ".md" and (fm.get("metadata.type") or fm.get("type")) == "user":
            personal.append(name)
        if EMAIL.search(text):
            email.append(name)
    out = []
    many = lambda names, one, more: f"{len(names)} {'note' if len(names) == 1 else 'notes'} {one if len(names) == 1 else more}"
    if secret:
        out.append({"code": "secret", "strong": True, "text": f"{many(secret, 'looks like it holds', 'look like they hold')} a key or a password. Once committed, it stays in git's history: {_names(secret)}."})
    if personal:
        out.append({"code": "personal", "strong": True, "text": f"{many(personal, 'is', 'are')} about you personally; anyone who can open the repo can read {'it' if len(personal) == 1 else 'them'}: {_names(personal)}."})
    if email:
        out.append({"code": "email", "text": f"{many(email, 'holds', 'hold')} an email address: {_names(email)}."})
    return out


def _chat_open(h: Home, project: str, folder: Path, running: Running, then: str) -> list[dict]:
    how = chat_open(h, project, folder, running)
    first = {"open": "A chat is open here. Close it first, or", "maybe": "A chat here changed in the last 5 minutes and may still be open. Close it first, or"}
    return [{"code": "chat_open", "text": f"{first[how]} {then}"}] if how else []


def _warnings(h: Home, place: memory_place.Place, running: Running, unsure: list[str]) -> list[dict]:
    out = _scan(place.mem)
    out += _chat_open(h, place.project, place.chats, running, "its new notes go to the old place.")
    if h.windows:
        out.append({"code": "subfolder", "text": "On Windows, a chat started in a subfolder of this project won't see these notes. Start Claude Code in the project's main folder."})
    if unsure:
        out.append({"code": "unsure", "text": f"{' and '.join(unsure)} isn't running, so wellkept can't tell whether it uses this same folder. If it does, one side would lose the notes."})
    v = home_version(h)
    if v not in TESTED_VERSIONS:
        out.append({"code": "untested_version", "text": f"wellkept tested this with Claude Code {', '.join(sorted(TESTED_VERSIONS))}; {h.label} uses {v or 'a version it could not tell'}. A backup is kept either way."})
    return out


# --- the move -----------------------------------------------------------------------------------


def _plan(homes: list[Home], h: Home, place: memory_place.Place) -> dict:
    repo, unsure = _check_project(homes, h, place)
    value = setting_value(place.project)
    settings = repo / ".claude/settings.local.json"
    old_settings = _bytes(settings)
    new_settings = _settings_with(settings, old_settings, value)
    exclude = old_exclude = new_exclude = None
    if _check_git(h, place.project, list(_files(place.mem))) == "no":
        exclude = gitcheck.exclude_file(h, place.project)
        if exclude is None or exclude.is_symlink():
            raise _refuse("wellkept couldn't find this repo's own ignore list (.git/info/exclude).", "git")
        old_exclude = _bytes(exclude)
        gap = b"\n" if old_exclude and not old_exclude.endswith(b"\n") else b""
        new_exclude = (old_exclude or b"") + gap + guards.IGNORE.encode() + b"\n"
    return {
        "repo": repo, "value": value, "unsure": unsure, "notes_sha": item_delete.state(place.mem, "memory folder")[0],
        "settings": settings, "old_settings": old_settings, "new_settings": new_settings,
        "exclude": exclude, "old_exclude": old_exclude, "new_exclude": new_exclude,
    }  # fmt: skip


def _print(plan: dict) -> str:
    """Everything a move depends on, as one hash: compared again before the change."""
    return writes.sha(repr([plan[k] for k in ("value", "notes_sha", "old_settings", "exclude", "old_exclude")]).encode())


def preview(homes: list[Home], folder: str, store: writes.ConfirmStore, running: Running) -> dict:
    h, place = _find(homes, folder)
    plan = _plan(homes, h, place)
    warnings = _warnings(h, place, running, plan["unsure"])
    files = [p.relative_to(place.mem).as_posix() for p in place.mem.rglob("*") if p.is_file()]
    notes = [f for f in files if "/" not in f and f.endswith(".md") and f != "MEMORY.md"]
    if not notes:
        raise _refuse("There are no notes to move.", "empty")
    shown = lambda p, a, b: {"where": h.display(p), "new": a is None, "diff": b}
    return {
        "confirm_id": store.issue(KIND, {"folder": folder, "print": _print(plan), "warnings": [w["code"] for w in warnings]}),
        "project": place.project, "home_label": h.label, "notes": len(notes), "files": sorted(no_passwords(f) for f in files), "to": TO,
        "settings": shown(plan["settings"], plan["old_settings"], settings_edit.masked_bytes_diff(plan["old_settings"] or b"", plan["new_settings"])),
        "exclude": shown(plan["exclude"], plan["old_exclude"], diff(plan["old_exclude"], plan["new_exclude"])) if plan["exclude"] else None,
        "warnings": warnings,
    }  # fmt: skip


def _make_dirs(folder: Path) -> list[Path]:
    made = [p for p in (folder, *folder.parents) if not p.exists()]
    folder.mkdir(parents=True, exist_ok=True)
    return made  # the deepest first


def _write(path: Path, old: bytes | None, new: bytes | None, trash: Path) -> None:
    """`new` in place of `old`, which must still be what the file holds. None: no file."""
    if path.is_symlink() or _bytes(path) != old:
        raise _refuse(f"{path.name} changed just now. Nothing was changed; try again.", "changed")
    if new is None:
        writes.move(path, trash / path.name)
    elif old is None:
        writes.create_new(path, new)
    elif new != old:
        writes.atomic_write(path, new, was=_sha(old))


def _write_back(path: Path, old: bytes | None, new: bytes | None, trash: Path) -> None:
    """After a failure: `old` again, unless something else wrote the file since. `trash`: where _write put it."""
    if _bytes(path) != new:
        return
    if old is None:
        path.unlink(missing_ok=True)
    elif new is None:
        writes.create_new(path, old, modes.of([trash / path.name])[0])
    else:
        writes.atomic_write(path, old)


def _copy(src: Path, dst: Path, sha: str, back: list[Callable]) -> list[Path]:
    """Copy a folder and check the copy. Returns the folders made. `back`: what a failure must do."""
    there = set(_files(dst))
    made = _make_dirs(dst)

    def remove() -> None:
        for name, was in _files(src).items():
            if name not in there and writes.file_sha(dst / name) == was:
                (dst / name).unlink()
        for d in sorted((p for p in dst.rglob("*") if p.is_dir()), reverse=True):
            with contextlib.suppress(OSError):
                d.rmdir()
        note_save._remove_empty(made[::-1])

    back.append(remove)
    modes.copy_tree(src, dst)
    if item_delete.state(dst, "memory folder")[0] != sha:
        raise _refuse("The notes changed while they were copied, or the copy isn't whole. Nothing was moved; try again.", "changed")
    return made


def _give_back(copy: Path, src: Path, sha: str) -> None:
    """A move that stopped halfway (a file another program had open) left the only full copy behind.
    Put back what's missing; the copy goes only when `src` is whole again."""
    if not copy.is_dir():
        return
    with modes.putting_back(), contextlib.suppress(OSError, writes.WriteRefused):
        for name in _files(copy):
            if not (src / name).exists():
                (src / name).parent.mkdir(parents=True, exist_ok=True)
                modes.copy_file(copy / name, src / name)
        for d in (p for p in copy.rglob("*") if p.is_dir()):
            (src / d.relative_to(copy)).mkdir(parents=True, exist_ok=True)
        if item_delete.state(src, "memory folder")[0] == sha:
            shutil.rmtree(copy)


def _all_or_nothing(back: list[Callable], tdir: Path | None, kept: Path) -> None:
    """After a failure: undo each step, the last one first. The trash folder goes only without the notes in it."""
    for step in reversed(back):
        with modes.putting_back(), contextlib.suppress(OSError, writes.WriteRefused):
            step()
    if tdir and not kept.exists():
        shutil.rmtree(tdir, ignore_errors=True)


@wsl.one_write
def apply(homes: list[Home], store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str]) -> dict:
    d = store.take(confirm_id, KIND)
    if set(d["warnings"]) - set(acknowledged):
        raise _refuse("Confirm the warnings first. Preview again.", "needs-ack")
    h, place = _find(homes, d["folder"])
    plan = _plan(homes, h, place)
    if _print(plan) != d["print"]:
        raise _refuse(f"Something {CHANGED}", "changed")
    old, new = place.mem, plan["repo"] / TO
    tdir, back = writes.new_trash_dir(), []
    try:
        for name in ("settings", "exclude"):  # backups first
            if plan[f"old_{name}"] is not None:
                writes.write_private(tdir / f"{name}.before", plan[f"old_{name}"])
        m = {
            "kind": KIND, "format": 1, "id": tdir.name, "state": "moving", "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "home": h.id, "home_label": h.label, "project": place.project, "name": guards.global_edit._last_part(place.project),
            "old": str(old), "new": str(new), "value": plan["value"], "notes_sha": plan["notes_sha"], "files": _files(old),
            "settings": str(plan["settings"]), "settings_before": _sha(plan["old_settings"]), "settings_after": _sha(plan["new_settings"]),
            "exclude": str(plan["exclude"]) if plan["exclude"] else None, "exclude_before": _sha(plan["old_exclude"]), "exclude_after": _sha(plan["new_exclude"]),
        }  # fmt: skip
        made = _copy(old, new, plan["notes_sha"], back)
        m["made"] = [str(p) for p in made]
        if plan["exclude"] and not (info := plan["exclude"].parent).exists():  # a repo made without git's templates
            info.mkdir()
            m["made_info"] = str(info)
            back.append(info.rmdir)
        writes.write_manifest(tdir, m)
        # Ignored first, so that git never sees the setting.
        for name in ("exclude", "settings"):
            path, a, b = plan[name], plan[f"old_{name}"], plan[f"new_{name}"]
            if path:
                back.append(lambda path=path, a=a, b=b: _write_back(path, a, b, tdir))
                _write(path, a, b, tdir)
            if name == "exclude" and path and gitcheck.ignored(h, place.project, guards.LOCAL) != "yes":
                raise _refuse(f"git would still offer {guards.LOCAL} for a commit, because of another rule in this repo. Nothing was moved.", "not-ignored")
        if item_delete.state(old, "memory folder")[0] != plan["notes_sha"]:
            raise _refuse(f"A note {CHANGED}", "changed")
        item_delete._move(old, tdir / "memory", plan["notes_sha"])
    except BaseException:
        _give_back(tdir / "memory", old, plan["notes_sha"])
        _all_or_nothing(back, tdir, tdir / "memory")
        raise
    m["state"] = "moved"
    with contextlib.suppress(OSError):  # all is in place, and undo accepts "moving" with the notes in the trash
        writes.write_manifest(tdir, m)
    return {"undo_id": tdir.name, "notes": sum(1 for f in m["files"] if f.endswith(".md") and f != "MEMORY.md")}


# --- undo ---------------------------------------------------------------------------------------


def _manifest(undo_id: str) -> tuple[Path, dict]:
    d = writes.trash_root() / undo_id if TRASH_ID.fullmatch(undo_id or "") else None
    m = writes.read_manifest(d) if d else None
    if m and m.get("kind") == KIND and m.get("state") in ("moved", "moving", "joined", "joining") and (d / "memory").is_dir():
        return d, m
    raise writes.NotFound("no such move")


def _settings_without(m: dict, d: Path) -> tuple[bytes | None, bytes | None]:
    """(settings file now, after the undo)."""
    path = Path(m["settings"])
    if path.is_symlink():
        raise _refuse(f"{path.name} is a link now; wellkept won't write through it.", "symlink")
    now = _bytes(path)
    if _sha(now) == m["settings_after"]:
        return now, (d / "settings.before").read_bytes() if m["settings_before"] else None
    if now is None:
        return None, None
    try:
        text = guards._text(now)
        data = strict_json(text)
        if KEY in data and data[KEY] != m["value"]:
            raise _refuse(f"{KEY} in {path.name} was changed since, so wellkept can't tell what to go back to.", "changed")
        return now, guards._raw(json_text.drop(text, KEY), now) if KEY in data else now
    except (UnicodeDecodeError, ValueError, TypeError):
        raise _refuse(f"{path.name} isn't valid JSON now, so wellkept can't take its setting out. Fix it by hand first.", "not-json") from None


def _exclude_without(h: Home, m: dict, d: Path, settings_after: bytes | None) -> tuple[bytes | None, bytes | None]:
    if not m["exclude"]:
        return None, None
    now = _bytes(Path(m["exclude"]))
    if now is None or guards.still_ignored(h, m["project"], {Path(m["settings"]): settings_after}):
        return now, now
    if _sha(now) == m["exclude_after"]:
        return now, (d / "exclude.before").read_bytes() if m["exclude_before"] else None
    return now, b"".join(ln for ln in now.splitlines(keepends=True) if ln.strip() != guards.IGNORE.encode())


def _undo_plan(homes: list[Home], undo_id: str) -> dict:
    d, m = _manifest(undo_id)
    h = next((h for h in homes if h.id == m["home"]), None)
    if h is None:
        raise writes.NotFound("this home isn't here now")
    old, new = Path(m["old"]), Path(m["new"])
    for p in (old.parent, new):
        wsl.check(p)
        if p.is_symlink():
            raise _refuse(f"{p.name} is a link now; wellkept won't write through it.", "symlink")
    if m["state"] in ("joined", "joining"):
        return {"d": d, "m": m, "h": h, "old": old, "new": new, **_join_undo(d, m, old, new)}
    if old.exists() and any(old.iterdir()):
        raise _refuse('There are notes in the old place again. Use "Move them too" first, so none gets lost.', "left")
    files = _files(new)
    if not files:
        raise _refuse(f"{TO} isn't there or is empty. Is the repo on another git branch? Switch back to the one with the notes first.", "branch")
    now, after = _settings_without(m, d)
    ex_now, ex_after = _exclude_without(h, m, d, after)
    return {
        "d": d, "m": m, "h": h, "old": old, "new": new, "notes_sha": item_delete.state(new, "memory folder")[0],
        "settings": (now, after), "exclude": (ex_now, ex_after),
        "added": sum(f not in m["files"] for f in files), "changed": sum(files.get(f, s) != s for f, s in m["files"].items()),
        "gone": [f for f in m["files"] if f not in files],
    }  # fmt: skip


def _undo_print(plan: dict) -> str:
    return writes.sha(repr([plan[k] for k in ("notes_sha", "settings", "exclude")]).encode())


def undo_preview(homes: list[Home], store: writes.ConfirmStore, undo_id: str, running: Running) -> dict:
    plan = _undo_plan(homes, undo_id)
    m, h = plan["m"], plan["h"]
    warnings = []
    if m["state"] not in ("joined", "joining"):
        warnings = _chat_open(h, m["project"], plan["old"].parent, running, f"its new notes go to {TO}, where Claude won't look any more.")
    out = {
        "confirm_id": store.issue(f"{KIND}-undo", {"undo_id": undo_id, "print": _undo_print(plan), "warnings": [w["code"] for w in warnings]}),
        "warnings": warnings,
        "name": m["name"], "project": m["project"], "home_label": m["home_label"], "joined": m["state"] in ("joined", "joining"),
    }  # fmt: skip
    if out["joined"]:
        return {**out, "exact": plan["exact"], "diff": diff(*plan["index"])}
    now, after = plan["settings"]
    tracked = gitcheck.run(h, m["project"], "ls-files", "--", TO)
    return {
        **out, "added": plan["added"], "changed": plan["changed"], "gone": [no_passwords(g) for g in plan["gone"]],
        "exact": not (plan["added"] or plan["changed"] or plan["gone"]), "in_git": bool(tracked and tracked[1].strip()),
        "diff": settings_edit.masked_bytes_diff(now or b"", after or b"") if now != after else [],
    }  # fmt: skip


@wsl.one_write
def undo_apply(homes: list[Home], store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str]) -> dict:
    c = store.take(confirm_id, f"{KIND}-undo")
    if set(c["warnings"]) - set(acknowledged):
        raise _refuse("Confirm the warnings first. Preview again.", "needs-ack")
    plan = _undo_plan(homes, c["undo_id"])
    if _undo_print(plan) != c["print"]:
        raise _refuse("Something changed since the undo preview. Nothing was undone; preview again.", "changed")
    d, m, old, new = plan["d"], plan["m"], plan["old"], plan["new"]
    back: list[Callable] = []
    copy = next(p for p in (d / "repo", *(d / f"repo-{n}" for n in range(2, 100))) if not p.exists())
    try:
        if m["state"] in ("joined", "joining"):
            _join_undo_apply(plan, back)
        else:
            _copy(new, old, plan["notes_sha"], back)
            for name in ("settings", "exclude"):
                a, b = plan[name]
                if a != b:
                    path = Path(m[name])
                    back.append(lambda path=path, a=a, b=b: _write_back(path, a, b, d))
                    if a is not None:
                        writes.write_private(d / f"{name}.undone", a)
                    _write(path, a, b, d)
            item_delete._move(new, copy, plan["notes_sha"])  # a second copy, also of notes written since
    except BaseException:
        _give_back(copy, new, plan["notes_sha"])
        _all_or_nothing(back, None, d)
        (d / "settings.local.json").unlink(missing_ok=True)
        raise
    if not (m["state"] in ("joined", "joining")):
        if str(new) not in m["made"]:
            new.mkdir()
        note_save._remove_empty([Path(p) for p in reversed(m["made"]) if p != str(new)])
        if m.get("made_info"):
            note_save._remove_empty([Path(m["made_info"])])
    m["state"] = "undone"
    writes.write_manifest(d, m)
    return {"name": m["name"]}


# --- notes an open chat left in the old place ----------------------------------------------------


def _free_name(name: str, taken: set[str]) -> str:
    stem, dot, end = name.rpartition(".") if "." in name.rpartition("/")[2][1:] else (name, "", "")
    n = 2
    while f"{stem}-{n}{dot}{end}".lower() in taken:
        n += 1
    return f"{stem}-{n}{dot}{end}"


def join_notes(old: Path, new: Path, files: list[str], comes_along: Callable[[bytes], bool] = lambda line: True) -> tuple[list[dict], bytes | None, bytes | None]:
    """How these files of `old` go into `new`: ([{file, as: its name there, None when it's there already}],
    the MEMORY.md of `new`, the same with the lines of the old one that `comes_along` lets through)."""
    taken = {f.lower(): new / f for f in _files(new)}
    index, was = _bytes(new / "MEMORY.md"), split(_bytes(old / "MEMORY.md"))[1]
    rows, after, renamed = [], index, {}
    text = lambda ln: ln.decode("utf-8", errors="replace").strip()
    for f in files:
        if f == "MEMORY.md":
            continue
        same, name = taken.get(f.lower()), f
        if same is not None:
            name = None if same.read_bytes() == (old / f).read_bytes() else _free_name(f, set(taken))
        if name:
            taken[name.lower()] = old / f
        if name and name != f:  # its line names the new file
            for i in lines_for(was, f):
                line = text(was[i])
                cut = ENTRY.match(line.encode())
                a, b = (len(line.encode()[:x].decode()) for x in cut.span(1))
                renamed[i] = line[:a] + name + line[b:]
        rows.append({"file": f, "as": name})
    have = {text(ln) for ln in split(index)[1]}
    for i, ln in enumerate(was):  # the old index comes along, without the lines the repo's has already
        line = renamed.get(i, text(ln))
        if line and line not in have and comes_along(ln):
            after = note_save._add_line(after, line)
    return rows, index, after


def _join_plan(homes: list[Home], folder: str) -> dict:
    h, place = _find(homes, folder)
    old, new = place.old, place.mem
    for p in (old, old.parent, new, new.parent):
        wsl.check(p)
        if p.is_symlink():
            raise _refuse(f"{p.name} is a link to another place; wellkept won't write through it.", "symlink")
    late = memory_place.left_in(old)
    if not place.moved or old == new or not late:
        raise writes.NotFound("no notes in the old place")
    if not new.is_dir():
        raise _refuse(f"{TO} isn't there. Is the repo on another git branch? Switch back to the one with the notes first.", "branch")
    sha = item_delete.state(old, "memory folder")[0]
    rows, index, after = join_notes(old, new, late)
    names = [r["as"] for r in rows if r["as"]]
    if place.project and new.is_relative_to(h.local(place.project)) and names:
        _check_names(h, place.project, [f"{new.relative_to(h.local(place.project)).as_posix()}/{n}" for n in names])
    return {"h": h, "place": place, "sha": sha, "rows": rows, "index": (index, after)}


def _join_print(plan: dict) -> str:
    return writes.sha(repr([plan[k] for k in ("sha", "rows", "index")]).encode())


def left_preview(homes: list[Home], folder: str, store: writes.ConfirmStore) -> dict:
    plan = _join_plan(homes, folder)
    warnings = _scan(plan["place"].old)
    return {
        "confirm_id": store.issue(f"{KIND}-left", {"folder": folder, "print": _join_print(plan), "warnings": [w["code"] for w in warnings]}),
        "project": plan["place"].project, "home_label": plan["h"].label, "diff": diff(*plan["index"]),
        "notes": [{k: no_passwords(v) if v else v for k, v in r.items()} for r in plan["rows"]],
        "warnings": warnings,
    }  # fmt: skip


@wsl.one_write
def left_apply(homes: list[Home], store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str]) -> dict:
    c = store.take(confirm_id, f"{KIND}-left")
    if set(c["warnings"]) - set(acknowledged):
        raise _refuse("Confirm the warnings first. Preview again.", "needs-ack")
    plan = _join_plan(homes, c["folder"])
    if _join_print(plan) != c["print"]:
        raise _refuse(f"Something {CHANGED}", "changed")
    h, place, (index, after) = plan["h"], plan["place"], plan["index"]
    old, new = place.old, place.mem
    tdir, back = writes.new_trash_dir(), []

    def make_room(p: Path) -> None:
        folders = [d for d in p.parents if not d.exists()]
        p.parent.mkdir(parents=True, exist_ok=True)
        if folders:
            back.append(lambda: note_save._remove_empty(folders[::-1]))

    try:
        if index is not None:
            writes.write_private(tdir / "MEMORY.md.before", index)
        made = {r["as"]: writes.file_sha(old / r["file"]) for r in plan["rows"] if r["as"]}
        m = {
            "kind": KIND, "format": 1, "id": tdir.name, "state": "joining", "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "home": h.id, "home_label": h.label, "project": place.project, "name": guards.global_edit._last_part(place.project),
            "old": str(old), "new": str(new), "notes_sha": plan["sha"], "made": made, "index_before": _sha(index), "index_after": _sha(after),
        }  # fmt: skip
        writes.write_manifest(tdir, m)
        for r, mode in zip(plan["rows"], modes.of([old / r["file"] for r in plan["rows"]])):
            if r["as"]:
                make_room(new / r["as"])
                writes.create_new(new / r["as"], (old / r["file"]).read_bytes(), mode)
                back.append(lambda p=new / r["as"]: p.unlink(missing_ok=True))
        if after != index:
            back.append(lambda: _write_back(new / "MEMORY.md", index, after, tdir))
            _write(new / "MEMORY.md", index, after, tdir)
        if item_delete.state(old, "memory folder")[0] != plan["sha"]:
            raise _refuse(f"A note {CHANGED}", "changed")
        item_delete._move(old, tdir / "memory", plan["sha"])
    except BaseException:
        _give_back(tdir / "memory", old, plan["sha"])
        _all_or_nothing(back, tdir, tdir / "memory")
        raise
    m["state"] = "joined"
    with contextlib.suppress(OSError):
        writes.write_manifest(tdir, m)
    return {"undo_id": tdir.name, "notes": len(plan["rows"])}


def _join_undo(d: Path, m: dict, old: Path, new: Path) -> dict:
    if old.exists():
        raise _refuse('There are notes in the old place again. Use "Move them too" first.', "left")
    if any(writes.file_sha(new / n) != sha for n, sha in m["made"].items()):
        raise _refuse("One of these notes was changed or deleted since, so this can't be undone. You can edit or delete it on the Memory page.", "changed")
    now = _bytes(new / "MEMORY.md")
    if _sha(now) == m["index_after"]:
        return {"index": (now, (d / "MEMORY.md.before").read_bytes() if m["index_before"] else None), "exact": True, "notes_sha": "", "settings": "", "exclude": ""}
    bom, lines = split(now)
    ours = {i for n in m["made"] for i in lines_for(lines, n)}
    return {"index": (now, bom + b"".join(ln for i, ln in enumerate(lines) if i not in ours) if ours else now), "exact": False, "notes_sha": _sha(now), "settings": "", "exclude": ""}


def _join_undo_apply(plan: dict, back: list[Callable]) -> None:
    d, m, old, new, (now, after) = plan["d"], plan["m"], plan["old"], plan["new"], plan["index"]
    old.parent.mkdir(parents=True, exist_ok=True)
    item_delete._move(d / "memory", old, m["notes_sha"])
    back.append(lambda: item_delete._move(old, d / "memory", m["notes_sha"]))
    if now != after:
        back.append(lambda: _write_back(new / "MEMORY.md", now, after, d))
        _write(new / "MEMORY.md", now, after, d)
    (d / "made").mkdir(exist_ok=True)
    for n in m["made"]:
        (d / "made" / n).parent.mkdir(parents=True, exist_ok=True)
        writes.move(new / n, d / "made" / n)
        back.append(lambda n=n: writes.move(d / "made" / n, new / n))
    for n in m["made"]:
        note_save._remove_empty([p for p in reversed((new / n).parents) if new in p.parents])
