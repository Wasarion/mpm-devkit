"""The tests' scratch folders: one folder per test run, removed when the run ends, so Windows'
temp folder doesn't fill up (about 720 folders were left by every run before, 5 Dec)."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import helpers  # noqa: E402,F401

TESTS = os.path.dirname(os.path.abspath(__file__))


class Scratch(unittest.TestCase):
    def test_one_folder_for_the_whole_run(self):
        run = tempfile.gettempdir()
        self.assertTrue(os.path.basename(run).startswith("mpm-tests-"), run)
        self.assertTrue(tempfile.mkdtemp(prefix="mpm-x-").startswith(run))

    def test_programs_the_tests_start_use_it_too(self):
        for name in ("TMP", "TEMP", "TMPDIR"):
            self.assertEqual(os.environ[name], tempfile.gettempdir())

    def test_it_is_gone_when_the_run_ends(self):
        code = ("import sys, os, tempfile; sys.path.insert(0, sys.argv[1]); import helpers; "
                "d = tempfile.mkdtemp(prefix='mpm-test-'); "
                "open(os.path.join(d, 'a.txt'), 'w').close(); "
                "open(os.path.join(d, 'ro.txt'), 'w').close(); os.chmod(os.path.join(d, 'ro.txt'), 0o444); "
                "print(d)")     # read-only, like git's object files: Windows won't delete those as they are
        # a fresh run: with this run's folder, the child would share it instead of making its own
        temp = os.path.dirname(tempfile.gettempdir())
        env = dict(os.environ, TMP=temp, TEMP=temp, TMPDIR=temp)
        out = subprocess.run([sys.executable, "-c", code, TESTS], capture_output=True, text=True, check=True, env=env)
        made = out.stdout.strip()
        self.assertTrue(os.path.basename(os.path.dirname(made)).startswith("mpm-tests-"), made)
        self.assertFalse(os.path.exists(made), made)
        self.assertFalse(os.path.exists(os.path.dirname(made)), "the run's folder is still there")

    def test_a_program_the_tests_start_shares_the_runs_folder(self):
        code = "import tempfile; print(tempfile.gettempdir())"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertEqual(os.path.normcase(out.stdout.strip()), os.path.normcase(tempfile.gettempdir()))


if __name__ == "__main__":
    unittest.main()
