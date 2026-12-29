"""Content-Security-Policy: what a page of the dashboard may run and load. A second layer: chat text is
shown safely already, but if that ever failed, nothing in it could run or reach the network."""

import base64
import hashlib
import re

import pytest
from fastapi.testclient import TestClient

from wellkept import server

BASE = "http://127.0.0.1:48123"
PAGE = '<!doctype html><script src="/_next/a.js" async></script><script>self.a=1</script><script id="x">\n self.b = "é<b>"\n</script><p>hi</p>'


def h(script: str) -> str:
    return f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"


def rules(r) -> dict[str, list[str]]:
    [policy] = r.headers.get_list("content-security-policy")
    return {name: values for name, *values in (part.split() for part in policy.split(";"))}


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "chats").mkdir()
    (tmp_path / "index.html").write_text(PAGE, encoding="utf-8")
    (tmp_path / "chats" / "index.html").write_text("<script>other()</script>")
    (tmp_path / "404.html").write_text("<script>lost()</script>")
    (tmp_path / "a.js").write_text("1")
    monkeypatch.setattr(server, "STATIC", tmp_path)
    return TestClient(server.create_app(token="t", port=48123, homes=[], db_path=tmp_path / "i.db"), base_url=BASE)


def test_a_page_may_run_only_its_own_scripts(client):
    assert rules(client.get("/"))["script-src"] == ["'self'", h("self.a=1"), h('\n self.b = "é<b>"\n')]
    assert rules(client.get("/chats/"))["script-src"] == ["'self'", h("other()")]
    lost = client.get("/nothing-here")
    assert lost.status_code == 404 and rules(lost)["script-src"] == ["'self'", h("lost()")]


def test_a_page_talks_to_nobody_but_us(client):
    p = rules(client.get("/"))
    assert p["default-src"] == ["'none'"]  # frames, workers, plugins, media: nothing
    assert p["connect-src"] == p["img-src"] == p["font-src"] == ["'self'"]
    assert p["frame-ancestors"] == p["base-uri"] == p["form-action"] == ["'none'"]
    assert "'unsafe-inline'" not in p["script-src"] and "'unsafe-eval'" not in p["script-src"]


def test_a_file_that_is_no_page_may_do_nothing(client):
    assert rules(client.get("/a.js")) == {"default-src": ["'none'"], "frame-ancestors": ["'none'"]}


def test_an_api_answer_may_do_nothing(client):
    r = client.get("/api/status", headers={"X-Wellkept-Token": "t"})
    assert r.status_code == 200 and rules(r) == {"default-src": ["'none'"], "frame-ancestors": ["'none'"]}


def test_a_page_that_was_built_again_gets_its_new_hashes(client, tmp_path):
    client.get("/")
    (tmp_path / "index.html").write_text("<script>newer()</script>")
    assert rules(client.get("/"))["script-src"] == ["'self'", h("newer()")]


def test_the_page_before_the_first_build_works_too(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "STATIC", tmp_path / "none")
    r = TestClient(server.create_app(token="t", port=48123, homes=[], db_path=tmp_path / "i.db"), base_url=BASE).get("/")
    [script] = re.findall(r"<script>(.*?)</script>", r.text, re.S)
    assert h(script) in rules(r)["script-src"]


@pytest.mark.skipif(not (server.STATIC / "index.html").is_file(), reason="the dashboard isn't built here")
def test_the_built_dashboard_needs_nothing_the_policy_blocks():
    """Handlers in the HTML and scripts from elsewhere have no hash: the browser would refuse them.
    A link to another site is fine: it loads nothing until it is clicked."""
    for f in server.STATIC.rglob("*.html"):
        tags = re.findall(r"<[a-z][^>]*>", re.sub(r"<script.*?</script>", "", f.read_text(encoding="utf-8"), flags=re.S))
        assert not [t for t in tags if re.search(r"\son[a-z]+=|\ssrc=\"(?:https?:)?//", t) or not t.startswith("<a ") and re.search(r"\shref=\"(?:https?:)?//", t)], f.name
