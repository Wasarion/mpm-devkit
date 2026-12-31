"""mpm doctor: is this PC set up for the kit? Each thing found or not, what it's for, and the exact fix."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import cli, config, doctor, mo2sync, papyrus  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

ENV = {"USERNAME": "qxuser7", "COMPUTERNAME": "qxbox9", "LOCALAPPDATA": ""}
SDKS = "8.0.404 [X:\\dotnet\\sdk]\n10.0.100 [X:\\dotnet\\sdk]\n"


class FakePC:
    """Everything the kit uses, in place, in scratch folders."""

    def __init__(self):
        root = tempfile.mkdtemp(prefix="mpm-pc-")
        self.root = root
        self.game = os.path.join(root, "Skyrim Special Edition")
        for rel in ["SkyrimSE.exe", "CreationKit.exe", "skse64_loader.exe"] + [rel for _, rel in doctor.GAME_TOOLS] \
                + [os.path.join("Papyrus Compiler", "PapyrusCompiler.exe"),
                   os.path.join("Data", "Source", "Scripts", papyrus.FLAGS)]:
            write(os.path.join(self.game, rel), b"x")
        self.tools = os.path.join(root, "Tools")
        self.mo2_exe = os.path.join(self.tools, "MO2", "ModOrganizer.exe")
        write(self.mo2_exe, b"x")
        write(os.path.join(self.tools, "MO2", "plugins", "mo2_mcp", "__init__.py"), b"x")
        self.instance = os.path.join(root, "instance")
        profile = os.path.join(self.instance, "profiles", mo2sync.PROFILE)
        write(os.path.join(profile, "modlist.txt"), "+DevBench\n+[WIP] Moth Priest - Book\n")
        write(os.path.join(profile, "settings.ini"), "[General]\nLocalSettings=true\n")
        write(os.path.join(profile, "Skyrim.ini"), "[Display]\n")
        write(os.path.join(self.instance, "mods", "DevBench", doctor.DEVBENCH_DLL), b"x")
        write(os.path.join(self.instance, "ModOrganizer.ini"), "[General]\nselected_profile=@ByteArray(Mod Dev)\n")
        self.spriggit = os.path.join(self.tools, "Spriggit", "Spriggit.CLI.exe")
        self.xedit = os.path.join(self.tools, "SSEEdit", "SSEEdit.exe")
        self.analyzer = os.path.join(self.tools, "Papyrus Analyzer", "papyrus_analyzer.exe")
        texconv = os.path.join(self.tools, "SSEEdit", "Edit Scripts", "Texconvx64.exe")
        for path in (self.spriggit, self.xedit, self.analyzer, texconv):
            write(path, b"x")
        self.repo = os.path.join(root, "moth-priest-mods")
        os.makedirs(os.path.join(self.repo, ".git"))
        self.kit_repo = os.path.join(root, "mpm-devkit")
        os.makedirs(os.path.join(self.kit_repo, ".git"))
        self.desktop = os.path.join(root, "Desktop")
        write(os.path.join(self.desktop, "Moth window.lnk"), b"x")
        self.cfg = config.Config(
            game_dir=self.game, spriggit=self.spriggit, xedit=self.xedit, mo2=self.mo2_exe,
            papyrus_analyzer=self.analyzer,
            mods_repo=self.repo, kit_repo=self.kit_repo, private_words=["QXUSER7", "qxbox9"],
            journal=os.path.join(root, "kit", "journal"), builds=os.path.join(root, "kit", "builds"),
            backups=os.path.join(root, "kit", "backups"), source=os.path.join(root, "kit", "mpm.local.json"))
        self.which = {"git": "X:/Git/git.exe", "py": "X:/Windows/py.exe", "dotnet": "X:/dotnet/dotnet.exe"}
        self.sdks = SDKS
        self.version = (3, 14, 0)
        self.runs = []

    def run(self, cmd):
        self.runs.append(cmd)
        if cmd[0].endswith("dotnet.exe") and cmd[1:] == ["--list-sdks"]:
            return 0, self.sdks
        return 1, ""

    def findings(self, deep=True):
        return doctor.findings(self.cfg, deep=deep, env=ENV, which=self.which.get, run=self.run,
                               places=lambda: [self.desktop], instance_dir=self.instance, roots=[self.tools],
                               python=self.version, pythonw=self.mo2_exe, spriggit_version=lambda exe: "0.41.0")


def find(found, name):
    hits = [f for f in found if f.name == name]
    assert hits, f"no finding '{name}' in {[f.name for f in found]}"
    return hits[0]


def problems(found):
    return [f for f in found if f.state in ("missing", "bad")]


class AllInPlace(unittest.TestCase):
    def test_nothing_missing_and_every_command_works(self):
        found = FakePC().findings()
        self.assertEqual(problems(found), [], [(f.name, f.detail) for f in problems(found)])
        works, not_yet = doctor.commands(found, ["build", "spriggit", "xedit", "test", "voice", "release"])
        self.assertEqual(not_yet, {})
        self.assertEqual(works, ["build", "release", "spriggit", "test", "voice", "xedit"])

    def test_every_finding_says_what_it_is_for(self):
        for f in FakePC().findings():
            self.assertTrue(f.group and f.name and f.detail, f)

    def test_quick_runs_no_program(self):
        # ready (and the Moth window, every 2 minutes) uses the quick check: no dotnet, no PowerShell
        pc = FakePC()
        pc.findings(deep=False)
        self.assertEqual(pc.runs, [])


class Missing(unittest.TestCase):
    def test_a_missing_tool_says_what_it_is_for_and_the_exact_fix(self):
        pc = FakePC()
        os.remove(pc.spriggit)
        f = find(pc.findings(), "Spriggit")
        self.assertEqual(f.state, "missing")
        self.assertIn("spriggit", f.needed_by)
        self.assertIn("dialogue", f.needed_by)
        self.assertIn("github.com/Mutagen-Modding/Spriggit", f.fix)
        self.assertIn('"spriggit":', f.fix)
        works, not_yet = doctor.commands(pc.findings(), ["spriggit", "release"])
        self.assertEqual(works, ["release"])
        self.assertEqual(not_yet, {"spriggit": ["Spriggit"]})

    def test_a_tool_found_but_not_set_gives_the_line_to_add(self):
        pc = FakePC()
        pc.cfg.spriggit = ""
        f = find(pc.findings(), "Spriggit")
        self.assertEqual(f.state, "missing")
        self.assertIn("found", f.detail)
        # forward slashes: the line can be pasted into mpm.local.json as it is
        self.assertIn('"spriggit": "' + pc.spriggit.replace("\\", "/") + '"', f.fix)

    def test_papyrus_analyzer(self):
        pc = FakePC()
        pc.cfg.papyrus_analyzer = ""
        f = find(pc.findings(), "Papyrus Analyzer")
        self.assertEqual((f.state, f.needed_by), ("missing", ("script-test",)))
        self.assertIn('"papyrus_analyzer": "' + pc.analyzer.replace("\\", "/") + '"', f.fix)

    def test_xedit_and_the_game_are_found_through_mo2(self):
        pc = FakePC()
        pc.cfg.xedit, pc.cfg.game_dir = "", ""
        elsewhere = os.path.join(tempfile.mkdtemp(), "Edit", "SSEEdit.exe")
        write(elsewhere, b"x")
        os.remove(pc.xedit)
        game_ini = pc.game.replace("\\", "\\\\")
        write(os.path.join(pc.instance, "ModOrganizer.ini"),
              f"[General]\ngamePath=@ByteArray({game_ini})\n[customExecutables]\n"
              f"1\\binary={elsewhere.replace(os.sep, '/')}\n1\\title=xEdit\n")
        found = pc.findings()
        self.assertIn(elsewhere.replace("\\", "/"), find(found, "xEdit").fix)
        self.assertIn(pc.game.replace("\\", "/"), find(found, "Game folder").fix)

    def test_no_game_folder_stops_the_game_commands(self):
        pc = FakePC()
        pc.cfg.game_dir = ""
        found = pc.findings()
        self.assertEqual(find(found, "Game folder").state, "missing")
        works, not_yet = doctor.commands(found, ["vanilla", "voice", "release"])
        self.assertEqual(works, ["release"])
        self.assertIn("Game folder", not_yet["vanilla"])

    def test_not_the_game_folder(self):
        pc = FakePC()
        os.remove(os.path.join(pc.game, "SkyrimSE.exe"))
        f = find(pc.findings(), "Game folder")
        self.assertEqual(f.state, "missing")
        self.assertIn("SkyrimSE.exe", f.detail)

    def test_the_creation_kits_pieces(self):
        pc = FakePC()
        os.remove(os.path.join(pc.game, "Data", "Source", "Scripts", papyrus.FLAGS))
        f = find(pc.findings(), "The game's script sources")
        self.assertEqual(f.state, "missing")
        self.assertIn("Scripts.zip", f.fix)
        self.assertIn("compile", f.needed_by)

    def test_skse_and_devbench_for_mpm_test(self):
        pc = FakePC()
        os.remove(os.path.join(pc.game, "skse64_loader.exe"))
        write(os.path.join(pc.instance, "profiles", mo2sync.PROFILE, "modlist.txt"), "-DevBench\n")
        found = pc.findings()
        self.assertIn("test", find(found, "SKSE").needed_by)
        self.assertEqual(find(found, "DevBench").state, "missing")
        self.assertIn("181326", find(found, "DevBench").fix)

    def test_mod_dev_without_its_own_inis(self):
        pc = FakePC()
        write(os.path.join(pc.instance, "profiles", mo2sync.PROFILE, "settings.ini"), "[General]\nLocalSettings=false\n")
        f = find(pc.findings(), "Mod Dev's own INI files")
        self.assertEqual(f.state, "missing")
        self.assertIn("papyrus-log", f.needed_by)
        self.assertIn("profile-specific", f.fix)

    def test_no_mod_dev_profile(self):
        pc = FakePC()
        os.remove(os.path.join(pc.instance, "profiles", mo2sync.PROFILE, "modlist.txt"))
        os.remove(os.path.join(pc.instance, "profiles", mo2sync.PROFILE, "settings.ini"))
        os.remove(os.path.join(pc.instance, "profiles", mo2sync.PROFILE, "Skyrim.ini"))
        os.rmdir(os.path.join(pc.instance, "profiles", mo2sync.PROFILE))
        f = find(pc.findings(), "Mod Dev profile")
        self.assertEqual(f.state, "missing")
        self.assertIn("deploy", f.needed_by)

    def test_the_moth_priest_mo2_plugin(self):
        pc = FakePC()
        os.remove(os.path.join(pc.tools, "MO2", "plugins", "mo2_mcp", "__init__.py"))
        os.rmdir(os.path.join(pc.tools, "MO2", "plugins", "mo2_mcp"))
        f = find(pc.findings(), "Moth Priest MO2 plugin")
        self.assertEqual(f.state, "missing")
        self.assertIn("Wasarion/moth-priest", f.fix)

    def test_no_mods_repo(self):
        pc = FakePC()
        pc.cfg.mods_repo = ""
        f = find(pc.findings(), "Mods repo")
        self.assertEqual(f.state, "missing")
        self.assertIn("git clone https://github.com/Wasarion/moth-priest-mods", f.fix)
        self.assertIn("by its name", f.fix)         # the others still take a full path without it
        self.assertEqual(f.needed_by, ("ready", "studio"))

    def test_a_mods_repo_that_isnt_a_clone(self):
        pc = FakePC()
        os.rmdir(os.path.join(pc.repo, ".git"))
        self.assertIn("isn't a git clone", find(pc.findings(), "Mods repo").detail)

    def test_no_git(self):
        pc = FakePC()
        del pc.which["git"]
        f = find(pc.findings(), "git")
        self.assertEqual(f.state, "missing")
        self.assertIn("git-scm.com", f.fix)


class TheKit(unittest.TestCase):
    def test_python_too_old(self):
        pc = FakePC()
        pc.version = (3, 11, 9)
        f = find(pc.findings(), "Python")
        self.assertEqual(f.state, "bad")
        self.assertIn("3.12", f.detail)

    def test_a_broken_settings_file_comes_first(self):
        pc = FakePC()
        pc.cfg.problem = "X:/kit/mpm.local.json isn't valid JSON: Invalid \\escape at line 2, column 17."
        found = pc.findings()
        self.assertEqual(found[0].name, "Settings file")
        self.assertEqual(found[0].state, "bad")
        self.assertIn("line 2", found[0].detail)

    def test_no_settings_file(self):
        pc = FakePC()
        pc.cfg.source = ""
        f = find(pc.findings(), "Settings file")
        self.assertEqual(f.state, "note")
        self.assertIn("py mpm.py setup", f.fix)

    def test_unknown_settings(self):
        pc = FakePC()
        pc.cfg.unknown = [("gamedir", "game_dir")]
        f = find(pc.findings(), "Unknown setting \"gamedir\"")
        self.assertEqual(f.state, "note")
        self.assertIn('"game_dir"', f.fix)

    def test_private_words_cover_the_user_and_pc_names_without_showing_them(self):
        pc = FakePC()
        pc.cfg.private_words = ["qxbox9"]
        found = pc.findings()
        f = find(found, "Private words")
        self.assertEqual(f.state, "missing")
        self.assertIn("release", f.needed_by)
        self.assertIn("Windows user name", f.detail)
        everything = json.dumps([vars(x) for x in found])
        self.assertNotIn("qxuser7", everything.lower())   # the user name is never printed

    def test_the_user_folders_name_when_it_differs_from_the_user_name(self):
        # every path under C:\Users\<folder> has it, and it needn't be the user name
        pc = FakePC()
        env = dict(ENV, USERPROFILE="C:\\Users\\qxfolder3")
        found = doctor.findings(pc.cfg, env=env, which=pc.which.get, run=pc.run, places=lambda: [pc.desktop],
                                instance_dir=pc.instance, roots=[pc.tools], python=pc.version, pythonw=pc.mo2_exe,
                                spriggit_version=lambda exe: "0.41.0")
        f = find(found, "Private words")
        self.assertEqual(f.state, "missing")
        self.assertIn("user folder", f.detail)
        self.assertNotIn("qxfolder3", f.detail + f.fix)

    def test_folders_the_kit_cant_write(self):
        pc = FakePC()
        a_file = os.path.join(pc.root, "a file")
        write(a_file, b"x")
        pc.cfg.builds = os.path.join(a_file, "builds")
        f = find(pc.findings(), "Kit folders")
        self.assertEqual(f.state, "bad")
        self.assertIn("builds", f.detail)

    def test_no_pythonw_for_the_moth_window(self):
        pc = FakePC()
        found = doctor.findings(pc.cfg, env=ENV, which=pc.which.get, run=pc.run, places=lambda: [pc.desktop],
                                instance_dir=pc.instance, roots=[pc.tools], python=pc.version,
                                pythonw=os.path.join(pc.root, "nothing", "pythonw.exe"),
                                spriggit_version=lambda exe: "0.41.0")
        f = find(found, "pythonw")
        self.assertEqual(f.state, "missing")
        self.assertIn("corner", f.needed_by)


class Deep(unittest.TestCase):
    def test_spriggit_needs_the_dotnet_sdk_it_was_made_for(self):
        pc = FakePC()
        pc.sdks = "8.0.404 [X:\\dotnet\\sdk]\n"
        f = find(pc.findings(), ".NET SDK")
        self.assertEqual(f.state, "missing")
        self.assertIn(".NET 10", f.detail)
        self.assertIn("dotnet.microsoft.com", f.fix)

    def test_no_dotnet_at_all(self):
        pc = FakePC()
        del pc.which["dotnet"]
        self.assertEqual(find(pc.findings(), ".NET SDK").state, "missing")

    def test_the_moth_window_shortcut(self):
        pc = FakePC()
        os.remove(os.path.join(pc.desktop, "Moth window.lnk"))
        f = find(pc.findings(), "Moth window shortcut")
        self.assertEqual(f.state, "missing")
        self.assertIn("py mpm.py corner --shortcut", f.fix)


class Command(unittest.TestCase):
    def run_cli(self, pc, *argv):
        real = doctor.findings

        def findings(cfg, deep=True, **kw):
            return real(cfg, deep=deep, env=ENV, which=pc.which.get, run=pc.run, places=lambda: [pc.desktop],
                        instance_dir=pc.instance, roots=[pc.tools], python=pc.version, pythonw=pc.mo2_exe,
                        spriggit_version=lambda exe: "0.41.0")
        return run_mpm(["doctor", *argv], pc.cfg, mock.patch.object(doctor, "findings", side_effect=findings))

    def test_all_found(self):
        code, text = self.run_cli(FakePC())
        self.assertEqual(code, 0, text)
        self.assertIn("Every command can run on this PC.", text)

    def test_missing_things_say_how_and_where_to_start(self):
        pc = FakePC()
        os.remove(pc.spriggit)
        pc.cfg.mods_repo = ""
        code, text = self.run_cli(pc)
        self.assertEqual(code, 1, text)
        self.assertIn("MISSING", text)
        self.assertIn("for: ", text)
        self.assertIn("fix: ", text)
        self.assertIn("Start with:", text)
        self.assertIn("spriggit (Spriggit)", text)          # the commands that can't run yet, and why

    def test_for_one_command(self):
        pc = FakePC()
        os.remove(pc.xedit)
        code, text = self.run_cli(pc, "--for", "xedit")
        self.assertEqual(code, 1, text)
        self.assertIn("xEdit", text)
        self.assertNotIn("Spriggit", text)                # only what xedit needs
        code, text = self.run_cli(pc, "--for", "release")
        self.assertEqual(code, 0, text)
        self.assertIn("ok       git:", text)            # what it needs that is found is listed too
        self.assertIn("ok       Private words:", text)

    def test_for_a_command_that_isnt_there(self):
        code, text = self.run_cli(FakePC(), "--for", "nonsense")
        self.assertEqual(code, 2, text)
        self.assertIn("Refused:", text)

    def test_runs_with_a_broken_settings_file(self):
        # the one command that still runs: it says what's wrong with the file, and checks the rest
        broken = config.ConfigError("X:/kit/mpm.local.json isn't valid JSON: Invalid \\escape at line 2, column 17.")
        buf = io.StringIO()
        with mock.patch.object(config, "load", side_effect=[broken, config.Config()]), redirect_stdout(buf):
            code = cli.main(["doctor"])
        self.assertEqual(code, 1, buf.getvalue())
        self.assertIn("isn't valid JSON", buf.getvalue())
        self.assertNotIn("Refused:", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
