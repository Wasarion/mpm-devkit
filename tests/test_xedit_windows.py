"""mpm/xedit_windows.py: starting SSEEdit through MO2 and reaching its windows.

Windows only (it talks to Windows through mpm/win32.py): these tests run on the PC and in GitHub's
Windows runs, and are skipped on Linux. Windows itself is never asked: win32 and Popen are fakes,
so no program is started and no window is touched.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
if os.name == "nt":
    from mpm import win32, xedit_windows  # noqa: E402


class Clock:
    """time.time and time.sleep for the tests: sleeping moves the clock on, at once."""

    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@unittest.skipUnless(os.name == "nt", "Windows only")
class Start(unittest.TestCase):
    def run_start(self, pids_seen, wait=120, through=None):
        """start() with SSEEdit's pids as Windows lists them, one list per look (the last one repeats).
        through: start_through() with this as what asks the open MO2, instead of start()."""
        looks = iter(pids_seen)
        last = []

        def pids_of(exe):
            nonlocal last
            self.assertEqual(exe, "SSEEdit.exe")
            last = next(looks, last)
            if isinstance(last, OSError):
                raise last
            return last
        clock = Clock()
        with mock.patch.object(win32, "pids_of", side_effect=pids_of), \
                mock.patch.object(xedit_windows.subprocess, "Popen") as popen, \
                mock.patch.object(xedit_windows.time, "time", clock.time), \
                mock.patch.object(xedit_windows.time, "sleep", clock.sleep):
            if through:
                found = xedit_windows.start_through(through, wait=wait)
            else:
                found = xedit_windows.start(["ModOrganizer.exe", "run", "SSEEdit"], wait=wait)
        return found, popen, clock

    def test_follows_the_new_sseedit(self):
        # one SSEEdit was open already (pid 7); the new one (pid 42) shows up after two looks
        found, popen, _ = self.run_start([[7], [7], [7], [7, 42]])
        popen.assert_called_once_with(["ModOrganizer.exe", "run", "SSEEdit"])
        self.assertEqual(found.pid, 42)

    def test_a_look_that_fails_while_it_waits_is_tried_again(self):
        found, _, _ = self.run_start([[7], OSError("tasklist failed"), [7, 42]])
        self.assertEqual(found.pid, 42)

    def test_when_no_look_worked_it_doesnt_say_that_none_started(self):
        with self.assertRaisesRegex(OSError, "tasklist failed"):
            self.run_start([[7], OSError("tasklist failed")], wait=3)
        found, _, _ = self.run_start([[7], [7], OSError("tasklist failed")], wait=3)     # one look worked: none there
        self.assertIsNone(found)

    def test_a_look_that_fails_before_the_start_starts_nothing(self):
        with self.assertRaises(OSError):        # which SSEEdit is ours couldn't be told afterwards
            self.run_start([OSError("tasklist failed")])

    def test_an_sseedit_open_before_is_not_ours(self):
        found, _, clock = self.run_start([[7]], wait=10)
        self.assertIsNone(found)
        self.assertGreaterEqual(clock.now, 1010)

    def test_none_when_none_starts_in_time(self):
        found, _, _ = self.run_start([[]], wait=3)
        self.assertIsNone(found)

    # Through the open MO2: MO2 is asked (no program is started from here) and says which process it started.

    def test_through_mo2_follows_the_pid_mo2_gave_when_it_is_an_sseedit(self):
        # two new SSEEdits at the same look (41 and 42): MO2 said which one is ours
        found, popen, _ = self.run_start([[7], [7, 41, 42]], through=lambda: 42)
        self.assertEqual(found.pid, 42)
        popen.assert_not_called()

    def test_through_mo2_a_pid_that_is_no_sseedit_is_not_followed(self):
        # MO2 gave the pid of something else (a launcher, say): then it is the new SSEEdit, as before
        found, _, _ = self.run_start([[7], [7], [7, 42]], through=lambda: 99)
        self.assertEqual(found.pid, 42)

    def test_through_mo2_without_a_pid_follows_the_new_sseedit(self):
        found, _, _ = self.run_start([[], [42]], through=lambda: None)
        self.assertEqual(found.pid, 42)

    def test_through_mo2_an_sseedit_open_before_is_never_ours(self):
        found, _, _ = self.run_start([[7]], wait=5, through=lambda: 7)
        self.assertIsNone(found)


@unittest.skipUnless(os.name == "nt", "Windows only")
class Process(unittest.TestCase):
    def test_messages_is_the_longest_visible_memo(self):
        controls = [win32.Control(1, "TMemo", "", False, True),       # hidden: xEdit's help text
                    win32.Control(2, "TMemo", "", True, True),
                    win32.Control(3, "TButton", "", True, True),
                    win32.Control(4, "TMemo", "", True, True)]
        texts = {1: "the help text, which is the longest of all", 2: "short", 3: "OK", 4: "Background loader: done"}
        with mock.patch.object(win32, "child_controls", return_value=controls) as children, \
                mock.patch.object(win32, "control_text", side_effect=texts.get):
            said = xedit_windows.XEditProcess(42).messages(99)
        children.assert_called_once_with(99)
        self.assertEqual(said, "Background loader: done")

    def test_no_messages_pane(self):
        with mock.patch.object(win32, "child_controls", return_value=[]):
            self.assertEqual(xedit_windows.XEditProcess(42).messages(99), "")

    def test_each_action_goes_to_its_own_process(self):
        process = xedit_windows.XEditProcess(42)
        for call, name, args, expected in (
                (process.alive, "alive", (), (42,)),
                (process.windows, "process_windows", (), (42,)),
                (process.kill, "kill", (), (42,)),
                (process.close, "close", (99,), (99,)),
                (process.click, "click", ("button",), ("button",)),
                (process.screenshot, "screenshot_bmp", (99,), (99,))):
            with self.subTest(name), mock.patch.object(win32, name, return_value="done") as fake:
                result = call(*args)
                fake.assert_called_once_with(*expected)
                if name not in ("close", "click", "kill"):
                    self.assertEqual(result, "done")


if __name__ == "__main__":
    unittest.main()
