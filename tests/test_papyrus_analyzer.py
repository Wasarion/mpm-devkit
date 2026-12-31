"""Papyrus Analyzer in the kit: mpm script-test, and its findings in mpm lint."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, papyrus_analyzer, programs  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

PASSED = "\nrunning 1 tests\ntest ChoiceTests.A ... ok\n\ntest result: ok. 1 passed; 0 failed; 0 filtered out; finished in 0.01s\n"


class Fake:
    """The program: notes how it was run and what was in its folder, and gives the answer set."""
    def __init__(self, answer):
        self.answer, self.cmd, self.files, self.project, self.work = answer, None, [], "", ""

    def __call__(self, cmd, cwd=None):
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
        self.cfg = config.Config(mods_repo=self.repo, game_dir=os.path.join(self.repo, "game"), papyrus_analyzer=sys.executable)

    def add_test(self, name="ChoiceTests.psc"):
        path = os.path.join(self.mod, "source", "script-tests", name)
        write(path, "ScriptName ChoiceTests extends MPM_Choice\n")
        return path

    def mpm(self, answer, *argv):
        self.fake = Fake(answer)
        return run_mpm(argv, self.cfg, mock.patch.object(papyrus_analyzer, "run_program", self.fake))


class ScriptTest(Case):
    def test_all_passed(self):
        self.add_test()
        code, said = self.mpm(PASSED, "script-test", "main-quest")
        self.assertEqual((code, said), (0, "1 passed, 0 failed.\n"))
        self.assertEqual(self.fake.files, ["papyrus.toml", "scripts/MPM_Choice.psc", "tests/ChoiceTests.psc"])
        self.assertIn("/game/Data/Source/Scripts", self.fake.project)
        self.assertFalse(os.path.exists(self.fake.work))        # the scratch folder is gone
        self.assertIn("ChoiceTests.A ... ok", self.mpm(PASSED, "script-test", "main-quest", "--all")[1])
        self.mpm(PASSED, "script-test", "main-quest", "--only", "Choice")
        self.assertEqual(self.fake.cmd, ["test", "Choice"])

    def test_a_failure_names_the_real_script(self):
        mine = self.add_test()

        def answer(work):
            return (f"{os.path.join(work, 'scripts', 'MPM_Choice.psc')}(97,2): Cannot call clear() on a None object\n"
                    f"{os.path.join(work, 'tests', 'ChoiceTests.psc')}(12,2): assertion failed\n"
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

    def test_a_test_with_a_scripts_own_name_is_refused(self):
        self.add_test("mpm_choice.psc")
        code, said = self.mpm(PASSED, "script-test", "main-quest")
        self.assertEqual(code, 2, said)
        self.assertIn("same name", said)


class Lint(Case):
    FOUND = ("scripts\\MPM_Choice.psc(3,7): warning[unused-local]: `x` is never read\n"
             "scripts\\MPM_Choice.psc(5,1): error[index-out-of-bounds]: 9 is outside\n1 error, 1 warning in 1 script\n")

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


if __name__ == "__main__":
    unittest.main()
