"""mpm test's tests made from a quest's stage table (mpm/stages.py): each stage's objective shows in
the game, the ones before it are marked done, and an "Ends" stage ends them all. Plan step 9b.
Against a pretend DevBench whose quest runs the fragments the way the builder writes them."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, dialogue_tests, mo2sync, papyrus_log, stages  # noqa: E402
from helpers import run_mpm, short_waits_for_a_pretend_game, write  # noqa: E402
from test_ingame import FakeDevBench, mo2_instance  # noqa: E402
from test_stages import STAGES  # noqa: E402


def setUpModule():
    short_waits_for_a_pretend_game()

FAIL = """# Quest: MPM_DP_Quest
Name: A Probe

| Stage | What happens | Journal | Objective | Ends |
|---|---|---|---|---|
| 0 | | | | |
| 10 | | | Talk to Jonna | |
| 90 | It went wrong | It went wrong. | | fail |
"""


def quest(text=STAGES):
    s, problems = stages.parse(text, "stages.md")
    assert not problems, problems
    return s


def calls(steps, function):
    """The (args, wanted answer) of each papyrus call to `function`."""
    return [(s["args"].get("args", []), s["expect"]["returned"]) for s in steps
            if s.get("tool") == "papyrus" and s["args"]["function"] == function]


def commands(steps):
    return [s["args"]["command"] for s in steps if s.get("tool") == "console"]


class FromTable(unittest.TestCase):
    def test_a_test_per_stage_with_an_objective_or_an_end(self):
        tests = dialogue_tests.stage_tests([quest()])
        self.assertEqual([t["name"] for t in tests], [
            "stage MPM_MQ_Quest 10: objective 10 shows (stages.md:9)",
            "stage MPM_MQ_Quest 20: objective 20 shows (stages.md:10)",
            "stage MPM_MQ_Quest 30: objective 30 shows (stages.md:11)",
            "stage MPM_MQ_Quest 200: the quest completes (stages.md:14)"])

    def test_the_way_there_goes_through_the_earlier_objectives(self):
        steps = dialogue_tests.stage_tests([quest()])[2]["steps"]       # stage 30
        self.assertEqual(commands(steps), ["resetquest MPM_MQ_Quest", "startquest MPM_MQ_Quest",
                                           "setstage MPM_MQ_Quest 10", "setstage MPM_MQ_Quest 20",
                                           "setstage MPM_MQ_Quest 30"])
        self.assertEqual(calls(steps, "GetStage"), [([], 30)])
        self.assertEqual(calls(steps, "IsObjectiveDisplayed"), [([30], True)])
        self.assertEqual(calls(steps, "IsObjectiveCompleted"), [([30], False), ([10], True), ([20], True)])

    def test_each_stage_has_time_for_its_fragment(self):
        steps = dialogue_tests.stage_tests([quest()])[1]["steps"]       # stage 20
        after = [steps[i + 1] for i, s in enumerate(steps) if s.get("tool") == "console" and "setstage" in s["args"]["command"]]
        self.assertTrue(after)
        for s in after:
            self.assertEqual(s, {"tool": "wait", "args": {"ms": dialogue_tests.FRAGMENT_WAIT_MS}})

    def test_the_first_objective_has_none_before_it(self):
        steps = dialogue_tests.stage_tests([quest()])[0]["steps"]       # stage 10
        self.assertEqual(calls(steps, "IsObjectiveCompleted"), [([10], False)])

    def test_a_stage_that_completes_the_quest(self):
        steps = dialogue_tests.stage_tests([quest()])[3]["steps"]       # stage 200
        self.assertEqual(commands(steps)[-1], "setstage MPM_MQ_Quest 200")
        self.assertEqual(calls(steps, "IsObjectiveCompleted"), [([10], True), ([20], True), ([30], True)])
        self.assertEqual(calls(steps, "IsCompleted"), [([], True)])

    def test_a_stage_that_fails_the_quest(self):
        tests = dialogue_tests.stage_tests([quest(FAIL)])
        self.assertEqual(tests[1]["name"], "stage MPM_DP_Quest 90: the quest fails (stages.md:8)")
        self.assertEqual(calls(tests[1]["steps"], "IsObjectiveFailed"), [([10], True)])

    def test_a_table_with_no_objectives_has_no_tests(self):
        plain = "# Quest: MPM_DP_Quest\n\n| Stage | What happens | Journal | Objective |\n|---|---|---|---|\n| 10 | x | | |\n"
        self.assertEqual(dialogue_tests.stage_tests([quest(plain)]), [])


class FakeQuest:
    """MPM_MQ_Quest in the game: setstage runs the stage's fragment, as the builder writes it
    (shows the stage's objective and completes the ones shown before; an end completes them all)."""

    def __init__(self, fake: FakeDevBench, table):
        self.table = table
        self.fragments = True       # False: a plugin built without the fragment script
        self.reset()
        fake.answers.update(papyrus=self.papyrus, console=self.console)

    def reset(self):
        self.stage, self.running, self.done = 0, False, False
        self.shown, self.completed, self.failed = set(), set(), set()

    def console(self, body):
        words = body["command"].split()
        if words[0] == "resetquest":
            self.reset()
        elif words[0] == "startquest":
            self.running = True
        elif words[0] == "setstage":
            self.stage = int(words[2])
            row = next(s for s in self.table.stages if s.index == self.stage)
            if self.fragments and row.ends:
                (self.completed if row.ends == "complete" else self.failed).update(self.shown)
                self.done = row.ends == "complete"
            elif self.fragments and row.objective:
                self.completed |= self.shown
                self.shown.add(self.stage)
        return 200, {"completed": True, "lines": []}

    def papyrus(self, body):
        fn, args = body.get("function"), body.get("args", [])
        answer = {"GetStage": lambda: self.stage, "IsRunning": lambda: self.running,
                  "IsCompleted": lambda: self.done,
                  "IsObjectiveDisplayed": lambda: args[0] in self.shown,
                  "IsObjectiveCompleted": lambda: args[0] in self.completed,
                  "IsObjectiveFailed": lambda: args[0] in self.failed}.get(fn)
        if answer is None:
            return 404, {"error": f"no {fn} in the fake"}
        return 200, {"called": True, "returned": answer()}


class Command(unittest.TestCase):
    """mpm test on a mod with a stage table: its stage tests run with the others."""

    def setUp(self):
        self.fake = FakeDevBench()
        self.addCleanup(self.fake.close)
        self.fake.answers["wait"] = lambda body: (200, {"completed": True})
        self.quest = FakeQuest(self.fake, quest())
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        mod = os.path.join(self.repo, "main-quest")
        write(os.path.join(mod, "dialogue", "stages.md"), STAGES)
        os.makedirs(os.path.join(mod, "mod"))
        with open(os.path.join(mod, "mod.json"), "w", encoding="utf-8") as f:
            json.dump({"build": []}, f)                 # no "tests" of its own
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")
        self.log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")
        write(self.log, "[12/06/2026 - 08:00:00PM] Papyrus log opened (PC)\n")

    def run_cli(self, *argv):
        cfg = config.Config(builds=self.builds, devbench=self.fake.url, screenshots=self.builds, mods_repo=self.repo)
        return run_mpm(["test", *argv], cfg,
                       mock.patch.object(mo2sync, "instance_mo2", return_value=mo2_instance()),
                       mock.patch.object(papyrus_log, "log_path", return_value=self.log))

    def test_list_shows_the_stage_tests(self):
        code, text = self.run_cli("main-quest", "--list")
        self.assertEqual(code, 0, text)
        self.assertIn("main-quest: 4 test(s)\n", text)          # not "in mod.json": these come from stages.md
        self.assertIn("stage MPM_MQ_Quest 20: objective 20 shows", text)

    def test_they_run_and_pass(self):
        code, text = self.run_cli("main-quest")
        self.assertEqual(code, 0, text)
        self.assertTrue(text.strip().splitlines()[-1].startswith("4 passed, 0 failed"), text)

    def test_a_quest_built_in_the_ck_can_turn_them_off(self):
        # "stage_tests": false in mod.json: the quest is built in the Creation Kit, and stages.md is only
        # its draft (main-quest since 7 Dec), so tests made from it test the draft, not the plugin
        with open(os.path.join(self.repo, "main-quest", "mod.json"), "w", encoding="utf-8") as f:
            json.dump({"build": [], "stage_tests": False,
                       "tests": [{"name": "its own", "steps": [{"tool": "console", "args": {"command": "tgm"}}]}]}, f)
        code, text = self.run_cli("main-quest", "--list")
        self.assertEqual(code, 0, text)
        self.assertIn("main-quest: 1 test(s)", text)
        self.assertNotIn("objective 20 shows", text)

    def test_the_switch_must_be_true_or_false(self):
        with open(os.path.join(self.repo, "main-quest", "mod.json"), "w", encoding="utf-8") as f:
            json.dump({"build": [], "stage_tests": "no"}, f)
        code, text = self.run_cli("main-quest", "--list")
        self.assertEqual(code, 2, text)
        self.assertIn("stage_tests", text)

    def test_a_quest_without_its_fragments_fails(self):
        self.quest.fragments = False
        code, text = self.run_cli("main-quest")
        self.assertEqual(code, 1, text)
        self.assertIn("IsObjectiveDisplayed", text)


if __name__ == "__main__":
    unittest.main()
