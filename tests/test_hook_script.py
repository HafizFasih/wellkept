"""What a hook's row and page say about its script: its name, and what its author wrote at the top."""

import pytest

from wellkept.homes import Home
from wellkept.parse import settings
from wellkept.parse.hook_script import note, script


@pytest.mark.parametrize("cmd, name", [
    ('python3 "$HOME/.claude/hooks/guard.py"', "guard.py"),
    ('"$CLAUDE_PROJECT_DIR"/.claude/hooks/protect-main.sh', "protect-main.sh"),
    ("bash -e hooks/x.sh --all", "x.sh"),
    ("cd app && node scripts/verify.mjs", "verify.mjs"),
    ("CI=1 timeout 5 uv run check.py", "check.py"),
    ("powershell -NoProfile -File C:/hooks/ping.ps1", "ping.ps1"),
    ("echo '{\"a\": 1}'", None),
    ("npx prettier --write src/app.ts", None),  # a file it works on, not its script
    ("python3 -c 'print(1)'", None),
    ("say done", None),
    ("", None),
])  # fmt: skip
def test_the_script_of_a_command(cmd, name):
    got = script(settings.words(cmd, windows=False))
    assert (got and got.replace("\\", "/").rsplit("/", 1)[-1]) == name


@pytest.mark.parametrize("file, text, want", [
    ("a.py", '#!/usr/bin/env python3\n"""Formats files.\n\nOnly Python.\n"""\nimport os\n', "Formats files.\n\nOnly Python."),
    ("a.py", "# -*- coding: utf-8 -*-\n# One line.\nimport os\n", "One line."),
    ("a.sh", "#!/bin/bash\n# shellcheck disable=SC1\n# Stops work on main.\n#\n# Twice.\nset -e\n# later\n", "Stops work on main.\n\nTwice."),
    ("a.mjs", "#!/usr/bin/env node\n// Stop hook: runs the tests.\n// Then stops.\nimport x\n", "Stop hook: runs the tests.\nThen stops."),
    ("a.js", "/**\n * Plays a sound.\n */\nx()\n", "Plays a sound."),
    ("a.ps1", "<#\nShows a popup.\n#>\n", "Shows a popup."),
    ("a.bat", "@echo off\nREM Beeps.\n", "Beeps."),
    ("a.sh", "#!/bin/bash\nINPUT=$(cat)\n# not at the top\n", ""),
    ("a.py", "# Copyright 2026 Someone\n", ""),
    ("a.py", "", ""),
])  # fmt: skip
def test_what_its_author_wrote_at_the_top(file, text, want):
    assert note(file, text) == want


def test_a_long_note_is_cut_and_keys_in_it_are_hidden():
    key = "sk-ant-" + "a1B2" * 10
    assert key not in note("a.sh", f"# Uses {key} to log in\n") and "Uses" in note("a.sh", f"# Uses {key} to log in\n")
    long = note("a.sh", "# word\n" * 50 + "# " + "x y " * 400)
    assert len(long) <= 801 and long.endswith("…")


def made(tmp_path, cmd, **more):
    h = Home("wsl", "Test", tmp_path, str(tmp_path), False, tmp_path)
    cfg = {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": cmd, **more}]}]}
    (it,) = settings.hooks(h, cfg, tmp_path / "settings.json", "user", None)
    return it


def test_a_hook_says_both_and_nothing_it_does_not_know(tmp_path):
    f = tmp_path / "x.sh"
    f.write_text(f"#!/bin/sh\n# Stops pushes.\ntouch {tmp_path / 'ran'}\n")
    f.chmod(0o755)
    d = made(tmp_path, f'sh "{f}"', **{"if": "Bash(git push *)"})["detail"]
    assert (d["script"], d["about"], d["only"]) == ("x.sh", "Stops pushes.", "Bash(git push *)")
    assert not (tmp_path / "ran").exists()  # read, never run
    d = made(tmp_path, "echo hi")["detail"]
    assert not {"script", "about", "only"} & set(d)
    assert "about" not in made(tmp_path, f"sh {tmp_path}/gone.sh")["detail"]
    assert made(tmp_path, "sh hooks/rel.sh")["detail"]["script"] == "rel.sh"  # where it runs isn't known: no note


def test_a_script_that_is_a_link_to_the_login_file_is_never_read(tmp_path):
    (tmp_path / ".credentials.json").write_text("# secret words\n")
    (tmp_path / "x.sh").symlink_to(tmp_path / ".credentials.json")
    assert "about" not in made(tmp_path, f"sh {tmp_path}/x.sh")["detail"]
