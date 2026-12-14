"""mpm test <mod> [--test NAME] [--list]

Runs a mod's tests (the "tests" in its mod.json) in the running game, through DevBench, and
says which passed. Also counts the errors from our mods that the Papyrus log gained meanwhile.
See mpm/ingame.py for how to write tests. Exit codes: 0 all passed, 1 some failed, 2 refused (also:
the game isn't running), 3 the game stayed busy (loading, paused, a menu open, a kill move: see
mpm/gate.py), so wait and run it again.
"""
import os
import time

from .. import build, gate, ingame, mo2live, mo2sync, papyrus_log, testrun

NAME = "test"
HELP = "run a mod's tests (in its mod.json) in the running game, through DevBench"


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. duskwing-moth)")
    p.add_argument("--test", action="append", metavar="NAME", help="only this test (can be given more than once)")
    p.add_argument("--list", action="store_true", help="only list the tests (the game needn't run)")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        folder = os.path.join(repo, mod)
        tests = ingame.load_tests(folder)
        names = [t["name"] for t in tests]
        for wanted in args.test or []:
            if wanted not in names:
                raise ingame.Refused(f"there's no test '{wanted}'; its tests: " + ", ".join(names))
        chosen = [t for t in tests if not args.test or t["name"] in args.test]
        if args.list:
            print(f"{mod}: {len(tests)} test(s)")
            for t in tests:
                print(f"  {t['name']}  ({len(t['steps'])} step(s))")
            return 0
        m = mo2sync.instance_mo2(cfg)
        db = ingame.DevBench(cfg.devbench, gate=gate.Gate())
        ingame.check_live_profile(mo2live.find(cfg.mo2))
        ingame.ready(db, m, needs_loaded=not all(t.get("save") for t in chosen))
        shots = ingame.screenshot_dir(cfg, m)
        out = os.path.join(build.builds_dir(cfg), mod, "tests", time.strftime("%Y%m%d-%H%M%S"))
        log = papyrus_log.log_path()
        since = ingame.log_size(log)
        print(f"{mod}: {len(chosen)} test(s), in the game through DevBench ({cfg.devbench})")
        record = testrun.Record(out, mod, [t["name"] for t in chosen])     # for the studio and the corner window
        passed, finished = 0, False
        try:
            with ingame.keep_running(db):
                for t in chosen:
                    print(f"Test '{t['name']}'")
                    passed += ingame.run_test(db, t, os.path.join(out, ingame.folder_name(t["name"])), shots, record)
            errors = ingame.new_log_errors(log, since, papyrus_log.script_names(repo), cfg.own_plugins)
            record.finish(passed, len(chosen) - passed, errors)
            finished = True
        finally:
            if not finished:
                record.stop()
        if since < 0:
            print("Papyrus log: none (turn it on with py mpm.py papyrus-log on, then restart the game).")
        elif errors:
            print(f"Papyrus log: {len(errors)} error(s) from our mods during the tests:")
            for entry in errors:
                print("\n".join("  " + line for line in entry))
        else:
            print("Papyrus log: no errors from our mods during the tests.")
        failed = len(chosen) - passed
        print("The game wasn't saved: what the tests changed is only in this game session.")
        if os.path.isdir(out):
            print(f"Screenshots and results: {out}")
        # last, so the journal and the corner window show it
        print(f"{passed} passed, {failed} failed" + (f", and {len(errors)} Papyrus error(s)." if errors else "."))
        return 1 if failed or errors else 0
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    except gate.Busy as e:          # the safety gate waited, and the game stayed busy
        print(f"Busy: {e}")
        return 3
    except ingame.Failed as e:      # DevBench answered with an error, or stopped answering
        print(f"Stopped: {e}")
        return 1
