"""Game snapshots (mpm/snapshot.py): taking one through a pretend DevBench, comparing two, the
"snapshot" test step, and mpm snapshot take|diff."""
import contextlib
import copy
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, ingame, mo2sync, snapshot  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

QUEST = "MPM_MQ_Quest"


class FakeGame:
    """A pretend DevBench in this process: answers the read-only calls a snapshot makes."""

    def __init__(self):
        self.calls = []
        self.state = {"playerLoaded": True, "pid": 42}
        self.menus = ["HUD Menu"]
        self.health_answer = {"ok": True}
        self.quest = {"formId": 0x05000D62, "stage": 20, "done": {10, 20}, "running": True, "completed": False,
                      "objectives": [{"index": 10, "text": "Find Jonna", "state": 3},
                                     {"index": 20, "text": "Read the book", "state": 1}],
                      "aliases": {"Courier": "'Jonna' (0001AA62)", "Book": ""}}
        self.items = [{"formId": "0x0000000F", "name": "Gold", "count": 100},
                      {"formId": "0x05000801", "name": "Moth Lamp", "count": 1}]
        self.effects = [{"spell": "Moth Blessing", "effect": "MPM_MothBlessingEffect", "magnitude": 10,
                         "duration": 60, "elapsed": 3}]
        self.during = None      # a function run on each call: to change the game in the middle of a snapshot

    def health(self):
        return self.health_answer

    def _sqv(self):
        lines = [f"--- {QUEST} ---", "Current stage: " + str(self.quest["stage"]), "--- Quest Aliases ---"]
        for name, who in self.quest["aliases"].items():
            lines.append(f"REF '{name}' -> {who}" if who else f"REF '{name}' -> NONE")
        return lines

    def tool(self, name, options):
        self.calls.append((name, copy.deepcopy(options)))
        if self.during:
            self.during(self)
        q = self.quest
        if name == "inspect":
            kind = options.get("kind")
            if kind == "state":
                return dict(self.state)
            if kind == "quests":
                return {"count": 1, "quests": [{"formId": "0x%08X" % q["formId"], "name": "The Moth Priest",
                                                "stage": q["stage"], "objectives": q["objectives"]}]}
            if kind == "inventory":
                return {"owner": "0x14", "count": len(self.items), "items": copy.deepcopy(self.items)}
            if kind == "effects":
                return {"target": "0x14", "count": len(self.effects), "activeEffects": copy.deepcopy(self.effects)}
        if name == "menu" and options.get("action") == "list":
            return {"openMenus": list(self.menus), "messageBoxOpen": False}
        if name == "console" and options.get("command", "").startswith("sqv "):
            return {"queued": False, "completed": True, "lines": self._sqv()}
        if name == "papyrus" and options.get("self") == {"form": QUEST}:
            f, args = options["function"], options.get("args", [])
            answer = {"GetStage": q["stage"], "IsRunning": q["running"], "IsCompleted": q["completed"],
                      "GetFormID": q["formId"]}.get(f)
            if f == "GetStageDone":
                answer = args[0] in q["done"]
            return {"called": True, "returned": answer}
        raise ingame.Failed(f"{name} answered 404: the pretend game doesn't know {options}")


class Taking(unittest.TestCase):
    def setUp(self):
        self.game = FakeGame()

    def take(self):
        return snapshot.take(self.game, {QUEST: [10, 20, 58]})

    def test_what_a_snapshot_holds(self):
        snap = self.take()
        q = snap["quests"][QUEST]
        self.assertEqual(q["stage"], 20)
        self.assertEqual(q["stages_done"], {"10": True, "20": True, "58": False})
        self.assertTrue(q["running"])
        self.assertFalse(q["completed"])
        self.assertEqual(q["objectives"], {"10": "completed", "20": "shown"})
        self.assertEqual(q["aliases"], {"Courier": "'Jonna' (0001AA62)", "Book": ""})
        self.assertEqual(snap["items"]["0x05000801"], {"name": "Moth Lamp", "count": 1})
        self.assertEqual(snap["effects"], {"Moth Blessing / MPM_MothBlessingEffect": 1})

    def test_only_reads(self):
        self.take()
        for name, options in self.game.calls:
            self.assertIn(name, ("inspect", "papyrus", "menu", "console"))
            if name == "console":
                self.assertTrue(options["command"].startswith("sqv "), options)
            if name == "menu":
                self.assertEqual(options["action"], "list")
            if name == "papyrus":
                self.assertIn(options["function"], snapshot.READ_FUNCTIONS)

    def test_refused_while_loading(self):
        self.game.menus = ["Loading Menu"]
        with self.assertRaises(snapshot.NotReady) as e:
            self.take()
        self.assertIn("loading", str(e.exception))

    def test_refused_at_the_main_menu(self):
        self.game.menus = ["Main Menu"]
        with self.assertRaises(snapshot.NotReady):
            self.take()

    def test_refused_without_a_player(self):
        self.game.state = {"playerLoaded": False, "pid": 42}
        with self.assertRaises(snapshot.NotReady) as e:
            self.take()
        self.assertIn("no save is loaded", str(e.exception))

    def test_refused_when_devbench_says_a_load_has_begun(self):
        self.game.health_answer = {"ok": True, "lastLifecycle": "preLoadGame"}
        with self.assertRaises(snapshot.NotReady):
            self.take()

    def test_a_load_that_starts_in_the_middle_spoils_it(self):
        def load_begins(game):
            if any(n == "console" for n, _ in game.calls):     # once the aliases are read
                game.menus = ["Loading Menu"]
        self.game.during = load_begins
        with self.assertRaises(snapshot.NotReady):
            self.take()

    def test_another_game_at_the_end_spoils_it(self):
        def restarted(game):
            if any(o.get("kind") == "effects" for n, o in game.calls if n == "inspect"):
                game.state = {"playerLoaded": True, "pid": 43}
        self.game.during = restarted
        with self.assertRaises(snapshot.NotReady):
            self.take()

    def test_aliases_that_cant_be_read_are_none(self):
        self.game._sqv = lambda: ["Unknown quest"]
        self.assertIsNone(self.take()["quests"][QUEST]["aliases"])

    def test_aliases_are_read_without_a_heading_too(self):
        """The layout quest-doctor's tests use: the one reader (mpm/sqv.py) reads both."""
        self.game._sqv = lambda: ["Courier -> 'Jonna' (0001AA62)", "Book -> NONE"]
        self.assertEqual(self.take()["quests"][QUEST]["aliases"], {"Courier": "'Jonna' (0001AA62)", "Book": ""})

    def test_an_alias_the_kit_cant_tell_is_none_not_empty(self):
        self.game._sqv = lambda: ["--- Quest Aliases ---", "REF 'Courier' ->", "REF 'Book'", "REF 'Lamp' -> NONE"]
        self.assertEqual(self.take()["quests"][QUEST]["aliases"], {"Courier": None, "Book": None, "Lamp": ""})

    def test_an_aliases_heading_with_lines_the_kit_cant_read_is_none(self):
        self.game._sqv = lambda: ["--- Quest Aliases ---", "Courier: Jonna"]
        self.assertIsNone(self.take()["quests"][QUEST]["aliases"])

    def test_what_the_console_answered_to_sqv_is_handed_back(self):
        raw = {}
        snapshot.take(self.game, {QUEST: []}, raw)
        self.assertEqual(raw, {QUEST: {"queued": False, "completed": True, "lines": self.game._sqv()}})


class Comparing(unittest.TestCase):
    def setUp(self):
        self.game = FakeGame()
        self.before = snapshot.take(self.game, {QUEST: [10, 20, 58]})

    def after(self):
        return snapshot.take(self.game, {QUEST: [10, 20, 58]})

    def test_nothing_changed(self):
        self.assertEqual(snapshot.diff(self.before, self.after()), [])

    def test_stage_set(self):
        self.game.quest["stage"] = 58
        self.game.quest["done"].add(58)
        self.assertEqual(snapshot.diff(self.before, self.after()), [f"{QUEST}: stage 58 set and done (was at stage 20)"])

    def test_an_earlier_stage_done_and_undone(self):
        self.game.quest["done"] = {20, 58}
        lines = snapshot.diff(self.before, self.after())
        self.assertIn(f"{QUEST}: stage 10 no longer done", lines)
        self.assertIn(f"{QUEST}: stage 58 done", lines)

    def test_quest_completed_and_objective_shown(self):
        self.game.quest["completed"] = True
        self.game.quest["objectives"] = [{"index": 10, "state": 3}, {"index": 20, "state": 3},
                                         {"index": 58, "state": 1}]
        lines = snapshot.diff(self.before, self.after())
        self.assertIn(f"{QUEST}: completed", lines)
        self.assertIn(f"{QUEST}: objective 20 completed (was shown)", lines)
        self.assertIn(f"{QUEST}: objective 58 shown", lines)

    def test_item_added_and_count_changed(self):
        self.game.items.append({"formId": "0x05000802", "name": "Dusk Letter", "count": 1})
        self.game.items[0]["count"] = 90
        lines = snapshot.diff(self.before, self.after())
        self.assertIn("item added: Dusk Letter x1", lines)
        self.assertIn("item Gold: 100 -> 90", lines)

    def test_item_gone(self):
        del self.game.items[1]
        self.assertEqual(snapshot.diff(self.before, self.after()), ["item gone: Moth Lamp (had 1)"])

    def test_alias_filled_and_cleared(self):
        self.game.quest["aliases"] = {"Courier": "", "Book": "'Dusk Letter' (05000802)"}
        lines = snapshot.diff(self.before, self.after())
        self.assertIn(f"{QUEST}: alias Courier cleared (was 'Jonna' (0001AA62))", lines)
        self.assertIn(f"{QUEST}: alias Book filled: 'Dusk Letter' (05000802)", lines)

    def test_an_alias_that_cant_be_read_isnt_said_to_be_cleared(self):
        self.game._sqv = lambda: ["--- Quest Aliases ---", "REF 'Courier' ->", "REF 'Book' -> NONE"]
        after = self.after()
        self.assertEqual(snapshot.diff(self.before, after),
                         [f"{QUEST}: alias Courier can't be read now (was 'Jonna' (0001AA62))"])
        self.assertEqual(snapshot.diff(after, self.before),
                         [f"{QUEST}: alias Courier couldn't be read before (now 'Jonna' (0001AA62))"])
        self.assertEqual(snapshot.diff(after, after), [])

    def test_effect_gone_and_its_time_doesnt_count(self):
        self.game.effects[0]["elapsed"] = 30
        self.assertEqual(snapshot.diff(self.before, self.after()), [])
        self.game.effects = []
        self.assertEqual(snapshot.diff(self.before, self.after()),
                         ["effect gone: Moth Blessing / MPM_MothBlessingEffect"])

    def test_effect_added(self):
        self.game.effects.append({"spell": {"name": "Candlelight", "formId": "0x0001B034"},
                                  "effect": {"name": "Light", "formId": "0x0001EA6C"}, "magnitude": 1})
        self.assertEqual(snapshot.diff(self.before, self.after()), ["effect added: Candlelight / Light"])

    def test_expectations(self):
        lines = [f"{QUEST}: stage 58 set and done (was at stage 20)", "item added: Dusk Letter x1"]
        self.assertEqual(snapshot.unexpected(lines, ["stage 58 set"], only=False), [])
        self.assertEqual(snapshot.unexpected(lines, [f"{QUEST} stage 58 set", "Dusk Letter"], only=True), [])
        problems = snapshot.unexpected(lines, ["stage 58 set"], only=True)
        self.assertEqual(problems, ["also changed: item added: Dusk Letter x1"])
        problems = snapshot.unexpected(lines, ["stage 5 set"], only=False)     # whole words: 5 isn't 58
        self.assertEqual(problems, ["didn't change: stage 5 set"])
        self.assertEqual(snapshot.unexpected([], [], only=True), [])
        self.assertEqual(snapshot.unexpected(lines, [], only=True), ["also changed: " + l for l in lines])

    def test_files(self):
        folder = tempfile.mkdtemp(prefix="mpm-snap-")
        path = os.path.join(folder, "before.json")
        snapshot.save(self.before, path)
        self.assertEqual(snapshot.load(path), self.before)
        with self.assertRaises(snapshot.Problem):
            snapshot.save(self.before, path)                # never over a file without force
        snapshot.save(self.before, path, force=True)
        write(os.path.join(folder, "half.json"), "{\"schema\": 1}")
        with self.assertRaises(snapshot.Problem):
            snapshot.load(os.path.join(folder, "half.json"))


def step_test(*steps):
    return {"name": "stage 58", "steps": list(steps)}


class TestStep(unittest.TestCase):
    """The "snapshot" step in a mod.json test, run by ingame.run_test."""

    def setUp(self):
        self.game = FakeGame()
        self.out = tempfile.mkdtemp(prefix="mpm-snaprun-")

    def set_58(self, game):
        game.quest["stage"] = 58
        game.quest["done"].add(58)

    def run_steps(self, *after_steps, change=None):
        before = {"snapshot": "before", "quests": {QUEST: [10, 20, 58]}}
        setter = {"tool": "console", "args": {"command": f"setstage {QUEST} 58", "capture": True}}
        original = self.game.tool

        def tool(name, options):
            if name == "console" and options.get("command", "").startswith("setstage"):
                (change or self.set_58)(self.game)
                return {"lines": []}
            return original(name, options)
        self.game.tool = tool
        test = step_test(before, setter, *after_steps)
        ingame._check_test_steps(test["name"], test["steps"])
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            ok = ingame.run_test(self.game, test, self.out, self.out)
        self.printed = printed.getvalue()
        return ok

    def test_stage_58_set_nothing_else(self):
        ok = self.run_steps({"snapshot": "after", "since": "before", "changes": ["stage 58 set"], "only": True})
        self.assertTrue(ok)
        self.assertTrue(os.path.isfile(os.path.join(self.out, "snapshot before.json")))
        with open(os.path.join(self.out, "snapshot after.txt"), encoding="utf-8") as f:
            self.assertIn("stage 58 set", f.read())

    def test_something_else_changed_fails(self):
        def also_lamp(game):
            self.set_58(game)
            game.items[1]["count"] = 0
            del game.items[1]
        ok = self.run_steps({"snapshot": "after", "since": "before", "changes": ["stage 58 set"], "only": True},
                            change=also_lamp)
        self.assertFalse(ok)

    def test_an_expected_change_missing_fails(self):
        ok = self.run_steps({"snapshot": "after", "since": "before", "changes": ["stage 60 set"]})
        self.assertFalse(ok)

    def test_a_step_without_expectations_only_records(self):
        self.assertTrue(self.run_steps({"snapshot": "after", "since": "before"}))

    def test_while_loading_the_step_fails(self):
        def loading(game):
            game.menus = ["Loading Menu"]
        self.assertFalse(self.run_steps({"snapshot": "after", "since": "before"}, change=loading))
        self.assertFalse(os.path.exists(os.path.join(self.out, "snapshot after.json")))

    def test_the_raw_sqv_lines_are_kept_with_the_results(self):
        self.assertTrue(self.run_steps({"snapshot": "after", "since": "before"}))
        for name, stage in (("before", 20), ("after", 58)):      # each as the console answered then
            with open(os.path.join(self.out, f"snapshot {name} sqv {QUEST}.txt"), encoding="utf-8") as f:
                self.assertEqual(f.read().splitlines(), [f"--- {QUEST} ---", f"Current stage: {stage}",
                                                         "--- Quest Aliases ---",
                                                         "REF 'Courier' -> 'Jonna' (0001AA62)", "REF 'Book' -> NONE"])
        self.assertNotIn("couldn't read the aliases", self.printed)

    def test_aliases_that_cant_be_read_are_said_once(self):
        self.game._sqv = lambda: [f"Quest {QUEST}", "a layout the kit doesn't know"]
        self.assertTrue(self.run_steps({"snapshot": "after", "since": "before"}))
        self.assertEqual(self.printed.count(f"the kit couldn't read the aliases from sqv {QUEST}"), 1, self.printed)
        self.assertIn("the raw text is in " + os.path.join(self.out, f"snapshot before sqv {QUEST}.txt"), self.printed)

    def test_no_sqv_lines_at_all_is_said_once_and_the_answer_kept(self):
        self.game._sqv = lambda: []
        self.assertTrue(self.run_steps({"snapshot": "after", "since": "before"}))
        self.assertNotIn("couldn't read the aliases", self.printed)
        self.assertEqual(self.printed.count(f"gave no lines back for sqv {QUEST}"), 1, self.printed)
        with open(os.path.join(self.out, f"snapshot before sqv {QUEST}.txt"), encoding="utf-8") as f:
            self.assertIn("no lines in DevBench's answer", f.read())

    def test_bad_steps_are_refused(self):
        bad = [
            [{"snapshot": "after", "since": "before"}],                                  # no such earlier one
            [{"snapshot": "a"}],                                                          # nothing to read
            [{"snapshot": "a", "quests": {QUEST: ["ten"]}}],
            [{"snapshot": "a", "quests": [QUEST]}, {"snapshot": "a", "since": "a"}],      # the same name twice
            [{"snapshot": "a", "quests": [QUEST], "only": True}],                         # "only" needs "since"
            [{"snapshot": "a", "quests": [QUEST]}, {"snapshot": "b", "since": "a", "changes": "stage 5"}],
            [{"snapshot": "a/b", "quests": [QUEST]}],
            [{"snapshot": "a", "quests": [QUEST], "colour": 1}],
        ]
        for steps in bad:
            with self.subTest(steps=steps), self.assertRaises(mo2sync.Refused):
                ingame._check_test_steps("t", steps)
        ingame._check_test_steps("t", [{"snapshot": "a", "quests": [QUEST]},
                                       {"snapshot": "b", "since": "a", "changes": [], "only": True}])


class Command(unittest.TestCase):
    """mpm snapshot take|diff."""

    def setUp(self):
        self.game = FakeGame()
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")
        inst = tempfile.mkdtemp(prefix="mpm-mo2-")
        write(os.path.join(inst, "ModOrganizer.ini"), "[General]\nselected_profile=@ByteArray(Mod Dev)\n")
        self.mo2 = mo2sync.Mo2(inst)

    def cli(self, *argv):
        cfg = config.Config(builds=self.builds, devbench="http://127.0.0.1:9")
        return run_mpm(["snapshot", *argv], cfg,
                       mock.patch.object(mo2sync, "instance_mo2", return_value=self.mo2),
                       mock.patch.object(ingame, "DevBench", return_value=self.game))

    def test_take_and_diff(self):
        code, text = self.cli("take", "before", "--quest", f"{QUEST}:10,20,58")
        self.assertEqual(code, 0, text)
        path = os.path.join(self.builds, "snapshots", "before.json")
        self.assertTrue(os.path.isfile(path), text)
        self.assertEqual(snapshot.load(path)["quests"][QUEST]["stage"], 20)
        self.game.quest["stage"] = 58
        code, text = self.cli("take", "after", "--quest", f"{QUEST}:10,20,58")
        self.assertEqual(code, 0, text)
        code, text = self.cli("diff", "before", "after")
        self.assertEqual(code, 0, text)
        self.assertIn("stage 58 set (was at stage 20)", text)

    def test_never_over_a_snapshot_without_force(self):
        self.assertEqual(self.cli("take", "before", "--quest", QUEST)[0], 0)
        code, text = self.cli("take", "before", "--quest", QUEST)
        self.assertEqual(code, 2, text)
        self.assertIn("--force", text)
        self.assertEqual(self.cli("take", "before", "--quest", QUEST, "--force")[0], 0)

    def test_while_loading_nothing_is_written(self):
        self.game.menus = ["Loading Menu"]
        code, text = self.cli("take", "before", "--quest", QUEST)
        self.assertNotEqual(code, 0, text)
        self.assertFalse(os.path.exists(os.path.join(self.builds, "snapshots", "before.json")))
        self.assertFalse(os.path.exists(os.path.join(self.builds, "snapshots", f"before sqv {QUEST}.txt")))

    def test_the_raw_sqv_lines_are_kept_next_to_the_snapshot(self):
        code, text = self.cli("take", "before", "--quest", QUEST)
        self.assertEqual(code, 0, text)
        with open(os.path.join(self.builds, "snapshots", f"before sqv {QUEST}.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines(), self.game._sqv())
        self.assertNotIn("couldn't read the aliases", text)

    def test_says_once_when_the_aliases_cant_be_read(self):
        self.game._sqv = lambda: ["a layout the kit doesn't know"]
        code, text = self.cli("take", "before", "--quest", QUEST)
        self.assertEqual(code, 0, text)
        self.assertEqual(text.count(f"couldn't read the aliases from sqv {QUEST}"), 1, text)
        self.assertIn("the raw text is in " + os.path.join(self.builds, "snapshots", f"before sqv {QUEST}.txt"), text)

    def test_a_name_is_a_plain_name(self):
        code, text = self.cli("take", "..\\x", "--quest", QUEST)
        self.assertEqual(code, 2, text)

    def test_diff_of_a_missing_snapshot(self):
        code, text = self.cli("diff", "nope", "nada")
        self.assertEqual(code, 2, text)


if __name__ == "__main__":
    unittest.main()
