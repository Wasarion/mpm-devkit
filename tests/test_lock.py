"""mpm lock: one game, Creation Kit or xEdit at a time on this PC (mpm/lock.py).

Every test uses its own lock folder in the test run's scratch folder, never the PC's real one.
Processes that are "gone" or "running" are pretended (alive=, running=) except in the tests that
start real Python processes: concurrent takers, and a lock released when its program exits.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, lock  # noqa: E402
from helpers import run_mpm  # noqa: E402

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


def ledger(where=None, **kw) -> lock.Ledger:
    kw.setdefault("alive", lambda pid, started: True)
    kw.setdefault("running", lambda runs: False)
    return lock.Ledger(where or tempfile.mkdtemp(prefix="mpm-lock-"), **kw)


class TakeAndRelease(unittest.TestCase):
    def test_take_refuse_release(self):
        l = ledger()
        held = l.take("session A", "game", pid=111)
        self.assertEqual((held["owner"], held["runs"], held["pid"]), ("session A", "game", 111))
        with self.assertRaises(lock.Busy) as refused:
            l.take("session B", "ck")
        self.assertIn("session A", str(refused.exception))          # the refusal names the holder
        self.assertIn("game", str(refused.exception))
        self.assertTrue(l.release("session A"))
        self.assertEqual(l.take("session B", "ck")["owner"], "session B")

    def test_taking_it_again_marks_it_active(self):
        clock = Clock()
        l = ledger(now=clock)
        l.take("A", "game")
        clock.t += 600
        again = l.take("A", "game")
        self.assertEqual(again["active"], clock.t)
        self.assertEqual(again["taken"], clock.t - 600)

    def test_only_the_owner_releases(self):
        l = ledger()
        l.take("A", "game")
        with self.assertRaises(lock.Busy):
            l.release("B")
        self.assertEqual(l.status()["holder"]["owner"], "A")
        self.assertFalse(ledger().release("A"))        # nothing held: nothing to release

    def test_ledger_is_readable_json_with_the_holder(self):
        l = ledger()
        l.take("A", "xedit", pid=42)
        with open(l.path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["holder"]["owner"], "A")
        for key in ("pid", "runs", "taken", "active"):
            self.assertIn(key, data["holder"])
        with open(os.path.join(l.folder, lock.LOG), encoding="utf-8") as f:
            self.assertEqual(json.loads(f.readline())["what"], "taken")

    def test_needs_an_owner_and_a_known_program(self):
        with self.assertRaises(ValueError):
            ledger().take(" ", "game")
        with self.assertRaises(ValueError):
            ledger().take("A", "steam")

    def test_a_broken_ledger_is_never_taken_as_free(self):
        l = ledger()
        os.makedirs(l.folder, exist_ok=True)
        with open(l.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        with self.assertRaises(lock.LedgerError):
            l.take("A", "game")

    def test_a_writer_that_died_doesnt_block_forever(self):
        l = ledger()
        os.makedirs(l.folder, exist_ok=True)
        mutex = os.path.join(l.folder, lock.MUTEX)
        with open(mutex, "w") as f:
            f.write("999")
        old = time.time() - lock.MUTEX_STALE_SECONDS - 5
        os.utime(mutex, (old, old))
        self.assertEqual(l.take("A", "game")["owner"], "A")
        self.assertFalse(os.path.exists(mutex))


class Queue(unittest.TestCase):
    def test_first_come_first_served(self):
        l = ledger()
        l.take("A", "game")
        got = []

        def wait(owner):
            l.take(owner, "game", wait=30, poll=0.02)
            got.append(owner)

        b = threading.Thread(target=wait, args=("B",))
        b.start()
        self._until(lambda: [t["owner"] for t in l.status()["queue"]] == ["B"])
        c = threading.Thread(target=wait, args=("C",))
        c.start()
        self._until(lambda: [t["owner"] for t in l.status()["queue"]] == ["B", "C"])
        l.release("A")
        b.join(10)
        self.assertEqual(got, ["B"])                    # B came first; C still waits
        time.sleep(0.2)
        self.assertEqual(got, ["B"])
        l.release("B")
        c.join(10)
        self.assertEqual(got, ["B", "C"])
        self.assertEqual(l.status()["queue"], [])

    def test_no_jumping_the_queue(self):
        l = ledger()
        os.makedirs(l.folder, exist_ok=True)
        with open(l.path, "w", encoding="utf-8") as f:
            json.dump({"holder": None, "queue": [{"owner": "B", "runs": "ck", "pid": 5, "since": 1}]}, f)
        with self.assertRaises(lock.Busy) as refused:
            l.take("C", "game")
        self.assertIn("B is waiting first", str(refused.exception))
        self.assertEqual(l.take("B", "ck")["owner"], "B")

    def test_a_waiter_that_has_gone_is_dropped(self):
        l = ledger(alive=lambda pid, started: pid != 5)
        os.makedirs(l.folder, exist_ok=True)
        with open(l.path, "w", encoding="utf-8") as f:
            json.dump({"holder": None, "queue": [{"owner": "B", "runs": "ck", "pid": 5, "since": 1}]}, f)
        self.assertEqual(l.take("C", "game")["owner"], "C")

    def test_waiting_ends_with_a_refusal_and_leaves_the_queue(self):
        l = ledger()
        l.take("A", "game")
        with self.assertRaises(lock.Busy) as refused:
            l.take("B", "game", wait=0.1, poll=0.02)
        self.assertIn("waited", str(refused.exception))
        self.assertEqual(l.status()["queue"], [])

    def _until(self, check, seconds=10):
        end = time.time() + seconds
        while not check():
            if time.time() > end:
                self.fail("timed out")
            time.sleep(0.01)


class Stale(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.gone = set()
        self.open_programs = set()
        self.l = ledger(now=self.clock, alive=lambda pid, started: pid not in self.gone,
                        running=lambda runs: runs in self.open_programs)
        self.l.take("A", "game", pid=111)

    def test_not_while_its_process_runs(self):
        self.clock.t += 3 * 3600
        holder, why = self.l.release_stale(by="B")
        self.assertIn("still running", why)
        self.assertEqual(self.l.status()["holder"]["owner"], "A")

    def test_not_while_it_was_active_lately(self):
        self.gone.add(111)
        self.clock.t += 29 * 60
        holder, why = self.l.release_stale(by="B")
        self.assertIn("active", why)
        with self.assertRaises(lock.Busy):
            self.l.take("B", "game")

    def test_not_while_the_game_is_open(self):
        self.gone.add(111)
        self.open_programs.add("game")
        self.clock.t += 3 * 3600
        holder, why = self.l.release_stale(by="B")
        self.assertIn("SkyrimSE.exe", why)

    def test_gone_and_quiet_is_stale(self):
        self.gone.add(111)
        self.clock.t += 31 * 60
        self.assertEqual(self.l.status()["stale"], "")
        holder, why = self.l.release_stale(by="B")
        self.assertEqual((holder["owner"], why), ("A", ""))
        self.assertIsNone(self.l.status()["holder"])
        with open(os.path.join(self.l.folder, lock.LOG), encoding="utf-8") as f:
            last = json.loads(f.readlines()[-1])
        self.assertEqual((last["what"], last["owner"], last["by"]), ("released stale", "A", "B"))

    def test_take_releases_a_stale_lock_by_the_same_rules(self):
        self.gone.add(111)
        self.clock.t += 31 * 60
        notes = []
        self.assertEqual(self.l.take("B", "ck", notes=notes)["owner"], "B")
        self.assertIn("stale", notes[0])

    def test_a_new_process_with_the_same_number_doesnt_count(self):
        me = os.getpid()
        self.assertTrue(lock.process_alive(me, lock.process_started(me)))
        self.assertFalse(lock.process_alive(me, "not when it started"))


SCRIPT = """
import os, sys, time
sys.path.insert(0, {kit!r})
from mpm import lock
l = lock.Ledger({where!r}, running=lambda runs: False)
mode = sys.argv[1]
if mode == "race":
    while time.time() < float(sys.argv[3]):
        time.sleep(0.001)
    try:
        l.take(sys.argv[2], "game", pid=os.getpid())
        print("got it")
    except lock.Busy:
        print("busy")
elif mode == "hold":
    with l.hold("mpm xedit", "xedit"):
        print(l.status()["holder"]["pid"] == os.getpid())
elif mode == "die":
    l.take("crashed", "game", pid=os.getpid())
    os._exit(3)                       # no finally, no release: as if it were killed
"""


def python(where, *args, timeout=60) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", SCRIPT.format(kit=KIT, where=where), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def finish(p) -> tuple:
    out, err = p.communicate(timeout=60)
    return p.returncode, out.strip(), err


class TwoAtOnce(unittest.TestCase):
    def test_processes_racing_one_gets_it(self):
        where = tempfile.mkdtemp(prefix="mpm-lock-race-")
        start = str(time.time() + 3)          # all of them try at the same moment
        racers = [python(where, "race", f"session {n}", start) for n in range(8)]
        results = [finish(p) for p in racers]
        for code, out, err in results:
            self.assertEqual(code, 0, err)
        self.assertEqual(sorted(out for _, out, _ in results), ["busy"] * 7 + ["got it"])
        with open(os.path.join(where, lock.LEDGER), encoding="utf-8") as f:
            holder = json.load(f)["holder"]
        winner = [n for n, (_, out, _) in enumerate(results) if out == "got it"][0]
        self.assertEqual(holder["owner"], f"session {winner}")
        self.assertFalse(os.path.exists(os.path.join(where, lock.MUTEX)))

    def test_threads_taking_turns_never_share_it(self):
        l = ledger()
        inside, most, errors = [0], [0], []
        guard = threading.Lock()

        def work(owner):
            try:
                for _ in range(5):
                    l.take(owner, "game", wait=60, poll=0.005)
                    with guard:
                        inside[0] += 1
                        most[0] = max(most[0], inside[0])
                    time.sleep(0.002)
                    with guard:
                        inside[0] -= 1
                    l.release(owner)
            except Exception as e:      # noqa: BLE001 (reported below)
                errors.append(e)

        threads = [threading.Thread(target=work, args=(f"T{n}",)) for n in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(120)
        self.assertEqual(errors, [])
        self.assertEqual(most[0], 1)
        status = l.status()
        self.assertIsNone(status["holder"])
        self.assertEqual(status["queue"], [])


class ReleasedOnExit(unittest.TestCase):
    def test_the_kits_own_launch_releases_when_done(self):
        where = tempfile.mkdtemp(prefix="mpm-lock-exit-")
        code, out, err = finish(python(where, "hold"))
        self.assertEqual((code, out), (0, "True"), err)
        self.assertIsNone(lock.Ledger(where).status()["holder"])

    def test_released_even_when_the_run_fails(self):
        l = ledger()
        with self.assertRaises(RuntimeError):
            with l.hold("mpm xedit", "xedit"):
                raise RuntimeError("xEdit crashed")
        self.assertIsNone(l.status()["holder"])

    def test_a_lock_taken_by_hand_is_left_to_its_owner(self):
        l = ledger()
        l.take("session A", "game")
        with l.hold("session A", "xedit"):
            pass
        holder = l.status()["holder"]
        self.assertEqual((holder["owner"], holder["runs"]), ("session A", "game"))

    def test_a_killed_holder_is_stale_once_quiet(self):
        where = tempfile.mkdtemp(prefix="mpm-lock-die-")
        code, _, err = finish(python(where, "die"))
        self.assertEqual(code, 3, err)
        real = lock.Ledger(where, running=lambda runs: False)
        self.assertIn("active", real.status()["stale"])     # its process has gone, but only just
        later = lock.Ledger(where, running=lambda runs: False, now=lambda: time.time() + 31 * 60)
        holder, why = later.release_stale(by="test")
        self.assertEqual((holder["owner"], why), ("crashed", ""))


class Command(unittest.TestCase):
    def setUp(self):
        self.cfg = config.Config(lock_dir=tempfile.mkdtemp(prefix="mpm-lock-cmd-"))

    def test_take_status_release(self):
        code, out = run_mpm(["lock", "take", "--owner", "session A", "--for", "ck"], self.cfg)
        self.assertEqual(code, 0, out)
        self.assertIn("The lock is yours", out)
        code, out = run_mpm(["lock", "take", "--owner", "session B"], self.cfg)
        self.assertEqual(code, 2, out)
        self.assertIn("Refused: session A has it for the Creation Kit", out)
        code, out = run_mpm(["lock", "status"], self.cfg)
        self.assertIn("session A has it", out)
        self.assertIn("not stale", out)
        code, out = run_mpm(["lock", "release-stale"], self.cfg)
        self.assertEqual(code, 2, out)
        code, out = run_mpm(["lock", "release", "--owner", "session A"], self.cfg)
        self.assertEqual((code, out.strip()), (0, "Released."))
        code, out = run_mpm(["lock", "status"], self.cfg)
        self.assertIn("Free", out)

    def test_the_folder_comes_from_the_settings(self):
        cfg = config.load(os.path.join(tempfile.mkdtemp(), "none.json"), env={"MPM_LOCK_DIR": "X:/locks"})
        self.assertEqual(lock.folder(cfg), "X:/locks")
        self.assertTrue(lock.default_folder({"LOCALAPPDATA": "C:/Local"}).replace("\\", "/")
                        .endswith("C:/Local/mpm-devkit/lock"))


if __name__ == "__main__":
    unittest.main()
