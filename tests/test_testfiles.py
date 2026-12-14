"""mpm/testfiles.py: the files a test changes are backed up when it starts and put back when it ends."""
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import testfiles  # noqa: E402
import helpers  # noqa: E402,F401  (one scratch folder per run)

INI = "[General]\nbAlwaysActive=0\nsLanguage=ENGLISH\n\n[Display]\nfGamma=1.0\nbFull Screen=1\n"


def write(path, data):
    """As the file's bytes: no line endings changed, so the tests see exactly what was put back."""
    helpers.write(path, data.encode("utf-8") if isinstance(data, str) else data)


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def change(path, old, new):
    write(path, read(path).replace(old, new))


def dead(pid, started):
    return False


def kept_copy(report, path):
    """What was in path just before it was put back, from the copy the report names."""
    [copy] = [c for p, c in report.replaced if p == path]
    return read(copy)


class Guard(unittest.TestCase):
    def setUp(self):
        self.place = tempfile.mkdtemp(prefix="mpm-game-")
        self.journals = tempfile.mkdtemp(prefix="mpm-journals-")
        self.ini = os.path.join(self.place, "Skyrim.ini")
        write(self.ini, INI)

    def start(self, *paths):
        return testfiles.Guard.start(self.journals, list(paths or [self.ini]), "mpm test moth")

    # --- put back --------------------------------------------------------------------------------------------
    def test_put_back_after_the_test(self):
        guard = self.start()
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        guard.wrote(self.ini)
        report = guard.finish()
        self.assertEqual(read(self.ini), INI)
        self.assertTrue(report.ok)
        self.assertEqual(report.restored, [self.ini])
        self.assertEqual(testfiles.pending(self.journals), [])

    def test_put_back_after_a_failed_test(self):
        with self.assertRaises(RuntimeError):
            with contextlib.redirect_stdout(io.StringIO()), testfiles.guarded(self.journals, [self.ini], "mpm test moth"):
                change(self.ini, "fGamma=1.0", "fGamma=2.2")
                raise RuntimeError("a step failed")
        self.assertEqual(read(self.ini), INI)

    def test_the_run_says_which_files_it_backed_up(self):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), testfiles.guarded(self.journals, [self.ini], "mpm test moth"):
            pass
        self.assertIn("Backed up 1 file(s)", printed.getvalue())
        self.assertIn(self.ini, printed.getvalue())

    def test_put_back_when_the_run_is_stopped(self):
        with self.assertRaises(KeyboardInterrupt):
            with contextlib.redirect_stdout(io.StringIO()), testfiles.guarded(self.journals, [self.ini], "mpm test moth"):
                change(self.ini, "fGamma=1.0", "fGamma=2.2")
                raise KeyboardInterrupt
        self.assertEqual(read(self.ini), INI)

    def test_a_change_nobody_recorded_is_undone_and_what_was_there_is_kept(self):
        # before 14 Dec this only asked that the file was put back. Nobody called wrote(), so the kit can't
        # tell whose change it was: the file still goes back, but what it replaced is never thrown away.
        guard = self.start()
        change(self.ini, "sLanguage=ENGLISH", "sLanguage=GERMAN")     # the game wrote it; nobody called wrote()
        report = guard.finish()
        self.assertTrue(report.ok)
        self.assertEqual(read(self.ini), INI)
        self.assertEqual(report.restored, [self.ini])
        self.assertEqual(kept_copy(report, self.ini), INI.replace("sLanguage=ENGLISH", "sLanguage=GERMAN"))
        [(_, copy)] = report.replaced
        self.assertIn(copy, "\n".join(report.lines()))          # the output says exactly where it is
        self.assertEqual(testfiles.pending(self.journals), [])  # and the run's files count as put back

    def test_another_sessions_edit_during_the_run_is_not_lost(self):
        # session B changes a line while A's tests run; A's tests never touch the file (review, 14 Dec)
        guard = self.start()
        change(self.ini, "fGamma=1.0", "fGamma=1.4")
        theirs = read(self.ini)
        report = guard.finish()
        self.assertEqual(read(self.ini), INI)                   # put back: it can't be told from a test's change
        self.assertEqual(kept_copy(report, self.ini), theirs)   # but B's version is still on the PC

    def test_a_file_the_game_made_is_removed_and_kept(self):
        new = os.path.join(self.place, "SKSE", "Plugins", "made.ini")
        guard = self.start(new)
        write(new, "[A]\nb=1\n")                                # the game made it; nobody called wrote()
        report = guard.finish()
        self.assertTrue(report.ok)
        self.assertFalse(os.path.exists(new))
        self.assertEqual(kept_copy(report, new), "[A]\nb=1\n")

    def test_an_untouched_file_is_left_alone(self):
        guard = self.start()
        with mock.patch.object(testfiles, "_put") as put:
            report = guard.finish()
        put.assert_not_called()                                 # not written again, not even with the same bytes
        self.assertEqual(read(self.ini), INI)
        self.assertEqual(report.unchanged, [self.ini])
        self.assertEqual(report.replaced, [])
        text = "\n".join(report.lines())
        self.assertIn("Left alone", text)
        self.assertIn(self.ini, text)
        self.assertNotIn("Put back", text)
        self.assertEqual(os.listdir(self.journals), [])          # nothing to keep

    def test_a_file_the_test_made_is_removed(self):
        new = os.path.join(self.place, "SKSE", "Plugins", "made.ini")
        guard = self.start(new)
        write(new, "[A]\nb=1\n")
        guard.wrote(new)
        self.assertTrue(guard.finish().ok)
        self.assertFalse(os.path.exists(new))

    def test_a_file_the_test_removed_comes_back(self):
        guard = self.start()
        os.remove(self.ini)
        guard.wrote(self.ini)
        self.assertTrue(guard.finish().ok)
        self.assertEqual(read(self.ini), INI)

    def test_bytes_and_line_endings_are_kept(self):
        data = "[General]\r\nsName=Lúna\r\nx=1".encode("cp1252")      # Windows line endings, no UTF-8, no last newline
        write(self.ini, data)
        guard = self.start()
        write(self.ini, data.replace(b"x=1", b"x=2"))
        guard.wrote(self.ini)
        guard.finish()
        with open(self.ini, "rb") as f:
            self.assertEqual(f.read(), data)

    # --- other sessions' edits -------------------------------------------------------------------------------
    def test_another_sessions_edit_on_other_lines_is_kept(self):
        guard = self.start()
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        guard.wrote(self.ini)
        change(self.ini, "fGamma=1.0", "fGamma=1.4")                # another session, meanwhile
        report = guard.finish()
        self.assertTrue(report.ok)
        self.assertEqual(read(self.ini), INI.replace("fGamma=1.0", "fGamma=1.4"))
        self.assertEqual(report.merged, [self.ini])

    def test_another_sessions_new_lines_are_kept(self):
        guard = self.start()
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        guard.wrote(self.ini)
        with open(self.ini, "a", encoding="utf-8", newline="") as f:
            f.write("\n[Papyrus]\nbEnableLogging=1\n")
        guard.finish()
        self.assertEqual(read(self.ini), INI + "\n[Papyrus]\nbEnableLogging=1\n")

    def test_a_clash_on_the_same_line_keeps_the_live_file_and_says_so(self):
        guard = self.start()
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        guard.wrote(self.ini)
        change(self.ini, "bAlwaysActive=1", "bAlwaysActive=5")      # another session, the same line
        live = read(self.ini)
        report = guard.finish()
        self.assertFalse(report.ok)
        self.assertEqual(read(self.ini), live)
        self.assertEqual([c[0] for c in report.clashes], [self.ini])
        self.assertIn("line 2", report.clashes[0][1])
        # the original stays at hand, next to the journal
        self.assertEqual(len(report.kept_at), 1)
        with open(os.path.join(report.kept_at[0], "0.before"), encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), INI)
        text = "\n".join(report.lines())
        self.assertIn("kept as it is now", text)
        self.assertIn("line 2", text)

    def test_both_making_the_same_change_is_no_clash(self):
        guard = self.start()
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        guard.wrote(self.ini)
        change(self.ini, "bAlwaysActive=1", "bAlwaysActive=0")      # someone else already put it back
        self.assertTrue(guard.finish().ok)
        self.assertEqual(read(self.ini), INI)

    # --- saves are never test files --------------------------------------------------------------------------
    def test_save_files_are_refused(self):
        saves = os.path.join(self.place, "Saves")
        for path in (os.path.join(self.place, "MPM_C-Glade.ess"), os.path.join(self.place, "Save9.SKSE"),
                     os.path.join(saves, "notes.txt"), os.path.join(self.place, "profiles", "Mod Dev", "saves", "x.ini")):
            with self.subTest(path=path):
                with self.assertRaises(testfiles.Refused) as e:
                    self.start(path)
                self.assertIn("save", str(e.exception))
        self.assertEqual(os.listdir(self.journals), [])          # nothing was backed up

    def test_a_folder_is_refused(self):
        with self.assertRaises(testfiles.Refused):
            self.start(self.place)

    # --- a failed restore is kept for another go ------------------------------------------------------------
    def test_a_failed_restore_is_kept_and_can_be_retried(self):
        guard = self.start()
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        guard.wrote(self.ini)
        with mock.patch.object(testfiles, "_put", side_effect=PermissionError("the file is in use")):
            report = guard.finish()
        self.assertFalse(report.ok)
        self.assertEqual([f[0] for f in report.failed], [self.ini])
        self.assertIn("in use", report.failed[0][1])
        text = "\n".join(report.lines())
        self.assertIn("NOT put back", text)
        self.assertIn("--restore", text)
        self.assertIn("bAlwaysActive=1", read(self.ini))        # still the test's version
        self.assertEqual(len(testfiles.pending(self.journals)), 1)
        # another session edits another line before the retry: kept
        change(self.ini, "fGamma=1.0", "fGamma=1.4")
        reports = testfiles.restore_pending(self.journals, alive=dead)
        self.assertEqual(len(reports), 1)
        self.assertTrue(reports[0].ok)
        self.assertEqual(read(self.ini), INI.replace("fGamma=1.0", "fGamma=1.4"))
        self.assertEqual(testfiles.pending(self.journals), [])

    def test_a_run_that_was_killed_is_put_back_only_with_force(self):
        # before 14 Dec this asked that --restore put the file back at once. A killed run's journal may be
        # days old, and the file may hold edits made since: now it shows what it would replace and waits.
        self.start()                                            # and never finished: the process was killed
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        live = read(self.ini)
        [report] = testfiles.restore_pending(self.journals, alive=dead)
        self.assertFalse(report.ok)
        self.assertEqual(read(self.ini), live)                  # nothing changed
        self.assertEqual([h[0] for h in report.held], [self.ini])
        text = "\n".join(report.lines())
        self.assertIn(self.ini, text)
        self.assertIn("bAlwaysActive=1", text)                  # what would go
        self.assertIn("bAlwaysActive=0", text)                  # what would come back
        self.assertIn("--restore --force", text)
        self.assertEqual(len(testfiles.pending(self.journals)), 1)      # still waiting
        [report] = testfiles.restore_pending(self.journals, alive=dead, force=True)
        self.assertTrue(report.ok)
        self.assertEqual(read(self.ini), INI)
        self.assertEqual(kept_copy(report, self.ini), live)     # and what it replaced is kept
        self.assertEqual(testfiles.pending(self.journals), [])

    def test_a_killed_runs_file_that_is_as_before_needs_no_force(self):
        self.start()                                            # killed, and nothing changed the file
        [report] = testfiles.restore_pending(self.journals, alive=dead)
        self.assertTrue(report.ok)
        self.assertEqual(report.unchanged, [self.ini])
        self.assertEqual(testfiles.pending(self.journals), [])
        self.start().finish()                                   # the next run isn't refused

    def test_a_killed_runs_recorded_change_needs_no_force(self):
        guard = self.start()
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        guard.wrote(self.ini)                                   # the test's change is known; then the run was killed
        change(self.ini, "fGamma=1.0", "fGamma=1.4")            # someone else, days later
        [report] = testfiles.restore_pending(self.journals, alive=dead)
        self.assertTrue(report.ok)
        self.assertEqual(read(self.ini), INI.replace("fGamma=1.0", "fGamma=1.4"))

    def journal(self):
        [folder] = testfiles.pending(self.journals)
        with open(os.path.join(folder, testfiles.JOURNAL), encoding="utf-8") as f:
            return folder, json.load(f)

    def test_a_killed_run_whose_process_number_was_reused_is_not_still_running(self):
        self.start()
        folder, data = self.journal()
        self.assertTrue(data["pid_started"])                    # when this process started
        data["pid_started"] = "another time"                    # the same number, but a program started at another time
        with open(os.path.join(folder, testfiles.JOURNAL), "w", encoding="utf-8") as f:
            json.dump(data, f)
        skipped = []
        reports = testfiles.restore_pending(self.journals, skipped=skipped)       # the real check, on this process
        self.assertEqual(skipped, [])
        self.assertEqual(len(reports), 1)

    def test_a_run_still_going_is_known_by_its_process_and_start_time(self):
        guard = self.start()
        skipped = []
        self.assertEqual(testfiles.restore_pending(self.journals, skipped=skipped), [])   # this process: still going
        self.assertEqual(len(skipped), 1)
        guard.finish()

    def test_a_file_that_cant_be_read_at_the_start_is_refused_and_leaves_nothing(self):
        with mock.patch.object(testfiles, "_read", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(testfiles.Refused) as e:
                self.start()
        self.assertIn(self.ini, str(e.exception))
        self.assertIn("Permission denied", str(e.exception))
        self.assertEqual(os.listdir(self.journals), [])          # no empty journal folder left behind
        self.start().finish()                                   # and nothing holds the file

    def test_a_run_still_going_is_not_put_back_by_another(self):
        guard = self.start()
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        reports = testfiles.restore_pending(self.journals, alive=lambda pid, started: True)
        self.assertEqual(reports, [])
        self.assertIn("bAlwaysActive=1", read(self.ini))
        guard.finish()

    def test_a_file_held_by_an_unfinished_run_is_refused(self):
        guard = self.start()
        with self.assertRaises(testfiles.Refused) as e:
            self.start()
        self.assertIn("--restore", str(e.exception))
        guard.finish()
        self.start().finish()                                   # free again

    def test_the_journal_says_what_it_holds(self):
        self.start()
        [journal] = testfiles.pending(self.journals)
        with open(os.path.join(journal, testfiles.JOURNAL), encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["owner"], "mpm test moth")
        self.assertEqual(data["files"][0]["path"], self.ini)


class Merge(unittest.TestCase):
    def lines(self, text):
        return text.encode().splitlines(keepends=True)

    def merge(self, before, test, live):
        out, clashes = testfiles.merge3(self.lines(before), self.lines(test), self.lines(live))
        return (b"".join(out).decode() if out is not None else None), clashes

    def test_only_the_test_changed(self):
        self.assertEqual(self.merge("a\nb\nc\n", "a\nB\nc\n", "a\nB\nc\n"), ("a\nb\nc\n", []))

    def test_both_on_different_lines(self):
        self.assertEqual(self.merge("a\nb\nc\nd\n", "a\nB\nc\nd\n", "a\nB\nc\nD\n"), ("a\nb\nc\nD\n", []))

    def test_next_to_each_other_is_no_clash(self):
        self.assertEqual(self.merge("a\nb\nc\n", "a\nB\nc\n", "a\nB\nC\n"), ("a\nb\nC\n", []))

    def test_a_line_added_by_the_test_goes(self):
        self.assertEqual(self.merge("a\nc\n", "a\nb\nc\n", "x\na\nb\nc\n"), ("x\na\nc\n", []))

    def test_the_same_line(self):
        out, clashes = self.merge("a\nb\nc\n", "a\nB\nc\n", "a\nX\nc\n")
        self.assertIsNone(out)
        self.assertEqual(clashes, [(2, 2)])

    def test_both_adding_at_the_same_place(self):
        # the test took b out; another session put x where it was
        out, clashes = self.merge("a\nb\nc\n", "a\nc\n", "a\nx\nc\n")
        self.assertIsNone(out)
        self.assertEqual(clashes, [(2, 2)])

    def test_a_line_added_next_to_the_tests_is_kept(self):
        self.assertEqual(self.merge("a\nc\n", "a\nb\nc\n", "a\nb\nx\nc\n"), ("a\nx\nc\n", []))

    def test_a_last_line_without_a_newline_is_not_joined_to_the_next(self):
        # the file ended without a newline; the test added c=3, another session added d=4 after it.
        # Taking c=3 out again gave "b=2d=4" (review, 14 Dec)
        self.assertEqual(self.merge("a=1\nb=2", "a=1\nb=2\nc=3\n", "a=1\nb=2\nc=3\nd=4\n"), ("a=1\nb=2\nd=4\n", []))

    def test_it_ends_that_line_the_way_the_file_ends_its_lines(self):
        self.assertEqual(self.merge("a=1\r\nb=2", "a=1\r\nb=2\r\nc=3\r\n", "a=1\r\nb=2\r\nc=3\r\nd=4\r\n"),
                         ("a=1\r\nb=2\r\nd=4\r\n", []))

    def test_a_last_line_without_a_newline_stays_so(self):
        self.assertEqual(self.merge("a\nb", "A\nb", "A\nb"), ("a\nb", []))


class FromRecipe(unittest.TestCase):
    def setUp(self):
        self.mod = tempfile.mkdtemp(prefix="mpm-mod-")
        self.places = {"profile": os.path.join("P", "profiles", "Mod Dev"), "game": "G", "data": os.path.join("G", "Data"),
                       "overwrite": os.path.join("P", "overwrite")}

    def recipe(self, files):
        write(os.path.join(self.mod, "mod.json"), json.dumps({"tests": [], "test_files": files}))

    def test_none(self):
        write(os.path.join(self.mod, "mod.json"), json.dumps({"tests": []}))
        self.assertEqual(testfiles.from_recipe(self.mod, self.places), [])

    def test_places(self):
        self.recipe(["{profile}/Skyrim.ini", "{data}/SKSE/Plugins/MothPriest.ini"])
        self.assertEqual(testfiles.from_recipe(self.mod, self.places),
                         [os.path.normpath(os.path.join("P", "profiles", "Mod Dev", "Skyrim.ini")),
                          os.path.normpath(os.path.join("G", "Data", "SKSE", "Plugins", "MothPriest.ini"))])

    def test_refused(self):
        for files in (["C:/Users/someone/Skyrim.ini"], ["Skyrim.ini"], ["{home}/x.ini"], ["{profile}/../x.ini"],
                      ["{profile}/saves/x.ini"], ["{profile}/MPM_C-Glade.ess"], ["{profile!r}/x.ini"], ["{profile}/{game}.ini"],
                      "{profile}/Skyrim.ini", [3]):
            with self.subTest(files=files):
                self.recipe(files)
                with self.assertRaises(testfiles.Refused):
                    testfiles.from_recipe(self.mod, self.places)

    def test_a_place_that_isnt_known(self):
        self.recipe(["{game}/SkyrimPrefs.ini"])
        with self.assertRaises(testfiles.Refused):
            testfiles.from_recipe(self.mod, dict(self.places, game=""))


class DataUnderMo2(unittest.TestCase):
    """With MO2 the game's Data folder is put together from the overwrite folder, the profile's mods and the
    real Data folder. A {data} file is guarded where the game really reads and writes it."""
    FILE = os.path.join("SKSE", "Plugins", "MothPriest.ini")

    def setUp(self):
        self.mod = tempfile.mkdtemp(prefix="mpm-mod-")
        self.inst = tempfile.mkdtemp(prefix="mpm-mo2-")
        self.game = tempfile.mkdtemp(prefix="mpm-game-")
        # modlist.txt lists the highest priority first; Off is not on in the profile
        write(os.path.join(self.inst, "profiles", "Mod Dev", "modlist.txt"), "# by MO2\n+High\n+Low\n-Off\n")
        self.overwrite = os.path.join(self.inst, "overwrite", self.FILE)
        self.real = os.path.join(self.game, "Data", self.FILE)

    def in_mod(self, name):
        return os.path.join(self.inst, "mods", name, self.FILE)

    def files(self, entry="{data}/SKSE/Plugins/MothPriest.ini"):
        from mpm import mo2sync
        write(os.path.join(self.mod, "mod.json"), json.dumps({"tests": [], "test_files": [entry]}))
        where = testfiles.places(types.SimpleNamespace(game_dir=self.game), mo2sync.Mo2(self.inst))
        return testfiles.from_recipe(self.mod, where)

    def test_the_copy_the_game_sees_is_guarded_not_the_real_data_folder(self):
        for path in (self.real, self.in_mod("Low"), self.in_mod("High"), self.in_mod("Off")):
            write(path, "x")
        # the winning copy, and the overwrite folder: a file the game writes anew lands there
        self.assertEqual(self.files(), [self.in_mod("High"), self.overwrite])

    def test_a_mod_that_is_off_doesnt_count(self):
        write(self.in_mod("Off"), "x")
        write(self.in_mod("Low"), "x")
        self.assertEqual(self.files(), [self.in_mod("Low"), self.overwrite])

    def test_overwrite_wins_over_every_mod(self):
        write(self.in_mod("High"), "x")
        write(self.overwrite, "x")
        self.assertEqual(self.files(), [self.overwrite])

    def test_only_in_the_real_data_folder(self):
        write(self.real, "x")
        self.assertEqual(self.files(), [self.real, self.overwrite])

    def test_a_file_that_is_nowhere_yet_is_guarded_in_overwrite(self):
        self.assertEqual(self.files(), [self.overwrite])        # where the game would make it

    def test_game_data_is_the_same_folder(self):
        write(self.in_mod("Low"), "x")
        self.assertEqual(self.files("{game}/Data/SKSE/Plugins/MothPriest.ini"), [self.in_mod("Low"), self.overwrite])

    def test_the_game_folder_itself_is_real(self):
        self.assertEqual(self.files("{game}/enbseries.ini"), [os.path.join(self.game, "enbseries.ini")])

    def test_saves_are_still_refused(self):
        with self.assertRaises(testfiles.Refused):
            self.files("{data}/Saves/x.ini")


class ExitCode(unittest.TestCase):
    """A test file that wasn't put back shows in the exit code, whatever else ended the run."""

    def guard(self, **report):
        guard = testfiles.Guard(None, "mpm test moth")
        guard.report = testfiles.Report()
        for name, value in report.items():
            setattr(guard.report, name, value)
        return guard

    def test_all_put_back_keeps_the_code(self):
        for code in (0, 2, 3):
            self.assertEqual(testfiles.exit_code(code, self.guard()), code)

    def test_no_guard_yet_keeps_the_code(self):
        self.assertEqual(testfiles.exit_code(2, None), 2)                     # refused before anything was backed up
        self.assertEqual(testfiles.exit_code(3, testfiles.Guard(None, "x")), 3)

    def test_a_file_not_put_back_makes_it_1(self):
        for code in (0, 2, 3):
            self.assertEqual(testfiles.exit_code(code, self.guard(failed=[("Skyrim.ini", "in use")])), 1)
            self.assertEqual(testfiles.exit_code(code, self.guard(clashes=[("Skyrim.ini", "line 2")])), 1)


if __name__ == "__main__":
    unittest.main()
