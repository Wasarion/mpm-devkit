"""The safety gate before calls that act on the game (mpm/gate.py), with a pretend DevBench."""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, gate, ingame, mo2sync, papyrus_log  # noqa: E402
from helpers import run_mpm, serve  # noqa: E402
from test_dialogue_ingame import PROMPT, FakeGame as FakeJonna  # noqa: E402
from test_greetings import GREETING, SOLVIG, FakeGreeter  # noqa: E402
from test_ingame import FakeDevBench  # noqa: E402

FAST = dict(wait=3.0, poll=0.05, gap=0.05)


class FakeGame:
    """A pretend DevBench whose game can be loading, paused, in a menu or in a kill move, and can die.
    Its frame counter follows a clock: FPS frames for each second of self.clock, counted from self.frame.
    The clock is the PC's own until a test stops it (stop_clock): the frames then stand still, however
    often the counter is looked at, as in a paused game."""
    FPS = 200

    def __init__(self):
        self.calls = []             # (tool, options) of every POST, the gate's own looks included
        self.health_looks = 0       # how often /api/health was asked
        self.frame = 100            # the frame at clock 0; below 0: no save is loaded (never seen in the game)
        self.clock = time.monotonic
        self.lifecycle = "postLoadGame"
        self.health_code = 200
        self.open_menus = ["HUD Menu"]
        self.blocked_by = []        # names, as DevBench's blockedBy [{"name", "hint"}]
        self.message_box = False
        self.stuck = set()          # menus that stay open when asked to close
        self.kill_move = False
        self.dead = False           # True: every connection is dropped unanswered, as after a crash
        self.dies_after = None      # a console command: the game answers it, then it is dead
        self.frozen_tools = set()   # tools that never answer (the game's main thread is stuck)
        self.frozen = False         # True: nothing answers at all, /api/health neither
        self.thaw = threading.Event()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, data):
                body = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _gone(self, tool=None) -> bool:
                """True when this request gets no answer: the game is dead, or frozen."""
                if fake.frozen or tool in fake.frozen_tools:
                    fake.thaw.wait(20)
                if fake.dead or fake.frozen or tool in fake.frozen_tools:
                    self.close_connection = True
                    return True
                return False

            def do_GET(self):
                if self._gone():
                    return
                if self.path.startswith("/api/events"):
                    return self._send(*fake.events_since(int(self.path.rsplit("=", 1)[-1])))
                fake.health_looks += 1
                if fake.health_code != 200:
                    return self._send(fake.health_code, {"code": fake.health_code, "error": "main-thread task did not start"})
                self._send(200, {"ok": True, "frame": fake.frame_now(), "lastLifecycle": fake.lifecycle,
                                 "pendingTasks": 0, "exe": "SkyrimSE.exe"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                name = self.path.rsplit("/", 1)[-1]
                if self._gone(name):
                    return
                fake.calls.append((name, body))
                self._send(*fake.answer(name, body))
                if fake.dies_after and body.get("command") == fake.dies_after:
                    fake.dead = True

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        serve(self.server)

    def events_since(self, number: int):
        """What /api/events?since=N answers: this one is a DevBench without it (test_runs_alone.py has one with)."""
        return 404, {"error": "no such page"}

    def frame_now(self) -> int:
        return self.frame if self.frame < 0 else self.frame + int(self.clock() * self.FPS)

    def stop_clock(self):
        now = self.clock()
        self.clock = lambda: now

    def start_clock(self):
        self.clock = time.monotonic

    def answer(self, name, body):
        action = body.get("action")
        if name == "menu" and action == "list":
            answer = {"openMenus": self.open_menus, "messageBoxOpen": self.message_box}
            if self.blocked_by:
                answer["blockedBy"] = [{"name": n, "hint": f'menu action=close name="{n}"'} for n in self.blocked_by]
            return 200, answer
        if name == "menu" and action == "close" and body.get("name") not in self.stuck:
            self.blocked_by = [n for n in self.blocked_by if n != body.get("name")]
            self.open_menus = [n for n in self.open_menus if n != body.get("name")]
        if name == "menu" and action == "readBook":
            self.blocked_by, self.open_menus = self.blocked_by + ["Book Menu"], self.open_menus + ["Book Menu"]
        if name == "papyrus" and body.get("function") == "IsInKillMove":
            return 200, {"called": True, "returned": self.kill_move}
        if name == "inspect":
            return 200, {"playerLoaded": True}
        return 200, {"done": True}

    def close(self):
        self.thaw.set()             # let the requests that got no answer end
        self.server.shutdown()
        self.server.server_close()

    def sent(self, tool):
        """The options of every call to `tool` (the gate itself only calls menu list and papyrus)."""
        return [b for n, b in self.calls if n == tool]


class GateTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGame()
        self.addCleanup(self.fake.close)
        self.said = []
        self.db = ingame.DevBench(self.fake.url, timeout=5, gate=gate.Gate(say=self.said.append, **FAST))

    def clear_later(self, change, after=0.4):
        timer = threading.Timer(after, change)
        timer.start()
        self.addCleanup(timer.cancel)

    def run_test(self, steps, name="t"):
        """Runs steps as one test of mpm test; (passed, what it printed)."""
        out = tempfile.mkdtemp(prefix="mpm-out-")
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            ok = ingame.run_test(self.db, {"name": name, "steps": steps}, out, out)
        return ok, printed.getvalue()

    def acts_after_waiting(self, why_part, clear):
        self.clear_later(clear)
        started = time.monotonic()
        self.db.tool("console", {"command": "setstage MPM_MQ_Quest 10", "capture": True})
        self.assertGreater(time.monotonic() - started, 0.3)
        self.assertEqual(len(self.fake.sent("console")), 1)
        self.assertTrue(any(why_part in s for s in self.said), self.said)

    # --- the calls that act wait while the game is busy, and go on when it clears ----------------
    def test_acts_at_once_when_the_game_is_free(self):
        started = time.monotonic()
        self.db.tool("console", {"command": "tgm", "capture": True})
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(len(self.fake.sent("console")), 1)
        self.assertEqual(self.said, [])

    def test_waits_while_a_save_loads(self):
        self.fake.lifecycle = "preLoadGame"
        self.acts_after_waiting("loading", lambda: setattr(self.fake, "lifecycle", "postLoadGame"))

    def test_waits_while_the_loading_menu_is_open(self):
        self.fake.open_menus = ["Loading Menu", "Mist Menu", "Fader Menu"]
        self.acts_after_waiting("loading", lambda: setattr(self.fake, "open_menus", ["HUD Menu"]))

    def test_waits_while_no_save_is_loaded(self):
        self.fake.frame = -1
        self.acts_after_waiting("no save", lambda: setattr(self.fake, "frame", 5))

    def test_waits_while_frames_dont_advance(self):
        self.fake.stop_clock()
        self.acts_after_waiting("paused", self.fake.start_clock)
        self.assertGreaterEqual(self.fake.health_looks, 4)      # two looks at the counter each time

    def test_frames_that_stand_still_stop_the_call(self):
        # the pretend game's counter follows its clock, not how often it is looked at: with the clock
        # stopped it never moves, and the call is never sent
        self.fake.stop_clock()
        self.db.gate.wait = 0.4
        with self.assertRaises(gate.Busy) as caught:
            self.db.tool("console", {"command": "tgm"})
        self.assertIn("frames don't advance", str(caught.exception))
        self.assertIn(f"frame {self.fake.frame_now()}", str(caught.exception))
        self.assertEqual(self.fake.sent("console"), [])
        self.assertGreaterEqual(self.fake.health_looks, 4)

    def test_waits_while_a_menu_devbench_calls_blocking_is_open(self):
        self.fake.blocked_by = ["Tutorial Menu"]
        self.fake.open_menus = ["HUD Menu", "Tutorial Menu"]

        def close():
            self.fake.blocked_by, self.fake.open_menus = [], ["HUD Menu"]
        self.acts_after_waiting("Tutorial Menu", close)

    def test_waits_while_any_other_menu_is_open(self):
        for menu in ("Journal Menu", "InventoryMenu", "FavoritesMenu", "Dialogue Menu"):
            with self.subTest(menu):
                self.said.clear()
                self.fake.open_menus = ["HUD Menu", "Cursor Menu", menu]
                self.acts_after_waiting(menu, lambda: setattr(self.fake, "open_menus", ["HUD Menu"]))
                self.fake.calls.clear()

    def test_the_hud_and_other_overlays_never_block(self):
        self.fake.open_menus = ["HUD Menu", "Fader Menu", "Cursor Menu", "Mist Menu"]
        self.db.tool("console", {"command": "tgm"})
        self.assertEqual(self.said, [])

    def test_waits_during_a_kill_move(self):
        self.fake.kill_move = True
        self.acts_after_waiting("kill move", lambda: setattr(self.fake, "kill_move", False))

    def test_waits_while_devbench_answers_busy(self):
        self.fake.health_code = 504
        self.acts_after_waiting("504", lambda: setattr(self.fake, "health_code", 200))

    # --- when the wait runs out ------------------------------------------------------------------
    def test_times_out_with_a_plain_message_naming_the_blocker(self):
        self.fake.blocked_by = ["Tutorial Menu"]
        self.db.gate.wait = 0.4
        with self.assertRaises(gate.Busy) as caught:
            self.db.tool("console", {"command": "player.moveto MPM_MQ_GladeMarker"})
        text = str(caught.exception)
        self.assertIn("Tutorial Menu", text)
        self.assertIn("busy", text)
        self.assertIn("player.moveto", text)
        self.assertEqual(self.fake.sent("console"), [])     # never sent

    def test_not_running_is_its_own_error(self):
        # (Windows takes about 2 s to say that nobody listens at an address: the time-out is longer than that)
        db = ingame.DevBench("http://127.0.0.1:9", timeout=10, gate=gate.Gate(say=self.said.append, **FAST))
        with self.assertRaises(gate.NotRunning) as caught:
            db.tool("console", {"command": "tgm"})
        self.assertIn("isn't running", str(caught.exception))
        self.assertNotIn("within", str(caught.exception))       # nobody there: not a time-out
        self.assertNotIsInstance(caught.exception, gate.Busy)

    def test_a_game_that_never_answers_in_time_isnt_called_not_running(self):
        # nobody at the address (above) and somebody who doesn't answer in time are told apart
        self.fake.frozen = True
        db = ingame.DevBench(self.fake.url, timeout=0.3, gate=gate.Gate(say=self.said.append, **FAST))
        with self.assertRaises(gate.NotRunning) as caught:
            db.tool("console", {"command": "tgm"})
        self.assertIn("within 0.3 s", str(caught.exception))
        self.assertIn("frozen", str(caught.exception))
        self.assertNotIn("isn't running", str(caught.exception))

    # --- a game that dies during the run -----------------------------------------------------------
    def test_a_game_that_dies_before_a_call_that_acts(self):
        self.db.tool("inspect", {"kind": "state"})          # the game answered: the run has started
        self.fake.dead = True
        with self.assertRaises(ingame.Gone) as caught:
            self.db.tool("console", {"command": "tgm"})
        self.assertIsInstance(caught.exception, ingame.Failed)          # a failed test...
        self.assertNotIsInstance(caught.exception, mo2sync.Refused)     # ...not a refused run
        self.assertIn("the game stopped answering: it may have crashed", str(caught.exception))
        self.assertNotIn("within", str(caught.exception))               # it wasn't a time-out

    def test_a_game_that_dies_before_a_call_that_reads(self):
        self.db.tool("inspect", {"kind": "state"})
        self.fake.dead = True
        with self.assertRaises(ingame.Gone) as caught:
            self.db.tool("menu", {"action": "list"})
        self.assertIn("the game stopped answering: it may have crashed", str(caught.exception))

    def test_once_the_game_is_gone_nothing_more_is_asked(self):
        self.db.tool("inspect", {"kind": "state"})
        self.fake.dead = True
        with self.assertRaises(ingame.Gone):
            self.db.tool("console", {"command": "tgm"})
        self.fake.dead = False                              # even if something answers there again
        asked = (len(self.fake.calls), self.fake.health_looks)
        for name, options in (("console", {"command": "tcl"}), ("inspect", {"kind": "state"}),
                              ("game", {"action": "setAlwaysActive", "enabled": False})):
            with self.subTest(name=name), self.assertRaises(ingame.Gone) as caught:
                self.db.tool(name, options)
            self.assertIn("stopped answering", str(caught.exception))
        self.assertEqual((len(self.fake.calls), self.fake.health_looks), asked)

    def test_a_game_that_freezes_is_told_apart_from_one_that_closed(self):
        db = ingame.DevBench(self.fake.url, timeout=0.3, gate=gate.Gate(say=self.said.append, **FAST))
        db.tool("inspect", {"kind": "state"})
        self.fake.frozen = True
        with self.assertRaises(ingame.Gone) as caught:
            db.tool("console", {"command": "tgm"})
        self.assertIn("the game stopped answering: it may have crashed", str(caught.exception))
        self.assertIn("within 0.3 s", str(caught.exception))
        self.assertIn("frozen", str(caught.exception))

    def test_one_call_without_an_answer_isnt_a_dead_game(self):
        # a call that takes longer than the kit waits, while DevBench itself still answers: that step
        # fails, the game isn't given up
        db = ingame.DevBench(self.fake.url, timeout=0.3, gate=gate.Gate(say=self.said.append, **FAST))
        db.tool("inspect", {"kind": "state"})
        self.fake.frozen_tools = {"wait"}
        with self.assertRaises(ingame.Failed) as caught:
            db.tool("wait", {"until": "noMenu", "timeoutMs": 600000})
        self.assertNotIsInstance(caught.exception, ingame.Gone)
        self.assertIn("within 0.3 s", str(caught.exception))
        self.assertIn("still answers", str(caught.exception))
        self.assertEqual(db.gone, "")
        self.assertEqual(db.tool("inspect", {"kind": "state"}), {"playerLoaded": True})

    # --- menus left open when a test ends ----------------------------------------------------------
    READ_BOOK = {"tool": "menu", "args": {"action": "readBook", "formId": "0x800"}}
    FAILS = {"tool": "inspect", "args": {"kind": "state"}, "expect": {"playerLoaded": False}}
    LOOKS = {"tool": "inspect", "args": {"kind": "state"}}

    def closes(self):
        return [b["name"] for b in self.fake.sent("menu") if b.get("action") == "close"]

    def test_a_menu_left_open_by_a_failed_test_is_closed(self):
        # only the dialogue was closed, and only after talk/pick/greet: a Book Menu stayed, and the next
        # test's first call that acts waited 60 s behind it and ended the whole run (Busy)
        ok, text = self.run_test([self.READ_BOOK, self.FAILS])
        self.assertFalse(ok, text)
        self.assertEqual(self.fake.blocked_by, [])
        self.assertIn("closed the Book Menu", text)
        started = time.monotonic()
        self.db.tool("console", {"command": "tgm"})         # the next test's first step
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(self.said, [])

    def test_a_menu_left_open_by_a_passed_test_is_closed_too(self):
        ok, text = self.run_test([self.READ_BOOK])
        self.assertTrue(ok, text)
        self.assertEqual(self.closes(), ["Book Menu"])
        self.assertIn("closed the Book Menu", text)
        self.assertTrue(text.rstrip().endswith("passed"), text)

    def test_every_blocking_menu_is_closed(self):
        self.fake.blocked_by = ["Book Menu", "ContainerMenu", "BarterMenu"]
        self.fake.open_menus = ["HUD Menu", "Book Menu", "ContainerMenu", "BarterMenu", "Cursor Menu"]
        ok, text = self.run_test([self.LOOKS])
        self.assertTrue(ok, text)
        self.assertEqual(self.closes(), ["Book Menu", "ContainerMenu", "BarterMenu"])
        self.assertIn("closed the Book Menu, ContainerMenu and BarterMenu", text)
        self.assertEqual(self.fake.open_menus, ["HUD Menu", "Cursor Menu"])

    def test_a_dialogue_left_open_is_closed_whatever_the_steps_were(self):
        # (some DevBench may list it only among the open menus)
        self.fake.open_menus = ["HUD Menu", "Dialogue Menu"]
        ok, text = self.run_test([self.FAILS])
        self.assertFalse(ok, text)
        self.assertEqual(self.closes(), ["Dialogue Menu"])

    def test_with_no_menu_open_nothing_is_closed_or_said(self):
        ok, text = self.run_test([self.LOOKS])
        self.assertTrue(ok, text)
        self.assertEqual(self.closes(), [])
        self.assertEqual(len([b for b in self.fake.sent("menu") if b.get("action") == "list"]), 1)   # one look
        self.assertNotIn("close", text)

    def test_the_main_menu_and_a_loading_screen_are_never_closed(self):
        for menus in (["Main Menu", "Mist Menu", "Fader Menu", "Cursor Menu"], ["Loading Menu", "Fader Menu"]):
            with self.subTest(menus):
                self.fake.blocked_by, self.fake.open_menus = list(menus), list(menus)
                ok, text = self.run_test([self.LOOKS])
                self.assertTrue(ok, text)
                self.assertEqual(self.closes(), [])
                self.assertEqual(self.fake.open_menus, menus)

    def test_a_message_box_is_left_alone_and_what_is_under_it_too(self):
        # the game's questions are answered by the code that knows them (load_save: No, and Yes only to
        # "continue loading?"); closing one could answer it some other way
        self.fake.message_box = True
        self.fake.blocked_by = ["MessageBoxMenu", "Book Menu"]
        self.fake.open_menus = ["HUD Menu", "Book Menu", "MessageBoxMenu"]
        ok, text = self.run_test([self.FAILS])
        self.assertFalse(ok, text)
        self.assertEqual(self.closes(), [])
        self.assertEqual([b for b in self.fake.sent("menu") if b.get("action") == "accept"], [])
        self.assertIn("a message box is open", text)
        self.fake.message_box, self.fake.blocked_by = False, ["MessageBoxMenu"]     # named, without the flag
        self.assertIn("a message box is open", ingame.close_menus(self.db))
        self.assertEqual(self.closes(), [])

    def test_a_menu_that_wont_close_is_asked_a_few_times_and_said(self):
        self.fake.stuck = {"Book Menu"}
        self.fake.blocked_by = ["Book Menu", "ContainerMenu"]
        self.fake.open_menus = ["HUD Menu", "Book Menu", "ContainerMenu"]
        with mock.patch.object(ingame, "LEFT_OPEN_WAIT", 0.1):
            ok, text = self.run_test([self.LOOKS])
        self.assertTrue(ok, text)
        self.assertEqual(self.closes().count("Book Menu"), ingame.LEFT_OPEN_TRIES)
        self.assertEqual(self.closes().count("ContainerMenu"), 1)
        self.assertIn("closed the ContainerMenu", text)
        self.assertIn("couldn't close the Book Menu", text)

    def test_a_game_that_dies_as_a_test_ends_is_said_there(self):
        self.fake.dies_after = "tai"     # not tgm: a test that sends tgm first has the kit's own (as_usual)
        ok, text = self.run_test([{"tool": "console", "args": {"command": "tai"}}])
        self.assertTrue(ok, text)                           # its steps all passed
        self.assertIn("the game stopped answering: it may have crashed", text)
        ok, text = self.run_test([self.LOOKS])
        self.assertFalse(ok, text)
        self.assertIn("FAILED: not run", text)

    # --- reads never wait ------------------------------------------------------------------------
    def test_reads_never_wait(self):
        self.fake.blocked_by = ["Tutorial Menu"]
        self.fake.stop_clock()
        self.db.gate.wait = 5.0
        reads = [("inspect", {"kind": "state"}), ("inspect", {"kind": "scene"}), ("ping", {}),
                 ("capture", {"allowNative": True}), ("menu", {"action": "list"}), ("menu", {"action": "describe"}),
                 ("game", {"action": "getAlwaysActive"}), ("game", {"action": "list"}),
                 ("wait", {"ms": 1500}), ("wait", {"until": "noMenu", "timeoutMs": 100}),
                 ("papyrus", {"action": "call", "script": "Quest", "function": "GetStageDone",
                              "self": {"form": "MPM_MQ_Quest"}, "args": [10]}),
                 ("papyrus", {"action": "call", "script": "Actor", "function": "IsDead", "self": {"form": "0x14"}}),
                 ("papyrus", {"action": "call", "script": "UI", "function": "GetString", "args": ["HUD Menu", "x"]}),
                 ("papyrus", {"action": "call", "script": "quest", "function": "GetStage", "self": {"form": "MPM_MQ_Quest"}}),
                 ("papyrus", {"action": "call", "script": "Game", "function": "GetFormFromFile", "args": [2048, "x.esp"]}),
                 ("papyrus", {"action": "call", "script": "Scene", "function": "IsPlaying", "self": {"form": "MPM_S"}}),
                 ("papyrus", {"action": "call", "script": "Form", "function": "HasKeyword", "self": {"form": "0x14"}}),
                 ("papyrus", {"action": "call", "script": "Utility", "function": "GetCurrentGameTime"}),
                 ("papyrus", {"action": "list", "filter": "MPM"}), ("papyrus", {"action": "describe", "script": "Quest"}),
                 ("capture", {"action": "capture", "allowNative": True, "checkpointId": "moths", "timeoutMs": 3000}),
                 ("capture", {"action": "screenshot"}), ("capture", {"action": "status", "runId": 3}),
                 ("capture", {"kind": "providers"}), ("capture", {"allowNative": True, "cleanup": False}),
                 ("inspect", {"kind": "refs", "model": "Duskwing", "radius": 0}), ("inspect", {"kind": "quests"}),
                 ("inspect", {"kind": "inventory"}), ("inspect", {"kind": "effects"}), ("inspect", {"kind": "player"})]
        started = time.monotonic()
        for name, options in reads:
            with self.subTest(name=name, options=options):
                self.assertFalse(gate.acts(name, options))
                self.db.tool(name, options)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(self.said, [])

    def test_sqv_only_prints_so_it_never_waits(self):
        # what a "snapshot" step sends for each quest (mpm/snapshot.py): with a menu open it waited the
        # whole 60 s and then ended the run; with the game free it still paid for the gate's looks
        sqv = {"command": "sqv MPM_MQ_Quest", "capture": True}
        self.assertFalse(gate.acts("console", sqv))
        self.fake.blocked_by, self.fake.open_menus = ["Book Menu"], ["HUD Menu", "Book Menu"]
        self.db.gate.wait = 5.0
        started = time.monotonic()
        self.db.tool("console", sqv)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(self.fake.sent("console"), [sqv])
        self.assertEqual(self.fake.health_looks, 0)         # the gate didn't look at the game at all
        self.assertEqual(self.said, [])

    def test_console_commands_that_only_print(self):
        for command in ("sqv MPM_MQ_Quest", "SQV MPM_MQ_Quest", "  sqv   MPM_MQ_Quest", "ShowQuestVars MPM_MQ_Quest"):
            with self.subTest(command):
                self.assertFalse(gate.acts("console", {"command": command, "capture": True}))
        for command in ("setstage MPM_MQ_Quest 10", "sqvx MPM_MQ_Quest", "sqv MPM_MQ_Quest; tgm", "player.sqv", "", None, 7):
            with self.subTest(command):
                self.assertTrue(gate.acts("console", {"command": command}))
        self.assertTrue(gate.acts("console", {}))
        self.assertFalse(gate.acts("console", {"action": "read"}))      # gives the last captured output again
        self.assertTrue(gate.acts("console", {"action": "exec", "command": "tgm"}))

    def test_a_snapshot_step_with_a_menu_open_reads_on(self):
        # it raised Busy after the wait, which mpm test doesn't take as a failed test: the run ended
        self.fake.blocked_by, self.fake.open_menus = ["Book Menu"], ["HUD Menu", "Book Menu"]
        self.db.gate.wait = 0.4
        ok, text = self.run_test([{"snapshot": "before", "quests": ["MPM_MQ_Quest"]}])
        self.assertTrue(ok, text)
        self.assertIn("snapshot 'before' taken", text)
        self.assertEqual(self.fake.sent("console"), [{"command": "sqv MPM_MQ_Quest", "capture": True}])

    def test_what_acts(self):
        acting = [("console", {"command": "tgm"}), ("wait", {"hours": 3}),
                  ("papyrus", {"action": "call", "script": "ObjectReference", "function": "Activate",
                               "self": {"form": "MPM_MQ_LunaRef"}, "args": [{"form": "0x14"}, False]}),
                  ("menu", {"action": "readBook", "formId": "0x800"}), ("menu", {"action": "open", "name": "MapMenu"}),
                  ("game", {"action": "save", "name": "MPM_X"}), ("game", {"action": "advanceTime", "hours": 1}),
                  ("input", {"action": "tap", "device": "keyboard", "key": "E"}),
                  ("something-new", {}),        # a tool the kit doesn't know acts, to be safe
                  # capture: a burst (with fixedFps it changes the engine's time step) and cleanup (deletes a file)
                  ("capture", {"action": "burst", "count": 10, "fixedFps": 60}), ("capture", {"action": "burst", "count": 10}),
                  ("capture", {"allowNative": True, "cleanup": True}), ("capture", {"action": "something-new"}),
                  # inspect: draws puts hooks in the renderer; a kind the kit doesn't know may do anything
                  ("inspect", {"kind": "draws"}), ("inspect", {"kind": "draws", "reset": True}),
                  ("inspect", {"kind": "llfshadows"}), ("inspect", {}),
                  # Papyrus: a Get/Is/Has name only says "reads" on the game's own script types
                  ("papyrus", {"action": "call", "script": "MPM_MQ_QuestScript", "function": "GetReadyAndStart",
                               "self": {"form": "MPM_MQ_Quest"}}),
                  ("papyrus", {"action": "call", "script": "SomeModQuestScript", "function": "IsDone"}),
                  ("papyrus", {"action": "call", "function": "GetStage", "self": {"form": "MPM_MQ_Quest"}}),
                  ("papyrus", {"action": "call", "script": "Quest", "function": "SetStage", "self": {"form": "MPM_MQ_Quest"}}),
                  ("papyrus", {"script": "Quest", "function": "GetStage"}), ("papyrus", {"action": "something-new"}),
                  # the kit's key owner lets through only what pick presses
                  ("input", {"action": "down", "device": "keyboard", "key": "W", "owner": ingame.OWNER}),
                  ("input", {"action": "tap", "device": "keyboard", "key": "Escape", "owner": ingame.OWNER}),
                  ("input", {"action": "tap", "device": "keyboard", "key": "E", "owner": ingame.OWNER, "durationMs": 5000}),
                  ("input", {"action": "tap", "device": "mouse", "key": "E", "owner": ingame.OWNER}),
                  ("input", {"action": "click", "device": "mouse", "button": "left", "owner": ingame.OWNER}),
                  ("input", {"action": "sequence", "device": "keyboard", "owner": ingame.OWNER,
                             "events": [{"action": "tap", "key": "E"}, {"action": "tap", "key": "Tab"}]}),
                  ("input", {"action": "releaseAll", "owner": ingame.OWNER})]
        for name, options in acting:
            with self.subTest(name=name, options=options):
                self.assertTrue(gate.acts(name, options))
                self.assertIsNone(gate.allowed(name, options))

    # --- the allowlist: calls that must go through while a menu is open ----------------------------
    def test_allowlisted_calls_never_wait(self):
        self.fake.blocked_by = ["Dialogue Menu", "MessageBoxMenu", "Main Menu"]
        self.fake.open_menus = ["Main Menu", "Dialogue Menu", "MessageBoxMenu"]
        self.fake.stop_clock()
        self.fake.lifecycle = "preLoadGame"
        self.db.gate.wait = 5.0
        allowed = [("menu", {"action": "close", "name": "Dialogue Menu"}),             # bye()
                   ("menu", {"action": "accept", "index": 0}),                          # the load question
                   ("menu", {"action": "autoDismiss", "names": ["Tutorial Menu"]}),
                   ("game", {"action": "load", "name": "MPM_C-Glade"}),                 # from the main menu
                   ("game", {"action": "setAlwaysActive", "enabled": True}),            # keep_running
                   ("input", {"action": "tap", "device": "keyboard", "key": "E", "owner": ingame.OWNER}),    # pick
                   ("input", {"action": "tap", "device": "keyboard", "key": "Down", "owner": ingame.OWNER}),
                   ("input", {"action": "tap", "device": "keyboard", "key": "Up", "owner": ingame.OWNER}),
                   # wait_hours, in the Wait menu it opened: more hours, then wait
                   ("input", {"action": "tap", "device": "keyboard", "key": "Right", "owner": ingame.OWNER}),
                   ("input", {"action": "tap", "device": "keyboard", "key": "Enter", "owner": ingame.OWNER})]
        started = time.monotonic()
        for name, options in allowed:
            with self.subTest(name=name, options=options):
                self.assertTrue(gate.acts(name, options))
                self.assertTrue(gate.allowed(name, options))      # a reason, in words
                self.db.tool(name, options)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(self.said, [])

    def test_pick_presses_only_keys_the_gate_lets_through(self):
        # the allowance is cut to what pick really sends: if pick changes, this says so
        sent = []
        db = mock.Mock()
        db.tool.side_effect = lambda name, options: sent.append((name, options)) or {}
        for key in ("Up", "Down", "E"):
            ingame._key(db, key)
        for name, options in sent:
            with self.subTest(options=options):
                self.assertTrue(gate.allowed(name, options))

    def test_the_wait_menu_keys_go_through_but_opening_it_waits(self):
        # Right and Enter land in the Wait menu the kit has just seen open (the gate would wait for that
        # menu to close: forever). T opens it, and waits for a free game like any key.
        sent = []
        db = mock.Mock()
        db.tool.side_effect = lambda name, options: sent.append((name, options)) or (
            {"openMenus": ["HUD Menu", ingame.WAIT_MENU]} if sent[-1][1].get("action") == "list" and
            sum(1 for n, o in sent if o.get("key") == "Enter") == 0 else {"openMenus": ["HUD Menu"]})
        with mock.patch.multiple(ingame, KEY_PAUSE=0.0, MENU_POLL=0.0):
            ingame.wait_hours(db, 2)
        keys = [(name, options) for name, options in sent if name == "input"]
        self.assertEqual([o["key"] for _, o in keys], ["T", "Right", "Enter"])
        self.assertIsNone(gate.allowed(*keys[0]))
        for name, options in keys[1:]:
            with self.subTest(options=options):
                self.assertTrue(gate.allowed(name, options))

    def test_bye_closes_the_dialogue_without_waiting(self):
        self.fake.blocked_by = ["Dialogue Menu"]
        self.fake.open_menus = ["HUD Menu", "Dialogue Menu", "Cursor Menu"]

        def answer(name, body, original=self.fake.answer):
            if name == "menu" and body.get("action") == "close":
                self.fake.blocked_by, self.fake.open_menus = [], ["HUD Menu"]
            return original(name, body)
        self.fake.answer = answer
        ingame.bye(self.db)
        self.assertEqual(len(self.fake.sent("menu")), 3)       # list, close, list
        self.assertEqual(self.said, [])

    def test_the_load_question_is_answered_without_waiting(self):
        self.fake.blocked_by = ["MessageBoxMenu"]
        self.fake.open_menus = ["Loading Menu", "MessageBoxMenu"]
        listed = []

        def answer(name, body, original=self.fake.answer):
            # the game asks its question once the load is sent (load_save looks at the menus before it too)
            if name == "menu" and body.get("action") == "list" and self.fake.sent("game"):
                listed.append(1)
                if len(listed) == 1:
                    return 200, {"openMenus": self.fake.open_menus, "messageBoxOpen": True}
                self.fake.blocked_by, self.fake.open_menus = [], ["HUD Menu"]
            if name == "menu" and body.get("action") == "describe":
                return 200, {"bodyText": "Creations are currently loaded. Note: Achievements are disabled. "
                                         "Do you wish to continue loading this save?", "buttons": ["Yes", "No"]}
            return original(name, body)
        self.fake.answer = answer
        with mock.patch.object(ingame, "SAVE_LOAD_SECONDS", 0.2):
            ingame.load_save(self.db, "MPM_C-Glade")
        accepted = [b for b in self.fake.sent("menu") if b.get("action") == "accept"]
        self.assertEqual(accepted, [{"action": "accept", "index": 0}])
        self.assertEqual([b["command"] for b in self.fake.sent("console")], ["epc", *ingame.NO_AUTOSAVES])  # once it's free

    def loads_at_once(self, answer_more):
        """load_save with the gate on: the game is busy until the load is sent, then free."""
        def answer(name, body, original=self.fake.answer):
            if name == "game" and body.get("action") == "load":
                self.fake.blocked_by, self.fake.open_menus = [], ["HUD Menu"]
                self.fake.frame = 100
                self.fake.start_clock()
            answer_more(name, body)
            return original(name, body)
        self.fake.answer = answer
        self.db.gate.wait = 0.4         # a call that waited at the gate would stop here with Busy
        with mock.patch.object(ingame, "SAVE_LOAD_SECONDS", 0.2):
            shown = ingame.load_save(self.db, "MPM_C-Glade")
        self.assertEqual(self.said, [])
        self.assertEqual(len(self.fake.sent("game")), 1)
        return shown

    def test_a_conversation_is_closed_before_a_load_without_waiting(self):
        # the Dialogue Menu makes the game "busy": looking, closing it and loading must not wait for it to go
        self.fake.blocked_by = ["Dialogue Menu"]
        self.fake.open_menus = ["HUD Menu", "Dialogue Menu", "Cursor Menu"]

        def close(name, body):
            if name == "menu" and body.get("action") == "close":
                self.fake.blocked_by, self.fake.open_menus = [], ["HUD Menu"]
        self.loads_at_once(close)
        closes = [b for b in self.fake.sent("menu") if b.get("action") == "close"]
        self.assertEqual(closes, [{"action": "close", "name": "Dialogue Menu"}])
        order = [(n, b.get("action")) for n, b in self.fake.calls]
        self.assertLess(order.index(("menu", "close")), order.index(("game", "load")))

    def test_a_load_from_the_main_menu_still_goes_at_once(self):
        # no save loaded yet, as seen in the game on 14 Dec 2026: the frames go on, the Main Menu is
        # "blocking", and nothing is closed
        self.fake.blocked_by = ["Main Menu"]
        self.fake.open_menus = ["Cursor Menu", "Mist Menu", "Fader Menu", "Main Menu"]
        self.loads_at_once(lambda name, body: None)
        self.assertEqual([b for b in self.fake.sent("menu") if b.get("action") == "close"], [])

    def test_a_load_goes_at_once_whatever_the_frame_counter_says(self):
        # frames that stand still, or below 0 (never seen in the game): a load doesn't wait for them either
        self.fake.blocked_by = ["Main Menu"]
        self.fake.open_menus = ["Main Menu", "Mist Menu", "Cursor Menu"]
        self.fake.frame = -1
        self.fake.stop_clock()
        self.loads_at_once(lambda name, body: None)
        self.assertEqual([b for b in self.fake.sent("menu") if b.get("action") == "close"], [])

    # --- checks that need a newer DevBench are skipped, and said once ------------------------------
    def test_a_devbench_without_a_frame_counter_or_kill_move_answer(self):
        def no_fields(method, path, body=None, real=ingame.DevBench._ask):
            code, answer = real(self.db, method, path, body)
            if path == "/api/health":
                return code, {"ok": True}
            if body and body.get("function") == "IsInKillMove":
                return code, {"called": True}
            return code, answer
        with mock.patch.object(self.db, "_ask", side_effect=no_fields):
            self.db.tool("console", {"command": "tgm"})
            self.db.tool("console", {"command": "tgm"})
        self.assertEqual(len(self.fake.sent("console")), 2)
        self.assertEqual(len([s for s in self.said if "frame" in s]), 1, self.said)
        self.assertEqual(len([s for s in self.said if "kill move" in s]), 1, self.said)

    def test_a_devbench_that_refuses_the_kill_move_call(self):
        def answer(name, body, original=self.fake.answer):
            if body.get("function") == "IsInKillMove":
                return 404, {"error": "no such function"}
            return original(name, body)
        self.fake.answer = answer
        self.db.tool("console", {"command": "tgm"})
        self.assertEqual(len(self.fake.sent("console")), 1)
        self.assertTrue(any("kill move" in s and "404" in s for s in self.said), self.said)


class ScriptedHealth:
    """A DevBench whose /api/health answers come from a list, one frame number a look: no server, no
    waiting, so a test says exactly what the gate's two looks see.
    lifecycle, menus: what /api/health's "lastLifecycle" and the menu list say (in the game, with a save
    loaded and no menu open, unless a test gives others)."""
    url = "http://pretend"

    def __init__(self, frames, lifecycle="postLoadGame", menus=None):
        self.frames = list(frames)
        self.lifecycle = lifecycle
        self.menus = menus or {"openMenus": ["HUD Menu"], "messageBoxOpen": False}

    def _ask(self, method, path, body=None):
        if path == "/api/health":
            return 200, {"frame": self.frames.pop(0), "lastLifecycle": self.lifecycle}
        if body.get("action") == "list":
            return 200, self.menus
        return 200, {"called": True, "returned": False}        # Actor.IsInKillMove


class TwoLooks(unittest.TestCase):
    """The gate looks at the frame counter twice: the game moves on only when the second look is later."""

    def busy(self, frames, **game) -> str:
        db = ScriptedHealth(frames, **game)
        why = gate.Gate(gap=0, say=lambda text: None).busy(db)
        self.assertEqual(db.frames, [], "the gate looks at /api/health exactly twice")
        return why

    def test_the_counter_moved_on(self):
        self.assertEqual(self.busy([100, 101]), "")

    def test_the_counter_stands_still(self):
        self.assertIn("frames don't advance (frame 100)", self.busy([100, 100]))

    def test_no_save_is_loaded(self):
        """A frame below 0 was never seen in the game: the check is kept, it costs nothing."""
        self.assertIn("no save is loaded", self.busy([-1, -1]))

    def test_the_main_menu_as_the_game_showed_it(self):
        """Seen on 14 Dec 2026: at the main menu the frames go on (833, then 1409) and "lastLifecycle" is
        "dataLoaded". What says no save is loaded is the menu list: the Main Menu is in "blockedBy"."""
        menus = {"openMenus": ["Cursor Menu", "Mist Menu", "Fader Menu", "Main Menu"],
                 "blockedBy": [{"name": "Main Menu",
                                "hint": "the game is at the main menu; load a save with game action=load or loadLast"}]}
        self.assertEqual(self.busy([833, 1409], lifecycle="dataLoaded", menus=menus), "a menu is open: Main Menu")

    def test_the_game_while_it_starts_as_it_was_seen(self):
        """Seen on 14 Dec 2026: frame 0 and no "lastLifecycle" yet. The gate reads frames that stand still."""
        self.assertIn("frames don't advance (frame 0)", self.busy([0, 0], lifecycle=None))


class SlowGate:
    """Stands in for the safety gate: the first Activate waits `seconds` before it goes, as behind a long
    load after player.moveto."""

    def __init__(self, seconds: float):
        self.seconds, self.waited = seconds, False

    def before(self, db, name, options):
        if options.get("function") == "Activate" and not self.waited:
            self.waited = True
            time.sleep(self.seconds)


class Deadlines(unittest.TestCase):
    """talk and greet count their seconds from when the first activation is through the gate: a wait at
    the gate longer than their whole time left them one instant look, so "said": false and a talk before
    "offered": false could pass without having looked."""

    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.db = ingame.DevBench(self.fake.url, gate=SlowGate(0.6))
        patcher = mock.patch.multiple(ingame, MENU_POLL=0.01, MOVE_PAUSE=0.0, TALK_WAIT=0.3, GREET_WAIT=0.3,
                                      ACTIVATE_WAIT=0.2)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_talk_still_waits_for_the_dialogue_after_a_long_wait_at_the_gate(self):
        jonna = FakeJonna(self.fake)
        jonna.running, jonna.stage = True, 20
        looks = []

        def menu(body, real=jonna.menu):
            if body.get("action") == "list" and jonna.open:
                looks.append(1)
                if len(looks) == 1:     # the menu takes a moment to open: the first look is too early
                    return 200, {"openMenus": ["HUD Menu"]}
            return real(body)
        self.fake.answers["menu"] = menu
        names = ingame.talk(self.db, "0x0001AA62", may_say_nothing=True)
        self.assertIsNotNone(names, "talk gave up after one look: 'nothing to say'")
        self.assertIn(PROMPT, names)

    def test_greet_still_listens_after_a_long_wait_at_the_gate(self):
        solvig = FakeGreeter(self.fake)
        solvig.delay = 2                # the line shows a moment after the activation
        with self.assertRaises(ingame.Failed) as caught:
            ingame.greet(self.db, SOLVIG, GREETING, said=False)
        self.assertIn("shouldn't have", str(caught.exception))

    def test_greet_hears_the_line_after_a_long_wait_at_the_gate(self):
        solvig = FakeGreeter(self.fake)
        solvig.delay = 2
        self.assertIn("ok", ingame.greet(self.db, SOLVIG, GREETING))

    def test_someone_who_talks_by_themselves_is_not_walked_around(self):
        # SetPosition would wait at the gate for as long as their dialogue is open, and then fail the test
        solvig = FakeGreeter(self.fake)
        asked = []

        def papyrus(body, real=solvig.papyrus):
            asked.append(body.get("function"))
            if str(body.get("function")).startswith("GetPosition"):
                return 200, {"called": True, "returned": 100.0}
            return (200, {"called": True, "returned": f"Solvig: {GREETING}"}) if body.get("script") == "UI" else real(body)
        self.fake.answers["papyrus"] = papyrus
        self.fake.answers["menu"] = lambda body: (200, {"openMenus": ["HUD Menu", "Dialogue Menu"]})
        with mock.patch.object(ingame, "bye"):
            self.assertIn("ok", ingame.greet(self.db, SOLVIG, GREETING))
        self.assertNotIn("SetPosition", asked)
        self.assertEqual(solvig.activations, 0)

    def test_greet_ends_when_a_dialogue_is_open_from_the_start(self):
        # (someone who starts talking by themselves: nothing is activated, and the time still runs out)
        solvig = FakeGreeter(self.fake)
        self.fake.answers["menu"] = lambda body: (200, {"openMenus": ["HUD Menu", "Dialogue Menu"]})
        self.fake.answers["papyrus"] = lambda body, real=solvig.papyrus: \
            (200, {"called": True, "returned": " "}) if body.get("script") == "UI" else real(body)
        started = time.monotonic()
        with mock.patch.object(ingame, "bye"), self.assertRaises(ingame.Failed):
            ingame.greet(self.db, SOLVIG, GREETING)
        self.assertLess(time.monotonic() - started, 3.0)
        self.assertEqual(solvig.activations, 0)


class CommandTests(unittest.TestCase):
    """The exit codes of mpm test: 3 the game is busy (wait and retry), 2 it isn't running."""

    def setUp(self):
        self.fake = FakeGame()
        self.addCleanup(self.fake.close)
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        os.makedirs(os.path.join(self.repo, "moth", "mod"))
        with open(os.path.join(self.repo, "moth", "mod.json"), "w", encoding="utf-8") as f:
            json.dump({"tests": [{"name": "god mode", "steps": [{"tool": "console", "args": {"command": "tgm"}}]},
                                 {"name": "second", "steps": [{"tool": "console", "args": {"command": "tcl"}}]}]}, f)
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")
        self.log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")

    def write_tests(self, tests):
        with open(os.path.join(self.repo, "moth", "mod.json"), "w", encoding="utf-8") as f:
            json.dump({"tests": [{"name": name, "steps": steps} for name, steps in tests.items()]}, f)

    def results(self) -> dict:
        """{test: its state} from the run's results.json (what the studio and the corner window show)."""
        runs = os.path.join(self.builds, "moth", "tests")
        with open(os.path.join(runs, os.listdir(runs)[0], "results.json"), encoding="utf-8") as f:
            return {t["name"]: t["state"] for t in json.load(f)["tests"]}

    def run_cli(self, url):
        cfg = config.Config(builds=self.builds, devbench=url, screenshots=tempfile.mkdtemp(prefix="mpm-shots-"),
                            mods_repo=self.repo)
        return run_mpm(["test", "moth"], cfg,
                       mock.patch.object(mo2sync, "instance_mo2", return_value=None),
                       mock.patch.object(ingame, "ready"),
                       mock.patch.object(gate, "WAIT", 0.4), mock.patch.object(gate, "POLL", 0.05),
                       mock.patch.object(gate, "GAP", 0.05),
                       mock.patch.object(papyrus_log, "log_path", return_value=self.log))

    def test_busy_game_exits_3(self):
        self.fake.blocked_by = ["Tutorial Menu"]
        code, text = self.run_cli(self.fake.url)
        self.assertEqual(code, 3, text)
        self.assertIn("Busy:", text)
        self.assertIn("Tutorial Menu", text)
        self.assertIn("wait", text)
        self.assertEqual(self.fake.sent("console"), [])
        self.assertNotIn("Traceback", text)

    def test_game_not_running_exits_2(self):
        code, text = self.run_cli("http://127.0.0.1:9")
        self.assertEqual(code, 2, text)
        self.assertIn("isn't running", text)

    def test_a_menu_left_open_by_a_failed_test_doesnt_end_the_run(self):
        # it ended with Busy, exit 3, at the next test's first call that acts (a mod without "test_save")
        self.write_tests({"reads the book": [{"tool": "menu", "args": {"action": "readBook", "formId": "0x800"}},
                                             {"tool": "inspect", "args": {"kind": "state"}, "expect": {"playerLoaded": False}}],
                          "second": [{"tool": "console", "args": {"command": "tai"}}]})
        code, text = self.run_cli(self.fake.url)
        self.assertEqual(code, 1, text)
        self.assertNotIn("Busy", text)
        self.assertIn("closed the Book Menu", text)
        self.assertIn("1 passed, 1 failed", text)
        self.assertEqual([b["command"] for b in self.fake.sent("console")], ["tai"])

    def test_a_game_that_dies_mid_run_fails_its_tests_and_still_ends_with_the_summary(self):
        # it ended with "Refused", exit 2, and no summary when the first call after the crash was one that acts
        console = lambda command: {"tool": "console", "args": {"command": command}}     # noqa: E731
        self.write_tests({"first": [console("tai")],
                    "second": [console("tcl"), console("tfc")],     # the game dies after tcl
                    "third": [console("tm")],
                    "fourth": [{"tool": "inspect", "args": {"kind": "state"}}]})
        self.fake.dies_after = "tcl"
        started = time.monotonic()
        code, text = self.run_cli(self.fake.url)
        self.assertEqual(code, 1, text)
        self.assertNotIn("Refused", text)
        self.assertNotIn("Traceback", text)
        self.assertIn("FAILED: the game stopped answering: it may have crashed", text)
        self.assertEqual(text.count("it may have crashed"), 1, text)        # said once...
        self.assertEqual(text.count("FAILED: not run"), 2, text)            # ...and the other tests aren't tried
        self.assertIn("1 passed, 3 failed", text)
        self.assertIn("Papyrus log:", text)                                 # the log is still checked
        self.assertEqual([b["command"] for b in self.fake.sent("console")], ["tai", "tcl"])
        self.assertEqual(self.results(), {"first": "passed", "second": "failed", "third": "failed", "fourth": "failed"})
        self.assertLess(time.monotonic() - started, 10)


if __name__ == "__main__":
    unittest.main()
