"""Passwords inside URLs (scheme://user:password@host) are hidden everywhere wellkept shows text."""

import json

import pytest

from test_inventory import homes, pick  # noqa: F401  (fixture)
from wellkept import index
from wellkept.features import inventory
from wellkept.features.settings_edit import masked_diff
from wellkept.parse.common import redact

PW = "hunter2-pw"
DB = f"postgres://admin:{PW}@db.example.com:5432/app"


@pytest.mark.parametrize("text, shown", [
    (DB, "postgres://admin:•••@db.example.com:5432/app"),
    (f"redis://:{PW}@cache/0", "redis://:•••@cache/0"),
    (f"https://me:{PW}@github.com/a/b.git", "https://me:•••@github.com/a/b.git"),
    (f"mongodb+srv://u:p@{PW}@h/x", "mongodb+srv://u:•••@h/x"),  # an @ inside the password
    (f"psql '{DB}' && curl https://x:{PW}@y", "psql 'postgres://admin:•••@db.example.com:5432/app' && curl https://x:•••@y"),
    ("postgres://me:$ecretpw@h/x", "postgres://me:•••@h/x"),  # a password that starts with $
    ("postgres://me:pa'ss@h/x", "postgres://me:•••@h/x"),
    ("postgres://me:pa/ss@h/x", "postgres://me:•••@h/x"),
    ("postgres://me:pw@h/x?mail=a@example.com", "postgres://me:•••@h/x?mail=a@example.com"),
    ("['postgres://a:pw@h/x','b@example.com']", "['postgres://a:•••@h/x','b@example.com']"),
    (f'{{"url": "{DB}"}}', '{"url": "postgres://admin:•••@db.example.com:5432/app"}'),
])
def test_the_password_is_hidden_and_the_rest_stays(text, shown):
    assert redact(text) == shown


@pytest.mark.parametrize("text", [
    "http://localhost:3000/a?b=1",
    "http://localhost:4873/@scope/pkg",
    "https://me@example.com/org",
    "see http://localhost:8001 or mail me@example.com",
    "postgres://app:${DB_PASSWORD}@db/app",
    "http://$HOST:$PORT/@scope/pkg",
    "http://localhost:3000/a?mail=me@example.com",
    "['http://localhost:3000','me@example.com']",
    "http://localhost:3000,me@example.com",
    "postgres://app:$DB_PASSWORD@db/app",
    "postgres://<user>:<password>@db/app",
    "git@github.com:me/repo.git",  # leak-check: allow
])
def test_ordinary_urls_and_placeholders_stay_as_they_are(text):
    assert redact(text) == text


def test_nothing_on_the_inventory_shows_one(homes):  # noqa: F811
    h = homes[0]
    p = h.config_dir / "settings.json"
    d = json.loads(p.read_text())
    d["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = f"psql {DB}"
    d["hooks"]["PreToolUse"][0]["matcher"] = f"Bash({DB})"
    p.write_text(json.dumps(d))
    cj = json.loads(h.claude_json.read_text())
    cj["mcpServers"] = {
        "web": {"type": "http", "url": f"https://me:{PW}@mcp.example.com/x"},
        "odd": {"type": "http", "url": f"me:{PW}@mcp.example.com"},
        "local": {"command": f"/opt/run {DB}", "args": [DB]},
    }
    h.claude_json.write_text(json.dumps(cj))
    for kind, f in (("skills/db/SKILL.md", "db"), ("agents/db.md", "db")):
        f = h.config_dir / kind
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"---\nname: db\ndescription: Reads {DB}\n---\nx\n")
    inv = inventory.build(homes)
    assert PW not in json.dumps(inv)
    assert pick(inv, "wsl", "mcp", name="web")[0]["detail"]["url"] == "https://mcp.example.com"
    assert "admin:•••@db.example.com" in pick(inv, "wsl", "skill", name="db")[0]["detail"]["description"]


def test_a_settings_diff_hides_it():
    assert PW not in "\n".join(masked_diff({"permissions": {"allow": []}}, {"permissions": {"allow": [f"Bash(psql {DB})"]}}))


def test_chats_hide_it_and_old_indexes_are_read_again(homes, tmp_path):  # noqa: F811
    f = homes[0].config_dir / "projects" / "-home-user-x" / "aaaa.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"type": "user", "uuid": "u1", "timestamp": "2026-12-24T10:00:00Z", "cwd": "/home/user/x", "message": {"role": "user", "content": f"connect to {DB}"}}) + "\n")
    db = tmp_path / "i.db"
    index.update(db, homes)
    con = index.connect(db)
    text = str(con.execute("SELECT text FROM messages_fts").fetchall()) + str(con.execute("SELECT title, first_prompt FROM sessions").fetchall())
    con.close()
    assert PW not in text and "admin:•••@" in text
    assert index.SCHEMA >= 12  # text saved before this rule still holds the passwords


def test_a_file_is_shown_without_it_but_edited_exactly(homes):  # noqa: F811
    """The page shows `shown` and `body`; only the editor gets the exact text, or a save would write dots."""
    from fastapi.testclient import TestClient

    from wellkept.features import memory_manager
    from wellkept.server import create_app

    h, commit = homes[0], "a94a8fe5ccb19ba61c4c0873d391e987982fbbd3"  # leak-check: allow
    (h.config_dir / "CLAUDE.md").write_text(f"DB is {DB}, fixed in {commit}.\n@more.md\n")
    (h.config_dir / "more.md").write_text(f"Also {DB}\n")
    mem = next(h.config_dir.glob("projects/*/memory"))
    (mem / "db.md").write_text(f"---\nname: db\ndescription: uses {DB}\nmetadata:\n  type: project\n---\n\nConnect to {DB}\n")
    (mem / "MEMORY.md").write_text(f"- [Db](db.md) — {DB}\n")
    m = memory_manager.build(homes)
    n = next(n for n in m["notes"] if n["file"] == "db.md")
    assert PW in n["text"] and PW not in n["body"] + n["description"]
    g = next(g for g in m["global"] if g["home"] == "wsl")
    assert PW in g["text"] and PW not in g["shown"] + g["imports"][0]["text"]
    assert commit in g["shown"]  # only passwords go: a commit id is ordinary text
    assert PW not in json.dumps([f["index"] for f in m["folders"]])
    item = pick(inventory.build(homes), "wsl", "instructions", scope="user")[0]
    c = TestClient(create_app("tok", 48123, homes=homes), base_url="http://127.0.0.1:48123")
    r = c.post("/api/inventory/text", json={"item": item["id"]}, headers={"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}).json()
    assert PW in r["text"] and PW not in r["shown"]


def test_a_port_and_an_address_on_the_next_line_stay(homes):  # noqa: F811
    """A tool's input is masked as JSON, where a line break is the two characters \\n."""
    from wellkept.parse.common import capped

    text = json.dumps({"content": "BASE=http://localhost:3000\nEMAIL=me@example.com\nDB=redis://c:x\nTO=b@example.com"})
    assert capped(text, 500) == text


def test_the_dialogs_hide_it_too(homes):  # noqa: F811
    from wellkept.features.memory_delete import diff

    out = "\n".join(diff(f"a\n- [Db](db.md) — {DB}\n".encode(), f"b\n- [Db](db.md) — {DB}\n".encode()))
    assert PW not in out and "admin:•••@" in out


def test_notes_that_differ_only_in_a_password_are_not_the_same(homes):  # noqa: F811
    from wellkept.features import memory_manager

    mem = next(homes[0].config_dir.glob("projects/*/memory"))
    for n, pw in (("one", "devpw-1"), ("two", "prodpw-2")):
        (mem / f"{n}.md").write_text(f"---\nname: {n}\ndescription: d\nmetadata:\n  type: project\n---\n\nUse postgres://app:{pw}@db.example.com/app for this.\n")
    (mem / "MEMORY.md").write_text(f"- [Db {DB}](one.md) — x\n")
    m = memory_manager.build(homes)
    assert not any(n["same_text_as"] for n in m["notes"] if n["file"] in ("one.md", "two.md"))
    assert PW not in json.dumps([f["index"] for f in m["folders"]]) and PW not in json.dumps([f.get("entries") for f in m["folders"]])
    assert not any(k.startswith("_") for n in m["notes"] for k in n)
