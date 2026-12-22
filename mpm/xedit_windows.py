"""The real xEdit for `mpm xedit`: start it through MO2 (by MO2's command line, or by asking the MO2
that is open) and reach its windows (Windows only).

mpm/xedit.py does the run; this file is the part that needs Windows, so the rest can be tested anywhere.
"""
import subprocess
import time

from . import win32
from .xedit import XEDIT_EXE


class XEditProcess:
    """One running SSEEdit, found by its process ID."""

    def __init__(self, pid: int):
        self.pid = pid

    def alive(self) -> bool:
        return win32.alive(self.pid)

    def windows(self) -> list:
        return win32.process_windows(self.pid)

    def click(self, button) -> None:
        win32.click(button)

    def close(self, hwnd) -> None:
        win32.close(hwnd)

    def kill(self) -> None:
        win32.kill(self.pid)

    def screenshot(self, hwnd):
        return win32.screenshot_bmp(hwnd)

    def messages(self, main_hwnd) -> str:
        """xEdit's Messages pane: the visible TMemo on the main window (a hidden one holds the help text)."""
        memos = [c for c in win32.child_controls(main_hwnd) if c.cls == "TMemo" and c.visible]
        return max((win32.control_text(m.hwnd) for m in memos), key=len, default="")


def start(command: list, wait: float = 120):
    """Run the command (MO2's 'run') and return the SSEEdit it starts, or None.
    MO2 may hand the command to an MO2 that's already open and end at once, so we follow the new
    SSEEdit process, not MO2's."""
    def launch():
        subprocess.Popen(command)
    return start_through(launch, wait)


def start_through(launch, wait: float = 120):
    """launch() gets xEdit started (it asks the open MO2, say) and may return the process id it was
    told. Returns the SSEEdit that started, or None if none shows up within wait seconds.
    Which SSEEdit: the one with that process id, if it is an SSEEdit that wasn't open before;
    otherwise the first new SSEEdit (the id can be a launcher's, or missing).
    OSError when Windows couldn't say even once which programs run: then "none started" isn't known."""
    before = set(win32.pids_of(XEDIT_EXE))
    told = launch()
    end = time.time() + wait
    looked, failed = False, None
    while time.time() < end:
        try:
            new = [p for p in win32.pids_of(XEDIT_EXE) if p not in before]
            looked = True
        except OSError as e:    # Windows couldn't say just now; xEdit is on its way, so look again
            new, failed = [], e
        if new:
            return XEditProcess(told if told in new else new[0])
        time.sleep(0.5)
    if failed and not looked:
        raise failed
    return None
