"""mpm ready: is everything ready to mod? The check at the start of a modding session.

It looks, and changes nothing:
    Setup      what `mpm doctor` checks (programs, folders, settings), quick ones only: a line for
               each thing missing, and `py mpm.py doctor` for how to fix it
    MO2        the instance, the Mod Dev profile, which profile MO2 opens, Papyrus logging; while
               MO2 runs, through its Moth Priest plugin: the profile open now, look-only or not
    Mods repo  the moth-priest-mods clone: branch, uncommitted changes, commits not pushed or pulled
    Mods       each mod against its [WIP] mod in MO2: in sync, to deploy, edited in MO2 (to pull),
               and our files left in MO2's overwrite folder
    Programs   which of our programs are open
    Kit        whether this copy of the kit matches GitHub's main (with "kit_repo" set)
    In game    SKSE, and DevBench on in Mod Dev (for `mpm test`); with the game open, whether it answers;
               each mod's test save ("test_save" in its mod.json): there, and every plugin it needs on
               in Mod Dev (else loading it stops at the game's missing-content question)
    Python     the add-ons (Pillow, numpy...) the mods' build scripts import, installed or not
`mpm ready --fetch` asks GitHub first (git fetch: only what GitHub has is fetched, nothing here
changes), so "not pulled yet" and the kit check are up to date. The Claude session-start hook
in moth-priest-mods runs it that way.
Each check is ok, info, warn (worth a look) or bad (blocks modding). The corner window
(`mpm corner`) shows the same checks.
"""
import ast
import configparser
import importlib.util
import json
import os
import sys
from dataclasses import dataclass

from . import build, config, doctor, mo2live, mo2sync, papyrus_log, release, savegame, xedit
from . import ingame as ingame_mod
from .programs import running   # which of our programs are open (tests patch ready.running)

ORDER = {"bad": 0, "warn": 1, "info": 2, "ok": 3}
PROGRAMS = [("Game", xedit.GAME_EXES), ("Creation Kit", xedit.CK_EXES), ("MO2", ("ModOrganizer.exe",)),
            ("xEdit", (xedit.XEDIT_EXE,))]


@dataclass
class Check:
    group: str      # Tools, MO2, Mods repo, Mods, Programs
    level: str      # ok, info, warn, bad
    text: str


BLOCKERS = {"Game folder"}       # doctor findings that stop modding altogether


def setup(cfg, m) -> list:
    """doctor's quick checks (no program is run): one line for each thing missing, or one ok line."""
    found = [f for f in doctor.findings(cfg, deep=False, instance_dir=m.instance_dir) if f.in_ready]
    missing = doctor.problems(found)
    if not missing:
        return [Check("Setup", "ok", f"Everything the kit needs is found ({len(found)} things; "
                                     "py mpm.py doctor lists them)")]
    out = []
    for f in missing:
        level = "bad" if f.state == "bad" or f.name in BLOCKERS else "warn"
        users = ", ".join("every command" if n == doctor.EVERY else n for n in f.needed_by)
        out.append(Check("Setup", level, f"{f.name}: {f.detail}" + (f" (for {users})" if users else "")
                         + ": py mpm.py doctor says how to fix it"))
    return out


def _mo2(m) -> list:
    if not os.path.isdir(m.instance_dir):
        return [Check("MO2", "bad", f"MO2 instance not found: {m.instance_dir}")]
    folder = os.path.join(m.instance_dir, "profiles", mo2sync.PROFILE)
    if not os.path.isdir(folder):
        return [Check("MO2", "bad", f"MO2 has no '{mo2sync.PROFILE}' profile: mod work happens there only")]
    out = [Check("MO2", "ok", f"The {mo2sync.PROFILE} profile is there")]
    selected = m.selected_profile()
    if selected is None:
        out.append(Check("MO2", "info", "Can't tell which profile MO2 opens"))
    elif selected != mo2sync.PROFILE:
        out.append(Check("MO2", "warn", f"MO2 opens the '{selected}' profile: switch to {mo2sync.PROFILE} before modding"))
    else:
        out.append(Check("MO2", "ok", f"MO2 opens {mo2sync.PROFILE}"))
    try:
        out.append(Check("MO2", "info", f"Papyrus logging: {papyrus_log.state(folder)}"))
    except OSError:
        pass
    return out


def mo2_live(mo2_exe: str, full: bool = True) -> list:
    """MO2 while it runs, through its Moth Priest plugin. full=False only says hello, which shows
    nothing in MO2 (the corner window checks every 2 minutes); full also asks the open profile."""
    link = mo2live.find(mo2_exe)
    if link is None:
        return []
    try:
        version = link.hello()
        out = [Check("MO2", "ok", f"MO2 is running, with the Moth Priest plugin {version} (Claude's MO2 tools work)")]
        if not full:
            return out
        status = link.status()
    except mo2live.NotRunning as e:
        return [Check("MO2", "info", f"MO2 isn't running ({e}): Claude's MO2 tools work once it is")]
    except (mo2live.Failed, ValueError) as e:
        return out + [Check("MO2", "info", f"MO2's plugin didn't give its status: {e}")]
    profile = status.get("profile") if isinstance(status, dict) else None
    if profile == mo2sync.PROFILE:
        out.append(Check("MO2", "ok", f"MO2 has {mo2sync.PROFILE} open now"))
    elif profile:
        out.append(Check("MO2", "warn", f"MO2 has the '{profile}' profile open now: switch to {mo2sync.PROFILE} "
                                        "before modding"))
    if isinstance(status, dict) and (status.get("safety") or {}).get("read_only"):
        out.append(Check("MO2", "info", "The Moth Priest plugin is set to look only: Claude's MO2 tools can't change anything"))
    return out


def _git_text(repo, *args):
    out = release.run_git(repo, *args)
    return None if out is None else out.decode("utf-8", "replace").strip()


def _repo(cfg) -> list:
    repo = cfg.mods_repo
    if not repo:
        return [Check("Mods repo", "bad", "No mods repo: set \"mods_repo\" in mpm.local.json to your moth-priest-mods clone")]
    if not os.path.isdir(repo):
        return [Check("Mods repo", "bad", f"The mods repo isn't there: {repo} (\"mods_repo\" in mpm.local.json)")]
    branch = _git_text(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if branch is None:
        return [Check("Mods repo", "bad", f"{repo} isn't a git clone")]
    out = [Check("Mods repo", "info", f"On branch {branch}")]
    changed = [line for line in (_git_text(repo, "status", "--porcelain") or "").splitlines() if line.strip()]
    if changed:
        out.append(Check("Mods repo", "warn", f"{len(changed)} file(s) changed, not committed"))
    else:
        out.append(Check("Mods repo", "ok", "Nothing uncommitted"))
    counts = _git_text(repo, "rev-list", "--left-right", "--count", "HEAD...@{u}")
    if counts:
        ahead, behind = (int(n) for n in counts.split())
        if behind:
            out.append(Check("Mods repo", "warn", f"{behind} commit(s) on GitHub not pulled yet (as of the last fetch)"))
        if ahead:
            out.append(Check("Mods repo", "info", f"{ahead} commit(s) not pushed yet"))
    return out


def mod_folders(repo: str) -> list:
    """The mods in the repo: folders with a 'mod' folder."""
    return [n for n in sorted(os.listdir(repo))
            if not n.startswith(".") and os.path.isdir(os.path.join(repo, n, "mod"))]


def _mods(cfg, m) -> list:
    repo = cfg.mods_repo
    if not repo or not os.path.isdir(repo):
        return []
    out, all_plugins = [], []
    for name in mod_folders(repo):
        plugins = mo2sync.plugins_of(os.path.join(repo, name, "mod"))
        all_plugins += plugins
        to = cfg.mo2_mods.get(name)
        if not plugins and not to:
            out.append(Check("Mods", "info", f"{name}: no plugin, so name its MO2 mod (\"mo2_mods\" in mpm.local.json) to check it"))
            continue
        try:
            target = mo2sync.pick_target(m, plugins, to)
            actions = [i.action for i in mo2sync.deploy_plan(
                repo, name, m.mod_dir(target), record=mo2sync.record_file(cfg, m.mod_dir(target)))]
        except mo2sync.Refused as e:
            out.append(Check("Mods", "warn", f"{name}: {e}"))
            continue
        except OSError as e:        # a deploy or pull is moving files, or a program holds one
            out.append(Check("Mods", "warn", f"{name}: can't be compared with MO2 just now ({e})"))
            continue
        edited = actions.count("edited_in_mo2")
        to_deploy = actions.count("copy") + actions.count("replace")
        only = actions.count("only_in_mo2")
        if edited:
            out.append(Check("Mods", "warn", f"{name}: {edited} edited in MO2, not in the repo (keep it: py mpm.py pull "
                                             f"{name}; or put the repo's back: py mpm.py deploy {name} --force, "
                                             "and --force-plugin for a plugin)"))
        if to_deploy:
            out.append(Check("Mods", "warn", f"{name}: {to_deploy} to deploy (newer in the repo: py mpm.py deploy {name})"))
        if only:
            out.append(Check("Mods", "info", f"{name}: {only} only in MO2 (pull them if they belong in the repo)"))
        if not (edited or to_deploy or only):
            out.append(Check("Mods", "ok", f"{name}: in sync with {target}"))
    try:
        left = mo2sync.ours_in_overwrite(m, all_plugins, papyrus_log.script_names(repo))
    except OSError as e:
        return out + [Check("Mods", "warn", f"MO2's overwrite folder can't be read just now ({e})")]
    if left:
        out.append(Check("Mods", "warn", f"{len(left)} file(s) of ours in MO2's overwrite folder: move them into their [WIP] mod"))
    return out


def _programs(is_open) -> list:
    out = []
    for name, exes in PROGRAMS:
        try:
            if any(is_open(e) for e in exes):
                out.append(Check("Programs", "info", f"{name} is open"))
        except Exception:      # not on Windows: can't tell
            return [Check("Programs", "info", "Can't tell which programs are open here")]
    return out or [Check("Programs", "info", "None of our programs is open")]


# --- the kit itself ------------------------------------------------------------------------------
NOT_COPIED = ("tests/", ".github/")     # the kit's files that stay in the clone


def _same(path: str, blob: str) -> bool:
    """Is this file the version git keeps as blob? Text copied on Windows may have CRLF line ends."""
    with open(path, "rb") as f:
        data = f.read()
    return blob in (mo2sync.git_blob(data), mo2sync.git_blob(data.replace(b"\r\n", b"\n")))


def kit_copy(kit_dir: str, kit_repo: str, ref: str = "origin/main") -> list:
    """Does the kit we run match GitHub's main? kit_repo is a clone of mpm-devkit."""
    if not kit_repo:
        return [Check("Kit", "info", "Can't tell if the kit is up to date: set \"kit_repo\" in mpm.local.json "
                                     "to your mpm-devkit clone")]
    if os.path.normcase(os.path.abspath(kit_dir)) == os.path.normcase(os.path.abspath(kit_repo)):
        return [Check("Kit", "info", "Running from the mpm-devkit clone itself")]
    listing = release.run_git(kit_repo, "ls-tree", "-r", ref)
    if listing is None:
        return [Check("Kit", "warn", f"Can't read {ref} in {kit_repo} (\"kit_repo\" in mpm.local.json)")]
    differ = []
    for line in listing.decode("utf-8", "replace").splitlines():
        info, _, path = line.partition("\t")
        blob = info.split()[2]
        if path.startswith(NOT_COPIED):
            continue
        local = os.path.join(kit_dir, *path.split("/"))
        if not os.path.isfile(local) or not _same(local, blob):
            differ.append(path)
    if differ:
        return [Check("Kit", "warn", f"This copy of the kit differs from GitHub's main in {len(differ)} file(s) "
                                     f"(e.g. {differ[0]}): copy it again")]
    return [Check("Kit", "ok", "The kit matches GitHub's main")]


# --- in-game testing -------------------------------------------------------------------------------
DEVBENCH_DLL = doctor.DEVBENCH_DLL


def ingame(cfg, m, game_open: bool, health) -> list:
    """SKSE and DevBench, which `mpm test` needs. health() asks DevBench; called only with the game open."""
    out = []
    game = cfg.game_dir
    if game and os.path.isdir(game):
        if os.path.isfile(os.path.join(game, "skse64_loader.exe")):
            out.append(Check("In game", "ok", "SKSE found"))
        else:
            out.append(Check("In game", "warn", "SKSE (skse64_loader.exe) isn't in the game folder: "
                                                "DevBench and mpm test need it"))
    try:
        on = mo2sync.PROFILE in m.profiles() and m.profiles()[mo2sync.PROFILE]
    except OSError:
        on = set()
    devbench = sorted(name for name in on or () if os.path.isfile(os.path.join(m.mod_dir(name), DEVBENCH_DLL)))
    if not devbench:
        out.append(Check("In game", "warn", f"DevBench isn't on in {mo2sync.PROFILE}: mpm test needs it "
                                            "(Nexus mod 181326)"))
        return out
    out.append(Check("In game", "ok", f"DevBench is on in {mo2sync.PROFILE}"))
    if game_open:
        try:
            health()
            out.append(Check("In game", "ok", "DevBench answers in the running game"))
        except ingame_mod.Refused:
            out.append(Check("In game", "warn", "The game is open but DevBench doesn't answer (still loading? "
                                                "started from MO2's Mod Dev?)"))
    return out


def _my_games_saves() -> str:
    return os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")), "Documents", "My Games",
                        "Skyrim Special Edition", "Saves")


def saves_folder(m, my_games=None) -> str:
    """Where the game keeps Mod Dev's saves: the profile's own folder with MO2's "local saves" on, else My Games."""
    profile = os.path.join(m.instance_dir, "profiles", mo2sync.PROFILE)
    ini = configparser.ConfigParser(interpolation=None)
    try:
        ini.read(os.path.join(profile, "settings.ini"), encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError):
        pass
    if ini.get("General", "LocalSaves", fallback="false").strip().lower() == "true":
        return os.path.join(profile, "saves")
    return my_games or _my_games_saves()


def plugins_on(m, game_dir: str) -> set:
    """The plugins the game loads in Mod Dev, lower case: ticked in plugins.txt, the base game's, the Creation Club's."""
    on = set(xedit.OFFICIAL)
    for path in (os.path.join(game_dir or "", "Skyrim.ccc"),
                 os.path.join(m.instance_dir, "profiles", mo2sync.PROFILE, "plugins.txt")):
        try:
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                lines = [line.strip() for line in f]
        except OSError:
            continue
        ccc = path.endswith(".ccc")
        on |= {(line if ccc else line[1:]).lower() for line in lines if line and (ccc or line.startswith("*"))}
    return on


def test_saves(repo: str, m, game_dir: str, my_games=None) -> list:
    """Each mod's test saves (its "test_save" and each test's own "save"): found, and every plugin
    each needs on in Mod Dev. One the mod lists to make ("test_saves") and that isn't made yet says
    how to make it."""
    out = []
    folder = saves_folder(m, my_games)
    on = None
    for name in mod_folders(repo) if repo and os.path.isdir(repo) else []:
        try:
            with open(os.path.join(repo, name, build.RECIPE), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        wanted = []
        for save in [data.get("test_save")] + [t.get("save") for t in data.get("tests") or [] if isinstance(t, dict)]:
            if isinstance(save, str) and save.strip() and save not in wanted:
                wanted.append(save)
        to_make = data.get("test_saves") if isinstance(data.get("test_saves"), dict) else {}
        for save in wanted:
            path = os.path.join(folder, save if save.lower().endswith(".ess") else save + ".ess")
            if not os.path.isfile(path):
                how = (f": make it with py mpm.py test-save {name} {save} --apply" if save in to_make
                       else " (mpm test can't start from it)")
                out.append(Check("In game", "warn", f"{name}: its test save {save} isn't in {mo2sync.PROFILE}'s saves{how}"))
                continue
            try:
                needed = savegame.plugins(path)
            except (OSError, savegame.Unreadable) as e:
                out.append(Check("In game", "warn", f"{name}: its test save {save} can't be read ({e})"))
                continue
            if on is None:
                on = plugins_on(m, game_dir)
            off = [p for p in needed if p.lower() not in on]
            label = "its test save" if len(wanted) == 1 else f"its test save {save}"
            if off:
                out.append(Check("In game", "warn", f"{name}: {label} needs {', '.join(off)}, not on in "
                                                    f"{mo2sync.PROFILE}: turn it on, or loading stops at the game's "
                                                    "missing-content question"))
            else:
                out.append(Check("In game", "ok", f"{name}: every plugin {label} needs is on"))
    return out


# --- Python add-ons for the builds -----------------------------------------------------------------
PIP_NAMES = {"PIL": "Pillow", "yaml": "PyYAML", "cv2": "opencv-python", "skimage": "scikit-image"}


def _imports(path: str) -> set:
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, ValueError):
        return set()
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module.split(".")[0])
    return found


def addons_needed(repo: str) -> dict:
    """{pip name: [mods]}: what the mods' build scripts import that isn't Python's own or the mod's own."""
    needed = {}
    for name in sorted(os.listdir(repo)) if os.path.isdir(repo) else []:
        folder = os.path.join(repo, name)
        if not os.path.isfile(os.path.join(folder, build.RECIPE)):
            continue
        try:
            steps = build.load_recipe(folder)
        except build.Refused:
            continue
        scripts = {p for s in steps for p in list(s.run) + list(s.inputs) if p.endswith(".py")}
        for script in sorted(scripts):
            path = os.path.join(folder, *script.split("/"))
            own = {f[:-3] for f in os.listdir(os.path.dirname(path))} if os.path.isdir(os.path.dirname(path)) else set()
            for module in _imports(path):
                if module in sys.stdlib_module_names or module in own:
                    continue
                pip = PIP_NAMES.get(module, module)
                if name not in needed.setdefault(pip, []):
                    needed[pip].append(name)
    return needed


def _installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def addons(repo: str, installed=_installed) -> list:
    needed = addons_needed(repo)
    if not needed:
        return []
    module_of = {pip: module for module, pip in PIP_NAMES.items()}
    missing = [pip for pip in needed if not installed(module_of.get(pip, pip))]
    if missing:
        return [Check("Python", "warn", "Not installed, but " + "; ".join(f"{', '.join(needed[p])} build(s) need {p}"
                                                                          for p in missing)
                      + f": py -m pip install {' '.join(missing)}")]
    return [Check("Python", "ok", "Add-ons the builds need are installed: " + ", ".join(sorted(needed)))]


def fetch(repo: str) -> bool:
    """Ask GitHub what's new (git fetch). Changes nothing in the working files."""
    return bool(repo) and release.run_git(repo, "fetch", "--quiet") is not None


def layouts(builds: str) -> list:
    """The last `mpm layout compare` of each layout (kept in <builds>/layout/<name>.compare.json): ok when every piece
    stands where its layout says, warn when some are missing, moved or not in the layout. It is the last
    compare's result, not a fresh look at the cell."""
    folder = os.path.join(builds, "layout") if builds else ""
    out = []
    for name in sorted(os.listdir(folder)) if folder and os.path.isdir(folder) else []:
        if not name.endswith(".compare.json"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                c = json.load(f)
            text = (f"Layout {c['layout']}: {c['in_place']} in place, {c['missing']} missing, {c['moved']} moved, "
                    f"{c['extra']} not in the layout (compared {c['when']})")
        except (OSError, ValueError, KeyError, TypeError):
            continue            # a broken file
        level = "ok" if not (c["missing"] or c["moved"] or c["extra"]) else "warn"
        out.append(Check("Layouts", level, text + ("" if level == "ok" else ": py mpm.py layout place shows what to do")))
    return out


def checks(cfg, mo2=None, running=None, health=None, full=True) -> list:
    """Every check, in group order. mo2, running and health can be swapped in the tests.
    full=False (the corner window) asks MO2's plugin nothing that shows in MO2's activity list."""
    m = mo2 or mo2sync.instance_mo2(cfg)
    is_open = running or (lambda exe: globals()["running"](exe))
    health = health or (lambda: ingame_mod.DevBench(cfg.devbench, timeout=3).health())
    try:
        game_open = any(is_open(e) for e in xedit.GAME_EXES)
    except Exception:
        game_open = False
    return (setup(cfg, m) + _mo2(m) + mo2_live(cfg.mo2, full) + _repo(cfg) + _mods(cfg, m) + _programs(is_open)
            + kit_copy(config.KIT_DIR, cfg.kit_repo) + ingame(cfg, m, game_open, health)
            + test_saves(cfg.mods_repo or "", m, cfg.game_dir)
            + addons(cfg.mods_repo or "") + layouts(build.builds_dir(cfg)))


def worst(found: list) -> str:
    return min((c.level for c in found), key=ORDER.get, default="ok")
