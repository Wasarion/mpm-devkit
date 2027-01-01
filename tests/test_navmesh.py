"""mpm navmesh: the paths people walk on, read from a cell's Spriggit text."""
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, navmesh, release, standing  # noqa: E402
from helpers import run_mpm, write  # noqa: E402
from test_measure import box  # noqa: E402

OURS = "000801:Ours.esp"
SQUARE = [(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)]


def cell(corners=SQUARE, triangles=(((0, 1, 2), (-1, -1, 1)), ((0, 2, 3), (0, -1, -1))), grid=None, size=2, form=OURS, flags=None) -> str:
    """A cell with one navmesh: the square of 100 x 100 as two triangles, unless told otherwise. flags: {triangle: [names]}."""
    low, high = ([f(c[k] for c in corners) for k in range(3)] for f in (min, max))
    lines = ["FormKey: 000800:Ours.esp", "EditorID: OurRoom", "NavigationMeshes:", f"- FormKey: {form}", "  Data:", "    Parent:",
             "      MutagenObjectType: CellNavmeshParent", "    Vertices:", *(f"    - {x}, {y}, {z}" for x, y, z in corners), "    Triangles:"]
    for n, (points, links) in enumerate(triangles):
        lines.append("    - Vertices: " + ", ".join(map(str, points)))
        # Spriggit leaves a 0 out
        lines += [f"      EdgeLink_{side}: {link}" for side, link in zip(("0_1", "1_2", "2_0"), links) if link]
        lines += ["      Flags:", "      - Found", *(f"      - {f}" for f in (flags or {}).get(n, ()))]
    lines += ["    DoorTriangles:", "    - TriangleBeforeDoor: 1", f"    NavmeshGridDivisor: {size}",
              f"    MaxDistanceX: {(high[0] - low[0]) / size}", f"    MaxDistanceY: {(high[1] - low[1]) / size}",
              "    Min: " + ", ".join(map(str, low)), "    Max: " + ", ".join(map(str, high)), "    NavmeshGrid: GRID"]
    text = "\n".join(lines) + "\nPersistent: []\n"
    grid = navmesh.wanted_grid(navmesh.in_text(text.replace("GRID", "0x"))[0]) if grid is None else grid
    return text.replace("GRID", navmesh.write_grid(grid))


def kinds(text: str) -> list:
    return [(f.kind, f.triangle) for nav in navmesh.in_text(text) for f in navmesh.check(nav)]


class Checks(unittest.TestCase):
    def test_a_good_one(self):
        nav, = navmesh.in_text(cell())
        self.assertEqual((nav.form, len(nav.corners), nav.triangles[1].links, nav.doors), (OURS, 4, [0, -1, -1], [1]))
        self.assertEqual(nav.grid, [(0, 1), (0, 1), (0, 1), (0, 1)])
        self.assertEqual(kinds(cell()), [])

    def test_the_grid_is_read_and_written_as_the_creation_kit_does(self):
        said = "0x" + "02000000" "0000" "0100" + "00000000" + "01000000" "0B00"
        self.assertEqual(navmesh.read_grid(said), [(0, 1), (), (11,)])
        self.assertEqual(navmesh.write_grid(navmesh.read_grid(said)), said)

    def test_turned_over_and_lines(self):
        self.assertEqual(kinds(cell(triangles=[((0, 1, 2), (-1, -1, 1)), ((0, 3, 2), (-1, -1, 0))])), [("upside down", 1)])
        flat = [*SQUARE, (200, 0, 0)]
        self.assertIn(("a line, not a triangle", 2), kinds(cell(flat, [((0, 1, 2), (-1, -1, 1)), ((0, 2, 3), (0, -1, -1)), ((0, 1, 4), (-1, -1, -1))])))

    def test_neighbours(self):
        self.assertIn(("wrong neighbour", 1), kinds(cell(triangles=[((0, 1, 2), (-1, -1, 1)), ((0, 2, 3), (0, 0, -1))])))
        self.assertEqual(kinds(cell(triangles=[((0, 1, 2), (-1, -1, 1)), ((0, 2, 3), (0, 9, -1))])), [("wrong neighbour", 1)])
        self.assertEqual(kinds(cell(triangles=[((0, 1, 2), (-1, -1, 1)), ((0, 2, 3), (-1, -1, -1))])), [("one-way side", 0)])
        self.assertEqual(kinds(cell(triangles=[((0, 1, 2), (-1, -1, -1)), ((0, 2, 3), (-1, -1, -1))])), [("open seam", 0)])

    def test_a_side_that_leads_into_another_navmesh_is_left_alone(self):
        self.assertEqual(kinds(cell(triangles=[((0, 1, 2), (7, -1, 1)), ((0, 2, 3), (0, -1, -1))], flags={0: ["EdgeLink_0_1"]})), [])

    def test_the_lookup_grid(self):
        self.assertEqual(kinds(cell(grid=[(0,), (0,), (0, 1), (0, 1)])), [("not in the lookup grid", 1)])
        self.assertEqual(kinds(cell(grid=[(0, 1, 5), (0, 1), (0, 1), (0, 1)])), [])     # one too many does no harm
        self.assertEqual(kinds(cell(grid=[(0, 1)])), [("no lookup grid", -1)])

    def test_outside_its_box(self):
        text = re.sub("Max: .*", "Max: 50, 100, 0", cell())
        self.assertIn(("outside its own box", -1), kinds(text))

    def test_pieces(self):
        far = [*SQUARE, (200, 0, 0), (300, 0, 0), (300, 100, 0)]
        nav, = navmesh.in_text(cell(far, [((0, 1, 2), (-1, -1, 1)), ((0, 2, 3), (0, -1, -1)), ((4, 5, 6), (-1, -1, -1))]))
        self.assertEqual(navmesh.parts(nav), [{0, 1}, {2}])

    def test_a_text_that_is_broken(self):
        for text in (cell().replace("- 100, 0, 0", "- x, 0, 0"), cell().replace("Vertices: 0, 1, 2", "Vertices: 0, 1, -2"), cell(triangles=[((0, 1, 9), (-1, -1, -1))], grid=[]), re.sub("NavmeshGrid: .*", "NavmeshGrid: 0x0200", cell())):
            with self.assertRaises(navmesh.Broken):
                navmesh.in_text(text)


class WithThings(unittest.TestCase):
    def against(self, *things):
        nav, = navmesh.in_text(cell())
        placed = [standing.Placed(standing.Thing("000900:Ours.esp", "", name, at, (0, 0, 0), 1, standing.Mesh(box(*size))))
                  for name, at, size in things]
        return [(f.kind, f.triangle) for f in navmesh.against(nav, placed)]

    FLOOR = ("Floor01", (0, 0, 0), (-50, -50, -10, 150, 150, 0))

    def test_a_table_on_the_path(self):
        table = (-30, -30, 0, 30, 30, 60)
        self.assertEqual(self.against(self.FLOOR), [])
        self.assertEqual(self.against(self.FLOOR, ("Table01", (66, 33, 0), table)), [("something stands on the path", 0)])

    def test_tall_things_and_ceilings(self):
        """Nothing of a wardrobe is between 30 and 100 but its sides, and those are never over a place."""
        for high in (99, 101, 250):
            self.assertEqual(self.against(self.FLOOR, ("Wardrobe01", (66, 33, 0), (-30, -30, 0, 30, 30, high))),
                             [("something stands on the path", 0)], high)
        room = [(a, c, b) for a, b, c in box(-50, -50, 0, 150, 150, 256)]       # seen from inside
        nav, = navmesh.in_text(cell())
        placed = [standing.Placed(standing.Thing("000900:Ours.esp", "", "Room", (0, 0, 0), (0, 0, 0), 1, standing.Mesh(room)))]
        self.assertEqual(navmesh.against(nav, placed), [])

    def test_a_piece_with_a_floor_and_something_on_it(self):
        mesh = standing.Mesh([*box(-50, -50, 60, 150, 150, 70), *box(-50, -50, -10, 150, 150, 0)])
        nav, = navmesh.in_text(cell())
        placed = [standing.Placed(standing.Thing("000900:Ours.esp", "", "Piece", (0, 0, 0), (0, 0, 0), 1, mesh))]
        self.assertEqual({f.kind for f in navmesh.against(nav, placed)}, {"something stands on the path"})

    def test_what_is_walked_over_under_and_through(self):
        for name, size in (("Step01", (-30, -30, 0, 30, 30, 20)), ("Beam01", (-30, -30, 120, 30, 30, 140)), ("WRDoor01", (-30, -30, 0, 30, 30, 60))):
            self.assertEqual(self.against(self.FLOOR, (name, (66, 33, 0), size)), [], name)

    def test_no_floor(self):
        self.assertEqual(self.against(("Floor01", (0, 0, -200), (-50, -50, -10, 150, 150, 0))), [("no floor under it", 0), ("no floor under it", 1)])


class Command(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        self.repo, self.builds = os.path.join(self.home, "repo"), os.path.join(self.home, "builds")
        write(os.path.join(self.repo, "quest", "mod", "readme.txt"), "")
        write(os.path.join(self.repo, release.WORKFLOW), "")
        self.ours = os.path.join(self.repo, "quest", "source", "spriggit", "Ours.esp")
        write(os.path.join(self.ours, "RecordData.yaml"), "ModKey: Ours.esp\n")
        self.room = os.path.join(self.ours, "Cells", "0", "0", "OurRoom - 000800_Ours.esp", "RecordData.yaml")

    def mpm(self, *words):
        cfg = config.Config(mods_repo=self.repo, builds=self.builds)
        return run_mpm(["navmesh", "quest", *words], cfg)

    def test_nothing_wrong_and_nothing_there(self):
        write(self.room, cell())
        code, said = self.mpm("--no-things")
        self.assertEqual(code, 0, said)
        self.assertIn("1 navmesh(es) with 2 triangles in 1 cell(s): nothing wrong.", said)
        self.assertIn("no navmesh in a cell with 'attic'", self.mpm("--cell", "attic")[1])

    def test_the_grid_is_only_made_anew_when_asked(self):
        old = cell(grid=[(0,), (0,), (0,), (0,)]).replace("\n", "\r\n")
        write(self.room, "")
        with open(self.room, "w", encoding="utf-8", newline="") as f:
            f.write(old)
        code, said = self.mpm("--no-things")
        self.assertEqual(code, 1, said)
        self.assertIn("not in the lookup grid: 1", said)
        with open(self.room, encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), old)
        code, said = self.mpm("--no-things", "--fix-grid")
        self.assertEqual(code, 0, said)
        with open(self.room, encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), cell().replace("\n", "\r\n"))

    def test_a_fault_of_the_games_own_is_only_shown_with_all(self):
        faulty = cell(triangles=[((0, 1, 2), (-1, -1, -1)), ((0, 2, 3), (-1, -1, -1))], form="012345:Skyrim.esm")
        rel = os.path.join("Cells", "1", "1", "Inn - 012000_Skyrim.esm", "RecordData.yaml")
        write(os.path.join(self.ours, rel), faulty)
        write(os.path.join(self.builds, "vanilla-reference", "spriggit", "Skyrim.esm", rel), faulty)
        self.assertEqual(self.mpm("--no-things")[0], 0)
        self.assertEqual(self.mpm("--no-things", "--all")[0], 1)

    def test_two_parts_are_named(self):
        far = [*SQUARE, (200, 0, 0), (300, 0, 0), (300, 100, 0)]
        write(self.room, cell(far, [((0, 1, 2), (-1, -1, 1)), ((0, 2, 3), (0, -1, -1)), ((4, 5, 6), (-1, -1, -1))]))
        code, said = self.mpm("--no-things")
        self.assertEqual(code, 0, said)
        self.assertIn("OurRoom, navmesh 000801: in 2 parts", said)

    def test_release_check_warns(self):
        write(self.room, cell(grid=[(0,), (0,), (0, 1), (0, 1)]))
        said = [text for level, text in release.check(self.repo, "quest", "1.0.0", [], self.builds) if level == "warning"]
        self.assertIn("OurRoom, navmesh 000801: not in the lookup grid (1): py mpm.py navmesh quest --cell OurRoom", said)
        write(self.room, cell())
        self.assertFalse([t for _, t in release.check(self.repo, "quest", "1.0.0", [], self.builds) if "navmesh" in t])

    def test_without_the_games_files_the_navmesh_itself_is_still_checked(self):
        write(self.room, cell())
        code, said = self.mpm()
        self.assertEqual(code, 0, said)
        self.assertIn("What stands on the paths isn't looked at", said)


if __name__ == "__main__":
    unittest.main()
