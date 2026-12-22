"""A test's "forms" that name whoever fills a quest alias (mpm/alias_forms.py): {"alias": "HiredSword1",
"quest": "MPM_MQ_Quest"}. Checked when the tests load (no game), and looked up in the running game, here a
pretend one, each time a step that uses the name is about to run.

The hired swords of the Main Quest are made while the game runs, so their form IDs (FFxxxxxx) differ on
every run: the pretend game's sword is FF000123 until a test changes that. Made-up records only."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import alias_forms, config, gate, ingame, mo2sync, papyrus_log, sqv, testrun  # noqa: E402
from helpers import run_mpm, short_waits_for_a_pretend_game, write  # noqa: E402
from test_ingame import FakeDevBench, mo2_instance  # noqa: E402

QUEST = "MPM_MQ_Quest"
PLUGIN = "Moth Priest - Main Quest.esp"
QUEST_ID = "0xFE000D62"         # the quest's form ID in the pretend game (a light plugin: FExxxxxx)
SWORD, SWORD_2 = "0xFF000123", "0xFF000456"
REPO = os.environ.get("MPM_MODS_REPO", "")
SAMPLES = os.path.join(os.path.dirname(__file__), "sqv_samples")

BY_ALIAS = {"sword": {"alias": "HiredSword1", "quest": QUEST}}
QUEST_TEXT = f"""FormKey: 000D62:{PLUGIN}
EditorID: {QUEST}
Aliases:
- Name: Luna
  Flags: []
- ID: 1
  Name: HiredSword1
  Flags:
  - Optional
- ID: 2
  Name: HiredSword2
  Flags:
  - Optional
- ID: 3
  Name: Camp
  Flags: []
"""


def setUpModule():
    short_waits_for_a_pretend_game()


class FakeGame:
    """A pretend DevBench in this process. It knows two quests and who fills their aliases, and answers the
    calls the steps make: going to someone, talking, where they are, stages, scenes and snapshots."""

    def __init__(self):
        self.calls = []
        self.url = "http://127.0.0.1:9"
        # what sqv writes after each alias's arrow
        self.aliases = {QUEST: {"Luna": "'Luna' (FE046D64)", "HiredSword1": "'Hired Sword' (FF000123)",
                                "HiredSword2": "NONE", "Camp": "'' (FF000999)"},
                        "MQ101": {"Hadvar": "'Hadvar' (0002BF9F)"}}
        self.sqv_lines = None       # set to a list: every sqv answers these lines instead
        self.talking = False
        self.subtitle = ""
        self.stage, self.done = 20, {10, 20}
        self.on_console = {}        # the first word of a console command -> what it does to this game

    def sent(self, name):
        return [options for tool, options in self.calls if tool == name]

    def commands(self):
        return [options.get("command") for options in self.sent("console")]

    def health(self):
        return {"ok": True}

    def _sqv(self, quest):
        if self.sqv_lines is not None:
            return self.sqv_lines
        # the console knows a quest by its editor ID, or its form ID without 0x (never "0xFE000D62")
        quest = QUEST if quest == QUEST_ID[2:] else quest
        if quest not in self.aliases:
            return [f"Quest '{quest}' not found"]
        return ["-- QUEST STATE ---", f"Current stage: {self.stage}", "-- QUEST ALIASES ---"] + \
            [f"REF '{name}' -> {who}" for name, who in self.aliases[quest].items()]

    def _papyrus(self, options):
        function, args = options.get("function"), options.get("args", [])
        if function == "GetFormFromFile":
            return {"formId": QUEST_ID} if args == [0xD62, PLUGIN] else None
        if function == "Activate":
            self.talking, self.subtitle = True, "Hired Sword: Coin first."
            return True
        if options.get("script") == "UI":
            if function == "GetInt":
                return ingame.LIST_SHOWN if args[1] == ingame.STATE else (1 if args[1].endswith(".length") else 0)
            return self.subtitle if args[0] == ingame.HUD else "Who hired you?"
        return {"GetParentCell": {"editorId": "MorthalExterior05"}, "GetDistance": 120.0, "GetSitState": 0,
                "GetSleepState": 0, "GetStageDone": args[:1] in ([stage] for stage in self.done), "GetStage": self.stage,
                "IsPlaying": False, "IsActionComplete": True, "IsRunning": True, "IsCompleted": False,
                "GetFormID": int(QUEST_ID, 16) - 0x100000000}.get(function)

    def tool(self, name, options):
        self.calls.append((name, json.loads(json.dumps(options))))
        if name == "console":
            command = options.get("command", "")
            if command.startswith("sqv "):
                return {"completed": True, "lines": self._sqv(command[4:])}
            words = command.split()
            if words and words[0] in self.on_console:
                self.on_console[words[0]](self)
            return {"completed": True, "lines": []}
        if name == "menu":
            if options.get("action") == "close":
                self.talking = False
            return {"openMenus": ["HUD Menu"] + ([ingame.DIALOGUE] if self.talking else []), "messageBoxOpen": False}
        if name == "papyrus":
            return {"called": True, "returned": self._papyrus(options)}
        if name == "inspect":
            return {"state": {"playerLoaded": True, "pid": 42}}.get(options.get("kind"), {"count": 1})
        raise ingame.Failed(f"{name} answered 404: the pretend game doesn't know {options}")


class GatedGame(ingame.DevBench):
    """The real DevBench class with the safety gate on (as mpm test has it), whose calls go to a FakeGame in
    this process. While `paused`, the game's frame counter stands still: the gate lets only reads through."""

    def __init__(self, game):
        super().__init__(game.url, gate=gate.Gate(wait=0.05, poll=0.01, gap=0.01, say=lambda text: None))
        self.game, self.frame, self.paused = game, 100, False

    def _ask(self, method, path, body=None):
        if path == "/api/health":
            self.frame += 0 if self.paused else 1
            return 200, {"frame": self.frame, "lastLifecycle": "postLoadGame"}
        name = path.rsplit("/", 1)[-1]
        if name == "papyrus" and body.get("function") == "IsInKillMove":       # only the gate asks this
            return 200, {"called": True, "returned": False}
        return 200, self.game.tool(name, body)


def mod_with(tests, quest_text=QUEST_TEXT) -> str:
    """A mod folder with these tests in its mod.json and, with quest_text, the quest's Spriggit text."""
    folder = tempfile.mkdtemp(prefix="mpm-aliasmod-")
    os.makedirs(os.path.join(folder, "mod"))
    write(os.path.join(folder, "mod.json"), json.dumps({"stage_tests": False, "tests": tests}))
    if quest_text:
        write(os.path.join(folder, "source", "spriggit", PLUGIN, "Quests", f"{QUEST} - 000D62_{PLUGIN}.yaml"), quest_text)
    return folder


def load(forms, steps=({"talk": "{sword}"},), quest_text=QUEST_TEXT):
    return ingame.load_tests(mod_with([{"name": "t", "forms": forms, "steps": list(steps)}], quest_text))


class Loading(unittest.TestCase):
    """What is checked when the tests load: no game is asked anything."""

    def refused(self, forms, steps=({"talk": "{sword}"},), quest_text=QUEST_TEXT) -> str:
        with self.assertRaises(mo2sync.Refused) as e:
            load(forms, steps, quest_text)
        return str(e.exception)

    def test_who_fills_an_alias_is_a_form(self):
        tests = load(BY_ALIAS)
        self.assertEqual(tests[0]["forms"], BY_ALIAS)

    def test_next_to_a_form_by_plugin_and_object_id(self):
        load({"quest": [PLUGIN, "0xD62"], "sword": {"alias": "HiredSword1", "quest": "{quest}"}},
             [{"stage": "{quest}", "done": 20}, {"talk": "{sword}"}])

    def test_the_shape_is_checked(self):
        bad = [
            {"alias": "HiredSword1"},                                       # which quest?
            {"quest": QUEST},                                               # which alias?
            {"alias": "HiredSword1", "quest": QUEST, "wait": 5},            # a key it doesn't know
            {"alias": "", "quest": QUEST},
            {"alias": "HiredSword1", "quest": ""},
            {"alias": 1, "quest": QUEST},
            {"alias": "HiredSword1", "quest": ["Skyrim.esm", "0x3372B"]},
            {"alias": "HiredSword1", "quest": "the main quest"},            # not one editor ID or form ID
            {"alias": "{sword}", "quest": QUEST},
        ]
        for form in bad:
            with self.subTest(form=form):
                said = self.refused({"sword": form})
                self.assertIn('{"alias": "HiredSword1", "quest": "MPM_MQ_Quest"}', said)     # the example
                self.assertIn('"sword"', said)

    def test_a_form_that_is_neither_kind_shows_both(self):
        said = self.refused({"sword": "HiredSword1"})
        self.assertIn("[plugin, object ID]", said)
        self.assertIn('"alias"', said)

    def test_the_quest_as_another_form_must_be_one_with_a_fixed_id(self):
        said = self.refused({"sword": {"alias": "HiredSword1", "quest": "{quest}"}})
        self.assertIn("{quest}", said)
        said = self.refused({"camp": {"alias": "Camp", "quest": QUEST},
                             "sword": {"alias": "HiredSword1", "quest": "{camp}"}})
        self.assertIn("{camp}", said)

    def test_an_alias_the_quest_doesnt_have_is_refused_with_a_did_you_mean(self):
        said = self.refused({"sword": {"alias": "HiredSwrod1", "quest": QUEST}})
        self.assertIn("HiredSwrod1", said)
        self.assertIn(QUEST, said)
        self.assertIn('did you mean "HiredSword1"?', said)
        self.assertIn("spriggit save", said)        # the text may be older than the plugin
        said = self.refused({"sword": {"alias": "Courier", "quest": QUEST}})     # nothing near it: the list
        self.assertNotIn("did you mean", said)
        self.assertIn("Luna, HiredSword1, HiredSword2, Camp", said)

    def test_the_alias_is_found_whatever_the_case(self):
        load({"sword": {"alias": "hiredsword1", "quest": QUEST.lower()}})

    def test_the_quest_given_as_another_form_is_checked_too(self):
        forms = {"quest": [PLUGIN, "0xD62"], "sword": {"alias": "HiredSwrod1", "quest": "{quest}"}}
        self.assertIn('did you mean "HiredSword1"?', self.refused(forms))
        forms["quest"] = [PLUGIN, "0xD63"]          # not the quest the text has: not checked
        load(forms)

    def test_a_quest_the_text_doesnt_have_is_accepted_unchecked(self):
        load({"hadvar": {"alias": "Hadvar", "quest": "MQ101"}}, [{"talk": "{hadvar}"}])       # a vanilla quest
        load({"sword": {"alias": "Anyone", "quest": "0x0003372B"}})                           # a quest by its form ID

    def test_a_mod_without_spriggit_text_is_accepted_unchecked(self):
        load({"sword": {"alias": "HiredSwrod1", "quest": QUEST}}, quest_text="")

    def test_a_name_that_isnt_a_form_is_still_refused(self):
        self.assertIn("{sord} isn't one of its \"forms\"", self.refused(BY_ALIAS, [{"talk": "{sord}"}]))

    def test_list_needs_no_game(self):
        folder = mod_with([{"name": "the sword talks", "forms": BY_ALIAS, "steps": [{"talk": "{sword}"}]}])
        cfg = config.Config(mods_repo=os.path.dirname(folder), devbench="http://127.0.0.1:9")
        code, text = run_mpm(["test", os.path.basename(folder), "--list"], cfg)
        self.assertEqual(code, 0, text)
        self.assertIn("the sword talks", text)

    @unittest.skipUnless(REPO and os.path.isdir(REPO), "MPM_MODS_REPO isn't set to a clone of moth-priest-mods")
    def test_the_real_main_quest(self):
        quests = [q for q in alias_forms.quests_in_text(os.path.join(REPO, "main-quest")) if q.aliases]
        self.assertTrue(quests, "the Main Quest's Spriggit text has a quest with aliases")
        refused = []

        def bad(why):
            refused.append(why)
            raise mo2sync.Refused(why)
        quest = quests[0]
        alias_forms.check("t", {"who": {"alias": quest.aliases[0], "quest": quest.editor_id}}, quests, bad)
        with self.assertRaises(mo2sync.Refused):
            alias_forms.check("t", {"who": {"alias": quest.aliases[0] + "Zz", "quest": quest.editor_id}}, quests, bad)
        self.assertIn(f'did you mean "{quest.aliases[0]}"?', refused[0])


class Running(unittest.TestCase):
    """The lookup in the running game, and each kind of step that uses the name."""

    def setUp(self):
        self.game = FakeGame()
        self.out = tempfile.mkdtemp(prefix="mpm-aliasrun-")
        patcher = mock.patch.multiple(ingame, MENU_POLL=0.01, MOVE_PAUSE=0.0, WAIT_POLL=0.02, WHERE_POLL=0.02,
                                      ACTIVATE_WAIT=0.2, TALK_WAIT=0.3, GREET_WAIT=0.3, LEFT_OPEN_WAIT=0.1)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_steps(self, *steps, forms=None, db=None, record=None, quest_text=QUEST_TEXT):
        test = {"name": "t", "forms": BY_ALIAS if forms is None else forms, "steps": list(steps)}
        ingame.load_tests(mod_with([test], quest_text))     # as mpm test would refuse it, were it wrong
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            ok = ingame.run_test(db or self.game, test, self.out, self.out, record)
        self.printed = printed.getvalue()
        return ok

    def kept(self, step=1, quest=QUEST) -> str:
        return os.path.join(self.out, f"step {step} sqv {quest}.txt")

    # --- each kind of use ------------------------------------------------------------------------------
    def test_talk_goes_to_them_and_talks(self):
        self.assertTrue(self.run_steps({"talk": "{sword}"}), self.printed)
        self.assertIn("player.moveto FF000123", self.game.commands())           # the console: no 0x
        activate = [o for o in self.game.sent("papyrus") if o["function"] == "Activate"][0]
        self.assertEqual(activate["self"], {"form": SWORD})                      # Papyrus: with 0x
        self.assertIn(f"talk to {SWORD}", self.printed)

    def test_greet(self):
        self.assertTrue(self.run_steps({"greet": "{sword}", "says": "Coin first."}), self.printed)
        self.assertIn("player.moveto FF000123", self.game.commands())
        self.assertIn(f"{SWORD} said 'Coin first.'", self.printed)

    def test_activate_with_and_without_going_there(self):
        self.assertTrue(self.run_steps({"activate": "{sword}"}, {"activate": "{sword}", "go": False}), self.printed)
        self.assertEqual(self.game.commands().count("player.moveto FF000123"), 1)
        activated = [o["self"] for o in self.game.sent("papyrus") if o["function"] == "Activate"]
        self.assertEqual(activated, [{"form": SWORD}, {"form": SWORD}])

    def test_where_checks_them_and_who_they_are_near(self):
        forms = {**BY_ALIAS, "camp": {"alias": "Camp", "quest": QUEST}}
        ok = self.run_steps({"where": "{sword}", "cell": "MorthalExterior05", "near": "{camp}", "within": 200,
                             "sitting": False, "wait": 0}, forms=forms)
        self.assertTrue(ok, self.printed)
        distance = [o for o in self.game.sent("papyrus") if o["function"] == "GetDistance"][0]
        self.assertEqual(distance["self"], {"form": SWORD})
        self.assertEqual(distance["args"], [{"form": "0xFF000999"}])
        self.assertEqual(self.game.commands().count(f"sqv {QUEST}"), 1, "two names of one quest: asked once")

    def test_a_stage_or_scene_step_gets_the_id_as_papyrus_takes_it(self):
        ok = self.run_steps({"stage": "{sword}", "done": 20}, {"scene": "{sword}", "plays": False})
        self.assertTrue(ok, self.printed)
        asked = {o["function"]: o["self"] for o in self.game.sent("papyrus") if "self" in o}
        self.assertEqual(asked["GetStageDone"], {"form": SWORD})
        self.assertEqual(asked["IsPlaying"], {"form": SWORD})

    def test_a_console_step_gets_the_id_without_0x(self):
        forms = {"quest": [PLUGIN, "0xD62"], "sword": {"alias": "HiredSword1", "quest": "{quest}"}}
        ok = self.run_steps({"tool": "console", "args": {"command": "player.moveto {sword}", "capture": True}},
                            {"tool": "console", "args": {"command": "setstage {quest} 30", "capture": True}},
                            forms=forms)
        self.assertTrue(ok, self.printed)
        self.assertIn("player.moveto FF000123", self.game.commands())
        self.assertIn("setstage FE000D62 30", self.game.commands())     # a form by plugin and object ID too
        self.assertIn("player.moveto FF000123", self.printed)

    def test_any_other_tool_step_gets_it_with_0x(self):
        ok = self.run_steps(
            {"tool": "papyrus", "args": {"action": "call", "script": "Actor", "function": "IsDead",
                                         "self": {"form": "{sword}"}}, "expect": {"called": True}},
            {"tool": "inspect", "args": {"kind": "refs", "formId": "{sword}"}, "expect": {"count": ">=1"}},
            {"tool": "console", "args": {"action": "read", "note": "{sword}"}})     # not a command: left as it is
        self.assertTrue(ok, self.printed)
        self.assertEqual([o for o in self.game.sent("papyrus") if o["function"] == "IsDead"][0]["self"], {"form": SWORD})
        self.assertEqual([o for o in self.game.sent("inspect") if o.get("kind") == "refs"][0]["formId"], SWORD)
        self.assertEqual([o for o in self.game.sent("console") if o.get("action") == "read"][0]["note"], SWORD)

    def test_a_snapshot_step(self):
        # the sword is hired between the two snapshots; "{sword}" in "changes" is who that is, as sqv writes it
        self.game.aliases[QUEST]["HiredSword1"] = "NONE"
        self.game.on_console["setstage"] = lambda game: game.aliases[QUEST].update(HiredSword1="'Hired Sword' (FF000123)")
        forms = {"quest": [PLUGIN, "0xD62"], "sword": {"alias": "HiredSword1", "quest": "{quest}"}}
        ok = self.run_steps({"snapshot": "before", "quests": ["{quest}"]},
                            {"tool": "console", "args": {"command": f"setstage {QUEST} 30", "capture": True}},
                            {"snapshot": "after", "since": "before",
                             "changes": ["{quest}: alias HiredSword1 filled", "{sword}"], "only": True},
                            forms=forms)
        self.assertTrue(ok, self.printed)
        self.assertIn("alias HiredSword1 filled: 'Hired Sword' (FF000123)", self.printed)
        self.assertFalse([c for c in self.game.calls if re.search(r"\{\w+\}", json.dumps(c))],
                         "a {name} was sent to the game as it is")

    def test_a_snapshot_step_fails_when_nothing_names_them(self):
        ok = self.run_steps({"snapshot": "before", "quests": [QUEST]},
                            {"snapshot": "after", "since": "before", "changes": ["{sword}"]})
        self.assertFalse(ok)
        self.assertIn("didn't change: FF000123", self.printed)

    # --- when it is looked up --------------------------------------------------------------------------
    def test_it_is_looked_up_when_the_step_is_about_to_run_not_at_the_start(self):
        self.game.aliases[QUEST]["HiredSword1"] = "NONE"                # nobody is hired when the test starts
        self.game.on_console["setstage"] = lambda game: game.aliases[QUEST].update(HiredSword1="'Hired Sword' (FF000123)")
        ok = self.run_steps({"tool": "console", "args": {"command": f"setstage {QUEST} 30", "capture": True}},
                            {"talk": "{sword}"})
        self.assertTrue(ok, self.printed)
        commands = self.game.commands()
        self.assertLess(commands.index(f"setstage {QUEST} 30"), commands.index(f"sqv {QUEST}"))
        self.assertEqual(commands.count(f"sqv {QUEST}"), 1)

    def test_it_is_looked_up_again_on_each_later_use(self):
        self.game.on_console["setstage"] = lambda game: game.aliases[QUEST].update(HiredSword1="'Another Sword' (FF000456)")
        ok = self.run_steps({"activate": "{sword}"},
                            {"tool": "console", "args": {"command": f"setstage {QUEST} 40", "capture": True}},
                            {"activate": "{sword}"})
        self.assertTrue(ok, self.printed)
        activated = [o["self"]["form"] for o in self.game.sent("papyrus") if o["function"] == "Activate"]
        self.assertEqual(activated, [SWORD, SWORD_2])
        self.assertEqual(self.game.commands().count(f"sqv {QUEST}"), 2)
        self.assertTrue(os.path.isfile(self.kept(1)) and os.path.isfile(self.kept(3)))

    def test_a_step_that_doesnt_use_the_name_asks_nothing(self):
        self.assertTrue(self.run_steps({"stage": QUEST, "done": 20}), self.printed)
        self.assertNotIn(f"sqv {QUEST}", self.game.commands())

    def test_names_of_two_quests_ask_each_quest_once(self):
        forms = {**BY_ALIAS, "camp": {"alias": "Camp", "quest": QUEST}, "hadvar": {"alias": "Hadvar", "quest": "MQ101"}}
        ok = self.run_steps({"tool": "papyrus", "args": {"action": "call", "script": "Actor", "function": "IsDead",
                                                         "self": {"form": "{hadvar}"},
                                                         "args": [{"form": "{sword}"}, {"form": "{camp}"}]}},
                            forms=forms)
        self.assertTrue(ok, self.printed)
        self.assertEqual(sorted(c for c in self.game.commands() if c.startswith("sqv ")), [f"sqv {QUEST}", "sqv MQ101"])
        call = [o for o in self.game.sent("papyrus") if o["function"] == "IsDead"][0]
        self.assertEqual(call["self"], {"form": "0x0002BF9F"})
        self.assertEqual(call["args"], [{"form": SWORD}, {"form": "0xFF000999"}])

    def test_the_quest_as_another_form_is_asked_of_the_console_without_0x(self):
        forms = {"quest": [PLUGIN, "0xD62"], "sword": {"alias": "HiredSword1", "quest": "{quest}"}}
        self.assertTrue(self.run_steps({"activate": "{sword}", "go": False}, forms=forms), self.printed)
        self.assertIn("sqv FE000D62", self.game.commands())
        self.assertTrue(os.path.isfile(self.kept(1, QUEST_ID)))

    def test_the_lookup_only_reads_so_it_doesnt_wait_at_the_safety_gate(self):
        self.assertTrue(self.run_steps({"activate": "{sword}", "go": False}), self.printed)
        asked = [o for o in self.game.sent("console") if o["command"].startswith("sqv ")]
        self.assertEqual(asked, [{"command": f"sqv {QUEST}", "capture": True}])
        self.assertFalse(gate.acts("console", asked[0]))
        # through the real gate, with the game paused: the lookup goes through, the step that acts doesn't
        self.game.calls.clear()
        db = GatedGame(self.game)
        db.paused = True
        self.assertFalse(self.run_steps({"activate": "{sword}", "go": False}, db=db))
        self.assertIn("busy", db.busy)
        self.assertIn(f"sqv {QUEST}", self.game.commands())
        self.assertFalse([o for o in self.game.sent("papyrus") if o["function"] == "Activate"])

    # --- what the output says --------------------------------------------------------------------------
    def test_the_output_says_who_it_is(self):
        self.assertTrue(self.run_steps({"activate": "{sword}", "go": False}), self.printed)
        self.assertIn(f"sword = {SWORD} 'Hired Sword' (fills alias HiredSword1 of {QUEST} now)", self.printed)
        lines = self.printed.splitlines()
        who = next(i for i, line in enumerate(lines) if "sword = " in line)
        self.assertIn(f"1. activated {SWORD}", lines[who + 1])      # right above the step that uses it

    def test_someone_sqv_gives_no_name_for(self):
        self.assertTrue(self.run_steps({"activate": "{camp}", "go": False}, forms={"camp": {"alias": "Camp", "quest": QUEST}}))
        self.assertIn(f"camp = 0xFF000999 (fills alias Camp of {QUEST} now)", self.printed)

    def test_the_results_say_who_it_is(self):
        folder = tempfile.mkdtemp(prefix="mpm-aliasresults-")
        record = testrun.Record(folder, "main-quest", ["t"])
        self.assertTrue(self.run_steps({"stage": QUEST, "done": 20}, {"activate": "{sword}", "go": False}, record=record))
        with open(os.path.join(folder, testrun.RESULTS), encoding="utf-8") as f:
            test = json.load(f)["tests"][0]
        texts = [step["text"] for step in test["steps"]]
        self.assertEqual(texts[1], f"sword = {SWORD} 'Hired Sword' (fills alias HiredSword1 of {QUEST} now)")
        self.assertEqual(texts[2], f"activated {SWORD} (from where the player stands)")
        self.assertEqual(test["steps_planned"], len(texts))
        self.assertEqual({step["state"] for step in test["steps"]}, {"ok"})

    def test_the_raw_answer_is_kept_with_the_results(self):
        self.assertTrue(self.run_steps({"activate": "{sword}", "go": False}))
        self.assertIn("REF 'HiredSword1' -> 'Hired Sword' (FF000123)", sqv.read_file(self.kept()))

    # --- when nobody can be found ------------------------------------------------------------------------
    def fails(self, forms=None, quest=QUEST) -> str:
        """Runs a "talk" step that should fail at the lookup; returns the line that says why."""
        ok = self.run_steps({"talk": "{sword}"}, forms=forms)
        self.assertFalse(ok, self.printed)
        self.assertNotIn("Traceback", self.printed)
        said = next(line for line in self.printed.splitlines() if "FAILED" in line)
        self.assertIn(self.kept(1, quest), said)            # where the raw answer is
        self.assertTrue(os.path.isfile(self.kept(1, quest)))
        self.assertEqual([c for c in self.game.commands() if not c.startswith("sqv ")], [], "the step didn't run")
        self.assertFalse([o for o in self.game.sent("papyrus") if o["function"] == "Activate"])
        return said

    def test_an_empty_alias_fails_the_step(self):
        said = self.fails(forms={"sword": {"alias": "HiredSword2", "quest": QUEST}})
        self.assertIn("alias HiredSword2", said)
        self.assertIn(QUEST, said)
        self.assertIn("is empty now", said)
        self.assertIn(f"sqv {QUEST} wrote for it: NONE", said)

    def test_an_alias_missing_from_the_answer_fails_the_step(self):
        del self.game.aliases[QUEST]["HiredSword1"]
        said = self.fails()
        self.assertIn("alias HiredSword1", said)
        self.assertIn(QUEST, said)
        self.assertIn("wrote no line for that alias", said)
        self.assertIn("Luna, HiredSword2, Camp", said)      # the aliases sqv did write

    def test_an_alias_the_reader_cant_tell_fails_the_step(self):
        self.game.aliases[QUEST]["HiredSword1"] = "'Hired Sword'"       # a name, no form ID: can't tell who
        said = self.fails()
        self.assertIn("alias HiredSword1", said)
        self.assertIn("can't tell", said)
        self.assertIn(f"sqv {QUEST} wrote for it: 'Hired Sword'", said)

    def test_an_answer_the_reader_cant_read_fails_the_step(self):
        self.game.sqv_lines = [f"Quest {QUEST}", "a layout the kit doesn't know"]
        said = self.fails()
        self.assertIn("alias HiredSword1", said)
        self.assertIn(f"couldn't read the aliases from sqv {QUEST}", said)

    def test_no_lines_at_all_fails_the_step(self):
        self.game.sqv_lines = []
        said = self.fails()
        self.assertIn("alias HiredSword1", said)
        self.assertIn(f"gave no lines back for sqv {QUEST}", said)
        self.assertIn("no lines in DevBench's answer", "".join(sqv.read_file(self.kept())))

    def test_a_quest_the_game_doesnt_know_fails_the_step(self):
        said = self.fails({"sword": {"alias": "HiredSword1", "quest": "MPM_MQ_Qest"}}, quest="MPM_MQ_Qest")
        self.assertIn("alias HiredSword1", said)
        self.assertIn("sqv MPM_MQ_Qest", said)

    def test_the_failed_lookup_is_the_failed_step_in_the_results(self):
        folder = tempfile.mkdtemp(prefix="mpm-aliasresults-")
        record = testrun.Record(folder, "main-quest", ["t"])
        self.assertFalse(self.run_steps({"talk": "{sword}"}, forms={"sword": {"alias": "HiredSword2", "quest": QUEST}},
                                        record=record))
        with open(os.path.join(folder, testrun.RESULTS), encoding="utf-8") as f:
            test = json.load(f)["tests"][0]
        self.assertEqual(test["state"], "failed")
        self.assertEqual(test["steps"][-1]["state"], "failed")
        self.assertIn("HiredSword2", test["steps"][-1]["text"])
        self.assertIn("is empty", test["failure"])

    def test_the_next_test_still_runs(self):
        self.assertFalse(self.run_steps({"talk": "{sword}"}, forms={"sword": {"alias": "HiredSword2", "quest": QUEST}}))
        self.assertTrue(self.run_steps({"talk": "{sword}"}), self.printed)

    # --- with the reader's own sample ----------------------------------------------------------------------
    def test_the_layout_the_reader_expects(self):
        self.game.sqv_lines = sqv.read_file(os.path.join(SAMPLES, "made up - the layout we expect.txt"))
        forms = {"luna": {"alias": "Luna", "quest": QUEST}, "player": {"alias": "Player", "quest": QUEST}}
        ok = self.run_steps({"where": "{luna}", "near": "{player}", "within": 200, "wait": 0}, forms=forms, quest_text="")
        self.assertTrue(ok, self.printed)
        self.assertIn("luna = 0xFE046D64 'Luna'", self.printed)
        self.assertIn("player = 0x00000014 (", self.printed)
        self.assertFalse(self.run_steps({"talk": "{letter}"}, forms={"letter": {"alias": "Letter", "quest": QUEST}},
                                        quest_text=""))
        self.assertIn("alias Letter", self.printed)
        self.assertIn("is empty", self.printed)


class LookUp(unittest.TestCase):
    """alias_forms.look_up by itself."""

    def test_what_it_gives_back(self):
        game = FakeGame()
        out = tempfile.mkdtemp(prefix="mpm-aliaslook-")
        found = alias_forms.look_up(game, {"sword": BY_ALIAS["sword"], "camp": {"alias": "Camp", "quest": QUEST}}, {},
                                    os.path.join(out, "step 2 "))
        self.assertEqual({name: who.form_id for name, who in found.items()}, {"sword": SWORD, "camp": "0xFF000999"})
        self.assertEqual(found["sword"].who, "Hired Sword")
        self.assertEqual(os.listdir(out), [f"step 2 sqv {QUEST}.txt"])

    def test_a_problem_is_its_own_error(self):
        game = FakeGame()
        with self.assertRaises(alias_forms.Problem):
            alias_forms.look_up(game, {"sword": {"alias": "HiredSword2", "quest": QUEST}}, {},
                                os.path.join(tempfile.mkdtemp(prefix="mpm-aliaslook-"), "step 1 "))


class Command(unittest.TestCase):
    """mpm test, through a pretend DevBench on 127.0.0.1."""

    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.game = FakeGame()
        for name in ("console", "menu", "papyrus"):
            self.fake.answers[name] = lambda body, name=name: (200, self.game.tool(name, body))
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")
        self.log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")
        write(self.log, "[12/14/2026 - 08:00:00PM] Papyrus log opened (PC)\n")
        patcher = mock.patch.multiple(ingame, MENU_POLL=0.01, MOVE_PAUSE=0.0, LEFT_OPEN_WAIT=0.1)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, tests):
        folder = mod_with(tests)
        cfg = config.Config(builds=self.builds, devbench=self.fake.url, screenshots=self.builds,
                            mods_repo=os.path.dirname(folder))
        return run_mpm(["test", os.path.basename(folder)], cfg,
                       mock.patch.object(mo2sync, "instance_mo2", return_value=mo2_instance()),
                       mock.patch.object(papyrus_log, "log_path", return_value=self.log))

    def test_a_test_that_talks_to_whoever_fills_the_alias(self):
        code, text = self.run_cli([{"name": "the sword talks", "forms": BY_ALIAS,
                                    "steps": [{"talk": "{sword}"}, {"topic": "Who hired you?", "offered": True},
                                              {"bye": True}]}])
        self.assertEqual(code, 0, text)
        self.assertIn(f"sword = {SWORD} 'Hired Sword'", text)
        self.assertIn("1 passed, 0 failed", text)

    def test_an_empty_alias_is_a_failed_test_and_the_run_goes_on(self):
        empty = {"sword": {"alias": "HiredSword2", "quest": QUEST}}
        code, text = self.run_cli([{"name": "nobody there", "forms": empty, "steps": [{"talk": "{sword}"}]},
                                   {"name": "the sword talks", "forms": BY_ALIAS, "steps": [{"activate": "{sword}"}]}])
        self.assertEqual(code, 1, text)
        self.assertIn("alias HiredSword2", text)
        self.assertIn("1 passed, 1 failed", text)
        self.assertNotIn("Traceback", text)


class TestSaves(unittest.TestCase):
    def test_a_test_save_recipe_has_no_forms(self):
        """mpm test-save's recipes have "from", "note" and "steps" only: no "forms" of either kind."""
        folder = tempfile.mkdtemp(prefix="mpm-aliassave-")
        recipe = {"from": "Save1", "steps": [{"activate": "{sword}"}], "forms": BY_ALIAS}
        write(os.path.join(folder, "mod.json"), json.dumps({"test_saves": {"MPM_Sword": recipe}}))
        with self.assertRaises(mo2sync.Refused):
            ingame.load_test_saves(folder)


if __name__ == "__main__":
    unittest.main()
