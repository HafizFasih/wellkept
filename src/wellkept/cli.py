"""wellkept start | stop | status | open | uninstall."""

import argparse
import contextlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from wellkept import __version__, runfile

PATIENCE = 5  # seconds the server gets to end by itself


def _base(info: dict) -> str:
    return f"http://127.0.0.1:{info['port']}"


def _api(info: dict, method: str, path: str, timeout: float = 1.5) -> dict | None:
    req = urllib.request.Request(_base(info) + path, method=method)
    req.add_header("X-Wellkept-Token", info["token"])
    if method != "GET":
        req.add_header("Origin", _base(info))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except Exception:
        return None


def _running() -> dict | None:
    """run.json + a live server that accepts its token, or None."""
    info = runfile.read()
    if info and not info.get("stopping") and _api(info, "GET", "/api/status") is not None:
        return info
    return None


def _is_wsl() -> bool:
    if os.environ.get("WSL_DISTRO_NAME"):
        return True
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def open_browser(url: str) -> str | None:
    """Open url (with its #fragment) in the user's browser. Returns the method used, None when it didn't work."""
    method = os.environ.get("WELLKEPT_BROWSER") or ("cmd" if _is_wsl() else "python")
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "timeout": 20}
    try:
        if method == "explorer":
            subprocess.run(["explorer.exe", url], **quiet)  # exit code is always 1; ignore
            opened = True
        elif method == "cmd":
            # cwd on /mnt/c avoids cmd.exe's "UNC paths are not supported" warning.
            opened = subprocess.run(["cmd.exe", "/c", "start", '""', url], cwd="/mnt/c", **quiet).returncode == 0
        else:
            opened = webbrowser.open(url)
    except (OSError, subprocess.SubprocessError):  # WSL can lose its way to Windows programs, or have it turned off
        return None
    return method if opened else None


def _spawn_server(port: int) -> None:
    path = runfile.home() / "log.txt"
    log = os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o600), "ab")
    os.chmod(path, 0o600)  # one from before was readable by others
    cmd = [sys.executable, "-m", "wellkept.cli", "_serve", "--port", str(port)]
    if os.name == "nt":
        # A hidden console of its own. With DETACHED_PROCESS (none at all) Windows opens a visible one.
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(
            cmd, stdout=log, stderr=log, stdin=subprocess.DEVNULL, creationflags=flags
        )
    else:
        subprocess.Popen(
            cmd,
            stdout=log,
            stderr=log,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


RED, YELLOW = "\x1b[31m", "\x1b[33m"


def _colour() -> bool:
    """Only a terminal that shows colour, and never against the user's NO_COLOR (no-color.org)."""
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb" or not sys.stdout.isatty():
        return False
    return os.name != "nt" or bool(os.environ.get("WT_SESSION"))  # the old Windows console prints the codes


def retention_lines(report: dict, colour: bool = False) -> list[str]:
    """The short warning `start` prints: chats Claude Code is about to delete, worst first."""
    out = []
    tones = {}  # line number -> colour
    for s in report["shorteners"]:
        kept = f"{s['kept']} kept by wellkept" if s["kept"] else ""
        go = " plus ".join(x for x in (_n(s["deletes"], "chat") if s["deletes"] else "", kept) if x)
        hit = f" ({go} would go now)" if go else ""
        tones[len(out)] = RED
        out.append(
            f"WARNING: {s['file']} sets cleanupPeriodDays to {s['days']}. Starting Claude Code in {s['project']} "
            f"deletes chats older than {_n(s['days'], 'day')} in every project{hit}. Your own setting keeps them {s['home_days']}."
        )
    for h in report["homes"]:
        if h["paused"]:
            out.append(f"{h['home_label']}: Claude Code's cleanup is paused, so no chat is deleted. {h['paused']}")
        elif h["soon"]:
            pins = f", {h['pinned_soon']} of them pinned" if h["pinned_soon"] else ""
            tones[len(out)] = YELLOW
            out.append(
                f"{h['home_label']}: {_n(h['soon'], 'chat')} will be deleted within {report['soon_days']} days{pins} "
                f"(chats are kept {h['days']} days{' by default' if h['source'] == 'default' else ''})."
            )
    if report["unread"]:
        out.append(f"{_n(report['unread'], 'chat')} not read yet, so a project that shortens this may be missing here.")
    if out:
        out.append("Details: the Retention page.")
    # Folder names come from disk: nothing in them may control the terminal.
    out = ["".join(c for c in line if c.isprintable()) for line in out]
    return [f"{tones[i]}{line}\x1b[0m" if colour and i in tones else line for i, line in enumerate(out)]


def cmd_start(args) -> int:
    info = _running()
    if not info and (old := runfile.read()):
        # Silent isn't gone: a second server would take over run.json, and `stop` could never find the first.
        state = _server(old)
        if state == "ours":
            info = _wait(lambda: _running() or _server(old) != "ours", PATIENCE * 2)  # True: it has ended
            if not info:
                if (runfile.read() or old).get("stopping"):  # not "run stop": a second one ends it in the middle of a save
                    print("wellkept is still finishing something before it stops. Wait a moment, then start it again.", file=sys.stderr)
                else:
                    print("wellkept is running, but it doesn't answer. Run `wellkept stop`, then start it again.", file=sys.stderr)
                return 1
            info = info if isinstance(info, dict) else None
        if state == "unsure" and _listening(old):
            print(f"Something listens on wellkept's port, but it can't be sure that process {old['pid']} is its own, so nothing was started. Run `wellkept stop` to see what to do.", file=sys.stderr)
            return 1
    if info:
        print(f"wellkept is already running at {_base(info)}")
    else:
        runfile.remove()  # stale file from a crash
        runfile.home().mkdir(mode=0o700, parents=True, exist_ok=True)
        _spawn_server(args.port)
        deadline = time.time() + 15
        while time.time() < deadline and not (info := _running()):
            time.sleep(0.2)
        if not info:
            print(
                f"wellkept did not start. See {runfile.home() / 'log.txt'}",
                file=sys.stderr,
            )
            return 1
        print(f"wellkept started at {_base(info)} (pid {info['pid']})")
    if args.no_browser:
        print("Run `wellkept open` to open the dashboard.")
    else:
        _open(info)  # not cmd_open: a server that is slow might not answer a second time
    report = _api(info, "GET", "/api/retention", timeout=10)
    if report is None:
        print("Couldn't check which chats are about to be deleted. The Retention page shows it.")
    elif lines := retention_lines(report, _colour()):
        print("\n" + "\n".join(lines))
    return 0


def _open(info: dict) -> bool:
    url = f"{_base(info)}/#t={info['token']}"
    if method := open_browser(url):
        print(f"Opened the dashboard ({method}).")
        return True
    # The only place the key is printed: without it there would be no way in.
    print(f"Couldn't open your browser. Open this link in it yourself:\n\n  {url}\n")
    print("Don't share the link: it holds the key to your dashboard, until wellkept stops.")
    return False


def cmd_open(args) -> int:
    info = _running()
    if not info:
        print("wellkept is not running. Run `wellkept start`.", file=sys.stderr)
        return 1
    return 0 if _open(info) else 1


def _server(info: dict) -> str:
    """The process run.json names: "ours", "gone" (ended, or its pid belongs to another program now) or
    "unsure" (an older wellkept didn't write down when it started, or we may not look at it)."""
    from wellkept import procs

    pid = info.get("pid")
    if type(pid) is not int or pid <= 0:  # 0 and -1 would mean many processes at once
        return "gone"
    now = procs.started(pid)
    if now is None:
        return "gone"
    if not info.get("started"):
        return "unsure"
    if not now:  # Windows hides the system's processes, and those of an administrator
        return "unsure" if _listening(info) else "gone"
    return "ours" if now == info["started"] else "gone"


def _listening(info: dict) -> bool:
    try:
        socket.create_connection(("127.0.0.1", info["port"]), 1).close()
        return True
    except OSError:
        return False


def _wait(ended, seconds: float) -> bool:
    deadline = time.time() + seconds
    while not (done := ended()) and time.time() < deadline:
        time.sleep(0.1)
    return done


def cmd_stop(args) -> int:
    info = runfile.read()
    if not info:
        print("wellkept is not running.")
        return 0
    accepted = _api(info, "POST", "/api/shutdown") is not None
    # Once accepted, a server that has ended counts too: on Windows it can't always delete its file.
    if not _wait(lambda: runfile.read() is None or (accepted and _server(info) == "gone"), PATIENCE * 4 if accepted else PATIENCE):
        if accepted:  # perhaps in the middle of a save: never end it for that
            print("wellkept is stopping, but still finishing something. If it isn't gone in a minute, run `wellkept stop` again.", file=sys.stderr)
            return 1
        state = _server(info)  # no answer: end its process, if it really is ours
        if state == "unsure":
            why = "Was it started as administrator? Then stop it from there." if info.get("started") else f"If it is wellkept, end it yourself, then delete {runfile.path()}."
            print(f"wellkept didn't answer, and it can't be sure that process {info['pid']} is its own, so nothing was stopped. {why}", file=sys.stderr)
            return 1
        if state == "gone":
            runfile.remove()
            print("wellkept wasn't running any more. Tidied up after it.")
            return 0
        try:
            os.kill(info["pid"], 15)
        except OSError:
            pass
        if not _wait(lambda: _server(info) != "ours", PATIENCE):
            print(f"wellkept didn't stop (process {info['pid']}).", file=sys.stderr)
            return 1
        runfile.remove()
    _wait(lambda: _server(info) != "ours", PATIENCE)  # on Windows its files are in use until it has really ended
    with contextlib.suppress(OSError):  # `start` tidies up as well
        if (left := runfile.read()) and left.get("token") == info.get("token"):  # not the file of a server started since
            runfile.remove()
    print("wellkept stopped.")
    return 0


def cmd_uninstall(args) -> int:
    from wellkept import uninstall

    return uninstall.main()


def cmd_status(args) -> int:
    info = _running()
    if not info:
        print("wellkept is not running.")
        return 1
    s = _api(info, "GET", "/api/status") or {}
    up = int(time.time() - s.get("started_at", time.time()))
    seen = s.get("dashboard_last_seen")
    seen_txt = time.strftime("%H:%M:%S", time.localtime(seen)) if seen else "not yet"
    print(f"wellkept {s.get('version')} running at {_base(info)}")
    print(
        f"  pid {s.get('pid')}, up {up // 60}m {up % 60}s, dashboard connected: {seen_txt}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="wellkept", description="Your Claude Code setup, well kept."
    )
    p.add_argument("--version", action="version", version=f"wellkept {__version__}")
    sub = p.add_subparsers(dest="command", required=True, metavar="{start,stop,status,open,uninstall}")  # _serve stays unlisted
    s = sub.add_parser("start", help="start the dashboard server and open it")
    s.add_argument(
        "--port", type=int, default=0, help="port on 127.0.0.1 (default: a free one)"
    )
    s.add_argument("--no-browser", action="store_true", help="don't open the browser")
    sub.add_parser("stop", help="stop the server")
    sub.add_parser("status", help="is it running? where?")
    sub.add_parser("open", help="open the dashboard again (e.g. after closing the tab)")
    sub.add_parser("uninstall", help="remove wellkept; asks first about everything it put on this computer")
    serve = sub.add_parser("_serve")  # internal: run by `start` in the background
    serve.add_argument("--port", type=int, default=0)
    args = p.parse_args(argv)

    if args.command == "_serve":
        from wellkept.server import serve as run_server

        run_server(args.port)
        return 0
    return {
        "start": cmd_start,
        "stop": cmd_stop,
        "status": cmd_status,
        "open": cmd_open,
        "uninstall": cmd_uninstall,
    }[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
