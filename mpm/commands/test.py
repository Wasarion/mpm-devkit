"""mpm test <mod> [--test NAME] [--list] [--no-doctor] [--start-game]  |  mpm test --restore [--force]

Runs a mod's tests (the "tests" in its mod.json) in the running game, through DevBench, and
says which passed. Also counts the errors from our mods that the Papyrus log gained meanwhile.
See mpm/ingame.py for how to write tests. When a test fails, the quest doctor is asked at once about
the quest the test is about, while the game is still as it failed: what it found is printed under the
test, and its whole report is kept with the test's results (mpm/doctor_on_failure.py; --no-doctor
switches it off). It only reads, and never changes a result or the exit code. The files the tests change ("test_files" in mod.json)
are backed up first and put back afterwards (mpm/testfiles.py); --restore tries again for a run
that couldn't put them back. For a run that was stopped it first shows what it would replace, and
--force does it. Exit codes: 0 all passed, 1 some failed, or a test file wasn't put back (that
outranks 2 and 3), 2 refused (also: the game isn't running), 3 the game stayed busy (loading,
paused, a menu open, a kill move: see mpm/gate.py), so wait and run it again.
--start-game: when the game isn't running, the kit starts it first (through the open MO2, with the
lock) and quits it when the run ends, however it ends; the exit code stays the run's own. When the
game is running already, the tests run in it and it is left running. See mpm/game.py.
"""
import os
import time

from .. import build, doctor_on_failure, game, gate, ingame, mo2live, mo2sync, papyrus_log, testfiles, testrun

NAME = "test"
HELP = "run a mod's tests (in its mod.json) in the running game, through DevBench"


def add_arguments(p):
    p.add_argument("mod", nargs="?", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. duskwing-moth)")
    p.add_argument("--test", action="append", metavar="NAME", help="only this test (can be given more than once)")
    p.add_argument("--list", action="store_true", help="only list the tests (the game needn't run)")
    p.add_argument("--no-doctor", action="store_true",
                   help="don't ask the quest doctor when a test fails (it only reads, and takes a few seconds)")
    p.add_argument("--start-game", action="store_true",
                   help="if the game isn't running: start it first (as py mpm.py game start) and quit it "
                        "afterwards; each test must then load a save of its own")
    p.add_argument("--owner", help="with --start-game: your name for the PC's lock (as for py mpm.py game start)")
    p.add_argument("--restore", action="store_true",
                   help="put back the test files of a run that couldn't (a failed restore, a stopped run)")
    p.add_argument("--force", action="store_true",
                   help="with --restore: also put back a stopped run's file that has changed since (a copy is kept)")


def run(args, cfg) -> int:
    guard = None        # the guard on the test files, once the run has one
    own_game = game.ForTests(cfg, args.start_game, args.owner or "")    # --start-game; else it does nothing
    try:
        if args.restore:
            return restore(cfg, args.force)
        if not args.mod:
            raise ingame.Refused("which mod? e.g. py mpm.py test duskwing-moth (or --restore)")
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
        files = testfiles.files_for(folder, testfiles.places(cfg, m))
        own_game.start(needs_loaded=not all(t.get("save") for t in chosen))
        db = ingame.DevBench(cfg.devbench, gate=gate.Gate())
        ingame.check_live_profile(mo2live.find(cfg.mo2))
        ingame.ready(db, m, needs_loaded=not all(t.get("save") for t in chosen))
        shots = ingame.screenshot_dir(cfg, m)
        out = os.path.join(build.builds_dir(cfg), mod, "tests", time.strftime("%Y%m%d-%H%M%S"))
        log = papyrus_log.log_path()
        since = ingame.log_size(log)
        print(f"{mod}: {len(chosen)} test(s), in the game through DevBench ({cfg.devbench})")
        record = testrun.Record(out, mod, [t["name"] for t in chosen])     # for the studio and the corner window
        doctor = None if args.no_doctor else doctor_on_failure.Doctor(folder, mod)     # asked at each failed test
        passed, finished = 0, False
        try:
            # the test files are put back first, even when a test fails or the run is stopped
            with testfiles.guarded(testfiles.journals_dir(cfg), files, f"mpm test {mod}") as guard, ingame.keep_running(db):
                for t in chosen:
                    print(f"Test '{t['name']}'")
                    passed += ingame.run_test(db, t, os.path.join(out, ingame.folder_name(t["name"])), shots, record,
                                              doctor)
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
        own_game.stop()
        # last, so the journal and the corner window show it
        left = len(guard.report.clashes) + len(guard.report.failed)
        print(f"{passed} passed, {failed} failed" + (f", and {len(errors)} Papyrus error(s)" if errors else "")
              + (f", and {left} test file(s) not put back." if left else "."))
        return 1 if failed or errors or not guard.report.ok else 0
    except mo2sync.Refused as e:
        own_game.stop()
        print(f"Refused: {e}")
        return testfiles.exit_code(2, guard)        # 1 when a test file wasn't put back
    except gate.Busy as e:          # the safety gate waited, and the game stayed busy
        own_game.stop()
        print(f"Busy: {e}")
        return testfiles.exit_code(3, guard)
    except ingame.Failed as e:      # DevBench answered with an error, or stopped answering
        own_game.stop()
        print(f"Stopped: {e}")
        return 1
    finally:
        own_game.stop()             # also when the run ends in a way nobody expected (does nothing twice)


def restore(cfg, force: bool = False) -> int:
    """Put back the test files of runs that couldn't. force: also a stopped run's file that has changed since."""
    journals = testfiles.journals_dir(cfg)
    skipped = []
    reports = testfiles.restore_pending(journals, skipped=skipped, force=force)
    for folder, owner in skipped:
        print(f"Left alone: {owner} is still running ({folder}); it puts its files back when it ends.")
    for report in reports:
        print(f"{report.owner}:")
        for line in report.lines() or ["Nothing left to put back."]:
            print("  " + line)
    if not reports and not skipped:
        print("Nothing to put back: every test run's files are back.")
    return 0 if all(r.ok for r in reports) else 1
