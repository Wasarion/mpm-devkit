"""mpm ready: is everything ready to mod? The check at the start of a modding session.

It looks, and changes nothing:
    Tools      the game folder, the Creation Kit, the voice tools, Spriggit, xEdit, MO2
    MO2        the instance, the Mod Dev profile, which profile MO2 opens, Papyrus logging; while
               MO2 runs, through its Moth Priest plugin: the profile open now, look-only or not
    Mods repo  the moth-priest-mods clone: branch, uncommitted changes, commits not pushed or pulled
    Mods       each mod against its [WIP] mod in MO2: in sync, to deploy, edited in MO2 (to pull),
               and our files left in MO2's overwrite folder
    Programs   which of our programs are open
    Kit        whether this copy of the kit matches GitHub's main (with "kit_repo" set)
    In game    SKSE, and DevBench on in Mod Dev (for `mpm test`); with the game open, whether it answers
    Python     the add-ons (Pillow, numpy...) the mods' build scripts import, installed or not
`mpm ready --fetch` asks GitHub first (git fetch: only what GitHub has is fetched, nothing here
changes), so "not pulled yet" and the kit check are up to date. The Claude session-start hook
in moth-priest-mods runs it that way.
Each check is ok, info, warn (worth a look) or bad (blocks modding). The corner window
(`mpm corner`) shows the same checks.
"""
import ast
import importlib.util
import os
import sys
from dataclasses import dataclass

from . import build, config, mo2live, mo2sync, papyrus_log, release, xedit
from . import ingame as ingame_mod
from .commands.doctor import WANTED

ORDER = {"bad": 0, "warn": 1, "info": 2, "ok": 3}
PROGRAMS = [("Game", xedit.GAME_EXES), ("Creation Kit", xedit.CK_EXES), ("MO2", ("ModOrganizer.exe",)),
            ("xEdit", (xedit.XEDIT_EXE,))]


@dataclass
class Check:
    group: str      # Tools, MO2, Mods repo, Mods, Programs
    level: str      # ok, info, warn, bad
    text: str


def running(exe: str) -> bool:
    return papyrus_log.running(exe)


def _tools(cfg) -> list:
    out = []
    game = cfg.game_dir
    if not game or not os.path.isdir(game):
        out.append(Check("Tools", "bad", "Game folder not found: set \"game_dir\" in mpm.local.json"))
    else:
        out.append(Check("Tools", "ok", f"Game folder: {game}"))
        if os.path.isfile(os.path.join(game, "CreationKit.exe")):
            out.append(Check("Tools", "ok", "Creation Kit found"))
        else:
            out.append(Check("Tools", "warn", "Creation Kit (CreationKit.exe) isn't in the game folder"))
        missing = [what for what, rel in WANTED if not os.path.exists(os.path.join(game, rel))]
        if missing:
            out.append(Check("Tools", "warn", "Not in the game folder: " + "; ".join(missing)))
        else:
            out.append(Check("Tools", "ok", "Voice tools, Archive.exe and the vanilla archives found"))
    for what, key, path, use in (("Spriggit", "spriggit", cfg.spriggit, "plugins as text"),
                                 ("xEdit", "xedit", cfg.xedit, "mpm xedit"),
                                 ("MO2", "mo2", cfg.mo2, "mpm xedit")):
        if path and os.path.isfile(path):
            out.append(Check("Tools", "ok", f"{what} found"))
        else:
            out.append(Check("Tools", "warn", f"{what} not found (for {use}): set \"{key}\" in mpm.local.json"))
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
    out = release._git(repo, *args)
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
        except mo2sync.Refused as e:
            out.append(Check("Mods", "warn", f"{name}: {e}"))
            continue
        actions = [i.action for i in mo2sync.deploy_plan(repo, name, m.mod_dir(target))]
        edited = actions.count("edited_in_mo2")
        to_deploy = actions.count("copy") + actions.count("replace")
        only = actions.count("only_in_mo2")
        if edited:
            out.append(Check("Mods", "warn", f"{name}: {edited} edited in MO2, not in the repo (keep it: py mpm.py pull "
                                             f"{name}; or put the repo's back: py mpm.py deploy {name} --force)"))
        if to_deploy:
            out.append(Check("Mods", "warn", f"{name}: {to_deploy} to deploy (newer in the repo: py mpm.py deploy {name})"))
        if only:
            out.append(Check("Mods", "info", f"{name}: {only} only in MO2 (pull them if they belong in the repo)"))
        if not (edited or to_deploy or only):
            out.append(Check("Mods", "ok", f"{name}: in sync with {target}"))
    left = mo2sync.ours_in_overwrite(m, all_plugins, papyrus_log.script_names(repo))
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
    listing = release._git(kit_repo, "ls-tree", "-r", ref)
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
DEVBENCH_DLL = os.path.join("SKSE", "Plugins", "devbench.dll")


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
    return bool(repo) and release._git(repo, "fetch", "--quiet") is not None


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
    return (_tools(cfg) + _mo2(m) + mo2_live(cfg.mo2, full) + _repo(cfg) + _mods(cfg, m) + _programs(is_open)
            + kit_copy(config.KIT_DIR, cfg.kit_repo) + ingame(cfg, m, game_open, health)
            + addons(cfg.mods_repo or ""))


def worst(found: list) -> str:
    return min((c.level for c in found), key=ORDER.get, default="ok")
