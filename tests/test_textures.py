"""`release --check` on textures, by what each one is for (its name's ending). The rules follow what
Skyrim SE's own textures use (sampled from the vanilla archives, 5 Dec): every normal map is BC3 with
the shine (specular) mask in its alpha, environment maps (_e) are cube maps, nothing is sRGB, and
textures above 4096 are next to none."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import release  # noqa: E402
from helpers import dds  # noqa: E402


def found(rel, data):
    return release._check_dds(data, rel)


def levels(rel, data):
    return [level for level, _ in found(rel, data)]


def text(rel, data):
    return "\n".join(t for _, t in found(rel, data))


class Textures(unittest.TestCase):
    def test_ours_pass(self):
        # what our mods have: BC7 diffuse and normal maps, a BC1 glow map
        self.assertEqual(found("textures/a/duskwing.dds", dds(1024, 2048, 12, "BC7")), [])
        self.assertEqual(found("textures/a/duskwing_n.dds", dds(512, 1024, 11, "BC7")), [])
        self.assertEqual(found("textures/a/tablet_g.dds", dds(1024, 1024, 11, "DXT1")), [])
        self.assertEqual(found("textures/a/rock_n.dds", dds(512, 512, 10, "DXT5")), [])
        self.assertEqual(found("textures/a/sky_e.dds", dds(256, 256, 9, "DXT1", cube=True)), [])

    def test_the_old_checks_stay(self):
        self.assertIn("not a valid DDS", text("textures/a/x.dds", b"nope"))
        self.assertIn("power of two", text("textures/a/x.dds", dds(300, 256)))
        self.assertIn("no mipmaps", text("textures/a/x.dds", dds(256, 256, mips=1)))

    def test_srgb(self):
        self.assertEqual(levels("textures/a/x.dds", dds(fmt="BC7_SRGB")), ["warning"])
        self.assertIn("sRGB", text("textures/a/x.dds", dds(fmt="BC1_SRGB")))

    def test_a_format_the_game_doesnt_use(self):
        self.assertIn("BC6H", text("textures/a/x.dds", dds(fmt="BC6H")))
        self.assertEqual(levels("textures/a/x.dds", dds(fmt="RGBA16F")), ["warning"])

    def test_too_big(self):
        self.assertIn("8192", text("textures/a/x.dds", dds(8192, 8192, 14, "BC7")))
        self.assertEqual(found("textures/a/x.dds", dds(4096, 4096, 13, "BC7")), [])

    def test_a_normal_map_with_one_channel(self):
        self.assertEqual(levels("textures/a/x_n.dds", dds(fmt="ATI1")), ["warning"])

    def test_a_normal_map_without_a_shine_mask(self):
        for fmt in ("DXT1", "ATI2", "BC5", "raw24"):
            self.assertEqual(levels("textures/a/x_n.dds", dds(fmt=fmt)), ["info"], fmt)
            self.assertIn("matte", text("textures/a/x_n.dds", dds(fmt=fmt)))

    def test_model_space_normals_are_left_alone(self):
        self.assertEqual(found("textures/a/body_msn.dds", dds(fmt="DXT1")), [])

    def test_an_environment_map_that_isnt_a_cube(self):
        self.assertEqual(levels("textures/a/x_e.dds", dds(fmt="DXT1")), ["info"])
        self.assertIn("cube", text("textures/a/x_e.dds", dds(fmt="DXT1")))


if __name__ == "__main__":
    unittest.main()
