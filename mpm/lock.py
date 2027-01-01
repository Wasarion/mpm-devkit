"""One game, Creation Kit or xEdit at a time on this PC, across every Claude session and every clone.

Several Claude sessions may work on this PC at once. Two games, or the game and the Creation Kit,
running from the same MO2 profile get in each other's way (files held open, one save over another).
So before one is started, its session takes the lock: a small ledger file, lock.json, in one folder
for the whole PC (outside any repo, so every clone of the kit shares it):

    %USERPROFILE%\\.mpm-devkit\\lock\\lock.json     (the "lock_dir" setting, or MPM_LOCK_DIR, moves it)

Not in AppData: Windows gives an app from a package (the Claude app is one) its own private copy of
what it makes there, so Claude's tools and your own Terminal each had a lock.json of their own (seen
on 15 Dec 2026). Your user folder itself is the same for both.

It says who holds the lock and who waits for it:

    {"holder": {"owner": "dusk-wing session", "runs": "game", "pid": 1234, "pid_started": "...",
                "taken": 1765700000.0, "active": 1765700000.0},
     "queue":  [{"owner": "quest-doctor session", "runs": "ck", "pid": 5678, "pid_started": "...",
                 "since": 1765700100.0}]}

The rules:
- take: free (or already yours: then it only says you're still busy, also while others wait) -> it's
  yours. Someone else's -> refused, naming them; with wait > 0 you join the queue and get it when it's
  your turn (first come, first served). A waiter whose process has gone is dropped from the queue.
- Yours means: your name, and not taken by another process that still runs. Two sessions can use one
  name; the second is refused like anyone else. A name whose process has gone is all there is to go by.
- A lock taken by hand (mpm lock take) follows the session's own program: see session_process().
- release: only by its owner.
- A lock its owner forgot is "stale", and anyone may release it, only when all of these hold:
  its process (pid, and the time it started, so a new program with the same number doesn't count)
  has gone, it has been quiet (no take by its owner) for QUIET_MINUTES, and no program of the kind it
  guards (SkyrimSE.exe for the game...) is running. Anything that can't be told counts as "still busy".
  take releases a stale lock on its own, by the same rules.
- One program can be the process of many sessions (the Claude app), so it may run on when the session that
  took the lock has ended: that can't be told. A lock that is quiet, with no program of its kind open, but
  whose process still runs, is not released; the message only says how, for who knows that session has ended.
- hold(): the kit's own launches (mpm xedit) take the lock with their own process, and release it
  when the program they guard has finished, also when the run fails.
- The log is only for looking back: a log that can't be written never stops a take or a release.

Two sessions writing at once: every change happens while holding lock.json.writing, a file made with
os.O_CREAT | os.O_EXCL (only one maker can succeed, on Windows too); a writer that died leaves it,
and after MUTEX_STALE_SECONDS it is removed (by one waiter at a time: see _clear_dead_writer). A
writer waits MUTEX_PATIENCE_SECONDS for its turn. The new ledger is written to a file of its own and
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
import re
import sys
import threading
import time
from contextlib import contextmanager

QUIET_MINUTES = 30
MUTEX_STALE_SECONDS = 30        # a lock.json.writing older than this was left by a writer that died
MUTEX_PATIENCE_SECONDS = 45     # how long a writer waits for its turn: longer than the line above, so a
                                # writer that died just before we came is waited out, not given up on
MUTEX_PAUSE_MOST = 0.1          # seconds: the longest pause before trying again while another writer writes
RUNS = {                        # what a lock may guard, and the programs that mean it is still in use
    "game": ("SkyrimSE.exe", "skse64_loader.exe"),
    "ck": ("CreationKit.exe",),
    "xedit": ("SSEEdit.exe",),
}
LEDGER = "lock.json"
MUTEX = LEDGER + ".writing"
CLEARING = MUTEX + ".clearing"  # held while a dead writer's MUTEX is removed (see _clear_dead_writer)
LOG = "lock-log.jsonl"
DEFAULT_NAME = re.compile(r"mpm \w+( \((session )?\d+\))?$")       # default_owner's here, and mpm/game.py's
# Programs that only start another one, or that end when their command has: never the session itself.
# Names without ".exe", small letters; every python... (python3.12, pythonw) counts too.
LAUNCHERS = ("py", "pyw", "bash", "sh", "dash", "zsh", "fish", "cmd", "powershell", "pwsh", "conhost",
             "openconsole", "env", "sudo", "timeout")


class Busy(Exception):
    """Someone else holds the lock (the message names them), or it can't be released by you."""


class LedgerError(Exception):
    """lock.json can't be read: the message says where it is. Never treated as free."""


def default_folder(env=None) -> str:
    """In the user's own folder, never in AppData, which isn't the same for every program (see the top)."""
    env = os.environ if env is None else env
    return os.path.join(env.get("USERPROFILE") or os.path.expanduser("~"), ".mpm-devkit", "lock")


def folder(cfg=None) -> str:
    """The lock's folder: the "lock_dir" setting, else MPM_LOCK_DIR, else default_folder()."""
    return (getattr(cfg, "lock_dir", "") or os.environ.get("MPM_LOCK_DIR") or default_folder())


def same_name(owner: str) -> str:
    """What to say to someone refused by a lock that has their own name."""
    return (": the same name as yours, but taken by another process that still runs. Another "
            "session? Use a name of your own. This session, from another window? Release it "
            f"first (py mpm.py lock release --owner \"{owner}\")")


def is_default_name(owner: str) -> bool:
    """Is this a name the kit made up because no --owner was given ("mpm game", "mpm ck (session 1234)")?"""
    return bool(DEFAULT_NAME.match(owner or ""))


def default_owner(what: str) -> str:
    """The owner name when none is given: MPM_LOCK_OWNER (a session's name), else a name of this run's
    own, e.g. 'mpm xedit (1234)' with mpm's process id, so two runs at once never share a name."""
    return os.environ.get("MPM_LOCK_OWNER") or f"{what} ({os.getpid()})"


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


def processes() -> dict:
    """{process id: (its parent's process id, its program's name)} for every process on this PC.
    {} where that can't be read (only Windows and Linux are known)."""
    if sys.platform == "win32":
        return _windows_processes()
    table = {}
    try:
        numbers = [name for name in os.listdir("/proc") if name.isdigit()]
    except OSError:
        return table
    for number in numbers:
        try:
            with open(f"/proc/{number}/stat", encoding="ascii", errors="replace") as f:
                name, rest = f.read().rsplit(")", 1)        # "1234 (bash) S 1200 ...": state, then the parent
            table[int(number)] = (int(rest.split()[1]), name.split("(", 1)[1])
        except (OSError, IndexError, ValueError):
            pass                                            # it ended while we looked
    return table


def _windows_processes() -> dict:
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):                          # Windows' PROCESSENTRY32W
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = k.CreateToolhelp32Snapshot(0x2, 0)           # TH32CS_SNAPPROCESS: a list of all processes
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return {}
    table = {}
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        more = k.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            table[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
            more = k.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        k.CloseHandle(snapshot)
    return table


def _is_launcher(name: str) -> bool:
    name = name.lower().removesuffix(".exe")
    return name in LAUNCHERS or name.startswith("python")


def _started_later(one, other) -> bool:
    """Did `one` start after `other`? Both as process_started() gives them; False if that can't be told."""
    try:
        return int(one.rsplit(":", 1)[-1]) > int(other.rsplit(":", 1)[-1])
    except (AttributeError, ValueError):
        return False


def session_process(pid=None, table=None, started=process_started):
    """The process a lock taken by hand follows: the session that typed `py mpm.py lock take`.

    That isn't mpm's parent. Under `py mpm.py` the parent is py.exe, which ends with the command: a
    lock that followed it would count as "its process has gone" at once. So walk up from this
    process (pid: another one to start from), past the launchers and shells (LAUNCHERS), to the first
    program that stays: claude.exe, a terminal... Returns its process id, or None if there is none.
    Every command of one session ends up at the same process, so taking the lock again is recognised.
    table (as processes() gives it) and started (as process_started) can be replaced by tests."""
    table = processes() if table is None else table
    pid = pid or os.getpid()
    born, seen = started(pid), {pid}
    while True:
        parent = table.get(pid, (0, ""))[0]
        if parent not in table or parent in seen:
            return None
        parent_born = started(parent)
        # Windows keeps the parent's number after the parent has ended, and may give it to a new
        # program: one that started after its "child" isn't the parent.
        if parent_born is None or _started_later(parent_born, born):
            return None
        if not _is_launcher(table[parent][1]):
            return parent
        seen.add(parent)
        pid, born = parent, parent_born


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
    def _writing(self):
        os.makedirs(self.folder, exist_ok=True)
        mutex = os.path.join(self.folder, MUTEX)
        patience = MUTEX_PATIENCE_SECONDS
        end = time.monotonic() + patience
        pause = 0.005
        while True:
            last = time.monotonic() > end   # looked at before the try: the PC may stand still (asleep) at any point
            try:
                fd = os.open(mutex, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except (FileExistsError, PermissionError):  # Windows says PermissionError while it's being removed
                if _left_by_a_dead_writer(mutex) and _clear_dead_writer(mutex):
                    continue                    # the way is free: try again, also when the time is up
                if last:
                    raise LedgerError(f"{mutex} has been there for {patience:.0f} s: another mpm is writing "
                                      "the lock, or one died. If no mpm runs, delete that file (and "
                                      f"{CLEARING} next to it, if it is there).") from None
                time.sleep(pause)
                pause = min(pause * 2, MUTEX_PAUSE_MOST)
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
        """One more line in lock-log.jsonl. Called after the ledger is written, and never in the way:
        the log is only for looking back, so if it can't be written the take or release still counts."""
        row = {"at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.now())), "what": what,
               "owner": entry.get("owner"), "runs": entry.get("runs"), "pid": entry.get("pid")}
        if by:
            row["by"] = by
        try:
            with open(os.path.join(self.folder, LOG), "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
        except OSError:
            pass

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

    def if_forgotten(self, holder: dict) -> str:
        """What to do when this lock's session has ended without releasing it, or "" while the lock was used
        lately or a program it guards is open."""
        quiet = self.now() - float(holder.get("active") or 0)
        if quiet < self.quiet or self.running(holder.get("runs", "")):
            return ""
        return (f"Nobody has used it for {quiet / 60:.0f} min, and no {RUNS_WORDS.get(holder.get('runs'), 'program')} "
                f"is open. If you know that session has ended: py mpm.py lock release --owner \"{holder['owner']}\"")

    def touch(self, owner: str) -> bool:
        """Marks owner's lock as in use just now, whatever process took it. False: owner doesn't hold it."""
        with self._writing():
            data = self._read()
            holder = data["holder"]
            if not holder or holder.get("owner") != owner:
                return False
            holder["active"] = self.now()
            self._write(data)
            return True

    def _waiting(self, data: dict) -> list:
        """The queue without the waiters whose process has gone."""
        return [t for t in data["queue"] if self.alive(t.get("pid"), t.get("pid_started"))]

    def _entry(self, owner: str, runs: str, pid) -> dict:
        return {"owner": owner, "runs": runs, "pid": pid, "pid_started": process_started(pid) if pid else None}

    def _ours(self, holder: dict, owner: str, pid) -> bool:
        """Is this lock ours already? The name alone doesn't say: two sessions can use one name (two
        `mpm xedit` at once did). Ours: our name, and it follows no process, our own process (pid), or
        one that has gone. Not ours: our name, but taken by another process that still runs."""
        if holder.get("owner") != owner:
            return False
        theirs = holder.get("pid")
        return not theirs or theirs == pid or not self.alive(theirs, holder.get("pid_started"))

    def _try(self, owner: str, runs, pid, ticket_pid, queue: bool, notes: list):
        """One look at the ledger: take it if we may. Returns (the holder entry if ours, else None,
        and who is in our way: the holder or the first waiter). runs None: not said (see take)."""
        with self._writing():
            data = self._read()
            data["queue"] = self._waiting(data)
            holder, now, mine, log = data["holder"], self.now(), None, []
            if holder and self._ours(holder, owner, pid):       # ours already: only "still busy",
                holder["active"] = now                          # whoever waits in the queue
                holder["runs"] = runs or holder.get("runs") or "game"
                if pid and pid != holder.get("pid"):            # our name, left by a process that has gone
                    holder.update(self._entry(owner, holder["runs"], pid))
                notes.append("already yours: marked as active now")
                mine = holder
            else:
                if holder and not self.why_not_stale(holder):
                    log.append(("released stale", holder, owner))
                    notes.append(f"released {holder['owner']}'s stale lock ({holder.get('runs')}, "
                                 f"quiet since {_clock(holder.get('active'))})")
                    holder = data["holder"] = None
                if not holder and (not data["queue"] or data["queue"][0]["owner"] == owner):    # free, and
                    mine = holder = data["holder"] = dict(self._entry(owner, runs or "game", pid),  # our turn
                                                          taken=now, active=now)
                    log.append(("taken", holder, ""))
            if mine:
                data["queue"] = [t for t in data["queue"] if t["owner"] != owner]
            elif queue and not any(t["owner"] == owner for t in data["queue"]):
                data["queue"].append(dict(self._entry(owner, runs or "game", ticket_pid), since=now))
            self._write(data)
            for what, entry, by in log:
                self._log(what, entry, by)
            return mine, holder or data["queue"][0]

    def take(self, owner: str, runs: str = None, pid=None, wait: float = 0, poll: float = 1.0,
             notes: list = None) -> dict:
        """Take the lock for owner, or raise Busy naming who has it. runs: what it guards ("game", "ck",
        "xedit"); None means the game, or when taking it again, what it guarded already. pid: the
        process the lock follows (default: none). wait: seconds to wait in the queue. Taking it again
        only marks it active."""
        owner = (owner or "").strip()
        if not owner:
            raise ValueError("the lock needs an owner name (--owner)")
        if runs is not None and runs not in RUNS:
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
                name = same_name(owner) if other.get("owner") == owner and "taken" in other else ""
                forgotten = self.if_forgotten(other) if "taken" in other else ""
                raise Busy(describe(other, self.now()) + name + (
                    f" (waited {wait:.0f} s)" if wait > 0 else "") + (f". {forgotten}" if forgotten else ""))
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
            data["holder"] = None
            self._write(data)
            if holder:
                self._log("released", holder)
            return bool(holder)

    def release_stale(self, by: str = "") -> tuple:
        """(the released holder, '') if it was stale; (holder or None, why not) otherwise."""
        with self._writing():
            data = self._read()
            data["queue"] = self._waiting(data)
            holder = data["holder"]
            why = self.why_not_stale(holder) if holder else "nobody holds the lock"
            if holder and not why:
                data["holder"] = None
            self._write(data)
            if holder and not why:
                self._log("released stale", holder, by=by or "release-stale")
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
        ends, however it ends. A lock this session took before (by hand) is left to it. The same
        name held by another process that still runs is someone else's: Busy."""
        before = self.status()["holder"]
        # Taken by hand, it follows this session's process (session_process), not this run's own.
        had_it = bool(before) and (self._ours(before, owner, os.getpid())
                                   or self._ours(before, owner, session_process()))
        if had_it:
            self.take(owner, pid=before.get("pid"), notes=notes)        # only: still in use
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
                except (LedgerError, OSError) as e:     # said, but never instead of how the run itself ended
                    print(f"The lock couldn't be released: {e}\n  Once that is solved: "
                          f"py mpm.py lock release --owner \"{owner}\"", file=sys.stderr)


def _left_by_a_dead_writer(mutex: str) -> bool:
    try:
        return time.time() - os.path.getmtime(mutex) > MUTEX_STALE_SECONDS
    except OSError:
        return False                        # gone already, or it can't be looked at: not ours to remove


def _clear_dead_writer(mutex: str) -> bool:
    """Remove a lock.json.writing left by a writer that died. True if it was removed here.

    Two waiters can both see the old file. If each then removed "it", the second would remove the
    file the first has just made for itself, and both would write at once. So clearing has a file of
    its own, lock.json.writing.clearing (O_EXCL again: one maker), and whoever made it looks once
    more before it removes anything: while it holds that file, nobody else can swap the old file
    for a new one."""
    guard = os.path.join(os.path.dirname(mutex), CLEARING)
    try:
        os.close(os.open(guard, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except (FileExistsError, PermissionError):
        return False                        # someone else is clearing right now
    try:
        if _left_by_a_dead_writer(mutex):
            os.remove(mutex)
            return True
    except OSError:
        pass
    finally:
        for _ in range(50):
            try:
                os.remove(guard)
                break
            except FileNotFoundError:
                break
            except PermissionError:         # a virus scanner looking at it: try again
                time.sleep(0.02)
    return False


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
