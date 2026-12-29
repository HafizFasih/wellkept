"""What wouldn't work on the other system. Every case was run with Claude Code 2.1.358
or is a plain fact about the two systems."""

import pytest

from wellkept.homes import Home
from wellkept.parse import elsewhere

GUARD = {"type": "command", "command": "/bin/sh", "args": ["-c", ". \"$0\"", "/home/user/.claude/hooks/wellkept-secret-files-5e7137.sh"]}


@pytest.fixture
def two(tmp_path):
    lin = Home("wsl", "Ubuntu on WSL", tmp_path / "home/user", "/home/user", False, tmp_path / "home/user/.claude", posix_prefix=str(tmp_path))
    win = Home("windows", "Windows", tmp_path / "mnt/c/Users/Jane Doe", "C:\\Users\\Jane Doe", True, tmp_path / "mnt/c/Users/Jane Doe/.claude", drive_prefix=str(tmp_path / "mnt"))
    for h in (lin, win):
        (h.config_dir / "hooks").mkdir(parents=True)
        for name in ("both.py", "both.sh"):
            (h.config_dir / "hooks" / name).write_text("x\n")
    (lin.config_dir / "hooks/mine.py").write_text("x\n")
    (win.config_dir / "hooks/crlf.sh").write_bytes(b"#!/bin/sh\r\nif true; then\r\n  :\r\nfi\r\n")
    (win.config_dir / "hooks/mine.py").write_text("x\n")
    return lin, win


def cmd(command, **k):
    return {"type": "command", "command": command, **k}


# (hook, effect on Windows)
TO_WINDOWS = [
    (cmd('python3 "$HOME/.claude/hooks/both.py"'), "silent"),  # n1: python3 opens the Store
    (cmd("/usr/bin/python3 ~/.claude/hooks/both.py"), "silent"),
    (cmd('python "$HOME/.claude/hooks/both.py"'), None),  # n2
    (GUARD, "guard"),  # n3
    (cmd('python "/home/user/.claude/hooks/x.py"'), "blocks"),  # n4: Python ends with 2 for a missing file
    (cmd('python "$HOME/.claude/hooks/gone.py"'), "blocks"),
    (cmd("sh /home/user/.claude/hooks/x.sh"), "silent"),  # n5
    (cmd("~/.claude/hooks/both.sh"), None),  # n6
    (cmd("/home/user/.claude/hooks/x.sh"), "silent"),  # n8
    (cmd("bash ~/.claude/hooks/both.sh"), None),  # n9
    (cmd("/bin/sh", args=["-c", "true"]), "silent"),  # n10: without a shell, /bin/sh is no program there
    (cmd("/bin/sh -c true"), None),  # through Git Bash it is
    (cmd("jq -r .x"), None),  # may or may not be there: nothing is claimed
    ({"type": "http", "url": "https://example.com/h"}, None),
    ({"type": "prompt", "prompt": "is /home/user fine?"}, None),
]
# (hook, effect on WSL)
TO_WSL = [
    (cmd(r'powershell.exe -NoProfile -File "C:\Users\Jane Doe\guard.ps1"'), None),  # w1
    (cmd("powershell.exe", args=["-File", r"C:\x\guard.ps1"]), None),  # w2
    (cmd(r'& "$env:USERPROFILE\.claude\hooks\guard.ps1"', shell="powershell"), "silent"),  # w3
    (cmd(r'python "%USERPROFILE%\.claude\hooks\both.py"'), "silent"),  # w4: no program python
    (cmd(r'python3 "C:\Users\x\.claude\hooks\guard.py"'), "blocks"),  # w5
    (cmd(r'python3 "%USERPROFILE%\.claude\hooks\both.py"'), "blocks"),
    (cmd("bash ~/.claude/hooks/crlf.sh"), "blocks"),  # w6
    (cmd("~/.claude/hooks/crlf.sh"), "silent"),  # w7
    (cmd("sh ~/.claude/hooks/crlf.sh"), "blocks"),  # w9
    (cmd(r'cmd /c "C:\Users\x\guard.cmd"'), "silent"),  # w11
    (cmd(r'"C:\Python313\python.exe" x.py'), "silent"),
    (cmd("python3 ~/.claude/hooks/both.py"), None),
    (cmd("~/.claude/hooks/both.sh"), None),  # w12
]


@pytest.mark.parametrize("hook, effect", TO_WINDOWS)
def test_a_linux_hook_on_windows(two, hook, effect):
    lin, win = two
    got = elsewhere.hook(hook, "PreToolUse", lin, win)
    assert (got and got["effect"]) == effect, got


@pytest.mark.parametrize("hook, effect", TO_WSL)
def test_a_windows_hook_on_wsl(two, hook, effect):
    lin, win = two
    got = elsewhere.hook(hook, "PreToolUse", win, lin)
    assert (got and got["effect"]) == effect, got


def test_only_a_hook_that_can_stop_something_is_said_to_block_or_protect(two):
    lin, win = two
    say = lambda command, event: elsewhere.hook(cmd(command), event, lin, win)["text"]
    assert "protect nothing" in say("python3 x.py", "PreToolUse") and "without an error" in say("python3 x.py", "PreToolUse")
    assert "protect" not in say("python3 x.py", "PostToolUse")
    assert "block every" in say("python /home/user/x.py", "PreToolUse")
    assert "block" not in say("python /home/user/x.py", "PostToolUse")


def test_a_key_in_a_hook_is_never_shown(two):
    lin, win = two
    got = elsewhere.hook(cmd("/home/user/run --token=" + "sk-ant-" + "api03-abcdefgh12345678"), "PreToolUse", lin, win)
    assert "sk-ant" not in got["text"]


@pytest.mark.parametrize("server, to_windows, works", [
    ({"type": "http", "url": "https://example.com/mcp"}, True, True),
    ({"command": "node", "args": ["C:\\x\\srv.js"]}, True, True),
    ({"command": "npx", "args": ["-y", "some-server"]}, True, True),  # a .cmd, which Claude Code starts itself
    ({"command": "/mnt/c/Users/x/.venv/bin/python", "args": ["s.py"]}, True, False),
    ({"command": "node", "args": ["/home/user/srv.js"]}, True, False),
    ({"command": "python3", "args": ["-m", "srv"]}, True, False),
    ({"command": "cmd", "args": ["/c", "npx", "srv"]}, False, False),
    ({"command": "cmd.exe", "args": ["/c", "node", "C:\\x\\srv.js"]}, False, True),
    ({"command": "D:\\nodejs\\node.exe", "args": ["C:\\x\\srv.js"]}, False, False),
    ({"command": "/mnt/d/nodejs/node.exe", "args": ["C:\\x\\srv.js"]}, False, True),
    ({"command": "node", "args": ["C:\\x\\srv.js"]}, False, False),
    ({"command": "npx", "args": ["-y", "some-server"]}, False, True),
])  # fmt: skip
def test_mcp_servers(two, server, to_windows, works):
    lin, win = two
    got = elsewhere.server(server, win if to_windows else lin)
    assert (got is None) == works, got


def flags(text, two, to="windows", **k):
    lin, win = two
    return " | ".join(elsewhere.text(text, *((lin, win) if to == "windows" else (win, lin)), **k))


def test_text_names_what_is_not_there(two):
    lin, win = two
    (lin.config_dir / "library").mkdir()
    (lin.config_dir / "library/INDEX.md").write_text("x")
    assert "/home/user/notes.md" in flags("See /home/user/notes.md for more", two)
    assert "/mnt/d/work" in flags("cd /mnt/d/work", two)
    assert "~/.claude/library/INDEX.md" in flags("check `~/.claude/library/INDEX.md`.", two)
    assert "Uses python3, which on Windows usually only opens" in flags("Run: `python3 scripts/verify.py`", two)
    assert "C:\\Users\\x" in flags("open C:\\Users\\x\\a.txt", two, "wsl")
    assert "PowerShell" in flags("run powershell -File x", two, "wsl")


@pytest.mark.parametrize("fine", [
    "#!/usr/bin/env python3\nprint(1)",
    "see https://example.com/home/user/x and a/home/user/x",
    "either/or, and/or, /compact, /mnt",
    "~/.claude/skills/ and ~/.claude/CLAUDE.md and ~/.claude/never-made",  # their own rows, or nowhere
    "use uv and pytest with python 3",
])  # fmt: skip
def test_text_without_a_false_alarm(two, fine):
    assert flags(fine, two) == ""
    assert flags("time 12:30, ratio a:b, https://x.y/z, note: \\n", two, "wsl") == ""


def test_hooks_in_a_header_are_named(two):
    assert "hooks" in flags("---\nname: x\nhooks:\n  PreToolUse: []\n---\nhi", two)


@pytest.mark.parametrize("name, bad", [("a:b.md", True), ("q?.md", True), ("CON.md", True), ("dot.", True), ("space ", True), ("ok-1.md", False), ("Contents.md", False), ("sub/x.md", False), ("sub/aux", True)])
def test_names_windows_cannot_have(name, bad):
    assert elsewhere.bad_name(name) is bad


SETTINGS = [
    ("theme", "dark", "copy"),
    ("cleanupPeriodDays", 365, "copy"),
    ("deniedMcpServers", [{"serverName": "x"}], "copy"),
    ("modelSettings", {"claude-opus-5-5": {"autoCompactWindow": 400000}}, "copy"),
    ("permissions.deny", ["Read(**/.env)"], "copy"),
    ("permissions.ask", ["Bash(git push *)"], "copy"),
    ("permissions.allow", ["Read(//home/user/x/**)"], "look"),
    ("permissions.additionalDirectories", ["/home/user/x"], "look"),
    ("deniedMcpServers", [{"serverCommand": ["/home/user/x"]}], "look"),
    ("autoMode", {"environment": ["repo at /home/user/x"]}, "look"),
    ("statusLine", {"type": "command", "command": "x"}, "look"),
    ("extraKnownMarketplaces", {}, "look"),
    ("enabledPlugins", {"a@b": True}, "look"),
    ("defaultShell", "powershell", "look"),
    ("skipDangerousModePermissionPrompt", True, "look"),
    ("madeUpSetting", True, "look"),
    ("env", {"TOKEN": "x"}, "never"),
    ("apiKeyHelper", "/bin/x", "never"),
    ("awsAuthRefresh", "x", "never"),
    ("otelHeadersHelper", "x", "never"),
    ("pluginConfigs", {}, "never"),
    ("sshConfigs", [], "never"),
]  # fmt: skip


@pytest.mark.parametrize("key, value, can", SETTINGS)
def test_which_settings_can_be_copied(two, key, value, can):
    got, why = elsewhere.setting(key, value)
    assert got == can and (why is None) == (can == "copy"), why


# --- after /code-review ---------------------------------------------------------------------------


@pytest.mark.parametrize("command", [
    "python3 ~/.claude/hooks/both.py || python ~/.claude/hooks/both.py",
    "python ~/.claude/hooks/gone.py || true",
    "python ~/.claude/hooks/gone.py; exit 0",
    "python3 x.py&&true",
    "python ~/.claude/hooks/gone.py\nexit 0",
])  # fmt: skip
def test_a_hook_of_several_commands_is_not_judged(two, command):
    assert elsewhere.hook(cmd(command), "PreToolUse", *two) is None


def test_a_redirect_is_still_one_command(two):
    assert elsewhere.hook(cmd("python3 x.py 2>&1 >/dev/null"), "PreToolUse", *two)["effect"] == "silent"


def test_the_script_that_runs_there_is_the_one_there(two):
    lin, win = two
    (lin.config_dir / "hooks/crlf.sh").write_bytes(b"#!/bin/sh\ntrue\n")
    assert elsewhere.hook(cmd("bash ~/.claude/hooks/crlf.sh"), "PreToolUse", win, lin, True) is None


@pytest.mark.parametrize("fine", ["Run `powershell.exe -NoProfile -File x.ps1`", "Not for PowerShell users.", "cmd.exe /c dir", 'powershell.exe -Command "$env:USERNAME"'])
def test_powershell_that_works_or_is_only_mentioned(two, fine):
    assert flags(fine, two, "wsl") == ""


def test_powershell_that_is_used(two):
    for used in ("`cmd /c dir`", "$env:USERPROFILE", "```powershell\nGet-Item x\n```", "powershell -c x"):
        assert "PowerShell" in flags(used, two, "wsl"), used


@pytest.mark.parametrize("mode, can", [("bypassPermissions", "look"), ("acceptEdits", "look"), ("auto", "look"), ("dontAsk", "look"), ("plan", "copy"), ("default", "copy")])
def test_a_mode_that_asks_less_is_not_copied(mode, can):
    assert elsewhere.setting("permissions.defaultMode", mode)[0] == can
