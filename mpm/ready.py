"""mpm ready: is everything ready to mod? The check at the start of a modding session.

It looks, and changes nothing:
    Tools      the game folder, the Creation Kit, the voice tools, Spriggit, xEdit, MO2
    MO2        the instance, the Mod Dev profile, which profile MO2 opens, Papyrus logging
    Mods repo  the moth-priest-mods clone: branch, uncommitted changes, commits not pushed or pulled
    Mods       each mod against its [WIP] mod in MO2: in sync, to deploy, edited in MO2 (to pull),
               and our files left in MO2's overwrite folder
    Programs   which of our programs are open
Each check is ok, info, warn (worth a look) or bad (blocks modding). The corner window
(`mpm corner`) shows the same checks.
"""
import os
from dataclasses import dataclass

from . import mo2sync, papyrus_log, release, xedit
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


def checks(cfg, mo2=None, running=None) -> list:
    """Every check, in group order. mo2 and running can be swapped in the tests."""
    m = mo2 or mo2sync.instance_mo2(cfg)
    is_open = running or (lambda exe: globals()["running"](exe))
    return _tools(cfg) + _mo2(m) + _repo(cfg) + _mods(cfg, m) + _programs(is_open)


def worst(found: list) -> str:
    return min((c.level for c in found), key=ORDER.get, default="ok")
