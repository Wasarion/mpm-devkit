import argparse
import io
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, corner, ready  # noqa: E402
from mpm.commands import corner as corner_command  # noqa: E402


def live(running=(), journal=(), papyrus=None, pc=None, tests=()):
    return {"kit": "0.1.0", "pc": pc or {"game": False, "mo2": True, "ck": False, "xedit": False,
                                         "papyrus_logging": "off"},
            "running": list(running), "journal": list(journal),
            "papyrus": papyrus or {"written": None, "entries": [], "errors": 0, "warnings": 0},
            "tests": list(tests)}


def test_run(state="done", passed=2, failed=0, tests=None):
    return {"mod": "lamp-book", "run": "20261205-213000", "started": "2026-12-05 21:30:00", "state": state,
            "passed": passed, "failed": failed, "papyrus_errors": [],
            "tests": tests or [{"name": "opens", "state": "passed", "steps": [], "steps_planned": 1}]}


OK = [ready.Check("Tools", "ok", "Game folder found"), ready.Check("Mods", "ok", "book: in sync")]


class View(unittest.TestCase):
    def test_all_well(self):
        v = corner.view(live(journal=[{"what": "release book --check", "exit": 0, "summary": "0 error(s)",
                                       "started": "2026-12-05 10:00:00"}]), OK)
        self.assertEqual(v["status"], "ok")
        self.assertIn("Ready", v["headline"])
        self.assertIn("2 checks ok", v["ready"])
        self.assertEqual(v["problems"], [])
        self.assertIn("release book --check", v["last"])
        self.assertIn("ok", v["last"])

    def test_a_run_going_comes_first(self):
        run = {"what": "xedit check_errors Moth Priest - Duskwing Moth.esp", "seconds": 42,
               "tail": "Module Selection answered\nChecking record 30 of 83\n"}
        v = corner.view(live(running=[run]), OK)
        self.assertEqual(v["status"], "busy")
        self.assertIn("xedit check_errors", v["headline"])
        self.assertIn("42 s", v["headline"])
        self.assertEqual(v["progress"], "Checking record 30 of 83")

    def test_problems_first_worst_first(self):
        checks = OK + [ready.Check("Mods", "warn", "lamp-book: 1 edited in MO2 (pull it)"),
                       ready.Check("Tools", "bad", "Game folder not found")]
        v = corner.view(live(), checks)
        self.assertEqual(v["status"], "bad")
        self.assertEqual([p[0] for p in v["problems"]], ["bad", "warn"])
        self.assertIn("Not ready", v["headline"])

    def test_our_papyrus_errors(self):
        papyrus = {"written": "2026-12-05 10:24:01", "errors": 2, "warnings": 1,
                   "entries": [{"kind": "error", "lines": ["[12/05/2026 - 10:24:01AM] error: Cannot call Cast() on a None object"]}]}
        v = corner.view(live(papyrus=papyrus), OK)
        self.assertEqual(v["status"], "warn")
        self.assertIn("2 error(s)", v["papyrus"])
        self.assertIn("Cannot call Cast()", v["papyrus_last"])

    def test_programs_line(self):
        v = corner.view(live(pc={"game": True, "mo2": True, "ck": False, "xedit": None, "papyrus_logging": "on"}), OK)
        self.assertIn("Game", v["programs_on"])
        self.assertIn("MO2", v["programs_on"])
        self.assertNotIn("CK", v["programs_on"])
        self.assertIn("Papyrus log on", v["programs_on"])

    def test_the_last_test_run(self):
        v = corner.view(live(tests=[test_run()]), OK)
        self.assertEqual(v["tests"], "Tests: lamp-book 2/2 passed (21:30)")
        self.assertEqual(v["tests_status"], "ok")
        self.assertEqual(v["tests_failed"], "")

    def test_a_failed_test_is_named(self):
        tests = [{"name": "opens", "state": "passed", "steps": []},
                 {"name": "moths at night", "state": "failed", "failure": "count = 0, wanted >= 1", "steps": []}]
        v = corner.view(live(tests=[test_run(passed=1, failed=1, tests=tests)]), OK)
        self.assertEqual(v["tests"], "Tests: lamp-book 1/2 passed (21:30)")
        self.assertEqual(v["tests_status"], "bad")
        self.assertEqual(v["tests_failed"], "✗ moths at night: count = 0, wanted >= 1")

    def test_no_tests_run_yet(self):
        v = corner.view(live(), OK)
        self.assertEqual(v["tests"], "")

    def test_a_test_run_going_shows_its_step(self):
        tests = [{"name": "opens", "state": "running", "steps_planned": 3,
                  "steps": [{"text": "talk to {jonna}", "state": "running"}]}]
        run = {"what": "test lamp-book", "seconds": 12, "tail": "Test 'opens'\n"}
        v = corner.view(live(running=[run], tests=[test_run(state="running", tests=tests)]), OK)
        self.assertEqual(v["status"], "busy")
        self.assertEqual(v["progress"], "Test 1/1 'opens' · step 1/3: talk to {jonna}")
        self.assertEqual(v["tests"], "Tests: lamp-book running…")

    def test_not_checked_yet(self):
        v = corner.view(live(), None)
        self.assertIn("checking", v["ready"].lower())


class Placement(unittest.TestCase):
    def test_corners_stay_on_screen(self):
        self.assertEqual(corner.place("bottom-right", 1920, 1080, 340, 300), (1920 - 340 - 16, 1080 - 300 - 64))
        self.assertEqual(corner.place("top-left", 1920, 1080, 340, 300), (16, 16))

    def test_top_left_is_the_default(self):
        self.assertEqual(corner.DEFAULT_WHERE, "top-left")

    def test_where_you_put_it_is_kept(self):
        path = os.path.join(tempfile.mkdtemp(), "corner.json")
        self.assertIsNone(corner.load_position(path))
        corner.save_position(path, 500, 120)
        self.assertEqual(corner.load_position(path), (500, 120))
        with open(path, "w", encoding="utf-8") as f:
            f.write("not json")
        self.assertIsNone(corner.load_position(path))

    def test_a_kept_place_off_the_screen_isnt_used(self):
        # e.g. it was on a second monitor that isn't there now
        self.assertEqual(corner.start_position("top-left", (500, 120), 1920, 1080, 340, 300), (500, 120))
        self.assertEqual(corner.start_position("top-left", (2500, 120), 1920, 1080, 340, 300), (16, 16))
        self.assertEqual(corner.start_position("top-left", None, 1920, 1080, 340, 300), (16, 16))


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class OneWindow(unittest.TestCase):
    def test_only_one_can_be_open(self):
        port = _free_port()
        first = corner.claim(port)
        self.assertIsNotNone(first)
        try:
            self.assertIsNone(corner.claim(port))
            woken = []
            threading.Thread(target=corner.listen, args=(first, lambda: woken.append(1)), daemon=True).start()
            self.assertTrue(corner.poke(port))
            for _ in range(50):
                if woken:
                    break
                time.sleep(0.05)
            self.assertEqual(woken, [1])
        finally:
            corner.release(first)
        self.assertFalse(corner.poke(port))         # nothing open any more


class Command(unittest.TestCase):
    def test_isnt_written_in_the_journal(self):
        self.assertFalse(corner_command.RECORDED)

    def test_a_second_start_brings_the_open_window_forward(self):
        buf = io.StringIO()
        args = argparse.Namespace(where=None)
        with mock.patch.object(corner, "claim", return_value=None), \
                mock.patch.object(corner, "poke", return_value=True) as poke, \
                mock.patch.object(corner, "CornerWindow") as window, redirect_stdout(buf):
            code = corner_command.run(args, config.Config())
        self.assertEqual(code, 0, buf.getvalue())
        self.assertIn("already open", buf.getvalue())
        poke.assert_called_once()
        window.assert_not_called()

    def test_the_corner_setting(self):
        folder = tempfile.mkdtemp()
        local = os.path.join(folder, "mpm.local.json")
        with open(local, "w", encoding="utf-8") as f:
            f.write('{"corner": "bottom-right"}')
        self.assertEqual(config.load(local, env={}).corner, "bottom-right")
        self.assertEqual(config.Config().corner, "")


class Icon(unittest.TestCase):
    def test_the_moth_icons_are_there(self):
        self.assertTrue(corner.ICONS)
        for path in corner.ICONS:
            with open(path, "rb") as f:
                self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n", path)


def _display():
    try:
        import tkinter
        root = tkinter.Tk()
        root.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(_display(), "no screen for a window here (GitHub's test run)")
class Window(unittest.TestCase):
    def test_builds_and_shows_a_view(self):
        w = corner.CornerWindow(source=None, where="bottom-right", start_threads=False)
        try:
            w.show(corner.view(live(), OK))
            w.root.update()
            self.assertIn("Ready", w.headline.cget("text"))
            self.assertTrue(w.root.attributes("-topmost"))
            self.assertEqual(len(w.icons), len(corner.ICONS))     # the moth in the title bar
        finally:
            w.root.destroy()


if __name__ == "__main__":
    unittest.main()
