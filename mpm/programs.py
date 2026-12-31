"""Other programs: is one running on this PC, and running one without a console window.

running(): by its file name, e.g. "SkyrimSE.exe". Modules that ask import it from here under their
own name, so a test can pretend a program is open in just that module
(mock.patch.object(ready, "running")). Windows only: the processes are listed through mpm/win32.py.

open_now(), hung(): the same for the Moth window and the studio, which ask every few seconds for days.
They read Windows' own list of processes, so no program (tasklist) is started each time.

run_without_window(): runs a program (the Papyrus compiler, texconv) and returns what it printed.
Papyrus, Papyrus Analyzer and texconv keep it under the name run_program, which their tests replace with a fake.
"""
import os
import subprocess


def running(exe_name: str) -> bool:
    from . import win32   # Windows only
    return bool(win32.pids_of(exe_name))


def _listed(exe_name: str, table: dict) -> list:
    return [pid for pid, (_, name) in table.items() if name.lower() == exe_name.lower()]


def open_now():
    """is_open(exe_name) -> bool, all from one list of the programs open now. OSError if there is no list."""
    from . import lock
    table = lock.processes()
    if not table:
        raise OSError("Windows gave no list of the open programs")
    return lambda exe_name: bool(_listed(exe_name, table))


def hung(exe_name: str) -> bool:
    """Does Windows call this program "Not responding"? False when it isn't open (or not on Windows)."""
    from . import lock
    pids = _listed(exe_name, lock.processes()) if os.name == "nt" else []
    if not pids:
        return False
    from . import win32
    return win32.hung(pids)


def run_without_window(cmd: list, cwd: str = None, encoding: str = None) -> tuple:
    """Runs a program without a console window (in the folder cwd); returns (exit code, what it printed).
    encoding: what the program writes its text in (default: Windows' own)."""
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding=encoding, errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.returncode, (done.stdout or "") + (done.stderr or "")
