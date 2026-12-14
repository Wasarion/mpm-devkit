"""mpm/testfiles.py: the files a test changes are backed up when it starts and put back when it ends."""
import contextlib
import io
import json
import os
import sys
import tempfile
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


def dead(pid):
    return False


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

    def test_put_back_when_the_run_is_stopped(self):
        with self.assertRaises(KeyboardInterrupt):
            with contextlib.redirect_stdout(io.StringIO()), testfiles.guarded(self.journals, [self.ini], "mpm test moth"):
                change(self.ini, "fGamma=1.0", "fGamma=2.2")
                raise KeyboardInterrupt
        self.assertEqual(read(self.ini), INI)

    def test_a_change_the_game_made_without_a_seal_is_undone(self):
        guard = self.start()
        change(self.ini, "sLanguage=ENGLISH", "sLanguage=GERMAN")     # the game wrote it; nobody called wrote()
        self.assertTrue(guard.finish().ok)
        self.assertEqual(read(self.ini), INI)

    def test_an_untouched_file_is_left_alone(self):
        report = self.start().finish()
        self.assertEqual(read(self.ini), INI)
        self.assertEqual(report.unchanged, [self.ini])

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

    def test_a_run_that_was_killed_is_put_back_later(self):
        self.start()                                            # and never finished: the process was killed
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        reports = testfiles.restore_pending(self.journals, alive=dead)
        self.assertTrue(reports[0].ok)
        self.assertEqual(read(self.ini), INI)

    def test_a_run_still_going_is_not_put_back_by_another(self):
        guard = self.start()
        change(self.ini, "bAlwaysActive=0", "bAlwaysActive=1")
        reports = testfiles.restore_pending(self.journals, alive=lambda pid: True)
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


if __name__ == "__main__":
    unittest.main()
