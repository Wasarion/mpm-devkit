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
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, dialogue, dialogue_build, stages, whispers  # noqa: E402
from mpm.commands import dialogue as dialogue_command  # noqa: E402
from helpers import write  # noqa: E402
from test_dialogue import GOOD, WHISPERS  # noqa: E402
from test_dialogue_build import PLUGIN, a_text, read, topic_dir  # noqa: E402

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


ALIASES = """
## Aliases

| Alias | Fill | Flags | Packages |
|---|---|---|---|
| Luna | MPM_MQ_LunaRef | essential, quest object | MPM_MQ_LunaFollow, 0317C8:Skyrim.esm |
| Player | player | | |
| Elder | unique MPM_MQ_Elder | optional | |
"""


class StartAndAliases(unittest.TestCase):
    """Plan step 15a: the quest's start, its journal tab and its aliases, written above or below the table."""

    def test_start_type_and_aliases(self):
        text = STAGES.replace("Name: The Last Dusk\n", "Name: The Last Dusk\nType: main\nStart: game start, once\n")
        s, problems = parse(text + ALIASES)
        self.assertEqual(errors(problems), [])
        self.assertEqual((s.type, s.start, s.once), ("MainQuest", "game", True))
        self.assertEqual(len(s.stages), 7)
        self.assertEqual([(a.name, a.fill_kind, a.fill, a.flags, a.packages) for a in s.aliases], [
            ("Luna", "ref", "MPM_MQ_LunaRef", ["QuestObject", "Essential"],
             ["MPM_MQ_LunaFollow", "0317C8:Skyrim.esm"]),
            ("Player", "player", "", [], []),
            ("Elder", "unique", "MPM_MQ_Elder", ["Optional"], [])])

    def test_left_out_they_stay_as_the_ck_has_them(self):
        s, _ = parse()
        self.assertEqual((s.type, s.start, s.once, s.aliases), (None, None, None, None))

    def test_start_words(self):
        for words, want in (("when a stage is set", ("stage", False)), ("game start", ("game", False)),
                            ("Game start, once", ("game", True)), ("when a stage is set, once", ("stage", True))):
            s, problems = parse(STAGES.replace("Name: The Last Dusk\n", f"Name: The Last Dusk\nStart: {words}\n"))
            self.assertEqual(errors(problems), [], words)
            self.assertEqual((s.start, s.once), want, words)

    def test_mistakes(self):
        cases = [("Start: tomorrow\n", "Start"), ("Type: epic\n", "Type"),
                 ]
        for line, word in cases:
            _, problems = parse(STAGES.replace("Name: The Last Dusk\n", "Name: The Last Dusk\n" + line))
            self.assertTrue(any(word in e for e in errors(problems)), (line, errors(problems)))
        for bad, word in (("| Luna | MPM_MQ_LunaRef | essential, sparkly | |", "sparkly"),
                          ("| Luna | MPM_MQ_LunaRef | essential, protected | |", "protected"),
                          ("| Luna | not an id | | |", "not an id"),
                          ("| Lu na | MPM_MQ_LunaRef | | |", "Lu na"),
                          ("| Player | MPM_MQ_LunaRef | | |", "twice"),
                          ("| Luna | MPM_MQ_LunaRef | | bad pkg |", "bad pkg")):
            text = STAGES + ALIASES.replace("| Luna | MPM_MQ_LunaRef | essential, quest object | "
                                            "MPM_MQ_LunaFollow, 0317C8:Skyrim.esm |", bad)
            _, problems = parse(text)
            self.assertTrue(any(word in e for e in errors(problems)), (bad, errors(problems)))
        _, problems = parse(STAGES + "\n## Scenes\n")
        self.assertTrue(errors(problems))

    def test_about(self):
        s, _ = parse(STAGES.replace("Name: The Last Dusk\n", "Name: The Last Dusk\nStart: game start\nType: misc\n"))
        self.assertEqual(stages.about(s), "starts with a new game; misc quest")
        self.assertEqual(stages.about(parse()[0]), "")

    def test_short_alias_tables(self):
        s, problems = parse(STAGES + "\n## Aliases\n\n| Alias | Fill |\n|---|---|\n| Luna | MPM_MQ_LunaRef |\n")
        self.assertEqual(errors(problems), [])
        self.assertEqual([(a.name, a.flags, a.packages) for a in s.aliases], [("Luna", [], [])])
        s, problems = parse(STAGES + "\n## Aliases\n\nNone yet.\n")
        self.assertEqual(errors(problems), [])
        self.assertEqual(s.aliases, [])


MARKED = """# Quest: MPM_MQ_Quest
Name: The Last Dusk

| Stage | What happens | Journal | Objective | Marker | Ends |
|---|---|---|---|---|---|
| 10 | Reads the book | I read it. | Learn more about the Dusk Wing | | |
| 20 | The dream | I dreamed. | Find the place from the dream | Morthal | |
| 30 | Morthal | | Meet Luna and Solvig | Luna, Solvig | |
| 200 | The end | I helped Luna. | | | complete |

## Aliases

| Alias | Fill |
|---|---|
| Luna | MPM_MQ_LunaRef |
| Solvig | MPM_MQ_SolvigRef |
| Morthal | 0A1B2C:Skyrim.esm |
"""


class Markers(unittest.TestCase):
    """Plan step 16: an objective's marker (its target): the aliases the compass and the map point at."""

    def test_the_marker_column(self):
        s, problems = parse(MARKED)
        self.assertEqual(errors(problems), [])
        self.assertEqual([(x.index, x.markers) for x in s.stages],
                         [(10, []), (20, ["Morthal"]), (30, ["Luna", "Solvig"]), (200, [])])
        self.assertEqual(s.stages[-1].ends, "complete")

    def test_without_the_column_the_quests_own_markers_stay(self):
        s, _ = parse()
        self.assertEqual({x.markers for x in s.stages if x.objective}, {None})

    def test_the_optional_columns_in_either_order(self):
        text = MARKED.replace("| Marker | Ends |", "| Ends | Marker |") \
                     .replace("| Morthal | |", "| | Morthal |").replace("| Luna, Solvig | |", "| | Luna, Solvig |")                      .replace("| | complete |", "| complete | |")
        s, problems = parse(text)
        self.assertEqual(errors(problems), [])
        self.assertEqual([(x.index, x.markers, x.ends) for x in s.stages][1:],
                         [(20, ["Morthal"], ""), (30, ["Luna", "Solvig"], ""), (200, [], "complete")])

    def test_mistakes(self):
        for old, new, word in (
                ("| I helped Luna. | | | complete |", "| I helped Luna. | | Luna | complete |", "objective"),
                ("| Morthal | |", "| Mor thal | |", "Mor thal"),
                ("| Marker | Ends |", "| Marker | Marker |", "twice"),
                ("| Marker | Ends |", "| Marker | Sparkle |", "Sparkle"),
                ("| Luna, Solvig |", "| Luna, Luna |", "twice")):
            _, problems = parse(MARKED.replace(old, new))
            self.assertTrue(any(word in e for e in errors(problems)), (new, errors(problems)))

    def test_a_marker_the_alias_table_hasnt_gets_a_note(self):
        # it may be an alias made in the CK (filled by conditions, say): the build looks for it there
        _, problems = parse(MARKED.replace("| Morthal | 0A1B2C:Skyrim.esm |\n", ""))
        self.assertEqual(errors(problems), [])
        self.assertTrue(any("Morthal" in p.text and p.level == "info" for p in problems), problems)


LAMP = "Moth Priest - What the Lamp Saw.esp"
READ = "When read: MPM_BookWhatTheLampSaw sets stage 10\n"


def with_header(text, line):
    return text.replace("Name: The Last Dusk\n", "Name: The Last Dusk\n" + line)


class WhenRead(unittest.TestCase):
    """Plan step 15b: reading a book sets a stage (and so starts the quest)."""

    def test_a_book_sets_a_stage(self):
        s, problems = parse(with_header(STAGES, READ + f"When read: 000801:{LAMP} sets stage 20\n"))
        self.assertEqual(errors(problems), [])
        self.assertEqual([(r.book, r.stage) for r in s.read_starts],
                         [("MPM_BookWhatTheLampSaw", 10), (f"000801:{LAMP}", 20)])
        self.assertEqual(stages.about(s), f"stage 10 when MPM_BookWhatTheLampSaw is read; stage 20 when 000801:{LAMP} is read")

    def test_mistakes(self):
        for line, word in (("When read: MPM_BookWhatTheLampSaw\n", "When read"),
                           ("When read: a book sets stage 10\n", "When read"),
                           ("When read: MPM_BookWhatTheLampSaw sets stage 15\n", "15"),
                           (READ + READ, "twice")):
            _, problems = parse(with_header(STAGES, line))
            self.assertTrue(any(word in e for e in errors(problems)), (line, errors(problems)))


TRIGGERS = ("When time: 20:00 to 05:00, after stage 10, sets stage 20\n"
            "When sleep: after stage 20, sets stage 30\n"
            "When days: 3 after stage 10, sets stage 40\n")


class WhenTimeSleepDays(unittest.TestCase):
    """Plan feature 17: a time of day, the player's sleep, or days passing set a stage."""

    def test_the_three_lines(self):
        s, problems = parse(with_header(STAGES, TRIGGERS))
        self.assertEqual(errors(problems), [])
        self.assertEqual([(t.kind, t.after, t.stage) for t in s.triggers],
                         [("time", 10, 20), ("sleep", 20, 30), ("days", 10, 40)])
        night = s.triggers[0]
        self.assertEqual((night.start, night.end, night.line), (20.0, 5.0, 3))
        self.assertEqual(s.triggers[2].days, 3.0)
        self.assertEqual(stages.about(s), "stage 20 between 20:00 and 05:00 after stage 10; stage 30 when the "
                                          "player sleeps after stage 20; stage 40 3 days after stage 10")

    def test_the_words_may_be_written_more_freely(self):
        s, problems = parse(with_header(STAGES, "when Time: 9:30 to 14:00 after stage 10 sets stage 20\n"
                                                "When days: 1.5 days after stage 10 sets stage 40\n"))
        self.assertEqual(errors(problems), [])
        self.assertEqual((s.triggers[0].start, s.triggers[0].end), (9.5, 14.0))
        self.assertEqual(s.triggers[1].days, 1.5)
        self.assertIn("stage 20 between 09:30 and 14:00 after stage 10", stages.about(s))
        self.assertIn("stage 40 1.5 days after stage 10", stages.about(s))

    def test_mistakes(self):
        for line, word in (("When time: 20:00 after stage 10 sets stage 20\n", "When time"),
                           ("When time: 25:00 to 05:00 after stage 10 sets stage 20\n", "25:00"),
                           ("When time: 20:00 to 20:00 after stage 10 sets stage 20\n", "the same"),
                           ("When sleep: sets stage 20\n", "When sleep"),
                           ("When days: after stage 10 sets stage 40\n", "When days"),
                           ("When days: 0 after stage 10 sets stage 40\n", "more than 0"),
                           ("When sleep: after stage 15 sets stage 20\n", "15"),
                           ("When sleep: after stage 10 sets stage 25\n", "25"),
                           ("When sleep: after stage 20 sets stage 10\n", "after stage 20"),
                           ("When it rains: after stage 10 sets stage 20\n", "When read, When time")):
            _, problems = parse(with_header(STAGES, line))
            self.assertTrue(any(word in e for e in errors(problems)), (line, errors(problems)))


class TriggerScript(unittest.TestCase):
    def test_none_without_the_lines(self):
        self.assertIsNone(stages.trigger_script(parse()[0]))

    def test_the_script(self):
        s, _ = parse(with_header(STAGES, TRIGGERS))
        name, source = stages.trigger_script(s)
        self.assertEqual(name, "MPM_MQ_Quest_Triggers")
        self.assertTrue(source.startswith(f"Scriptname {name} extends Quest\n"))
        self.assertIn("\tRegisterForSleep()\n\tLook()\nEndFunction", source)
        # the game wakes it in game hours, the way vanilla quests wait (MGCollegeLecturesQuestScript)
        self.assertIn("Event OnUpdateGameTime()\n\tLook()\nEndEvent", source)
        self.assertIn("\tIf wait > 0.0\n\t\tRegisterForSingleUpdateGameTime(wait)\n\tEndIf", source)
        # days: counted from when the script first sees the stage done; it sleeps until then
        self.assertIn("Float Since10 = -1.0", source)
        self.assertIn("\t\tIf GetStageDone(10) && GetStage() < 40\n\t\t\tIf Since10 < 0.0\n\t\t\t\tSince10 = now\n"
                      "\t\t\tEndIf\n\t\t\tleft = (Since10 + 3.0 - now) * 24.0\n\t\t\tIf left <= 0.0\n"
                      "\t\t\t\tSetStage(40)\n\t\t\t\tagain = True\n\t\t\tElse\n\t\t\t\twait = Sooner(wait, left)\n",
                      source)
        # a time of day that runs past midnight; outside it, the script sleeps until it starts
        self.assertIn("\t\tIf GetStageDone(10) && GetStage() < 20\n\t\t\tIf hour >= 20.0 || hour < 5.0\n"
                      "\t\t\t\tSetStage(20)\n\t\t\t\tagain = True\n\t\t\tElse\n"
                      "\t\t\t\twait = Sooner(wait, HoursUntil(hour, 20.0))\n", source)
        self.assertIn("\t\t; When time: 20:00 to 05:00, after stage 10, sets stage 20\n", source)
        # sleep
        self.assertIn("Event OnSleepStop(Bool abInterrupted)\n\t; When sleep: after stage 20, sets stage 30\n"
                      "\tIf GetStageDone(20) && GetStage() < 30\n\t\tSetStage(30)\n", source)

    def test_the_watch_needs_no_skse_and_no_real_time_clock(self):
        s, _ = parse(with_header(STAGES, TRIGGERS))
        _, source = stages.trigger_script(s)
        for word in ("UI.", "Quiet", "RegisterForSingleUpdate(", "Event OnUpdate()", "IsInMenuMode"):
            self.assertNotIn(word, source)

    def test_a_time_within_one_day(self):
        s, _ = parse(with_header(STAGES, "When time: 09:30 to 14:00 after stage 10 sets stage 20\n"))
        _, source = stages.trigger_script(s)
        self.assertIn("If hour >= 9.5 && hour < 14.0\n", source)
        self.assertIn("HoursUntil(hour, 9.5)", source)
        self.assertNotIn("RegisterForSleep", source)
        self.assertNotIn("OnSleepStop", source)

    def test_sleep_alone_needs_no_watching_every_few_seconds(self):
        s, _ = parse(with_header(STAGES, "When sleep: after stage 20 sets stage 30\n"))
        _, source = stages.trigger_script(s)
        self.assertNotIn("RegisterForSingleUpdate", source)
        self.assertNotIn("OnUpdate", source)
        self.assertNotIn("Look()", source)

    def test_the_stages_waited_for_start_the_watch(self):
        s, _ = parse(with_header(STAGES, TRIGGERS))
        _, source, fragments = stages.fragment_script(s, 0x800)
        watch = "MPM_MQ_Quest_Triggers kmyQuest = __temp as MPM_MQ_Quest_Triggers\nkmyQuest.Watch()"
        for stage in (10, 20):
            part = source.split(";BEGIN FRAGMENT " + dict(fragments)[stage], 1)[1].split(";END FRAGMENT", 1)[0]
            self.assertIn(watch, part)
        part = source.split(";BEGIN FRAGMENT " + dict(fragments)[30], 1)[1].split(";END FRAGMENT", 1)[0]
        self.assertNotIn(watch, part)

    def test_a_stage_waited_for_gets_a_fragment_of_its_own(self):
        s, _ = parse(with_header(STAGES, "When sleep: after stage 40 sets stage 50\n"))
        _, source, fragments = stages.fragment_script(s, 0x800)
        self.assertIn(40, dict(fragments))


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

    def test_the_trigger_script_goes_on_the_quest(self):
        t = a_text()
        r = self.build(t, stages_text=with_header(STAGES, TRIGGERS), dialogue_text=None)
        self.assertEqual(r.errors, [])
        _, q = self.quest(t)
        qf = f"QF_MPM_MQ_Quest_00{r.ids['MPM_MQ_Quest']}"
        # in the order Spriggit writes them back (seen 6 Dec)
        self.assertIn(f"VirtualMachineAdapter:\n  Scripts:\n  - Name: MPM_MQ_Quest_Triggers\n  - Name: {qf}\n"
                      f"  FileName: {qf}\n  Fragments:\n", q)
        self.assertIn("MPM_MQ_Quest_Triggers", r.scripts)
        # built again (the quest has both scripts now), and then without the lines: the script goes
        r = self.build(t, stages_text=with_header(STAGES, TRIGGERS), dialogue_text=None)
        self.assertEqual(r.errors, [])
        r = self.build(t, dialogue_text=None)
        self.assertEqual(r.errors, [])
        _, q = self.quest(t)
        self.assertNotIn("MPM_MQ_Quest_Triggers", q)
        self.assertNotIn("MPM_MQ_Quest_Triggers", r.scripts)

    def with_records(self, quest=None):
        extra = {f"Packages/MPM_MQ_LunaFollow - 000D70_{PLUGIN}.yaml":
                 f"FormKey: 000D70:{PLUGIN}\nEditorID: MPM_MQ_LunaFollow\n",
                 f"Npcs/MPM_MQ_Elder - 000D71_{PLUGIN}.yaml": f"FormKey: 000D71:{PLUGIN}\nEditorID: MPM_MQ_Elder\n",
                 # Luna's reference sits in a vanilla cell, inside Spriggit's Worldspaces folder
                 "Worldspaces/Tamriel - 00003C_Skyrim.esm/RecordData.yaml": "FormKey: 00003C:Skyrim.esm\n",
                 "Worldspaces/Tamriel - 00003C_Skyrim.esm/a/b/MorthalExterior01 - 00A1B2_Skyrim.esm/Temporary/"
                 f"MPM_MQ_LunaRef - 000D64_{PLUGIN}.yaml": f"FormKey: 000D64:{PLUGIN}\nEditorID: MPM_MQ_LunaRef\n"}
        if quest:
            extra[f"Quests/MPM_MQ_Quest - 000900_{PLUGIN}.yaml"] = quest
        return a_text(extra=extra)

    def test_start_type_and_aliases_in_the_quest(self):
        t = self.with_records()
        text = STAGES.replace("Name: The Last Dusk\n", "Name: The Last Dusk\nType: main\nStart: game start, once\n")
        r = self.build(t, stages_text=text + ALIASES, dialogue_text=None)
        self.assertEqual(r.errors, [])
        _, q = self.quest(t)
        self.assertIn("Flags:\n- StartGameEnabled\n- RunOnce\n", q)
        self.assertIn("Type: MainQuest\n", q)
        self.assertIn("NextAliasID: 3\nAliases:\n"
                      "- Name: Luna\n  Flags:\n  - QuestObject\n  - Essential\n"
                      f"  ForcedReference: 000D64:{PLUGIN}\n"
                      f"  PackageData:\n  - 000D70:{PLUGIN}\n  - 0317C8:Skyrim.esm\n  VoiceTypes: Null\n"
                      "- ID: 1\n  Name: Player\n  Flags: []\n  ForcedReference: 000014:Skyrim.esm\n  VoiceTypes: Null\n"
                      f"- ID: 2\n  Name: Elder\n  Flags:\n  - Optional\n  UniqueActor: 000D71:{PLUGIN}\n"
                      "  VoiceTypes: Null\n", q)
        keys = [line.split(":")[0] for line in q.splitlines() if line and not line.startswith((" ", "-"))]
        self.assertEqual(keys, ["FormKey", "EditorID", "VirtualMachineAdapter", "Name", "Flags", "Type", "Stages",
                                "Objectives", "NextAliasID", "Aliases"])

    def test_the_ck_aliases_keep_their_ids_and_the_others_stay(self):
        # a dialogue condition or a script property names an alias by its ID: rebuilding must not change it
        quest = (f"FormKey: 000900:{PLUGIN}\nEditorID: MPM_MQ_Quest\nFlags:\n- AllowRepeatedStages\n- RunOnce\n"
                 "Stages:\n- Index: 5\nNextAliasID: 6\nAliases:\n"
                 "- Name: Thief\n  Flags: []\n  Conditions:\n  - MutagenObjectType: ConditionFloat\n  VoiceTypes: Null\n"
                 "- ID: 4\n  Name: Luna\n  Flags: []\n  ForcedReference: 000AAA:Skyrim.esm\n  VoiceTypes: Null\n")
        t = self.with_records(quest)
        text = STAGES.replace("Name: The Last Dusk\n", "Name: The Last Dusk\nStart: when a stage is set\n")
        r = self.build(t, stages_text=text + ALIASES, dialogue_text=None)
        self.assertEqual(r.errors, [])
        _, q = self.quest(t)
        self.assertIn("Flags:\n- AllowRepeatedStages\nStages:", q)     # RunOnce gone: not "once"; the rest kept
        self.assertIn("NextAliasID: 8\nAliases:\n"
                      "- Name: Thief\n  Flags: []\n  Conditions:\n  - MutagenObjectType: ConditionFloat\n"
                      "  VoiceTypes: Null\n"
                      "- ID: 4\n  Name: Luna\n  Flags:\n  - QuestObject\n  - Essential\n", q)
        self.assertIn("- ID: 6\n  Name: Player\n", q)
        self.assertIn("- ID: 7\n  Name: Elder\n", q)
        self.assertNotIn("000AAA", q)
        self.assertTrue(any("Thief" in n for n in r.notes), r.notes)

    # Plan step 16: objective markers. Spriggit writes an objective's targets after its text, as alias IDs
    # (HearthFires.esm's quests, 6 Dec: "  Targets:\n  - AliasID: 19"; an ID of 0 is left out: "  - {}").
    MARKED = (STAGES.replace("| Objective | Ends |\n|---|---|---|---|---|",
                             "| Objective | Marker | Ends |\n|---|---|---|---|---|---|")
              .replace("| Learn more about the Dusk Wing |", "| Learn more about the Dusk Wing | |")
              .replace("| Find the place from the dream |", "| Find the place from the dream | Luna |")
              .replace("| Find Luna |", "| Find Luna | Player, Elder |")
              .replace("| Luna gets the book | | |", "| Luna gets the book | | | |")
              .replace("| Luna asks for help | | |", "| Luna asks for help | | | |")
              .replace("| Not started | | |", "| Not started | | | |").replace("| complete |", "| | complete |"))

    def objectives(self, q):
        return q[q.index("Objectives:"):q.index("NextAliasID")]

    def test_objective_markers_point_at_aliases(self):
        t = self.with_records()
        r = self.build(t, stages_text=self.MARKED + ALIASES, dialogue_text=None)
        self.assertEqual(r.errors, [])
        _, q = self.quest(t)
        self.assertEqual(self.objectives(q),
                         'Objectives:\n- Index: 10\n  Flags: []\n  DisplayText:\n    TargetLanguage: English\n'
                         '    Value: "Learn more about the Dusk Wing"\n'
                         '- Index: 20\n  Flags: []\n  DisplayText:\n    TargetLanguage: English\n'
                         '    Value: "Find the place from the dream"\n  Targets:\n  - {}\n'
                         '- Index: 30\n  Flags: []\n  DisplayText:\n    TargetLanguage: English\n'
                         '    Value: "Find Luna"\n  Targets:\n  - AliasID: 1\n  - AliasID: 2\n')

    CK_QUEST = (f"FormKey: 000900:{PLUGIN}\nEditorID: MPM_MQ_Quest\nStages:\n- Index: 5\n"
                "Objectives:\n- Index: 20\n  Flags: []\n  DisplayText:\n    TargetLanguage: English\n"
                '    Value: "Old"\n  Targets:\n  - AliasID: 4\n    Conditions:\n'
                "    - MutagenObjectType: ConditionFloat\n      Data:\n        MutagenObjectType: GetIsIDConditionData\n"
                "  - AliasID: 9\n"
                "NextAliasID: 10\nAliases:\n- ID: 4\n  Name: Luna\n  Flags: []\n  ForcedReference: 000AAA:Skyrim.esm\n"
                "  VoiceTypes: Null\n- ID: 9\n  Name: Thief\n  Flags: []\n  VoiceTypes: Null\n")

    def test_without_the_marker_column_the_ck_markers_stay(self):
        t = self.with_records(self.CK_QUEST)
        r = self.build(t, dialogue_text=None)
        self.assertEqual(r.errors, [])
        _, q = self.quest(t)
        self.assertIn('    Value: "Find the place from the dream"\n  Targets:\n  - AliasID: 4\n    Conditions:\n'
                      "    - MutagenObjectType: ConditionFloat\n      Data:\n"
                      "        MutagenObjectType: GetIsIDConditionData\n  - AliasID: 9\n- Index: 30\n", q)

    def test_the_marker_column_replaces_them_keeping_a_markers_conditions(self):
        # the same alias keeps the conditions the CK gave its marker; a marker the table doesn't name goes
        t = self.with_records(self.CK_QUEST)
        r = self.build(t, stages_text=self.MARKED + ALIASES, dialogue_text=None)
        self.assertEqual(r.errors, [])
        _, q = self.quest(t)
        self.assertIn('    Value: "Find the place from the dream"\n  Targets:\n  - AliasID: 4\n    Conditions:\n'
                      "    - MutagenObjectType: ConditionFloat\n      Data:\n"
                      "        MutagenObjectType: GetIsIDConditionData\n- Index: 30\n", q)
        self.assertIn('    Value: "Find Luna"\n  Targets:\n  - AliasID: 10\n  - AliasID: 11\n', q)
        self.assertTrue(any("Thief" in n and "marker" in n for n in r.notes), r.notes)

    def test_a_marker_the_quest_hasnt(self):
        t = self.with_records()
        r = self.build(t, stages_text=self.MARKED.replace("| Player, Elder |", "| Player, Ghost |") + ALIASES,
                       dialogue_text=None)
        self.assertTrue(any("Ghost" in e and "alias" in e for e in r.errors), r.errors)

    def test_an_alias_fill_that_isnt_there(self):
        t = a_text()
        r = self.build(t, stages_text=STAGES + ALIASES, dialogue_text=None)
        self.assertTrue(any("MPM_MQ_LunaRef" in e for e in r.errors), r.errors)
        self.assertTrue(any("MPM_MQ_LunaFollow" in e for e in r.errors), r.errors)

    def test_a_form_key_from_a_plugin_that_isnt_a_master(self):
        t = self.with_records()
        text = STAGES + ALIASES.replace("0317C8:Skyrim.esm", "000800:Moth Priest - What the Lamp Saw.esp")
        r = self.build(t, stages_text=text, dialogue_text=None)
        self.assertTrue(any("What the Lamp Saw" in e and "master" in e for e in r.errors), r.errors)

    # The Lamp Book's book, the way Spriggit writes it in its own plugin's text (shortened).
    BOOK_REL = f"Books/MPM_BookWhatTheLampSaw - 000800_{LAMP}.yaml"
    BOOK = (f"FormKey: 000800:{LAMP}\nEditorID: MPM_BookWhatTheLampSaw\nObjectBounds:\n  First: -6, -9, 0\n"
            "Name:\n  TargetLanguage: English\n  Value: What the Lamp Saw\nKeywords:\n- 0937A2:Skyrim.esm\n"
            "InventoryArt: 0B7E3D:Dawnguard.esm\nValue: 50\n")
    HEAD = ("SpriggitSource:\n  PackageName: Spriggit.Yaml.Skyrim\n  Version: 0.41\n"
            f"ModKey: {PLUGIN}\nGameRelease: SkyrimSE\nModHeader:\n  Flags:\n  - Small\n  Author: SilentSilo45\n"
            "  MasterReferences:\n  - Master: Skyrim.esm\n    FileSize: 0\n  INTV: 1\n")

    def read_build(self, extra=None, stages_text=None, found=True):
        asked = []

        def find_book(book):
            asked.append(book)
            return (self.BOOK_REL, self.BOOK, LAMP) if found else None
        files = {"RecordData.yaml": self.HEAD}
        files.update(extra or {})
        t = a_text(extra=files)
        quests = [parse(stages_text or with_header(STAGES, READ))[0]]
        r = dialogue_build.plan(t, [], {"MPM_MQ_Quest": "000900"}, quests, find_book=find_book)
        dialogue_build.write(t, r)
        return t, r, asked

    def test_a_book_in_another_plugin_gets_the_script_in_an_override(self):
        t, r, asked = self.read_build()
        self.assertEqual(r.errors, [])
        self.assertEqual(asked, ["MPM_BookWhatTheLampSaw"])
        book = read(os.path.join(t, *self.BOOK_REL.split("/")))
        qid = r.ids["MPM_MQ_Quest"]
        self.assertEqual(book, (
            f"FormKey: 000800:{LAMP}\nEditorID: MPM_BookWhatTheLampSaw\n"
            # the game's own script, as Dragonborn.esm's book "Ahzidal's Descent" has it (seen 6 Dec)
            "VirtualMachineAdapter:\n  Scripts:\n  - Name: DefaultOnReadSetQuestStageNotAlias\n    Properties:\n"
            "    - MutagenObjectType: ScriptObjectProperty\n      Name: myQuest\n"
            f"      Object: {qid}:{PLUGIN}\n"
            "    - MutagenObjectType: ScriptIntProperty\n      Name: myStage\n      Data: 10\n"
            "ObjectBounds:\n  First: -6, -9, 0\nName:\n  TargetLanguage: English\n  Value: What the Lamp Saw\n"
            "Keywords:\n- 0937A2:Skyrim.esm\nInventoryArt: 0B7E3D:Dawnguard.esm\nValue: 50\n"))
        # the book's plugin, and every plugin the copied record names, become masters
        head = read(os.path.join(t, "RecordData.yaml"))
        self.assertIn("  MasterReferences:\n  - Master: Skyrim.esm\n    FileSize: 0\n  - Master: Dawnguard.esm\n"
                      f"    FileSize: 0\n  - Master: {LAMP}\n    FileSize: 0\n  INTV: 1\n", head)
        self.assertTrue(any(LAMP in n and "master" in n for n in r.notes), r.notes)
        # the game has the script: nothing of ours to compile or ship for the book
        self.assertEqual([n for n in r.scripts if "Read" in n], [])

    def test_an_override_there_keeps_its_other_scripts_and_ours_is_replaced(self):
        there = (f"FormKey: 000800:{LAMP}\nEditorID: MPM_BookWhatTheLampSaw\nVirtualMachineAdapter:\n  Scripts:\n"
                 "  - Name: defaultDisableHavokOnLoad\n  - Name: DefaultOnReadSetQuestStageNotAlias\n    Properties:\n"
                 f"    - MutagenObjectType: ScriptObjectProperty\n      Name: myQuest\n      Object: 000900:{PLUGIN}\n"
                 "    - MutagenObjectType: ScriptIntProperty\n      Name: myStage\n      Data: 20\n"
                 "ObjectBounds:\n  First: -6, -9, 0\n")
        head = self.HEAD.replace("  INTV: 1\n", f"  - Master: {LAMP}\n    FileSize: 0\n  INTV: 1\n")
        t, r, asked = self.read_build({self.BOOK_REL: there, "RecordData.yaml": head})
        self.assertEqual(r.errors, [])
        self.assertEqual(asked, [])                       # the plugin's own copy is used
        book = read(os.path.join(t, *self.BOOK_REL.split("/")))
        self.assertIn("  Scripts:\n  - Name: defaultDisableHavokOnLoad\n  - Name: DefaultOnReadSetQuestStageNotAlias\n", book)
        self.assertIn("      Data: 10\n", book)
        self.assertNotIn("Data: 20", book)
        self.assertEqual(book.count("DefaultOnReadSetQuestStageNotAlias"), 1)
        self.assertFalse(any("master" in n for n in r.notes), r.notes)

    def test_the_plugins_own_book(self):
        own = f"Books/MPM_MQ_Diary - 000D80_{PLUGIN}.yaml"
        t, r, asked = self.read_build({own: f"FormKey: 000D80:{PLUGIN}\nEditorID: MPM_MQ_Diary\nValue: 5\n"},
                                      with_header(STAGES, "When read: MPM_MQ_Diary sets stage 20\n"))
        self.assertEqual(r.errors, [])
        self.assertEqual(asked, [])
        self.assertIn("      Data: 20\nValue: 5\n", read(os.path.join(t, *own.split("/"))))

    def test_a_book_that_cant_be_found(self):
        _, r, _ = self.read_build(found=False)
        self.assertTrue(any("MPM_BookWhatTheLampSaw" in e and "Copy as override" in e for e in r.errors), r.errors)

    def test_the_line_taken_out_takes_our_script_off(self):
        there = (f"FormKey: 000800:{LAMP}\nEditorID: MPM_BookWhatTheLampSaw\nVirtualMachineAdapter:\n  Scripts:\n"
                 "  - Name: DefaultOnReadSetQuestStageNotAlias\n    Properties:\n"
                 f"    - MutagenObjectType: ScriptObjectProperty\n      Name: myQuest\n      Object: 000900:{PLUGIN}\n"
                 "    - MutagenObjectType: ScriptIntProperty\n      Name: myStage\n      Data: 10\nValue: 50\n")
        t, r, _ = self.read_build({self.BOOK_REL: there}, STAGES)
        self.assertEqual(r.errors, [])
        self.assertEqual(read(os.path.join(t, *self.BOOK_REL.split("/"))),
                         f"FormKey: 000800:{LAMP}\nEditorID: MPM_BookWhatTheLampSaw\nValue: 50\n")
        self.assertTrue(any("MPM_BookWhatTheLampSaw" in n and "xEdit" in n for n in r.notes), r.notes)

    def test_the_first_read_script_is_replaced_by_the_games_own(self):
        # PR #58 put a script of our own on the book; a build now swaps it for the game's
        there = (f"FormKey: 000800:{LAMP}\nEditorID: MPM_BookWhatTheLampSaw\nVirtualMachineAdapter:\n  Scripts:\n"
                 "  - Name: MPM_MQ_Quest_SetStageOnRead\n    Properties:\n"
                 "    - MutagenObjectType: ScriptIntProperty\n      Name: StageToSet\n      Data: 10\nValue: 50\n")
        head = self.HEAD.replace("  INTV: 1\n", f"  - Master: {LAMP}\n    FileSize: 0\n  INTV: 1\n")
        t, r, _ = self.read_build({self.BOOK_REL: there, "RecordData.yaml": head})
        self.assertEqual(r.errors, [])
        book = read(os.path.join(t, *self.BOOK_REL.split("/")))
        self.assertNotIn("MPM_MQ_Quest_SetStageOnRead", book)
        self.assertIn("  - Name: DefaultOnReadSetQuestStageNotAlias\n", book)
        self.assertTrue(any("MPM_MQ_Quest_SetStageOnRead" in n for n in r.notes), r.notes)

    def test_the_games_read_script_for_another_quest_stays(self):
        # the book already sets another quest's stage when read: a record holds that script only once
        there = (f"FormKey: 000800:{LAMP}\nEditorID: MPM_BookWhatTheLampSaw\nVirtualMachineAdapter:\n  Scripts:\n"
                 "  - Name: DefaultOnReadSetQuestStageNotAlias\n    Properties:\n"
                 "    - MutagenObjectType: ScriptObjectProperty\n      Name: myQuest\n      Object: 02667E:Dragonborn.esm\n"
                 "    - MutagenObjectType: ScriptIntProperty\n      Name: myStage\n      Data: 20\nValue: 50\n")
        head = self.HEAD.replace("  INTV: 1\n", f"  - Master: {LAMP}\n    FileSize: 0\n  INTV: 1\n")
        _, r, _ = self.read_build({self.BOOK_REL: there, "RecordData.yaml": head})
        self.assertTrue(any("MPM_BookWhatTheLampSaw" in e and "02667E:Dragonborn.esm" in e for e in r.errors), r.errors)
        # with no 'When read:' line, the build leaves the other quest's script alone
        t, r, _ = self.read_build({self.BOOK_REL: there, "RecordData.yaml": head}, STAGES)
        self.assertEqual(r.errors, [])
        self.assertEqual(read(os.path.join(t, *self.BOOK_REL.split("/"))), there)

    def test_the_quest_id_is_kept_in_ids_json(self):
        t = a_text()
        r = self.build(t, ids={"MPM_MQ_Quest": "000950"})
        self.assertEqual(r.ids["MPM_MQ_Quest"], "000950")


class Whispers(unittest.TestCase):
    """Feature 18, the way vanilla does it (Miraak at the standing stones, Meridia's beacon): each whisper
    and dream is a scene whose actor is an invisible marker brought to the player, and each of its lines
    names the NPC as Speaker, so the game says it in their voice with its own subtitle (seen 6 Dec)."""
    build = Build.build
    quest = Build.quest
    with_records = Build.with_records

    def built(self, dialogue_text=GOOD + WHISPERS, aliases=ALIASES):
        t = self.with_records()
        r = self.build(t, stages_text=STAGES + aliases, dialogue_text=dialogue_text)
        self.assertEqual(r.errors, [])
        return t, r

    def fk(self, r, key):
        return f"{r.ids[key]}:{PLUGIN}"

    def test_a_scene_for_each(self):
        t, r = self.built()
        quest_fk = self.fk(r, "MPM_MQ_Quest")

        def action(index, speaker, voice, phase, topic):
            return (f"- Name: {speaker}\n  ActorID: {voice}\n  Index: {index}\n  Flags: []\n  StartPhase: {phase}\n"
                    f"  EndPhase: {phase}\n  Topic: {self.fk(r, topic)}\n  HeadtrackActorID: -1\n"
                    "  LoopingMax: 10\n  LoopingMin: 1\n  Emotion: Neutral\n  EmotionValue: 0\n")
        phase = "- Name: ''\n  Unused2: {}\n  EditorWidth: 200\n"

        def actor(voice):
            return f"- ID: {voice}\n  Flags: []\n  BehaviorFlags:\n  - DeathEnd\n  - CombatEnd\n  - DialoguePause\n"
        sid = r.ids["MPM_MQ_NightWhisperScene"]
        # the aliases: Luna 0, Player 1, Elder 2 from the table, then the voices
        self.assertEqual(read(os.path.join(t, "Scenes", f"MPM_MQ_NightWhisperScene - {sid}_{PLUGIN}.yaml")),
                         f"FormKey: {sid}:{PLUGIN}\nEditorID: MPM_MQ_NightWhisperScene\nFlags:\n- ShowAllText\n"
                         "Phases:\n" + phase + "Actors:\n" + actor(3) + "Actions:\n"
                         + action(1, "Luna", 3, 0, "MPM_MQ_NightWhisper")
                         + f"Quest: {quest_fk}\nLastActionIndex: 1\nVNAM: 0x03000000030000000300000003000000\n")
        did = r.ids["MPM_MQ_MarshDreamScene"]
        dream = read(os.path.join(t, "Scenes", f"MPM_MQ_MarshDreamScene - {did}_{PLUGIN}.yaml"))
        self.assertIn("Phases:\n" + phase * 2 + "Actors:\n" + actor(3) + actor(4) + "Actions:\n"
                      + action(1, "Luna", 3, 0, "MPM_MQ_MarshDream")
                      + action(2, "Shelur", 4, 1, "MPM_MQ_MarshDream_2") + f"Quest: {quest_fk}\nLastActionIndex: 2\n",
                      dream)

    def test_each_line_is_a_scene_topic_said_in_its_speakers_voice(self):
        t, r = self.built()
        for topic, speaker, text in (("MPM_MQ_NightWhisper", "000801", 'Value: "Who reads the Lamp?"\n'
                                      '  ScriptNotes: "whispered"\n'),
                                     ("MPM_MQ_MarshDream", "000801", 'Value: "The water is still."\n'),
                                     ("MPM_MQ_MarshDream_2", "000802", 'Value: "Wake up."\n')):
            folder = topic_dir(t, topic)
            self.assertEqual(read(os.path.join(folder, "RecordData.yaml")),
                             f"FormKey: {self.fk(r, topic)}\nEditorID: {topic}\nQuest: {self.fk(r, 'MPM_MQ_Quest')}\n"
                             "Category: Scene\nSubtype: Scene\nSubtypeName: SCEN\n")
            [name] = os.listdir(os.path.join(folder, "Responses"))
            line = read(os.path.join(folder, "Responses", name))
            self.assertIn(text, line)
            self.assertTrue(line.startswith(f"FormKey: {name[:6]}:{PLUGIN}\nFlags:\n  Flags:\n  - AudioOutputOverride\n"
                                            "PreviousDialog: Null\nFavorLevel: None\nResponses:\n"), line)
            # whose voice, heard the same anywhere (vanilla's own override, as Miraak's lines have)
            self.assertTrue(line.endswith(f"Speaker: {speaker}:{PLUGIN}\nAudioOutputOverride: 0B5183:Skyrim.esm\n"),
                            line)
            self.assertNotIn("Conditions", line)
            self.assertNotIn("VirtualMachineAdapter", line)     # 'then:' is the script's, after the scene
        self.assertFalse(any("Whisper" in n or "Dream" in n for n in os.listdir(os.path.join(t, "DialogBranches"))))
        self.assertFalse(os.path.isdir(os.path.join(t, "Globals")) and
                         any("Saying" in n for n in os.listdir(os.path.join(t, "Globals"))))

    def test_a_voice_marker_for_each_speaker(self):
        t, r = self.built()
        _, q = self.quest(t)

        def voice(alias_id, speaker, at):
            return (f"- ID: {alias_id}\n  Name: {speaker}WhisperVoice\n  Flags:\n  - UsesStoredText\n"
                    f"  CreateReferenceToObject:\n    Object: 00003B:Skyrim.esm\n    AliasID: {at}\n"
                    f"  DisplayName: {self.fk(r, f'MPM_MQ_Quest_{speaker}Name')}\n  VoiceTypes: Null\n")
        self.assertIn("NextAliasID: 5\n", q)
        self.assertTrue(q.endswith(voice(3, "Luna", 1) + voice(4, "Shelur", 1)), q)   # made at the Player alias
        mid = r.ids["MPM_MQ_Quest_LunaName"]
        self.assertEqual(read(os.path.join(t, "Messages", f"MPM_MQ_Quest_LunaName - {mid}_{PLUGIN}.yaml")),
                         f"FormKey: {mid}:{PLUGIN}\nEditorID: MPM_MQ_Quest_LunaName\n"
                         "Description:\n  TargetLanguage: English\n  Value: Luna\n"
                         "Name:\n  TargetLanguage: English\n  Value: Luna\n"
                         f"INAM: 0x00000000\nQuest: {self.fk(r, 'MPM_MQ_Quest')}\nFlags:\n- MessageBox\n")
        # built again: the same aliases, no new IDs
        again = self.build(t, stages_text=STAGES + ALIASES, dialogue_text=GOOD + WHISPERS, ids=r.ids)
        self.assertEqual(again.errors, [])
        self.assertEqual(again.new, 0)
        _, q2 = self.quest(t)
        self.assertEqual(q2, q)

    def test_a_player_alias_of_its_own_when_the_table_has_none(self):
        t, r = self.built(aliases=ALIASES.replace("| Player | player | | |\n", ""))
        _, q = self.quest(t)
        self.assertIn("- ID: 2\n  Name: WhisperPlayer\n  Flags: []\n  ForcedReference: 000014:Skyrim.esm\n"
                      "  VoiceTypes: Null\n", q)
        self.assertIn("    AliasID: 2\n", q)

    def test_the_script_goes_on_the_quest_with_its_properties(self):
        t, r = self.built()
        _, q = self.quest(t)
        qf = f"QF_MPM_MQ_Quest_00{r.ids['MPM_MQ_Quest']}"
        quest_fk = self.fk(r, "MPM_MQ_Quest")

        def prop(name, value):
            return f"    - MutagenObjectType: ScriptObjectProperty\n      Name: {name}\n      Object: {value}\n"
        self.assertIn("VirtualMachineAdapter:\n  Scripts:\n  - Name: MPM_MQ_Quest_Whispers\n    Properties:\n"
                      + prop("FadeToBlackBackImod", "0F756F:Skyrim.esm")
                      + prop("FadeToBlackHoldImod", "0F756E:Skyrim.esm")
                      + prop("FadeToBlackImod", "0F756D:Skyrim.esm")
                      + prop("LunaWhisperVoice", quest_fk) + "      Alias: 3\n"
                      + prop("MPM_MQ_MarshDreamScene", self.fk(r, "MPM_MQ_MarshDreamScene"))
                      + prop("MPM_MQ_NightWhisperScene", self.fk(r, "MPM_MQ_NightWhisperScene"))
                      + prop("ShelurWhisperVoice", quest_fk) + "      Alias: 4\n"
                      + f"  - Name: {qf}\n  FileName: {qf}\n  Fragments:\n", q)
        self.assertIn("MPM_MQ_Quest_Whispers", r.scripts)
        # the stage's fragment says it
        source = r.scripts[qf]
        for stage, topic in ((20, "MPM_MQ_NightWhisper"), (30, "MPM_MQ_MarshDream")):
            self.assertIn("MPM_MQ_Quest_Whispers whispers = __temp as MPM_MQ_Quest_Whispers\n"
                          f"whispers.Play_{topic}()\n", source)
        # built without them: the script and the voice markers go
        r = self.build(t, stages_text=STAGES + ALIASES, dialogue_text=GOOD, ids=r.ids)
        self.assertEqual(r.errors, [])
        _, q = self.quest(t)
        self.assertNotIn("MPM_MQ_Quest_Whispers", q)
        self.assertNotIn("WhisperVoice", q)
        self.assertNotIn("MPM_MQ_Quest_Whispers", r.scripts)

    def test_a_dream_with_a_line_less_loses_that_lines_topic(self):
        t, r = self.built()
        shorter = WHISPERS.replace("\nShelur: Wake up.\nthen: stage 40\n", "")
        again = self.build(t, stages_text=STAGES + ALIASES, dialogue_text=GOOD + shorter, ids=r.ids)
        self.assertEqual(again.errors, [])
        self.assertFalse(any(n.startswith("MPM_MQ_MarshDream_2 ") for n in os.listdir(os.path.join(t, "DialogTopics"))))
        self.assertTrue(any(n.startswith("MPM_MQ_MarshDream ") for n in os.listdir(os.path.join(t, "DialogTopics"))))
        _, q = self.quest(t)
        self.assertNotIn("ShelurWhisperVoice", q)
        self.assertFalse(any("ShelurName" in n for n in os.listdir(os.path.join(t, "Messages"))))

    def test_the_first_whispers_global_goes(self):
        # PR #61 picked a whisper's line with a global; a plugin built then loses it
        t = self.with_records()
        os.makedirs(os.path.join(t, "Globals"), exist_ok=True)
        with open(os.path.join(t, "Globals", f"MPM_MQ_Quest_Saying - 000D90_{PLUGIN}.yaml"), "w",
                  encoding="utf-8") as f:
            f.write(f"MutagenObjectType: GlobalShort\nFormKey: 000D90:{PLUGIN}\nEditorID: MPM_MQ_Quest_Saying\n")
        r = self.build(t, stages_text=STAGES + ALIASES, dialogue_text=GOOD + WHISPERS)
        self.assertEqual(r.errors, [])
        self.assertFalse(any("Saying" in n for n in os.listdir(os.path.join(t, "Globals"))))
        self.assertTrue(any("MPM_MQ_Quest_Saying" in n for n in r.notes), r.notes)

    def test_a_whisper_needs_the_quests_stage_table(self):
        t = a_text()
        result = dialogue_build.plan(t, [dialogue.parse(GOOD + WHISPERS, "luna.md")[0]], {})
        self.assertTrue(any("MPM_MQ_NightWhisper" in e and "stages.md" in e for e in result.errors), result.errors)

    def test_its_stage_must_be_in_the_table(self):
        d, _ = dialogue.parse(GOOD + WHISPERS.replace("when: stage 20\n", "when: stage 25\n"), "luna.md")
        problems = stages.cross_check([d], [parse()[0]])
        self.assertTrue(any("25" in p.text and p.level == "error" for p in problems), [p.text for p in problems])


class WhisperScript(unittest.TestCase):
    """The Papyrus the whispers and dreams are said with: it brings the voice markers to the player and
    plays the scene (as vanilla's DA09GemScript does for Meridia), a dream inside the FadeToBlack fades
    (as DLC2StandingStoneScript does for Miraak)."""

    def source(self, text=GOOD + WHISPERS):
        d, problems = dialogue.parse(text, "luna.md")
        self.assertEqual([p.text for p in problems if p.level == "error"], [])
        name, source = whispers.script(d.quest, [t for t in d.topics if t.outside])
        self.assertEqual(name, "MPM_MQ_Quest_Whispers")
        return source

    def test_a_whisper(self):
        s = self.source()
        self.assertTrue(s.startswith("Scriptname MPM_MQ_Quest_Whispers extends Quest\n"))
        self.assertIn("Scene Property MPM_MQ_NightWhisperScene Auto\n", s)
        self.assertIn("ReferenceAlias Property LunaWhisperVoice Auto\n", s)
        play = s.split("Function Play_MPM_MQ_NightWhisper()", 1)[1].split("EndFunction", 1)[0]
        self.assertIn("\tWaitForQuiet()\n\tBring(LunaWhisperVoice)\n\tSayScene(MPM_MQ_NightWhisperScene)\n", play)
        self.assertNotIn("Fade", play)

    def test_a_dream_on_a_black_screen(self):
        s = self.source()
        self.assertIn("ImageSpaceModifier Property FadeToBlackImod Auto\n", s)
        play = s.split("Function Play_MPM_MQ_MarshDream()", 1)[1].split("EndFunction", 1)[0]
        self.assertIn("\tWaitForQuiet()\n\tGame.DisablePlayerControls()\n\tFadeToBlackImod.Apply()\n", play)
        self.assertIn("\tFadeToBlackImod.PopTo(FadeToBlackHoldImod)\n\tBring(LunaWhisperVoice)\n"
                      "\tBring(ShelurWhisperVoice)\n\tSayScene(MPM_MQ_MarshDreamScene)\n"
                      "\tFadeToBlackHoldImod.PopTo(FadeToBlackBackImod)\n\tGame.EnablePlayerControls()\n"
                      "\tIf GetStage() < 40\n\t\tSetStage(40)\n\tEndIf\n", play)

    def test_no_fade_properties_without_a_dream(self):
        s = self.source(GOOD + WHISPERS.split("## MPM_MQ_MarshDream")[0])
        self.assertNotIn("ImageSpaceModifier", s)
        self.assertNotIn("Shelur", s)

    def test_the_game_says_it_no_hud_tricks(self):
        s = self.source()
        self.assertIn("akVoice.GetReference().MoveTo(Game.GetPlayer())", s)
        self.assertIn("akScene.Start()", s)
        self.assertIn("While akScene.IsPlaying()", s)
        for gone in (".Say(", "ShowSubtitle", "GlobalVariable", "Topic Property"):
            self.assertNotIn(gone, s)

    def test_it_waits_for_a_quiet_moment(self):
        s = self.source()
        self.assertIn('UI.IsMenuOpen("Dialogue Menu")', s)
        self.assertIn("Game.GetPlayer().IsInCombat()", s)

    def test_names(self):
        self.assertEqual(whispers.scene_name("MPM_MQ_MarshDream"), "MPM_MQ_MarshDreamScene")
        self.assertEqual(whispers.line_topic("MPM_MQ_MarshDream", 0), "MPM_MQ_MarshDream")
        self.assertEqual(whispers.line_topic("MPM_MQ_MarshDream", 1), "MPM_MQ_MarshDream_2")
        self.assertEqual(whispers.voice_alias("Luna"), "LunaWhisperVoice")
        self.assertEqual(whispers.name_message("MPM_MQ_Quest", "Luna"), "MPM_MQ_Quest_LunaName")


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

    def test_check_shows_the_start_and_aliases(self):
        text = STAGES.replace("Name: The Last Dusk\n", "Name: The Last Dusk\nStart: when a stage is set\nType: main\n")
        code, out = self.run_cmd("check", self.a_mod(text + ALIASES))
        self.assertEqual(code, 0, out)
        self.assertIn("stages.md: quest MPM_MQ_Quest, 7 stage(s), 3 objective(s), 3 alias(es); "
                      "starts when a stage is set; main quest", out)

    def test_check_shows_how_many_objectives_have_a_marker(self):
        code, out = self.run_cmd("check", self.a_mod(Build.MARKED + ALIASES))
        self.assertEqual(code, 0, out)
        self.assertIn("stages.md: quest MPM_MQ_Quest, 7 stage(s), 3 objective(s) (2 with a marker), 3 alias(es)",
                      out)

    def test_the_book_is_found_in_the_mods_repos_other_plugins(self):
        repo = tempfile.mkdtemp(prefix="mpm-repo-")
        write(os.path.join(repo, "lamp-book", "mod", LAMP), b"TES4")
        write(os.path.join(repo, "main-quest", "mod", PLUGIN), b"TES4")
        write(os.path.join(repo, "main-menu", "README.md"), b"no plugin here")
        turned = []

        def to_text(_exe, plugin, out):
            turned.append(os.path.basename(plugin))
            write(os.path.join(out, "RecordData.yaml"), f"ModKey: {os.path.basename(plugin)}\n".encode())
            if os.path.basename(plugin) == LAMP:
                write(os.path.join(out, *Build.BOOK_REL.split("/")), Build.BOOK.encode())
        cfg = config.Config(builds=tempfile.mkdtemp(), spriggit=sys.executable)
        with mock.patch.object(dialogue_command.spriggit, "to_text", to_text):
            find = dialogue_command._book_finder(cfg, repo, "main-quest", tempfile.mkdtemp())
            self.assertEqual(find("MPM_BookWhatTheLampSaw"), (Build.BOOK_REL, Build.BOOK, LAMP))
            self.assertEqual(find(f"000800:{LAMP}"), (Build.BOOK_REL, Build.BOOK, LAMP))
            self.assertIsNone(find("MPM_Nothing"))
            self.assertIsNone(find("0A1B2C:Skyrim.esm"))       # a game master is too big to turn into text
        self.assertEqual(turned, [LAMP])                         # once each, never the mod's own plugin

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
