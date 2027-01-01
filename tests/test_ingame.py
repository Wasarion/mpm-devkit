import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, ingame, mo2sync, papyrus_log, sheets, testrun  # noqa: E402
from helpers import run_mpm, serve, short_waits_for_a_pretend_game, write  # noqa: E402


def setUpModule():
    short_waits_for_a_pretend_game()


PLUGIN = "Moth Priest - Test Moth.esp"
MOTHS = {"name": "moths at night",
         "forms": {"spawner": [PLUGIN, "0x804"]},
         "steps": [
             {"tool": "wait", "args": {"hours": 3}},
             {"tool": "inspect", "args": {"kind": "refs", "formId": "{spawner}"}, "expect": {"count": ">=1"}},
         ]}
BOOK = {"name": "read the book", "steps": [{"tool": "menu", "args": {"action": "readBook", "formId": "0x800"}}]}


class FakeDevBench:
    """A pretend DevBench on 127.0.0.1: answers /api/health and /api/tool/<name> from self.answers."""

    def __init__(self):
        self.calls = []
        self.health = {"ok": True}
        self.state = {"playerLoaded": True, "plugin": "devbench", "version": "1.39.0"}
        self.answers = {
            "inspect": lambda body: (200, self.state) if body.get("kind") == "state" else (200, {"count": 2, "refs": []}),
            "papyrus": lambda body: (200, {"called": True, "returned": {"formId": "0xFE045804"}}),
            "wait": lambda body: (200, {"completed": True}),
            "menu": lambda body: (200, {"queued": True}),
            "capture": lambda body: (504, {"code": 504, "error": "no new screenshot appeared"}),
        }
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
                if self.path == "/api/health":
                    self._send(200, fake.health)
                else:
                    self._send(404, {"error": "no such page"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                name = self.path.rsplit("/", 1)[-1]
                fake.calls.append((name, body))
                answer = fake.answers.get(name)
                self._send(*(answer(body) if answer else (404, {"error": f"unknown tool {name}"})))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        serve(self.server)

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def tools_called(self):
        return [name for name, _ in self.calls]


def mo2_instance(profile="Mod Dev"):
    inst = tempfile.mkdtemp(prefix="mpm-mo2-")
    write(os.path.join(inst, "ModOrganizer.ini"), f"[General]\nselected_profile=@ByteArray({profile})\n")
    write(os.path.join(inst, "profiles", "Mod Dev", "Skyrim.ini"), "[Display]\nbAllowScreenshot=1\n")
    return mo2sync.Mo2(inst)


class InGame(unittest.TestCase):
    """A pretend DevBench and a mod "moth" to test: what the tests of mpm test share (also tests/test_death_watch.py)."""

    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        self.moth = os.path.join(self.repo, "moth")
        os.makedirs(os.path.join(self.moth, "mod"))
        self.recipe([MOTHS, BOOK])
        self.mo2 = mo2_instance()
        self.shots = tempfile.mkdtemp(prefix="mpm-shots-")
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")
        self.log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")
        write(self.log, "[12/05/2026 - 08:00:00PM] Papyrus log opened (PC)\n")

    def recipe(self, tests, build=None, **more):
        data = {"tests": tests, **more}
        if build:
            data["build"] = build
        with open(os.path.join(self.moth, "mod.json"), "w", encoding="utf-8") as f:
            json.dump(data, f)

    def run_cli(self, *argv, url=None):
        cfg = config.Config(builds=self.builds, devbench=url or self.fake.url, screenshots=self.shots,
                            mods_repo=self.repo)
        return run_mpm(["test", *argv], cfg,
                       mock.patch.object(mo2sync, "instance_mo2", return_value=self.mo2),
                       mock.patch.object(papyrus_log, "log_path", return_value=self.log))

    def with_save_answers(self, menus=None):
        """The game loads a save and comes back to the world; menus is what menu list answers meanwhile."""
        self.fake.answers["game"] = lambda body: (200, {"queued": True})
        self.fake.answers["console"] = lambda body: (200, {"queued": True})
        menus = list(menus or [])
        self.fake.answers["menu"] = lambda body: (200, menus.pop(0) if menus and body.get("action") == "list"
                                                   else {"messageBoxOpen": False, "openMenus": ["HUD Menu"]})


class Match(InGame):
    """--match TEXT: the tests of one piece, by a part of their names."""

    def setUp(self):
        super().setUp()
        self.recipe([dict(BOOK, name=name) for name in ("The lamp opens (H4)", "The lamp burns (H4)", "The bridge (G5)")])

    def test_it_runs_the_tests_whose_name_has_the_text(self):
        code, text = self.run_cli("moth", "--match", "(h4)")
        self.assertEqual(code, 0, text)
        self.assertIn("2 of the mod's 3 tests picked", text)
        self.assertIn("2 passed, 0 failed", text)
        self.assertNotIn("bridge", text)

    def test_more_than_one_text_and_a_whole_name(self):
        code, text = self.run_cli("moth", "--match", "burns", "--match", "g5")
        self.assertIn("2 passed", text)
        code, text = self.run_cli("moth", "--match", "burns", "--test", "The bridge (G5)")
        self.assertIn("2 passed", text)

    def test_a_text_no_name_has_is_refused(self):
        code, text = self.run_cli("moth", "--match", "(H4)", "--match", "(H9)")
        self.assertEqual(code, 2, text)
        self.assertIn("no test of moth has '(H9)' in its name", text)
        self.assertIn("--list", text)
        self.assertEqual(self.fake.calls, [])

    def test_with_list_it_only_shows_them(self):
        code, text = self.run_cli("moth", "--match", "(H4)", "--list", url="http://127.0.0.1:9")
        self.assertEqual(code, 0, text)
        self.assertIn("The lamp burns (H4)", text)
        self.assertNotIn("bridge", text)


class Tests(InGame):
    # --- listing and readiness ---------------------------------------------------------------------
    def test_list_needs_no_game(self):
        code, text = self.run_cli("moth", "--list", url="http://127.0.0.1:9")
        self.assertEqual(code, 0, text)
        self.assertIn("moths at night", text)
        self.assertIn("read the book", text)

    def test_no_game_running(self):
        code, text = self.run_cli("moth", url="http://127.0.0.1:9")
        self.assertEqual(code, 2, text)
        self.assertIn("isn't running", text)

    def test_no_save_loaded(self):
        self.fake.state = {"playerLoaded": False}
        code, text = self.run_cli("moth")
        self.assertEqual(code, 2, text)
        self.assertIn("load a save", text)
        self.assertNotIn("wait", self.fake.tools_called())

    def test_devbench_failing_in_the_readiness_check(self):
        self.fake.answers["inspect"] = lambda body: (500, {"code": 500, "error": "the game is loading"})
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("the game is loading", text)
        self.assertNotIn("Traceback", text)

    def test_the_readiness_check_waits_out_a_504_after_the_main_menu(self):
        # 16 Dec: right after the main menu showed, the game hadn't drawn a frame yet, and DevBench
        # answered inspect state with 504 ("the game's main thread didn't take the task"): mpm test
        # --start-game stopped there twice. The check now asks again for a while.
        answers = [(504, {"code": 504, "error": "timed out waiting for the game thread"})] * 2

        def inspect(body):
            return answers.pop(0) if answers and body.get("kind") == "state" else (200, self.fake.state)
        self.fake.answers["inspect"] = inspect
        self.recipe([BOOK])
        with mock.patch.multiple(ingame, READY_WAIT=5.0, READY_POLL=0.01):
            code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertEqual(answers, [])

    def test_the_readiness_check_gives_up_on_a_504_that_lasts(self):
        self.fake.answers["inspect"] = lambda body: (504, {"code": 504, "error": "timed out waiting for the game thread"})
        with mock.patch.multiple(ingame, READY_WAIT=0.2, READY_POLL=0.01):
            code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("didn't take", text)
        self.assertIn("timed out waiting for the game thread", text)
        self.assertNotIn("Traceback", text)

    def test_only_with_mo2_on_mod_dev(self):
        self.mo2 = mo2_instance(profile="Step Guide 3.0")
        code, text = self.run_cli("moth")
        self.assertEqual(code, 2, text)
        self.assertIn("Mod Dev", text)
        self.assertNotIn("wait", self.fake.tools_called())

    # --- running ---------------------------------------------------------------------------------
    def test_tests_pass(self):
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertIn("2 passed, 0 failed", text)
        # the form was looked up by plugin and object ID, and put in the step's options
        papyrus = [b for n, b in self.fake.calls if n == "papyrus"][0]
        self.assertEqual(papyrus["args"], [0x804, PLUGIN])
        refs = [b for n, b in self.fake.calls if n == "inspect" and b.get("kind") == "refs"][0]
        self.assertEqual(refs["formId"], "0xFE045804")
        self.assertIn("count = 2", text)

    def test_the_last_line_is_the_result(self):
        # The journal and the corner window show a run's last line: it must be the result.
        code, text = self.run_cli("moth")
        self.assertTrue(text.strip().splitlines()[-1].startswith("2 passed, 0 failed"), text)
        self.fake.answers["wait"] = lambda body: (409, {"error": "hostiles nearby"})
        code, text = self.run_cli("moth")
        self.assertTrue(text.strip().splitlines()[-1].startswith("1 passed, 1 failed"), text)

    def test_a_failing_expectation(self):
        self.fake.answers["inspect"] = lambda body: (200, self.fake.state) if body.get("kind") == "state" \
            else (200, {"count": 0, "refs": []})
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("count = 0", text)
        self.assertIn("FAILED", text)
        self.assertIn("1 passed, 1 failed", text)        # the next test still ran

    def test_a_tool_error_fails_the_test(self):
        self.fake.answers["wait"] = lambda body: (409, {"error": "hostiles nearby"})
        code, text = self.run_cli("moth", "--test", "moths at night")
        self.assertEqual(code, 1, text)
        self.assertIn("hostiles nearby", text)
        self.assertNotIn("refs", [b.get("kind") for n, b in self.fake.calls if n == "inspect"])   # stopped there

    def test_a_form_the_game_doesnt_have(self):
        self.fake.answers["papyrus"] = lambda body: (200, {"called": True, "returned": None})
        code, text = self.run_cli("moth", "--test", "moths at night")
        self.assertEqual(code, 1, text)
        self.assertIn(PLUGIN, text)
        self.assertNotIn("wait", self.fake.tools_called())

    def test_one_test_only(self):
        code, text = self.run_cli("moth", "--test", "read the book")
        self.assertEqual(code, 0, text)
        self.assertNotIn("wait", self.fake.tools_called())
        code, text = self.run_cli("moth", "--test", "nothing")
        self.assertEqual(code, 2, text)

    def test_the_page_of_pictures_is_made_in_the_runs_folder_and_named(self):
        def capture(body):
            write(os.path.join(self.shots, "ScreenShot1.png"), b"PNG")
            return 504, {"error": "no new screenshot appeared within 3000ms"}
        self.fake.answers["capture"] = capture
        self.recipe([{"name": "picture", "steps": [{"screenshot": "the moth"}]}])
        with mock.patch.object(sheets, "after_a_run", side_effect=lambda folder: [os.path.join(folder, "sheet.jpg")]) as made:
            code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        folder = made.call_args[0][0]
        self.assertTrue(os.path.isfile(os.path.join(folder, "results.json")))
        self.assertIn(f"on one page: {os.path.join(folder, 'sheet.jpg')}", text)

    def test_a_screenshot_is_kept_with_the_results(self):
        def capture(body):
            write(os.path.join(self.shots, "Step-SkyrimSE001.png"), b"\x89PNG picture")
            return 504, {"error": "no new screenshot appeared within 3000ms"}
        self.fake.answers["capture"] = capture
        self.recipe([{"name": "picture", "steps": [{"screenshot": "the moth"}]}])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        kept = [os.path.join(top, f) for top, _, files in os.walk(self.builds) for f in files if f.endswith(".png")]
        self.assertEqual(len(kept), 1, text)
        self.assertTrue(kept[0].endswith("the moth.png"))
        self.assertIn(kept[0], text)

    def slow_move(self, far, move=None, loading=2, script="ObjectReference", function="MoveTo", look=None, before=None):
        """A test that moves someone (the player) 2700 units from a marker, in a game where that takes a loading
        screen of more than 5 seconds: DevBench gives up on the call (504) while the Loading Menu is open.
        far: how far from the marker they stand afterwards (a list: one for each look).
        before: how far they stood before the move (default: as the first look afterwards).
        loading: how many looks still see the loading screen. look: DevBench's answer to those looks, instead."""
        looks = {"left": loading}
        fars = list(far) if isinstance(far, list) else [far]

        def papyrus(body):
            if body["function"] == "GetDistance":
                if function not in [b.get("function") for _, b in self.fake.calls]:
                    return 200, {"called": True, "returned": fars[0] if before is None else before}
                return 200, {"called": True, "returned": fars.pop(0) if len(fars) > 1 else fars[0]}
            if body["function"] == function:
                return 504, {"error": "main-thread task did not start within 5000ms"}
            return 200, {"called": True, "returned": False}

        def menu(body):
            if body.get("action") != "list" or function not in [b.get("function") for _, b in self.fake.calls]:
                return 200, {"queued": True, "openMenus": ["HUD Menu"]}
            if look:
                return look
            looks["left"] -= 1
            return 200, {"openMenus": ["HUD Menu"] + (["Loading Menu"] if looks["left"] >= 0 else [])}
        self.fake.answers.update(papyrus=papyrus, menu=menu)
        move = move or {"form": "0x14"}
        self.recipe([{"name": "to the bridge", "steps": [
            {"tool": "papyrus", "args": {"action": "call", "script": script, "function": function, "self": move,
                                         "args": [{"form": "0x123"}, 0.0, 2700.0, 0.0, True]}},
            {"tool": "wait", "args": {"ms": 10}}]}])
        with mock.patch.object(ingame, "MOVE_POLL", 0.01), mock.patch.object(ingame, "MOVE_WAIT", 0.5), \
                mock.patch.object(ingame, "MOVE_SETTLE", 0.1):
            return self.run_cli("moth")

    def waits(self, *steps):
        """The waits the game was asked for, in milliseconds, after a run of these steps."""
        self.fake.calls.clear()
        self.recipe([{"name": "waits", "steps": [{"tool": "wait", "args": a, **more} for a, more in steps]}])
        code, text = self.run_cli("moth")
        return code, text, [b.get("ms") for name, b in self.fake.calls if name == "wait"]

    def test_a_long_wait_is_asked_for_in_pieces(self):
        # DevBench takes 25 seconds at most: "'ms' must be an integer 0..25000" (seen on 23 Dec 2026).
        for ms, pieces in ((25000, [25000]), (25001, [25000, 1]), (60000, [25000, 25000, 10000]), (0, [0])):
            with self.subTest(ms=ms):
                code, text, asked = self.waits(({"ms": ms}, {}))
                self.assertEqual(code, 0, text)
                self.assertEqual(asked, pieces)

    def test_a_long_wait_answers_with_its_last_piece(self):
        self.fake.answers["wait"] = lambda body: (200, {"completed": True, "ms": body["ms"]})
        code, text, _ = self.waits(({"ms": 30000}, {"expect": {"completed": True, "ms": 5000}}))
        self.assertEqual(code, 0, text)

    def test_a_long_wait_stops_where_a_piece_fails(self):
        self.fake.answers["wait"] = lambda body: (409, {"error": "hostiles nearby"})
        code, text, asked = self.waits(({"ms": 60000}, {}))
        self.assertEqual(code, 1, text)
        self.assertEqual(asked, [25000])

    def test_a_wait_in_game_hours_goes_out_as_it_is(self):
        # Also one that says "ms" besides: in pieces it would pass its hours several times.
        for wait in ({"hours": 30}, {"hours": 3, "ms": 60000}, {"until": "noMenu", "ms": 60000}):
            with self.subTest(wait=wait):
                code, text, _ = self.waits((wait, {}))
                self.assertEqual(code, 0, text)
                self.assertEqual([b for n, b in self.fake.calls if n == "wait"], [wait])

    def test_a_player_moved_through_a_slow_loading_screen_has_arrived(self):
        # Seen on 22 Dec 2026: the river by Windhelm took 5.7 s to load, and the test failed there, though
        # the player stood where MoveTo had put them.
        for script in ("ObjectReference", "actor"):
            with self.subTest(script=script):
                self.fake.calls.clear()
                code, text = self.slow_move(far=2712.0, script=script)
                self.assertEqual(code, 0, text)
                self.assertIn("arrived", text)
                functions = [b.get("function") for _, b in self.fake.calls]
                self.assertEqual(functions.count("MoveTo"), 1, "moved again")
                self.assertIn("wait", self.fake.tools_called())
                self.assertIn("slow loading screen", json.dumps(testrun.latest(self.builds)[0]))

    def test_a_player_who_arrives_just_after_the_loading_screen(self):
        code, text = self.slow_move(far=[None, 90000.0, 2700.0])
        self.assertEqual(code, 0, text)

    def test_no_loading_screen_means_the_move_never_happened(self):
        # The player already stood about that far away: the distance alone proves nothing.
        code, text = self.slow_move(far=2700.0, loading=0)
        self.assertEqual(code, 1, text)
        self.assertIn("did not start within 5000ms", text)

    def test_a_player_who_stood_far_away_and_now_is_there_has_arrived(self):
        # 23 Dec 2026: twice the game was busy loading for 5 seconds without a loading screen the kit could see,
        # and the test failed, though the player had arrived.
        for before in (151133.0, 3.4028234663852886e+38):       # so far away, or in another world
            with self.subTest(before=before):
                self.fake.calls.clear()
                code, text = self.slow_move(far=2712.0, loading=0, before=before)
                self.assertEqual(code, 0, text)
                self.assertIn("the player has arrived (2712 units", text)

    def test_a_distance_that_cannot_be_read_before_the_move_changes_nothing(self):
        code, text = self.slow_move(far=2712.0, before="?")
        self.assertEqual(code, 0, text)                         # the loading screen was seen
        self.fake.calls.clear()
        code, text = self.slow_move(far=2712.0, loading=0, before="?")
        self.assertEqual(code, 1, text)

    def test_another_error_while_looking_does_not_hide_the_first(self):
        code, text = self.slow_move(far=2700.0, look=(400, {"error": "unknown action"}))
        self.assertEqual(code, 1, text)
        self.assertIn("did not start within 5000ms", text)

    def test_a_player_who_did_not_arrive_fails_with_devbench_own_words(self):
        for far in (90000.0, None):
            with self.subTest(far=far):
                code, text = self.slow_move(far=far)
                self.assertEqual(code, 1, text)
                self.assertIn("did not start within 5000ms", text)

    def test_a_loading_screen_that_never_ends_fails(self):
        code, text = self.slow_move(far=2700.0, loading=10**6)
        self.assertEqual(code, 1, text)
        self.assertIn("did not start within 5000ms", text)

    def test_only_moving_the_player_is_forgiven(self):
        for other in ({"move": {"form": "0x456"}}, {"function": "SetPosition"}):
            with self.subTest(**other):
                self.fake.calls.clear()
                code, text = self.slow_move(far=2700.0, **other)
                self.assertEqual(code, 1, text)
                self.assertIn("did not start within 5000ms", text)
                self.assertNotIn("GetDistance", [b.get("function") for _, b in self.fake.calls])

    def results(self):
        """The results.json of the newest test run (for the studio and the corner window)."""
        runs = testrun.latest(self.builds)
        self.assertEqual(len(runs), 1)
        return runs[0]

    def test_results_are_kept_for_the_studio(self):
        self.fake.answers["wait"] = lambda body: (409, {"error": "hostiles nearby"})
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        d = self.results()
        self.assertEqual((d["mod"], d["state"], d["passed"], d["failed"]), ("moth", "done", 1, 1))
        moths, book = d["tests"]
        self.assertEqual(moths["state"], "failed")
        self.assertIn("hostiles nearby", moths["failure"])
        self.assertEqual(moths["steps"][-1]["state"], "failed")
        self.assertTrue(moths["steps"][-1]["text"].startswith("wait"))
        self.assertEqual(book["state"], "passed")
        self.assertEqual({s["state"] for s in book["steps"]}, {"ok"})

    def test_a_screenshot_is_listed_in_the_results(self):
        def capture(body):
            write(os.path.join(self.shots, "Step-SkyrimSE001.png"), b"\x89PNG picture")
            return 504, {"error": "no new screenshot appeared within 3000ms"}
        self.fake.answers["capture"] = capture
        self.recipe([{"name": "picture", "steps": [{"screenshot": "the moth"}]}])
        self.run_cli("moth")
        self.assertEqual(self.results()["tests"][0]["screenshots"], ["picture/the moth.png"])

    def test_a_failed_test_gets_a_picture_of_how_the_game_looked(self):
        def capture(body):
            write(os.path.join(self.shots, "Step-SkyrimSE001.png"), b"\x89PNG picture")
            return 504, {"error": "no new screenshot appeared within 3000ms"}
        self.fake.answers["capture"] = capture
        self.recipe([{"name": "far away", "steps": [{"where": "MPM_Someone", "sitting": True, "wait": 0}]}])
        self.fake.answers["papyrus"] = lambda body: (200, {"called": True, "returned": 0})
        with mock.patch.object(ingame, "FAILED_PICTURE_WAIT", 2):
            code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertEqual(self.results()["tests"][0]["screenshots"], ["far away/as it failed.png"])
        self.assertIn("as it failed.png", text)

    def test_no_picture_of_a_failure_changes_nothing(self):
        self.recipe([{"name": "far away", "steps": [{"where": "MPM_Someone", "sitting": True, "wait": 0}]}])
        self.fake.answers["papyrus"] = lambda body: (200, {"called": True, "returned": 0})
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertEqual(self.results()["tests"][0]["screenshots"], [])
        self.assertEqual(text.count("FAILED"), 1, text)

    def test_a_crash_while_the_picture_is_taken_is_said(self):
        self.recipe([{"name": "far away", "steps": [{"where": "MPM_Someone", "sitting": True, "wait": 0}]}])
        self.fake.answers["papyrus"] = lambda body: (200, {"called": True, "returned": 0})

        def gone(db, *_):
            db.gone = "the game stopped answering: it may have crashed"
            raise ingame.Gone(db.gone)
        with mock.patch.object(ingame, "screenshot", gone):
            code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("  the game stopped answering: it may have crashed\n", text)

    def test_the_name_of_the_failure_picture_is_taken(self):
        self.recipe([{"name": "picture", "steps": [{"screenshot": "As it failed"}]}])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 2, text)
        self.assertIn("give this one another", text)

    def test_a_failed_where_says_where_they_are(self):
        self.recipe([{"name": "far away", "steps": [{"where": "MPM_Someone", "sitting": True, "wait": 0}]}])
        places = {"GetPositionX": 1107.4, "GetPositionY": 815.0, "GetPositionZ": 168.2}
        self.fake.answers["papyrus"] = lambda body: (200, {"called": True, "returned": places.get(body["function"], 0)})
        code, text = self.run_cli("moth")
        self.assertIn("not sitting (wanted sitting); at 1107, 815, 168", text)

    def test_a_refusal_before_the_tests_leaves_no_results(self):
        self.fake.state = {"playerLoaded": False}
        self.run_cli("moth")
        self.assertEqual(testrun.latest(self.builds), [])

    def test_a_screenshot_that_never_appears(self):
        self.recipe([{"name": "picture", "steps": [{"screenshot": "the moth"}]}])
        with mock.patch.object(ingame, "SCREENSHOT_WAIT", 0.2):
            code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn(self.shots, text)

    def test_papyrus_errors_from_our_mods_during_the_tests(self):
        def wait(body):
            with open(self.log, "a", encoding="cp1252") as f:
                f.write("[12/05/2026 - 08:01:00PM] error: Cannot call Foo() on a None object\n"
                        f"\tstack:\n\t\t[{PLUGIN} (FE045800)].MPM_Test.OnUpdate() - \"MPM_Test.psc\" Line 4\n"
                        "[12/05/2026 - 08:01:01PM] error: someone else's script\n")
            return 200, {"completed": True}
        self.fake.answers["wait"] = wait
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("1 error", text)
        self.assertIn("Cannot call Foo()", text)
        self.assertNotIn("someone else", text)

    # --- god mode ----------------------------------------------------------------------------------
    def god_mode(self, on: bool):
        """The pretend game's tgm: a switch, as the game's own, that says what it switched to."""
        state = {"on": on}

        def console(body):
            if body.get("command", "").strip().lower() == "tgm":
                state["on"] = not state["on"]
                return 200, {"completed": True, "lines": ["God Mode " + ("enabled." if state["on"] else "disabled.")]}
            return 200, {"completed": True, "lines": []}
        self.fake.answers["console"] = console
        return state

    def test_each_test_starts_with_god_mode_off(self):
        # 16 Dec: the console's tgm is a switch, and god mode stays on through a load. A test that failed
        # before its closing tgm left it on, so the next test's tgm turned it OFF: the player could die
        # in C7's fight and Ulpius never yielded. A test that sends tgm now starts with god mode off.
        state = self.god_mode(on=True)
        steps = [{"tool": "console", "args": {"command": "tgm", "capture": True},
                  "expect": {"lines.0": "God Mode enabled."}}]
        self.recipe([{"name": "fights", "steps": steps}, {"name": "fights again", "steps": steps}])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertIn("god mode was on", text)
        self.assertTrue(state["on"])        # the last test's own tgm, which it didn't switch back

    TGM_ON_AND_OFF = [{"tool": "console", "args": {"command": "tgm", "capture": True}},
                      {"tool": "console", "args": {"command": "coc riverwood; TGM", "capture": True}}]

    def test_god_mode_already_off_is_left_off_quietly(self):
        state = self.god_mode(on=False)
        self.recipe([{"name": "fights", "steps": self.TGM_ON_AND_OFF[:1]}])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertTrue(state["on"])        # the test's own tgm switched it on
        self.assertNotIn("god mode was on", text)
        self.assertNotIn("couldn't tell", text)
        tgms = [b for n, b in self.fake.calls if n == "console" and b.get("command") == "tgm"]
        self.assertEqual(len(tgms), 3)      # the kit's on and straight back off, then the test's own

    def test_a_test_that_never_sends_tgm_leaves_god_mode_alone(self):
        state = self.god_mode(on=True)      # the player may want it on: a test that doesn't use it doesn't touch it
        self.recipe([BOOK])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertTrue(state["on"])
        self.assertNotIn("tgm", [b.get("command") for n, b in self.fake.calls if n == "console"])

    def test_tgm_among_other_commands_counts(self):
        self.assertEqual(ingame.switches_used(self.TGM_ON_AND_OFF[1:]), ["tgm"])
        self.assertEqual(ingame.switches_used([{"tool": "console", "args": {"command": "tgmx"}}]), [])
        self.assertEqual(ingame.switches_used(BOOK["steps"]), [])
        self.assertEqual(ingame.switches_used([{"tool": "console", "args": {"command": "ToggleCollision"}}]), ["tcl"])

    def test_god_mode_unreadable_is_said_and_the_test_goes_on(self):
        self.fake.answers["console"] = lambda body: (200, {"completed": True, "lines": []})
        self.recipe([{"name": "fights", "steps": self.TGM_ON_AND_OFF[:1]}])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertIn("couldn't tell whether god mode is on", text)
        tgms = [b for n, b in self.fake.calls if n == "console" and b.get("command") == "tgm"]
        self.assertEqual(len(tgms), 2)      # the kit's one (never switched again on a guess), then the test's own

    # --- a step that loads a save -------------------------------------------------------------------
    def test_a_load_step_loads_as_a_test_save_does(self):
        # 23 Dec: a plain load stopped at the game's achievements question, and the test went on in the game it
        # had been in. load_save answers that question and waits until the player stands in the world.
        self.with_save_answers()
        self.recipe([{"name": "loads twice", "steps": [
            {"tool": "game", "args": {"action": "load", "name": "Save9_other"}, "expect": {"loaded": "Save9_other"}}]}],
            test_save="Save9_test")
        with mock.patch.object(ingame, "load_save", side_effect=lambda db, name: f"loaded the test save {name}") as load:
            code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertEqual([call.args[1] for call in load.call_args_list], ["Save9_test", "Save9_other"])
        self.assertIn("loaded the test save Save9_other", text)
        self.assertNotIn("load", [b.get("action") for n, b in self.fake.calls if n == "game"])

    def test_a_load_step_says_which_save(self):
        for args in ({"action": "load"}, {"action": "Load", "name": " "}):
            with self.subTest(args=args):
                self.recipe([{"name": "loads", "steps": [{"tool": "game", "args": args}]}])
                code, text = self.run_cli("moth")
                self.assertEqual(code, 2, text)
                self.assertIn("needs the save's \"name\"", text)

    def test_a_load_step_that_stops_at_a_question_fails_the_test(self):
        self.with_save_answers()
        self.recipe([{"name": "loads", "steps": [{"tool": "game", "args": {"action": "load", "name": "Save9_other"}}]}, BOOK])
        with mock.patch.object(ingame, "load_save", side_effect=ingame.Failed("stopped at the game's question")):
            code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("FAILED: stopped at the game's question", text)
        self.assertIn("1 passed, 1 failed", text)

    # --- the Papyrus log ----------------------------------------------------------------------------
    def logging(self, own_inis=True, **keys):
        folder = os.path.join(self.mo2.instance_dir, "profiles", "Mod Dev")
        write(os.path.join(folder, "settings.ini"), f"[General]\nLocalSettings={str(own_inis).lower()}\n")
        write(os.path.join(folder, "skyrimcustom.ini"), "[Papyrus]\n" + "".join(f"{k}={v}\n" for k, v in keys.items()))

    def test_a_log_that_is_off_is_not_called_clean(self):
        # 23 Dec: logging had been off for a week, the old log file was still there, and every run said
        # "no errors from our mods during the tests".
        for keys in ({}, {"bEnableLogging": 0, "bEnableTrace": 0}, {"bEnableLogging": 0, "bEnableTrace": 1}):
            with self.subTest(keys=keys):
                self.logging(**keys)
                code, text = self.run_cli("moth")
                self.assertEqual(code, 0, text)
                self.assertNotIn("no errors", text)
                self.assertIn("Papyrus log: logging is off in Mod Dev, so there may be errors", text)
                self.assertIn("papyrus-log on", text)

    def test_a_log_nobody_can_tell_about_is_not_called_clean_and_never_ends_the_run(self):
        on = dict(bEnableLogging=1)
        ini = os.path.join(self.mo2.instance_dir, "profiles", "Mod Dev", "skyrimcustom.ini")
        for case, why in (("shared inis", "shared inis"), ("a letter cp1252 doesn't have", "codec")):
            with self.subTest(case=case):
                self.logging(own_inis=case != "shared inis", **on)
                if case != "shared inis":
                    write(ini, b"[Papyrus]\nbEnableLogging=1\n; \x81\n")
                code, text = self.run_cli("moth")
                self.assertEqual(code, 0, text)
                self.assertIn("2 passed, 0 failed", text)
                self.assertIn("can't tell whether logging is on", text)
                self.assertIn(why, text)
                self.assertNotIn("no errors", text)

    def test_a_log_that_is_on_and_has_no_errors(self):
        self.logging(bEnableLogging=1, bEnableTrace=1, bLoadDebugInformation=1)
        code, text = self.run_cli("moth")
        self.assertIn("Papyrus log: no errors from our mods during the tests.", text)

    # --- the game's other switches -------------------------------------------------------------------
    SWITCHES = {"tcl": ("Collision -> On", "Collision -> Off"), "tgm": ("God Mode disabled.", "God Mode enabled."),
                "tcai": ("All Combat AI processing is On", "All Combat AI processing is Off"),
                "tdetect": ("AI Detection is  On", "AI Detection is  Off")}

    def switches(self, *switched):
        """The pretend game's switches, each answering as the game's own does. switched: those not as usual."""
        state = {name: name in switched for name in self.SWITCHES}

        def console(body):
            lines = []
            for name in str(body.get("command")).lower().split(";"):
                if name.strip() in state:
                    state[name.strip()] = not state[name.strip()]
                    lines.append(self.SWITCHES[name.strip()][state[name.strip()]])
            return 200, {"completed": True, "lines": lines}
        self.fake.answers["console"] = console
        return state

    def test_each_test_starts_with_the_switches_it_uses_as_usual(self):
        # 23 Dec: a test failed between its two tcl. The player walked through walls from then on, so in the
        # next tests no trigger box noticed them.
        for name, (_, switched) in self.SWITCHES.items():
            with self.subTest(switch=name):
                state = self.switches(name)
                self.recipe([{"name": "flies", "steps": [
                    {"tool": "console", "args": {"command": name, "capture": True}, "expect": {"lines.0": switched}},
                    {"tool": "console", "args": {"command": name, "capture": True}}]}])
                code, text = self.run_cli("moth")
                self.assertEqual(code, 0, text)
                self.assertIn("left on by an earlier test" if name == "tgm" else "left off by an earlier test", text)
                self.assertFalse(state[name])

    def test_a_failed_test_leaves_its_switches_as_usual(self):
        state = self.switches()
        fails = {"tool": "inspect", "args": {"kind": "refs"}, "expect": {"count": 99}}
        self.recipe([{"name": "flies", "steps": [{"tool": "console", "args": {"command": "tcl; tgm"}}, fails]}, BOOK])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertEqual(state, dict.fromkeys(self.SWITCHES, False))
        self.assertIn("collision was off (left off by an earlier test", text.split("read the book")[1])

    def test_the_last_test_leaves_its_switches_as_usual_too(self):
        state = self.switches()
        fails = {"tool": "inspect", "args": {"kind": "refs"}, "expect": {"count": 99}}
        self.recipe([{"name": "flies", "steps": [{"tool": "console", "args": {"command": "tcl"}}, fails]}])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertFalse(state["tcl"])

    def test_a_busy_game_at_the_end_never_ends_the_run(self):
        db = ingame.DevBench("http://127.0.0.1:9")
        db.switched.add("tcl")
        for trouble in (ingame.Busy("a message box is open"), ingame.Gone("it may have crashed"), ingame.Failed("no")):
            with self.subTest(trouble=trouble), mock.patch.object(db, "tool", side_effect=trouble), \
                    contextlib.redirect_stdout(io.StringIO()) as said:
                ingame.switches_at_the_end(db)
                self.assertIn(str(trouble), said.getvalue())

    def world(self, *off):
        """A pretend world: console and Papyrus switch things off and on, and can say so. off: what is off from the start."""
        state = set(off)

        def switch(what, name):
            (state.add if name.startswith("disable") else state.discard)(what.lower())

        def console(body):
            what, _, name = str(body["command"]).lower().replace('"', "").rpartition(".")
            switch(what, name)
            return 200, {"completed": True, "lines": []}

        def papyrus(body):
            what = str((body.get("self") or {}).get("form")).lower().removeprefix("0x")
            if body["function"] == "IsDisabled":
                return 200, {"called": True, "returned": what in state}
            switch(what, body["function"].lower())
            return 200, {"called": True, "returned": None}
        self.fake.answers.update(console=console, papyrus=papyrus)
        return state

    def test_what_a_test_switched_off_is_on_again_for_the_next(self):
        # 1 Jan 2027: a test switched Jodanya off, and in the next two she never came to her door. A load doesn't put it back.
        seen = []
        for off in ({"tool": "console", "args": {"command": "Jodanya.disable"}}, {"tool": "console", "args": {"command": '"0010716E".disable'}},
                    {"tool": "papyrus", "args": {"action": "call", "script": "ObjectReference", "function": "Disable", "self": {"form": "Jodanya"}}}):
            with self.subTest(step=off):
                state = self.world()
                self.fake.answers["inspect"] = lambda body, state=state: (
                    (200, self.fake.state) if body.get("kind") == "state" else
                    (body.get("radius") == 77 and seen.append(set(state)), (200, {"count": 2, "refs": []}))[1])
                seen.clear()
                look = {"tool": "inspect", "args": {"kind": "refs", "radius": 77}}      # 77: the test's own look, not the kit's
                self.recipe([{"name": "first", "steps": [off, look]}, {"name": "second", "steps": [look]}])
                code, text = self.run_cli("moth")
                self.assertEqual(code, 0, text)
                self.assertEqual([len(s) for s in seen], [1, 0], text)

    def test_what_the_last_test_switched_off_is_on_again_too(self):
        state = self.world()
        self.recipe([{"name": "only", "steps": [{"tool": "console", "args": {"command": "Jodanya.disable"}}]}])
        code, text = self.run_cli("moth")
        self.assertEqual((code, state), (0, set()), text)

    def test_what_was_off_before_stays_off(self):
        state = self.world("lurker")
        off = [{"tool": "console", "args": {"command": "Lurker.disable"}}]
        self.recipe([{"name": "first", "steps": off}, {"name": "second", "steps": off}])
        code, text = self.run_cli("moth")
        self.assertEqual((code, state), (0, {"lurker"}), text)

    def test_what_the_quest_switched_on_itself_isnt_switched_on_again(self):
        # Hermaeus Mora is off until the quest calls him; the test switches him off while he is there.
        state = self.world("mora")
        step = {"tool": "console", "args": {"command": "Mora.disable"}}
        db = ingame.DevBench(self.fake.url)
        at_start = ingame.on_at_the_start(db, [step])
        state.clear()           # the quest
        ingame.remember_what_is_off(db, step["tool"], step["args"], at_start)
        self.assertEqual(db.off, set())

    def test_a_failed_test_leaves_nothing_switched_off(self):
        state = self.world()
        fails = {"tool": "inspect", "args": {"kind": "refs"}, "expect": {"count": 99}}
        self.recipe([{"name": "fails", "steps": [{"tool": "console", "args": {"command": "Jodanya.disable"}}, fails]}, BOOK])
        code, text = self.run_cli("moth")
        self.assertEqual((code, state), (1, set()), text)

    def test_a_busy_game_is_asked_once_and_the_rest_waits_for_the_next_try(self):
        db = ingame.DevBench("http://127.0.0.1:9")
        db.off |= {"Jodanya", "Luna"}
        with mock.patch.object(db, "tool", side_effect=ingame.Busy("a message box is open")) as tool, \
                contextlib.redirect_stdout(io.StringIO()) as said:
            ingame.switch_on_again(db)
        self.assertEqual((tool.call_count, db.off), (1, {"Jodanya", "Luna"}))
        self.assertIn("a message box is open", said.getvalue())
        frozen = ingame.Busy("its frames stand still")
        frozen.frozen = True
        with mock.patch.object(db, "tool", side_effect=frozen), self.assertRaises(ingame.Busy):
            ingame.switch_on_again(db)

    def test_what_stays_off_is_tried_again(self):
        db = ingame.DevBench("http://127.0.0.1:9")
        db.off.add("Jodanya")
        with mock.patch.object(db, "tool", return_value={"returned": True}), contextlib.redirect_stdout(io.StringIO()) as said:
            ingame.switch_on_again(db)
        self.assertEqual(db.off, {"Jodanya"})
        self.assertIn("may still be switched off", said.getvalue())

    def test_a_game_started_again_has_nothing_switched_off(self):
        db = ingame.DevBench(self.fake.url)
        db.off.add("Jodanya")
        with contextlib.redirect_stdout(io.StringIO()):
            ingame.started_again(db)
        self.assertEqual(db.off, set())

    def test_what_switches_something_off(self):
        def of(command):
            return ingame.turned_off_or_on("console", {"command": command})
        self.assertEqual(of('Luna.disable; "000844b7".Enable'), [("Luna", True), ("0x000844B7", False)])
        for other in ("player.moveto Luna.x", "set disable to 1", "Luna.disableplayercontrols", "disable"):
            self.assertEqual(of(other), [], other)
        self.assertEqual(ingame.turned_off_or_on("papyrus", {"action": "call", "function": "Disable", "self": "selected"}), [])

    def test_only_switches_the_failed_test_really_sent_are_looked_at(self):
        self.switches()
        fails = {"tool": "inspect", "args": {"kind": "refs"}, "expect": {"count": 99}}
        self.recipe([{"name": "flies", "steps": [fails, {"tool": "console", "args": {"command": "tcl"}}]}, BOOK])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertEqual([b.get("command") for n, b in self.fake.calls if n == "console"], ["tcl", "tcl"])    # at its start

    def test_a_switch_that_could_not_be_read_is_looked_at_again_before_the_next_test(self):
        # DevBench gave up on the first tcl (504), but the game carried it out later.
        state = self.switches()
        console = self.fake.answers["console"]
        fails = {"tool": "inspect", "args": {"kind": "refs"}, "expect": {"count": 99}}
        late = {"left": 1}

        def gives_up_once(body):
            answer = console(body)
            if len([1 for n, _ in self.fake.calls if n == "console"]) == 4 and late["left"]:   # the first look before "again"
                late["left"] = 0
                return 504, {"error": "main-thread task did not start within 5000ms"}
            return answer
        self.fake.answers["console"] = gives_up_once
        self.recipe([{"name": "flies", "steps": [{"tool": "console", "args": {"command": "tcl"}}, fails]},
                     dict(BOOK, name="again"), dict(BOOK, name="and again")])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("couldn't tell whether collision is on", text)
        self.assertFalse(state["tcl"])

    def test_a_test_that_never_uses_a_switch_leaves_it_alone(self):
        state = self.switches("tcl", "tcai")
        self.recipe([BOOK])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertTrue(state["tcl"] and state["tcai"])
        self.assertNotIn("console", self.fake.tools_called())

    # --- recipes -----------------------------------------------------------------------------------
    # --- starting each test from a save ----------------------------------------------------------
    def test_each_test_starts_from_the_test_save(self):
        # In a new game made with coc, our Run Once quest didn't start again after resetquest
        # (8 Dec): each test loads the same save first, so every test finds the quest as the save has it.
        self.with_save_answers()
        self.recipe([MOTHS, BOOK], test_save="Save9_test")
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        loads = [b for n, b in self.fake.calls if n == "game" and b.get("action") == "load"]
        self.assertEqual(loads, [{"action": "load", "name": "Save9_test"}] * 2)
        names = [n if b.get("action") != "load" else "load" for n, b in self.fake.calls]
        self.assertLess(names.index("load"), names.index("wait"))         # before the test's own steps
        consoles = [b["command"] for n, b in self.fake.calls if n == "console"]
        self.assertIn("epc", consoles)                                     # controls on after the load
        self.assertIn("Save9_test", text)

    def test_with_a_test_save_the_game_may_be_at_its_main_menu(self):
        self.with_save_answers()
        self.fake.state = {"playerLoaded": False}
        loaded = []
        self.fake.answers["game"] = lambda body: (404, {"error": "unknown"}) if body.get("action") != "load" else             (loaded.append(1), self.fake.state.update(playerLoaded=True), (200, {"queued": True}))[-1]
        self.recipe([BOOK], test_save="Save9_test")
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertEqual(loaded, [1])

    def test_no_test_save_loads_nothing(self):
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        self.assertNotIn("load", [b.get("action") for n, b in self.fake.calls if n == "game"])

    def test_a_test_save_that_asks_a_question(self):
        # a save made with a plugin that is off now stops at the game's "missing content" question
        self.with_save_answers()

        def menu(body):
            if body.get("action") == "describe":
                return 200, {"messageBoxOpen": True, "bodyText": "This save relies on missing content.\n\nTest.esp",
                             "buttons": ["Yes", "No"]}
            return 200, {"messageBoxOpen": True, "openMenus": ["Main Menu", "MessageBoxMenu"]}
        self.fake.answers["menu"] = menu
        self.recipe([BOOK], test_save="Save9_test")
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("missing content", text)
        menus = [b for n, b in self.fake.calls if n == "menu"]
        self.assertNotIn("readBook", json.dumps(menus))
        # Wasarion's rule: always No; Yes opens the game's mod shop (Creations), which we never use
        self.assertIn({"action": "accept", "index": 1}, menus)
        self.assertNotIn({"action": "accept", "index": 0}, menus)

    def test_the_achievements_question_is_answered_yes(self):
        # 9 Dec: a test save made by mpm test-save stops at "Creations are currently loaded. Note:
        # Achievements are disabled. Do you wish to continue loading this save?". Yes only goes on
        # loading (No cancels it); Wasarion: "Change the rule", for this question only
        self.with_save_answers()
        state = {"open": True}

        def menu(body):
            if body.get("action") == "accept":
                state["open"] = False
                return 200, {"accepted": True}
            if body.get("action") == "describe":
                return 200, {"messageBoxOpen": True, "buttons": ["Yes", "No"], "bodyText":
                             "Creations are currently loaded. Note: Achievements are disabled. "
                             "Do you wish to continue loading this save?"}
            if state["open"]:
                return 200, {"messageBoxOpen": True, "openMenus": ["Loading Menu", "MessageBoxMenu"]}
            return 200, {"messageBoxOpen": False, "openMenus": ["HUD Menu"]}
        self.fake.answers["menu"] = menu
        self.recipe([BOOK], test_save="Save9_test")
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        menus = [b for n, b in self.fake.calls if n == "menu"]
        self.assertIn({"action": "accept", "index": 0}, menus)        # Yes
        self.assertNotIn({"action": "accept", "index": 1}, menus)

    ACHIEVEMENTS = ("Creations are currently loaded. Note: Achievements are disabled. Do you wish to continue "
                    "loading this save?")

    def a_box_while_loading(self, says, seconds=2.0):
        """Runs the mod's one test; from the load on a message box is open for as long as says() gives something:
        its text, or "" for a box without one. Returns the exit code, what was printed, and the buttons pressed."""
        self.with_save_answers()
        loading = lambda: any(n == "game" and b.get("action") == "load" for n, b in self.fake.calls)

        def menu(body):
            if body.get("action") == "accept":
                return 200, {"accepted": True}
            text = says(body) if loading() else None
            if body.get("action") == "describe":
                return 200, {"messageBoxOpen": True, "buttons": ["Yes", "No"], **({"bodyText": text} if text else {})}
            return 200, {"messageBoxOpen": text is not None, "openMenus": ["HUD Menu"] + ["MessageBoxMenu"] * (text is not None)}
        self.fake.answers["menu"] = menu
        self.recipe([BOOK], test_save="Save9_test")
        with mock.patch.object(ingame, "SAVE_LOAD_SECONDS", seconds), mock.patch.object(ingame, "LOAD_POLL", 0.02):
            code, text = self.run_cli("moth")
        return code, text, [b["index"] for n, b in self.fake.calls if n == "menu" and b.get("action") == "accept"]

    def test_a_box_that_is_just_opening_or_closing_is_no_question(self):
        """22 Dec, in the game: the look after the kit's Yes met the box as it closed, without a text any more, and
        the test failed with "stopped at the game's question: 'a question'"."""
        looks = ["", self.ACHIEVEMENTS, ""]

        def says(body):
            if body.get("action") == "describe":
                return looks.pop(0)
            return looks[0] if looks else None
        code, text, pressed = self.a_box_while_loading(says)
        self.assertEqual(code, 0, text)
        self.assertEqual(pressed, [0])

    def test_a_box_that_never_gets_a_text_is_answered_no(self):
        """Left open, it would stop every load after this one too."""
        with mock.patch.object(ingame, "BOX_SECONDS", 0.1):
            code, text, pressed = self.a_box_while_loading(lambda body: "")
        self.assertEqual(code, 1, text)
        self.assertIn("a message box without a text", text)
        self.assertEqual(pressed, [1])

    def test_a_question_that_stays_open_after_the_yes_ends_at_the_time_limit(self):
        code, text, pressed = self.a_box_while_loading(lambda body: self.ACHIEVEMENTS, seconds=0.5)
        self.assertEqual(code, 1, text)
        self.assertIn("a message box is open: 'Creations are currently loaded", text)
        self.assertEqual(set(pressed), {0})

    def test_a_question_that_only_looks_like_it_is_still_no(self):
        # the missing-content question stays No, even if it mentions achievements
        self.with_save_answers()

        def menu(body):
            if body.get("action") == "describe":
                return 200, {"messageBoxOpen": True, "buttons": ["Yes", "No"], "bodyText":
                             "This save relies on missing content. Achievements are disabled. Continue?"}
            return 200, {"messageBoxOpen": True, "openMenus": ["Main Menu", "MessageBoxMenu"]}
        self.fake.answers["menu"] = menu
        self.recipe([BOOK], test_save="Save9_test")
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        menus = [b for n, b in self.fake.calls if n == "menu"]
        self.assertNotIn({"action": "accept", "index": 0}, menus)

    def test_a_test_save_that_never_loads(self):
        self.with_save_answers()
        self.fake.answers["menu"] = lambda body: (200, {"messageBoxOpen": False, "openMenus": ["Main Menu"]})
        self.recipe([BOOK], test_save="Save9_test")
        with mock.patch.object(ingame, "SAVE_LOAD_SECONDS", 0.5):
            code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("main menu", text)

    def test_a_conversation_that_keeps_opening_fails_the_test_and_loads_nothing(self):
        # 9 Dec: a load on top of an open conversation broke every force-greet until the game restarted
        self.with_save_answers()
        self.fake.answers["menu"] = lambda body: (200, {"messageBoxOpen": False,
                                                        "openMenus": ["HUD Menu", "Dialogue Menu"]})
        self.recipe([BOOK], test_save="Save9_test")
        with mock.patch.object(ingame, "LOAD_CLOSE_WAIT", 0.2):
            code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        self.assertIn("a conversation keeps opening", text)
        self.assertIn("Restart the game", text)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("load", [b.get("action") for n, b in self.fake.calls if n == "game"])
        self.assertNotIn("readBook", json.dumps([b for n, b in self.fake.calls if n == "menu"]))

    def test_a_test_save_must_be_a_name(self):
        for bad in (3, "", ["Save9"]):
            with self.subTest(bad=bad):
                self.recipe([BOOK], test_save=bad)
                code, text = self.run_cli("moth", "--list")
                self.assertEqual(code, 2, text)
                self.assertIn("test_save", text)

    def test_no_tests(self):
        self.recipe([], build=[{"name": "x", "run": ["x"]}])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 2, text)
        self.assertIn("\"tests\"", text)

    def test_never_saves(self):
        for step in ({"tool": "game", "args": {"action": "save", "name": "x"}},
                     {"tool": "game", "args": {"action": "delete", "name": "x"}},
                     {"tool": "console", "args": {"command": "save mytest"}},
                     {"tool": "console", "args": {"command": "  QS"}},
                     {"tool": "recordings", "args": {"action": "delete", "file": "x"}}):
            with self.subTest(step=step):
                self.fake.calls.clear()
                self.recipe([{"name": "bad", "steps": [step]}])
                code, text = self.run_cli("moth")
                self.assertEqual(code, 2, text)
                self.assertEqual(self.fake.calls, [])

    def test_bad_tests_are_refused(self):
        bad = [
            [{"steps": []}],                                                    # no name
            [{"name": "x"}],                                                    # no steps
            [{"name": "x", "steps": [{"what": 1}]}],                            # no tool and no screenshot
            [{"name": "x", "steps": [{"tool": "wait", "expect": {"a": "~1"}}]}],   # unknown comparison
            [{"name": "x", "forms": {"f": ["only a plugin"]}, "steps": []}],    # a form needs plugin and ID
            [{"name": "x", "steps": [{"tool": "wait", "args": {"f": "{nothing}"}}]}],  # no such form
            [{"name": "x", "steps": [{"talk": "{nobody}"}]}],                   # no such form to talk to
            [BOOK, BOOK],                                                        # the same name twice
        ]
        for tests in bad:
            with self.subTest(tests=tests):
                self.recipe(tests)
                code, text = self.run_cli("moth", "--list")
                self.assertEqual(code, 2, text)
                self.assertIn("mod.json", text)

    # --- the files a test changes (mpm/testfiles.py) -------------------------------------------------------
    def game_writes_the_ini(self):
        """The pretend game changes the profile's Skyrim.ini when a console step runs, as a setting would."""
        ini = os.path.join(self.mo2.instance_dir, "profiles", "Mod Dev", "Skyrim.ini")
        with open(ini, "rb") as f:
            before = f.read()

        def console(body):
            with open(ini, "ab") as f:
                f.write(b"[General]\nbAlwaysActive=1\n")
            return 200, {"completed": True, "lines": []}
        self.fake.answers["console"] = console
        return ini, before

    def test_the_files_a_test_changes_are_put_back(self):
        ini, before = self.game_writes_the_ini()
        step = {"tool": "console", "args": {"command": "setini \"bAlwaysActive:General\" 1", "capture": True}}
        self.recipe([{"name": "sets an ini", "steps": [step]}], test_files=["{profile}/Skyrim.ini"])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 0, text)
        with open(ini, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertIn("Backed up 1 file(s)", text)
        self.assertIn("Put back 1 file(s)", text)
        self.assertTrue(text.strip().splitlines()[-1].startswith("1 passed, 0 failed"), text)

    def test_the_files_are_put_back_after_a_failed_test(self):
        ini, before = self.game_writes_the_ini()
        steps = [{"tool": "console", "args": {"command": "setini \"bAlwaysActive:General\" 1", "capture": True}},
                 {"tool": "inspect", "args": {"kind": "refs"}, "expect": {"count": "==0"}}]
        self.recipe([{"name": "fails", "steps": steps}], test_files=["{profile}/Skyrim.ini"])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 1, text)
        with open(ini, "rb") as f:
            self.assertEqual(f.read(), before)

    def stopped_run_with_a_file_in_use(self, stopped):
        """A test changes the ini, then the run stops with `stopped`. Returns the exit code and what was printed
        when the file could be put back, and when it couldn't (it was in use)."""
        from mpm import testfiles
        ini = os.path.join(self.mo2.instance_dir, "profiles", "Mod Dev", "Skyrim.ini")
        self.recipe([BOOK], test_files=["{profile}/Skyrim.ini"])

        def run_test(*args):
            write(ini, "[General]\nbAlwaysActive=1\n")
            raise stopped
        with mock.patch.object(ingame, "run_test", side_effect=run_test):
            fine = self.run_cli("moth")
            with mock.patch.object(testfiles, "_put", side_effect=PermissionError("the file is in use")):
                return fine, self.run_cli("moth")

    def test_a_file_not_put_back_shows_in_the_exit_code_of_a_busy_run(self):
        from mpm import gate
        (code, text), (code_in_use, text_in_use) = self.stopped_run_with_a_file_in_use(gate.Busy("the game is loading"))
        self.assertEqual(code, 3, text)                 # all put back: the code says the game was busy
        self.assertEqual(code_in_use, 1, text_in_use)   # a file not put back outranks it
        self.assertIn("NOT put back", text_in_use)

    def test_a_file_not_put_back_shows_in_the_exit_code_of_a_refused_run(self):
        (code, text), (code_in_use, text_in_use) = self.stopped_run_with_a_file_in_use(ingame.Refused("not like this"))
        self.assertEqual(code, 2, text)
        self.assertEqual(code_in_use, 1, text_in_use)
        self.assertIn("NOT put back", text_in_use)

    def test_a_save_is_never_a_test_file(self):
        self.recipe([BOOK], test_files=["{profile}/saves/MPM_C-Glade.ess"])
        code, text = self.run_cli("moth")
        self.assertEqual(code, 2, text)
        self.assertIn("save", text)
        self.assertNotIn("menu", self.fake.tools_called())

    def test_restore_with_nothing_to_put_back(self):
        code, text = self.run_cli("--restore")
        self.assertEqual(code, 0, text)
        self.assertIn("Nothing to put back", text)

    def test_restore_puts_back_a_stopped_runs_files_only_with_force(self):
        # before 14 Dec --restore put the file back at once; a killed run's backup may be days old, so now it
        # shows what it would replace, and --force does it (keeping a copy of what it replaces)
        from mpm import testfiles
        ini = os.path.join(self.mo2.instance_dir, "profiles", "Mod Dev", "Skyrim.ini")
        with open(ini, "rb") as f:
            before = f.read()
        journals = os.path.join(self.builds, testfiles.FOLDER)
        testfiles.Guard.start(journals, [ini], "mpm test moth")     # and the run was killed before it ended
        write(ini, "[General]\nbAlwaysActive=1\n")
        with open(ini, "rb") as f:
            changed = f.read()
        with mock.patch.object(testfiles, "_alive", return_value=False):
            code, text = self.run_cli("--restore")
            self.assertEqual(code, 1, text)
            self.assertIn("mpm test moth", text)
            self.assertIn("bAlwaysActive=1", text)
            self.assertIn("--restore --force", text)
            with open(ini, "rb") as f:
                self.assertEqual(f.read(), changed)             # nothing was changed
            code, text = self.run_cli("--restore", "--force")
        self.assertEqual(code, 0, text)
        with open(ini, "rb") as f:
            self.assertEqual(f.read(), before)
        [journal] = os.listdir(journals)                            # what it replaced is kept, and it says where
        self.assertIn(os.path.join(journals, journal), text)

    def test_a_mod_is_needed_without_restore(self):
        code, text = self.run_cli()
        self.assertEqual(code, 2, text)
        self.assertIn("which mod", text)


class OpenMenus:
    """What the pretend game's menus do around a load: `menus` are open; a close closes that menu, but
    the first `reopens` closes of the Dialogue Menu don't last (someone with a force-greet package walks
    up and talks again, 9 Dec). A load closes every menu, as the game does."""

    def __init__(self, fake, menus, reopens=0):
        self.fake, self.open, self.reopens = fake, list(menus), reopens
        fake.answers["menu"] = self.menu
        fake.answers["game"] = self.game
        fake.answers["console"] = lambda body: (200, {"queued": True})

    def menu(self, body):
        if body.get("action") == "close":
            name = body.get("name")
            if name == ingame.DIALOGUE and self.reopens > 0:
                self.reopens -= 1               # closed, and open again before the kit looks
            elif name in self.open:
                self.open.remove(name)
            return 200, {"queued": True}
        return 200, {"messageBoxOpen": False, "openMenus": ["HUD Menu"] + self.open}

    def game(self, body):
        if body.get("action") == "load":
            self.open = []
        return 200, {"queued": True}

    def sent(self):
        """The calls that matter here, in order: "list", "close <menu>", "load"."""
        short = []
        for name, body in self.fake.calls:
            if name == "menu" and body.get("action") == "close":
                short.append("close " + body["name"])
            elif name == "menu" and body.get("action") == "list":
                short.append("list")
            elif name == "game" and body.get("action") == "load":
                short.append("load")
        return short


class LoadWithAMenuOpen(unittest.TestCase):
    """9 Dec, Main Quest: a test ended with someone's conversation open, the next test loaded its save
    on top of the open Dialogue Menu, and from then on every force-greet in that game session was broken
    (they walked up to about 300 units and never spoke) until the game was restarted."""

    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.db = ingame.DevBench(self.fake.url, timeout=5)

    def load(self, menus, reopens=0):
        game = OpenMenus(self.fake, menus, reopens)
        with mock.patch.object(ingame, "SAVE_LOAD_SECONDS", 0.2), mock.patch.object(ingame, "LOAD_CLOSE_WAIT", 0.3):
            return game, ingame.load_save(self.db, "MPM_C-Glade")

    def test_an_open_conversation_is_closed_before_the_load(self):
        game, shown = self.load([ingame.DIALOGUE])
        sent = game.sent()
        # it looks, closes, looks again (closed), and the load is the very next call
        self.assertEqual(sent[:4], ["list", "close Dialogue Menu", "list", "load"], sent)
        self.assertEqual(sent.count("load"), 1)
        self.assertIn("MPM_C-Glade", shown)
        self.assertIn("Dialogue Menu", shown)       # the output says it had to close one

    def test_a_conversation_that_opens_again_is_closed_again(self):
        game, shown = self.load([ingame.DIALOGUE], reopens=1)
        sent = game.sent()
        self.assertEqual(sent.count("close Dialogue Menu"), 2, sent)
        self.assertEqual(sent.count("load"), 1, sent)
        before_load = sent[:sent.index("load")]
        self.assertEqual(before_load[-2:], ["close Dialogue Menu", "list"], sent)    # closed, checked, loaded

    def test_a_conversation_that_keeps_opening_stops_the_load(self):
        with self.assertRaises(ingame.Failed) as caught:
            self.load([ingame.DIALOGUE], reopens=99)
        text = str(caught.exception)
        self.assertIn("a conversation keeps opening", text)
        self.assertIn("MPM_C-Glade", text)
        self.assertIn("Restart the game", text)
        calls = [(n, b.get("action")) for n, b in self.fake.calls]
        self.assertNotIn(("game", "load"), calls)                                   # no load on top of it
        self.assertEqual(calls.count(("menu", "close")), ingame.LOAD_CLOSE_TRIES)   # a few tries, not forever
        self.assertNotIn("console", self.fake.tools_called())

    def test_with_no_conversation_it_loads_exactly_as_before(self):
        game, shown = self.load([])
        sent = game.sent()
        self.assertEqual(sent[:2], ["list", "load"], sent)      # one look, then the load
        self.assertNotIn("close", " ".join(sent))
        self.assertEqual(shown, "loaded the test save MPM_C-Glade")
        self.assertEqual([b["command"] for n, b in self.fake.calls if n == "console"], ["epc", *ingame.NO_AUTOSAVES])

    def test_a_tutorial_popup_is_closed_before_the_load_too(self):
        # 9 Dec: a Tutorial Menu popup paused the game, and a test with it
        game, shown = self.load(["Tutorial Menu"])
        sent = game.sent()
        self.assertEqual(sent[:4], ["list", "close Tutorial Menu", "list", "load"], sent)
        self.assertIn("Tutorial Menu", shown)

    def test_a_conversation_and_a_tutorial_popup_are_both_closed(self):
        game, shown = self.load([ingame.DIALOGUE, "Tutorial Menu"], reopens=1)
        sent = game.sent()
        before_load = sent[:sent.index("load")]
        self.assertEqual(before_load.count("close Tutorial Menu"), 1, sent)     # it stayed closed: not asked twice
        self.assertEqual(before_load.count("close Dialogue Menu"), 2, sent)
        self.assertEqual(before_load[-1], "list", sent)

    def test_a_tutorial_popup_that_stays_open_stops_the_load_without_blaming_a_conversation(self):
        game = OpenMenus(self.fake, ["Tutorial Menu"])
        self.fake.answers["menu"] = lambda body: (200, {"messageBoxOpen": False,
                                                        "openMenus": ["HUD Menu", "Tutorial Menu"]})
        with mock.patch.object(ingame, "LOAD_CLOSE_WAIT", 0.2), self.assertRaises(ingame.Failed) as caught:
            ingame.load_save(self.db, "MPM_C-Glade")
        text = str(caught.exception)
        self.assertIn("Tutorial Menu", text)
        self.assertNotIn("conversation", text)
        self.assertNotIn("load", game.sent())

    def test_other_menus_are_left_alone(self):
        # the main menu (a load from there must still work), the pause menu a player loads from,
        # the Loading Menu and a message box are not the kit's to close
        for menu in ("Main Menu", "Journal Menu", "Loading Menu", "MessageBoxMenu"):
            with self.subTest(menu):
                self.fake.calls.clear()
                game, shown = self.load([menu])
                self.assertEqual(game.sent()[:2], ["list", "load"])
                self.assertEqual(shown, "loaded the test save MPM_C-Glade")


class FolderNames(unittest.TestCase):
    def test_a_test_name_windows_cant_use_as_a_folder(self):
        # "10c greeting: Jonna greets" stopped mpm test at its first screenshot (6 Dec, WinError 267)
        self.assertEqual(ingame.folder_name("10c greeting: Jonna greets"), "10c greeting - Jonna greets")
        self.assertEqual(ingame.folder_name('a/b\\c*d?e"f<g>h|i'), "a-b-c-d-e-f-g-h-i")
        self.assertEqual(ingame.folder_name("ends with a dot."), "ends with a dot")
        self.assertEqual(ingame.folder_name("opens"), "opens")


class Expect(unittest.TestCase):
    def test_comparisons(self):
        value = {"count": 3, "refs": [{"name": "Duskwing Moth"}], "ok": True}
        self.assertTrue(ingame.check(value, "count", ">=1")[0])
        self.assertFalse(ingame.check(value, "count", "<3")[0])
        self.assertTrue(ingame.check(value, "count", 3)[0])
        self.assertTrue(ingame.check(value, "refs.0.name", "Duskwing Moth")[0])
        self.assertTrue(ingame.check(value, "ok", True)[0])
        found, shown = ingame.check(value, "refs.4.name", "x")
        self.assertFalse(found)
        self.assertIn("missing", shown)


class Settings(unittest.TestCase):
    def test_devbench_address(self):
        self.assertEqual(config.load(os.path.join(tempfile.mkdtemp(), "none.json"), env={}).devbench, ingame.DEFAULT_URL)
        self.assertEqual(config.load(os.path.join(tempfile.mkdtemp(), "none.json"),
                                     env={"MPM_DEVBENCH": "http://127.0.0.1:8921"}).devbench, "http://127.0.0.1:8921")

    def test_screenshot_folder_from_the_profiles_skyrim_ini(self):
        m = mo2_instance()
        write(os.path.join(m.instance_dir, "profiles", "Mod Dev", "Skyrim.ini"),
              "[Display]\nsScreenShotBaseName=X:\\Shots\\Step-SkyrimSE\n")
        self.assertEqual(ingame.screenshot_dir(config.Config(game_dir="G:\\Game"), m), "X:\\Shots")
        write(os.path.join(m.instance_dir, "profiles", "Mod Dev", "Skyrim.ini"), "[Display]\n")
        self.assertEqual(ingame.screenshot_dir(config.Config(game_dir="G:\\Game"), m), "G:\\Game")


if __name__ == "__main__":
    unittest.main()
