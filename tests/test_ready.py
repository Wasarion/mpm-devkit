import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, mo2sync, ready  # noqa: E402
from mpm.commands import doctor  # noqa: E402
from helpers import run_mpm, write  # noqa: E402
from test_mo2sync import ESP, WIP, git, mo2, mods_repo, same_as_repo  # noqa: E402


def game_dir():
    """A game folder with the game, the CK and the tools doctor looks for."""
    game = tempfile.mkdtemp(prefix="mpm-game-")
    for rel in ["SkyrimSE.exe", "CreationKit.exe", "skse64_loader.exe"] + [rel for _, rel in doctor.WANTED]             + [os.path.join("Papyrus Compiler", "PapyrusCompiler.exe"),
               os.path.join("Data", "Source", "Scripts", "TESV_Papyrus_Flags.flg")]:
        write(os.path.join(game, rel), b"x")
    return game


def tools():
    folder = tempfile.mkdtemp(prefix="mpm-tools-")
    paths = {}
    for name in ("Spriggit.CLI.exe", "SSEEdit.exe", "ModOrganizer.exe"):
        paths[name] = os.path.join(folder, name)
        write(paths[name], b"x")
    write(os.path.join(folder, "Edit Scripts", "Texconvx64.exe"), b"x")       # texconv, next to xEdit
    write(os.path.join(folder, "plugins", "mo2_mcp", "__init__.py"), b"x")    # the Moth Priest MO2 plugin
    return paths


class Setup:
    """Everything in place: game, tools, MO2 opening Mod Dev, a clean mods repo in sync with MO2."""

    def __init__(self):
        self.repo = mods_repo()
        self.mo2 = mo2(same_as_repo(self.repo))
        write(os.path.join(self.mo2.instance_dir, "ModOrganizer.ini"),
              "[General]\nselected_profile=@ByteArray(Mod Dev)\n")
        with open(os.path.join(self.mo2.instance_dir, "profiles", "Mod Dev", "modlist.txt"), "a", encoding="utf-8") as f:
            f.write("+DevBench\n")      # for mpm test, on in Mod Dev
        write(os.path.join(self.mo2.mod_dir("DevBench"), ready.DEVBENCH_DLL), b"x")
        write(os.path.join(self.mo2.instance_dir, "profiles", "Mod Dev", "settings.ini"),
              "[General]\nLocalSettings=true\n")
        paths = tools()
        self.cfg = config.Config(game_dir=game_dir(), spriggit=paths["Spriggit.CLI.exe"], xedit=paths["SSEEdit.exe"],
                                 mo2=paths["ModOrganizer.exe"], mods_repo=self.repo,
                                 private_words=[w for w in (os.environ.get("USERNAME"), os.environ.get("COMPUTERNAME")) if w],
                                 journal=tempfile.mkdtemp(prefix="mpm-journal-"))

    def checks(self, running=()):
        return ready.checks(self.cfg, mo2=self.mo2, running=lambda exe: exe in running)


def levels(checks):
    return {c.level for c in checks}


def texts(checks, level=None):
    return "\n".join(c.text for c in checks if level is None or c.level == level)


@unittest.skipUnless(shutil.which("git"), "git isn't installed")
class Checks(unittest.TestCase):
    def test_all_in_place(self):
        checks = Setup().checks()
        self.assertFalse(levels(checks) & {"warn", "bad"}, texts(checks))
        self.assertIn("book", texts(checks))                 # the mod, in sync
        self.assertIn("in sync", texts(checks))
        self.assertEqual({c.group for c in checks} >= {"Setup", "MO2", "Mods repo", "Mods"}, True)

    def test_no_game(self):
        s = Setup()
        s.cfg.game_dir = ""
        self.assertIn("game", texts(s.checks(), "bad").lower())

    def test_missing_tools_are_warnings(self):
        s = Setup()
        os.remove(s.cfg.xedit)
        os.remove(os.path.join(s.cfg.game_dir, "CreationKit.exe"))
        warn = texts(s.checks(), "warn")
        self.assertIn("xEdit", warn)
        self.assertIn("Creation Kit", warn)
        self.assertIn("py mpm.py doctor says how", warn)     # the fix itself is doctor's to show

    def test_mo2_opens_another_profile(self):
        s = Setup()
        write(os.path.join(s.mo2.instance_dir, "ModOrganizer.ini"), "[General]\nselected_profile=@ByteArray(Step Guide 3.0)\n")
        self.assertIn("Step Guide 3.0", texts(s.checks(), "warn"))

    def test_no_mod_dev_profile(self):
        s = Setup()
        shutil.rmtree(os.path.join(s.mo2.instance_dir, "profiles", "Mod Dev"))
        self.assertIn("Mod Dev", texts(s.checks(), "bad"))

    def test_uncommitted_changes_in_the_repo(self):
        s = Setup()
        write(os.path.join(s.repo, "book", "CHANGELOG.md"), "# Changelog\n\n## 1.3.0\n- More.\n")
        self.assertIn("1 file(s) changed, not committed", texts(s.checks(), "warn"))

    def test_mods_out_of_sync(self):
        s = Setup()
        write(os.path.join(s.mo2.mod_dir(WIP), ESP), b"edited by the CK")
        write(os.path.join(s.repo, "book", "mod", "textures", "book", "new.dds"), b"new")
        git(s.repo, "add", "-A")
        git(s.repo, "commit", "-qm", "new texture")
        warn = texts(s.checks(), "warn")
        self.assertIn("edited in MO2", warn)
        self.assertIn("pull", warn)
        self.assertIn("1 to deploy", warn)

    def test_a_file_in_use_is_one_line_and_the_other_checks_go_on(self):
        # a deploy that is just moving the file, or a program that holds it
        s = Setup()
        with mock.patch.object(mo2sync, "deploy_plan", side_effect=PermissionError(13, "in use", "Book.esp")):
            checks = s.checks()
        self.assertIn("book: can't be compared with MO2 just now", texts(checks, "warn"))
        self.assertIn("Book.esp", texts(checks, "warn"))
        self.assertIn("Programs", {c.group for c in checks})
        with mock.patch.object(mo2sync, "ours_in_overwrite", side_effect=FileNotFoundError(2, "gone", "x.pex")):
            self.assertIn("overwrite folder can't be read just now", texts(s.checks(), "warn"))

    def test_our_files_in_the_overwrite(self):
        s = Setup()
        write(os.path.join(s.mo2.overwrite, "Scripts", "MPM_BookScript.pex"), b"x")
        self.assertIn("overwrite", texts(s.checks(), "warn"))

    def test_a_mod_without_a_plugin_by_its_name_in_the_settings(self):
        s = Setup()
        os.remove(os.path.join(s.repo, "book", "mod", ESP))
        os.remove(os.path.join(s.mo2.mod_dir(WIP), ESP))
        git(s.repo, "commit", "-qam", "no plugin")
        self.assertIn("name its MO2 mod", texts(s.checks()))
        s.cfg.mo2_mods = {"book": WIP}
        self.assertIn("in sync", texts(s.checks()))

    def test_no_mods_repo(self):
        s = Setup()
        s.cfg.mods_repo = ""
        self.assertIn("mods_repo", texts(s.checks(), "bad"))

    def test_programs_open_are_shown(self):
        info = texts(Setup().checks(running=("ModOrganizer.exe",)), "info")
        self.assertIn("MO2 is open", info)


class Layouts(unittest.TestCase):
    """The last `mpm layout compare` of each layout, so ready, the studio and the corner window show it."""

    def save(self, builds, name, **counts):
        write(os.path.join(builds, "layout", f"{name}.compare.json"),
              json.dumps({"layout": name, "when": "2026-12-21 22:00", **counts}).encode())

    def test_ready_shows_the_last_compare(self):
        builds = tempfile.mkdtemp()
        self.save(builds, "kagr-bthar", in_place=40, missing=1, moved=0, extra=0)
        self.save(builds, "hall", in_place=12, missing=0, moved=0, extra=0)
        found = {c.text.split(":")[0]: c for c in ready.layouts(builds)}
        self.assertEqual(found["Layout kagr-bthar"].level, "warn")
        self.assertEqual(found["Layout kagr-bthar"].group, "Layouts")
        self.assertIn("40 in place, 1 missing", found["Layout kagr-bthar"].text)
        self.assertEqual(found["Layout hall"].level, "ok")

    def test_no_compare_saved_no_check(self):
        self.assertEqual(ready.layouts(tempfile.mkdtemp()), [])
        self.assertEqual(ready.layouts(""), [])

    def test_only_compare_files_count(self):
        builds = tempfile.mkdtemp()
        write(os.path.join(builds, "layout", "ruin.json"),
              b'{"layout": "ruin", "when": "x", "in_place": 1, "missing": 0, "moved": 0, "extra": 0}')
        self.assertEqual(ready.layouts(builds), [])

    def test_a_broken_file_is_skipped(self):
        builds = tempfile.mkdtemp()
        write(os.path.join(builds, "layout", "bad.compare.json"), b"{not json")
        write(os.path.join(builds, "layout", "joins-Dwe.json"), b'{"stamp": "", "joins": []}')
        self.assertEqual(ready.layouts(builds), [])


@unittest.skipUnless(shutil.which("git"), "git isn't installed")
class Command(unittest.TestCase):
    def run_cli(self, s):
        return run_mpm(["ready"], s.cfg,
                       mock.patch.object(mo2sync, "instance_mo2", return_value=s.mo2),
                       mock.patch.object(ready, "running", return_value=False))

    def test_ready(self):
        code, text = self.run_cli(Setup())
        self.assertEqual(code, 0, text)
        self.assertIn("Ready to mod", text)

    def test_not_ready(self):
        s = Setup()
        s.cfg.game_dir = ""
        code, text = self.run_cli(s)
        self.assertEqual(code, 1, text)
        self.assertIn("Not ready", text)


class Settings(unittest.TestCase):
    def test_mo2_mods(self):
        path = os.path.join(tempfile.mkdtemp(prefix="mpm-cfg-"), "mpm.local.json")
        write(path, '{"mo2_mods": {"main-menu": "[WIP] Moth Priest - Main Menu"}}')
        self.assertEqual(config.load(path, env={}).mo2_mods, {"main-menu": "[WIP] Moth Priest - Main Menu"})


if __name__ == "__main__":
    unittest.main()
