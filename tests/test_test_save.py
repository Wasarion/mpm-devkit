"""Test saves (plan t44, C1): a test may start from its own save, and `mpm test-save` makes the saves a
mod's mod.json lists, once each, in new slots only, through DevBench. Against a pretend DevBench whose
"game save" writes a file into a pretend Mod Dev saves folder."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, ingame, mo2sync, papyrus_log, ready  # noqa: E402
from helpers import run_mpm, short_waits_for_a_pretend_game, write  # noqa: E402
from test_ingame import BOOK, FakeDevBench, mo2_instance  # noqa: E402
from test_savegame import ess  # noqa: E402


def setUpModule():
    short_waits_for_a_pretend_game()

BASE = "Save9_test"
GLADE = "MPM_C-Glade"
GLADE_RECIPE = {"from": BASE, "note": "stage 39 done, by the Ancestor Glade, noon",
                "steps": [{"tool": "console", "args": {"command": "setstage MPM_MQ_Quest 39", "capture": True}},
                          {"tool": "console", "args": {"command": "player.moveto MPM_MQ_GladeMarker", "capture": True}}]}


class Saves(unittest.TestCase):
    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        self.mod = os.path.join(self.repo, "main-quest")
        os.makedirs(os.path.join(self.mod, "mod"))
        self.mo2 = mo2_instance()
        self.profile = os.path.join(self.mo2.instance_dir, "profiles", "Mod Dev")
        write(os.path.join(self.profile, "settings.ini"), "[General]\nLocalSaves=true\n")
        self.saves = os.path.join(self.profile, "saves")
        write(os.path.join(self.saves, BASE + ".ess"), ess(["Skyrim.esm"]))
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")
        self.log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")
        write(self.log, "")
        self.saved = []
        self.write_save = True
        self.fake.answers["console"] = lambda body: (200, {"completed": True, "lines": []})
        self.fake.answers["menu"] = lambda body: (200, {"messageBoxOpen": False, "openMenus": ["HUD Menu"]})
        self.fake.answers["game"] = self.game

    def game(self, body):
        if body.get("action") == "save":
            self.saved.append(body.get("name"))
            if self.write_save:
                write(os.path.join(self.saves, body["name"] + ".ess"), ess(["Skyrim.esm"]))
        return 200, {"queued": True}

    def recipe(self, tests=None, saves=None, **more):
        data = {"test_save": BASE, "tests": tests or [BOOK], **more}
        if saves is not None:
            data["test_saves"] = saves
        write(os.path.join(self.mod, "mod.json"), json.dumps(data))

    def run_cli(self, command, *argv):
        cfg = config.Config(builds=self.builds, devbench=self.fake.url, mods_repo=self.repo,
                            screenshots=tempfile.mkdtemp(prefix="mpm-shots-"))
        with mock.patch.object(ingame, "SAVE_WRITE_WAIT", 1.0):
            return run_mpm([command, *argv], cfg,
                           mock.patch.object(mo2sync, "instance_mo2", return_value=self.mo2),
                           mock.patch.object(papyrus_log, "log_path", return_value=self.log))

    def loads(self):
        return [b["name"] for n, b in self.fake.calls if n == "game" and b.get("action") == "load"]

    # --- a test's own save ----------------------------------------------------------------------------
    def test_a_test_may_start_from_its_own_save(self):
        own = dict(BOOK, name="at the glade", save=GLADE)
        self.recipe(tests=[BOOK, own])
        code, text = self.run_cli("test", "main-quest")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.loads(), [BASE, GLADE])

    def test_a_tests_save_must_be_a_name(self):
        self.recipe(tests=[dict(BOOK, save=7)])
        code, text = self.run_cli("test", "main-quest", "--list")
        self.assertEqual(code, 2, text)
        self.assertIn("\"save\"", text)

    # --- listing --------------------------------------------------------------------------------------
    def test_list_shows_each_save_and_whether_it_is_made(self):
        self.recipe(saves={GLADE: GLADE_RECIPE, "MPM_C-Road": dict(GLADE_RECIPE, note="Luna following")})
        write(os.path.join(self.saves, "MPM_C-Road.ess"), ess(["Skyrim.esm"]))
        code, text = self.run_cli("test-save", "main-quest", "--list")
        self.assertEqual(code, 0, text)
        self.assertIn(GLADE, text)
        self.assertIn("not made yet", text)
        self.assertIn("MPM_C-Road", text)
        self.assertIn("made", text)
        self.assertEqual(self.fake.calls, [])        # the game needn't run

    # --- making one -------------------------------------------------------------------------------------
    def test_without_apply_it_only_shows_what_it_would_do(self):
        self.recipe(saves={GLADE: GLADE_RECIPE})
        code, text = self.run_cli("test-save", "main-quest", GLADE)
        self.assertEqual(code, 0, text)
        self.assertIn("setstage MPM_MQ_Quest 39", text)
        self.assertIn("--apply", text)
        self.assertEqual(self.fake.calls, [])
        self.assertFalse(os.path.exists(os.path.join(self.saves, GLADE + ".ess")))

    def test_apply_loads_runs_the_steps_and_saves_once_in_a_new_slot(self):
        self.recipe(saves={GLADE: GLADE_RECIPE})
        code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.loads(), [BASE])
        consoles = [b["command"] for n, b in self.fake.calls if n == "console"]
        self.assertIn("setstage MPM_MQ_Quest 39", consoles)
        self.assertEqual(self.saved, [GLADE])
        names = self.fake.tools_called()
        self.assertLess(max(i for i, n in enumerate(names) if n == "console"),
                        max(i for i, n in enumerate(names) if n == "game"))     # saved after the steps
        self.assertTrue(os.path.isfile(os.path.join(self.saves, GLADE + ".ess")))

    def test_the_game_keeps_running_in_the_background_while_it_is_made(self):
        self.recipe(saves={GLADE: GLADE_RECIPE})
        made = self.game
        self.fake.answers["game"] = lambda body: (200, {"alwaysActive": False}) \
            if body.get("action") == "getAlwaysActive" else made(body)
        code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
        self.assertEqual(code, 0, text)
        actions = [(b.get("action"), b.get("enabled")) for n, b in self.fake.calls if n == "game"]
        on, save, off = (actions.index(("setAlwaysActive", True)), actions.index(("save", None)),
                         actions.index(("setAlwaysActive", False)))
        self.assertLess(on, save)
        self.assertLess(save, off)

    def test_the_mods_test_files_are_put_back_after_making_a_save(self):
        ini = os.path.join(self.profile, "Skyrim.ini")
        with open(ini, "rb") as f:
            before = f.read()

        def console(body):
            write(ini, "[General]\nbAlwaysActive=1\n")
            return 200, {"completed": True, "lines": []}
        self.fake.answers["console"] = console
        self.recipe(saves={GLADE: GLADE_RECIPE}, test_files=["{profile}/Skyrim.ini"])
        code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.saved, [GLADE])
        with open(ini, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertIn("Put back 1 file(s)", text)

    def test_a_file_not_put_back_shows_in_the_exit_code_of_a_busy_run(self):
        from mpm import gate, testfiles
        ini = os.path.join(self.profile, "Skyrim.ini")
        self.recipe(saves={GLADE: GLADE_RECIPE}, test_files=["{profile}/Skyrim.ini"])

        def make_save(*args):
            write(ini, "[General]\nbAlwaysActive=1\n")
            raise gate.Busy("the game is loading")
        with mock.patch.object(ingame, "make_save", side_effect=make_save):
            code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
            self.assertEqual(code, 3, text)             # all put back: the code says the game was busy
            with mock.patch.object(testfiles, "_put", side_effect=PermissionError("the file is in use")):
                code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
        self.assertEqual(code, 1, text)                 # a file not put back outranks it
        self.assertIn("NOT put back", text)

    def test_an_existing_save_is_never_overwritten(self):
        self.recipe(saves={GLADE: GLADE_RECIPE})
        write(os.path.join(self.saves, GLADE + ".ess"), b"the old one")
        code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
        self.assertEqual(code, 2, text)
        self.assertIn("already", text)
        self.assertEqual(self.fake.calls, [])
        with open(os.path.join(self.saves, GLADE + ".ess"), "rb") as f:
            self.assertEqual(f.read(), b"the old one")

    def test_only_saves_the_mod_lists(self):
        self.recipe(saves={GLADE: GLADE_RECIPE})
        code, text = self.run_cli("test-save", "main-quest", "MPM_Other", "--apply")
        self.assertEqual(code, 2, text)
        self.assertIn(GLADE, text)                   # says which it has
        self.assertEqual(self.saved, [])

    def test_names_start_with_mpm_so_they_never_meet_the_games_own_slots(self):
        for bad in ("Save12", "Quicksave", "autosave1", "MPM C-Glade", "MPM_", "MPM_../x"):
            with self.subTest(name=bad):
                self.recipe(saves={bad: GLADE_RECIPE})
                code, text = self.run_cli("test-save", "main-quest", "--list")
                self.assertEqual(code, 2, text)
                self.assertIn("MPM_", text)

    def test_steps_that_would_save_are_refused(self):
        sneaky = dict(GLADE_RECIPE, steps=[{"tool": "console", "args": {"command": "save Other"}}])
        self.recipe(saves={GLADE: sneaky})
        code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
        self.assertEqual(code, 2, text)
        self.assertEqual(self.saved, [])

    def test_a_failing_step_saves_nothing(self):
        self.recipe(saves={GLADE: dict(GLADE_RECIPE, steps=[{"stage": "MPM_MQ_Quest", "done": 39, "wait": 0}])})
        self.fake.answers["papyrus"] = lambda body: (200, {"called": True, "returned": False})
        code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
        self.assertEqual(code, 1, text)
        self.assertEqual(self.saved, [])
        self.assertIn("not saved", text)

    def test_a_conversation_that_keeps_opening_loads_and_saves_nothing(self):
        # 9 Dec: a load on top of an open conversation broke every force-greet until the game restarted
        self.recipe(saves={GLADE: GLADE_RECIPE})
        self.fake.answers["menu"] = lambda body: (200, {"messageBoxOpen": False,
                                                        "openMenus": ["HUD Menu", "Dialogue Menu"]})
        with mock.patch.object(ingame, "LOAD_CLOSE_WAIT", 0.2):
            code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
        self.assertEqual(code, 1, text)
        self.assertIn("a conversation keeps opening", text)
        self.assertEqual(self.loads(), [])
        self.assertEqual(self.saved, [])

    def test_a_save_that_never_appears_is_said(self):
        self.recipe(saves={GLADE: GLADE_RECIPE})
        self.write_save = False
        code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
        self.assertEqual(code, 1, text)
        self.assertIn("didn't appear", text)

    def test_only_in_mod_dev(self):
        self.mo2 = mo2_instance(profile="Step Guide 3.0")
        self.recipe(saves={GLADE: GLADE_RECIPE})
        code, text = self.run_cli("test-save", "main-quest", GLADE, "--apply")
        self.assertEqual(code, 2, text)
        self.assertEqual(self.saved, [])

    def test_mpm_test_still_never_saves(self):
        self.recipe(tests=[dict(BOOK, steps=[{"tool": "game", "args": {"action": "save", "name": GLADE}}])])
        code, text = self.run_cli("test", "main-quest", "--list")
        self.assertEqual(code, 2, text)

    # --- ready ------------------------------------------------------------------------------------------
    def test_ready_checks_each_tests_save_and_says_how_to_make_a_listed_one(self):
        self.recipe(tests=[BOOK, dict(BOOK, name="glade", save=GLADE)], saves={GLADE: GLADE_RECIPE})
        found = ready.test_saves(self.repo, self.mo2, tempfile.mkdtemp(prefix="mpm-game-"))
        text = " ".join(c.text for c in found)
        self.assertIn(GLADE, text)
        self.assertIn("mpm.py test-save main-quest " + GLADE + " --apply", text)


if __name__ == "__main__":
    unittest.main()
