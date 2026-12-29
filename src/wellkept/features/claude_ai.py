"""Chats from the official claude.ai export, for search and reading. Nothing goes online.

Each chat becomes one small file of ours, `~/.wellkept/claude-ai/<chat id>.json` (private, keys hidden), and the
index reads those like any transcript: a rebuilt index keeps them, and the export isn't needed again.

- A file is chosen by its NAME, before anything of it is read: only `conversations….zip`. The export's
  `light_metadata` zip holds the user's logins and payments, and is never opened.
- In the zip only `conversations.json` is opened, and only the fields named here are read.
- All chats of a zip or none: they are written to a folder beside the real one first.
"""

import io
import json
import lzma
import os
import re
import shutil
import tempfile
import threading
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from wellkept import writes
from wellkept.parse.common import capped
from wellkept.parse.transcript import EMPTY, TEXT_CAP, TITLE_CAP, Message, Transcript, tool_call, utc

HOME, LABEL = "claude-ai", "claude.ai"  # where such a chat "lives", for the index and the pages
FORMAT = 2  # of our own files; a new one makes the next import write them again
MAX_ZIP, MAX_JSON, MAX_CHAT = 500 << 20, 3 << 30, 200 << 20
PIECE = 1 << 20
FOLDER = "claude-ai"
DELETED = "chat-delete"  # the trash entry of a deleted chat (chat_delete.py)
MANIFEST = "This is only the export's list of links. Download each link from the manifest in your browser, then pick the zips here."

_NAME = re.compile(r"conversations(?:[-_]\d+)?(?: ?\(\d+\))?\.zip", re.IGNORECASE)
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_one = threading.Lock()


def _refuse(text: str, code: str) -> writes.WriteRefused:
    return writes.WriteRefused(text, code)


def _not_export() -> writes.WriteRefused:
    return _refuse("wellkept can't read claude.ai conversations in this file. Nothing was imported. Download it again and try once more.", "not-export")


def too_big() -> writes.WriteRefused:
    return _refuse("This file is too big for wellkept to import. Nothing was imported.", "too-big")


def folder(db: Path) -> Path:
    return db.parent / FOLDER


def files(db: Path) -> list[Path]:
    return sorted(p for p in folder(db).glob("*.json") if not p.is_symlink())


def check_name(name: str) -> None:
    if name.lower() == "manifest.json":
        raise _refuse(MANIFEST, "manifest")
    if not _NAME.fullmatch(name):
        raise _refuse("wellkept only opens the zips named conversations-… of the export. This file wasn't opened.", "wrong-name")


# --- reading the export -----------------------------------------------------------------------------


def _declared(info: zipfile.ZipInfo) -> int:
    return info.file_size


def _objects(f: BinaryIO) -> Iterator[object]:
    """The things in one long JSON list, one at a time: a whole export in memory takes many times its size."""
    text, decoder, total = io.TextIOWrapper(f, "utf-8"), json.JSONDecoder(), 0

    def more(n: int) -> str:
        nonlocal total
        got = text.read(n)
        total += len(got)
        if total > MAX_JSON:
            raise too_big()
        return got

    buf = more(PIECE).lstrip("\ufeff \r\n\t")
    if not buf.startswith("["):
        raise ValueError("not a list")
    at = 1
    while True:
        while at < len(buf) and buf[at] in " \r\n\t,":
            at += 1
        if buf[at : at + 1] == "]":
            return
        try:
            found, end = decoder.raw_decode(buf, at)
        except ValueError:  # it goes on in the next piece
            if len(buf) - at > MAX_CHAT:
                raise too_big() from None
            piece = more(max(PIECE, len(buf) - at))
            if not piece:
                raise
            buf, at = buf[at:] + piece, 0
            continue
        yield found
        at = end


def _str(v) -> str:
    return v if isinstance(v, str) else ""


def _dicts(v) -> list[dict]:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _found(b: dict) -> str:
    """What a tool gave back. A web search's pages are parts of their own (`knowledge`)."""
    out = []
    if b.get("hidden_in_chat"):
        return ""
    for x in _dicts(b.get("content")):
        if x.get("type") == "text":
            out.append(_str(x.get("text")))
        elif x.get("type") == "knowledge":
            out.append("\n".join(filter(None, (_str(x.get(k)) for k in ("title", "url", "text")))))
    return "\n\n".join(filter(None, out))


def _outputs(parts: list[dict]) -> tuple[dict[int, dict], set[int]]:
    """{position of a call: its output}, and the outputs that have a call. By id; without one, in order."""
    calls = [i for i, b in enumerate(parts) if b.get("type") == "tool_use"]
    results = [i for i, b in enumerate(parts) if b.get("type") == "tool_result"]
    by_id = {parts[i]["id"]: i for i in calls if _str(parts[i].get("id"))}
    pairs = {by_id[n]: i for i in results if (n := _str(parts[i].get("tool_use_id"))) in by_id}
    left = [i for i in results if i not in pairs.values() and not _str(parts[i].get("tool_use_id"))]
    pairs.update(zip([i for i in calls if i not in pairs and not _str(parts[i].get("id"))], left))
    return {c: parts[r] for c, r in pairs.items()}, set(pairs.values())


def _pieces(m: dict, role: str) -> list[tuple[str, str, str]]:
    """(role, kind, text) of one message, in order. From its parts, not from its `text`: that one has claude.ai's
    own notices in it ("This block is not supported on your current device yet"). Parts claude.ai added itself
    (`injected_prompt_block`: memory, date) and hidden ones are left out."""
    out: list[tuple[str, str, str]] = []
    parts = _dicts(m.get("content")) or [{"type": "text", "text": m.get("text")}]  # no parts at all: only its text
    output, paired = _outputs(parts)
    for i, b in enumerate(parts):
        t = b.get("type")
        if b.get("hidden_in_chat"):
            continue
        if t == "text" and _str(b.get("text")).strip():
            if out and out[-1][:2] == (role, "text"):
                out[-1] = (role, "text", f"{out[-1][2]}\n\n{b['text']}")
            else:
                out.append((role, "text", b["text"]))
        elif t == "tool_use":  # the whole text: a document Claude wrote for you is only in here
            out.append(("assistant", "tool", tool_call(_str(b.get("name")) or "tool", b.get("input"))))
            out.append(("user", "tool", _found(output.get(i, {})) or EMPTY))  # right after its call: the page pairs them in order
        elif t == "tool_result" and i not in paired:
            out.append(("user", "tool", _found(b) or EMPTY))
    if role == "user":
        pasted = [(_str(a.get("file_name")) or "pasted text", _str(a.get("extracted_content"))) for a in _dicts(m.get("attachments"))]
        names = [n for f in _dicts(m.get("files")) if (n := _str(f.get("file_name")))] + [n for n, _ in pasted]
        if not names and (_dicts(m.get("files")) or any(b.get("type") in ("image", "document") for b in parts)):  # unnamed
            names = ["a file"]
        said = next((i for i, x in enumerate(out) if x[1] == "text"), None)
        if said is None:  # without words, but still a turn: else its answer shows under the question before
            out.insert(0, (role, "text", EMPTY))
            said = 0
        if names:
            line = "Attached: " + ", ".join(dict.fromkeys(names))
            out[said] = (role, "text", line if out[said][2] == EMPTY else f"{out[said][2]}\n\n{line}")
        out += [(role, "file", f"{n}\n{text}") for n, text in pasted if text]
    return [(r, k, text) for r, k, t in out if (text := capped(t, TEXT_CAP).strip())]


def _now(messages: list[dict]) -> set[int]:
    """Which messages (by position, in time order) claude.ai shows: the newest one and what led to it. The others
    are earlier versions of an edited prompt or a retried answer. A message that doesn't say what it follows,
    or names something that isn't here, follows the one before it."""
    by = {n: i for i, m in enumerate(messages) if (n := _str(m.get("uuid")))}
    start = _str(messages[0].get("parent_message_uuid"))  # where every version of the first prompt begins
    at, out = len(messages) - 1, set()
    while at >= 0 and at not in out:
        out.add(at)
        parent = _str(messages[at].get("parent_message_uuid"))
        if parent and parent == start and parent not in by:
            break
        at = by.get(parent, at - 1)
    return out


def _chat(c: dict) -> dict | None:
    """What wellkept keeps of one chat; None: nothing in it to read."""
    messages = sorted(_dicts(c["chat_messages"]), key=lambda m: utc(m.get("created_at")) or "")
    if not messages:
        return None
    now, out = _now(messages), []
    for n, m in enumerate(messages):
        if m.get("sender") not in ("human", "assistant"):
            continue
        role = "user" if m["sender"] == "human" else "assistant"
        for r, kind, text in _pieces(m, role):
            out.append([_str(m.get("uuid")), r, kind, utc(m.get("created_at")), n not in now, text])
    if all(x[-1] == EMPTY for x in out):
        return None
    return {"format": FORMAT, "id": c["uuid"].lower(), "name": capped(_str(c.get("name")).strip(), TITLE_CAP), "updated": utc(c.get("updated_at")) or "", "messages": out}


def _known(path: Path) -> dict | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _deleted() -> set[str]:
    """Chats the user deleted here: a later import leaves them out while they are in the trash."""
    found = (writes.read_manifest(d) for d in writes.trash_root().glob("*"))
    return {Path(m["path"]).stem for m in found if isinstance(m, dict) and m.get("kind") == DELETED and m.get("home") == HOME}


def _put(staged: Path, to: Path) -> None:
    """Every new file into its place, or none: Windows refuses one that something is reading right now."""
    to.mkdir(mode=0o700, exist_ok=True)
    before, back = staged / "before", []
    new = list(staged.iterdir())
    before.mkdir(mode=0o700)
    try:
        for p in new:
            if (to / p.name).exists():
                os.replace(to / p.name, before / p.name)
                back.append((before / p.name, to / p.name))
            os.replace(p, to / p.name)
            back.append((to / p.name, p))
    except BaseException:
        for a, b in reversed(back):
            os.replace(a, b)
        raise


def save(db: Path, name: str, upload: BinaryIO) -> dict:
    """Import one zip of the export: {new, updated, same, empty, deleted}."""
    check_name(name)
    count = {"new": 0, "updated": 0, "same": 0, "empty": 0, "deleted": 0}
    to, deleted = folder(db), _deleted()
    with _one:
        db.parent.mkdir(parents=True, exist_ok=True)
        staged = Path(tempfile.mkdtemp(prefix=".claude-ai-", dir=db.parent))  # private (700)
        try:
            chats = 0
            with zipfile.ZipFile(upload) as z:
                info = z.getinfo("conversations.json")
                if _declared(info) > MAX_JSON:
                    raise too_big()
                with z.open(info) as f:
                    for c in _objects(f):
                        if not isinstance(c, dict) or not isinstance(c.get("chat_messages"), list) or not _UUID.fullmatch(_str(c.get("uuid"))):
                            continue
                        chats += 1
                        got = _chat(c)
                        if got is None:
                            count["empty"] += 1
                            continue
                        if got["id"] in deleted:
                            count["deleted"] += 1
                            continue
                        was = _known(to / f"{got['id']}.json")
                        if was and was.get("format") == FORMAT and _str(was.get("updated")) >= got["updated"]:
                            count["same"] += 1
                            continue
                        count["updated" if was else "new"] += 1
                        writes.write_private(staged / f"{got['id']}.json", json.dumps(got, ensure_ascii=False).encode("utf-8", "replace"))
            if not chats:
                raise _not_export()
            _put(staged, to)
        except (zipfile.BadZipFile, zipfile.LargeZipFile, KeyError, ValueError, RuntimeError, NotImplementedError, EOFError, RecursionError, zlib.error, lzma.LZMAError) as e:  # RuntimeError: it has a password
            raise _not_export() from e
        finally:
            shutil.rmtree(staged, ignore_errors=True)
    return count


def remove(db: Path) -> int:
    """Forget every imported chat. Only our own copies: the export is still the user's."""
    with _one:
        ours = files(db)
        for p in ours:
            p.unlink()
        return len(ours)


def parse(path: Path) -> Transcript:
    """One of our own files, for the index. Keys are looked for again: the rules may have grown since."""
    d = json.loads(path.read_text(encoding="utf-8"))
    tr = Transcript(cwd="", title=capped(d["name"], TITLE_CAP) or None)
    for uuid, role, kind, ts, older, text in d["messages"]:
        text = capped(text, TEXT_CAP)
        if tr.first_prompt is None and (role, kind) == ("user", "text"):
            tr.first_prompt = " ".join(text.split())[:TITLE_CAP]
        tr.messages.append(Message(uuid, role, kind, ts, None, text, older=older))
    return tr
