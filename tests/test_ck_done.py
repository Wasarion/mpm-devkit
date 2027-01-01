import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, mo2live, mo2sync, papyrus, papyrus_analyzer, spriggit  # noqa: E402
from mpm.commands import ck_done  # noqa: E402
from helpers import git, group, pex, plugin, record, run_mpm, subrecord, write  # noqa: E402
from test_mo2sync import ESP, WIP, mo2, mods_repo, read, same_as_repo  # noqa: E402

PSC = "Source/Scripts/MPM_BookScript.psc"
PEX = "Scripts/MPM_BookScript.pex"


@unittest.skipUnless(shutil.which("git"), "git isn't installed")
class CkDone(unittest.TestCase):
    def setUp(self):
        self.repo = mods_repo()
        write(os.path.join(self.repo, ".github", "workflows", "release.yml"), "")
        self.text = os.path.join(self.repo, "book", "source", "spriggit", ESP)
        write(os.path.join(self.text, "Books", f"Old - 000801_{ESP}.yaml"), "a")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "text")
        files = same_as_repo(self.repo)
        files[ESP] = plugin(light=True, own_ids=(0x800, 0x801))
        files[PEX] = pex(user="someone", machine="PC")
        self.mo2 = mo2(files)
        self.wip = self.mo2.mod_dir(WIP)
        self.calls = []

    def run_it(self, *more, open_program="", analyzer=""):
        def save(exe, mod_folder, force=False):
            self.calls.append("spriggit")
            os.remove(os.path.join(self.text, "Books", f"Old - 000801_{ESP}.yaml"))
            write(os.path.join(self.text, "Books", f"New - 000802_{ESP}.yaml"), "b")
            write(os.path.join(self.text, "Cells", "1", "House - 016787_Skyrim.esm", "RecordData.yaml"), "c")
            return [self.text]

        def compile_scripts(cfg, sources, out, force=False):
            self.calls.append([os.path.basename(s) for s in sources])
            made = [os.path.join(out, os.path.basename(s)[:-4] + ".pex") for s in sources]
            for path in made:
                write(path, b"clean")
            return made
        cfg = config.Config(mods_repo=self.repo, own_plugins=["*Test*"], spriggit=sys.executable, backups=os.path.join(self.repo, "..", "b"),
                            papyrus_analyzer=analyzer)
        return run_mpm(["ck-done", "book", "--from", WIP, *more], cfg,
                       mock.patch.object(mo2sync, "instance_mo2", return_value=self.mo2),
                       mock.patch.object(mo2sync, "running", side_effect=lambda exe: exe.lower() == open_program),
                       mock.patch.object(mo2live, "refresh_after_change"),
                       mock.patch.object(spriggit, "save", save), mock.patch.object(papyrus, "compile_scripts", compile_scripts),
                       mock.patch.object(ck_done.release_command.release, "check", return_value=[("warning", "a small thing")]))

    def test_all_the_steps_and_one_short_report(self):
        code, said = self.run_it()
        self.assertEqual(code, 0, said)
        self.assertEqual(self.calls, [["MPM_BookScript.psc"], "spriggit"])
        self.assertEqual(read(os.path.join(self.repo, "book", "mod", ESP)), read(os.path.join(self.wip, ESP)))
        self.assertEqual(read(os.path.join(self.wip, *PEX.split("/"))), b"clean")      # back in MO2, names taken out
        self.assertIn("a small thing", said)
        self.assertIn(f"new      Books/New - 000802_{ESP}", said)
        self.assertIn(f"gone     Books/Old - 000801_{ESP}", said)
        own, game = said.split("The game's own records")
        self.assertIn("new      Cells/1/House - 016787_Skyrim.esm", game)
        self.assertNotIn("House", own)

    def test_what_the_ck_rewrites_on_every_save_is_only_counted(self):
        cell = "Grid:\n  Point: -4, -24\n  Flags: %d\nRegions:\n%sLocation: 1\nConditions:\n%s"
        path = os.path.join(self.text, "Cells", "Marsh - 009CBE_Skyrim.esm.yaml")
        write(path, cell % (1195617536, "- A\n- B\n", "- X\n- Y\n"))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "cell")

        def changes(text):
            write(path, text)
            return [word for word, _, _ in ck_done.records_changed(self.repo, "book", [ESP])]
        self.assertEqual(changes(cell % (1195371008, "- B\n- A\n", "- X\n- Y\n")), ["rewritten"])
        nested = "TopCell:\n  Grid:\n    Flags: %d\n  Regions:\n%s  Persistent: 1\n"
        self.assertEqual(ck_done.settled(nested % (1210011904, "  - A\n  - B\n")), ck_done.settled(nested % (1210013952, "  - B\n  - A\n")))
        for real in (cell % (1195371009, "- A\n- B\n", "- X\n- Y\n"),        # a quarter of the land is hidden
                     cell % (1195617536, "- A\n- C\n", "- X\n- Y\n"), cell % (1195617536, "- A\n- B\n", "- Y\n- X\n")):
            self.assertEqual(changes(real), ["changed"])

    def test_a_script_changed_in_the_repo_and_not_committed_is_never_lost(self):
        psc = os.path.join(self.repo, "book", "mod", *PSC.split("/"))
        write(psc, b"Scriptname MPM_BookScript\n; new work\n")
        code, said = self.run_it()
        self.assertEqual(code, 2, said)
        self.assertIn(PSC, said)
        self.assertIn(b"new work", read(psc))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.run_it("--force")[0], 0)
        self.assertNotIn(b"new work", read(psc))

    def test_refused_while_the_ck_or_the_game_is_open(self):
        code, said = self.run_it(open_program="creationkit.exe")
        self.assertEqual(code, 2, said)
        self.assertEqual(self.calls, [])

    def test_it_stops_at_the_step_that_fails_and_shows_what_it_said(self):
        with mock.patch.object(ck_done.compile_command, "run", side_effect=lambda a, c: print("line 7: no viable alternative") or 1):
            code, said = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn("line 7: no viable alternative", said)
        self.assertIn("Stopped at compile", said)
        self.assertNotIn("spriggit", self.calls)

    def test_the_script_tests(self):
        write(os.path.join(self.repo, "book", "source", "script-tests", "BookTests.psc"), "ScriptName BookTests extends Form")

        def run_with(failed, useless):
            with mock.patch.object(papyrus_analyzer, "test", return_value=(3, failed, "BookTests.Opens ... FAILED", useless)):
                return self.run_it(analyzer="papyrus_analyzer.exe")
        code, said = run_with(1, [])
        self.assertEqual(code, 1, said)
        self.assertIn("Stopped at script tests", said)
        self.assertNotIn("a small thing", said)     # release --check didn't run

    def test_the_script_tests_passed_or_were_skipped(self):
        write(os.path.join(self.repo, "book", "source", "script-tests", "BookTests.psc"), "ScriptName BookTests extends Form")
        with mock.patch.object(papyrus_analyzer, "test", return_value=(3, 0, "", [("BookTests.psc", 2, "no native")])):
            code, said = self.run_it(analyzer="papyrus_analyzer.exe")
        self.assertEqual(code, 0, said)
        self.assertIn("script tests: done", said)
        self.assertIn("WARNING: BookTests.psc(2): this mock does nothing", said)

    def test_the_script_tests_without_the_program(self):
        write(os.path.join(self.repo, "book", "source", "script-tests", "BookTests.psc"), "ScriptName BookTests extends Form")
        code, said = self.run_it()
        self.assertEqual(code, 0, said)
        self.assertIn("script tests: skipped", said)

    def test_forgotten_compacting_is_refused_with_what_to_do(self):
        write(os.path.join(self.wip, ESP), plugin(light=True, own_ids=(0x800, 0x5E82)))
        code, said = self.run_it()
        self.assertEqual(code, 2, said)
        self.assertIn("0x5E82", said)
        self.assertIn("Compact Active File Form IDs", said)
        self.assertEqual(self.calls, [])
        self.assertFalse(os.path.isfile(os.path.join(self.repo, "book", "mod", ESP)) and
                         read(os.path.join(self.repo, "book", "mod", ESP)) == read(os.path.join(self.wip, ESP)))

    def test_renamed_fragments_come_from_ck_output(self):
        """After compacting, the CK wrote TIF__060002D9 into ck_output, not into the [WIP] mod (G1 and G2)."""
        names = subrecord(b"VMAD", b"\x05\x00\x02\x00\x01\x0d\x00TIF__060002D9")
        write(os.path.join(self.wip, ESP), plugin(light=True, own_ids=(0x800, 0x801), extra=group(b"INFO", record(b"INFO", 0x01000802, names))))
        output = self.mo2.mod_dir(ck_done.CK_OUTPUT)
        for name in ("TIF__060002D9", "TIF__06000777"):        # the second is another plugin's
            write(os.path.join(output, "Source", "Scripts", name + ".psc"), f"ScriptName {name}\n")
            write(os.path.join(output, "Scripts", name + ".pex"), b"from the CK")
        old = os.path.join(self.repo, "book", "mod", "Source", "Scripts", "TIF__060002C1.psc")      # its name before compacting
        write(old, "ScriptName TIF__060002C1\n")
        code, said = self.run_it()
        self.assertEqual(code, 0, said)
        self.assertIn("1 fragment script(s) from ck_output", said)
        mine = os.path.join(self.repo, "book", "mod")
        self.assertTrue(os.path.isfile(os.path.join(mine, "Source", "Scripts", "TIF__060002D9.psc")))
        self.assertEqual(read(os.path.join(mine, "Scripts", "TIF__060002D9.pex")), b"clean")        # compiled again
        self.assertFalse(os.path.isfile(os.path.join(mine, "Source", "Scripts", "TIF__06000777.psc")))
        self.assertIn("TIF__060002D9.psc", self.calls[0])
        self.assertIn("doesn't name these fragment scripts any more", said)
        self.assertIn("TIF__060002C1", said.split("any more")[1])
        self.assertTrue(os.path.isfile(old))        # only said, never deleted


if __name__ == "__main__":
    unittest.main()
