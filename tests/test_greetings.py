"""mpm test's "greet" step (what someone says when the player talks to them), and the greeting tests
made from a mod's dialogue text, against a pretend DevBench whose subtitles behave like the game's."""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import dialogue, dialogue_tests, ingame  # noqa: E402
from test_ingame import FakeDevBench  # noqa: E402

SOLVIG = "MPM_MQ_SolvigRef"
GREETING = "You came. She said you would."


class FakeGreeter:
    """Solvig, behind FakeDevBench's papyrus, console and menu tools. Activating her makes her say
    self.line in the HUD's subtitle; with self.topics a dialogue menu opens too. A silent line shows for
    only self.shown reads (about half a second in the game), then the subtitle is blank again."""

    def __init__(self, fake: FakeDevBench):
        self.line = f"Solvig: {GREETING}"
        self.topics = False         # True: the dialogue menu opens
        self.shown = 1              # reads the line stays up for
        self.delay = 0              # reads before it shows
        self.refuse = 0             # activations she ignores (still saying her farewell)
        self.startled = []          # what she says first instead, one per activation ("Oh.", seen in the game)
        self.open = False
        self.reads_left = self.waiting = 0
        self.activations = 0
        fake.answers.update(papyrus=self.papyrus, console=self.console, menu=self.menu)

    def papyrus(self, body):
        fn, args = body.get("function"), body.get("args", [])
        if fn == "Activate":
            self.activations += 1
            if self.refuse:
                self.refuse -= 1
                return 200, {"called": True, "returned": True}
            self.reads_left, self.waiting = self.shown, self.delay
            self.saying = self.startled.pop(0) if self.startled else self.line
            self.open = self.topics
            return 200, {"called": True, "returned": True}
        if body.get("script") == "UI":
            menu, path = args
            if fn == "GetInt":      # the dialogue menu's state: 1, its topic list shown
                return 200, {"called": True, "returned": 1 if self.open and path == ingame.STATE else 0}
            here = menu == ingame.HUD and path == ingame.HUD_SUBTITLE   # with the dialogue menu open too (Jonna, 7 Dec)
            text = " "
            if here and self.reads_left > 0:
                if self.waiting:
                    self.waiting -= 1
                else:
                    self.reads_left -= 1
                    text = self.saying
            return 200, {"called": True, "returned": text}
        return 404, {"error": f"no {fn} in the fake"}

    def console(self, body):
        return 200, {"completed": True, "lines": []}

    def menu(self, body):
        if body.get("action") == "list":
            return 200, {"openMenus": ["HUD Menu"] + (["Dialogue Menu"] if self.open else [])}
        if body.get("action") == "close":
            self.open = False
        return 200, {"queued": True}


class Steps(unittest.TestCase):
    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.solvig = FakeGreeter(self.fake)
        self.db = ingame.DevBench(self.fake.url)
        patcher = mock.patch.multiple(ingame, MENU_POLL=0.01, MOVE_PAUSE=0.0, GREET_WAIT=0.5, ACTIVATE_WAIT=0.1)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.out = tempfile.mkdtemp(prefix="mpm-out-")

    def run_steps(self, steps):
        buf = io.StringIO()
        with redirect_stdout(buf):
            ok = ingame.run_test(self.db, {"name": "t", "steps": steps}, self.out, self.out)
        return ok, buf.getvalue()

    def test_a_greeting_with_no_dialogue_menu(self):
        # someone with no topics only says the greeting: no dialogue menu opens (Solvig, 7 Dec)
        ok, text = self.run_steps([{"greet": SOLVIG, "says": GREETING}])
        self.assertTrue(ok, text)
        self.assertIn(GREETING, text)
        moved = [b["command"] for n, b in self.fake.calls if n == "console"]
        self.assertIn(f"player.moveto {SOLVIG}", moved)

    def test_a_silent_line_shown_for_a_moment_is_still_heard(self):
        self.solvig.delay = 3
        ok, text = self.run_steps([{"greet": SOLVIG, "says": GREETING}])
        self.assertTrue(ok, text)

    def test_a_startled_word_first_and_then_the_greeting(self):
        # the first activation just after the player was moved next to her gave "Oh." (7 Dec)
        self.solvig.startled = ["Solvig: Oh."]
        ok, text = self.run_steps([{"greet": SOLVIG, "says": GREETING}])
        self.assertTrue(ok, text)
        self.assertEqual(self.solvig.activations, 2)

    def test_a_greeting_in_the_dialogue_menu(self):
        self.solvig.topics = True
        ok, text = self.run_steps([{"greet": SOLVIG, "says": GREETING}, {"bye": True}])
        self.assertTrue(ok, text)
        self.assertFalse(self.solvig.open)

    def test_another_line_fails_and_says_what_was_heard(self):
        self.solvig.line = "Solvig: Mind the marsh."
        ok, text = self.run_steps([{"greet": SOLVIG, "says": GREETING}])
        self.assertFalse(ok, text)
        self.assertIn("Mind the marsh.", text)

    def test_nothing_heard(self):
        self.solvig.shown = 0
        ok, text = self.run_steps([{"greet": SOLVIG, "says": GREETING}])
        self.assertFalse(ok, text)
        self.assertIn("heard nothing", text)
        self.assertGreater(self.solvig.activations, 1)      # asked again while nothing was heard

    def test_someone_still_saying_goodbye_is_asked_again(self):
        self.solvig.refuse = 2
        ok, text = self.run_steps([{"greet": SOLVIG, "says": GREETING}])
        self.assertTrue(ok, text)

    def test_a_line_that_mustnt_be_said(self):
        ok, text = self.run_steps([{"greet": SOLVIG, "says": "Mind the marsh.", "said": False}])
        self.assertTrue(ok, text)
        ok, text = self.run_steps([{"greet": SOLVIG, "says": GREETING, "said": False}])
        self.assertFalse(ok, text)
        self.assertIn("said", text)

    def test_the_text_is_matched_without_case_spaces_or_the_speakers_name(self):
        self.solvig.line = "Solvig:  you came.  She said   you would."
        ok, text = self.run_steps([{"greet": SOLVIG, "says": GREETING}])
        self.assertTrue(ok, text)

    def test_bad_greet_steps_are_refused(self):
        for step in ({"greet": SOLVIG}, {"greet": "", "says": "x"}, {"greet": SOLVIG, "says": ""},
                     {"greet": SOLVIG, "says": "x", "said": "no"}, {"greet": SOLVIG, "says": "x", "colour": 1}):
            with self.subTest(step=step):
                with self.assertRaises(ingame.Refused):
                    ingame._check_step("t", step)


TEXT = """# Quest: MPM_MQ_Quest

| Speaker | Editor ID | Voice type |
|---|---|---|
| Luna | MPM_MQ_Luna | FemaleYoungEager |
| Solvig | MPM_MQ_Solvig | FemaleCommoner |

## MPM_MQ_LunaHellos (greeting)

Luna: Someone's there. You walk like you've come a long way. (head turned toward the sound)
when: stage 30

Solvig: You came. She said you would. She'll be at the mill when the saw stops.
when: stage done 30, stage < 32

## MPM_MQ_LunaBook
> Player: I read a book called What the Lamp Saw.

Luna: Put it in my hands.
when: stage 30
then: stage 40

## MPM_MQ_LunaEyes
> Player: What happened to your eyes?

Luna: The marsh took them.
when: stage >= 40
"""
SPEAKERS = {"Luna": "MPM_MQ_LunaRef", "Solvig": "MPM_MQ_SolvigRef"}


class FromText(unittest.TestCase):
    def make(self, text=TEXT, speakers=SPEAKERS):
        d, problems = dialogue.parse(text, "luna.md")
        self.assertFalse([p for p in problems if p.level == "error"], problems)
        return dialogue_tests.make([d], speakers)

    def greeting_test(self, tests, speaker):
        return next(t for t in tests if t["name"].startswith(f"greeting MPM_MQ_LunaHellos: {speaker}"))

    def test_a_test_per_greeting_line(self):
        tests, notes = self.make()
        self.assertFalse([n for n in notes if "greeting" in n], notes)
        luna = self.greeting_test(tests, "Luna")
        greets = [s for s in luna["steps"] if "greet" in s]
        self.assertEqual([(g["greet"], g["says"], g.get("said", True)) for g in greets],
                         [("MPM_MQ_LunaRef", "Someone's there. You walk like you've come a long way.", False),
                          ("MPM_MQ_LunaRef", "Someone's there. You walk like you've come a long way.", True)])
        consoles = [s["args"]["command"] for s in luna["steps"] if s.get("tool") == "console"]
        self.assertEqual(consoles, ["resetquest MPM_MQ_Quest", "startquest MPM_MQ_Quest",
                                    "resetquest MPM_MQ_Quest", "startquest MPM_MQ_Quest", "setstage MPM_MQ_Quest 30"])
        self.assertEqual(sum(1 for s in luna["steps"] if "bye" in s), 2)    # a dialogue may have opened
        for s in luna["steps"]:
            ingame._check_step(luna["name"], s)

    def test_a_stage_done_is_set_on_the_way(self):
        # Solvig's line needs stage 30 done and the quest below 32: set 30, and be at 30
        tests, notes = self.make()
        solvig = self.greeting_test(tests, "Solvig")
        consoles = [s["args"]["command"] for s in solvig["steps"] if s.get("tool") == "console"]
        self.assertEqual(consoles[-1], "setstage MPM_MQ_Quest 30")
        greets = [s for s in solvig["steps"] if "greet" in s]
        self.assertEqual(greets[-1], {"greet": "MPM_MQ_SolvigRef", "says": "You came. She said you would. She'll be at the mill when the saw stops."})
        self.assertEqual(greets[0].get("said"), False)      # at stage 0, 30 isn't done

    def test_a_stage_done_after_the_stage_it_is_at(self):
        text = TEXT.replace("when: stage done 30, stage < 32", "when: stage done 32, stage >= 40") + \
            "\n## MPM_MQ_Later\n> Player: Later?\n\nLuna: Later.\nwhen: stage 32\n"
        tests, _ = self.make(text)
        consoles = [s["args"]["command"] for s in self.greeting_test(tests, "Solvig")["steps"] if s.get("tool") == "console"]
        self.assertEqual(consoles[-2:], ["setstage MPM_MQ_Quest 32", "setstage MPM_MQ_Quest 40"])

    def test_a_stage_not_done(self):
        text = TEXT.replace("when: stage done 30, stage < 32", "when: stage not done 40")
        tests, _ = self.make(text)
        steps = self.greeting_test(tests, "Solvig")["steps"]
        consoles = [s["args"]["command"] for s in steps if s.get("tool") == "console"]
        self.assertIn("setstage MPM_MQ_Quest 40", consoles)            # where it isn't said
        self.assertNotIn("setstage MPM_MQ_Quest 40", consoles[consoles.index("resetquest MPM_MQ_Quest", 1):])

    def test_topics_get_their_tests_as_before(self):
        tests, _ = self.make()
        self.assertTrue(any(t["name"].startswith("dialogue MPM_MQ_LunaBook") for t in tests))


if __name__ == "__main__":
    unittest.main()
