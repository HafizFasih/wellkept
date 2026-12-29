"""End-to-end: real `wellkept start / status / stop` against a temporary data folder."""

import json
import os
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest


def wk(*args, home):
    env = {**os.environ, "WELLKEPT_HOME": str(home)}
    return subprocess.run(
        [sys.executable, "-m", "wellkept.cli", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "wk"
    yield h
    wk("stop", home=h)  # never leave a server running


def test_start_status_stop(home):
    assert wk("status", home=home).returncode == 1

    r = wk("start", "--no-browser", home=home)
    assert r.returncode == 0, r.stderr
    info = json.loads((home / "run.json").read_text())
    assert info["token"] not in r.stdout  # the token is never printed

    s = wk("status", home=home)
    assert s.returncode == 0 and f"127.0.0.1:{info['port']}" in s.stdout

    # Bound to 127.0.0.1 and the token works from outside the process.
    req = urllib.request.Request(
        f"http://127.0.0.1:{info['port']}/api/status",
        headers={"X-Wellkept-Token": info["token"]},
    )
    assert (
        json.loads(urllib.request.urlopen(req, timeout=2).read())["pid"] == info["pid"]
    )

    # A second start finds the running server instead of starting another.
    again = wk("start", "--no-browser", home=home)
    assert "already running" in again.stdout

    assert wk("stop", home=home).returncode == 0
    assert not (home / "run.json").exists()
    assert wk("status", home=home).returncode == 1


def test_open_when_not_running_fails_cleanly(home):
    r = wk("open", home=home)
    assert r.returncode == 1 and "not running" in r.stderr


def test_help_hides_the_internal_serve_command(capsys):
    from wellkept import cli

    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert "_serve" not in out and "start" in out and "open" in out


def test_on_windows_the_server_starts_without_a_window(monkeypatch, tmp_path):
    """DETACHED_PROCESS made Windows open an empty terminal for as long as the server ran."""
    import os
    import subprocess
    from types import SimpleNamespace

    from wellkept import cli

    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path))
    flags = {"DETACHED_PROCESS": 0x8, "CREATE_NEW_PROCESS_GROUP": 0x200, "CREATE_NO_WINDOW": 0x08000000}
    for name, value in flags.items():
        monkeypatch.setattr(subprocess, name, value, raising=False)
    got = {}
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: got.update(kw))
    monkeypatch.setattr(cli, "os", SimpleNamespace(**{**vars(os), "name": "nt"}))
    cli._spawn_server(0)
    assert got["creationflags"] == flags["CREATE_NO_WINDOW"] | flags["CREATE_NEW_PROCESS_GROUP"]


@pytest.fixture
def stop(home, monkeypatch, capsys):
    """`wellkept stop` on a run.json that a crash left behind. Nothing answers on port 1, and no signal
    is ever really sent: `stop.killed` lists the pids that would have got one."""
    from wellkept import cli

    monkeypatch.setenv("WELLKEPT_HOME", str(home))
    monkeypatch.setattr(cli, "PATIENCE", 0)
    killed = []
    monkeypatch.setattr(cli.os, "kill", lambda pid, sig: killed.append(pid))

    def run(**info):
        home.mkdir(exist_ok=True)
        (home / "run.json").write_text(json.dumps({"port": 1, "token": "x", "version": "0.0.1", **info}))
        code = cli.main(["stop"])
        return code, capsys.readouterr()

    run.killed = killed
    yield run
    (home / "run.json").unlink(missing_ok=True)  # `home` runs a real stop after this


def test_stop_never_kills_a_reused_pid(home, stop):
    code, out = stop(pid=os.getpid(), started="12345")  # alive, but it started at another time
    assert stop.killed == []
    assert code == 0 and "wasn't running" in out.out
    assert not (home / "run.json").exists()


def test_stop_without_a_start_time_refuses_and_says_why(home, stop):
    """run.json of an older wellkept: that pid may be its server, or anything else by now."""
    code, out = stop(pid=os.getpid())
    assert stop.killed == []
    assert code == 1 and str(os.getpid()) in out.err and "can't be sure" in out.err
    assert (home / "run.json").exists()


@pytest.mark.parametrize("pid", [999_999_999, 0, -1, "7", None, True])
def test_stop_with_a_dead_or_odd_pid_only_tidies_up(home, stop, pid):
    code, out = stop(pid=pid, started="12345")
    assert stop.killed == []
    assert code == 0 and "wasn't running" in out.out
    assert not (home / "run.json").exists()


def test_stop_ends_its_own_server_when_that_does_not_answer(home, stop, monkeypatch):
    from wellkept import cli, procs

    mine = procs.started(os.getpid())
    monkeypatch.setattr(cli.os, "kill", lambda pid, sig: (stop.killed.append(pid), monkeypatch.setattr(procs, "started", lambda pid: None)))
    code, out = stop(pid=os.getpid(), started=mine)
    assert stop.killed == [os.getpid()]
    assert code == 0 and "wellkept stopped" in out.out
    assert not (home / "run.json").exists()


def test_the_server_writes_down_when_it_started(home):
    from wellkept import procs

    wk("start", "--no-browser", home=home)
    info = json.loads((home / "run.json").read_text())
    assert info["started"] and info["started"] == procs.started(info["pid"])


def test_a_server_that_accepted_the_stop_but_is_still_busy_is_not_called_silent(home, stop, monkeypatch):
    """It may be in the middle of a save. It took our token, so it's ours, whatever run.json says."""
    from wellkept import cli

    monkeypatch.setattr(cli, "_api", lambda *a, **kw: {"ok": True})
    code, out = stop(pid=os.getpid())
    assert stop.killed == []
    assert code == 1 and "still finishing" in out.err and "didn't answer" not in out.err
    assert (home / "run.json").exists()


def test_a_pid_that_now_belongs_to_the_system_is_tidied_up(home, stop, monkeypatch):
    """Windows doesn't let us look at such a process. Nothing listens on our port, so it isn't our server."""
    from wellkept import procs

    monkeypatch.setattr(procs, "started", lambda pid: "")
    code, out = stop(pid=4, started="12345")
    assert stop.killed == []
    assert code == 0 and "wasn't running" in out.out
    assert not (home / "run.json").exists()


def test_a_server_we_may_not_look_at_says_so(home, stop, monkeypatch):
    from wellkept import procs

    monkeypatch.setattr(procs, "started", lambda pid: "")
    with socket.create_server(("127.0.0.1", 0)) as s:  # it listens, but never answers
        code, out = stop(pid=4, started="12345", port=s.getsockname()[1])
    assert stop.killed == []
    assert code == 1 and "administrator" in out.err
    assert (home / "run.json").exists()


# --- `start` while a server from before is slow or gone ------------------------------------------------


@pytest.fixture
def start(home, monkeypatch, capsys):
    """`wellkept start` with a run.json that is there already. `start.spawned`: how many servers it would launch."""
    from wellkept import cli

    monkeypatch.setenv("WELLKEPT_HOME", str(home))
    monkeypatch.setattr(cli, "PATIENCE", 0)
    spawned = []

    def spawn(port):
        spawned.append(port)
        raise SystemExit(9)  # far enough: no server is started here

    monkeypatch.setattr(cli, "_spawn_server", spawn)

    def run(**info):
        home.mkdir(exist_ok=True)
        (home / "run.json").write_text(json.dumps({"port": 1, "token": "x", "version": "0.0.1", **info}))
        try:
            code = cli.main(["start", "--no-browser"])
        except SystemExit as e:
            code = e.code
        return code, capsys.readouterr()

    run.spawned = spawned
    yield run
    (home / "run.json").unlink(missing_ok=True)


def test_start_never_launches_a_second_server_beside_a_silent_one(home, start):
    """It used to delete run.json, and `stop` could then never find the first server again."""
    from wellkept import procs

    with socket.create_server(("127.0.0.1", 0)) as s:  # it listens, but never answers
        code, out = start(pid=os.getpid(), started=procs.started(os.getpid()), port=s.getsockname()[1])
    assert start.spawned == []
    assert code == 1 and "doesn't answer" in out.err and "wellkept stop" in out.err
    assert (home / "run.json").exists()


def test_start_waits_for_a_server_that_is_only_slow(home, start, monkeypatch):
    from wellkept import cli, procs

    answers = iter([None, None, {"ok": True}])
    monkeypatch.setattr(cli, "PATIENCE", 5)
    monkeypatch.setattr(cli, "_api", lambda info, method, path, timeout=1.5: next(answers, {"ok": True}) if path == "/api/status" else None)
    code, out = start(pid=os.getpid(), started=procs.started(os.getpid()))
    assert start.spawned == []
    assert code == 0 and "already running" in out.out


def test_start_refuses_when_it_cant_be_sure_whose_server_it_is(home, start):
    with socket.create_server(("127.0.0.1", 0)) as s:
        code, out = start(pid=os.getpid(), port=s.getsockname()[1])  # an older wellkept: no start time
    assert start.spawned == []
    assert code == 1 and str(os.getpid()) in out.err
    assert (home / "run.json").exists()


@pytest.mark.parametrize("info", [{"pid": 999_999_999, "started": "1"}, {"pid": os.getpid(), "started": "1"}, {"pid": os.getpid()}, {}])
def test_start_recovers_after_a_crash(home, start, info):
    """The process is gone, or has another program's pid now and nothing listens on our port."""
    code, _ = start(**info)
    assert start.spawned == [0] and code == 9


def test_start_opens_the_dashboard_of_the_server_it_waited_for(home, start, monkeypatch):
    """It said "already running" and "not running" at once: opening it asked again, and got no answer."""
    from wellkept import cli, procs

    answers = iter([None, {"ok": True}])
    opened = []
    monkeypatch.setattr(cli, "PATIENCE", 5)
    monkeypatch.setattr(cli, "_api", lambda info, method, path, timeout=1.5: next(answers, None) if path == "/api/status" else None)
    monkeypatch.setattr(cli, "open_browser", lambda url: opened.append(url) or "test")
    (home).mkdir(exist_ok=True)
    (home / "run.json").write_text(json.dumps({"port": 1, "token": "x", "version": "0.0.1", "pid": os.getpid(), "started": procs.started(os.getpid())}))
    assert cli.main(["start"]) == 0
    assert opened == ["http://127.0.0.1:1/#t=x"] and start.spawned == []


def test_start_never_sends_you_to_stop_while_the_server_is_finishing_a_save(home, start):
    """A second `stop` ends the process, on Windows at once and in the middle of that save."""
    from wellkept import procs

    code, out = start(pid=os.getpid(), started=procs.started(os.getpid()), stopping=True)
    assert start.spawned == []
    assert code == 1 and "still finishing" in out.err and "wellkept stop" not in out.err


def test_start_goes_on_when_the_stopping_server_has_ended(home, start, monkeypatch):
    from wellkept import cli, procs

    mine, looks = procs.started(os.getpid()), []
    monkeypatch.setattr(cli, "PATIENCE", 5)
    monkeypatch.setattr(procs, "started", lambda pid: mine if len(looks) < 2 and not looks.append(1) else None)
    code, _ = start(pid=os.getpid(), started=mine, stopping=True)
    assert start.spawned == [0] and code == 9


def test_a_server_that_stops_writes_that_down(tmp_path, monkeypatch):
    from wellkept import runfile, server

    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path))
    runfile.write({"pid": os.getpid(), "port": 1, "token": "x"})
    server.note_stopping()
    assert runfile.read() == {"pid": os.getpid(), "port": 1, "token": "x", "stopping": True}
    runfile.write({"pid": 1, "port": 1, "token": "x"})  # another server's by now
    server.note_stopping()
    assert "stopping" not in runfile.read()


def test_the_server_stops_even_when_it_cant_write_that_down(tmp_path, monkeypatch):
    """Windows refuses to replace run.json while another program reads it."""
    from wellkept import runfile, server

    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path))
    runfile.write({"pid": os.getpid(), "port": 1, "token": "x"})
    monkeypatch.setattr(runfile, "write", lambda d: (_ for _ in ()).throw(PermissionError("in use")))
    server.note_stopping()


@pytest.fixture
def in_use(monkeypatch, tmp_path):
    """Windows refuses to delete or open a file while another program, such as a virus scanner, looks at it."""
    from wellkept import runfile

    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr("time.sleep", lambda s: None)
    runfile.write({"pid": os.getpid(), "port": 1, "token": "x"})

    def times(name, n):
        real, left = getattr(Path, name), [n]

        def call(self, *a, **k):
            if self.name == "run.json" and left[0]:
                left[0] -= 1
                raise PermissionError(13, "in use")
            return real(self, *a, **k)

        monkeypatch.setattr(Path, name, call)

    return times


def test_run_json_is_removed_and_read_though_another_program_looks_at_it(in_use):
    from wellkept import runfile

    in_use("read_text", 3)
    assert runfile.read()["token"] == "x"
    in_use("unlink", 3)
    runfile.remove()
    assert not runfile.path().exists()


def test_a_server_that_has_ended_is_not_called_busy_when_its_file_stayed(home, stop, monkeypatch):
    """Seen on GitHub's Windows: stop waited 20 seconds for a file nobody was going to delete any more."""
    from wellkept import cli

    monkeypatch.setattr(cli, "_api", lambda *a, **k: {"ok": True})
    code, out = stop(pid=os.getpid(), started="12345")  # that process has ended: this pid is another program's
    assert code == 0 and "wellkept stopped" in out.out and not (home / "run.json").exists()


def test_version_is_what_a_bug_report_asks_for(capsys):
    from wellkept import __version__, cli

    with pytest.raises(SystemExit) as end:
        cli.main(["--version"])
    assert end.value.code == 0 and capsys.readouterr().out == f"wellkept {__version__}\n"


NO_WINDOWS = [OSError(5, "Input/output error"), FileNotFoundError(2, "No such file"), subprocess.TimeoutExpired("cmd.exe", 1), 1]


@pytest.fixture(params=NO_WINDOWS, ids=["interop-broken", "not-on-path", "hangs", "exit-code"])
def no_browser(request, tmp_path, monkeypatch):
    """WSL that can't start a Windows program (seen on a real laptop: OSError 5 from cmd.exe)."""
    from wellkept import cli

    def run(cmd, **kw):
        if isinstance(request.param, int):
            return subprocess.CompletedProcess(cmd, request.param)
        raise request.param

    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path))
    monkeypatch.setenv("WELLKEPT_BROWSER", "cmd")
    monkeypatch.setattr(cli.subprocess, "run", run)
    info = {"port": 1, "token": "the-key", "pid": os.getpid()}
    monkeypatch.setattr(cli, "_running", lambda: info)
    return info


def test_open_gives_the_link_when_the_browser_cant_be_opened(no_browser, capsys):
    from wellkept import cli

    assert cli.main(["open"]) == 1
    out = capsys.readouterr()
    assert "http://127.0.0.1:1/#t=the-key" in out.out
    assert "Opened" not in out.out and "Don't share" in out.out


def test_start_goes_on_when_the_browser_cant_be_opened(no_browser, monkeypatch, capsys):
    """The server runs, so it is no failure, and the warning about chats must still come."""
    from wellkept import cli

    monkeypatch.setattr(cli, "_api", lambda info, method, path, timeout=1.5: {"ok": True} if path == "/api/status" else None)
    monkeypatch.setattr(cli.runfile, "read", lambda: no_browser)
    assert cli.main(["start"]) == 0
    out = capsys.readouterr().out
    assert "http://127.0.0.1:1/#t=the-key" in out and "about to be deleted" in out


def test_the_key_isnt_printed_when_the_browser_opens(monkeypatch, capsys):
    from wellkept import cli

    monkeypatch.setenv("WELLKEPT_BROWSER", "cmd")
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0))
    monkeypatch.setattr(cli, "_running", lambda: {"port": 1, "token": "the-key", "pid": 1})
    assert cli.main(["open"]) == 0
    assert "the-key" not in capsys.readouterr().out


def test_explorers_exit_code_says_nothing(monkeypatch):
    from wellkept import cli

    monkeypatch.setenv("WELLKEPT_BROWSER", "explorer")
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1))
    assert cli.open_browser("http://127.0.0.1:1/") == "explorer"


def test_no_browser_at_all(monkeypatch):
    from wellkept import cli

    monkeypatch.setenv("WELLKEPT_BROWSER", "python")
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: False)
    assert cli.open_browser("http://127.0.0.1:1/") is None
