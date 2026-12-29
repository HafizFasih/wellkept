"""A desktop notification: a Windows toast through powershell.exe. No network, nothing to install (measured).

Windows decides whether it is shown: with Do Not Disturb on, it goes quietly to the notification
centre. wellkept plays its own sounds itself, so it asks Windows first and stays quiet then too."""

import base64
import hashlib
import os
import shutil
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path

from wellkept import own_sound, prefs
from wellkept.procs import powershell, windows_cwd

LOGO = Path(__file__).parent / "assets" / "popup-logo.png"
NAMES = ["WELLKEPT_TITLE", "WELLKEPT_BODY", "WELLKEPT_SOUND"]
WAVS = {n: LOGO.with_name(f"{n}.wav") for n in ("knock", "doorbell", "chime", "bell", "drop", "low")}  # made by scripts/make_sounds.py
FOLDER = "(Join-Path $env:USERPROFILE '.wellkept')"

# Who a popup comes from. Windows remembers a sender from its first popup, for good: one sent before our
# key is complete would show the bare id without a logo ever after (measured). So ours is used only while
# the key (made by popup_sender.py, after a confirm) is whole; else PowerShell's own name.
# The id ends in a code made from the logo, so a new logo is a new sender without anyone thinking of it.
HASH = hashlib.sha256(LOGO.read_bytes()).hexdigest()[:8]
ID = f"Wellkept.LocalDashboard.{HASH}"
OURS = r"^Wellkept\.LocalDashboard(\.[0-9a-f]{8})?$"  # this one and those of older logos
REG = "HKCU:\\Software"

# The one check for the popup and for the Settings page. "wellkept": the key is whole and its logo is there.
# "other": something in it isn't from us, so it is neither used nor removed.
STATE = r"""
function State($at='@KEY@') {
  $script:has=@()
  if(-not (Test-Path -LiteralPath $at)){ return 'powershell' }
  $k=Get-Item -LiteralPath $at; $names=@($k.GetValueNames())
  $script:has=@($names | ForEach-Object { "$_ = $($k.GetValue($_))" })
  if($k.SubKeyCount -or @($names | Where-Object { $_ -notin 'DisplayName','IconUri' })){ return 'other' }
  $name=$k.GetValue('DisplayName'); $pic=$k.GetValue('IconUri')
  if(($null -ne $name -and $name -cne 'wellkept') -or ($null -ne $pic -and $pic -notmatch '\\popup-logo-[0-9a-f]{8}\.png$')){ return 'other' }
  if($name -and $pic -and (Test-Path -LiteralPath $pic)){ return 'wellkept' }
  return 'powershell'
}
"""

SENDER = STATE + r"""
$from='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
try{ if((State) -eq 'wellkept'){ $from='@ID@' } }catch{}
"""

# A toast can only show a picture from a Windows drive, so the logo is copied once to the Windows
# user's own .wellkept folder.
COPY_LOGO = r"""
  if(-not (Test-Path -LiteralPath $logo)){
    $null=[IO.Directory]::CreateDirectory($dir); $tmp="$logo.$PID.tmp"
    [IO.File]::WriteAllBytes($tmp,[Convert]::FromBase64String('@LOGO@'))
    try{ [IO.File]::Move($tmp,$logo) }catch{ [IO.File]::Delete($tmp) }  # another popup was first: its copy is the same
  }
"""

SCRIPT = r"""
$null=[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
$null=[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]
$x=[Windows.Data.Xml.Dom.XmlDocument]::new()
$x.LoadXml('<toast><visual><binding template="ToastGeneric"><text/><text/></binding></visual><audio/></toast>')
$t=$x.GetElementsByTagName('text')
$null=$t.Item(0).AppendChild($x.CreateTextNode($env:WELLKEPT_TITLE))
$null=$t.Item(1).AppendChild($x.CreateTextNode($env:WELLKEPT_BODY))
$a=$x.GetElementsByTagName('audio').Item(0)
if($env:WELLKEPT_SOUND -eq 'windows'){ $a.SetAttribute('src','ms-winsoundevent:Notification.Default') } else { $a.SetAttribute('silent','true') }
# Without the logo the popup is still shown.
try{
  $dir=@FOLDER@; $logo=Join-Path $dir 'popup-logo-@HASH@.png'""" + COPY_LOGO + r"""  $i=$x.CreateElement('image'); $i.SetAttribute('placement','appLogoOverride'); $i.SetAttribute('src',([Uri]$logo).AbsoluteUri); $i.SetAttribute('alt','wellkept')
  $null=$x.GetElementsByTagName('binding').Item(0).AppendChild($i)
}catch{}
$n=[Windows.UI.Notifications.ToastNotification]::new($x); $n.Group='wellkept'
""" + SENDER + r"""
$notifier=[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($from)
$notifier.Show($n)
"""

# The sound arrives on standard input, so no file is needed on the Windows side.
READ = r"""
$wav=[IO.MemoryStream]::new(); [Console]::OpenStandardInput().CopyTo($wav); $wav.Position=0
"""

# Anything but "Unrestricted" (0) means Do Not Disturb. Windows only answers from Windows 11 22H2 on;
# before that the mode is $null and the sound plays.
SOUND = r"""
$null=[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
$quiet=$false
try{ $quiet=$notifier.Setting -ne 'Enabled' }catch{}
try{ $mode=[Windows.UI.Notifications.ToastNotificationManager]::GetDefault().NotificationMode; if($null -ne $mode -and [int]$mode -ne 0){ $quiet=$true } }catch{}
""" + READ + r"""
if($wav.Length -and -not $quiet){ $p=[Media.SoundPlayer]::new($wav); $p.PlaySync() }
"""

# The play button was pressed on purpose, so it plays whatever the mode.
PREVIEW = READ + r"""
$ErrorActionPreference='Stop'
if($wav.Length){ $p=[Media.SoundPlayer]::new($wav) }
else{ $p=[Media.SoundPlayer]::new((Get-ItemProperty 'HKCU:\AppEvents\Schemes\Apps\.Default\Notification.Default\.Current').'(default)') }
$p.PlaySync()
"""

_playing = threading.Lock()  # two chats waiting at once: one knock, not a clatter


@lru_cache
def supported() -> bool:
    return shutil.which("powershell.exe") is not None


def key() -> str:
    return f"{REG}\\Classes\\AppUserModelId\\{ID}"


def fill(template: str, folder: str | None = None) -> str:
    parts = {"FOLDER": folder or FOLDER, "HASH": HASH, "LOGO": base64.b64encode(LOGO.read_bytes()).decode(), "KEY": key(), "ID": ID}
    for name, value in parts.items():
        template = template.replace(f"@{name}@", value)
    return template


def script(folder: str | None = None) -> str:
    return fill(SCRIPT, folder)


def _file(sound: str, kind: str) -> Path:
    return own_sound.path(kind) if sound == "yours" else WAVS[sound]


def _run(script: str, wav: bytes, env: dict[str, str] | None = None) -> str | None:
    """None when it worked, else what went wrong."""
    try:
        r = subprocess.run(
            powershell(script), env=env, cwd=windows_cwd(), input=wav, capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return f"exit code {r.returncode}" if r.returncode else None
    except (OSError, subprocess.SubprocessError) as e:
        return type(e).__name__


def show(title: str, body: str, kind: str) -> threading.Thread | None:
    """Show it in the background: it takes about 0.4 s, and as long as its sound."""
    if not supported():
        return None
    t = threading.Thread(target=show_now, args=(title, body, kind), daemon=True)
    t.start()
    return t


def show_now(title: str, body: str, kind: str) -> bool:
    """`kind`: which popup (prefs.KINDS), for its sound. The text goes in as data, never as code. False: it failed."""
    if not supported():
        return False
    sound, wav = prefs.get(f"sound_{kind}"), b""
    ours = sound == "yours" or sound in WAVS  # we play it, not Windows
    mine = ours and _playing.acquire(blocking=False)
    try:
        if mine:
            try:
                sound, wav = "own", _file(sound, kind).read_bytes()
            except OSError:
                sound = "windows"
        elif ours:
            sound = "off"
        env = {**os.environ, **dict(zip(NAMES, (title, body, sound)))}
        env["WSLENV"] = ":".join([x for x in [os.environ.get("WSLENV")] if x] + NAMES)  # what WSL hands over to Windows
        problem = _run(script() + SOUND, wav, env)
    finally:
        if mine:
            _playing.release()
    if problem:  # without the chat's title
        print(f"wellkept: the popup could not be shown ({problem})", file=sys.stderr, flush=True)
    return not problem


def preview(sound: str, kind: str) -> bool:
    """Play one sound now, through the same speakers and the same way as a popup's. False: it didn't play."""
    if not supported():
        return False
    try:
        wav = b"" if sound == "windows" else _file(sound, kind).read_bytes()
    except OSError:
        return False
    with _playing:
        return _run(PREVIEW, wav) is None
