"""mpm test keeps the game running while its window is in the background (DevBench's setAlwaysActive),
and puts the setting back as it was afterwards.

Why: when the game's window is not in front, Skyrim pauses. A test run while Wasarion works in another
window then stalls: lines don't end until the conversation is closed, and waits run out.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import test_ingame  # noqa: E402  (the module, so its tests aren't found here again)
from helpers import short_waits_for_a_pretend_game  # noqa: E402


def setUpModule():
    short_waits_for_a_pretend_game()


def game_calls(fake):
    return [b for n, b in fake.calls if n == "game"]


class AlwaysActive(unittest.TestCase):
    recipe, run_cli = test_ingame.Tests.recipe, test_ingame.Tests.run_cli      # test_ingame's set-up

    def setUp(self):
        test_ingame.Tests.setUp(self)
        self.active = False
        self.fake.answers["game"] = self.game

    def game(self, body):
        action = body.get("action")
        if action == "setAlwaysActive":
            self.active = bool(body.get("enabled"))
        if action in ("getAlwaysActive", "setAlwaysActive"):
            return 200, {"alwaysActive": self.active, "windowFocused": False}
        return 400, {"error": f"unknown action {action}"}

    def test_turned_on_for_the_run_and_back_off_after(self):
        seen = []
        wait = self.fake.answers["wait"]
        self.fake.answers["wait"] = lambda body: (seen.append(self.active), wait(body))[1]
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertTrue(seen and all(seen), "the tests ran with the game kept running")
        self.assertFalse(self.active, "put back afterwards")
        self.assertIn("in the background", text)
        sets = [b["enabled"] for b in game_calls(self.fake) if b.get("action") == "setAlwaysActive"]
        self.assertEqual(sets, [True, False])

    def test_left_alone_when_already_on(self):
        self.active = True
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertTrue(self.active)
        self.assertNotIn("setAlwaysActive", [b.get("action") for b in game_calls(self.fake)])

    def test_put_back_when_a_test_fails(self):
        self.fake.answers["wait"] = lambda body: (409, {"error": "hostiles nearby"})
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertFalse(self.active)

    def test_an_older_devbench_without_it_still_runs_the_tests(self):
        self.fake.answers["game"] = lambda body: (400, {"error": "unknown action"})
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertIn("keep the game's window in front", text)


if __name__ == "__main__":
    unittest.main()
