"""mpm/sqv.py: the one reader for the console's `sqv <quest>` answer (who fills each alias of a quest).

One sample is the game's real answer: tests/sqv_samples/"real - MPM_MQ_Quest at stage 30, 14 Dec 2026.txt",
what the console answered to `sqv MPM_MQ_Quest` on 14 Dec 2026 (Skyrim SE 1.7.104.0, through DevBench 1.41.0),
kept as it came. TheRealLayout below pins what it showed. Everything else here is made up: EXPECTED_LAYOUT and
the samples called "made up - ..." were written before the kit had seen the real text, from what was publicly
known (alias lines like REF 'Name' -> 'Who' (form ID), or -> NONE), with several variations and plain junk.
They stay, because the reader must go on reading loosely: they are not the game's layout.

To add another real answer: copy the "sqv <quest>.txt" the kit wrote (next to a snapshot, in a test's results
or in builds\\quest-doctor) into tests/sqv_samples/, call it "real - ..." with the date, and write next to it
a .json of the same name with what it should read as: a list of [alias name, "filled" / "empty" / "unknown",
form ID, who], or null when no alias can be read. The test below then checks it on every run.
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import sqv  # noqa: E402
import helpers  # noqa: E402,F401  (one scratch folder per run)

SAMPLES = os.path.join(os.path.dirname(__file__), "sqv_samples")
REAL = os.path.join(SAMPLES, "real - MPM_MQ_Quest at stage 30, 14 Dec 2026.txt")

# Made up before the real layout was seen (see the top of this file): not what the game writes.
EXPECTED_LAYOUT = [
    "-- QUEST STATE ---------------------------",
    "Enabled? Yes",
    "State: Running",
    "Current stage: 20",
    "Priority: 60",
    "",
    "-- QUEST ALIASES -------------------------",
    "REF 'Luna' -> 'Luna' (FE046D64)",
    "REF 'Player' -> '' (00000014)",
    "REF 'Letter' -> NONE",
    "LOC 'Mill' -> 'Dusk Mill' (0001A26F)",
    "",
    "-- PAPYRUS SCRIPTS -----------------------",
    "Script: MPM_MQ_QuestScript",
    "  Luna = Alias Luna on quest MPM_MQ_Quest (05000D62)",
    "  Letter = None",
    "  ::DuskDone_var = False",
]


def read(lines) -> dict:
    """{alias name: (state, form ID, who)}, or None."""
    found = sqv.read_aliases(lines)
    return None if found is None else {a.name: (a.state, a.form_id, a.who) for a in found}


class TheRealLayout(unittest.TestCase):
    """What the game really answered to `sqv MPM_MQ_Quest` (14 Dec 2026): the Papyrus part first, then
    "- 19 Aliases for quest 'MPM_MQ_Quest' (FE046D65)-" with one line an alias, then the quest's state."""

    def setUp(self):
        self.lines = sqv.read_file(REAL)
        self.found = sqv.read_aliases(self.lines)

    def test_all_19_aliases_15_filled_and_4_empty(self):
        self.assertEqual(len(self.found), 19)
        self.assertEqual([a.name for a in self.found if a.state == "empty"],
                         ["SolvigLetter", "MothPriest", "LunaLetter", "UlpiusGuard"])
        self.assertEqual(len([a for a in self.found if a.state == "filled"]), 15)

    def test_a_filled_line_has_a_form_id_and_no_name(self):
        """REF 'Ulpius'-> '' (FF000E77): no space before the arrow, and the game writes '' for who it is."""
        self.assertIn("REF 'Ulpius'-> '' (FF000E77)", self.lines)
        ulpius = sqv.find(self.found, "Ulpius")
        self.assertEqual((ulpius.state, ulpius.form_id, ulpius.who, ulpius.kind), ("filled", "0xFF000E77", "", "REF"))
        self.assertEqual(ulpius.text, "'' (FF000E77)")
        self.assertEqual(sqv.find(self.found, "MorthalLoc").kind, "LOC")       # a location alias
        self.assertEqual(sqv.find(self.found, "Player").form_id, "0x00000014")

    def test_an_empty_line(self):
        self.assertIn("REF 'SolvigLetter'-> NONE", self.lines)
        self.assertEqual(sqv.find(self.found, "SolvigLetter").state, "empty")

    def test_a_name_can_differ_in_case_from_the_plugins(self):
        """The plugin's alias is Luna; the game wrote 'luna'. find doesn't mind the case."""
        self.assertIn("REF 'luna'-> '' (FE046D64)", self.lines)
        self.assertNotIn("Luna", [a.name for a in self.found])
        self.assertEqual(sqv.find(self.found, "Luna").form_id, "0xFE046D64")

    def test_the_papyrus_lines_above_are_not_aliases(self):
        """::Alias_Luna_var = alias luna on quest MPM_MQ_Quest (FE046D65) has the quest's own form ID."""
        self.assertIn("\t::Alias_Luna_var = alias luna on quest MPM_MQ_Quest (FE046D65)", self.lines)
        self.assertNotIn("0xFE046D65", [a.form_id for a in self.found])
        self.assertFalse([a.name for a in self.found if "var" in a.name or "::" in a.name])

    def test_the_games_aliases_heading_is_a_heading(self):
        """- 19 Aliases for quest 'MPM_MQ_Quest' (FE046D65)- has one dash at each end, not two: under it are
        the aliases, and a line with an arrow in another part isn't one (these arrows are made up)."""
        self.assertIn("- 19 Aliases for quest 'MPM_MQ_Quest' (FE046D65)-", self.lines)
        lines = ["--- Papyrus ---------------------------------", "QF_MPM_TQ_Quest_00000800:",
                 "\t::Made_Up_var = something -> 'not an alias' (00000007)",
                 "- 2 Aliases for quest 'MPM_TQ_Quest' (FE000800)-",
                 "REF 'luna'-> '' (FE000801)", "REF 'Letter'-> NONE",
                 "--- Quest state -----------------------------", "State: -> 'nor this' (00000008)"]
        self.assertEqual(read(lines), {"luna": ("filled", "0xFE000801", ""), "Letter": ("empty", "", "")})

    def test_the_heading_with_no_alias_under_it_is_a_quest_without_aliases(self):
        """Made up, not seen in the game: what a quest without aliases may answer. [] and not "can't read"."""
        lines = ["--- Papyrus ---------------------------------", "- 0 Aliases for quest 'MPM_TQ_Plain' (FE000800)-",
                 "--- Quest state -----------------------------", "Enabled?\t\t\tYes"]
        self.assertEqual(sqv.read_aliases(lines), [])


class TheLayoutWeExpect(unittest.TestCase):
    """Made up before the real layout was seen: the reader must still read it."""

    def test_each_alias_its_state_and_who_fills_it(self):
        self.assertEqual(read(EXPECTED_LAYOUT), {
            "Luna": ("filled", "0xFE046D64", "Luna"),
            "Player": ("filled", "0x00000014", ""),
            "Letter": ("empty", "", ""),
            "Mill": ("filled", "0x0001A26F", "Dusk Mill")})

    def test_the_kind_and_the_text_as_written_are_kept(self):
        luna, _, letter, mill = sqv.read_aliases(EXPECTED_LAYOUT)
        self.assertEqual((luna.kind, mill.kind), ("REF", "LOC"))
        self.assertEqual(luna.text, "'Luna' (FE046D64)")
        self.assertEqual(letter.text, "NONE")

    def test_script_variables_are_not_aliases(self):
        """A property called like the alias, with the quest's own form ID on its line, or "= None"."""
        found = read(EXPECTED_LAYOUT)
        self.assertEqual(found["Luna"][1], "0xFE046D64")        # not the quest's 05000D62
        self.assertEqual(found["Letter"][0], "empty")
        lines = ["Luna = None", "Letter = Alias Letter on quest MPM_MQ_Quest (05000D62)",
                 "Luna -> 'Luna' (FE046D64)", "Letter -> NONE"]
        self.assertEqual(read(lines), {"Luna": ("filled", "0xFE046D64", "Luna"), "Letter": ("empty", "", "")})


class OtherLayouts(unittest.TestCase):
    def test_no_heading_and_bare_names(self):
        lines = ["MPM_TQ_Quest (FE000800)", "Stage: 20", "Luna -> 'Luna' (FE000801)", "MillMarker -> (FE000802)",
                 "Letter -> NONE"]
        self.assertEqual(read(lines), {"Luna": ("filled", "0xFE000801", "Luna"),
                                       "MillMarker": ("filled", "0xFE000802", ""),
                                       "Letter": ("empty", "", "")})

    def test_other_headings(self):
        for heading in ("--- Quest Aliases ---", "=== ALIASES ===", "Aliases:", "** Reference aliases **"):
            with self.subTest(heading=heading):
                lines = ["--- MPM_MQ_Quest ---", "Other -> 'not an alias' (00000007)", heading,
                         "REF 'Courier' -> 'Jonna' (0001AA62)", "--- Scripts ---", "x -> 'nor this' (00000008)"]
                self.assertEqual(read(lines), {"Courier": ("filled", "0x0001AA62", "Jonna")})

    def test_form_ids_however_written(self):
        for said in ("'Luna' (0xfe046d64)", "Luna FE046D64", "\"Luna\" [FE046D64]", "'Luna' ( fe046d64 )"):
            with self.subTest(said=said):
                self.assertEqual(read([f"REF 'Luna' -> {said}"]), {"Luna": ("filled", "0xFE046D64", "Luna")})

    def test_names_with_quotes_and_spaces(self):
        lines = ["REF 'Jonna's Letter' -> 'Jonna's Letter' (0501AA62)", "REF \"Dusk Wing\" -> \" (00000014)",
                 "  REF   'Spaced'   ->   NONE  "]
        self.assertEqual(read(lines), {"Jonna's Letter": ("filled", "0x0501AA62", "Jonna's Letter"),
                                       "Dusk Wing": ("filled", "0x00000014", ""),
                                       "Spaced": ("empty", "", "")})

    def test_every_way_of_saying_nobody(self):
        for said in ("NONE", "None", "none", "(none)", "<NONE>", "[empty]", "NULL", "Empty"):
            with self.subTest(said=said):
                self.assertEqual(read([f"REF 'Book' -> {said}"]), {"Book": ("empty", "", "")})


class CantTellRatherThanAWrongAnswer(unittest.TestCase):
    def test_nothing_after_the_arrow(self):
        self.assertEqual(read(["REF 'Book' ->"]), {"Book": ("unknown", "", "")})

    def test_a_name_but_no_form_id(self):
        found = sqv.read_aliases(["REF 'Courier' -> 'Jonna'"])[0]
        self.assertEqual((found.state, found.form_id, found.text), ("unknown", "", "'Jonna'"))

    def test_none_or_empty_inside_a_name_isnt_empty(self):
        self.assertEqual(read(["REF 'Bottle' -> 'Empty Bottle'"])["Bottle"][0], "unknown")
        self.assertEqual(read(["REF 'Bottle' -> 'Empty Bottle' (0003AF2C)"]),
                         {"Bottle": ("filled", "0x0003AF2C", "Empty Bottle")})
        self.assertEqual(read(["REF 'Guard' -> None shall pass"])["Guard"][0], "unknown")

    def test_a_form_id_of_zeros_is_no_reference(self):
        self.assertEqual(read(["REF 'Book' -> '' (00000000)"]), {"Book": ("unknown", "", "")})

    def test_an_alias_line_without_an_arrow_under_the_aliases_heading(self):
        lines = ["-- QUEST ALIASES --", "REF 'Luna' -> 'Luna' (FE046D64)", "REF 'Letter'"]
        self.assertEqual(read(lines), {"Luna": ("filled", "0xFE046D64", "Luna"), "Letter": ("unknown", "", "")})

    def test_the_same_alias_twice(self):
        same = ["Luna -> 'Luna' (FE046D64)", "Luna -> 'Luna' (FE046D64)"]
        self.assertEqual(read(same), {"Luna": ("filled", "0xFE046D64", "Luna")})
        differs = ["Luna -> 'Luna' (FE046D64)", "Luna -> NONE"]
        self.assertEqual(read(differs), {"Luna": ("unknown", "", "")})

    def test_no_alias_list_at_all_is_none(self):
        for lines in (None, [], ["", "  "], ["Unknown quest"], ["nothing useful"], ["MPM_TQ_Quest (FE000800)"],
                      ["-> NONE"], [{"text": "REF 'Luna' -> NONE"}, 7, None],
                      ["\x00\x01 garbage }{", "Stage: 20", "= = ="]):
            with self.subTest(lines=lines):
                self.assertIsNone(sqv.read_aliases(lines))

    def test_an_aliases_heading_with_lines_the_kit_cant_read_is_none(self):
        self.assertIsNone(sqv.read_aliases(["-- QUEST ALIASES --", "Courier: Jonna", "Book: nobody"]))

    def test_an_aliases_heading_with_nothing_under_it_is_no_aliases(self):
        self.assertEqual(sqv.read_aliases(["-- QUEST STATE --", "Current stage: 20", "-- QUEST ALIASES --", "",
                                           "-- PAPYRUS SCRIPTS --", "Script: X"]), [])


class Finding(unittest.TestCase):
    def test_by_name(self):
        found = sqv.read_aliases(EXPECTED_LAYOUT)
        self.assertEqual(sqv.find(found, "Letter").state, "empty")
        self.assertEqual(sqv.find(found, "luna").form_id, "0xFE046D64")       # the case doesn't count
        self.assertIsNone(sqv.find(found, "LunaLetter"))                      # whole names only
        self.assertIsNone(sqv.find(None, "Luna"))

    def test_has_text(self):
        self.assertTrue(sqv.has_text(["", "Unknown quest"]))
        for nothing in (None, [], ["", "   "], [None], {"lines": []}, {"completed": True}):
            self.assertFalse(sqv.has_text(nothing))


class DevBenchsAnswer(unittest.TestCase):
    """The lines come inside DevBench's answer to the console call: {"lines": [...]}."""

    def test_the_lines_in_an_answer(self):
        answer = {"queued": False, "completed": True, "lines": ["REF 'Luna' -> 'Luna' (FE046D64)"]}
        self.assertEqual(sqv.lines_of(answer), ["REF 'Luna' -> 'Luna' (FE046D64)"])
        self.assertEqual(read(answer), {"Luna": ("filled", "0xFE046D64", "Luna")})
        self.assertEqual(sqv.lines_of({"lines": "one\ntwo"}), ["one", "two"])       # one text instead of a list
        for nothing in (None, {}, {"lines": None}, {"lines": 7}, {"completed": True}, 7):
            with self.subTest(answer=nothing):
                self.assertEqual(sqv.lines_of(nothing), [])
                self.assertIsNone(sqv.read_aliases(nothing))


class TheRawLines(unittest.TestCase):
    def test_kept_as_the_console_gave_them_and_read_back(self):
        folder = tempfile.mkdtemp(prefix="mpm-sqv-")
        path = os.path.join(folder, "new folder", sqv.file_name("MPM_MQ_Quest"))
        self.assertEqual(sqv.keep(EXPECTED_LAYOUT, path), path)
        self.assertEqual(os.path.basename(path), "sqv MPM_MQ_Quest.txt")
        self.assertEqual(sqv.read_file(path), EXPECTED_LAYOUT)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines()[7], "REF 'Luna' -> 'Luna' (FE046D64)")
        sqv.keep([], path)                                  # the latest answer replaces the one before
        self.assertEqual(sqv.read_file(path), [])
        sqv.keep({"completed": True, "lines": EXPECTED_LAYOUT}, path)
        self.assertEqual(sqv.read_file(path), EXPECTED_LAYOUT)

    def test_an_answer_without_lines_is_kept_whole(self):
        """So the file shows what DevBench did answer, when its lines aren't where the kit looks."""
        path = os.path.join(tempfile.mkdtemp(prefix="mpm-sqv-"), "sqv X.txt")
        sqv.keep({"queued": True, "completed": False, "lines": []}, path)
        kept = sqv.read_file(path)
        self.assertEqual(len(kept), 1)
        self.assertIn("no lines in DevBench's answer", kept[0])
        self.assertIn('"queued": true', kept[0])
        self.assertIsNone(sqv.read_aliases(kept))

    def test_a_file_name_from_any_quest(self):
        self.assertEqual(sqv.file_name("0x05000D62"), "sqv 0x05000D62.txt")
        self.assertEqual(sqv.file_name("a/b\\c:d*e"), "sqv a_b_c_d_e.txt")

    def test_what_is_said_when_no_alias_can_be_read(self):
        said = sqv.note("MPM_MQ_Quest", {"lines": ["a layout the kit doesn't know"]}, "X:\\builds\\sqv MPM_MQ_Quest.txt")
        self.assertEqual(said, "the kit couldn't read the aliases from sqv MPM_MQ_Quest; "
                               "the raw text is in X:\\builds\\sqv MPM_MQ_Quest.txt")
        said = sqv.note("MPM_MQ_Quest", {"lines": []}, "X:\\builds\\sqv MPM_MQ_Quest.txt")
        self.assertIn("the console gave no lines back for sqv MPM_MQ_Quest", said)
        self.assertIn("X:\\builds\\sqv MPM_MQ_Quest.txt", said)


class Samples(unittest.TestCase):
    """Every tests/sqv_samples/<name>.txt (sqv's lines) reads as its <name>.json says."""

    def test_each_sample_reads_as_written_next_to_it(self):
        names = sorted(n for n in os.listdir(SAMPLES) if n.lower().endswith(".txt"))
        self.assertTrue(names, f"no samples in {SAMPLES}")
        for name in names:
            with self.subTest(sample=name):
                expected = os.path.join(SAMPLES, name[:-4] + ".json")
                self.assertTrue(os.path.isfile(expected),
                                f"write what {name} should read as in {os.path.basename(expected)}: a list of "
                                "[alias, \"filled\"/\"empty\"/\"unknown\", form ID, who], or null")
                with open(expected, encoding="utf-8") as f:
                    want = json.load(f)
                found = sqv.read_aliases(sqv.read_file(os.path.join(SAMPLES, name)))
                got = None if found is None else [[a.name, a.state, a.form_id, a.who] for a in found]
                self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
