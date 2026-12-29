"""Small settings changes from the Inventory: remove a hook, turn a plugin off/on, turn a project's
.mcp.json server off/on for me only. Each is a JSON edit with the same safe save as text edits:
masked diff, backup, confirm, undo (byte-identical).

Measured with Claude Code 2.1.356: a removed UserPromptSubmit hook didn't run; a plugin set
to false in enabledPlugins lost its skill; a server named in disabledMcpjsonServers (settings.local.json)
lost its tool even while also in enabledMcpjsonServers; Claude Code didn't rewrite the files; putting the
files back brought all three back. MCP servers in ~/.claude.json are never written: the page
gets the `claude mcp remove` command to run instead.
"""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wellkept import writes
from wellkept.features import global_edit, inventory, settings_edit
from wellkept.homes import Home
from wellkept.server import create_app

FIX = Path(__file__).resolve().parent / "fixtures" / "cc-2.1.355" / "homes"
SECRET = "sk-" + "ant-api03-" + "SECRET" * 4  # a fake key, built so the leak check never sees one in source


@pytest.fixture
def homes(tmp_path, monkeypatch):
    # Nothing here may reach the real home: HOME and wellkept's folder point into tmp.
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    shutil.copytree(FIX, tmp_path / "homes")
    fs = tmp_path / "fs"
    fs.mkdir()
    w, win = tmp_path / "homes" / "wsl", tmp_path / "homes" / "windows"
    return [
        Home(
            "wsl",
            "Test on WSL",
            w,
            "/home/user",
            False,
            w / ".claude",
            posix_prefix=str(fs),
        ),
        Home(
            "windows",
            "Windows",
            win,
            "C:\\Users\\user",
            True,
            win / ".claude",
            posix_prefix=str(fs),
            drive_prefix=str(fs / "mnt"),
        ),
    ]


@pytest.fixture
def store():
    return writes.ConfirmStore()


def items(homes):
    return inventory.build(homes)["items"]


def find(homes, **kw):
    return next(i for i in items(homes) if all(i.get(k) == v for k, v in kw.items()))


def user_settings(homes, home="wsl"):
    return next(h for h in homes if h.id == home).config_dir / "settings.json"


def do(homes, store, item_id, action):
    p = settings_edit.preview(homes, item_id, action, store)
    return p, global_edit.apply(homes, store, p["confirm_id"])


def undo(homes, store, undo_id):
    global_edit.undo_apply(
        homes, store, global_edit.undo_preview(homes, undo_id, store)["confirm_id"]
    )


def test_remove_a_hook_keeps_everything_else_and_undo_is_byte_identical(homes, store):
    f = user_settings(homes)
    before = f.read_bytes()
    hooks = [i for i in items(homes) if i["kind"] == "hook" and i["home"] == "wsl"]
    assert len(hooks) == 3 and len({h["id"] for h in hooks}) == 3
    target = next(h for h in hooks if h["name"] == "PostToolUse · Bash")
    assert target["actions"] == ["remove-hook"]
    p, r = do(homes, store, target["id"], "remove-hook")
    assert any(ln.startswith("-") for ln in p["diff"])
    after = json.loads(f.read_text())
    old = json.loads(before)
    left = [i for i in items(homes) if i["kind"] == "hook" and i["home"] == "wsl"]
    assert sorted(h["name"] for h in left) == sorted(
        h["name"] for h in hooks if h["id"] != target["id"]
    )
    assert {k: v for k, v in after.items() if k != "hooks"} == {
        k: v for k, v in old.items() if k != "hooks"
    }
    undo(homes, store, r["undo_id"])
    assert f.read_bytes() == before


def test_two_hooks_in_one_group_have_their_own_ids_and_the_right_one_goes(homes, store):
    f = user_settings(homes)
    data = json.loads(f.read_text())
    data["hooks"]["Stop"] = [
        {
            "hooks": [
                {"type": "command", "command": "echo one"},
                {"type": "command", "command": "echo two"},
            ]
        }
    ]
    f.write_text(json.dumps(data, indent=2) + "\n")
    stops = [
        i
        for i in items(homes)
        if i["kind"] == "hook" and i["home"] == "wsl" and i["detail"]["event"] == "Stop"
    ]
    assert len({s["id"] for s in stops}) == 2
    two = next(s for s in stops if s["detail"]["command"] == "echo two")
    do(homes, store, two["id"], "remove-hook")
    assert json.loads(f.read_text())["hooks"]["Stop"] == [
        {"hooks": [{"type": "command", "command": "echo one"}]}
    ]


def test_the_last_hook_of_an_event_takes_its_empty_lists_with_it(homes, store):
    f = user_settings(homes)
    target = find(
        homes,
        home="wsl",
        kind="hook",
        name="PreToolUse · Bash|Edit|Write|MultiEdit|NotebookEdit",
    )
    do(homes, store, target["id"], "remove-hook")
    assert "PreToolUse" not in json.loads(f.read_text()).get("hooks", {})


def test_plugin_off_then_on(homes, store):
    f = user_settings(homes)
    before = f.read_bytes()
    pl = find(
        homes, home="wsl", kind="plugin", name="frontend-design@claude-plugins-official"
    )
    assert pl["actions"] == ["plugin-off"]
    _, r = do(homes, store, pl["id"], "plugin-off")
    assert (
        json.loads(f.read_text())["enabledPlugins"][
            "frontend-design@claude-plugins-official"
        ]
        is False
    )
    pl = find(homes, id=pl["id"])
    assert pl["actions"] == ["plugin-on"]
    undo(homes, store, r["undo_id"])
    assert f.read_bytes() == before
    assert (
        find(homes, kind="plugin", name="n8n@n8n")["actions"] == []
    )  # not in enabledPlugins: nothing to switch


def test_mcp_json_server_off_for_me_creates_settings_local_and_undo_removes_it(
    homes, store
):
    srv = find(homes, home="wsl", kind="mcp", scope="project", name="local-tool")
    root = Path(inventory.locate(homes, srv["id"])).parent
    (root / ".claude").mkdir(exist_ok=True)
    local = root / ".claude" / "settings.local.json"
    assert not local.exists() and srv["actions"] == ["mcp-off"]
    mcp_before = (root / ".mcp.json").read_bytes()
    p, r = do(homes, store, srv["id"], "mcp-off")
    assert p["created"]
    assert json.loads(local.read_text()) == {"disabledMcpjsonServers": ["local-tool"]}
    assert (
        root / ".mcp.json"
    ).read_bytes() == mcp_before  # the shared file is never touched
    srv = find(homes, id=srv["id"])
    assert srv["detail"]["off_for_me"] and srv["actions"] == ["mcp-on"]
    undo(homes, store, r["undo_id"])
    assert not local.exists()


def test_mcp_on_again_removes_only_its_name(homes, store):
    srv = find(homes, home="wsl", kind="mcp", scope="project", name="local-tool")
    root = Path(inventory.locate(homes, srv["id"])).parent
    (root / ".claude").mkdir(exist_ok=True)
    local = root / ".claude" / "settings.local.json"
    local.write_text(
        json.dumps(
            {"disabledMcpjsonServers": ["other", "local-tool"], "env": {"K": SECRET}},
            indent=2,
        )
        + "\n"
    )
    srv = find(homes, id=srv["id"])
    assert srv["actions"] == ["mcp-on"]
    p, _ = do(homes, store, srv["id"], "mcp-on")
    assert json.loads(local.read_text()) == {
        "disabledMcpjsonServers": ["other"],
        "env": {"K": SECRET},
    }
    assert SECRET not in json.dumps(p)  # the diff never shows a secret


def test_diff_masks_env_values_and_tokens_and_has_little_context(homes, store):
    f = user_settings(homes)
    data = json.loads(f.read_text())
    data["env"] = {"API_KEY": SECRET}
    data["apiKeyHelper"] = f"echo {SECRET}"
    f.write_text(json.dumps(data, indent=2) + "\n")
    pl = find(
        homes, home="wsl", kind="plugin", name="frontend-design@claude-plugins-official"
    )
    p = settings_edit.preview(homes, pl["id"], "plugin-off", store)
    assert SECRET not in json.dumps(p)
    assert sum(1 for ln in p["diff"] if ln.startswith(" ")) <= 4


def test_unusual_spacing_is_said_before_saving(homes, store):
    f = user_settings(homes)
    f.write_text(json.dumps(json.loads(f.read_text()), indent=4))
    pl = find(
        homes, home="wsl", kind="plugin", name="frontend-design@claude-plugins-official"
    )
    p = settings_edit.preview(homes, pl["id"], "plugin-off", store)
    assert any("spacing" in w for w in p["warnings"])


def test_refusals(homes, store):
    f = user_settings(homes)
    pl = find(
        homes, home="wsl", kind="plugin", name="frontend-design@claude-plugins-official"
    )
    with pytest.raises(writes.NotFound):
        settings_edit.preview(
            homes, pl["id"], "remove-hook", store
        )  # not an action of this item
    for bad in ("wsl:hook:nope", "/etc/passwd", ""):
        with pytest.raises(writes.NotFound):
            settings_edit.preview(homes, bad, "remove-hook", store)
    p = settings_edit.preview(homes, pl["id"], "plugin-off", store)
    f.write_text(
        f.read_text().replace("{", '{\n  "model": "x",', 1)
    )  # Claude Code wrote meanwhile
    with pytest.raises(writes.WriteRefused) as e:
        global_edit.apply(homes, store, p["confirm_id"])
    assert e.value.code == "changed"
    f.write_text("{ not json")
    with pytest.raises((writes.WriteRefused, writes.NotFound)):
        settings_edit.preview(homes, pl["id"], "plugin-off", store)


def test_claude_json_servers_get_a_command_not_a_write(homes, store):
    veo = find(homes, home="wsl", kind="mcp", scope="user", name="veo")
    assert (
        veo["actions"] == []
        and veo["detail"]["remove_cmd"] == 'claude mcp remove "veo" -s user'
    )
    with pytest.raises(writes.NotFound):
        settings_edit.preview(homes, veo["id"], "mcp-off", store)


def test_the_command_for_a_server_of_one_project(homes):
    """Tried for real: `claude mcp remove` only finds it from that exact folder. When the project has moved,
    a plain `cd` there fails, so the command makes an empty one first."""
    there, gone = "/work/here", "/work/moved away"
    wsl = next(h for h in homes if h.id == "wsl")
    wsl.local(there).mkdir(parents=True)
    f = wsl.claude_json
    data = json.loads(f.read_text())
    data["projects"] |= {p: {"mcpServers": {"canva2": {"type": "http", "url": "https://x.invalid"}}} for p in (there, gone)}
    f.write_text(json.dumps(data))
    a, b = (find(homes, home="wsl", kind="mcp", name="canva2", project=p)["detail"] for p in (there, gone))
    assert a["remove_cmd"] == f'cd "{there}" && claude mcp remove "canva2" -s local' and not a.get("folder_gone")
    assert b["remove_cmd"] == f'mkdir -p "{gone}" && cd "{gone}" && claude mcp remove "canva2" -s local' and b["folder_gone"]
    assert not wsl.local(gone).exists()  # looking makes nothing


def test_a_folder_out_of_reach_is_not_called_gone(homes):
    """A network path of Windows can't be opened from WSL; a drive may not be plugged in."""
    h = next(h for h in homes if h.id == "windows")
    data = json.loads(h.claude_json.read_text())
    far = ["//wsl.localhost/Ubuntu/home/user/x", "E:/usb/x"]
    data["projects"] |= {p: {"mcpServers": {"canva3": {"type": "http", "url": "https://x.invalid"}}} for p in far}
    h.claude_json.write_text(json.dumps(data))
    for p in far:
        d = find(homes, home="windows", kind="mcp", name="canva3", project=p)["detail"]
        assert not d.get("folder_gone") and d["remove_cmd"].startswith("cd ")


def test_the_command_for_a_folder_gone_on_windows():
    i = {"home": "windows", "name": "x", "scope": "local", "project": "C:\\p q", "detail": {"folder_gone": True}}
    assert inventory.remove_command(i) == 'mkdir "C:\\p q" && cd "C:\\p q" && claude mcp remove "x" -s local'


def test_api(homes, tmp_path):
    c = TestClient(
        create_app("tok", 48123, homes=homes, db_path=tmp_path / "i.db"),
        base_url="http://127.0.0.1:48123",
    )
    h = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:48123"}
    pl = find(
        homes, home="wsl", kind="plugin", name="frontend-design@claude-plugins-official"
    )
    body = {"item": pl["id"], "action": "plugin-off"}
    assert (
        c.post(
            "/api/inventory/action/preview", json=body, headers={"Origin": h["Origin"]}
        ).status_code
        == 401
    )
    assert (
        c.post(
            "/api/inventory/action/preview",
            json=body,
            headers={**h, "Origin": "http://evil.example"},
        ).status_code
        == 403
    )
    p = c.post("/api/inventory/action/preview", json=body, headers=h).json()
    assert str(tmp_path) not in json.dumps(p)
    r = c.post(
        "/api/global/apply",
        json={"confirm_id": p["confirm_id"], "acknowledged": []},
        headers=h,
    )
    assert r.status_code == 200
    assert (
        json.loads(user_settings(homes).read_text())["enabledPlugins"][
            "frontend-design@claude-plugins-official"
        ]
        is False
    )
    assert (
        c.post(
            "/api/inventory/action/preview",
            json={"item": "/etc/passwd", "action": "x"},
            headers=h,
        ).status_code
        == 404
    )


def test_undo_preview_is_masked_too(homes, store):
    f = user_settings(homes)
    data = json.loads(f.read_text())
    # The secret right next to the changed line: a plain diff's context would show it.
    data["enabledPlugins"]["zz-key-holder"] = SECRET
    f.write_text(json.dumps(data, indent=2) + "\n")
    pl = find(homes, home="wsl", kind="plugin", name="frontend-design@claude-plugins-official")
    p, r = do(homes, store, pl["id"], "plugin-off")
    assert SECRET not in json.dumps(p)
    u = global_edit.undo_preview(homes, r["undo_id"], store)
    assert u["diff"] and SECRET not in json.dumps(u)


def test_a_file_with_escaped_unicode_keeps_its_style_and_needs_no_warning(homes, store):
    f = user_settings(homes)
    data = json.loads(f.read_text())
    data["statusLine"] = {"type": "command", "command": "echo café · done"}
    f.write_text(json.dumps(data, indent=2) + "\n")  # \u00e9-style, as Python and some tools write
    pl = find(homes, home="wsl", kind="plugin", name="frontend-design@claude-plugins-official")
    p, _ = do(homes, store, pl["id"], "plugin-off")
    assert p["warnings"] == []
    assert "\\u00e9" in f.read_text() and json.loads(f.read_text())["statusLine"]["command"] == "echo café · done"
