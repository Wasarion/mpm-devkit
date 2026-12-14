"""One game, Creation Kit or xEdit at a time on this PC, across every Claude session and every clone.

Several Claude sessions may work on this PC at once. Two games, or the game and the Creation Kit,
running from the same MO2 profile get in each other's way (files held open, one save over another).
So before one is started, its session takes the lock: a small ledger file, lock.json, in one folder
for the whole PC (outside any repo, so every clone of the kit shares it):

    %LOCALAPPDATA%\\mpm-devkit\\lock\\lock.json     (the "lock_dir" setting, or MPM_LOCK_DIR, moves it)

It says who holds the lock and who waits for it:

    {"holder": {"owner": "dusk-wing session", "runs": "game", "pid": 1234, "pid_started": "...",
                "taken": 1765700000.0, "active": 1765700000.0},
     "queue":  [{"owner": "quest-doctor session", "runs": "ck", "pid": 5678, "pid_started": "...",
                 "since": 1765700100.0}]}

The rules:
- take: free (or already yours: then it only says you're still busy) -> it's yours. Someone else's ->
  refused, naming them; with wait > 0 you join the queue and get it when it's your turn (first come,
  first served). A waiter whose process has gone is dropped from the queue.
- release: only by its owner.
- A lock its owner forgot is "stale", and anyone may release it, only when all of these hold:
  its process (pid, and the time it started, so a new program with the same number doesn't count)
  has gone, it has been quiet (no take by its owner) for QUIET_MINUTES, and no program of the kind it
  guards (SkyrimSE.exe for the game...) is running. Anything that can't be told counts as "still busy".
  take releases a stale lock on its own, by the same rules.
- hold(): the kit's own launches (mpm xedit) take the lock with their own process, and release it
  when the program they guard has finished, also when the run fails.

Two sessions writing at once: every change happens while holding lock.json.writing, a file made with
os.O_CREAT | os.O_EXCL (only one maker can succeed, on Windows too); a writer that died leaves it,
and after MUTEX_STALE_SECONDS it is removed. The new ledger is written to a file of its own and
moved over lock.json with os.replace, so a reader sees the old or the new file, never half of one.
Every take and release is added to lock-log.jsonl next to it, so you can see who had it when.

The ideas (a ledger of who holds a shared slot, with process id, process start time and last activity;
releasing someone else's claim only when its process is gone, no game runs and it has been quiet; a
first-come launch queue; a log of releases) come from tools/shared_claims.py and tools/skyrim-launch.py
of WingedGuardian's skyrim-ai-assistant-toolkit v4.5.0 (MIT License,
https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit). This is our own code; none of it is copied.
"""
import json
import os
import sys
import threading
import time
from contextlib import contextmanager

QUIET_MINUTES = 30
MUTEX_STALE_SECONDS = 30        # a lock.json.writing older than this was left by a writer that died
RUNS = {                        # what a lock may guard, and the programs that mean it is still in use
    "game": ("SkyrimSE.exe", "skse64_loader.exe"),
    "ck": ("CreationKit.exe",),
    "xedit": ("SSEEdit.exe",),
}
LEDGER = "lock.json"
MUTEX = LEDGER + ".writing"
LOG = "lock-log.jsonl"


class Busy(Exception):
    """Someone else holds the lock (the message names them), or it can't be released by you."""


class LedgerError(Exception):
    """lock.json can't be read: the message says where it is. Never treated as free."""


def default_folder(env=None) -> str:
    env = os.environ if env is None else env
    base = env.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "mpm-devkit", "lock")


def folder(cfg=None) -> str:
    """The lock's folder: the "lock_dir" setting, else MPM_LOCK_DIR, else %LOCALAPPDATA%\\mpm-devkit\\lock."""
    return (getattr(cfg, "lock_dir", "") or os.environ.get("MPM_LOCK_DIR") or default_folder())


def default_owner(what: str) -> str:
    """The owner name when none is given: MPM_LOCK_OWNER (a session's name), else e.g. 'mpm xedit'."""
    return os.environ.get("MPM_LOCK_OWNER") or what


# ---------------------------------------------------------------- processes

def process_started(pid: int):
    """When the process with this id started (a text to compare), "" if that can't be read,
    or None if no such process runs."""
    if not pid or pid <= 0:
        return None
    if sys.platform == "win32":
        return _windows_started(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except OSError:
        return ""                       # someone else's process: it runs, but we can't read more
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as f:
            fields = f.read().rsplit(")", 1)[1].split()
        if fields[0] == "Z":            # ended, but nobody has collected it yet
            return None
        return "ticks:" + fields[19]
    except (OSError, IndexError):
        return ""


def _windows_started(pid: int):
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k.OpenProcess(0x1000, False, pid)         # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        error = ctypes.get_last_error()
        return None if error == 87 else ""             # 87: no such process; 5 (access denied): it runs
    try:
        code = wintypes.DWORD()
        if k.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:   # 259: STILL_ACTIVE
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return ""
        return str((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)
    finally:
        k.CloseHandle(handle)


def process_alive(pid, started) -> bool:
    """Is the process that was recorded still running? A different start time means the number was
    given to a new program: the recorded one has gone. Anything unclear counts as running."""
    now = process_started(pid) if pid else None
    if now is None:
        return False
    return not (now and started and now != started)


def programs_running(runs: str) -> bool:
    """Is a program of this kind open (any of RUNS[runs])? Windows only; elsewhere none can be."""
    if sys.platform != "win32":
        return False
    from . import programs
    try:
        return any(programs.running(exe) for exe in RUNS.get(runs, ()))
    except OSError:
        return True                     # can't tell: count it as running


# ---------------------------------------------------------------- the ledger

class Ledger:
    """The lock in one folder. now, alive(pid, started) and running(runs) can be replaced by tests."""

    def __init__(self, where: str, quiet_minutes: float = QUIET_MINUTES, now=time.time,
                 alive=process_alive, running=programs_running):
        self.folder = where
        self.path = os.path.join(where, LEDGER)
        self.quiet = quiet_minutes * 60
        self.now, self.alive, self.running = now, alive, running

    # -- reading and writing, one writer at a time

    @contextmanager
    def _writing(self, patience: float = 20.0):
        os.makedirs(self.folder, exist_ok=True)
        mutex = os.path.join(self.folder, MUTEX)
        end = time.monotonic() + patience
        pause = 0.005
        while True:
            try:
                fd = os.open(mutex, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except (FileExistsError, PermissionError):  # Windows says PermissionError while it's being removed
                try:
                    if time.time() - os.path.getmtime(mutex) > MUTEX_STALE_SECONDS:
                        os.remove(mutex)                # its writer died while writing
                        continue
                except OSError:
                    pass
                if time.monotonic() > end:
                    raise LedgerError(f"{mutex} has been there for {patience:.0f} s: another mpm is writing "
                                      "the lock, or one died. If no mpm runs, delete that file.") from None
                time.sleep(pause)
                pause = min(pause * 2, 0.1)
        try:
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            yield
        finally:
            for _ in range(50):
                try:
                    os.remove(mutex)
                    break
                except FileNotFoundError:
                    break
                except PermissionError:             # a virus scanner looking at it: try again
                    time.sleep(0.02)

    def _read(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            return {"holder": None, "queue": []}
        try:
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            raise LedgerError(f"{self.path} isn't a lock ledger the kit can read. If no game, Creation Kit "
                              "or xEdit is running, delete it.") from None
        data.setdefault("holder", None)
        data.setdefault("queue", [])
        return data

    def _write(self, data: dict) -> None:
        temp = f"{self.path}.{os.getpid()}.{threading.get_ident()}.new"
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(50):
            try:
                os.replace(temp, self.path)
                return
            except PermissionError:                 # on Windows: someone has it open just now
                if attempt == 49:
                    raise
                time.sleep(0.02)

    def _log(self, what: str, entry: dict, by: str = "") -> None:
        row = {"at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.now())), "what": what,
               "owner": entry.get("owner"), "runs": entry.get("runs"), "pid": entry.get("pid")}
        if by:
            row["by"] = by
        with open(os.path.join(self.folder, LOG), "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

    # -- the rules

    def why_not_stale(self, holder: dict) -> str:
        """'' if the holder's lock is stale (anyone may release it), else why it isn't."""
        if holder.get("pid") and self.alive(holder["pid"], holder.get("pid_started")):
            return f"its process ({holder['pid']}) is still running"
        quiet = self.now() - float(holder.get("active") or 0)
        if quiet < self.quiet:
            return (f"it was active {quiet / 60:.0f} min ago (stale only after {self.quiet / 60:.0f} min "
                    "without activity)")
        if self.running(holder.get("runs", "")):
            names = ", ".join(RUNS.get(holder.get("runs", ""), ()))
            return f"a program it guards is open ({names})"
        return ""

    def _waiting(self, data: dict) -> list:
        """The queue without the waiters whose process has gone."""
        return [t for t in data["queue"] if self.alive(t.get("pid"), t.get("pid_started"))]

    def _entry(self, owner: str, runs: str, pid) -> dict:
        return {"owner": owner, "runs": runs, "pid": pid, "pid_started": process_started(pid) if pid else None}

    def _try(self, owner: str, runs: str, pid, ticket_pid, queue: bool, notes: list):
        """One look at the ledger: take it if we may. Returns (the holder entry if ours, else None, holder)."""
        with self._writing():
            data = self._read()
            data["queue"] = self._waiting(data)
            holder = data["holder"]
            if holder and holder.get("owner") != owner and self.why_not_stale(holder):
                pass                                    # busy
            else:
                if holder and holder.get("owner") != owner:
                    self._log("released stale", holder, by=owner)
                    notes.append(f"released {holder['owner']}'s stale lock ({holder.get('runs')}, "
                                 f"quiet since {_clock(holder.get('active'))})")
                    holder = data["holder"] = None
                if not data["queue"] or data["queue"][0]["owner"] == owner:     # nobody waits before us
                    now = self.now()
                    if holder:                          # ours already: still busy
                        holder["active"] = now
                        holder["runs"] = runs or holder.get("runs")
                        if pid:
                            holder.update(self._entry(owner, holder["runs"], pid), active=now,
                                          taken=holder.get("taken", now))
                        notes.append("already yours: marked as active now")
                    else:
                        holder = data["holder"] = dict(self._entry(owner, runs, pid), taken=now, active=now)
                        self._log("taken", holder)
                    data["queue"] = [t for t in data["queue"] if t["owner"] != owner]
                    self._write(data)
                    return holder, holder
            if queue and not any(t["owner"] == owner for t in data["queue"]):
                data["queue"].append(dict(self._entry(owner, runs, ticket_pid), since=self.now()))
            self._write(data)
            return None, holder or data["queue"][0]

    def take(self, owner: str, runs: str = "game", pid=None, wait: float = 0, poll: float = 1.0,
             notes: list = None) -> dict:
        """Take the lock for owner, or raise Busy naming who has it. pid: the process the lock follows
        (default: none). wait: seconds to wait in the queue. Taking it again only marks it active."""
        owner = (owner or "").strip()
        if not owner:
            raise ValueError("the lock needs an owner name (--owner)")
        if runs not in RUNS:
            raise ValueError(f"--for must be one of {', '.join(RUNS)}, not {runs!r}")
        notes = [] if notes is None else notes
        end = time.monotonic() + max(wait, 0)
        while True:
            mine, other = self._try(owner, runs, pid, os.getpid(), wait > 0, notes)
            if mine:
                return mine
            if time.monotonic() >= end:
                if wait > 0:
                    self._leave_queue(owner)
                raise Busy(describe(other, self.now()) + (
                    f" (waited {wait:.0f} s)" if wait > 0 else ""))
            time.sleep(poll)

    def _leave_queue(self, owner: str) -> None:
        with self._writing():
            data = self._read()
            data["queue"] = [t for t in self._waiting(data) if t["owner"] != owner]
            self._write(data)

    def release(self, owner: str) -> bool:
        """Release owner's lock (and their place in the queue). False if it wasn't held; Busy if
        someone else holds it."""
        with self._writing():
            data = self._read()
            holder = data["holder"]
            data["queue"] = [t for t in self._waiting(data) if t["owner"] != owner]
            if holder and holder.get("owner") != owner:
                self._write(data)
                raise Busy(f"the lock isn't yours: {describe(holder, self.now())}")
            if holder:
                self._log("released", holder)
                data["holder"] = None
            self._write(data)
            return bool(holder)

    def release_stale(self, by: str = "") -> tuple:
        """(the released holder, '') if it was stale; (holder or None, why not) otherwise."""
        with self._writing():
            data = self._read()
            data["queue"] = self._waiting(data)
            holder = data["holder"]
            why = self.why_not_stale(holder) if holder else "nobody holds the lock"
            if holder and not why:
                self._log("released stale", holder, by=by or "release-stale")
                data["holder"] = None
            self._write(data)
            return holder, why

    def status(self) -> dict:
        """{"holder": entry or None, "stale": why not stale ('' = stale), "queue": [...]}. Changes nothing."""
        with self._writing():
            data = self._read()
        holder = data["holder"]
        return {"holder": holder, "stale": self.why_not_stale(holder) if holder else None,
                "queue": self._waiting(data)}

    @contextmanager
    def hold(self, owner: str, runs: str, wait: float = 0, notes: list = None):
        """The lock for as long as the block runs, followed by this process; released when the block
        ends, however it ends. A lock the owner took before (by hand) is left to them."""
        before = self.status()["holder"]
        had_it = bool(before and before.get("owner") == owner)
        if had_it:
            self.take(owner, before.get("runs") or runs, notes=notes)     # only: still in use
        else:
            self.take(owner, runs, pid=os.getpid(), wait=wait, notes=notes)
        try:
            yield
        finally:
            if not had_it:
                try:
                    self.release(owner)
                except Busy:
                    pass                                # someone released it as stale meanwhile


def _clock(moment) -> str:
    return time.strftime("%H:%M", time.localtime(float(moment))) if moment else "?"


def describe(entry: dict, now: float, verb: str = "has it") -> str:
    """'dusk-wing session has it for the game since 14:02 (pid 1234, active 3 min ago)'."""
    if not entry:
        return "nobody has the lock"
    if "since" in entry and "taken" not in entry:
        return f"{entry['owner']} is waiting first (for the {RUNS_WORDS.get(entry.get('runs'), entry.get('runs'))})"
    ago = (now - float(entry.get("active") or now)) / 60
    pid = f"pid {entry['pid']}, " if entry.get("pid") else ""
    return (f"{entry['owner']} {verb} for the {RUNS_WORDS.get(entry.get('runs'), entry.get('runs'))} since "
            f"{_clock(entry.get('taken'))} ({pid}active {ago:.0f} min ago)")


RUNS_WORDS = {"game": "game", "ck": "Creation Kit", "xedit": "xEdit"}


def hold(cfg, owner: str, runs: str, wait: float = 0, notes: list = None):
    """Ledger(folder(cfg)).hold(...): the lock around one of the kit's own launches."""
    return Ledger(folder(cfg)).hold(owner, runs, wait=wait, notes=notes)
