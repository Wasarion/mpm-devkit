"""tests/all.py: the test files on all the processor's cores, and the choice of files for a change."""
import contextlib
import importlib.util
import io
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import git, write

spec = importlib.util.spec_from_file_location("all_tests", os.path.join(os.path.dirname(__file__), "all.py"))
all_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(all_tests)


class Choice(unittest.TestCase):
    TESTS = {"test_lint.py": "from mpm import lint", "test_game.py": "from mpm.commands import test as command\nclass Fake: pass",
             "test_cli.py": 'run_mpm(["next-id", "x"])', "test_voice.py": "", "test_gate.py": "from test_game import Fake",
             "test_sync.py": "import test_gate", "test_archive.py": "from mpm import bsa\nopen('samples/a.bsa')",
             "test_helpers.py": "from helpers import git"}
    MODULES = {"lint.py": "RULES = 'xedit_rules.json'", "bsa.py": "from . import lz4", "lz4.py": "", "deep.py": "", "lonely.py": "",
               "middle.py": "from .deep import x", "voice.py": "import mpm.middle", "xedit_rules.json": "{}"}

    def pick(self, *changed):
        return all_tests.for_changes(sorted(self.TESTS), list(changed), self.TESTS, self.MODULES)

    def test_the_files_that_name_what_changed(self):
        self.assertEqual(self.pick("mpm/lint.py"), ["test_lint.py"])
        self.assertEqual(self.pick("mpm/commands/next_id.py"), ["test_cli.py"])      # a command's own name, with a dash
        self.assertEqual(self.pick("mpm/voice.py", "tests/test_lint.py"), ["test_lint.py", "test_voice.py"])

    def test_what_no_test_names_by_the_modules_that_use_it(self):
        self.assertEqual(self.pick("mpm/lz4.py"), ["test_archive.py"])
        self.assertEqual(self.pick("mpm/deep.py"), ["test_voice.py"])
        self.assertEqual(self.pick("mpm/xedit_rules.json"), ["test_lint.py"])
        self.assertEqual(self.pick("tests/samples/a.bsa"), ["test_archive.py"])
        self.assertEqual(self.pick("tests/cli.py"), ["test_cli.py"])        # as tests/all.py and its own test

    def test_test_files_that_use_another_one_go_with_it(self):
        self.assertEqual(self.pick("tests/test_game.py"), ["test_game.py", "test_gate.py", "test_sync.py"])

    def test_text_for_people_means_none(self):
        self.assertEqual(self.pick("README.md", "docs/commands.md", ".gitignore", ".github/workflows/tests.yml", "tests/test_gone.py"), [])

    def test_what_everything_uses_and_what_cant_be_tied_mean_all(self):
        for path in ("tests/helpers.py", "mpm.py", "mpm/lonely.py", "setup.cfg"):
            self.assertEqual(self.pick(path), sorted(self.TESTS), path)

    def test_words(self):
        self.assertEqual(all_tests.named(["test_live.py", "test_lint.py"], ["LIVE"]), ["test_live.py"])
        self.assertEqual(all_tests.named(["test_live.py"], []), ["test_live.py"])


class Run(unittest.TestCase):
    def all(self, *argv, **files):
        root = tempfile.mkdtemp(prefix="mpm-all-")
        self.addCleanup(shutil.rmtree, root, True)
        for name, body in files.items():
            write(os.path.join(root, "tests", name + ".py"), "import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        " + body)
        said = io.StringIO()
        with mock.patch.object(all_tests, "ROOT", root), mock.patch.object(all_tests, "HERE", os.path.join(root, "tests")), \
                mock.patch.object(all_tests, "TIMES", os.path.join(root, "times.json")), contextlib.redirect_stdout(said):
            return all_tests.main(list(argv)), said.getvalue()

    def test_all_passed(self):
        code, said = self.all(test_a="pass", test_b="self.skipTest('x')")
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"Ran 2 tests in \d+ s \(1 skipped\): all passed")

    def test_a_failure_is_shown_and_named(self):
        code, said = self.all(test_a="pass", test_b="self.fail('no lamp')")
        self.assertEqual(code, 1, said)
        self.assertIn("no lamp", said)
        self.assertIn("FAILED: test_b.py", said)

    def test_one_that_hangs_is_stopped_and_named(self):
        with mock.patch.object(all_tests, "SECONDS", 2):
            code, said = self.all(test_a="import time; time.sleep(30)")
        self.assertEqual(code, 1, said)
        self.assertIn("more than 2 seconds", said)
        self.assertIn("FAILED: test_a.py", said)

    def test_changed(self):
        with mock.patch.object(all_tests, "changed_files", return_value=["tests/test_b.py"]):
            code, said = self.all("--changed", test_a="self.fail('not this one')", test_b="pass")
        self.assertEqual(code, 0, said)
        self.assertIn("Ran 1 tests", said)
        with mock.patch.object(all_tests, "changed_files", return_value=["README.md"]):
            code, said = self.all("--changed", test_a="self.fail('not this one')")
        self.assertEqual(code, 0, said)
        self.assertIn("No test file has to do with what changed.", said)

    def test_changed_files_has_the_old_name_and_the_new_one(self):
        root = tempfile.mkdtemp(prefix="mpm-all-")
        self.addCleanup(shutil.rmtree, root, True)
        write(os.path.join(root, "mpm", "old.py"), "x = 1\n" * 20)
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "a"], ["update-ref", "refs/remotes/origin/main", "HEAD"],
                     ["mv", "mpm/old.py", "mpm/new.py"], ["commit", "-qm", "b"]):
            git(root, *args)
        write(os.path.join(root, "fresh.py"), "")
        with mock.patch.object(all_tests, "ROOT", root):
            self.assertEqual(all_tests.changed_files(), ["fresh.py", "mpm/new.py", "mpm/old.py"])

    def test_jobs(self):
        self.assertEqual(self.all("--jobs", "1", test_a="pass", test_b="pass")[0], 0)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
            self.all("--jobs", "0", test_a="pass")
        self.assertEqual(e.exception.code, 2)

    def test_no_files_is_not_a_pass(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(all_tests.main(["nothing-has-this-name"]), 1)


if __name__ == "__main__":
    unittest.main()
