"""mpm setup: makes mpm.local.json, the kit's settings for this PC, so nobody has to write it by hand.

It finds what it can (plan), the command asks for the rest and shows everything, and write() saves
it only when told to. What is already in the file is kept as it is: setup only adds.

Where each setting is found, in this order:
    game_dir      the game folder MO2 uses (its ModOrganizer.ini), the Steam libraries, Windows' own
                  record of the game, GOG
    mo2           MO2's download handler (%LOCALAPPDATA%\\ModOrganizer\\nxmhandler.ini names
                  ModOrganizer.exe), else the folders near the kit
    mo2_instance  only written when MO2's instance isn't the default "Skyrim Special Edition"
    xedit         MO2's list of programs, else the folders near the kit
    spriggit      MO2's list of programs, else the folders near the kit
    papyrus_analyzer  the same
    mods_repo     a moth-priest-mods clone (a folder with .git) near the kit
    kit_repo      an mpm-devkit clone near the kit (not needed when the kit runs from its clone)
    private_words your Windows user name, your PC's name and your user folder's name, added to the
                  words already there (a release must never contain them)
"near the kit": the kit's folder's parent and the one above it, a few levels down (doctor.search).

Look holds where to look, so the tests can make a whole PC in a temp folder; this_pc() is the real one.
"""
import json
import ntpath
import os
import re
import shutil
import time
from dataclasses import dataclass, field

from . import config, doctor

DEFAULT_INSTANCE = "Skyrim Special Edition"
SKYRIM_SE = os.path.join("steamapps", "common", "Skyrim Special Edition")


class Refused(ValueError):
    """A value setup can't use: the message says why."""


@dataclass
class Look:
    """Where setup looks on a PC."""
    env: dict                   # USERNAME, COMPUTERNAME, USERPROFILE
    local_mo2: str              # %LOCALAPPDATA%\ModOrganizer: MO2's instances and nxmhandler.ini
    steam: str                  # Steam's folder ("" when there's no Steam)
    gog: list                   # GOG's Skyrim folders
    registry_game: str          # Windows' own record of the game's folder
    roots: list                 # the folders near the kit, where programs and clones are looked for
    kit_dir: str                # the folder mpm.py is in


@dataclass
class Item:
    """One setting: what setup found (or was given), and how to get it when it found nothing."""
    key: str
    label: str
    what: str                   # what the kit uses it for
    value: object = None        # None: not found
    where: str = ""             # where it was found
    new: bool = False           # it isn't in mpm.local.json yet (or changes there)
    get: str = ""               # where to get it, when it isn't found
    ask: str = ""               # the question for a person, when it isn't found ("" = not asked)
    added: list = field(default_factory=list)   # private_words: what the new words are (never the words)


# key: (label, kind, what it is for, where to get it, the file a path must be)
SETTINGS = {
    "game_dir": ("Skyrim Special Edition's folder", "game",
                 "the game's tools and files (vanilla, voice, compile, test, pack)",
                 "install Skyrim Special Edition (Steam or GOG); its folder is the one with SkyrimSE.exe", ""),
    "mo2": ("Mod Organizer 2", "file", "mpm xedit starts xEdit through it",
            "get MO2 from github.com/ModOrganizer2/modorganizer/releases (or Nexus mod 6194)", "ModOrganizer.exe"),
    "mo2_instance": ("MO2 instance", "instance", "deploy, pull, xedit, test and ready find the Mod Dev profile there",
                     "", ""),
    "xedit": ("xEdit", "file", "mpm xedit (checks and cleaning) and texconv for mpm textures",
              "download SSEEdit from Nexus (mod 164) and unzip it", "SSEEdit.exe"),
    "spriggit": ("Spriggit", "file", "mpm spriggit and mpm dialogue (plugins as text)",
                 "download Spriggit's command-line version (Spriggit.CLI, not Spriggit.exe) from "
                 "github.com/Mutagen-Modding/Spriggit/releases and unzip it", "Spriggit.CLI.exe"),
    "papyrus_analyzer": ("Papyrus Analyzer", "file", "mpm script-test (script tests without the game), and more findings in mpm lint",
                         "download it from github.com/SARDONYX-sard/papyrus_analyzer/releases and unzip it", "papyrus_analyzer.exe"),
    "mods_repo": ("Your moth-priest-mods clone", "clone", "every command then takes a mod by its name",
                  "git clone https://github.com/Wasarion/moth-priest-mods <a folder>", "moth-priest-mods"),
    "kit_repo": ("Your mpm-devkit clone", "clone", "mpm ready says whether this copy of the kit is up to date",
                 "git clone https://github.com/Wasarion/mpm-devkit <a folder>", "mpm-devkit"),
    "private_words": ("Private words", "words", "mpm release refuses a mod that contains one", "", ""),
}
QUESTION = {
    "game": "Paste the path of Skyrim Special Edition's folder",
    "file": "Paste the path of {file}",
    "clone": "Paste the path of your {file} folder",
}


def _clean(value: str) -> str:
    """A pasted value: no quotes around it, no spaces at its ends (a path can have single \\)."""
    return value.strip().strip('"').strip("'").strip()


def check(key: str, value: str, look: Look) -> object:
    """The value as it is written, or Refused when the kit can't use it."""
    if key not in SETTINGS:
        raise Refused(f"setup doesn't set \"{key}\"; it sets: {', '.join(SETTINGS)}")
    label, kind, _, _, file = SETTINGS[key]
    if kind == "words":
        return [w for w in (_clean(w) for w in value.split(",")) if w]
    value = _clean(value)
    if not value:
        raise Refused(f"{label}: no value given")
    if kind == "instance":
        names = _instances(look)
        if value not in names:
            raise Refused(f"MO2 has no instance named \"{value}\" (it has: {', '.join(names) or 'none'})")
        return value
    if not os.path.exists(value):
        raise Refused(f"{value} isn't there (check the path, or copy it from the address bar of its folder)")
    if kind == "game":
        if not os.path.isfile(os.path.join(value, "SkyrimSE.exe")):
            raise Refused(f"{value} has no SkyrimSE.exe: it isn't Skyrim Special Edition's folder")
        return value
    if kind == "clone":
        if not os.path.isdir(os.path.join(value, ".git")):
            raise Refused(f"{value} isn't a git clone (it has no .git folder)")
        return value
    if os.path.isdir(value):                       # the folder it is in is fine too
        if os.path.isfile(os.path.join(value, file)):
            return os.path.join(value, file)
        raise Refused(f"{value} has no {file}")
    if key == "spriggit" and os.path.basename(value).lower() != file.lower():
        raise Refused(f"{value} isn't {file}: the kit needs Spriggit's command-line version")
    return value


# --- finding ------------------------------------------------------------------------------------------
def _instances(look: Look) -> list:
    if not os.path.isdir(look.local_mo2):
        return []
    return sorted(n for n in os.listdir(look.local_mo2)
                  if os.path.isfile(os.path.join(look.local_mo2, n, "ModOrganizer.ini")))


def _is_game(folder: str) -> bool:
    return bool(folder) and os.path.isfile(os.path.join(folder, "SkyrimSE.exe"))


def steam_libraries(steam: str) -> list:
    """Steam's own folder and the libraries in its libraryfolders.vdf."""
    if not steam:
        return []
    out = [steam]
    vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
    if os.path.isfile(vdf):
        with open(vdf, encoding="utf-8", errors="replace") as f:
            for path in re.findall(r'"path"\s+"([^"]+)"', f.read()):
                path = path.replace("\\\\", "\\")
                if os.path.normcase(os.path.normpath(path)) not in {os.path.normcase(os.path.normpath(p)) for p in out}:
                    out.append(path)
    return out


def _game(look: Look, ini: dict) -> tuple:
    if _is_game(ini["game"]):
        return ini["game"], "the game folder MO2 uses"
    for library in steam_libraries(look.steam):
        if _is_game(os.path.join(library, SKYRIM_SE)):
            return os.path.join(library, SKYRIM_SE), "a Steam library"
    if _is_game(look.registry_game):
        return look.registry_game, "Windows' record of the game"
    for folder in look.gog:
        if _is_game(folder):
            return folder, "GOG's record of the game"
    return None, ""


def _mo2(look: Look) -> tuple:
    handler = os.path.join(look.local_mo2, "nxmhandler.ini")
    if os.path.isfile(handler):
        with open(handler, encoding="utf-8", errors="replace") as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep and key.endswith("executable") and os.path.isfile(value.strip()):
                    return os.path.normpath(value.strip()), "MO2's download handler (nxmhandler.ini)"
    found = doctor.search(["ModOrganizer.exe"], look.roots)
    return (found, "the folders near the kit") if found else (None, "")


def _program(file: str, look: Look, programs: list) -> tuple:
    found = doctor.search([file], [], programs)
    if found:
        return found, "MO2's list of programs"
    found = doctor.search([file], look.roots)
    return (found, "the folders near the kit") if found else (None, "")


def _clone(name: str, look: Look, deepest: int = 3) -> tuple:
    """A git clone named name in the folders near the kit (not the kit's own folder)."""
    kit = os.path.normcase(os.path.abspath(look.kit_dir))
    for root in look.roots:
        if not os.path.isdir(root):
            continue
        top = root.rstrip("\\/").count(os.sep)
        for folder, dirs, _ in os.walk(root):
            if (os.path.basename(folder).lower() == name.lower() and os.path.isdir(os.path.join(folder, ".git"))
                    and os.path.normcase(os.path.abspath(folder)) != kit):
                return folder, "the folders near the kit"
            if folder.count(os.sep) - top >= deepest:
                dirs[:] = []
            else:
                dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in ("mods", "overwrite", "node_modules")]
    return None, ""


def _private_words(current: list, env: dict) -> tuple:
    """(every word, the labels of the ones added)."""
    words = list(current)
    have = {w.lower() for w in words}
    names = [("your Windows user name", env.get("USERNAME", "")), ("your PC's name", env.get("COMPUTERNAME", ""))]
    home = ntpath.basename((env.get("USERPROFILE") or "").rstrip("\\/"))     # a Windows path, on any system
    names.append(("your user folder's name", home))
    added = []
    for label, value in names:
        if value and value.lower() not in have:
            words.append(value)
            have.add(value.lower())
            added.append(label)
    return words, added


def plan(current: dict, look: Look, sets: dict) -> list:
    """Every setting setup looks after, in order: kept (already set), given (sets), found, or not found.
    Raises Refused for a given value the kit can't use."""
    given = {key: check(key, value, look) for key, value in sets.items()}
    instances = _instances(look)
    instance = given.get("mo2_instance") or current.get("mo2_instance") or (
        DEFAULT_INSTANCE if DEFAULT_INSTANCE in instances or len(instances) != 1 else instances[0])
    ini = doctor.mo2_ini(os.path.join(look.local_mo2, instance))
    items = []
    for key, (label, kind, what, get, file) in SETTINGS.items():
        item = Item(key, label, what)
        if key == "private_words":
            words, item.added = _private_words(given.get(key, []) + list(current.get(key, [])), look.env)
            if not words:
                continue
            item.value, item.new = words, bool(item.added) or bool(given.get(key))
            item.where = "you gave it" if given.get(key) else "already set" if not item.added else "this PC's names"
            items.append(item)
            continue
        if key == "kit_repo" and os.path.isdir(os.path.join(look.kit_dir, ".git")):
            continue                                    # the kit runs from its clone
        if key in given:
            item.value, item.where, item.new = given[key], "you gave it", given[key] != current.get(key)
        elif current.get(key):
            item.value, item.where = current[key], "already set"
        elif kind == "instance":
            if instance == DEFAULT_INSTANCE:
                continue                                # the default needs no line
            item.value, item.where, item.new = instance, "the only MO2 instance", True
        else:
            if kind == "game":
                item.value, item.where = _game(look, ini)
            elif key == "mo2":
                item.value, item.where = _mo2(look)
            elif kind == "file":
                item.value, item.where = _program(file, look, ini["programs"])
            else:
                item.value, item.where = _clone(file, look)
            item.new = item.value is not None
            if item.value is None:
                item.get = get
                item.ask = QUESTION[kind].format(file=file)
        items.append(item)
    return items


# --- writing ------------------------------------------------------------------------------------------
def changes(items: list) -> list:
    return [i for i in items if i.new and i.value is not None]


def merged(current: dict, items: list) -> dict:
    """The file as it will be: what was there, and the new settings."""
    data = dict(current)
    for item in changes(items):
        data[item.key] = item.value
    return data


def write(path: str, data: dict, backups_dir: str) -> str:
    """Writes mpm.local.json. An old one is copied into backups_dir first; returns that copy ("" if none)."""
    backup = ""
    if os.path.exists(path):
        os.makedirs(backups_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = os.path.join(backups_dir, f"mpm.local-{stamp}.json")
        n = 1
        while os.path.exists(backup):
            n += 1
            backup = os.path.join(backups_dir, f"mpm.local-{stamp}-{n}.json")
        shutil.copy2(path, backup)
    temp = path + ".new"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(temp, path)
    return backup


# --- this PC ------------------------------------------------------------------------------------------
def _registry(hive: str, key: str, value: str) -> str:
    try:
        import winreg  # only on Windows
    except ImportError:
        return ""
    try:
        with winreg.OpenKey(getattr(winreg, hive), key) as k:
            return str(winreg.QueryValueEx(k, value)[0] or "")
    except OSError:
        return ""


def _gog() -> list:
    """GOG's Skyrim folders, from its record in Windows."""
    try:
        import winreg
    except ImportError:
        return []
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\GOG.com\Games") as games:
            for n in range(winreg.QueryInfoKey(games)[0]):
                with winreg.OpenKey(games, winreg.EnumKey(games, n)) as game:
                    try:
                        name = winreg.QueryValueEx(game, "gameName")[0]
                        path = winreg.QueryValueEx(game, "path")[0]
                    except OSError:
                        continue
                    if "skyrim" in str(name).lower() and path:
                        out.append(str(path))
    except OSError:
        pass
    return out


def this_pc() -> Look:
    steam = _registry("HKEY_CURRENT_USER", r"Software\Valve\Steam", "SteamPath")
    local = os.environ.get("LOCALAPPDATA", "")
    parent = os.path.dirname(config.KIT_DIR)
    return Look(env=dict(os.environ), local_mo2=os.path.join(local, "ModOrganizer") if local else "",
                steam=os.path.normpath(steam) if steam else "", gog=_gog(),
                registry_game=config.registry_game_dir(), roots=[parent, os.path.dirname(parent)],
                kit_dir=config.KIT_DIR)
