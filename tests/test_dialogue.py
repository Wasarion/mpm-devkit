"""mpm dialogue check: a quest's dialogue written as text (main-quest/dialogue/<quest>.md), read and checked.
The format is in mpm/dialogue.py and docs/dialogue.md; mpm/dialogue_build.py builds records from it."""
import argparse
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, dialogue  # noqa: E402
from mpm.commands import dialogue as dialogue_command  # noqa: E402
from helpers import write  # noqa: E402

GOOD = """# Quest: MPM_MQ_Quest

The Scroll of the Last Dusk: Luna's first talk.

| Speaker | Editor ID | Voice type |
|---|---|---|
| Luna | MPM_MQ_Luna | FemaleYoungEager |
| Shelur | MPM_MQ_Shelur | FemaleOrc |

## MPM_MQ_LunaAskScroll
> Player: What is the Scroll of the Last Dusk?

Luna: It was my grandmother's. (whispered)
Luna: She kept it under the lamp.
when: stage 20-30
then: stage 40
flags: once, goodbye

Luna: I told you already.
when: stage >= 40, global MPM_MQ_ActiveCompanion = 1

## MPM_MQ_ShelurHello
> Player: Who are you?

<!-- Shelur doesn't trust the player yet -->
Shelur: An old priest. Leave me be.
when: stage done 10, stage not done 50
"""


def read(text):
    return dialogue.parse(text, "luna.md")


def messages(problems, level="error"):
    return [p.text for p in problems if p.level == level]


class Reader(unittest.TestCase):
    def test_the_whole_example(self):
        d, problems = read(GOOD)
        self.assertEqual(messages(problems), [])
        self.assertEqual(d.quest, "MPM_MQ_Quest")
        self.assertEqual(d.speakers["Luna"].editor_id, "MPM_MQ_Luna")
        self.assertEqual(d.speakers["Shelur"].voice_type, "FemaleOrc")
        self.assertEqual([t.editor_id for t in d.topics], ["MPM_MQ_LunaAskScroll", "MPM_MQ_ShelurHello"])
        ask = d.topics[0]
        self.assertEqual(ask.prompt, "What is the Scroll of the Last Dusk?")
        self.assertEqual(len(ask.lines), 2)

    def test_one_line_with_two_responses(self):
        first = read(GOOD)[0].topics[0].lines[0]
        self.assertEqual(first.speaker, "Luna")
        self.assertEqual([r.text for r in first.responses],
                         ["It was my grandmother's.", "She kept it under the lamp."])
        self.assertEqual([r.note for r in first.responses], ["whispered", ""])
        self.assertEqual(first.then_stage, 40)
        self.assertEqual(first.flags, {"once", "goodbye"})

    def test_conditions(self):
        d = read(GOOD)[0]
        first, second = d.topics[0].lines
        self.assertEqual([(c.kind, c.op, c.value) for c in first.conditions],
                         [("stage", ">=", 20), ("stage", "<=", 30)])
        self.assertEqual([(c.kind, c.what, c.op, c.value) for c in second.conditions],
                         [("stage", "", ">=", 40), ("global", "MPM_MQ_ActiveCompanion", "=", 1)])
        shelur = d.topics[1].lines[0]
        self.assertEqual([(c.kind, c.op, c.value) for c in shelur.conditions],
                         [("stage done", "=", 10), ("stage not done", "=", 50)])

    def test_line_numbers_point_at_the_text(self):
        d = read(GOOD)[0]
        self.assertEqual(GOOD.splitlines()[d.topics[0].line - 1], "## MPM_MQ_LunaAskScroll")
        self.assertTrue(GOOD.splitlines()[d.topics[0].lines[1].line - 1].startswith("Luna: I told you"))


class Voices(unittest.TestCase):
    """'voice:' says where a line's voice comes from: an actor (the default), an AI voice, or a vanilla line."""

    def test_an_actor_by_default(self):
        for line in (x for t in read(GOOD)[0].topics for x in t.lines):
            self.assertEqual((line.voice, line.vanilla), ("actor", ""))

    def test_ai_and_actor(self):
        text = GOOD.replace("then: stage 40\n", "then: stage 40\nvoice: ai\n").replace(
            "global MPM_MQ_ActiveCompanion = 1\n", "global MPM_MQ_ActiveCompanion = 1\nvoice: Actor\n")
        d, problems = read(text)
        self.assertEqual(messages(problems), [])
        self.assertEqual([x.voice for x in d.topics[0].lines], ["ai", "actor"])

    def test_a_vanilla_line(self):
        d, problems = read(GOOD.replace("when: stage done 10", "voice: vanilla 0E0D45:Skyrim.esm\nwhen: stage done 10"))
        self.assertEqual(messages(problems), [])
        line = d.topics[1].lines[0]
        self.assertEqual((line.voice, line.vanilla), ("vanilla", "0E0D45:Skyrim.esm"))

    def test_refusals(self):
        def errs(new):
            return messages(read(GOOD.replace("when: stage done 10", new + "\nwhen: stage done 10"))[1])
        self.assertTrue(any("robot" in e and "actor, ai" in e for e in errs("voice: robot")), errs("voice: robot"))
        self.assertTrue(any("form key" in e for e in errs("voice: vanilla")))
        self.assertTrue(any("form key" in e for e in errs("voice: vanilla Skyrim.esm")))
        self.assertTrue(any("twice" in e for e in errs("voice: ai\nvoice: actor")))
        self.assertTrue(any("form key" in e for e in errs("voice: ai 0E0D45:Skyrim.esm")))

    def test_a_new_line_after_voice_needs_a_blank_line(self):
        bad = GOOD.replace("Luna: She kept it under the lamp.", "voice: ai\nLuna: She kept it under the lamp.")
        self.assertTrue(any("blank line" in e for e in messages(read(bad)[1])))


class Refusals(unittest.TestCase):
    def errors_for(self, text):
        return messages(read(text)[1])

    def test_unknown_condition_word(self):
        bad = GOOD.replace("when: stage 20-30", "when: stgae 20-30")
        errs = self.errors_for(bad)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("stgae", errs[0])

    def test_unknown_speaker(self):
        errs = self.errors_for(GOOD.replace("Luna: I told you", "Lunna: I told you"))
        self.assertTrue(any("Lunna" in e for e in errs), errs)

    def test_two_speakers_in_one_line(self):
        bad = GOOD.replace("Luna: She kept it", "Shelur: She kept it")
        self.assertTrue(any("one speaker" in e for e in self.errors_for(bad)))

    def test_unknown_flag(self):
        errs = self.errors_for(GOOD.replace("flags: once, goodbye", "flags: once, goodby"))
        self.assertTrue(any("goodby" in e for e in errs), errs)

    def test_topic_without_prompt_or_lines(self):
        errs = self.errors_for(GOOD + "\n## MPM_MQ_Empty\n")
        self.assertTrue(any("MPM_MQ_Empty" in e and "prompt" in e for e in errs), errs)
        self.assertTrue(any("MPM_MQ_Empty" in e and "no lines" in e for e in errs), errs)

    def test_no_quest_heading(self):
        errs = self.errors_for(GOOD.replace("# Quest: MPM_MQ_Quest", "# Luna's talk"))
        self.assertTrue(any("Quest" in e for e in errs), errs)

    def test_conditions_before_any_line(self):
        bad = GOOD.replace("> Player: Who are you?\n", "> Player: Who are you?\nwhen: stage 10\n")
        self.assertTrue(any("before" in e for e in self.errors_for(bad)))

    def test_bad_editor_id(self):
        errs = self.errors_for(GOOD.replace("## MPM_MQ_ShelurHello", "## MPM MQ Shelur Hello"))
        self.assertTrue(any("editor ID" in e for e in errs), errs)

    def test_stage_out_of_range(self):
        errs = self.errors_for(GOOD.replace("then: stage 40", "then: stage 70000"))
        self.assertTrue(any("70000" in e for e in errs), errs)

    def test_letters_a_plugin_cant_hold(self):
        errs = self.errors_for(GOOD.replace("Leave me be.", "Оставь меня."))
        self.assertTrue(any("letters" in e for e in errs), errs)

    def test_stray_text_inside_a_topic(self):
        bad = GOOD.replace("Luna: I told you already.", "Luna said she told you already.")
        self.assertTrue(self.errors_for(bad))

    def test_speaker_without_voice_type(self):
        bad = GOOD.replace("| Shelur | MPM_MQ_Shelur | FemaleOrc |", "| Shelur | MPM_MQ_Shelur | |")
        self.assertTrue(any("voice type" in e for e in self.errors_for(bad)))

    def test_every_problem_has_its_line(self):
        problems = read(GOOD.replace("when: stage 20-30", "when: stgae 20-30"))[1]
        self.assertEqual(GOOD.splitlines()[problems[0].line - 1], "when: stage 20-30")


GREETING = """
## MPM_MQ_Hellos (greeting)

Luna: You came back.
when: stage 40

Shelur: Hm.
"""


class Greetings(unittest.TestCase):
    """A greeting (a Hello topic): said when the player starts talking to someone. It has no prompt."""

    def test_a_greeting_topic(self):
        d, problems = read(GOOD + GREETING)
        self.assertEqual(messages(problems), [])
        t = d.topics[-1]
        self.assertEqual((t.editor_id, t.greeting, t.prompt), ("MPM_MQ_Hellos", True, ""))
        self.assertEqual([x.speaker for x in t.lines], ["Luna", "Shelur"])
        self.assertFalse(d.topics[0].greeting)

    def test_a_greeting_has_no_prompt(self):
        errs = messages(read(GOOD + GREETING.replace("\nLuna: You", "> Player: Hello?\nLuna: You"))[1])
        self.assertTrue(any("greeting" in e and "prompt" in e for e in errs), errs)

    def test_one_greeting_topic_a_quest(self):
        two = GREETING + GREETING.replace("MPM_MQ_Hellos", "MPM_MQ_MoreHellos")
        errs = messages(read(GOOD + two)[1])
        self.assertTrue(any("MPM_MQ_MoreHellos" in e and "one greeting" in e for e in errs), errs)

    def test_one_greeting_topic_a_quest_across_files(self):
        folder = tempfile.mkdtemp(prefix="mpm-dialogue-")
        write(os.path.join(folder, "a.md"), (GOOD + GREETING).encode())
        other = GOOD.replace("MPM_MQ_LunaAskScroll", "MPM_MQ_A").replace("MPM_MQ_ShelurHello", "MPM_MQ_B")
        write(os.path.join(folder, "b.md"), (other + GREETING.replace("MPM_MQ_Hellos", "MPM_MQ_H2")).encode())
        _, problems = dialogue.check_folder(folder)
        self.assertTrue(any("MPM_MQ_H2" in t and "one greeting" in t for t in messages(problems)),
                        [p.text for p in problems])

    def test_an_unknown_word_after_the_topic(self):
        errs = messages(read(GOOD + GREETING.replace("(greeting)", "(greting)"))[1])
        self.assertTrue(any("greting" in e for e in errs), errs)


WHISPERS = """
## MPM_MQ_NightWhisper (whisper)

Luna: Who reads the Lamp? (whispered)
when: stage 20

## MPM_MQ_MarshDream (dream)

Luna: The water is still.
Luna: The moons are in it.
when: stage 30

Shelur: Wake up.
then: stage 40
"""


class Whispers(unittest.TestCase):
    """Feature 18: lines said outside a conversation. A whisper is one line in the player's head; a dream
    is several, one after the other, on a black screen. Both are said when the quest reaches a stage."""

    def test_a_whisper_and_a_dream(self):
        d, problems = read(GOOD + WHISPERS)
        self.assertEqual(messages(problems), [])
        whisper, dream = d.topics[-2:]
        self.assertEqual((whisper.editor_id, whisper.outside, whisper.stage, whisper.prompt),
                         ("MPM_MQ_NightWhisper", "whisper", 20, ""))
        self.assertEqual(whisper.lines[0].responses[0].note, "whispered")
        self.assertEqual((dream.outside, dream.stage), ("dream", 30))
        self.assertEqual([x.speaker for x in dream.lines], ["Luna", "Shelur"])
        self.assertEqual([len(x.responses) for x in dream.lines], [2, 1])
        self.assertEqual(dream.lines[-1].then_stage, 40)
        # the 'when: stage' is when it is said, not a condition of its line
        self.assertEqual(dream.lines[0].conditions, [])
        self.assertEqual(d.topics[0].outside, "")

    def refused(self, old, new, *words):
        errs = messages(read(GOOD + WHISPERS.replace(old, new, 1))[1])
        self.assertTrue(any(all(w in e for w in words) for e in errs), errs)

    def test_it_has_no_prompt(self):
        self.refused("\nLuna: Who reads", "> Player: Hello?\nLuna: Who reads", "whisper", "prompt")

    def test_a_whisper_is_one_line(self):
        self.refused("when: stage 20\n", "when: stage 20\n\nShelur: Hush.\n", "MPM_MQ_NightWhisper", "one line")

    def test_it_needs_the_stage_it_is_said_at(self):
        self.refused("when: stage 20\n", "", "MPM_MQ_NightWhisper", "when: stage")

    def test_only_one_stage_says_it(self):
        self.refused("when: stage 20\n", "when: stage 20-30\n", "when: stage 20")
        self.refused("when: stage 20\n", "when: stage 20, global MPM_MQ_ActiveCompanion = 1\n", "when: stage 20")

    def test_when_belongs_to_the_first_line(self):
        self.refused("Shelur: Wake up.\n", "Shelur: Wake up.\nwhen: stage 35\n", "first line")

    def test_then_belongs_to_the_last_line(self):
        self.refused("when: stage 30\n", "when: stage 30\nthen: stage 35\n", "last line")

    def test_no_flags_and_no_vanilla_voice(self):
        self.refused("when: stage 20\n", "when: stage 20\nflags: once\n", "flags")
        self.refused("when: stage 20\n", "when: stage 20\nvoice: vanilla 0E0D45:Skyrim.esm\n", "vanilla")

    def test_an_actor_or_ai_voice_is_fine(self):
        d, problems = read(GOOD + WHISPERS.replace("when: stage 20\n", "when: stage 20\nvoice: ai\n"))
        self.assertEqual(messages(problems), [])
        self.assertEqual(d.topics[-2].lines[0].voice, "ai")


class AcrossFiles(unittest.TestCase):
    def test_same_topic_twice(self):
        folder = tempfile.mkdtemp(prefix="mpm-dialogue-")
        write(os.path.join(folder, "a.md"), GOOD.encode())
        write(os.path.join(folder, "b.md"), GOOD.replace("MPM_MQ_LunaAskScroll", "MPM_MQ_Other").encode())
        _, problems = dialogue.check_folder(folder)
        self.assertTrue(any("MPM_MQ_ShelurHello" in p.text and "twice" in p.text for p in problems
                            if p.level == "error"), [p.text for p in problems])

    def test_unused_speaker_is_a_note(self):
        folder = tempfile.mkdtemp(prefix="mpm-dialogue-")
        write(os.path.join(folder, "a.md"), GOOD.replace("| Shelur |", "| Shelur |").replace(
            "## MPM_MQ_ShelurHello", "## MPM_MQ_LunaHello").replace("Shelur: An old", "Luna: An old").encode())
        _, problems = dialogue.check_folder(folder)
        self.assertEqual(messages(problems), [])
        self.assertTrue(any("Shelur" in t for t in messages(problems, "info")))


class Command(unittest.TestCase):
    def run_check(self, folder):
        args = argparse.Namespace(action="check", mod=folder)
        with redirect_stdout(io.StringIO()) as buf:
            code = dialogue_command.run(args, config.Config())
        return code, buf.getvalue()

    def a_mod(self, text):
        folder = tempfile.mkdtemp(prefix="mpm-dlgmod-")
        os.makedirs(os.path.join(folder, "mod"))
        write(os.path.join(folder, "dialogue", "luna.md"), text.encode())
        return folder

    def test_good_text(self):
        code, out = self.run_check(self.a_mod(GOOD))
        self.assertEqual(code, 0, out)
        self.assertIn("2 topic(s), 3 line(s)", out)
        self.assertTrue(out.rstrip().splitlines()[-1].startswith("Dialogue ok"), out)

    def test_problems_with_file_and_line(self):
        code, out = self.run_check(self.a_mod(GOOD.replace("when: stage 20-30", "when: stgae 20-30")))
        self.assertEqual(code, 1, out)
        self.assertIn("luna.md:15", out)

    def test_no_dialogue_folder(self):
        folder = tempfile.mkdtemp(prefix="mpm-dlgmod-")
        os.makedirs(os.path.join(folder, "mod"))
        code, out = self.run_check(folder)
        self.assertEqual(code, 2, out)
        self.assertIn("Refused:", out)
        self.assertIn("dialogue", out)


if __name__ == "__main__":
    unittest.main()
