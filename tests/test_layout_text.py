"""mpm layout write: the layout's pieces written straight into the plugin's text, and read back.

Spriggit is a stand-in here: its "plugin" is one made of the form IDs in the text, and the text is kept beside it."""
import hashlib
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, layout, layout_place, layout_text, layout_write, mo2sync, plugin as plugin_file, spriggit  # noqa: E402
from helpers import plugin, run_mpm, write  # noqa: E402
from test_layout import HEAD, make_vanilla  # noqa: E402

Step = layout_place.Step
NAME = "Moth Priest - Test.esp"
HALL = "03B6AB:Skyrim.esm"
CELL = f"""FormKey: 000801:{NAME}
EditorID: TestCell
Persistent:
- MutagenObjectType: PlacedNpc
  FormKey: 000802:{NAME}
  EditorID: MPM_MQ_Someone
  Base: 000007:Skyrim.esm
  Placement:
    Position: 1, 2, 3
Temporary:
- MutagenObjectType: PlacedObject
  FormKey: 000803:{NAME}
  EditorID: MPM_T_hall
  Base: {HALL}
  Placement:
    Position: 0, 768, 0
    Rotation: 0, 0, 1.5707964
- MutagenObjectType: PlacedObject
  FormKey: 000804:{NAME}
  EditorID: MPM_T_lamp
  Base: 0879AC:Skyrim.esm
  Radius: 204
  LightData:
    FadeOffset: 0.5
    ShadowDepthBias: 4
  Scale: 0.7
  Placement:
    Position: 5, 6, 7
    Rotation: 0.17453292, 0, 0
- MutagenObjectType: PlacedObject
  FormKey: 000805:{NAME}
  EditorID: MPM_T_middle
  Base: {HALL}
  Placement: {{}}
MajorFlags:
- 0x40000
"""


def by_name(text):
    return {s.edid: s for s in layout_text.standing(text)}


class Reading(unittest.TestCase):
    def test_what_stands_in_the_cell(self):
        found = by_name(CELL)
        hall, lamp, middle = found["MPM_T_hall"], found["MPM_T_lamp"], found["MPM_T_middle"]
        self.assertEqual((hall.form, hall.base, hall.x, hall.y, hall.z), (f"000803:{NAME}", HALL, 0, 768, 0))
        self.assertAlmostEqual(hall.turn, 90, 3)
        self.assertEqual((hall.tilt, hall.scale, hall.light), ((0, 0), 1, None))
        self.assertAlmostEqual(lamp.tilt[0], 10, 3)
        self.assertEqual((lamp.scale, lamp.light), (0.7, (204, 0.5)))
        self.assertEqual((middle.x, middle.y, middle.z, middle.turn), (0, 0, 0, 0))

    def test_finds_the_cells_file(self):
        top = tempfile.mkdtemp()
        path = os.path.join(top, "Cells", "3", "7", f"TestCell - 000801_{NAME}", "RecordData.yaml")
        write(path, CELL.encode())
        write(os.path.join(top, "Cells", "3", "7", f"TestCell2 - 000809_{NAME}", "RecordData.yaml"), b"FormKey: x\n")
        self.assertEqual(layout_text.cell_file(top, "testcell"), path)
        self.assertEqual(layout_text.cell_file(top, "NoCell"), "")


class Writing(unittest.TestCase):
    def changed(self, *steps, forms=None):
        return layout_text.changed(CELL, NAME, steps, forms or {"DweHallBg1way01": HALL, "Lamp": "0879AC:Skyrim.esm"}, range(0x806, 0x1000))

    def test_a_new_piece_is_added_after_the_others(self):
        text, added = self.changed(Step("place", "MPM_T_new", "DweHallBg1way01", (10, -20.5, 0), 90))
        self.assertEqual(added, ["000806"])
        self.assertIn(f"""  Placement: {{}}
- MutagenObjectType: PlacedObject
  FormKey: 000806:{NAME}
  EditorID: MPM_T_new
  Base: {HALL}
  Placement:
    Position: 10, -20.5, 0
    Rotation: 0, 0, 1.5707964
MajorFlags:
""", text)
        self.assertEqual(text.replace(text[text.index("- MutagenObjectType: PlacedObject\n  FormKey: 000806"):text.index("MajorFlags")], ""), CELL)

    def test_tilt_scale_and_light(self):
        text, _ = self.changed(Step("place", "MPM_T_l", "Lamp", (1, 2, 3), 0, (350, 10), 0.8, (76, 0.8)),
                               Step("place", "MPM_T_z", "Lamp", (0, 0, 0), 0))
        lamp, plain = by_name(text)["MPM_T_l"], by_name(text)["MPM_T_z"]
        self.assertAlmostEqual(lamp.tilt[0], 350, 3)
        self.assertAlmostEqual(lamp.tilt[1], 10, 3)
        self.assertEqual((round(lamp.scale, 4), lamp.light[0], round(lamp.light[1], 4)), (0.8, 76, 0.8))
        self.assertEqual((plain.scale, plain.light, plain.form), (1, None, f"000807:{NAME}"))

    def test_a_moved_piece_keeps_everything_else(self):
        text, added = self.changed(Step("move", "MPM_T_lamp", "Lamp", (50, 60, 70), 180, (0, 0), 1, (100, 0.5)))
        self.assertEqual(added, [])
        self.assertIn(f"""  FormKey: 000804:{NAME}
  EditorID: MPM_T_lamp
  Base: 0879AC:Skyrim.esm
  Radius: 100
  LightData:
    FadeOffset: 0.5
    ShadowDepthBias: 4
  Placement:
    Position: 50, 60, 70
    Rotation: 0, 0, 3.1415927
- MutagenObjectType: PlacedObject
  FormKey: 000805""", text)

    def test_another_thing_under_the_same_name(self):
        text, _ = self.changed(Step("swap", "MPM_T_lamp", "DweHallBg1way01", (5, 6, 7), 0))
        lamp = by_name(text)["MPM_T_lamp"]
        self.assertEqual((lamp.base, lamp.light, lamp.form), (HALL, None, f"000804:{NAME}"))    # the lamp's light goes with it

    def test_no_number_left(self):
        with self.assertRaisesRegex(layout_text.CantWrite, "MPM_T_b: a light plugin has at most 4096"):
            layout_text.changed(CELL, NAME, [Step("place", f"MPM_T_{n}", "Lamp", (0, 0, 0), 0) for n in "ab"],
                                {"Lamp": HALL}, [0xFFF])

    def test_a_piece_moved_to_the_middle(self):
        text, _ = self.changed(Step("move", "MPM_T_hall", "DweHallBg1way01", (0, 0, 0), 0))
        hall = by_name(text)["MPM_T_hall"]
        self.assertEqual((hall.x, hall.y, hall.z, hall.turn), (0, 0, 0, 0))

    def test_a_cell_with_nothing_in_it_is_refused(self):
        with self.assertRaises(layout_text.CantWrite):
            layout_text.changed("FormKey: 000801:x.esp\nEditorID: TestCell\n", NAME,
                                [Step("place", "a", "Lamp", (0, 0, 0), 0)], {"Lamp": HALL}, [0x800])


class Lines(unittest.TestCase):
    def test_tilt_scale_and_light_in_a_layout_line(self):
        lay = layout.read(HEAD + "a Lamp at 1, 2, 3 turn 90 tilt 350.5, 10 scale 0.8 light 460, 1.8\nb Lamp at 1, 2, 3 scale 2\n")
        a, b = lay.pieces
        self.assertEqual((a.turn, a.tilt, a.scale, a.light), (90, (350.5, 10), 0.8, (460, 1.8)))
        self.assertEqual((b.turn, b.tilt, b.scale, b.light), (None, (0, 0), 2, None))
        spots, _ = layout.resolve(lay, None)
        self.assertEqual((spots[0].tilt, spots[0].scale, spots[0].light), ((350.5, 10), 0.8, (460, 1.8)))

    def test_light_on_something_that_is_no_light(self):
        lay = layout.read(HEAD + "a Table at 1, 2, 3 light 460, 1.8\nb Lamp at 9, 9, 99 light 460, 1.8\n")
        spots, _ = layout.resolve(lay, None)
        found = layout.check(lay, spots, {"Table": "1", "Lamp": "2"}, None, lights={"Lamp": (256, 1)})
        self.assertEqual([line for line, _ in found], [4])
        self.assertIn("isn't a light", found[0][1])


    def test_the_same_place_but_leaning_or_larger_is_no_double(self):
        lay = layout.read(HEAD + "a X at 0, 9, 0\nb X at 0, 9, 0 tilt 90, 0\nc X at 0, 9, 0 scale 2\n")
        spots, _ = layout.resolve(lay, None)
        self.assertEqual(layout.check(lay, spots, {"X": "1"}, None), [])

    def test_a_pile_is_no_double(self):
        """Two books on top of each other (Mzulft03 has them 4 units apart)."""
        lay = layout.read(HEAD + "a Book at 1, 2, 3\nb Book at 1, 2, 7\nc Book at 1, 2, 7\n")
        spots, _ = layout.resolve(lay, None)
        self.assertEqual([line for line, _ in layout.check(lay, spots, {"Book": "1"}, None)], [6])


class Steps(unittest.TestCase):
    def one(self, spot, stands, lights=None):
        return layout_place.steps([spot], "MPM_T_", [stands], lights)[0][0]

    def spot(self, **more):
        return layout.Spot("lamp", "Lamp", 5, 6, 7, 0, **more)

    def test_tilt_and_scale_count(self):
        lamp = by_name(CELL)["MPM_T_lamp"]
        self.assertEqual(self.one(self.spot(tilt=(10, 0), scale=0.7), lamp).do, "keep")
        self.assertEqual(self.one(self.spot(tilt=(0, 0), scale=0.7), lamp).do, "move")
        self.assertEqual(self.one(self.spot(tilt=(10, 0)), lamp).do, "move")

    def test_a_light_counts_only_when_the_layout_gives_one(self):
        lamp, base = by_name(CELL)["MPM_T_lamp"], {"Lamp": (256, 1)}
        self.assertEqual(self.one(self.spot(tilt=(10, 0), scale=0.7), lamp, base).do, "keep")
        self.assertEqual(self.one(self.spot(tilt=(10, 0), scale=0.7, light=(460, 1.5)), lamp, base).do, "keep")
        other = self.one(self.spot(tilt=(10, 0), scale=0.7, light=(400, 1.5)), lamp, base)
        self.assertEqual((other.do, other.light), ("move", (144, 0.5)))      # what the plugin keeps: the difference from the base


    def test_the_same_name_on_another_thing_is_a_swap(self):
        lamp = by_name(CELL)["MPM_T_lamp"]
        spot = self.spot(tilt=(10, 0), scale=0.7)
        self.assertEqual(layout_place.steps([spot], "MPM_T_", [lamp], None, {"Lamp": lamp.base})[0][0].do, "keep")
        self.assertEqual(layout_place.steps([spot], "MPM_T_", [lamp], None, {"Lamp": HALL})[0][0].do, "swap")


class FakeSpriggit:
    """to_text and to_plugin without Spriggit. spoil: changes the text it writes back into a plugin."""

    def __init__(self, folder, spoil=None):
        self.kept, self.spoil = {}, spoil
        self.make(folder)

    @staticmethod
    def _key(path):
        with open(path, "rb") as f:
            return hashlib.sha1(plugin_file.with_next_id(f.read(), 0)).hexdigest()

    def make(self, folder):
        self.folder = folder

    def bytes_of(self, text):
        ids = sorted({int(i, 16) for i in re.findall(r"FormKey: ([0-9A-F]{6}):" + re.escape(NAME), text)})
        return plugin(light=True, own_ids=tuple(ids), next_id=max(ids) + 1, version=1.71)

    def to_text(self, exe, path, out, version="", force=False):
        shutil.rmtree(out, ignore_errors=True)
        shutil.copytree(self.kept[self._key(path)], out)

    def to_plugin(self, exe, text, target, force=False):
        keep = os.path.join(self.folder, f"kept{len(self.kept)}")
        shutil.copytree(text, keep)
        if self.spoil:
            self.spoil(keep)
        words = ""
        for top, _, names in os.walk(keep):
            for n in names:
                with open(os.path.join(top, n), encoding="utf-8") as f:
                    words += f.read()
        write(target, self.bytes_of(words))
        self.kept[self._key(target)] = keep


class Command(unittest.TestCase):
    LAYOUT = "hall DweHallBg1way01 at 0, 768, 0 turn 90\nmore DweHallBg1way01 at 0, 1536, 0 tilt 5, 0\n"

    def setUp(self):
        self.top = tempfile.mkdtemp(prefix="mpm-layout-write-")
        make_vanilla(self.top)
        self.repo, self.mo2 = os.path.join(self.top, "mods"), os.path.join(self.top, "mo2")
        self.text = os.path.join(self.repo, "test", "source", "spriggit", NAME)
        self.cell = os.path.join(self.text, "Cells", "3", "7", f"TestCell - 000801_{NAME}", "RecordData.yaml")
        write(self.cell, CELL.replace("  EditorID: MPM_T_lamp\n", "").replace("  EditorID: MPM_T_middle\n", "").encode())
        write(os.path.join(self.text, "RecordData.yaml"), b"ModKey: x\n")
        self.fake = FakeSpriggit(os.path.join(self.top, "kept"))
        self.plugin = os.path.join(self.repo, "test", "mod", NAME)
        self.wip = os.path.join(self.mo2, "mods", "[WIP] Test", NAME)
        os.makedirs(os.path.dirname(self.plugin))
        self.fake.to_plugin("", self.text, self.plugin)
        write(self.wip, self.bytes(self.plugin))
        write(os.path.join(self.mo2, "profiles", "Mod Dev", "modlist.txt"), b"+[WIP] Test\n")
        exe = os.path.join(self.top, "spriggit.exe")
        write(exe, b"")
        self.cfg = config.Config(builds=os.path.join(self.top, "builds"), backups=os.path.join(self.top, "backups"),
                                 mods_repo=self.repo, lock_dir=tempfile.mkdtemp(), spriggit=exe,
                                 mo2_instance=self.mo2)
        self.file = os.path.join(self.top, "ruin.txt")

    def run_write(self, *argv, running=(), text=None):
        with open(self.file, "w", encoding="utf-8") as f:
            f.write(HEAD + (text or self.LAYOUT))
        return run_mpm(["layout", "write", self.file, *argv], self.cfg,
                       mock.patch.object(spriggit, "to_text", self.fake.to_text),
                       mock.patch.object(spriggit, "to_plugin", self.fake.to_plugin),
                       mock.patch.object(mo2sync, "running", lambda exe: exe in running))

    def bytes(self, path):
        with open(path, "rb") as f:
            return f.read()

    def test_without_apply_it_only_says_what_it_would_do(self):
        before = self.bytes(self.plugin)
        code, said = self.run_write()
        self.assertEqual(code, 0, said)
        self.assertIn("place MPM_T_more", said)
        self.assertIn("1 to do, 1 already in place", said)
        self.assertEqual(self.bytes(self.plugin), before)

    def test_apply_writes_the_plugin_its_text_and_the_copy_in_mo2(self):
        before = self.bytes(self.plugin)
        code, said = self.run_write("--apply")
        self.assertEqual(code, 0, said)
        info = plugin_file.read(self.bytes(self.plugin))
        self.assertEqual((sorted(info.own_ids), info.next_id), ([0x001, 0x801, 0x802, 0x803, 0x804, 0x805], 0x806))      # the lowest free number
        self.assertEqual(self.bytes(self.wip), self.bytes(self.plugin))
        with open(self.cell, encoding="utf-8") as f:
            self.assertAlmostEqual(by_name(f.read())["MPM_T_more"].tilt[0], 5, 3)
        kept = [os.path.join(top, n) for top, _, names in os.walk(self.cfg.backups) for n in names if n == NAME]
        self.assertIn(before, [self.bytes(k) for k in kept])
        code, said = self.run_write("--apply")
        self.assertIn("Nothing to do", said)

    def test_refused_while_the_ck_is_open(self):
        code, said = self.run_write("--apply", running=("CreationKit.exe",))
        self.assertEqual(code, 2, said)
        self.assertIn("Creation Kit is running", said)

    def test_refused_when_mo2_has_another_plugin(self):
        write(self.wip, self.bytes(self.wip)[:-4] + b"abcd")
        code, said = self.run_write("--apply")
        self.assertEqual(code, 2, said)
        self.assertIn("ck-done", said)

    def test_nothing_is_replaced_when_something_else_changed_on_the_way(self):
        def spoil(folder):
            path = os.path.join(folder, "RecordData.yaml")
            with open(path, "a", encoding="utf-8") as f:
                f.write("Author: gone\n")
        before = self.bytes(self.plugin)
        self.fake.spoil = spoil
        code, said = self.run_write("--apply")
        self.assertEqual(code, 1, said)
        self.assertIn("RecordData.yaml", said)
        self.assertEqual((self.bytes(self.plugin), self.bytes(self.wip)), (before, before))

    def names(self):
        with open(self.cell, encoding="utf-8") as f:
            return [s.edid for s in layout_text.standing(f.read()) if s.edid]

    def test_another_thing_under_the_same_name(self):
        self.assertEqual(self.run_write("--apply")[0], 0)
        code, said = self.run_write("--apply", text=self.LAYOUT.replace("more DweHallBg1way01", "more DweHallBg2way01"))
        self.assertEqual(code, 0, said)
        with open(self.cell, encoding="utf-8") as f:
            self.assertEqual(by_name(f.read())["MPM_T_more"].base, "04C564:Skyrim.esm")

    def test_text_older_than_the_plugin_places_nothing_twice(self):
        with open(self.cell, encoding="utf-8") as f:
            old = f.read()
        self.assertEqual(self.run_write("--apply")[0], 0)
        write(self.cell, old.encode())
        code, said = self.run_write("--apply")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.names().count("MPM_T_more"), 1)        # and the text is right again
        self.assertEqual(len(plugin_file.read(self.bytes(self.plugin)).own_ids), 6)

    def test_text_newer_than_the_plugin_is_no_crash(self):
        before = self.bytes(self.plugin)
        self.assertEqual(self.run_write("--apply")[0], 0)
        write(self.plugin, before)
        write(self.wip, before)
        code, said = self.run_write("--apply", text=self.LAYOUT.replace("1536", "1600"))
        self.assertEqual(code, 0, said)
        self.assertEqual(self.names().count("MPM_T_more"), 1)

    def test_the_kit_knows_afterwards_that_both_sides_have_it(self):
        """So a later change by the CK is newer, not "changed on both sides"."""
        self.assertEqual(self.run_write("--apply")[0], 0)
        record = mo2sync.read_record(mo2sync.record_file(self.cfg, os.path.dirname(self.wip)))
        self.assertEqual(record[NAME.lower()]["id"], mo2sync.git_blob(self.bytes(self.plugin)))

    def test_a_record_that_cannot_be_written_stops_nothing(self):
        """The plugins are already replaced then: the text must follow, and the next run writes the record."""
        with mock.patch.object(mo2sync, "write_record", side_effect=PermissionError("locked")):
            code, said = self.run_write("--apply")
        self.assertEqual(code, 0, said)
        self.assertIn("written into", said)
        self.assertIn("locked", said)
        self.assertEqual(mo2sync.read_record(mo2sync.record_file(self.cfg, os.path.dirname(self.wip))), {})
        code, said = self.run_write("--apply")
        self.assertIn("Nothing to do", said)
        self.assertIn(NAME.lower(), mo2sync.read_record(mo2sync.record_file(self.cfg, os.path.dirname(self.wip))))

    def test_a_locked_plugin_in_mo2_changes_nothing(self):
        before, real = self.bytes(self.plugin), os.replace

        def locked(src, dst):
            if dst == self.wip:
                raise PermissionError(5, "Access is denied", dst)
            real(src, dst)
        with mock.patch.object(os, "replace", locked):
            code, said = self.run_write("--apply")
        self.assertEqual(code, 1, said)
        self.assertIn("Nothing was replaced", said)
        self.assertEqual((self.bytes(self.plugin), self.bytes(self.wip)), (before, before))
        self.assertEqual(os.listdir(os.path.dirname(self.wip)), [NAME])
        self.assertEqual(os.listdir(os.path.dirname(self.plugin)), [NAME])

    def test_a_locked_plugin_in_the_repo_puts_mo2s_back(self):
        before, real = self.bytes(self.plugin), os.replace

        def locked(src, dst):
            if dst == self.plugin:
                raise PermissionError(5, "Access is denied", dst)
            real(src, dst)
        with mock.patch.object(os, "replace", locked):
            code, said = self.run_write("--apply")
        self.assertEqual(code, 1, said)
        self.assertEqual((self.bytes(self.plugin), self.bytes(self.wip)), (before, before))

    def test_a_ck_that_saved_meanwhile_is_not_overwritten(self):
        def save(folder):
            write(self.wip, b"the CK's work")
        self.fake.spoil = save
        code, said = self.run_write("--apply")
        self.assertEqual(code, 2, said)
        self.assertEqual(self.bytes(self.wip), b"the CK's work")

    def test_a_thing_from_a_plugin_that_is_no_master_of_ours(self):
        guard = os.path.join(self.top, "builds", "vanilla-reference", "spriggit", "Dawnguard.esm")
        write(os.path.join(guard, "Statics", "Coffin - 0000BB_Dawnguard.esm.yaml"), b"FormKey: 0000BB:Dawnguard.esm\nEditorID: Coffin\n")
        for argv in ((), ("--apply",)):
            code, said = self.run_write(*argv, text="g Coffin at 1, 2, 3\n")
            self.assertEqual(code, 2, said)
            self.assertIn("Coffin (Dawnguard.esm)", said)

    def test_people_are_left_to_the_ck(self):
        sky = os.path.join(self.top, "builds", "vanilla-reference", "spriggit", "Skyrim.esm")
        write(os.path.join(sky, "Npcs", "Guard - 0000AA_Skyrim.esm.yaml"), b"FormKey: 0000AA:Skyrim.esm\nEditorID: Guard\n")
        code, said = self.run_write("--apply", text="g Guard at 1, 2, 3\n")
        self.assertEqual(code, 2, said)
        self.assertIn("Guard", said)


if __name__ == "__main__":
    unittest.main()
