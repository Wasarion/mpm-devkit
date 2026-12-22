import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import lock, programs, watch  # noqa: E402
import helpers  # noqa: E402,F401  (one scratch folder for the test run, removed at the end)

GB = 1024 ** 3
HELD = {"state": "held", "owner": "hall session", "runs": "game", "for": "game"}


def pc(game=False, ck=False, xedit=False, hung=()):
    return {"game": game, "ck": ck, "xedit": xedit, "hung": list(hung)}


def a_watch(free=500 * GB):
    return watch.Watch(["somewhere"], usage=lambda drive: types.SimpleNamespace(free=free))


def after(w, minutes, *seen):
    """The alerts after so many minutes, looking every half minute as the windows do."""
    for second in range(0, minutes * 60, 30):
        w.alerts(second, *seen)
    return w.alerts(minutes * 60, *seen)


class Alerts(unittest.TestCase):
    def test_all_well(self):
        self.assertEqual(a_watch().alerts(0, pc(game=True), HELD), [])

    def test_a_program_that_doesnt_answer(self):
        w = a_watch()
        self.assertEqual(after(w, 2, pc(ck=True, hung=["ck"]), None), [])       # loading a plugin: normal
        [alert] = after(w, 4, pc(ck=True, hung=["ck"]), None)
        self.assertEqual(alert, {"level": "warn", "text": "The Creation Kit hasn't answered for 4 min"})
        self.assertEqual(w.alerts(250, pc(ck=True), None), [])
        self.assertEqual(w.alerts(260, pc(ck=True, hung=["ck"]), None), [])     # counted from the start again

    def test_while_nobody_looked_nothing_is_known(self):
        # the page was closed for an hour, or the PC slept: it may have answered all that time
        w = a_watch()
        w.alerts(0, pc(ck=True, hung=["ck"]), None)
        self.assertEqual(w.alerts(3600, pc(ck=True, hung=["ck"]), None), [])

    def test_a_page_in_a_hidden_tab_asks_once_a_minute(self):
        w = a_watch()
        for minute in range(5):
            found = w.alerts(minute * 61, pc(ck=True, hung=["ck"]), None)
        self.assertEqual([a["text"] for a in found], ["The Creation Kit hasn't answered for 4 min"])

    def test_a_lock_held_with_its_program_closed(self):
        w = a_watch()
        self.assertEqual(after(w, 5, pc(), HELD), [])               # it was taken just now, the game comes next
        w = a_watch()
        [alert] = after(w, 11, pc(), HELD)
        self.assertEqual(alert["level"], "warn")
        self.assertEqual(alert["text"], "hall session has had the lock for the game for 11 min with the game closed")
        self.assertEqual(w.alerts(670, pc(), {"state": "free"}), [])

    def test_a_stale_lock_stops_nobody(self):
        w = a_watch()
        after(w, 11, pc(), HELD)
        self.assertEqual(w.alerts(670, pc(), dict(HELD, state="stale")), [])    # the next `lock take` releases it

    def test_another_owner_starts_the_count_again(self):
        w = a_watch()
        after(w, 9, pc(), HELD)
        self.assertEqual(w.alerts(9 * 60 + 30, pc(), dict(HELD, owner="someone else")), [])
        self.assertEqual(w.alerts(10 * 60, pc(), HELD), [])

    def test_a_program_we_cant_see_isnt_closed(self):
        self.assertEqual(after(a_watch(), 11, pc(game=None), HELD), [])

    def test_little_disk_space(self):
        [alert] = a_watch(free=8 * GB).alerts(0, pc(), None)
        self.assertEqual(alert["level"], "warn")
        self.assertIn("8.0 GB left", alert["text"])
        [alert] = a_watch(free=GB).alerts(0, pc(), None)
        self.assertEqual(alert["level"], "bad")

    def test_each_drive_once_and_one_that_isnt_there_is_skipped(self):
        asked = []

        def usage(drive):
            asked.append(drive)
            raise FileNotFoundError(drive)
        w = watch.Watch([os.path.abspath("a"), os.path.abspath("b"), ""], usage=usage)
        self.assertEqual(w.alerts(0, pc(), None), [])
        self.assertEqual(len(asked), 1)


class Programs(unittest.TestCase):
    def test_which_are_open_from_one_list(self):
        with mock.patch.object(lock, "processes", return_value={4: (0, "System"), 8: (4, "skyrimSE.exe")}) as table:
            is_open = programs.open_now()
            self.assertTrue(is_open("SkyrimSE.exe"))
            self.assertFalse(is_open("SSEEdit.exe"))
        table.assert_called_once()

    def test_no_list_means_cant_tell(self):
        with mock.patch.object(lock, "processes", return_value={}):
            with self.assertRaises(OSError):
                programs.open_now()

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_a_real_program_that_answers_isnt_hung(self):
        self.assertFalse(programs.hung("explorer.exe-that-isnt-there"))
        from mpm import win32
        self.assertFalse(win32.hung([os.getpid()]))


if __name__ == "__main__":
    unittest.main()
