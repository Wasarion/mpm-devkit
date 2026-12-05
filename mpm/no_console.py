"""When mpm runs without a console, it shows why in a message box when something goes wrong.

Started with pyw (pythonw.exe), as the Moth window shortcut does, Python has no console: what
the kit prints goes nowhere, so a refusal ("Refused: ...") or a crash looked like nothing at
all. run() keeps what's printed, and when the command doesn't end well (exit code not 0, a
crash, or words argparse doesn't know) it shows the end of it in a Windows message box.
With a console it only runs the command, as before.

It can't help when pyw is given a wrong path to mpm.py: then Python stops before the kit runs.
Use the full path (pyw H:\\path\\to\\mpm\\mpm.py corner) or the Moth window shortcut.
"""
import io
import os
import sys
import traceback
from contextlib import redirect_stderr, redirect_stdout

MOST_LINES = 25


def has_console() -> bool:
    return sys.stdout is not None


def message_box(title: str, text: str) -> None:
    """A Windows message box (no Tkinter needed); elsewhere nothing."""
    if os.name != "nt":
        return
    import ctypes
    MB_ICONWARNING, MB_SETFOREGROUND, MB_TOPMOST = 0x30, 0x10000, 0x40000
    ctypes.windll.user32.MessageBoxW(None, text, title, MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST)


def _end(text: str) -> str:
    lines = [line.rstrip() for line in text.strip().splitlines()]
    if len(lines) > MOST_LINES:
        lines = ["(…)"] + lines[-MOST_LINES:]
    return "\n".join(lines)


def run(main, argv: list, show=message_box, console=None) -> int:
    """main(argv), and a message box with what it printed when it didn't end well without a console."""
    if console is None:
        console = has_console()
    if console:
        return main(argv)
    out = io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(out):
            code = main(argv)
    except SystemExit as e:                 # argparse: words it doesn't know, or --help
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 2)
    except Exception:
        out.write("\n" + traceback.format_exc(limit=3))
        code = 1
    if code:
        what = " ".join(["mpm", *argv[:1]])
        show(f"{what}: didn't work", _end(out.getvalue()) or f"It stopped with exit code {code}.")
    return code
