"""mpm layout: a ruin written as a layout file, its pieces joined the way the game's own ruins join them.

The vanilla text here is made up: a few Dwarven pieces in two small cells."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, joins, layout, records  # noqa: E402
from helpers import plugin, run_mpm, write  # noqa: E402
from mpm import layout_picture  # noqa: E402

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


class Check(unittest.TestCase):
    BASES = {"DweHallBg1way01": HALL, "DweHallBg2way01": BEND}

    def check(self, text, room=None, bases=None, placed=0):
        lay = layout.read(HEAD + text)
        spots = [layout.Spot(p.name, p.base, *p.at, p.turn or 0) for p in lay.pieces]
        return layout.check(lay, spots, self.BASES if bases is None else bases, room, placed)

    def test_check_finds_an_unknown_piece(self):
        problems = self.check("entry DweHallBg1way01 at 0, 0, 0\nodd DweNoSuchPiece at 0, 768, 0\n")
        self.assertEqual([line for line, _ in problems], [5])
        self.assertIn("DweNoSuchPiece", problems[0][1])

    def test_check_two_pieces_in_one_place(self):
        problems = self.check("a DweHallBg1way01 at 0, 0, 0\nb DweHallBg1way01 at 4, -3, 0\n"
                              "c DweHallBg1way01 at 0, 0, 0 turn 90\n")
        self.assertEqual([line for line, _ in problems], [5])
        self.assertIn("a", problems[0][1])
        self.assertIn("line 4", problems[0][1])

    def test_check_names_the_first_line_of_a_name_given_twice(self):
        lay = layout.read(HEAD + "a DweNo at 0, 0, 0\na DweHallBg1way01 at 0, 768, 0\n")
        spots, _ = layout.resolve(lay, joins.Joins({}))
        problems = layout.check(lay, spots, self.BASES, None)
        self.assertEqual([line for line, _ in problems], [4])

    def test_check_over_budget(self):
        problems = self.check("budget 2\na DweHallBg1way01 at 0, 0, 0\nb DweHallBg1way01 at 0, 768, 0\n"
                              "c DweHallBg1way01 at 0, 1536, 0\n")
        self.assertEqual(problems, [(0, "3 pieces, the budget is 2")])

    def test_check_more_than_fit(self):
        problems = self.check("a DweHallBg1way01 at 0, 0, 0\nb DweHallBg1way01 at 0, 768, 0\n", room=1)
        self.assertEqual(problems, [(0, "2 pieces, only 1 new records fit in Moth Priest - Test.esp")])

    def test_pieces_already_placed_need_no_new_records(self):
        text = "a DweHallBg1way01 at 0, 0, 0\nb DweHallBg1way01 at 0, 768, 0\nc DweHallBg1way01 at 0, 1536, 0\n"
        self.assertEqual(self.check(text, room=1, placed=2), [])
        self.assertEqual(self.check(text, room=0, placed=2),
                         [(0, "1 pieces not placed yet, only 0 new records fit in Moth Priest - Test.esp")])

    def test_check_fine(self):
        self.assertEqual(self.check("a DweHallBg1way01 at 0, 0, 0\n", room=500), [])


class Picture(unittest.TestCase):
    BOUNDS = {"DweHallBg1way01": ((-352, -384, 0), (352, 384, 480))}

    def test_picture_one_drawing_per_level(self):
        svg = layout_picture.svg([layout.Spot("entry", "DweHallBg1way01", 0, 0, 0, 0),
                                  layout.Spot("deep", "DweHallBg1way01", 0, 768, -512, 90)], self.BOUNDS)
        self.assertTrue(svg.startswith("<svg"))
        self.assertEqual(svg.count("<g"), 2)
        self.assertIn("<title>height 0</title>", svg)
        self.assertIn("<title>height -512</title>", svg)
        self.assertEqual(svg.count("<polygon"), 2)
        self.assertIn(">entry</text>", svg)
        self.assertIn(">deep</text>", svg)

    def test_a_turned_piece_is_drawn_turned(self):
        svg = layout_picture.svg([layout.Spot("t", "DweHallBg1way01", 0, 0, 0, 90)], self.BOUNDS)
        # turned 90, the hall's long side (768) lies east-west: its corners are at x = +-384, y = +-352
        self.assertIn("-384,", svg)
        self.assertIn(",352", svg.replace(" ", ""))

    def test_levels_round_halves_the_same_way(self):
        svg = layout_picture.svg([layout.Spot("a", "X", 0, 0, 64, 0), layout.Spot("b", "X", 0, 0, 192, 0),
                                  layout.Spot("c", "X", 0, 0, 320, 0)], {})
        self.assertEqual(sorted(t for t in ("height 128", "height 256", "height 384") if f"<title>{t}</title>" in svg),
                         ["height 128", "height 256", "height 384"])

    def test_a_piece_without_bounds_is_a_small_square(self):
        svg = layout_picture.svg([layout.Spot("odd", "DweOdd", 0, 0, 0, 0)], {})
        self.assertEqual(svg.count("<polygon"), 1)


class CheckAndPictureCommands(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix="mpm-layout-cmd-")
        make_vanilla(self.top)
        self.repo = os.path.join(self.top, "mods")
        write(os.path.join(self.repo, "test", "mod", "Moth Priest - Test.esp"),
              plugin(light=True, own_ids=(0x000, 0x001), next_id=0x002, version=1.71))
        self.cfg = config.Config(builds=os.path.join(self.top, "builds"), mods_repo=self.repo)
        self.file = os.path.join(self.top, "ruin.txt")

    def run_layout(self, text, *argv):
        with open(self.file, "w", encoding="utf-8") as f:
            f.write(HEAD + text)
        return run_mpm(["layout", *argv, self.file], self.cfg)

    def test_check_fine_says_so(self):
        code, said = self.run_layout("entry DweHallBg1way01 at 0, 0, 0\nhall2 DweHallBg1way01 next to entry, north\n", "check")
        self.assertEqual(code, 0, said)
        self.assertIn("2 pieces, all fine", said)
        self.assertIn("4094 new records fit", said)

    def test_check_with_problems(self):
        code, said = self.run_layout("entry DweHallBg1way01 at 0, 0, 0\nodd DweOdd next to entry, west\n", "check")
        self.assertEqual(code, 1, said)
        self.assertIn("line 5", said)

    def test_check_a_line_it_cant_read(self):
        code, said = self.run_layout("entry DweHallBg1way01 somewhere\n", "check")
        self.assertEqual(code, 1, said)
        self.assertIn("line 4", said)

    def test_place_counts_only_the_numbers_the_ck_can_give(self):
        """It numbers from the newest record on; layout write fills the gaps too."""
        write(os.path.join(self.repo, "test", "mod", "Moth Priest - Test.esp"),
              plugin(light=True, own_ids=(0x001, 0xFFF), next_id=0x1000, version=1.71))
        piece = "entry DweHallBg1way01 at 0, 0, 0\n"
        code, said = self.run_layout(piece, "check")
        self.assertEqual(code, 0, said)
        self.assertIn("4093 new records fit", said)      # 0x002 to 0xFFE; 0x000 is never used
        code, said = self.run_layout(piece, "place")
        self.assertEqual(code, 2, said)
        self.assertIn("only 0 new records fit", said)
        self.assertIn("layout write", said)

    def test_a_broken_plugin_is_refused_not_a_crash(self):
        write(os.path.join(self.repo, "test", "mod", "Moth Priest - Test.esp"), b"not a plugin")
        code, said = self.run_layout("entry DweHallBg1way01 at 0, 0, 0\n", "check")
        self.assertEqual(code, 2, said)
        self.assertIn("Moth Priest - Test.esp", said)

    def test_the_default_picture_isnt_overwritten_either(self):
        code, said = self.run_layout("entry DweHallBg1way01 at 0, 0, 0\n", "picture")
        self.assertEqual(code, 0, said)
        code, said = self.run_layout("entry DweHallBg1way01 at 0, 0, 0\n", "picture")
        self.assertEqual(code, 2, said)
        self.assertIn("--force", said)
        code, said = self.run_layout("entry DweHallBg1way01 at 0, 0, 0\n", "picture", "--force")
        self.assertEqual(code, 0, said)

    def test_picture_written_and_not_overwritten(self):
        out = os.path.join(self.top, "ruin.svg")
        code, said = self.run_layout("entry DweHallBg1way01 at 0, 0, 0\n", "picture", "--out", out)
        self.assertEqual(code, 0, said)
        with open(out, encoding="utf-8") as f:
            self.assertIn("<polygon", f.read())
        with open(out, "w", encoding="utf-8") as f:
            f.write("mine")
        code, said = self.run_layout("entry DweHallBg1way01 at 0, 0, 0\n", "picture", "--out", out)
        self.assertEqual(code, 2, said)
        with open(out, encoding="utf-8") as f:
            self.assertEqual(f.read(), "mine")
        code, said = self.run_layout("entry DweHallBg1way01 at 0, 0, 0\n", "picture", "--out", out, "--force")
        self.assertEqual(code, 0, said)


if __name__ == "__main__":
    unittest.main()
