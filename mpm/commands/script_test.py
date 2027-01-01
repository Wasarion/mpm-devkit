"""mpm script-test <mod> [--only TEXT] [--all]

Runs the tests of a mod's scripts without the game, in about a second, with Papyrus Analyzer (mpm/papyrus_analyzer.py).
They are Papyrus scripts in <mod>/source/script-tests/: never in a release, and never installed. A test script extends the
script it tests, so it can fill its properties and call its functions:

    ScriptName ChoiceTests extends MPM_MQ_ChoiceScript
    Import PapyrusAnalyzer

    ; #[mock(Quest.IsStageDone)]
    Bool Function OnlyStage100(Quest which, Int stage)
        Return stage == 100
    EndFunction

    ; #[test]
    Function ThePlayerMayChooseAtStage100()
        MPM_MQ_Quest = NewObject("Quest") as Quest
        AssertTrue(MayChoose())
    EndFunction

A test also fails on every error the game would write in the Papyrus log (a call on None). It tests the script's own
thinking only: whether the quest, the aliases and the scenes work together is seen in the game (mpm test).
Exit codes: 0 all passed, 1 a test failed (or none ran), 2 refused.
"""
import os

from .. import mo2sync, papyrus_analyzer

NAME = "script-test"
HELP = "run the tests of a mod's scripts without the game, in about a second"
FOLDER = os.path.join("source", "script-tests")


def has_tests(folder: str) -> bool:
    """Does the mod in this folder have script tests?"""
    tests = os.path.join(folder, FOLDER)
    return os.path.isdir(tests) and any(n.lower().endswith(".psc") for n in os.listdir(tests))


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    p.add_argument("--only", metavar="TEXT", default="", help="only the tests whose script and function name contains this")
    p.add_argument("--all", action="store_true", help="also name each test that passed")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        folder = os.path.join(repo, mod)
        tests = os.path.join(folder, FOLDER)
        if not has_tests(folder):
            raise mo2sync.Refused(f"{mod} has no script tests ({tests}). docs/commands.md shows how to write one.")
        scripts = os.path.join(folder, "mod", "Source", "Scripts")
        passed, failed, said = papyrus_analyzer.test(cfg, scripts, tests, args.only)
        useless = papyrus_analyzer.not_native(cfg, scripts, tests)
    except (mo2sync.Refused, papyrus_analyzer.Refused) as e:
        print(f"Refused: {e}")
        return 2
    except papyrus_analyzer.Failed as e:
        print(e)
        return 1
    if failed or args.all:
        print(said.strip())
    for name, line, what in useless:
        print(f"WARNING: {name}({line}): this mock does nothing: {what} isn't a native function. Look in its script which native "
              "function it calls, and replace that one.")
    print(f"{passed} passed, {failed} failed.")
    if not passed and not failed:
        print("No test ran: " + (f"no test's name contains \"{args.only}\"." if args.only else "put ; #[test] on the line above each test."))
    return 0 if passed and not failed else 1
