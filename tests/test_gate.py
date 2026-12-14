"""The safety gate before calls that act on the game (mpm/gate.py), with a pretend DevBench."""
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

FAST = dict(wait=3.0, poll=0.05, gap=0.05)


class FakeGame:
    """A pretend DevBench whose game can be loading, paused, in a menu or in a kill move.
    Its frame counter goes up by one at each look at /api/health, unless the game is paused."""

    def __init__(self):
        self.calls = []             # (tool, options) of every POST, the gate's own looks included
        self.frame = 100
        self.paused = False
        self.lifecycle = "postLoadGame"
        self.health_code = 200
        self.open_menus = ["HUD Menu"]
        self.blocked_by = []        # names, as DevBench's blockedBy [{"name", "hint"}]
        self.kill_move = False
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

            def do_GET(self):
                if fake.health_code != 200:
                    return self._send(fake.health_code, {"code": fake.health_code, "error": "main-thread task did not start"})
                if not fake.paused and fake.frame >= 0:
                    fake.frame += 1
                self._send(200, {"ok": True, "frame": fake.frame, "lastLifecycle": fake.lifecycle,
                                 "pendingTasks": 0, "exe": "SkyrimSE.exe"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                name = self.path.rsplit("/", 1)[-1]
                fake.calls.append((name, body))
                self._send(*fake.answer(name, body))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        serve(self.server)

    def answer(self, name, body):
        if name == "menu" and body.get("action") == "list":
            answer = {"openMenus": self.open_menus, "messageBoxOpen": False}
            if self.blocked_by:
                answer["blockedBy"] = [{"name": n, "hint": f'menu action=close name="{n}"'} for n in self.blocked_by]
            return 200, answer
        if name == "papyrus" and body.get("function") == "IsInKillMove":
            return 200, {"called": True, "returned": self.kill_move}
        if name == "inspect":
            return 200, {"playerLoaded": True}
        return 200, {"done": True}

    def close(self):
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
        self.fake.paused = True
        self.acts_after_waiting("paused", lambda: setattr(self.fake, "paused", False))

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
        # nothing listens on port 9. Windows takes 2 s to say so (Linux says it at once): don't wait for that
        db = ingame.DevBench("http://127.0.0.1:9", timeout=0.3, gate=gate.Gate(say=self.said.append, **FAST))
        with self.assertRaises(gate.NotRunning) as caught:
            db.tool("console", {"command": "tgm"})
        self.assertIn("isn't running", str(caught.exception))
        self.assertNotIsInstance(caught.exception, gate.Busy)

    # --- reads never wait ------------------------------------------------------------------------
    def test_reads_never_wait(self):
        self.fake.blocked_by = ["Tutorial Menu"]
        self.fake.paused = True
        self.db.gate.wait = 5.0
        reads = [("inspect", {"kind": "state"}), ("inspect", {"kind": "scene"}), ("ping", {}),
                 ("capture", {"allowNative": True}), ("menu", {"action": "list"}), ("menu", {"action": "describe"}),
                 ("game", {"action": "getAlwaysActive"}), ("game", {"action": "list"}),
                 ("wait", {"ms": 1500}), ("wait", {"until": "noMenu", "timeoutMs": 100}),
                 ("papyrus", {"action": "call", "script": "Quest", "function": "GetStageDone",
                              "self": {"form": "MPM_MQ_Quest"}, "args": [10]}),
                 ("papyrus", {"action": "call", "script": "Actor", "function": "IsDead", "self": {"form": "0x14"}}),
                 ("papyrus", {"action": "call", "script": "UI", "function": "GetString", "args": ["HUD Menu", "x"]})]
        started = time.monotonic()
        for name, options in reads:
            with self.subTest(name=name, options=options):
                self.assertFalse(gate.acts(name, options))
                self.db.tool(name, options)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(self.said, [])

    def test_what_acts(self):
        acting = [("console", {"command": "tgm"}), ("wait", {"hours": 3}),
                  ("papyrus", {"action": "call", "script": "ObjectReference", "function": "Activate",
                               "self": {"form": "MPM_MQ_LunaRef"}, "args": [{"form": "0x14"}, False]}),
                  ("menu", {"action": "readBook", "formId": "0x800"}), ("menu", {"action": "open", "name": "MapMenu"}),
                  ("game", {"action": "save", "name": "MPM_X"}), ("game", {"action": "advanceTime", "hours": 1}),
                  ("input", {"action": "tap", "device": "keyboard", "key": "E"}),
                  ("something-new", {})]        # a tool the kit doesn't know acts, to be safe
        for name, options in acting:
            with self.subTest(name=name, options=options):
                self.assertTrue(gate.acts(name, options))
                self.assertIsNone(gate.allowed(name, options))

    # --- the allowlist: calls that must go through while a menu is open ----------------------------
    def test_allowlisted_calls_never_wait(self):
        self.fake.blocked_by = ["Dialogue Menu", "MessageBoxMenu", "Main Menu"]
        self.fake.open_menus = ["Main Menu", "Dialogue Menu", "MessageBoxMenu"]
        self.fake.paused = True
        self.fake.lifecycle = "preLoadGame"
        self.db.gate.wait = 5.0
        allowed = [("menu", {"action": "close", "name": "Dialogue Menu"}),             # bye()
                   ("menu", {"action": "accept", "index": 0}),                          # the load question
                   ("menu", {"action": "autoDismiss", "names": ["Tutorial Menu"]}),
                   ("game", {"action": "load", "name": "MPM_C-Glade"}),                 # from the main menu
                   ("game", {"action": "setAlwaysActive", "enabled": True}),            # keep_running
                   ("input", {"action": "tap", "device": "keyboard", "key": "E", "owner": ingame.OWNER})]   # pick
        started = time.monotonic()
        for name, options in allowed:
            with self.subTest(name=name, options=options):
                self.assertTrue(gate.acts(name, options))
                self.assertTrue(gate.allowed(name, options))      # a reason, in words
                self.db.tool(name, options)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(self.said, [])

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
        self.assertEqual(len(self.fake.sent("console")), 1)      # epc, once the game is free

    def loads_at_once(self, answer_more):
        """load_save with the gate on: the game is busy until the load is sent, then free."""
        def answer(name, body, original=self.fake.answer):
            if name == "game" and body.get("action") == "load":
                self.fake.blocked_by, self.fake.open_menus = [], ["HUD Menu"]
                self.fake.paused, self.fake.frame = False, 100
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
        # no save loaded yet: frames don't advance, the Main Menu is "blocking", and nothing is closed
        self.fake.blocked_by = ["Main Menu"]
        self.fake.open_menus = ["Main Menu", "Mist Menu", "Cursor Menu"]
        self.fake.paused, self.fake.frame = True, -1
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


if __name__ == "__main__":
    unittest.main()
