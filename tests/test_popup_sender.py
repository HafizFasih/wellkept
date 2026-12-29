"""Popups that come from "wellkept". Windows remembers a sender from its very first popup (measured),
so our id may never be used before its registry key is complete. No popup is shown here, and the real
key is never touched: everything happens under a scratch key that each test takes away again."""

import hashlib
import os
import shutil
import subprocess
import uuid

import pytest
from fastapi.testclient import TestClient

from wellkept import popup, popup_sender
from wellkept.procs import powershell, windows_cwd
from wellkept.server import create_app
from wellkept.writes import ConfirmStore, WriteRefused

real = pytest.mark.skipif(not shutil.which("powershell.exe"), reason="needs Windows")
PS = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"


def ps(script):
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}  # PowerShell 7's own path hides Get-Acl from this one
    r = subprocess.run(powershell("$ErrorActionPreference='Stop'\n" + script), capture_output=True, text=True, cwd=windows_cwd(), timeout=30, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip().splitlines()


@pytest.fixture
def reg(monkeypatch):
    root = "HKCU:\\Software\\wellkept-test-" + uuid.uuid4().hex
    folder = f"(Join-Path $env:TEMP 'wellkept test {root[-8:]}')"  # a space, as in many user names
    monkeypatch.setattr(popup, "REG", root)
    monkeypatch.setattr(popup, "FOLDER", folder)
    yield root
    ps(f"foreach($p in '{root}',{folder}){{ if(Test-Path -LiteralPath $p){{ Remove-Item -LiteralPath $p -Recurse }} }}")


def key(root):
    return f"{root}\\Classes\\AppUserModelId\\{popup.ID}"


def chosen():
    """The sender the next popup would use."""
    s = popup.script()
    return ps(s[: s.index("$notifier=")] + "$from")[-1]


def switch(on):
    store = ConfirmStore()
    return popup_sender.apply(store, popup_sender.preview(store, on)["confirm_id"])


@real
def test_on_and_undo_leave_nothing_behind(reg):
    assert popup_sender.state() == "powershell" and chosen() == PS
    assert switch(True) == {"sender": "wellkept"}
    assert popup_sender.state() == "wellkept" and chosen() == popup.ID
    name, icon, there = ps(f"$k=Get-Item '{key(reg)}'; $k.GetValue('DisplayName'); $k.GetValue('IconUri'); Test-Path -LiteralPath $k.GetValue('IconUri')")
    assert name == "wellkept" and icon.endswith(".png") and there == "True"  # the logo is there before the first popup
    # What Windows adds by itself for a sender, and another app's.
    made = [f"{reg}\\Microsoft\\Windows\\CurrentVersion\\{x}" for x in ("Notifications\\Settings", "PushNotifications\\Backup")]
    ps("".join(f"$null=New-Item '{m}\\{i}' -Force; $null=New-ItemProperty '{m}\\{i}' -Name x -Value 1;" for m in made for i in (popup.ID, "Other.App")))
    assert switch(False) == {"sender": "powershell"}
    left = ps(f"Get-ChildItem '{reg}' -Recurse | % PSChildName")
    assert popup.ID not in left and left.count("Other.App") == 2
    assert chosen() == PS


def old_sender(reg, old, extra=""):
    """A sender from before the logo changed: our key, and what Windows added for it."""
    k = f"{reg}\\Classes\\AppUserModelId\\{old}"
    theirs = f"{reg}\\Microsoft\\Windows\\CurrentVersion\\Notifications\\Settings\\{old}"
    ps(f"$null=New-Item '{k}' -Force; $null=New-ItemProperty '{k}' -Name DisplayName -Value wellkept; $null=New-ItemProperty '{k}' -Name IconUri -Value 'C:\\x\\popup-logo-00000000.png'; $null=New-Item '{theirs}' -Force;{extra.format(k=k)}")
    return k, theirs


def test_a_new_logo_gets_a_new_id():
    """Windows remembers a sender's logo for good, so the id follows the picture by itself."""
    assert popup.ID == "Wellkept.LocalDashboard." + hashlib.sha256(popup.LOGO.read_bytes()).hexdigest()[:8]


@real
@pytest.mark.parametrize("old", ["Wellkept.LocalDashboard", "Wellkept.LocalDashboard.0123abcd"])
@pytest.mark.parametrize("on", [True, False])
def test_the_sender_of_an_older_logo_goes_with_the_switch(reg, old, on):
    made = old_sender(reg, old)
    ps(f"$null=New-Item '{reg}\\Classes\\AppUserModelId\\Wellkept.LocalDashboard.Other' -Force")  # not one of ours
    assert popup_sender.state() == "powershell" and chosen() == PS  # the old logo is not used any more
    store = ConfirmStore()
    p = popup_sender.preview(store, on)
    assert all("-" + popup_sender._shown(k) in p["diff"] for k in made)  # shown before it happens
    popup_sender.apply(store, p["confirm_id"])
    left = ps(f"Get-ChildItem '{reg}' -Recurse | % PSChildName")
    assert old not in left and "Wellkept.LocalDashboard.Other" in left and (popup.ID in left) is on


@real
def test_an_older_sender_someone_else_changed_is_left_alone(reg):
    k, theirs = old_sender(reg, "Wellkept.LocalDashboard", " $null=New-ItemProperty '{k}' -Name CustomActivator -Value x")
    assert switch(True) == {"sender": "wellkept"}
    assert ps(f"Test-Path '{k}'; Test-Path '{theirs}'") == ["True", "True"]


@real
def test_another_apps_locked_key_does_not_stop_the_switch(reg):
    """From /code-review: the older senders are looked for by name, so no other app's key is ever opened."""
    path = f"{reg}\\Microsoft\\Windows\\CurrentVersion\\Notifications\\Settings\\Other.App"
    rule = "$r=[Security.AccessControl.RegistryAccessRule]::new([Security.Principal.WindowsIdentity]::GetCurrent().User,'ReadKey','Deny');"
    ps(f"$null=New-Item '{path}' -Force; {rule} $a=Get-Acl '{path}'; $a.AddAccessRule($r); Set-Acl '{path}' $a")
    try:
        assert ps(f"try{{ $null=Get-Item '{path}'; 'open' }}catch{{ 'locked' }}") == ["locked"]
        assert popup_sender.state() == "powershell"
        assert switch(True) == {"sender": "wellkept"} and switch(False) == {"sender": "powershell"}
    finally:  # or the scratch key can't be taken away
        ps(f"Add-Type -Namespace W -Name R -MemberDefinition '[DllImport(\"advapi32.dll\",CharSet=CharSet.Unicode)] public static extern int RegOpenKeyEx(IntPtr h,string s,int o,int a,out IntPtr r); [DllImport(\"advapi32.dll\")] public static extern int RegSetKeySecurity(IntPtr h,int i,byte[] d);'; "
           f"$h=[IntPtr]::Zero; $e=[W.R]::RegOpenKeyEx([IntPtr]::new(-2147483647),'{path[6:]}',0,0x40000,[ref]$h); if($e){{ throw $e }}; "
           f"$s=(Get-Acl '{reg}').GetSecurityDescriptorBinaryForm(); $e=[W.R]::RegSetKeySecurity($h,4,$s); if($e){{ throw $e }}")


@real
def test_a_half_written_key_is_never_used_and_can_be_completed(reg):
    ps(f"$null=New-Item '{key(reg)}' -Force; $null=New-ItemProperty '{key(reg)}' -Name DisplayName -Value wellkept")
    assert chosen() == PS and popup_sender.state() == "powershell"
    assert switch(True) == {"sender": "wellkept"} and chosen() == popup.ID


@real
def test_a_key_someone_else_changed_is_left_alone(reg):
    store = ConfirmStore()
    switch(True)
    early = popup_sender.preview(store, False)  # it changes between the preview and the yes
    ps(f"$null=New-ItemProperty '{key(reg)}' -Name CustomActivator -Value x")
    with pytest.raises(WriteRefused, match="didn't write"):
        popup_sender.apply(store, early["confirm_id"])
    for on in (True, False):
        with pytest.raises(WriteRefused, match="didn't write"):
            popup_sender.preview(store, on)
    assert ps(f"(Get-Item '{key(reg)}').GetValueNames() -join ','") == ["IconUri,DisplayName,CustomActivator"]


@real
@pytest.mark.parametrize("change", [
    "$null=New-ItemProperty '{k}' -Name CustomActivator -Value x",
    "Set-ItemProperty '{k}' -Name IconUri -Value 'C:\\Windows\\other.png'",
    "Set-ItemProperty '{k}' -Name IconUri -Value 'C:\\Windows\\popup-logo-00000000.png'",  # ours, but the file is gone
])
def test_the_popup_and_the_bell_always_agree(reg, change):
    switch(True)
    ps(change.format(k=key(reg)))
    assert (chosen(), popup_sender.state()) == (PS, "powershell")


@real
def test_an_undo_that_stopped_halfway_can_be_finished(reg):
    """Also a key that Windows adds only after the Undo."""
    switch(True)
    late = f"{reg}\\Microsoft\\Windows\\CurrentVersion\\PushNotifications\\Backup\\{popup.ID}"
    ps(f"Remove-Item '{key(reg)}'; $null=New-Item '{late}' -Force")
    assert switch(False) == {"sender": "powershell"}
    assert ps(f"Test-Path '{late}'") == ["False"]
    with pytest.raises(WriteRefused, match="like that already"):
        popup_sender.preview(ConfirmStore(), False)


@real
@pytest.mark.parametrize("other", [False, True])
def test_uninstall_takes_the_key_and_our_logo_but_nothing_else(reg, other):
    switch(True)
    if other:  # the other install's data is in the same folder
        ps(f"[IO.File]::WriteAllText((Join-Path {popup.FOLDER} 'index.db'),'x'); [IO.File]::WriteAllText((Join-Path {popup.FOLDER} 'popup-logo-mine.png'),'x')")
    popup_sender.remove_traces()
    left = ps(f"Test-Path '{key(reg)}'; if(Test-Path {popup.FOLDER}){{ Get-ChildItem {popup.FOLDER} | % Name }}else{{ 'no folder' }}")
    assert left == ["False", *(["index.db", "popup-logo-mine.png"] if other else ["no folder"])]


def test_our_own_key_goes_last_so_undo_stays_offered():
    s = popup_sender.script("off")
    assert "@($made)+$key" in s


@real
def test_without_a_logo_nothing_is_registered(reg, monkeypatch):
    """Windows would remember the sender without it."""
    monkeypatch.setattr(popup, "FOLDER", "(Join-Path $env:WINDIR 'notepad.exe\\x')")
    with pytest.raises(WriteRefused, match="Nothing was changed"):
        switch(True)
    assert ps(f"Test-Path '{reg}'") == ["False"]


def test_only_the_users_own_part_of_the_registry():
    for s in (popup.script(), popup_sender.script("read"), popup_sender.script("on"), popup_sender.script("off")):
        assert "HKCU:\\Software" in s and "HKLM" not in s and "RunAs" not in s
        assert len(" ".join(powershell(s))) < 32_000


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr(popup, "supported", lambda: True)
    monkeypatch.setattr(popup, "REG", "HKCU:\\Software\\wellkept-test-never")
    did = []
    now = {"state": "powershell", "icon": "C:\\Users\\Jane Doe\\.wellkept\\popup-logo-1.png", "made": [], "key": False}

    def ask(what):
        did.append(what)
        if what != "read":
            now["state"] = {"on": "wellkept", "off": "powershell"}[what]
            now.update(key=what == "on", has=["DisplayName = wellkept"] if what == "on" else [])
        return dict(now)

    monkeypatch.setattr(popup_sender, "_ask", ask)
    c = TestClient(create_app("tok", 1234, homes=[], db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:1234")
    c.headers.update({"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"})
    c.did = did
    return c


def test_nothing_is_written_before_the_confirm(web):
    assert web.get("/api/live/sender").json() == {"sender": "powershell"}
    p = web.post("/api/live/sender/preview", json={"on": True}).json()
    assert set(web.did) == {"read"}
    assert any("HKEY_CURRENT_USER" in x and popup.ID in x for x in p["diff"])
    assert "+DisplayName = wellkept" in p["diff"] and "+IconUri = C:\\Users\\Jane Doe\\.wellkept\\popup-logo-1.png" in p["diff"]
    assert web.post("/api/live/sender/apply", json={"confirm_id": "made-up"}).status_code == 409
    assert web.post("/api/live/sender/apply", json={"confirm_id": p["confirm_id"]}).json() == {"sender": "wellkept"}
    assert web.post("/api/live/sender/apply", json={"confirm_id": p["confirm_id"]}).status_code == 409  # once
    assert web.did.count("on") == 1
    p = web.post("/api/live/sender/preview", json={"on": False}).json()
    assert "-DisplayName = wellkept" in p["diff"] and "off" not in web.did


def test_systems_without_popups_have_no_sender(web, monkeypatch):
    monkeypatch.setattr(popup, "supported", lambda: False)
    assert web.get("/api/live/sender").json() == {"sender": None}
    assert web.post("/api/live/sender/preview", json={"on": True}).status_code == 409
    assert web.did == []


def test_a_silent_windows_is_said_not_guessed(monkeypatch):
    monkeypatch.setattr(popup, "supported", lambda: True)

    def run(*a, **k):
        raise subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(popup_sender.subprocess, "run", run)
    assert popup_sender.state() is None
    with pytest.raises(WriteRefused, match="didn't answer"):
        popup_sender.preview(ConfirmStore(), True)


@pytest.mark.parametrize("after, says", [
    ({"state": "wellkept", "key": True, "icon": "x", "made": []}, None),  # it was written, only the answer got lost
    ({"state": "powershell", "key": False, "icon": "x", "made": []}, "Nothing was changed"),
    (None, "can't say"),
])
def test_a_lost_answer_is_looked_up_again(monkeypatch, after, says):
    monkeypatch.setattr(popup, "supported", lambda: True)
    first = {"state": "powershell", "key": False, "icon": "x", "made": []}
    answers = iter([first, None, after])
    monkeypatch.setattr(popup_sender, "_ask", lambda what: next(answers))
    if says is None:
        assert switch(True) == {"sender": "wellkept"}
    else:
        with pytest.raises(WriteRefused, match=says):
            switch(True)
