"""mpm layout: a ruin written as a layout file, its pieces joined the way the game's own ruins join them.

The vanilla text here is made up: a few Dwarven pieces in two small cells."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, joins, layout, records  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

EXAMPLE = """# Kagr-Bthar, the first halls
plugin Moth Priest - Main Quest.esp
cell MPM_KagrBthar01
prefix MPM_KB_
budget 1200

entry     DweHallBg1way01      at 0, 0, 0   turn 0
hall2     DweHallBg1way01      next to entry, north
corner    DweHallBg2way01      next to hall2, north   turn 90
plinth    DweScrollPlinth01    at 1520, 2304, 0   turn 270
"""
HEAD = "plugin Moth Priest - Test.esp\ncell TestCell\nprefix MPM_T_\n"

HALL, BEND = "03B6AB:Skyrim.esm", "04C564:Skyrim.esm"
STATIC = "FormKey: {form}\nEditorID: {edid}\nObjectBounds:\n  First: -352, -384, 0\n  Second: 352, 384, 480\n"


def piece(form, base, x, y, z=0, turn_radians=0.0):
    return (f"- MutagenObjectType: PlacedObject\n  FormKey: {form}\n  Base: {base}\n  Placement:\n"
            f"    Position: {x}, {y}, {z}\n    Rotation: 0, -0, {turn_radians}\n")


def cell(form, edid, *pieces):
    return f"FormKey: {form}\nEditorID: {edid}\nTemporary:\n" + "".join(pieces)


QUARTER = 1.5707964     # 90 degrees


def make_vanilla(top):
    """Two cells: in each, two straight halls one behind the other (768 north), and in the second, turned 90,
    so the same join seen in the cell points east. One bend stands 768 north of a hall, turned 90."""
    sky = os.path.join(top, "builds", "vanilla-reference", "spriggit", "Skyrim.esm")
    files = {
        os.path.join(sky, "spriggit-meta.json"): "{}",
        os.path.join(sky, "Statics", f"DweHallBg1way01 - 03B6AB_Skyrim.esm.yaml"): STATIC.format(form=HALL, edid="DweHallBg1way01"),
        os.path.join(sky, "Statics", f"DweHallBg2way01 - 04C564_Skyrim.esm.yaml"): STATIC.format(form=BEND, edid="DweHallBg2way01"),
        os.path.join(sky, "Cells", "1", "1", "RuinA - 000A01_Skyrim.esm", "RecordData.yaml"): cell(
            "000A01:Skyrim.esm", "RuinA",
            piece("000A10:Skyrim.esm", HALL, 0, 0), piece("000A11:Skyrim.esm", HALL, 0, 768),
            piece("000A12:Skyrim.esm", BEND, 0, 1536, 0, QUARTER)),
        os.path.join(sky, "Cells", "1", "2", "RuinB - 000B01_Skyrim.esm", "RecordData.yaml"): cell(
            "000B01:Skyrim.esm", "RuinB",
            piece("000B10:Skyrim.esm", HALL, 5000, 0, 0, QUARTER), piece("000B11:Skyrim.esm", HALL, 5768, 0, 0, QUARTER)),
    }
    for path, text in files.items():
        write(path, text.encode())
    return sky


class TheFile(unittest.TestCase):
    def test_reads_the_lines(self):
        lay = layout.read(EXAMPLE)
        self.assertEqual((lay.plugin, lay.cell, lay.prefix, lay.budget),
                         ("Moth Priest - Main Quest.esp", "MPM_KagrBthar01", "MPM_KB_", 1200))
        by = {p.name: p for p in lay.pieces}
        self.assertEqual([p.name for p in lay.pieces], ["entry", "hall2", "corner", "plinth"])
        self.assertEqual((by["plinth"].base, by["plinth"].at, by["plinth"].turn), ("DweScrollPlinth01", (1520, 2304, 0), 270))
        self.assertEqual((by["hall2"].next_to, by["hall2"].side, by["hall2"].turn), ("entry", "north", None))
        self.assertEqual((by["corner"].next_to, by["corner"].turn, by["corner"].line), ("hall2", 90, 9))

    def test_a_wrong_line_says_where(self):
        with self.assertRaises(layout.Wrong) as e:
            layout.read(HEAD + "hall2 DweHallBg1way01 beside entry\n")
        self.assertEqual(e.exception.line, 4)

    def test_a_layout_needs_its_plugin_cell_and_prefix(self):
        for leave_out in ("plugin", "cell", "prefix"):
            text = "".join(line + "\n" for line in HEAD.splitlines() if not line.startswith(leave_out))
            with self.assertRaises(layout.Wrong, msg=leave_out) as e:
                layout.read(text)
            self.assertIn(leave_out, e.exception.text)

    def test_tabs_and_capitals_are_fine(self):
        lay = layout.read(HEAD.replace("cell ", "cell\t") + "a\tDweHallBg1way01\tat 0, 0, 0\nb DweHallBg1way01 next to a, North\n")
        self.assertEqual((lay.cell, lay.pieces[1].side), ("TestCell", "north"))

    def test_a_head_line_twice_is_wrong(self):
        with self.assertRaises(layout.Wrong) as e:
            layout.read(HEAD + "cell OtherCell\n")
        self.assertEqual(e.exception.line, 4)
        self.assertIn("line 2", e.exception.text)

    def test_no_budget_is_none(self):
        self.assertIsNone(layout.read(HEAD).budget)


class Joins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.top = tempfile.mkdtemp(prefix="mpm-layout-")
        cls.sky = make_vanilla(cls.top)
        cls.index = records.Index(os.path.join(cls.top, "records.sqlite"), workers=1)
        cls.index.refresh(records.sources_in(os.path.dirname(cls.sky)))
        cls.joins = joins.learn(cls.index, "Dwe")

    @classmethod
    def tearDownClass(cls):
        cls.index.close()

    def test_learns_a_join(self):
        self.assertEqual(self.joins.of("DweHallBg1way01", "DweHallBg1way01", "north"),
                         [joins.Join("DweHallBg1way01", 0, 768, 0, 0, 2)])
        self.assertEqual(self.joins.of("DweHallBg1way01", "DweHallBg1way01", "south"),
                         [joins.Join("DweHallBg1way01", 0, -768, 0, 0, 2)])

    def test_a_join_is_the_same_when_both_are_turned(self):
        # RuinB's pair stands east-west in the cell, but north-south in the first hall's own frame
        self.assertEqual(self.joins.of("DweHallBg1way01", "DweHallBg1way01", "east"), [])

    def test_a_join_keeps_the_turn_between_them(self):
        self.assertEqual(self.joins.of("DweHallBg1way01", "DweHallBg2way01", "north"),
                         [joins.Join("DweHallBg2way01", 0, 768, 0, 90, 1)])

    def test_around_lists_every_side(self):
        sides = {(side, j.other) for side, j in self.joins.around("DweHallBg1way01")}
        self.assertEqual(sides, {("north", "DweHallBg1way01"), ("south", "DweHallBg1way01"), ("north", "DweHallBg2way01")})

    def test_saved_and_loaded_the_same(self):
        path = os.path.join(self.top, "joins.json")
        joins.save(self.joins, path)
        again = joins.load(path)
        self.assertEqual(again.around("DweHallBg1way01"), self.joins.around("DweHallBg1way01"))
        self.assertEqual(again.stamp, self.joins.stamp)

    def resolve(self, text):
        return layout.resolve(layout.read(HEAD + text), self.joins)

    def test_next_to_a_turned_piece(self):
        spots, problems = self.resolve("entry DweHallBg1way01 at 100, 200, 0 turn 90\n"
                                       "hall2 DweHallBg1way01 next to entry, north\n")
        self.assertEqual(problems, [])
        self.assertEqual(spots[1], layout.Spot("hall2", "DweHallBg1way01", 868, 200, 0, 90))

    def test_next_to_with_a_turn_picks_that_join(self):
        spots, problems = self.resolve("entry DweHallBg1way01 at 0, 0, 0\n"
                                       "bend DweHallBg2way01 next to entry, north turn 90\n")
        self.assertEqual(problems, [])
        self.assertEqual(spots[1], layout.Spot("bend", "DweHallBg2way01", 0, 768, 0, 90))

    def test_a_turn_vanilla_never_gives_is_a_problem(self):
        _, problems = self.resolve("entry DweHallBg1way01 at 0, 0, 0\n"
                                   "bend DweHallBg2way01 next to entry, north turn 180\n")
        self.assertEqual([line for line, _ in problems], [5])

    def test_no_vanilla_join_is_a_problem(self):
        _, problems = self.resolve("entry DweHallBg1way01 at 0, 0, 0\n"
                                   "bend DweHallBg2way01 next to entry, west\n")
        self.assertEqual(len(problems), 1)
        line, text = problems[0]
        self.assertEqual(line, 5)
        self.assertIn("DweHallBg2way01", text)
        self.assertIn("DweHallBg1way01", text)
        self.assertIn("at", text)

    def test_next_to_a_name_not_yet_given(self):
        _, problems = self.resolve("hall2 DweHallBg1way01 next to entry, north\n"
                                   "entry DweHallBg1way01 at 0, 0, 0\n")
        self.assertEqual([line for line, _ in problems], [4])
        self.assertIn("entry", problems[0][1])

    def test_next_to_a_piece_that_has_its_own_problem(self):
        _, problems = self.resolve("entry DweHallBg1way01 at 0, 0, 0\n"
                                   "bend DweHallBg2way01 next to entry, west\n"
                                   "after DweHallBg1way01 next to bend, north\n")
        self.assertEqual([line for line, _ in problems], [5, 6])
        self.assertIn("bend has a problem of its own (line 5)", problems[1][1])

    def test_a_name_twice(self):
        _, problems = self.resolve("entry DweHallBg1way01 at 0, 0, 0\n"
                                   "entry DweHallBg1way01 at 0, 768, 0\n")
        self.assertEqual([line for line, _ in problems], [5])

    def test_joins_command_lists_them(self):
        cfg = config.Config(builds=os.path.join(self.top, "builds"))
        code, said = run_mpm(["layout", "joins", "DweHallBg1way01"], cfg)
        self.assertEqual(code, 0, said)
        self.assertIn("north: DweHallBg1way01 at 0, 768, 0, turned 0 (2 times)", said)
        self.assertNotIn("DweHallBg2way01", said)          # vanilla does it only once: shown with --all
        self.assertIn("--all", said)
        code, said = run_mpm(["layout", "joins", "DweHallBg1way01", "--all"], cfg)
        self.assertIn("north: DweHallBg2way01 at 0, 768, 0, turned 90 (1 time)", said)
        self.assertTrue(os.path.isfile(os.path.join(self.top, "builds", "layout", "joins-Dwe.json")))

    def test_joins_kept_by_older_code_are_learnt_again(self):
        cfg = config.Config(builds=os.path.join(self.top, "builds"))
        run_mpm(["layout", "joins", "DweHallBg1way01"], cfg)
        kept = os.path.join(self.top, "builds", "layout", "joins-Dwe.json")
        old = joins.load(kept)
        old.stamp = old.stamp.replace(f"v{joins.VERSION} ", "v0 ")
        old._by = {}
        joins.save(old, kept)
        code, said = run_mpm(["layout", "joins", "DweHallBg1way01"], cfg)
        self.assertEqual(code, 0, said)
        self.assertIn("learning", said)

    def test_joins_of_a_piece_vanilla_has_not(self):
        cfg = config.Config(builds=os.path.join(self.top, "builds"))
        code, said = run_mpm(["layout", "joins", "NoSuchPiece"], cfg)
        self.assertEqual(code, 1, said)
        self.assertIn("NoSuchPiece", said)


if __name__ == "__main__":
    unittest.main()
