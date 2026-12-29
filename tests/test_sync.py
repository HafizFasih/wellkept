"""The Sync page. What differs between the WSL home and the Windows home; it only reads."""

import json
import os

import pytest
from conftest import posix
from fastapi.testclient import TestClient

from test_repo_memory import tree
from test_wsl_gate import World
from wellkept import wsl
from wellkept.features import sync
from wellkept.homes import Home
from wellkept.parse.memory import encode
from wellkept.server import create_app

KEY = "sk-ant-" + "api03-abcdefgh12345678"
HEAD = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"}


class Two:
    def __init__(self, tmp):
        self.tmp, self.db = tmp / "disk", tmp / "i.db"
        self.lin = Home("wsl", "Ubuntu on WSL", self.tmp / "home/user", "/home/user", False, self.tmp / "home/user/.claude", posix_prefix=str(self.tmp))
        root = self.tmp / "mnt/c/Users/Jane Doe"
        self.win = Home("windows", "Windows", root, "C:\\Users\\Jane Doe", True, root / ".claude", drive_prefix=str(self.tmp / "mnt"))
        self.homes = [self.lin, self.win]
        for h in self.homes:
            h.config_dir.mkdir(parents=True)

    def put(self, h, rel, data):
        p = h.config_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
        return p

    def settings(self, h, **data):
        self.put(h, "settings.json", json.dumps(data, indent=2))

    def rows(self):
        return {(r["kind"], r["name"]): r for r in sync.build(self.homes, self.db)["rows"]}

    def client(self):
        app = create_app(token="tok", port=1234, homes=self.homes, db_path=self.db)
        return TestClient(app, base_url="http://127.0.0.1:1234", headers=HEAD)


@pytest.fixture
def two(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    return Two(tmp_path)


SKILL = "---\nname: retro\ndescription: d\n---\nbody\n"


def test_what_is_only_on_one_side(two):
    two.put(two.lin, "CLAUDE.md", "Be kind.\n")
    two.put(two.lin, "skills/retro/SKILL.md", SKILL)
    two.put(two.win, "agents/rev.md", "x")
    two.put(two.win, "commands/git/ship.md", "x")
    two.put(two.lin, "output-styles/short.md", "x")
    two.put(two.lin, "rules/ts/a.md", "x")
    rows = two.rows()
    assert {k: r["only"] for k, r in rows.items()} == {
        ("instructions", "CLAUDE.md"): "wsl", ("skill", "retro"): "wsl", ("agent", "rev"): "windows",
        ("command", "git/ship"): "windows", ("style", "short"): "wsl", ("instructions", "rules/ts/a.md"): "wsl",
    }  # fmt: skip
    assert all(r["state"] == "only" and r["can"] == "copy" for r in rows.values())


@pytest.mark.parametrize("data", [b"\xef\xbb\xbfa\nb\n", b"a\r\nb\r\n", b"\xef\xbb\xbfa\r\nb\r\n", b"a\nb\n"])
def test_other_line_endings_are_not_a_difference(two, data):
    two.put(two.lin, "CLAUDE.md", "a\nb\n")
    two.put(two.win, "CLAUDE.md", data)
    two.put(two.lin, "skills/s/SKILL.md", "a\nb\n")
    two.put(two.win, "skills/s/SKILL.md", data)
    assert {r["state"] for r in two.rows().values()} == {"same"}


def test_a_skill_is_compared_with_all_its_files(two):
    for h in two.homes:
        two.put(h, "skills/s/SKILL.md", SKILL)
        two.put(h, "skills/s/scripts/run.py", "print(1)\n")
        two.put(h, "skills/s/logo.png", b"\0\r\n1")
    two.put(two.lin, "skills/s/scripts/__pycache__/run.pyc", b"\0")  # made by running it
    assert two.rows()[("skill", "s")]["state"] == "same"
    two.put(two.win, "skills/s/logo.png", b"\0\n1")  # not text: every byte counts
    two.put(two.win, "skills/s/scripts/run.py", "print(2)\n")
    two.put(two.lin, "skills/s/extra.md", "x")
    row = two.rows()[("skill", "s")]
    assert row["state"] == "different"
    got = {f["name"]: f for f in sync.compare(two.homes, two.db, row["id"])["files"]}
    assert "-print(1)" in got["scripts/run.py"]["diff"] and "+print(2)" in got["scripts/run.py"]["diff"]
    assert got["extra.md"]["only"] == "wsl" and got["logo.png"]["diff"] == [] and "SKILL.md" not in got


def test_synced_skills_and_plugin_files_are_left_out(two):
    two.put(two.lin, "skills/synced/acc_org/docs/SKILL.md", SKILL)
    two.put(two.lin, "skills/.trash/x/SKILL.md", SKILL)
    assert two.rows() == {}


@posix
def test_the_same_name_in_other_letters_is_one_thing_on_windows(two):
    two.put(two.lin, "skills/Foo/SKILL.md", SKILL)
    two.put(two.win, "skills/foo/SKILL.md", SKILL)
    [r] = two.rows().values()
    assert r["state"] == "same"
    two.put(two.lin, "skills/foo/SKILL.md", SKILL)
    rows = [r for r in sync.build(two.homes, two.db)["rows"]]
    assert len(rows) == 2 and any("only in capital letters" in f["text"] for r in rows for f in r["flags"])


def test_settings_one_row_per_setting_and_no_secret_leaves_the_server(two):
    two.settings(two.lin, theme="dark", env={"API": KEY}, model="opus", apiKeyHelper=f"echo {KEY}", permissions={"deny": ["Read(**/.env)"], "allow": [f"Bash(x {KEY})"]})
    two.settings(two.win, theme="dark", env={"API": "other-value-1"}, model="haiku", permissions={"deny": []})
    rows = two.rows()
    states = {n: (r["state"], r["can"]) for (k, n), r in rows.items() if k == "setting"}
    assert states == {
        "theme": ("same", "copy"), "env": ("different", "never"), "model": ("different", "copy"), "apiKeyHelper": ("only", "never"),
        "permissions.deny": ("different", "copy"), "permissions.allow": ("only", "look"),
    }  # fmt: skip
    c = two.client()
    page = c.get("/api/sync").text
    for r in rows.values():
        page += c.get("/api/sync/compare", params={"row": r["id"]}).text
    assert KEY not in page and "other-value-1" not in page
    assert sync.compare(two.homes, two.db, rows[("setting", "env")]["id"])["files"] == []
    [f] = sync.compare(two.homes, two.db, rows[("setting", "model")]["id"])["files"]
    assert any(ln.startswith("-") and "opus" in ln for ln in f["diff"])


def test_the_order_of_settings_is_no_difference(two):
    a, b, c = ({f"model-{x}": {"autoCompactWindow": 1}} for x in "abc")
    two.settings(two.lin, modelSettings={**a, **b, **c})
    two.settings(two.win, modelSettings={**c, **a})
    [r] = two.rows().values()
    [f] = sync.compare(two.homes, two.db, r["id"])["files"]
    assert [ln for ln in f["diff"] if ln[0] == "+"] == [] and any("model-b" in ln for ln in f["diff"] if ln[0] == "-")


def test_a_list_says_what_only_one_side_has(two):
    """A diff of it shows brackets, and an entry that only moved as a difference."""
    off = lambda *names: {"deniedMcpServers": [{"serverName": n} for n in names]}
    get = lambda key: sync.compare(two.homes, two.db, two.rows()[("setting", key)]["id"])
    two.put(two.lin, "settings.json", json.dumps({**off("a", "both", "b"), "permissions": {"deny": ["Bash(rm:*)", f"Bash(x {KEY})"]}}))
    two.put(two.win, "settings.json", json.dumps({**off("both", "c"), "permissions": {"deny": ["Bash(rm:*)"]}}))
    assert get("deniedMcpServers")["names"] == [{"home": "wsl", "only": ["a", "b"]}, {"home": "windows", "only": ["c"]}]
    deny = get("permissions.deny")
    assert len(deny["names"][0]["only"]) == 1 and deny["names"][1]["only"] == [] and KEY not in json.dumps(deny)
    two.put(two.win, "settings.json", json.dumps(off("b", "both", "a")))
    assert [s["only"] for s in get("deniedMcpServers")["names"]] == [[], []]  # only another order
    two.put(two.win, "settings.json", json.dumps({"deniedMcpServers": [{"serverUrl": "https://x.example"}]}))
    assert get("deniedMcpServers")["names"] is None  # not only names: the lines are shown


def test_a_setting_that_would_shorten_retention_is_flagged(two):
    two.settings(two.lin, cleanupPeriodDays=7)
    [f] = two.rows()[("setting", "cleanupPeriodDays")]["flags"]
    assert f["to"] == "windows" and "30" in f["text"] and f["level"] == "bad"  # Windows has the default
    two.settings(two.lin, cleanupPeriodDays=365)
    assert two.rows()[("setting", "cleanupPeriodDays")]["flags"] == []


def test_broken_settings_are_said_and_not_compared(two):
    two.put(two.lin, "settings.json", "{oops")
    two.settings(two.win, theme="dark")
    got = sync.build(two.homes, two.db)
    assert got["rows"] == [] and [p["home"] for p in got["problems"]] == ["wsl"]


def test_a_hook_is_never_copied_and_says_what_it_would_do(two):
    hook = {"type": "command", "command": 'python3 "$HOME/.claude/hooks/guard.py"'}
    for h in two.homes:
        two.put(h, "hooks/guard.py", "x")
    two.settings(two.lin, hooks={"PreToolUse": [{"matcher": "Bash", "hooks": [hook]}]})
    [r] = two.rows().values()
    assert (r["kind"], r["name"], r["can"], r["only"]) == ("hook", "guard.py", "never", "wsl")
    assert r["flags"][0]["level"] == "bad" and "protect nothing" in r["flags"][0]["text"]
    # Copied by hand: the same on both sides, and still doing nothing on Windows.
    two.settings(two.win, hooks={"PreToolUse": [{"matcher": "Bash", "hooks": [hook]}]})
    [r] = two.rows().values()
    assert r["state"] == "same" and [f["to"] for f in r["flags"]] == ["windows"] and "it protects nothing" in r["flags"][0]["text"]


def test_a_guard_of_wellkept_is_matched_by_what_it_stops(two):
    from wellkept import guard_script

    for h, name in ((two.lin, "wellkept-secret-files-aaaaaa.sh"), (two.win, "wellkept-secret-files-bbbbbb.sh")):
        two.put(h, f"hooks/{name}", guard_script.script("env", [], "No."))
        path = h.native(h.config_dir / "hooks" / name)
        two.settings(h, hooks={"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "sh", "args": ["-c", "x", path]}]}]})
    [r] = two.rows().values()
    assert r["state"] == "same" and r["flags"] == []
    off = {"matcher": "wellkept-off", "hooks": [{"type": "command", "command": "sh", "args": ["-c", "x", path]}]}
    two.settings(two.win, hooks={"PreToolUse": [off]})
    [r] = two.rows().values()
    assert r["state"] == "different" and [(f["to"], f["level"], f["text"]) for f in r["flags"]] == [("windows", "note", "On Windows this guard is turned off. You can turn it on under Guards.")]
    two.settings(two.win)
    [r] = two.rows().values()
    assert r["state"] == "only" and r["make"] == "windows" and r["flags"][0]["effect"] == "guard"


def test_mcp_servers_show_no_values(two):
    two.lin.claude_json.write_text(json.dumps({"oauthAccount": {"emailAddress": "never-read"}, "mcpServers": {
        "veo": {"command": "/mnt/c/x/python", "args": ["--key", KEY], "env": {"K": "env-value-9"}},
        "sor": {"type": "http", "url": "https://example.com/mcp"}, "priv": {"type": "http", "url": "https://example.com/mcp?token=abc123def456"},
        "head": {"type": "http", "url": "https://example.com/mcp", "headers": {"Authorization": "Bearer x"}}, 'q"; rm': {"type": "http", "url": "https://example.com/mcp"},
    }}))  # fmt: skip
    rows = two.rows()
    veo, sor = rows[("mcp", "veo")], rows[("mcp", "sor")]
    assert veo["can"] == "never" and veo["flags"] and veo["command"] is None
    assert sor["flags"] == [] and sor["command"] == 'claude mcp add --transport http --scope user "sor" "https://example.com/mcp"'
    assert rows[("mcp", "priv")]["command"] is rows[("mcp", "head")]["command"] is rows[("mcp", 'q"; rm')]["command"] is None
    assert "claude mcp add" in rows[("mcp", "head")]["why"] and "claude mcp add" not in sor["why"]  # says why there is no command
    text = json.dumps(sync.build(two.homes, two.db))
    assert KEY not in text and "env-value-9" not in text and "abc123" not in text and "never-read" not in text
    assert not two.win.claude_json.exists()


def test_plugins_are_only_shown(two):
    two.put(two.lin, "plugins/installed_plugins.json", json.dumps({"plugins": {"a@m": [{"scope": "user"}], "b@m": [{"scope": "user"}]}}))
    two.put(two.win, "plugins/installed_plugins.json", json.dumps({"plugins": {"a@m": [{"scope": "user"}]}}))
    rows = two.rows()
    assert rows[("plugin", "a@m")]["why"] is None  # nothing to do
    assert rows[("plugin", "a@m")]["state"] == "same" and rows[("plugin", "b@m")]["only"] == "wsl" and rows[("plugin", "b@m")]["can"] == "look"


def test_notes_of_a_folder_that_both_sides_use(two):
    (two.tmp / "mnt/d/shop").mkdir(parents=True)
    (two.tmp / "mnt/d/away").mkdir(parents=True)
    two.lin.claude_json.write_text(json.dumps({"projects": {"/mnt/d/shop": {}, "/mnt/d/away": {}}}))
    two.win.claude_json.write_text(json.dumps({"projects": {"D:/shop": {}, "D:/gone": {}}}))
    two.put(two.lin, f"projects/{encode('/mnt/d/shop')}/memory/pay.md", "Stripe\n")
    two.put(two.lin, f"projects/{encode('/mnt/d/shop')}/memory/MEMORY.md", "- [Pay](pay.md)\n")
    two.put(two.lin, f"projects/{encode('/mnt/d/away')}/memory/x.md", "x\n")  # Windows never ran there
    two.put(two.win, f"projects/{encode('D:/shop')}/memory/tax.md", "x\n")
    two.put(two.win, f"projects/{encode('D:/gone')}/memory/y.md", "x\n")  # a moved project: part C
    rows = {n: r["only"] for (k, n), r in two.rows().items() if k == "memory"}
    assert rows == {"shop/pay.md": "wsl", "shop/tax.md": "windows"}


def test_links_are_not_followed_into_other_places(two):
    out = two.tmp / "elsewhere"
    out.mkdir()
    (out / "secret.md").write_text(KEY)
    two.put(two.lin, "skills/s/SKILL.md", SKILL)
    os.symlink(out, two.lin.config_dir / "skills/s/ref")
    r = two.rows()[("skill", "s")]
    assert r["can"] == "look" and "link" in r["why"]
    assert KEY not in json.dumps(sync.compare(two.homes, two.db, r["id"]))


def test_a_things_files_can_be_read_by_name_only(two):
    for h, body in ((two.lin, "a"), (two.win, "b")):
        two.put(h, "skills/s/SKILL.md", SKILL)
        two.put(h, "skills/s/ref/x.md", f"{body} {KEY}\r\n")
    two.put(two.lin, "skills/s/run.py", f"token = '{KEY}'\n")
    two.put(two.lin, "skills/s/.env", "A=topsecret\n")
    two.put(two.lin, "skills/s/logo.png", b"\0\1")
    two.put(two.lin, "skills/s/long.md", "x" * 300_000)
    two.put(two.lin, "CLAUDE.md", "Be kind.\n")
    two.put(two.lin, "secret.md", KEY)
    rows, c = two.rows(), two.client()
    row = rows[("skill", "s")]["id"]
    text = lambda name, home="wsl", row=row: c.get("/api/sync/text", params={"row": row, "home": home, "name": name})
    files = c.get("/api/sync/item", params={"row": row}).json()["files"]
    assert [(f["name"], f["homes"], f["same"], f["keys"]) for f in files] == [
        ("SKILL.md", ["wsl", "windows"], True, False), (".env", ["wsl"], False, True), ("logo.png", ["wsl"], False, False),
        ("long.md", ["wsl"], False, False), ("ref/x.md", ["wsl", "windows"], False, False), ("run.py", ["wsl"], False, False),
    ]  # fmt: skip
    assert text("SKILL.md").json()["text"] == SKILL and text("ref/x.md", "windows").json()["text"].startswith("b ")
    assert KEY not in text("ref/x.md").text + text("run.py").text and "token" in text("run.py").json()["text"]
    assert [(text(n).status_code, text(n).json()["code"]) for n in (".env", "logo.png", "long.md")] == [(409, "keys"), (409, "not-text"), (409, "too-big")]
    for name in ("../../secret.md", "ref", "nope.md", str(two.lin.config_dir / "secret.md")):
        assert text(name).status_code == 404
    assert text("run.py", "windows").status_code == text("SKILL.md", "elsewhere").status_code == text("SKILL.md", row="no").status_code == 404
    assert c.get("/api/sync/item", params={"row": "no"}).status_code == 404
    one = rows[("instructions", "CLAUDE.md")]["id"]
    assert c.get("/api/sync/item", params={"row": one}).json()["files"] == [{"name": "CLAUDE.md", "homes": ["wsl"], "same": False, "keys": False}]
    assert text("CLAUDE.md", row=one).json()["text"] == "Be kind.\n"


def test_settings_and_hooks_show_their_entry_with_keys_hidden(two):
    hook = {"type": "command", "command": f"x --token {KEY}"}
    two.settings(two.lin, theme="dark", env={"A": "topsecret"}, hooks={"Stop": [{"hooks": [hook]}]})
    two.settings(two.win, theme="light")
    two.lin.claude_json.write_text(json.dumps({"mcpServers": {"m": {"command": "topsecret"}}}))
    rows = two.rows()
    get = lambda *key: sync.item(two.homes, two.db, rows[key]["id"])
    assert get("setting", "theme") == {"files": [], "values": [{"home": "wsl", "text": '{\n  "theme": "dark"\n}'}, {"home": "windows", "text": '{\n  "theme": "light"\n}'}]}
    [stop] = [r for (kind, _), r in rows.items() if kind == "hook"]
    [value] = sync.item(two.homes, two.db, stop["id"])["values"]
    assert "Stop" in value["text"] and "command" in value["text"] and "guard" not in value["text"]
    assert get("setting", "env") == get("mcp", "m") == {"files": [], "values": []}
    assert KEY not in json.dumps([sync.item(two.homes, two.db, r["id"]) for r in rows.values()])


def test_login_files_are_never_opened(two, monkeypatch):
    two.put(two.lin, ".credentials.json", '{"token": "never"}')
    two.put(two.lin, "skills/s/SKILL.md", SKILL)
    two.put(two.lin, "skills/s/.credentials.json", '{"token": "never"}')
    os.symlink(two.lin.config_dir / ".credentials.json", two.lin.config_dir / "CLAUDE.md")
    from pathlib import Path

    real, opened = Path.open, []
    monkeypatch.setattr(Path, "open", lambda p, *a, **k: (opened.append(os.path.realpath(p)), real(p, *a, **k))[1])
    rows = two.rows()
    for r in rows.values():
        sync.compare(two.homes, two.db, r["id"])
        for f in sync.item(two.homes, two.db, r["id"])["files"]:
            assert f["name"] != ".credentials.json"
            sync.text(two.homes, two.db, r["id"], "wsl", f["name"])
    assert opened and not [p for p in opened if p.endswith(".credentials.json")]


@posix
def test_a_name_windows_cannot_have(two):
    two.put(two.lin, "agents/a:b.md", "x")
    r = two.rows()[("agent", "a:b")]
    assert r["can"] == "look" and "name" in r["why"]


def test_nothing_on_either_side_changes(two):
    test_a_skill_is_compared_with_all_its_files(two)
    before = tree(two.tmp)
    c = two.client()
    for r in c.get("/api/sync").json()["rows"]:
        c.get("/api/sync/compare", params={"row": r["id"]})
    assert tree(two.tmp) == before


def test_the_page_needs_two_homes_and_unknown_rows_are_404(two):
    c = two.client()
    assert c.get("/api/sync/pair").json() == {"pair": True}
    assert c.get("/api/sync/compare", params={"row": "../../etc/passwd"}).status_code == 404
    two.homes = [two.lin]
    c = two.client()
    assert c.get("/api/sync/pair").json() == {"pair": False}
    got = c.get("/api/sync").json()
    assert got["rows"] == [] and got["homes"] == []


def test_real_paths_stay_on_the_server(two):
    two.put(two.lin, "CLAUDE.md", "x")
    assert str(two.tmp) not in two.client().get("/api/sync").text


# --- after /code-review ---------------------------------------------------------------------------


def hooked(two, h, *hooks, event="PreToolUse"):
    two.settings(h, hooks={event: [{"matcher": "Bash", "hooks": list(hooks)}]})


def test_a_guard_whose_script_is_on_the_other_side_protects_nothing(two):
    from wellkept import guard_script

    file = two.put(two.lin, "hooks/wellkept-secret-files-aaaaaa.sh", guard_script.script("env", [], "No."))
    hook = {"type": "command", "command": "/bin/sh", "args": ["-c", "x", two.lin.native(file)]}
    hooked(two, two.lin, hook)
    hooked(two, two.win, hook)
    mine, copy = sorted(two.rows().values(), key=lambda r: r["only"] == "windows")
    assert mine["only"] == "wsl" and mine["make"] == "windows"
    assert copy["only"] == "windows" and copy["make"] == "windows"
    [f] = copy["flags"]
    assert (f["to"], f["level"], f["effect"]) == ("windows", "bad", "silent") and "protects nothing" in f["text"]


def test_a_hook_on_both_sides_is_there_also_when_a_small_thing_differs(two):
    hook = {"type": "command", "command": 'python3 "$HOME/.claude/hooks/guard.py"'}
    for n, h in enumerate(two.homes):
        two.put(h, "hooks/guard.py", "x")
        hooked(two, h, {**hook, "timeout": 5 + n})
    [r] = two.rows().values()
    assert r["state"] == "different" and "it protects nothing" in r["flags"][0]["text"]


def test_hooks_that_differ_in_their_condition_are_two(two):
    a, b = ({"type": "command", "command": "~/.claude/hooks/a.sh", "if": f"Bash({x} *)"} for x in ("git", "rm"))
    again = {"type": "command", "command": "echo hi"}
    for h in two.homes:
        two.put(h, "hooks/a.sh", "x")
        hooked(two, h, a, b, again, again)
    rows = sync.build(two.homes, two.db)["rows"]
    assert [r["state"] for r in rows] == ["same"] * 4 and len({r["id"] for r in rows}) == 4


def test_a_file_that_cannot_be_read_is_not_an_empty_one(two):
    two.lin.claude_json.write_text("{oops")
    two.win.claude_json.write_text(json.dumps({"mcpServers": {"sor": {"type": "http", "url": "https://example.com/mcp"}}}))
    two.put(two.lin, "plugins/installed_plugins.json", json.dumps({"plugins": {"a@m": [{"scope": "user"}]}}))
    two.put(two.win, "plugins/installed_plugins.json", "{oops")
    got = sync.build(two.homes, two.db)
    assert got["rows"] == []
    said = {p["home"]: p["text"] for p in got["problems"]}
    assert "MCP servers" in said["wsl"] and "lugins" in said["windows"]


def test_a_link_with_the_same_text_is_the_same(two):
    repo = two.tmp / "dotfiles"
    (repo / "s").mkdir(parents=True)
    (repo / "CLAUDE.md").write_text("Be kind.\n")
    (repo / "s/SKILL.md").write_text(SKILL)
    os.symlink(repo / "CLAUDE.md", two.lin.config_dir / "CLAUDE.md")
    (two.lin.config_dir / "skills").mkdir()
    os.symlink(repo / "s", two.lin.config_dir / "skills/s")
    two.put(two.win, "CLAUDE.md", "Be kind.\n")
    two.put(two.win, "skills/s/SKILL.md", SKILL)
    assert [(r["state"], r["can"]) for r in two.rows().values()] == [("same", "look")] * 2


def test_a_link_that_cannot_be_followed_is_unsure(two):
    os.symlink("/nowhere/CLAUDE.md", two.lin.config_dir / "CLAUDE.md")
    (two.lin.config_dir / "skills").mkdir()
    os.symlink("/nowhere/s", two.lin.config_dir / "skills/s")
    two.put(two.win, "CLAUDE.md", "x")
    two.put(two.win, "skills/s/SKILL.md", SKILL)
    assert {r["state"] for r in two.rows().values()} == {"unsure"}


def test_rules_in_a_linked_folder_count(two):
    repo = two.tmp / "dotfiles"
    repo.mkdir()
    (repo / "style.md").write_text("x\n")
    os.symlink(repo, repo / "loop")
    (two.lin.config_dir / "rules").mkdir()
    os.symlink(repo, two.lin.config_dir / "rules/shared")
    two.put(two.win, "rules/shared/style.md", "x\n")
    [r] = two.rows().values()
    assert (r["name"], r["state"], r["can"]) == ("rules/shared/style.md", "same", "look")


@pytest.mark.parametrize("url", [
    "https://n8n.example.com/mcp/" + "550e8400-e29b-41d4-" + "a716-446655440000", "https://example.com/s/a1b2c3d4e5f6/mcp",
    "https://example.com/mcp/" + "abcdefghijklm" * 2, "https://x9f3k2m8q1z7.example.com/mcp",
])  # fmt: skip
def test_an_address_that_may_be_the_key_is_not_shown(two, url):
    two.lin.claude_json.write_text(json.dumps({"mcpServers": {"s": {"type": "http", "url": url}}}))
    [r] = two.rows().values()
    assert r["command"] is None and url not in json.dumps(r) and "by hand" in r["why"]


def test_notes_of_a_repo_where_only_a_subfolder_was_used(two):
    (two.tmp / "mnt/d/repo/web").mkdir(parents=True)
    (two.tmp / "mnt/d/repo/.git").mkdir()
    two.lin.claude_json.write_text(json.dumps({"projects": {"/mnt/d/repo/web": {}}}))
    two.win.claude_json.write_text(json.dumps({"projects": {"D:/repo": {}}}))
    two.put(two.lin, f"projects/{encode('/mnt/d/repo')}/memory/pay.md", "Stripe\n")
    assert [n for _, n in two.rows()] == ["repo/pay.md"]


def test_the_same_note_name_in_two_projects_is_no_clash(two):
    for p in ("work", "play"):
        (two.tmp / f"mnt/d/{p}/api").mkdir(parents=True)
    two.lin.claude_json.write_text(json.dumps({"projects": {"/mnt/d/work/api": {}, "/mnt/d/play/api": {}}}))
    two.win.claude_json.write_text(json.dumps({"projects": {"D:/work/api": {}, "D:/play/api": {}}}))
    for p in ("work", "play"):
        two.put(two.lin, f"projects/{encode(f'/mnt/d/{p}/api')}/memory/user.md", "x\n")
    rows = sync.build(two.homes, two.db)["rows"]
    assert len(rows) == 2 and all(r["can"] == "copy" and r["flags"] == [] for r in rows)


def test_files_that_hold_keys_are_never_shown(two):
    for h, a, b in ((two.lin, "letmein", "0123456789abcdef" * 2), (two.win, "opensesame", "fedcba9876543210" * 2)):
        two.put(h, "skills/s/SKILL.md", SKILL)
        two.put(h, "skills/s/.env", f"DB_PASS={a}\nDIR=/home/user/{a}\n")
        two.put(h, "skills/s/scripts/run.sh", f"WEATHER_KEY={b}\n")
    [r] = two.rows().values()
    got = sync.compare(two.homes, two.db, r["id"])
    text = json.dumps([r, got])
    assert not [x for x in ("letmein", "opensesame", "0123456789abcdef", "fedcba98") if x in text]
    files = {f["name"]: f for f in got["files"]}
    assert files[".env"]["hidden"] and files[".env"]["diff"] == [] and files["scripts/run.sh"]["hidden"]


def test_only_a_last_empty_line_is_not_called_a_key(two):
    two.put(two.lin, "CLAUDE.md", "a\n")
    two.put(two.win, "CLAUDE.md", "a")
    [r] = two.rows().values()
    [f] = sync.compare(two.homes, two.db, r["id"])["files"]
    assert r["state"] == "different" and f["diff"] == [] and not f["hidden"]


def test_what_git_keeps_is_no_part_of_a_skill(two):
    for n, h in enumerate(two.homes):
        two.put(h, "skills/s/SKILL.md", SKILL)
        two.put(h, "skills/s/.git/logs/HEAD", f"{n}\n")
        two.put(h, "skills/s/node_modules/x/i.js", f"{n}\n")
    assert [r["state"] for r in two.rows().values()] == ["same"]


def test_desktop_chats_that_stay_for_good(two):
    two.settings(two.lin, desktopSessionCleanupPeriodDays=10)
    [f] = two.rows()[("setting", "desktopSessionCleanupPeriodDays")]["flags"]
    assert f["to"] == "windows" and f["effect"] == "retention" and "30 days" in f["text"] and "for good" in f["text"]
    two.settings(two.win, desktopSessionCleanupPeriodDays=0)
    assert [f["to"] for f in two.rows()[("setting", "desktopSessionCleanupPeriodDays")]["flags"]] == ["windows"]
    two.settings(two.win, desktopSessionCleanupPeriodDays=10)
    assert two.rows()[("setting", "desktopSessionCleanupPeriodDays")]["flags"] == []


def test_a_plugin_of_one_project_is_not_the_homes(two):
    two.put(two.lin, "plugins/installed_plugins.json", json.dumps({"plugins": {"a@m": [{"scope": "project", "projectPath": "/home/user/x"}], "b@m": [{"scope": "local"}, {"scope": "user"}]}}))
    two.put(two.win, "plugins/installed_plugins.json", json.dumps({"plugins": {"a@m": [{"scope": "user"}]}}))
    assert {n: r["only"] for (_, n), r in two.rows().items()} == {"a@m": "windows", "b@m": "wsl"}


# --- a stopped Ubuntu, seen from Windows ------------------------------------------------------------


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    wsl.forget_all()
    yield World(tmp_path, monkeypatch)
    wsl.forget_all()


def test_a_stopped_ubuntu_is_never_touched_and_the_last_result_stays(w):
    c = w.client()
    before = c.get("/api/sync", params={"fresh": True}).json()
    mine = next(r for r in before["rows"] if r["name"] == "mine")
    assert not before["stopped"]
    w.stop()
    after = c.get("/api/sync", params={"fresh": True}).json()
    assert after["rows"] == before["rows"] and after["stopped"][0]["name"] == "Ubuntu"
    r = c.get("/api/sync/compare", params={"row": mine["id"]})
    assert r.status_code == 409 and r.json()["code"] == "stopped"
    assert w.touched == []
