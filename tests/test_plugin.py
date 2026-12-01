import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import plugin  # noqa: E402
from helpers import plugin as make_plugin  # noqa: E402


class PluginHeader(unittest.TestCase):
    def test_reads_flags_and_masters(self):
        info = plugin.read(make_plugin(masters=("Skyrim.esm", "Dawnguard.esm"), light=True))
        self.assertTrue(info.light)
        self.assertFalse(info.master)
        self.assertEqual(info.masters, ["Skyrim.esm", "Dawnguard.esm"])

    def test_counts_only_our_own_records(self):
        data = make_plugin(own_ids=(0x800, 0x801, 0x802), other=(0x00012E46,))
        info = plugin.read(data)
        self.assertEqual(sorted(info.own_ids), [0x800, 0x801, 0x802])
        self.assertEqual(info.overrides, 1)

    def test_not_a_plugin(self):
        with self.assertRaises(ValueError):
            plugin.read(b"BSA\0" + b"\0" * 40)


class PluginProblems(unittest.TestCase):
    def test_light_plugin_in_range_is_fine(self):
        self.assertEqual(plugin.problems(plugin.read(make_plugin(light=True, own_ids=(0x800, 0xFFF)))), [])

    def test_light_plugin_out_of_range(self):
        found = plugin.problems(plugin.read(make_plugin(light=True, own_ids=(0x800, 0x1000))))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], "error")
        self.assertIn("0x001000", found[0][1])

    def test_small_full_plugin_could_be_light(self):
        found = plugin.problems(plugin.read(make_plugin(light=False, own_ids=(0x800,))))
        self.assertEqual([level for level, _ in found], ["warning"])


if __name__ == "__main__":
    unittest.main()
