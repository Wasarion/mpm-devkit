"""A time limit for work that can hang for good: it says where it hung, and ends the program."""
import argparse
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from mpm import journal, watchdog  # noqa: E402


class TimeLimit(unittest.TestCase):
    def hang(self, seconds=5.0, beats=(), **limit):
        """Work that hangs until the watchdog ends it. Returns what was said, and what it was ended with."""
        said, ended = [], threading.Event()
        with mock.patch.object(watchdog, "_end", side_effect=lambda why: (said.append(f"ENDED {why}"), ended.set())), \
                mock.patch.object(watchdog, "LOOK_SECONDS", 0.2):
            with watchdog.time_limit(what="the test", say=said.append, **limit) as watch:
                for wait in beats:
                    time.sleep(wait)
                    watch.beat()
                ended.wait(seconds)
        return said

    def test_it_ends_work_that_takes_too_long_and_says_where_it_was(self):
        said = self.hang(limit=0.1, looks=[lambda: "in line 4", lambda: "", lambda: "windows: Warning"])
        self.assertIn("the test took longer than 0.1 s", said[0])
        self.assertEqual(said[1:3], ["  in line 4", "  windows: Warning"])
        self.assertTrue(said[-1].startswith("ENDED the test took longer"), said)

    def test_a_look_that_hangs_or_fails_never_stops_the_end(self):
        """Reading the windows of a program that hangs can hang too."""
        def fails():
            raise OSError("gone")
        said = self.hang(limit=0.1, looks=[lambda: time.sleep(3), fails, lambda: "still said"])
        self.assertIn("  still said", said)
        self.assertTrue(said[-1].startswith("ENDED"), said)

    def test_it_ends_also_when_nothing_can_be_printed(self):
        """A pipe on our PC can't take an arrow or a Khajiit's name in another alphabet."""
        ended, said = threading.Event(), []

        def say(text):
            said.append(text.encode("cp1252").decode("cp1252"))
        with mock.patch.object(watchdog, "_end", side_effect=lambda why: ended.set()):
            with watchdog.time_limit(0.1, "the test", looks=[lambda: "a \u2192 b"], say=say):
                self.assertTrue(ended.wait(5))
        self.assertIn("  a ? b", said)

    def test_the_end_comes_also_when_the_journal_fails(self):
        with mock.patch.object(watchdog.journal, "close_now", side_effect=OSError("disk full")), \
                mock.patch.object(watchdog.os, "_exit") as gone:
            try:
                watchdog._end("too long")
            except OSError:
                pass
        gone.assert_called_once_with(1)

    def test_no_sign_of_life_for_too_long(self):
        said = self.hang(limit=60, quiet=0.4, beats=(0.1, 0.1))
        self.assertIn("nothing happened for 0.4 s", said[0])

    def test_work_in_time_is_left_alone(self):
        said = []
        with mock.patch.object(watchdog, "_end", side_effect=said.append):
            with watchdog.time_limit(0.2, "the test", say=said.append):
                pass
            with watchdog.time_limit(0, "no limit", say=said.append):
                time.sleep(0.3)
            with self.assertRaises(KeyError), watchdog.time_limit(0.2, "the test", say=said.append):
                raise KeyError("the work's own error comes through")
            time.sleep(0.3)
        self.assertEqual(said, [])

    def test_for_real_the_program_ends_and_its_run_is_in_the_journal(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        code = ("import sys, time, argparse; sys.path.insert(0, sys.argv[1]);"
                "from mpm import journal, watchdog\n"
                "def run():\n"
                "    with watchdog.time_limit(0.3, 'the script', looks=[lambda: 'in line 7']):\n"
                "        time.sleep(60)\n"
                "journal.recorded(sys.argv[2], 'ck', argparse.Namespace(command='ck'), run)\n")
        began = time.monotonic()
        done = subprocess.run([sys.executable, "-B", "-c", code, ROOT, folder], capture_output=True, text=True, timeout=50)
        self.assertLess(time.monotonic() - began, 40)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("in line 7", done.stdout)
        [entry] = journal.read(folder)
        self.assertEqual((entry["exit"], entry["command"]), (1, "ck"))
        self.assertIn("the script took longer", entry["summary"])
        self.assertEqual([n for n in os.listdir(os.path.join(folder, "runs")) if n.endswith(".running")], [])
        with open(os.path.join(folder, entry["output"]), encoding="utf-8") as f:
            self.assertIn("in line 7", f.read())


class Journal(unittest.TestCase):
    def test_a_run_closed_early_is_written_once(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        journal.recorded(folder, "ck", argparse.Namespace(command="ck"), lambda: journal.close_now(1, "hung") or 0)
        self.assertEqual([(e["exit"], e["summary"]) for e in journal.read(folder)], [(1, "hung")])
        journal.close_now(1, "no run is going on")     # does nothing


if __name__ == "__main__":
    unittest.main()
