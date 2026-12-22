"""mpm test-save <mod> [<name>] [--list] [--apply] [--owner NAME]

Makes the test saves a mod's mod.json lists ("test_saves"), so its tests can start near their place
instead of walking there from one save (plan t44, C1). This is the one time the kit saves the game,
and only like this:
- only the saves the mod lists, each named MPM_..., so never the game's own slots;
- only in a new slot: a name that is already a save is refused, so no save is ever written over;
- only with MO2 on the Mod Dev profile, and only with --apply (without it, it shows what it would do);
- it loads the recipe's "from" save, runs its steps (the same steps as a test; they can't save), and
  saves only when every step passed;
- the files the mod's tests change ("test_files" in mod.json) are backed up first and put back
  afterwards, as after its tests (mpm/testfiles.py).
Exit codes: 0 done (or shown), 1 a step or the save failed, or a test file wasn't put back (that
outranks 2 and 3), 2 refused (also: the game isn't running, or another session has the PC's lock), 3 the game stayed busy (see mpm/gate.py),
so nothing was saved: wait and run it again.
"""
import os
import time

from .. import build, game, gate, ingame, mo2live, mo2sync, ready, testfiles

NAME = "test-save"
HELP = "make the test saves a mod's mod.json lists: once each, in new slots only (--apply does it)"


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    p.add_argument("name", nargs="?", help="the test save to make (MPM_...), one of the mod's \"test_saves\"")
    p.add_argument("--list", action="store_true", help="list the mod's test saves and whether each is made (the game needn't run)")
    p.add_argument("--owner", help="your name for the PC's lock (as for py mpm.py game start)")
    p.add_argument("--apply", action="store_true", help="make it: load, run the steps, save (without it: only show)")


def run(args, cfg) -> int:
    guard = None        # the guard on the test files, once the run has one
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        folder = os.path.join(repo, mod)
        saves = ingame.load_test_saves(folder)
        m = mo2sync.instance_mo2(cfg)
        where = ready.saves_folder(m) if m else ""
        if args.list or not args.name:
            print(f"{mod}: {len(saves)} test save(s) to make" + (f", in {where}" if where else ""))
            for name, recipe in saves.items():
                made = where and os.path.isfile(ingame.save_file(where, name))
                print(f"  {name}  ({'made' if made else 'not made yet'})  {recipe['note']}")
            if not saves:
                print("  (none: \"test_saves\" in mod.json lists them)")
            return 0
        if args.name not in saves:
            raise ingame.Refused(f"{mod} lists no test save {args.name}; it lists: " + (", ".join(saves) or "none"))
        recipe = saves[args.name]
        if not where:
            raise ingame.Refused("MO2 wasn't found, so the Mod Dev saves folder isn't known")
        target = ingame.save_file(where, args.name)
        if os.path.exists(target):
            raise ingame.Refused(f"{args.name} is a save already ({target}): an old save is never written over. "
                                 "Delete it yourself in the game first if it must be made again.")
        print(f"{args.name}: {recipe['note']}")
        print(f"  load {recipe['from']}")
        for number, step in enumerate(recipe["steps"], 1):
            print(f"  {number}. {ingame._what(step, {})}")
        print(f"  then save as {target}")
        if not args.apply:
            print("Nothing done. Add --apply to make it (the game must run, in Mod Dev).")
            return 0
        game.use_lock(cfg, args.owner or "")
        files = testfiles.files_for(folder, testfiles.places(cfg, m))
        db = ingame.DevBench(cfg.devbench, gate=gate.Gate())
        ingame.check_live_profile(mo2live.find(cfg.mo2))
        ingame.ready(db, m, needs_loaded=False)
        out = os.path.join(build.builds_dir(cfg), mod, "test-saves", time.strftime("%Y%m%d-%H%M%S"))
        # the mod's test files are put back afterwards, as after its tests (mpm/testfiles.py)
        with testfiles.guarded(testfiles.journals_dir(cfg), files, f"mpm test-save {mod}") as guard, ingame.keep_running(db):
            made = ingame.make_save(db, args.name, recipe, where, out, ingame.screenshot_dir(cfg, m))
        print(f"Made the test save {args.name}: {made}")
        return 0 if guard.report.ok else 1
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return testfiles.exit_code(2, guard)        # 1 when a test file wasn't put back
    except gate.Busy as e:          # the safety gate waited, and the game stayed busy
        print(f"Busy: {e}")
        return testfiles.exit_code(3, guard)
    except ingame.Failed as e:
        print(f"Stopped: {e}")
        return 1
