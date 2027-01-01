"""mpm test <mod> [--test NAME] [--match TEXT] [--changed [COMMIT]] [--few] [--list] [--no-doctor] [--start-game] [--owner NAME]
mpm test --restore [--force]

Runs a mod's tests (the "tests" in its mod.json) in the running game, through DevBench, and
says which passed. Also counts the errors from our mods that the Papyrus log gained meanwhile.
See mpm/ingame.py for how to write tests. When a test fails, the quest doctor is asked at once about
the quest the test is about, while the game is still as it failed: what it found is printed under the
test, and its whole report is kept with the test's results (mpm/doctor_on_failure.py; --no-doctor
switches it off). It only reads, and never changes a result or the exit code. The files the tests change ("test_files" in mod.json)
are backed up first and put back afterwards (mpm/testfiles.py); --restore tries again for a run
that couldn't put them back. For a run that was stopped it first shows what it would replace, and
--force does it. Exit codes: 0 all passed, 1 some failed, or a test file wasn't put back (that
outranks 2 and 3), 2 refused (also: the game isn't running, or another session has the PC's lock), 3 the
game was busy (loading, paused, a menu open, a kill move: see mpm/gate.py): that alone stopped every test,
before a single step was done, so wait and run it again. A game that is busy later fails the test it stops, and the next test that loads a save
of its own goes on.
--changed: only the tests that have to do with what changed in the repo since origin/main (or COMMIT), with the reason for
each (mpm/touched.py); --few: only as many of them as it takes to have each changed thing in one test.
--start-game: when the game isn't running, the kit starts it first (through the open MO2, with the
lock) and quits it when the run ends, however it ends (a frozen one too); the exit code stays the run's own.
When that game crashes or freezes in the middle, it is started again, twice at most in a run, and the tests
after that one go on. In a long run the kit also gives the tests a fresh game after every 30 of them, because
the game keeps some memory at every loaded save. When the game is running already, the tests run in it and it is left running. See
mpm/game.py. Tests that weren't run are named at the end, with the command that runs them.
"""
import os
import time

from .. import (build, doctor_on_failure, game, gate, ingame, mo2live, mo2sync, papyrus_log, sheets, testfiles,
                testrun, touched)

NAME = "test"
HELP = "run a mod's tests (in its mod.json) in the running game, through DevBench"


def add_arguments(p):
    p.add_argument("mod", nargs="?", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. duskwing-moth)")
    p.add_argument("--test", action="append", metavar="NAME", help="only this test (can be given more than once)")
    p.add_argument("--match", action="append", metavar="TEXT",
                   help="only the tests with this in their name, in any case, like \"(H4)\" (can be given more than once)")
    p.add_argument("--changed", nargs="?", const="origin/main", metavar="COMMIT",
                   help="only the tests that have to do with what changed since COMMIT (default: origin/main)")
    p.add_argument("--few", action="store_true",
                   help="with --changed: only as many as it takes to have each changed thing in one test")
    p.add_argument("--list", action="store_true", help="only list the tests (the game needn't run)")
    p.add_argument("--no-doctor", action="store_true",
                   help="don't ask the quest doctor when a test fails (it only reads, and takes a few seconds)")
    p.add_argument("--start-game", action="store_true",
                   help="if the game isn't running: start it first (as py mpm.py game start) and quit it "
                        "afterwards; each test must then load a save of its own")
    p.add_argument("--owner", help="your name for the PC's lock (as for py mpm.py game start)")
    p.add_argument("--restore", action="store_true",
                   help="put back the test files of a run that couldn't (a failed restore, a stopped run)")
    p.add_argument("--force", action="store_true",
                   help="with --restore: also put back a stopped run's file that has changed since (a copy is kept)")


def pick(tests: list, names: list, texts: list, mod: str) -> list:
    """The tests to run: the ones named (--test) and the ones with one of the texts in their name (--match);
    all of them when neither was given. Refused when a name or a text finds none."""
    if not names and not texts:
        return tests
    for wanted in names:
        if wanted not in [t["name"] for t in tests]:
            raise ingame.Refused(f"there's no test '{wanted}'; its tests: " + ", ".join(t["name"] for t in tests))
    for text in texts:
        if not any(text.lower() in t["name"].lower() for t in tests):
            raise ingame.Refused(f"no test of {mod} has '{text}' in its name (py mpm.py test {mod} --list shows them all)")
    return [t for t in tests if t["name"] in names or any(text.lower() in t["name"].lower() for text in texts)]


def commands_for(mod: str, tests: list, owner: str) -> list:
    """The commands that run these tests: one for those that load a save of their own, with the game started for
    it, and one for the others, which --start-game refuses: they need the game open with a save loaded."""
    asked = ["py mpm.py test", f'"{mod}"' if " " in mod else mod]
    who = [f'--owner "{owner}"'] if owner else []
    names = [['--test "{}"'.format(t["name"].replace('"', '\\"')) for t in tests if bool(t.get("save")) == own]
             for own in (True, False)]
    return [" ".join(asked + flag + who + some) for some, flag in zip(names, (["--start-game"], [])) if some]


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
        if args.few and args.changed is None:
            raise ingame.Refused("--few goes with --changed")
        if args.changed is not None:
            choice = touched.for_mod(repo, mod, tests, args.changed)
            all_of_them = len(choice.tests)
            if args.few:
                choice = touched.few(choice, tests)
            names = {*choice.tests, *(t["name"] for t in (pick(tests, args.test or [], args.match or [], mod)
                                                          if args.test or args.match else []))}
            chosen = [t for t in tests if t["name"] in names]
            print(f"Changed since {args.changed}: {all_of_them} of the mod's {len(tests)} tests have to do with it"
                  + (f", and {len(choice.tests)} of them are enough to have each changed thing in one" if args.few else "")
                  + (":" if choice.tests else "."))
            print("\n".join(touched.describe(choice)))
            if not chosen:
                print("Nothing to run.")
                return 0
        else:
            chosen = pick(tests, args.test or [], args.match or [], mod)
        if args.match and args.changed is None:
            print(f"{len(chosen)} of the mod's {len(tests)} tests picked.")
        if args.list:
            print(f"{mod}: {len(chosen)} test(s)")
            for t in chosen:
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
        passed, finished, errors, not_run = 0, False, [], []
        trouble = "The game crashed or froze"
        only_busy, given_up = True, False       # every test so far was stopped by a busy game; no restart any more
        scripts = papyrus_log.script_names(repo)
        try:
            # the test files are put back first, even when a test fails or the run is stopped
            with testfiles.guarded(testfiles.journals_dir(cfg), files, f"mpm test {mod}") as guard, ingame.keep_running(db):
                for t in chosen:
                    if own_game.fresh_due() and not db.gone:
                        errors += ingame.new_log_errors(log, since, scripts, cfg.own_plugins)
                        since = ingame.log_size(log)
                        try:
                            if own_game.fresh():
                                since = min(since, 0)       # it began a new log
                                ingame.started_again(db)
                        except game.Failed as e:
                            print(f"{str(e)[0].upper()}{str(e)[1:]}")
                            db.gone, trouble = str(e), "The fresh game didn't come"     # tried again below
                    if db.gone and own_game.started and not given_up:
                        errors += ingame.new_log_errors(log, since, scripts, cfg.own_plugins)
                        since = ingame.log_size(log)
                        if own_game.restart(trouble):
                            since = min(since, 0)       # it began a new log
                            ingame.started_again(db)
                            trouble = "The game crashed or froze"
                        else:
                            given_up = True
                    if ingame.why_not_run(db, t):
                        not_run.append(t)
                    print(f"Test '{t['name']}'")
                    own_game.tests += 1
                    ok = ingame.run_test(db, t, os.path.join(out, ingame.folder_name(t["name"])), shots, record, doctor)
                    passed += ok
                    only_busy = only_busy and not ok and bool(db.busy)
                ingame.switches_at_the_end(db)
            errors += ingame.new_log_errors(log, since, scripts, cfg.own_plugins)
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
            silent = papyrus_log.why_silent(os.path.join(m.instance_dir, "profiles", mo2sync.PROFILE)) if m else ""
            print("Papyrus log: " + (f"{silent}, so there may be errors from our scripts that nobody sees "
                                     "(turn it on with py mpm.py papyrus-log on, then restart the game)." if silent
                                     else "no errors from our mods during the tests."))
        failed = len(chosen) - passed
        print("The game wasn't saved: what the tests changed is only in this game session.")
        if os.path.isdir(out):
            print(f"Screenshots and results: {out}")
            for page in sheets.after_a_run(out):
                print(f"  its pictures on one page: {page}")
        still_there = not own_game.started
        own_game.stop()
        if not_run:
            print(f"{len(not_run)} test(s) weren't run, as the game " + ("stopped" if db.gone else "was left busy")
                  + " before them. To run them"
                  + (" (py mpm.py game stop --kill first, if the game still stands there)" if still_there and db.gone else "")
                  + ":")
            for command in commands_for(args.mod, not_run, args.owner):
                print("  " + command)
        if only_busy and not db.did:    # nothing passed or failed for a reason of its own, and no step got through
            print(f"Busy: {db.busy}")
            return testfiles.exit_code(3, guard)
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
