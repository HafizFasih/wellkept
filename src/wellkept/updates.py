"""Is there a newer wellkept? The only request to the internet wellkept ever makes, and only after the user has
switched it on (Settings). It asks pypi.org, where wellkept is installed from, and sends nothing about the user."""

import json
import re
import threading
import time
import urllib.request
from pathlib import Path

from wellkept import __version__, prefs, runfile
from wellkept.writes import atomic_write

URL = "https://pypi.org/pypi/wellkept/json"
DAY = 86400
EVERY = 3600  # how often the server thinks of it; after a failure it asks again then
MOST = 5_000_000  # bytes
PLAIN = re.compile(r"\d{1,6}(\.\d{1,6}){1,3}")  # no test versions
_now = time.time
_lock = threading.Lock()


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # an error, instead of asking somebody else


_open = urllib.request.build_opener(_Stay).open


def path() -> Path:
    return runfile.home() / "update.json"


def _on() -> bool:
    return prefs.get("updates") == "on"


def _saved() -> dict:
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
        if type(d["at"]) in (int, float, type(None)) and (d["newest"] is None or PLAIN.fullmatch(d["newest"])):
            return {"at": d["at"], "newest": d["newest"], "failed": d.get("failed") is True}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"at": None, "newest": None, "failed": False}


def _ask() -> str:
    req = urllib.request.Request(URL, headers={"User-Agent": "wellkept", "Accept": "application/json"})
    with _open(req, timeout=10) as r:
        body = r.read(MOST + 1)
    if len(body) > MOST:
        raise ValueError("too long")
    info = json.loads(body)["info"]
    if info.get("yanked") or not PLAIN.fullmatch(info["version"]):
        raise ValueError("no plain version")
    return info["version"]


def look() -> None:
    """Ask if it is switched on and a day has passed."""
    with _lock:
        was = _saved()
        if not _on() or (was["at"] is not None and not was["failed"] and abs(_now() - was["at"]) < DAY):
            return
        try:
            now = {"at": _now(), "newest": _ask(), "failed": False}
        except Exception:  # no internet, or an answer we don't know: said on the page, nothing breaks
            now = {**was, "failed": True}
        if _on():  # it may have been switched off meanwhile
            atomic_write(path(), json.dumps(now).encode(), mode=0o600)


def switch(on: bool) -> None:
    prefs.save(updates="on" if on else "off")
    if on:
        look()
    else:
        path().unlink(missing_ok=True)


def _parts(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.sub(r"(\.0+)+$", "", version).split("."))


def state() -> dict:
    """What is known. Asks nobody."""
    if not _on():
        return {"on": False, "newer": None, "checked": None, "failed": False}
    s = _saved()
    newer = s["newest"] if s["newest"] and _parts(s["newest"]) > _parts(__version__) else None
    return {"on": True, "newer": newer, "checked": s["at"], "failed": s["failed"]}
