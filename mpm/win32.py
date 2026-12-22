"""Look at and press another program's windows, without the mouse or keyboard (Windows only).

Used by `mpm xedit` to watch xEdit's dialogs, read its Messages pane, take a picture of a dialog
it doesn't know, and stop xEdit's process. Standard library only (ctypes).

Ported from AgentCreationKit's ack/win32.py (IronAdamant, MIT License,
https://github.com/IronAdamant/AgentCreationKit):

    Copyright (c) 2026 IronAdamant
    Permission is hereby granted, free of charge, to any person obtaining a copy of this software
    and associated documentation files (the "Software"), to deal in the Software without restriction,
    including without limitation the rights to use, copy, modify, merge, publish, distribute,
    sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions: The above copyright notice and this
    permission notice shall be included in all copies or substantial portions of the Software.
    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.

Changes from theirs: no file-version reader, process lists come from Windows' own `tasklist`, and
hung() is ours.
"""
import csv
import ctypes
import struct
import subprocess
from ctypes import wintypes
from dataclasses import dataclass, field

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowEnabled.argtypes = [wintypes.HWND]
user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.GetWindow.restype = wintypes.HWND
user32.SendMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.PostMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowDC.argtypes = [wintypes.HWND]
user32.GetWindowDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.IsHungAppWindow.argtypes = [wintypes.HWND]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.c_uint]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, ctypes.c_uint, ctypes.c_uint,
                            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

GW_OWNER = 4
BM_CLICK = 0x00F5
WM_CLOSE = 0x0010
WM_GETTEXT, WM_GETTEXTLENGTH = 0x000D, 0x000E
PW_RENDERFULLCONTENT = 0x2
SYNCHRONIZE, PROCESS_TERMINATE = 0x00100000, 0x0001
TASKLIST_SECONDS = 15       # tasklist answers in a tenth of a second; one this slow never will


@dataclass
class Control:
    hwnd: int
    cls: str
    text: str
    visible: bool
    enabled: bool

    @property
    def is_button(self) -> bool:
        # Windows' own buttons and Delphi's (xEdit is written in Delphi) are all BUTTON controls underneath.
        return self.cls.lower() in ("button", "tbutton", "tbitbtn")


@dataclass
class Window:
    hwnd: int
    cls: str
    title: str
    controls: list = field(default_factory=list)

    @property
    def buttons(self) -> list:
        return [c for c in self.controls if c.is_button and c.visible]

    @property
    def texts(self) -> list:
        return [c.text for c in self.controls if c.text and not c.is_button and c.visible]


def _text(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _cls(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _pid_of_window(hwnd) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def child_controls(hwnd) -> list:
    found = []

    def each(h, _):
        found.append(Control(h, _cls(h), _text(h), bool(user32.IsWindowVisible(h)), bool(user32.IsWindowEnabled(h))))
        return True

    user32.EnumChildWindows(hwnd, WNDENUMPROC(each), 0)
    return found


def process_windows(pid: int) -> list:
    """The visible top-level windows of one process, with their controls."""
    found = []

    def each(h, _):
        if _pid_of_window(h) == pid and user32.IsWindowVisible(h):
            found.append(Window(h, _cls(h), _text(h)))
        return True

    user32.EnumWindows(WNDENUMPROC(each), 0)
    for w in found:
        w.controls = child_controls(w.hwnd)
    return found


def hung(pids: list) -> bool:
    """Does Windows call a visible window of one of these processes "Not responding"? Asking Windows, not
    the window: a program that hangs can't hold us up."""
    found = []

    def each(h, _):
        if user32.IsWindowVisible(h) and _pid_of_window(h) in pids and user32.IsHungAppWindow(h):
            found.append(h)
        return True

    user32.EnumWindows(WNDENUMPROC(each), 0)
    return bool(found)


def click(control: Control) -> None:
    """Press a button by sending it a message: no mouse, no focus needed."""
    user32.SendMessageW(control.hwnd, BM_CLICK, 0, 0)


def close(hwnd) -> None:
    """Ask a window to close, as its X button does. (xEdit saves changed plugins when it closes.)"""
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def control_text(hwnd) -> str:
    """All the text of a control in another program (xEdit's Messages pane is one).
    xEdit's pane answers with 8-bit text even when asked for UTF-16, so both are handled."""
    n = user32.SendMessageW(hwnd, WM_GETTEXTLENGTH, 0, 0)
    buf = ctypes.create_string_buffer(2 * n + 4)
    user32.SendMessageW(hwnd, WM_GETTEXT, n + 1, ctypes.cast(buf, ctypes.c_void_p).value)
    raw = buf.raw
    if n > 1 and raw[1:2] == b"\0":   # real UTF-16
        return raw.decode("utf-16-le", "replace").split("\0")[0]
    return raw.split(b"\0")[0].decode("utf-8", "replace")


def screenshot_bmp(hwnd):
    """A picture of one window (even if covered) as a .bmp file's bytes, or None."""
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        return None
    wdc = user32.GetWindowDC(hwnd)
    mdc = gdi32.CreateCompatibleDC(wdc)
    bmp = gdi32.CreateCompatibleBitmap(wdc, w, h)
    old = gdi32.SelectObject(mdc, bmp)
    try:
        user32.PrintWindow(hwnd, mdc, PW_RENDERFULLCONTENT)
        head = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)   # 32-bit, top-down
        info = ctypes.create_string_buffer(head, 44)
        pixels = ctypes.create_string_buffer(w * h * 4)
        if not gdi32.GetDIBits(mdc, bmp, 0, h, pixels, info, 0):
            return None
        return struct.pack("<2sIHHI", b"BM", 14 + 40 + w * h * 4, 0, 0, 54) + head + pixels.raw
    finally:
        gdi32.SelectObject(mdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mdc)
        user32.ReleaseDC(hwnd, wdc)


def alive(pid: int) -> bool:
    h = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not h:
        return False
    try:
        return kernel32.WaitForSingleObject(h, 0) == 0x102   # WAIT_TIMEOUT: still running
    finally:
        kernel32.CloseHandle(h)


def kill(pid: int) -> bool:
    """Stop a process at once. A stopped program writes nothing more: no save on the way out."""
    h = kernel32.OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, False, pid)
    if not h:
        return False
    try:
        kernel32.TerminateProcess(h, 1)
        return kernel32.WaitForSingleObject(h, 10000) == 0
    finally:
        kernel32.CloseHandle(h)


def pids_of(exe_name: str) -> list:
    """The process IDs of every running program with this exe name (e.g. 'SSEEdit.exe').
    OSError when Windows' tasklist fails or hangs: "can't tell" must never look like "not running"."""
    try:
        done = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {exe_name}", "/FO", "CSV", "/NH"],
                              capture_output=True, text=True, errors="replace", timeout=TASKLIST_SECONDS,
                              creationflags=subprocess.CREATE_NO_WINDOW)     # no window flashing up
    except subprocess.TimeoutExpired:
        raise OSError(f"can't tell if {exe_name} is running: tasklist didn't answer in {TASKLIST_SECONDS} s") from None
    if done.returncode:
        raise OSError(f"can't tell if {exe_name} is running: tasklist said {(done.stderr or '').strip() or done.returncode}")
    return [int(row[1]) for row in csv.reader(done.stdout.splitlines())
            if len(row) > 1 and row[0].lower() == exe_name.lower()]
