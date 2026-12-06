"""Other programs: is one running on this PC, and running one without a console window.

running(): by its file name, e.g. "SkyrimSE.exe". Modules that ask import it from here under their
own name, so a test can pretend a program is open in just that module
(mock.patch.object(ready, "running")). Windows only: the processes are listed through mpm/win32.py.

run_without_window(): runs a program (the Papyrus compiler, texconv) and returns what it printed.
Papyrus and texconv keep it under the name run_program, which their tests replace with a fake.
"""
import subprocess


def running(exe_name: str) -> bool:
    from . import win32   # Windows only
    return bool(win32.pids_of(exe_name))


def run_without_window(cmd: list) -> tuple:
    """Runs a program without a console window; returns (exit code, what it printed)."""
    done = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.returncode, (done.stdout or "") + (done.stderr or "")
