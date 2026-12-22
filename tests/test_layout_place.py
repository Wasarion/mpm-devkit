"""mpm layout place: the Creation Kit places the layout's pieces, and moves back what has moved.

The CK is a stand-in here that only writes down what it was asked; the real one is driven by mpm/ck.py."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import ck, config, layout, layout_place, layout_text, lock, watchdog  # noqa: E402
from helpers import plugin, run_mpm, write  # noqa: E402
from test_layout import HEAD, make_vanilla  # noqa: E402

Spot, Step = layout.Spot, layout_place.Step


def standing(edid, x, y, z=0, turn=0.0, base="03B6AB:Skyrim.esm"):
    return layout_text.Standing(edid, "000900:Moth Priest - Test.esp", base, x, y, z, turn)


class StandIn:
    """Writes down what the CK is asked to do. fail_at: the place or move (counted from 1) that fails."""

    def __init__(self, fail_at=None, active="Moth Priest - Test.esp", save_fails=False):
        self.calls, self.fail_at, self.done, self.active, self.save_fails = [], fail_at, 0, active, save_fails

    last_word = ""

    def words(self):
        """As mpm.ck.Ck: each word says that it runs (the time limit hears that)."""
        def told(word):
            return lambda *args, **more: (self._beat(), word(*args, **more))[1]
        return {n: told(getattr(self, n)) for n in ("cell", "place", "move", "save")}

    def title(self):
        return f"Creation Kit - [{self.active}]"

    def cell(self, name):
        self.calls.append(("cell", name))

    def _do(self, call):
        self.done += 1
        if self.fail_at == self.done:
            raise ck.Failed("the Object Window didn't answer")
        self.calls.append(call)

    def place(self, base, name, at=None, turned=None, scale=None):
        self._do(("place", base, name, at, turned))

    def move(self, ref, at=None, turned=None, scale=None):
        self._do(("move", ref, at, turned))

    def save(self):
        if self.save_fails:
            raise ck.Failed("the plugin wasn't written within 90 s")
        self.calls.append(("save",))


class Steps(unittest.TestCase):
    def test_steps_place_move_keep(self):
        spots = [Spot("a", "DweHallBg1way01", 0, 0, 0, 0), Spot("b", "DweHallBg1way01", 0, 768, 0, 0),
                 Spot("c", "DweHallBg1way01", 0, 1536, 0, 90)]
        steps, extra = layout_place.steps(spots, "MPM_T_", [standing("MPM_T_b", 40, 768), standing("mpm_t_c", 1, 1537, 0, 90.2)])
        self.assertEqual(steps, [Step("place", "MPM_T_a", "DweHallBg1way01", (0, 0, 0), 0),
                                 Step("move", "MPM_T_b", "DweHallBg1way01", (0, 768, 0), 0),
                                 Step("keep", "MPM_T_c", "DweHallBg1way01", (0, 1536, 0), 90)])
        self.assertEqual(extra, [])

    def test_turned_otherwise_is_moved(self):
        steps, _ = layout_place.steps([Spot("a", "DweHallBg1way01", 0, 0, 0, 0)], "MPM_T_", [standing("MPM_T_a", 0, 0, 0, 359.0)])
        self.assertEqual(steps[0].do, "move")
        steps, _ = layout_place.steps([Spot("a", "DweHallBg1way01", 0, 0, 0, 0)], "MPM_T_", [standing("MPM_T_a", 0, 0, 0, 359.8)])
        self.assertEqual(steps[0].do, "keep")

    def test_a_piece_the_layout_no_longer_has_is_reported(self):
        steps, extra = layout_place.steps([Spot("a", "DweHallBg1way01", 0, 0, 0, 0)], "MPM_T_",
                                          [standing("MPM_T_a", 0, 0), standing("MPM_T_old", 9, 9), standing("OtherRef", 5, 5)])
        self.assertEqual([s.do for s in steps], ["keep"])
        self.assertEqual(extra, ["MPM_T_old"])


class Run(unittest.TestCase):
    def places(self, n):
        return [Step("place", f"MPM_T_p{i}", "DweHallBg1way01", (0, 768 * i, 0), 0) for i in range(1, n + 1)]

    def test_run_saves_every_25(self):
        kit = StandIn()
        done = layout_place.run(kit, "TestCell", self.places(60), say=lambda *a: None)
        self.assertEqual(done, 60)
        self.assertEqual(kit.calls[0], ("cell", "TestCell"))
        saves = [i for i, c in enumerate(kit.calls) if c == ("save",)]
        self.assertEqual(saves, [26, 52, 63])           # after 25, 50 and at the end (the cell is call 0)

    def test_keep_steps_change_nothing(self):
        kit = StandIn()
        steps = [Step("keep", "MPM_T_a", "DweHallBg1way01", (0, 0, 0), 0)]
        self.assertEqual(layout_place.run(kit, "TestCell", steps, say=lambda *a: None), 0)
        self.assertEqual(kit.calls, [("cell", "TestCell")])         # nothing to save

    def test_a_move_puts_it_back(self):
        kit = StandIn()
        layout_place.run(kit, "TestCell", [Step("move", "MPM_T_b", "DweHallBg1way01", (0, 768, 0), 90)], say=lambda *a: None)
        self.assertIn(("move", "MPM_T_b", (0, 768, 0), (0, 0, 90)), kit.calls)

    def test_run_stops_at_the_first_error(self):
        kit = StandIn(fail_at=40)
        with self.assertRaises(layout_place.Stopped) as e:
            layout_place.run(kit, "TestCell", self.places(60), say=lambda *a: None)
        self.assertEqual(e.exception.done, 39)
        self.assertIn("MPM_T_p40", str(e.exception))
        self.assertEqual(kit.calls.count(("save",)), 1)              # after 25; nothing saved after the error
        self.assertNotIn(("place", "DweHallBg1way01", "MPM_T_p41", (0, 768 * 41, 0), (0, 0, 0)), kit.calls)

    def test_a_failed_save_is_a_stop_too(self):
        kit = StandIn(save_fails=True)
        with self.assertRaises(layout_place.Stopped) as e:
            layout_place.run(kit, "TestCell", self.places(3), say=lambda *a: None)
        self.assertEqual(e.exception.done, 3)
        self.assertIn("save", str(e.exception))


class CommandBase(unittest.TestCase):
    LAYOUT = "entry DweHallBg1way01 at 0, 0, 0\nhall2 DweHallBg1way01 next to entry, north\n"

    def setUp(self):
        self.top = tempfile.mkdtemp(prefix="mpm-layout-place-")
        make_vanilla(self.top)
        self.repo = os.path.join(self.top, "mods")
        write(os.path.join(self.repo, "test", "mod", "Moth Priest - Test.esp"),
              plugin(light=True, own_ids=(0x000,), next_id=0x001, version=1.71))
        self.lock_dir = tempfile.mkdtemp()
        self.cfg = config.Config(builds=os.path.join(self.top, "builds"), mods_repo=self.repo, lock_dir=self.lock_dir)
        self.file = os.path.join(self.top, "ruin.txt")
        self.kit = StandIn()
        self.text = os.path.join(self.repo, "test", "source", "spriggit", "Moth Priest - Test.esp", "RecordData.yaml")
        write(self.text, b"FormKey: 000800:Moth Priest - Test.esp\n")

    def ck_done(self):
        """As ck-done would: the plugin's text written again, after the CK saved."""
        stamp = os.path.join(self.top, "builds", "layout", "ruin.placed")
        later = max(os.stat(stamp).st_mtime_ns if os.path.exists(stamp) else 0, os.stat(self.text).st_mtime_ns) + 10**9
        os.utime(self.text, ns=(later, later))

    def run_place(self, text, *argv):
        with open(self.file, "w", encoding="utf-8") as f:
            f.write(HEAD + text)
        attach = mock.Mock(return_value=self.kit)
        code, said = run_mpm(["layout", "place", self.file, *argv], self.cfg, mock.patch.object(ck, "attach", attach))
        return code, said, attach


class Command(CommandBase):
    def test_without_apply_it_only_prints(self):
        code, said, attach = self.run_place(self.LAYOUT)
        self.assertEqual(code, 0, said)
        self.assertIn("place MPM_T_entry", said)
        self.assertIn("place MPM_T_hall2", said)
        self.assertIn("--apply", said)
        attach.assert_not_called()

    def test_refused_without_the_lock(self):
        code, said, attach = self.run_place(self.LAYOUT, "--apply")
        self.assertEqual(code, 2, said)
        self.assertIn("lock", said)
        attach.assert_not_called()

    def test_refused_when_check_fails(self):
        lock.Ledger(self.lock_dir).take("tester", "ck", pid=os.getpid())
        code, said, attach = self.run_place("budget 1\n" + self.LAYOUT, "--apply")
        self.assertEqual(code, 2, said)
        self.assertIn("the budget is 1", said)
        attach.assert_not_called()

    def test_apply_places_through_the_ck(self):
        lock.Ledger(self.lock_dir).take("tester", "ck", pid=os.getpid())
        code, said, attach = self.run_place(self.LAYOUT, "--apply")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.kit.calls, [("cell", "TestCell"),
                                          ("place", "DweHallBg1way01", "MPM_T_entry", (0, 0, 0), (0, 0, 0)),
                                          ("place", "DweHallBg1way01", "MPM_T_hall2", (0, 768, 0), (0, 0, 0)),
                                          ("save",)])
        self.assertIn("ck-done", said)

    def test_apply_has_a_time_limit_that_hears_each_word(self):
        lock.Ledger(self.lock_dir).take("tester", "ck", pid=os.getpid())
        beats = []
        with mock.patch.object(watchdog.Watch, "beat", lambda watch: beats.append(1)), \
                mock.patch.object(watchdog, "time_limit", wraps=watchdog.time_limit) as limit:
            self.assertEqual(self.run_place(self.LAYOUT, "--apply")[0], 0)
        self.assertGreater(limit.call_args.kwargs["quiet"], 0)
        self.assertEqual(len(beats), 4)

    def test_refused_when_the_ck_has_another_plugin_open(self):
        lock.Ledger(self.lock_dir).take("tester", "ck", pid=os.getpid())
        self.kit.active = "Moth Priest - Main Quest.esp"
        code, said, _ = self.run_place(self.LAYOUT, "--apply")
        self.assertEqual(code, 2, said)
        self.assertIn("Moth Priest - Main Quest.esp", said)
        self.assertEqual(self.kit.calls, [])

    def test_a_second_run_before_ck_done_is_refused(self):
        lock.Ledger(self.lock_dir).take("tester", "ck", pid=os.getpid())
        self.assertEqual(self.run_place(self.LAYOUT, "--apply")[0], 0)
        self.kit.calls.clear()
        code, said, _ = self.run_place(self.LAYOUT, "--apply")
        self.assertEqual(code, 2, said)
        self.assertIn("ck-done", said)
        self.assertEqual(self.kit.calls, [])
        self.ck_done()
        code, said, _ = self.run_place(self.LAYOUT, "--apply")
        self.assertEqual(code, 0, said)

    def test_a_failed_save_says_what_was_done(self):
        lock.Ledger(self.lock_dir).take("tester", "ck", pid=os.getpid())
        self.kit.save_fails = True
        code, said, _ = self.run_place(self.LAYOUT, "--apply")
        self.assertEqual(code, 1, said)
        self.assertIn("2 done", said)

    def test_a_stop_says_what_was_done(self):
        lock.Ledger(self.lock_dir).take("tester", "ck", pid=os.getpid())
        self.kit.fail_at = 2
        code, said, _ = self.run_place(self.LAYOUT, "--apply")
        self.assertEqual(code, 1, said)
        self.assertIn("MPM_T_hall2", said)
        self.assertIn("1 done", said)


class CompareCommand(CommandBase):
    def test_compare_before_anything_is_placed(self):
        with open(self.file, "w", encoding="utf-8") as f:
            f.write(HEAD + self.LAYOUT)
        code, said = run_mpm(["layout", "compare", self.file], self.cfg)
        self.assertEqual(code, 1, said)
        self.assertIn("0 in place, 2 missing, 0 moved, 0 not in the layout", said)
        self.assertTrue(os.path.isfile(os.path.join(self.top, "builds", "layout", "ruin.compare.json")))

    def test_compare_before_ck_done_is_refused(self):
        lock.Ledger(self.lock_dir).take("tester", "ck", pid=os.getpid())
        self.assertEqual(self.run_place(self.LAYOUT, "--apply")[0], 0)
        code, said = run_mpm(["layout", "compare", self.file], self.cfg)
        self.assertEqual(code, 2, said)
        self.assertIn("ck-done", said)


class Compare(unittest.TestCase):
    def setUp(self):
        self.builds = tempfile.mkdtemp(prefix="mpm-layout-compare-")
        self.spots = [Spot("a", "DweHallBg1way01", 0, 0, 0, 0), Spot("b", "DweHallBg1way01", 0, 768, 0, 0),
                      Spot("c", "DweHallBg1way01", 0, 1536, 0, 0), Spot("d", "DweHallBg1way01", 0, 2304, 0, 0)]
        self.standing = [standing("MPM_T_a", 0, 0), standing("MPM_T_b", 0, 768), standing("MPM_T_c", 50, 1536),
                         standing("MPM_T_old", 0, 9000)]

    def test_compare_counts(self):
        code, lines, counts = layout_place.compare("ruin", self.spots, "MPM_T_", self.standing, self.builds)
        self.assertEqual(code, 1)
        self.assertIn("2 in place, 1 missing, 1 moved, 1 not in the layout", lines[-1])
        self.assertIn("  missing: MPM_T_d", lines)
        self.assertIn("  moved: MPM_T_c", lines)
        self.assertIn("  not in the layout: MPM_T_old", lines)

    def test_another_thing_under_the_name_is_not_in_place(self):
        code, lines, counts = layout_place.compare("ruin", self.spots[:1], "MPM_T_", self.standing[:1], self.builds,
                                                   forms={"DweHallBg1way01": "04C564:Skyrim.esm"})
        self.assertEqual((code, counts["moved"]), (1, 1))
        self.assertIn("  another thing: MPM_T_a", lines)

    def test_compare_all_in_place(self):
        code, lines, _ = layout_place.compare("ruin", self.spots[:2], "MPM_T_", self.standing[:2], self.builds)
        self.assertEqual(code, 0)
        self.assertIn("2 in place", lines[-1])

    def test_compare_writes_its_counts(self):
        layout_place.compare("ruin", self.spots, "MPM_T_", self.standing, self.builds)
        with open(os.path.join(self.builds, "layout", "ruin.compare.json"), encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual({k: saved[k] for k in ("layout", "in_place", "missing", "moved", "extra")},
                         {"layout": "ruin", "in_place": 2, "missing": 1, "moved": 1, "extra": 1})
        self.assertIn("when", saved)


if __name__ == "__main__":
    unittest.main()
