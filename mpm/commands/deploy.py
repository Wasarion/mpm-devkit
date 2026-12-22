"""mpm deploy <mod> [--to "[WIP] ..."] [--apply] [--force] [--force-plugin] [--prune]

Copies a mod from the repo into its working copy in MO2 (on in Mod Dev only), to test it in
the game or the CK. Without --apply it only shows what it would do. See mpm/mo2sync.py.

A file that is still what the last deploy put there is replaced without asking (and named when it came from another
branch or another worktree: that one may be newer). One that was edited in MO2 stops
it: pull it first, or --force. For a plugin (the Creation Kit's work) --force isn't enough: --force-plugin.

It also lists the files that are only in the MO2 mod, not in the repo: the game still loads them
(a script the repo no longer has, say). They are left alone, unless --prune is given with --apply: then
they are moved out of the MO2 mod into the backup folder. A file that was never in the repo may be
new work from the CK that wasn't pulled yet, so --prune stops there (pull first, or --force).
Voices (Sound/Voice), MO2's meta.ini and what mod.json's "leave_out" lists are never listed or moved.

Exit codes: 0 done (or nothing in the way), 1 a preview of something --apply would stop at (a file
edited in MO2, or with --prune a file only in MO2 that was never in the repo), 2 refused.
"""
import os
import time
import tempfile

from .. import mo2live, mo2sync, plugin

NAME = "deploy"
HELP = "copy a mod from the repo into its [WIP] mod in MO2 (shows what it would do; --apply does it)"
WORDS = {"copy": "new", "replace": "update", "edited_in_mo2": "EDITED IN MO2", "only_in_mo2": "only in MO2",
         "moved_out": "moved out"}
COPIED = ("copy", "replace", "edited_in_mo2")
NOT_SHOWN = ("same", "kept_in_mo2")     # counted, not listed


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. duskwing-moth)")
    p.add_argument("--to", metavar="MO2_MOD", help="the MO2 mod to copy into (default: the one in Mod Dev with its plugin)")
    p.add_argument("--apply", action="store_true", help="really copy (without it: only show what would happen)")
    p.add_argument("--force", action="store_true",
                   help="also replace files that were edited in MO2, and with --prune also move out files "
                        "that were never in the repo (they're backed up)")
    p.add_argument("--force-plugin", action="store_true",
                   help="also replace a plugin the Creation Kit saved in MO2 that git doesn't have (it's backed up)")
    p.add_argument("--prune", action="store_true",
                   help="with --apply: move the files that are only in the MO2 mod, not in the repo, into the "
                        "backup folder (never voices, meta.ini, or what mod.json's \"leave_out\" lists)")


def only_in_mo2_note(item, prune: bool, force: bool) -> str:
    """What to say next to a file that is only in the MO2 mod."""
    if item.repo_had_it:
        return "  (no longer in the repo, git still has it: " + ("" if prune else "left alone; ") + "--prune moves it out)"
    if prune and force:
        return "  (never in the repo: --force moves it out too)"
    return "  (never in the repo: pull it first if the CK made it" + (", or --force)" if prune else "; left alone)")


def report(items, plugin_details=True, prune=False, force=False):
    for item in items:
        if item.action in NOT_SHOWN:
            continue
        note = {"edited_in_mo2": "  (not in the repo's history: pull it first, or "
                                 + ("--force-plugin)" if mo2sync.is_plugin(item.rel) else "--force)"),
                "moved_out": "  (it's in the backup folder)",
                "replace": f"  ({item.why})" if item.why and not item.earlier else ""}.get(item.action, "")
        if item.action == "only_in_mo2":
            note = only_in_mo2_note(item, prune, force)
        print(f"  {WORDS[item.action]:<14} {item.rel}{note}")
        if plugin_details and item.action in ("replace", "edited_in_mo2") and item.rel.lower().endswith(plugin.ENDINGS):
            with open(item.dst, "rb") as old, open(item.src, "rb") as new:
                for line in mo2sync.plugin_changes(old.read(), new.read()):
                    print(f"                 {line}")
    kept = sum(1 for i in items if i.action == "kept_in_mo2")
    if kept:
        print(f"  {kept} file(s) that live in MO2 only (voices, or mod.json's \"leave_out\"): never touched.")
    same = sum(1 for i in items if i.action == "same")
    print(f"  {same} file(s) already the same.")


def say_only_in_mo2(items, mod: str) -> None:
    """After the list: what the files that are only in MO2 mean, and what to do about them."""
    only = [i for i in items if i.action == "only_in_mo2"]
    if only:
        print(f"{len(only)} file(s) are only in the MO2 mod, not in the repo. The game still loads them.")
        print(f"  If the CK made one, bring it into the repo first: py mpm.py pull {mod}")
        print("  To move them out of the MO2 mod (into the backup folder): deploy with --apply --prune")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        m = mo2sync.instance_mo2(cfg)
        target = mo2sync.pick_target(m, mo2sync.plugins_of(os.path.join(repo, mod, "mod")), args.to or cfg.mo2_mods.get(mod))
        target_dir = m.mod_dir(target)
        record = mo2sync.record_file(cfg, target_dir)
        print(f"{mod} (repo) -> {target} (MO2, {mo2sync.PROFILE})")
        if not args.apply:
            items = mo2sync.deploy_plan(repo, mod, target_dir, strict=True, record=record)
            report(items, prune=args.prune, force=args.force)
            edited = any(i.action == "edited_in_mo2" for i in items)
            only = [i for i in items if i.action == "only_in_mo2"]
            # --apply --prune would stop at a file that was never in the repo (unless --force)
            never = args.prune and not args.force and any(not i.repo_had_it for i in only)
            to_copy = any(i.action in COPIED for i in items)
            to_move = bool(args.prune and only)
            if edited:
                print(f"Something was edited in MO2. Bring it into the repo first: py mpm.py pull {args.mod}")
            if never:
                print(f"A file only in MO2 was never in the repo, so --prune would stop. If the CK made it, pull first: "
                      f"py mpm.py pull {args.mod}. Or add --force, to move it out too.")
            elif not args.prune:
                say_only_in_mo2(items, args.mod)
            if to_copy or to_move:
                what = " and ".join(word for word, yes in (("copy", to_copy), ("move them out", to_move)) if yes)
                print(f"Nothing was changed (a preview). To {what}: py mpm.py deploy {args.mod} --to \"{target}\" --apply"
                      + (" --prune" if args.prune else ""))
            else:
                print("Nothing to copy: MO2 has what the repo has.")
            return 1 if edited or never else 0
        why = mo2sync.blocker(mo2sync.GAME_OR_CK)
        if why:
            raise mo2sync.Refused(why)
        backups = os.path.join(cfg.backups or os.path.join(tempfile.gettempdir(), "mpm-backups"),
                               time.strftime("%Y%m%d-%H%M%S") + "-deploy-" + mod)
        items = mo2sync.deploy(repo, mod, target_dir, backups, force=args.force, prune=args.prune,
                               force_plugin=getattr(args, "force_plugin", False), record=record)
        report(items, plugin_details=False, prune=args.prune)
        copied = sum(1 for i in items if i.action in COPIED)
        moved = sum(1 for i in items if i.action == "moved_out")
        if copied or moved:
            mo2live.refresh_after_change(cfg)       # MO2 sees new and removed files only after a refresh
        print(f"Copied {copied} file(s) into {target}, each checked after copying.")
        if moved:
            print(f"Moved {moved} file(s) that were only in MO2 out of {target}, each checked in the backup first.")
        if os.path.isdir(backups):
            print(f"The files it replaced{' or moved out' if moved else ''} are kept in {backups}")
        say_only_in_mo2(items, args.mod)
        return 0
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
