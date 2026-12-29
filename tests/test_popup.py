"""Windows toasts through powershell.exe (measured). No real popup is shown here."""

import base64
import os
import shutil
import subprocess
import threading
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from wellkept import popup, prefs
from wellkept.procs import powershell


@pytest.fixture(autouse=True)
def own_data(monkeypatch, tmp_path):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))


@pytest.fixture
def ran(monkeypatch):
    calls, done = [], threading.Event()

    def run(cmd, **kw):
        calls.append((cmd, kw))
        done.set()
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(popup.subprocess, "run", run)
    monkeypatch.setattr(popup, "supported", lambda: True)
    return calls, done


def test_text_travels_as_data_never_in_the_command(ran, monkeypatch):
    monkeypatch.setenv("WSLENV", "MINE/p")
    calls, _ = ran
    popup.show('Quotes " & <b> $(calc) سلام', "Needs your approval · WSL", "approval").join(5)
    ((cmd, kw),) = calls
    script = base64.b64decode(cmd[-1]).decode("utf-16-le")
    assert cmd[0] == "powershell.exe" and "calc" not in " ".join(cmd) + script
    assert kw["env"]["WELLKEPT_TITLE"] == 'Quotes " & <b> $(calc) سلام'
    assert kw["env"]["WELLKEPT_BODY"] == "Needs your approval · WSL"
    assert kw["env"]["WSLENV"] == "MINE/p:WELLKEPT_TITLE:WELLKEPT_BODY:WELLKEPT_SOUND"  # the user's own list stays
    assert kw["timeout"]


def test_the_poller_does_not_wait_for_it(monkeypatch):
    go = threading.Event()
    monkeypatch.setattr(popup, "supported", lambda: True)
    monkeypatch.setattr(popup.subprocess, "run", lambda c, **k: (go.wait(5), subprocess.CompletedProcess(c, 0))[1])
    t = popup.show("a", "b", "approval")  # returns while the command still runs
    assert t.is_alive()
    go.set()
    t.join(5)  # or it could outlive the fake and show a real popup


def test_a_failing_powershell_is_logged_not_raised(monkeypatch, capfd):
    done = threading.Event()

    def run(cmd, **kw):
        done.set()
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(popup, "supported", lambda: True)
    monkeypatch.setattr(popup.subprocess, "run", run)
    popup.show("Private title", "b", "approval").join(5)
    assert done.is_set()
    err = capfd.readouterr().err
    assert "popup" in err and "Private title" not in err


def test_other_systems_show_nothing(monkeypatch):
    monkeypatch.setattr(popup, "supported", lambda: False)
    monkeypatch.setattr(popup.subprocess, "run", lambda *a, **k: pytest.fail("ran a command"))
    assert popup.show("a", "b", "approval") is None


def test_sound_follows_the_setting(ran):
    calls, _ = ran
    popup.show("a", "b", "approval").join(5)  # knock, unless you chose otherwise
    for choice in ("doorbell", "windows", "off"):
        prefs.save(sound_approval=choice)
        popup.show("a", "b", "approval").join(5)
    wav = {n: f.read_bytes() for n, f in popup.WAVS.items()}
    assert [(kw["env"]["WELLKEPT_SOUND"], kw["input"]) for _, kw in calls] == [("own", wav["knock"]), ("own", wav["doorbell"]), ("windows", b""), ("off", b"")]


def test_two_popups_at_once_knock_once(monkeypatch):
    calls, go = [], threading.Event()

    def run(cmd, **kw):
        calls.append(kw["env"]["WELLKEPT_SOUND"])
        go.wait(5)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(popup, "supported", lambda: True)
    monkeypatch.setattr(popup.subprocess, "run", run)
    both = [popup.show("a", "b", "approval"), popup.show("c", "d", "approval")]
    while len(calls) < 2:
        both[0].join(0.01)
    go.set()
    [t.join(5) for t in both]
    popup.show("e", "f", "approval").join(5)
    assert sorted(calls[:2]) == ["off", "own"] and calls[2] == "own"


def test_a_missing_sound_file_still_shows_the_popup(ran, monkeypatch, tmp_path):
    calls, _ = ran
    monkeypatch.setitem(popup.WAVS, "knock", tmp_path / "gone.wav")
    popup.show("a", "b", "approval").join(5)
    assert calls[0][1]["env"]["WELLKEPT_SOUND"] == "windows"  # better the usual sound than none


def test_preview_plays_the_asked_one_and_says_if_it_failed(ran, monkeypatch):
    calls, _ = ran
    assert popup.preview("doorbell", "approval") and popup.preview("windows", "approval")
    assert [kw["input"] for _, kw in calls] == [popup.WAVS["doorbell"].read_bytes(), b""]
    monkeypatch.setattr(popup.subprocess, "run", lambda c, **k: subprocess.CompletedProcess(c, 1, b"", b""))
    assert popup.preview("knock", "approval") is False
    monkeypatch.setattr(popup, "supported", lambda: False)
    assert popup.preview("knock", "approval") is False


def test_the_command_fits_on_a_windows_command_line():
    assert len(" ".join(powershell(popup.script()))) < 32_000


def windows(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, cwd="/mnt/c").stdout.strip()


@pytest.mark.skipif(not shutil.which("powershell.exe") or os.name == "nt", reason="needs Windows reachable from WSL")
@pytest.mark.parametrize("sound", ["own", "windows", "off"])
def test_real_powershell_builds_the_popup(sound):
    """Everything but showing it: the logo is a local file, the text is escaped, the sound follows the setting."""
    folder = windows("cmd.exe", "/c", "echo %TEMP%") + "\\wellkept test " + uuid.uuid4().hex[:8]  # a space, as in many user names
    script = popup.script(folder="'" + folder + "'")
    script = script[: script.index("$notifier=")]
    script += "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $x.GetXml(); $logo"
    env = {**os.environ, "WELLKEPT_TITLE": 'Fix "<login>" & سلام', "WELLKEPT_BODY": "Needs your approval · WSL", "WELLKEPT_SOUND": sound, "WSLENV": "WELLKEPT_TITLE:WELLKEPT_BODY:WELLKEPT_SOUND"}
    r = subprocess.run(powershell(script), env=env, capture_output=True, cwd="/mnt/c", timeout=30)
    xml, made = r.stdout.decode().strip().splitlines()
    file = Path(windows("wslpath", "-u", made))
    try:
        assert file.read_bytes() == popup.LOGO.read_bytes()
    finally:
        file.unlink()
        file.parent.rmdir()  # only works when it is empty
    toast = ET.fromstring(xml)
    assert [t.text for t in toast.iter("text")] == ['Fix "<login>" & سلام', "Needs your approval · WSL"]
    image = toast.find(".//image")
    assert image.get("placement") == "appLogoOverride" and image.get("src").startswith("file:///") and " " not in image.get("src")
    audio = toast.find("audio")
    assert (audio.get("src"), audio.get("silent")) == (("ms-winsoundevent:Notification.Default", None) if sound == "windows" else (None, "true"))


@pytest.mark.skipif(not shutil.which("powershell.exe") or os.name == "nt", reason="needs Windows reachable from WSL")
def test_two_popups_at_once_both_get_the_logo():
    """Seen for real: the second one lost the race to copy the logo, had none and left a .tmp file."""
    folder = windows("cmd.exe", "/c", "echo %TEMP%") + "\\wellkept test " + uuid.uuid4().hex[:8]
    script = popup.script(folder="'" + folder + "'")
    script = script[: script.index("$notifier=")] + "$x.GetXml()"
    # Both find no logo, then write: the wait makes the race certain.
    slow = script.replace("[IO.File]::Move(", "Start-Sleep -Milliseconds 1500; [IO.File]::Move(", 1)
    assert slow != script
    both = [subprocess.Popen(powershell(slow), stdout=subprocess.PIPE, cwd="/mnt/c") for _ in range(2)]
    out = [p.communicate(timeout=30)[0].decode() for p in both]
    made = Path(windows("wslpath", "-u", folder))
    names = [f.name for f in made.iterdir()]
    for f in made.iterdir():
        f.unlink()
    made.rmdir()
    assert all("appLogoOverride" in o for o in out)
    assert len(names) == 1 and names[0].endswith(".png")


MODE = "[Windows.UI.Notifications.ToastNotificationManager]::GetDefault().NotificationMode"
PLAY = "$p.PlaySync()"


@pytest.mark.skipif(not shutil.which("powershell.exe") or os.name == "nt", reason="needs Windows reachable from WSL")
@pytest.mark.parametrize(
    "mode,setting,plays",
    [("0", "'Enabled'", True), ("1", "'Enabled'", False), ("2", "'Enabled'", False), ("$null", "'Enabled'", True), ("(1/$zero)", "'Enabled'", True), ("0", "'DisabledForUser'", False)],
    ids=["normal", "priority only", "alarms only", "older Windows without the call", "the call fails", "popups switched off"],
)
def test_real_powershell_keeps_quiet_with_do_not_disturb(mode, setting, plays):
    script = popup.SOUND
    assert MODE in script and "$notifier.Setting" in script and PLAY in script
    script = script.replace(MODE, mode).replace("$notifier.Setting", setting).replace(PLAY, "$p.Load(); 'PLAYS ' + $p.IsLoadCompleted")
    r = subprocess.run(powershell(script), input=popup.WAVS["knock"].read_bytes(), capture_output=True, cwd="/mnt/c", timeout=30)
    assert r.returncode == 0 and r.stdout.decode().strip() == ("PLAYS True" if plays else "")


def test_waiting_for_a_popup_says_whether_it_worked(ran, monkeypatch):
    assert popup.show_now("a", "b", "pinned") is True
    monkeypatch.setattr(popup.subprocess, "run", lambda c, **k: subprocess.CompletedProcess(c, 1, b"", b""))
    assert popup.show_now("a", "b", "pinned") is False
    monkeypatch.setattr(popup, "supported", lambda: False)
    assert popup.show_now("a", "b", "pinned") is False
