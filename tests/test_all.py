"""tests/all.py: the test files on all the processor's cores, and the choice of files for a change."""
import contextlib
import importlib.util
import io
import os
import tempfile
import unittest
from unittest import mock

from helpers import write

spec = importlib.util.spec_from_file_location("all_tests", os.path.join(os.path.dirname(__file__), "all.py"))
all_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(all_tests)


class Choice(unittest.TestCase):
    TEXTS = {"test_lint.py": "from mpm import lint", "test_game.py": "from mpm.commands import test as command",
             "test_cli.py": 'run_mpm(["next-id", "x"])', "test_voice.py": ""}

    def pick(self, *changed):
        return all_tests.for_changes(sorted(self.TEXTS), list(changed), self.TEXTS.get)

    def test_the_files_that_name_what_changed(self):
        self.assertEqual(self.pick("mpm/lint.py"), ["test_lint.py"])
        self.assertEqual(self.pick("mpm/commands/next_id.py"), ["test_cli.py"])      # a command's own name, with a dash
        self.assertEqual(self.pick("mpm/voice.py", "tests/test_game.py"), ["test_game.py", "test_voice.py"])
        self.assertEqual(self.pick("README.md"), [])

    def test_what_everything_uses_means_all(self):
        self.assertEqual(self.pick("tests/helpers.py"), sorted(self.TEXTS))

    def test_words(self):
        self.assertEqual(all_tests.named(["test_live.py", "test_lint.py"], ["LIVE"]), ["test_live.py"])
        self.assertEqual(all_tests.named(["test_live.py"], []), ["test_live.py"])


class Run(unittest.TestCase):
    def all(self, **files):
        root = tempfile.mkdtemp(prefix="mpm-all-")
        for name, body in files.items():
            write(os.path.join(root, "tests", name + ".py"), "import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        " + body)
        said = io.StringIO()
        with mock.patch.object(all_tests, "ROOT", root), mock.patch.object(all_tests, "HERE", os.path.join(root, "tests")), \
                mock.patch.object(all_tests, "TIMES", os.path.join(root, "times.json")), contextlib.redirect_stdout(said):
            return all_tests.main([]), said.getvalue()

    def test_all_passed(self):
        code, said = self.all(test_a="pass", test_b="self.skipTest('x')")
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"Ran 2 tests in \d+ s \(1 skipped\): all passed")

    def test_a_failure_is_shown_and_named(self):
        code, said = self.all(test_a="pass", test_b="self.fail('no lamp')")
        self.assertEqual(code, 1, said)
        self.assertIn("no lamp", said)
        self.assertIn("FAILED: test_b.py", said)

    def test_no_files_is_not_a_pass(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(all_tests.main(["nothing-has-this-name"]), 1)


if __name__ == "__main__":
    unittest.main()
