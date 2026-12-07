"""mpm pull <mod> [--from "[WIP] ..."] [--apply] [--force]

Brings a mod's working copy in MO2 (where the Creation Kit saves) back into the repo, and says
what changed in its plugins. Without --apply it only shows what it would do. It never commits:
look at the changes with git first. Files the mod's mod.json lists under "pull": {"leave_out": [...]}
are left out (the CK's placeholder voices, say). See mpm/mo2sync.py. Exit codes: 0 done, 2 refused.
"""
import os

from .. import mo2sync, papyrus_log, plugin

NAME = "pull"
HELP = "bring a mod's [WIP] mod in MO2 (the CK's work) back into the repo (shows it first; --apply does it)"
WORDS = {"copy": "new", "replace": "changed", "only_in_repo": "only in repo", "left_out": "left out"}


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. duskwing-moth)")
    p.add_argument("--from", dest="source", metavar="MO2_MOD",
                   help="the MO2 mod to take from (default: the one in Mod Dev with its plugin)")
    p.add_argument("--apply", action="store_true", help="really copy into the repo (without it: only show it)")
    p.add_argument("--force", action="store_true", help="also replace repo files with changes that aren't committed")


def report(items):
    for item in items:
        if item.action == "same":
            continue
        note = {"only_in_repo": "  (left alone)", "left_out": "  (mod.json says so)"}.get(item.action, "")
        print(f"  {WORDS[item.action]:<13} {item.rel}{note}")
        if item.action == "replace" and item.rel.lower().endswith(plugin.ENDINGS):
            with open(item.dst, "rb") as old, open(item.src, "rb") as new:
                for line in mo2sync.plugin_changes(old.read(), new.read()):
                    print(f"                {line}")
    print(f"  {sum(1 for i in items if i.action == 'same')} file(s) already the same.")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        m = mo2sync.instance_mo2(cfg)
        plugins = mo2sync.plugins_of(os.path.join(repo, mod, "mod"))
        source = mo2sync.pick_target(m, plugins, args.source or cfg.mo2_mods.get(mod))
        source_dir = m.mod_dir(source)
        print(f"{source} (MO2, {mo2sync.PROFILE}) -> {mod} (repo)")
        if args.apply:
            why = mo2sync.blocker(mo2sync.CK_ONLY)
            if why:
                raise mo2sync.Refused(why)
            items = mo2sync.pull(repo, mod, source_dir, force=args.force)
        else:
            items = mo2sync.pull_plan(repo, mod, source_dir)
        report(items)
        left = mo2sync.ours_in_overwrite(m, plugins or mo2sync.plugins_of(source_dir),
                                         papyrus_log.script_names(os.path.join(repo, mod)))
        if left:
            print(f"In MO2's overwrite folder, files that look like this mod's (not pulled: the overwrite is shared):")
            for rel in left:
                print(f"  {rel}")
            print(f"  Move them into '{source}' in MO2 (drag them from Overwrite onto the mod), then pull again.")
        changed = any(i.action in ("copy", "replace") for i in items)
        if not changed:
            print("Nothing to bring in: the repo has what MO2 has.")
        elif args.apply:
            print("Copied into the repo. Nothing is committed: look at the changes (git diff, or GitHub Desktop), then commit.")
        else:
            print(f"Nothing was changed (a preview). To bring it in: py mpm.py pull {args.mod} --from \"{source}\" --apply")
            print("Afterwards, look at the changes with git diff before committing.")
        return 0
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
