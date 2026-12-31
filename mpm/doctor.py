"""mpm doctor: is this PC set up for the kit? It looks, and changes nothing.

Each thing the kit uses is a Finding: found (ok), missing, broken (bad), or a note. A missing or
broken one says what it is for (the commands that need it, in needed_by) and the exact fix: what
to install and where to get it, or the line to add to mpm.local.json. When a program isn't set
but the kit can see it (in the folders next to the kit, or in MO2's list of programs), the fix is
the line with its path, ready to paste: paths with / so nothing needs escaping in JSON.

    The kit    the settings file, Python, pythonw, the py launcher, git, the kit's own folders,
               the private words a release must never contain
    Game       the game folder, the Creation Kit and its tools (voice, archives, Papyrus), SKSE
    MO2        ModOrganizer.exe, the instance, the Mod Dev profile and its own INI files,
               DevBench on in Mod Dev, the Moth Priest plugin (Claude's MO2 tools)
    Tools      Spriggit (and the .NET SDK it needs), xEdit, Papyrus Analyzer, texconv
    Repos      the moth-priest-mods clone, the mpm-devkit clone
    Moth window  its shortcut on the Desktop or in the Start menu

commands() turns the findings into which commands can run on this PC and which can't yet (and why).
`mpm ready` shows the same findings, quick ones only (deep=False: no program is run, so the Moth
window can check every 2 minutes); `mpm studio` shows them all.
"""
import ntpath
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

from . import build, config, mo2sync, papyrus, texconv, xedit

STATES = ("bad", "missing", "note", "ok")
EVERY = "*"                     # needed_by: every command
LIPGEN = os.path.join("Tools", "LipGen", "LipGenerator")
GAME_TOOLS = [  # (what, path inside the game folder)
    ("LipGenerator (lip files)", os.path.join(LIPGEN, "LipGenerator.exe")),
    ("FonixData.cdf (lip files)", os.path.join(LIPGEN, "FonixData.cdf")),
    ("xWMAEncode (voice audio)", os.path.join(LIPGEN, "xWMAEncode.exe")),
    ("ffmpeg (audio conversion)", os.path.join(LIPGEN, "ffmpeg.exe")),
    ("Archive.exe (BSA packing)", os.path.join("Tools", "Archive", "Archive.exe")),
    ("Skyrim - Meshes0.bsa (vanilla assets)", os.path.join("Data", "Skyrim - Meshes0.bsa")),
]
CK_FIX = "it comes with the Creation Kit: install the Creation Kit (see above), then look again"
GAME_TOOL_NEEDS = {  # what -> (commands, fix)
    "LipGenerator (lip files)": (("voice",), CK_FIX),
    "FonixData.cdf (lip files)": (("voice",), CK_FIX),
    "xWMAEncode (voice audio)": (("voice",), CK_FIX),
    "ffmpeg (audio conversion)": (("voice",), "get a Windows build of ffmpeg (ffmpeg.org/download.html) and put "
                                              f"ffmpeg.exe in the game folder's {LIPGEN}"),
    "Archive.exe (BSA packing)": (("pack",), CK_FIX),
    "Skyrim - Meshes0.bsa (vanilla assets)": (("vanilla",), "it is one of the game's own files: in Steam, right-click "
                                                            "Skyrim Special Edition > Properties > Installed Files > "
                                                            "Verify integrity"),
}
DEVBENCH_DLL = os.path.join("SKSE", "Plugins", "devbench.dll")
MO2_PLUGIN = os.path.join("plugins", "mo2_mcp")
SHORTCUT = "Moth window.lnk"
OLDEST_PYTHON = (3, 12)
DOTNET_FOR_SPRIGGIT = {"0.41": 10}      # Spriggit version -> the .NET SDK its text format was built for
MOST_FOLDERS = 3000                     # folders looked through when searching for a program


@dataclass
class Finding:
    group: str
    name: str
    state: str              # ok, missing, bad (broken), note
    detail: str             # what was found, or what's wrong
    fix: str = ""           # the exact step, for missing, bad and note
    needed_by: tuple = ()   # the commands (or other parts) that need it; EVERY = all of them
    in_ready: bool = True   # mpm ready shows it (False: ready checks it its own way)


def _slashes(path: str) -> str:
    return path.replace("\\", "/")


def setting_line(key: str, value: str) -> str:
    return f'"{key}": "{_slashes(value)}"'


def _add(key: str, value: str) -> str:
    return f"add to mpm.local.json: {setting_line(key, value)}"


# --- where programs may be ---------------------------------------------------------------------------
def mo2_ini(instance_dir: str) -> dict:
    """From MO2's ModOrganizer.ini: the game's folder and the programs in MO2's list (paths)."""
    out = {"game": "", "programs": []}
    path = os.path.join(instance_dir or "", "ModOrganizer.ini")
    if not os.path.isfile(path):
        return out
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            key, sep, value = line.strip().partition("=")
            if not sep:
                continue
            value = value.strip()
            if value.startswith("@ByteArray(") and value.endswith(")"):
                value = value[len("@ByteArray("):-1]
            value = value.replace("\\\\", "\\")
            if key == "gamePath":
                out["game"] = value
            elif key.endswith("\\binary") and value:
                out["programs"].append(value)
    return out


def search(names, roots, known=()) -> str:
    """A program by its file name: first in MO2's list (known), then in the roots and their
    folders, a few levels down. "" when it isn't seen."""
    wanted = {n.lower() for n in names}
    for path in known:
        if os.path.basename(path.replace("/", os.sep)).lower() in wanted and os.path.isfile(path):
            return os.path.normpath(path)
    seen = 0
    for root in roots:
        if not os.path.isdir(root):
            continue
        top = root.rstrip("\\/").count(os.sep)
        for folder, dirs, files in os.walk(root):
            seen += 1
            for name in files:
                if name.lower() in wanted:
                    return os.path.join(folder, name)
            if folder.count(os.sep) - top >= 3 or seen > MOST_FOLDERS:
                dirs[:] = []
            else:
                dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in ("mods", "overwrite")]
    return ""


def _run(cmd: list) -> tuple:
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return done.returncode, done.stdout


def _places() -> list:
    from . import shortcut
    return shortcut.places() if shortcut.on_windows() else []


def _writable(folder: str) -> bool:
    """Can the kit make and write this folder? (It's made when first needed.)"""
    path = os.path.abspath(folder)
    while not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent == path:
            return False
        path = parent
    return os.path.isdir(path) and os.access(path, os.W_OK)


# --- the checks ---------------------------------------------------------------------------------------
def _the_kit(cfg, env, which, python, pythonw) -> list:
    g, out = "The kit", []
    if cfg.problem:
        out.append(Finding(g, "Settings file", "bad", cfg.problem,
                           "fix that place in mpm.local.json (the line above says where), or run py mpm.py setup to "
                           "make it again; until then every other command refuses", (EVERY,)))
    elif not cfg.source:
        out.append(Finding(g, "Settings file", "note",
                           "no mpm.local.json: the kit runs with its defaults (no journal; builds in the temp folder)",
                           "py mpm.py setup makes it: it finds what it can, asks for the rest, and writes it "
                           "when you say yes"))
    else:
        out.append(Finding(g, "Settings file", "ok", cfg.source, needed_by=(EVERY,)))
    for key, meant in cfg.unknown:
        out.append(Finding(g, f'Unknown setting "{key}"', "note", "mpm.local.json has a setting the kit doesn't know",
                           (f'did you mean "{meant}"? Rename it' if meant else "a typo? Fix it") + ", or remove the line"))
    version = ".".join(str(n) for n in python)
    if tuple(python[:2]) >= OLDEST_PYTHON:
        out.append(Finding(g, "Python", "ok", f"{version} (the kit needs 3.12 or newer)", needed_by=(EVERY,)))
    else:
        out.append(Finding(g, "Python", "bad", f"Python {version}: the kit needs 3.12 or newer",
                           "install the newest Python 3 from python.org/downloads (tick \"py launcher\")", (EVERY,)))
    if pythonw is not None:
        if os.path.isfile(pythonw):
            out.append(Finding(g, "pythonw", "ok", pythonw, needed_by=("corner",)))
        else:
            out.append(Finding(g, "pythonw", "missing", f"pythonw.exe isn't next to this Python ({pythonw})",
                               "install Python from python.org (the Microsoft Store one has no pythonw)", ("corner",)))
    if which("py"):
        out.append(Finding(g, "py launcher", "ok", which("py")))
    else:
        out.append(Finding(g, "py launcher", "note", "py isn't found: the README's commands start with py",
                           "run the Python installer again, choose Modify and tick \"py launcher\" (or type python "
                           "where the README says py)"))
    git_needs = ("ready", "release", "deploy", "pull")
    if which("git"):
        out.append(Finding(g, "git", "ok", which("git"), needed_by=git_needs))
    else:
        out.append(Finding(g, "git", "missing", "git isn't found",
                           "install Git for Windows (git-scm.com/download/win), then open a new PowerShell", git_needs))
    folders = [("journal", cfg.journal), ("backups", cfg.backups), ("builds", build.builds_dir(cfg))]
    stuck = [f"{what} ({path})" for what, path in folders if path and not _writable(path)]
    if stuck:
        out.append(Finding(g, "Kit folders", "bad", "the kit can't write: " + "; ".join(stuck),
                           "point these settings at a folder you can write to (in mpm.local.json), or free that "
                           "place", (EVERY,)))
    else:
        out.append(Finding(g, "Kit folders", "ok", "; ".join(f"{what} {path}" if path else f"{what} off"
                                                         for what, path in folders), needed_by=(EVERY,)))
    words = {w.lower() for w in cfg.private_words}
    names = [(label, env.get(key, "")) for label, key in (("your Windows user name", "USERNAME"),
                                                          ("your PC's name", "COMPUTERNAME"))]
    home = ntpath.basename((env.get("USERPROFILE") or "").rstrip("\\/"))     # a Windows path, on any system
    if home and home.lower() != env.get("USERNAME", "").lower():
        names.append(("your user folder's name (in C:\\Users)", home))       # it is in every path under it
    left_out = [label for label, value in names if value and value.lower() not in words]
    if left_out:
        out.append(Finding(g, "Private words", "missing", "not in \"private_words\": " + " and ".join(left_out)
                           + " (a release must never contain them)",
                           "add them to \"private_words\" in mpm.local.json, e.g. [\"<your Windows user name>\", "
                           "\"<your PC's name>\"]  (PowerShell shows them: $env:USERNAME, $env:COMPUTERNAME and "
                           "Split-Path $HOME -Leaf)", ("release",)))
    else:
        out.append(Finding(g, "Private words", "ok", f"{len(cfg.private_words)} word(s) a release must never contain"
                           + (", your user and PC names among them" if any(v for _, v in names) else ""),
                           needed_by=("release",)))
    return out


def _game(cfg, ini) -> list:
    g, out = "Game", []
    game = cfg.game_dir
    needs = ("vanilla", "voice", "compile", "test", "xedit", "pack")
    if not game or not os.path.isdir(game) or not os.path.isfile(os.path.join(game, "SkyrimSE.exe")):
        guess = ini["game"] if ini["game"] and os.path.isfile(os.path.join(ini["game"], "SkyrimSE.exe")) else ""
        detail = ("not found" if not game else
                  f"{game} isn't there" if not os.path.isdir(game) else
                  f"{game} has no SkyrimSE.exe: it isn't Skyrim Special Edition's folder")
        fix = (_add("game_dir", guess) + "  (MO2 uses that one)" if guess else
               "set \"game_dir\" in mpm.local.json to Skyrim Special Edition's folder (the one with SkyrimSE.exe)")
        out.append(Finding(g, "Game folder", "missing", detail, fix, needs))
        return out
    out.append(Finding(g, "Game folder", "ok", game, needed_by=needs))
    if os.path.isfile(os.path.join(game, "CreationKit.exe")):
        out.append(Finding(g, "Creation Kit", "ok", "CreationKit.exe"))
    else:
        out.append(Finding(g, "Creation Kit", "missing", "CreationKit.exe isn't in the game folder",
                           "in Steam: Library > Tools > \"Skyrim Special Edition: Creation Kit\" > Install (it goes "
                           "into the game folder)", ("the Creation Kit's own work",)))
    for what, rel in GAME_TOOLS:
        needs, fix = GAME_TOOL_NEEDS[what]
        if os.path.exists(os.path.join(game, rel)):
            out.append(Finding(g, what, "ok", rel, needed_by=needs))
        else:
            out.append(Finding(g, what, "missing", f"not in the game folder ({rel})", fix, needs))
    exe = papyrus.compiler(cfg)
    if exe and os.path.isfile(exe):
        out.append(Finding(g, "Papyrus compiler", "ok", exe, needed_by=("compile",)))
    else:
        out.append(Finding(g, "Papyrus compiler", "missing", f"PapyrusCompiler.exe isn't found ({exe or 'no game folder'})",
                           CK_FIX + ' (or set "papyrus_compiler" to PapyrusCompiler.exe)', ("compile",)))
    sources = papyrus.game_sources(cfg)
    if os.path.isfile(os.path.join(sources, papyrus.FLAGS)):
        out.append(Finding(g, "The game's script sources", "ok", sources, needed_by=("compile", "script-test")))
    else:
        out.append(Finding(g, "The game's script sources", "missing", f"{sources} has no {papyrus.FLAGS}",
                           "unzip the game folder's Data\\Scripts.zip (it comes with the Creation Kit) into Data: "
                           "that makes Data\\Source\\Scripts", ("compile", "script-test")))
    for folder in cfg.papyrus_imports:
        if not os.path.isdir(folder):
            out.append(Finding(g, f"Script sources {folder}", "missing", "a \"papyrus_imports\" folder isn't there",
                               "fix or remove it in \"papyrus_imports\"", ("compile",)))
    if os.path.isfile(os.path.join(game, "skse64_loader.exe")):
        out.append(Finding(g, "SKSE", "ok", "skse64_loader.exe", needed_by=("test",), in_ready=False))
    else:
        out.append(Finding(g, "SKSE", "missing", "skse64_loader.exe isn't in the game folder",
                           "download SKSE64 for your game version (skse.silverlock.org) and copy skse64_loader.exe "
                           "and its .dll files into the game folder", ("test",), in_ready=False))
    return out


def _mo2(cfg, instance_dir, roots, ini) -> list:
    g, out = "MO2", []
    if cfg.mo2 and os.path.isfile(cfg.mo2):
        out.append(Finding(g, "MO2", "ok", cfg.mo2, needed_by=("xedit",)))
        plugin = os.path.join(os.path.dirname(cfg.mo2), MO2_PLUGIN)
        if os.path.isdir(plugin):
            out.append(Finding(g, "Moth Priest MO2 plugin", "ok", "Claude's MO2 tools can work",
                               needed_by=("Claude's MO2 tools",)))
        else:
            out.append(Finding(g, "Moth Priest MO2 plugin", "missing", f"not in MO2's plugins ({plugin})",
                               "install the MO2 plugin from github.com/Wasarion/moth-priest (its README says how)",
                               ("Claude's MO2 tools",)))
    else:
        found = search(["ModOrganizer.exe"], roots)
        out.append(Finding(g, "MO2", "missing", "ModOrganizer.exe " + (f"is at {found}, but \"mo2\" isn't set" if found
                                                                       else "isn't found"),
                           _add("mo2", found) if found else
                           "set \"mo2\" in mpm.local.json to the path of ModOrganizer.exe", ("xedit",)))
    needs = ("deploy", "pull", "xedit", "test", "papyrus-log", "ready")
    if not os.path.isdir(instance_dir):
        out.append(Finding(g, "MO2 instance", "missing", f"not found: {instance_dir}",
                           f"the kit uses a global MO2 instance named \"{cfg.mo2_instance}\" (or set \"mo2_instance\" "
                           "to yours); a portable MO2 isn't supported yet", needs, in_ready=False))
        return out
    out.append(Finding(g, "MO2 instance", "ok", instance_dir, needed_by=needs, in_ready=False))
    profile = os.path.join(instance_dir, "profiles", mo2sync.PROFILE)
    if not os.path.isdir(profile):
        out.append(Finding(g, "Mod Dev profile", "missing", f"MO2 has no \"{mo2sync.PROFILE}\" profile",
                           f"in MO2: Profiles (the ID-card button) > Create (or Copy your profile) > name it "
                           f"\"{mo2sync.PROFILE}\": mod work happens there only", needs, in_ready=False))
        return out
    out.append(Finding(g, "Mod Dev profile", "ok", profile, needed_by=needs, in_ready=False))
    settings = ""
    if os.path.isfile(os.path.join(profile, "settings.ini")):
        with open(os.path.join(profile, "settings.ini"), encoding="utf-8", errors="replace") as f:
            settings = f.read()
    if re.search(r"(?im)^\s*LocalSettings\s*=\s*true\s*$", settings):
        out.append(Finding(g, "Mod Dev's own INI files", "ok", "Mod Dev keeps its own Skyrim.ini",
                           needed_by=("papyrus-log", "test")))
    else:
        out.append(Finding(g, "Mod Dev's own INI files", "missing",
                           "Mod Dev uses the INI files every profile shares",
                           "in MO2: Profiles > Mod Dev > tick \"Use profile-specific Game INI Files\"",
                           ("papyrus-log", "test")))
    modlist = os.path.join(profile, "modlist.txt")
    on = set()
    if os.path.isfile(modlist):
        with open(modlist, encoding="utf-8", errors="replace") as f:
            on = {line.strip()[1:] for line in f if line.startswith("+")}
    devbench = sorted(n for n in on if os.path.isfile(os.path.join(instance_dir, "mods", n, DEVBENCH_DLL)))
    if devbench:
        out.append(Finding(g, "DevBench", "ok", f"on in {mo2sync.PROFILE} ({devbench[0]})", needed_by=("test",),
                           in_ready=False))
    else:
        out.append(Finding(g, "DevBench", "missing", f"isn't on in {mo2sync.PROFILE}",
                           "install DevBench (Nexus mod 181326) in MO2 and turn it on in Mod Dev", ("test",),
                           in_ready=False))
    return out


def _tools(cfg, roots, ini, deep, which, run, spriggit_version) -> list:
    g, out = "Tools", []
    for name, key, files, needs, get in (
            ("Spriggit", "spriggit", ["Spriggit.CLI.exe"], ("spriggit", "dialogue"),
             "download Spriggit's command-line version (Spriggit.CLI, not Spriggit.exe) from "
             "github.com/Mutagen-Modding/Spriggit/releases, unzip it, then " + _add("spriggit", "X:/path/Spriggit.CLI.exe")),
            ("xEdit", "xedit", ["SSEEdit.exe"], ("xedit",),
             "download SSEEdit (Nexus mod 164), unzip it, then " + _add("xedit", "X:/path/SSEEdit.exe")),
            ("Papyrus Analyzer", "papyrus_analyzer", ["papyrus_analyzer.exe"], ("script-test",),
             "download it from github.com/SARDONYX-sard/papyrus_analyzer/releases, unzip it, then "
             + _add("papyrus_analyzer", "X:/path/papyrus_analyzer.exe"))):
        path = getattr(cfg, key)
        if path and os.path.isfile(path):
            out.append(Finding(g, name, "ok", path, needed_by=needs))
            continue
        found = search(files, roots, ini["programs"])
        detail = (f"{path} isn't there" if path else "not set") + (f"; it is at {found}" if found else "")
        out.append(Finding(g, name, "missing", ("found, but " if found and not path else "") + detail,
                           _add(key, found) if found else get, needs, in_ready=key != "papyrus_analyzer"))      # one command needs it
    spriggit = cfg.spriggit if cfg.spriggit and os.path.isfile(cfg.spriggit) else ""
    if deep and spriggit:
        out.append(_dotnet(spriggit, which, run, spriggit_version))
    exe = texconv.find(cfg)
    if exe and os.path.isfile(exe):
        out.append(Finding(g, "texconv", "ok", exe, needed_by=("textures",)))
    else:
        out.append(Finding(g, "texconv", "missing", "texconv isn't found",
                           "it comes with xEdit (Edit Scripts\\Texconvx64.exe): set up xEdit, or set \"texconv\"",
                           ("textures",)))
    return out


def _dotnet(spriggit, which, run, spriggit_version) -> Finding:
    """Spriggit's first run downloads its text format, built for one .NET SDK (the runtime isn't enough)."""
    try:
        version = spriggit_version(spriggit)
    except Exception:       # Spriggit itself didn't answer: the Spriggit line says enough
        version = ""
    need = DOTNET_FOR_SPRIGGIT.get(".".join(version.split(".")[:2]), 0)
    what = f".NET {need} SDK" if need else "a .NET SDK"
    fix = f"install the {what} (not only the runtime) from dotnet.microsoft.com/download"
    needs = ("spriggit", "dialogue")
    dotnet = which("dotnet")
    if not dotnet:
        return Finding("Tools", ".NET SDK", "missing", f"dotnet isn't found: Spriggit needs {what}", fix, needs)
    code, text = run([dotnet, "--list-sdks"])
    sdks = re.findall(r"^(\d+)\.(\d+)\.(\d+)", text or "", re.M)
    majors = {int(s[0]) for s in sdks}
    if not sdks or (need and need not in majors):
        have = ", ".join(".".join(s) for s in sdks) or "none"
        return Finding("Tools", ".NET SDK", "missing",
                       f"Spriggit {version or '?'} needs {what}; installed SDKs: {have}", fix, needs)
    return Finding("Tools", ".NET SDK", "ok", f"{what} for Spriggit {version}" if need else f".NET SDK {'.'.join(sdks[-1])}",
                   needed_by=needs)


def _repos(cfg) -> list:
    g, out = "Repos", []
    repo = cfg.mods_repo
    needs = ("ready", "studio")
    clone = ("git clone https://github.com/Wasarion/moth-priest-mods X:/Modding/Repos/moth-priest-mods, then "
             + _add("mods_repo", "X:/Modding/Repos/moth-priest-mods") + " (then every command takes a mod by its name)")
    if not repo:
        out.append(Finding(g, "Mods repo", "missing", "\"mods_repo\" isn't set: commands need a mod's full path",
                           clone, needs, in_ready=False))
    elif not os.path.isdir(repo):
        out.append(Finding(g, "Mods repo", "missing", f"{repo} isn't there", clone, needs, in_ready=False))
    elif not os.path.isdir(os.path.join(repo, ".git")):
        out.append(Finding(g, "Mods repo", "missing", f"{repo} isn't a git clone", clone, needs, in_ready=False))
    else:
        out.append(Finding(g, "Mods repo", "ok", repo, needed_by=needs, in_ready=False))
    kit = cfg.kit_repo
    if kit and os.path.isdir(os.path.join(kit, ".git")):
        out.append(Finding(g, "Kit clone", "ok", kit, in_ready=False))
    else:
        out.append(Finding(g, "Kit clone", "note",
                           f"{kit} isn't a git clone" if kit else "\"kit_repo\" isn't set: ready can't tell if this copy "
                                                                 "of the kit is up to date",
                           "git clone https://github.com/Wasarion/mpm-devkit X:/Modding/Repos/mpm-devkit, then "
                           + _add("kit_repo", "X:/Modding/Repos/mpm-devkit"), in_ready=False))
    return out


def _moth_window(places) -> list:
    try:
        folders = places()
    except Exception:       # PowerShell didn't answer: can't tell
        return []
    if not folders:
        return []
    if any(os.path.isfile(os.path.join(p, SHORTCUT)) for p in folders):
        return [Finding("Moth window", "Moth window shortcut", "ok", "on the Desktop or in the Start menu",
                    needed_by=("Moth window",))]
    return [Finding("Moth window", "Moth window shortcut", "missing", "no shortcut on the Desktop or in the Start menu",
                    "py mpm.py corner --shortcut", ("Moth window",))]


def findings(cfg, deep=True, env=None, which=shutil.which, run=_run, places=_places, instance_dir=None, roots=None,
             python=None, pythonw="", spriggit_version=None) -> list:
    """Everything doctor looks at, group by group. deep also runs programs (dotnet, Spriggit, PowerShell);
    without it nothing is run (mpm ready, the Moth window). The rest can be swapped in the tests."""
    env = os.environ if env is None else env
    instance_dir = instance_dir or xedit.instance_dir(cfg.mo2_instance)
    roots = roots if roots is not None else [os.path.dirname(config.KIT_DIR)]
    python = python or tuple(sys.version_info[:3])
    if pythonw == "":
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe") if os.name == "nt" else None
    if spriggit_version is None:
        from . import spriggit
        spriggit_version = spriggit.package_version
    ini = mo2_ini(instance_dir)
    found = (_the_kit(cfg, env, which, python, pythonw) + _game(cfg, ini) + _mo2(cfg, instance_dir, roots, ini)
             + _tools(cfg, roots, ini, deep, which, run, spriggit_version) + _repos(cfg))
    if deep:
        found += _moth_window(places)
    return found


def problems(found: list) -> list:
    return [f for f in found if f.state in ("bad", "missing")]


def commands(found: list, names) -> tuple:
    """(the commands that can run, {command: [what it is missing]})."""
    works, not_yet = [], {}
    for name in sorted(names):
        missing = [f.name for f in problems(found) if name in f.needed_by or EVERY in f.needed_by]
        if missing:
            not_yet[name] = missing
        else:
            works.append(name)
    return works, not_yet
