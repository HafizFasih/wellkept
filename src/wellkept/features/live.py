"""Live chats: which chats are working, waiting for you, done or idle, in every home.

Reads only: Claude Code's own status files (parse/live.py) and the start times of their processes
(procs.py). While wellkept runs it also shows the popups (popup.py): a chat turns to waiting, still waits,
finished a long turn, was stopped by an error (ending.py), or will be compacted soon (context.py).
Which ones: prefs.KINDS."""

import os
import re
import sqlite3
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path, PureWindowsPath

from wellkept import popup as popups
from wellkept import prefs, runfile
from wellkept.features import alerts, context, ending
from wellkept.homes import Home
from wellkept.parse import live as status
from wellkept.parse.common import is_folder
from wellkept.procs import Procs

POLL = 2  # seconds between looks at the folders
CHECK = 5  # seconds between liveness checks
UNCHECKABLE = 86400  # a file whose process can't be checked is hidden once it is this old
DONE = 300  # a finished turn says "done" this long, then "idle"
ORDER = ["waiting", "dialog", "working", "done", "idle", "unknown"]
NEEDS = {"approval": "Needs your approval", "answer": "Needs your answer"}
COMPACT = " · Will be compacted soon", "Type /compact with what to keep, or start a new chat."
EXAMPLES = {  # for "Show an example" on the Settings page
    "approval": ("Fix the login page", f"{NEEDS['approval']} · Example"),
    "answer": ("Fix the login page", f"{NEEDS['answer']} · Example"),
    "still": ("Fix the login page", "Still needs your approval, for 10 min · Example"),
    "finished": ("Fix the login page", "Finished after 12 min · Example"),
    "error": ("Fix the login page", "Stopped: You've hit your 5-hour limit · resets 8pm · Example"),
    "compact": ("Fix the login page" + COMPACT[0], f"{COMPACT[1]} · Example"),
    **alerts.EXAMPLES,
}


@dataclass
class Entry:
    """One status file as last seen."""

    stamp: tuple[int, int] | None  # modified time and size; None: the last look failed, this is what was known before
    status: status.Status
    alive: bool | None = None  # None: not known
    checked: bool = False  # not shown before its first check
    recheck: bool = False  # check it now, not at the next round
    was_alive: bool = False
    turn: bool = False  # a turn was running when it was last known
    done: bool = False  # it became idle because that turn ended, not because it was just opened
    began: int | None = None  # ms: working since then, without you. Your message, approval or answer starts it again
    ran: int | None = None  # ms: that long, once the turn has ended
    after: int | None = None  # ms: idle now, and what was said since then belongs to the turn that ended
    gone: int = 0  # looks in a row without its file


def _pid_namespace() -> str | None:
    try:
        return os.readlink("/proc/self/ns/pid")
    except OSError:
        return None


def _checkable(h: Home, s: status.Status) -> bool:
    """False when the pid belongs to another machine or a container: ours says nothing about it."""
    if not s.domain:
        return True  # older versions didn't say
    if s.domain.startswith("win32:") != h.windows:
        return False
    if h.windows or h.posix_prefix or "pid:[" not in s.domain:
        return True
    return s.domain.endswith(_pid_namespace() or "")


class Live:
    def __init__(
        self,
        homes: Callable[[], list[Home]],
        db: Path,
        procs: Procs | None = None,
        popup: Callable[[str, str, str], object] = popups.show,
        popup_now: Callable[[str, str, str], bool] = popups.show_now,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.homes, self.db, self.popup, self.popup_now, self.now = homes, db, popup, popup_now, now
        self.procs = procs or Procs()
        self.entries: dict[str, dict[str, Entry]] = {}  # home id -> file name -> entry
        self.waits: dict[tuple, str] = {}  # one wait -> "new" (seen once) | "told" | "again" (and reminded)
        self.ends: dict[tuple, str] = {}  # one finished turn -> "new" (seen once) | "told"
        self.reader = context.Reader()
        self.used: dict[tuple[str, str], tuple] = {}  # (home, chat) -> (tokens, model, percent of the way to a compaction, when that was worked out)
        self.full: dict[tuple[str, str], bool] = {}  # was it nearly full when last known
        self.last_check = float("-inf")
        self.ready = False
        self.thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()  # poll() writes the entries, snapshot() reads them

    # --- the background thread

    def start(self, every: float = POLL) -> None:
        def loop() -> None:
            failed = False
            while not self._stop.is_set():
                try:
                    self.poll()
                    failed = False
                except Exception:
                    if not failed:  # once, not every 2 seconds
                        traceback.print_exc()  # goes to ~/.wellkept/log.txt
                    failed = True
                self._stop.wait(every)

        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self._stop.set()
        self.procs.close()  # first, so a check can't start another PowerShell
        if self.thread:
            self.thread.join(5)

    # --- one look

    def poll(self) -> None:
        homes = self.homes()
        first = {h.id for h in homes if h.id not in self.entries}
        for h in homes:
            self._read(h)
        if abs(self.now() - self.last_check) >= CHECK:  # abs: the clock can be set back
            self.last_check = self.now()
            self._check(homes, lambda e: True)
            self._fill(homes)
        else:
            self._check(homes, lambda e: not e.checked or e.recheck)
        self.procs.tidy()
        self._popups(homes, first)
        self._finished(homes)
        self._warn(homes)
        self.ready = True

    def _read(self, h: Home) -> None:
        folder = h.config_dir / "sessions"
        awake = self.procs.awake(h)
        if awake is None:
            return  # keep the rows and don't look: that could start WSL. _check() calls them unknown
        found = status.files(folder) if awake else {}
        old, new = self.entries.get(h.id, {}), {}
        for name, stamp in found.items():
            e = old.get(name)
            if e is None or e.stamp != stamp:
                e = self._changed(folder / name, stamp, e)
            new[name] = e
        for name in old.keys() - found.keys() if awake else ():
            if e := self._missing(old[name]):
                new[name] = e
        with self._lock:
            self.entries[h.id] = new

    def _changed(self, path: Path, stamp: tuple[int, int], old: Entry | None) -> Entry:
        s = status.read(path)
        if old and old.stamp and (s is None or s.state == "unknown"):
            # Claude Code writes in place, so this can be half a write: keep what we know, look once more.
            return replace(old, stamp=None, gone=0, recheck=True)
        if s is None:
            why = "the file can't be read"
            if old is None:
                return Entry(None, status.Status(int(path.name[:-5]), why=why))
            s = replace(old.status, state="unknown", need=None, why=why)
        if old is None or old.alive is False or (s.proc_start and s.proc_start != old.status.proc_start):
            old = Entry(stamp, s)  # new, or written by a living process after all
        turn = old.turn if s.state == "unknown" else s.state in ("working", "waiting")
        again = old.done and old.status.since == s.since  # the same end, written once more
        done = s.state == "idle" and (old.turn or again)
        began, ran, after = old.began, None, None
        if s.state == "working" and (began is None or old.status.state not in ("working", "unknown")):
            began = s.since
        elif s.state != "working":
            if done:
                ran = old.ran if again else s.since - began if s.since and began else None
            if s.state == "idle":
                was = old.status
                if was.state == "idle" and was.since == s.since:
                    after = old.after
                else:  # also when it worked so shortly that no look saw it. The last turn's error comes just after its "idle"
                    after = began or (was.since and was.since + (1000 if was.state == "idle" else 0))
            began = began if s.state == "unknown" else None
        return replace(old, stamp=stamp, status=s, gone=0, turn=turn, done=done, began=began, ran=ran, after=after)

    @staticmethod
    def _missing(e: Entry) -> Entry | None:
        """Its file isn't there. While its process lives the row stays: one look can miss a file."""
        if e.alive is False or (e.gone and e.alive is None):
            return None
        s = e.status
        if e.gone:  # not just one bad look: what it said may be long over
            s = replace(s, state="unknown", need=None, why="its status file is gone, but it is still running")
        return replace(e, stamp=None, status=s, gone=e.gone + 1, recheck=True, done=False if e.gone else e.done)

    def _check(self, homes: list[Home], want: Callable[[Entry], bool]) -> None:
        """One question per home for all its chats. A dead one is never asked about again."""
        for h in homes:
            asked = [e for e in self.entries.get(h.id, {}).values() if e.alive is not False and want(e)]
            mine = [e for e in asked if _checkable(h, e.status)]
            starts = {} if not mine else self.procs.starts(h, [e.status.pid for e in mine]) if self.procs.awake(h) else None
            with self._lock:
                for e in asked:
                    e.checked, e.recheck = True, False
                for e in mine:
                    if starts is None:
                        e.alive = None
                        continue
                    start = starts.get(e.status.pid)
                    if start is None:
                        e.alive = False
                    elif not start or not e.status.proc_start:
                        e.alive = None
                    else:
                        e.alive = start == e.status.proc_start
                    e.was_alive = e.was_alive or bool(e.alive)

    def running(self, h: Home) -> tuple[list[status.Status], bool]:
        """(chats whose process runs right now, could every file be judged?). Asked afresh: for a dialog
        that warns about an open chat. A file alone proves nothing: a killed chat leaves its own behind."""
        folder = h.config_dir / "sessions"
        if self.procs.awake(h) is not True or not is_folder(folder):
            return [], False
        with self._lock:
            dead = {name: e.stamp for name, e in self.entries.get(h.id, {}).items() if e.alive is False}
        read = [(int(name[:-5]), stamp, status.read(folder / name)) for name, stamp in status.files(folder).items() if dead.get(name) != stamp]
        starts = self.procs.starts(h, [pid for pid, _, _ in read]) if read else {}
        if starts is None:
            return [], False
        out, sure = [], True
        for pid, stamp, s in read:
            if s and not _checkable(h, s):
                sure = sure and abs(self.now() - stamp[0] / 1e9) > UNCHECKABLE  # another machine's or a container's
            elif pid not in starts:
                continue
            elif not s or not s.proc_start or not starts[pid]:
                sure = False
            elif starts[pid] == s.proc_start:  # else another program has this pid now
                out.append(s)
        return out, sure

    # --- how full each chat is

    def _living(self, homes: list[Home]) -> list[tuple[Home, Entry]]:
        return [(h, e) for h in homes for e in self.entries.get(h.id, {}).values() if e.alive and e.status.session_id]

    def _fill(self, homes: list[Home]) -> None:
        used, now = {}, self.now()
        for h, e in self._living(homes):
            key = h.id, e.status.session_id
            old = self.used.get(key)
            new = next((x for p in self._transcripts(h, e.status) if (x := self.reader.look(p))), None)
            new = new or (old and old[:2])
            if new is None:
                continue
            if old and old[:2] == new and abs(now - old[3]) < context.AGAIN:
                used[key] = old
            else:  # also when only the settings may have changed
                used[key] = (*new, context.percent(h, e.status.cwd, *new), now)
        self.used = used

    def _transcripts(self, h: Home, s: status.Status) -> Iterator[Path]:
        """Where Claude Code may write this chat. A new one isn't in the index yet; one that moved to
        another folder isn't under the folder it is in now."""
        if s.cwd and re.fullmatch(r"[A-Za-z0-9-]+", s.session_id):
            yield h.config_dir / "projects" / re.sub(r"[^A-Za-z0-9]", "-", s.cwd) / f"{s.session_id}.jsonl"
        if path := self._chat(h, s)[2]:
            yield Path(path)

    def _percent(self, h: Home, s: status.Status) -> int | None:
        return self.used.get((h.id, s.session_id), (0, None, None))[2]

    def _soon(self, h: Home, s: status.Status) -> int | None:
        p = self._percent(h, s)
        return p if p is not None and p >= context.WARN else None

    def _warn(self, homes: list[Home]) -> None:
        """One popup each time a chat fills up while we look: not one per look, and none for a chat
        that was already that full when we first knew its size."""
        for h, e in self._living(homes):
            if self._percent(h, e.status) is None:
                continue
            key, full = (h.id, e.status.session_id), self._soon(h, e.status) is not None
            before, self.full[key] = self.full.get(key), full
            if full and before is False:
                self._show("compact", h, e.status, *COMPACT)

    # --- popups

    def windows_shows(self) -> bool:
        """We run in WSL and a wellkept runs on Windows too: then only that one shows popups, or each would come
        twice. It sees every running WSL, we only ours. False when not sure: two popups are better than none."""
        win = next((h for h in self.homes() if h.windows and h.drive_prefix is not None), None)  # as seen from WSL
        run = win and runfile.process(win.root / ".wellkept")
        return bool(run) and (self.procs.starts(win, [run[0]]) or {}).get(run[0]) == run[1]

    def _show(self, kind: str, h: Home, s: status.Status, after: str, text: str) -> None:
        if prefs.get(f"popup_{kind}") == "on":
            title = self._chat(h, s)[1] or _folder(s.cwd) or "A chat"
            self.tell(kind, title, text, "Windows" if h.windows else "WSL" if h.id.startswith("wsl") else h.label, after)

    def tell(self, kind: str, title: str, text: str, where: str, after: str = "", wait: bool = False) -> bool | None:
        """One popup. None: this kind is off, or a wellkept on Windows shows it instead of us; that one doesn't
        know what was pinned here. False: it failed, which is only known after waiting for it."""
        if prefs.get(f"popup_{kind}") == "off" or (kind != "pinned" and self.windows_shows()):
            return None
        title = " ".join("".join(c if c.isprintable() else " " for c in title).split())[: 80 - len(after)] + after
        try:
            shown = (self.popup_now if wait else self.popup)(title, f"{text} · {where}", kind)
            return bool(shown) or not wait
        except Exception:
            traceback.print_exc()
            return False

    def _popups(self, homes: list[Home], first: set[str]) -> None:
        waiting, unsure = {}, set()
        for h in homes:
            for name, e in self.entries.get(h.id, {}).items():
                if e.alive is False:
                    continue
                if e.status.state == "waiting":
                    waiting[h.id, name, e.status.session_id, e.status.since, e.status.need] = (h, e)
                elif e.status.state == "unknown":
                    unsure.add((h.id, name))
        # "new" means seen before, so it still says so now
        due = [k for k, (_, e) in waiting.items() if self.waits.get(k) == "new" and e.alive and e.stamp]
        if due:  # the last check can be 5 seconds old, and a killed chat needs nobody
            self._check(homes, lambda e: any(e is waiting[k][1] for k in due))
        kept = {k: v for k, v in self.waits.items() if k[:2] in unsure}  # it may be the same wait when it's readable again
        self.waits = kept | {k: self.waits.get(k) or ("told" if k[0] in first else "new") for k in waiting}
        for k in due:
            h, e = waiting[k]
            if not e.alive:
                continue
            self.waits[k] = "told"
            self._show(e.status.need, h, e.status, "", NEEDS[e.status.need])
        self._remind(homes, waiting, first)

    def _remind(self, homes: list[Home], waiting: dict[tuple, tuple[Home, Entry]], first: set[str]) -> None:
        """Once for each wait. Not for one that was already that long when we first looked, nor when the
        reminder is switched on later: its moment is over."""
        told = [k for k in waiting if self.waits.get(k) == "told" and k[3]]
        if not told:
            return
        limit = int(prefs.get("after_still")) * 60
        late = [k for k in told if self.now() - k[3] / 1000 >= limit]
        due = [k for k in late if k[0] not in first and waiting[k][1].alive and waiting[k][1].stamp]
        if due:
            self._check(homes, lambda e: any(e is waiting[k][1] for k in due))
        for k in late:
            h, e = waiting[k]
            if k in due and e.alive:
                need = NEEDS[e.status.need]
                self._show("still", h, e.status, "", f"Still {need[0].lower()}{need[1:]}, for {_long(self.now() - k[3] / 1000)}")
            if k in due or k[0] in first:
                self.waits[k] = "again"

    def _finished(self, homes: list[Home]) -> None:
        """When a turn is over and the chat is still idle at the next look. By then its file says how it ended."""
        ended = {
            (h.id, name, e.status.session_id, e.status.since): (h, e)
            for h in homes for name, e in self.entries.get(h.id, {}).items() if e.after is not None and e.alive is not False
        }  # fmt: skip
        due = [k for k, (_, e) in ended.items() if self.ends.get(k) == "new" and e.alive and e.stamp]
        self.ends = {k: "told" if k in due else self.ends.get(k, "new") for k in ended}
        errors, least = prefs.get("popup_error") == "on", int(prefs.get("after_finished")) * 60
        long = {k for k in due if prefs.get("popup_finished") == "on" and ended[k][1].ran is not None and ended[k][1].ran / 1000 >= least}
        due = [k for k in due if errors or k in long]
        if due:
            self._check(homes, lambda e: any(e is ended[k][1] for k in due))
        for k in due:
            h, e = ended[k]
            if not e.alive:
                continue
            how, text = self._ending(h, e)
            if how == "error" and errors:
                self._show("error", h, e.status, "", f"Stopped: {text}")
            elif k in long and how not in ("you", "nobody"):
                took = _long(e.ran / 1000)
                self._show("finished", h, e.status, "", f"Stopped after {took}: {text}" if how == "error" else f"Finished after {took}")

    def _ending(self, h: Home, e: Entry) -> tuple[str | None, str]:
        for path in self._transcripts(h, e.status):
            try:
                return ending.read(path, e.after) or (None, "")
            except OSError:
                continue
        return None, ""

    def _chat(self, h: Home, s: status.Status) -> tuple[int | None, str | None, str | None]:
        """(id, title, file) in the chat index, if it has been read there."""
        if not s.session_id or not self.db.is_file():
            return None, None, None
        try:
            con = sqlite3.connect(f"{self.db.absolute().as_uri()}?mode=ro", uri=True, timeout=1)
            try:
                row = con.execute(
                    "SELECT id, coalesce(title, first_prompt), path FROM sessions WHERE home=? AND session_id=?", (h.id, s.session_id)
                ).fetchone()
            finally:
                con.close()
            return row or (None, None, None)
        except sqlite3.Error:
            return None, None, None

    # --- for the page

    def snapshot(self) -> dict:
        now, homes, chats = self.now(), self.homes() if self.ready else [], []
        with self._lock:
            seen = [(h, replace(e), name) for h in homes for name, e in self.entries.get(h.id, {}).items() if e.checked]
        for h, e, name in seen:
            if e.alive is False:
                continue
            s = e.status
            state, need, why = s.state, s.need, s.why
            if state == "idle" and e.done and s.since and now - s.since / 1000 < DONE:
                state = "done"
            if e.alive is None:
                if not e.was_alive and e.stamp and abs(now - e.stamp[0] / 1e9) > UNCHECKABLE:
                    continue
                state, need, why = "unknown", None, why or "wellkept can't tell if this chat is still open"
            chat, title, _ = self._chat(h, s)
            chats.append(
                {
                    "key": f"{h.id}:{name}",
                    "pid": s.pid,
                    "home": h.id,
                    "home_label": h.label,
                    "chat": chat,
                    "title": title,
                    "cwd": s.cwd,
                    "folder": _folder(s.cwd),
                    "state": state,
                    "need": need,
                    "why": why,
                    "soon": self._soon(h, s) if e.alive else None,
                    "seconds": max(0, int(now - s.since / 1000)) if s.since else None,
                    "version": s.version,
                    "untested": s.untested and state != "unknown",
                }
            )
        chats.sort(key=lambda c: (ORDER.index(c["state"]), -(c["seconds"] or 0), c["key"]))
        return {"ready": self.ready, "chats": chats}


def _long(seconds: float) -> str:
    s = int(seconds)
    return f"{s} s" if s < 60 else f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60} min"


def _folder(cwd: str | None) -> str | None:
    return PureWindowsPath(cwd).name or cwd if cwd else None  # splits on / and \
