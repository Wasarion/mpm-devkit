"""A quest's stages written as text (mpm/stages.py), and the dialogue builder making them in the quest:
stages with their journal entries, objectives, and the quest's fragment script that shows the objectives.
Plan step 9a. The YAML layout copies what Spriggit 0.41 wrote for official plugins' quests (5 Dec);
Spriggit itself isn't run here (GitHub has none); the PC run is in the PR."""
import argparse
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, dialogue, dialogue_build, stages  # noqa: E402
from mpm.commands import dialogue as dialogue_command  # noqa: E402
from helpers import write  # noqa: E402
from test_dialogue import GOOD  # noqa: E402
from test_dialogue_build import PLUGIN, a_text, read  # noqa: E402

STAGES = """# Quest: MPM_MQ_Quest
Name: The Last Dusk

Notes for the reader go here.

| Stage | What happens | Journal | Objective | Ends |
|---|---|---|---|---|
| 0 | Not started | | | |
| 10 | The player reads the book | I have read a strange book: "What the Lamp Saw". | Learn more about the Dusk Wing | |
| 20 | A moth comes in the night | A moth came to me in the night. | Find the place from the dream | |
| 30 | Morthal | | Find Luna | |
| 40 | Luna gets the book | | | |
| 50 | Luna asks for help | | | |
| 200 | The end | I helped Luna. | | complete |
"""


def parse(text=STAGES):
    return stages.parse(text, "stages.md")


def errors(problems):
    return [p.text for p in problems if p.level == "error"]


class Reader(unittest.TestCase):
    def test_the_whole_example(self):
        s, problems = parse()
        self.assertEqual(errors(problems), [])
        self.assertEqual((s.quest, s.name), ("MPM_MQ_Quest", "The Last Dusk"))
        self.assertEqual([x.index for x in s.stages], [0, 10, 20, 30, 40, 50, 200])
        ten = s.stages[1]
        self.assertEqual(ten.journal, 'I have read a strange book: "What the Lamp Saw".')
        self.assertEqual(ten.objective, "Learn more about the Dusk Wing")
        self.assertEqual(ten.note, "The player reads the book")
        self.assertEqual(s.stages[-1].ends, "complete")
        self.assertEqual(ten.line, 9)

    def test_the_ends_column_is_optional(self):
        text = ("# Quest: MPM_MQ_Quest\nName: The Last Dusk\n\n| Stage | What happens | Journal | Objective |\n"
                "|---|---|---|---|\n| 10 | Reads it | I read it. | Find Luna |\n")
        s, problems = parse(text)
        self.assertEqual(errors(problems), [])
        self.assertEqual([(x.index, x.ends) for x in s.stages], [(10, "")])

    def test_mistakes_are_named_with_their_line(self):
        bad = STAGES.replace("| 30 |", "| 3o |").replace("complete |", "finished |") \
                    .replace("| 40 |", "| 20 |")
        s, problems = parse(bad)
        found = [(p.line, p.text) for p in problems if p.level == "error"]
        lines = [line for line, _ in found]
        self.assertIn(11, lines)            # 3o
        self.assertIn(12, lines)            # 20 twice
        self.assertIn(14, lines)            # finished
        self.assertTrue(any("finished" in t and "complete" in t for _, t in found), found)

    def test_a_stage_past_the_last_one(self):
        _, problems = parse(STAGES.replace("| 200 |", "| 70000 |"))
        self.assertTrue(any("65535" in t for t in errors(problems)))

    def test_letters_a_plugin_cant_hold(self):
        _, problems = parse(STAGES.replace("I helped Luna.", "I helped Luna → Morthal."))
        self.assertTrue(any("letters" in t for t in errors(problems)))

    def test_needs_the_quest_heading(self):
        _, problems = parse(STAGES.replace("# Quest: MPM_MQ_Quest\n", ""))
        self.assertTrue(any("# Quest:" in t for t in errors(problems)))

    def test_journal_or_objective_needs_a_name(self):
        _, problems = parse(STAGES.replace("Name: The Last Dusk\n", ""))
        self.assertTrue(any("Name:" in t for t in errors(problems)))

    def test_priority(self):
        s, problems = parse(STAGES.replace("Name: The Last Dusk\n", "Name: The Last Dusk\nPriority: 60\n"))
        self.assertEqual(errors(problems), [])
        self.assertEqual(s.priority, 60)
        self.assertIsNone(parse()[0].priority)          # not given: the quest keeps its own

    def test_priority_is_a_number_up_to_255(self):
        for bad in ("high", "256", "-1"):
            _, problems = parse(STAGES.replace("Name: The Last Dusk\n", f"Name: The Last Dusk\nPriority: {bad}\n"))
            self.assertTrue(any("Priority" in t and "255" in t for t in errors(problems)), (bad, errors(problems)))

    def test_a_cell_too_many(self):
        _, problems = parse(STAGES.replace("| 40 | Luna gets the book | | | |", "| 40 | Luna | | | | x |"))
        self.assertTrue(any("cells" in t for t in errors(problems)))


class Folder(unittest.TestCase):
    def folder(self, stages_text=STAGES, dialogue_text=GOOD):
        d = tempfile.mkdtemp(prefix="mpm-quest-")
        write(os.path.join(d, "stages.md"), stages_text.encode())
        write(os.path.join(d, "luna.md"), dialogue_text.encode())
        return d

    def test_the_dialogue_reader_leaves_stages_files_alone(self):
        found, problems = dialogue.check_folder(self.folder())
        self.assertEqual([d.file for d in found], ["luna.md"])
        self.assertEqual(errors(problems), [])

    def test_stages_files_found(self):
        d = self.folder()
        write(os.path.join(d, "side.stages.md"), STAGES.replace("MPM_MQ_Quest", "MPM_MQ_Side").encode())
        found, problems = stages.check_folder(d)
        self.assertEqual([s.quest for s in found], ["MPM_MQ_Side", "MPM_MQ_Quest"])
        self.assertEqual(errors(problems), [])

    def test_two_files_for_one_quest(self):
        d = self.folder()
        write(os.path.join(d, "more.stages.md"), STAGES.encode())
        _, problems = stages.check_folder(d)
        self.assertTrue(any("MPM_MQ_Quest" in t and "twice" in t for t in errors(problems)))

    def test_dialogue_using_a_stage_the_quest_hasnt(self):
        found, _ = dialogue.check_folder(self.folder(dialogue_text=GOOD.replace("then: stage 40", "then: stage 45")))
        quests, _ = stages.check_folder(self.folder())
        problems = stages.cross_check(found, quests)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("45", problems[0].text)
        self.assertEqual((problems[0].file, problems[0].line), ("luna.md", 16))

    def test_a_greeting_without_a_priority_gets_a_note(self):
        from test_dialogue import GREETING
        found, _ = dialogue.check_folder(self.folder(dialogue_text=GOOD + GREETING))
        quests, _ = stages.check_folder(self.folder())
        problems = stages.cross_check(found, quests)
        self.assertEqual(errors(problems), [])
        notes = [p for p in problems if p.level == "info"]
        self.assertEqual(len(notes), 1, problems)
        self.assertIn("Priority", notes[0].text)
        self.assertEqual(notes[0].file, "luna.md")
        with_priority = STAGES.replace("Name: The Last Dusk\n", "Name: The Last Dusk\nPriority: 60\n")
        quests, _ = stages.check_folder(self.folder(stages_text=with_priority))
        self.assertEqual(stages.cross_check(found, quests), [])
        other = [dialogue.parse((GOOD + GREETING).replace("MPM_MQ_Quest", "MPM_MQ_Other"), "o.md")[0]]
        self.assertTrue(any("Priority" in p.text for p in stages.cross_check(other, quests)))   # no table at all

    def test_dialogue_of_a_quest_without_stages_text_is_fine(self):
        found, _ = dialogue.check_folder(self.folder(dialogue_text=GOOD.replace("MPM_MQ_Quest", "MPM_MQ_Other")))
        quests, _ = stages.check_folder(self.folder())
        self.assertEqual(stages.cross_check(found, quests), [])


class Fragment(unittest.TestCase):
    def test_shows_each_objective_and_completes_the_ones_before(self):
        s, _ = parse()
        name, source, fragments = stages.fragment_script(s, 0x800)
        self.assertEqual(name, "QF_MPM_MQ_Quest_00000800")
        self.assertIn(f"Scriptname {name} Extends Quest Hidden", source)
        self.assertEqual([stage for stage, _ in fragments], [10, 20, 30, 200])   # stages with something to do
        part = source.split(";BEGIN FRAGMENT " + dict(fragments)[20], 1)[1].split(";END FRAGMENT", 1)[0]
        self.assertIn("SetObjectiveDisplayed(20)", part)
        self.assertIn("If IsObjectiveDisplayed(10)\n  SetObjectiveCompleted(10)\nEndIf", part)
        self.assertNotIn("SetObjectiveCompleted(30)", part)
        end = source.split(";BEGIN FRAGMENT " + dict(fragments)[200], 1)[1].split(";END FRAGMENT", 1)[0]
        self.assertIn("CompleteAllObjectives()", end)
        self.assertIn(";NEXT FRAGMENT INDEX 4", source)

    def test_fail(self):
        s, _ = parse(STAGES.replace("complete |", "fail |"))
        _, source, fragments = stages.fragment_script(s, 0x800)
        self.assertIn("FailAllObjectives()", source)

    def test_nothing_to_do_no_script(self):
        s, _ = parse(STAGES.replace("Learn more about the Dusk Wing", "").replace("Find the place from the dream", "")
                     .replace("Find Luna", "").replace("complete |", " |"))
        self.assertIsNone(stages.fragment_script(s, 0x800))


class Build(unittest.TestCase):
    def build(self, text_dir, stages_text=STAGES, dialogue_text=GOOD, ids=None):
        found = [dialogue.parse(dialogue_text, "luna.md")[0]] if dialogue_text else []
        quests = [parse(stages_text)[0]]
        result = dialogue_build.plan(text_dir, found, ids or {}, quests)
        dialogue_build.write(text_dir, result)
        return result

    def quest(self, text_dir):
        [name] = os.listdir(os.path.join(text_dir, "Quests"))
        return name, read(os.path.join(text_dir, "Quests", name))

    def test_a_new_quest_with_stages_journal_objectives_and_fragments(self):
        t = a_text()
        r = self.build(t)
        self.assertEqual(r.errors, [])
        name, q = self.quest(t)
        qid = r.ids["MPM_MQ_Quest"]
        self.assertEqual(name, f"MPM_MQ_Quest - {qid}_{PLUGIN}.yaml")
        script = f"QF_MPM_MQ_Quest_00{qid}"
        self.assertIn(f"VirtualMachineAdapter:\n  Scripts:\n  - Name: {script}\n  FileName: {script}\n  Fragments:\n"
                      f"  - Stage: 10\n    Unknown2: 1\n    ScriptName: {script}\n    FragmentName: Fragment_0\n", q)
        self.assertIn('Name:\n  TargetLanguage: English\n  Value: "The Last Dusk"\n', q)
        self.assertIn("Stages:\n- LogEntries:\n  - Flags: []\n- Index: 10\n  LogEntries:\n  - Flags: []\n    Entry:\n"
                      '      TargetLanguage: English\n      Value: "I have read a strange book: \\"What the Lamp Saw\\"."\n', q)
        self.assertIn("- Index: 200\n  LogEntries:\n  - Flags:\n    - CompleteQuest\n    Entry:\n", q)
        self.assertIn('Objectives:\n- Index: 10\n  Flags: []\n  DisplayText:\n    TargetLanguage: English\n'
                      '    Value: "Learn more about the Dusk Wing"\n', q)
        keys = [line.split(":")[0] for line in q.splitlines() if line and not line.startswith((" ", "-"))]
        self.assertEqual(keys, ["FormKey", "EditorID", "VirtualMachineAdapter", "Name", "Stages", "Objectives",
                                "NextAliasID"])
        self.assertIn(script, r.scripts)

    def test_stages_without_dialogue(self):
        t = a_text()
        r = self.build(t, dialogue_text=None)
        self.assertEqual(r.errors, [])
        self.assertEqual(len(os.listdir(os.path.join(t, "Quests"))), 1)

    def test_the_ck_quest_keeps_its_other_parts(self):
        quest = (f"FormKey: 000900:{PLUGIN}\nVersionControl: 5\nEditorID: MPM_MQ_Quest\nName:\n  TargetLanguage: English\n"
                 '  Value: "Old name"\nFlags:\n- RunOnce\nPriority: 60\nStages:\n- Index: 5\nNextAliasID: 2\n'
                 "Aliases:\n- MutagenObjectType: QuestReferenceAlias\n  ID: 1\n  Name: Luna\n")
        t = a_text(extra={f"Quests/MPM_MQ_Quest - 000900_{PLUGIN}.yaml": quest})
        r = self.build(t)
        self.assertEqual(r.errors, [])
        name, q = self.quest(t)
        self.assertEqual(name, f"MPM_MQ_Quest - 000900_{PLUGIN}.yaml")
        for kept in ("VersionControl: 5\n", "Flags:\n- RunOnce\n", "Priority: 60\n", "NextAliasID: 2\n",
                     "Aliases:\n- MutagenObjectType: QuestReferenceAlias\n  ID: 1\n  Name: Luna\n"):
            self.assertIn(kept, q)
        self.assertIn('Value: "The Last Dusk"', q)
        self.assertNotIn("Old name", q)
        self.assertNotIn("- Index: 5\n", q)
        keys = [line.split(":")[0] for line in q.splitlines() if line and not line.startswith((" ", "-"))]
        self.assertEqual(keys, ["FormKey", "VersionControl", "EditorID", "VirtualMachineAdapter", "Name", "Flags",
                                "Priority", "Stages", "Objectives", "NextAliasID", "Aliases"])
        self.assertTrue(any("MPM_MQ_Quest" in n and "stages" in n for n in r.notes), r.notes)

    def test_the_priority_from_the_table(self):
        # a greeting is said only when its quest outranks the other quests with greetings (seen in the game,
        # 6 Dec: at priority 0 Jonna's vanilla greeting won); HearthFires' quests with greetings have 50-60
        quest = (f"FormKey: 000900:{PLUGIN}\nEditorID: MPM_MQ_Quest\nFlags:\n- RunOnce\nPriority: 10\n"
                 "Stages:\n- Index: 5\n")
        t = a_text(extra={f"Quests/MPM_MQ_Quest - 000900_{PLUGIN}.yaml": quest})
        r = self.build(t, stages_text=STAGES.replace("Name: The Last Dusk\n", "Name: The Last Dusk\nPriority: 60\n"))
        self.assertEqual(r.errors, [])
        _, q = self.quest(t)
        self.assertIn("Flags:\n- RunOnce\nPriority: 60\nStages:", q)
        t = a_text()                                        # a new quest gets it too, in its place
        self.build(t, stages_text=STAGES.replace("Name: The Last Dusk\n", "Name: The Last Dusk\nPriority: 60\n"))
        _, q = self.quest(t)
        keys = [line.split(":")[0] for line in q.splitlines() if line and not line.startswith((" ", "-"))]
        self.assertEqual(keys, ["FormKey", "EditorID", "VirtualMachineAdapter", "Name", "Priority", "Stages",
                                "Objectives", "NextAliasID"])

    def test_a_quest_with_other_scripts_is_refused(self):
        quest = (f"FormKey: 000900:{PLUGIN}\nEditorID: MPM_MQ_Quest\nVirtualMachineAdapter:\n  Scripts:\n"
                 "  - Name: MPM_MQ_SomethingScript\nStages:\n- Index: 5\n")
        t = a_text(extra={f"Quests/MPM_MQ_Quest - 000900_{PLUGIN}.yaml": quest})
        r = dialogue_build.plan(t, [], {}, [parse()[0]])
        self.assertTrue(any("MPM_MQ_SomethingScript" in e for e in r.errors), r.errors)

    def test_a_quest_with_our_old_fragment_script_is_rebuilt(self):
        old = "QF_MPM_MQ_Quest_00000900"
        quest = (f"FormKey: 000900:{PLUGIN}\nEditorID: MPM_MQ_Quest\nVirtualMachineAdapter:\n  Scripts:\n"
                 f"  - Name: {old}\n  FileName: {old}\n  Fragments:\n  - Stage: 5\n    Unknown2: 1\n"
                 f"    ScriptName: {old}\n    FragmentName: Fragment_0\nStages:\n- Index: 5\n")
        t = a_text(extra={f"Quests/MPM_MQ_Quest - 000900_{PLUGIN}.yaml": quest})
        r = self.build(t, dialogue_text=None)
        self.assertEqual(r.errors, [])
        _, q = self.quest(t)
        self.assertNotIn("- Stage: 5\n", q)
        self.assertIn("- Stage: 200\n", q)

    def test_the_quest_id_is_kept_in_ids_json(self):
        t = a_text()
        r = self.build(t, ids={"MPM_MQ_Quest": "000950"})
        self.assertEqual(r.ids["MPM_MQ_Quest"], "000950")


class Command(unittest.TestCase):
    def a_mod(self, stages_text=STAGES, dialogue_text=GOOD):
        folder = tempfile.mkdtemp(prefix="mpm-qmod-")
        write(os.path.join(folder, "mod", PLUGIN), b"TES4")
        write(os.path.join(folder, "dialogue", "stages.md"), stages_text.encode())
        if dialogue_text:
            write(os.path.join(folder, "dialogue", "luna.md"), dialogue_text.encode())
        return folder

    def run_cmd(self, action, folder):
        args = argparse.Namespace(action=action, mod=folder, apply=False, force=False)
        with redirect_stdout(io.StringIO()) as buf:
            code = dialogue_command.run(args, config.Config(builds=tempfile.mkdtemp()))
        return code, buf.getvalue()

    def test_check_shows_the_stages(self):
        code, out = self.run_cmd("check", self.a_mod())
        self.assertEqual(code, 0, out)
        self.assertIn("stages.md: quest MPM_MQ_Quest, 7 stage(s), 3 objective(s)", out)

    def test_check_finds_a_stage_the_quest_hasnt(self):
        code, out = self.run_cmd("check", self.a_mod(dialogue_text=GOOD.replace("then: stage 40", "then: stage 45")))
        self.assertEqual(code, 1, out)
        self.assertIn("luna.md:16", out)

    def test_stages_alone_are_enough(self):
        code, out = self.run_cmd("check", self.a_mod(dialogue_text=None))
        self.assertEqual(code, 0, out)

    def test_check_names_a_stages_mistake(self):
        code, out = self.run_cmd("check", self.a_mod(STAGES.replace("| 30 |", "| 3o |")))
        self.assertEqual(code, 1, out)
        self.assertIn("stages.md:11", out)


if __name__ == "__main__":
    unittest.main()
