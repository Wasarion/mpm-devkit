"""tests/helpers.py: the small tools that the other tests use."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import git, write


@unittest.skipUnless(shutil.which("git"), "git isn't installed")
class Git(unittest.TestCase):
    def test_a_commit_starts_no_tidying_in_the_background(self):
        """git may tidy a repo in the background after a commit. A test that copied the repo just then failed on
        GitHub (1 Jan 2027): a lock file was there when the copying began, and gone a moment later."""
        with tempfile.TemporaryDirectory(prefix="mpm-test-") as folder:
            repo, trace = os.path.join(folder, "repo"), os.path.join(folder, "trace.txt")
            write(os.path.join(repo, "a.txt"), "a")
            git(repo, "init", "-q")
            git(repo, "add", "-A")
            with mock.patch.dict(os.environ, {"GIT_TRACE": trace}):      # git writes down every program it starts
                git(repo, "commit", "-q", "-m", "a")
            with open(trace, encoding="utf-8") as f:
                ran = f.read()
        self.assertIn("commit", ran)
        self.assertNotIn("maintenance run", ran)
        self.assertNotIn("gc --auto", ran)


if __name__ == "__main__":
    unittest.main()
