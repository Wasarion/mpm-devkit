import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import corner, ready  # noqa: E402
from mpm.commands import corner as corner_command  # noqa: E402


def live(running=(), journal=(), papyrus=None, pc=None):
    return {"kit": "0.1.0", "pc": pc or {"game": False, "mo2": True, "ck": False, "xedit": False,
                                         "papyrus_logging": "off"},
            "running": list(running), "journal": list(journal),
            "papyrus": papyrus or {"written": None, "entries": [], "errors": 0, "warnings": 0}}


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

    def test_not_checked_yet(self):
        v = corner.view(live(), None)
        self.assertIn("checking", v["ready"].lower())


class Placement(unittest.TestCase):
    def test_corners_stay_on_screen(self):
        self.assertEqual(corner.place("bottom-right", 1920, 1080, 340, 300), (1920 - 340 - 16, 1080 - 300 - 64))
        self.assertEqual(corner.place("top-left", 1920, 1080, 340, 300), (16, 16))


class Command(unittest.TestCase):
    def test_isnt_written_in_the_journal(self):
        self.assertFalse(corner_command.RECORDED)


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
        finally:
            w.root.destroy()


if __name__ == "__main__":
    unittest.main()
