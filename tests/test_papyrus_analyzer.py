"""Papyrus Analyzer in the kit: mpm script-test, and its findings in mpm lint."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, papyrus, papyrus_analyzer, programs  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

PASSED = "\nrunning 1 tests\ntest ChoiceTests.A ... ok\n\ntest result: ok. 1 passed; 0 failed; 0 filtered out; finished in 0.01s\n"


class Fake:
    """The program: notes how it was run and what was in its folder, and gives the answer set."""
    def __init__(self, answer, compiler=""):
        self.answer, self.compiler, self.cmd, self.files, self.project, self.work = answer, compiler, None, [], "", ""

    def __call__(self, cmd, cwd=None, encoding=None):
        if cmd[1] == "compile":
            return 1, self.compiler
        self.cmd, self.work = cmd[1:], cwd
        self.files = sorted(os.path.relpath(os.path.join(top, n), cwd).replace(os.sep, "/")
                            for top, _, names in os.walk(cwd) for n in names)
        with open(os.path.join(cwd, "papyrus.toml"), encoding="utf-8") as f:
            self.project = f.read()
        return 0, self.answer(cwd) if callable(self.answer) else self.answer


class Case(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        self.mod = os.path.join(self.repo, "main-quest")
        self.script = os.path.join(self.mod, "mod", "Source", "Scripts", "MPM_Choice.psc")
        write(self.script, "Scriptname MPM_Choice extends Quest\n")
        self.flags = os.path.join(self.repo, "game", "Data", "Source", "Scripts", papyrus.FLAGS)
        write(self.flags, "Flag Hidden 0")
        self.compiler = ""
        self.cfg = config.Config(mods_repo=self.repo, game_dir=os.path.join(self.repo, "game"), papyrus_analyzer=sys.executable)

    def add_test(self, name="ChoiceTests.psc"):
        path = os.path.join(self.mod, "source", "script-tests", name)
        write(path, "ScriptName ChoiceTests extends MPM_Choice\n")
        return path

    def mpm(self, answer, *argv):
        self.fake = Fake(answer, self.compiler)
        return run_mpm(argv, self.cfg, mock.patch.object(papyrus_analyzer, "run_program", self.fake))


class ScriptTest(Case):
    def test_all_passed(self):
        self.add_test()
        code, said = self.mpm(PASSED, "script-test", "main-quest")
        self.assertEqual((code, said), (0, "1 passed, 0 failed.\n"))
        self.assertEqual(self.fake.files, ["_mpm_scripts/MPM_Choice.psc", "_mpm_tests/ChoiceTests.psc", "papyrus.toml"])
        self.assertIn("/game/Data/Source/Scripts", self.fake.project)
        self.assertFalse(os.path.exists(self.fake.work))        # the scratch folder is gone
        self.assertIn("ChoiceTests.A ... ok", self.mpm(PASSED, "script-test", "main-quest", "--all")[1])
        self.mpm(PASSED, "script-test", "main-quest", "--only", "Choice")
        self.assertEqual(self.fake.cmd, ["test", "Choice"])

    def test_a_mock_that_does_nothing_is_said(self):
        game = os.path.dirname(self.flags)
        write(os.path.join(game, "ObjectReference.psc"), "Scriptname ObjectReference extends Form\n"
              "bool Function IsInLocation(Location akLocation)\n Return GetCurrentLocation() == akLocation\nEndFunction\n"
              "Location Function GetCurrentLocation() native ; where\nFunction Say(Topic a, \\\n Actor b = None) native\n")
        write(os.path.join(game, "Actor.psc"), "Scriptname Actor extends ObjectReference Hidden\n")
        write(self.add_test(), "ScriptName ChoiceTests extends MPM_Choice\n; #[mock(Actor.IsInLocation)]\n"
                               "; #[mock(Actor.GetCurrentLocation)]\n; #[mock(ObjectReference.Say)]\n; #[mock(Nobody.Knows)]\n")
        code, said = self.mpm(PASSED, "script-test", "main-quest")
        self.assertEqual(code, 0, said)
        self.assertIn("ChoiceTests.psc(2): this mock does nothing: Actor.IsInLocation isn't a native function", said)
        self.assertEqual(said.count("WARNING"), 1, said)

    def test_a_failure_names_the_real_script(self):
        mine = self.add_test()

        def answer(work):
            return (f"{os.path.join(work, '_mpm_scripts', 'MPM_Choice.psc')}(97,2): Cannot call clear() on a None object\n"
                    f"{os.path.join(work, '_mpm_tests', 'ChoiceTests.psc')}(12,2): assertion failed\n"
                    "test result: FAILED. 1 passed; 1 failed; 0 filtered out; finished in 0.20s\n")
        code, said = self.mpm(answer, "script-test", "main-quest")
        self.assertEqual(code, 1, said)
        self.assertIn(self.script + "(97,2)", said)
        self.assertIn(mine + "(12,2)", said)
        self.assertIn("1 passed, 1 failed.", said)

    def test_no_test_that_ran_is_not_a_pass(self):
        self.add_test()
        none = "running 0 tests\ntest result: ok. 0 passed; 0 failed; 1 filtered out; finished in 0.01s\n"
        code, said = self.mpm(none, "script-test", "main-quest", "--only", "Nope")
        self.assertEqual(code, 1, said)
        self.assertIn('"Nope"', said)
        self.assertEqual(self.mpm("it fell over", "script-test", "main-quest")[0], 1)

    def test_refused_without_tests_or_without_the_program(self):
        code, said = self.mpm(PASSED, "script-test", "main-quest")
        self.assertEqual(code, 2, said)
        self.assertIn("no script tests", said)
        self.add_test()
        self.cfg.papyrus_analyzer = ""
        code, said = self.mpm(PASSED, "script-test", "main-quest")
        self.assertEqual(code, 2, said)
        self.assertIn('set "papyrus_analyzer"', said)

    def test_a_script_that_doesnt_compile_is_named_with_its_line(self):
        mine = self.add_test()
        write(mine, "ScriptName ChoiceTests\nFunction A()\n Nope()\nEndFunction\n")
        said_by_it = ('cannot compile choicetests: Diagnostics([Diagnostic { range: 38..42, severity: Error, message: "cannot find `Nope` '
                      'in this scope", code: "unresolved-name", related: [] }])\ntest result: FAILED. 0 passed; 1 failed; 0 filtered out')
        code, said = self.mpm(said_by_it, "script-test", "main-quest")
        self.assertEqual(code, 1, said)
        self.assertIn(f"{mine}(3): cannot find `Nope` in this scope", said)
        self.assertNotIn("Diagnostic", said)
        # the mod's own script: then no test can say anything
        self.compiler = "C:\\x\\_mpm_scripts\\MPM_Choice.psc(1,5): expected `)`\nNo output generated\n"
        code, said = self.mpm(PASSED, "script-test", "main-quest")
        self.assertEqual(code, 1, said)
        self.assertIn(f"{self.script}(1): expected `)`", said)

    def test_refused_without_the_games_scripts(self):
        self.add_test()
        os.remove(self.flags)
        code, said = self.mpm(PASSED, "script-test", "main-quest")
        self.assertEqual(code, 2, said)
        self.assertIn("Scripts.zip", said)
        self.assertEqual(self.mpm(PASSED, "script-test", "main-quest", "--only=--doc")[0], 2)

    def test_a_test_with_a_scripts_own_name_is_refused(self):
        self.add_test("mpm_choice.psc")
        code, said = self.mpm(PASSED, "script-test", "main-quest")
        self.assertEqual(code, 2, said)
        self.assertIn("same name", said)


class Lint(Case):
    FOUND = ("_mpm_scripts\\MPM_Choice.psc(3,7): warning[unused-local]: `x` is never read\n"
             "_mpm_scripts\\MPM_Choice.psc(5,1): error[index-out-of-bounds]: 9 is outside\n1 error, 1 warning in 1 script\n")

    def setUp(self):
        super().setUp()
        write(os.path.join(self.mod, "source", "spriggit", "Test.esp", "RecordData.yaml"), "a: 1\n")

    def test_its_findings_are_in_the_list(self):
        code, said = self.mpm(self.FOUND, "lint", "main-quest")
        self.assertEqual(code, 1, said)
        self.assertIn("warning: MPM_Choice line 3: `x` is never read [unused-local]", said)
        self.assertIn("problem: MPM_Choice line 5: 9 is outside [index-out-of-bounds]", said)
        self.assertIn("1 problem(s), 1 warning(s)", said)

    def test_scripts_it_didnt_look_at_are_said(self):
        # 0.6.0 says "0 errors" about scripts outside its project: that must never look like a clean result
        code, said = self.mpm("0 errors, 0 warnings in 0 scripts\n", "lint", "main-quest")
        self.assertEqual(code, 0, said)
        self.assertIn("its checks were left out", said)

    def test_a_script_that_doesnt_compile_is_a_problem(self):
        # the program says "0 errors ... in 1 script" about a script with a syntax error
        self.compiler = "C:\\x\\_mpm_scripts\\MPM_Choice.psc(2,12): expected `)`\n"
        code, said = self.mpm("0 errors, 0 warnings in 1 script\n", "lint", "main-quest")
        self.assertEqual(code, 1, said)
        self.assertIn("problem: MPM_Choice line 2: expected `)` [doesn't compile]", said)

    def test_without_the_games_scripts_its_checks_are_left_out_and_said(self):
        os.remove(self.flags)
        code, said = self.mpm(self.FOUND, "lint", "main-quest")
        self.assertEqual(code, 0, said)
        self.assertIn("its checks were left out", said)

    def test_a_folder_of_scripts_is_left_to_the_kits_own_checks(self):
        text = os.path.join(self.mod, "source", "spriggit", "Test.esp")
        self.mpm(self.FOUND, "lint", "--text", text, "--scripts", os.path.dirname(self.script))
        self.assertIsNone(self.fake.cmd)

    def test_lint_works_without_it(self):
        self.cfg.papyrus_analyzer = ""
        code, said = self.mpm(self.FOUND, "lint", "main-quest")
        self.assertEqual(code, 0, said)
        self.assertIsNone(self.fake.cmd)


class Settings(unittest.TestCase):
    def test_every_text_setting_in_the_file_is_read(self):
        """papyrus_analyzer was a known setting, and load() forgot to read it: every command said it wasn't set."""
        names = [n for n in config._known() if n not in config.LISTS | config.DICTS]
        path = os.path.join(tempfile.mkdtemp(prefix="mpm-settings-"), "mpm.local.json")
        write(path, json.dumps({n: f"mine {n}" for n in names}))
        cfg = config.load(path, env={})
        self.assertEqual({n: getattr(cfg, n) for n in names}, {n: f"mine {n}" for n in names})


class RunInAFolder(unittest.TestCase):
    def test_a_program_can_be_run_in_a_folder(self):
        folder = os.path.realpath(tempfile.mkdtemp(prefix="mpm-cwd-"))
        code, said = programs.run_without_window([sys.executable, "-c", "import os; print(os.getcwd())"], cwd=folder)
        self.assertEqual((code, os.path.normcase(os.path.realpath(said.strip()))), (0, os.path.normcase(folder)))


    def test_letters_as_the_program_writes_them(self):
        code, said = programs.run_without_window([sys.executable, "-c", "import sys; sys.stdout.buffer.write('\u0151'.encode())"],
                                                 encoding="utf-8")
        self.assertEqual((code, said), (0, "\u0151"))


if __name__ == "__main__":
    unittest.main()
