"""Find the Claude homes on this machine and translate the paths they write.

A Home knows two views of the same folder:
  native_root  how that home's own Claude Code writes it ("/home/user", "C:\\Users\\Jane Doe")
  root         how *we* reach it from here ("/home/user", "/mnt/c/Users/Jane Doe")
"""

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

DRIVE = re.compile(r"^([A-Za-z]):[\\/]")


def big_drive(p: str) -> str:
    """c:/x and C:/x are one folder, and Claude Code writes both: C:/x."""
    return p[0].upper() + p[1:] if DRIVE.match(p) else p


@dataclass(frozen=True)
class Home:
    id: str  # "wsl", "windows", "local"
    label: str  # shown in the UI
    root: Path  # the user's home folder, reachable from here
    native_root: str  # the same folder as its own Claude Code writes it
    windows: bool  # paths inside use Windows style
    config_dir: Path  # usually root/.claude, or CLAUDE_CONFIG_DIR
    posix_prefix: str = ""  # where "/" of this home is, from here ("" = our own /)
    # Where "C:\" lives from here ("/mnt" in WSL; None = we are on Windows).
    drive_prefix: str | None = None
    # WSL home seen from Windows: /mnt/d/x is simply D:\x (faster than \\wsl.localhost).
    mnt_to_drive: bool = False

    @property
    def claude_json(self) -> Path:
        # With CLAUDE_CONFIG_DIR the file moves inside that folder.
        if self.config_dir != self.root / ".claude":
            return self.config_dir / ".claude.json"
        return self.root / ".claude.json"

    def local(self, p: str, extra_vars: dict[str, str] | None = None) -> Path:
        """Translate a path written by this home's Claude Code into a path we can open."""
        for var, val in (extra_vars or {}).items():
            p = p.replace("${" + var + "}", val).replace("$" + var, val)
        for var in ("${HOME}", "$HOME", "%USERPROFILE%"):
            if p.startswith(var):
                p = self.native_root + p[len(var) :]
        if p.startswith("~"):
            p = self.native_root + p[1:]

        if DRIVE.match(p):
            norm = p.replace("\\", "/")
            nat = self.native_root.replace("\\", "/")
            inside = norm.lower() == nat.lower() or norm.lower().startswith(
                nat.lower() + "/"
            )
            if self.windows and inside:
                return self.root.joinpath(
                    *[x for x in norm[len(nat) :].split("/") if x]
                )
            if self.drive_prefix is None:
                return Path(PureWindowsPath(p))
            drive, rest = norm[0].lower(), norm[3:]
            return Path(self.drive_prefix, drive, *[x for x in rest.split("/") if x])

        if p.startswith(self.native_root.rstrip("/") + "/") or p == self.native_root:
            return self.root.joinpath(
                *[x for x in p[len(self.native_root) :].split("/") if x]
            )
        mnt = re.match(r"^/mnt/([a-zA-Z])(?:/|$)(.*)", p)
        if mnt and self.mnt_to_drive:
            parts = [x for x in mnt.group(2).split("/") if x]
            return Path(PureWindowsPath(f"{mnt.group(1).upper()}:/", *parts))
        if p.startswith("/") and self.posix_prefix:
            return Path(self.posix_prefix, *[x for x in p.split("/") if x])
        return Path(p)

    def native(self, path: Path) -> str:
        """The other way round from local(): how this home's own Claude Code writes the path."""
        sep = "\\" if self.windows else "/"
        for top, name in ((self.root, self.native_root), (self.posix_prefix, "")):
            if top and path.is_relative_to(top):
                return sep.join([name, *path.relative_to(top).parts])
        if self.windows and self.drive_prefix and path.is_relative_to(self.drive_prefix):
            drive, *rest = path.relative_to(self.drive_prefix).parts
            return sep.join([drive.upper() + ":", *rest])
        return str(path)

    def display(self, path: Path) -> str:
        """Short, stable label for a path: ~/... inside the home, else the native path."""
        try:
            rel = path.relative_to(self.root)
            return "~/" + rel.as_posix() if str(rel) != "." else "~"
        except ValueError:
            return str(path)


def system(h: Home) -> str:
    """Which system this home's Claude Code runs on: it decides where an administrator's files are."""
    return "windows" if h.windows else "macos" if h.id == "local" and sys.platform == "darwin" else "linux"


def _is_wsl() -> bool:
    if os.environ.get("WSL_DISTRO_NAME"):
        return True
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def _no_window() -> dict:
    """On Windows the server has no console, so a program it starts would open one."""
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


def _run(cmd: list[str], cwd: str | None = None) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, cwd=cwd, timeout=10, **_no_window())
        return r.stdout.decode("utf-8", errors="replace").replace("\r", "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _local_home() -> tuple[Path, Path]:
    root = Path.home()
    cfg = os.environ.get("CLAUDE_CONFIG_DIR")
    return root, Path(cfg).expanduser() if cfg else root / ".claude"


def _windows_home_from_wsl() -> Home | None:
    # One cmd.exe call gives both values; an unset variable echoes literally.
    out = _run(
        ["cmd.exe", "/c", "echo %USERPROFILE%^|%CLAUDE_CONFIG_DIR%"], cwd="/mnt/c"
    )
    profile, _, cfg = out.partition("|")
    if DRIVE.match(profile):
        root = Path(_run(["wslpath", "-u", profile]) or "")
    else:  # fallback: the only /mnt/c/Users/*/.claude there is
        found = [p.parent for p in Path("/mnt/c/Users").glob("*/.claude") if p.is_dir()]
        if len(found) != 1:
            return None
        root, profile = found[0], "C:\\Users\\" + found[0].name
    if not root.is_dir():
        return None
    home = Home(
        "windows", "Windows", root, profile, True, root / ".claude", drive_prefix="/mnt"
    )
    if DRIVE.match(cfg):
        home = Home(
            home.id,
            home.label,
            root,
            profile,
            True,
            home.local(cfg),
            drive_prefix="/mnt",
        )
    return home


def running_distros() -> list[str] | None:
    return distros()


def distros(running: bool = True) -> list[str] | None:
    """From Windows: the WSL distros running now, or all. Asking doesn't start one. None: couldn't find out."""
    try:
        raw = subprocess.run(
            ["wsl.exe", "-l", *(["--running"] if running else []), "-q"], capture_output=True, timeout=10, **_no_window()
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return [
        d.strip()
        # UTF-16, or UTF-8 when the user has set WSL_UTF8=1.
        for d in raw.decode("utf-16-le" if b"\x00" in raw else "utf-8", errors="replace")
        .replace("\x00", "")
        .splitlines()
        if d.strip()
    ]


def _wsl_home(d: str) -> Home | None:
    """The Claude home inside a distro. Only for one that is running: this would start a stopped one."""
    native = _run(["wsl.exe", "-d", d, "-e", "sh", "-c", "echo $HOME"])
    if not native.startswith("/"):
        return None
    prefix = rf"\\wsl.localhost\{d}"
    root = Path(prefix, *native.strip("/").split("/"))
    if not (root / ".claude").is_dir():
        return None
    return Home(f"wsl:{d}", f"{d} on WSL", root, native, False, root / ".claude", posix_prefix=prefix, mnt_to_drive=True)


def _wsl_homes_from_windows() -> list[Home]:
    """Running natively on Windows: reach each *running* WSL distro (never boot one)."""
    return [h for d in running_distros() or [] if (h := _wsl_home(d))]


class Finder:
    """Finds WSL homes that start after wellkept did. It only asks Windows which distros run, and enters
    a running one it doesn't know. One without a Claude home (docker-desktop) gets TRIES looks each time
    it starts, because one that is still starting may not answer yet; more would keep it awake."""

    TRIES = 3

    def __init__(self) -> None:
        self.tries: dict[str, int] = {}

    def look(self, known: list[Home]) -> list[Home]:
        running = running_distros()
        if running is None:
            return []
        self.tries = {d: self.tries.get(d, 0) for d in running}
        ids, new = {h.id for h in known}, []
        for d in running:
            if f"wsl:{d}" in ids or self.tries[d] >= self.TRIES:
                continue
            self.tries[d] += 1
            if h := _wsl_home(d):
                new.append(h)
        return new


def detect() -> list[Home]:
    root, cfg = _local_home()
    if _is_wsl():
        distro = os.environ.get("WSL_DISTRO_NAME", "Linux")
        homes = [Home("wsl", f"{distro} on WSL", root, str(root), False, cfg)]
        win = _windows_home_from_wsl()
        return homes + ([win] if win else [])
    if os.name == "nt":
        homes = [Home("windows", "Windows", root, str(root), True, cfg)]
        try:
            homes += _wsl_homes_from_windows()
        except (OSError, subprocess.SubprocessError):
            pass
        return homes
    return [Home("local", "This machine", root, str(root), False, cfg)]
