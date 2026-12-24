"""When a test of `mpm test` fails, the quest doctor is asked at once (mpm/doctor_on_failure.py): before the
kit closes the menus the test left open, and before the next test loads a save.

The game is a pretend DevBench on 127.0.0.1 (never a real game): the quest, the console's sqv lines and the
actors come from the quest doctor's own pretend game (tests/test_quest_doctor.py, FakeGame), and around it
is what `mpm test` asks: the frame counter, the open menus, console commands. So the kit's real DevBench
client and its real safety gate (mpm/gate.py) are used. Made-up records only."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, doctor_on_failure, gate, ingame, mo2sync, papyrus_log, quest_doctor  # noqa: E402
from helpers import run_mpm, serve, short_waits_for_a_pretend_game, write  # noqa: E402
from test_ingame import mo2_instance  # noqa: E402
from test_quest_doctor import LUNA_REF, P, FakeGame, fk, make_mod  # noqa: E402


def setUpModule():
    short_waits_for_a_pretend_game()


# A step that only reads, names the quest, and fails: stage 30 isn't done in the pretend game.
STUCK = {"tool": "papyrus", "expect": {"returned": True},
         "args": {"action": "call", "script": "Quest", "function": "GetStageDone", "self": {"form": "MPM_TQ_Quest"},
                  "args": [30]}}
NO_QUEST = {"tool": "wait", "args": {"ms": 10}, "expect": {"completed": False}}     # fails, and names no quest
FINE = {"tool": "wait", "args": {"ms": 10}, "expect": {"completed": True}}
FAILS = {"name": "the dusk scene", "steps": [STUCK]}
PASSES = {"name": "a pause", "steps": [FINE]}

# A second quest with stages and objectives, so the mod's quest can't be decided.
OTHER_STAGED = f"""FormKey: {fk(0x900)}
EditorID: MPM_TQ_Other
Stages:
- Index: 10
Objectives:
- Index: 10
"""


def b5_stall() -> FakeGame:
    """B5's stall (8 Dec): the dusk scene runs, its first line waits, and Luna, who says it, sits."""
    return FakeGame(scenes={"MPM_TQ_DuskScene": (True, set())},
                    actors={LUNA_REF: {"name": "Luna", "sit": 3, "package": "MPM_TQ_LunaSandbox"},
                            "0xFE000803": {"name": "Solvig"}})


class PretendGame:
    """A pretend DevBench on 127.0.0.1. self.quest (a FakeGame) answers what is asked about the quest."""

    def __init__(self, quest: FakeGame = None):
        self.quest = quest or b5_stall()
        self.calls = []             # (tool, options) of every POST, in order
        self.open_menus = ["HUD Menu"]
        self.loaded = True
        self.frame = 100
        self.slow = 0.0             # seconds each answer about the quest takes
        self.dies_at = None         # (tool, options) -> True: that call gets no answer, and none after it
        self.dead = False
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
                if fake.dead:
                    self.close_connection = True
                    return
                fake.frame += 7
                self._send(200, {"ok": True, "frame": fake.frame, "lastLifecycle": "postLoadGame"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                name = self.path.rsplit("/", 1)[-1]
                if fake.dies_at and fake.dies_at(name, body):
                    fake.dead = True
                if fake.dead:
                    self.close_connection = True
                    return
                fake.calls.append((name, body))
                self._send(*fake.answer(name, body))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        serve(self.server)

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def answer(self, name, body):
        action, function = body.get("action"), body.get("function")
        if name == "menu" and action == "list":
            blocking = [m for m in self.open_menus if m != "HUD Menu"]
            return 200, {"openMenus": self.open_menus, "messageBoxOpen": False,
                         "blockedBy": [{"name": m, "hint": f'menu action=close name="{m}"'} for m in blocking]}
        if name == "menu" and action == "close":
            self.open_menus = [m for m in self.open_menus if m != body.get("name")]
            return 200, {"queued": True}
        if name == "game":
            return 200, {"alwaysActive": True}
        if name == "wait":
            return 200, {"completed": True}
        if name == "capture":       # the failed test's picture: this game takes none
            return 504, {"code": 504, "error": "no new screenshot appeared"}
        if name == "inspect" and body.get("kind") == "state":
            return 200, {"playerLoaded": self.loaded}
        if name == "papyrus" and function == "IsInKillMove":
            return 200, {"called": True, "returned": False}
        if name == "papyrus" and function == "GetFormFromFile":
            return 200, {"called": True, "returned": {"formId": "0xFE000800"}}
        if name == "console" and not str(body.get("command", "")).startswith("sqv "):
            return 200, {"completed": True, "lines": []}
        time.sleep(self.slow)
        try:
            return 200, self.quest.tool(name, body)
        except ingame.Failed as e:
            return 404, {"code": 404, "error": str(e)}

    def after_the_failure(self) -> list:
        """The calls that came after the failing step (STUCK's GetStageDone 30: the first time it is asked;
        the doctor asks it again), without the failed test's picture (tested in test_ingame.py)."""
        at = min(i for i, (n, b) in enumerate(self.calls) if n == "papyrus" and b.get("args") == [30])
        return [call for call in self.calls[at + 1:] if call[0] != "capture"]


class Base(unittest.TestCase):
    def setUp(self):
        self.game = PretendGame()
        self.addCleanup(self.game.close)
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        self.mod = make_mod(self.repo)          # "test-quest", with its plugin's Spriggit text
        self.text = os.path.join(self.mod, "source", "spriggit", P)
        self.recipe([FAILS])
        self.mo2 = mo2_instance()
        self.shots = tempfile.mkdtemp(prefix="mpm-shots-")
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")
        self.log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")
        write(self.log, "[12/14/2026 - 08:00:00PM] Papyrus log opened (PC)\n")

    def recipe(self, tests):
        write(os.path.join(self.mod, "mod.json"), json.dumps({"tests": tests}))

    def a_second_quest_with_stages(self):
        write(os.path.join(self.text, "Quests", f"MPM_TQ_Other - 000900_{P}.yaml"), OTHER_STAGED)

    def run_cli(self, *argv, patches=()):
        cfg = config.Config(builds=self.builds, devbench=self.game.url, screenshots=self.shots, mods_repo=self.repo)
        return run_mpm(["test", "test-quest", *argv], cfg,
                       mock.patch.object(mo2sync, "instance_mo2", return_value=self.mo2),
                       mock.patch.object(papyrus_log, "log_path", return_value=self.log), *patches)

    def run_folder(self) -> str:
        runs = os.path.join(self.builds, "test-quest", "tests")
        [run] = os.listdir(runs)
        return os.path.join(runs, run)

    def doctor_calls(self):
        """What the game was asked about the quest, without the clock look of mpm test's death watch (ingame.Watch)."""
        return [call for call in self.game.quest.calls if call != ("inspect", {"kind": "scene"})]

    def results(self) -> dict:
        with open(os.path.join(self.run_folder(), "results.json"), encoding="utf-8") as f:
            return json.load(f)

    def report_path(self, test="the dusk scene", quest="MPM_TQ_Quest") -> str:
        return os.path.join(self.run_folder(), test, f"quest doctor {quest}.txt")

    def doctor_lines(self, text: str) -> list:
        """The lines the doctor printed under a failed test."""
        return [line for line in text.splitlines() if "uest doctor" in line]


class AtAFailedTest(Base):
    def test_the_findings_are_under_the_failed_test(self):
        code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        lines = text.splitlines()
        failed = next(i for i, line in enumerate(lines) if line.startswith("  FAILED: "))
        self.assertIn("returned", lines[failed])        # the failure itself is still said, and first
        self.assertEqual(lines[failed + 1], "  Quest doctor, MPM_TQ_Quest: what's wrong, most likely first")
        self.assertTrue(lines[failed + 2].startswith("    1. scene MPM_TQ_DuskScene is running, phase 1 waits on "
                                                     "Luna's line"), lines[failed + 2])
        self.assertIn("sitting", lines[failed + 2])
        self.assertIn(f"    The whole report: {self.report_path()}", lines)
        self.assertTrue(lines[-1].startswith("0 passed, 1 failed"), text)

    def test_the_whole_report_is_kept_with_the_tests_results(self):
        self.run_cli()
        with open(self.report_path(), encoding="utf-8") as f:
            report = f.read()
        self.assertIn("'the dusk scene' failed", report)
        self.assertIn("returned", report.splitlines()[1])           # why the test failed
        for part in ("What the plugin says", "In the game", "What's wrong, most likely first",
                     "Alias 0 Luna: Luna (0xFE000801): sitting (furniture)", "(Read only: nothing in the game was changed.)"):
            self.assertIn(part, report)
        # and the console's raw sqv lines, next to it
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(self.report_path()), "sqv MPM_TQ_Quest.txt")))

    def test_only_a_handful_of_findings_and_the_count_of_the_rest(self):
        with mock.patch.object(doctor_on_failure, "MOST_FINDINGS", 1):
            code, text = self.run_cli()
        self.assertIn("    1. scene MPM_TQ_DuskScene", text)
        self.assertNotIn("    2. ", text)
        self.assertIn("    (and 1 more in the report)", text)
        with open(self.report_path(), encoding="utf-8") as f:
            self.assertIn("  2. objective 20", f.read())

    def test_nothing_found_wrong_is_said_too(self):
        self.game.quest = FakeGame(objectives={10: (True, False)})
        code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        self.assertIn("  Quest doctor, MPM_TQ_Quest: nothing found wrong", text)
        self.assertIn(f"    The whole report: {self.report_path()}", text)

    def test_the_results_get_the_reports_name_and_the_findings(self):
        self.run_cli()
        [test] = self.results()["tests"]
        self.assertEqual(test["state"], "failed")
        self.assertIn("returned", test["failure"])
        [found] = test["doctor"]
        self.assertEqual(found["quest"], "MPM_TQ_Quest")
        self.assertEqual(found["report"], "the dusk scene/quest doctor MPM_TQ_Quest.txt")
        self.assertEqual(len(found["findings"]), 2)
        self.assertTrue(found["findings"][0].startswith("scene MPM_TQ_DuskScene is running"))
        self.assertEqual(found["lines"][0], "Quest doctor, MPM_TQ_Quest: what's wrong, most likely first")

    def test_a_test_that_passes_isnt_looked_at(self):
        self.recipe([PASSES])
        code, text = self.run_cli()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.doctor_lines(text), [])
        self.assertEqual(self.doctor_calls(), [])
        self.assertNotIn("doctor", self.results()["tests"][0])

    def test_switched_off_with_no_doctor(self):
        code, text = self.run_cli("--no-doctor")
        self.assertEqual(code, 1, text)
        self.assertIn("  FAILED: ", text)
        self.assertEqual(self.doctor_lines(text), [])
        self.assertEqual(self.game.after_the_failure(), [("menu", {"action": "list"})])    # only the tidying up
        self.assertFalse(os.path.exists(self.report_path()))
        self.assertNotIn("doctor", self.results()["tests"][0])


class TheGameIsStillAsItFailed(Base):
    def test_it_asks_before_the_kit_closes_the_menus_the_test_left_open(self):
        self.game.open_menus = ["HUD Menu", "Dialogue Menu"]
        code, text = self.run_cli()
        after = self.game.after_the_failure()
        closes = [i for i, (n, b) in enumerate(after) if n == "menu" and b.get("action") == "close"]
        sqv = [i for i, (n, b) in enumerate(after) if n == "console"]
        self.assertEqual(len(closes), 1, after)
        self.assertEqual(len(sqv), 1, after)
        self.assertLess(sqv[0], closes[0])
        self.assertEqual([n for n, _ in after[closes[0]:]], ["menu", "menu", "menu"])   # close, and two looks
        self.assertIn("closed the Dialogue Menu, left open when the test ended", text)
        self.assertLess(text.index("Quest doctor, MPM_TQ_Quest"), text.index("closed the Dialogue Menu"))

    def test_every_call_of_the_doctors_passes_the_gate_with_a_conversation_open(self):
        # A call that acts waits at the gate while the Dialogue Menu is open (here 1 s, then Busy). The doctor
        # only reads, so none of its calls waits, and its report is whole.
        self.game.open_menus = ["HUD Menu", "Dialogue Menu"]
        started = time.monotonic()
        code, text = self.run_cli(patches=[mock.patch.object(gate, "WAIT", 1.0)])
        self.assertEqual(code, 1, text)
        self.assertLess(time.monotonic() - started, 5.0)
        self.assertNotIn("waiting: the game is busy", text)
        self.assertNotIn("couldn't run", text)
        self.assertIn("    1. scene MPM_TQ_DuskScene is running", text)
        after = self.game.after_the_failure()
        close = next(i for i, (n, b) in enumerate(after) if n == "menu" and b.get("action") == "close")
        asked = after[:close - 1]           # the doctor's calls: all before the tidying's look at the menus
        self.assertGreater(len(asked), 15)
        for name, options in asked:
            self.assertFalse(gate.acts(name, options), (name, options))
        kinds = {(n, o.get("function") or o.get("kind") or o.get("command", "").split()[0]) for n, o in asked}
        for kind in (("papyrus", "IsRunning"), ("papyrus", "IsPlaying"), ("papyrus", "IsActionComplete"),
                     ("papyrus", "GetSitState"), ("papyrus", "GetCurrentPackage"), ("inspect", "state"),
                     ("inspect", "refs"), ("console", "sqv")):
            self.assertIn(kind, kinds)
        self.assertTrue(self.game.quest.only_read())

    def test_a_call_that_would_act_isnt_sent(self):
        # if the doctor ever asked for more than reading, it is stopped before the game hears of it
        def acting(q, db, keep_in=""):
            db.tool("console", {"command": f"setstage {q.edid} 30", "capture": True})
        with mock.patch.object(quest_doctor, "look", side_effect=acting):
            code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        [line] = self.doctor_lines(text)
        self.assertIn("The quest doctor couldn't run: ", line)
        self.assertIn("setstage", line)
        self.assertEqual([b for n, b in self.game.calls if n == "console"], [])


class WhichQuest(Base):
    def reports(self) -> list:
        folder = os.path.join(self.run_folder(), "the dusk scene")
        return sorted(n for n in os.listdir(folder) if n.startswith("quest doctor ")) if os.path.isdir(folder) else []

    def test_the_quest_a_console_command_names(self):
        self.a_second_quest_with_stages()
        self.recipe([{"name": "the dusk scene", "steps": [
            {"tool": "console", "args": {"command": "setstage MPM_TQ_Quest 20", "capture": True}}, NO_QUEST]}])
        code, text = self.run_cli()
        self.assertEqual(self.reports(), ["quest doctor MPM_TQ_Quest.txt"], text)

    def test_the_quest_of_a_stage_step(self):
        self.a_second_quest_with_stages()
        self.recipe([{"name": "the dusk scene", "steps": [{"stage": "MPM_TQ_Other", "done": 30, "wait": 0}]}])
        code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        self.assertEqual(self.reports(), ["quest doctor MPM_TQ_Other.txt"], text)

    def test_the_quest_of_a_snapshot_step(self):
        self.a_second_quest_with_stages()
        self.recipe([{"name": "the dusk scene", "steps": [
            {"snapshot": "before", "quests": {"MPM_TQ_Quest": [10, 20]}}, NO_QUEST]}])
        code, text = self.run_cli()
        self.assertIn("Quest doctor, MPM_TQ_Quest", text)

    def test_the_quest_a_scene_step_belongs_to(self):
        self.a_second_quest_with_stages()
        self.recipe([{"name": "the dusk scene", "steps": [{"scene": "MPM_TQ_DuskScene", "plays": False, "wait": 0}]}])
        code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        self.assertEqual(self.reports(), ["quest doctor MPM_TQ_Quest.txt"], text)

    def test_the_quest_the_tests_forms_point_at(self):
        self.a_second_quest_with_stages()
        self.recipe([{"name": "the dusk scene", "forms": {"quest": [P, "0x900"]}, "steps": [NO_QUEST]}])
        code, text = self.run_cli()
        self.assertEqual(self.reports(), ["quest doctor MPM_TQ_Other.txt"], text)

    def test_each_quest_the_test_names(self):
        self.a_second_quest_with_stages()
        self.recipe([{"name": "the dusk scene", "steps": [
            STUCK, {"tool": "console", "args": {"command": "setstage MPM_TQ_Other 10"}}]}])
        code, text = self.run_cli()
        self.assertEqual(self.reports(), ["quest doctor MPM_TQ_Other.txt", "quest doctor MPM_TQ_Quest.txt"], text)
        self.assertEqual([d["quest"] for d in self.results()["tests"][0]["doctor"]], ["MPM_TQ_Other", "MPM_TQ_Quest"])

    def test_else_the_mods_only_quest_with_stages(self):
        make_mod(self.repo, two_quests=True)        # the other one, MPM_TQ_TalkCheck, has no stages
        self.recipe([{"name": "the dusk scene", "steps": [NO_QUEST]}])
        code, text = self.run_cli()
        self.assertEqual(self.reports(), ["quest doctor MPM_TQ_Quest.txt"], text)

    def test_skipped_in_one_line_when_it_cant_be_decided(self):
        self.a_second_quest_with_stages()
        self.recipe([{"name": "the dusk scene", "steps": [NO_QUEST]}])
        code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        [line] = self.doctor_lines(text)
        self.assertTrue(line.startswith("  Quest doctor skipped: "), line)
        self.assertIn("MPM_TQ_Other, MPM_TQ_Quest", line)
        self.assertEqual(self.reports(), [])
        self.assertEqual(self.doctor_calls(), [])         # the game wasn't asked about either

    def test_a_mod_without_spriggit_text_skips_silently(self):
        shutil.rmtree(os.path.join(self.mod, "source"))
        code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        self.assertIn("  FAILED: ", text)
        self.assertEqual(self.doctor_lines(text), [])
        self.assertNotIn("doctor", self.results()["tests"][0])

    def test_a_mod_without_a_quest_skips_silently(self):
        shutil.rmtree(os.path.join(self.text, "Quests"))
        code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        self.assertEqual(self.doctor_lines(text), [])


class NeverInTheWay(Base):
    def test_an_error_inside_it_is_one_line_and_changes_nothing(self):
        self.recipe([FAILS, PASSES])
        with mock.patch.object(quest_doctor, "look", side_effect=RuntimeError("boom")):
            code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        self.assertNotIn("Traceback", text)
        self.assertIn("  FAILED: returned", text)
        self.assertEqual(self.doctor_lines(text), ["  The quest doctor couldn't run: RuntimeError: boom"])
        self.assertTrue(text.strip().splitlines()[-1].startswith("1 passed, 1 failed"), text)
        failed, passed = self.results()["tests"]
        self.assertEqual((failed["state"], passed["state"]), ("failed", "passed"))
        self.assertEqual(failed["doctor"][0]["lines"], ["The quest doctor couldn't run: RuntimeError: boom"])

    def test_spriggit_text_that_cant_be_read_is_one_line(self):
        with mock.patch.object(quest_doctor, "read_quests", side_effect=OSError("the disk is gone")):
            code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        [line] = self.doctor_lines(text)
        self.assertIn("The quest doctor couldn't run: ", line)
        self.assertIn("the disk is gone", line)

    def test_the_exit_code_and_the_result_are_the_same_with_and_without_it(self):
        self.recipe([FAILS, PASSES])
        with_it = self.run_cli()
        without = self.run_cli("--no-doctor")
        self.assertEqual((with_it[0], without[0]), (1, 1))
        self.assertEqual(with_it[1].strip().splitlines()[-1], without[1].strip().splitlines()[-1])

    def test_it_has_a_time_limit(self):
        self.recipe([FAILS, PASSES])
        self.game.slow = 0.1
        started = time.monotonic()
        with mock.patch.object(doctor_on_failure, "SECONDS", 0.3):
            code, text = self.run_cli()
        self.assertLess(time.monotonic() - started, 4.0)
        self.assertEqual(code, 1, text)
        [line] = self.doctor_lines(text)
        self.assertIn("The quest doctor couldn't run: it took longer than 0.3 s", line)
        self.assertLess(len(self.game.quest.calls), 10)             # it stopped asking
        self.assertFalse(os.path.exists(self.report_path()))
        self.assertTrue(text.strip().splitlines()[-1].startswith("1 passed, 1 failed"), text)   # the next test ran

    def test_no_save_loaded_any_more_is_said_in_one_line(self):
        real = self.game.answer

        def answer(name, body):
            if name == "papyrus" and body.get("args") == [30]:
                self.game.loaded = False            # as after a test save that didn't load
            return real(name, body)
        self.game.answer = answer
        code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        [line] = self.doctor_lines(text)
        self.assertIn("Quest doctor, MPM_TQ_Quest: the game wasn't read", line)
        self.assertIn("no save is loaded", line)
        self.assertFalse(os.path.exists(self.report_path()))

    def test_it_isnt_asked_when_the_game_has_gone(self):
        self.recipe([FAILS, {"name": "after it", "steps": [STUCK]}])
        self.game.dies_at = lambda name, body: name == "papyrus" and body.get("args") == [30]
        code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        self.assertIn("the game stopped answering", text)
        self.assertIn("not run: the game stopped answering in an earlier test", text)
        self.assertEqual(self.doctor_lines(text), [])
        self.assertEqual(self.doctor_calls(), [])
        for test in self.results()["tests"]:
            self.assertNotIn("doctor", test)

    def test_the_game_going_while_it_asks_is_one_line(self):
        self.recipe([FAILS, {"name": "after it", "steps": [STUCK]}])
        self.game.dies_at = lambda name, body: name == "console"       # at the doctor's sqv
        code, text = self.run_cli()
        self.assertEqual(code, 1, text)
        self.assertNotIn("Traceback", text)
        self.assertIn("  FAILED: returned", text)
        [line] = self.doctor_lines(text)
        self.assertIn("The quest doctor couldn't run: the game stopped answering", line)
        self.assertIn("not run: the game stopped answering in an earlier test", text)
        self.assertTrue(text.strip().splitlines()[-1].startswith("0 passed, 2 failed"), text)


class TestSaves(Base):
    def test_a_test_saves_recipe_isnt_looked_at(self):
        # mpm test-save runs a recipe's steps with run_test too: there the doctor stays off
        db = ingame.DevBench(self.game.url, timeout=5, gate=gate.Gate())
        out = tempfile.mkdtemp(prefix="mpm-out-")
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            ok = ingame.run_test(db, {"name": "make MPM_X", "steps": [STUCK]}, out, out)
        self.assertFalse(ok)
        self.assertEqual(self.doctor_lines(printed.getvalue()), [])
        self.assertEqual(self.game.after_the_failure(), [("menu", {"action": "list"})])


REPO = os.environ.get("MPM_MODS_REPO", "")


@unittest.skipUnless(REPO and os.path.isdir(os.path.join(REPO, "main-quest", "source", "spriggit")),
                     "MPM_MODS_REPO isn't set to a clone of moth-priest-mods")
class RealMods(unittest.TestCase):
    def test_a_main_quest_test_names_the_main_quest(self):
        quests = doctor_on_failure.quests_of(os.path.join(REPO, "main-quest"))
        self.assertIn("MPM_MQ_Quest", quests)
        test = {"name": "t", "steps": [{"tool": "console", "args": {"command": "setstage MPM_MQ_Quest 30"}},
                                       {"talk": "MPM_MQ_LunaRef"}]}
        self.assertEqual([q.edid for q in doctor_on_failure.named(test, quests)], ["MPM_MQ_Quest"])
        # a test that names none (only dialogue steps) gets the only quest with stages and objectives
        chosen, why_not = doctor_on_failure.choose({"name": "t", "steps": [{"talk": "MPM_MQ_LunaRef"}]}, quests)
        self.assertEqual(([q.edid for q in chosen], why_not), (["MPM_MQ_Quest"], ""))

    def test_the_mods_without_spriggit_text_have_no_quest_to_ask_about(self):
        for mod in ("lamp-book", "duskwing-moth"):
            if os.path.isdir(os.path.join(REPO, mod)):
                self.assertEqual(doctor_on_failure.quests_of(os.path.join(REPO, mod)), {}, mod)


if __name__ == "__main__":
    unittest.main()
