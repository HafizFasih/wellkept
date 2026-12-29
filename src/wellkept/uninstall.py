"""`wellkept uninstall`: asks about everything first, then does it. What there is to remove: features/uninstall.py.

Until the last yes nothing changes. Then: stop our server, take out what was picked, uninstall the program,
and wellkept's own folder last. If one step fails, the later ones don't happen.
On Windows a helper does the last two, after this program has closed."""

import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from wellkept import homes as homes_mod
from wellkept import runfile, writes, wsl
from wellkept.features import uninstall as parts
from wellkept.procs import powershell

WINDOWS = os.name == "nt"
BY_HAND = "uv tool uninstall wellkept"

# On Windows a program that runs can't be deleted, and uv then stops halfway and breaks it (measured). So this
# one closes, and the helper waits until its files are free. If they stay in use, uv isn't started at all.
# wellkept's folder can hold the only copy of a chat: it goes last, and only after uv said it succeeded.
# Wipe removes a link itself, never what it points to. \\?\ is for paths over 260 letters.
HELPER = r"""
$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'
function Say($text){
  try{ [IO.File]::WriteAllText($env:WELLKEPT_LOG,"$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')`r`n$text`r`n") }catch{}
  [Console]::Out.WriteLine("`n$text`nPress Enter for a new prompt.")
}
function Wipe($path){
  $is=[IO.File]::GetAttributes($path)
  if($is -band [IO.FileAttributes]::ReadOnly){ [IO.File]::SetAttributes($path,[IO.FileAttributes]([int]$is -band -bnot 1)) }
  if($is -band [IO.FileAttributes]::Directory){
    if(-not ($is -band [IO.FileAttributes]::ReparsePoint)){ foreach($x in [IO.Directory]::GetFileSystemEntries($path)){ Wipe $x } }
    [IO.Directory]::Delete($path,$false)
  }else{
    [IO.File]::Delete($path)
  }
}
$hand='Run it by hand: uv tool uninstall wellkept'
$kept=if($env:WELLKEPT_DELETE){ "`n$env:WELLKEPT_FOLDER is still there." }else{ '' }
try{
  $end=(Get-Date).AddSeconds(@SECONDS@); $busy=$null
  foreach($f in $env:WELLKEPT_FILES.Split('|')){
    while(-not $busy -and (Test-Path -LiteralPath $f)){
      try{ [IO.File]::Open($f,'Open','ReadWrite','None').Close(); break }
      catch{ if((Get-Date) -gt $end){ $busy=$f }else{ Start-Sleep -Milliseconds 100 } }
    }
  }
  if($busy){ Say "wellkept is still in use ($busy), so it wasn't uninstalled. Close it first. $hand$kept"; return }
  $global:LASTEXITCODE=$null; $ErrorActionPreference='Continue'
  $said=& $env:WELLKEPT_UV tool uninstall wellkept --offline 2>&1 | ForEach-Object { "$_" }
  $code=$LASTEXITCODE; $ErrorActionPreference='Stop'
  if($code -ne 0){ Say "The uninstall failed: $said`n$hand$kept"; return }
}catch{ Say "The uninstall failed: $_`n$hand$kept"; return }
$text="$said`nwellkept is uninstalled."
if($env:WELLKEPT_DELETE){
  $failed=@()
  foreach($p in $env:WELLKEPT_DELETE.Split('|')){
    try{ Wipe "\\?\$p" }
    catch [IO.FileNotFoundException],[IO.DirectoryNotFoundException]{}
    catch{ $failed+="$p ($($_.Exception.GetBaseException().Message))" }
  }
  if($failed){ $text+="`nCouldn't delete: $($failed -join ', ')" }
  else{
    try{
      if([IO.Directory]::GetFileSystemEntries($env:WELLKEPT_FOLDER)){ $text+="`nDeleted wellkept's files. $env:WELLKEPT_FOLDER stays, with what isn't wellkept's." }
      else{ [IO.Directory]::Delete($env:WELLKEPT_FOLDER,$false); $text+="`nDeleted $env:WELLKEPT_FOLDER" }
    }catch{ $text+="`n$env:WELLKEPT_FOLDER is empty, but couldn't be deleted." }
  }
}
Say $text
"""


def how() -> str | None:
    """"uv" when this wellkept is a uv tool. None: it runs from a folder, or was installed another way."""
    try:
        receipt = tomllib.loads((Path(sys.prefix) / "uv-receipt.toml").read_text(encoding="utf-8"))
        return "uv" if any(r.get("name") == "wellkept" for r in receipt["tool"]["requirements"]) else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def stop() -> bool:
    from wellkept import cli

    return cli.cmd_stop(None) == 0


def _programs() -> list[str]:
    """Every program file uv will delete."""
    receipt = tomllib.loads((Path(sys.prefix) / "uv-receipt.toml").read_text(encoding="utf-8"))
    points = [e["install-path"] for e in receipt["tool"].get("entrypoints", []) if isinstance(e, dict) and "install-path" in e]
    return points + [str(p) for p in (Path(sys.prefix) / "Scripts").glob("*.exe")]


def program(delete: parts.Folder | None = None) -> bool:
    """Uninstalls the program. On Windows a helper does it, and then deletes this folder's own files too."""
    uv = shutil.which("uv")
    if uv is None:
        print(f"wellkept can't find uv, so the program itself is still there. Remove it with: {BY_HAND}")
        return False
    if WINDOWS:
        log = Path(tempfile.gettempdir()) / "wellkept-uninstall.txt"
        try:
            log.write_text(f"The uninstall has not finished. If this doesn't change within a minute, run it by hand: {BY_HAND}\n", encoding="utf-8")
        except OSError as e:
            print(f"wellkept can't write {log} ({type(e).__name__}), so the program itself is still there. Remove it with: {BY_HAND}")
            return False
        env = {
            **os.environ, "WELLKEPT_FILES": "|".join(_programs()), "WELLKEPT_UV": uv, "WELLKEPT_LOG": str(log),
            "WELLKEPT_FOLDER": str(delete.path.absolute()) if delete else "", "WELLKEPT_DELETE": "|".join(str(delete.path.absolute() / n) for n in delete.ours) if delete else "",
        }  # fmt: skip
        print(f"wellkept closes now, because Windows can't delete a program that runs. The result comes below in a few seconds, and in:\n  {log}", flush=True)
        try:
            subprocess.Popen(
                powershell(HELPER.replace("@SECONDS@", "30")), env=env, cwd=Path.home(), stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )  # fmt: skip
        except OSError as e:
            print(f"The helper didn't start ({type(e).__name__}). Run it by hand: {BY_HAND}")
            return False
        return True
    try:
        r = subprocess.run([uv, "tool", "uninstall", "wellkept", "--offline"], capture_output=True, text=True, timeout=120)
        problem = r.stderr.strip() if r.returncode else None
    except (OSError, subprocess.SubprocessError) as e:
        problem = type(e).__name__
    if problem is not None:
        print(f"The uninstall failed: {problem}\nRun it by hand: {BY_HAND}")
        return False
    print("wellkept is uninstalled.")
    return True


def _clean(text: str) -> str:
    return "".join(c for c in text if c.isprintable())  # names come from disk: nothing in them may control the terminal


def _show(say, n: int, t: parts.Thing) -> None:
    say()
    say(_clean(f"{n}. {t.title}   ({t.where})"))
    for p in t.places:
        say(_clean(f"     {p}"))
    say(_clean(f"   {'If you bring them back' if t.yes[1] == 'b' else 'If removed'}: {t.effect}"))


def _choose(say, ask, n: int, t: parts.Thing) -> bool:
    _show(say, n, t)
    key = t.yes[1]
    while True:
        a = ask(f"   [k]eep  {t.yes}  [d]iff  > ").strip().lower()
        if a == "d":
            try:
                for ln in t.diff():
                    if not ln.startswith("@@"):
                        say(_clean(f"     {ln}"))
            except (writes.WriteRefused, writes.NotFound, wsl.Stopped, OSError) as e:
                say(f"     {parts._why(e)}")
        elif a == key:
            for w in t.warnings:
                say(_clean(f"   {w}"))
            if t.warnings and ask("   Continue anyway? [y/N] ").strip().lower() != "y":
                return False
            return True
        elif a in ("", "k"):
            return False


def _show_folder(say, f: parts.Folder) -> None:
    say()
    say(_clean(f"wellkept's own folder: {f.path}"))
    for ln in f.lines:
        say(f"     {ln}")
    if f.others:
        say(_clean(f"     Not wellkept's, stays: {', '.join(f.others)}"))
    if f.problem:
        say(f"     {f.problem}")


def _list_only(say, found: parts.Found, f: parts.Folder) -> None:
    for i, t in enumerate(found.things, 1):
        _show(say, i, t)
    _left(say, found)
    _show_folder(say, f)


def _left(say, found: parts.Found) -> None:
    if found.notes:
        say()
        say("Left alone:")
        for n in found.notes:
            say(_clean(f"   {n}"))


def stopped() -> list[str]:
    """On Windows a stopped distro isn't among the homes at all, so it is named here."""
    every, up = homes_mod.distros(running=False), homes_mod.distros()
    return [parts.stopped(d) for d in every if d not in up and not d.startswith("docker-desktop")] if every and up is not None else []


def run(homes: list[homes_mod.Home], running, ask=input, say=print, notes: list[str] | None = None) -> int:
    try:
        return _run(homes, running, ask, say, notes or [])
    except (KeyboardInterrupt, EOFError):
        say()
        say("Nothing was changed.")
        return 1


def _run(homes, running, ask, say, notes: list[str]) -> int:
    installed = how()
    found = parts.find(homes, running)
    found.notes += notes
    f = parts.folder(homes)
    say("Uninstall wellkept")
    if found.things:
        say()
        say("wellkept put these outside its own folder. They keep working without it. Enter keeps them.")
    picked, kept, n = [], [], 0
    for t in found.things:
        n += 1
        (picked if _choose(say, ask, n, t) else kept).append((n, t))
    for t in parts.ignore_lines(homes, [t for _, t in picked]):
        n += 1
        (picked if _choose(say, ask, n, t) else kept).append((n, t))
    _left(say, found)
    _show_folder(say, f)
    delete = bool(f.ours) and ask("   Enter keeps it. To delete it, type: delete  > ").strip() == "delete"

    numbers = lambda xs: ", ".join(str(i) for i, _ in xs)
    todo = ["stop the server", *([f"take out {numbers(picked)}"] if picked else []), *(["uninstall wellkept"] if installed else []), *(["delete wellkept's own folder"] if delete else [])]
    say()
    say(f"Will do:   {' · '.join(todo)}")
    if kept or not delete:
        say(f"Will keep: {', '.join([*([numbers(kept)] if kept else []), *([] if delete else ['your wellkept folder (Undo works again after reinstalling)'])])}")
    if not installed:
        say("wellkept runs from a folder here, not as a uv tool, so there is no program to uninstall.")
    if delete:
        say("With the folder, every backup goes too, so this can't be undone.")
    if ask("Go ahead? [y/N] ").strip().lower() not in ("y", "yes"):
        say("Nothing was changed.")
        return 1
    at = Progress()
    try:
        return _do(homes, say, [t for _, t in picked], delete, installed, at)
    except KeyboardInterrupt:
        say()
        say(_clean(f"You stopped it while {at.now}. Done before that: {'; '.join(at.done) or 'nothing'}."))
        return 1


@dataclass
class Progress:
    """For Ctrl+C after the last yes."""

    now: str = "the server was being stopped, so it may have stopped"
    done: list[str] = field(default_factory=list)


def _do(homes, say, picked: list[parts.Thing], delete: bool, installed: str | None, at: Progress) -> int:
    if not stop():
        say("The server didn't stop, so nothing else was done.")
        return 1
    at.now = "the picks were being taken out. wellkept is still installed"
    done = at.done
    for t in picked:
        try:
            t.remove()
        except KeyboardInterrupt:
            why = "you stopped it"
        except (writes.WriteRefused, writes.NotFound, wsl.Stopped, wsl.Failed, OSError) as e:
            why = parts._why(e)
        else:
            done.append(t.title)
            say(_clean(f"Done: {t.title}"))
            continue
        say(_clean(f"Not done: {t.title}. {why}"))
        say("wellkept is still installed, and its folder stays. " + ("What is done can be undone on the Trash page. " if done else "") + "Run `wellkept uninstall` again when that is solved.")
        return 1

    if picked:
        try:
            for name in parts.empty_files(homes):
                say(_clean(f"Done: {name}, which wellkept had made, was empty and is gone too"))
        except (writes.WriteRefused, writes.NotFound, OSError) as e:
            say(_clean(f"An empty settings file stays: {parts._why(e)}"))

    def folder() -> bool:
        failed = parts.delete_folder(homes)
        left = parts.folder(homes)
        if failed:
            say(_clean(f"Couldn't delete: {', '.join(failed)}. The rest of {left.path} is gone."))
        elif left.others:
            say(_clean(f"Deleted wellkept's files. {left.path} stays, with what isn't wellkept's: {', '.join(left.others)}"))
        else:
            say(_clean(f"Deleted {left.path}"))
        return not failed

    at.now = f"wellkept was being uninstalled. If `wellkept status` still answers, run {BY_HAND}"
    helper = installed and WINDOWS
    if installed and not program(parts.folder(homes) if delete and helper else None):
        if delete:
            say(_clean(f"{runfile.home()} is still there."))
        return 1
    if installed:
        done.append("wellkept is uninstalled")
    at.now = f"wellkept's own folder was being deleted, so part of it is gone. Look at {runfile.home()}"
    return 0 if helper or not delete or folder() else 1


def main() -> int:
    from wellkept.features import live

    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(errors="replace")  # an old Windows console can't show every letter
    homes = homes_mod.detect()
    look = live.Live(lambda: homes, runfile.home() / "index.db")
    notes = stopped() if WINDOWS else []
    try:
        if sys.stdin is None or not sys.stdin.isatty():
            print("Uninstall wellkept: what there is. It asks about each one, so run it in a terminal.")
            found = parts.find(homes, look.running)
            found.notes += notes
            _list_only(print, found, parts.folder(homes))
            print("\nNothing was changed.")
            return 1
        return run(homes, look.running, notes=notes)
    finally:
        look.procs.close()
