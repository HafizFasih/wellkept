"""When did a process start? Asked per home, for many pids at once (measured).

A status file left by a killed chat still says "busy", and its pid may belong to another program by now.
A chat is alive only if its pid exists and started exactly when the file says."""

import base64
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

from wellkept import wsl
from wellkept.homes import Home

IDLE = 60  # close the open PowerShell after this long without a question
RETRY = 60  # wait this long after a failure before starting another one

# One line of pids in, "<pid> <start>" per living one out, then ".". It ends when its input closes,
# which the system does for us even if wellkept is killed.
SCRIPT = """
$ErrorActionPreference='SilentlyContinue'
[Console]::Out.WriteLine("ready $PID")
while($null -ne ($l=[Console]::In.ReadLine())){
  foreach($i in $l.Split(' ')){
    $p=$null; $p=Get-Process -Id ([int]$i)
    if($p){ $t=''; try{$t=$p.StartTime.ToFileTimeUtc()}catch{}; [Console]::Out.WriteLine("$i $t") }
  }
  [Console]::Out.WriteLine('.')
}
"""


def powershell(script: str) -> list[str]:
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def windows_cwd() -> str | None:
    """A folder powershell.exe can start in (it can't start in a WSL-only one without a warning)."""
    return "/mnt/c" if os.name != "nt" and Path("/mnt/c").is_dir() else None


class Shell:
    """One PowerShell kept open: about 18 ms a question instead of 400 ms for a new one each time."""

    def __init__(self, cmd: list[str], timeout: float = 10, now=time.time) -> None:
        self.cmd, self.timeout, self.now = cmd, timeout, now
        self.proc: subprocess.Popen | None = None
        self.pid: int | None = None  # its Windows pid
        self._lines: queue.Queue = queue.Queue()
        self._used = self._failed = float("-inf")
        self._closed = False
        self._lock = threading.Lock()

    def ask(self, pids: list[int]) -> dict[int, str] | None:
        """{pid: start time}, without the dead ones. None: the check failed, so nothing is known."""
        with self._lock:
            if self._closed or (self.proc is None and abs(self.now() - self._failed) < RETRY):
                return None
            self._used = self.now()
            try:
                if self.proc is None:
                    self._start()
                self.proc.stdin.write(" ".join(str(int(p)) for p in pids) + "\n")
                self.proc.stdin.flush()
                out = {}
                while (line := self._line()) != ".":
                    pid, _, start = line.partition(" ")
                    out[int(pid)] = start.strip()
                return out
            except (OSError, ValueError, queue.Empty):
                self._failed = self.now()
                self._end()
                return None

    def _start(self) -> None:
        self._lines = lines = queue.Queue()
        self.proc = subprocess.Popen(
            self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", cwd=windows_cwd()
        )

        def pump(out=self.proc.stdout) -> None:
            for line in out:
                lines.put(line.strip())
            lines.put(None)  # it ended

        threading.Thread(target=pump, daemon=True).start()
        word, _, pid = self._line().partition(" ")
        if word != "ready":
            raise ValueError("unexpected answer")
        self.pid = int(pid)

    def _line(self) -> str:
        line = self._lines.get(timeout=self.timeout)
        if line is None:
            raise ValueError("it ended")
        return line

    def tidy(self) -> None:
        with self._lock:
            if self.proc and abs(self.now() - self._used) > IDLE:
                self._end()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._end()

    def _end(self) -> None:
        p, self.proc, self.pid = self.proc, None, None
        if not p:
            return
        try:
            p.stdin.close()  # the script's loop ends here
        except OSError:
            pass
        try:
            p.wait(2)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


class Procs:
    def __init__(self) -> None:
        self.shell = Shell(powershell(SCRIPT))

    def awake(self, h: Home) -> bool | None:
        """False for a WSL distro that isn't running: just reading its files would start it. None: can't tell."""
        if not h.posix_prefix:
            return True
        # The poller looks every 2 seconds, so an answer from "just now" is the one it needs: with an
        # older one it woke a distro that had stopped a moment before.
        return wsl.running(h.id.partition(":")[2], fresh=0.2)

    def starts(self, h: Home, pids: list[int]) -> dict[int, str] | None:
        """{pid: start time as Claude Code writes it}. A missing pid is dead, "" is unreadable, None: check failed."""
        if h.windows:
            return _windows_starts(pids) if os.name == "nt" else self.shell.ask(pids)
        return _linux_starts(Path(h.posix_prefix + "/proc") if h.posix_prefix else Path("/proc"), pids)

    def tidy(self) -> None:
        self.shell.tidy()

    def close(self) -> None:
        self.shell.close()


def started(pid: int) -> str | None:
    """When a process on this system started. None: there is none with that pid. "": can't tell."""
    got = _windows_starts([pid]) if os.name == "nt" else _linux_starts(Path("/proc"), [pid])
    if got is not None:
        return got.get(pid)
    try:  # macOS has no /proc
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"})
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return ""


def _linux_starts(proc: Path, pids: list[int]) -> dict[int, str] | None:
    if not proc.is_dir():
        return None  # macOS: not tested yet
    out = {}
    for pid in pids:
        try:
            # The program's name is in brackets and can hold anything, so count from the last one.
            rest = (proc / str(pid) / "stat").read_text(errors="replace").rpartition(")")[2].split()
            if rest[0] not in ("Z", "X"):  # ended, only not cleared away yet
                out[pid] = rest[19]
        except (FileNotFoundError, ProcessLookupError):
            continue
        except (OSError, IndexError):
            out[pid] = ""
    return out


def _windows_starts(pids: list[int]) -> dict[int, str]:
    import ctypes
    from ctypes import wintypes as w

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes, k.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    k.GetProcessTimes.argtypes = [w.HANDLE] + [ctypes.POINTER(w.FILETIME)] * 4
    k.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    k.CloseHandle.argtypes = [w.HANDLE]
    out = {}
    for pid in pids:
        handle = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            if ctypes.get_last_error() != 87:  # 87: no such process. Otherwise it's there, but closed to us
                out[pid] = ""
            continue
        try:
            times, code = [w.FILETIME() for _ in range(4)], w.DWORD()
            if k.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:  # 259: still running
                continue
            good = k.GetProcessTimes(handle, *[ctypes.byref(t) for t in times])
            out[pid] = str((times[0].dwHighDateTime << 32) + times[0].dwLowDateTime) if good else ""
        finally:
            k.CloseHandle(handle)
    return out
