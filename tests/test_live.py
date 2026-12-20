import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, ingame, live, mo2sync  # noqa: E402
from helpers import run_mpm, short_waits_for_a_pretend_game, write  # noqa: E402
from test_ingame import FakeDevBench, mo2_instance  # noqa: E402


def setUpModule():
    short_waits_for_a_pretend_game()


class Live(unittest.TestCase):
    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.mo2 = mo2_instance()
        self.builds = tempfile.mkdtemp()
        self.fake.answers["console"] = lambda body: (200, {"completed": True, "lines": ["said " + body["command"]]})
        self.fake.answers["menu"] = lambda body: (200, {"messageBoxOpen": False, "openMenus": ["HUD Menu"]})
        self.fake.answers["camera"] = lambda body: (200, {})
        self.fake.answers["papyrus"] = lambda body: (200, {"returned": body["function"] != "IsInKillMove"})

    def live(self, script):
        cfg = config.Config(builds=self.builds, devbench=self.fake.url, screenshots=tempfile.mkdtemp())
        with mock.patch.object(sys, "stdin", io.StringIO(script)), mock.patch.object(live.time, "sleep"):
            return run_mpm(["live", "-"], cfg, mock.patch.object(mo2sync, "instance_mo2", return_value=self.mo2))

    def commands(self):
        return [b["command"] for n, b in self.fake.calls if n == "console"]

    def test_a_script_goes_asks_and_shows_in_one_run(self):
        code, said = self.live('go("0x1B140")\nshow("lines", con("getpos x"))\nshow("running", running("MPM_MQ_Quest"))\n')
        self.assertEqual(code, 0, said)
        self.assertIn("player.moveto 0x1B140", self.commands())
        self.assertIn("lines ['said getpos x']", said)
        self.assertIn("running True", said)

    def test_nothing_can_save(self):
        for script in ('con("save x")', 'con("tgm; SaveGame x")', 'tool("game", action="save", name="x")',
                       'tool("console", command="qs")', 'pap("Game", "RequestSave")'):
            self.fake.calls.clear()
            code, said = self.live(script)
            self.assertEqual(code, 2, said)
            self.assertIn("isn't allowed", said)
            self.assertFalse([b for _, b in self.fake.calls if "save" in str(b).lower() or b.get("command") == "qs"], script)

    def test_a_mistake_names_its_line_and_the_camera_is_put_back(self):
        code, said = self.live('fly(1, 2, 3)\nshow("there")\n1 / 0\n')
        self.assertEqual(code, 1)
        self.assertIn("Stopped in line 3: ZeroDivisionError", said)
        self.assertEqual([b.get("on") for n, b in self.fake.calls if n == "camera" and b["action"] == "freecam"], [True, False])

    def test_a_script_that_is_not_python_runs_nothing(self):
        code, said = self.live('con("tgm")\nif so:\n')
        self.assertEqual(code, 2)
        self.assertIn("line 2", said)
        self.assertEqual(self.commands(), [])

    def test_words_are_listed_without_a_game(self):
        code, said = run_mpm(["live", "--words"], config.Config())
        self.assertEqual(code, 0)
        self.assertIn("go(ref: str, wait: float = 60)", said)
        self.assertNotIn("_finish", said)

    def test_the_wrong_mo2_profile_is_refused(self):
        with mock.patch.object(mo2sync.Mo2, "selected_profile", return_value="Step Guide 3.0"):
            self.assertEqual(self.live('con("tgm")')[0], 2)
        self.assertEqual(self.commands(), [])


class Pictures(unittest.TestCase):
    @unittest.skipUnless(live._pillow(), "Pillow isn't installed")
    def test_smaller_and_one_page_of_all(self):
        folder, paths = tempfile.mkdtemp(), []
        for n in range(3):
            path = os.path.join(folder, f"p{n}.png")
            live._pillow().new("RGB", (2560, 1440), (n * 80, 0, 0)).save(path)
            paths.append(live.smaller(path))
            self.assertFalse(os.path.exists(path))
        page = live.contact_sheet(paths, os.path.join(folder, "page.jpg"))
        with live._pillow().open(page) as im:
            self.assertEqual(im.size, (1280, 720))

    def test_without_pillow_the_picture_stays_as_it_is(self):
        path = os.path.join(tempfile.mkdtemp(), "p.png")
        write(path, b"x")
        with mock.patch.object(live, "_pillow", return_value=None):
            self.assertEqual(live.smaller(path), path)
            with self.assertRaises(ingame.Refused):
                live.contact_sheet([path], path + ".jpg")


if __name__ == "__main__":
    unittest.main()
