"""mpm test when nobody is watching (a run of days, a session on its own): one thing that goes wrong in the
game must cost one test, not the run, and must be said for what it is.

- a game that is busy (a message box, a menu) fails the test it blocks, and the next test that loads its own
  save goes on; the failure says what the box asks and which answers it has;
- a test save counts as loaded only when the game has really loaded it (DevBench's /api/events);
- one "busy just now" (504) is asked again until the step's own time is up;
- a step that sets the clock back isn't the player dying;
- an answer cut off in the middle (a crash) is the game stopping, like no answer at all;
- a second "listen" hears only what is said after it."""
import contextlib
import io
import json
import os
import socketserver
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, gate, ingame, mo2sync  # noqa: E402
from helpers import run_mpm, serve, short_waits_for_a_pretend_game  # noqa: E402
from test_gate import FakeGame  # noqa: E402
from test_ingame import mo2_instance  # noqa: E402

QUEST = "MPM_MQ_Quest"
ACTS = {"tool": "console", "args": {"command": "setstage MPM_MQ_Quest 10"}}
LOOKS = {"tool": "inspect", "args": {"kind": "state"}}
BUSY = (504, {"code": 504, "error": "main-thread task did not start within 5000ms"})


def setUpModule():
    short_waits_for_a_pretend_game()


class Game(FakeGame):
    """FakeGame, with DevBench's list of events, a load that can go wrong, a clock and a player who can die."""

    def __init__(self):
        super().__init__()
        self.events = [("menu", {"name": "Fader Menu", "opening": True})]   # (topic, data); None: no such list
        self.loads = "at once"      # "at once", "never" (the game ignores it), "slowly" (see tick)
        self.at_load = None         # called when a load is asked for
        self.box = {"bodyText": "Do you want to read it?", "buttons": ["Read it", "Leave it"]}
        self.busy = {}              # tool, function, kind or action -> how many times it answers 504 first
        self.days, self.player_dead = 7.43, False
        self.on_console = {}        # the start of a command -> what the game does then
        self.papyrus = {}           # a function -> what it returns

    def happens(self, topic, **data):
        self.events.append((topic, data))

    def events_since(self, number):
        if self.events is None:
            return super().events_since(number)
        listed = [{"seq": n, "topic": t, "data": d, "frame": 1} for n, (t, d) in enumerate(self.events, 1)]
        return 200, {"events": [e for e in listed if e["seq"] > number], "headSeq": len(self.events)}

    def answer(self, name, body):
        action = body.get("action")
        for what in (name, action, body.get("function"), body.get("kind")):
            if self.busy.get(what):
                self.busy[what] -= 1
                return BUSY
        if name == "game" and action == "load":
            if self.at_load:
                self.at_load()
            if self.loads == "at once" and self.events is not None:
                self.happens("lifecycle", event="preLoadGame")
                self.happens("lifecycle", event="postLoadGame")
            return 200, {"queued": True}
        if name == "menu" and action == "describe":
            return 200, {"messageBoxOpen": True, **self.box}
        if name == "inspect" and body.get("kind") == "scene":
            return 200, {"daysPassed": self.days, "gameHour": 10.0}
        if name == "papyrus" and body.get("function") == "IsDead":
            return 200, {"called": True, "returned": self.player_dead}
        if name == "papyrus" and body.get("function") in self.papyrus:
            return 200, {"called": True, "returned": self.papyrus[body["function"]]}
        if name == "console":
            for start, what in self.on_console.items():
                if body["command"].startswith(start):
                    what()
        return super().answer(name, body)

    def open_box(self):
        self.message_box, self.blocked_by = True, ["MessageBoxMenu"]
        self.open_menus = ["HUD Menu", "MessageBoxMenu"]

    def close_box(self):
        self.message_box, self.blocked_by, self.open_menus = False, [], ["HUD Menu"]


class Base(unittest.TestCase):
    def setUp(self):
        self.game = Game()
        self.addCleanup(self.game.server.server_close)
        self.addCleanup(self.game.server.shutdown)
        self.said = []
        self.db = ingame.DevBench(self.game.url, timeout=5,
                                  gate=gate.Gate(wait=0.3, poll=0.05, gap=0.02, say=self.said.append))
        self.out = tempfile.mkdtemp()
        for name, value in (("LOOK_AGAIN", 0.6), ("WAIT_POLL", 0.05), ("CLOCK_SETTLE", 0.0), ("FROZEN_LOOK", 0.2)):
            patcher = mock.patch.object(ingame, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_test(self, *steps, save="", **more):
        """(did it pass, what was printed)."""
        test = {"name": "a test", "steps": list(steps), **more}
        if save:
            test["save"] = save
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            ok = ingame.run_test(self.db, test, self.out, self.out)
        return ok, printed.getvalue()


class ABusyGame(Base):
    def test_a_message_box_fails_the_test_and_says_what_it_asks(self):
        self.game.open_box()
        ok, text = self.run_test(ACTS)
        self.assertFalse(ok)
        self.assertIn("FAILED: the game was busy", text)
        self.assertIn("Do you want to read it?", text)
        self.assertIn("0 = Read it, 1 = Leave it", text)
        self.assertIn("accept", text)
        self.assertEqual(self.game.sent("console"), [])

    def test_the_next_test_goes_on_when_it_loads_its_own_save(self):
        self.game.open_box()
        self.game.at_load = self.game.close_box
        self.assertFalse(self.run_test(ACTS)[0])
        ok, text = self.run_test(ACTS, save="MPM_X")
        self.assertTrue(ok, text)

    def test_the_next_test_without_a_save_is_not_run(self):
        self.game.open_box()
        self.run_test(ACTS)
        ok, text = self.run_test(LOOKS)
        self.assertFalse(ok)
        self.assertIn("not run: the game was left busy", text)
        self.assertIn("no save of its own", text)

    def test_the_main_menu_says_to_load_a_save(self):
        self.game.blocked_by, self.game.open_menus = ["Main Menu"], ["Main Menu"]
        self.assertIn("load a save", self.run_test(ACTS)[1])

    def test_frames_standing_still_name_the_way_out_and_nothing_more_is_tried(self):
        self.game.stop_clock()
        text = self.run_test(ACTS)[1]
        self.assertIn("py mpm.py game stop --kill", text)
        self.assertIn("frozen", self.db.gone)
        self.assertIn("not run", self.run_test(ACTS, save="MPM_X")[1])

    def test_a_busy_menu_is_no_frozen_game(self):
        self.game.blocked_by, self.game.open_menus = ["Journal Menu"], ["HUD Menu", "Journal Menu"]
        self.game.stuck = {"Journal Menu"}
        self.assertIn("Wait until the game is free", self.run_test(ACTS)[1])
        self.assertEqual(self.db.gone, "")

    def test_a_test_save_is_still_not_made_and_says_busy(self):
        self.game.open_box()
        self.game.loads = "at once"
        recipe = {"from": "MPM_X", "note": "", "steps": [ACTS]}
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(gate.Busy):
            ingame.make_save(self.db, "MPM_Y", recipe, self.out, self.out, self.out)


class AFrozenGame(Base):
    """Its frames stand still, and DevBench still answers. Whatever step finds it, the run knows from then on."""
    LISTEN = {"listen": True}

    def freeze_at(self, command):
        self.game.on_console = {command: self.game.stop_clock}

    def frozen(self, *steps, **more):
        ok, text = self.run_test(*steps, **more)
        self.assertFalse(ok, text)
        self.assertIn("frozen", self.db.gone, text)
        self.assertIn("not run", self.run_test(ACTS, save="MPM_X")[1])

    def test_seen_from_a_where_step(self):
        self.freeze_at("setstage")
        self.game.busy = {"GetSitState": 10 ** 6}
        self.frozen(ACTS, {"where": "0x1B140", "sitting": True, "wait": 0})

    def test_seen_from_a_snapshot_step(self):
        self.freeze_at("setstage")
        self.game.busy = {"console": 0, "GetFormID": 10 ** 6, "inventory": 10 ** 6}
        self.frozen(ACTS, {"snapshot": "now", "quests": {QUEST: [10]}})

    def test_seen_from_an_alias(self):
        self.freeze_at("sqv")
        self.frozen({"activate": "{sword}"}, forms={"sword": {"alias": "Sword", "quest": QUEST}})

    def test_seen_from_an_expectation_that_failed(self):
        self.freeze_at("setstage")
        self.frozen(ACTS, dict(LOOKS, expect={"playerLoaded": False}))

    def test_nothing_heard_in_a_frozen_game_is_no_pass(self):
        self.freeze_at("setstage")
        self.frozen(self.LISTEN, ACTS, {"heard": "She's gone", "said": False})

    def test_nothing_heard_in_a_game_that_goes_on_is_one(self):
        ok, text = self.run_test(self.LISTEN, ACTS, {"heard": "She's gone", "said": False})
        self.assertTrue(ok, text)

    def test_a_failure_in_a_game_that_goes_on_is_only_that(self):
        self.assertFalse(self.run_test(dict(LOOKS, expect={"playerLoaded": False}))[0])
        self.assertEqual(self.db.gone, "")


class ExitCodes(Base):
    """mpm test: exit 3 ("nothing was tested, run it again") may never hide a test that passed or failed."""
    SETS = {"tool": "console", "args": {"command": "boxed"}}
    FAILS = dict(LOOKS, expect={"playerLoaded": False})

    def run_command(self, *tests):
        repo = tempfile.mkdtemp()
        os.makedirs(os.path.join(repo, "moth", "mod"))
        with open(os.path.join(repo, "moth", "mod.json"), "w", encoding="utf-8") as f:
            json.dump({"tests": [{"name": f"test {n}", "steps": steps} for n, steps in enumerate(tests, 1)]}, f)
        cfg = config.Config(mods_repo=repo, devbench=self.game.url, builds=tempfile.mkdtemp(),
                            screenshots=tempfile.mkdtemp())
        with mock.patch.multiple(gate, WAIT=0.2, POLL=0.02):
            return run_mpm(["test", "moth", "--no-doctor"], cfg,
                           mock.patch.object(mo2sync, "instance_mo2", return_value=mo2_instance()))

    def test_only_busy_is_3(self):
        self.game.open_box()
        code, text = self.run_command([ACTS], [LOOKS])
        self.assertEqual(code, 3, text)

    def test_a_failure_before_it_is_1(self):
        self.game.open_box()
        code, text = self.run_command([self.FAILS], [ACTS])
        self.assertEqual(code, 1, text)
        self.assertIn("0 passed, 2 failed", text)

    def test_a_pass_before_it_is_1(self):
        self.game.open_box()
        code, text = self.run_command([LOOKS], [ACTS])
        self.assertEqual(code, 1, text)
        self.assertIn("1 passed, 1 failed", text)

    def test_the_tests_a_busy_game_kept_from_running_are_named(self):
        self.game.open_box()
        code, text = self.run_command([self.FAILS], [ACTS], [LOOKS])
        self.assertIn("1 test(s) weren't run", text)
        self.assertIn('py mpm.py test moth --test "test 3"', text)


class Loading(Base):
    def load(self):
        return ingame.load_save(self.db, "MPM_X")

    def commands(self):
        return [b["command"] for n, b in self.game.calls if n == "console"]

    def test_a_load_faster_than_the_first_look_is_taken_for_what_it_is(self):
        self.assertIn("loaded the test save MPM_X", self.load())

    def test_a_load_the_game_ignores_never_counts(self):
        self.game.loads = "never"
        with self.assertRaises(ingame.Failed) as failed:
            self.load()
        self.assertIn("never began", str(failed.exception))
        self.assertEqual(self.commands(), [])

    def test_the_old_games_world_never_counts_as_the_new_one(self):
        # the load has begun, but the old game still stands there with its player for a moment
        self.game.loads = "slowly"
        self.game.at_load = lambda: self.game.happens("lifecycle", event="preLoadGame")
        with self.assertRaises(ingame.Failed) as failed:
            self.load()
        self.assertIn("didn't load within", str(failed.exception))

    def test_health_that_says_nothing_for_a_moment_is_no_sign(self):
        self.game.loads = "never"
        said = iter(["postLoadGame", None])
        with mock.patch.object(ingame._Load, "_lifecycle", lambda load: next(said, "postLoadGame")), \
                self.assertRaises(ingame.Failed) as failed:
            self.load()
        self.assertIn("never began", str(failed.exception))
        with mock.patch.object(ingame._Load, "_lifecycle", lambda load, said=iter([None]): next(said, "postLoadGame")), \
                self.assertRaises(ingame.Failed):
            self.load()

    def test_the_loading_screen_is_a_sign_too(self):
        self.game.loads = "slowly"

        def loads():
            self.game.happens("menu", name="Loading Menu", opening=True)
            self.game.happens("menu", name="Loading Menu", opening=False)
        self.game.at_load = loads
        self.assertIn("loaded", self.load())

    def test_a_devbench_without_the_list_of_events_goes_by_what_it_can(self):
        self.game.events = None
        self.assertIn("loaded", self.load())            # as before: nothing says it didn't work

    def test_from_the_main_menu(self):
        self.game.events = None
        self.game.open_menus = ["Main Menu"]
        self.game.at_load = lambda: setattr(self.game, "open_menus", ["HUD Menu"])
        self.assertIn("loaded", self.load())

    def test_busy_just_now_is_asked_again(self):
        for what in ("list", "state", "load"):
            with self.subTest(what):
                self.game.busy = {what: 2 if what != "load" else 1}
                if what == "load":          # the task can still be taken after the 504
                    self.game.happens("lifecycle", event="nothing")
                    threading.Timer(0.05, lambda: self.game.happens("lifecycle", event="postLoadGame")).start()
                self.assertIn("loaded", self.load())

    def test_a_box_left_open_before_the_load_isnt_the_loads_question(self):
        self.game.open_box()
        self.game.loads = "slowly"

        def later():
            self.game.close_box()
            self.game.happens("lifecycle", event="postLoadGame")
        self.game.at_load = lambda: threading.Timer(0.15, later).start()
        self.assertIn("loaded", self.load())

    def test_a_box_that_keeps_the_load_from_beginning_is_named(self):
        self.game.open_box()
        self.game.loads = "never"
        with self.assertRaises(ingame.Failed) as failed:
            self.load()
        self.assertIn("Do you want to read it?", str(failed.exception))

    def test_a_frozen_game_is_given_up_not_tried_again(self):
        self.game.loads = "never"
        self.game.stop_clock()
        with self.assertRaises(ingame.Gone):
            self.load()
        self.assertIn("frozen", self.db.gone)

    def test_the_games_own_autosaves_are_off_after_each_load(self):
        self.load()
        self.assertEqual(self.commands(), ["epc", 'setini "bDisableAutoSave:SaveGame" 1',
                                           'setini "bAllowScriptedAutosave:SaveGame" 0'])


class AskedAgain(Base):
    def test_a_stage(self):
        self.game.papyrus = {"GetStageDone": True}
        self.game.busy = {"GetStageDone": 2}
        ok, text = self.run_test({"stage": QUEST, "done": 10, "wait": 1})
        self.assertTrue(ok, text)

    def test_a_stage_that_must_not_be_done_gets_its_one_look(self):
        self.game.papyrus = {"GetStageDone": False}
        self.game.busy = {"GetStageDone": 2}
        ok, text = self.run_test({"stage": QUEST, "done": 10, "is": False})
        self.assertTrue(ok, text)

    def test_a_scene(self):
        self.game.papyrus = {"IsPlaying": True, "IsActionComplete": True}
        self.game.busy = {"IsActionComplete": 2}
        ok, text = self.run_test({"scene": "MPM_MQ_DuskScene", "plays": True, "actions": [1]})
        self.assertTrue(ok, text)

    def test_where(self):
        self.game.papyrus = {"GetSitState": 3}
        self.game.busy = {"GetSitState": 2}
        ok, text = self.run_test({"where": "0x1B140", "sitting": True, "wait": 0})
        self.assertTrue(ok, text)

    def test_a_step_that_only_reads(self):
        self.game.busy = {"state": 2}
        ok, text = self.run_test(dict(LOOKS, expect={"playerLoaded": True}))
        self.assertTrue(ok, text)

    def test_the_forms_right_after_a_load(self):
        self.game.papyrus = {"GetFormFromFile": {"formId": "0x5000804"}}
        self.game.busy = {"GetFormFromFile": 2}
        ok, text = self.run_test(LOOKS, forms={"spawner": ["Moth.esp", "0x804"]})
        self.assertTrue(ok, text)

    def test_the_topics_of_a_conversation_and_the_clock(self):
        self.game.papyrus = {"GetInt": 0}
        for step, what in (({"topic": "Any moths?", "offered": False}, "GetInt"), ({"time": "10:00"}, "scene")):
            with self.subTest(step):
                self.game.open_menus = ["HUD Menu", "Dialogue Menu"] if "topic" in step else ["HUD Menu"]
                self.game.busy = {what: 2}
                self.assertNotIn("504", self.run_test(step)[1])

    def test_not_a_step_with_a_time_limit_of_its_own(self):
        self.game.busy = {"wait": 1}
        self.assertFalse(self.run_test({"tool": "wait", "args": {"until": "menu", "name": "X", "timeoutMs": 60000}})[0])
        self.assertEqual(len(self.game.sent("wait")), 1)

    def test_a_step_that_acts_is_never_sent_twice(self):
        self.game.busy = {"console": 1}
        self.assertFalse(self.run_test(ACTS)[0])
        self.assertEqual(len([1 for n, _ in self.game.calls if n == "console"]), 1)

    def test_not_for_ever(self):
        self.game.busy = {"GetStageDone": 10 ** 6}
        ok, text = self.run_test({"stage": QUEST, "done": 10, "wait": 0.1})
        self.assertFalse(ok)
        self.assertIn("504", text)


class TheClock(Base):
    def test_a_step_that_sets_it_back_isnt_a_death(self):
        for step in ({"tool": "console", "args": {"command": "set GameHour to 10"}},
                     {"tool": "console", "args": {"command": "tgm; set gamedayspassed to 3"}},
                     {"tool": "game", "args": {"action": "advanceTime", "hours": -5}}):
            with self.subTest(step):
                self.game.days = 7.43
                self.game.on_console = {step["args"].get("command", "-"): lambda: setattr(self.game, "days", 7.1)}
                if step["tool"] == "game":
                    self.game.at_load = None
                    answer = self.game.answer

                    def back(name, body, answer=answer):
                        if body.get("action") == "advanceTime":
                            self.game.days = 7.1
                        return answer(name, body)
                    self.game.answer = back
                ok, text = self.run_test(step, LOOKS)
                self.assertTrue(ok, text)

    def test_a_script_that_sets_the_clocks_global_isnt_a_death(self):
        answer = self.game.answer

        def back(name, body):
            if body.get("function") == "SetValue":
                self.game.days = 7.1
            return answer(name, body)
        self.game.answer = back
        ok, text = self.run_test({"tool": "papyrus", "args": {"action": "call", "script": "GlobalVariable",
                                  "function": "SetValue", "self": {"form": "0x38"}, "args": [10.0]}}, LOOKS)
        self.assertTrue(ok, text)

    def test_the_watch_goes_on_after_it(self):
        self.game.on_console = {"set gamehour": lambda: setattr(self.game, "days", 7.1),
                                "setstage": lambda: setattr(self.game, "days", 6.9)}
        ok, text = self.run_test({"tool": "console", "args": {"command": "set gamehour to 10"}}, ACTS)
        self.assertFalse(ok)
        self.assertIn("older autosave", text)

    def test_a_death_in_that_step_is_still_a_death(self):
        self.game.on_console = {"set gamehour": lambda: setattr(self.game, "player_dead", True)}
        ok, text = self.run_test({"tool": "console", "args": {"command": "set gamehour to 10"}}, LOOKS)
        self.assertFalse(ok)
        self.assertIn("the player died", text)

    def test_other_commands_leave_the_watch_alone(self):
        self.game.on_console = {"set timescale": lambda: setattr(self.game, "days", 7.1)}
        ok, text = self.run_test({"tool": "console", "args": {"command": "set timescale to 20"}}, LOOKS)
        self.assertFalse(ok)
        self.assertIn("older autosave", text)


class CutOff(unittest.TestCase):
    """The game crashes while DevBench is answering: half an answer comes."""

    def test_half_an_answer_is_no_answer(self):
        for head, body in (("Content-Length: 500\r\n", b'{"playerLoaded": tr'), ("", b'{"playerLoaded": tr')):
            with self.subTest(head):
                class Half(socketserver.StreamRequestHandler):
                    def handle(self):
                        length = 0
                        while (line := self.rfile.readline().strip()):
                            if line.lower().startswith(b"content-length:"):
                                length = int(line.split(b":")[1])
                        self.rfile.read(length)
                        self.wfile.write(f"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n{head}\r\n".encode()
                                         + body)
                server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Half)
                serve(server)
                self.addCleanup(server.server_close)
                self.addCleanup(server.shutdown)
                db = ingame.DevBench(f"http://127.0.0.1:{server.server_address[1]}", timeout=5)
                with self.assertRaises(ConnectionError):
                    db._ask("GET", "/api/health")
                db.answered = True
                with self.assertRaises(ingame.Gone):
                    db.tool("inspect", {"kind": "state"})


class Listening(unittest.TestCase):
    def test_a_second_listen_hears_only_what_comes_after_it(self):
        with mock.patch.object(ingame.Listener, "_run"):
            listener = ingame.Listener("http://127.0.0.1:9")
        listener.lines = [(1.0, "Jodanya: The book will wait.")]
        self.assertEqual(listener.heard(), ["Jodanya: The book will wait."])
        listener.again()
        self.assertEqual(listener.heard(), [])
        listener.lines.append((9.0, "Jodanya: Go."))
        self.assertEqual(listener.heard(), ["Jodanya: Go."])
        out = tempfile.mkdtemp()
        listener.stop(out)
        with open(os.path.join(out, "heard.txt"), encoding="utf-8") as f:
            self.assertIn("The book will wait", f.read())       # the file keeps it all

    def test_two_listen_steps_in_a_test(self):
        db = mock.Mock(gone="", busy="", did=0, switched=set(), off=set(), url="http://127.0.0.1:9")
        db.tool.return_value = {"daysPassed": 1.0, "returned": False}
        made = []

        class Pretend(ingame.Listener):
            def __init__(self, url):
                with mock.patch.object(ingame.Listener, "_run"):
                    super().__init__(url)
                self.lines = [(0.5, "Jodanya: The book will wait.")]
                made.append(self)
        test = {"name": "t", "steps": [{"listen": True}, {"heard": "book will wait", "wait": 0}, {"listen": True},
                                       {"heard": "book will wait", "said": False}]}
        with mock.patch.object(ingame, "Listener", Pretend), contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertTrue(ingame.run_test(db, test, tempfile.mkdtemp(), ""), printed.getvalue())
        self.assertEqual(len(made), 1)


if __name__ == "__main__":
    unittest.main()
