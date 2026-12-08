"""mpm dds: the facts about textures (format, size, mipmaps, video memory) and their copies in MO2's mods."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, dds, mo2sync  # noqa: E402
from helpers import dds as dds_header, run_mpm, write  # noqa: E402

REL = os.path.join("textures", "mpm", "robe_d.dds")


class Facts(unittest.TestCase):
    def test_bc3_with_all_mipmaps(self):
        f = dds.facts(dds_header(256, 256, 9, "DXT5"))
        self.assertEqual((f.width, f.height, f.mips, f.format, f.cube, f.array), (256, 256, 9, "BC3", False, 1))
        # 16 bytes per 4x4 block: 64*64 + 32*32 + ... + 1*1 (4x4, 2x2 and 1x1 are one block each)
        self.assertEqual(f.vram, 16 * (4096 + 1024 + 256 + 64 + 16 + 4 + 1 + 1 + 1))

    def test_bc1_is_half_of_bc3(self):
        self.assertEqual(dds.facts(dds_header(256, 256, 1, "DXT1")).vram, 8 * 64 * 64)

    def test_no_mip_count_means_one(self):
        self.assertEqual(dds.facts(dds_header(64, 64, 0, "DXT5")).vram, 16 * 16 * 16)

    def test_a_cube_map_has_six_faces(self):
        f = dds.facts(dds_header(64, 64, 1, "DXT5", cube=True))
        self.assertTrue(f.cube)
        self.assertEqual(f.vram, 6 * 16 * 16 * 16)

    def test_bc7_from_the_dx10_header(self):
        f = dds.facts(dds_header(512, 256, 1, "BC7"))
        self.assertEqual((f.format, f.vram), ("BC7", 16 * 128 * 64))

    def test_plain_colour(self):
        self.assertEqual(dds.facts(dds_header(64, 32, 1, "raw32A")).vram, 64 * 32 * 4)

    def test_not_a_dds(self):
        with self.assertRaises(dds.NotDds):
            dds.facts(b"PNG and more")

    def test_sizes_are_shown_short(self):
        self.assertEqual(dds.size_text(1536), "1.5 KB")
        self.assertEqual(dds.size_text(22369621), "21.3 MB")


class Copies(unittest.TestCase):
    def setUp(self):
        self.inst = tempfile.mkdtemp(prefix="mpm-mo2-")
        self.m = mo2sync.Mo2(self.inst)
        self.ours = dds_header(256, 256, 9, "DXT5") + b"our pixels"
        write(os.path.join(self.m.mod_dir("[WIP] Robe"), REL), self.ours)
        write(os.path.join(self.m.mod_dir("Robe Retexture"), REL), dds_header(1024, 1024, 11, "BC7") + b"theirs")
        write(os.path.join(self.m.mod_dir("Robe Backup"), REL), self.ours)
        write(os.path.join(self.m.mod_dir("Something Else"), "textures", "other.dds"), self.ours)

    def test_same_path_in_other_mods(self):
        found = dds.copies(self.m, REL, self.ours, leave_out="[WIP] Robe")
        self.assertEqual(found, [("Robe Backup", True), ("Robe Retexture", False)])

    def test_the_path_from_a_file_in_a_mod(self):
        self.assertEqual(dds.game_path(os.path.join(self.m.mod_dir("[WIP] Robe"), REL)), REL.replace("\\", "/"))
        self.assertEqual(dds.game_path(os.path.join("C:", os.sep, "work", "robe_d.dds")), "")


class Command(unittest.TestCase):
    def setUp(self):
        self.inst = tempfile.mkdtemp(prefix="mpm-mo2-")
        self.m = mo2sync.Mo2(self.inst)
        self.ours = os.path.join(self.m.mod_dir("[WIP] Robe"), REL)
        write(self.ours, dds_header(256, 256, 9, "DXT5"))
        write(os.path.join(self.m.mod_dir("Robe Retexture"), REL), dds_header(1024, 1024, 11, "BC7"))
        self.cfg = config.Config()

    def run_dds(self, *argv):
        return run_mpm(["dds", *argv], self.cfg, mock.patch.object(mo2sync, "instance_mo2", return_value=self.m))

    def test_a_file(self):
        code, out = self.run_dds(self.ours)
        self.assertEqual(code, 0)
        for text in ("256x256", "BC3", "9 mipmaps", "85.4 KB"):
            self.assertIn(text, out)
        self.assertIn("Robe Retexture: different", out)

    def test_a_folder(self):
        code, out = self.run_dds(self.m.mod_dir("[WIP] Robe"))
        self.assertEqual(code, 0)
        self.assertIn("robe_d.dds", out)
        self.assertIn("1 texture(s)", out)

    def test_nothing_found(self):
        empty = tempfile.mkdtemp(prefix="mpm-empty-")
        code, out = self.run_dds(empty)
        self.assertEqual(code, 1)

    def test_changes_nothing(self):
        before = {os.path.join(r, f) for r, _, fs in os.walk(self.inst) for f in fs}
        self.run_dds(self.ours)
        self.assertEqual(before, {os.path.join(r, f) for r, _, fs in os.walk(self.inst) for f in fs})


if __name__ == "__main__":
    unittest.main()
