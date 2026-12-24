"""mpm game start|stop|status, and mpm test --start-game: the kit starts and quits the game itself.

Nothing real is started or stopped. Three pretend things stand in for the PC:
- the pretend Moth Priest plugin of test_mo2live.py (MO2): a "run" of its SKSE entry only tells the
  pretend PC that the game's process is there now;
- the pretend DevBench of test_ingame.py (the game): its menu list shows the Main Menu until a save
  is loaded, and the console's qqq ends the pretend process;
- PretendPc: which programs count as running (game.is_open), and which process a --kill stops.
The lock is a scratch folder of its own for every test.
"""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, game, ingame, lock, mo2live, mo2sync, papyrus_log  # noqa: E402
from helpers import run_mpm, short_waits_for_a_pretend_game, write  # noqa: E402
from test_ingame import BOOK, FakeDevBench, mo2_instance  # noqa: E402
from test_mo2live import EXECUTABLES, FakePlugin  # noqa: E402
from test_savegame import ess  # noqa: E402

AT_MAIN_MENU = ["Cursor Menu", "Mist Menu", "Fader Menu", "Main Menu"]     # seen in the game, 14 Dec 2026
NOBODY = "http://127.0.0.1:9"       # no DevBench answers here (see Base.nobody_answers)
SAVE = "Save9_test"


def setUpModule():
    short_waits_for_a_pretend_game()


class PretendPc:
    """running: the kinds of program that are open ("game", "ck", "xedit"). killed: the process ids a
    --kill stopped. qqq_works: does the console's qqq end the game's process? starts_in: how many
    looks at the menu list the game needs before its Main Menu shows. loaded: is a save loaded?"""

    def __init__(self):
        self.running, self.killed, self.pid = set(), [], 777
        self.qqq_works, self.starts_in, self.loaded = True, 0, False
        self.reaches_menu = True

    def is_open(self, kind):
        return kind in self.running

    def game_pids(self):
        return [self.pid] if "game" in self.running else []

    def kill(self, pid):
        self.killed.append(pid)
        self.running.discard("game")
        return True

    # what the pretend DevBench answers
    def menu(self, body):
        if body.get("action") != "list":
            return 200, {"queued": True}
        if self.loaded:
            return 200, {"openMenus": ["HUD Menu"], "messageBoxOpen": False}
        if self.starts_in > 0 or not self.reaches_menu:
            self.starts_in -= 1
            return 504, {"error": "the game's main thread didn't take the task"}      # still starting
        return 200, {"openMenus": AT_MAIN_MENU, "blockedBy": [{"name": "Main Menu"}], "messageBoxOpen": False}

    def console(self, body):
        if body.get("command") == "qqq" and self.qqq_works:
            self.running.discard("game")
            self.loaded = False
        return 200, {"queued": True, "completed": True, "lines": []}

    def load(self, body):
        if body.get("action") == "load":
            self.loaded = True
        return 200, {"queued": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.pc = PretendPc()
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.fake.answers.update(menu=self.pc.menu, console=self.pc.console, game=self.pc.load)
        self.fake.answers["inspect"] = lambda body: (200, {"playerLoaded": self.pc.loaded})
        self.lock_dir = tempfile.mkdtemp(prefix="mpm-game-lock-")
        self.ledger = lock.Ledger(self.lock_dir)
        self.cfg = config.Config(devbench=self.fake.url, lock_dir=self.lock_dir,
                                 builds=tempfile.mkdtemp(prefix="mpm-builds-"))
        self.mo2 = None
        self.held_when_asked = []

    def plugin(self, **kw):
        """MO2 open with its Moth Priest plugin. A run of its SKSE entry "starts" the pretend game."""
        def on_run(title, args):
            self.held_when_asked.append(self.holder())
            self.pc.running.add("game")
        kw.setdefault("on_run", on_run)
        self.mo2 = FakePlugin(**kw)
        self.addCleanup(self.mo2.close)
        self.cfg.mo2 = self.mo2.mo2_exe
        return self.mo2

    def holder(self):
        return self.ledger.status()["holder"]

    def nobody_answers(self):
        """DevBench doesn't answer for the rest of this test. Windows takes 2 s to say that nobody
        is at an address, so one look gets only 0.2 s here (in the kit: game.LOOK_SECONDS, 10 s)."""
        self.cfg.devbench = NOBODY
        patcher = mock.patch.object(game, "LOOK_SECONDS", 0.2)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv, patches=()):
        return run_mpm(list(argv), self.cfg,
                       mock.patch.object(game, "is_open", self.pc.is_open),
                       mock.patch.object(game, "game_pids", self.pc.game_pids),
                       mock.patch.object(game, "kill", self.pc.kill), *patches)

    def asked_to_run(self):
        return [arguments for tool, arguments in self.mo2.asked if tool == "run_executable"]

    def console_commands(self):
        return [body.get("command") for name, body in self.fake.calls if name == "console"]


class Start(Base):
    def test_takes_the_lock_asks_mo2_and_waits_for_the_main_menu(self):
        self.plugin()
        self.pc.starts_in = 2           # the main menu shows at the third look
        code, text = self.run_cli("game", "start", "--owner", "tester")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.asked_to_run(), [{"executable": "SKSE"}])     # MO2's own arguments, none of ours
        held = self.holder()
        self.assertEqual((held["owner"], held["runs"]), ("tester", "game"))
        self.assertEqual(held["pid"], lock.session_process())       # follows the session, as `mpm lock take`
        self.assertEqual(self.held_when_asked[0]["owner"], "tester")        # taken before MO2 was asked
        self.assertIn("main menu", text)
        self.assertIn("game stop", text)

    def test_the_main_menu_counts_only_once_the_games_data_is_loaded(self):
        # the game opens its Main Menu early, behind the logo, while its data still loads
        self.plugin()
        looks = []

        def menu(body):
            looks.append(self.fake.health.get("lastLifecycle"))
            if len(looks) == 3:
                self.fake.health = {"frame": 120, "lastLifecycle": "dataLoaded"}    # from the next look on
            return self.pc.menu(body)
        self.fake.health = {"frame": 3, "lastLifecycle": "inputLoaded"}
        self.fake.answers["menu"] = menu
        code, text = self.run_cli("game", "start", "--owner", "tester")
        self.assertEqual(code, 0, text)
        self.assertEqual(looks, ["inputLoaded"] * 3 + ["dataLoaded"])

    def test_at_main_menu(self):
        loaded = {"frame": 9301, "lastLifecycle": "dataLoaded"}
        self.assertTrue(game.at_main_menu(loaded, AT_MAIN_MENU))
        self.assertTrue(game.at_main_menu({"ok": True}, AT_MAIN_MENU))      # a DevBench that doesn't say
        self.assertFalse(game.at_main_menu({"frame": 3, "lastLifecycle": "inputLoaded"}, AT_MAIN_MENU))
        self.assertFalse(game.at_main_menu(loaded, AT_MAIN_MENU + ["Loading Menu"]))
        self.assertFalse(game.at_main_menu(loaded, ["HUD Menu"]))
        self.assertFalse(game.at_main_menu(loaded, None))
        self.assertFalse(game.at_main_menu(None, None))

    def test_loads_no_save_and_sends_the_game_nothing_that_acts(self):
        self.plugin()
        code, text = self.run_cli("game", "start", "--owner", "tester")
        self.assertEqual(code, 0, text)
        self.assertEqual(set(self.fake.tools_called()), {"menu"})
        self.assertEqual({body.get("action") for _, body in self.fake.calls}, {"list"})
        self.assertNotIn("switch_profile", self.mo2.calls)

    def test_the_setting_names_another_entry_of_mo2s_list(self):
        self.plugin(executables=EXECUTABLES + [
            {"title": "Skyrim Special Edition", "binary": "X:/Steam/Skyrim Special Edition/SkyrimSE.exe",
             "arguments": "", "working_dir": ""}])
        self.cfg.game_executable = "Skyrim Special Edition"
        code, text = self.run_cli("game", "start", "--owner", "tester")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.asked_to_run(), [{"executable": "Skyrim Special Edition"}])

    def test_the_setting_defaults_to_skse(self):
        self.assertEqual(config.Config().game_executable, "SKSE")
        self.assertEqual(config.load(os.path.join(tempfile.mkdtemp(), "none.json"), env={}).game_executable, "SKSE")
        path = os.path.join(tempfile.mkdtemp(), "mpm.local.json")
        write(path, json.dumps({"game_executable": "Skyrim Special Edition"}))
        self.assertEqual(config.load(path, env={}).game_executable, "Skyrim Special Edition")

    def refused(self, *argv, why):
        code, text = self.run_cli("game", "start", "--owner", "tester", *argv)
        self.assertEqual(code, 2, text)
        self.assertIn("Refused", text)
        self.assertIn(why, text)
        if self.mo2:
            self.assertEqual(self.asked_to_run(), [])
        self.assertIsNone(self.holder())
        return text

    def test_refused_when_mo2_is_closed(self):
        self.cfg.mo2 = os.path.join(tempfile.mkdtemp(), "ModOrganizer.exe")
        self.refused(why="MO2 isn't running with its Moth Priest plugin")

    def test_refused_on_another_profile_which_is_never_switched(self):
        self.plugin(profile="Step Guide 3.0")
        text = self.refused(why="Step Guide 3.0")
        self.assertIn("Mod Dev", text)
        self.assertEqual(self.mo2.calls, ["get_status"])

    def test_refused_when_mo2_has_another_instance_open_than_the_kits(self):
        self.plugin(instance_dir="C:/Elsewhere/ModOrganizer/Another Game")
        self.refused(why="Another Game")

    def test_refused_when_moth_priest_is_look_only(self):
        self.plugin(read_only=True)
        self.refused(why="look-only")

    def test_refused_while_the_game_the_ck_or_xedit_runs(self):
        self.plugin()
        for kind, word in (("game", "game is already running"), ("ck", "Creation Kit"), ("xedit", "xEdit")):
            with self.subTest(kind):
                self.pc.running = {kind}
                self.refused(why=word)
        self.pc.running = set()

    def test_refused_for_a_title_that_is_not_in_mo2s_list(self):
        self.plugin()
        self.cfg.game_executable = "SKSE64"
        text = self.refused(why="SKSE64")
        self.assertIn("game_executable", text)
        self.assertIn("xEdit", text)            # the titles MO2 does have

    def test_refused_for_an_entry_that_is_not_the_game(self):
        self.plugin()
        self.cfg.game_executable = "xEdit"
        self.refused(why="SSEEdit.exe")

    def test_refused_while_another_session_has_the_lock(self):
        self.plugin()
        self.ledger.take("dusk-wing session", "ck", pid=os.getpid())
        code, text = self.run_cli("game", "start", "--owner", "tester")
        self.assertEqual(code, 2, text)
        self.assertIn("Refused: dusk-wing session has it for the Creation Kit", text)
        self.assertEqual(self.asked_to_run(), [])
        self.assertEqual(self.holder()["owner"], "dusk-wing session")

    def test_mo2_saying_no_releases_the_lock(self):
        self.plugin(run_error="Refused: the user said no")
        code, text = self.run_cli("game", "start", "--owner", "tester")
        self.assertEqual(code, 2, text)
        self.assertIn("the user said no", text)
        self.assertIsNone(self.holder())

    def test_mo2_not_answering_in_time_fails_plainly_and_releases_the_lock(self):
        self.plugin(run_takes=0.6, on_run=lambda title, args: None)
        with mock.patch.object(mo2live, "RUN_ANSWER_SECONDS", 0.2), mock.patch.object(mo2live, "SAY_WAITING_AFTER", 0.05):
            code, text = self.run_cli("game", "start", "--owner", "tester")
        self.assertEqual(code, 1, text)
        self.assertIn("MO2 may be asking you to allow it", text)
        self.assertIn("didn't answer", text)
        self.assertIn("answer No", text)
        self.assertIsNone(self.holder())

    def test_no_game_process_showing_up_releases_the_lock(self):
        self.plugin(on_run=lambda title, args: None)        # MO2 says it started it; no process appears
        code, text = self.run_cli("game", "start", "--owner", "tester")
        self.assertEqual(code, 1, text)
        self.assertIn("no game process", text)
        self.assertIn("MO2 says", text)
        self.assertIsNone(self.holder())

    def test_a_game_that_runs_but_never_reaches_the_main_menu_keeps_the_lock(self):
        self.plugin()
        self.pc.reaches_menu = False
        with mock.patch.object(game, "START_SECONDS", 0.3):
            code, text = self.run_cli("game", "start", "--owner", "tester")
        self.assertEqual(code, 1, text)
        self.assertIn("didn't reach the main menu", text)
        self.assertEqual(self.holder()["owner"], "tester")      # a game is running: the lock stays
        self.assertIn("game stop", text)

    def test_a_game_that_closes_again_while_starting_releases_the_lock(self):
        self.plugin()
        self.pc.reaches_menu = False
        looks = []

        def is_open(kind):
            looks.append(kind)
            return kind == "game" and "game" in self.pc.running and looks.count("game") < 4
        code, text = self.run_cli("game", "start", "--owner", "tester",
                                  patches=[mock.patch.object(game, "is_open", is_open)])
        self.assertEqual(code, 1, text)
        self.assertIn("closed again", text)
        self.assertIsNone(self.holder())

    def test_a_lock_this_owner_took_by_hand_is_kept_when_the_start_fails(self):
        self.plugin(run_error="Refused: not now")
        self.ledger.take("tester", "game", pid=lock.session_process())
        code, text = self.run_cli("game", "start", "--owner", "tester")
        self.assertEqual(code, 2, text)
        self.assertEqual(self.holder()["owner"], "tester")

    def test_the_default_owner_is_the_same_for_every_command_of_one_session(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MPM_LOCK_OWNER", None)
            with mock.patch.object(lock, "session_process", return_value=4321):
                self.assertEqual(game.default_owner(), "mpm game (session 4321)")
            with mock.patch.object(lock, "session_process", return_value=None):
                self.assertEqual(game.default_owner(), "mpm game")
            os.environ["MPM_LOCK_OWNER"] = "dusk-wing session"
            self.assertEqual(game.default_owner(), "dusk-wing session")


class Stop(Base):
    def setUp(self):
        super().setUp()
        self.pc.running = {"game"}
        self.ledger.take("tester", "game", pid=lock.session_process())

    def test_quits_with_qqq_waits_for_the_process_and_releases_the_lock(self):
        code, text = self.run_cli("game", "stop", "--owner", "tester")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.console_commands(), ["qqq"])
        self.assertEqual(self.pc.running, set())
        self.assertIsNone(self.holder())
        self.assertEqual(self.pc.killed, [])
        self.assertIn("released", text)

    def test_it_never_saves(self):
        self.pc.loaded = True
        code, text = self.run_cli("game", "stop", "--owner", "tester")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.fake.tools_called(), ["console"])     # one call: no save, no menu, no key
        self.assertEqual(self.console_commands(), ["qqq"])
        self.assertIn("nothing is saved", text)

    def test_when_the_game_is_not_running_it_only_releases_the_lock(self):
        self.pc.running = set()
        code, text = self.run_cli("game", "stop", "--owner", "tester")
        self.assertEqual(code, 0, text)
        self.assertIn("isn't running", text)
        self.assertEqual(self.fake.calls, [])
        self.assertIsNone(self.holder())

    def test_a_game_another_session_holds_the_lock_for_is_not_quit(self):
        code, text = self.run_cli("game", "stop", "--owner", "someone else")
        self.assertEqual(code, 2, text)
        self.assertIn("Refused", text)
        self.assertIn("tester", text)
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.pc.running, {"game"})
        self.assertEqual(self.holder()["owner"], "tester")

    def test_a_game_nobody_holds_the_lock_for_is_quit(self):
        self.ledger.release("tester")
        code, text = self.run_cli("game", "stop", "--owner", "someone else")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.console_commands(), ["qqq"])
        self.assertIsNone(self.holder())

    def test_devbench_not_answering_is_said_and_the_lock_stays_held(self):
        self.nobody_answers()
        code, text = self.run_cli("game", "stop", "--owner", "tester")
        self.assertEqual(code, 1, text)
        self.assertIn("DevBench doesn't answer", text)
        self.assertIn("--kill", text)
        self.assertEqual(self.holder()["owner"], "tester")
        self.assertEqual(self.pc.killed, [])                # no process is stopped without --kill
        self.assertEqual(self.pc.running, {"game"})

    def test_a_process_that_stays_is_said_and_the_lock_stays_held(self):
        self.pc.qqq_works = False
        code, text = self.run_cli("game", "stop", "--owner", "tester")
        self.assertEqual(code, 1, text)
        self.assertIn("still running", text)
        self.assertEqual(self.holder()["owner"], "tester")
        self.assertEqual(self.pc.killed, [])

    def test_kill_stops_only_the_games_own_process_and_only_when_asked(self):
        self.pc.qqq_works = False
        code, text = self.run_cli("game", "stop", "--owner", "tester", "--kill")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.console_commands(), ["qqq"])  # asked nicely first
        self.assertEqual(self.pc.killed, [777])             # game_pids(): SkyrimSE.exe's, nothing else
        self.assertIsNone(self.holder())

    def test_kill_when_windows_cant_say_which_process_it_is(self):
        self.pc.qqq_works = False
        with mock.patch.object(self.pc, "game_pids", side_effect=OSError("tasklist failed")):
            code, text = self.run_cli("game", "stop", "--owner", "tester", "--kill")
        self.assertEqual(code, 1, text)
        self.assertIn("tasklist failed", text)
        self.assertIn("The lock stays held", text)

    def test_kill_when_devbench_does_not_answer(self):
        self.nobody_answers()
        code, text = self.run_cli("game", "stop", "--owner", "tester", "--kill")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.pc.killed, [777])
        self.assertIsNone(self.holder())

    def test_a_lock_for_another_program_is_left_as_it_is(self):
        # the session's lock is for the Creation Kit now, which is open: "game stop" isn't its end
        self.ledger.release("tester")
        self.ledger.take("tester", "ck", pid=lock.session_process())
        for running in ({"ck"}, {"ck", "game"}):
            with self.subTest(running):
                self.pc.running = set(running)
                code, text = self.run_cli("game", "stop", "--owner", "tester")
                self.assertEqual(code, 0, text)
                self.assertEqual(self.holder()["runs"], "ck")
                self.assertIn("for the Creation Kit", text)

    def test_the_games_own_process_is_skyrimse_exe(self):
        self.assertEqual(game.GAME_EXE, "SkyrimSE.exe")
        self.assertEqual(game.QUIT, "qqq")


class Status(Base):
    def status(self):
        code, text = self.run_cli("game", "status")
        self.assertEqual(code, 0, text)
        self.assertLessEqual(len(text.strip().splitlines()), 2, text)
        return text

    def test_not_running_and_the_lock_free(self):
        text = self.status()
        self.assertIn("isn't running", text)
        self.assertIn("Lock: free", text)
        self.assertEqual(self.fake.calls, [])

    def test_at_the_main_menu_with_the_lock_held(self):
        self.pc.running = {"game"}
        self.ledger.take("tester", "game", pid=os.getpid())
        text = self.status()
        self.assertIn("main menu", text)
        self.assertIn("tester has it for the game", text)

    def test_in_a_save(self):
        self.pc.running = {"game"}
        self.pc.loaded = True
        self.assertIn("a save is loaded", self.status())

    def test_running_but_devbench_does_not_answer(self):
        self.pc.running = {"game"}
        self.nobody_answers()
        self.assertIn("DevBench doesn't answer", self.status())

    def test_it_only_reads(self):
        self.plugin()
        self.pc.running = {"game"}
        self.pc.loaded = True
        self.status()
        self.assertEqual(self.mo2.calls, [])
        self.assertEqual({(name, body.get("action") or body.get("kind")) for name, body in self.fake.calls},
                         {("menu", "list"), ("inspect", "state")})
        self.assertIsNone(self.holder())


class TestStartGame(Base):
    """py mpm.py test <mod> --start-game: start -> the tests -> stop, when the game isn't running."""

    def setUp(self):
        super().setUp()
        self.plugin()
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        self.mod = os.path.join(self.repo, "main-quest")
        os.makedirs(os.path.join(self.mod, "mod"))
        self.instance = mo2_instance()
        profile = os.path.join(self.instance.instance_dir, "profiles", "Mod Dev")
        write(os.path.join(profile, "settings.ini"), "[General]\nLocalSaves=true\n")
        write(os.path.join(profile, "saves", SAVE + ".ess"), ess(["Skyrim.esm"]))
        self.log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")
        write(self.log, "")
        self.cfg.mods_repo = self.repo
        self.cfg.screenshots = tempfile.mkdtemp(prefix="mpm-shots-")
        self.recipe([BOOK])

    def recipe(self, tests, save=SAVE):
        data = {"tests": tests}
        if save:
            data["test_save"] = save
        write(os.path.join(self.mod, "mod.json"), json.dumps(data))

    def run_tests(self, *argv, owner=("--owner", "tester")):
        return self.run_cli("test", "main-quest", "--no-doctor", *argv, *owner, patches=[
            mock.patch.object(mo2sync, "instance_mo2", return_value=self.instance),
            mock.patch.object(papyrus_log, "log_path", return_value=self.log)])

    def loads(self):
        return [b["name"] for n, b in self.fake.calls if n == "game" and b.get("action") == "load"]

    def test_starts_the_game_runs_the_tests_and_quits_it(self):
        code, text = self.run_tests("--start-game")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.asked_to_run(), [{"executable": "SKSE"}])
        self.assertEqual(self.loads(), [SAVE])                      # the test loaded its own save
        self.assertEqual(self.console_commands()[-1], "qqq")        # and the game was quit, last of all
        self.assertEqual(self.pc.running, set())
        self.assertIsNone(self.holder())
        self.assertEqual(self.held_when_asked[0]["owner"], "tester")
        self.assertEqual(text.strip().splitlines()[-1], "1 passed, 0 failed.")      # still the last line

    def test_the_lock_is_held_for_the_whole_run(self):
        during = []
        book = self.fake.answers["menu"]

        def menu(body):
            if body.get("action") == "readBook":
                during.append(self.holder())
            return book(body)
        self.fake.answers["menu"] = menu
        code, text = self.run_tests("--start-game")
        self.assertEqual(code, 0, text)
        self.assertEqual([h and h["owner"] for h in during], ["tester"])

    def test_failing_tests_keep_their_exit_code_and_the_game_is_still_quit(self):
        self.recipe([dict(BOOK, steps=[{"tool": "inspect", "args": {"kind": "state"},
                                        "expect": {"playerLoaded": False}}])])
        code, text = self.run_tests("--start-game")
        self.assertEqual(code, 1, text)
        self.assertIn("0 passed, 1 failed", text.strip().splitlines()[-1])
        self.assertEqual(self.console_commands()[-1], "qqq")
        self.assertEqual(self.pc.running, set())
        self.assertIsNone(self.holder())

    def test_a_refused_run_still_quits_the_game_it_started(self):
        # the tests' own readiness check refuses (MO2's ini names another profile) after the game started
        self.instance = mo2_instance(profile="Step Guide 3.0")
        code, text = self.run_tests("--start-game")
        self.assertEqual(code, 2, text)
        self.assertIn("Refused", text.strip().splitlines()[-1])
        self.assertEqual(self.console_commands(), ["qqq"])
        self.assertEqual(self.pc.running, set())
        self.assertIsNone(self.holder())

    def test_a_busy_game_keeps_exit_code_3_and_is_still_quit(self):
        from mpm import gate
        with mock.patch.object(gate.Gate, "before", side_effect=gate.Busy("a menu is open: Journal Menu")):
            code, text = self.run_tests("--start-game")
        self.assertEqual(code, 3, text)
        self.assertEqual(self.console_commands(), ["qqq"])
        self.assertIsNone(self.holder())

    def test_a_start_that_is_refused_runs_no_test(self):
        self.pc.running = {"ck"}
        code, text = self.run_tests("--start-game")
        self.assertEqual(code, 2, text)
        self.assertIn("Creation Kit", text)
        self.assertEqual(self.asked_to_run(), [])
        self.assertEqual(self.fake.calls, [])

    def test_a_test_without_a_save_is_refused_before_the_game_starts(self):
        self.recipe([BOOK], save=None)
        code, text = self.run_tests("--start-game")
        self.assertEqual(code, 2, text)
        self.assertIn("loads no save", text)
        self.assertEqual(self.asked_to_run(), [])
        self.assertEqual(self.pc.running, set())

    def test_a_game_that_runs_already_is_used_and_left_running(self):
        self.pc.running = {"game"}
        self.pc.loaded = True
        code, text = self.run_tests("--start-game")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.asked_to_run(), [])
        self.assertNotIn("qqq", self.console_commands())
        self.assertEqual(self.pc.running, {"game"})
        self.assertEqual(text.count("already running"), 1)
        self.assertIsNone(self.holder())                    # as today: mpm test itself takes no lock

    # --- a game that crashes or freezes in the middle of the run ----------------------------------------
    def trouble(self, *commands, how="crash", then=lambda: None, args=(), **more):
        """The game crashes (or freezes) at each of these console commands. Returns the run's exit code and text.
        then: what else happens at that moment."""
        asked, state = ingame.DevBench._ask, {"frozen": False, "frame": 100}

        def ask(db, method, path, body=None):
            if "game" not in self.pc.running:
                raise ConnectionRefusedError("nobody there")
            if path == "/api/health":
                state["frame"] += 0 if state["frozen"] else 1
                return 200, {"frame": state["frame"], "lastLifecycle": "dataLoaded"}
            if state["frozen"] and path != "/api/tool/menu":
                return 504, {"error": "the game's main thread didn't take the task"}
            if body and body.get("command") in left:
                left.remove(body["command"])
                self.pc.loaded = False
                if how == "crash":
                    self.pc.running.discard("game")
                    then()
                    raise ConnectionResetError("gone")
                state["frozen"] = True
                then()
                return 504, {"error": "the game's main thread didn't take the task"}
            return asked(db, method, path, body)
        left, kill = list(commands), self.pc.kill

        def killed(pid):
            state["frozen"] = False
            return kill(pid)
        self.pc.kill = killed
        from mpm import gate
        with mock.patch.object(ingame.DevBench, "_ask", ask), mock.patch.multiple(gate, WAIT=0.2, POLL=0.02), \
                mock.patch.object(ingame, "FROZEN_LOOK", 0.01), mock.patch.object(ingame, "LOOK_AGAIN", 0.1):
            return self.run_tests(*args, *([] if "game" in self.pc.running else ["--start-game"]), **more)

    def tests_at(self, *commands):
        self.recipe([{"name": f"test {c}", "steps": [{"tool": "console", "args": {"command": c}}]} for c in commands])

    def test_a_crash_starts_the_game_again_and_the_run_goes_on(self):
        self.tests_at("a", "crash1", "b", "c")
        code, text = self.trouble("crash1")
        self.assertEqual(code, 1, text)
        self.assertEqual(len(self.asked_to_run()), 2)
        self.assertIn("3 passed, 1 failed", text)
        self.assertIn("starting it again (1 of at most 2", text)
        self.assertNotIn("weren't run", text)
        self.assertEqual(self.pc.running, set())
        self.assertIsNone(self.holder())
        self.assertEqual([h and h["owner"] for h in self.held_when_asked], ["tester", "tester"])

    def test_a_frozen_game_is_stopped_and_started_again(self):
        self.tests_at("freeze1", "b")
        code, text = self.trouble("freeze1", how="freeze")
        self.assertEqual(self.pc.killed, [777], text)
        self.assertEqual(len(self.asked_to_run()), 2)
        self.assertIn("1 passed, 1 failed", text)

    def test_twice_at_most_and_then_the_way_to_run_the_rest_is_given(self):
        self.tests_at("crash1", "crash2", "crash3", "d", "e")
        code, text = self.trouble("crash1", "crash2", "crash3")
        self.assertEqual(code, 1, text)
        self.assertEqual(len(self.asked_to_run()), 3)
        self.assertIn("0 passed, 5 failed", text.strip().splitlines()[-1])
        self.assertIn("2 test(s) weren't run", text)
        self.assertIn('py mpm.py test main-quest --start-game --owner "tester" --test "test d" --test "test e"', text)
        self.assertIsNone(self.holder())

    # --- a fresh game in a long run (24 Dec: 79 GB of memory after some 150 loaded saves, and the game stopped) ---
    def test_a_long_run_gets_a_fresh_game_now_and_then(self):
        self.tests_at("a", "b", "c", "d", "e")
        with mock.patch.object(game.ForTests, "FRESH_AFTER", 2):
            code, text = self.run_tests("--start-game")
        self.assertEqual(code, 0, text)
        self.assertEqual(len(self.asked_to_run()), 3, text)         # before a, c and e
        self.assertEqual([c for c in self.console_commands() if c in ("a", "b", "c", "d", "e", "qqq")],
                         ["a", "b", "qqq", "c", "d", "qqq", "e", "qqq"])
        self.assertIn("5 passed, 0 failed", text)
        self.assertNotIn("crashed", text)
        self.assertEqual([h and h["owner"] for h in self.held_when_asked], ["tester"] * 3)     # the lock all along
        self.assertIsNone(self.holder())

    def test_no_fresh_game_after_the_last_test(self):
        self.tests_at("a", "b")
        with mock.patch.object(game.ForTests, "FRESH_AFTER", 2):
            code, text = self.run_tests("--start-game")
        self.assertEqual((code, len(self.asked_to_run())), (0, 1), text)

    def test_a_game_started_by_hand_is_never_exchanged_for_a_fresh_one(self):
        self.pc.running, self.pc.loaded = {"game"}, True
        self.tests_at("a", "b", "c")
        with mock.patch.object(game.ForTests, "FRESH_AFTER", 1):
            code, text = self.run_tests("--start-game")
        self.assertEqual(code, 0, text)
        self.assertEqual((self.asked_to_run(), self.pc.running), ([], {"game"}))
        self.assertNotIn("qqq", self.console_commands())

    def test_a_fresh_game_is_no_crash_and_a_crash_starts_the_count_again(self):
        self.tests_at("a", "crash1", "b", "c", "d")
        with mock.patch.object(game.ForTests, "FRESH_AFTER", 3):
            code, text = self.trouble("crash1")
        self.assertIn("4 passed, 1 failed", text)
        self.assertEqual(len(self.asked_to_run()), 2, text)         # only the one after the crash: 3 tests since
        self.assertIn("(1 of at most 2", text)

    def test_no_fresh_game_when_one_could_not_start_and_the_old_one_goes_on(self):
        self.tests_at("a", "b", "c")
        asked = ingame.DevBench._ask

        def ask(db, method, path, body=None):
            if body and body.get("command") == "a":
                self.pc.running.add("ck")           # opened by hand in the middle of the run
            return asked(db, method, path, body)
        with mock.patch.object(game.ForTests, "FRESH_AFTER", 1), mock.patch.object(ingame.DevBench, "_ask", ask):
            code, text = self.run_tests("--start-game")
        self.assertEqual((code, len(self.asked_to_run())), (0, 1), text)
        self.assertEqual(self.console_commands().count("qqq"), 1)       # only at the end
        self.assertIn("the tests go on in this one: the Creation Kit is running", text)
        self.assertIn("3 passed, 0 failed", text)

    def test_no_fresh_game_when_the_lock_went_to_another_session(self):
        self.tests_at("a", "b")
        asked = ingame.DevBench._ask

        def ask(db, method, path, body=None):
            if body and body.get("command") == "a":
                ledger = lock.Ledger(lock.folder(self.cfg))
                ledger.release("tester")
                ledger.take("somebody else", "game", pid=os.getpid())
            return asked(db, method, path, body)
        with mock.patch.object(game.ForTests, "FRESH_AFTER", 1), mock.patch.object(ingame.DevBench, "_ask", ask):
            code, text = self.run_tests("--start-game")
        self.assertEqual(len(self.asked_to_run()), 1, text)
        self.assertIn("the lock isn't this run's any more", text)
        self.assertIn("2 passed, 0 failed", text)

    def test_a_fresh_game_that_gets_stuck_is_stopped_and_no_test_runs_in_it(self):
        self.tests_at("a", "b")
        waited, waits = game._wait_for_main_menu, []

        def wait(*args):
            waits.append(1)
            if len(waits) == 2:
                raise game.Failed("the game didn't reach the main menu within 180 s")
            return waited(*args)
        with mock.patch.object(game.ForTests, "FRESH_AFTER", 1), mock.patch.object(game, "_wait_for_main_menu", wait):
            code, text = self.run_tests("--start-game")
        self.assertEqual((code, len(self.asked_to_run())), (0, 3), text)
        self.assertIn("The fresh game didn't come: starting it again (1 of at most 2", text)
        self.assertNotIn("crashed", text)
        self.assertIn("2 passed, 0 failed", text)
        self.assertIsNone(self.holder())

    def test_a_fresh_game_that_does_not_come_is_tried_again_as_after_a_crash(self):
        self.tests_at("a", "b")
        runs = []

        def on_run(title, args):
            runs.append(title)
            if len(runs) != 2:
                self.pc.running.add("game")
        self.plugin(on_run=on_run)
        with mock.patch.object(game.ForTests, "FRESH_AFTER", 1):
            code, text = self.run_tests("--start-game")
        self.assertEqual((code, len(runs)), (0, 3), text)
        self.assertIn("2 passed, 0 failed", text)
        self.assertIsNone(self.holder())

    def test_a_game_started_by_hand_is_never_started_again(self):
        self.pc.running, self.pc.loaded = {"game"}, True
        self.tests_at("crash1", "b")
        code, text = self.trouble("crash1")
        self.assertEqual(code, 1, text)
        self.assertEqual(self.asked_to_run(), [])
        self.assertIn("1 test(s) weren't run", text)
        self.assertIn('--test "test b"', text)

    def test_a_frozen_game_started_by_hand_is_left_and_the_way_out_said(self):
        self.pc.running, self.pc.loaded = {"game"}, True
        self.tests_at("freeze1", "b")
        code, text = self.trouble("freeze1", how="freeze")
        self.assertEqual(self.pc.killed, [])
        self.assertIn("py mpm.py game stop --kill", text)
        self.assertIn("1 test(s) weren't run", text)

    def test_a_game_that_wont_start_again_ends_the_run_and_frees_the_lock(self):
        self.tests_at("crash1", "b")
        runs = []

        def on_run(title, args):
            runs.append(title)
            if len(runs) == 1:
                self.pc.running.add("game")
        self.plugin(on_run=on_run)
        code, text = self.trouble("crash1")
        self.assertEqual(code, 1, text)
        self.assertIn("couldn't be started again", text)
        self.assertIn("1 test(s) weren't run", text)
        self.assertIsNone(self.holder())

    def test_a_game_frozen_when_the_run_ends_is_still_quit(self):
        self.tests_at("freeze1")
        code, text = self.trouble("freeze1", how="freeze")
        self.assertEqual(self.pc.killed, [777], text)
        self.assertEqual(self.pc.running, set())
        self.assertIsNone(self.holder())

    def session_that_ends(self):
        """The shell that started this run ends in the middle: the session's own program can't be found any more."""
        state = {"pid": os.getppid()}
        patcher = mock.patch.object(lock, "session_process", side_effect=lambda *a: state["pid"])
        patcher.start()
        self.addCleanup(patcher.stop)
        return lambda: state.update(pid=None)

    def test_one_owner_name_for_the_whole_run(self):
        for how in ("crash", "freeze"):
            with self.subTest(how), mock.patch.dict(os.environ):
                os.environ.pop("MPM_LOCK_OWNER", None)
                self.tests_at("trouble1", "b")
                code, text = self.trouble("trouble1", how=how, then=self.session_that_ends(), owner=())
                self.assertIn("1 passed, 1 failed", text)
                self.assertNotIn("couldn't be started again", text)
                self.assertNotIn("wasn't quit", text)
                self.assertEqual(self.pc.running, set())
                self.assertIsNone(self.holder())

    def test_a_game_opened_by_hand_after_the_runs_own_crashed_is_left_alone(self):
        def by_hand():
            self.pc.pid = 888
            self.pc.running.add("game")
        for tests in (("crash1", "b"), ("crash1",)):        # with a test left to go on for, and without
            with self.subTest(tests):
                self.pc.running, self.pc.pid, self.pc.loaded = set(), 777, False
                self.tests_at(*tests)
                code, text = self.trouble("crash1", then=by_hand)
                self.assertEqual(code, 1, text)
                self.assertEqual((self.pc.running, self.pc.killed), ({"game"}, []), text)
                self.assertNotIn("qqq", self.console_commands())
                self.assertIn("didn't start", text)
                self.assertIsNone(self.holder())

    def test_a_crash_just_before_the_first_test_starts_the_game_again_too(self):
        self.tests_at("a", "b")
        stay, crashes = ingame._stay_active, [1]

        def first_time(db):
            if crashes:
                crashes.pop()
                self.pc.running.discard("game")
                self.pc.loaded = False
                db.gone = "the game stopped answering"
                return None
            return stay(db)
        with mock.patch.object(ingame, "_stay_active", first_time):
            code, text = self.trouble()
        self.assertEqual(code, 0, text)
        self.assertEqual(len(self.asked_to_run()), 2)

    def test_the_command_for_the_rest_can_be_run_as_it_is(self):
        # a test without a save of its own can't go with --start-game; and the mod is named as it was given
        self.pc.running, self.pc.loaded = {"game"}, True
        self.recipe([dict(BOOK, name="one", steps=[{"tool": "console", "args": {"command": "crash1"}}]),
                     dict(BOOK, name="two", save=SAVE), dict(BOOK, name="three")], save="")
        code, text = self.trouble("crash1")
        self.assertIn("2 test(s) weren't run", text)
        self.assertIn('py mpm.py test main-quest --start-game --owner "tester" --test "two"\n', text)
        self.assertIn('py mpm.py test main-quest --owner "tester" --test "three"\n', text)

    def test_the_command_names_the_mod_as_it_was_given(self):
        from mpm.commands import test as command
        self.assertEqual(command.commands_for("D:/my mods/main-quest", [{"name": "a", "save": "S"}], ""),
                         ['py mpm.py test "D:/my mods/main-quest" --start-game --test "a"'])

    # --- the lock, for a game that runs already ------------------------------------------------------------
    def test_our_own_name_held_by_another_session_says_so(self):
        self.ledger.take("tester", "game", pid=os.getppid())
        with mock.patch.object(lock, "session_process", return_value=os.getpid()):
            code, text = self.run_tests()
        self.assertEqual(code, 2, text)
        self.assertIn("the same name as yours", text)
        self.assertNotIn("If that is you: --owner", text)

    def busy_since(self, minutes=5):
        """The holder, last active this long ago."""
        with open(self.ledger.path, encoding="utf-8") as f:
            data = json.load(f)
        data["holder"]["active"] -= minutes * 60
        write(self.ledger.path, json.dumps(data))
        return data["holder"]["active"]

    def test_another_sessions_game_isnt_used(self):
        self.ledger.take("H3", "game", pid=os.getppid())
        for argv in (["test", "main-quest"], ["live", "-"], ["test-save", "main-quest", "MPM_X", "--apply"]):
            with self.subTest(argv):
                write(os.path.join(self.mod, "mod.json"), json.dumps(
                    {"test_save": SAVE, "tests": [BOOK], "test_saves": {"MPM_X": {"from": SAVE, "note": "n", "steps": []}}}))
                with mock.patch.object(sys, "stdin", io.StringIO("con('tgm')")):
                    code, text = self.run_cli(*argv, "--owner", "tester", patches=[
                        mock.patch.object(mo2sync, "instance_mo2", return_value=self.instance)])
                self.assertEqual(code, 2, text)
                self.assertIn("H3 has it for the game", text)
                self.assertIn('--owner "H3"', text)
        self.assertEqual(self.fake.calls, [])

    def test_our_own_lock_is_marked_active(self):
        for owner, pid in (("tester", None), ("mpm ck", None), ("mpm game (session 1)", 1)):
            with self.subTest(owner), mock.patch.object(lock, "session_process", return_value=None), \
                    mock.patch.object(lock, "process_started", side_effect=lambda pid: None):
                self.ledger.take(owner, "game", pid=pid)
                before = self.busy_since()
                code, text = self.run_tests()
                self.assertEqual(code, 0, text)
                self.assertGreater(self.holder()["active"], before)
                self.assertEqual(self.holder()["owner"], owner)
                self.ledger.release(owner)

    def test_a_default_name_of_a_session_that_still_runs_is_another_sessions(self):
        self.ledger.take("mpm game (session 1)", "game", pid=os.getppid())
        code, text = self.run_tests(owner=())
        self.assertEqual(code, 2, text)
        self.assertIn("mpm game (session 1)", text)

    def test_the_owner_defaults_as_for_game_start(self):
        with mock.patch.dict(os.environ, {"MPM_LOCK_OWNER": "dusk-wing session"}):
            code, text = self.run_tests("--start-game", owner=())
        self.assertEqual(code, 0, text)
        self.assertEqual(self.held_when_asked[0]["owner"], "dusk-wing session")
        self.assertIsNone(self.holder())

    def test_without_the_flag_nothing_is_started_or_quit(self):
        code, text = self.run_tests()       # as today: the tests run in whatever answers at DevBench's address
        self.assertEqual(code, 0, text)
        self.assertEqual(self.mo2.calls, ["get_status"])    # as today: only which profile MO2 has open
        self.assertNotIn("qqq", self.console_commands())
        self.assertEqual(self.pc.running, set())
        self.assertIsNone(self.holder())

    def test_list_starts_nothing(self):
        code, text = self.run_tests("--list", "--start-game")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.mo2.asked, [])
        self.assertEqual(self.pc.running, set())


if __name__ == "__main__":
    unittest.main()
