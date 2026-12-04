"""Papyrus logging on or off, in MO2's Mod Dev profile only.

With logging on, the game writes what our scripts do (and their Debug.Trace lines) to
Papyrus.0.log, which is how a script is tested. It slows the game a little, so it's off
when we aren't testing.

The switch goes into the Mod Dev profile's own skyrimcustom.ini, in a [Papyrus] section:
    bEnableLogging          write the log at all
    bEnableTrace            include Debug.Trace lines
    bLoadDebugInformation   line numbers in the errors
skyrimcustom.ini wins over skyrim.ini, so skyrim.ini is never changed. Only these lines change;
every other line of the file stays as it was (line ends too).

The profile must have its own inis (MO2: "Use profile-specific game INI files"). Without that,
the inis are the game's shared ones, used by every profile, and this command refuses.
"""
import os

from . import xedit

KEYS = ("bEnableLogging", "bEnableTrace", "bLoadDebugInformation")
SECTION = "Papyrus"
LOG = os.path.join("My Games", "Skyrim Special Edition", "Logs", "Script", "Papyrus.0.log")


class Refused(Exception):
    """Nothing was changed, because it couldn't be done safely. Exit code 2."""


def _newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _section_name(line: str):
    s = line.strip()
    return s[1:-1].strip().lower() if s.startswith("[") and s.endswith("]") else None


def get_values(text: str, section: str) -> dict:
    """The keys and values of one section, names in lower case."""
    found, inside = {}, False
    for line in text.splitlines():
        name = _section_name(line)
        if name is not None:
            inside = name == section.lower()
        elif inside and "=" in line and not line.lstrip().startswith(";"):
            key, value = line.split("=", 1)
            found[key.strip().lower()] = value.strip()
    return found


def set_values(text: str, section: str, values: dict) -> str:
    """The ini text with these keys set in this section. Keys already there are changed where they are,
    missing ones go at the end of the section, and a missing section goes at the end of the file."""
    nl = _newline(text)
    lines = text.splitlines(keepends=True)
    todo = {k.lower(): (k, v) for k, v in values.items()}
    out, inside, section_seen = [], False, False

    def add_missing():
        # before the blank lines that end the section
        at = len(out)
        while at > 0 and not out[at - 1].strip():
            at -= 1
        if at > 0 and not out[at - 1].endswith(("\n", "\r")):
            out[at - 1] += nl
        for key, value in todo.values():
            out.insert(at, f"{key}={value}{nl}")
            at += 1
        todo.clear()

    for line in lines:
        name = _section_name(line)
        if name is not None:
            if inside:
                add_missing()
            inside = name == section.lower()
            section_seen = section_seen or inside
        elif inside and "=" in line:
            key = line.split("=", 1)[0].strip().lower()
            if key in todo:
                ending = line[len(line.rstrip("\r\n")):]
                _, value = todo.pop(key)
                line = f"{line.split('=', 1)[0]}={value}{ending}"
        out.append(line)
    if inside:
        add_missing()
    if todo:   # no such section yet
        if out and not out[-1].endswith(("\n", "\r")):
            out[-1] += nl
        if out:
            out.append(nl)
        out.append(f"[{section}]{nl}")
        out += [f"{key}={value}{nl}" for key, value in todo.values()]
    return "".join(out)


def _read(path: str) -> str:
    if not os.path.isfile(path):
        return ""
    with open(path, "rb") as f:
        return f.read().decode("cp1252")    # the game's inis are 8-bit text


def _check_profile(folder: str) -> None:
    if not os.path.isdir(folder):
        raise Refused(f"MO2 has no '{xedit.PROFILE}' profile here: {folder}")
    settings = get_values(_read(os.path.join(folder, "settings.ini")), "General")
    if settings.get("localsettings", "").lower() != "true":
        raise Refused(f"the {xedit.PROFILE} profile uses the game's shared inis (every profile's). Turn on "
                      "'Use profile-specific game INI files' for it in MO2 first.")


def state(folder: str) -> str:
    """'on', 'off' or 'partly on', as the game will see it: skyrimcustom.ini wins over skyrim.ini."""
    values = get_values(_read(os.path.join(folder, "skyrim.ini")), SECTION)
    values.update(get_values(_read(os.path.join(folder, "skyrimcustom.ini")), SECTION))
    on = [values.get(k.lower(), "0") == "1" for k in KEYS]
    return "on" if all(on) else "off" if not any(on) else "partly on"


def switch(folder: str, on: bool) -> bool:
    """Set the three keys in the profile's skyrimcustom.ini. Returns False when it was already so
    (then the file isn't written at all)."""
    _check_profile(folder)
    if state(folder) == ("on" if on else "off"):
        return False
    path = os.path.join(folder, "skyrimcustom.ini")
    old = _read(path)
    new = set_values(old, SECTION, {k: "1" if on else "0" for k in KEYS})
    if new == old:
        return False
    with open(path, "wb") as f:
        f.write(new.encode("cp1252"))
    return True


def profile_dir(cfg) -> str:
    return os.path.join(xedit.instance_dir(cfg.mo2_instance), "profiles", xedit.PROFILE)


def running(exe_name: str) -> bool:
    from . import win32   # Windows only
    return bool(win32.pids_of(exe_name))


def log_path() -> str:
    """Where the game writes Papyrus.0.log: My Games in your Documents folder (which Windows may have moved)."""
    documents = os.path.join(os.path.expanduser("~"), "Documents")
    try:
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            documents = os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0])
    except (ImportError, OSError):
        pass
    return os.path.join(documents, LOG)
