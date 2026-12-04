"""The real xEdit for `mpm xedit`: start it through MO2 and reach its windows (Windows only).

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


def running(exe_name: str) -> list:
    return win32.pids_of(exe_name)


def start(command: list, wait: float = 120):
    """Run the command (MO2's 'run') and return the SSEEdit it starts, or None.
    MO2 may hand the command to an MO2 that's already open and end at once, so we follow the new
    SSEEdit process, not MO2's."""
    before = set(win32.pids_of(XEDIT_EXE))
    subprocess.Popen(command)
    end = time.time() + wait
    while time.time() < end:
        new = [p for p in win32.pids_of(XEDIT_EXE) if p not in before]
        if new:
            return XEditProcess(new[0])
        time.sleep(0.5)
    return None
