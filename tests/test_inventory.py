"""The Inventory on sanitised fixtures (tests/fixtures/cc-2.1.355): both homes, read-only."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wellkept.features import inventory
from wellkept.homes import Home
from wellkept.parse import common
from wellkept.server import create_app

FIX = Path(__file__).resolve().parent / "fixtures" / "cc-2.1.355" / "homes"


@pytest.fixture
def homes(tmp_path):
    """Copies of both fixture homes. '/' and the drives point at an empty folder, so
    no test can ever read the real machine's files."""
    shutil.copytree(FIX, tmp_path / "homes")
    fs = tmp_path / "fs"
    fs.mkdir()
    wsl_root, win_root = tmp_path / "homes" / "wsl", tmp_path / "homes" / "windows"
    return [
        Home(
            "wsl",
            "WSL · Test",
            wsl_root,
            "/home/user",
            False,
            wsl_root / ".claude",
            posix_prefix=str(fs),
        ),
        Home(
            "windows",
            "Windows",
            win_root,
            "C:\\Users\\user",
            True,
            win_root / ".claude",
            posix_prefix=str(fs),
            drive_prefix=str(fs / "mnt"),
        ),
    ]


def pick(inv, home, kind, **kw):
    return [
        i
        for i in inv["items"]
        if i["home"] == home
        and i["kind"] == kind
        and all(i.get(k) == v or i["detail"].get(k) == v for k, v in kw.items())
    ]


def names(items):
    return sorted(i["name"] for i in items)


def badges(inv, home=None):
    return sorted(
        b["text"]
        for i in inv["items"]
        if home in (None, i["home"])
        for b in i["badges"]
    )


# --- both homes, labelled -----------------------------------------------------


def test_both_homes_are_listed_and_every_item_is_labelled(homes):
    inv = inventory.build(homes)
    assert [h["id"] for h in inv["homes"]] == ["wsl", "windows"]
    assert all(i["home"] in ("wsl", "windows") and i["scope"] for i in inv["items"])
    assert (
        inv["homes"][0]["config_dir"] == "~/.claude"
        and not inv["homes"][0]["custom_config_dir"]
    )


def test_missing_home_is_reported_not_crashed(tmp_path):
    h = Home(
        "wsl",
        "WSL",
        tmp_path / "nobody",
        "/home/nobody",  # leak-check: allow
        False,
        tmp_path / "nobody" / ".claude",
    )
    inv = inventory.build([h])
    assert inv["homes"][0]["exists"] is False and inv["items"] == []


# --- each section ---------------------------------------------------------------


def test_skills_user_synced_and_plugin(homes):
    inv = inventory.build(homes)
    assert names(pick(inv, "wsl", "skill", scope="user")) == [
        "building-nextjs-apps",
        "claude-code-coach",
        "retro",
        "scaffolding-openai-agents",
        "systematic-debugging",
    ]
    synced = pick(inv, "wsl", "skill", scope="claude.ai")
    assert names(synced) == ["android-widget-builder"]
    assert (
        "00000000" not in synced[0]["source"] and "…" in synced[0]["source"]
    )  # account-id folder hidden
    assert len(pick(inv, "wsl", "skill", scope="plugin", plugin="n8n@n8n")) == 6
    assert names(pick(inv, "windows", "skill")) == ["frontend-design"]


def test_hooks_with_commands_and_missing_script_badge(homes):
    inv = inventory.build(homes)
    wsl = pick(inv, "wsl", "hook")
    assert names(wsl) == [
        "PostToolUse · Bash",
        "PostToolUse · Edit|Write|MultiEdit",
        "PreToolUse · Bash|Edit|Write|MultiEdit|NotebookEdit",
    ]
    assert all(
        not i["badges"] for i in wsl
    )  # $HOME/.claude/hooks/*.py exist in the fixture
    win = pick(inv, "windows", "hook")
    assert win[0]["badges"][0]["text"].startswith("script not found:")


def test_mcp_servers_all_origins_and_secrets_hidden(homes):
    inv = inventory.build(homes)
    mcp = pick(inv, "wsl", "mcp")
    by = {(i["scope"], i["name"]): i for i in mcp}
    assert set(by) == {
        ("user", "veo"),
        ("user", "tea-tools"),
        ("local", "canva"),
        ("local", "n8n-mcp"),
        ("plugin", "n8n-mcp"),
        ("project", "local-tool"),
    }
    assert (
        by[("user", "tea-tools")]["detail"]["url"]
        == "https://tools.example.com"
    )  # origin only
    assert by[("local", "n8n-mcp")]["detail"]["env_names"] == [
        "N8N_API_KEY",
        "N8N_API_URL",
        "WEBHOOK_SECURITY_MODE",
    ]
    assert not by[("plugin", "n8n-mcp")][
        "badges"
    ]  # ${CLAUDE_PLUGIN_ROOT}/scripts/run-mcp.sh exists
    assert by[("project", "local-tool")]["badges"][0]["text"].startswith(
        "command not found"
    )


def test_plugin_cards_say_what_they_add_with_honest_network_hint(homes):
    inv = inventory.build(homes)
    cards = {i["name"]: i for i in pick(inv, "wsl", "plugin")}
    n8n, fd = (
        cards["n8n@n8n"]["detail"],
        cards["frontend-design@claude-plugins-official"]["detail"],
    )
    assert len(n8n["adds"]["skills"]) == 6 and n8n["adds"]["mcp"] == ["n8n-mcp"]
    assert (
        n8n["network"]["summary"].startswith("network calls found in")
        and "scripts/run-mcp.sh" in n8n["network"]["files"]
    )
    assert (
        fd["network"]["summary"] == "none found by a simple scan"
        and fd["enabled"] is True
    )
    text = json.dumps(inv).lower()
    assert '"safe"' not in text and "trusted" not in text  # never claim safety


def test_enabled_but_not_installed_plugin_badge(homes):
    inv = inventory.build(homes)
    ghost = pick(inv, "windows", "plugin")
    assert [
        b["text"] for i in ghost if i["name"] == "ghost@nowhere" for b in i["badges"]
    ] == ["enabled in settings but not installed"]


def test_instructions_layers_and_missing_import(homes):
    inv = inventory.build(homes)
    ins = pick(inv, "wsl", "instructions")
    assert sorted((i["scope"], i["name"]) for i in ins) == [
        ("project", "AGENTS.md"),
        ("project", "CLAUDE.md"),
        ("user", "CLAUDE.md"),
    ]
    proj = [i for i in ins if i["scope"] == "project" and i["name"] == "CLAUDE.md"][0]
    assert [b["text"] for b in proj["badges"]] == [
        "@import not found: docs/missing.md"
    ]  # @AGENTS.md exists


def test_broken_json_badge(homes):
    inv = inventory.build(homes)
    broken = [i for i in pick(inv, "wsl", "settings", scope="project") if i["badges"]]
    assert broken and broken[0]["badges"][0]["text"].startswith("Whole file is off: broken JSON")


def test_memory_folders_named_by_project(homes):
    inv = inventory.build(homes)
    mem = {i["name"]: i for i in pick(inv, "wsl", "memory")}
    assert set(mem) == {"/home/user/projects/wellkept", "/mnt/d/projects/shop", "-home-user-projects-big"}
    assert mem["/home/user/projects/wellkept"]["detail"] == {"files": 2, "has_index": True, "index_lines": 2}


def test_empty_memory_folders_are_counted_not_listed(homes):
    base = homes[0].config_dir / "projects"
    before = len(pick(inventory.build(homes), "wsl", "memory"))
    (base / "-home-user-guard-test" / "memory").mkdir(parents=True)
    only_index = base / "-home-user-odd" / "memory"
    only_index.mkdir(parents=True)
    (only_index / "MEMORY.md").write_text("Prices are in euros.\n")  # Claude reads this one, so it is shown
    inv = inventory.build(homes)
    assert next(h for h in inv["homes"] if h["id"] == "wsl")["empty_memory"] == 1
    got = {i["name"]: i["detail"]["files"] for i in pick(inv, "wsl", "memory")}
    assert len(got) == before + 1 and got["-home-user-odd"] == 0


def chat(folder, *lines):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "s1.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines) + '{"cwd": "/ho')


def test_a_memory_folder_has_the_path_its_chat_recorded(homes):
    from wellkept.features import memory_manager

    base = homes[0].config_dir / "projects"
    for name, cwd in (("-home-user-old-shop", "/home/user/old.shop"), ("-home-user-blog", "/home/user/elsewhere")):
        chat(base / name, {"type": "mode"}, {"cwd": 5}, {"cwd": "/tmp"}, {"cwd": cwd})
        (base / name / "memory").mkdir()
        (base / name / "memory" / "a.md").write_text("Hi\n")
    mem = {i["name"]: i["project"] for i in pick(inventory.build(homes), "wsl", "memory")}
    assert mem["/home/user/old.shop"] == "/home/user/old.shop"  # the name alone can't tell . from -
    assert mem["-home-user-blog"] is None  # a chat that went on in another folder says nothing about this one
    shown = {f["project"]: f["known_project"] for f in memory_manager.build(homes)["folders"]}
    assert shown["/home/user/old.shop"] is False  # only a name: what wellkept may write there stays the same


def test_a_memory_folder_shows_its_index_and_never_edits_it(homes):
    from wellkept import writes

    mem = homes[0].config_dir / "projects" / "-home-user-projects-wellkept" / "memory"
    (mem / "MEMORY.md").write_text("- [Shop](shop.md)\nhttps://ana:geheim@example.com\n")
    i = next(i for i in pick(inventory.build(homes), "wsl", "memory") if i["name"].endswith("/wellkept"))
    assert i["can_read"] and not i["can_edit"] and not i["can_delete"] and i["actions"] == []
    text, _ = inventory.read_item(homes, i["id"])
    assert text.startswith("- [Shop](shop.md)")
    with pytest.raises(writes.WriteRefused):  # notes have one place where they are changed
        inventory.editable(homes, i["id"])
    # A link could lead anywhere, also to the login file.
    (mem / "MEMORY.md").unlink()
    (mem / "MEMORY.md").symlink_to(homes[0].config_dir / "CLAUDE.md")
    i = next(i for i in pick(inventory.build(homes), "wsl", "memory") if i["name"].endswith("/wellkept"))
    assert not i["can_read"] and inventory.read_item(homes, i["id"]) is None


def test_badge_scope_guard_only_broken_json_and_missing_refs(homes):
    allowed = (
        "Whole file is off: broken JSON",
        "script not found",
        "command not found",
        "@import not found",
        "enabled in settings but not installed",
        "install folder missing",
        "SKILL.md missing",
        "plugin.json",
    )
    assert all(b.startswith(allowed) for b in badges(inventory.build(homes)))


# --- privacy (rules 3 and 10) ------------------------------------------------------


def test_claude_json_secrets_never_leave(homes):
    cj = homes[0].root / ".claude.json"
    d = json.loads(cj.read_text())
    d["oauthAccount"] = {"emailAddress": "NEVER-SHOW-ACCOUNT"}
    d["userID"] = "NEVER-SHOW-USERID"
    d["mcpServers"]["veo"]["env"] = {"VEO_KEY": "NEVER-SHOW-ENV-VALUE"}
    d["mcpServers"]["tea-tools"]["url"] = (
        "https://tools.example.com/mcp?token=NEVER-SHOW-URL-TOKEN"
    )
    d["mcpServers"]["tea-tools"]["headers"] = {
        "Authorization": "Bearer NEVER-SHOW-HEADER"  # leak-check: allow
    }
    cj.write_text(json.dumps(d))
    text = json.dumps(inventory.build(homes))
    assert "NEVER-SHOW" not in text
    assert "VEO_KEY" in text and "Authorization" in text  # names are fine


def test_credentials_file_is_never_opened(homes, monkeypatch):
    for h in homes:
        (h.config_dir / ".credentials.json").write_text(
            '{"claudeAiOauth": {"accessToken": "NEVER"}}'
        )
    opened = []
    real_open = Path.open

    def spy(self, *a, **k):
        opened.append(self.name)
        return real_open(self, *a, **k)

    monkeypatch.setattr(Path, "open", spy)
    text = json.dumps(inventory.build(homes))
    assert ".credentials.json" not in opened and "NEVER" not in text


def test_hook_commands_are_redacted(homes):
    s = homes[0].config_dir / "settings.json"
    d = json.loads(s.read_text())
    d["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = (
        "curl -H 'Authorization: Bearer abcdefghijklmnop1234' https://x"  # leak-check: allow
    )
    s.write_text(json.dumps(d))
    assert "abcdefghijklmnop1234" not in json.dumps(inventory.build(homes))


# --- API ------------------------------------------------------------------------------


def test_inventory_api_needs_token_and_returns_items(homes):
    c = TestClient(
        create_app("tok", 48123, homes=homes), base_url="http://127.0.0.1:48123"
    )
    assert c.get("/api/inventory").status_code == 401
    r = c.get("/api/inventory", headers={"X-Wellkept-Token": "tok"})
    assert r.status_code == 200 and r.json()["summary"]["wsl"]["counts"]["skill"] > 0


# --- regressions found on the real setup -------------------------------------------

def test_imports_inside_code_or_paths_are_not_imports(homes):
    md = homes[0].root / "projects" / "wellkept" / "AGENTS.md"
    md.write_text("See `node_modules/@scope/pkg/docs/x.md`.\nemail me@example.com\n```\n@in/block.md\n```\nreal: @AGENTS.md\n")
    ins = [i for i in pick(inventory.build(homes), "wsl", "instructions", scope="project") if i["name"] == "AGENTS.md"][0]
    assert ins["detail"]["imports"] == ["AGENTS.md"] and not ins["badges"]


def test_project_that_is_a_home_folder_is_not_scanned_as_a_project(homes):
    # A project opened in the Windows home folder: its .claude/ is the user config, not a project's.
    cj = homes[0].root / ".claude.json"
    d = json.loads(cj.read_text())
    d["projects"]["/home/user"] = {"mcpServers": {}}
    cj.write_text(json.dumps(d))
    inv = inventory.build(homes)
    assert not pick(inv, "wsl", "skill", scope="project")
    assert len(pick(inv, "wsl", "settings", scope="project")) == 1  # only the synthetic broken one


def test_show_item_in_folder_by_id_only(homes, tmp_path, monkeypatch):
    # The page names an item by id; the server finds its real file. Real paths never reach the page.
    from wellkept import reveal

    opened = []
    monkeypatch.setattr(reveal, "launch", lambda path: opened.append(path) or "test")
    c = TestClient(create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    inv = c.get("/api/inventory", headers=h)
    assert "_path" not in inv.text and str(tmp_path) not in inv.text
    skill = next(i for i in inv.json()["items"] if i["kind"] == "skill" and i["home"] == "wsl")
    assert c.post("/api/inventory/reveal", json={"item": skill["id"]}, headers={"Origin": h["Origin"]}).status_code == 401
    assert c.post("/api/inventory/reveal", json={"item": skill["id"]}, headers={**h, "Origin": "http://evil.example"}).status_code == 403
    r = c.post("/api/inventory/reveal", json={"item": skill["id"]}, headers=h)
    assert r.status_code == 200 and str(tmp_path) not in r.text
    assert len(opened) == 1 and opened[0].exists() and str(opened[0]).startswith(str(tmp_path / "homes"))
    for bad in ("wsl:skill:nope", "/etc/passwd", ""):
        assert c.post("/api/inventory/reveal", json={"item": bad}, headers=h).status_code == 404
    assert len(opened) == 1


def test_items_say_whether_they_have_a_file_to_show(homes, tmp_path, monkeypatch):
    # The page offers "Show in folder" only when the server says the item has its own file.
    # MCP servers kept inside ~/.claude.json don't (that file holds many other things).
    from wellkept import reveal

    monkeypatch.setattr(reveal, "launch", lambda path: "test")
    c = TestClient(create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:48123")
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    items = c.get("/api/inventory", headers=h).json()["items"]
    assert all(isinstance(i["can_reveal"], bool) for i in items)
    assert any(i["can_reveal"] for i in items) and any(not i["can_reveal"] for i in items)
    for i in items:
        r = c.post("/api/inventory/reveal", json={"item": i["id"]}, headers=h)
        assert r.status_code == (200 if i["can_reveal"] else 404), (i["kind"], i["name"])


def _client(homes, tmp_path):
    c = TestClient(create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:48123")
    return c, {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}


def test_item_text_for_instruction_like_files_only(homes, tmp_path):
    # The item page shows the whole SKILL.md / agent / command / CLAUDE.md, or a memory folder's
    # MEMORY.md, named by id only. Settings, hooks, plugins and MCP servers are refused (they can hold keys).
    c, h = _client(homes, tmp_path)
    items = c.get("/api/inventory", headers=h).json()["items"]
    shown = {"skill", "agent", "command", "instructions", "memory"}
    seen = set()
    for i in items:
        r = c.post("/api/inventory/text", json={"item": i["id"]}, headers=h)
        if i["kind"] in shown and i["can_read"]:
            assert r.status_code == 200, (i["kind"], i["name"])
            assert isinstance(r.json()["text"], str) and r.json()["text"]
            seen.add(i["kind"])
        else:
            assert r.status_code == 404, (i["kind"], i["name"])
            assert not i["can_read"]
    assert {"skill", "instructions", "memory"} <= seen
    assert c.post("/api/inventory/text", json={"item": "wsl:skill:nope"}, headers=h).status_code == 404
    assert c.post("/api/inventory/text", json={"item": "/etc/passwd"}, headers=h).status_code == 404


def test_item_text_refuses_big_or_non_utf8_files(homes, tmp_path):
    c, h = _client(homes, tmp_path)
    items = c.get("/api/inventory", headers=h).json()["items"]
    skill = next(i for i in items if i["kind"] == "skill" and i["can_read"])
    path = inventory.locate(homes, skill["id"])
    path.write_bytes(b"---\nname: x\n---\n\xff\xfe bad bytes")
    assert c.post("/api/inventory/text", json={"item": skill["id"]}, headers=h).status_code == 404
    path.write_text("x" * 300_000)
    assert c.post("/api/inventory/text", json={"item": skill["id"]}, headers=h).status_code == 404


def test_frontmatter_unescapes_quotes_and_keeps_long_descriptions():
    from wellkept.parse.common import frontmatter

    fm = frontmatter('---\ndescription: "Say \\"your own browser\\" and C:\\\\x"\nname: \'it\'\'s\'\n---\n')
    assert fm["description"] == 'Say "your own browser" and C:\\x'
    assert fm["name"] == "it's"


def test_a_settings_file_with_a_bom_is_not_broken(tmp_path):
    """Windows editors add a BOM; Claude Code reads such settings files normally (measured)."""
    from wellkept.homes import Home

    cfg = tmp_path / ".claude"
    cfg.mkdir()
    hook = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo hi"}]}]}}
    (cfg / "settings.json").write_text(json.dumps(hook), encoding="utf-8-sig")
    items = inventory.build([Home("windows", "Windows", tmp_path, "C:\\Users\\user", True, cfg)])["items"]
    (s,) = [i for i in items if i["kind"] == "settings"]
    assert s["badges"] == [] and s["detail"]["keys"] == ["hooks"]
    assert [i["name"] for i in items if i["kind"] == "hook"] == ["Stop · *"]


# --- a path the system refuses to check (Windows can't follow a Linux link on C:, error 1920) ---


@pytest.fixture
def refuse(monkeypatch):
    """Every look at a path with this name fails, the way Windows answers for a Linux link."""
    refused = set()
    real = Path.stat

    def stat(self, **kw):
        if self.name in refused:
            raise OSError(22, "The file cannot be accessed by the system", str(self))
        return real(self, **kw)

    monkeypatch.setattr(Path, "stat", stat)
    for check in ("exists", "is_file", "is_dir"):  # newer Pythons don't go through stat() for these
        def look(self, _old=getattr(Path, check), **kw):
            if self.name in refused:
                raise OSError(22, "The file cannot be accessed by the system", str(self))
            return _old(self, **kw)

        monkeypatch.setattr(Path, check, look)
    return refused.add


def test_mcp_command_that_cant_be_checked_is_not_called_missing(homes, refuse):
    path = homes[0].claude_json
    data = json.loads(path.read_text())
    data["mcpServers"] = {"linked": {"command": "/mnt/c/tool/bin/linked-python"}, "gone": {"command": "/nowhere/gone"}}
    path.write_text(json.dumps(data))
    refuse("linked-python")
    inv = inventory.build(homes)
    assert pick(inv, "wsl", "mcp", name="linked", scope="user")[0]["badges"] == []
    assert pick(inv, "wsl", "mcp", name="gone", scope="user")[0]["badges"][0]["text"] == "command not found: /nowhere/gone"


def test_hook_script_that_cant_be_checked_is_not_called_missing(homes, refuse):
    before = badges(inventory.build(homes), "windows")
    script = next(b for b in before if b.startswith("script not found:"))
    refuse(script.replace("\\", "/").rsplit("/", 1)[-1])
    assert script not in badges(inventory.build(homes), "windows")


def test_import_that_cant_be_checked_is_not_called_missing(homes, refuse):
    refuse("missing.md")
    assert not [b for b in badges(inventory.build(homes)) if b.startswith("@import")]


def test_project_folder_that_cant_be_checked_doesnt_hide_the_rest(homes, refuse):
    before = inventory.build(homes)
    refuse("wellkept")  # the project's own folder
    inv = inventory.build(homes)
    assert inv["homes"][0]["gone"] == before["homes"][0]["gone"]  # can't be checked, so not called gone
    assert names(pick(inv, "wsl", "skill", scope="user")) == names(pick(before, "wsl", "skill", scope="user"))


def test_one_folder_written_with_both_drive_letters_is_one_project(tmp_path):
    """Claude Code recorded C:/Users/user/x and c:/Users/user/x for the same folder."""
    import json as j

    from wellkept.parse.claude_json import read_mcp

    f = tmp_path / ".claude.json"
    f.write_text(j.dumps({"projects": {
        "c:/Users/user/x": {"mcpServers": {"a": {"command": "low"}, "b": {"command": "b"}}},
        "C:/Users/user/x": {"mcpServers": {"a": {"command": "up"}}},
        "d:/only-small": {},
        "/home/user/c": {}, "/home/user/C": {},  # Linux: two folders
    }}))
    got = read_mcp(f)[1]
    assert set(got) == {"C:/Users/user/x", "d:/only-small", "/home/user/c", "/home/user/C"}
    assert got["C:/Users/user/x"] == {"a": {"command": "up"}, "b": {"command": "b"}}


def test_a_folder_name_with_a_small_drive_letter_finds_its_project():
    from wellkept.parse.memory import encode, project_of

    names = {encode("C:/Users/user/x"): "C:/Users/user/x", encode("/home/user/x"): "/home/user/x"}
    assert project_of(names, "C--Users-user-x") == project_of(names, "c--Users-user-x") == "C:/Users/user/x"
    assert project_of({encode("d:/x"): "d:/x"}, "D--x") == "d:/x"
    assert project_of(names, "-home-user-x") == "/home/user/x"
    assert project_of(names, "-Home-user-x") is None


def test_from_windows_a_file_behind_a_linux_link_is_not_called_missing(tmp_path, monkeypatch):
    """On Windows, /bin (a link to usr/bin) can't be followed, so a WSL guard's /bin/sh looked missing."""
    (tmp_path / "bin").symlink_to("not-from-here")
    (tmp_path / "real").mkdir()
    assert common.missing(tmp_path / "bin" / "sh")  # on the same system a dead link is a missing file
    monkeypatch.setattr(common.wsl, "distro_of", lambda p: "Ubuntu")
    monkeypatch.setattr(common.wsl, "check", lambda p: None)
    assert not common.missing(tmp_path / "bin" / "sh")
    assert common.missing(tmp_path / "real" / "sh")


def test_project_folders_that_are_gone_are_listed_with_what_is_left(homes):
    """Asked for by the owner: "53 projects are no longer on disk" was a number nobody could look into."""
    h = next(x for x in homes if x.id == "windows")
    h.local("D:\\there").mkdir(parents=True)
    h.local("D:\\a-b").mkdir()
    mcp = {"mcpServers": {"x": {"command": "npx"}}}
    known = {"D:/there": {}, "D:/old/shop": mcp, "d:/old/shop": {}, "D:/empty": {}, "D:/a-b": {}, "D:/a/b": {}}
    known |= {"//wsl.localhost/Ubuntu/home/user/x": {}, "E:/usb/x": {}}  # can't be looked at from here; a drive that isn't plugged in
    h.claude_json.write_text(json.dumps({"projects": known, "oauthAccount": {"emailAddress": "never-read"}}))
    for name, files in {"d--old-shop": ["1.jsonl", "2.jsonl", "memory/pay.md", "memory/MEMORY.md"], "D--a-b": ["3.jsonl"]}.items():
        for f in files:
            p = h.config_dir / "projects" / name / f
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("{}\n")
    [_, info] = inventory.build(homes)["homes"]
    assert info["gone"] == [
        {"project": "D:/a/b", "chats": 0, "notes": 0, "servers": 0},  # that folder's chats are D:/a-b's, which is there
        {"project": "D:/empty", "chats": 0, "notes": 0, "servers": 0},
        {"project": "D:/old/shop", "chats": 2, "notes": 1, "servers": 1},  # once, however the drive is written
    ]
