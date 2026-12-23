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

Reading the log (`show`): the log is full of other mods' lines, so we keep only the entries about
ours. An entry is a line with a time stamp plus the lines under it (an error's "stack:" lines).
It's ours when one of its lines names one of our scripts (the .psc files in a moth-priest-mods
clone, as whole words in any case: the game writes script names in lower case too) or one of
our plugins (the own_plugins patterns, e.g. "Moth Priest - *").
"""
import os
import re

from . import xedit
from .programs import running   # is the game running? (tests patch papyrus_log.running)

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


def check_profile(folder: str) -> None:
    if not os.path.isdir(folder):
        raise Refused(f"MO2 has no '{xedit.PROFILE}' profile here: {folder}")
    settings = get_values(_read(os.path.join(folder, "settings.ini")), "General")
    if settings.get("localsettings", "").lower() != "true":
        raise Refused(f"the {xedit.PROFILE} profile uses the game's shared inis (every profile's). Turn on "
                      "'Use profile-specific game INI files' for it in MO2 first.")


def _switches(folder: str) -> list:
    """Which of the KEYS are on, as the game will see it: skyrimcustom.ini wins over skyrim.ini."""
    values = get_values(_read(os.path.join(folder, "skyrim.ini")), SECTION)
    values.update(get_values(_read(os.path.join(folder, "skyrimcustom.ini")), SECTION))
    return [values.get(k.lower(), "0") == "1" for k in KEYS]


def why_silent(folder: str) -> str:
    """Why a log without errors proves nothing with this profile: "logging is off in Mod Dev", or that the kit
    can't tell. "" when the game writes a log. Of the KEYS only the first decides that; the others say more in it."""
    try:
        check_profile(folder)
        return "" if _switches(folder)[0] else f"logging is off in {xedit.PROFILE}"
    except (Refused, OSError, UnicodeDecodeError) as e:
        return f"can't tell whether logging is on ({e})"


def state(folder: str) -> str:
    """'on', 'off' or 'partly on', as the game will see it."""
    on = _switches(folder)
    return "on" if all(on) else "off" if not any(on) else "partly on"


def switch(folder: str, on: bool) -> bool:
    """Set the three keys in the profile's skyrimcustom.ini. Returns False when it was already so
    (then the file isn't written at all)."""
    check_profile(folder)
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


STAMP = re.compile(r"^\[\d\d/\d\d/\d{4} - [^\]]*\]\s*")


def read_log(path: str) -> str:
    with open(path, "rb") as f:
        return f.read().decode("cp1252", errors="replace")   # the game writes 8-bit text


def script_names(repo: str) -> set:
    """The names of our scripts: every .psc file in the mods repo (never inside .git)."""
    names = set()
    for folder, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        names.update(os.path.splitext(n)[0] for n in files if n.lower().endswith(".psc"))
    return names


def entries(text: str) -> list:
    """The log in entries: a time-stamped line plus the lines under it that have no time stamp."""
    found = []
    for line in text.splitlines():
        if STAMP.match(line) or not found:
            found.append([line])
        else:
            found[-1].append(line)
    return found


def _matcher(scripts, plugin_patterns):
    words = sorted(scripts, key=len, reverse=True)
    script_re = re.compile(r"\b(?:" + "|".join(map(re.escape, words)) + r")\b", re.IGNORECASE) if words else None
    # "Moth Priest - *" -> look for "moth priest - " (the part before the first wildcard)
    prefixes = [p for p in (re.split(r"[*?\[]", pat)[0].lower() for pat in plugin_patterns) if p.strip()]

    def is_ours(line: str) -> bool:
        return bool(script_re and script_re.search(line)) or any(p in line.lower() for p in prefixes)
    return is_ours


def ours(text: str, scripts, plugin_patterns) -> list:
    """Only the entries that are about our scripts or plugins."""
    is_ours = _matcher(scripts, plugin_patterns)
    return [e for e in entries(text) if any(is_ours(line) for line in e)]


def kind(entry: list):
    """'error', 'warning' or None (a plain line, such as a Debug.Trace)."""
    rest = STAMP.sub("", entry[0], count=1).lower()
    for word in ("error", "warning"):
        if rest.startswith(word + ":"):
            return word
    return None
