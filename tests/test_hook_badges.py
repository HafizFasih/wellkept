"""Badges for hooks: read, never run."""

import json

import pytest

from wellkept.features import hook_log
from wellkept.homes import Home
from wellkept.parse import settings
from wellkept.parse.settings import costly


@pytest.mark.parametrize("cmd, word", [
    ("npx prettier --write .", "npx"),
    ("cd app && npx eslint", "npx"),
    ("CI=1 timeout 5 npx.cmd eslint", "npx"),
    ("bash -c 'npx eslint'", "npx"),
    ("curl -s https://example.com/hook", "example.com"),
    ("x=$(curl https://a.example.com/x) && echo $x", "a.example.com"),
    ("cat | wget -q -O - http://example.com", "example.com"),
    ("/usr/bin/curl https://user:pw@example.com:8443/x", "example.com"),
    ('powershell -c "Invoke-WebRequest https://example.com"', "example.com"),
])  # fmt: skip
def test_npx_and_calls_to_another_machine_are_named(cmd, word):
    assert word in costly({"type": "command", "command": cmd})
    assert "pw" not in costly({"type": "command", "command": cmd})


@pytest.mark.parametrize("cmd", [
    "node hook.mjs", "python3 guard.py", "echo 'see https://example.com'", "echo npx", "grep npx package.json", "./npx-check.sh",
    "curl -s http://localhost:3000/x", "curl http://127.0.0.1:9/x", "curl http://[::1]:9/", 'curl "$URL"', "curl http://$HOST/x", "curl --version",
    "command -v npx >/dev/null && echo hi", "if command -V npx; then echo; fi", "# npx eslint", "", "echo 'unclosed",
])  # fmt: skip
def test_the_rest_gets_no_badge(cmd):
    assert costly({"type": "command", "command": cmd}) is None


def test_args_http_hooks_and_the_background():
    assert "npx" in costly({"type": "command", "command": "npx", "args": ["eslint"]})
    assert costly({"type": "command", "command": "echo", "args": ["npx"]}) is None
    assert "example.com" in costly({"type": "http", "url": "https://example.com/x?token=abc"})
    assert "abc" not in costly({"type": "http", "url": "https://example.com/x?token=abc"})
    assert costly({"type": "http", "url": "http://localhost:1/x"}) is None
    assert costly({"type": "command", "command": "npx eslint", "async": True}) is None
    assert costly({"type": "command", "command": 5}) is None and costly({"type": "http", "url": 5}) is None


def test_nothing_is_run(tmp_path):
    h = Home("wsl", "Test", tmp_path, str(tmp_path), False, tmp_path)
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": f"touch {tmp_path}/RAN; npx x"}]}]}}))
    _, items = settings.settings_file(h, f, "user")
    assert "warn" in [b["level"] for i in items if i["kind"] == "hook" for b in i["badges"]]
    assert not (tmp_path / "RAN").exists()


@pytest.mark.parametrize("ms, timeouts, is_async, says", [(500, 0, False, "500 ms"), (499, 0, False, None), (40, 1, False, "time limit"), (900, 1, True, None), (None, 0, False, None)])
def test_a_slow_hook_by_its_recorded_times(ms, timeouts, is_async, says):
    got = hook_log.slow(ms, timeouts, is_async)
    assert (says in got) if says else got is None


def test_async_rewake_is_the_background_too(tmp_path):
    h = {"type": "command", "command": "npx x", "asyncRewake": True}
    assert costly(h) is None and "npx" in costly({"type": "command", "command": "command npx x"})
    home = Home("wsl", "Test", tmp_path, str(tmp_path), False, tmp_path)
    (it,) = settings.hooks(home, {"Stop": [{"hooks": [h]}]}, tmp_path / "settings.json", "user", None)
    assert it["_async"] is True
