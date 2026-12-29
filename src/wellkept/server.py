"""FastAPI app + the `serve` entry point that `wellkept start` runs in the background."""

import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Literal

import anyio
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from fastapi.responses import HTMLResponse

from wellkept import __version__, ccusage, csp, index, own_sound, popup, popup_sender, prefs, procs, reveal, runfile, updates, writes, wsl
from wellkept import homes as homes_mod
from wellkept.kept import Kept, Shared
from wellkept.features import alerts, archive, chat_delete, claude_ai, fork, global_edit, guards, hook_log, inventory, item_delete, live as live_chats, mcp, memory_delete, memory_manager, moved, moved_notes, note_save, own_settings, permissions, repo_memory, retention, sessions, settings_edit, sync, sync_copy, trash as trash_list, usage, watch
from wellkept.parse.common import no_passwords
from wellkept.security import Guard, new_token

STATIC = Path(__file__).parent / "static"
# POSTs that change none of the kept pages. (/api/live/... is wellkept's own settings.)
usage_clock = time.time  # tests move it
USAGE_FRESH = 60  # seconds: opening Usage or Permissions reads new chats when the last read is older
ONLY_LOOKS = ("/preview", "/reveal", "/text", "/below", "/ping", "/shutdown", "/reindex")
LOOK_SECONDS = 10  # for a WSL distro that started after us (only when we run on Windows)
REFRESH_SECONDS = 600  # how often copies of "keep forever" chats are checked while running

# Shown until the dashboard is built. Reads the token from the URL fragment (#t=...), keeps it in
# sessionStorage, clears it from the address bar, and pings the server so
# `wellkept status` can show that the fragment survived the browser launch.
PLACEHOLDER = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>wellkept</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  body { margin:0; min-height:100vh; display:grid; place-items:center;
         background:#f6f1e9; color:#2b2622; font:16px/1.5 system-ui, sans-serif; }
  main { max-width:32rem; padding:2rem; }
  h1 { font-size:2.5rem; letter-spacing:-0.03em; margin:0 0 .5rem; }
  .ok { color:#2f6b45; } .bad { color:#a3392b; }
  code { font-family: ui-monospace, monospace; background:#ece4d8; padding:.1rem .3rem; border-radius:4px; }
</style></head>
<body><main>
  <h1>wellkept</h1>
  <p>The server runs, but the dashboard isn't built yet. Run <code>./scripts/build.sh</code>, then load this page again.</p>
  <p id="state">Checking connection…</p>
</main>
<script>
(async () => {
  const el = document.getElementById("state");
  const m = location.hash.match(/[#&]t=([A-Za-z0-9_-]+)/);
  if (m) { sessionStorage.setItem("wk_token", m[1]); history.replaceState(null, "", location.pathname); }
  const token = sessionStorage.getItem("wk_token");
  if (!token) { el.className = "bad"; el.innerHTML = "No token in the URL. Run <code>wellkept open</code>."; return; }
  const r = await fetch("/api/ping", { method: "POST", headers: { "X-Wellkept-Token": token } });
  if (r.ok) { el.className = "ok"; el.textContent = "Connected. Token received."; }
  else { el.className = "bad"; el.innerHTML = "Token rejected (server restarted?). Run <code>wellkept open</code>."; }
})();
</script></body></html>"""


def create_app(
    token: str,
    port: int,
    on_shutdown: Callable[[], None] = lambda: None,
    homes: list | None = None,
    db_path: Path | None = None,
    index_on_start: bool = False,
    live: live_chats.Live | None = None,
    look_for_homes: Callable[[list], list] | None = None,  # known homes -> new ones (a WSL distro that started)
) -> Guard:
    sys.setswitchinterval(0.0005)  # 10x shorter than usual: a page waits less for the thread that reads chats
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)  # no public API docs
    state = {"started_at": time.time(), "dashboard_last_seen": None}
    found: list = []

    found_lock = threading.Lock()

    def found_homes() -> list:
        with found_lock:  # the index thread and a request can both ask first
            if not found:  # cmd.exe calls are slow-ish; add_new_homes() sees what starts later
                found.extend(homes if homes is not None else homes_mod.detect())
            return list(found)

    if not (STATIC / "index.html").is_file():  # dashboard not built yet

        @app.get("/", response_class=HTMLResponse)
        def page() -> HTMLResponse:
            return HTMLResponse(PLACEHOLDER, headers={csp.HEADER: csp.policy(PLACEHOLDER)})

    db = db_path or runfile.home() / "index.db"
    chats = {"running": False, "done": 0, "total": 0, "last": None, "error": None}
    read_at: dict[str, float] = {}  # home -> when the index last read its chats
    read_last = {"at": 0.0}  # when the index was last brought up to date, well or not
    lock = threading.Lock()

    def reindex() -> dict:
        with lock:  # one update at a time; a second caller waits, then finds little to do
            chats.update(running=True, done=0, total=0, error=None)
            try:
                chats["last"] = index.update(db, found_homes(), progress=lambda d, t: chats.update(done=d, total=t))
                read_at.update({h: time.time() for h in chats["last"].pop("read")})
            except Exception as e:  # shown in the UI; details stay in the log
                chats["error"] = type(e).__name__
                raise
            finally:
                read_last["at"] = usage_clock()
                pages["retention"].due()  # before "not running": the page stops asking when it sees that
                with bg_lock:  # another pass is due: the page keeps asking
                    chats["running"] = bg["again"]
        update_copies()  # of "keep forever" chats
        return chats["last"]

    # The slow pages: each keeps its last result, in memory only (kept.py). Looked up by name when it
    # runs, so writes and tests always get the real build().
    pages = {
        "inventory": Kept(lambda: inventory.build(found_homes(), newest=watch.newest(db))),
        "guards": Kept(lambda: guards.build(found_homes())),
        "memory": Kept(lambda: {**memory_manager.build(found_homes()), "moved": moved_notes.listing(found_homes(), db)}),
        "retention": Kept(lambda: retention.build(found_homes(), db)),
        "sync": Kept(lambda: sync.build(found_homes(), db)),
    }

    def warm() -> None:
        """Read what isn't kept, one page after another."""
        for page in pages.values():
            _quiet(page.get)

    def stopped() -> list[dict]:
        """For the pages that come from the chat index: WSL homes that can't be read now."""
        out = []
        for h in found_homes():
            d = wsl.distro_of(h.root)
            if d and not (up := wsl.running(d)):
                out.append({"name": d, "at": read_at.get(h.id), "sure": up is False})
        return out

    def sides(*with_data: str) -> list[dict]:
        """What the page's switch offers: every side found, also an empty one, and one that isn't found now
        (a stopped WSL) while the page still lists something of it."""
        out = {h.id: h.label for h in found_homes()}
        for i in with_data:
            out.setdefault(i, i)
        return [{"id": i, "label": label} for i, label in sorted(out.items(), key=lambda x: (x[0] == "windows", x[0]))]

    shared, writes_seen = Shared(), [0]

    def from_chats(name: str, build: Callable[[], dict], *asked) -> dict:
        """Slow answers from the chat index: worked out once for every tab that asks now. Not for one that
        asks after a write or a new read of the chats: that one gets a new answer."""
        return shared.get((name, *asked, writes_seen[0], chats["running"], read_last["at"]), build)

    def after_write(path: str) -> None:
        writes_seen[0] += 1
        wsl.after_write()
        for name, page in pages.items():
            if name == "retention" or not path.startswith("/api/retention/"):  # pins and kept chats show only there
                page.changed()
        if index_on_start:
            threading.Thread(target=warm, daemon=True).start()

    @app.middleware("http")
    async def writes_end_kept_pages(request: Request, call_next):
        """Every POST counts as a write unless it's known to only look, so a new one can't be forgotten.
        Also when it fails: it may have been half done."""
        path = request.url.path
        try:
            return await call_next(request)
        finally:
            if request.method == "POST" and not path.endswith(ONLY_LOOKS) and not path.startswith("/api/live/"):
                # In a thread: it asks wsl.exe, which can be slow. Shielded: also when the browser hung up.
                with anyio.CancelScope(shield=True):
                    await run_in_threadpool(after_write, path)

    # One background worker. A write while it runs asks for one more pass, so a file written
    # after the running pass listed the folders is still indexed.
    bg = {"active": False, "again": False}
    bg_lock = threading.Lock()

    def reindex_loop() -> None:
        while True:
            _quiet(reindex)
            with bg_lock:
                if not bg["again"]:
                    bg["active"] = False
                    return
                bg["again"] = False

    def reindex_in_background() -> None:
        with bg_lock:
            if bg["active"]:
                bg["again"] = chats["running"] = True
                return
            bg["active"] = True
        chats["running"] = True  # shown at once; reindex() keeps it up to date
        threading.Thread(target=reindex_loop, daemon=True).start()

    # Copies are also brought up to date when the page shows a stale one.
    copies = {"running": False, "at": 0.0}
    copies_lock = threading.Lock()

    def update_copies() -> None:
        _quiet(lambda: archive.refresh(found_homes(), db))
        pages["retention"].due()

    def refresh_copies() -> None:
        update_copies()
        copies["running"] = False

    def refresh_copies_in_background() -> None:
        with copies_lock:
            if copies["running"] or abs(time.time() - copies["at"]) < 10:  # a copy that keeps failing isn't retried in a loop
                return
            copies.update(running=True, at=time.time())
        threading.Thread(target=refresh_copies, daemon=True).start()

    asleep: set[str] = set()  # WSL homes that were stopped at the last look

    def add_new_homes() -> None:
        """Every 10 seconds: a WSL home that started, whether it's new or was known before."""
        new = look_for_homes(found_homes()) if look_for_homes else []
        now_asleep = {h.id for h in found_homes() if (d := wsl.distro_of(h.root)) and not wsl.running(d)}
        woke = asleep - now_asleep
        asleep.clear()
        asleep.update(now_asleep)
        if not new and not woke:
            return
        with found_lock:
            found.extend(new)
        for page in pages.values():
            page.due()  # what they show is still true, only not complete
        reindex_in_background()

    live = live or live_chats.Live(found_homes, db)
    closing = threading.Event()
    slow = alerts.Alerts(lambda *a: live.tell(*a, wait=True), lambda: pages["retention"].get(fresh=True), lambda: pages["guards"].get(fresh=True), closing.wait)
    if index_on_start:
        live.start()
        reindex_in_background()
        threading.Thread(target=lambda: (warm(), slow.look()), daemon=True).start()
        # A chat can change for days while the dashboard stays open.
        threading.Thread(target=every, args=(REFRESH_SECONDS, update_copies, closing.wait), daemon=True).start()
        threading.Thread(target=every, args=(alerts.EVERY, slow.look, closing.wait), daemon=True).start()
        threading.Thread(target=lambda: (_quiet(updates.look), every(updates.EVERY, lambda: _quiet(updates.look), closing.wait)), daemon=True).start()
        if look_for_homes:
            threading.Thread(target=every, args=(LOOK_SECONDS, lambda: _quiet(add_new_homes), closing.wait), daemon=True).start()

    @app.get("/api/chats")
    def get_chats(q: str = "", home: str = "", project: str = "", branch: str = "", since: str = "", until: str = "", source: str = "", sort: str = "") -> dict:
        if not db.exists() and not chats["running"]:
            reindex_in_background()
        f = dict(source=source or None, home=home or None, project=project or None, branch=branch or None, since=since or None, until=until or None)
        out = {"index": dict(chats), "stopped": stopped(), "facets": sessions.facets(db, home=f["home"], project=f["project"])}
        out["sides"] = sides(*out["facets"]["homes"])
        if q.strip():
            out["hits"] = sessions.search(db, q, sort=sort, **f)
            sessions.mark_gone(found_homes(), [x["session"] for x in out["hits"]])
        else:
            out["sessions"] = sessions.mark_gone(found_homes(), sessions.list_sessions(db, sort=sort, **f))
        return out

    @app.get("/api/watch")
    def get_watch(home: str = "") -> dict:
        if not db.exists() and not chats["running"]:
            reindex_in_background()
        out = watch.summary(db, home=home or None)
        return {"index": dict(chats), "stopped": stopped(), "sides": sides(*(s["home"] for s in out["starts"])), **out}

    dollars = Kept(lambda: ccusage.build(found_homes()))  # not in `pages`: slow, and nobody needs it before it's asked for

    @app.get("/api/usage")
    def get_usage(home: str = "", since: str = "", until: str = "") -> dict:
        if not chats["running"] and (not db.exists() or abs(usage_clock() - read_last["at"]) > USAGE_FRESH):
            reindex_in_background()  # the page asks again until it's done
        out = from_chats("usage", lambda: usage.summary(db, home=home or None, since=since or None, until=until or None), home, since, until)
        return {"index": dict(chats), "stopped": stopped(), "sides": sides(*(h["id"] for h in out["homes"])), **out}

    @app.get("/api/usage/dollars")
    def get_dollars(fresh: bool = False) -> dict:
        return dollars.get(fresh=fresh)

    @app.get("/api/live")
    def get_live() -> dict:
        return live.snapshot()

    # The popups' settings: wellkept's own file, saved at once. Switching back is the undo.
    PopupKind = Literal[tuple(prefs.KINDS)]

    class ForPopup(BaseModel):
        kind: PopupKind

    class Sound(ForPopup):
        sound: Literal[prefs.SOUNDS]

    class Play(ForPopup):
        sound: Literal[tuple(s for s in prefs.SOUNDS if s != "off")]

    class PopupSwitch(ForPopup):
        on: bool

    class After(BaseModel):
        kind: Literal[tuple(prefs.AFTER)]
        minutes: int

    @app.post("/api/live/sound")
    def post_sound(body: Sound) -> dict:
        if body.sound == "yours" and not own_sound.path(body.kind).is_file():
            raise writes.WriteRefused("Choose a .wav file first.")
        prefs.save(**{f"sound_{body.kind}": body.sound})
        return {"sound": body.sound}

    @app.post("/api/live/sound/play")
    def post_play(body: Play) -> dict:
        return {"played": popup.preview(body.sound, body.kind)}

    @app.post("/api/live/sound/own")
    async def post_own_sound(request: Request, kind: PopupKind) -> dict:
        """The file itself is the request's body: no path, and no name either."""
        if request.headers.get("content-type", "").split(";")[0].strip().lower() not in own_sound.TYPES:
            raise writes.WriteRefused("Only .wav files work here.", "wrong-type")
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > own_sound.MAX_BYTES:
                raise own_sound.too_big()
        own_sound.save(kind, bytes(data))
        prefs.save(**{f"sound_{kind}": "yours"})
        return {"sound": "yours"}

    @app.post("/api/live/sound/own/remove")
    def remove_own_sound(body: ForPopup) -> dict:
        usual = prefs.KINDS[body.kind][1]
        prefs.save(**{f"sound_{body.kind}": usual})
        own_sound.remove(body.kind)
        return {"sound": usual}

    @app.post("/api/live/popup")
    def post_popup(body: PopupSwitch) -> dict:
        prefs.save(**{f"popup_{body.kind}": "on" if body.on else "off"})
        if body.kind in alerts.KINDS:
            threading.Thread(target=guard.alerts.look, daemon=True).start()  # not only in a quarter of an hour; off: it forgets
        return {"kind": body.kind, "on": body.on}

    @app.post("/api/live/popup/after")
    def post_after(body: After) -> dict:
        if str(body.minutes) not in prefs.AFTER[body.kind]:
            raise HTTPException(422, "Not one of the choices.")
        prefs.save(**{f"after_{body.kind}": str(body.minutes)})
        return {"after": body.minutes}

    @app.post("/api/live/popup/example")
    def post_example(body: ForPopup) -> dict:
        """The popup as it will look and sound, also while its switch is off."""
        return {"shown": popup.show(*live_chats.EXAMPLES[body.kind], body.kind) is not None}

    @app.get("/api/settings")
    def get_settings() -> dict:
        """wellkept's own settings. Claude Code's are in the Inventory."""
        return own_settings.build(live.windows_shows())

    @app.post("/api/settings/reveal")
    def settings_reveal() -> dict:
        """Show wellkept's own folder in the file manager. Always that one: no path is taken."""
        reveal.launch(runfile.home())
        return {"ok": True}

    class UpdatesSwitch(BaseModel):
        on: bool

    @app.get("/api/live/updates")
    def get_updates() -> dict:
        """What is known about a new wellkept. Asks nobody."""
        return updates.state()

    @app.post("/api/live/updates")
    def post_updates(body: UpdatesSwitch) -> dict:
        """On: asks pypi.org now, then once a day. Off: never again, and what was known is forgotten."""
        updates.switch(body.on)
        return updates.state()

    @app.get("/api/live/sender")
    def get_sender() -> dict:
        """Asked only by the Settings page: it starts a PowerShell (about 0.4 s)."""
        return {"sender": popup_sender.state()}

    class SenderSwitch(BaseModel):
        on: bool

    class SenderConfirm(BaseModel):
        confirm_id: str

    @app.post("/api/live/sender/preview")
    def post_sender_preview(body: SenderSwitch) -> dict:
        return popup_sender.preview(confirms, body.on)

    @app.post("/api/live/sender/apply")
    def post_sender_apply(body: SenderConfirm) -> dict:
        return popup_sender.apply(confirms, body.confirm_id)

    @app.get("/api/retention")
    def get_retention(fresh: bool = False) -> dict:
        if not db.exists() and not chats["running"]:
            reindex_in_background()
        # Asked before the report: a copy that ended before this has already made the report due.
        reading, copying = dict(chats), copies["running"]
        report = pages["retention"].get(fresh)
        stale = any(c["kept"] and c["kept"]["changed_since"] for c in report["chats"])
        if stale:
            refresh_copies_in_background()
        return {"index": reading, "refreshing": copying or copies["running"], **report}

    class Pin(BaseModel):
        chat: str
        pinned: bool

    @app.post("/api/retention/pin")
    def post_pin(body: Pin) -> dict:
        """Only wellkept's own pins.json changes; the chat is named by id, never by path."""
        retention.set_pin(found_homes(), db, body.chat, body.pinned)
        return {"ok": True}

    @app.get("/api/chats/message")
    def get_message(id: int, around: int = 4) -> dict:
        ctx = sessions.context(db, id, around=max(1, min(around, 40)))
        if ctx is None:
            raise HTTPException(404, "no such message")
        sessions.mark_gone(found_homes(), [ctx["session"]])
        return ctx

    @app.get("/api/chats/open")
    def get_open(chat: int) -> dict:
        ctx = sessions.opening(db, chat)
        if ctx is None:
            raise HTTPException(404, "no such chat")
        sessions.mark_gone(found_homes(), [ctx["session"]])
        return ctx

    @app.get("/api/chats/turns")
    def get_turns(chat: int, start: int = 0, count: int = 10) -> dict:
        page = sessions.turns(db, chat, start=max(0, start), count=max(1, min(count, 50)))
        if page is None:
            raise HTTPException(404, "no such chat")
        sessions.mark_gone(found_homes(), [page["session"]])
        return page

    @app.get("/api/chats/outline")
    def get_outline(chat: int) -> dict:
        out = sessions.outline(db, chat)
        if out is None:
            raise HTTPException(404, "no such chat")
        return out

    @app.get("/api/chats/steps")
    def get_steps(chat: int, turn: int) -> dict:
        steps = sessions.turn_steps(db, chat, turn)
        if steps is None:
            raise HTTPException(404, "no such turn")
        return steps

    @app.get("/api/chats/hidden")
    def get_hidden(chat: int, n: int) -> dict:
        out = sessions.hidden(db, chat, n)
        if out is None:
            raise HTTPException(404, "no such compaction")
        return out

    @app.get("/api/chats/summary")
    def get_summary(chat: int, n: int) -> dict:
        out = sessions.summary_of(db, chat, n)
        if out is None:
            raise HTTPException(404, "no such summary")
        return out

    @app.get("/api/chats/locate")
    def get_locate(message: int | None = None, chat: int | None = None, uuid: str | None = None, home: str | None = None, session: str | None = None) -> dict:
        where = None
        if message is not None:
            where = sessions.locate(db, message)
        elif chat is not None and uuid:
            where = sessions.locate_uuid(db, chat, uuid)
        elif home and session:
            where = sessions.locate_session(db, home, session)
        if where is None:
            raise HTTPException(404, "no such message or chat")
        return where

    @app.post("/api/import/claude-ai")
    async def post_import(request: Request, name: str = "") -> dict:
        """One zip of the claude.ai export: the file itself is the request's body, no path. Its name decides
        whether it may be read at all."""
        claude_ai.check_name(name)
        db.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=db.parent) as f:  # gone by itself, also after a crash
            size = 0
            async for part in request.stream():
                size += len(part)
                if size > claude_ai.MAX_ZIP:
                    raise claude_ai.too_big()
                f.write(part)
            f.seek(0)
            count = await run_in_threadpool(claude_ai.save, db, name, f)
        reindex_in_background()
        return count

    @app.post("/api/import/claude-ai/remove")
    def remove_import() -> dict:
        try:
            return {"removed": claude_ai.remove(db)}
        finally:  # also when a file was in use: the others are gone
            reindex_in_background()

    @app.post("/api/chats/reindex")
    def post_reindex() -> dict:
        return {"index": {**chats, "last": reindex()}}

    @app.get("/api/status")
    def status() -> dict:
        return {"version": __version__, "pid": os.getpid(), **state}

    @app.get("/api/inventory")
    def get_inventory(fresh: bool = False) -> dict:
        return pages["inventory"].get(fresh)

    @app.get("/api/permissions/bypass")
    def get_bypass() -> dict:
        """Chats that ran without permission checks this week."""
        if not chats["running"] and (not db.exists() or abs(usage_clock() - read_last["at"]) > USAGE_FRESH):
            reindex_in_background()  # the page asks again until it's done
        return {"running": chats["running"], "chats": permissions.bypassed(db)}

    @app.get("/api/memory")
    def get_memory(fresh: bool = False) -> dict:
        out = pages["memory"].get(fresh)
        return {**out, "sides": sides(*(f["home"] for f in out["folders"]))}

    @app.get("/api/sync")
    def get_sync(fresh: bool = False) -> dict:
        return pages["sync"].get(fresh)

    @app.get("/api/sync/pair")
    def get_sync_pair() -> dict:
        """Is there a WSL home and a Windows home to compare? Only then the menu shows Sync."""
        return {"pair": sync.pair(found_homes()) is not None}

    @app.get("/api/sync/compare")
    def get_sync_compare(row: str) -> dict:
        """The differences of one row. Named by id, never by path."""
        return sync.compare(found_homes(), db, row)

    @app.get("/api/sync/item")
    def get_sync_item(row: str) -> dict:
        """What there is to read of one row."""
        return sync.item(found_homes(), db, row)

    @app.get("/api/sync/text")
    def get_sync_text(row: str, home: str, name: str) -> dict:
        """One of a row's own files. Another name is refused, whatever it leads to."""
        return sync.text(found_homes(), db, row, home, name)

    @app.get("/api/reading")
    def get_reading() -> dict:
        """What a page that has nothing to show yet is waiting for."""
        return {"far": far(found), "first": {name: page.first for name, page in pages.items()}}

    # --- writes: preview -> confirm -> apply; the Guard checks Origin on every POST ---
    confirms = writes.ConfirmStore()

    @app.exception_handler(writes.WriteRefused)
    def refused(_, e: writes.WriteRefused):
        return JSONResponse({"detail": str(e), "code": e.code}, status_code=409)

    @app.exception_handler(writes.NotFound)
    def not_found(_, e: writes.NotFound):
        return JSONResponse({"detail": str(e), "code": "not-found"}, status_code=404)

    @app.exception_handler(wsl.Stopped)
    def is_stopped(_, e: wsl.Stopped):
        return JSONResponse({"detail": str(e), "code": "stopped"}, status_code=409)

    @app.exception_handler(wsl.Failed)
    def in_wsl(request: Request, e: wsl.Failed):
        if request.method != "POST":
            raise e
        return JSONResponse({"detail": str(e), "code": "wsl"}, status_code=409)

    @app.exception_handler(PermissionError)
    def in_use(request: Request, e: PermissionError):
        """Windows refuses to change a file another program has open. (A page read never gets here
        for one bad file; if it does, it stays an error in the log.)"""
        if request.method != "POST":
            raise e
        return JSONResponse({"detail": writes.IN_USE, "code": "in-use"}, status_code=409)

    class NoteRef(BaseModel):
        note: str

    class Confirm(BaseModel):
        confirm_id: str
        acknowledged: list[str] = []

    class TrashRef(BaseModel):
        trash_id: str

    class ForkRef(BaseModel):
        chat: int
        cut: str

    class ForkId(BaseModel):
        fork_id: str

    class ChatRef(BaseModel):
        chat: int

    @app.post("/api/chats/delete/preview")
    def chat_delete_preview(body: ChatRef) -> dict:
        """What moves to the trash. Refused while the chat is open."""
        return chat_delete.preview(found_homes(), db, body.chat, confirms, live.running)

    @app.post("/api/chats/delete/apply")
    def chat_delete_apply(body: Confirm) -> dict:
        r = chat_delete.apply(found_homes(), db, confirms, body.confirm_id, body.acknowledged, live.running)
        reindex_in_background()
        return r

    @app.post("/api/chats/delete/undo/preview")
    def chat_undelete_preview(body: TrashRef) -> dict:
        return chat_delete.undo_preview(confirms, body.trash_id)

    @app.post("/api/chats/delete/undo/apply")
    def chat_undelete_apply(body: Confirm) -> dict:
        r = chat_delete.undo_apply(confirms, body.confirm_id)
        reindex_in_background()
        return r

    @app.get("/api/chats/timeline")
    def chat_timeline(chat: int) -> dict:
        return fork.timeline(found_homes(), db, chat)

    class ChatKey(BaseModel):
        chat: str

    @app.post("/api/retention/keep/preview")
    def keep_preview(body: ChatKey) -> dict:
        return archive.keep_preview(found_homes(), db, body.chat, confirms)

    @app.post("/api/retention/keep/apply")
    def keep_apply(body: Confirm) -> dict:
        return archive.keep_apply(found_homes(), db, confirms, body.confirm_id)

    @app.post("/api/retention/unkeep/preview")
    def unkeep_preview(body: ChatKey) -> dict:
        return archive.unkeep_preview(found_homes(), body.chat, confirms)

    @app.post("/api/retention/unkeep/apply")
    def unkeep_apply(body: Confirm) -> dict:
        return archive.unkeep_apply(confirms, body.confirm_id)

    @app.post("/api/retention/unkeep/undo")
    def unkeep_undo(body: TrashRef) -> dict:
        return archive.unkeep_undo(body.trash_id)

    @app.post("/api/retention/restore/preview")
    def restore_preview(body: ChatKey) -> dict:
        return archive.restore_preview(found_homes(), body.chat, confirms)

    @app.post("/api/retention/restore/apply")
    def restore_apply(body: Confirm) -> dict:
        r = archive.restore_apply(found_homes(), confirms, body.confirm_id, body.acknowledged)
        reindex_in_background()
        return r

    @app.post("/api/retention/restore/undo/preview")
    def restore_undo_preview(body: ChatKey) -> dict:
        return archive.restore_undo_preview(found_homes(), body.chat, confirms)

    @app.post("/api/retention/restore/undo/apply")
    def restore_undo_apply(body: Confirm) -> dict:
        r = archive.restore_undo_apply(found_homes(), confirms, body.confirm_id, body.acknowledged)
        reindex_in_background()
        return r

    @app.post("/api/chats/fork/preview")
    def fork_preview(body: ForkRef) -> dict:
        return fork.preview(found_homes(), db, body.chat, body.cut, confirms)

    @app.post("/api/chats/fork/apply")
    def fork_apply(body: Confirm) -> dict:
        r = fork.apply(confirms, body.confirm_id, body.acknowledged)
        reindex_in_background()  # the fork shows up in the finder
        return r

    @app.get("/api/chats/forks")
    def forks() -> dict:
        return {"items": fork.list_forks()}

    @app.post("/api/chats/fork/undo/preview")
    def fork_undo_preview(body: ForkId) -> dict:
        return fork.preview_undo(confirms, body.fork_id)

    @app.post("/api/chats/fork/undo/apply")
    def fork_undo_apply(body: Confirm) -> dict:
        r = fork.apply_undo(confirms, body.confirm_id, body.acknowledged)
        reindex_in_background()
        return r

    class GlobalEdit(BaseModel):
        home: str
        text: str
        basis: str

    class UndoRef(BaseModel):
        undo_id: str

    @app.post("/api/global/preview")
    def global_preview(body: GlobalEdit) -> dict:
        return global_edit.preview(found_homes(), body.home, body.text, body.basis, confirms)

    class NoteEdit(BaseModel):
        note: str
        text: str
        basis: str

    @app.post("/api/memory/edit/preview")
    def note_edit_preview(body: NoteEdit) -> dict:
        return global_edit.preview_note(found_homes(), body.note, body.text, body.basis, confirms)

    @app.post("/api/global/apply")
    def global_apply(body: Confirm) -> dict:
        return global_edit.apply(found_homes(), confirms, body.confirm_id)

    @app.post("/api/global/undo/preview")
    def global_undo_preview(body: UndoRef) -> dict:
        return global_edit.undo_preview(found_homes(), body.undo_id, confirms)

    @app.post("/api/global/undo/apply")
    def global_undo_apply(body: Confirm) -> dict:
        return global_edit.undo_apply(found_homes(), confirms, body.confirm_id)

    class CopyRow(BaseModel):
        row: str
        to: str

    @app.post("/api/sync/copy/preview")
    def sync_copy_preview(body: CopyRow) -> dict:
        return sync_copy.preview(found_homes(), db, body.row, body.to, confirms)

    @app.post("/api/sync/copy/apply")
    def sync_copy_apply(body: Confirm) -> dict:
        """Undo is /api/global/undo, like every other save."""
        return sync_copy.apply(found_homes(), db, confirms, body.confirm_id, body.acknowledged)

    @app.get("/api/guards")
    def guards_page(fresh: bool = False) -> dict:
        return pages["guards"].get(fresh)

    @app.get("/api/hooks")
    def get_hooks() -> dict:
        """What each guard stopped and how long each hook takes, from the chats."""
        if not chats["running"] and (not db.exists() or abs(usage_clock() - read_last["at"]) > USAGE_FRESH):
            reindex_in_background()  # the page asks again until it's done
        busy = chats["running"]
        return {"running": busy, **from_chats("hooks", lambda: hook_log.build(found_homes(), db, busy=busy))}

    @app.get("/api/mcp")
    def get_mcp() -> dict:
        """What each MCP server costs a chat, when it was last used and whether it works, from the chats."""
        if not chats["running"] and (not db.exists() or abs(usage_clock() - read_last["at"]) > USAGE_FRESH):
            reindex_in_background()  # the page asks again until it's done
        running = chats["running"]  # first: a read that ends in between only makes the page ask once more
        reading = [h.id for h in found_homes() if running and not index.read_whole(db, h.id)]
        return {"running": running, "reading": reading, **from_chats("mcp", lambda: mcp.build(found_homes(), db))}

    @app.get("/api/mcp/tool")
    def get_mcp_tool(home: str, server: str, tool: str) -> dict:
        """One tool: what it does and takes, if a chat got it whole, and the chats that used it."""
        return mcp.tool(found_homes(), db, home, server, tool)

    class McpAction(BaseModel):
        home: str
        server: str
        action: str
        tool: str | None = None

    @app.post("/api/mcp/preview")
    def mcp_preview(body: McpAction) -> dict:
        """Turn a server off/on, or block/unblock one tool, in that home's settings.json: masked diff.
        Saved with /api/global/apply like any edit (backup, undo)."""
        return mcp.preview(found_homes(), db, body.home, body.server, body.action, body.tool, confirms)

    class NewGuard(BaseModel):
        home: str
        project: str | None = None
        kind: str
        stop: list[str] = []
        say: str

    @app.post("/api/guards/preview")
    def guard_preview(body: NewGuard) -> dict:
        """Make a guard: the settings entry, the script, its cost and what it can't stop. Saved and undone
        with /api/global/... like any edit."""
        return guards.preview(found_homes(), body.home, body.project, body.kind, body.stop, body.say, confirms)

    class GuardRef(BaseModel):
        guard: str

    @app.post("/api/guards/remove/preview")
    def guard_remove_preview(body: GuardRef) -> dict:
        return guards.remove_preview(found_homes(), body.guard, confirms)

    class GuardSwitch(BaseModel):
        guard: str
        on: bool

    @app.post("/api/guards/switch/preview")
    def guard_switch_preview(body: GuardSwitch) -> dict:
        return guards.switch_preview(found_homes(), body.guard, body.on, confirms)

    @app.post("/api/guards/update/preview")
    def guard_update_preview(body: GuardRef) -> dict:
        return guards.update_preview(found_homes(), body.guard, confirms)

    class ItemRef(BaseModel):
        item: str

    @app.post("/api/inventory/reveal")
    def inventory_reveal(body: ItemRef) -> dict:
        """Show an item's file in the file manager. Named by id, never by path."""
        path = inventory.locate(found_homes(), body.item)
        if path is None:
            raise writes.NotFound("no such item")
        reveal.launch(path)
        return {"ok": True}

    @app.post("/api/inventory/text")
    def inventory_text(body: ItemRef) -> dict:
        """The whole text of a skill, agent, command or instruction file. Named by id, never by path."""
        got = inventory.read_item(found_homes(), body.item)
        if got is None:
            raise writes.NotFound("no text to show for this item")
        return {"text": got[0], "shown": no_passwords(got[0]), "sha": got[1]}  # text: exact, for the editor

    @app.post("/api/inventory/below")
    def inventory_below(body: ItemRef) -> dict:
        """Instruction files in a project's subfolders. Named by id, never by path."""
        return inventory.below(found_homes(), body.item)

    class ListedFile(BaseModel):
        item: str
        path: str  # as the page shows it

    @app.post("/api/inventory/start/text")
    def inventory_start_text(body: ListedFile) -> dict:
        """The text of a file in a project's "What loads" list. Looked up in that list, never opened as a path."""
        text = inventory.listed_text(found_homes(), body.item, body.path)
        if text is None:
            raise writes.NotFound("no text to show for this file")
        return {"shown": no_passwords(text)}

    class ItemEdit(BaseModel):
        item: str
        text: str
        basis: str

    @app.post("/api/inventory/edit/preview")
    def item_edit_preview(body: ItemEdit) -> dict:
        """Save a skill, agent, command or instruction file: diff + warnings. Named by id only."""
        return global_edit.preview_item(found_homes(), body.item, body.text, body.basis, confirms)

    class ItemAction(BaseModel):
        item: str
        action: str

    @app.post("/api/inventory/action/preview")
    def item_action_preview(body: ItemAction) -> dict:
        """Remove a hook, turn a plugin off/on, turn a .mcp.json server off/on for me: masked diff.
        Saved with /api/global/apply like any edit (backup, undo)."""
        return settings_edit.preview(found_homes(), body.item, body.action, confirms)

    @app.post("/api/inventory/delete/preview")
    def item_delete_preview(body: ItemRef) -> dict:
        """Delete one of the user's own skills, agents or commands: what moves, where it applied."""
        return item_delete.preview(found_homes(), body.item, confirms)

    class ConfirmAck(BaseModel):
        confirm_id: str
        acknowledged: list[str] = []

    @app.post("/api/inventory/delete/apply")
    def item_delete_apply(body: ConfirmAck) -> dict:
        return item_delete.apply(found_homes(), confirms, body.confirm_id, body.acknowledged)

    class TrashRef(BaseModel):
        trash_id: str

    @app.post("/api/inventory/undo/preview")
    def item_undo_preview(body: TrashRef) -> dict:
        return item_delete.undo_preview(confirms, body.trash_id)

    class ConfirmOnly(BaseModel):
        confirm_id: str

    @app.post("/api/inventory/undo/apply")
    def item_undo_apply(body: ConfirmOnly) -> dict:
        return item_delete.undo_apply(confirms, body.confirm_id)

    class FolderRef(BaseModel):
        folder: str

    @app.post("/api/memory/repo/preview")
    def repo_preview(body: FolderRef) -> dict:
        return repo_memory.preview(found_homes(), body.folder, confirms, live.running)

    @app.post("/api/memory/repo/apply")
    def repo_apply(body: Confirm) -> dict:
        return repo_memory.apply(found_homes(), confirms, body.confirm_id, body.acknowledged)

    @app.post("/api/memory/repo/left/preview")
    def repo_left_preview(body: FolderRef) -> dict:
        return repo_memory.left_preview(found_homes(), body.folder, confirms)

    @app.post("/api/memory/repo/left/apply")
    def repo_left_apply(body: Confirm) -> dict:
        return repo_memory.left_apply(found_homes(), confirms, body.confirm_id, body.acknowledged)

    @app.post("/api/memory/repo/undo/preview")
    def repo_undo_preview(body: UndoRef) -> dict:
        return repo_memory.undo_preview(found_homes(), confirms, body.undo_id, live.running)

    @app.post("/api/memory/repo/undo/apply")
    def repo_undo_apply(body: Confirm) -> dict:
        return repo_memory.undo_apply(found_homes(), confirms, body.confirm_id, body.acknowledged)

    class MovedRef(BaseModel):
        id: str

    @app.get("/api/moved")
    def get_moved() -> dict:
        """Old project folders that were found again somewhere else (a guess by name)."""
        return {"moved": moved_notes.listing(found_homes(), db)}

    @app.post("/api/moved/preview")
    def moved_preview(body: MovedRef) -> dict:
        """Connect a project's chats and notes to the folder it was moved to. Named by id only."""
        return moved.preview(found_homes(), db, body.id, confirms, live.running)

    @app.post("/api/moved/apply")
    def moved_apply(body: Confirm) -> dict:
        out = moved.apply(found_homes(), db, confirms, body.confirm_id, body.acknowledged, live.running)
        reindex_in_background()
        return out

    @app.post("/api/moved/notes/preview")
    def moved_notes_preview(body: MovedRef) -> dict:
        """Copy the notes of a project that moved to the other side. Undo is /api/global/undo."""
        return moved_notes.preview(found_homes(), db, body.id, confirms, live.running)

    @app.post("/api/moved/notes/apply")
    def moved_notes_apply(body: Confirm) -> dict:
        return moved_notes.apply(found_homes(), db, confirms, body.confirm_id, body.acknowledged, live.running)

    @app.post("/api/moved/undo/preview")
    def moved_undo_preview(body: UndoRef) -> dict:
        return moved.undo_preview(found_homes(), confirms, body.undo_id, live.running)

    @app.post("/api/moved/undo/apply")
    def moved_undo_apply(body: Confirm) -> dict:
        out = moved.undo_apply(found_homes(), confirms, body.confirm_id, body.acknowledged, live.running)
        reindex_in_background()
        return out

    @app.post("/api/memory/reveal")
    def memory_reveal(body: NoteRef) -> dict:
        """Show a note's file in the file manager. The note is named by id, never by path."""
        loc = memory_delete.locate(found_homes(), body.note)
        if loc is None:
            raise writes.NotFound("no such note")
        reveal.launch(loc["mem"] / loc["file"])
        return {"ok": True}

    @app.post("/api/memory/delete/preview")
    def delete_preview(body: NoteRef) -> dict:
        return memory_delete.preview_delete(found_homes(), body.note, confirms, live.running)

    @app.post("/api/memory/delete/apply")
    def delete_apply(body: Confirm) -> dict:
        return memory_delete.apply_delete(confirms, body.confirm_id, body.acknowledged)

    class NewNote(BaseModel):
        home: str
        session: str
        line: str
        text: str = ""

    @app.post("/api/chats/note/preview")
    def note_preview(body: NewNote) -> dict:
        return note_save.preview(found_homes(), db, body.home, body.session, body.line, body.text, confirms)

    @app.post("/api/chats/note/apply")
    def note_apply(body: Confirm) -> dict:
        return note_save.apply(confirms, body.confirm_id, body.acknowledged)

    @app.post("/api/chats/note/undo/preview")
    def note_undo_preview(body: TrashRef) -> dict:
        return note_save.undo_preview(confirms, body.trash_id)

    @app.post("/api/chats/note/undo/apply")
    def note_undo_apply(body: ConfirmOnly) -> dict:
        return note_save.undo_apply(confirms, body.confirm_id)

    @app.get("/api/trash")
    def get_trash() -> dict:
        """Everything in wellkept's trash. Undo goes through each feature's own endpoints."""
        return {
            "homes": [{"id": h.id, "label": h.label} for h in found_homes()],
            "items": trash_list.listing(found_homes(), db),
        }

    @app.get("/api/memory/trash")
    def trash() -> dict:
        return {"items": memory_delete.list_trash()}

    @app.post("/api/memory/undo/preview")
    def undo_preview(body: TrashRef) -> dict:
        return memory_delete.preview_undo(confirms, body.trash_id)

    @app.post("/api/memory/undo/apply")
    def undo_apply(body: Confirm) -> dict:
        return memory_delete.apply_undo(confirms, body.confirm_id)

    @app.post("/api/ping")
    def ping() -> dict:
        state["dashboard_last_seen"] = time.time()
        return {"ok": True}

    @app.post("/api/shutdown")
    def shutdown() -> dict:
        on_shutdown()
        return {"ok": True}

    if (STATIC / "index.html").is_file():
        # Built dashboard (scripts/build.sh). StaticFiles refuses paths outside STATIC.
        app.mount("/", csp.Dashboard(directory=STATIC, html=True), name="dashboard")
    def close() -> None:
        """Ends the timers and the open-chats look, with the PowerShell it may keep open."""
        closing.set()
        live.close()

    guard = Guard(app, token=token, port=port)
    guard.live = live
    guard.alerts = slow
    guard.close = close
    guard.add_new_homes = add_new_homes
    return guard


def far(homes: list) -> str | None:
    """Whose files are slow to reach from here: the first home is our own, any other is across the border."""
    return ("Windows" if homes[1].windows else "WSL") if len(homes) > 1 else None


def listen(port: int, windows: bool = os.name == "nt") -> socket.socket:
    """127.0.0.1 only (never 0.0.0.0). On Windows, SO_REUSEADDR would let another program listen on the same
    port and get our requests, with their token; elsewhere it only allows a quick restart."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE if windows else socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    return sock


def note_stopping() -> None:
    """For `start`: we no longer answer, but may still be finishing a save."""
    try:
        info = runfile.read()
        if info and info.get("pid") == os.getpid():
            runfile.write({**info, "stopping": True})
    except OSError:  # in use on Windows: stopping matters more than the note
        pass


def serve(port: int = 0) -> None:
    """Listen, write run.json, serve until shut down."""
    sock = listen(port)
    port = sock.getsockname()[1]
    token = new_token()

    server: uvicorn.Server | None = None

    def stop() -> None:
        note_stopping()
        if server:
            server.should_exit = True

    look = homes_mod.Finder().look if os.name == "nt" else None  # from WSL, Windows is always there
    try:
        prefs.migrate()
    except (OSError, writes.WriteRefused) as e:  # tried again at the next start; popups come with their usual settings
        print(f"wellkept: the popup settings could not be moved ({type(e).__name__})", file=sys.stderr, flush=True)
    app = create_app(token, port, on_shutdown=stop, index_on_start=True, look_for_homes=look)
    config = uvicorn.Config(app, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    runfile.write(
        {"pid": os.getpid(), "port": port, "token": token, "version": __version__,
         "started": procs.started(os.getpid())}  # so `stop` never ends another program that got this pid later
    )
    try:
        server.run(sockets=[sock])
    finally:
        app.close()
        if (runfile.read() or {}).get("pid") == os.getpid():
            runfile.remove()


def every(seconds: float, fn, sleep=time.sleep, now=time.time) -> None:
    """Run fn every `seconds` of real time, forever. Short naps and the wall clock, because the clock
    sleep() uses stands still while WSL is paused: one sleep(600) can last an hour.
    Ends when sleep() returns True (an Event's wait() does, once it is set)."""
    last = now()
    while not sleep(min(30, seconds)):
        if abs(now() - last) >= seconds:  # abs: the wall clock can also be set back
            fn()
            last = now()


def _quiet(fn) -> None:
    try:
        fn()
    except Exception:  # already recorded in the chats state
        import traceback

        traceback.print_exc()  # goes to ~/.wellkept/log.txt
