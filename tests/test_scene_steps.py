"""mpm test's steps that wait for the game: "stage" (a quest stage gets done), "scene" (a scene plays,
ends, its actions are done), "listen" and "heard" (what was said, also while the player walked up) and
"activate" (talk to someone the way that works: Papyrus Activate). Against a pretend DevBench whose
quest, scene and subtitles move on as time passes, like the dusk scene of 8 Dec (B5)."""
import io
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import ingame  # noqa: E402
from helpers import write  # noqa: E402
from test_ingame import FakeDevBench  # noqa: E402

QUEST, SCENE, LUNA = "MPM_MQ_Quest", "MPM_MQ_DuskScene", "MPM_MQ_LunaRef"


class FakeDusk:
    """The quest, the dusk scene and the HUD's subtitle, on a clock that starts when the test does.
    self.timeline: (seconds, what happens) - "say:<text>", "blank", "scene", "action:<n>", "end",
    "stage:<n>". Activating Luna adds "Luna: Mother wrote down what I said." a moment later."""

    def __init__(self, fake: FakeDevBench):
        self.t0 = time.monotonic()
        self.timeline = []
        self.done = set()
        self.playing = False
        self.actions = set()
        self.subtitle = ""
        self.activated = []
        self.lock = threading.Lock()
        fake.answers.update(papyrus=self.papyrus, console=self.console, menu=self.menu)

    def _tick(self):
        now = time.monotonic() - self.t0
        with self.lock:
            while self.timeline and self.timeline[0][0] <= now:
                _, what = self.timeline.pop(0)
                kind, _, value = what.partition(":")
                if kind == "say":
                    self.subtitle = value
                elif kind == "blank":
                    self.subtitle = ""
                elif kind == "scene":
                    self.playing = True
                elif kind == "action":
                    self.actions.add(int(value))
                elif kind == "end":
                    self.playing = False
                elif kind == "stage":
                    self.done.add(int(value))

    def at(self, seconds, *events):
        now = time.monotonic() - self.t0
        with self.lock:
            for e in events:
                self.timeline.append((now + seconds, e))
            self.timeline.sort(key=lambda x: x[0])

    def papyrus(self, body):
        self._tick()
        fn, args, me = body.get("function"), body.get("args", []), (body.get("self") or {}).get("form")
        if fn == "GetStageDone" and me == QUEST:
            return 200, {"called": True, "returned": args[0] in self.done}
        if fn == "GetStage" and me == QUEST:
            return 200, {"called": True, "returned": max(self.done, default=0)}
        if fn == "IsPlaying" and me == SCENE:
            return 200, {"called": True, "returned": self.playing}
        if fn == "IsActionComplete" and me == SCENE:
            return 200, {"called": True, "returned": args[0] in self.actions}
        if fn == "GetFormFromFile":
            return 200, {"called": True, "returned": {"formId": "0xFE012040"}}
        if fn == "Activate":
            self.activated.append(me)
            self.at(0.05, "say:Luna: Mother wrote down what I said.")
            self.at(0.15, "blank")
            return 200, {"called": True, "returned": True}
        if body.get("script") == "UI" and fn == "GetString":
            return 200, {"called": True, "returned": self.subtitle or " "}
        if body.get("script") == "UI" and fn == "GetInt":
            return 200, {"called": True, "returned": 0}
        return 404, {"error": f"no {fn} on {me} in the fake"}

    def console(self, body):
        self._tick()
        return 200, {"completed": True, "lines": []}

    def menu(self, body):
        return 200, {"openMenus": ["HUD Menu"]}


class Steps(unittest.TestCase):
    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.dusk = FakeDusk(self.fake)
        self.db = ingame.DevBench(self.fake.url)
        patcher = mock.patch.multiple(ingame, MENU_POLL=0.01, MOVE_PAUSE=0.0, WAIT_POLL=0.02, LISTEN_POLL=0.01)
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

    # --- stage ---------------------------------------------------------------------------------------
    def test_a_stage_that_gets_done_while_it_waits(self):
        self.dusk.at(0.2, "stage:35")
        ok, text = self.run_steps([{"stage": QUEST, "done": 35, "wait": 3}])
        self.assertTrue(ok, text)
        self.assertIn("35", text)

    def test_a_stage_that_never_gets_done_says_the_stage_it_is_at(self):
        self.dusk.done = {30, 32}
        ok, text = self.run_steps([{"stage": QUEST, "done": 35, "wait": 0.2}])
        self.assertFalse(ok, text)
        self.assertIn("isn't done", text)
        self.assertIn("at stage 32", text)

    def test_a_stage_that_must_stay_undone(self):
        self.dusk.at(0.1, "stage:38")
        ok, text = self.run_steps([{"stage": QUEST, "done": 38, "is": False, "wait": 0.3}])
        self.assertFalse(ok, text)
        self.assertIn("is done, and shouldn't be", text)
        ok, text = self.run_steps([{"stage": QUEST, "done": 39, "is": False, "wait": 0.1}])
        self.assertTrue(ok, text)

    # --- scene ---------------------------------------------------------------------------------------
    def test_a_scene_that_plays_and_ends_with_its_actions_done(self):
        self.dusk.at(0.1, "scene", "say:Velenne: Reader.")
        self.dusk.at(0.3, "action:1", "action:2", "say:Luna: She's gone.")
        self.dusk.at(0.5, "action:3", "end", "stage:35")
        ok, text = self.run_steps([
            {"scene": SCENE, "plays": True, "wait": 2},
            {"scene": SCENE, "plays": False, "actions": [1, 2, 3], "wait": 3},
            {"stage": QUEST, "done": 35}])
        self.assertTrue(ok, text)

    def test_a_stalled_scene_says_which_actions_are_done_and_what_was_said(self):
        # B5 on 8 Dec: Velenne spoke, then nothing - Luna was sitting and never said her lines
        self.dusk.playing = True
        self.dusk.at(0.05, "action:1", "say:Velenne: Reader.")
        ok, text = self.run_steps([{"scene": SCENE, "plays": False, "actions": [1, 2, 3], "wait": 0.4}])
        self.assertFalse(ok, text)
        self.assertIn("still playing", text)
        self.assertIn("actions done: 1", text)
        self.assertIn("not done: 2, 3", text)
        self.assertIn("Velenne: Reader.", text)

    def test_a_scene_that_never_starts(self):
        ok, text = self.run_steps([{"scene": SCENE, "plays": True, "wait": 0.2}])
        self.assertFalse(ok, text)
        self.assertIn("didn't start", text)

    # --- listen and heard ------------------------------------------------------------------------------
    def test_a_line_said_while_the_player_walked_up_is_heard(self):
        # B6 on 8 Dec: Luna said her line on the way, before any greet step listened
        ok, text = self.run_steps([
            {"listen": True},
            {"tool": "console", "args": {"command": f"player.moveto {LUNA}"}},
            {"activate": LUNA, "go": False},
            {"tool": "console", "args": {"command": "tdetect"}},
            {"heard": "Mother wrote down what I said", "wait": 1}])
        self.assertTrue(ok, text)
        self.assertTrue(os.path.isfile(os.path.join(self.out, "heard.txt")))
        with open(os.path.join(self.out, "heard.txt"), encoding="utf-8") as f:
            self.assertIn("Luna: Mother wrote down what I said.", f.read())

    def test_heard_waits_for_a_line_still_to_come(self):
        self.dusk.at(0.3, "say:Solvig: I wrote it down.")
        ok, text = self.run_steps([{"listen": True}, {"heard": "i wrote it down", "wait": 2}])
        self.assertTrue(ok, text)

    def test_a_line_not_heard_lists_what_was(self):
        self.dusk.at(0.05, "say:Solvig: Good afternoon.")
        ok, text = self.run_steps([{"listen": True}, {"heard": "Eat. Whatever she told you", "wait": 0.3}])
        self.assertFalse(ok, text)
        self.assertIn("Good afternoon.", text)

    def test_a_line_that_mustnt_be_heard(self):
        self.dusk.at(0.05, "say:Luna: Yes?")
        ok, text = self.run_steps([{"listen": True}, {"heard": "Yes?", "said": False, "wait": 0.2}])
        self.assertFalse(ok, text)
        ok, text = self.run_steps([{"listen": True}, {"heard": "Huh?", "said": False, "wait": 0.1}])
        self.assertTrue(ok, text)

    def test_heard_without_listen_is_refused(self):
        with self.assertRaises(ingame.Refused):
            ingame._check_test_steps("t", [{"heard": "Yes?"}])

    def test_the_listener_stops_with_the_test(self):
        before = threading.active_count()
        self.run_steps([{"listen": True}, {"stage": QUEST, "done": 1, "wait": 0.05}])
        time.sleep(0.1)
        self.assertEqual(threading.active_count(), before)

    # --- activate ------------------------------------------------------------------------------------------
    def test_activate_goes_to_them_and_activates_once(self):
        ok, text = self.run_steps([{"activate": "{luna}"}], forms={"luna": ["Moth Priest - Main Quest.esp", "0x40"]})
        self.assertTrue(ok, text)
        moved = [b["command"] for n, b in self.fake.calls if n == "console"]
        self.assertTrue(any(c.startswith("player.moveto ") for c in moved), moved)
        self.assertEqual(len(self.dusk.activated), 1)

    # --- checking the steps ---------------------------------------------------------------------------------
    def test_bad_steps_are_refused(self):
        bad = [
            [{"stage": QUEST}],                                         # no "done"
            [{"stage": QUEST, "done": "35"}],                           # not a number
            [{"stage": QUEST, "done": 35, "wait": -1}],
            [{"stage": QUEST, "done": 35, "soon": True}],               # unknown key
            [{"scene": SCENE}],                                         # neither plays nor actions
            [{"scene": SCENE, "plays": "yes"}],
            [{"scene": SCENE, "actions": [0]}],                         # actions count from 1
            [{"listen": False}],
            [{"activate": ""}],
            [{"listen": True}, {"heard": ""}],
        ]
        for steps in bad:
            with self.subTest(steps=steps), self.assertRaises(ingame.Refused):
                ingame._check_test_steps("t", steps)

    def test_a_mod_json_with_the_new_steps_loads(self):
        folder = tempfile.mkdtemp(prefix="mpm-mod-")
        write(os.path.join(folder, "mod.json"), """{"tests": [{"name": "dusk", "steps": [
            {"listen": true}, {"activate": "MPM_MQ_LunaRef"},
            {"scene": "MPM_MQ_DuskScene", "plays": false, "actions": [1, 2], "wait": 300},
            {"stage": "MPM_MQ_Quest", "done": 35, "wait": 30}, {"heard": "She's gone", "wait": 5}]}]}""")
        tests = ingame.load_tests(folder)
        self.assertEqual(tests[0]["name"], "dusk")


if __name__ == "__main__":
    unittest.main()
