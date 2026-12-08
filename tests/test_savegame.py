"""mpm/savegame.py reads which plugins a save needs; mpm ready warns when the test save needs one that's off."""
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import mo2sync, ready, savegame  # noqa: E402
from helpers import write  # noqa: E402

SAVE = "Save9_00000000_1_507269736F6E6572_Tamriel_000045_20261206104448_1_1"


def wstring(text: str) -> bytes:
    data = text.encode("cp1252")
    return struct.pack("<H", len(data)) + data


def literals(data: bytes) -> bytes:
    """One LZ4 block that holds data as literals only (a valid block, just not smaller)."""
    n = len(data)
    if n < 15:
        return bytes([n << 4]) + data
    rest, extra = n - 15, b""
    while rest >= 255:
        extra += b"\xff"
        rest -= 255
    return bytes([0xF0]) + extra + bytes([rest]) + data


def ess(plugins, light=(), compressed=True) -> bytes:
    """A Skyrim SE save with just enough in it: the header, a 2x1 screenshot and the plugin lists."""
    header = (struct.pack("<II", 12, 9) + wstring("Prisoner") + struct.pack("<I", 1) + wstring("Skyrim")
              + wstring("Morndas, 8:00") + wstring("NordRace") + struct.pack("<HffQ", 0, 0.0, 100.0, 0)
              + struct.pack("<II", 2, 1) + struct.pack("<H", 2 if compressed else 0))
    lists = bytes([len(plugins)]) + b"".join(wstring(p) for p in plugins)
    body = (bytes([78]) + struct.pack("<I", len(lists)) + lists
            + struct.pack("<H", len(light)) + b"".join(wstring(p) for p in light) + b"rest of the save")
    if compressed:
        block = literals(body)
        body = struct.pack("<II", len(body), len(block)) + block
    return b"TESV_SAVEGAME" + struct.pack("<I", len(header)) + header + b"\x00" * 8 + body


class Reader(unittest.TestCase):
    def path(self, data):
        folder = tempfile.mkdtemp(prefix="mpm-save-")
        write(os.path.join(folder, "s.ess"), data)
        return os.path.join(folder, "s.ess")

    def test_plugins_of_a_compressed_save(self):
        self.assertEqual(savegame.plugins(self.path(ess(["Skyrim.esm", "Moth Priest - Main Quest.esp"], ["A.esl"]))),
                         ["Skyrim.esm", "Moth Priest - Main Quest.esp", "A.esl"])

    def test_plugins_of_an_uncompressed_save(self):
        self.assertEqual(savegame.plugins(self.path(ess(["Skyrim.esm"], compressed=False))), ["Skyrim.esm"])

    def test_a_long_plugin_list(self):
        names = [f"Plugin number {i}.esp" for i in range(40)]      # more than 15 literals' worth
        self.assertEqual(savegame.plugins(self.path(ess(names))), names)

    def test_not_a_save(self):
        with self.assertRaises(savegame.Unreadable):
            savegame.plugins(self.path(b"not a save at all"))

    def test_a_save_cut_short(self):
        with self.assertRaises(savegame.Unreadable):
            savegame.plugins(self.path(ess(["Skyrim.esm", "Other.esp"])[:-30]))


class TestSaveCheck(unittest.TestCase):
    """ready.test_saves: does each mod's test save find all its plugins on in Mod Dev?"""

    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="mpm-repo-")
        write(os.path.join(self.repo, "main-quest", "mod", "x.txt"), "x")
        write(os.path.join(self.repo, "main-quest", "mod.json"), '{"test_save": "%s", "tests": []}' % SAVE)
        self.inst = tempfile.mkdtemp(prefix="mpm-mo2-")
        self.profile = os.path.join(self.inst, "profiles", "Mod Dev")
        write(os.path.join(self.profile, "settings.ini"), "[General]\nLocalSaves=true\n")
        write(os.path.join(self.profile, "plugins.txt"),
              "# This file is used by Skyrim\n*Moth Priest - Main Quest.esp\nMoth Priest - Dialogue Probe.esp\n")
        self.game = tempfile.mkdtemp(prefix="mpm-game-")
        write(os.path.join(self.game, "Skyrim.ccc"), "ccBGSSSE001-Fish.esm\n")
        self.m = mo2sync.Mo2(self.inst)

    def save(self, plugins):
        write(os.path.join(self.profile, "saves", SAVE + ".ess"), ess(plugins))

    def found(self):
        return ready.test_saves(self.repo, self.m, self.game)

    def test_all_plugins_on(self):
        self.save(["Skyrim.esm", "Update.esm", "ccBGSSSE001-Fish.esm", "moth priest - main quest.esp"])
        found = self.found()
        self.assertEqual([c.level for c in found], ["ok"])
        self.assertIn("main-quest", found[0].text)

    def test_a_plugin_that_is_off(self):
        self.save(["Skyrim.esm", "Moth Priest - Main Quest.esp", "Moth Priest - Dialogue Probe.esp"])
        found = self.found()
        self.assertEqual([c.level for c in found], ["warn"])
        self.assertIn("Moth Priest - Dialogue Probe.esp", found[0].text)
        self.assertNotIn("Main Quest.esp", found[0].text)

    def test_a_plugin_not_in_the_list_at_all(self):
        self.save(["Skyrim.esm", "Gone.esp"])
        self.assertIn("Gone.esp", " ".join(c.text for c in self.found() if c.level == "warn"))

    def test_the_save_is_missing(self):
        found = self.found()
        self.assertEqual([c.level for c in found], ["warn"])
        self.assertIn("isn't in", found[0].text)

    def test_saves_in_my_games_without_local_saves(self):
        write(os.path.join(self.profile, "settings.ini"), "[General]\nLocalSettings=true\n")
        self.save(["Skyrim.esm"])            # in the profile, but the game looks in My Games
        my_games = tempfile.mkdtemp(prefix="mpm-mygames-")
        write(os.path.join(my_games, SAVE + ".ess"), ess(["Skyrim.esm"]))
        self.assertEqual([c.level for c in ready.test_saves(self.repo, self.m, self.game, my_games)], ["ok"])

    def test_an_unreadable_save(self):
        write(os.path.join(self.profile, "saves", SAVE + ".ess"), b"junk")
        self.assertEqual([c.level for c in self.found()], ["warn"])

    def test_mods_without_a_test_save_say_nothing(self):
        write(os.path.join(self.repo, "main-quest", "mod.json"), '{"tests": []}')
        self.assertEqual(self.found(), [])


if __name__ == "__main__":
    unittest.main()
