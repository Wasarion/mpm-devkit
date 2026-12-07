import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import plugin  # noqa: E402
from helpers import plugin as make_plugin, navmesh_groups  # noqa: E402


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
        found = plugin.problems(plugin.read(make_plugin(light=True, own_ids=(0x800, 0x1000), next_id=0x1001)))
        found = [f for f in found if f[0] == "error"]    # (0x1001 also warns: past the range)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], "error")
        self.assertIn("0x001000", found[0][1])

    def test_small_full_plugin_could_be_light(self):
        found = plugin.problems(plugin.read(make_plugin(light=False, own_ids=(0x800,))))
        self.assertEqual([level for level, _ in found], ["warning"])


    def test_next_object_id_past_the_light_range_warns(self):
        # the CK once handed out 0x1010: the next record it makes would be outside the range
        found = plugin.problems(plugin.read(make_plugin(light=True, next_id=0x1010)))
        self.assertEqual([level for level, _ in found], ["warning"])
        self.assertIn("0x001010", found[0][1])

    def test_next_object_id_just_after_the_range_is_fine(self):
        # 0x1000 is what the CK writes once 0xFFF is used: nothing new has been made out of range
        self.assertEqual(plugin.problems(plugin.read(make_plugin(light=True, next_id=0x1000))), [])

    def test_next_object_id_behind_the_records_warns(self):
        # Duskwing Moth 1.0.0: made by a script that left it at 0x800 while its records reach 0x853
        found = plugin.problems(plugin.read(make_plugin(light=True, own_ids=(0x800, 0x853), next_id=0x800)))
        self.assertEqual([level for level, _ in found], ["warning"])
        self.assertIn("0x000853", found[0][1])

    def test_next_object_id_right_after_the_last_record_is_fine(self):
        self.assertEqual(plugin.problems(plugin.read(make_plugin(light=True, own_ids=(0x800, 0x853), next_id=0x854))),
                         [])

    def test_next_object_id_behind_the_records_of_a_full_plugin_warns_too(self):
        found = plugin.problems(plugin.read(make_plugin(light=False, own_ids=tuple(range(0x800, 0x800 + 2049)),
                                                        next_id=0x900)))
        self.assertTrue(any("behind" in text for _, text in found), found)

    def test_next_object_id_of_a_full_plugin_is_not_checked(self):
        found = plugin.problems(plugin.read(make_plugin(light=False, own_ids=(), next_id=0x5000)))
        self.assertFalse(any("next object ID" in text for _, text in found))


class LightRangeOfHeader171(unittest.TestCase):
    """A header of version 1.71 (the CK of game 1.6.1130 and later writes it) lets a light plugin use
    0x000-0xFFF; older headers 0x800-0xFFF. The Main Quest's A2 records are at 0x001-0x003."""

    def test_reads_the_header_version(self):
        self.assertAlmostEqual(plugin.read(make_plugin(version=1.71)).version, 1.71, places=4)

    def test_range_depends_on_the_header_version(self):
        self.assertEqual(plugin.light_range(plugin.read(make_plugin(version=1.7))), (0x800, 0xFFF))
        self.assertEqual(plugin.light_range(plugin.read(make_plugin(version=1.71))), (0x000, 0xFFF))
        self.assertEqual(plugin.light_max(plugin.read(make_plugin(version=1.7))), 2048)    # for mpm studio
        self.assertEqual(plugin.light_max(plugin.read(make_plugin(version=1.71))), 4096)

    def test_low_ids_with_a_171_header_are_no_error(self):
        found = plugin.problems(plugin.read(make_plugin(light=True, version=1.71, own_ids=(0x001, 0x803),
                                                        next_id=0x804)))
        self.assertEqual([level for level, _ in found], ["warning"])
        self.assertIn("1.6.1130", found[0][1])     # the mod needs that game version or newer

    def test_low_ids_with_an_older_header_are_an_error(self):
        found = plugin.problems(plugin.read(make_plugin(light=True, version=1.7, own_ids=(0x001,), next_id=0x002)))
        errors = [text for level, text in found if level == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("0x800-0xFFF", errors[0])

    def test_past_0xfff_with_a_171_header_is_still_an_error(self):
        found = plugin.problems(plugin.read(make_plugin(light=True, version=1.71, own_ids=(0x1000,),
                                                        next_id=0x1001)))
        errors = [text for level, text in found if level == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("0x000-0xFFF", errors[0])

    def test_171_header_in_the_old_range_needs_nothing_said(self):
        self.assertEqual(plugin.problems(plugin.read(make_plugin(light=True, version=1.71, own_ids=(0x800,),
                                                                 next_id=0x801))), [])


# Our plugins have one master here (Skyrim.esm), so our own FormIDs start with 01.
OWN = 0x01000000


class Navmeshes(unittest.TestCase):
    def check(self, **kw):
        info = plugin.read(make_plugin(light=True, extra=navmesh_groups(**kw)))
        return [(level, text) for level, text in plugin.problems(info) if "navmesh" in text]

    def test_reads_navmeshes_and_index(self):
        info = plugin.read(make_plugin(extra=navmesh_groups(navmeshes=(OWN | 0x900, 0x000ABCDE),
                                                             index=(OWN | 0x900,))))
        self.assertEqual(info.new_navmeshes, [OWN | 0x900])   # 0x000ABCDE is Skyrim.esm's: an override
        self.assertEqual(info.navmesh_index, [OWN | 0x900])

    def test_every_new_navmesh_in_the_index_is_fine(self):
        self.assertEqual(self.check(navmeshes=(OWN | 0x900, OWN | 0x901), index=(OWN | 0x900, OWN | 0x901)), [])

    def test_navmesh_missing_from_the_index(self):
        found = self.check(navmeshes=(OWN | 0x900, OWN | 0x901), index=(OWN | 0x900,))
        self.assertEqual([level for level, _ in found], ["error"])
        self.assertIn("01000901", found[0][1])

    def test_new_navmesh_and_no_index_at_all(self):
        found = self.check(navmeshes=(OWN | 0x900,))
        self.assertEqual([level for level, _ in found], ["error"])
        self.assertIn("NAVI", found[0][1])

    def test_compressed_index(self):
        # the CK often stores the NAVI compressed (zlib)
        self.assertEqual(self.check(navmeshes=(OWN | 0x900,), index=(OWN | 0x900,), compressed=True), [])
        found = self.check(navmeshes=(OWN | 0x900,), index=(), compressed=True)
        self.assertEqual([level for level, _ in found], ["error"])

    def test_deleted_navmesh_needs_no_entry(self):
        self.assertEqual(self.check(deleted=(OWN | 0x900,), index=()), [])

    def test_navmesh_gen_cell_navmesh_needs_no_entry(self):
        # flag 0x80000000: Skyrim.esm never indexes these
        self.assertEqual(self.check(gen_cell=(OWN | 0x900,), index=()), [])

    def test_entry_for_a_file_the_plugin_does_not_have(self):
        found = self.check(index=(0x05000900,))
        self.assertEqual([level for level, _ in found], ["error"])
        self.assertIn("05000900", found[0][1])

    def test_entry_for_a_navmesh_we_do_not_have_warns(self):
        found = self.check(index=(OWN | 0x900,))
        self.assertEqual([level for level, _ in found], ["warning"])

    def test_no_navmeshes_no_index_is_fine(self):
        self.assertEqual(self.check(), [])


if __name__ == "__main__":
    unittest.main()
