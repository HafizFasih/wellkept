"""Copy one row of the Sync page to the other side.

preview -> confirm -> apply -> undo, saved by global_edit like every other edit: backups
first, all files or none, a last look right before each write. Measured with Claude Code 2.1.358:
- A new chat uses a copied skill, setting or note; a copied cleanupPeriodDays holds, on Windows too.
- Files are copied byte for byte. Only a script that goes to WSL gets Linux line ends: with Windows ones
  it can't run there.
- A file that was there keeps its permissions, a new one is private (modes.py). A script for WSL may run.
Never copied: files that can hold keys, and every row that sync.py doesn't call "copy"."""

import base64
import json
from pathlib import Path

from wellkept import fs, writes, wsl
from wellkept.features import global_edit, memory_place, moved, note_save, settings_edit, sync
from wellkept.features.memory_delete import ENTRY, lines_for, split
from wellkept.homes import Home
from wellkept.parse import elsewhere
from wellkept.parse.common import _never_open, no_passwords, redact

KIND = "sync-copy"
LISTS = ("permissions.deny", "permissions.ask", "deniedMcpServers")  # a copy replaces the whole list, so it can drop protection
TOPS = {"skill": "skills", "agent": "agents", "command": "commands", "style": "output-styles"}
MAY = ("CLAUDE.md", "rules", *TOPS.values())  # what a copy may write in a home, besides settings.json and notes


def _at(h: Home) -> str:
    return "on Windows" if h.windows else "in WSL"


# --- where a file goes --------------------------------------------------------------------------


def _mem(h: Home, project: str) -> Path:
    mem = memory_place.folder_for(h, project) or note_save.normal_place(h, project)
    note_save._no_links(mem)
    return mem


def target(homes: list[Home], ref: dict) -> tuple[Path, Home]:
    """The file of a {"sync": ...} ref, for global_edit. Written by plan() only, and checked again here."""
    s = ref["sync"]
    h = next((h for h in homes if h.id == s.get("home")), None)
    parts = str(s.get("file", "")).split("/")
    if h is None or not all(parts) or {".", ".."} & set(parts) or sync.HOLDS_KEYS.search(s["file"]):
        raise writes.NotFound("no such file")
    wsl.check(h.root)
    if "project" not in s and parts[0] not in MAY:
        raise writes.NotFound("no such file")
    if h.windows and elsewhere.bad_name(s["file"]):
        raise writes.WriteRefused("Windows can't have a file with this name.", "name")
    if "project" in s:  # `mem`: where its notes were at the preview, or are now (undo)
        path = Path(s["mem"]) if "mem" in s else _mem(h, s["project"])  # a copy from before this was kept has none
        note_save._no_links(path)
    else:
        path = h.config_dir
    for part in parts:
        path = path / part
        if fs.is_link(path):
            raise writes.WriteRefused(f"{no_passwords(part)} {_at(h)} is a link to another place, so wellkept won't write through it.", "link")
    if _never_open(path):
        raise writes.NotFound("no such file")
    return path, h


def _script(rel: str, raw: bytes) -> bool:
    return b"\0" not in raw and (rel.endswith((".sh", ".bash")) or raw.removeprefix(sync.BOM).startswith(b"#!"))


# --- what a copy does ---------------------------------------------------------------------------


def shown(rel: str, old: bytes | None, new: bytes | None) -> list[str]:
    """The diff the page sees: keys hidden, nothing of a picture."""
    if b"\0" in (old or b"") + (new or b""):
        return []
    hide = no_passwords if rel.endswith(".md") else redact
    text = lambda b: hide((b or b"").removeprefix(sync.BOM).replace(b"\r\n", b"\n").decode("utf-8", errors="replace"))
    return sync._diff(text(old), text(new))


def _entry(ref: dict, name: str, old: bytes | None, new: bytes | None) -> dict:
    """One file of the copy: what is saved, and what the page shows of it."""
    item = {"ref": ref, "basis": global_edit.basis_of(old or b""), "new": None if new is None else base64.b64encode(new).decode()}
    if new is not None and _script(name, new):
        item["script"] = True
    what = "removed" if new is None else "new" if old is None else "changed"
    return {"item": item, "show": {"name": no_passwords(name), "what": what, "diff": shown(name, old, new)}}


def _read(p: Path) -> bytes | None:
    if p.is_dir():
        raise _file_or_folder(p.name)
    return fs.read_bytes(p) if p.exists() else None


def _file_or_folder(name: str) -> writes.WriteRefused:
    return writes.WriteRefused(f"{no_passwords(name)} is a file on one side and a folder on the other, so wellkept can't copy this. Rename one of them first.", "shape")


def _above(rel: str) -> list[str]:
    """The folders a file is in: a/b for a/b/c.md, and a."""
    parts = rel.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def _file_entries(homes: list[Home], x: sync.Thing, y: sync.Thing | None, dst: Home) -> list[dict]:
    """The files of a skill, agent, command, output style or instruction file."""
    if x.kind == "skill":
        top, single = f"skills/{y.name if y else x.name}", False
    else:
        top, single = (y or x).name, True
        top = top if x.kind == "instructions" else f"{TOPS[x.kind]}/{top}.md"
    theirs = {rel: p for rel, p in y.files.items() if not sync.HOLDS_KEYS.search(rel)} if y else {}
    # Windows takes Readme.md and README.md for one file.
    low = lambda rel: rel.lower() if dst.windows else rel
    names = {low(rel): rel for rel in theirs}
    if y and not single:
        ours, others = {low(r): r for r in x.files}, {low(r): r for r in y.files}
        for a, b in ((ours, others), (others, ours)):
            if clash := next((a[up] for rel in b for up in _above(rel) if up in a), None):
                raise _file_or_folder(clash)
    out, kept, new_names = [], set(), set()
    for rel, p in x.files.items():
        if sync.HOLDS_KEYS.search(rel):
            continue
        there = next(iter(theirs), None) if single else names.get(low(rel))
        if there in kept or low(rel) in new_names:
            raise writes.WriteRefused(f"{no_passwords(rel)} is there twice in other capital letters, and Windows can't keep both.", "name")
        kept.add(there) if there is not None else new_names.add(low(rel))
        ref = {"sync": {"home": dst.id, "file": top if single else f"{top}/{there or rel}"}}
        path, _ = target(homes, ref)
        old, new = _read(path), fs.read_bytes(p)
        if there is None and old is not None:
            raise writes.WriteRefused(f"{no_passwords(rel)} is already there. Read again and look once more.", "changed")
        if not dst.windows and _script(rel, new):
            new = new.removeprefix(sync.BOM).replace(b"\r\n", b"\n")  # a BOM hides the first line from Linux too
        if old is None or sync._plain(old) != sync._plain(new):
            out.append(_entry(ref, Path(rel).name if single else there or rel, old, new))
    for rel in theirs:
        if rel not in kept:
            ref = {"sync": {"home": dst.id, "file": f"{top}/{rel}"}}
            out.append(_entry(ref, rel, _read(target(homes, ref)[0]), None))
    return out


def _note_entries(homes: list[Home], db: Path, x: sync.Thing, dst: Home) -> list[dict]:
    """A note, with its line in MEMORY.md: without that line Claude doesn't know of the note (measured)."""
    folder, rel = x.value
    project = next((p for q in moved._known(dst, db) if str(dst.local(p := sync._main(dst, q))).lower() == folder), None)
    if project is None:
        raise writes.NotFound("no such project")
    note_save.memory_must_be_on(dst, project)
    mem = str(_mem(dst, project))
    ref = lambda file: {"sync": {"home": dst.id, "project": project, "mem": mem, "file": file}}
    path, _ = target(homes, ref(rel))
    index, _ = target(homes, ref("MEMORY.md"))
    old, new = _read(path), fs.read_bytes(x.files[rel])
    out = [_entry(ref(rel), rel, old, new)] if old is None or sync._plain(old) != sync._plain(new) else []
    top = x.files[rel]
    for _ in rel.split("/"):
        top = top.parent
    source = split(_read(top / "MEMORY.md"))[1]
    if ours := lines_for(source, rel):
        line = source[ours[0]].rstrip(b"\r\n")
        now = _read(index)
        bom, lines = split(now)
        had = None
        if there := lines_for(lines, rel):
            had = lines[there[0]]
            lines[there[0]] = line + had[len(had.rstrip(b"\r\n")) :]
            after = bom + b"".join(lines)
        else:
            after = note_save._add_line(now, line.decode("utf-8", errors="replace"))
        if after != now:
            text = lambda ln: ln.decode("utf-8", errors="replace").strip()
            e = _entry(ref("MEMORY.md"), "MEMORY.md", now, after)
            e["item"]["ours"] = {"lines": [[text(line), None if had is None else text(had)]], "files": [rel] if old is None and had is None else []}
            out.append(e)
    return out


def _setting_entries(homes: list[Home], x: sync.Thing, dst: Home, store: writes.ConfirmStore) -> tuple[list[dict], list[str]]:
    group, _, key = x.name.rpartition(".")

    def change(data: dict) -> dict:
        if not group:
            return {**data, key: x.value}
        old = data.get(group, {})
        if not isinstance(old, dict):
            raise writes.WriteRefused(f'"{group}" in settings.json {_at(dst)} isn\'t a group. Change it by hand.', "shape")
        return {**data, group: {**old, key: x.value}}

    out, item = settings_edit.plan_change(homes, dst.id, dst.config_dir / "settings.json", change, store)
    return [{"item": item, "show": {"name": "settings.json", "what": "new" if out["created"] else "changed", "diff": out["diff"]}}], out["warnings"]


def _plan(homes: list[Home], db: Path, row_id: str, to: str, store: writes.ConfirmStore) -> dict:
    two = sync.pair(homes)
    if not two or to not in [h.id for h in two]:
        raise writes.NotFound("no such side")
    for h in two:
        wsl.check(h.root)
    got, _ = sync._read(homes, db)
    row = next((r for r in got["rows"] if r["id"] == row_id), None)
    if row is None:
        raise writes.NotFound("no such row")
    if row["can"] != "copy":
        raise writes.WriteRefused(row["why"] or "wellkept doesn't copy this.", "not-copyable")
    if to not in row["copy_to"]:
        raise writes.NotFound("nothing to copy")
    dst = next(h for h in two if h.id == to)
    x, y = row["_things"] if two[1] is dst else reversed(row["_things"])
    said: list[str] = []
    if x.kind == "setting":
        entries, said = _setting_entries(homes, x, dst, store)
    elif x.kind == "memory":
        entries = _note_entries(homes, db, x, dst)
    else:
        entries = _file_entries(homes, x, y, dst)
    if not entries:
        raise writes.WriteRefused("Nothing would change.", "same")

    flags = [f for f in row["flags"] if f["to"] == to and f["effect"] != "keys"]
    warnings = [{"code": f"w{i}", "text": f["text"], "strong": True} for i, f in enumerate(flags) if f["level"] == "bad"]
    if y and x.name in LISTS and isinstance(y.value, list) and isinstance(x.value, list) and (lost := [r for r in y.value if r not in x.value]):
        names = ", ".join(redact(r if isinstance(r, str) else json.dumps(r)) for r in lost[:5]) + (f" and {len(lost) - 5} more" if len(lost) > 5 else "")
        warnings.append({"code": "lost", "strong": True, "text": f"This replaces the whole list, so these are gone {_at(dst)}: {names}."})
    warnings += [{"code": f"s{i}", "text": t} for i, t in enumerate(said)]
    if row["changed"] == "both":
        warnings.insert(0, {"code": "changed", "strong": True, "text": f"It changed on both sides since they were last the same. This replaces the version {_at(dst)}."})
    elif row["changed"] == to:
        warnings.insert(0, {"code": "changed", "strong": True, "text": f"It changed {_at(dst)} since they were last the same, and this replaces that change."})
    return {
        "items": [e["item"] for e in entries],
        "files": [e["show"] for e in entries],
        "warnings": warnings,
        "notes": [f["text"] for f in flags if f["level"] != "bad"],
        "left_out": sorted(no_passwords(rel) for rel in x.files if sync.HOLDS_KEYS.search(rel)),
        "name": row["name"], "kind": row["kind"], "to": to, "home_label": dst.label,
    }  # fmt: skip


def preview(homes: list[Home], db: Path, row: str, to: str, store: writes.ConfirmStore) -> dict:
    p = _plan(homes, db, row, to, store)
    cid = store.issue(KIND, {"row": row, "to": to, "items": p["items"], "warnings": [w["code"] for w in p["warnings"]]})
    return {"confirm_id": cid, **{k: v for k, v in p.items() if k != "items"}}


@wsl.one_write
def apply(homes: list[Home], db: Path, store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str]) -> dict:
    d = store.take(confirm_id, KIND)
    if set(d["warnings"]) - set(acknowledged):
        raise writes.WriteRefused("Confirm the warnings first. Preview again.", "needs-ack")
    try:  # looked at once more, both sides: what is written is what you saw
        p = _plan(homes, db, d["row"], d["to"], store)
    except writes.NotFound:
        p = None
    if p is None or p["items"] != d["items"] or [w["code"] for w in p["warnings"]] != d["warnings"]:
        raise writes.WriteRefused("Something changed since the preview, so nothing was copied. Preview again.", "changed")
    before = sync.last_same(homes, d["row"])
    done = global_edit.save(homes, {"files": d["items"], "title": p["name"], "sync": {"row": d["row"], "before": before}})
    sync.remember(homes, db, d["row"])
    return {"undo_id": done["undo_id"], "name": p["name"], "home_label": p["home_label"]}


def ours_now(ours: dict, names: dict[str, str | None]) -> dict:
    """The same after a reconnect gave copied notes other names (None: the note stays, so its line does too)."""

    def follow(line: str | None) -> str | None:
        raw = (line or "").encode()
        for old, new in names.items():
            if new != old and lines_for([raw], old):
                a, b = ENTRY.match(raw).span(1)
                return new and (raw[:a] + new.encode() + raw[b:]).decode()
        return line

    pairs = [(follow(ln), follow(was)) for ln, was in ours["lines"]]
    return {"lines": [[ln, was] for ln, was in pairs if ln is not None], "files": [n for f in ours["files"] if (n := names.get(f, f))]}


def without_ours(ours: dict, cur: bytes | None) -> bytes | None:
    """MEMORY.md without the lines a copy added, or with the ones it replaced. Everything written since stays."""
    if cur is None:
        return None
    bom, lines = split(cur)
    was = dict(ours["lines"])
    gone = {i for f in ours["files"] for i in lines_for(lines, f)}  # also one that was reworded since: its note goes
    out = []
    for i, ln in enumerate(lines):
        text = ln.decode("utf-8", errors="replace").strip()
        if text in was and was[text] is not None:
            out.append(was[text].encode() + ln[len(ln.rstrip(b"\r\n")) :])
        elif text not in was and i not in gone:
            out.append(ln)
    return bom + b"".join(out)


def undo_words(files: list[tuple[dict, object, object]]) -> str:
    """For the undo dialog. `files`: (record, now, before)."""
    if not (files := [x for x in files if x[1] != x[2]]):
        return "Nothing is left to undo: the copied files are gone, or belong to the project itself now."
    count = lambda n, one, many: [f"{n} {one if n == 1 else many}"] if n else []
    gone = sum(b is None for _, _, b in files)
    back = sum(c is None for _, c, _ in files)
    parts = count(gone, "file moves to wellkept's trash", "files move to wellkept's trash") + count(back, "file comes back", "files come back")
    parts += count(len(files) - gone - back, "file goes back to how it was", "files go back to how they were")
    return f"The copy is undone: {', '.join(parts)}."
