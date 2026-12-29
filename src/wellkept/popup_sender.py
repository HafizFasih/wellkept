"""Popups that come from "wellkept", with its logo, instead of "Windows PowerShell".

One key in the user's own part of the registry (HKCU, no admin) names the sender; no Start Menu shortcut.
preview -> confirm -> apply, and switching back is the undo. Measured:
- Windows remembers a sender from its first popup, so the key is whole, with the logo in place, before our
  id is ever used (popup.SENDER checks that for every popup).
- It remembers the logo too, so each logo has its own id, and the switch takes the older ones away.
- Windows adds keys of its own for each sender, at times only later. They go too when it is switched off."""

import base64
import json
import subprocess
import sys

from wellkept import popup, writes
from wellkept.procs import powershell, windows_cwd

KIND = "popup-sender"
THEIRS = ("Notifications\\Settings", "PushNotifications\\Backup")  # Windows' own, one key per sender

READ = r"""
$ErrorActionPreference='Stop'
$key='@KEY@'; $dir=@FOLDER@; $logo=Join-Path $dir 'popup-logo-@HASH@.png'
function Logos { Get-ChildItem -LiteralPath $dir -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^popup-logo-[0-9a-f]{8}\.png$' } | ForEach-Object { $_.FullName } }
""" + popup.STATE + r"""
# $made: what else goes with an Undo. Windows' own keys for our senders, then our keys for older logos.
# Only names are read: opening the keys (Get-ChildItem) fails on one of another app's that is locked.
function Names($at){ if(Test-Path -LiteralPath $at){ (Get-Item -LiteralPath $at).GetSubKeyNames() | Where-Object { $_ -match '@OURS@' } } }
$senders=Split-Path $key
$foreign=@(Names $senders | Where-Object { (State "$senders\$_") -eq 'other' })  # changed by someone else: left alone
$made=@(foreach($p in @(@THEIRS@)){ Names $p | Where-Object { $_ -notin $foreign } | ForEach-Object { "$p\$_" } })
$made+=@(Names $senders | Where-Object { $_ -notin $foreign -and $_ -ne '@ID@' } | ForEach-Object { "$senders\$_" })
$state=State
"""

# The name comes last: until then no popup uses the key.
ON = r"""
if($state -eq 'powershell'){
""" + popup.COPY_LOGO + r"""
  if(-not (Test-Path -LiteralPath $logo)){ throw 'no logo' }
  $new=-not (Test-Path -LiteralPath $key)
  try{
    if($new){ $null=New-Item -Path $key -Force }
    $null=New-ItemProperty -LiteralPath $key -Name IconUri -Value $logo -PropertyType String -Force
    $null=New-ItemProperty -LiteralPath $key -Name DisplayName -Value 'wellkept' -PropertyType String -Force
  }catch{ if($new -and (Test-Path -LiteralPath $key)){ Remove-Item -LiteralPath $key -Recurse }; throw }
  $state=State
}
if($state -eq 'wellkept'){
  $old=@($made | Where-Object { (Split-Path $_ -Leaf) -ne '@ID@' })
  $old | ForEach-Object { Remove-Item -LiteralPath $_ -Recurse }
  $made=@($made | Where-Object { $_ -notin $old })
}
"""

# Ours goes last: if Windows' own can't be removed, the Settings page still offers Undo.
OFF = r"""
if($state -ne 'other'){
  foreach($p in @($made)+$key){ if($p -and (Test-Path -LiteralPath $p)){ Remove-Item -LiteralPath $p -Recurse } }
  $made=@(); $state=State
}
"""

# For `wellkept uninstall`: the logo too, and its folder when nothing else is in it.
GONE = OFF + r"""
if($state -ne 'other'){
  Logos | ForEach-Object { Remove-Item -LiteralPath $_ }
  if((Test-Path -LiteralPath $dir) -and -not @(Get-ChildItem -LiteralPath $dir -Force)){ Remove-Item -LiteralPath $dir }
}
"""

# As base64: a user name can hold any letter, and the console's own encoding would lose it.
ANSWER = r"""
[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -Compress @{state=$state; key=(Test-Path -LiteralPath $key); has=@($has); icon=$logo; made=@($made); logos=@(Logos)})))
"""


def script(what: str) -> str:
    theirs = ",".join(f"'{popup.REG}\\Microsoft\\Windows\\CurrentVersion\\{x}'" for x in THEIRS)
    return popup.fill(READ + {"read": "", "on": ON, "off": OFF, "gone": GONE}[what] + ANSWER).replace("@THEIRS@", theirs).replace("@OURS@", popup.OURS)


def _ask(what: str) -> dict | None:
    """None: it didn't work, or Windows didn't answer."""
    try:
        r = subprocess.run(powershell(script(what)), cwd=windows_cwd(), capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode == 0:
            return json.loads(base64.b64decode(r.stdout.split()[-1]))
        print(f"wellkept: the popup's sender: exit code {r.returncode}", file=sys.stderr, flush=True)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as e:
        print(f"wellkept: the popup's sender: {type(e).__name__}", file=sys.stderr, flush=True)
    return None


def state() -> str | None:
    """Who the next popup comes from: "wellkept" or "powershell". None: no popups here, or no answer."""
    now = _ask("read") if popup.supported() else None
    return now and ("wellkept" if now["state"] == "wellkept" else "powershell")


def _shown(path: str) -> str:
    return path.replace("HKCU:", "HKEY_CURRENT_USER", 1)


def preview(store: writes.ConfirmStore, on: bool) -> dict:
    if not popup.supported():
        raise writes.WriteRefused("This system has no Windows popups.")
    now = _ask("read")
    if now is None:
        raise writes.WriteRefused("Windows didn't answer. Try again.", "no-answer")
    if now["state"] == "other":
        raise _foreign()
    if now["state"] == "wellkept" if on else not (now["key"] or now["made"]):
        raise writes.WriteRefused("It is like that already.", "same")
    if on:
        diff = ["+" + _shown(popup.key()), "+DisplayName = wellkept", f"+IconUri = {now['icon']}"]
        diff += ["-" + _shown(p) for p in now["made"] if not p.endswith("\\" + popup.ID)]  # an older logo's
    else:
        diff = ["-" + x for x in ([_shown(popup.key()), *now["has"]] if now["key"] else []) + [_shown(p) for p in now["made"]]]
    return {"confirm_id": store.issue(KIND, {"on": on}), "diff": diff}


def _foreign() -> writes.WriteRefused:
    return writes.WriteRefused(f"There is something in {_shown(popup.key())} that wellkept didn't write, so it leaves that key alone.", "changed")


def apply(store: writes.ConfirmStore, confirm_id: str) -> dict:
    on = store.take(confirm_id, KIND)["on"]
    now = _ask("on" if on else "off") or _ask("read")  # perhaps only the answer got lost
    if now is None:
        raise writes.WriteRefused("Windows didn't answer, so wellkept can't say whether it changed. Try again.", "no-answer")
    if now["state"] == "other":
        raise _foreign()
    if on and now["state"] != "wellkept":
        raise writes.WriteRefused("Windows didn't take the change. " + ("Popups still come from Windows PowerShell." if now["key"] else "Nothing was changed."), "failed")
    if not on and (now["key"] or now["made"]):
        raise writes.WriteRefused("Windows didn't finish removing it. Try again.", "failed")
    return {"sender": now["state"]}


def remove_traces() -> None:
    now = _ask("gone") or _ask("read")
    if now is None:
        raise writes.WriteRefused("Windows didn't answer, so wellkept can't say whether the popup's name and logo are gone.", "no-answer")
    if now["key"] or now["made"] or now["logos"]:
        raise writes.WriteRefused("Windows didn't remove all of the popup's name and logo. Try again.", "failed")
