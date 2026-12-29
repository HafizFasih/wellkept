"""Looking for a new wellkept: only when it was switched on, once a day, and only pypi.org."""

import io
import json
import threading

import pytest
from fastapi.testclient import TestClient

from wellkept import updates
from wellkept.server import create_app

HEAD = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"}
DAY = 86400


@pytest.fixture
def u(tmp_path, monkeypatch):
    class U:
        newest, asked, now, down, during = "0.1.2", [], 1_000_000.0, False, None
        file = tmp_path / "wk" / "update.json"
        c = TestClient(create_app("tok", 1234, homes=[], db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:1234")

        def switch(self, on):
            return self.c.post("/api/live/updates", json={"on": on}, headers=HEAD).json()

        def get(self):
            return self.c.get("/api/live/updates", headers=HEAD).json()

    u = U()
    u.asked = []

    def answer(req, timeout):
        u.asked.append((req, timeout))
        if u.during:
            u.during()
        if u.down:
            raise OSError("no internet")
        body = u.newest if isinstance(u.newest, bytes) else json.dumps({"info": {"version": u.newest, "yanked": False}}).encode()
        return io.BytesIO(body)

    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr(updates, "_open", answer)
    monkeypatch.setattr(updates, "_now", lambda: u.now)
    monkeypatch.setattr(updates, "__version__", "0.1.1")
    return u


def test_nothing_is_asked_until_it_is_switched_on(u):
    updates.look()
    assert u.get() == {"on": False, "newer": None, "checked": None, "failed": False}
    assert u.asked == [] and not u.file.exists()


def test_switching_on_asks_at_once_and_says_nothing_about_you(u):
    assert u.switch(True) == {"on": True, "newer": "0.1.2", "checked": u.now, "failed": False}
    [(req, timeout)] = u.asked
    assert req.full_url == "https://pypi.org/pypi/wellkept/json" and req.data is None and timeout <= 10
    assert dict(req.header_items()) == {"User-agent": "wellkept", "Accept": "application/json"}  # not even our version


def test_once_a_day_also_after_a_restart(u):
    u.switch(True)
    u.now += DAY - 60
    updates.look()
    assert len(u.asked) == 1
    u.now += 61
    updates.look()
    assert len(u.asked) == 2


def test_looking_at_the_page_asks_nobody(u):
    u.switch(True)
    u.now += 9 * DAY
    u.get()
    assert len(u.asked) == 1


@pytest.mark.parametrize("newest,newer", [("0.1.1", None), ("0.1.0", None), ("0.1.10", "0.1.10"), ("0.2", "0.2"), ("1.0.0", "1.0.0"), ("0.1.1.0", None)])
def test_only_a_newer_one_counts(u, newest, newer):
    u.newest = newest
    assert u.switch(True)["newer"] == newer


def test_after_the_update_the_line_is_gone(u, monkeypatch):
    u.switch(True)
    monkeypatch.setattr(updates, "__version__", "0.1.2")
    assert u.get()["newer"] is None


@pytest.mark.parametrize("bad", [b"<html>", b"[]", b'{"info": null}', b'{"info": {"version": "0.1.2/../x"}}', b'{"info": {"version": "0.2.0rc1"}}', b'{"info": {"version": "9.0", "yanked": true}}', b'{"info": {"version": 5}}', b"x" * 9_000_000])
def test_an_answer_that_isnt_a_plain_version_is_a_failure(u, bad):
    u.newest = bad
    got = u.switch(True)
    assert got["newer"] is None and got["failed"] is True


def test_without_internet_it_says_so_tries_again_and_keeps_what_it_knew(u):
    u.switch(True)
    u.down, u.now = True, u.now + DAY + 1
    updates.look()
    assert u.get() == {"on": True, "newer": "0.1.2", "checked": 1_000_000.0, "failed": True}
    updates.look()  # the next hour
    assert len(u.asked) == 3
    u.down = False
    updates.look()
    assert u.get()["failed"] is False


def test_switching_off_forgets_and_asks_nobody(u):
    u.switch(True)
    assert u.switch(False) == {"on": False, "newer": None, "checked": None, "failed": False}
    u.now += 9 * DAY
    updates.look()
    assert len(u.asked) == 1 and not u.file.exists()


def test_switched_off_while_pypi_still_answers(u):
    from wellkept import prefs

    u.during = lambda: prefs.save(updates="off")
    assert u.switch(True)["on"] is False and not u.file.exists()


def test_a_broken_file_is_as_if_it_had_never_looked(u):
    u.switch(True)
    for bad in ("{", "[]", '{"at": "x", "newest": 5}'):
        u.file.write_text(bad)
        assert u.get()["newer"] is None
        updates.look()
        assert u.get()["newer"] == "0.1.2"


def test_only_from_our_page(u):
    assert u.c.post("/api/live/updates", json={"on": True}, headers={**HEAD, "Origin": "http://evil.example"}).status_code == 403
    assert u.c.get("/api/live/updates").status_code == 401
    assert u.asked == []


def test_a_redirect_to_somewhere_else_is_not_followed():
    import http.server
    import urllib.error
    import urllib.request

    hits = []

    class Elsewhere(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/else")
            self.end_headers()

        def log_message(self, *a):
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Elsewhere) as s:
        t = threading.Thread(target=s.serve_forever)
        t.start()
        try:
            with pytest.raises(urllib.error.HTTPError):
                updates._open(urllib.request.Request(f"http://127.0.0.1:{s.server_port}/a"), timeout=5)
        finally:
            s.shutdown()
            t.join()
    assert hits == ["/a"]
