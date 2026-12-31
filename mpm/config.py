"""Settings that differ per PC. None of them are stored in the repo.

They come from, in this order (the first one found wins):
1. environment variables: MPM_GAME_DIR, MPM_SPRIGGIT;
2. mpm.local.json (ignored by git), for example:
       {"game_dir": "X:\\\\Steam\\\\steamapps\\\\common\\\\Skyrim Special Edition",
        "spriggit": "X:\\\\Modding\\\\Tools\\\\Spriggit\\\\Spriggit.CLI.exe",
        "private_words": ["my windows user name"]}
3. Windows' own record of where Skyrim Special Edition is installed (game_dir only).

private_words: words that must never end up in a released file (your user name,
your PC's name). `mpm release` refuses a mod that contains one.

For `mpm xedit`: "xedit" (the path to SSEEdit.exe), "mo2" (the path to ModOrganizer.exe),
"mo2_instance" (MO2's instance name, default "Skyrim Special Edition") and "own_plugins"
(name patterns of our own plugins, default ["Moth Priest - *"]; xEdit never runs on any other).

For `mpm papyrus-log show`: "mods_repo" (or MPM_MODS_REPO), a clone of moth-priest-mods, where
our script names are read from.

"journal" (or MPM_JOURNAL): the folder where every run is written down (see mpm/journal.py).
Default: a "journal" folder next to mpm.py, but only where the kit is set up on a PC (it has
mpm.local.json), so the repo and GitHub's tests never keep one. "" turns it off.

"mo2_mods": for mods without a plugin, which MO2 mod is their working copy, e.g.
{"main-menu": "[WIP] Moth Priest - Main Menu"} (mpm deploy/pull/ready find the others by their plugin).

"backups" (or MPM_BACKUPS): where `mpm deploy` keeps the MO2 files it replaces. Default: a
"backups" folder next to mpm.py, the same way as the journal.

"builds" (or MPM_BUILDS): where `mpm build` runs the steps and keeps what it built. Default: a
"builds" folder next to mpm.py, the same way as the journal (without mpm.local.json: the
system's temp folder).

"devbench" (or MPM_DEVBENCH): where `mpm test` reaches DevBench in the running game. Default:
http://127.0.0.1:8920 (DevBench's own default; its runtime.json says if it chose another port).
"screenshots": where the game writes screenshots, if `mpm test` can't tell from the Mod Dev
profile's Skyrim.ini (sScreenShotBaseName).

"corner": which corner of the screen `mpm corner` opens in: top-left (the default), top-right,
bottom-left or bottom-right. Once you drag the window somewhere, it opens there next time.

"work_log": the Markdown file in which a Claude session that works on its own for hours or days writes
what it does. The Moth window and the studio then show its last line, how long ago that was, and the
questions in it (mpm/worklog.py says what the file looks like). Default: none, and nothing is shown.

"game_executable": the title, in MO2's list of executables, of the entry that starts the game for
`mpm game start` and `mpm test --start-game`. Default: "SKSE".

"lock_dir" (or MPM_LOCK_DIR): the folder of the lock that lets one game, Creation Kit or xEdit run at
a time on this PC, shared by every clone of the kit (see mpm/lock.py). Default:
%USERPROFILE%\\.mpm-devkit\\lock. Not a folder in AppData: the Claude app sees its own copy of that.

"kit_repo": your clone of mpm-devkit. `mpm ready` then says whether this copy of the kit
matches GitHub's main (when the kit runs from a copy, not from the clone).

For `mpm compile`: "papyrus_compiler" (PapyrusCompiler.exe; default: the game folder's
"Papyrus Compiler", where the Creation Kit puts it) and "papyrus_imports" (more folders of script
sources the scripts use, SKSE's for example; the game's own Data\\Source\\Scripts is always used).
For `mpm script-test` and `mpm lint`: "papyrus_analyzer" (papyrus_analyzer.exe).
For `mpm textures`: "texconv" (texconv.exe; default: the one in xEdit's "Edit Scripts" folder).

A file that isn't valid JSON, or a setting of the wrong kind (text where a list belongs), stops
every command with a ConfigError that says where and how to fix it. A setting the kit doesn't know
(a typo, say) is shown on every run, with the setting it may have meant, and otherwise left alone.
"""
import difflib
import json
import os
from dataclasses import dataclass, field, fields

KIT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL_FILE = os.path.join(KIT_DIR, "mpm.local.json")
DEFAULT_JOURNAL = os.path.join(KIT_DIR, "journal")
DEFAULT_BACKUPS = os.path.join(KIT_DIR, "backups")
DEFAULT_BUILDS = os.path.join(KIT_DIR, "builds")
DEFAULT_DEVBENCH = "http://127.0.0.1:8920"


@dataclass
class Config:
    game_dir: str = ""
    spriggit: str = ""
    private_words: list = field(default_factory=list)
    xedit: str = ""
    mo2: str = ""
    mo2_instance: str = "Skyrim Special Edition"
    own_plugins: list = field(default_factory=lambda: ["Moth Priest - *"])
    mods_repo: str = ""     # a clone of moth-priest-mods
    journal: str = ""       # the journal's folder; "" = no journal
    backups: str = ""       # where mpm deploy keeps what it replaces; "" = the system's temp folder
    mo2_mods: dict = field(default_factory=dict)   # repo mod -> its MO2 mod, for mods without a plugin
    builds: str = ""        # where mpm build works and keeps its stamps; "" = the system's temp folder
    devbench: str = DEFAULT_DEVBENCH    # DevBench in the running game, for mpm test
    screenshots: str = ""   # where the game writes screenshots; "" = found from Skyrim.ini
    corner: str = ""        # where mpm corner opens; "" = top-left
    kit_repo: str = ""      # a clone of mpm-devkit, so mpm ready can tell if this copy is up to date
    papyrus_compiler: str = ""  # PapyrusCompiler.exe; "" = the game folder's "Papyrus Compiler"
    papyrus_imports: list = field(default_factory=list)  # more script source folders (SKSE...) for mpm compile
    papyrus_analyzer: str = ""  # papyrus_analyzer.exe, for mpm script-test and more findings in mpm lint
    agent_creation_kit: str = ""    # AgentCreationKit's folder, for mpm ck
    texconv: str = ""       # texconv.exe for mpm textures; "" = the one in xEdit's Edit Scripts
    lock_dir: str = ""      # the lock's folder for the whole PC; "" = %USERPROFILE%\.mpm-devkit\lock (mpm/lock.py)
    work_log: str = ""      # the work log of a long run, for mpm corner and mpm studio; "" = none
    game_executable: str = "SKSE"   # the game's entry in MO2's list of executables, for mpm game start
    source: str = ""        # where the settings came from, for `mpm doctor`
    unknown: list = field(default_factory=list)  # (setting, the known one it may mean) in mpm.local.json
    problem: str = ""       # why mpm.local.json can't be used (only for `mpm doctor`, which runs anyway)


class ConfigError(ValueError):
    """mpm.local.json can't be used as it is: the message says where and how to fix it."""


NOT_SETTINGS = {"source", "unknown", "problem"}
LISTS = {"private_words", "own_plugins", "papyrus_imports"}
DICTS = {"mo2_mods"}


def _known() -> list:
    return [f.name for f in fields(Config) if f.name not in NOT_SETTINGS]


def read(path: str) -> dict:
    """The file's settings, checked: valid JSON, an object, every setting of the right kind."""
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    try:
        data = json.loads(text) if text.strip() else {}
    except json.JSONDecodeError as e:
        why = f"{path} isn't valid JSON: {e.msg} at line {e.lineno}, column {e.colno}."
        if "escape" in e.msg:
            why += (r' In JSON a \ is written twice: "X:\\Modding\\Tools"'
                    ' (or use / instead: "X:/Modding/Tools").')
        raise ConfigError(why) from None
    if not isinstance(data, dict):
        raise ConfigError(f'{path} must hold settings between {{ }}, like {{"game_dir": "X:/Steam/Skyrim"}}.')
    for key, value in data.items():
        if key in LISTS and not isinstance(value, list):
            raise ConfigError(f'"{key}" in {path} must be a list, like {json.dumps([value])}.')
        if key in DICTS and not isinstance(value, dict):
            raise ConfigError(f'"{key}" in {path} must be a set of names, like {{"main-menu": "[WIP] ..."}}.')
        if key in _known() and key not in LISTS | DICTS and not isinstance(value, str):
            raise ConfigError(f'"{key}" in {path} must be text between quotes, not {json.dumps(value)}.')
    return data


def _unknown(data: dict) -> list:
    known = _known()
    return [(key, (difflib.get_close_matches(key, known, n=1) or [""])[0]) for key in data if key not in known]


def registry_game_dir() -> str:
    try:
        import winreg  # only on Windows
    except ImportError:
        return ""
    for key in (r"SOFTWARE\WOW6432Node\Bethesda Softworks\Skyrim Special Edition",
                r"SOFTWARE\Bethesda Softworks\Skyrim Special Edition"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
                path, _ = winreg.QueryValueEx(k, "installed path")
                if path:
                    return path.rstrip("\\/")
        except OSError:
            continue
    return ""


def load(path: str = LOCAL_FILE, env=None) -> Config:
    env = os.environ if env is None else env
    data = read(path) if os.path.isfile(path) else {}
    cfg = Config(
        game_dir=env.get("MPM_GAME_DIR") or data.get("game_dir", ""),
        spriggit=env.get("MPM_SPRIGGIT") or data.get("spriggit", ""),
        private_words=[w for w in data.get("private_words", []) if w],
        xedit=data.get("xedit", ""),
        mo2=data.get("mo2", ""),
        mo2_instance=data.get("mo2_instance", "Skyrim Special Edition"),
        own_plugins=[p for p in data.get("own_plugins", ["Moth Priest - *"]) if p],
        mods_repo=env.get("MPM_MODS_REPO") or data.get("mods_repo", ""),
        mo2_mods=dict(data.get("mo2_mods", {})),
        devbench=env.get("MPM_DEVBENCH") or data.get("devbench") or DEFAULT_DEVBENCH,
        screenshots=data.get("screenshots", ""),
        corner=data.get("corner", ""),
        kit_repo=data.get("kit_repo", ""),
        papyrus_compiler=data.get("papyrus_compiler", ""),
        papyrus_analyzer=data.get("papyrus_analyzer", ""),
        papyrus_imports=[p for p in data.get("papyrus_imports", []) if p],
        agent_creation_kit=data.get("agent_creation_kit", ""),
        texconv=data.get("texconv", ""),
        lock_dir=env.get("MPM_LOCK_DIR") or data.get("lock_dir", ""),
        work_log=data.get("work_log", ""),
        game_executable=data.get("game_executable") or "SKSE",
        source=path if data else "",
        unknown=_unknown(data),
    )
    if "MPM_JOURNAL" in env:
        cfg.journal = env["MPM_JOURNAL"]
    elif "journal" in data:
        cfg.journal = data["journal"]
    elif os.path.isfile(path):
        cfg.journal = DEFAULT_JOURNAL
    if "MPM_BACKUPS" in env:
        cfg.backups = env["MPM_BACKUPS"]
    elif "backups" in data:
        cfg.backups = data["backups"]
    elif os.path.isfile(path):
        cfg.backups = DEFAULT_BACKUPS
    if "MPM_BUILDS" in env:
        cfg.builds = env["MPM_BUILDS"]
    elif "builds" in data:
        cfg.builds = data["builds"]
    elif os.path.isfile(path):
        cfg.builds = DEFAULT_BUILDS
    if not cfg.game_dir and env is os.environ:
        cfg.game_dir = registry_game_dir()
    return cfg
