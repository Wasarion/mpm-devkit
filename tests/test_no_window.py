"""The corner window runs without a console (pyw). Every program it starts for its checks (git,
tasklist) must start without a window too, or a console window flashes up every few seconds.
And none may hang it, or say "not running" when it couldn't tell."""
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import release  # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class NoWindow(unittest.TestCase):
    def test_git_starts_without_a_window(self):
        done = subprocess.CompletedProcess([], 0, b"", b"")
        with mock.patch.object(release.subprocess, "run", return_value=done) as run:
            release.run_git(".", "status")
        self.assertEqual(run.call_args.kwargs.get("creationflags"), NO_WINDOW)

    def test_git_never_locks_the_repo_only_to_look(self):
        # `git status` tidies its index when it can, and a commit made at that moment by someone else fails
        done = subprocess.CompletedProcess([], 0, b"", b"")
        with mock.patch.object(release.subprocess, "run", return_value=done) as run:
            release.run_git(".", "status")
        env = run.call_args.kwargs["env"]
        self.assertEqual(env["GIT_OPTIONAL_LOCKS"], "0")
        self.assertEqual(env.get("PATH"), os.environ.get("PATH"))

    def test_a_git_that_hangs_is_given_up_on(self):
        with mock.patch.object(release.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 1)) as run:
            self.assertIsNone(release.run_git(".", "fetch"))
        self.assertEqual(run.call_args.kwargs["timeout"], release.GIT_SECONDS)

    def test_also_when_it_started_a_program_that_goes_on(self):
        # git's own child keeps git's output open after git was stopped: waiting for its end took as long as the child
        started = time.monotonic()
        with mock.patch.object(release, "GIT_SECONDS", 0.5):
            self.assertIsNone(release.run_git(".", "-c", "alias.wait=!sleep 5", "wait"))
        self.assertLess(time.monotonic() - started, 4)

    def test_gits_answer(self):
        self.assertTrue(release.run_git(".", "--version").startswith(b"git version"))
        self.assertIsNone(release.run_git(".", "no-such-command"))

    @unittest.skipUnless(os.name == "nt", "tasklist is Windows only")
    def test_tasklist_starts_without_a_window(self):
        from mpm import win32
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(win32.subprocess, "run", return_value=done) as run:
            win32.pids_of("SkyrimSE.exe")
        self.assertEqual(run.call_args.kwargs.get("creationflags"), NO_WINDOW)

    @unittest.skipUnless(os.name == "nt", "tasklist is Windows only")
    def test_a_tasklist_that_fails_or_hangs_isnt_not_running(self):
        from mpm import lock, win32
        failed = subprocess.CompletedProcess([], 1, "", "ERROR: The RPC server is unavailable.")
        with mock.patch.object(win32.subprocess, "run", return_value=failed) as run:
            with self.assertRaisesRegex(OSError, "RPC server"):
                win32.pids_of("SkyrimSE.exe")
            self.assertEqual(run.call_args.kwargs.get("timeout"), win32.TASKLIST_SECONDS)
            self.assertTrue(lock.programs_running("game"))      # can't tell: a lock on it isn't stale
        with mock.patch.object(win32.subprocess, "run", side_effect=subprocess.TimeoutExpired("tasklist", 15)):
            with self.assertRaisesRegex(OSError, "15 s"):
                win32.pids_of("SkyrimSE.exe")


if __name__ == "__main__":
    unittest.main()
