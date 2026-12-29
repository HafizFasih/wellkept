"""Path translation between homes."""

import subprocess
from pathlib import Path, PureWindowsPath

import pytest

from wellkept import homes
from wellkept.homes import Home
from wellkept.parse.memory import encode


def test_windows_home_seen_from_wsl():
    h = Home("windows", "Windows", Path("/mnt/c/Users/Jane Doe"), "C:\\Users\\Jane Doe", True,
             Path("/mnt/c/Users/Jane Doe/.claude"), drive_prefix="/mnt")
    assert h.local("C:\\Users\\Jane Doe\\.claude\\hooks\\x.ps1") == Path("/mnt/c/Users/Jane Doe/.claude/hooks/x.ps1")
    assert h.local("c:/users/jane doe/projects/a") == Path("/mnt/c/Users/Jane Doe/projects/a")  # case + slashes
    assert h.local("D:/projects/tea-platform") == Path("/mnt/d/projects/tea-platform")
    assert h.local("%USERPROFILE%\\.claude\\x") == Path("/mnt/c/Users/Jane Doe/.claude/x")


def test_wsl_home_seen_from_windows():
    h = Home("wsl:Ubuntu", "WSL · Ubuntu", Path(r"\\wsl.localhost\Ubuntu\home\jane"), "/home/jane", False,
             Path(r"\\wsl.localhost\Ubuntu\home\jane\.claude"), posix_prefix=r"\\wsl.localhost\Ubuntu", mnt_to_drive=True)
    assert PureWindowsPath(h.local("/mnt/d/projects/x")) == PureWindowsPath("D:/projects/x")
    assert h.local("$HOME/.claude/hooks/a.py").name == "a.py"
    assert "wsl.localhost" in str(h.local("/opt/tool/bin/x"))


def test_local_home_paths_and_vars():
    h = Home("wsl", "WSL", Path("/home/jane"), "/home/jane", False, Path("/home/jane/.claude"))
    assert h.local('$HOME/.claude/hooks/guard.py') == Path("/home/jane/.claude/hooks/guard.py")
    assert h.local("~/x") == Path("/home/jane/x")
    assert h.local("${CLAUDE_PLUGIN_ROOT}/s.sh", {"CLAUDE_PLUGIN_ROOT": "/p"}) == Path("/p/s.sh")
    assert h.display(Path("/home/jane/.claude/settings.json")) == "~/.claude/settings.json"


def test_project_folder_encoding_from_s1():
    assert encode("/home/user/projects/wellkept") == "-home-user-projects-wellkept"
    assert encode("C:\\Users\\Jane Doe") == "C--Users-Jane-Doe"
    assert encode("D:\\games\\Grand Theft Auto - Vice City") == "D--games-Grand-Theft-Auto---Vice-City"


@pytest.mark.parametrize("problem", [subprocess.TimeoutExpired("wsl.exe", 10), FileNotFoundError()])
def test_running_distros_says_when_it_could_not_find_out(monkeypatch, problem):
    def run(*a, **k):
        raise problem

    monkeypatch.setattr(homes.subprocess, "run", run)
    assert homes.running_distros() is None
    assert homes._wsl_homes_from_windows() == []


def test_asking_windows_opens_no_window(monkeypatch):
    seen = []

    def run(cmd, **k):
        seen.append(k.get("creationflags"))
        text = k.get("text") or k.get("encoding")
        return subprocess.CompletedProcess(cmd, 0, "" if text else "Ubuntu\r\n".encode("utf-16-le"))

    monkeypatch.setattr(homes.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(homes.subprocess, "run", run)
    assert homes.running_distros() == ["Ubuntu"]
    homes._run(["wsl.exe", "x"])
    assert seen == [0x08000000] * 2


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-8"])
def test_running_distros_in_both_encodings_wsl_uses(monkeypatch, encoding):
    """With WSL_UTF8=1 set, wsl.exe answers in UTF-8. Read as UTF-16, the WSL home vanished."""
    out = "Ubuntu\r\nDebian\r\n".encode(encoding)
    monkeypatch.setattr(homes.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, out))
    assert homes.running_distros() == ["Ubuntu", "Debian"]


# --- A WSL distro that starts after wellkept did ------------------------------------------------


class Wsl:
    """A fake Windows: which distros run, and every `wsl.exe -d` (that one would START a stopped distro)."""

    def __init__(self, monkeypatch, tmp_path):
        self.running, self.entered, self.answers = [], [], {}
        self.found = {d: Home(f"wsl:{d}", d, tmp_path, "/home/user", False, tmp_path / ".claude", posix_prefix=str(tmp_path)) for d in ("Ubuntu", "Debian")}
        monkeypatch.setattr(homes, "running_distros", lambda: self.running)
        monkeypatch.setattr(homes, "_wsl_home", self.enter)

    def enter(self, d):
        assert d in self.running, f"{d} is stopped: this would start it"
        self.entered.append(d)
        return self.answers.get(d, self.found.get(d))


def test_a_distro_that_starts_later_is_found(monkeypatch, tmp_path):
    w = Wsl(monkeypatch, tmp_path)
    finder = homes.Finder()
    win = Home("windows", "Windows", tmp_path, "C:\\Users\\user", True, tmp_path / ".claude")
    assert finder.look([win]) == [] and w.entered == []
    w.running = ["Ubuntu"]
    new = finder.look([win])
    assert [h.id for h in new] == ["wsl:Ubuntu"]
    for _ in range(5):
        assert finder.look([win, *new]) == []
    assert w.entered == ["Ubuntu"]  # a known one is never entered again


def test_a_distro_without_claude_code_is_left_alone(monkeypatch, tmp_path):
    """docker-desktop: entering it every 10 seconds would keep it awake for ever."""
    w = Wsl(monkeypatch, tmp_path)
    w.running, finder = ["docker-desktop"], homes.Finder()
    for _ in range(20):
        assert finder.look([]) == []
    assert len(w.entered) == 3  # a few tries, as one that is still starting may not answer yet
    w.running = []
    finder.look([])
    w.running = ["docker-desktop"]
    finder.look([])
    assert len(w.entered) == 4  # started again: worth another look


def test_when_windows_cant_say_what_runs_nothing_is_entered(monkeypatch, tmp_path):
    w = Wsl(monkeypatch, tmp_path)
    w.running = None
    assert homes.Finder().look([]) == [] and w.entered == []
