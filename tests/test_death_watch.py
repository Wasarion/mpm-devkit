"""mpm test notices when the player dies, or the game clock goes backwards, during a test (mpm/ingame.py, Watch).

Why (E3 night, moth-priest-mods PR #93, 18 Dec): Jodanya killed the player, who was trespassing after a coc.
The game then quietly loaded its newest autosave (made by the Wait menu, bSaveOnWait=1), and the test went
on reading the older game: its failure blamed her package, and cost two rounds of guessing. Now the test
stops and fails with a plain message, and never passes or fails on a reading from the reloaded game.
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
from test_ingame import InGame  # noqa: E402  (its pretend DevBench, and run_cli to run mpm test)
from mpm import ingame, testrun  # noqa: E402

PLAYER = "0x14"
NIGHT = {"name": "night", "steps": [
    {"tool": "wait", "args": {"hours": 3}},
    {"tool": "inspect", "args": {"kind": "refs"}, "expect": {"count": ">=1"}},
    {"tool": "menu", "args": {"action": "readBook", "formId": "0x800"}},
]}
DAY = {"name": "day", "steps": [{"tool": "menu", "args": {"action": "readBook", "formId": "0x800"}}]}


class PretendClock:
    """The pretend game's clock (inspect scene's daysPassed) and the player's death (Actor.IsDead on 0x14)."""

    def __init__(self, fake, days=7.12):
        self.days = days
        self.dead = False
        self.refs = 2
        self.fake = fake
        plain_papyrus = fake.answers["papyrus"]

        def inspect(body):
            if body.get("kind") == "state":
                return 200, fake.state
            if body.get("kind") == "scene":
                return 200, {"gameHour": 2.2, "daysPassed": self.days}
            return 200, {"count": self.refs, "refs": []}

        def papyrus(body):
            if body.get("function") == "IsDead" and (body.get("self") or {}).get("form") == PLAYER:
                return 200, {"called": True, "returned": self.dead}
            return plain_papyrus(body)

        fake.answers.update(inspect=inspect, papyrus=papyrus)

    def on_wait(self, what):
        """What the game does while the test's "wait" step runs."""
        def wait(body):
            what()
            return 200, {"completed": True}
        self.fake.answers["wait"] = wait


class DeathWatch(InGame):
    def setUp(self):
        super().setUp()
        self.clock = PretendClock(self.fake)
        self.recipe([NIGHT, DAY])

    def died_and_reloaded(self):
        self.clock.days = 6.88          # the autosave the Wait menu made, hours earlier

    def test_time_going_forward_is_fine(self):
        self.clock.on_wait(lambda: setattr(self.clock, "days", 7.25))
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertIn("2 passed, 0 failed", text)

    def test_the_clock_going_back_fails_the_test_and_says_why(self):
        self.clock.on_wait(self.died_and_reloaded)
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("the game loaded an older autosave (at day 6.88", text)
        self.assertIn("7.12", text)             # where it was before
        self.assertIn("1 passed, 1 failed", text)       # the next test still ran
        # it stopped right after the wait: no step read the reloaded game
        self.assertNotIn("refs", [b.get("kind") for n, b in self.fake.calls if n == "inspect"])

    def test_a_reload_in_the_middle_of_a_long_wait_is_noticed(self):
        # A wait over 25 seconds goes out in pieces. The reloaded game's clock would be past the old time
        # again by the end of it, so the watch looks after each piece.
        days = iter((6.88, 7.0, 7.5))
        self.clock.on_wait(lambda: setattr(self.clock, "days", next(days)))
        self.recipe([{"name": "long", "steps": [{"tool": "wait", "args": {"ms": 75000}}]}])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("older autosave", text)
        self.assertEqual(len([n for n, _ in self.fake.calls if n == "wait"]), 1)

    def test_a_step_that_would_pass_on_the_reloaded_game_still_fails(self):
        # The reload happens during the step that reads (a "where" that waits, in E3): its reading passes,
        # but it was taken from the older game.
        def reads_the_reloaded_game(body):
            self.died_and_reloaded()
            return 200, {"count": 3, "refs": []}
        inspect = self.fake.answers["inspect"]
        self.fake.answers["inspect"] = lambda body: reads_the_reloaded_game(body) if body.get("kind") == "refs" \
            else inspect(body)
        code, text = self.run_cli("moth", "--test", "night")
        self.assertEqual(code, 1, text)
        self.assertIn("older autosave", text)
        self.assertIn("0 passed, 1 failed", text)
        self.assertNotIn("readBook", str([b for n, b in self.fake.calls if n == "menu"]))    # stopped there

    def test_a_step_that_fails_on_the_reloaded_game_is_blamed_on_the_reload(self):
        def reads_the_reloaded_game(body):
            self.died_and_reloaded()
            return 200, {"count": 0, "refs": []}
        inspect = self.fake.answers["inspect"]
        self.fake.answers["inspect"] = lambda body: reads_the_reloaded_game(body) if body.get("kind") == "refs" \
            else inspect(body)
        code, text = self.run_cli("moth", "--test", "night")
        self.assertEqual(code, 1, text)
        failed = [line for line in text.splitlines() if "FAILED" in line]
        self.assertEqual(len(failed), 1, text)
        self.assertIn("older autosave", failed[0])
        self.assertNotIn("count = 0", failed[0])        # not the reading from the older game

    def test_the_player_dying_fails_the_test(self):
        self.clock.on_wait(lambda: setattr(self.clock, "dead", True))
        code, text = self.run_cli("moth", "--test", "night")
        self.assertEqual(code, 1, text)
        self.assertIn("the player died", text)
        self.assertIn("day 7.12", text)

    def test_the_result_is_kept_for_the_studio(self):
        self.clock.on_wait(self.died_and_reloaded)
        self.run_cli("moth", "--test", "night")
        tests = os.path.join(self.builds, "moth", "tests")
        run = os.path.join(tests, os.listdir(tests)[0], testrun.RESULTS)
        with open(run, encoding="utf-8") as f:
            self.assertIn("older autosave", json.dumps(json.load(f)))

    def test_a_test_that_loads_its_save_starts_watching_after_the_load(self):
        # The test save is older than the game the run started in: loading it is no reload by death.
        self.with_save_answers()
        loads = self.fake.answers["game"]

        def game(body):
            if body.get("action") == "load":
                self.clock.days = 3.5
            return loads(body)
        self.fake.answers["game"] = game
        self.recipe([NIGHT, DAY], test_save="Save9_test")
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)

    def test_a_load_step_that_fails_after_the_load_says_its_own_reason(self):
        # The save is older than the game the test ran in: that is the step's own doing, not a death.
        def load(db, name):
            if name == "Save9_test":
                return "loaded"
            self.clock.days = 3.5
            raise ingame.Failed("the controls didn't come back")
        step = {"tool": "game", "args": {"action": "load", "name": "Save9_older"}}
        self.recipe([{"name": "loads", "steps": [step]}], test_save="Save9_test")
        with mock.patch.object(ingame, "load_save", side_effect=load):
            code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("FAILED: the controls didn't come back", text)

        def older(db, name):
            self.clock.days = 7.12 if name == "Save9_test" else 3.5
            return "loaded"
        self.recipe([{"name": "loads", "steps": [dict(step, expect={"queued": True})]},
                     {"name": "loads and goes on", "steps": [step, *DAY["steps"]]}], test_save="Save9_test")
        with mock.patch.object(ingame, "load_save", side_effect=older):
            code, text = self.run_cli("moth")
        self.assertIn("1 passed, 1 failed", text)
        self.assertNotIn("player died", text)

    def test_a_devbench_that_cant_tell_the_day_runs_the_tests_as_before(self):
        inspect = self.fake.answers["inspect"]
        self.fake.answers["inspect"] = lambda body: (200, {"gameHour": 2.0}) if body.get("kind") == "scene" \
            else inspect(body)
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertIn("2 passed, 0 failed", text)


if __name__ == "__main__":
    unittest.main()
