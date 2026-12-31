"""mpm setup: finds what it can on this PC, asks for the rest, shows it all, and writes mpm.local.json
only when told to (a yes, or --apply)."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, setup  # noqa: E402
from mpm.commands import setup as setup_command  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

ENV = {"USERNAME": "qxuser7", "COMPUTERNAME": "qxbox9", "USERPROFILE": "C:\\Users\\qxuser7"}


class FakePC:
    """A PC as setup finds it: the game in a Steam library, MO2 with its own settings, tools and
    clones next to the kit."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="mpm-setup-")
        r = self.root
        self.steam = os.path.join(r, "Steam")
        self.library = os.path.join(r, "SteamLibrary")
        self.game = os.path.join(self.library, "steamapps", "common", "Skyrim Special Edition")
        write(os.path.join(self.game, "SkyrimSE.exe"), b"x")
        vdf = '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n'
        write(os.path.join(self.steam, "steamapps", "libraryfolders.vdf"),
              vdf % (self.steam.replace("\\", "\\\\"), self.library.replace("\\", "\\\\")))
        self.modding = os.path.join(r, "Modding")
        self.kit = os.path.join(self.modding, "Tools", "mpm")
        os.makedirs(self.kit)
        self.mo2_exe = os.path.join(self.modding, "Tools", "Mod Organizer", "ModOrganizer.exe")
        write(self.mo2_exe, b"x")
        self.local_mo2 = os.path.join(r, "LocalAppData", "ModOrganizer")
        write(os.path.join(self.local_mo2, "nxmhandler.ini"),
              "[handlers]\nsize=1\n1\\games=skyrimse\n1\\executable=" + self.mo2_exe.replace("\\", "/") + "\n")
        self.instance = os.path.join(self.local_mo2, "Skyrim Special Edition")
        self.xedit = os.path.join(r, "Elsewhere", "xEdit", "SSEEdit.exe")
        write(self.xedit, b"x")
        write(os.path.join(self.instance, "ModOrganizer.ini"),
              "[General]\nselected_profile=@ByteArray(Mod Dev)\n[customExecutables]\n"
              "1\\binary=" + self.xedit.replace("\\", "/") + "\n1\\title=xEdit\n")
        self.spriggit = os.path.join(self.modding, "Tools", "Spriggit", "Spriggit.CLI.exe")
        write(self.spriggit, b"x")
        self.analyzer = os.path.join(self.modding, "Tools", "Papyrus Analyzer", "papyrus_analyzer.exe")
        write(self.analyzer, b"x")
        self.repo = os.path.join(self.modding, "Repos", "moth-priest-mods")
        os.makedirs(os.path.join(self.repo, ".git"))
        self.kit_repo = os.path.join(self.modding, "Repos", "mpm-devkit")
        os.makedirs(os.path.join(self.kit_repo, ".git"))
        self.file = os.path.join(self.kit, "mpm.local.json")
        self.backups = os.path.join(self.kit, "backups")

    def look(self, **change):
        values = dict(env=ENV, local_mo2=self.local_mo2, steam=self.steam, gog=[], registry_game="",
                      roots=[os.path.dirname(self.kit), self.modding], kit_dir=self.kit)
        values.update(change)
        return setup.Look(**values)

    def items(self, current=None, sets=None, **change):
        return setup.plan(current or {}, self.look(**change), sets or {})


def by_key(items):
    return {i.key: i for i in items}


class Finding(unittest.TestCase):
    def test_finds_everything_on_a_usual_pc(self):
        pc = FakePC()
        found = by_key(pc.items())
        self.assertEqual(found["game_dir"].value, pc.game)
        self.assertIn("Steam", found["game_dir"].where)
        self.assertEqual(found["mo2"].value, os.path.normpath(pc.mo2_exe))
        self.assertIn("MO2", found["mo2"].where)
        self.assertEqual(found["xedit"].value, os.path.normpath(pc.xedit))
        self.assertIn("MO2's list of programs", found["xedit"].where)
        self.assertEqual(found["spriggit"].value, pc.spriggit)
        self.assertEqual(found["papyrus_analyzer"].value, pc.analyzer)
        self.assertEqual(found["mods_repo"].value, pc.repo)
        self.assertEqual(found["kit_repo"].value, pc.kit_repo)
        self.assertEqual(found["private_words"].value, ["qxuser7", "qxbox9"])
        self.assertTrue(all(i.new for i in found.values()))

    def test_the_game_through_mo2_first(self):
        pc = FakePC()
        other = os.path.join(pc.root, "Other", "Skyrim Special Edition")
        write(os.path.join(other, "SkyrimSE.exe"), b"x")
        with open(os.path.join(pc.instance, "ModOrganizer.ini"), "a", encoding="utf-8") as f:
            f.write("[General]\ngamePath=@ByteArray(" + other.replace("\\", "\\\\") + ")\n")
        found = by_key(pc.items())
        self.assertEqual(found["game_dir"].value, other)
        self.assertIn("MO2", found["game_dir"].where)

    def test_the_game_from_gog_or_windows(self):
        pc = FakePC()
        gog = os.path.join(pc.root, "GOG Games", "Skyrim Anniversary Edition")
        write(os.path.join(gog, "SkyrimSE.exe"), b"x")
        found = by_key(pc.items(steam="", gog=[gog]))
        self.assertEqual(found["game_dir"].value, gog)
        self.assertIn("GOG", found["game_dir"].where)

    def test_what_is_already_set_is_kept(self):
        pc = FakePC()
        found = by_key(pc.items(current={"spriggit": "X:/Mine/Spriggit.CLI.exe", "private_words": ["qxuser7"]}))
        self.assertEqual(found["spriggit"].value, "X:/Mine/Spriggit.CLI.exe")
        self.assertFalse(found["spriggit"].new)
        self.assertEqual(found["spriggit"].where, "already set")
        self.assertEqual(found["private_words"].value, ["qxuser7", "qxbox9"])     # only the missing one added
        self.assertTrue(found["private_words"].new)

    def test_not_found(self):
        pc = FakePC()
        os.remove(pc.spriggit)
        found = by_key(pc.items())
        self.assertIsNone(found["spriggit"].value)
        self.assertIn("github.com/Mutagen-Modding/Spriggit", found["spriggit"].get)
        self.assertTrue(found["spriggit"].ask)

    def test_another_mo2_instance(self):
        pc = FakePC()
        os.rename(pc.instance, os.path.join(pc.local_mo2, "Skyrim AE"))
        found = by_key(pc.items())
        self.assertEqual(found["mo2_instance"].value, "Skyrim AE")
        self.assertTrue(found["mo2_instance"].new)

    def test_the_default_instance_isnt_written(self):
        self.assertNotIn("mo2_instance", by_key(FakePC().items()))

    def test_running_from_the_clone_needs_no_kit_repo(self):
        pc = FakePC()
        os.makedirs(os.path.join(pc.kit, ".git"))
        self.assertNotIn("kit_repo", by_key(pc.items()))

    def test_given_values_need_no_json_escaping(self):
        pc = FakePC()
        os.remove(pc.spriggit)
        mine = os.path.join(pc.root, "My Tools", "Spriggit.CLI.exe")
        write(mine, b"x")
        found = by_key(pc.items(sets={"spriggit": '"' + mine + '"'}))     # pasted with quotes, single \
        self.assertEqual(found["spriggit"].value, mine)
        self.assertEqual(found["spriggit"].where, "you gave it")

    def test_a_given_path_that_isnt_there(self):
        pc = FakePC()
        with self.assertRaises(setup.Refused) as caught:
            pc.items(sets={"spriggit": "X:/nowhere/Spriggit.CLI.exe"})
        self.assertIn("isn't there", str(caught.exception))

    def test_a_given_game_folder_must_be_the_games(self):
        pc = FakePC()
        with self.assertRaises(setup.Refused) as caught:
            pc.items(sets={"game_dir": pc.root})
        self.assertIn("SkyrimSE.exe", str(caught.exception))

    def test_a_setting_it_doesnt_know(self):
        with self.assertRaises(setup.Refused):
            FakePC().items(sets={"gamedir": "x"})


class Writing(unittest.TestCase):
    def test_writes_what_config_reads_back(self):
        pc = FakePC()
        items = pc.items(current={"journal": ""})
        data = setup.merged({"journal": ""}, items)
        backup = setup.write(pc.file, data, pc.backups)
        self.assertEqual(backup, "")
        cfg = config.load(pc.file, env={})
        self.assertEqual(cfg.game_dir, pc.game)
        self.assertEqual(cfg.spriggit, pc.spriggit)
        self.assertEqual(cfg.journal, "")                  # what was there stays
        self.assertEqual(cfg.private_words, ["qxuser7", "qxbox9"])

    def test_the_old_file_is_kept_in_backups(self):
        pc = FakePC()
        write(pc.file, '{"journal": ""}')
        backup = setup.write(pc.file, {"journal": "", "spriggit": pc.spriggit}, pc.backups)
        self.assertTrue(backup.startswith(pc.backups))
        with open(backup, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"journal": ""})


class Command(unittest.TestCase):
    def run_cli(self, pc, *argv, answers=None, existing=None):
        """mpm setup on the fake PC; answers: what a person types (None: no keyboard, as when Claude runs it)."""
        if existing is not None:
            write(pc.file, existing)
        typed = iter(answers or [])
        self.shortcut = mock.Mock(return_value="made")
        return run_mpm(["setup", *argv], config.Config(backups=pc.backups),
                       mock.patch.object(config, "LOCAL_FILE", pc.file),
                       mock.patch.object(setup, "this_pc", return_value=pc.look()),
                       mock.patch.object(setup_command, "interactive", return_value=answers is not None),
                       mock.patch.object(setup_command, "make_shortcut", self.shortcut),
                       mock.patch.object(setup_command, "doctor_line", return_value="doctor: all found"),
                       mock.patch("builtins.input", side_effect=lambda prompt="": next(typed)))

    def test_shows_and_writes_nothing_without_apply(self):
        pc = FakePC()
        code, text = self.run_cli(pc)
        self.assertEqual(code, 0, text)
        self.assertFalse(os.path.exists(pc.file))
        self.assertIn(pc.game, text)
        self.assertIn("--apply", text)
        self.assertNotIn("qxuser7", text)                   # private words are counted, not shown
        self.assertIn("your Windows user name", text)

    def test_apply_writes_the_file(self):
        pc = FakePC()
        code, text = self.run_cli(pc, "--apply")
        self.assertEqual(code, 0, text)
        self.assertEqual(config.load(pc.file, env={}).mods_repo, pc.repo)
        self.assertEqual(self.shortcut.call_count, 1)
        self.assertIn("doctor: all found", text)

    def test_never_over_a_file_without_force(self):
        pc = FakePC()
        code, text = self.run_cli(pc, "--apply", existing='{"journal": ""}')
        self.assertEqual(code, 2, text)
        self.assertIn("Refused:", text)
        self.assertEqual(config.load(pc.file, env={}).spriggit, "")
        code, text = self.run_cli(pc, "--apply", "--force")
        self.assertEqual(code, 0, text)
        self.assertEqual(config.load(pc.file, env={}).spriggit, pc.spriggit)
        self.assertEqual(len(os.listdir(pc.backups)), 1)

    def test_nothing_new_writes_nothing(self):
        pc = FakePC()
        self.run_cli(pc, "--apply")
        before = os.path.getmtime(pc.file)
        code, text = self.run_cli(pc, "--apply", "--force")
        self.assertEqual(code, 0, text)
        self.assertIn("Nothing to add", text)
        self.assertEqual(os.path.getmtime(pc.file), before)
        self.assertFalse(os.path.isdir(pc.backups))

    def test_set_fills_in_what_wasnt_found(self):
        pc = FakePC()
        os.remove(pc.spriggit)
        mine = os.path.join(pc.root, "My Tools", "Spriggit.CLI.exe")
        write(mine, b"x")
        code, text = self.run_cli(pc, "--set", f"spriggit={mine}", "--apply")
        self.assertEqual(code, 0, text)
        self.assertEqual(config.load(pc.file, env={}).spriggit, mine)

    def test_a_bad_set_is_a_refusal(self):
        code, text = self.run_cli(FakePC(), "--set", "spriggit")
        self.assertEqual(code, 2, text)
        self.assertIn("Refused:", text)

    def test_a_person_is_asked_for_what_wasnt_found_and_says_yes(self):
        pc = FakePC()
        os.remove(pc.spriggit)
        mine = os.path.join(pc.root, "My Tools", "Spriggit.CLI.exe")
        write(mine, b"x")
        code, text = self.run_cli(pc, answers=['"' + mine + '"', "y", "y"])
        self.assertEqual(code, 0, text)
        self.assertIn("github.com/Mutagen-Modding/Spriggit", text)     # where to get it, before the question
        self.assertEqual(config.load(pc.file, env={}).spriggit, mine)

    def test_a_person_can_skip_and_say_no(self):
        pc = FakePC()
        os.remove(pc.spriggit)
        code, text = self.run_cli(pc, answers=["", "n"])
        self.assertEqual(code, 0, text)
        self.assertFalse(os.path.exists(pc.file))
        self.assertIn("Nothing written", text)

    def test_a_wrong_answer_is_asked_again(self):
        pc = FakePC()
        os.remove(pc.spriggit)
        mine = os.path.join(pc.root, "My Tools", "Spriggit.CLI.exe")
        write(mine, b"x")
        code, text = self.run_cli(pc, answers=["X:/nowhere/Spriggit.CLI.exe", mine, "y", "n"])
        self.assertEqual(code, 0, text)
        self.assertIn("isn't there", text)
        self.assertEqual(config.load(pc.file, env={}).spriggit, mine)
        self.assertEqual(self.shortcut.call_count, 0)            # said no to the shortcut

    def test_repairs_a_broken_settings_file(self):
        pc = FakePC()
        code, text = self.run_cli(pc, "--apply", "--force", existing='{"game_dir": "X:\\Steam"}')
        self.assertEqual(code, 0, text)
        self.assertIn("can't be read", text)
        self.assertEqual(config.load(pc.file, env={}).game_dir, pc.game)
        self.assertEqual(len(os.listdir(pc.backups)), 1)


if __name__ == "__main__":
    unittest.main()
