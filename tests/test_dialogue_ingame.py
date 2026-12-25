"""mpm test's dialogue steps (talk, topic, pick, bye) and the tests made from a mod's dialogue text,
against a pretend DevBench whose dialogue menu behaves like the game's (probed on 5 Dec)."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, dialogue, dialogue_tests, ingame, mo2sync, papyrus_log  # noqa: E402
from helpers import run_mpm, short_waits_for_a_pretend_game, write  # noqa: E402
from test_ingame import FakeDevBench, mo2_instance  # noqa: E402


def setUpModule():
    short_waits_for_a_pretend_game()

PROMPT = "Have you seen any moths tonight?"
TEXT = """# Quest: MPM_DP_Quest

| Speaker | Editor ID | Voice type |
|---|---|---|
| Jonna | 0135ED:Skyrim.esm | FemaleCommoner |

## MPM_DP_JonnaMoths
> Player: Have you seen any moths tonight?

Jonna: Moths? Only the big grey ones that sleep by the lamp.
when: stage 20
then: stage 30
"""


class FakeGame:
    """Jonna, her dialogue menu and MPM_DP_Quest, behind FakeDevBench's papyrus, console, menu and input."""

    def __init__(self, fake: FakeDevBench):
        self.stage, self.running = 0, False
        self.globals = {}
        self.open = False
        self.state = 0              # the menu's eMenuState: 1 = the topic list is shown
        self.selected = 0
        self.vanilla = ["I'd like to rent a room. (10 gold)", "What have you got for sale?", "Heard any rumors lately?"]
        self.ours_at = 2            # where our topic shows in the list (the game's order changes)
        self.picked = []
        self.line_ends = True       # False: the line only ends when the menu closes (seen with the game in the background)
        self.pending_stage = None
        self.busy = 0                # how many times she refuses to talk (still saying goodbye)
        self.deaf_presses = 0        # how many E presses the menu ignores after it opens (seen in the game)
        self.reads_left = 0          # state reads until a said line ends
        self.offered_when = lambda: self.running and self.stage == 20
        self.nothing_to_say = lambda: False
        fake.answers.update(papyrus=self.papyrus, console=self.console, menu=self.menu, input=self.input)

    def entries(self):
        names = list(self.vanilla)
        if self.offered_when():
            names.insert(self.ours_at, PROMPT)
        return names

    def _end_line(self):
        if self.pending_stage is not None:
            self.stage, self.pending_stage = self.pending_stage, None

    def papyrus(self, body):
        fn, args = body.get("function"), body.get("args", [])
        if fn == "GetFormFromFile":
            return 200, {"called": True, "returned": {"formId": "0x0001AA62"}}
        if fn == "Activate":
            if self.nothing_to_say():   # the game opens no dialogue then (Luna, 6 Dec)
                return 200, {"called": True, "returned": True}
            if self.busy:
                self.busy -= 1
                return 200, {"called": True, "returned": False}
            self.open, self.state, self.selected = True, 1, 0
            return 200, {"called": True, "returned": True}
        if fn == "GetStage":
            return 200, {"called": True, "returned": self.stage}
        if fn == "IsRunning":
            return 200, {"called": True, "returned": self.running}
        if body.get("script") == "UI":
            path = args[1].replace("_root.DialogueMenu_mc.", "")
            if not self.open:
                return 200, {"called": True, "returned": 0 if fn == "GetInt" else ""}
            names = self.entries()
            if path == "eMenuState":
                value = self.state
                if self.state == 2 and self.line_ends:
                    self.reads_left -= 1
                    if self.reads_left <= 0:
                        self._end_line()
                        self.state = 1
            elif path == "TopicListHolder.List_mc.entryList.length":
                value = len(names)
            elif path == "TopicListHolder.List_mc.selectedIndex":
                value = self.selected
            elif path.startswith("TopicListHolder.List_mc.entryList.") and path.endswith(".text"):
                i = int(path.split(".")[-2])
                value = names[i] if i < len(names) else ""
            else:
                value = None
            return 200, {"called": True, "returned": value}
        return 404, {"error": f"no {fn} in the fake"}

    def console(self, body):
        words = body["command"].split()
        if words[0] == "resetquest":
            self.stage, self.running, self.globals = 0, False, {}
        elif words[0] == "startquest":
            self.running = True
        elif words[0] == "setstage":
            self.stage = int(words[2])
        elif words[0] == "set":
            self.globals[words[1]] = int(words[3])
        return 200, {"completed": True, "lines": []}

    def menu(self, body):
        if body.get("action") == "list":
            return 200, {"openMenus": ["HUD Menu"] + (["Dialogue Menu"] if self.open else [])}
        if body.get("action") == "close" and body.get("name") == "Dialogue Menu":
            self.open = False
            self._end_line()
        return 200, {"queued": True}

    def input(self, body):
        key = str(body.get("key", "")).lower()
        if self.open and self.state == 1:
            if key == "down":
                self.selected = min(self.selected + 1, len(self.entries()) - 1)
            elif key == "up":
                self.selected = max(self.selected - 1, 0)
            elif key == "e":
                if self.deaf_presses:
                    self.deaf_presses -= 1
                    return 200, {"accepted": True}
                topic = self.entries()[self.selected]
                self.picked.append(topic)
                if topic == PROMPT:
                    self.pending_stage = 30
                self.state, self.reads_left = 2, 2
        return 200, {"accepted": True}


class Steps(unittest.TestCase):
    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.game = FakeGame(self.fake)
        self.db = ingame.DevBench(self.fake.url)
        patcher = mock.patch.multiple(ingame, MENU_POLL=0.01, KEY_PAUSE=0.0, MOVE_PAUSE=0.0, TALK_WAIT=0.5, LINE_WAIT=0.3, PICK_WAIT=0.1, ACTIVATE_WAIT=0.05)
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

    def test_talk_and_read_the_topics(self):
        self.game.running, self.game.stage = True, 20
        ok, text = self.run_steps([{"talk": "{jonna}"}, {"topic": PROMPT, "offered": True}],
                                  forms={"jonna": ["Skyrim.esm", "0x1AA62"]})
        self.assertTrue(ok, text)
        self.assertIn("Activate", [b.get("function") for n, b in self.fake.calls if n == "papyrus"])
        self.assertFalse(self.game.open)        # a conversation left open is closed when the test ends
        self.assertIn("closed the Dialogue Menu", text)
        moved = [b["command"] for n, b in self.fake.calls if n == "console"]
        self.assertIn("player.moveto 0001AA62", moved)     # the console wants the ID without 0x
        self.assertIn(PROMPT, text)

    def standing(self, floor, sees=lambda x, y: True, step="talk"):
        """The pretend game with places: she stands at 1000, 1000, 288; floor(x, y) says how high the floor is,
        sees(x, y) whether the player sees her from there."""
        self.places = {"0x0001AA62": [1000.0, 1000.0, 288.0], "0x14": [0.0, 0.0, 0.0]}
        self.angles = []
        usual, console = self.game.papyrus, self.game.console

        def papyrus(body):
            fn, args, who = body.get("function"), body.get("args", []), (body.get("self") or {}).get("form")
            if fn.startswith("GetPosition"):
                return 200, {"called": True, "returned": self.places[who]["XYZ".index(fn[-1])]}
            if fn == "SetPosition":
                self.places[who] = [args[0], args[1], floor(args[0], args[1])]
                return 200, {"called": True, "returned": None}
            if fn == "HasLOS":
                return 200, {"called": True, "returned": sees(*self.places["0x14"][:2])}
            if fn == "SetAngle":
                self.angles.append(args)
                return 200, {"called": True, "returned": None}
            return usual(body)

        def moveto(body):
            if body["command"].startswith("player.moveto"):
                self.places["0x14"] = list(self.places["0x0001AA62"])
            return console(body)
        self.fake.answers.update(papyrus=papyrus, console=moveto)
        self.game.running, self.game.stage = True, 20
        with mock.patch.multiple(ingame, BESIDE_PAUSE=0.0, LOOK_PAUSE=0.0):
            return self.run_steps([{"talk": "{jonna}"}], forms={"jonna": ["Skyrim.esm", "0x1AA62"]})

    def test_the_player_stands_beside_someone_and_looks_at_them(self):
        ok, text = self.standing(lambda x, y: 288.0)
        self.assertTrue(ok, text)
        x, y, z = self.places["0x14"]
        self.assertEqual((x - 1000, y - 1000, z), (*ingame.BESIDE[0], 288.0))
        self.assertEqual([a[:2] for a in self.angles], [[0.0, 0.0]])
        self.assertAlmostEqual(self.angles[0][2], 322.1, places=1)      # from the south-east: to the north-west

    def test_a_hole_in_the_floor_beside_them_is_not_stood_in(self):
        ok, text = self.standing(lambda x, y: 288.0 if y >= 1000 else 0.0)      # stairs down to the south
        self.assertTrue(ok, text)
        self.assertEqual(self.places["0x14"], [1100.0, 1000.0, 288.0])

    def test_with_no_floor_anywhere_the_player_stands_where_moveto_puts_them(self):
        ok, text = self.standing(lambda x, y: -500.0)
        self.assertTrue(ok, text)
        self.assertEqual(self.places["0x14"], [1000.0, 1000.0, 288.0])
        self.assertEqual(self.angles, [])
        self.assertIn("the player stands inside 0x0001AA62, as no floor beside them", text)

    def test_a_place_behind_a_wall_is_passed_over(self):
        ok, text = self.standing(lambda x, y: 288.0, sees=lambda x, y: x < 1000)
        self.assertTrue(ok, text)
        self.assertEqual(self.places["0x14"], [900.0, 1000.0, 288.0])
        self.assertNotIn("inside", text)

    def test_with_a_floor_but_no_sight_of_them_the_first_floor_is_taken(self):
        ok, text = self.standing(lambda x, y: 288.0 if x > 1000 else 0.0, sees=lambda x, y: False)
        self.assertTrue(ok, text)
        self.assertEqual(self.places["0x14"], [1070.0, 910.0, 288.0])

    def test_a_topic_that_shouldnt_be_offered(self):
        self.game.running, self.game.stage = True, 10
        ok, text = self.run_steps([{"talk": "0x0001AA62"}, {"topic": PROMPT, "offered": False}])
        self.assertTrue(ok, text)
        self.game.stage = 20
        ok, text = self.run_steps([{"talk": "0x0001AA62"}, {"topic": PROMPT, "offered": False}])
        self.assertFalse(ok, text)
        self.assertIn("is offered", text)

    def greeted(self, lines_left):
        """The dialogue has just opened by itself (a force-greet): the first line is still being said and the list
        is empty until the menu's state was read lines_left times."""
        self.game.running, self.game.stage = True, 20
        self.game.open, self.game.state, self.game.reads_left = True, 2, lines_left
        entries = self.game.entries
        self.game.entries = lambda: entries() if self.game.state == 1 else []

    def test_a_topic_is_looked_for_once_the_list_is_shown(self):
        # 25 Dec 2026: Jodanya greeted, the test looked at once and said "offered: nothing"; in the picture
        # taken a moment later both answers were there
        self.greeted(3)
        ok, text = self.run_steps([{"topic": PROMPT, "offered": True}])
        self.assertTrue(ok, text)
        self.greeted(3)
        ok, text = self.run_steps([{"topic": PROMPT, "offered": False}])
        self.assertFalse(ok, text)
        self.assertIn("is offered, and shouldn't be", text)

    def test_a_pick_waits_for_the_list_too(self):
        self.greeted(3)
        ok, text = self.run_steps([{"pick": PROMPT}])
        self.assertTrue(ok, text)
        self.assertEqual(self.game.picked, [PROMPT])

    def test_a_list_that_never_comes_is_no_proof_that_a_topic_isnt_offered(self):
        self.greeted(3)
        self.game.line_ends = False
        with mock.patch.object(ingame, "LINE_WAIT", 0.3):
            ok, text = self.run_steps([{"topic": PROMPT, "offered": False}])
        self.assertFalse(ok, text)
        self.assertIn("didn't show its topics", text)

    def test_a_topic_with_no_dialogue_open_says_so(self):
        ok, text = self.run_steps([{"topic": PROMPT, "offered": True}])
        self.assertFalse(ok, text)
        self.assertIn("isn't offered; no dialogue is open", text)

    def test_pick_finds_the_topic_by_its_text_wherever_it_is(self):
        for at in (0, 2, 3):
            with self.subTest(at=at):
                self.game.running, self.game.stage, self.game.ours_at = True, 20, at
                self.game.picked.clear()
                ok, text = self.run_steps([{"talk": "0x0001AA62"}, {"pick": PROMPT}, {"bye": True}])
                self.assertTrue(ok, text)
                self.assertEqual(self.game.picked, [PROMPT])
                self.assertEqual(self.game.stage, 30)
                self.assertFalse(self.game.open)

    def test_pick_never_presses_e_on_another_topic(self):
        self.game.running, self.game.stage = True, 10       # our topic isn't there
        ok, text = self.run_steps([{"talk": "0x0001AA62"}, {"pick": PROMPT}])
        self.assertFalse(ok, text)
        self.assertEqual(self.game.picked, [])
        self.assertIn("isn't offered", text)
        self.assertIn("What have you got for sale?", text)  # says what was offered instead

    def test_a_line_that_only_ends_when_the_dialogue_closes(self):
        # With the game in the background the line may not end by itself; closing the dialogue ends it.
        self.game.running, self.game.stage, self.game.line_ends = True, 20, False
        ok, text = self.run_steps([{"talk": "0x0001AA62"}, {"pick": PROMPT}, {"bye": True},
                                   {"tool": "papyrus", "args": {"action": "call", "script": "Quest", "function": "GetStage",
                                                                "self": {"form": "MPM_DP_Quest"}},
                                    "expect": {"returned": 30}}])
        self.assertTrue(ok, text)

    def test_a_pick_the_menu_ignored_is_tried_again(self):
        self.game.running, self.game.stage, self.game.deaf_presses = True, 20, 1
        ok, text = self.run_steps([{"talk": "0x0001AA62"}, {"pick": PROMPT}, {"bye": True}])
        self.assertTrue(ok, text)
        self.assertEqual(self.game.picked, [PROMPT])
        self.assertEqual(self.game.stage, 30)
        self.game.stage, self.game.deaf_presses = 20, 99
        ok, text = self.run_steps([{"talk": "0x0001AA62"}, {"pick": PROMPT}])
        self.assertFalse(ok, text)
        self.assertIn("didn't take", text)

    def test_someone_still_saying_goodbye_is_asked_again(self):
        self.game.running, self.game.stage, self.game.busy = True, 20, 2
        ok, text = self.run_steps([{"talk": "0x0001AA62"}, {"topic": PROMPT, "offered": True}])
        self.assertTrue(ok, text)
        activations = [b for n, b in self.fake.calls if n == "papyrus" and b.get("function") == "Activate"]
        self.assertEqual(len(activations), 3)

    def test_a_failed_test_closes_the_dialogue(self):
        self.game.running, self.game.stage = True, 10
        ok, text = self.run_steps([{"talk": "0x0001AA62"}, {"topic": PROMPT, "offered": True}])
        self.assertFalse(ok, text)
        self.assertFalse(self.game.open)

    def test_talk_fails_when_no_dialogue_opens(self):
        self.fake.answers["papyrus"] = lambda body: (200, {"called": True, "returned": False}) \
            if body.get("function") == "Activate" else self.game.papyrus(body)
        ok, text = self.run_steps([{"talk": "0x0001AA62"}])
        self.assertFalse(ok, text)
        self.assertIn("dialogue", text)

    def luna(self):
        """Someone with no vanilla topics: with none of ours offered either, she says nothing at all."""
        self.game.vanilla = []
        self.game.nothing_to_say = lambda: not self.game.offered_when()

    def test_someone_with_nothing_to_say_offers_no_topic(self):
        self.luna()
        self.game.running, self.game.stage = True, 10
        ok, text = self.run_steps([{"talk": "MPM_MQ_LunaRef"}, {"topic": PROMPT, "offered": False}, {"bye": True}])
        self.assertTrue(ok, text)
        self.assertIn("nothing to say", text)

    def test_nothing_to_say_still_fails_a_topic_that_should_be_offered(self):
        self.luna()
        self.game.running, self.game.stage = True, 10
        for steps in ([{"talk": "MPM_MQ_LunaRef"}, {"topic": PROMPT, "offered": True}],
                      [{"talk": "MPM_MQ_LunaRef"}, {"pick": PROMPT}],
                      [{"talk": "MPM_MQ_LunaRef"}]):
            with self.subTest(steps=steps):
                ok, text = self.run_steps(steps)
                self.assertFalse(ok, text)
                self.assertIn("no dialogue opened", text)

    def test_bad_dialogue_steps_are_refused(self):
        for step in ({"topic": PROMPT}, {"topic": PROMPT, "offered": "yes"}, {"pick": ""}, {"talk": 5},
                     {"talk": "x", "pick": "y"}, {"bye": False}):
            with self.subTest(step=step):
                with self.assertRaises(ingame.Refused):
                    ingame._check_step("t", step)


class FromText(unittest.TestCase):
    def dialogues(self, text=TEXT):
        d, problems = dialogue.parse(text, "probe.md")
        self.assertFalse([p for p in problems if p.level == "error"], problems)
        return [d]

    def test_a_test_per_line(self):
        tests, notes = dialogue_tests.make(self.dialogues(), {"Jonna": "01AA62:Skyrim.esm"})
        self.assertEqual(notes, [])
        self.assertEqual(len(tests), 1)
        t = tests[0]
        self.assertIn("MPM_DP_JonnaMoths", t["name"])
        self.assertEqual(t["forms"], {"speaker": ["Skyrim.esm", "0x01AA62"]})
        steps = t["steps"]
        consoles = [s["args"] for s in steps if s.get("tool") == "console"]
        self.assertEqual([c["command"] for c in consoles],
                         ["resetquest MPM_DP_Quest", "startquest MPM_DP_Quest",
                          "resetquest MPM_DP_Quest", "startquest MPM_DP_Quest", "setstage MPM_DP_Quest 20"])
        # each console command is waited for: queued, a startquest overtook the resetquest in the game
        self.assertTrue(all(c["capture"] for c in consoles))
        checks = [(s["args"]["function"], s["expect"]["returned"]) for s in steps if s.get("tool") == "papyrus"]
        self.assertEqual(checks, [("IsRunning", True), ("GetStage", 0),        # the quest checked before talking
                                  ("IsRunning", True), ("GetStage", 20), ("GetStage", 30)])
        kinds = [next(k for k in ("talk", "topic", "pick", "bye") if k in s) for s in steps if "tool" not in s]
        self.assertEqual(kinds, ["talk", "topic", "bye",                         # at stage 0: not offered
                                 "talk", "topic", "pick", "bye"])
        self.assertEqual([s["offered"] for s in steps if "topic" in s], [False, True])
        self.assertEqual(steps[-1]["expect"], {"returned": 30})
        for s in steps:
            ingame._check_step(t["name"], s)

    def test_an_editor_id_reference_is_used_as_it_is(self):
        tests, _ = dialogue_tests.make(self.dialogues(), {"Jonna": "MPM_DP_JonnaRef"})
        self.assertNotIn("forms", tests[0])
        self.assertEqual([s["talk"] for s in tests[0]["steps"] if "talk" in s], ["MPM_DP_JonnaRef"] * 2)

    def test_stages_and_globals_are_chosen_to_make_the_line_true_and_false(self):
        text = TEXT.replace("when: stage 20", "when: stage >= 20, global MPM_DP_Ready = 1").replace(
            "then: stage 30", "then: stage 40") + "\n## MPM_DP_Other\n> Player: Other?\n\nJonna: Yes.\nwhen: stage 30\n"
        tests, _ = dialogue_tests.make(self.dialogues(text), {"Jonna": "MPM_DP_JonnaRef"})
        first = [s["args"]["command"] for s in tests[0]["steps"] if s.get("tool") == "console"]
        self.assertIn("setstage MPM_DP_Quest 20", first)
        self.assertIn("set MPM_DP_Ready to 1", first)
        # not offered at stage 0 (the first stage that makes it false)
        self.assertEqual(first[:2], ["resetquest MPM_DP_Quest", "startquest MPM_DP_Quest"])

    def test_lines_it_cant_make_a_test_for(self):
        text = TEXT.replace("when: stage 20", "when: stage done 10")
        tests, notes = dialogue_tests.make(self.dialogues(text), {"Jonna": "MPM_DP_JonnaRef"})
        self.assertEqual(tests, [])
        self.assertIn("stage done", notes[0])
        tests, notes = dialogue_tests.make(self.dialogues(), {})
        self.assertEqual(tests, [])
        self.assertIn("Jonna", notes[0])
        self.assertIn("mod.json", notes[0])

    def test_a_greeting_gets_a_test(self):
        text = TEXT + "\n## MPM_DP_Hellos (greeting)\n\nJonna: Evening.\n"
        tests, notes = dialogue_tests.make(self.dialogues(text), {"Jonna": "MPM_DP_JonnaRef"})
        self.assertEqual(notes, [])
        self.assertEqual([s for s in tests[1]["steps"] if "greet" in s], [{"greet": "MPM_DP_JonnaRef", "says": "Evening."}])

    def test_a_whisper_gets_no_test_yet_and_says_so(self):
        text = TEXT + "\n## MPM_DP_Whisper (whisper)\n\nJonna: Hush.\nwhen: stage 10\n"
        tests, notes = dialogue_tests.make(self.dialogues(text), {"Jonna": "MPM_DP_JonnaRef"})
        self.assertEqual(len(tests), 1)                       # the topic's line only
        self.assertTrue(any("whisper" in n and "no test" in n for n in notes), notes)

    def test_a_line_after_a_once_line_gets_no_test(self):
        # the quest is reset for each test, and resetquest makes a "once" line sayable again (seen in the
        # game, 6 Dec): the line before it would be said, and its test would always fail
        text = TEXT.replace("then: stage 30\n", "then: stage 30\nflags: once\n\nJonna: I told you.\nwhen: stage 20\n")
        tests, notes = dialogue_tests.make(self.dialogues(text), {"Jonna": "MPM_DP_JonnaRef"})
        self.assertEqual(len(tests), 1)
        self.assertTrue(any("probe.md:15" in n and "once" in n for n in notes), notes)

    def test_a_line_with_no_condition_is_only_picked(self):
        text = TEXT.replace("when: stage 20\n", "")
        tests, _ = dialogue_tests.make(self.dialogues(text), {"Jonna": "MPM_DP_JonnaRef"})
        self.assertEqual([s["offered"] for s in tests[0]["steps"] if "topic" in s], [True])


class Command(unittest.TestCase):
    """mpm test with "dialogue" in mod.json: the tests from the text run with the others."""

    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.game = FakeGame(self.fake)
        patcher = mock.patch.multiple(ingame, MENU_POLL=0.01, KEY_PAUSE=0.0, MOVE_PAUSE=0.0, TALK_WAIT=0.5, LINE_WAIT=0.3, PICK_WAIT=0.1, ACTIVATE_WAIT=0.05)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        mod = os.path.join(self.repo, "dprobe")
        write(os.path.join(mod, "dialogue", "probe.md"), TEXT)
        os.makedirs(os.path.join(mod, "mod"))
        with open(os.path.join(mod, "mod.json"), "w", encoding="utf-8") as f:
            json.dump({"dialogue": {"speakers": {"Jonna": "01AA62:Skyrim.esm"}}}, f)
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")
        self.log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")
        write(self.log, "[12/05/2026 - 08:00:00PM] Papyrus log opened (PC)\n")

    def run_cli(self, *argv):
        cfg = config.Config(builds=self.builds, devbench=self.fake.url, screenshots=self.builds, mods_repo=self.repo)
        return run_mpm(["test", *argv], cfg,
                       mock.patch.object(mo2sync, "instance_mo2", return_value=mo2_instance()),
                       mock.patch.object(papyrus_log, "log_path", return_value=self.log))

    def test_list_shows_the_tests_from_the_text(self):
        code, text = self.run_cli("dprobe", "--list")
        self.assertEqual(code, 0, text)
        self.assertIn("MPM_DP_JonnaMoths", text)

    def test_they_run_and_pass(self):
        code, text = self.run_cli("dprobe")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.game.picked, [PROMPT])
        self.assertTrue(text.strip().splitlines()[-1].startswith("1 passed, 0 failed"), text)

    def test_a_topic_offered_at_the_wrong_stage_fails(self):
        self.game.offered_when = lambda: self.game.running      # offered at every stage: the condition is missing
        code, text = self.run_cli("dprobe")
        self.assertEqual(code, 1, text)
        self.assertIn("is offered", text)


if __name__ == "__main__":
    unittest.main()
