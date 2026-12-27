import os
import struct
import sys
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import plugin  # noqa: E402
from helpers import plugin as make_plugin, navmesh_groups, interior_cell, group, record, subrecord  # noqa: E402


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


def placed(formid, base=0x01000800, pos=(100.0, 200.0, 300.0), rot=(0.0, 0.0, 0.0), scale=None, flags=0,
           extra=b"", sig=b"REFR") -> bytes:
    """A placed object: what it is (NAME), its size (XSCL, left out when it is 1) and where it stands (DATA)."""
    body = subrecord(b"NAME", struct.pack("<I", base)) + extra
    if scale is not None:
        body += subrecord(b"XSCL", struct.pack("<f", scale))
    return record(sig, formid, body + subrecord(b"DATA", struct.pack("<6f", *pos, *rot)), flags)


def with_placed(*refs, cell=0x01000900) -> list:
    """What the check says about a plugin with these references in one cell (only the warnings about them)."""
    label = struct.pack("<I", cell)
    data = make_plugin(own_ids=(0x800,), extra=group(label, group(label, b"".join(refs), kind=9), kind=6))
    return [(level, text) for level, text in plugin.problems(plugin.read(data)) if "placed" in text]


class PlacedObjects(unittest.TestCase):
    """The idea and what counts as "the same spot" follow ForgeKit's cell checks (reports.rs)."""

    def test_the_same_object_twice_on_one_spot_warns_and_names_both(self):
        found = with_placed(placed(0x01000801), placed(0x01000802))
        self.assertEqual([level for level, _ in found], ["warning"])
        self.assertIn("01000802", found[0][1])
        self.assertIn("01000801", found[0][1])

    def test_a_hair_apart_still_counts(self):
        self.assertEqual(len(with_placed(placed(0x01000801), placed(0x01000802, pos=(100.1, 200.0, 300.0)))), 1)

    def test_two_of_the_same_npc_on_one_spot_warn(self):
        self.assertEqual(len(with_placed(placed(0x01000801, sig=b"ACHR"), placed(0x01000802, sig=b"ACHR"))), 1)

    def test_apart_turned_resized_or_another_object_is_fine(self):
        for other in (placed(0x01000802, pos=(110.0, 200.0, 300.0)), placed(0x01000802, rot=(0.0, 0.0, 1.57)),
                      placed(0x01000802, scale=1.5), placed(0x01000802, base=0x01000803)):
            self.assertEqual(with_placed(placed(0x01000801), other), [])

    def test_objects_that_take_turns_are_fine(self):
        # switched off from the start (0x800), deleted (0x20), or shown and hidden by another object (XESP)
        parent = subrecord(b"XESP", struct.pack("<II", 0x01000899, 1))
        for other in (placed(0x01000802, flags=0x800), placed(0x01000802, flags=0x20), placed(0x01000802, extra=parent)):
            self.assertEqual(with_placed(placed(0x01000801), other), [])

    def test_the_same_spot_in_two_cells_is_fine(self):
        cells = b""
        for cell, ref in ((0x01000900, 0x01000801), (0x01000901, 0x01000802)):
            label = struct.pack("<I", cell)
            cells += group(label, group(label, placed(ref), kind=9), kind=6)
        found = plugin.problems(plugin.read(make_plugin(extra=cells)))
        self.assertFalse(any("placed" in text for _, text in found), found)

    def test_two_masters_objects_on_one_spot_are_not_ours_to_delete(self):
        self.assertEqual(with_placed(placed(0x00000801), placed(0x00000802)), [])

    def test_our_copy_on_a_masters_object_names_ours_as_the_copy(self):
        found = with_placed(placed(0x00000801), placed(0x01000802))
        self.assertEqual(len(found), 1)
        self.assertIn("01000802 on 00000801", found[0][1])

    def test_trigger_boxes_of_different_sizes_are_fine(self):
        small, big = (subrecord(b"XPRM", struct.pack("<7fI", x, x, x, 0, 0, 0, 0, 1)) for x in (1.0, 500.0))
        self.assertEqual(with_placed(placed(0x01000801, extra=small), placed(0x01000802, extra=big)), [])

    def test_numbers_that_are_no_numbers_are_skipped(self):
        for bad in (float("inf"), float("nan")):
            self.assertEqual(with_placed(placed(0x01000801, pos=(bad, 0.0, 0.0)), placed(0x01000802, scale=bad)), [])

    def test_a_compressed_placed_object_is_read_and_a_broken_one_is_skipped(self):
        body = placed(0x01000802)[24:]
        packed = struct.pack("<I", len(body)) + zlib.compress(body)
        self.assertEqual(len(with_placed(placed(0x01000801), record(b"REFR", 0x01000802, packed, 0x40000))), 1)
        broken = record(b"REFR", 0x01000803, b"\x10\x00\x00\x00not zlib", 0x40000)
        self.assertEqual(with_placed(broken), [])

    def test_size_zero_warns(self):
        found = with_placed(placed(0x01000801, scale=0.0))
        self.assertEqual([level for level, _ in found], ["warning"])
        self.assertIn("01000801", found[0][1])
        self.assertIn("size 0", found[0][1])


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

    def test_low_ids_with_a_171_header_are_fine(self):
        # our mods assume the latest game, so nothing to say about older versions
        self.assertEqual(plugin.problems(plugin.read(make_plugin(light=True, version=1.71, own_ids=(0x001, 0x803),
                                                                 next_id=0x804))), [])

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

    def test_deleted_master_navmesh_is_an_error(self):
        # B2: the CK's "Cut Selected Object" deleted two Skyrim.esm navmeshes
        found = self.check(deleted=(0x0010483F, 0x00104840))
        self.assertEqual([level for level, _ in found], ["error"])
        self.assertIn("0010483F", found[0][1])
        self.assertIn("00104840", found[0][1])
        self.assertIn("Skyrim.esm", found[0][1])

    def test_changed_master_navmesh_is_fine(self):
        self.assertEqual(self.check(navmeshes=(0x0010483F,)), [])


CELL, DOOR, NAVM = OWN | 0x810, OWN | 0x811, OWN | 0x812
JORGENS_DOOR = 0x0001737C   # a door in Jorgen and Lami's house (Skyrim.esm), another cell


class InteriorNavmeshDoors(unittest.TestCase):
    """B2: a cell duplicated from Jorgen and Lami's house kept that house's door in its navmesh,
    so Solvig could not leave hers. A door triangle's door must be a door in the navmesh's own cell."""

    def check(self, cells, index_doors=None, index=(NAVM,)):
        extra = b"".join(cells) + navmesh_groups(index=index, index_doors=index_doors)
        info = plugin.read(make_plugin(light=True, extra=extra))
        return [(level, text) for level, text in plugin.problems(info) if "navmesh" in text]

    def test_door_in_the_same_cell_is_fine(self):
        cells = [interior_cell(CELL, refs=(DOOR,), navmeshes={NAVM: (DOOR,)})]
        self.assertEqual(self.check(cells, index_doors={NAVM: (CELL, (DOOR,))}), [])

    def test_door_of_another_cell_is_an_error(self):
        cells = [interior_cell(CELL, refs=(DOOR,), navmeshes={NAVM: (JORGENS_DOOR,)})]
        found = self.check(cells)
        self.assertEqual([level for level, _ in found], ["error"])
        self.assertIn(f"{NAVM:08X}", found[0][1])
        self.assertIn("0001737C", found[0][1])

    def test_compressed_navmesh_is_read_too(self):
        cells = [interior_cell(CELL, refs=(DOOR,), navmeshes={NAVM: (JORGENS_DOOR,)}, compressed=True)]
        self.assertEqual([level for level, _ in self.check(cells)], ["error"])

    def test_door_the_plugin_puts_in_another_cell_is_an_error(self):
        other_door = OWN | 0x821
        cells = [interior_cell(CELL, refs=(DOOR,), navmeshes={NAVM: (other_door,)}),
                 interior_cell(OWN | 0x820, refs=(other_door,))]
        found = self.check(cells)
        self.assertEqual([level for level, _ in found], ["error"])
        self.assertIn(f"{other_door:08X}", found[0][1])

    def test_index_entry_with_a_door_of_another_cell_is_an_error(self):
        cells = [interior_cell(CELL, refs=(DOOR,), navmeshes={NAVM: (DOOR,)})]
        found = self.check(cells, index_doors={NAVM: (CELL, (JORGENS_DOOR,))})
        self.assertEqual([level for level, _ in found], ["error"])
        self.assertIn("0001737C", found[0][1])
        self.assertIn("NAVI", found[0][1])

    def test_navmesh_in_a_master_cell_with_a_master_door_is_not_known(self):
        # the plugin adds a navmesh to a Skyrim.esm cell: its doors are Skyrim.esm's, which we can't see
        master_cell = 0x00016BD5
        cells = [interior_cell(master_cell, navmeshes={NAVM: (JORGENS_DOOR,)})]
        self.assertEqual(self.check(cells, index_doors={NAVM: (master_cell, (JORGENS_DOOR,))}), [])

    def test_navmesh_in_a_master_cell_with_our_door_from_another_cell_is_an_error(self):
        master_cell, other_door = 0x00016BD5, OWN | 0x821
        cells = [interior_cell(master_cell, navmeshes={NAVM: (other_door,)}),
                 interior_cell(OWN | 0x820, refs=(other_door,))]
        self.assertEqual([level for level, _ in self.check(cells)], ["error"])


if __name__ == "__main__":
    unittest.main()
