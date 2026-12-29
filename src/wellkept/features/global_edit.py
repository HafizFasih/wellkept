"""Edit a home's global CLAUDE.md (loaded in every project there) or one memory note.

preview -> confirm -> apply -> undo, tried on copies of real files first:
- The page sends text as a browser holds it (\\n line ends, no BOM); the file's own style
  (CRLF, BOM) is put back on save, so only the lines you changed differ.
- `basis` is the hash of the file as the page loaded it: if Claude Code (or anything) wrote it
  since, the save is refused instead of overwriting that change.
- Before writing, the old bytes go to `~/.wellkept/trash/<id>/` with a manifest; the write is
  atomic. A home without the file gets a new one (never overwrites anything).
- Undo puts the old bytes back only if the file is still what we wrote; undoing a created file
  moves it into the trash folder (nothing is deleted).
- A guard (features/guards.py) is one save of several files. Its undo also works when a file changed
  since: only our settings entry, our ignore line and our script are taken out again.
"""

import base64
import shutil
import time
import traceback
from collections.abc import Callable

from pathlib import Path

from wellkept import fs, modes, writes, wsl
from wellkept.features import inventory, memory_delete, memory_manager, memory_place, settings_words
from wellkept.features.memory_delete import TRASH_ID, diff
from wellkept.features.memory_manager import front_matter
from wellkept.homes import Home
from wellkept.parse import header

BOM = b"\xef\xbb\xbf"
MAX_BYTES = 200_000
KIND = "global-edit"


def _home(homes: list[Home], home_id: str) -> Home:
    h = next((h for h in homes if h.id == home_id), None)
    if h is None:
        raise writes.NotFound("no such home")
    return h


def _read(path) -> bytes:
    wsl.check(path)
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return b""


def basis_of(raw: bytes) -> str:
    """The hash the page gets with the text; "" when there is no file."""
    return writes.sha(raw) if raw else ""


def to_disk(text: str, old: bytes) -> bytes:
    """Browser text in the old file's style: same BOM, CRLF if the file used CRLF."""
    bom = old.startswith(BOM)
    body = old[len(BOM) :] if bom else old
    crlf = body.count(b"\r\n") * 2 > body.count(b"\n")
    t = text.replace("\r\n", "\n").lstrip("\ufeff")
    if crlf:
        t = t.replace("\n", "\r\n")
    return (BOM if bom else b"") + t.encode("utf-8")


def _diff(old: bytes, new: bytes) -> list[str]:
    return diff(old or None, new or None)


def _target(homes: list[Home], ref: dict) -> tuple[Path, Home]:
    """The file a save is about, found by the server: a home's global CLAUDE.md ({"home": id})
    or a memory note ({"note": id}, looked up like Delete does). Never a path from the page."""
    if "guard" in ref or "exclude" in ref:  # set by the server (guards), checked again there
        from wellkept.features import guards

        h = _home(homes, ref.get("home", ""))
        return guards.file_of(h, ref), h
    if "sync" in ref:  # set by the server (sync_copy), checked again there
        from wellkept.features import sync_copy

        return sync_copy.target(homes, ref)
    if "item" in ref:
        return inventory.editable(homes, ref["item"])
    if "settings" in ref:  # set by the server (settings_edit), checked again here
        from wellkept.features import settings_edit

        h = _home(homes, ref.get("home", ""))
        if not settings_edit.known_file(h, ref["settings"]):
            raise writes.NotFound("no such settings file")
        return Path(ref["settings"]), h
    if "note" in ref:
        loc = memory_delete.locate(homes, ref["note"])
        if loc is None:
            raise writes.NotFound("no such note")
        return loc["mem"] / loc["file"], loc["home"]
    h = _home(homes, ref.get("home", ""))
    return h.config_dir / "CLAUDE.md", h


def split_head(text: str) -> tuple[str, str]:
    """(top block incl. its closing '---' line, body) exactly as written; ("", text) if none."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip().lstrip("\ufeff") != "---":
        return "", text
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "".join(lines[: i + 1]), "".join(lines[i + 1 :])
    return "", text


def _last_part(project: str) -> str:
    return str(project).replace("\\", "/").rstrip("/").split("/")[-1]


def _norm(body: str) -> str:
    return " ".join(body.split())


def _check(path: Path, basis: str) -> bytes:
    """The file's bytes, if it may be saved: not a link, unchanged since `basis`, UTF-8 text."""
    wsl.check(path)
    if path.is_symlink():
        raise writes.WriteRefused("This file is a link to another file; edit that file instead.", "link")
    old = _read(path)
    if basis_of(old) != basis:
        raise writes.WriteRefused(
            "The file changed after you opened it (Claude Code may have written to it). Reload to see the new version, then edit again.",
            "changed",
        )
    try:
        old.decode("utf-8")
    except UnicodeDecodeError:
        raise writes.WriteRefused(
            "This file has bytes that aren't UTF-8 text, so saving from here would change them. Edit it in a text editor instead.",
            "not-text",
        ) from None
    return old


def _item(ref: dict, basis: str, new: bytes) -> dict:
    return {"ref": ref, "basis": basis, "new": base64.b64encode(new).decode()}


def preview(homes: list[Home], home_id: str, text: str, basis: str, store: writes.ConfirmStore) -> dict:
    """Save a home's global CLAUDE.md (created if the home has none)."""
    out, _, _ = _preview(homes, {"home": home_id}, text, basis, store)
    return out


def preview_note(homes: list[Home], note_id: str, text: str, basis: str, store: writes.ConfirmStore) -> dict:
    """Save a memory note (never creates one). Also lists its exact copies (same body anywhere,
    found by the server) and, if the body changed, offers `confirm_all`: the same body written into
    every copy, each keeping its own top block. Without it the copies keep the old text."""
    out, old, item = _preview(homes, {"note": note_id}, text, basis, store)
    path, _ = _target(homes, {"note": note_id})
    old_text = old.decode("utf-8")
    old_fm, old_body = front_matter(old_text)
    new_fm, new_body = front_matter(text)
    desc = lambda fm: (fm or {}).get("description", "")
    out["index_stale"] = f"({path.name})".encode() in _read(path.parent / "MEMORY.md") and desc(old_fm) != desc(new_fm)

    # The last full read says which notes are copies; each one is read again below. If it doesn't know
    # this note as it is now, read everything.
    built = memory_manager.kept(homes)
    me = next((n for n in built["notes"] if n["id"] == note_id), None) if built else None
    if me is None or me["sha"] != basis:
        built = memory_manager.build(homes)
        me = next((n for n in built["notes"] if n["id"] == note_id), None)
    folders = {f["id"]: f for f in built["folders"]}
    body_changed = _norm(old_body) != _norm(new_body)
    _, raw_new_body = split_head(text.replace("\r\n", "\n"))
    copies, items = [], [item]
    for cid in (me or {}).get("same_text_as", []):
        n = next((x for x in built["notes"] if x["id"] == cid), None)
        try:
            loc = memory_delete.locate(homes, cid)
        except wsl.Stopped as e:
            f = folders.get((n or {}).get("folder"), {})
            if n:
                copies.append({"id": cid, "name": n["name"], "file": n["file"], "home": n["home"], "home_label": f.get("home_label", ""), "project": _last_part(f.get("project", "")), "diff": [], "skip": str(e)})
            continue
        if n is None or loc is None:
            continue
        cpath = loc["mem"] / loc["file"]
        f = folders.get(n["folder"], {})
        info = {
            "id": cid,
            "name": n["name"],
            "file": loc["file"],
            "home": n["home"],
            "home_label": f.get("home_label", ""),
            "project": _last_part(f.get("project", "")),
            "diff": [],
        }
        try:
            cold = _check(cpath, basis_of(_read(cpath)))
        except writes.WriteRefused as e:
            info["skip"] = str(e)
            copies.append(info)
            continue
        ctext = cold.decode("utf-8").replace("\r\n", "\n").lstrip("\ufeff")
        if _norm(front_matter(ctext)[1]) != _norm(front_matter(old_text.replace("\r\n", "\n").lstrip("\ufeff"))[1]):
            continue  # changed since the last full read: not a copy any more
        head, _ = split_head(ctext)
        cnew = to_disk(head + raw_new_body, cold)
        if body_changed and cnew != cold:
            info["diff"] = _diff(cold, cnew)
            items.append(_item({"note": cid}, basis_of(cold), cnew))
        copies.append(info)
    out["copies"] = copies
    out["confirm_all"] = store.issue(KIND, {"files": items}) if len(items) > 1 else None
    return out


def preview_item(homes: list[Home], item_id: str, text: str, basis: str, store: writes.ConfirmStore) -> dict:
    """Save a skill, agent, command or instruction file (never creates one). `warnings` name header
    problems that make Claude Code ignore part of the file (measured)."""
    kind = item_id.split(":")[-2] if item_id.count(":") >= 2 else ""  # the home's id can hold a ":" too
    out, _, _ = _preview(homes, {"item": item_id}, text, basis, store)
    out["warnings"] = header_warnings(kind, text)
    out["reach"] = reach(homes, item_id)
    return out


def _still_there(homes: list[Home], i: dict) -> bool:
    try:
        return inventory.again(homes, i) is not None
    except wsl.Stopped:
        return True  # as last known


def reach(homes: list[Home], item_id: str) -> dict:
    """Where a saved change applies. User scope: every project in that home; `projects` counts the
    ones with chats (its projects folder), as nothing lists the rest. A same-named item of the same
    kind and scope in another home is listed in `elsewhere`: it keeps its old text."""
    me = inventory.find(homes, item_id)
    if me is None:
        raise writes.NotFound("no such item")
    h = next(x for x in homes if x.id == me["home"])
    projects = None
    if me["scope"] == "user":
        try:
            with fs.one_read():
                projects = sum(fs.is_dir(d) for d in fs.children(h.config_dir / "projects"))
        except OSError:
            projects = 0
    project = str(me["project"]).replace("\\", "/").rstrip("/").split("/")[-1] if me.get("project") else None
    labels = {x.id: x.label for x in homes}
    elsewhere = [
        {"home_label": labels.get(i["home"], i["home"]), "name": i["name"]}
        for i in inventory.known(homes)
        # Only user-level twins: in projects, every CLAUDE.md shares a name and means nothing here.
        if me["scope"] == "user" and i["home"] != me["home"] and (i["kind"], i["scope"], i["name"]) == (me["kind"], "user", me["name"])
        and _still_there(homes, i)
    ]
    return {"scope": me["scope"], "home_label": h.label, "projects": projects, "project": project, "elsewhere": elsewhere}


def header_warnings(kind: str, text: str) -> list[str]:
    """What the Inventory would say about this text (parse/header.py)."""
    if kind not in ("skill", "agent"):
        return []
    why = header.problem(kind, text)
    broken = header.read(text)[1]
    if not why and kind == "agent" and broken:  # no badge for notes beside the agents, but here one is being edited
        why = f"Claude Code takes this file for notes, not for an agent: {broken}"
    return [f"{why}."] if why else []


def _preview(homes: list[Home], ref: dict, text: str, basis: str, store: writes.ConfirmStore):
    path, h = _target(homes, ref)
    wsl.check(path)
    if not path.parent.is_dir():
        raise writes.WriteRefused(f"{h.label} has no Claude Code folder to save into.", "no-folder")
    old = _check(path, basis)
    new = to_disk(text, old)
    if len(new) > MAX_BYTES:
        raise writes.WriteRefused("That's over 200 KB; Claude Code would load all of it in every chat.", "too-big")
    if new == old:
        raise writes.WriteRefused("Nothing changed.", "same")
    item = _item(ref, basis, new)
    cid = store.issue(KIND, {"files": [item]})
    out = {"confirm_id": cid, "diff": _diff(old, new), "created": not path.exists(), "home_label": h.label}
    return out, old, item


def _backup_name(i: int) -> str:
    return "before.md" if i == 0 else f"before-{i}.md"


def _created_name(i: int) -> str:
    return "created.md" if i == 0 else f"created-{i}.md"


def _missing_folders(path: Path) -> list[Path]:
    out = []
    for d in path.parents:
        if d.exists():
            break
        out.append(d)
    return out  # the innermost first


def _put(path: Path, data: bytes | None, mode: int | None = None, was: str | None = None) -> list[Path]:
    """The file as `data` (None: gone), with the permissions it has unless `mode` says otherwise. Returns the folders it had to make."""
    if data is None:
        path.unlink(missing_ok=True)
        return []
    if path.exists():
        writes.atomic_write(path, data, mode, was)
        return []
    made = _missing_folders(path)
    for d in reversed(made):
        d.mkdir()
    try:
        writes.create_new(path, data, mode)
    except BaseException:
        _drop(made)
        raise
    return made


def _put_checked(path: Path, cur: bytes | None, data: bytes | None, mode: int | None = None) -> list[Path]:
    """`_put`, but only while the file is still what the plan was made from: looked at right before the
    write, because Claude Code can save a setting at any moment."""
    refused = writes.WriteRefused("A file changed while wellkept was saving, so nothing was changed. Try again.", "changed")
    if (path.read_bytes() if path.exists() else None) != cur:
        raise refused
    try:
        return _put(path, data, mode, None if cur is None else writes.sha(cur))
    except (FileExistsError, writes.Changed):
        raise refused from None


def _all_back(steps: list[Callable]) -> bool:
    """Undo each step, the last one first. One that fails doesn't stop the others."""
    whole = True
    with modes.putting_back():
        for step in reversed(steps):
            try:
                step()
            except (OSError, writes.WriteRefused):
                whole = False
                traceback.print_exc()
    return whole


def _partly(what: str) -> writes.WriteRefused:
    return writes.WriteRefused(f"The {what} stopped halfway and wellkept couldn't put every file back. It may be open in another program. The earlier versions are in wellkept's trash: see the Trash page.", "partly")


def _drop(folders: list[Path]) -> None:
    """Folders we made ourselves, only while they are empty."""
    for d in folders:
        try:
            d.rmdir()
        except OSError:
            return


@wsl.one_write
def apply(homes: list[Home], store: writes.ConfirmStore, confirm_id: str) -> dict:
    return save(homes, store.take(confirm_id, KIND))


@wsl.one_write
def save(homes: list[Home], data: dict) -> dict:
    """Write every file of the preview, or none: all are checked first; a failure part-way puts
    back the ones already written. An item without new bytes is a file that goes (a removed guard's
    script): its bytes are in the trash folder like any backup. `script`: a copy that must be able to run in WSL."""
    plan, records = [], []
    for it in data["files"]:
        path, h = _target(homes, it["ref"])
        old = _read(path)
        if basis_of(old) != it["basis"]:
            raise writes.WriteRefused("A file changed since the preview. Nothing was saved; reload and edit again.", "changed")
        existed = path.exists()
        if not existed and ("note" in it["ref"] or "item" in it["ref"]):
            raise writes.WriteRefused("A note is gone (deleted since the preview). Nothing was saved.", "gone")
        new = None if it["new"] is None else base64.b64decode(it["new"])
        plan.append((path, old if existed else None, new))
        records.append({
            "ref": it["ref"], "existed": existed, "written": None if new is None else writes.sha(new),
            "where": h.display(path), "home": h.id,  # for the Trash page
            **({"folders": n} if not existed and (n := len(_missing_folders(path))) else {}),
            **({"ours": it["ours"]} if "ours" in it else {}),
        })
    at = settings_words.only(data["files"])
    did = None if at is None else settings_words.about(*plan[at][1:])  # for the Trash page
    # For Undo: the permissions of files that go or become a script. The others keep theirs.
    lose = [i for i, (_, old, new) in enumerate(plan) if old is not None and (new is None or data["files"][i].get("script"))]
    for i, mode in zip(lose, modes.of([plan[i][0] for i in lose])):
        if mode is not None:
            records[i]["mode"] = mode
    tdir = writes.new_trash_dir()
    for i, (_, old, _) in enumerate(plan):
        if old is not None:
            writes.write_private(tdir / _backup_name(i), old)  # backups first, before any write
    writes.write_manifest(
        tdir,
        {
            "kind": KIND,
            "id": tdir.name,
            **{k: data[k] for k in ("title", "sync", "copied") if k in data},
            **({"about": did} if did else {}),
            "files": records,
            "state": "saved",
            "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        },
    )
    done = []
    try:
        for (path, old, new), f, it in zip(plan, records, data["files"]):
            runs = f.get("mode", 0o600) | 0o100 if it.get("script") else None
            done.append((path, old, _put_checked(path, old, new, runs), f.get("mode")))
            if "guard" in f["ref"] and new is not None:
                from wellkept.features import guards

                guards.must_work(_home(homes, f["home"]), f["ref"]["guard"], new)
    except BaseException as e:
        if not _all_back([lambda path=path, old=old, made=made, mode=mode: (_put(path, old, mode), _drop(made)) for path, old, made, mode in done]):
            raise _partly("save") from e  # the backups stay
        shutil.rmtree(tdir, ignore_errors=True)  # all put back: there was no save, so nothing to undo
        raise
    return {"undo_id": tdir.name, "created": plan[0][1] is None, "files": len(plan)}


def _manifest(undo_id: str) -> tuple:
    if not TRASH_ID.fullmatch(undo_id or ""):
        raise writes.NotFound("no such save")
    tdir = writes.trash_root() / undo_id
    m = writes.read_manifest(tdir)
    if not m or m.get("kind") != KIND or m.get("state") != "saved":
        raise writes.NotFound("no such save")
    if "files" not in m and isinstance(m.get("ref"), dict):  # one-file saves from before copies
        m["files"] = [{"ref": m["ref"], "existed": m["existed"], "written": m["written"]}]
    if not isinstance(m.get("files"), list) or not m["files"]:
        raise writes.NotFound("no such save")
    return tdir, m


def _undo_check(homes: list[Home], undo_id: str):
    """For every file: its bytes now and the ones Undo gives it (None: no file)."""
    tdir, m = _manifest(undo_id)
    out = []
    for i, f in enumerate(m["files"]):
        ref = f["ref"]
        if "note" in ref and f.get("where"):  # its project may have been reconnected to a new folder since
            ref = {"note": memory_place.note_now(ref["note"], f["where"].replace("\\", "/").rpartition("/")[2], writes.made_at(m))}
        kept, ours = False, f.get("ours")
        if "mem" in ref.get("sync", {}):  # the same for a copied note, which may have another name there
            from wellkept.features import sync_copy

            mem, since = Path(ref["sync"]["mem"]), writes.made_at(m)
            name = memory_place.file_now(mem, ref["sync"]["file"], since)
            kept = name is None
            ref = {"sync": {**ref["sync"], "mem": str(memory_place.now(mem, since)), "file": name or ref["sync"]["file"]}}
            if ours:
                names = [x["ref"]["sync"]["file"] for x in m["files"]]
                ours = sync_copy.ours_now(ours, {n: memory_place.file_now(mem, n, since) for n in names})
        path, h = _target(homes, ref)
        wsl.check(path)
        cur = _read(path) if path.exists() else None
        before = (tdir / _backup_name(i)).read_bytes() if f["existed"] else None
        if kept:
            out.append((f, path, h, cur, cur))
            continue
        if cur is None and not f["existed"] and "ours" not in f:  # the save made it, and it's gone already
            out.append((f, path, h, None, None))
            continue
        if (None if cur is None else writes.sha(cur)) != f["written"] or ours != f.get("ours"):
            if "ours" not in f:
                raise writes.WriteRefused(
                    "A file changed after this save (Claude Code may have written to it), so undo would lose that change. Edit it instead.",
                    "changed",
                )
            from wellkept.features import guards, sync_copy

            if "lines" in ours:
                before = sync_copy.without_ours(ours, cur)
                if not f["existed"] and not (before or b"").removeprefix(BOM).strip():
                    before = None
                out.append((f, path, h, cur, before))
                continue
            before = guards.without_ours(f["ours"], cur, before)
            if cur is None and before is not None and not path.parent.parent.is_dir():
                raise writes.WriteRefused("The project's folder is gone, so there is nowhere to put the guard back.", "gone")
        out.append((f, path, h, cur, before))
    if line := next((x for x in out if "line" in x[0].get("ours", {})), None):
        from wellkept.features import guards

        i, (f, path, h, cur, _) = out.index(line), line
        if guards.still_ignored(h, f["ref"]["exclude"], {p: b for _, p, _, _, b in out}):
            out[i] = (f, path, h, cur, cur)
    return tdir, m, out


def _shown(ref: dict, old: bytes | None, new: bytes | None) -> list[str]:
    """The diff the page sees. Settings files are masked: their lines can hold keys."""
    if "sync" in ref:
        from wellkept.features import sync_copy

        return sync_copy.shown(ref["sync"]["file"], old, new)
    old, new = old or b"", new or b""
    if "settings" in ref:
        from wellkept.features import settings_edit

        return settings_edit.masked_bytes_diff(old, new)
    return _diff(old, new)


def undo_preview(homes: list[Home], undo_id: str, store: writes.ConfirmStore) -> dict:
    tdir, m, files = _undo_check(homes, undo_id)
    guard = None
    if script := next((f for f in m["files"] if "guard" in f["ref"]), None):
        # The page shows the settings change; the script itself is only named.
        guard = "The guard comes back: its settings entry and its script." if script["written"] is None else "The guard's settings entry is taken out again, and its script moves to wellkept's trash."
        if script["existed"] and script["written"] is not None:
            guard = "The guard goes back to its older script. It stays on."
        files = sorted((x for x in files if "guard" not in x[0]["ref"]), key=lambda x: "settings" not in x[0]["ref"]) or files
    if "sync" in m or "copied" in m:
        from wellkept.features import sync_copy

        guard = sync_copy.undo_words([(f, c, b) for f, _, _, c, b in files])
    f0, _, h, cur, before = files[0]
    cid = store.issue(KIND + "-undo", {"undo_id": undo_id})
    return {
        "confirm_id": cid,
        "diff": [] if "guard" in f0["ref"] else _shown(f0["ref"], cur, before),
        "removes": not f0["existed"],
        "guard": guard,
        "home_label": h.label,
        "copies": [{"home_label": ch.label, "file": p.name, "diff": _shown(f["ref"], c, b)} for f, p, ch, c, b in files[1:] if guard is None or c != b],
    }


@wsl.one_write
def undo_apply(homes: list[Home], store: writes.ConfirmStore, confirm_id: str) -> dict:
    data = store.take(confirm_id, KIND + "-undo")
    tdir, m, files = _undo_check(homes, data["undo_id"])
    done = []
    now = modes.of([path if "mode" in f else tdir / "none" for f, path, *_ in files])  # in case it must be put back
    try:
        for i, (f, path, _, cur, before) in enumerate(files):
            made: list[Path] = []
            if before is None and cur is not None:
                if _read(path) != cur:
                    raise writes.WriteRefused("A file changed while wellkept was undoing, so nothing was changed. Try again.", "changed")
                writes.move(path, tdir / _created_name(i))  # a file the save made: kept in the trash folder, never deleted
            elif before != cur:
                made = _put_checked(path, cur, before, f.get("mode"))
            done.append((i, path, cur, before, made))
    except BaseException as e:  # all or nothing, so Undo can be tried again
        def again(i: int, path: Path, cur: bytes | None, before: bytes | None, made: list[Path]) -> None:
            if before is None and cur is not None:
                writes.move(tdir / _created_name(i), path)
            elif before != cur:
                _put(path, cur, now[i])
                _drop(made)

        if not _all_back([lambda step=step: again(*step) for step in done]):
            raise _partly("undo") from e
        raise
    for f, path, _, _, before in files:
        if before is None:
            _drop(list(path.parents)[: f.get("folders", 0)])
    m["state"] = "undone"
    writes.write_manifest(tdir, m)
    if "sync" in m:
        from wellkept.features import sync

        sync.forget(homes, m["sync"])
    return {"ok": True}
