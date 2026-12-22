"""mpm layout furnish: find the vanilla room built like ours, and copy the things that stand in it."""
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, layout, layout_furnish, records  # noqa: E402
from mpm.commands import layout as layout_command  # noqa: E402
from helpers import run_mpm, write  # noqa: E402
from test_layout import BEND, HALL, HEAD, cell, make_vanilla, piece  # noqa: E402

LAMP, TABLE, CHEST = "0879AC:Skyrim.esm", "0889AF:Skyrim.esm", "020650:Skyrim.esm"
QUARTER = math.pi / 2


def ref(form, base, x, y, z=0, turns=(0, 0, 0), extra=""):
    return (f"- MutagenObjectType: PlacedObject\n  FormKey: {form}\n  Base: {base}\n{extra}  Placement:\n"
            f"    Position: {x}, {y}, {z}\n    Rotation: {turns[0]}, {turns[1]}, {turns[2]}\n")


class Turning(unittest.TestCase):
    def test_upright_things_just_turn(self):
        self.assertEqual(layout_furnish.turned((0, 0, 30), 90), (0, 0, 120))
        self.assertEqual(layout_furnish.turned((0, 0, 300), 90), (0, 0, 30))

    def test_a_leaning_thing_leans_the_same_way_in_its_room(self):
        """Turning a thing about the world's Z must turn where its own axes point, by just that much."""
        for turns in ((20, 0, 0), (10, 350, 45), (0, 85, 120), (90, 0, 10), (0, 90, 33), (0, 270, 33)):
            for t in (0, 90, 180, 270, 37):
                new = layout_furnish.turned(turns, t)
                for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
                    x, y, z = layout_furnish.pointing(turns, axis)
                    r = math.radians(t)
                    want = (x * math.cos(r) + y * math.sin(r), -x * math.sin(r) + y * math.cos(r), z)
                    got = layout_furnish.pointing(new, axis)
                    self.assertTrue(all(abs(a - b) < 0.01 for a, b in zip(want, got)), (turns, t, axis, want, got))


class Command(unittest.TestCase):
    """RuinC is our room, turned 90 and somewhere else, with things in it. RuinA and RuinB have only halls."""

    def setUp(self):
        self.top = tempfile.mkdtemp(prefix="mpm-furnish-")
        sky = make_vanilla(self.top)
        things = {"Lights/Lamp - 0879AC_Skyrim.esm.yaml": f"FormKey: {LAMP}\nEditorID: Lamp\nRadius: 256\nFadeValue: 1\n",
                  "Statics/Table - 0889AF_Skyrim.esm.yaml": f"FormKey: {TABLE}\nEditorID: Table\n",
                  "Containers/Chest - 020650_Skyrim.esm.yaml": f"FormKey: {CHEST}\nEditorID: Chest\n"}
        for name, text in things.items():
            write(os.path.join(sky, *name.split("/")), text.encode())
        # our room: hall at 0,0 and bend 768 north of it, turned 90. In RuinC everything is turned 90 and moved by 5000, 100, 64:
        # north has become east.
        write(os.path.join(sky, "Cells", "2", "2", "RuinC - 000C01_Skyrim.esm", "RecordData.yaml"), cell(
            "000C01:Skyrim.esm", "RuinC",
            piece("000C10:Skyrim.esm", HALL, 5000, 100, 64, QUARTER), piece("000C11:Skyrim.esm", BEND, 5768, 100, 64, 2 * QUARTER),
            ref("000C12:Skyrim.esm", TABLE, 5010, 80, 64, (0, 0, QUARTER), "  Scale: 0.8\n"),
            ref("000C13:Skyrim.esm", LAMP, 5768, 100, 264, extra="  Radius: 100\n  LightData:\n    FadeOffset: 0.5\n"),
            ref("000C14:Skyrim.esm", CHEST, 5000, 100, 64),
            ref("000C15:Skyrim.esm", TABLE, 5000, 100, 64, extra="  EnableParent:\n    Reference: 000C10:Skyrim.esm\n"),
            ref("000C16:Skyrim.esm", TABLE, 5000, 100, 64).replace("  Base:", "  MajorRecordFlagsRaw: 2048\n  Base:"),
            ref("000C17:Skyrim.esm", TABLE, 9000, 100, 64)).encode())
        self.cfg = config.Config(builds=os.path.join(self.top, "builds"), mods_repo=os.path.join(self.top, "mods"))
        self.file = os.path.join(self.top, "ruin.txt")
        with open(self.file, "w", encoding="utf-8") as f:
            f.write(HEAD + "no1 DweHallBg1way01 at 0, 0, 0 turn 0\nno2 DweHallBg2way01 at 0, 768, 0 turn 90\nnox1 DweHallBg1way01 at 0, 9000, 0\n")

    def furnish(self, *argv):
        return run_mpm(["layout", "furnish", self.file, *argv], self.cfg)

    def text(self):
        with open(self.file, encoding="utf-8") as f:
            return f.read()

    def test_lists_the_vanilla_rooms_best_first(self):
        code, said = self.furnish("--room", "no")
        self.assertEqual(code, 0, said)
        rows = [line for line in said.splitlines() if "Ruin" in line]
        self.assertIn("RuinA", " ".join(rows))          # hall and bend, as ours
        first = {r.split()[1] for r in rows[:2]}
        self.assertEqual(first, {"RuinA", "RuinC"})
        c = next(r for r in rows if "RuinC" in r)
        self.assertIn("2 of 2", c)
        self.assertIn("2 things", c)

    def pick(self):
        said = self.furnish("--room", "no")[1]
        return next(line.split()[0].rstrip(".") for line in said.splitlines() if "RuinC" in line)

    def test_the_lines_of_a_room(self):
        before = self.text()
        code, said = self.furnish("--room", "no", "--from", self.pick())
        self.assertEqual(code, 0, said)
        # 10 east, 20 south of the hall in RuinC (which faces east): in ours 20 east, 10 north
        self.assertRegex(said, r"no_02 +Table +at 20, 10, 0 +turn 0 scale 0\.8")
        self.assertRegex(said, r"no_01 +Lamp +at 0, 768, 200 +turn 270 light 356, 1\.5")
        self.assertNotIn("no_03", said)
        self.assertIn("Chest", said)            # named as left out
        self.assertIn("2 that only appear", said)
        self.assertEqual(self.text(), before)

    def test_apply_adds_the_lines_and_they_can_be_read(self):
        n = self.pick()
        code, said = self.furnish("--room", "no", "--from", n, "--apply")
        self.assertEqual(code, 0, said)
        lay = layout.read(self.text())
        table = next(p for p in lay.pieces if p.base == "Table")
        self.assertEqual((table.name, table.at, table.scale), ("no_02", (20, 10, 0), 0.8))
        code, said = self.furnish("--room", "no", "--from", n, "--apply")
        self.assertEqual(code, 2, said)
        self.assertIn("no_01", said)

    def test_skip_and_take(self):
        n = self.pick()
        self.assertNotIn("Table  ", self.furnish("--room", "no", "--from", n, "--skip", "^Table")[1])
        self.assertRegex(self.furnish("--room", "no", "--from", n, "--take", "^Chest")[1], r"no_0\d +Chest +at")

    def test_a_light_a_later_plugin_changed(self):
        """Both furnish (which adds the base light's own) and check know it as the last plugin has it."""
        update = os.path.join(self.top, "builds", "vanilla-reference", "spriggit", "Update.esm")
        write(os.path.join(update, "Lights", "Lamp - 0879AC_Skyrim.esm.yaml"),
              f"FormKey: {LAMP}\nEditorID: Lamp\nRadius: 512\nFadeValue: 2\n".encode())
        self.assertIn("light 612, 2.5", self.furnish("--room", "no", "--from", self.pick())[1])
        known = layout_command._known(self.cfg, [layout.Spot("a", "Lamp", 0, 0, 0, 0)])
        self.assertEqual(known.lights, {"Lamp": (512, 2)})

    def test_a_piece_of_the_room_with_a_problem(self):
        with open(self.file, "a", encoding="utf-8") as f:
            f.write("no3 DweHallBg1way01 next to nobody, north\n")
        code, said = self.furnish("--room", "no")
        self.assertEqual(code, 2, said)
        self.assertIn("nobody", said)

    def test_no_such_room(self):
        code, said = self.furnish("--room", "zz")
        self.assertEqual(code, 2, said)
        self.assertIn("zz1", said)


class What(unittest.TestCase):
    def test_the_rooms_own_shell_is_left_out_and_what_stands_in_it_is_not(self):
        shell = layout_furnish.shell_of(["DweRmLgCorIn01", "DweHallBg1way01"])
        for edid, want in (("DweRmLgWall02", False), ("DweRmSmMid01", False), ("DweHallLgEndCapExBg01", False),
                           ("DweRmLgColumn01", True), ("DwePlatBgWall01", True), ("DweRmSmWall01Shelf01", True), ("DwePipe1way01", True), ("DwePtnWall01", True),
                           ("DweWallSconce01", True), ("DweDoorLarge01", False), ("RoomMarker", False)):
            self.assertEqual(layout_furnish.wanted(edid, "Statics", shell, None, None), want, edid)
        self.assertFalse(layout_furnish.wanted("TrapFire", "Activators", shell, None, None))


    def test_what_was_copied_before_is_no_shell(self):
        spots = [layout.Spot("no1", "DweRmSmMid01", 0, 0, 0, 0), layout.Spot("bo_44", "DwePlatBgStairSingle01", 0, 0, 0, 0)]
        self.assertEqual(layout_furnish.shell_of(layout_furnish.built(spots)), ("DweRm",))


class Lines(unittest.TestCase):
    def test_no_minus_zero(self):
        t = layout_furnish.Thing("Table", (-0.01, 0, 5), (0, 0, 0), 1, None, "")
        self.assertIn("at 0, 0, 5  turn 0", layout_furnish.line_of("a", t))


class Changed(unittest.TestCase):
    def test_a_thing_a_later_plugin_changed_counts_once_as_that_one_has_it(self):
        old = records.Placed("Skyrim.esm", "000001:Skyrim.esm", "", TABLE, "X", 0, 0, 0, 0)
        new = old._replace(plugin="Update.esm", x=50)
        self.assertEqual(layout_furnish.newest([new, old]), [new])


if __name__ == "__main__":
    unittest.main()
