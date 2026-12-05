"""mpm corner --shortcut: "Moth window" shortcuts on the Desktop and in the Start menu.

A click on either opens the corner window (or, when it's open already, brings it to the front).
Each shortcut starts pythonw.exe (Python without a console window) with this kit's mpm.py and
"corner", and shows the moth: moth.ico, made here from the moth pictures in mpm/icons/ and kept
in the "builds" folder (a Windows shortcut wants an .ico file, not a .png).

The shortcuts are made by Windows itself, through PowerShell's WScript.Shell, which comes with
Windows: nothing to install. A missing shortcut is made; one that's there already is kept as it
is, and only replaced with --force.
Windows only.
"""
import base64
import os
import struct
import subprocess
import sys

NAME = "Moth window.lnk"
ICON = "moth.ico"
DESCRIPTION = "The mpm corner window (Moth Priest dev kit)"


def on_windows() -> bool:
    return os.name == "nt"


def make_icon(pngs: list, out: str) -> str:
    """An .ico holding the PNG pictures as they are (Windows Vista and later read those)."""
    pictures = []
    for path in pngs:
        with open(path, "rb") as f:
            data = f.read()
        width, height = struct.unpack(">II", data[16:24])      # from the PNG's IHDR
        pictures.append((width, height, data))
    head = struct.pack("<HHH", 0, 1, len(pictures))
    offset = 6 + 16 * len(pictures)
    entries, body = b"", b""
    for width, height, data in pictures:
        entries += struct.pack("<BBBBHHII", width % 256, height % 256, 0, 0, 1, 32, len(data), offset + len(body))
        body += data
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "wb") as f:
        f.write(head + entries + body)
    return out


def _q(text: str) -> str:
    """A PowerShell '...' string (a ' inside is doubled)."""
    return "'" + text.replace("'", "''") + "'"


def script(lnk: str, target: str, arguments: str, folder: str, icon: str, description: str) -> str:
    """The PowerShell lines that make one shortcut."""
    return "\n".join([
        f"$l = (New-Object -ComObject WScript.Shell).CreateShortcut({_q(lnk)})",
        f"$l.TargetPath = {_q(target)}",
        f"$l.Arguments = {_q(arguments)}",
        f"$l.WorkingDirectory = {_q(folder)}",
        f"$l.IconLocation = {_q(icon + ',0')}",
        f"$l.Description = {_q(description)}",
        "$l.Save()",
    ])


def run_powershell(text: str) -> str:
    """Runs PowerShell lines without a window; returns what they printed."""
    encoded = base64.b64encode(text.encode("utf-16-le")).decode("ascii")    # no quoting trouble in paths
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                          capture_output=True, text=True, check=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.stdout


def places() -> list:
    """This user's Desktop and Start menu Programs folders (wherever Windows keeps them, OneDrive too)."""
    out = run_powershell("[Environment]::GetFolderPath('Desktop')\n"
                         "Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs'")
    return [line.strip() for line in out.splitlines() if line.strip()]


def pythonw() -> str:
    return os.path.join(os.path.dirname(sys.executable), "pythonw.exe")


def make(folders: list, kit: str, builds: str, pythonw_exe: str, force: bool = False, powershell=run_powershell) -> tuple:
    """A shortcut in each folder that opens the corner window: the missing ones, and with force
    also the ones there. Returns (shortcuts made, shortcuts kept as they were)."""
    if not os.path.isfile(pythonw_exe):
        raise FileNotFoundError(f"pythonw.exe isn't next to this Python ({pythonw_exe})")
    targets = [os.path.join(folder, NAME) for folder in folders]
    kept = [] if force else [t for t in targets if os.path.exists(t)]
    wanted = [t for t in targets if t not in kept]
    if wanted:
        from .corner import ICONS
        icon = make_icon(ICONS, os.path.join(builds, ICON))
        mpm_py = os.path.join(kit, "mpm.py")
        powershell("\n".join(script(t, pythonw_exe, f'"{mpm_py}" corner', kit, icon, DESCRIPTION) for t in wanted))
    return wanted, kept
