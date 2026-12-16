"""mpm test's "time" and "where" steps: pass game time to an hour, then check where someone is
(their cell, how far from a reference, sitting or asleep), against a pretend DevBench."""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import ingame  # noqa: E402
from helpers import write  # noqa: E402
from test_ingame import FakeDevBench  # noqa: E402

LUNA, LOGS = "MPM_LunaRef", "MPM_MillLogPileRef"


class FakeTown:
    """The clock and Luna, behind FakeDevBench's game and papyrus tools. Luna sits on the mill's log
    pile from 18:00 and sleeps at home from midnight to 6:00; elsewhere she stands about the mill."""

    def __init__(self, fake: FakeDevBench):
        self.hour = 12.0
        self.jumps = []             # each advanceTime's hours
        self.waits = []             # each wait's hours (the game's own Wait menu)
        self.days_broken = False    # an advanceTime past midnight: the game's day count stops (seen 7 Dec)
        self.refuse_wait = False    # the game won't open the Wait menu (combat, trespassing...)
        self.slider = None          # the Wait menu's hours while it's open, else None
        # Some saves load with the player's keys dead (MPM_C-Glade, 16 Dec): T, W, Tab do nothing, Escape
        # still works. Opening a dialogue, and closing it, wakes them.
        self.keys_dead = False
        self.dialogue = False       # the Dialogue Menu is open
        self.menus_opened = []      # each menu open's name
        self.helper_waits = []      # DevBench's own `wait hours`: it froze the game (15 Dec), the kit mustn't use it
        self.walk_reads = 0         # how many reads before she gets where her schedule says
        fake.answers.update(game=self.game, papyrus=self.papyrus, inspect=self.inspect, wait=self.wait,
                            input=self.input, menu=self.menu)

    def inspect(self, body):
        if body.get("kind") == "scene":
            return 200, {"gameHour": self.hour, "daysPassed": 10.5}
        return 404, {"error": "no such kind in the fake"}

    def game(self, body):
        if body.get("action") == "advanceTime":
            hours = body["hours"]
            self.jumps.append(hours)
            if not 0 <= self.hour + hours < 24:
                self.days_broken = True
            self.hour = (self.hour + hours) % 24
            return 200, {"gameHour": self.hour, "daysPassed": 10.5, "day": 3, "month": 7, "year": 201}
        return 404, {"error": "no such action in the fake"}

    def wait(self, body):
        if "hours" in body:
            self.helper_waits.append(body["hours"])
        return 200, {"completed": True}

    def input(self, body):
        """The game's Wait menu, as keys work in it: T opens it at 1 hour, Right adds an hour (up to 24),
        Enter waits that long and closes it. The game won't open it with enemies near (it only says so
        on screen)."""
        key = str(body.get("key")).lower()
        if body.get("action") != "tap":
            return 400, {"error": "the fake only taps"}
        if self.keys_dead or self.dialogue:
            return 200, {"action": "tap", "key": key}      # taken, and nothing happens
        if self.slider is None:
            if key == "t" and not self.refuse_wait:
                self.slider = 1
        elif key == "right":
            self.slider = min(24, self.slider + 1)
        elif key == "enter":
            self.waits.append(self.slider)
            self.hour = (self.hour + self.slider) % 24
            self.slider = None
        return 200, {"action": "tap", "key": key}

    def menu(self, body):
        if body.get("action") == "close" and body.get("name") == "Sleep/Wait Menu":
            self.slider = None
            return 200, {"queued": True}
        if body.get("action") == "open":
            self.menus_opened.append(body.get("name"))
            if body.get("name") == "Dialogue Menu":
                self.dialogue = True
            return 200, {"queued": True}
        if body.get("action") == "close" and body.get("name") == "Dialogue Menu":
            if self.dialogue:
                self.dialogue = self.keys_dead = False
            return 200, {"queued": True}
        menus = ["HUD Menu"] + (["Sleep/Wait Menu"] if self.slider is not None else []) + \
            (["Dialogue Menu"] if self.dialogue else [])
        return 200, {"messageBoxOpen": False, "openMenus": menus}

    def _settled(self):
        if self.walk_reads:
            self.walk_reads -= 1
            return False
        return True

    def where(self):
        if 0 <= self.hour < 6:
            return "MPM_LunaHouse", 5000.0, 0, 3
        if self.hour >= 18 and self._settled():
            return "MPM_MillExterior", 40.0, 3, 0
        return "MPM_MillExterior", 900.0, 0, 0

    def papyrus(self, body):
        fn = body.get("function")
        if fn == "GetCurrentGameTime":     # lags a frame behind a jump in the game: the kit mustn't use it
            return 200, {"called": True, "returned": 10.0}
        if fn == "GetFormFromFile":
            return 200, {"called": True, "returned": {"formId": "0xFE0A1801"}}
        if body.get("self") != {"form": LUNA}:
            return 404, {"error": "no such reference in the fake"}
        cell, distance, sit, sleep = self.where()
        if fn == "GetParentCell":
            return 200, {"called": True, "returned": {"formId": "0x0A000D62", "formType": "Cell", "editorId": cell, "name": ""}}
        if fn == "GetDistance":
            if body.get("args") != [{"form": LOGS}]:
                return 404, {"error": "no such reference in the fake"}
            return 200, {"called": True, "returned": distance}
        if fn == "GetSitState":
            return 200, {"called": True, "returned": sit}
        if fn == "GetSleepState":
            return 200, {"called": True, "returned": sleep}
        if fn == "GetCurrentPackage":
            return 200, {"called": True, "returned": {"formId": "0x0001CB15", "formType": "79", "editorId": ""}}
        return 404, {"error": f"no {fn} in the fake"}


class Steps(unittest.TestCase):
    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.town = FakeTown(self.fake)
        self.db = ingame.DevBench(self.fake.url)
        patcher = mock.patch.multiple(ingame, MENU_POLL=0.01, WHERE_POLL=0.01, TIME_SETTLE=0.0,
                                      KEY_PAUSE=0.0, WAIT_MENU_OPEN=0.2)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.out = tempfile.mkdtemp(prefix="mpm-out-")

    def run_steps(self, steps, forms=None):
        test = {"name": "t", "steps": steps}
        if forms:
            test["forms"] = forms
        buf = io.StringIO()
        with redirect_stdout(buf):
            ok = ingame.run_test(self.db, test, self.out, self.out)
        return ok, buf.getvalue()

    # --- time ------------------------------------------------------------------------------------
    def passed(self):
        return sum(self.town.waits) + sum(self.town.jumps)

    def test_time_passes_to_the_hour(self):
        ok, text = self.run_steps([{"time": "19:00"}])
        self.assertTrue(ok, text)
        self.assertEqual(self.town.waits, [7])      # the game's own Wait: it keeps the day count right
        self.assertAlmostEqual(self.town.hour, 19)
        self.assertIn("19:00", text)

    def test_time_passes_in_waits_of_twelve_hours_or_less(self):
        self.town.hour = 19.0
        ok, text = self.run_steps([{"time": "18:00"}])     # the next 18:00 is tomorrow: 23 hours on
        self.assertTrue(ok, text)
        self.assertTrue(all(0 < w <= 12 for w in self.town.waits), self.town.waits)
        self.assertEqual(sum(self.town.waits), 23)
        self.assertAlmostEqual(self.town.hour, 18)

    def test_time_waits_whole_hours_as_a_player_does(self):
        # The game's Wait passes whole hours: at 18:37, waiting till 19 o'clock gives 19:37. Nothing else
        # moves the clock (DevBench's advanceTime past midnight stopped the game's day count, 7 Dec).
        for now, when, waits in [(18 + 37 / 60, "19:00", [1]), (23.5, "1:00", [2]), (12.25, "12:00", []),
                                 (0.5, "23:00", [12, 11])]:
            with self.subTest(now=now, when=when):
                self.town.hour, self.town.waits, self.town.jumps = now, [], []
                ok, text = self.run_steps([{"time": when}])
                self.assertTrue(ok, text)
                self.assertEqual(self.town.waits, waits)
                self.assertEqual(self.town.jumps, [])
                self.assertEqual(int(self.town.hour), int(when.split(":")[0]))
    def test_time_never_goes_back(self):
        self.town.hour = 19.0
        ok, text = self.run_steps([{"time": "1:00"}])
        self.assertTrue(ok, text)
        self.assertAlmostEqual(self.passed(), 6)

    def test_time_already_there_passes_none(self):
        self.town.hour = 19.0
        ok, text = self.run_steps([{"time": "19:00"}])
        self.assertTrue(ok, text)
        self.assertEqual(self.town.waits + self.town.jumps, [])

    def test_the_game_wont_wait(self):
        self.town.refuse_wait = True
        ok, text = self.run_steps([{"time": "19:00"}])
        self.assertFalse(ok, text)
        self.assertIn("wouldn't open the Wait menu", text)

    def test_time_wakes_keys_a_save_left_dead(self):
        # MPM_C-Glade (16 Dec): after the load T, W, Tab and E did nothing, Escape still worked, and
        # IsMovementControlsEnabled and the rest said true. Opening the Dialogue Menu and closing it
        # again woke the keys; then T opened the Wait menu as usual.
        self.town.keys_dead = True
        ok, text = self.run_steps([{"time": "19:00"}])
        self.assertTrue(ok, text)
        self.assertEqual(self.town.waits, [7])
        self.assertEqual(self.town.menus_opened, ["Dialogue Menu"])
        self.assertFalse(self.town.dialogue)        # closed again
        self.assertIn("keys", text)                 # the step says it had to wake them

    def test_time_wakes_the_keys_only_when_t_did_nothing(self):
        ok, text = self.run_steps([{"time": "19:00"}])
        self.assertTrue(ok, text)
        self.assertEqual(self.town.menus_opened, [])

    def test_the_game_still_wont_wait_after_waking_the_keys(self):
        # Enemies near: the game says no to T. Waking the keys doesn't get round that: T is pressed
        # again, as a player would, and the Wait menu is never opened by name.
        self.town.refuse_wait = True
        ok, text = self.run_steps([{"time": "19:00"}])
        self.assertFalse(ok, text)
        self.assertIn("wouldn't open the Wait menu", text)
        self.assertNotIn("Sleep/Wait Menu", self.town.menus_opened)
        self.assertFalse(self.town.dialogue)

    def test_time_uses_the_games_wait_menu_not_devbenchs_wait(self):
        # DevBench's own `wait hours` froze the game while a script's game-time update was waiting
        # (C8, 15 Dec); the Wait menu, pressed as a player does, never did.
        ok, text = self.run_steps([{"time": "19:00"}])
        self.assertTrue(ok, text)
        self.assertEqual(self.town.helper_waits, [])
        keys = [body.get("key") for name, body in self.fake.calls if name == "input"]
        self.assertEqual(keys, ["T"] + ["Right"] * 6 + ["Enter"])
        self.assertIsNone(self.town.slider)          # the menu closed again

    # --- where -----------------------------------------------------------------------------------
    def test_luna_sits_at_the_mill_in_the_evening_and_sleeps_after_midnight(self):
        ok, text = self.run_steps([
            {"time": "19:00"},
            {"where": LUNA, "cell": "MPM_MillExterior", "near": LOGS, "within": 100, "sitting": True},
            {"time": "1:00"},
            {"where": LUNA, "cell": "MPM_LunaHouse", "asleep": True},
        ])
        self.assertTrue(ok, text)
        self.assertIn("sitting", text)
        self.assertIn("asleep", text)

    def test_where_waits_for_her_to_get_there(self):
        self.town.hour, self.town.walk_reads = 19.0, 5
        ok, text = self.run_steps([{"where": LUNA, "near": LOGS, "within": 100, "sitting": True, "wait": 5}])
        self.assertTrue(ok, text)

    def test_where_fails_and_says_where_she_is(self):
        self.town.hour = 14.0
        ok, text = self.run_steps([{"where": LUNA, "cell": "MPM_MillExterior", "near": LOGS, "within": 100,
                                    "sitting": True, "wait": 0.05}])
        self.assertFalse(ok, text)
        self.assertIn("MPM_MillExterior", text)
        self.assertIn("900", text)          # how far she is
        self.assertIn("not sitting", text)

    def test_someone_in_another_cell_is_not_any_distance_away(self):
        # the game's GetDistance gives the largest float for a reference in another cell or worldspace
        self.town.hour = 2.0
        self.town.where = lambda: ("MPM_LunaHouse", 3.4028234663852886e38, 0, 3)
        ok, text = self.run_steps([{"where": LUNA, "near": LOGS, "within": 100, "wait": 0.05}])
        self.assertFalse(ok, text)
        self.assertIn("not in the same space as", text)
        self.assertNotIn("340282", text)

    def test_a_failure_names_their_package(self):
        self.town.hour = 14.0
        ok, text = self.run_steps([{"where": LUNA, "sitting": True, "wait": 0.05}])
        self.assertFalse(ok, text)
        self.assertIn("package 0x0001CB15", text)

    def test_the_wrong_cell_fails(self):
        self.town.hour = 2.0
        ok, text = self.run_steps([{"where": LUNA, "cell": "MPM_MillExterior", "wait": 0.05}])
        self.assertFalse(ok, text)
        self.assertIn("MPM_LunaHouse", text)

    def test_awake_and_standing_can_be_checked_too(self):
        self.town.hour = 14.0
        ok, text = self.run_steps([{"where": LUNA, "sitting": False, "asleep": False}])
        self.assertTrue(ok, text)

    def test_forms_fill_in(self):
        self.town.hour = 19.0
        ok, text = self.run_steps([{"where": "{luna}", "near": LOGS, "within": 100}],
                                  forms={"luna": ["Moth Priest - Main Quest.esp", "0xA01"]})
        self.assertFalse(ok, text)      # the fake only knows Luna by her editor ID: the form ID was used
        self.assertIn("0xFE0A1801", text)


class Checks(unittest.TestCase):
    def load(self, steps):
        mod = tempfile.mkdtemp(prefix="mpm-mod-")
        write(os.path.join(mod, "mod.json"), '{"tests": [{"name": "t", "steps": %s}]}' % steps)
        return ingame.load_tests(mod)

    def test_good_steps_load(self):
        tests = self.load('[{"time": "19:00"}, {"where": "MPM_LunaRef", "cell": "X", "near": "Y", "within": 100,'
                          ' "sitting": true, "asleep": false, "wait": 60}]')
        self.assertEqual(len(tests[0]["steps"]), 2)

    def test_bad_steps_are_refused(self):
        for steps, why in [
            ('[{"time": "7pm"}]', "like \"19:00\""),
            ('[{"time": "25:00"}]', "like \"19:00\""),
            ('[{"time": "19:30"}]', "whole hours"),
            ('[{"where": "MPM_LunaRef"}]', "what to check"),
            ('[{"where": "MPM_LunaRef", "near": "Y"}]', "\"within\""),
            ('[{"where": "MPM_LunaRef", "within": 100}]', "\"near\""),
            ('[{"where": "MPM_LunaRef", "sitting": "yes"}]', "true or false"),
            ('[{"where": "MPM_LunaRef", "cell": "X", "wait": -1}]', "\"wait\""),
            ('[{"where": "MPM_LunaRef", "cell": "X", "colour": "red"}]', "colour"),
            ('[{"where": "{luna}", "cell": "X"}]', "{luna}"),
        ]:
            with self.subTest(steps=steps):
                with self.assertRaises(ingame.Refused) as e:
                    self.load(steps)
                self.assertIn(why, str(e.exception))


if __name__ == "__main__":
    unittest.main()
