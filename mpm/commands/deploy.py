"""mpm deploy <mod folder> [--to "[WIP] ..."] [--apply] [--force]

Copies a mod from the repo into its working copy in MO2 (on in Mod Dev only), to test it in
the game or the CK. Without --apply it only shows what it would do. See mpm/mo2sync.py.
Exit codes: 0 done (or nothing in the way), 1 a file was edited in MO2 (pull it first), 2 refused.
"""
import os
import time
import tempfile

from .. import mo2live, mo2sync

NAME = "deploy"
HELP = "copy a mod from the repo into its [WIP] mod in MO2 (shows what it would do; --apply does it)"
WORDS = {"copy": "new", "replace": "update", "edited_in_mo2": "EDITED IN MO2", "only_in_mo2": "only in MO2"}


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. duskwing-moth)")
    p.add_argument("--to", metavar="MO2_MOD", help="the MO2 mod to copy into (default: the one in Mod Dev with its plugin)")
    p.add_argument("--apply", action="store_true", help="really copy (without it: only show what would happen)")
    p.add_argument("--force", action="store_true", help="also replace files that were edited in MO2 (they're backed up)")


def report(items, plugin_details=True):
    for item in items:
        if item.action == "same":
            continue
        note = {"edited_in_mo2": "  (not in the repo's history: pull it first, or --force)",
                "only_in_mo2": "  (left alone)"}.get(item.action, "")
        print(f"  {WORDS[item.action]:<14} {item.rel}{note}")
        if plugin_details and item.action in ("replace", "edited_in_mo2") and item.rel.lower().endswith(mo2sync.release.PLUGIN_ENDINGS):
            with open(item.dst, "rb") as old, open(item.src, "rb") as new:
                for line in mo2sync.plugin_changes(old.read(), new.read()):
                    print(f"                 {line}")
    same = sum(1 for i in items if i.action == "same")
    print(f"  {same} file(s) already the same.")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        m = mo2sync.instance_mo2(cfg)
        target = mo2sync.pick_target(m, mo2sync.plugins_of(os.path.join(repo, mod, "mod")), args.to or cfg.mo2_mods.get(mod))
        target_dir = m.mod_dir(target)
        print(f"{mod} (repo) -> {target} (MO2, {mo2sync.PROFILE})")
        if not args.apply:
            items = mo2sync.deploy_plan(repo, mod, target_dir)
            report(items)
            edited = any(i.action == "edited_in_mo2" for i in items)
            todo = any(i.action in ("copy", "replace", "edited_in_mo2") for i in items)
            if edited:
                print(f"Something was edited in MO2. Bring it into the repo first: py mpm.py pull {args.mod}")
            if todo:
                print(f"Nothing was changed (a preview). To copy: py mpm.py deploy {args.mod} --to \"{target}\" --apply")
            else:
                print("Nothing to copy: MO2 has what the repo has.")
            return 1 if edited else 0
        why = mo2sync.blocker(mo2sync.GAME_OR_CK)
        if why:
            raise mo2sync.Refused(why)
        backups = os.path.join(cfg.backups or os.path.join(tempfile.gettempdir(), "mpm-backups"),
                               time.strftime("%Y%m%d-%H%M%S") + "-deploy-" + mod)
        items = mo2sync.deploy(repo, mod, target_dir, backups, force=args.force)
        report(items, plugin_details=False)
        copied = sum(1 for i in items if i.action in ("copy", "replace", "edited_in_mo2"))
        if copied:
            mo2live.refresh_after_change(cfg)       # MO2 sees new files only after a refresh
        print(f"Copied {copied} file(s) into {target}, each checked after copying.")
        if os.path.isdir(backups):
            print(f"The files it replaced are kept in {backups}")
        return 0
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
