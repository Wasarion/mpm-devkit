import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import cli, config, vanilla  # noqa: E402
from helpers import bsa, write  # noqa: E402


def fake_game():
    """A game folder with a few made-up vanilla archives and one mod archive."""
    game = tempfile.mkdtemp(prefix="mpm-game-")
    data = os.path.join(game, "Data")
    write(os.path.join(data, "Skyrim - Meshes0.bsa"), bsa({
        "meshes\\clothes\\mothpriest\\robes.nif": b"vanilla robe",
        "meshes\\clothes\\mothpriest\\sandals.nif": b"vanilla sandals",
        "meshes\\weapons\\iron\\sword.nif": b"sword",
    }))
    write(os.path.join(data, "Skyrim - Textures1.bsa"), bsa({
        "textures\\clothes\\mothpriest\\robes.dds": b"robe texture",
    }, compress={"textures\\clothes\\mothpriest\\robes.dds"}))
    write(os.path.join(data, "Dawnguard.bsa"), bsa({
        "meshes\\clothes\\mothpriest\\robes.nif": b"dawnguard robe",   # same path: the later archive wins
    }))
    write(os.path.join(data, "SomeMod.bsa"), bsa({
        "meshes\\clothes\\mothpriest\\modded.nif": b"not vanilla",
    }))
    return game


class Archives(unittest.TestCase):
    def test_only_bethesda_archives_in_game_order(self):
        names = [os.path.basename(p) for p in vanilla.archives(os.path.join(fake_game(), "Data"))]
        self.assertEqual(names, ["Skyrim - Meshes0.bsa", "Skyrim - Textures1.bsa", "Dawnguard.bsa"])

    def test_creation_club_archives_come_last(self):
        game = fake_game()
        write(os.path.join(game, "Data", "ccbgssse001-fish.bsa"), bsa({"meshes\\a\\b.nif": b"x"}))
        write(os.path.join(game, "Data", "Update.bsa"), bsa({"meshes\\a\\c.nif": b"x"}))
        names = [os.path.basename(p) for p in vanilla.archives(os.path.join(game, "Data"))]
        self.assertEqual(names, ["Skyrim - Meshes0.bsa", "Skyrim - Textures1.bsa", "Update.bsa",
                                 "Dawnguard.bsa", "ccbgssse001-fish.bsa"])


class Find(unittest.TestCase):
    def test_pattern_with_forward_slashes_and_any_case(self):
        found = vanilla.find(os.path.join(fake_game(), "Data"), ["Meshes/Clothes/MothPriest/*"])
        self.assertEqual(sorted(m.path for m in found),
                         ["meshes\\clothes\\mothpriest\\robes.nif", "meshes\\clothes\\mothpriest\\sandals.nif"])

    def test_the_later_archive_wins(self):
        found = vanilla.find(os.path.join(fake_game(), "Data"), ["meshes/clothes/mothpriest/robes.nif"])
        self.assertEqual([os.path.basename(m.archive) for m in found], ["Dawnguard.bsa"])

    def test_mod_archives_are_never_searched(self):
        self.assertEqual(vanilla.find(os.path.join(fake_game(), "Data"), ["*modded*"]), [])

    def test_several_patterns(self):
        found = vanilla.find(os.path.join(fake_game(), "Data"), ["*robes.nif", "*robes.dds"])
        self.assertEqual(len(found), 2)


class Extract(unittest.TestCase):
    def test_writes_files_under_their_game_path(self):
        data = os.path.join(fake_game(), "Data")
        out = tempfile.mkdtemp()
        made = vanilla.extract(vanilla.find(data, ["*mothpriest*"]), out)
        self.assertEqual(len(made), 3)
        with open(os.path.join(out, "meshes", "clothes", "mothpriest", "robes.nif"), "rb") as f:
            self.assertEqual(f.read(), b"dawnguard robe")
        with open(os.path.join(out, "textures", "clothes", "mothpriest", "robes.dds"), "rb") as f:
            self.assertEqual(f.read(), b"robe texture")   # this one was compressed in the archive

    def test_never_overwrites_without_force(self):
        data = os.path.join(fake_game(), "Data")
        out = tempfile.mkdtemp()
        matches = vanilla.find(data, ["*sword.nif"])
        vanilla.extract(matches, out)
        with self.assertRaises(FileExistsError):
            vanilla.extract(matches, out)
        vanilla.extract(matches, out, force=True)


class Command(unittest.TestCase):
    def run_cli(self, game, *argv, builds=""):
        buf = io.StringIO()
        cfg = config.Config(game_dir=game, builds=builds)
        with mock.patch.object(config, "load", return_value=cfg), redirect_stdout(buf):
            code = cli.main(["vanilla", *argv])
        return code, buf.getvalue()

    def test_list_extracts_nothing(self):
        out = os.path.join(tempfile.mkdtemp(), "ref")
        code, text = self.run_cli(fake_game(), "*mothpriest*", "--list", "--out", out)
        self.assertEqual(code, 0)
        self.assertIn("sandals.nif", text)
        self.assertFalse(os.path.exists(out))

    def test_extracts_and_reminds_it_is_reference_only(self):
        out = os.path.join(tempfile.mkdtemp(), "ref")
        code, text = self.run_cli(fake_game(), "*sword.nif", "--out", out)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(os.path.join(out, "meshes", "weapons", "iron", "sword.nif")))
        self.assertIn("reference only", text)

    def test_by_default_the_files_go_into_the_builds_folder(self):
        # not the folder mpm runs in, which may be a repo: Bethesda's files must never be committed
        builds = tempfile.mkdtemp()
        here = os.getcwd()
        code, text = self.run_cli(fake_game(), "*sword.nif", builds=builds)
        self.assertEqual(code, 0, text)
        self.assertTrue(os.path.isfile(os.path.join(builds, "vanilla-reference", "meshes", "weapons", "iron",
                                                    "sword.nif")))
        self.assertFalse(os.path.exists(os.path.join(here, "vanilla-reference", "meshes", "weapons", "iron")))

    def test_nothing_found(self):
        code, text = self.run_cli(fake_game(), "*nothing*", "--out", tempfile.mkdtemp())
        self.assertEqual(code, 1)

    def test_a_broken_archive_is_named(self):
        game = fake_game()
        write(os.path.join(game, "Data", "Skyrim - Broken.bsa"), b"BSA\x00 cut short")
        code, text = self.run_cli(game, "*sword.nif", "--out", tempfile.mkdtemp())
        self.assertEqual(code, 1, text)
        self.assertIn("Skyrim - Broken.bsa", text)

    def test_no_game_folder(self):
        code, text = self.run_cli("", "*", "--out", tempfile.mkdtemp())
        self.assertEqual(code, 2)
        self.assertIn("Refused:", text)
        self.assertIn("game_dir", text)


if __name__ == "__main__":
    unittest.main()
