"""Guards: a rule Claude forgets becomes a small hook that stops the command and says why.

A guard is one script in the home's `hooks` folder and one PreToolUse entry in a settings file: the
user's settings.json, or the project's own settings.local.json (never the shared file: the script is
only on this machine). Both are written, undone and removed together, through global_edit.

It lets every command through when it can't run (guard_script.py), so a guard that doesn't work would
stop protecting without a word. That's why the list starts each one with a command it must stop."""

import hashlib
import json
import re
import secrets
import subprocess
import time
from pathlib import Path

from wellkept import fs, gitcheck, guard_script, json_text, writes, wsl
from wellkept.features import global_edit, inventory, memory_place, note_save, retention, settings_edit
from wellkept.features.memory_delete import diff
from wellkept.homes import Home, _no_window, big_drive
from wellkept.parse import settings_check
from wellkept.parse.claude_json import read_mcp
from wellkept.parse.common import is_folder, read_json, read_text, redact, strict_json
from wellkept.parse.settings import guard_script as script_of

AT = ["hooks", "PreToolUse"]
NAME = re.compile(r"wellkept-[a-z0-9-]{1,60}\.sh")
LOCAL = ".claude/settings.local.json"
IGNORE = "**/" + LOCAL  # the line Claude Code itself uses in the user's global ignore file
OFF = "wellkept-off"  # in place of the tools: no tool has this name, so Claude Code never starts the guard (measured)
COST_MS = {True: 100, False: 10}  # Windows / WSL, median, measured 2026-12-25


def _projects(h: Home) -> list[str]:
    return sorted({big_drive(p) for p in read_mcp(h.claude_json)[1]})


def _tools(h: Home) -> list[str]:
    return ["Bash", "PowerShell"] if h.windows else ["Bash"]


def _shell(h: Home) -> str | None:
    """As the home's Claude Code starts it. Windows: the small shell that comes with Git."""
    if not h.windows:
        return "/bin/sh"
    return gitcheck.in_git_for_windows(h, "usr\\bin\\dash.exe")


def _entry(h: Home, name: str, shell: str) -> dict:
    path = h.native(h.config_dir / "hooks" / name).replace("\\", "/")
    shell, *args = guard_script.argv(shell, path, h.windows)
    return {"matcher": "|".join(_tools(h)), "hooks": [{"type": "command", "command": shell, "args": args, "timeout": 5}]}


def is_off(h: Home, name: str, group: dict | None) -> bool:
    """Turned off by us: today's entry, except for the tools it watches."""
    return group == {**_entry(h, name, _shell(h) or ""), "matcher": OFF}


def _try(h: Home, argv: list[str], command: str) -> int | None:
    """Start a guard as Claude Code would, with one command to judge. None: it couldn't be started from here."""
    call = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}, separators=(",", ":"))
    try:
        r = subprocess.run(gitcheck.on_system(h, argv), input=call.encode(), capture_output=True, timeout=10, **_no_window())
    except (OSError, subprocess.SubprocessError):
        return None
    return r.returncode


def _title(kind: str, stop: list[str]) -> str:
    return "Printing or committing .env files" if kind == "env" else ", ".join(stop)


# ---- files, for global_edit


def file_of(h: Home, ref: dict) -> Path:
    if "exclude" in ref:
        path = gitcheck.exclude_file(h, ref["exclude"]) if ref["exclude"] in _projects(h) else None
        if path is None:
            raise writes.NotFound("no such project")
        return path
    if not NAME.fullmatch(ref["guard"]):
        raise writes.NotFound("no such guard")
    folder = h.config_dir / "hooks"
    wsl.check(folder)
    if folder.is_symlink():
        raise writes.WriteRefused("Your hooks folder is a link to another folder, so wellkept won't write there.", "link")
    return folder / ref["guard"]


def _text(raw: bytes) -> str:
    return raw.decode("utf-8-sig")


def _raw(text: str, like: bytes) -> bytes:
    return (global_edit.BOM if like.startswith(global_edit.BOM) else b"") + text.encode()


def must_work(h: Home, name: str, script: bytes) -> None:
    """During a save, with the script on disk and no settings entry yet: does it stop what it should?"""
    hook = _entry(h, name, _shell(h) or "")["hooks"][0]
    if _try(h, [hook["command"], *hook["args"]], guard_script.sample(guard_script.read(script))) != 2:
        raise writes.WriteRefused("wellkept tried the guard first, and it doesn't work on this system (is awk installed?). Nothing was changed.", "no-effect")


def without_ours(ours: dict, cur: bytes | None, before: bytes | None) -> bytes | None:
    """Undo for a file that changed since the save: only what we did is taken back."""
    if "script" in ours:  # broken, changed or gone: it's ours either way
        if ours["script"] == "removed":
            raise writes.WriteRefused("A file with this guard's name is there again. Undo would overwrite it.", "changed")
        if ours["script"] == "updated":
            raise writes.WriteRefused("This guard was changed or removed since this update, so there is nothing to undo.", "changed")
        return None
    if cur is None:
        return _new_file(ours["removed"]) if "removed" in ours else None
    if "line" in ours:
        return b"".join(ln for ln in cur.splitlines(keepends=True) if ln.strip() != ours["line"].encode())
    try:
        text = _text(cur)
        if "removed" in ours:
            return _raw(json_text.add(text, AT, ours["removed"]), cur)
        if "switched" in ours:
            new = json_text.change(text, AT, ours["switched"], "matcher", ours["was"])
            if new is None:
                raise writes.WriteRefused("This guard was changed or removed since this change, so there is nothing to undo.", "changed")
            return _raw(new, cur)
        new = json_text.take_out(text, AT, ours["entry"])
    except ValueError:
        raise writes.WriteRefused("The settings file isn't valid JSON now, so wellkept can't take its entry out. Fix it by hand first.", "not-json") from None
    if new is not None:
        return _raw(new, cur)
    if script_of(ours["entry"]["hooks"][0]).rsplit("/", 1)[-1] in text:
        raise writes.WriteRefused("This guard's settings entry was changed since. Remove the guard under Guards instead.", "changed")
    return cur  # already gone


def still_ignored(h: Home, project: str, after: dict[Path, bytes | None]) -> bool:
    """Undo: does a guard, or the place of the notes, in this repo still need git's ignore line?
    `after`: the settings files as this undo leaves them."""
    root = retention._repo_root(h.local(project))
    for p in _projects(h):
        path = _settings(h, p)
        if root and h.local(p).is_relative_to(root):
            raw = after[path] if path in after else path.read_bytes() if path.is_file() else None
            if any(x in (raw or b"") for x in (b"/hooks/wellkept-", memory_place.KEY.encode())):
                return True
    return False


# ---- make and remove


def _home(homes: list[Home], home: str) -> Home:
    return global_edit._home(homes, home)


def _settings(h: Home, project: str | None) -> Path:
    return h.local(project) / ".claude" / "settings.local.json" if project else h.config_dir / "settings.json"


def _not_a_worktree(h: Home, project: str) -> None:
    root = retention._repo_root(h.local(project))
    if root and fs.is_file(root / ".git"):
        main = note_save.main_folder(h, project)
        if fs.resolve(h.local(main)) != fs.resolve(root):
            raise writes.WriteRefused(f"This is a git worktree, where Claude Code reads the settings of the main folder. Make the guard for {main} instead.", "worktree")


def _file(name: str, h: Home, path: Path, lines: list[str], new: bool = False, text: str | None = None) -> dict:
    return {"name": name, "where": h.display(path), "diff": lines, "new": new, "text": text}


def _new_file(entry: dict) -> bytes:
    return (json.dumps({"hooks": {"PreToolUse": [entry]}}, indent=2, ensure_ascii=False) + "\n").encode()


def _put_in(path: Path, entry: dict) -> tuple[bytes, bytes]:
    """The settings file's bytes now, and with the entry in it."""
    wsl.check(path)
    if path.is_symlink():
        raise writes.WriteRefused("This settings file is a link to another file; wellkept won't write through it.", "link")
    raw = path.read_bytes() if path.is_file() else None
    if raw is None:
        return b"", _new_file(entry)
    try:
        if settings_check.is_off(strict_json(_text(raw))):
            raise writes.WriteRefused(f"{path.name} is turned off by an error, so a guard in it wouldn't work. Open the file under Settings files to see what to fix first.", "off")
        return raw, _raw(json_text.add(_text(raw), AT, entry), raw)
    except (UnicodeDecodeError, ValueError):
        raise writes.WriteRefused(f"{path.name} isn't valid JSON, or its hooks aren't in the shape wellkept knows. Fix it by hand first.", "not-json") from None


def _line_for_git(h: Home, project: str, shared: str = "so a commit would give your teammates this entry too. The script is only on this machine; for them the guard does nothing") -> tuple[dict | None, dict | None, list[dict]]:
    """settings.local.json is only for you, so git must ignore it: (save item, shown file, warnings)."""
    state = gitcheck.ignored(h, project, LOCAL)
    if state == "in-git":
        return None, None, [{"code": "in-git", "text": f"This project's {LOCAL} is in git, {shared}."}]
    if state is None and retention._repo_root(h.local(project)):
        return None, None, [{"code": "git", "text": f"wellkept couldn't ask git whether {LOCAL} is ignored. Check that before you commit."}]
    if state != "no":
        return None, None, []
    path = gitcheck.exclude_file(h, project)
    old = global_edit._read(path)
    new = old + (b"" if not old or old.endswith(b"\n") else b"\n") + IGNORE.encode() + b"\n"
    item = {**global_edit._item({"exclude": project, "home": h.id}, global_edit.basis_of(old), new), "ours": {"line": IGNORE}}
    return item, _file(".git/info/exclude", h, path, diff(old or None, new)), []


def _facts(h: Home, kind: str, stop: list[str]) -> dict:
    return {
        "cost_ms": COST_MS[h.windows],
        "tools": _tools(h),
        "allowed": guard_script.ALLOWED[kind],
        "gaps": [{"show": g["show"], "note": g["note"]} for g in guard_script.gaps(kind, stop)],
    }


def preview(homes: list[Home], home: str, project: str | None, kind: str, stop: list[str], say: str, store: writes.ConfirmStore) -> dict:
    h = _home(homes, home)
    wsl.check(h.root)
    if project is not None:
        project = big_drive(project)
        if project not in _projects(h) or not is_folder(h.local(project)):
            raise writes.NotFound("no such project")
        _not_a_worktree(h, project)
    try:
        script = guard_script.script(kind, stop, say)
    except ValueError as e:
        raise writes.WriteRefused(str(e), "words") from None
    about = guard_script.read(script)
    for g in _guards(h):
        if g["kind"] == kind and set(g["stop"]) == set(about["stop"]) and g["project"] in (None, project):
            but = {"broken": ", but it isn't working. Remove it first.", "paused": ", but it's turned off. Open it under Guards and turn it on."}
            raise writes.WriteRefused("This guard is already there" + but.get(g["state"], "."), "exists")
    shell = _shell(h)
    if shell is None:
        raise writes.WriteRefused("A guard needs the shell that comes with Git for Windows, and wellkept can't find it.", "no-shell")

    slug = "secret-files" if kind == "env" else re.sub(r"[^a-z0-9]+", "-", about["stop"][0].lower()).strip("-")[:40] or "command"
    name = f"wellkept-{slug}-{secrets.token_hex(3)}.sh"
    entry, path = _entry(h, name, shell), _settings(h, project)
    old, new = _put_in(path, entry)
    item, shown, warnings = _line_for_git(h, project) if project else (None, None, [])
    script_path = file_of(h, {"guard": name})
    items = [
        {**global_edit._item({"guard": name, "home": h.id}, "", script), "ours": {"script": "made"}},
        *([item] if item else []),
        # Last, so the entry never names a script that isn't there yet.
        {**global_edit._item({"settings": str(path), "home": h.id}, global_edit.basis_of(old), new), "ours": {"entry": entry}},
    ]
    return {
        "confirm_id": store.issue(global_edit.KIND, {"files": items, "title": f"Guard: {_title(kind, about['stop'])}"}),
        "files": [
            _file(path.name, h, path, settings_edit.masked_bytes_diff(old, new), new=not old),
            *([shown] if shown else []),
            _file(name, h, script_path, [], new=True, text=script.decode()),
        ],
        "title": _title(kind, about["stop"]),
        "say": about["say"],
        "home_label": h.label,
        "project": project,
        "warnings": warnings,
        **_facts(h, kind, about["stop"]),
    }


def update_preview(homes: list[Home], guard: str, store: writes.ConfirmStore) -> dict:
    """Give an older guard today's script, under its old name: the settings entry stays as it is, so the
    guard is never off in between. Undo brings the old script back."""
    for h in homes:
        if not guard.startswith(h.id + ":"):
            continue
        wsl.check(h.root)
        g = next((g for g in _guards(h) if g["id"] == guard), None)
        if g is None:
            break
        path = file_of(h, {"guard": g["_name"]})
        old = path.read_bytes() if path.is_file() else b""
        if not g["stale"] or not guard_script.stale(old, guard_script.read(old) or {"whole": False}):
            raise writes.WriteRefused("This guard changed since the page was read. Read again, then try again.", "changed")
        new = guard_script.script(g["kind"], g["stop"], g["say"])
        item = {**global_edit._item({"guard": g["_name"], "home": h.id}, global_edit.basis_of(old), new), "ours": {"script": "updated"}}
        return {
            "confirm_id": store.issue(global_edit.KIND, {"files": [item], "title": f"Updated guard: {g['name']}"}),
            "files": [_file(g["_name"], h, path, [], text=new.decode())],
            "title": g["name"], "say": g["say"], "home_label": h.label, "project": g["project"], "warnings": [],
            **_facts(h, g["kind"], g["stop"]),
        }
    raise writes.NotFound("no such guard")


def switch_preview(homes: list[Home], guard: str, on: bool, store: writes.ConfirmStore) -> dict:
    """Turn a guard off or on: one value in its settings entry, so its place and its words stay as they are."""
    for h in homes:
        if not guard.startswith(h.id + ":"):
            continue
        wsl.check(h.root)
        g = next((g for g in _guards(h, test=False) if g["id"] == guard), None)
        if g is None:
            break
        now, name = g["_entry"], g["_name"]
        ready = _entry(h, name, _shell(h) or "")
        if now is None or (not is_off(h, name, now) if on else now != ready):
            raise writes.WriteRefused("This guard changed since the page was read. Read again, then try again.", "changed")
        path = Path(g["_settings"])
        if path.is_symlink():
            raise writes.WriteRefused("This settings file is a link to another file; wellkept won't write through it.", "link")
        if on:
            script = file_of(h, {"guard": name})
            if g["state"] == "broken" or not script.is_file():
                raise writes.WriteRefused(f"This guard can't be turned on: {g['problem']}. Nothing was changed.", "no-effect")
            must_work(h, name, script.read_bytes())
        raw, value = path.read_bytes(), ready["matcher"] if on else OFF
        try:
            new = json_text.change(_text(raw), AT, now, "matcher", value)
        except ValueError:
            new = None
        if new is None:
            raise writes.WriteRefused("The settings changed since wellkept read them. Read again, then try again.", "changed")
        new = _raw(new, raw)
        item = {**global_edit._item({"settings": str(path), "home": h.id}, global_edit.basis_of(raw), new), "ours": {"switched": {**now, "matcher": value}, "was": now["matcher"]}}
        return {
            "confirm_id": store.issue(global_edit.KIND, {"files": [item], "title": f"Guard turned {'on' if on else 'off'}: {g['name']}"}),
            "files": [_file(path.name, h, path, settings_edit.masked_bytes_diff(raw, new))],
            "title": g["name"], "home_label": h.label,
        }  # fmt: skip
    raise writes.NotFound("no such guard")


def remove_preview(homes: list[Home], guard: str, store: writes.ConfirmStore) -> dict:
    """Take a guard's entry and script away, also when it doesn't work any more. Undo brings both back."""
    for h in homes:
        if not guard.startswith(h.id + ":"):
            continue
        wsl.check(h.root)
        g = next((g for g in _guards(h, test=False) if g["id"] == guard), None)
        if g is None:
            break
        items, files = [], []
        if g["_settings"]:
            path = Path(g["_settings"])
            if path.is_symlink():
                raise writes.WriteRefused("This settings file is a link to another file; wellkept won't write through it.", "link")
            if g["_entry"] and len(g["_entry"].get("hooks") or []) != 1:
                raise writes.WriteRefused("Someone added another hook to this guard's settings entry. Take the guard out by hand.", "changed")
            raw = path.read_bytes()
            if g["_entry"] is None:
                raise writes.WriteRefused(f"{path.name} isn't valid JSON, so wellkept can't take the guard's entry out. Fix the file by hand first.", "not-json")
            try:
                new = _raw(json_text.take_out(_text(raw), AT, g["_entry"]), raw)
            except (ValueError, TypeError, AttributeError):
                raise writes.WriteRefused("The settings changed since wellkept read them. Read again, then try again.", "changed") from None
            items.append({**global_edit._item({"settings": str(path), "home": h.id}, global_edit.basis_of(raw), new), "ours": {"removed": g["_entry"]}})
            files.append(_file(path.name, h, path, settings_edit.masked_bytes_diff(raw, new)))
        script = file_of(h, {"guard": g["_name"]})
        if script.exists():
            items.append({"ref": {"guard": g["_name"], "home": h.id}, "basis": global_edit.basis_of(global_edit._read(script)), "new": None, "ours": {"script": "removed"}})
            files.append(_file(g["_name"], h, script, []))
        title = f"Removed guard: {g['name']}"
        return {"confirm_id": store.issue(global_edit.KIND, {"files": items, "title": title}), "files": files, "title": g["name"], "home_label": h.label}
    raise writes.NotFound("no such guard")


# ---- the page


def _no_hooks(h: Home, project: str | None) -> str | None:
    """The settings file that switches every hook off here."""
    for scope, path in retention.settings_files(h, project):  # the strongest first
        try:
            data = settings_check.in_effect(path, scope == "managed")
        except OSError:
            continue
        if isinstance(data.get("disableAllHooks"), bool):
            return h.display(path) if data["disableAllHooks"] else None
    return None


def _problem(h: Home, name: str, project: str | None, group: dict | None, test: bool, off: Path | None = None) -> tuple[dict | None, str, str | None]:
    """(what the script says it is, "ok" | "paused" | "broken" | "unknown" | "off", why). `off`: its settings
    file, when an error turned that off."""
    path = h.config_dir / "hooks" / name
    if off:
        try:
            about = guard_script.read(fs.read_bytes(path))
        except OSError:
            about = None
        return about, "off", settings_check.not_active(h.display(off))
    if not fs.is_file(path):
        return None, "broken", "script missing"
    try:
        raw = fs.read_bytes(path)
        if about := guard_script.read(raw):
            about["stale"] = guard_script.stale(raw, about)
    except OSError:
        return None, "broken", "script can't be read"
    if about is None or not about["whole"]:
        return about, "broken", "script broken or changed"
    if group is None:
        return about, "broken", "no settings file uses it"
    if h.windows and _shell(h) is None:
        return about, "broken", "Git for Windows is gone, and the guard needs its shell"
    if is_off(h, name, group):
        return about, "paused", None
    if group != _entry(h, name, _shell(h)):
        return about, "broken", "settings entry was changed"
    if off := _no_hooks(h, project):
        return about, "broken", f"hooks are turned off (disableAllHooks in {off})"
    if not test:
        return about, "ok", None
    hook = group["hooks"][0]  # every byte is ours, so starting it is safe
    argv, took = [hook["command"], *hook["args"]], []
    code = _try(h, argv, guard_script.sample(about))  # the verdict; the runs after it are only for the time
    for _ in range(3 if code == 2 and gitcheck.on_system(h, argv) == argv else 0):  # from the other side the time would hold the trip
        began = time.perf_counter()
        if _try(h, argv, guard_script.sample(about)) != 2:
            break
        took.append((time.perf_counter() - began) * 1000)
    if len(took) == 3:  # the fastest: the page is read at the same time, which slows the others
        about["ran_ms"] = max(1, round(min(took)))
    if code is None:
        return about, "unknown", "wellkept couldn't try it from here"
    return about, *(("ok", None) if code == 2 else ("broken", "it runs, but doesn't stop what it should"))


def _guards(h: Home, test: bool = True) -> list[dict]:
    found, used, unread = [], set(), None
    for project in [None, *_projects(h)]:
        files = [_settings(h, project)]
        if project:
            files.append(files[0].with_name("settings.json"))
        for path in files:
            try:
                if project and path.name == "settings.json" and fs.resolve(path.parent) == fs.resolve(h.config_dir):
                    continue  # the home folder itself: that's the user's own file
                data, error = read_json(path, bom_ok=True)
                off = settings_check.is_off(data, error)
                text = (read_text(path) or "") if off and not isinstance(data, dict) else ""
            except wsl.Stopped as e:  # a Windows home can know a project inside WSL
                unread = e.distro
                continue
            except OSError:
                continue
            for name in dict.fromkeys(m[0] for m in re.finditer(rf"(?<=[\\/]){NAME.pattern}", text)):  # broken JSON: only its name is certain
                used.add(name)
                found.append((name, project, path, None, True))
            groups = data.get("hooks") if isinstance(data, dict) else None
            groups = groups.get("PreToolUse") if isinstance(groups, dict) else None
            for group in groups if isinstance(groups, list) else []:
                hooks = group.get("hooks") if isinstance(group, dict) else None
                for hook in hooks if isinstance(hooks, list) else []:
                    if isinstance(hook, dict) and (script := script_of(hook)):
                        name = script.replace("\\", "/").rsplit("/", 1)[-1]
                        used.add(name)
                        found.append((name, project, path, group, off))
    try:
        left = [f.name for f in fs.children(h.config_dir / "hooks") if NAME.fullmatch(f.name) and f.name not in used]
    except OSError:
        left = []
    found += [(name, None, None, None, False) for name in left]

    def row(it: tuple) -> dict:
        name, project, path, group, off = it
        about, state, why = _problem(h, name, project, group, test, path if off else None)
        if path is None and unread and about and about["whole"]:
            state, why = "unknown", f"a project in {unread} may use it, and {unread} is stopped"
        about = about or {"kind": "unknown", "stop": [], "say": ""}
        label = _title(about["kind"], about["stop"]) if about["kind"] in guard_script.ALLOWED else re.sub(r"^wellkept-|-[0-9a-f]{6}\.sh$|\.sh$", "", name).replace("-", " ")
        key = hashlib.sha256(f"{path}|{name}".encode()).hexdigest()[:12]
        return {
            "id": f"{h.id}:guard:{key}", "home": h.id, "home_label": h.label, "scope": "project" if project else "user", "project": project,
            "kind": about["kind"], "stop": about["stop"], "say": about["say"], "name": label, "state": state, "problem": why,
            "stale": state in ("ok", "unknown") and about.get("stale", False),  # broken ones are made again anyway
            "cost_ms": COST_MS[h.windows], "ran_ms": about.get("ran_ms"), "script": name, "tools": _tools(h), "file": h.display(path) if path else None,
            "changed": fs.mtime(h.config_dir / "hooks" / name),
            "_name": name, "_settings": str(path) if path else None, "_entry": group,
        }

    return fs.each(row, found)


# Rules in instruction files that name a command. Rules only, no AI: a "never" word (or a heading that is
# one), and after it a command in backticks.
NEVER = re.compile(
    r"\b(?:never|don['’]t|do not|must not)\b(?![\s*_:]*(?:assume|forget|expect|worry|hesitate|skip|need|have to)\b)[*_:]*\s*(?:(?:use|run|call|type)\b\s*)?", re.IGNORECASE
)
BARE = re.compile(r"\s*(?:[-*+]|\d+\.)?\s*(?:(?:use|run|call|type)\s+)?[*_]*`", re.IGNORECASE)  # a line that starts with its command
NEVER_HEADING = re.compile(r"^#+\s*[*_]*(?:never|don['’]ts?|do not|forbidden)\b", re.IGNORECASE)
CLAUSE_END = re.compile(
    r"[.;!][*_]*(?=\s|$)|(?:^|[,:]?\s)(?:use|instead|but|run|prefer|only|without|except|other than|apart from|besides|before|after|until|unless|than|when|if)\b", re.IGNORECASE
)
COMMANDS = set(
    "git gh npm npx pnpm yarn bun bunx deno node pip pip3 uv uvx python python3 poetry cargo go make brew apt apt-get rm dd chmod chown "
    "sudo kill pkill killall tmux systemctl docker docker-compose podman kubectl helm terraform ssh scp rsync curl wget psql mysql "
    "prisma supabase vercel netlify wrangler fly heroku aws gcloud az".split()
)


def ideas_in(text: str) -> list[dict]:
    out, fenced, heading = [], False, False
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        if line.startswith("#"):
            heading = bool(NEVER_HEADING.match(line))
            continue
        rest = ""
        for m in NEVER.finditer(line):
            part = line[m.end() :]
            words = re.sub(r"`[^`]*`", lambda c: "`" * len(c[0]), part)  # `docker run` doesn't end the clause
            rest += " " + (part[: end.start()] if (end := CLAUSE_END.search(words)) else part)
        if not rest and heading and BARE.match(line):
            rest = line
        spans = [s.strip() for s in re.findall(r"`([^`]+)`", rest)]
        stop = list(dict.fromkeys(s for s in spans if s.split() and s.split()[0] in COMMANDS))
        kind = "command" if stop else "env" if re.search(r"(?<![\w/])\.env\b(?!\.example)", rest) else None
        if kind is None:
            continue
        plain = redact(re.sub(r"^\s*(?:[-*+]|\d+\.)\s+(?:\[.\]\s+)?", "", line).strip())[:300]
        say = guard_script.SAY_ENV if kind == "env" else "Rule: " + re.sub(r"[`*]", "", plain)
        try:
            stop, say = guard_script.clean(kind, stop, "".join(c for c in say if c.isprintable()))
        except ValueError:
            continue
        out.append({"kind": kind, "stop": stop, "say": say, "text": plain, "line": n})
    return out


def _ideas(homes: list[Home], h: Home, guards: list[dict]) -> list[dict]:
    out: list[dict] = []
    files = [i for i in inventory.known(homes) if i["home"] == h.id and i["kind"] == "instructions" and i["scope"] in ("user", "project") and i.get("_path")]
    texts = fs.each(lambda i: read_text(Path(i["_path"])), files)
    for i, text in sorted(zip(files, texts), key=lambda x: x[0]["scope"] != "user"):
        project = big_drive(i["project"]) if i["project"] else None
        for idea in ideas_in(text or ""):
            covers = lambda g: g["kind"] == idea["kind"] and set(idea["stop"]) <= set(g["stop"]) and g["project"] in (None, project)
            if any(map(covers, [*guards, *out])):
                continue
            out.append({**idea, "home": h.id, "home_label": h.label, "project": project, "where": f"{i['source']}:{idea['line']}"})
    return out


def _leaks(h: Home, projects: list[str]) -> tuple[list[dict], list[str]]:
    """.env files that git would take, and the projects git couldn't be asked about."""
    repos = [p for p in sorted(projects, key=len) if retention._repo_root(h.local(p))]
    out, seen, unchecked = [], set(), []
    for project, files in zip(repos, fs.each(lambda p: gitcheck.open_env_files(h, p), repos)):
        if files is None:
            unchecked.append(project)
        for f in files or []:
            if (full := h.local(project) / f["file"]) not in seen:  # a project inside another one
                seen.add(full)
                out.append({**f, "home": h.id, "home_label": h.label, "project": project})
    return out, unchecked


def build(homes: list[Home]) -> dict:
    def one(h: Home) -> dict:
        known = _projects(h)
        projects = [p for p, there in zip(known, fs.each(lambda p: is_folder(h.local(p)), known)) if there]
        guards = _guards(h)
        leaks, unchecked = _leaks(h, projects)
        return {"guards": guards, "ideas": _ideas(homes, h, guards), "leaks": leaks, "unchecked": unchecked,
                "places": [{"home": h.id, "home_label": h.label, "projects": projects}]}

    now = time.time()
    nothing = {"guards": [], "ideas": [], "leaks": [], "unchecked": [], "places": []}
    out: dict = {k: [] for k in nothing}
    inventory.known(homes)  # before this read begins: it may be a full read of its own
    with fs.one_read():
        with wsl.noting() as seen:
            for h in homes:
                got = wsl.last_known(("guards", h.id), h.root, lambda: one(h), nothing)
                for k in out:
                    out[k] += got[k]
        out["stopped"] = wsl.notes(seen)
    out["guards"] = [{k: v for k, v in g.items() if not k.startswith("_")} for g in out["guards"]]
    out["generated_at"] = now
    return out
