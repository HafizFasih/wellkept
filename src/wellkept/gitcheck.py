"""A few questions for git about one folder: names only, never a file's content.

Asked of the git that belongs to the home (Windows' git for a Windows home), because each has its own
global ignore file. A repo's own config can name programs to start; the options here keep that off."""

import os
import re
import subprocess
from pathlib import Path

from wellkept import fs, wsl
from wellkept.homes import Home, _no_window

SAFE = ["-c", "core.fsmonitor=false", "-c", "safe.directory=*"]
EXAMPLE = re.compile(r"(example|sample|template|dist|defaults?|schema)(\.[a-z]+)?$")


def on_system(h: Home, argv: list[str]) -> list[str]:
    """`argv`, written for the home's own system, as it must be started from here."""
    if h.windows and os.name != "nt":
        return [str(h.local(argv[0])), *argv[1:]]
    if (d := wsl.distro_of(h.root)):
        return ["wsl.exe", "-d", d, "-e", *argv]
    return argv


def in_git_for_windows(h: Home, name: str) -> str | None:
    """A program that comes with Git for Windows: installed for everyone, or for this user only."""
    tops = ("C:\\Program Files\\Git", f"{h.native_root}\\AppData\\Local\\Programs\\Git")
    return next((p for top in tops if fs.is_file(h.local(p := f"{top}\\{name}"))), None)


def run(h: Home, folder: str, *args: str) -> tuple[int, str] | None:
    """(exit code, output) or None: git couldn't be asked."""
    here = h.local(folder)
    wsl.check(here)
    if h.windows and os.name != "nt":
        if (git := in_git_for_windows(h, "cmd\\git.exe")) is None:
            return None
        argv = on_system(h, [git, *SAFE, "-C", folder, *args])
    elif wsl.distro_of(h.root):
        argv = on_system(h, ["git", *SAFE, "-C", folder, *args])
    else:
        argv = ["git", *SAFE, "-C", str(here), *args]
    try:
        r = subprocess.run(argv, capture_output=True, timeout=10, env={**os.environ, "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0"}, **_no_window())
    except (OSError, subprocess.SubprocessError):
        return None
    return r.returncode, r.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")


def ignored(h: Home, folder: str, name: str) -> str | None:
    """"yes", "no", "in-git" (ignoring no longer helps), or None: no repo, or git couldn't say."""
    if (got := run(h, folder, "ls-files", "--error-unmatch", "--", name)) and got[0] == 0:
        return "in-git"
    got = run(h, folder, "check-ignore", "-q", "--", name)
    return {0: "yes", 1: "no"}.get(got[0]) if got else None


def exclude_file(h: Home, folder: str) -> Path | None:
    """The repo's own ignore list, which is never committed."""
    got = run(h, folder, "rev-parse", "--git-path", "info/exclude")
    if not got or got[0] != 0:
        return None
    name = got[1].strip()
    return h.local(name) if re.match(r"/|[A-Za-z]:[\\/]", name) else h.local(folder) / name


def open_env_files(h: Home, folder: str) -> list[dict] | None:
    """.env files that `git add .` would take ("not-ignored") or that are in git already ("in-git")."""
    got = run(h, folder, "ls-files", "-z", "-t", "-c", "-o", "--exclude-standard", "--", ":(glob)**/.env", ":(glob)**/.env.*")
    if got is None or got[0] != 0:
        return None
    rows = [r.split(" ", 1) for r in got[1].split("\0") if " " in r]
    return [{"file": name, "state": "not-ignored" if tag == "?" else "in-git"} for tag, name in rows if not EXAMPLE.search(name)]


def uncommitted(h: Home, folder: str, name: str) -> int | None:
    """How many files under `name` aren't in the last commit as they are now, those git ignores too.
    None: git couldn't say."""
    got = run(h, folder, "status", "--porcelain", "-uall", "--ignored", "--no-renames", "--", name)
    return len(got[1].splitlines()) if got and got[0] == 0 else None


def which_ignored(h: Home, folder: str, names: list[str]) -> list[str] | None:
    """The files among `names` that git would leave out. None: git couldn't say."""
    out: list[str] = []
    for i in range(0, len(names), 100):  # a command line has a limit
        got = run(h, folder, "-c", "core.quotePath=false", "check-ignore", "--", *names[i : i + 100])
        if got is None or got[0] not in (0, 1):
            return None
        out += got[1].splitlines()
    return out


def kept_visible_by(h: Home, folder: str, name: str) -> str | None:
    """A `!` rule in one of the repo's own .gitignore files that wins over .git/info/exclude."""
    got = run(h, folder, "check-ignore", "-v", "--non-matching", "--", name)
    m = re.match(r"((?:[^:]*/)?\.gitignore):(\d+):(!.*)\t", got[1]) if got else None
    return f"{m[3]} ({m[1]}, line {m[2]})" if m and not m[1].startswith("/") else None
