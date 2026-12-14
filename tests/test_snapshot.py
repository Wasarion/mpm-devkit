"""Game snapshots (mpm/snapshot.py): taking one through a pretend DevBench, comparing two, the
"snapshot" test step, and mpm snapshot take|diff."""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, gate, ingame, mo2sync, snapshot  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

QUEST = "MPM_MQ_Quest"
PLUGIN = "Moth Priest - Main Quest.esp"     # a light plugin: its forms are at FExxxxxx in the game
QUEST_ID = "0xFE000D62"                     # the quest's form ID in the game


def signed(form_id: int) -> int:
    """A form ID as Papyrus hands it back: an Int is 32 bits with a sign, so FE000D62 comes back below 0."""
    return form_id - 0x100000000 if form_id >= 0x80000000 else form_id


class FakeGame:
    """A pretend DevBench in this process: answers the read-only calls a snapshot makes."""

    def __init__(self):
        self.calls = []
        self.state = {"playerLoaded": True, "pid": 42}
        self.menus = ["HUD Menu"]
        self.health_answer = {"ok": True}
        self.quest = {"formId": int(QUEST_ID, 16), "stage": 20, "done": {10, 20}, "running": True, "completed": False,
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
            # the console knows a quest by its editor ID, or its form ID without 0x (never "0xFE000D62")
            known = options["command"] in (f"sqv {QUEST}", "sqv " + QUEST_ID[2:])
            return {"queued": False, "completed": True, "lines": self._sqv() if known else ["Unknown quest"]}
        if name == "papyrus" and options.get("function") == "GetFormFromFile":      # a test's "forms"
            found = options.get("args") == [0xD62, PLUGIN]
            return {"called": True, "returned": {"formId": QUEST_ID} if found else None}
        if name == "papyrus" and options.get("self") in ({"form": QUEST}, {"form": QUEST_ID}):
            f, args = options["function"], options.get("args", [])
            answer = {"GetStage": q["stage"], "IsRunning": q["running"], "IsCompleted": q["completed"],
                      "GetFormID": signed(q["formId"])}.get(f)
            if f == "GetStageDone":
                answer = args[0] in q["done"]
            return {"called": True, "returned": answer}
        raise ingame.Failed(f"{name} answered 404: the pretend game doesn't know {options}")


class GatedGame(ingame.DevBench):
    """The real DevBench class with the safety gate on (as mpm test has it), whose calls go to a FakeGame
    in this process instead of over the network."""

    def __init__(self, game):
        self.said = []
        super().__init__("http://127.0.0.1:9", gate=gate.Gate(wait=1.0, poll=0.01, gap=0.01, say=self.said.append))
        self.game, self.frame = game, 100

    def _ask(self, method, path, body=None):
        if path == "/api/health":
            self.frame += 1         # the game moves on: it isn't paused
            return 200, {"frame": self.frame, "lastLifecycle": "postLoadGame", **self.game.health()}
        name = path.rsplit("/", 1)[-1]
        if name == "papyrus" and body.get("function") == "IsInKillMove":       # only the gate asks this
            return 200, {"called": True, "returned": False}
        try:
            return 200, self.game.tool(name, body)
        except ingame.Failed as e:
            return 404, {"error": str(e)}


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

    def test_the_objectives_of_a_quest_in_a_light_plugin(self):
        """Papyrus gives FE000D62 as a number below 0; the journal writes it as 0xFE000D62: the same quest."""
        self.assertLess(self.game.tool("papyrus", {"function": "GetFormID", "self": {"form": QUEST}})["returned"], 0)
        self.assertEqual(self.take()["quests"][QUEST]["objectives"], {"10": "completed", "20": "shown"})

    def test_the_objectives_of_a_quest_in_a_full_plugin(self):
        self.game.quest["formId"] = 0x05000D62
        self.assertEqual(self.take()["quests"][QUEST]["objectives"], {"10": "completed", "20": "shown"})

    def test_a_quest_by_its_form_id_is_asked_of_the_console_without_0x(self):
        snap = snapshot.take(self.game, {QUEST_ID: [10]})
        self.assertIn(("console", {"command": "sqv FE000D62", "capture": True}), self.game.calls)
        self.assertEqual(snap["quests"][QUEST_ID]["aliases"], {"Courier": "'Jonna' (0001AA62)", "Book": ""})

    def test_through_the_safety_gate_with_no_menu_open(self):
        """As in mpm test: every call passes the gate first. With only the HUD on screen nothing waits."""
        db = GatedGame(self.game)
        with mock.patch.object(db.gate, "before", wraps=db.gate.before) as gate_asked:
            snap = snapshot.take(db, {QUEST: [10, 20, 58]})
        self.assertIn("console", [call.args[1] for call in gate_asked.call_args_list])     # sqv passed the gate too
        self.assertEqual(snap["quests"][QUEST]["stages_done"], {"10": True, "20": True, "58": False})
        self.assertEqual(snap["quests"][QUEST]["objectives"], {"10": "completed", "20": "shown"})
        self.assertEqual(snap["quests"][QUEST]["aliases"], {"Courier": "'Jonna' (0001AA62)", "Book": ""})
        self.assertEqual(snap["items"]["0x05000801"], {"name": "Moth Lamp", "count": 1})
        self.assertEqual(db.said, [])               # the gate never had to wait
        self.assertTrue(all(name in ("inspect", "papyrus", "menu", "console") for name, _ in self.game.calls))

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
        self.assertEqual(snapshot.diff(self.before, self.after()),
                         [f"{QUEST}: stage 58 set (was at stage 20)", f"{QUEST}: stage 58 done"])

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

    def stage_58_and_a_letter(self):
        self.game.quest["stage"] = 58
        self.game.quest["done"].add(58)
        self.game.items.append({"formId": "0x05000802", "name": "Dusk Letter", "count": 1})
        return snapshot.changes(self.before, self.after())

    def test_expectations(self):
        found = self.stage_58_and_a_letter()
        lines = [f"{QUEST}: stage 58 set (was at stage 20)", f"{QUEST}: stage 58 done", "item added: Dusk Letter x1"]
        self.assertEqual([c.line for c in found], lines)
        self.assertEqual(snapshot.unexpected(found, ["stage 58 set"], only=False), [])
        self.assertEqual(snapshot.unexpected(found, [f"{QUEST} stage 58 set", "stage 58 done", "Dusk Letter"], only=True), [])
        self.assertEqual(snapshot.unexpected(found, ["stage 58", "item added: Dusk Letter x1"], only=True), [])
        problems = snapshot.unexpected(found, ["stage 58 set", "stage 58 done"], only=True)
        self.assertEqual(problems, ["also changed: item added: Dusk Letter x1"])
        problems = snapshot.unexpected(found, ["stage 5 set"], only=False)     # whole words: 5 isn't 58
        self.assertEqual(problems, ["didn't change: stage 5 set"])
        self.assertEqual(snapshot.unexpected([], [], only=True), [])
        self.assertEqual(snapshot.unexpected(found, [], only=True), ["also changed: " + l for l in lines])

    def test_set_and_done_are_two_changes(self):
        found = self.stage_58_and_a_letter()
        self.assertEqual(snapshot.unexpected(found, ["stage 58 done"], only=False), [])
        self.assertEqual(snapshot.unexpected(found, ["stage 58 set", "Dusk Letter"], only=True),
                         [f"also changed: {QUEST}: stage 58 done"])

    def test_what_it_was_before_isnt_the_change(self):
        """The "(was ...)" part of a line says what it was: an expected change never matches there."""
        found = self.stage_58_and_a_letter()
        self.assertEqual(snapshot.unexpected(found, ["stage 20"], only=False), ["didn't change: stage 20"])
        self.assertEqual(snapshot.unexpected(found, ["stage 20", "stage 58 done", "Dusk Letter"], only=True),
                         ["didn't change: stage 20", f"also changed: {QUEST}: stage 58 set (was at stage 20)"])
        before = self.after()
        self.game.quest["objectives"] = [{"index": 10, "state": 3}, {"index": 20, "state": 3}]
        found = snapshot.changes(before, self.after())
        self.assertEqual([c.line for c in found], [f"{QUEST}: objective 20 completed (was shown)"])
        self.assertEqual(snapshot.unexpected(found, ["shown"], only=True),
                         ["didn't change: shown", f"also changed: {QUEST}: objective 20 completed (was shown)"])
        self.assertEqual(snapshot.unexpected(found, ["objective 20 completed"], only=True), [])
        del self.game.items[1]
        found = snapshot.changes(before, self.after())
        self.assertEqual(snapshot.unexpected(found, ["item gone: Moth Lamp", "objective 20 completed"], only=True), [])

    def test_an_items_name_matches_whole(self):
        """Gold isn't a Gold Necklace."""
        self.game.items.append({"formId": "0x00087835", "name": "Gold Necklace", "count": 1})
        found = snapshot.changes(self.before, self.after())
        self.assertEqual([c.line for c in found], ["item added: Gold Necklace x1"])
        for want in ("Gold", "item added: Gold", "Necklace", "item added: Gold x1"):
            with self.subTest(want=want):
                self.assertEqual(snapshot.unexpected(found, [want], only=True),
                                 [f"didn't change: {want}", "also changed: item added: Gold Necklace x1"])
        for want in ("Gold Necklace", "item added: Gold Necklace", "item added: gold necklace x1", "Gold Necklace x1"):
            with self.subTest(want=want):
                self.assertEqual(snapshot.unexpected(found, [want], only=True), [])
        self.game.items[0]["count"] = 105           # and Gold itself is still found by its name
        found = snapshot.changes(self.before, self.after())
        self.assertEqual(snapshot.unexpected(found, ["Gold", "Gold Necklace"], only=True), [])
        self.assertEqual(snapshot.unexpected(found, ["item Gold: 100 -> 105", "item added: Gold Necklace"], only=True), [])

    def test_an_effects_name_matches_whole(self):
        self.game.effects = []
        found = snapshot.changes(self.before, self.after())
        self.assertEqual(snapshot.unexpected(found, ["effect gone: Moth"], only=False), ["didn't change: effect gone: Moth"])
        for want in ("effect gone: Moth Blessing", "Moth Blessing / MPM_MothBlessingEffect", "MPM_MothBlessingEffect"):
            with self.subTest(want=want):
                self.assertEqual(snapshot.unexpected(found, [want], only=True), [])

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


class OnlyOneLooked(unittest.TestCase):
    """Something only one of the two snapshots looked at is not a change: the kit can't tell.
    Seen in the game on 14 Dec 2026: 'live-a' was taken with no stages to check, 'live-b' with stages 30 and
    32, and the diff said "stage 30 done". Stage 30 was done all along: the first snapshot just hadn't looked."""

    def setUp(self):
        self.game = FakeGame()

    def take(self, *stages):
        return snapshot.take(self.game, {QUEST: list(stages)})

    def test_a_stage_only_the_later_one_looked_at_is_no_change(self):
        before, after = self.take(), self.take(20)             # stage 20 was done all along
        self.assertEqual(snapshot.diff(before, after), [])
        self.assertEqual(snapshot.not_compared(before, after, "live-a", "live-b"),
                         [f"{QUEST}: stage 20: only 'live-b' looked at it, so no change can be told"])

    def test_as_in_the_game_on_14_dec(self):
        """live-a: --quest MPM_MQ_Quest at stage 30; then setstage 32; live-b: --quest MPM_MQ_Quest:30,32."""
        self.game.quest.update(stage=30, done={10, 20, 30}, objectives=[{"index": 30, "state": 1}])
        before = self.take()
        self.game.quest.update(stage=32, done={10, 20, 30, 32},
                               objectives=[{"index": 30, "state": 3}, {"index": 32, "state": 1}])
        after = self.take(30, 32)
        self.assertEqual(snapshot.diff(before, after),
                         [f"{QUEST}: stage 32 set (was at stage 30)",
                          f"{QUEST}: objective 30 completed (was shown)", f"{QUEST}: objective 32 shown"])
        self.assertEqual(snapshot.not_compared(before, after, "live-a", "live-b"),
                         [f"{QUEST}: stages 30 and 32: only 'live-b' looked at them, so no change can be told"])

    def test_a_stage_only_the_earlier_one_looked_at(self):
        before, after = self.take(10, 20, 58), self.take(20)
        self.assertEqual(snapshot.diff(before, after), [])
        self.assertEqual(snapshot.not_compared(before, after, "a", "b"),
                         [f"{QUEST}: stages 10 and 58: only 'a' looked at them, so no change can be told"])

    def test_stages_both_looked_at_are_compared_as_before(self):
        before = self.take(10, 20, 58)
        self.game.quest["done"] = {20, 58}
        after = self.take(10, 20, 58, 60)
        self.assertEqual(snapshot.diff(before, after), [f"{QUEST}: stage 58 done", f"{QUEST}: stage 10 no longer done"])
        self.assertEqual(snapshot.not_compared(before, after, "a", "b"),
                         [f"{QUEST}: stage 60: only 'b' looked at it, so no change can be told"])

    def test_the_same_stages_on_both_sides_leave_nothing_to_say(self):
        self.assertEqual(snapshot.not_compared(self.take(10, 20, 58), self.take(10, 20, 58), "a", "b"), [])
        self.assertEqual(snapshot.not_compared(self.take(), self.take(), "a", "b"), [])

    def test_a_quest_only_one_of_them_looked_at(self):
        before, after = self.take(10), self.take(10)
        after["quests"]["MPM_TQ_Quest"] = copy.deepcopy(after["quests"][QUEST])
        self.assertEqual(snapshot.diff(before, after), [])
        self.assertEqual(snapshot.not_compared(before, after, "a", "b"),
                         ["MPM_TQ_Quest: only 'b' looked at it, so no change can be told"])
        self.assertEqual(snapshot.diff(after, before), [])
        self.assertEqual(snapshot.not_compared(after, before, "b", "a"),
                         ["MPM_TQ_Quest: only 'b' looked at it, so no change can be told"])

    def test_aliases_only_one_of_them_could_read(self):
        before = self.take(10)
        self.game._sqv = lambda: ["a layout the kit doesn't know"]
        after = self.take(10)
        self.assertIsNone(after["quests"][QUEST]["aliases"])
        self.assertEqual(snapshot.diff(before, after), [])
        self.assertEqual(snapshot.not_compared(before, after, "a", "b"),
                         [f"{QUEST}: aliases: only 'a' could read them, so no change can be told"])
        self.assertEqual(snapshot.not_compared(after, after, "b", "b2"), [])     # neither could: nothing to compare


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

    def run_steps(self, *after_steps, change=None, before_stages=(10, 20, 58)):
        before = {"snapshot": "before", "quests": {QUEST: list(before_stages)}}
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
        ok = self.run_steps({"snapshot": "after", "since": "before", "changes": ["stage 58 set", "stage 58 done"],
                             "only": True})
        self.assertTrue(ok, self.printed)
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

    def test_stage_58_covers_set_and_done(self):
        self.assertTrue(self.run_steps({"snapshot": "after", "since": "before", "changes": ["stage 58"], "only": True}),
                        self.printed)

    def test_done_is_a_change_of_its_own(self):
        ok = self.run_steps({"snapshot": "after", "since": "before", "changes": ["stage 58 set"], "only": True})
        self.assertFalse(ok)
        self.assertIn(f"also changed: {QUEST}: stage 58 done", self.printed)

    def test_the_stage_it_was_at_isnt_a_change(self):
        ok = self.run_steps({"snapshot": "after", "since": "before", "changes": ["stage 20"]})
        self.assertFalse(ok)
        self.assertIn("didn't change: stage 20", self.printed)

    def test_a_stage_only_the_later_snapshot_looks_at_is_no_change(self):
        """"before" looks at stages 10 and 20, "after" also at 58: whether stage 58 got done can't be told."""
        after = {"snapshot": "after", "since": "before", "quests": {QUEST: [10, 20, 58]}}
        told = f"{QUEST}: stage 58: only 'after' looked at it, so no change can be told"
        ok = self.run_steps({**after, "changes": ["stage 58 set"], "only": True}, before_stages=(10, 20))
        self.assertTrue(ok, self.printed)
        self.assertIn(told, self.printed)
        with open(os.path.join(self.out, "snapshot after.txt"), encoding="utf-8") as f:
            kept = f.read()
        self.assertIn("stage 58 set", kept)
        self.assertIn(told, kept)
        self.assertNotIn("stage 58 done", kept)

    def test_expecting_a_change_that_cant_be_told_fails_and_says_why(self):
        ok = self.run_steps({"snapshot": "after", "since": "before", "quests": {QUEST: [10, 20, 58]},
                             "changes": ["stage 58 set", "stage 58 done"], "only": True}, before_stages=(10, 20))
        self.assertFalse(ok)
        self.assertIn("didn't change: stage 58 done", self.printed)
        self.assertIn(f"{QUEST}: stage 58: only 'after' looked at it, so no change can be told", self.printed)

    def test_the_same_stages_on_both_sides_say_nothing_more(self):
        ok = self.run_steps({"snapshot": "after", "since": "before", "changes": ["stage 58 set", "stage 58 done"],
                             "only": True})
        self.assertTrue(ok, self.printed)
        self.assertNotIn("looked at", self.printed)
        with open(os.path.join(self.out, "snapshot after.txt"), encoding="utf-8") as f:
            self.assertNotIn("looked at", f.read())

    def test_a_quest_from_the_tests_forms(self):
        """{quest} is filled in where it names the quest (also as the key of "quests") and in "changes"."""
        test = {"name": "by form", "forms": {"quest": [PLUGIN, "0xD62"]},
                "steps": [{"snapshot": "before", "quests": {"{quest}": [10, 20, 58]}},
                          {"tool": "console", "args": {"command": "setstage {quest} 58", "capture": True}},
                          {"snapshot": "after", "since": "before",
                           "changes": ["{quest} stage 58 set", "{quest}: stage 58 done"], "only": True}]}
        original = self.game.tool

        def tool(name, options):
            if name == "console" and options.get("command", "").startswith("setstage"):
                self.set_58(self.game)
                return {"lines": []}
            return original(name, options)
        self.game.tool = tool
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            ok = ingame.run_test(self.game, test, self.out, self.out)
        self.assertTrue(ok, printed.getvalue())
        self.assertFalse([c for c in self.game.calls if "{quest}" in str(c)], "{quest} was sent to the game as it is")
        self.assertIn(("console", {"command": "sqv FE000D62", "capture": True}), self.game.calls)
        before = snapshot.load(os.path.join(self.out, "snapshot before.json"))["quests"][QUEST_ID]
        self.assertEqual(before["stage"], 20)
        self.assertEqual(before["stages_done"], {"10": True, "20": True, "58": False})
        self.assertEqual(before["objectives"], {"10": "completed", "20": "shown"})
        self.assertEqual(before["aliases"], {"Courier": "'Jonna' (0001AA62)", "Book": ""})

    def load(self, *steps, forms=None):
        """ingame.load_tests on a mod.json with one test of these steps."""
        folder = tempfile.mkdtemp(prefix="mpm-snapmod-")
        test = {"name": "t", "steps": list(steps), **({"forms": forms} if forms else {})}
        write(os.path.join(folder, "mod.json"), json.dumps({"stage_tests": False, "tests": [test]}))
        return ingame.load_tests(folder)

    def test_an_alias_that_isnt_in_forms_is_refused_before_the_run(self):
        forms = {"quest": [PLUGIN, "0xD62"]}
        self.load({"snapshot": "a", "quests": {"{quest}": [10]}},
                  {"snapshot": "b", "since": "a", "changes": ["{quest} stage 10 done"]}, forms=forms)
        bad = [
            [{"snapshot": "a", "quests": {"{oops}": [10]}}],                    # as the key of "quests"
            [{"snapshot": "a", "quests": ["{oops}"]}],
            [{"snapshot": "a", "quests": [QUEST]}, {"snapshot": "b", "since": "a", "changes": ["{oops} stage 10 done"]}],
        ]
        for steps in bad:
            with self.subTest(steps=steps):
                with self.assertRaises(mo2sync.Refused) as e:
                    self.load(*steps, forms=forms)
                self.assertIn("{oops} isn't one of its \"forms\"", str(e.exception))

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
            [{"snapshot": "a", "quests": [QUEST]}, {"snapshot": "b", "since": "a", "changes": [": ->"]}],   # no word in it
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

    def test_diff_of_snapshots_that_looked_at_different_stages(self):
        """As in the game on 14 Dec 2026: the first taken without stages, the second with them."""
        self.assertEqual(self.cli("take", "live-a", "--quest", QUEST)[0], 0)
        self.game.quest["stage"] = 58
        self.game.quest["done"].add(58)
        self.assertEqual(self.cli("take", "live-b", "--quest", f"{QUEST}:20,58")[0], 0)
        code, text = self.cli("diff", "live-a", "live-b")
        self.assertEqual(code, 0, text)
        self.assertIn(f"  {QUEST}: stage 58 set (was at stage 20)\n", text)
        self.assertNotIn("done", text)                      # not "stage 20 done": it was done all along
        self.assertIn(f"  {QUEST}: stages 20 and 58: only 'live-b' looked at them, so no change can be told\n", text)
        self.assertIn("1 change(s) in what both looked at.", text)
        self.assertEqual(text.count("only 'live-b' looked at"), 1, text)       # said once
        code, text = self.cli("diff", "live-a", "live-a")
        self.assertIn("Nothing changed.", text)
        self.assertNotIn("looked at", text)
        self.game.quest["stage"] = 20
        self.assertEqual(self.cli("take", "live-c", "--quest", f"{QUEST}:20")[0], 0)
        code, text = self.cli("diff", "live-c", "live-b")
        self.assertIn(f"  {QUEST}: stage 58: only 'live-b' looked at it, so no change can be told\n", text)
        self.assertIn("1 change(s) in what both looked at.", text)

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
