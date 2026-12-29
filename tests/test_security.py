"""Security tests: 127.0.0.1 only, per-run token, CSRF on writes.

Written before the server code. Each test names one attack it blocks.
"""

import os
import stat
import sys

import pytest
from fastapi.testclient import TestClient

from wellkept import runfile
from wellkept.server import create_app

PORT = 48123
TOKEN = "test-token-abc"
ORIGIN = f"http://127.0.0.1:{PORT}"


@pytest.fixture
def shutdowns():
    return []


@pytest.fixture
def client(shutdowns):
    app = create_app(token=TOKEN, port=PORT, on_shutdown=lambda: shutdowns.append(1))
    return TestClient(app, base_url=ORIGIN)


def auth(extra=None):
    return {"X-Wellkept-Token": TOKEN, **(extra or {})}


# --- token on every API call -------------------------------------------------


def test_api_without_token_is_401(client):
    assert client.get("/api/status").status_code == 401


def test_api_with_wrong_token_is_401(client):
    assert (
        client.get("/api/status", headers={"X-Wellkept-Token": "nope"}).status_code
        == 401
    )


def test_api_with_right_token_is_200(client):
    r = client.get("/api/status", headers=auth())
    assert r.status_code == 200
    assert TOKEN not in r.text  # the token is never echoed back


def test_unknown_api_path_is_401_not_404(client):
    # No token -> no information about which endpoints exist.
    assert client.get("/api/does-not-exist").status_code == 401


def test_token_in_query_string_is_not_accepted(client):
    # Tokens in URLs leak into logs and history; only the header counts.
    assert client.get(f"/api/status?token={TOKEN}").status_code == 401


# --- DNS rebinding: Host must be ours ----------------------------------------


@pytest.mark.parametrize(
    "host", ["evil.example", f"evil.example:{PORT}", "127.0.0.1:1", "0.0.0.0:48123"]
)
def test_foreign_host_is_400_on_api_and_page(client, host):
    assert client.get("/api/status", headers=auth({"Host": host})).status_code == 400
    assert client.get("/", headers={"Host": host}).status_code == 400


def test_localhost_host_is_allowed(client):
    assert (
        client.get(
            "/api/status", headers=auth({"Host": f"localhost:{PORT}"})
        ).status_code
        == 200
    )


# --- CSRF: writes need our Origin (and the token) ----------------------------


def test_post_without_origin_is_403(client, shutdowns):
    assert client.post("/api/shutdown", headers=auth()).status_code == 403
    assert shutdowns == []


def test_post_from_foreign_origin_is_403(client, shutdowns):
    r = client.post("/api/shutdown", headers=auth({"Origin": "http://evil.example"}))
    assert r.status_code == 403
    assert shutdowns == []


def test_post_with_origin_but_no_token_is_401(client, shutdowns):
    assert client.post("/api/shutdown", headers={"Origin": ORIGIN}).status_code == 401
    assert shutdowns == []


def test_post_with_origin_and_token_works(client, shutdowns):
    assert (
        client.post("/api/shutdown", headers=auth({"Origin": ORIGIN})).status_code
        == 200
    )
    assert shutdowns == [1]


def test_no_cors_headers_for_foreign_origin(client):
    r = client.options(
        "/api/status",
        headers={
            "Origin": "http://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


# --- the page ----------------------------------------------------------------


def test_page_loads_without_token_and_never_contains_it(client):
    r = client.get("/")
    assert r.status_code == 200
    assert TOKEN not in r.text


def test_page_has_protective_headers(client):
    h = client.get("/").headers
    assert h["x-frame-options"] == "DENY"  # no clickjacking
    assert h["referrer-policy"] == "no-referrer"
    assert h["x-content-type-options"] == "nosniff"
    assert "no-store" in h["cache-control"]


def test_no_endpoint_serves_arbitrary_files(client):
    for path in [
        "/../../etc/passwd",
        "/static/../../pyproject.toml",
        "/%2e%2e/%2e%2e/etc/passwd",
    ]:
        r = client.get(path)
        assert "root:" not in r.text and "[project]" not in r.text


# --- run.json holds the token: owner-only ------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_runfile_is_owner_only(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    runfile.write({"pid": 1, "port": PORT, "token": TOKEN})
    path = runfile.path()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    assert runfile.read()["token"] == TOKEN
    runfile.remove()
    assert runfile.read() is None


# --- review of 27 Dec --------------------------------------------------------------------------------


def test_an_odd_character_in_the_token_is_401(client):
    assert client.get("/api/status", headers={"X-Wellkept-Token": "tok\u00e9n".encode("latin-1")}).status_code == 401


def test_no_other_program_can_share_our_port():
    """On Windows, SO_REUSEADDR lets a second program listen on the same port."""
    import socket

    from wellkept.server import listen

    with listen(0) as ours, socket.socket() as other:
        assert ours.getsockname()[0] == "127.0.0.1"
        ours.listen()
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            other.bind(ours.getsockname())


def test_on_windows_the_port_is_taken_exclusively(monkeypatch):
    import socket

    from wellkept import server

    class Sock:
        def __init__(self, *a):
            self.options = []

        def setsockopt(self, *a):
            self.options.append(a)

        def bind(self, where):
            assert where == ("127.0.0.1", 5)

    monkeypatch.setattr(socket, "SO_EXCLUSIVEADDRUSE", -5, raising=False)
    monkeypatch.setattr(server.socket, "socket", Sock)
    assert server.listen(5, windows=True).options == [(socket.SOL_SOCKET, -5, 1)]
    assert server.listen(5, windows=False).options == [(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)]
