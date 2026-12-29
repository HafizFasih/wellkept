"""Is a chat's process still the same one? Start times per home (measured)."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import posix

from wellkept import homes, procs, wsl
from wellkept.homes import Home

PS = shutil.which("powershell.exe")
real_windows = pytest.mark.skipif(not PS or os.name == "nt", reason="needs Windows reachable from WSL")


def linux(root):
    return Home("wsl", "Test on WSL", root, str(root), False, root / ".claude")


def windows(root):
    return Home("windows", "Windows", root, "C:\\Users\\Jane", True, root / ".claude", drive_prefix="/mnt")


@pytest.fixture
def fake_shell(tmp_path):
    """A stand-in for powershell.exe that answers in the same way."""
    made = []

    def make(body, **kw):
        s = procs.Shell([sys.executable, "-u", "-c", body], **kw)
        made.append(s)
        return s

    yield make
    for s in made:
        s.close()


ANSWERS = """
import sys
print("ready 77", flush=True)
for l in sys.stdin:
    for p in l.split():
        if p == "10": print("10 1340")
        if p == "11": print("11 ")
    print(".", flush=True)
"""


@posix
def test_linux_start_time_is_field_22(tmp_path):
    me = os.getpid()
    got = procs.Procs().starts(linux(tmp_path), [me, 999_999_999])
    want = Path(f"/proc/{me}/stat").read_text().rsplit(")", 1)[1].split()[19]
    assert got == {me: want}  # a pid that isn't there is left out = dead


@posix
def test_linux_name_with_brackets_and_spaces(tmp_path):
    exe = tmp_path / "a) S 1 (b"
    shutil.copy("/bin/sh", exe)  # not `sleep`: on newer Ubuntus that is one program that goes by its name
    p = subprocess.Popen([exe, "-c", "read _"], stdin=subprocess.PIPE)
    try:
        time.sleep(0.1)
        got = procs.Procs().starts(linux(tmp_path), [p.pid])[p.pid]
        ticks = os.sysconf("SC_CLK_TCK")
        up = float(Path("/proc/uptime").read_text().split()[0])
        assert abs(up - int(got) / ticks) < 10
    finally:
        p.kill()
        p.wait()


@posix
def test_a_finished_but_unreaped_process_is_dead(tmp_path):
    p = subprocess.Popen(["true"])
    time.sleep(0.2)
    try:
        assert procs.Procs().starts(linux(tmp_path), [p.pid]) == {}
    finally:
        p.wait()


def test_shell_asks_all_pids_at_once_and_stays_open(fake_shell):
    s = fake_shell(ANSWERS)
    assert s.ask([10, 11, 12]) == {10: "1340", 11: ""}  # 11 is there, its start time isn't readable
    first = s.proc.pid
    assert s.ask([12]) == {}
    assert s.proc.pid == first and s.pid == 77


def test_shell_that_hangs_or_dies_is_a_failed_check_not_a_dead_chat(fake_shell):
    s = fake_shell("import time; print('ready 1', flush=True); time.sleep(60)", timeout=0.5)
    t = time.time()
    assert s.ask([10]) is None
    assert time.time() - t < 5 and s.proc is None
    assert fake_shell("print('nonsense')", timeout=2).ask([10]) is None
    assert procs.Shell(["/no/such/program"]).ask([10]) is None


def test_after_a_failure_it_waits_before_trying_again(fake_shell):
    now = [1000.0]
    s = fake_shell("raise SystemExit", timeout=2, now=lambda: now[0])
    assert s.ask([10]) is None
    s.cmd = [sys.executable, "-u", "-c", ANSWERS]
    assert s.ask([10]) is None and s.proc is None  # not started again at once
    now[0] += 61
    assert s.ask([10]) == {10: "1340"}


def test_shell_closes_after_a_minute_without_questions(fake_shell):
    now = [1000.0]
    s = fake_shell(ANSWERS, now=lambda: now[0])
    s.ask([10])
    p = s.proc
    now[0] += 50
    s.tidy()
    assert p.poll() is None
    now[0] += 20
    s.tidy()
    assert p.poll() is not None and s.proc is None


def test_a_closed_shell_never_starts_again(fake_shell):
    s = fake_shell(ANSWERS)
    s.ask([10])
    p = s.proc
    s.close()
    assert p.poll() is not None
    assert s.ask([10]) is None and s.proc is None


def test_wsl_seen_from_windows_reads_proc_through_the_share_only_while_running(tmp_path, monkeypatch):
    (tmp_path / "share/proc/50").mkdir(parents=True)
    (tmp_path / "share/proc/50/stat").write_text("50 (claude) S " + " ".join(str(i) for i in range(4, 40)))
    h = Home("wsl:Ubuntu", "Ubuntu on WSL", tmp_path, "/home/user", False, tmp_path / ".claude", posix_prefix=str(tmp_path / "share"))
    calls = []
    wsl.reset_answer()
    monkeypatch.setattr(homes, "running_distros", lambda: calls.append(1) or ["Ubuntu"])
    p = procs.Procs()
    assert p.awake(h) and p.starts(h, [50, 51]) == {50: "22"}
    assert p.awake(h) and len(calls) == 1  # not twice in one look
    wsl.reset_answer()
    monkeypatch.setattr(homes, "running_distros", lambda: ["Debian"])
    assert procs.Procs().awake(h) is False  # reading it would start WSL
    assert procs.Procs().awake(linux(tmp_path)) is True
    wsl.reset_answer()
    monkeypatch.setattr(homes, "running_distros", lambda: None)
    assert procs.Procs().awake(h) is None  # Windows couldn't say


def test_a_slow_answer_about_running_distros_is_not_asked_again_at_once(monkeypatch, tmp_path):
    h = Home("wsl:Ubuntu", "Ubuntu on WSL", tmp_path, "/home/user", False, tmp_path / ".claude", posix_prefix=str(tmp_path))
    t, calls = [1000.0], []
    monkeypatch.setattr(wsl, "now", lambda: t[0])
    wsl.reset_answer()

    def slow():
        calls.append(1)
        t[0] += 11  # wsl.exe hung until its timeout

    monkeypatch.setattr(homes, "running_distros", slow)
    p = procs.Procs()
    assert p.awake(h) is None and p.awake(h) is None and len(calls) == 1


def alive_on_windows(pid):
    r = subprocess.run([PS, "-NoProfile", "-Command", f"@(Get-Process -Id {pid} -ErrorAction SilentlyContinue).Count"], capture_output=True, text=True, cwd="/mnt/c")
    return r.stdout.strip() == "1"


def gone(pid, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if not alive_on_windows(pid):
            return True
        time.sleep(0.3)
    return False


@real_windows
def test_real_powershell_gives_start_times(tmp_path):
    p = procs.Procs()
    try:
        assert p.starts(windows(tmp_path), [999_999_996]) == {}
        mine = p.shell.pid
        got = p.starts(windows(tmp_path), [mine, 4])
        assert got[mine].isdigit() and len(got[mine]) == 18  # Windows FILETIME, as in procStart
    finally:
        p.close()
    assert gone(mine)


# A real wellkept server whose only home is a fake Windows one with one status file.
SERVER = """
import json, os, sys, threading, time
from pathlib import Path
from wellkept import homes, server
from wellkept.homes import Home
root = Path(sys.argv[1])
homes.detect = lambda: [Home("windows", "Windows", root, "C:\\\\Users\\\\Jane", True, root / ".claude", drive_prefix="/mnt")]
real = server.create_app
def create(*a, **kw):
    app = real(*a, **kw)
    def tell():
        while not app.live.procs.shell.pid: time.sleep(.05)
        (root / "pid.tmp").write_text(str(app.live.procs.shell.pid)); os.replace(root / "pid.tmp", root / "pid")
    threading.Thread(target=tell, daemon=True).start()
    return app
server.create_app = create
def crash():
    while not (root / "go").exists(): time.sleep(.05)
    os._exit(3)
if sys.argv[2] == "exit": threading.Thread(target=crash, daemon=True).start()
server.serve(0)
"""


@real_windows
@pytest.mark.parametrize("how", ["stop", "terminate", "kill", "exit"])
def test_the_open_powershell_ends_with_the_server(tmp_path, how):
    d = tmp_path / ".claude" / "sessions"
    d.mkdir(parents=True)
    (d / "999999996.json").write_text(json.dumps({"pid": 999999996, "sessionId": "e676d9c2-9599-4a77-a4d2-960009baeeac", "cwd": "C:\\x", "version": "2.1.357", "procStart": "1", "status": "busy", "statusUpdatedAt": 1}))
    env = {**os.environ, "WELLKEPT_HOME": str(tmp_path / "wk")}
    srv = subprocess.Popen([sys.executable, "-c", SERVER, str(tmp_path), how], env=env, stdin=subprocess.DEVNULL)
    try:
        end = time.time() + 20
        while not (tmp_path / "pid").exists() and time.time() < end:
            time.sleep(0.1)
        ps = int((tmp_path / "pid").read_text())
        assert alive_on_windows(ps)
        if how == "stop":
            subprocess.run([sys.executable, "-m", "wellkept.cli", "stop"], env=env, check=True, capture_output=True)
        elif how == "exit":  # the process ends at once, no cleanup code runs
            (tmp_path / "go").touch()
        else:
            srv.send_signal({"terminate": signal.SIGTERM, "kill": signal.SIGKILL}[how])
        srv.wait(10)
        assert gone(ps), f"PowerShell {ps} is still running after {how}"
    finally:
        srv.kill()
        srv.wait()


@pytest.mark.skipif(os.name == "nt", reason="ps")
def test_without_proc_a_start_time_still_comes_from_ps(monkeypatch):
    """macOS has no /proc: a dead pid must not look like one we can't judge."""
    monkeypatch.setattr(procs, "_linux_starts", lambda proc, pids: None)
    assert procs.started(999_999_999) is None
    assert procs.started(os.getpid())
