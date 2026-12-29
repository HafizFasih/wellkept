"""Fork a chat at the end of a turn, written the way native /branch writes (measured).

A fork is a prefix of the chat's *active chain*: what the model would see next, walked from the
chat's last message back through parentUuid. Native /branch rules we copy:
- uuids are kept; every line gets the new sessionId and forkedFrom {sessionId, messageUuid};
- a compaction stops the walk at its boundary. When the kept messages (preservedSegment) were left
  in place before the boundary, two parents are re-linked: head -> summary (the anchor), and the
  anchor's next message -> tail. When they were already written after the summary, nothing changes;
- lines without a uuid (session-owner, api-request*, ai-title, file-history, ...) are left out;
  a custom-title line "<title> (Fork)" is added.
The original is only read. It is never opened with Claude Code (that would append to it).
Cut points: only where a turn ended (an assistant reply with no tool call waiting).
"""

import hashlib
import json
import re
import shutil
import time
import uuid as uuidlib
from pathlib import Path

from wellkept import index, modes, runfile, writes, wsl
from wellkept.features import memory_place, sessions
from wellkept.features.memory_delete import (
    OPEN_CHAT_SECONDS,
    TESTED_VERSIONS,
    home_version,
)
from wellkept.homes import Home
from wellkept.parse.common import capped, chat_line, whole
from wellkept.parse.transcript import SKIP_PREFIX

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
PREVIEW_CAP = 300


# --- finding the chat (by index id, never by a path from the client) -----------------------------


def _chat(homes: list[Home], db: Path, chat: int) -> tuple[Home, Path, dict]:
    row = sessions.chat_row(db, chat)
    if row is None:
        raise writes.NotFound("no such chat")
    h = next((h for h in homes if h.id == row["home"]), None)
    path = Path(row["path"])
    wsl.check(path)
    if h is None or path.is_symlink() or path not in set(index.transcripts(h)):
        raise writes.NotFound("no such chat")
    return h, path, row


def _load(path: Path) -> list[dict]:
    out = []
    wsl.check(path)
    for raw in path.read_bytes().splitlines():  # read-only
        if raw.startswith(SKIP_PREFIX):
            continue  # api-request* copies: most of a big chat's bytes, never on the chain
        try:
            d = chat_line(raw, exact=True)
        except ValueError:
            continue  # a half-written last line, for example: never on the chain
        if isinstance(d, dict):
            out.append(d)
    return out


# --- the active chain ------------------------------------------------------------------------------


def _broken() -> writes.WriteRefused:
    return writes.WriteRefused(
        "This chat's message chain is broken (a message points to one that isn't in the file), "
        "so wellkept won't fork it.",
        "broken",
    )


def active_chain(lines: list[dict]) -> list[tuple[dict, str | None]]:
    """[(line, parentUuid to write)] from the root to the chat's last message."""
    by = {
        o["uuid"]: o
        for o in lines
        if isinstance(o.get("uuid"), str) and not o.get("isSidechain")
    }
    if not by:
        return []
    segs = {}  # anchor (summary) -> (head, tail) of the messages kept through a compaction
    for o in lines:
        if o.get("subtype") == "compact_boundary" and o.get("uuid") in by:
            ps = (o.get("compactMetadata") or {}).get("preservedSegment") or {}
            ids = [ps.get(k) for k in ("headUuid", "anchorUuid", "tailUuid")]
            if all(isinstance(x, str) and x in by for x in ids):
                segs[ids[1]] = (ids[0], ids[2])
    heads = {hd: an for an, (hd, _) in segs.items()}
    leaf = next(o["uuid"] for o in reversed(lines) if o.get("uuid") in by)
    out, seen, jumped, u = [], set(), set(), leaf
    if leaf in segs:  # the chat ends at the summary: what comes next is the kept tail
        jumped.add(leaf)
        u = segs[leaf][1]
    while u is not None:
        o = by.get(u)
        if o is None or u in seen:
            raise _broken()
        seen.add(u)
        p = o.get("parentUuid")
        if (
            p in segs and u != segs[p][0]
        ):  # the summary's next message continues after the kept tail
            jumped.add(p)
            p = segs[p][1]
        elif u in heads and heads[u] in jumped:  # the kept head now follows the summary
            p = heads[u]
        out.append((o, p))
        u = p
    out.reverse()
    return out


def _content(o: dict) -> list:
    c = (o.get("message") or {}).get("content")
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def _text(o: dict) -> str:
    return whole(" ".join(
        b.get("text", "")
        for b in _content(o)
        if b.get("type") == "text" and isinstance(b.get("text"), str)
    ).strip())


def _is_prompt(o: dict) -> bool:
    blocks = _content(o)
    return (
        o.get("type") == "user"
        and not o.get("isMeta")
        and not o.get("isCompactSummary")
        and not any(b.get("type") == "tool_result" for b in blocks)
        and bool(blocks)
    )


def _synthetic(o: dict) -> bool:
    """Replies Claude Code writes itself (API errors, "no response"): never the end of a turn."""
    return bool(o.get("isApiErrorMessage")) or (o.get("message") or {}).get("model") == "<synthetic>"


def turns(chain: list[tuple[dict, str | None]]) -> list[dict]:
    items, turn, n = [], None, 0
    for o, _ in chain:
        if o.get("subtype") == "compact_boundary":
            items.append({"kind": "compaction", "ts": o.get("timestamp")})
            turn = None
        elif _is_prompt(o):
            n += 1
            turn = {
                "kind": "turn",
                "n": n,
                "prompt": capped(_text(o), PREVIEW_CAP) or "(an image or file, no text)",
                "reply": None,
                "ts": o.get("timestamp"),
                "cut": None,
                "at": o.get("uuid"),  # first line of the turn: where "View in chat" opens
            }
            items.append(turn)
        elif o.get("type") == "assistant" and not _synthetic(o):
            if turn is None:  # replies kept through a compaction, before any new prompt
                n += 1
                turn = {
                    "kind": "turn",
                    "n": n,
                    "prompt": None,
                    "reply": None,
                    "ts": o.get("timestamp"),
                    "cut": None,
                    "at": None,  # set below, at the first line the search index keeps
                }
                items.append(turn)
            if turn["at"] is None and any(b.get("type") in ("text", "tool_use") for b in _content(o)):
                turn["at"] = o.get("uuid")  # thinking-only lines aren't indexed
            waiting = any(b.get("type") == "tool_use" for b in _content(o))
            turn["cut"] = None if waiting else o["uuid"]
            if not waiting and _text(o):
                turn["reply"] = capped(_text(o), PREVIEW_CAP)
    return items


def _title(lines: list[dict]) -> str:
    for kind, key in (("custom-title", "customTitle"), ("ai-title", "aiTitle")):
        t = next(
            (
                o[key].strip()
                for o in reversed(lines)
                if o.get("type") == kind
                and isinstance(o.get(key), str)
                and o[key].strip()
            ),
            None,
        )
        if t:
            return whole(t)
    first = next((_text(o) for o in lines if _is_prompt(o) and _text(o)), "")
    return first[:60] or "Chat"


def _basis(prefix) -> str:
    return hashlib.sha256(
        b"".join(json.dumps([o, p], sort_keys=True).encode() for o, p in prefix)
    ).hexdigest()


def _prefix(lines: list[dict], cut: str):
    chain = active_chain(lines)
    cuts = {t["cut"]: t for t in turns(chain) if t["kind"] == "turn" and t["cut"]}
    if cut not in cuts:
        raise writes.WriteRefused(
            "A fork can only start where a turn ended (Claude's reply, no tool call waiting).",
            "bad-cut",
        )
    k = next(i for i, (o, _) in enumerate(chain) if o["uuid"] == cut)
    return chain[: k + 1], cuts[cut]


def build(prefix, source_id: str, new_id: str, title: str) -> bytes:
    out = []
    for o, p in prefix:
        out.append(
            {
                **o,
                "parentUuid": p,
                "sessionId": new_id,
                "forkedFrom": {"sessionId": source_id, "messageUuid": o["uuid"]},
            }
        )
    out.append({"type": "custom-title", "customTitle": title, "sessionId": new_id})
    return b"".join(
        (json.dumps(o, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8", "backslashreplace")  # half an emoji: its escape, as it was
        for o in out
    )


# --- read: the timeline ----------------------------------------------------------------------------


def timeline(homes: list[Home], db: Path, chat: int) -> dict:
    h, path, row = _chat(homes, db, chat)
    lines = _load(path)
    return {
        "chat": {
            "id": chat,
            "title": _title(lines),
            "home": h.id,
            "home_label": h.label,
            "cwd": row["cwd"],
        },
        "items": turns(active_chain(lines)),
    }


# --- write: preview -> confirm -> apply -> undo ----------------------------------------------------


def preview(
    homes: list[Home], db: Path, chat: int, cut: str, store: writes.ConfirmStore
) -> dict:
    h, path, row = _chat(homes, db, chat)
    lines = _load(path)
    prefix, turn = _prefix(lines, cut)
    title = f"{_title(lines)} (Fork)"
    warns = []
    tested = ", ".join(sorted(TESTED_VERSIONS))
    v = home_version(h)
    seen = sorted({o["version"] for o, _ in prefix if isinstance(o.get("version"), str)} - TESTED_VERSIONS)
    if v not in TESTED_VERSIONS or seen:
        why = []
        if v not in TESTED_VERSIONS:
            why.append(f"{h.label} uses {v or 'a version it could not tell'}")
        if seen:
            why.append(f"this chat was written by {', '.join(seen)}")
        warns.append(
            {
                "code": "untested_version",
                "text": f"wellkept tested forks with Claude Code {tested}; {' and '.join(why)}. "
                "The original chat is never changed.",
            }
        )
    cid = store.issue(
        "fork",
        {
            "home": h.id,
            "home_label": h.label,
            "home_windows": h.windows,
            "path": str(path),
            "cwd": row["cwd"],
            "gone": sessions.folder_gone(h, row["cwd"]),
            "cut": cut,
            "basis": _basis(prefix),
            "title": title,
            "warnings": [w["code"] for w in warns],
        },
    )
    return {
        "confirm_id": cid,
        "title": title,
        "turn": turn["n"],
        "prompt": turn["prompt"],
        "reply": turn["reply"],
        "messages": len(prefix),
        "warnings": warns,
    }


def _forks_dir() -> Path:
    return runfile.home() / "forks"


@wsl.one_write
def apply(store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str]) -> dict:
    d = store.take(confirm_id, "fork")
    if set(d["warnings"]) - set(acknowledged):
        raise writes.WriteRefused(
            "Confirm the warnings first. Preview again.", "needs-ack"
        )
    src = Path(d["path"])
    try:
        prefix, _ = _prefix(_load(src), d["cut"])
    except wsl.Stopped:
        raise
    except (OSError, writes.WriteRefused):
        raise writes.WriteRefused(
            "The chat changed since the preview. Preview again.", "changed"
        ) from None
    if _basis(prefix) != d["basis"]:
        raise writes.WriteRefused(
            "The chat changed since the preview. Preview again.", "changed"
        )
    new_id = str(uuidlib.uuid4())
    dest = src.parent / f"{new_id}.jsonl"
    data = build(prefix, src.stem, new_id, d["title"])
    resume = sessions.resume_command(
        {"home_windows": d["home_windows"], "session_id": new_id, "cwd": d["cwd"], "gone": d["gone"]}
    )
    record = {
        "id": new_id,
        "path": str(dest),
        "home": d["home"],
        "home_label": d["home_label"],
        "title": d["title"],
        "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "created_ns": writes.stamp(),
        "sha": writes.sha(data),
        "resume": resume,
    }
    # The undo record goes first: a fork file never exists without a way to undo it.
    rec = _forks_dir() / f"{new_id}.json"
    _forks_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    writes.write_private(rec, json.dumps(record, indent=1).encode())
    try:
        writes.create_new(dest, data, modes.of([src])[0])  # same permissions as Claude Code's own chats
    except BaseException:
        rec.unlink(missing_ok=True)
        raise
    return {"fork_id": new_id, "title": d["title"], "resume": resume}


def _record(fork_id: str, listing: bool = False) -> dict:
    """`listing`: a fork in a stopped distro counts as there; nothing is done with its file."""
    if not UUID.fullmatch(fork_id or ""):
        raise writes.NotFound("no such fork")
    try:
        r = json.loads((_forks_dir() / f"{fork_id}.json").read_text())
    except (OSError, ValueError):
        raise writes.NotFound("no such fork") from None
    p, project = memory_place.chat_now(Path(r.get("path", "")), r.get("created_ns", 0))
    if project:  # reconnected to its new folder since
        r["path"] = str(p)
        r["resume"] = sessions.resume_command({"home_windows": r.get("home") == "windows", "session_id": fork_id, "cwd": project})
    if r.get("id") != fork_id or p.name != f"{fork_id}.jsonl":
        raise writes.NotFound("no such fork")
    try:
        wsl.check(p)
    except wsl.Stopped:
        if listing:
            return r
        raise
    if p.is_symlink() or not p.is_file():
        raise writes.NotFound("no such fork")
    return r


def list_forks() -> list[dict]:
    out = []
    for f in sorted(_forks_dir().glob("*.json")) if _forks_dir().is_dir() else []:
        try:
            r = _record(f.stem, listing=True)
        except writes.NotFound:
            continue
        out.append(
            (
                r.get("created_ns", 0),
                {**{k: r[k] for k in ("id", "title", "home", "home_label", "created")}, "resume": r.get("resume")},
            )
        )
    return [x for _, x in sorted(out, key=lambda t: t[0], reverse=True)]


def preview_undo(store: writes.ConfirmStore, fork_id: str) -> dict:
    r = _record(fork_id)
    p = Path(r["path"])
    now_sha = writes.file_sha(p)
    warns = []
    if now_sha != r["sha"]:
        warns.append(
            {
                "code": "changed",
                "text": "This fork has new messages since wellkept made it. They go to the trash with it.",
            }
        )
        if p.stat().st_mtime > time.time() - OPEN_CHAT_SECONDS:
            warns.append(
                {
                    "code": "chat_open",
                    "text": "This fork changed in the last 5 minutes, so it may be open in Claude Code right now.",
                }
            )
    cid = store.issue(
        "fork-undo",
        {"id": fork_id, "sha": now_sha, "warnings": [w["code"] for w in warns]},
    )
    return {"confirm_id": cid, "title": r["title"], "warnings": warns}


@wsl.one_write
def apply_undo(
    store: writes.ConfirmStore, confirm_id: str, acknowledged: list[str]
) -> dict:
    d = store.take(confirm_id, "fork-undo")
    if set(d["warnings"]) - set(acknowledged):
        raise writes.WriteRefused(
            "Confirm the warnings first. Preview again.", "needs-ack"
        )
    r = _record(d["id"])
    p = Path(r["path"])
    if writes.file_sha(p) != d["sha"]:
        raise writes.WriteRefused(
            "The fork changed since the preview. Preview again.", "changed"
        )
    tdir = writes.new_trash_dir()
    writes.write_manifest(
        tdir,
        {
            "kind": "fork",
            "format": 1,
            "id": tdir.name,
            "deleted_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "record": r,
            "state": "moving",
        },
    )
    try:
        writes.move(p, tdir / p.name)
    except BaseException:
        shutil.rmtree(tdir, ignore_errors=True)
        raise
    m = writes.read_manifest(tdir)
    m["state"] = "deleted"
    writes.write_manifest(tdir, m)
    (_forks_dir() / f"{d['id']}.json").unlink(missing_ok=True)
    return {"title": r["title"]}
