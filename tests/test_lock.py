"""mpm lock: one game, Creation Kit or xEdit at a time on this PC (mpm/lock.py).

Every test uses its own lock folder in the test run's scratch folder, never the PC's real one.
Processes that are "gone" or "running" are pretended (alive=, running=) except in the tests that
start real Python processes: concurrent takers, two runs under one name, a lock released when its
program exits, and `mpm.py lock take` run the way `py mpm.py` runs it (ByHandFromARealProcess).
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, lock  # noqa: E402
from helpers import run_mpm  # noqa: E402

ORIGINAL_INIT = lock.Ledger.__init__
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

    def test_taking_it_again_keeps_what_it_guards(self):
        l = ledger()
        l.take("A", "ck")
        self.assertEqual(l.take("A")["runs"], "ck")         # no --for: still the Creation Kit's lock
        self.assertEqual(l.take("A", "game")["runs"], "game")   # said anew: changed
        self.assertEqual(ledger().take("B")["runs"], "game")    # a first take without --for: the game

    def test_the_holder_takes_it_again_while_others_wait(self):
        clock = Clock()
        l = ledger(now=clock)
        l.take("A", "ck", pid=111)
        with self.assertRaises(lock.Busy):
            l.take("B", "game", wait=0.05, poll=0.02)
        with open(l.path, encoding="utf-8") as f:
            data = json.load(f)
        data["queue"] = [{"owner": "B", "runs": "game", "pid": 5, "since": clock.t}]   # B waits on
        with open(l.path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        clock.t += 600
        again = l.take("A", pid=111)                        # was refused: "B is waiting first"
        self.assertEqual((again["active"], again["runs"]), (clock.t, "ck"))
        self.assertEqual([t["owner"] for t in l.status()["queue"]], ["B"])      # and B keeps its place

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

    def test_a_writer_that_just_died_is_waited_out(self):
        # A writer may die a moment before we come. Its file counts as left behind only after
        # MUTEX_STALE_SECONDS, so our patience has to be longer than that, or we'd give up too early.
        self.assertGreater(lock.MUTEX_PATIENCE_SECONDS, lock.MUTEX_STALE_SECONDS)
        l = ledger()
        os.makedirs(l.folder, exist_ok=True)
        with open(os.path.join(l.folder, lock.MUTEX), "w") as f:
            f.write("999")                                  # made just now, by a writer that died
        ratio = lock.MUTEX_PATIENCE_SECONDS / lock.MUTEX_STALE_SECONDS
        with mock.patch.object(lock, "MUTEX_STALE_SECONDS", 0.4), \
                mock.patch.object(lock, "MUTEX_PATIENCE_SECONDS", 0.4 * ratio):
            self.assertEqual(l.take("A", "game")["owner"], "A")

    def test_a_wait_that_ran_out_while_the_pc_stood_still_looks_once_more(self):
        # The PC sleeps (or is very busy) for longer than our patience, just after we looked at the file of a
        # writer that died. It is old now: we clear it and get in. Giving up at once was wrong (1 Jan 2027).
        l = ledger()
        os.makedirs(l.folder, exist_ok=True)
        mutex = os.path.join(l.folder, lock.MUTEX)
        with open(mutex, "w") as f:
            f.write("999")
        clock = [1000.0]

        def asleep(seconds):
            clock[0] += lock.MUTEX_PATIENCE_SECONDS + 5
            old = time.time() - lock.MUTEX_PATIENCE_SECONDS - 5
            os.utime(mutex, (old, old))

        with mock.patch.object(lock.time, "monotonic", lambda: clock[0]), mock.patch.object(lock.time, "sleep", asleep):
            self.assertEqual(l.take("A", "game")["owner"], "A")
        self.assertFalse(os.path.exists(mutex))

    def test_a_live_writers_file_is_never_removed_as_a_dead_ones(self):
        # Two waiters both see a dead writer's old file. The first removes it and makes its own; the
        # second must not remove "the old file" now: it is the first one's, who is writing.
        l = ledger()
        os.makedirs(l.folder, exist_ok=True)
        mutex = os.path.join(l.folder, lock.MUTEX)
        with open(mutex, "w") as f:
            f.write("999")
        old = time.time() - lock.MUTEX_STALE_SECONDS - 5
        os.utime(mutex, (old, old))
        real, looks = os.path.getmtime, []

        def the_first_waiter_gets_in_after_our_first_look(path):
            age = real(path)
            if path == mutex and not looks:
                looks.append(path)
                os.remove(mutex)
                with open(mutex, "w") as f:
                    f.write("the first waiter, writing now")
            return age

        with mock.patch.object(os.path, "getmtime", the_first_waiter_gets_in_after_our_first_look), \
                mock.patch.object(lock, "MUTEX_PATIENCE_SECONDS", 0.3, create=True):
            with self.assertRaises(lock.LedgerError):       # we wait for it, and give up: never both
                l.take("A", "game")
        with open(mutex) as f:
            self.assertEqual(f.read(), "the first waiter, writing now")

    def test_a_log_that_cant_be_written_stops_no_take_or_release(self):
        l = ledger()
        os.makedirs(os.path.join(l.folder, lock.LOG))       # a folder where the log file should be
        self.assertEqual(l.take("A", "game")["owner"], "A")
        self.assertTrue(l.release("A"))
        self.assertIsNone(l.status()["holder"])


class OneNameTwoSessions(unittest.TestCase):
    """The name alone doesn't make a lock yours: two sessions may use the same one."""

    def test_another_running_process_with_our_name_is_refused(self):
        l = ledger()                                        # every process "still runs"
        l.take("session A", "xedit", pid=111)
        with self.assertRaises(lock.Busy) as refused:
            l.take("session A", "xedit", pid=222)
        self.assertIn("same name", str(refused.exception))
        self.assertEqual(l.status()["holder"]["pid"], 111)

    def test_the_same_process_takes_it_again(self):
        l = ledger()
        l.take("session A", "game", pid=111)
        self.assertEqual(l.take("session A", pid=111)["pid"], 111)

    def test_our_name_left_by_a_process_that_has_gone_is_ours(self):
        l = ledger(alive=lambda pid, started: pid != 111)
        l.take("session A", "game", pid=111)
        self.assertEqual(l.take("session A", pid=222)["pid"], 222)

    def test_two_xedit_runs_under_one_name_dont_both_start(self):
        l = ledger()
        l.take("session A", "xedit", pid=111)               # another session's mpm xedit, still running
        with self.assertRaises(lock.Busy):
            with l.hold("session A", "xedit"):
                self.fail("the second run got in too")
        self.assertEqual(l.status()["holder"]["pid"], 111)  # and the first one's lock is left alone

    def test_two_real_runs_under_one_name(self):
        where = tempfile.mkdtemp(prefix="mpm-lock-name-")
        first = python(where, "hold", "one name", "stay")
        try:
            self.assertEqual(first.stdout.readline().strip(), "True")       # it is in, and stays in
            self.assertEqual(finish(python(where, "hold", "one name"))[1], "busy")
        finally:
            first.stdin.write("\n")                         # let the first one finish
            code, _, err = finish(first)
        self.assertEqual(code, 0, err)
        self.assertIsNone(lock.Ledger(where).status()["holder"])

    def test_the_default_name_is_one_of_this_runs_own(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("MPM_LOCK_OWNER", None)
            self.assertEqual(lock.default_owner("mpm xedit"), f"mpm xedit ({os.getpid()})")
            os.environ["MPM_LOCK_OWNER"] = "dusk-wing session"
            self.assertEqual(lock.default_owner("mpm xedit"), "dusk-wing session")


class SessionProcess(unittest.TestCase):
    """A lock taken by hand follows the session's own program, not py.exe, which ends with the command."""

    def find(self, table, started=str):
        return lock.session_process(50, table, started)     # started=str: a bigger number started later

    def test_past_the_launchers_and_shells_on_windows(self):
        table = {50: (40, "python.exe"), 40: (30, "py.exe"), 30: (25, "bash.exe"), 25: (20, "cmd.exe"),
                 20: (10, "claude.exe"), 10: (4, "explorer.exe")}
        self.assertEqual(self.find(table), 20)

    def test_past_the_launchers_and_shells_on_linux(self):
        table = {50: (40, "python3.12"), 40: (30, "sh"), 30: (20, "bash"), 20: (1, "node"), 1: (0, "systemd")}
        self.assertEqual(self.find(table), 20)

    def test_none_when_there_are_only_launchers(self):
        self.assertIsNone(self.find({50: (40, "python.exe"), 40: (30, "powershell.exe")}))
        self.assertIsNone(self.find({}))

    def test_a_parent_number_given_to_a_newer_program_doesnt_count(self):
        table = {50: (40, "py.exe"), 40: (30, "bash.exe"), 30: (20, "notepad.exe")}
        times = {50: "500", 40: "400", 30: "900"}           # "30" started after its "child": not its parent
        self.assertIsNone(self.find(table, times.get))

    @unittest.skipUnless(sys.platform in ("win32", "linux"), "the process list is read on Windows and Linux")
    def test_the_real_one(self):
        table = lock.processes()
        self.assertIn(os.getpid(), table)
        found = lock.session_process()
        if found is not None:                               # none above us but launchers: nothing to check
            self.assertNotEqual(found, os.getpid())
            self.assertTrue(lock.process_alive(found, lock.process_started(found)))
            name = table[found][1].lower().removesuffix(".exe")
            self.assertNotIn(name, ("py", "python", "python3", "bash", "sh", "cmd", "powershell", "pwsh"))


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

    def test_a_quiet_lock_says_how_it_is_released_when_its_session_has_ended(self):
        # one app may be the process of many sessions: it still runs when the one that took the lock has ended
        self.clock.t += 31 * 60
        way = 'py mpm.py lock release --owner "A"'
        with self.assertRaises(lock.Busy) as refused:
            self.l.take("B", "game")
        self.assertIn(way, str(refused.exception))
        self.assertIn("If you know that session has ended", str(refused.exception))
        self.assertIn(way, self.l.if_forgotten(self.l.status()["holder"]))
        self.assertEqual(self.l.status()["holder"]["owner"], "A")       # the rule itself is as it was

    def test_not_said_while_it_is_used_or_its_program_is_open(self):
        self.assertEqual(self.l.if_forgotten(self.l.status()["holder"]), "")
        self.clock.t += 31 * 60
        self.open_programs.add("game")
        self.assertEqual(self.l.if_forgotten(self.l.status()["holder"]), "")
        with self.assertRaises(lock.Busy) as refused:
            self.l.take("B", "game")
        self.assertNotIn("release --owner", str(refused.exception))

    def test_touch_marks_it_active_whatever_process_took_it(self):
        self.clock.t += 600
        self.assertTrue(self.l.touch("A"))
        self.assertEqual(self.l.status()["holder"]["active"], self.clock.t)
        self.assertEqual(self.l.status()["holder"]["pid"], 111)
        self.assertFalse(self.l.touch("B"))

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
    print("ready", flush=True)
    while not os.path.exists(sys.argv[3]):      # the test makes this file once every racer is ready
        time.sleep(0.001)
    try:
        l.take(sys.argv[2], "game", pid=os.getpid())
        print("got it")
    except lock.Busy:
        print("busy")
elif mode == "hold":
    try:
        with l.hold(sys.argv[2] if len(sys.argv) > 2 else "mpm xedit", "xedit"):
            print(l.status()["holder"]["pid"] == os.getpid(), flush=True)
            if len(sys.argv) > 3:
                sys.stdin.readline()      # stay inside until the test says so
    except lock.Busy:
        print("busy")
elif mode == "die":
    l.take("crashed", "game", pid=os.getpid())
    os._exit(3)                       # no finally, no release: as if it were killed
"""


def python(where, *args, timeout=60) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", SCRIPT.format(kit=KIT, where=where), *args],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def finish(p) -> tuple:
    out, err = p.communicate(timeout=60)
    return p.returncode, out.strip(), err


class TwoAtOnce(unittest.TestCase):
    def test_processes_racing_one_gets_it(self):
        self.race(tempfile.mkdtemp(prefix="mpm-lock-race-"))

    def test_processes_racing_past_a_dead_writers_file(self):
        where = tempfile.mkdtemp(prefix="mpm-lock-race-dead-")
        mutex = os.path.join(where, lock.MUTEX)
        with open(mutex, "w") as f:
            f.write("999")
        old = time.time() - lock.MUTEX_STALE_SECONDS - 5
        os.utime(mutex, (old, old))
        self.race(where)                      # all of them find it, one clears it, one gets the lock
        self.assertFalse(os.path.exists(os.path.join(where, lock.CLEARING)))

    def race(self, where):
        go = os.path.join(tempfile.mkdtemp(prefix="mpm-lock-race-go-"), "go")
        racers = [python(where, "race", f"session {n}", go) for n in range(8)]
        for p in racers:
            p.stdout.readline()               # "ready": its Python has started and loaded the kit
        with open(go, "w"):                   # all of them try at the same moment
            pass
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
        # While one thread writes the ledger, the others try again after a pause that grows to 0.1 s:
        # most of this test's time was those pauses. With a short one they try more often (so they
        # get in each other's way more, not less) and the test takes a third of the time.
        with mock.patch.object(lock, "MUTEX_PAUSE_MOST", 0.005):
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

    def test_a_release_that_fails_doesnt_hide_how_the_run_ended(self):
        l = ledger()
        said = io.StringIO()
        with mock.patch.object(l, "release", side_effect=lock.LedgerError("lock.json can't be written")), \
                contextlib.redirect_stderr(said):
            with self.assertRaises(RuntimeError):           # xEdit's own failure, not the lock's
                with l.hold("mpm xedit", "xedit"):
                    raise RuntimeError("xEdit crashed")
            with l.hold("mpm xedit", "xedit"):              # and a run that went well stays one
                pass
        self.assertIn("lock release --owner", said.getvalue())      # how to release it by hand

    def test_released_with_a_log_that_cant_be_written(self):
        l = ledger()
        os.makedirs(os.path.join(l.folder, lock.LOG))
        with l.hold("mpm xedit", "xedit"):
            pass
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

    def test_a_quiet_lock_says_the_way_out_in_status_and_release_stale(self):
        run_mpm(["lock", "take", "--owner", "H3", "--pid", str(os.getpid())], self.cfg)
        with mock.patch.object(lock, "QUIET_MINUTES", 0), mock.patch.object(lock, "programs_running", return_value=False), \
                mock.patch.object(lock.Ledger, "__init__", autospec=True,
                                  side_effect=lambda me, where: ORIGINAL_INIT(me, where, quiet_minutes=0,
                                                                              running=lambda runs: False)):
            for argv in (["lock", "status"], ["lock", "release-stale"], ["lock", "take", "--owner", "B"]):
                with self.subTest(argv):
                    self.assertIn('py mpm.py lock release --owner "H3"', run_mpm(argv, self.cfg)[1])

    def test_take_again_without_for_keeps_the_creation_kit(self):
        run_mpm(["lock", "take", "--owner", "session A", "--for", "ck"], self.cfg)
        code, out = run_mpm(["lock", "take", "--owner", "session A"], self.cfg)
        self.assertEqual(code, 0, out)
        self.assertIn("already yours", out)
        self.assertIn("session A has it for the Creation Kit", out)

    def test_no_process_to_follow_is_said(self):
        with mock.patch.object(lock, "session_process", return_value=None, create=True):
            code, out = run_mpm(["lock", "take", "--owner", "session A"], self.cfg)
        self.assertEqual(code, 0, out)
        self.assertIsNone(lock.Ledger(self.cfg.lock_dir).status()["holder"]["pid"])
        self.assertIn("no process", out)
        code, out = run_mpm(["lock", "status"], self.cfg)
        self.assertIn("no process", out)

    def test_the_folder_comes_from_the_settings(self):
        cfg = config.load(os.path.join(tempfile.mkdtemp(), "none.json"), env={"MPM_LOCK_DIR": "X:/locks"})
        self.assertEqual(lock.folder(cfg), "X:/locks")

    def test_the_folder_is_the_same_for_every_window(self):
        """Windows gives an app from a package (the Claude app) its own private copy of what it makes
        in AppData. A lock in there is one file for Claude and another for your own Terminal: on 15 Dec
        2026 one side said "free" while the other held it. So the lock is in the user's own folder."""
        home = "C:/Users/someone"
        where = lock.default_folder({"USERPROFILE": home, "LOCALAPPDATA": home + "/AppData/Local",
                                     "APPDATA": home + "/AppData/Roaming"}).replace("\\", "/")
        self.assertEqual(where, home + "/.mpm-devkit/lock")
        self.assertNotIn("AppData", where)

    def test_the_folder_without_a_windows_user_folder(self):
        self.assertEqual(lock.default_folder({}), os.path.join(os.path.expanduser("~"), ".mpm-devkit", "lock"))


# What py.exe does with `py mpm.py ...`: start Python with the same words, wait for it, and end.
LAUNCHER = "import subprocess, sys; sys.exit(subprocess.call([sys.executable] + sys.argv[1:]))"


class ByHandFromARealProcess(unittest.TestCase):
    """`mpm.py lock take` in a process of its own, under a launcher that ends with it, like py.exe."""

    def setUp(self):
        self.where = tempfile.mkdtemp(prefix="mpm-lock-hand-")

    def mpm_lock(self, *args) -> tuple:
        env = dict(os.environ, MPM_LOCK_DIR=self.where, MPM_JOURNAL="")     # never the PC's lock or journal
        done = subprocess.run([sys.executable, "-c", LAUNCHER, os.path.join(KIT, "mpm.py"), "lock", *args],
                              env=env, capture_output=True, text=True, timeout=120)
        return done.returncode, done.stdout + done.stderr

    def test_the_recorded_process_is_still_there_after_the_command(self):
        code, out = self.mpm_lock("take", "--owner", "session A", "--for", "ck")
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.where, lock.LEDGER), encoding="utf-8") as f:
            holder = json.load(f)["holder"]
        # The command and its launcher have ended. The lock must not follow either of them, or it
        # would count as "its process has gone" from the first second.
        if holder["pid"]:
            self.assertTrue(lock.process_alive(holder["pid"], holder["pid_started"]), out)
        self.assertEqual(holder["pid"], lock.session_process())     # the session these tests run in
        # The same session takes it again from a new process: recognised, and still the CK's lock.
        code, out = self.mpm_lock("take", "--owner", "session A")
        self.assertEqual(code, 0, out)
        self.assertIn("already yours", out)
        self.assertIn("session A has it for the Creation Kit", out)
        code, out = self.mpm_lock("release", "--owner", "session A")
        self.assertEqual((code, out.strip()), (0, "Released."))


if __name__ == "__main__":
    unittest.main()
