import io
import math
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


class Base(unittest.TestCase):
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
        with mock.patch.object(sys, "stdin", io.StringIO(script)), mock.patch.object(live.time, "sleep"), \
                mock.patch.object(live, "DOOR_SECONDS", 0.1), mock.patch.object(ingame, "WAIT_POLL", 0.01):
            return run_mpm(["live", "-"], cfg, mock.patch.object(mo2sync, "instance_mo2", return_value=self.mo2))

    def commands(self):
        return [b["command"] for n, b in self.fake.calls if n == "console"]


class Live(Base):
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


class World(Base):
    """A pretend world: where the player and the references are, and doors that lead somewhere."""
    BUSY = (504, {"code": 504, "error": "main-thread task did not start within 5000ms"})

    def setUp(self):
        super().setUp()
        self.places = {"0x14": ("Morthal", (0.0, 0.0, 0.0)), "0x1B140": ("Docks", (9000.0, 100.0, 0.0)),
                       "MPM_Door": ("Morthal", (100.0, 0.0, 0.0)), "MPM_FarDoor": ("Docks", (9000.0, 5000.0, 0.0))}
        self.opens = {"MPM_Door": ("Cave", (0.0, 110.0, 0.0))}     # what the E key does at each door
        self.activates, self.busy, self.loading, self.moves = {}, 0, 0, True
        self.locks, self.key, self.keys_held = {}, None, 0          # each door's lock level; its key
        self.fake.answers.update(papyrus=self.papyrus, console=self.console, menu=self.menu, input=self.input,
                                 inspect=lambda body: self.now() or (200, {
                                     "playerLoaded": True, "cell": {"editorId": self.places["0x14"][0]}}))

    def now(self):
        """504 while the game is busy, else None."""
        if self.busy:
            self.busy -= 1
            return self.BUSY

    def menu(self, body):
        if self.loading:
            self.loading -= 1
            return 200, {"openMenus": ["HUD Menu", "Loading Menu"]}
        return 200, {"openMenus": ["HUD Menu"], "messageBoxOpen": False}

    def console(self, body):
        words = body["command"].split()
        if words[0] == "player.moveto" and self.moves:
            ref = next((r for r in self.places if r.lower().removeprefix("0x") == words[1].lower().removeprefix("0x")))
            self.places["0x14"] = self.places[ref]
            self.loading = 2
        if words[0] == "player.setpos":
            cell, at = self.places["0x14"]
            at = list(at)
            at["xyz".index(words[1])] = float(words[2])
            self.places["0x14"] = (cell, tuple(at))
        return self.now() or (200, {"lines": []})

    def through(self, doors):
        cell, at = self.places["0x14"]
        for ref, there in doors.items():
            door_cell, door = self.places[ref]
            if door_cell == cell and math.dist(at, door) < 200:
                self.places["0x14"], self.loading, self.busy = there, 2, 1

    def input(self, body):
        if body.get("key") == "E":
            self.through(self.opens)
        return 200, {}

    def papyrus(self, body):
        on, name = (body.get("self") or {}).get("form"), body["function"]
        if name == "IsInKillMove":
            return 200, {"returned": False}
        if name == "IsLocked":
            return 200, {"returned": bool(self.locks.get(on))}
        if name in ("GetLockLevel", "GetKey", "GetItemCount"):
            return 200, {"returned": {"GetLockLevel": self.locks.get(on), "GetKey": self.key,
                                      "GetItemCount": self.keys_held}[name]}
        if name == "Activate":
            self.through(self.activates)
        busy = self.now()
        if busy:
            return busy
        if name.startswith("GetPosition"):
            return 200, {"returned": self.places[on][1]["XYZ".index(name[-1])]}
        if name == "GetDistance":
            (a, x), (b, y) = self.places[on], self.places[body["args"][0]["form"]]
            return 200, {"returned": math.dist(x, y) if a == b else 3.4e38}
        return 200, {"returned": name == "Is3DLoaded" or 0.0}

    # --- go ---
    def test_go_waits_out_a_busy_moment_and_ends_where_the_reference_is(self):
        self.busy = 2
        code, said = self.live('go("0x1B140"); show(cell())')
        self.assertEqual(code, 0, said)
        self.assertIn("Docks", said)
        self.assertEqual(self.commands().count("player.moveto 0x1B140"), 1)

    def test_go_without_0x(self):
        code, said = self.live('go("1B140"); show(cell())')
        self.assertEqual(code, 0, said)

    def test_go_that_went_nowhere_fails(self):
        self.moves = False
        code, said = self.live('go("0x1B140", wait=0)')
        self.assertEqual(code, 1)
        self.assertIn("didn't arrive at 0x1B140", said)
        self.assertIn("another place", said)

    def test_a_question_to_a_busy_game_is_asked_again(self):
        self.busy = 1
        code, said = self.live('show(pap("ObjectReference", "GetPositionX", on="0x1B140"))')
        self.assertEqual(code, 0, said)
        self.assertIn("9000.0", said)

    # --- door ---
    def test_through_a_door_to_the_new_cell(self):
        code, said = self.live('show(door("MPM_Door"))')
        self.assertEqual(code, 0, said)
        self.assertIn("('Cave', (0.0, 110.0, 0.0))", said)
        self.assertNotIn("player.moveto MPM_Door", self.commands())     # it was near enough

    def test_a_door_far_away_is_gone_to_first(self):
        self.opens = {"MPM_FarDoor": ("Hall", (5.0, 5.0, 0.0))}
        code, said = self.live('show(door("MPM_FarDoor"))')
        self.assertEqual(code, 0, said)
        self.assertIn("Hall", said)
        self.assertIn("player.moveto MPM_FarDoor", self.commands())

    def test_a_door_that_only_takes_an_activation(self):
        self.opens, self.activates = {}, {"MPM_Door": ("Cave", (0.0, 110.0, 0.0))}
        code, said = self.live('show(door("MPM_Door"))')
        self.assertEqual(code, 0, said)
        self.assertIn("Cave", said)

    def test_a_door_that_leads_nowhere_fails(self):
        self.opens = {}
        code, said = self.live('door("MPM_Door")\nshow("on")')
        self.assertEqual(code, 1, said)
        self.assertIn("Stopped in line 1: Failed", said)
        self.assertIn("the player is still in Morthal", said)

    def test_a_door_with_a_lock_to_pick_is_not_tried(self):
        # E would open the Lockpicking Menu, and everything after it waits behind that
        self.locks = {"MPM_Door": 50}
        code, said = self.live('door("MPM_Door")')
        self.assertEqual(code, 1, said)
        self.assertIn("locked (level 50)", said)
        self.assertFalse([b for n, b in self.fake.calls if n == "input"])

    def test_with_its_key_a_locked_door_is_tried(self):
        self.locks, self.key, self.keys_held = {"MPM_Door": 50}, {"formId": "0x7F1", "editorId": "MPM_Key"}, 1
        code, said = self.live('show(door("MPM_Door"))')
        self.assertEqual(code, 0, said)

    def test_a_door_that_needs_a_key_may_be_opened_by_its_script(self):
        # the door of Kagr-Bthar: level 255, and its script opens it for whoever carries the lexicon
        self.locks = {"MPM_Door": 255}
        code, said = self.live('show(door("MPM_Door"))')
        self.assertEqual(code, 0, said)

    def test_a_door_without_0x(self):
        self.places["0x1B1F3"] = ("Morthal", (100.0, 0.0, 0.0))
        self.opens = {"0x1B1F3": ("Cave", (0.0, 110.0, 0.0))}
        code, said = self.live('show(door("1B1F3"))')
        self.assertEqual(code, 0, said)
        self.assertIn("Cave", said)

    # --- listen ---
    def test_a_second_listen_starts_a_new_list(self):
        with mock.patch.object(ingame.Listener, "_run"):
            code, said = self.live('listen(); me = heard.__self__._listener; me.lines.append((1, "Luna: Yes."))\n'
                                   'show(heard()); listen(); show("then", heard())')
        self.assertEqual(code, 0, said)
        self.assertIn("['Luna: Yes.']", said)
        self.assertIn("then []", said)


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
