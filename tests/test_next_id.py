"""mpm next-id: sets a plugin header's next object ID to the newest own record + 1.

The Creation Kit resets it on every save (to 0x350B in Main Quest B2, outside the light range),
and release --check warns about it. These tests use tiny plugins made in the test."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, mo2sync, plugin as plugin_reader  # noqa: E402
from helpers import plugin, run_mpm, write  # noqa: E402

OURS = "Moth Priest - Test Quest.esp"


def read(path):
    with open(path, "rb") as f:
        return f.read()


class SetTheBytes(unittest.TestCase):
    def test_newest_record_plus_one(self):
        info = plugin_reader.read(plugin(light=True, own_ids=(0x800, 0xD71, 0x900), next_id=0x350B))
        self.assertEqual(plugin_reader.wanted_next_id(info), 0xD72)

    def test_no_records_yet_starts_the_light_range(self):
        info = plugin_reader.read(plugin(light=True, own_ids=(), next_id=0x350B))
        self.assertEqual(plugin_reader.wanted_next_id(info), 0x800)

    def test_only_the_four_bytes_change(self):
        old = plugin(light=True, own_ids=(0x800, 0xD71), next_id=0x350B)
        new = plugin_reader.with_next_id(old, 0xD72)
        self.assertEqual(len(new), len(old))
        self.assertEqual([i for i in range(len(old)) if old[i] != new[i]],
                         [i for i in range(len(old)) if old[i] != plugin(light=True, own_ids=(0x800, 0xD71),
                                                                         next_id=0xD72)[i]])
        info = plugin_reader.read(new)
        self.assertEqual(info.next_id, 0xD72)
        self.assertEqual(info.own_ids, [0x800, 0xD71])

    def test_the_top_byte_is_kept(self):
        old = plugin(own_ids=(0x800,), next_id=0x0100350B)
        self.assertEqual(plugin_reader.read(plugin_reader.with_next_id(old, 0x801)).next_id, 0x01000801)

    def test_free_numbers_as_compact_gives_them(self):
        """In the CK, 22 Dec: two new records got 0x443 and 0x444, the lowest free ones; those inside the range stayed."""
        info = plugin_reader.read(plugin(light=True, own_ids=(0x001, 0x002, 0x005, 0xFFF), next_id=0x1000, version=1.71))
        free = list(plugin_reader.free_ids(info))
        self.assertEqual((free[:3], len(free)), ([0x003, 0x004, 0x006], 4091))      # all but 0 and the four used
        old = plugin_reader.read(plugin(light=True, own_ids=(0x801,), next_id=0x802))
        self.assertEqual(next(plugin_reader.free_ids(old)), 0x800)
        full = plugin_reader.read(plugin(own_ids=(0x800, 0xFFF), next_id=0x1000))       # not light: after the newest
        self.assertEqual(next(plugin_reader.free_ids(full)), 0x1000)

    def test_how_much_room_a_light_plugin_has_left(self):
        # Part H builds a whole ruin: each placed piece is a record, and a light plugin holds 4096 at most
        room = plugin_reader.light_room
        info = plugin_reader.read(plugin(light=True, own_ids=(0x000, 0x001, 0x304), next_id=0x305, version=1.71))
        self.assertEqual(room(info), (3, 4096, 0xFFF - 0x304, 4093))
        old = plugin_reader.read(plugin(light=True, own_ids=(0x800, 0x900), next_id=0x901))
        self.assertEqual(room(old), (2, 2048, 0xFFF - 0x900, 2046))
        # a new plugin starts at 0x800, as next-id sets it; the IDs below come only by compacting
        empty = plugin_reader.read(plugin(light=True, own_ids=(), next_id=0x800, version=1.71))
        self.assertEqual(room(empty), (0, 4096, 2048, 4096))
        # a record outside the range is numbered into it by compacting, so it takes a place there too
        outside = plugin_reader.read(plugin(light=True, own_ids=(0xFFF, 0x350B), next_id=0x350C, version=1.71))
        self.assertEqual(room(outside), (2, 4096, 0, 4094))
        # never more fit than there is room for (an old header with records below 0x800)
        below = plugin_reader.read(plugin(light=True, own_ids=(0x000, 0x001), next_id=0x002))
        self.assertEqual(room(below), (2, 2048, 2046, 2046))

    def test_release_check_says_how_to_fix_it(self):
        info = plugin_reader.read(plugin(light=True, own_ids=(0x800, 0xD71), next_id=0x350B))
        self.assertIn("next-id", " ".join(text for _, text in plugin_reader.problems(info)))


class Command(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="mpm-next-id-")
        self.esp = os.path.join(self.folder, OURS)
        self.before = plugin(light=True, own_ids=(0x800, 0xD71), next_id=0x350B)
        write(self.esp, self.before)
        self.backups = tempfile.mkdtemp(prefix="mpm-backups-")

    def run_cli(self, *argv, running=()):
        cfg = config.Config(backups=self.backups)
        return run_mpm(["next-id", *argv], cfg,
                       mock.patch.object(mo2sync, "running", side_effect=lambda exe: exe in running))

    def test_preview_changes_nothing(self):
        code, text = self.run_cli(self.esp)
        self.assertEqual(code, 0, text)
        self.assertIn("0x00350B", text)
        self.assertIn("0x000D72", text)
        self.assertIn("--apply", text)
        self.assertEqual(read(self.esp), self.before)
        self.assertEqual(os.listdir(self.backups), [])

    def test_a_mods_name_means_its_plugin_in_the_repo(self):
        """17 runs on the PC stopped at `next-id main-quest`: pull, deploy and ck-done all take the name."""
        repo = tempfile.mkdtemp(prefix="mpm-mods-")
        esp = os.path.join(repo, "book", "mod", OURS)
        write(esp, self.before)
        cfg = config.Config(backups=self.backups, mods_repo=repo)
        closed = mock.patch.object(mo2sync, "running", return_value=False)
        code, text = run_mpm(["next-id", "book", "--apply"], cfg, closed)
        self.assertEqual(code, 0, text)
        self.assertEqual(plugin_reader.read(read(esp)).next_id, 0xD72)
        write(os.path.join(repo, "book", "mod", "Moth Priest - Second.esp"), self.before)
        code, text = run_mpm(["next-id", "book"], cfg, closed)
        self.assertEqual(code, 2, text)
        self.assertIn(f'py mpm.py next-id "{esp}"', text)
        code, text = run_mpm(["next-id", "nothing"], cfg, closed)
        self.assertEqual(code, 2, text)
        self.assertIn(repo, text)

    def test_the_plugins_own_name_works_from_any_folder(self):
        """It was refused again and again: the name was looked for in the folder one stood in."""
        repo = tempfile.mkdtemp(prefix="mpm-mods-")
        write(os.path.join(repo, "book", "mod", OURS), self.before)
        cfg = config.Config(backups=self.backups, mods_repo=repo)
        code, text = run_mpm(["next-id", OURS.upper()], cfg)
        self.assertEqual(code, 0, text)
        self.assertIn(os.path.join(repo, "book", "mod", OURS), text)
        code, text = run_mpm(["next-id", "Elsewhere.esp"], cfg)
        self.assertEqual((code, repo in text), (2, True), text)

    def test_two_mods_with_a_plugin_of_one_name(self):
        repo = tempfile.mkdtemp(prefix="mpm-mods-")
        for mod in ("a", "b"):
            write(os.path.join(repo, mod, "mod", OURS), self.before)
        code, text = run_mpm(["next-id", OURS], config.Config(backups=self.backups, mods_repo=repo))
        self.assertEqual(code, 2, text)
        self.assertIn(os.path.join(repo, "a", "mod", OURS), text)
        self.assertIn(os.path.join(repo, "b", "mod", OURS), text)

    def test_free_numbers_of_a_plugin_that_isnt_light_or_has_no_text(self):
        write(self.esp, plugin(own_ids=(0x800, 0x900), next_id=0x901))
        code, text = self.run_cli(self.esp, "--free", "2")
        self.assertEqual(code, 0, text)
        self.assertIn("  000901 000902\n", text)
        self.assertIn("no Spriggit text", text)

    def test_free_numbers(self):
        repo = tempfile.mkdtemp(prefix="mpm-mods-")
        write(os.path.join(repo, "book", "mod", OURS), plugin(light=True, own_ids=(0x800, 0x801, 0x804), next_id=0x805))
        write(os.path.join(repo, "book", "source", "spriggit", OURS, "Books", f"New - 000802_{OURS}.yaml"), f"FormKey: 000802:{OURS}\n")
        cfg = config.Config(backups=self.backups, mods_repo=repo)
        code, text = run_mpm(["next-id", "book", "--free", "3"], cfg)
        self.assertEqual(code, 0, text)
        self.assertIn("  000803 000805 000806\n", text)
        self.assertEqual(run_mpm(["next-id", "book", "--free", "0"], cfg)[0], 2)
        self.assertEqual(run_mpm(["next-id", "book", "--free", "--apply"], cfg)[0], 2)
        # the one in MO2: its text is the repo's
        write(self.esp, plugin(light=True, own_ids=(0x800, 0x801, 0x804), next_id=0x805))
        self.assertIn("  000803 000805\n", run_mpm(["next-id", self.esp, "--free", "2"], cfg)[1])
        code, text = run_mpm(["next-id", "book", "--free", "5000"], cfg)
        self.assertEqual((code, "The plugin has no more." in text), (1, True), text[-200:])

    def test_says_how_many_records_a_light_plugin_has_left(self):
        write(self.esp, plugin(light=True, own_ids=(0x000, 0x304), next_id=0x305, version=1.71))
        code, text = self.run_cli(self.esp)
        self.assertEqual(code, 0, text)
        self.assertIn("Light plugin: 2 of 4096 records used. 3323 new records fit; "
                      "4094 after Compact Active File Form IDs.", text)

    def test_room_when_there_are_no_gaps(self):
        write(self.esp, plugin(light=True, own_ids=(0x000, 0x001), next_id=0x002, version=1.71))
        code, text = self.run_cli(self.esp)
        self.assertEqual(code, 0, text)
        self.assertIn("Light plugin: 2 of 4096 records used. 4094 new records fit.", text)

    def test_room_says_the_next_id_must_be_set_first(self):
        code, text = self.run_cli(self.esp)          # next ID 0x350B: the CK would make the next record outside
        self.assertEqual(code, 0, text)
        self.assertIn("new records fit once the next object ID is set right", text)

    def test_a_plugin_that_isnt_light_says_nothing_about_room(self):
        write(self.esp, plugin(own_ids=(0x800, 0xD71), next_id=0xD72))      # no ESL flag: no limit to show
        code, text = self.run_cli(self.esp)
        self.assertEqual(code, 0, text)
        self.assertNotIn("Light plugin", text)

    def test_apply_sets_it_and_keeps_a_backup(self):
        code, text = self.run_cli(self.esp, "--apply")
        self.assertEqual(code, 0, text)
        self.assertEqual(plugin_reader.read(read(self.esp)).next_id, 0xD72)
        kept = [os.path.join(p, n) for p, _, names in os.walk(self.backups) for n in names]
        self.assertEqual(len(kept), 1, kept)
        self.assertEqual(read(kept[0]), self.before)
        self.assertIn(kept[0], text)
        self.assertEqual(os.listdir(self.folder), [OURS])        # no file left over next to it

    def test_already_right(self):
        write(self.esp, plugin(light=True, own_ids=(0x800, 0xD71), next_id=0xD72))
        code, text = self.run_cli(self.esp, "--apply")
        self.assertEqual(code, 0, text)
        self.assertIn("already", text)
        self.assertEqual(os.listdir(self.backups), [])

    def test_out_writes_a_copy_and_wont_overwrite_without_force(self):
        out = os.path.join(self.folder, "fixed", OURS)
        code, text = self.run_cli(self.esp, "--apply", "--out", out)
        self.assertEqual(code, 0, text)
        self.assertEqual(read(self.esp), self.before)             # the plugin itself is left alone
        self.assertEqual(plugin_reader.read(read(out)).next_id, 0xD72)
        write(out, b"something else")
        code, text = self.run_cli(self.esp, "--apply", "--out", out)
        self.assertEqual(code, 2, text)
        self.assertEqual(read(out), b"something else")
        code, text = self.run_cli(self.esp, "--apply", "--out", out, "--force")
        self.assertEqual(code, 0, text)
        self.assertEqual(plugin_reader.read(read(out)).next_id, 0xD72)

    def test_never_another_authors_plugin(self):
        other = os.path.join(self.folder, "Someone Else.esp")
        write(other, self.before)
        code, text = self.run_cli(other, "--apply", "--force")
        self.assertEqual(code, 2, text)
        self.assertEqual(read(other), self.before)

    def test_refused_while_the_ck_or_game_runs(self):
        for exe in ("CreationKit.exe", "SkyrimSE.exe"):
            code, text = self.run_cli(self.esp, "--apply", running=(exe,))
            self.assertEqual(code, 2, text)
        self.assertEqual(read(self.esp), self.before)

    def test_not_a_plugin(self):
        bad = os.path.join(self.folder, "Moth Priest - Broken.esp")
        write(bad, b"not a plugin")
        code, text = self.run_cli(bad)
        self.assertEqual(code, 2, text)


if __name__ == "__main__":
    unittest.main()
