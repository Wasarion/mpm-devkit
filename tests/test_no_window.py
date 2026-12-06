"""The corner window runs without a console (pyw). Every program it starts for its checks (git,
tasklist) must start without a window too, or a console window flashes up every few seconds."""
import os
import subprocess
import sys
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

    @unittest.skipUnless(os.name == "nt", "tasklist is Windows only")
    def test_tasklist_starts_without_a_window(self):
        from mpm import win32
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(win32.subprocess, "run", return_value=done) as run:
            win32.pids_of("SkyrimSE.exe")
        self.assertEqual(run.call_args.kwargs.get("creationflags"), NO_WINDOW)


if __name__ == "__main__":
    unittest.main()
