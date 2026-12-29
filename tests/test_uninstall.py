"""`wellkept uninstall`. It lists what wellkept put outside its own folder, takes out only what you pick,
and never offers anything it can't prove is its own."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from test_repo_memory import Repo, nobody, tree
from wellkept import cli, popup, popup_sender, runfile, uninstall, writes, wsl
from wellkept.features import global_edit, guards, mcp, pins, settings_edit, sync
from wellkept.features import uninstall as parts
from wellkept.homes import Home


class Setup(Repo):
    def __init__(self, tmp, monkeypatch):
        super().__init__(tmp, monkeypatch)
        self.user = self.h.config_dir / "settings.json"
        self.did = []

    def guard(self, project=None, kind="env", stop=()):
        p = guards.preview(self.homes, self.h.id, project, kind, list(stop), "Use the example.", self.store)
        return global_edit.apply(self.homes, self.store, p["confirm_id"])["undo_id"]

    def change(self, fn, path=None):
        p = settings_edit.preview_change(self.homes, self.h.id, path or self.user, fn, self.store)
        return global_edit.apply(self.homes, self.store, p["confirm_id"])["undo_id"]

    def server(self, name, off=True):
        def fn(data):
            new = json.loads(json.dumps(data))
            mcp._list(new, "deniedMcpServers", "deniedMcpServers", {"serverName": name}, add=off)
            return new

        return self.change(fn)

    def now(self):
        return json.loads(self.user.read_text())

    def find(self):
        return parts.find(self.homes, nobody)

    def titles(self):
        return [t.title for t in self.find().things]

    def run(self, *answers, interrupt=False):
        """Answers by the start of the question's text, in any order; the rest is Enter."""
        given = dict(answers)

        def ask(q):
            self.asked += 1
            assert self.asked < 40, f"asked again and again: {self.last} {q}"
            if interrupt and q.startswith("Go ahead"):
                raise KeyboardInterrupt
            text = q if q.startswith("Go") or "Continue anyway" in q else self.last + q
            return next((a for start, a in given.items() if start in text), "")

        self.lines, self.asked = [], 0

        def say(*x):
            self.lines.append(" ".join(map(str, x)))
            if x and str(x[0]).strip():
                self.last = str(x[0]) if str(x[0])[:1].isdigit() or str(x[0]).startswith("wellkept's own folder") else self.last

        self.last = ""
        code = uninstall.run(self.homes, nobody, ask=ask, say=say)
        self.out = "\n".join(self.lines)
        return code


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Setup(tmp_path, monkeypatch)
    monkeypatch.setattr(popup, "supported", lambda: False)
    monkeypatch.setattr(guards, "must_work", lambda *a: None)  # this home's paths are made up, so its shell can't find the script
    monkeypatch.setattr(uninstall, "stop", lambda: e.did.append("stop") or True)
    monkeypatch.setattr(uninstall, "program", lambda *a: e.did.append("uv") or True)
    monkeypatch.setattr(uninstall, "how", lambda: "uv")
    monkeypatch.setattr(uninstall, "WINDOWS", False)  # the tests of the Windows way turn it on
    return e


# --- what gets listed -----------------------------------------------------------------------------


def test_everything_wellkept_put_outside_its_folder_is_listed(env):
    env.guard()
    env.server("Eleven")
    env.move()
    found = env.find()
    assert [t.title.partition(":")[0] for t in found.things] == ["Guard", "MCP server turned off", "Notes kept in the repo"]
    places = "\n".join(p for t in found.things for p in t.places)
    assert "hooks/wellkept-secret-files-" in places and "deniedMcpServers" in places and "autoMemoryDirectory" in places and "info/exclude" in places
    assert all(t.effect and t.diff() for t in found.things)


def test_an_entry_you_added_by_hand_is_named_not_offered(env):
    env.server("Ours")
    d = env.now()
    d["deniedMcpServers"].insert(0, {"serverName": "Mine"})
    env.user.write_text(json.dumps(d, indent=2) + "\n")
    found = env.find()
    assert [t.title for t in found.things] == ["MCP server turned off: Ours"]
    assert any("Mine" in n and "no record" in n for n in found.notes)
    assert env.run(("Ours", "r"), ("Go", "y")) == 0
    assert env.now()["deniedMcpServers"] == [{"serverName": "Mine"}]


def test_turned_on_again_or_undone_and_then_off_by_hand_is_yours(env):
    env.server("A"), env.server("A", off=False)
    uid = env.server("B")
    global_edit.undo_apply(env.homes, env.store, global_edit.undo_preview(env.homes, uid, env.store)["confirm_id"])
    env.user.write_text(json.dumps({"deniedMcpServers": [{"serverName": "A"}, {"serverName": "B"}]}))
    assert env.titles() == []


def test_the_other_switches_are_listed_and_go_back_to_what_was(env):
    env.user.write_text(json.dumps({"enabledPlugins": {"p@m": True}}, indent=2) + "\n")
    env.change(lambda d: {**d, "enabledPlugins": {"p@m": False}})
    env.change(lambda d: {**d, "permissions": {"deny": ["mcp__x__send"]}})
    env.settings.parent.mkdir(exist_ok=True)
    env.change(lambda d: {**d, "disabledMcpjsonServers": ["db"]}, env.settings)
    assert sorted(env.titles()) == ["MCP server of a project turned off for you: db", "MCP tool blocked: mcp__x__send", "Plugin turned off: p@m"]
    assert env.run(("db", "r"), ("mcp__x", "r"), ("p@m", "r"), ("Go", "y")) == 0
    assert env.now() == {"enabledPlugins": {"p@m": True}}
    assert not env.settings.exists()  # wellkept made this file, and nothing else is in it


def test_what_sync_copied_and_what_you_edited_is_never_offered(env):
    """The user's own content, like notes: also a list of servers that came over as a whole."""
    base = {"settings": str(env.user), "home": env.h.id}

    def copy(name, data):
        raw = env.user.read_bytes() if env.user.is_file() else b""
        new = settings_edit._dump(data).encode()
        global_edit.save(env.homes, {"files": [global_edit._item(base, global_edit.basis_of(raw), new)], "title": name, "sync": {"key": f"setting:{name}"}})

    copy("cleanupPeriodDays", {"cleanupPeriodDays": 365})
    copy("deniedMcpServers", {"cleanupPeriodDays": 365, "deniedMcpServers": [{"serverName": "X"}]})
    env.change(lambda d: {**d, "model": "opus"})  # an edit, or a setting that was fixed
    assert env.titles() == []
    env.server("Y")
    assert env.titles() == ["MCP server turned off: Y"]
    env.run(("Y", "r"), ("Go", "y"))
    assert env.now() == {"cleanupPeriodDays": 365, "deniedMcpServers": [{"serverName": "X"}], "model": "opus"}


def test_a_real_sync_copy_of_the_retention_days_is_never_offered(tmp_path, monkeypatch):
    from test_sync_copy import Copy

    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr(popup, "supported", lambda: False)
    two = Copy(tmp_path)
    two.settings(two.lin, cleanupPeriodDays=365)
    two.settings(two.win, theme="dark")
    two.go("cleanupPeriodDays")
    found = parts.find(two.homes, nobody)
    assert found.things == [] and "cleanupPeriodDays" not in " ".join(found.notes)


def test_changed_guards_and_broken_files_are_explained_and_left(env):
    env.guard()
    script = next((env.h.config_dir / "hooks").glob("wellkept-*.sh"))
    script.write_bytes(script.read_bytes() + b"# mine\n")
    found = env.find()
    assert found.things == [] and any(script.name in n and "changed" in n for n in found.notes)
    env.user.write_text("{ broken")
    found = env.find()
    assert found.things == [] and any("isn't valid JSON" in n for n in found.notes)


def test_a_guard_that_is_turned_off_can_still_be_removed(env):
    env.guard()
    [g] = guards._guards(env.h)
    global_edit.apply(env.homes, env.store, guards.switch_preview(env.homes, g["id"], False, env.store)["confirm_id"])
    [t] = env.find().things
    assert t.title.startswith("Guard: ") and "turned off now" in t.effect and "wellkept-off" in "\n".join(t.diff())


def test_a_stopped_ubuntu_is_not_woken(env, monkeypatch):
    env.guard()
    monkeypatch.setattr(wsl, "distro_of", lambda p: "Ubuntu" if str(p).startswith(str(env.h.root)) else None)
    monkeypatch.setattr(wsl, "running", lambda *a, **k: False)
    monkeypatch.setattr(guards, "_guards", lambda *a, **k: pytest.fail("looked into a stopped distro"))
    found = env.find()
    assert found.things == [] and any("stopped" in n or "isn't running" in n for n in found.notes)


# --- the dialogue ---------------------------------------------------------------------------------


def everything(env):
    env.guard(env.cwd)
    env.server("Eleven")
    env.move()


@pytest.mark.parametrize("how", ["enter", "ctrl-c", "no-terminal"])
def test_nothing_changes_without_a_yes(env, monkeypatch, capsys, how):
    everything(env)
    before = tree(env.w, runfile.home())
    if how == "enter":  # Enter everywhere: also "Go ahead?" is no
        assert env.run() == 1
    elif how == "ctrl-c":
        assert env.run(("Guard", "r"), ("own folder", "delete"), interrupt=True) == 1
    else:
        monkeypatch.setattr("sys.stdin", open(os.devnull))
        monkeypatch.setattr(uninstall.homes_mod, "detect", lambda: env.homes)
        assert cli.main(["uninstall"]) == 1
        out = capsys.readouterr().out
        assert "Guard: " in out and "Nothing was changed" in out
    assert tree(env.w, runfile.home()) == before and env.did == []


def test_only_what_you_picked_goes_and_the_rest_is_uninstalled(env):
    everything(env)
    d = env.now()
    env.user.write_text(json.dumps({**d, "theme": "dark"}, indent=2) + "\n")  # a later change of yours
    assert env.run(("Eleven", "r"), ("Go", "y")) == 0
    assert env.now() == {"theme": "dark"}
    assert list((env.h.config_dir / "hooks").glob("wellkept-*.sh")) and env.new.is_dir()
    assert env.did == ["stop", "uv"] and (runfile.home() / "trash").is_dir()
    assert "Undo" in env.out


def test_diff_can_be_seen_before_deciding(env):
    env.server("Eleven")
    seen = iter(["d", "r", "", "y"])
    lines = []
    assert uninstall.run(env.homes, nobody, ask=lambda q: next(seen), say=lambda *x: lines.append(" ".join(map(str, x)))) == 0
    assert any(ln.strip().startswith("-") and "Eleven" in ln for ln in lines)


def test_notes_come_back_and_all_traces_go(env):
    before = env.settings.exists(), env.exclude.read_bytes()
    everything(env)
    assert env.run(("Guard", "r"), ("Eleven", "r"), ("Notes", "b"), ("ignore line", "r"), ("Go", "y")) == 0
    assert (env.mem() / "pay.md").is_file() and not env.new.exists()
    assert (env.settings.exists(), env.exclude.read_bytes()) == before
    assert not list((env.h.config_dir / "hooks").glob("wellkept-*.sh"))


def test_the_ignore_line_stays_while_something_needs_it(env):
    env.guard(env.cwd)
    env.guard(env.cwd, kind="command", stop=["git push"])
    line = guards.IGNORE.encode()
    first, second = env.titles()
    assert env.run((first, "r"), ("ignore line", "r"), ("Go", "y")) == 0
    assert line in env.exclude.read_bytes() and "ignore line" not in env.out.lower()
    assert env.run((second, "r"), ("ignore line", "r"), ("Go", "y")) == 0
    assert line not in env.exclude.read_bytes()


def test_an_ignore_line_can_be_kept(env):
    env.guard(env.cwd)
    assert env.run(("Guard", "r"), ("Go", "y")) == 0
    assert guards.IGNORE.encode() in env.exclude.read_bytes() and "Git ignore line" in env.out


def test_a_failed_removal_stops_everything_after_it(env, monkeypatch):
    env.server("A"), env.server("B")

    def broken(*a, **k):
        raise writes.WriteRefused("This file is open in another program.", "busy")

    monkeypatch.setattr(global_edit, "save", broken)
    assert env.run((": A", "r"), ("own folder", "delete"), ("Go", "y")) == 1
    assert env.did == ["stop"] and runfile.home().is_dir()
    assert "open in another program" in env.out and "still installed" in env.out


def test_a_server_that_does_not_stop_changes_nothing(env, monkeypatch):
    env.server("A")
    before = tree(env.w)
    monkeypatch.setattr(uninstall, "stop", lambda: False)
    assert env.run((": A", "r"), ("own folder", "delete"), ("Go", "y")) == 1
    assert tree(env.w) == before and env.did == [] and runfile.home().is_dir()


# --- wellkept's own folder ------------------------------------------------------------------------


def fill():
    top = runfile.home()
    for d in ("archive/c1", "claude-ai", "forks", "sounds", "trash/20261226-000000-abcdef"):
        (top / d).mkdir(parents=True, exist_ok=True)
    for f in ("index.db", "index.db-wal", "log.txt", "settings.json", "sync.json", "claude-ai/a.json", "claude-ai/b.json", "sounds/yours.wav", "popup-logo-0123abcd.png"):
        (top / f).write_text("x")
    (top / "pins.json").write_text("{}")
    (top / "told.json").write_text("{}")
    return top


@pytest.mark.parametrize("answer, gone", [("", False), ("y", False), ("yes", False), ("Delete", False), ("delete", True)])
def test_only_the_whole_word_deletes_the_folder(env, answer, gone):
    top = fill()
    assert env.run(("own folder", answer), ("Go", "y")) == 0
    assert top.exists() is not gone
    assert env.did == ["stop", "uv"]


def test_what_is_not_ours_stays_and_links_are_not_followed(env, tmp_path):
    top = fill()
    (top / "leak-patterns.txt").write_text("mine")
    (top / "my stuff").mkdir()
    far = tmp_path / "far"
    far.mkdir()
    (far / "keep.txt").write_text("keep")
    (top / "trash" / "link").symlink_to(far)
    shutil.rmtree(top / "archive")
    (top / "archive").symlink_to(far)
    assert env.run(("own folder", "delete"), ("Go", "y")) == 0
    assert sorted(p.name for p in top.iterdir()) == ["leak-patterns.txt", "my stuff"]
    assert (far / "keep.txt").read_text() == "keep"
    assert "leak-patterns.txt" in env.out and "my stuff" in env.out


def test_a_folder_that_is_a_link_or_your_home_is_never_emptied(env, tmp_path, monkeypatch):
    top = fill()
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "link"))
    (tmp_path / "link").symlink_to(top)
    assert env.run(("own folder", "delete"), ("Go", "y")) == 0
    assert (top / "index.db").exists() and "is a link" in env.out
    monkeypatch.setenv("WELLKEPT_HOME", str(Path.home()))
    assert not parts.folder(env.homes).ours


def test_the_folder_says_exactly_what_is_in_it(env):
    top = fill()
    gone, there = "wsl-gone", "wsl-there"
    (top / "archive" / "c1").rmdir()
    pin = {"home": env.h.id, "home_label": "x", "title": "T", "keep": True}
    pins.path().write_text(json.dumps({
        gone: {**pin, "file": [env.chat_file.parent.name, "gone.jsonl"]},
        there: {**pin, "file": [env.chat_file.parent.name, env.chat_file.name]},
    }))
    for c in (gone, there):
        (top / "archive" / c).mkdir(parents=True)
        (top / "archive" / c / "manifest.json").write_text(json.dumps({"format": 1, "name": "a", "files": {"a": {"bytes": 1}}}))
    text = "\n".join(parts.folder(env.homes).lines)
    assert "2 kept chats" in text and "1 is gone from Claude Code" in text and "ONLY COPY" in text
    assert "2 claude.ai chats" in text and "2 pins" in text and "1 own popup sound" in text and "search index" in text
    assert "1 trash item" in text and "Undo" in text


def test_deleting_the_folder_says_that_undo_goes_too(env):
    env.server("A")
    env.run((": A", "r"), ("own folder", "delete"), ("Go", "y"))
    assert "can't be undone" in env.out


# --- the program ----------------------------------------------------------------------------------


@pytest.fixture
def real_program(env, monkeypatch, tmp_path):
    monkeypatch.undo()
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr(uninstall.sys, "prefix", str(tmp_path / "tool"))
    monkeypatch.setattr(uninstall, "WINDOWS", False)
    (tmp_path / "tool").mkdir()
    return tmp_path / "tool"


def test_it_knows_how_it_was_installed(real_program):
    assert uninstall.how() is None  # uv run from a folder, pip, uvx
    (real_program / "uv-receipt.toml").write_text('[tool]\nrequirements = [{ name = "wellkept" }]\n')
    assert uninstall.how() == "uv"
    (real_program / "uv-receipt.toml").write_text('[tool]\nrequirements = [{ name = "other" }]\n')
    assert uninstall.how() is None


@pytest.mark.parametrize("which, code, says", [(None, 0, "can't find uv"), ("/bin/uv", 2, "Access is denied")])
def test_a_failed_uninstall_says_what_to_do(real_program, monkeypatch, capsys, which, code, says):
    monkeypatch.setattr(uninstall.shutil, "which", lambda n: which)
    monkeypatch.setattr(uninstall.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, code, "", "Access is denied"))
    assert uninstall.program() is False
    out = capsys.readouterr().out
    assert says in out and "uv tool uninstall wellkept" in out


def test_a_failed_uninstall_keeps_the_folder(env, monkeypatch):
    top = fill()
    monkeypatch.setattr(uninstall, "program", lambda *a: False)
    assert env.run(("own folder", "delete"), ("Go", "y")) == 1
    assert (top / "index.db").exists()


@pytest.mark.parametrize("works", [True, False])
def test_on_windows_the_folder_is_left_to_the_helper(env, monkeypatch, works):
    """It can hold the only copy of a chat, so it goes only once the uninstall has succeeded."""
    top = fill()
    (top / "mine.txt").write_text("mine")
    got = []
    monkeypatch.setattr(uninstall, "WINDOWS", True)
    monkeypatch.setattr(uninstall, "program", lambda f=None: got.append(f) or works)
    assert env.run(("own folder", "delete"), ("Go", "y")) == (0 if works else 1)
    assert (top / "index.db").exists() and "Deleted" not in env.out
    assert got[0].path == top and "index.db" in got[0].ours and "mine.txt" not in got[0].ours
    assert env.run(("Go", "y")) == (0 if works else 1) and got[1] is None  # kept: the helper isn't told about it


def test_on_windows_without_a_program_the_folder_goes_right_away(env, monkeypatch):
    top = fill()
    monkeypatch.setattr(uninstall, "WINDOWS", True)
    monkeypatch.setattr(uninstall, "how", lambda: None)
    assert env.run(("own folder", "delete"), ("Go", "y")) == 0 and not top.exists()


def test_the_helper_gets_the_folder_and_its_log_is_named_first(real_program, monkeypatch, capsys, tmp_path):
    (real_program / "uv-receipt.toml").write_text('[tool]\nrequirements = [{ name = "wellkept" }]\n')
    monkeypatch.setattr(uninstall, "WINDOWS", True)
    monkeypatch.setattr(uninstall.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(uninstall.shutil, "which", lambda n: "uv.exe")
    monkeypatch.setattr(uninstall.subprocess, "CREATE_NEW_PROCESS_GROUP", 0, raising=False)
    started = []
    monkeypatch.setattr(uninstall.subprocess, "Popen", lambda cmd, env, **k: started.append((env, capsys.readouterr().out)))
    top = fill()
    assert uninstall.program(parts.folder([])) is True
    env, out = started[0]
    log = tmp_path / "wellkept-uninstall.txt"
    assert env["WELLKEPT_LOG"] == str(log) and str(log) in out
    assert "not finished" in log.read_text()  # an old result can't be taken for this one's
    assert env["WELLKEPT_FOLDER"] == str(top) and str(top / "archive") in env["WELLKEPT_DELETE"].split("|")
    uninstall.program(None)
    assert started[1][0]["WELLKEPT_DELETE"] == ""


def test_run_from_a_folder_only_cleans_up(env, monkeypatch):
    monkeypatch.setattr(uninstall, "how", lambda: None)
    assert env.run(("Go", "y")) == 0
    assert env.did == ["stop"] and "not as a uv tool" in env.out


@pytest.mark.skipif(not shutil.which("powershell.exe"), reason="needs Windows")
@pytest.mark.parametrize("case", ["works", "keep", "others", "busy", "fails", "no-uv"])
def test_the_windows_helper(case):
    """With a stand-in for uv. The folder goes last, and only if the uninstall succeeded."""
    script = r"""
$ErrorActionPreference='Stop'; $case='@CASE@'
$d=Join-Path $env:TEMP ('wellkept test '+[guid]::NewGuid().ToString('N')); $null=New-Item $d -ItemType Directory
$f="$d\a b.exe"; [IO.File]::WriteAllText($f,'x')
[IO.File]::WriteAllText("$d\uv.cmd",$(if($case -eq 'fails'){"@echo Access is denied`r`n@exit /b 2"}else{"@echo RAN %*"}))
$w="$d\wk"; $long="$w\trash\"+('x'*120)+'\'+('y'*120); $null=[IO.Directory]::CreateDirectory("\\?\$long"); [IO.File]::WriteAllText("\\?\$long\note.md",'x')
$null=New-Item "$w\archive" -ItemType Directory; [IO.File]::WriteAllText("$w\archive\chat.jsonl",'x'); (Get-Item "$w\archive\chat.jsonl").IsReadOnly=$true
(Get-Item "$w\archive").Attributes='Directory,ReadOnly'
$null=New-Item "$d\far" -ItemType Directory; [IO.File]::WriteAllText("$d\far\keep.txt",'keep'); $null=New-Item -ItemType Junction -Path "$w\trash\link" -Value "$d\far"
if($case -eq 'others'){ [IO.File]::WriteAllText("$w\mine.txt",'mine') }
$env:WELLKEPT_FILES="$d\gone.exe|$f"; $env:WELLKEPT_UV=$(if($case -eq 'no-uv'){"$d\no.exe"}else{"$d\uv.cmd"})
$env:WELLKEPT_LOG="$d\log.txt"; $env:WELLKEPT_FOLDER=$w; $env:WELLKEPT_DELETE=$(if($case -eq 'keep'){''}else{"$w\archive|$w\trash|$w\log.txt"})
$h=if($case -eq 'busy'){ [IO.File]::Open($f,'Open','Read','None') }
try{
  & { @HELPER@ }
  "LOG:"; [IO.File]::ReadAllText("$d\log.txt")
  "LEFT: chat=$(Test-Path "$w\archive\chat.jsonl") trash=$(Test-Path "$w\trash") folder=$(Test-Path $w) mine=$(Test-Path "$w\mine.txt") far=$(Test-Path "$d\far\keep.txt")"
}finally{ if($h){ $h.Close() }; if(Test-Path "$w\trash\link"){ [IO.Directory]::Delete("$w\trash\link") }; cmd /c rd /s /q "\\?\$d" }
"""
    script = script.replace("@CASE@", case).replace("@HELPER@", uninstall.HELPER.replace("@SECONDS@", "1"))
    r = subprocess.run(uninstall.powershell(script), capture_output=True, text=True, cwd="/mnt/c" if os.name != "nt" else None, timeout=30)
    shown, _, rest = r.stdout.partition("LOG:")
    log, _, left = rest.partition("LEFT: ")
    says = {"works": "wellkept is uninstalled", "keep": "wellkept is uninstalled", "others": "isn't wellkept's", "busy": "still in use", "fails": "Access is denied", "no-uv": "uninstall failed"}[case]
    assert says in log and says in shown, r.stdout + r.stderr
    stays = "chat=True trash=True folder=True mine=False far=True"
    assert left.strip() == {"works": "chat=False trash=False folder=False mine=False far=True", "others": "chat=False trash=False folder=True mine=True far=True"}.get(case, stays)
    assert ("RAN tool uninstall wellkept" in log) is (case in ("works", "keep", "others"))
    assert ("uv tool uninstall wellkept" in log.replace("RAN tool", "")) is (case in ("busy", "fails", "no-uv"))


# --- the popup's sender ---------------------------------------------------------------------------


@pytest.mark.parametrize("state, offered", [
    ({"state": "wellkept", "key": True, "has": ["DisplayName = wellkept"], "made": ["HKCU:\\a"], "logos": ["C:\\x\\popup-logo-1.png"], "icon": "i"}, True),
    ({"state": "powershell", "key": False, "has": [], "made": [], "logos": ["C:\\x\\popup-logo-1.png"], "icon": "i"}, True),
    ({"state": "powershell", "key": False, "has": [], "made": [], "logos": [], "icon": "i"}, False),
    ({"state": "other", "key": True, "has": ["X = y"], "made": [], "logos": [], "icon": "i"}, False),
])
def test_the_popup_name_and_logo(env, monkeypatch, state, offered):
    monkeypatch.setattr(popup, "supported", lambda: True)
    asked = []
    monkeypatch.setattr(popup_sender, "_ask", lambda what: asked.append(what) or (dict(state) if what == "read" else {**state, "state": "powershell", "key": False, "made": [], "logos": []}))
    assert env.titles() == (["Popup name and logo"] if offered else [])
    assert "gone" not in asked
    if offered:
        assert env.run(("Popup", "r"), ("Go", "y")) == 0 and "gone" in asked
    elif state["key"]:
        assert any("didn't write" in n for n in env.find().notes)


def test_windows_names_the_distros_it_did_not_look_into(monkeypatch):
    """Asking `wsl -l` starts nothing. docker-desktop never holds a Claude home."""
    monkeypatch.setattr(uninstall.homes_mod, "distros", lambda running=True: ["Debian"] if running else ["Debian", "Ubuntu", "docker-desktop"])
    assert uninstall.stopped() == ["Ubuntu is stopped, so wellkept didn't look there. Start it and run this again."]
    monkeypatch.setattr(uninstall.homes_mod, "distros", lambda running=True: None)
    assert uninstall.stopped() == []


# --- /code-review ---------------------------------------------------------------------------------


@pytest.mark.parametrize("where", ["stop", "empty", "uv", "folder"])
def test_ctrl_c_after_the_yes_says_what_was_done(env, monkeypatch, where):
    env.server("A")

    def ctrl_c(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(*{"stop": (uninstall, "stop"), "empty": (parts, "empty_files"), "uv": (uninstall, "program"), "folder": (parts, "delete_folder")}[where], ctrl_c)
    assert env.run((": A", "r"), ("own folder", "delete"), ("Go", "y")) == 1
    assert "Nothing was changed" not in env.out and "You stopped it" in env.out
    said = env.out.rpartition("You stopped it")[2]
    assert ("MCP server turned off: A" in said) is (where != "stop")
    assert ("wellkept is uninstalled" in said) is (where == "folder")
    assert ("own folder" in said) is (where == "folder")


def test_a_guard_that_a_stopped_ubuntu_may_use_is_not_offered(env, monkeypatch):
    env.guard(env.cwd)
    real = guards.read_json

    def read(path, **k):
        if Path(path).is_relative_to(env.repo):
            raise wsl.Stopped("Ubuntu")
        return real(path, **k)

    monkeypatch.setattr(guards, "read_json", read)
    found = env.find()
    assert found.things == [] and any("may use it" in n and "wellkept-secret-files" in n for n in found.notes)


def test_ubuntu_stopping_in_between_is_no_crash(env, monkeypatch):
    env.server("A")
    real = guards._projects
    asleep = []
    monkeypatch.setattr(uninstall, "stop", lambda: asleep.append(1) or True)

    def projects(h):
        if asleep:
            raise wsl.Stopped("Ubuntu")
        return real(h)

    monkeypatch.setattr(guards, "_projects", projects)
    assert env.run(("A", "r"), ("Go", "y")) == 0
    assert env.did == ["uv"]
    found = env.find()  # stopped between the first look and the reads
    assert found.things == [] and [n for n in found.notes if "Ubuntu is stopped" in n] == [parts.stopped("Ubuntu")]


@pytest.mark.parametrize("go_on", [True, False])
def test_other_spacing_is_said_and_asked(env, go_on):
    env.server("A")
    env.user.write_text(json.dumps({**env.now(), "theme": "dark"}, indent=4) + "\n")
    before = env.user.read_bytes()
    env.run(("Continue anyway", "y" if go_on else ""), ("A", "r"), ("Go", "y"))
    assert "rewrites its spacing" in env.out
    assert (env.user.read_bytes() == before) is not go_on


def test_a_warning_that_came_up_after_the_question_stops_it(env):
    env.server("A")
    thing = env.find().things[0]
    env.user.write_text(json.dumps(env.now(), indent=4) + "\n")
    before = env.user.read_bytes()
    with pytest.raises(writes.WriteRefused):
        thing.remove()
    assert env.user.read_bytes() == before


@pytest.mark.parametrize("gone", [True, False])
def test_a_chat_you_stopped_keeping_can_be_the_only_copy_too(env, gone):
    top = runfile.home()
    d = top / "trash" / "20261226-000000-abcdef"
    (d / "archive").mkdir(parents=True)
    pin = {"home": env.h.id, "home_label": "x", "title": "T", "keep": True, "file": [env.chat_file.parent.name, "gone.jsonl" if gone else env.chat_file.name]}
    (d / "manifest.json").write_text(json.dumps({"kind": "archive", "format": 1, "id": d.name, "chat": "wsl-x", "pin": pin}))
    text = "\n".join(parts.folder(env.homes).lines)
    assert "1 chat you stopped keeping" in text and "trash" in text
    assert ("1 is gone from Claude Code: THE ONLY COPY" in text) is gone


def test_one_project_under_two_names_is_listed_once(env):
    env.settings.parent.mkdir(exist_ok=True)
    env.guard(env.cwd)
    env.change(lambda d: {**d, "disabledMcpjsonServers": ["db"]}, env.settings)
    env.repo.with_name("alink").symlink_to(env.repo)
    other = env.cwd.rpartition("/")[0] + "/alink"  # sorts before the real one
    env.h.claude_json.write_text(json.dumps({"projects": {env.cwd: {}, other: {}}}))
    assert len(env.titles()) == 2
    assert env.run(("Guard", "r"), ("db", "r"), ("ignore line", "r"), ("Go", "y")) == 0
    assert not env.settings.exists() and guards.IGNORE.encode() not in env.exclude.read_bytes()
