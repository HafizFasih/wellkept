"""What each compaction hid from Claude. Nothing is deleted: the messages stay in the file.

Claude keeps a summary plus the newest messages (`preservedMessages`). What it no longer sees are the
messages that lead up to the first kept one. The boundary's own `logicalParentUuid` is often not in the
file (15 of 39 real compactions), so the walk back starts at that first kept message.
"""

from dataclasses import dataclass

from wellkept.parse.common import capped

CAP = 200_000  # letters of one summary; the longest of 40 real ones had 38,000


@dataclass
class Compaction:
    ts: str | None
    turn: int  # the turn Claude last answered in; -1: before the first
    during: bool = False  # that turn went on after it
    summary: str | None = None  # what Claude continues from
    before: int | None = None  # the chat's tokens just before it, as Claude Code counted them
    after: int | None = None  # and at Claude's first reply after it


def context_tokens(d: dict) -> int | None:
    """How full the chat was when Claude gave this reply; None: not a reply, or not counted."""
    msg = d.get("message")
    if d.get("type") != "assistant" or not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict) or msg.get("model") == "<synthetic>":
        return None
    parts = [msg["usage"].get(k) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
    return sum(p for p in parts if type(p) is int and p > 0) or None


class Compactions:
    """Takes transcript lines one by one."""

    def __init__(self) -> None:
        self.all: list[Compaction] = []
        self.gone: dict[str, int] = {}  # line id -> which compaction hid it, from 1
        self._parent: dict[str, str | None] = {}
        self._starts: set[str] = set()  # the compactions' own lines, where a walk back ends
        self._answered = -1

    def line(self, d: dict, ts: str | None) -> None:
        uuid = d.get("uuid")
        if not isinstance(uuid, str) or d.get("isSidechain"):
            return
        if d.get("type") == "system" and d.get("subtype") == "compact_boundary":
            self._hide(d)
            meta = d.get("compactMetadata")
            before = meta.get("preTokens") if isinstance(meta, dict) else None
            self.all.append(Compaction(ts, self._answered, before=before if type(before) is int and before > 0 else None))
            self._starts.add(uuid)
        elif d.get("isCompactSummary") and self.all and self.all[-1].summary is None:  # a few lines after it, in all 40 real ones
            self.all[-1].summary = _text(d.get("message"))
        elif self.all and self.all[-1].after is None and not _older(ts, self.all[-1].ts):
            self.all[-1].after = context_tokens(d)
        parent = d.get("parentUuid")
        self._parent[uuid] = parent if isinstance(parent, str) else None

    def message(self, role: str, turn: int) -> None:
        """A message of the chat page, with its turn."""
        for c in reversed(self.all):
            if c.turn != turn:
                break
            c.during = True
        if role == "assistant":
            self._answered = turn

    def _hide(self, d: dict) -> None:
        meta = d.get("compactMetadata")
        kept = meta.get("preservedMessages") if isinstance(meta, dict) else None
        kept = kept.get("uuids") if isinstance(kept, dict) else None
        kept = [k for k in kept if isinstance(k, str)] if isinstance(kept, list) else []
        if kept and kept[0] in self._parent:
            found = self._back(self._parent[kept[0]])
        elif not kept and isinstance(d.get("logicalParentUuid"), str) and d["logicalParentUuid"] in self._parent:
            found = self._back(d["logicalParentUuid"])
        else:
            found = list(self._parent)
        n, keep = len(self.all) + 1, set(kept)
        for u in found:
            if u not in keep:
                self.gone.setdefault(u, n)

    def _back(self, uuid: str | None) -> list[str]:
        seen: dict[str, None] = {}
        while uuid in self._parent and uuid not in seen and uuid not in self._starts:
            seen[uuid] = None
            uuid = self._parent[uuid]
        return list(seen)


def _older(ts: str | None, than: str | None) -> bool:
    """A fork writes the kept messages again after the summary, with the sizes they had before it."""
    return ts is not None and than is not None and ts < than


def _text(msg) -> str | None:
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, list):
        content = "\n".join(b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str))
    return capped(content, CAP).strip() or None if isinstance(content, str) else None
