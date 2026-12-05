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

"kit_repo": your clone of mpm-devkit. `mpm ready` then says whether this copy of the kit
matches GitHub's main (when the kit runs from a copy, not from the clone).

For `mpm compile`: "papyrus_compiler" (PapyrusCompiler.exe; default: the game folder's
"Papyrus Compiler", where the Creation Kit puts it) and "papyrus_imports" (more folders of script
sources the scripts use, SKSE's for example; the game's own Data\\Source\\Scripts is always used).
For `mpm textures`: "texconv" (texconv.exe; default: the one in xEdit's "Edit Scripts" folder).
"""
import json
import os
from dataclasses import dataclass, field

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
    texconv: str = ""       # texconv.exe for mpm textures; "" = the one in xEdit's Edit Scripts
    source: str = ""        # where the settings came from, for `mpm doctor`


def _registry_game_dir() -> str:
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
    data = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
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
        papyrus_imports=[p for p in data.get("papyrus_imports", []) if p],
        texconv=data.get("texconv", ""),
        source=path if data else "",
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
        cfg.game_dir = _registry_game_dir()
    return cfg
