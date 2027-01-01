"""mpm test --changed: which tests have to do with what changed."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, ingame, mo2sync, touched  # noqa: E402
from helpers import git, run_mpm, write  # noqa: E402

ESP = "Moth.esp"
QUEST = """FormKey: 000D65:Moth.esp
EditorID: MPM_Quest
Stages:
- Index: 10
  LogEntries:
  - Flags: {}
- Index: 35
  LogEntries:
  - Flags: {}
Objectives:
- Index: 10
  DisplayText:
    TargetLanguage: English
    Value: Read the old book
VirtualMachineAdapter:
  ScriptFragments:
    Fragments:
    - Stage: 10
      FragmentName: Fragment_1
    - Stage: 35
      FragmentName: Fragment_2
  Scripts:
  - Name: QF_MPM_Quest
  - Name: MPM_KeeperScript
"""
CELL = """FormKey: 000118:Moth.esp
EditorID: MPM_Library
Persistent:
- MutagenObjectType: PlacedObject
  FormKey: 000200:Moth.esp
  EditorID: MPM_Lamp
  Placement:
    Position: 1, 2, 3
- MutagenObjectType: PlacedObject
  FormKey: 000201:Moth.esp
  Placement:
    Position: 4, 5, 6
"""
TOPIC = "FormKey: 0001CD:Moth.esp\nEditorID: MPM_Topic\nName:\n  TargetLanguage: English\n  Value: What do the moths say?\n"
LINE = "FormKey: 0001CE:Moth.esp\nResponses:\n- ResponseNumber: 1\n  Text:\n    TargetLanguage: English\n    Value: They speak of an old lamp.\n"
SCRIPT = "Scriptname QF_MPM_Quest\nFunction Fragment_1()\n a()\nEndFunction\nFunction Fragment_2()\n b()\nEndFunction\n"


def test(name, *steps, **more):
    return {"name": name, "steps": list(steps), **more}


TESTS = [test("stage ten", {"stage": "MPM_Quest", "done": 10}),
         test("stage thirty-five", {"tool": "console", "args": {"command": "setstage MPM_Quest 35"}}, {"screenshot": "a"}),
         test("the lamp", {"activate": "MPM_Lamp"}),
         test("the chair", {"activate": "{chair}"}, forms={"chair": [ESP, "0x201"]}),
         test("the line", {"listen": True}, {"heard": "speak of an OLD  lamp"}),
         test("the question", {"pick": "What do the moths say?"}, {"screenshot": "a"}, {"screenshot": "b"})]


class Case(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="mpm-touched-")
        self.addCleanup(shutil.rmtree, self.repo, True)
        text = f"moth/source/spriggit/{ESP}"
        self.paths = {"quest": f"{text}/Quests/MPM_Quest.yaml", "cell": f"{text}/Cells/0/1/MPM_Library - 000118_{ESP}/RecordData.yaml",
                      "topic": f"{text}/DialogTopics/MPM_Topic/RecordData.yaml", "line": f"{text}/DialogTopics/MPM_Topic/Responses/0001CE.yaml",
                      "script": "moth/mod/Source/Scripts/QF_MPM_Quest.psc", "keeper": "moth/mod/Source/Scripts/MPM_KeeperScript.psc",
                      "tests": "moth/mod.json"}
        for name, body in (("quest", QUEST), ("cell", CELL), ("topic", TOPIC), ("line", LINE), ("script", SCRIPT),
                           ("keeper", "Scriptname MPM_KeeperScript\n"), ("tests", json.dumps({"tests": TESTS}))):
            self.put(name, body)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "first")

    def commit(self):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "more")

    def put(self, name, body):
        write(os.path.join(self.repo, *self.paths[name].split("/")), body)

    def choice(self, tests=TESTS):
        return touched.for_mod(self.repo, "moth", tests, "main")

    def picked(self, name, old, new):
        body = {"quest": QUEST, "cell": CELL, "topic": TOPIC, "line": LINE, "script": SCRIPT}[name]
        self.assertIn(old, body)
        self.put(name, body.replace(old, new))
        return sorted(self.choice().tests)


class WhichTests(Case):
    def test_nothing_changed(self):
        choice = self.choice()
        self.assertEqual((choice.tests, choice.without), ({}, []))

    def test_a_stage(self):
        self.assertEqual(self.picked("quest", "- Index: 35\n  LogEntries:\n  - Flags: {}", "- Index: 35\n  LogEntries:\n  - Flags: CompleteQuest"),
                         ["stage thirty-five"])

    def test_a_things_place_by_its_name_or_its_number(self):
        self.assertEqual(self.picked("cell", "1, 2, 3", "1, 2, 9"), ["the lamp"])
        self.assertEqual(self.picked("cell", "4, 5, 6", "4, 5, 9"), ["the chair"])

    def test_things_in_another_order_are_no_change(self):
        head, lamp, chair = CELL.partition("- Mut")[0], *["- Mut" + p for p in CELL.split("- Mut")[1:]]
        self.put("cell", head + chair + lamp)
        self.assertEqual(self.choice().tests, {})

    def test_a_line_by_its_words_old_and_new(self):
        self.assertEqual(self.picked("line", "They speak of an old lamp.", "They say nothing at all."), ["the line", "the question"])

    def test_a_fragment_by_its_stage(self):
        self.assertEqual(self.picked("script", " b()", " c()"), ["stage thirty-five"])

    def test_a_new_script_nobody_tests_is_said(self):
        write(os.path.join(self.repo, "moth", "mod", "Source", "Scripts", "MPM_NewScript.psc"), "Scriptname MPM_NewScript\n")
        choice = self.choice()
        self.assertEqual((choice.tests, choice.without), ({}, ["script MPM_NewScript"]))
        self.assertIn("no test names it (1): script MPM_NewScript", touched.describe(choice)[-1])

    def test_a_changed_test_itself(self):
        tests = [*TESTS[:-1], test("the question", {"pick": "Something else?"}), test("new", {"screenshot": "x"})]
        self.put("tests", json.dumps({"tests": tests}))
        self.assertEqual(sorted(self.choice(tests).tests), ["new", "the question"])

    def test_a_name_in_most_tests_picks_none_and_is_said(self):
        many = [test(f"t{i}", {"where": "MPM_Lamp"}) for i in range(12)]
        self.put("cell", CELL.replace("1, 2, 3", "1, 2, 9"))
        choice = self.choice(many)
        self.assertEqual((choice.tests, choice.common), ({}, {"mpm_lamp": 12}))

    def test_two_fragments_of_one_script_are_two_things(self):
        self.put("script", SCRIPT.replace(" a()", " x()").replace(" b()", " y()"))
        choice = self.choice()
        self.assertEqual(sorted(touched.few(choice, TESTS).tests), ["stage ten", "stage thirty-five"])
        choice = self.choice(TESTS[:1])
        self.assertEqual(choice.without, ["the script of MPM_Quest stage 35"])

    def test_a_lines_script_by_its_words_and_its_question(self):
        self.put("line", LINE + "VirtualMachineAdapter:\n  Name: TIF_1\n")
        self.commit()
        write(os.path.join(self.repo, "moth", "mod", "Source", "Scripts", "TIF_1.psc"), "Scriptname TIF_1\n")
        self.assertEqual(sorted(self.choice().tests), ["the line", "the question"])

    def test_a_voice_by_its_line(self):
        write(os.path.join(self.repo, "moth", "mod", "Sound", "Voice", ESP, "FemaleCommander", "MPM_Topic__000001CE_1.fuz"), "x")
        self.assertEqual(sorted(self.choice().tests), ["the line", "the question"])

    def test_an_objective_by_its_words_whatever_of_it_changed(self):
        tests = [test("read", {"tool": "console", "args": {"command": "x"}, "expect": {"said": "read the old book"}})]
        self.put("quest", QUEST.replace("    Value: Read the old book\n", "    Value: Read the old book\n  Flags: OrWithPrevious\n"))
        self.assertEqual(list(self.choice(tests).tests), ["read"])

    def test_stage_0_that_spriggit_leaves_out(self):
        zero = [test("the start", {"stage": "MPM_Quest", "done": 0})]
        self.put("quest", QUEST.replace("Stages:\n", "Stages:\n- LogEntries:\n  - Flags: {}\n"))
        self.assertEqual(list(self.choice(zero).tests), ["the start"])

    def test_a_quest_under_another_name_and_one_that_begins_alike(self):
        tests = [test("by form", {"stage": "{q}", "done": 10}, forms={"q": [ESP, "0xD65"]}), test("the next", {"stage": "MPM_Quest2", "done": 10})]
        self.put("quest", QUEST.replace("- Index: 10\n  LogEntries:\n  - Flags: {}", "- Index: 10\n  LogEntries:\n  - Flags: Done"))
        self.assertEqual(list(self.choice(tests).tests), ["by form"])

    def test_quotes_and_values_over_many_lines(self):
        self.assertEqual(touched._all_texts("Value: 'It''s the moth''s lamp'\n"), {"It's the moth's lamp"})
        self.assertEqual(touched._all_texts('- Value: "\\"Sha\'veni, I think.\\""\n'), {'"Sha\'veni, I think."'})
        self.assertEqual(touched._all_texts("Text:\n  Value: >-\n    Many\n\n    words\n  Name: x\n"), {"Many  words"})

    def test_a_word_isnt_a_number(self):
        self.assertEqual(touched.InTest(test("a", {"heard": "decade facade 0x00012345"})).numbers, {("skyrim.esm", 0x12345)})

    def test_another_save_for_all_changes_all(self):
        write(os.path.join(self.repo, "moth", "mod.json"), json.dumps({"tests": TESTS, "test_save": "Other"}))
        self.assertEqual(len(touched.for_mod(self.repo, "moth", ingame.load_tests(os.path.join(self.repo, "moth")), "main").tests), len(TESTS))

    def test_many_things_in_one_place_are_one_line(self):
        self.assertEqual(touched._by_place(["Hall", "a in Hall", "b in Hall", "c in Hall", "d in Attic"]), ["3 things in Hall", "Hall", "d in Attic"])

    def test_git_that_says_nothing_is_refused(self):
        with mock.patch.object(touched.release, "run_git", side_effect=[b"abc", None, None]), self.assertRaises(mo2sync.Refused):
            self.choice()

    def test_an_unknown_commit_is_refused(self):
        with self.assertRaises(mo2sync.Refused):
            touched.for_mod(self.repo, "moth", TESTS, "nowhere")


class Few(unittest.TestCase):
    def test_the_fewest_steps_with_each_piece_in_one(self):
        choice = touched.Choice()
        choice.tests = {"long": ["a", "b"], "short a": ["a"], "short b": ["b"], "both": ["a", "b"], "edited": [touched.ITSELF]}
        tests = [test("long", *[{}] * 90), test("short a", {}), test("short b", {}), test("both", {}, {}), test("edited", *[{}] * 90)]
        self.assertEqual(sorted(touched.few(choice, tests).tests), ["both", "edited"])


class Command(Case):
    def test_list_and_refusal(self):
        cfg = config.Config(mods_repo=self.repo)
        self.put("cell", CELL.replace("1, 2, 3", "1, 2, 9"))
        code, said = run_mpm(["test", "moth", "--changed", "main", "--list"], cfg)
        self.assertEqual(code, 0, said)
        self.assertIn("1 of the mod's 6 tests have to do with it:", said)
        self.assertIn("for MPM_Lamp in MPM_Library", said)
        self.assertIn("moth: 1 test(s)\n  the lamp  (1 step(s))", said)
        code, said = run_mpm(["test", "moth", "--changed", "main", "--match", "chair", "--few", "--list"], cfg)
        self.assertIn("moth: 2 test(s)", said)
        self.assertEqual(run_mpm(["test", "moth", "--few"], cfg)[0], 2)
        self.assertEqual(run_mpm(["test", "moth", "--changed", "", "--list"], cfg)[0], 2)      # an empty variable isn't "all"

    def test_nothing_to_run_needs_no_game(self):
        code, said = run_mpm(["test", "moth", "--changed", "main"], config.Config(mods_repo=self.repo))
        self.assertEqual(code, 0, said)
        self.assertIn("Nothing to run.", said)


if __name__ == "__main__":
    unittest.main()
