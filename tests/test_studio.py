import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, doctor, ingame, journal, lock, programs, snapshot, studio, testrun  # noqa: E402
from mpm.commands import quest_doctor as doctor_command  # noqa: E402
from mpm.commands import studio as studio_command  # noqa: E402
from helpers import fake_repo, run_mpm, serve, write  # noqa: E402

OURS = ("[12/05/2026 - 10:24:01AM] error: Cannot call Cast() on a None object, aborting function call\r\n"
        "stack:\r\n\t[Active effect 1].MPM_DuskDreamsEffect.OnEffectStart() - \"MPM_DuskDreamsEffect.psc\" Line 12\r\n")
NOISE = "[12/05/2026 - 10:22:51AM] error: Unable to bind script JaxonzConsolePlugIn to JaxonzEnhGrabUpdateQuest\r\n"


def mods_repo():
    """A fake moth-priest-mods: one mod 'book' (light plugin) and one of our scripts."""
    repo = fake_repo()
    write(os.path.join(repo, "book", "source", "scripts", "MPM_DuskDreamsEffect.psc"), "Scriptname MPM_DuskDreamsEffect\n")
    write(os.path.join(repo, "docs", "README.md"), "not a mod: no CHANGELOG.md\n")
    return repo


def a_run(folder, mod="book", code=0):
    """One finished run in the journal at `folder`."""
    args = types.SimpleNamespace(command="release", mod=mod, check=True)

    def run():
        print(f"{mod} 1.2.0")
        print("0 error(s), 0 warning(s).")
        return code
    with redirect_stdout(io.StringIO()):
        journal.recorded(folder, "release", args, run)


def make_studio(log_text=None, running=(), builds=None):
    folder = tempfile.mkdtemp(prefix="mpm-journal-")
    log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")
    if log_text is not None:
        write(log, log_text.encode("cp1252"))
    cfg = config.Config(journal=folder, mods_repo=mods_repo(), builds=builds or tempfile.mkdtemp(prefix="mpm-builds-"),
                        devbench="http://127.0.0.1:9")
    return studio.Studio(cfg, log_path=lambda: log, running=lambda exe: exe in running, ledger=a_ledger()), folder


class Clock:
    def __init__(self):
        self.t = time.mktime((2026, 12, 14, 14, 2, 0, 0, 0, -1))      # 14 Dec 2026, 14:02

    def __call__(self):
        return self.t


def a_ledger(**kw) -> lock.Ledger:
    """The game/CK/xEdit lock in a folder of its own (never the PC's real one), with pretended processes."""
    kw.setdefault("alive", lambda pid, started: True)
    kw.setdefault("running", lambda runs: False)
    return lock.Ledger(tempfile.mkdtemp(prefix="mpm-lock-"), **kw)


def spriggit_text(repo, mod="book", plugin="Test Book.esp"):
    """The mod's plugin as Spriggit text (only its folder: enough for the studio to offer the quest doctor)."""
    os.makedirs(os.path.join(repo, mod, "source", "spriggit", plugin), exist_ok=True)


def a_test_run(builds, mod="book", stamp="20261205-213000"):
    """One finished `mpm test` run with a screenshot, as testrun writes it."""
    r = testrun.Record(os.path.join(builds, mod, "tests", stamp), mod, ["opens"])
    r.start_test("opens", steps=1)
    r.step("screenshot 'the page'")
    picture = os.path.join(r.folder, "opens", "the page.png")
    write(picture, b"PNG picture")
    r.shot(picture)
    r.ok("screenshot 'the page'")
    r.passed()
    r.finish(1, 0, [])
    return r


class Mods(unittest.TestCase):
    def test_each_mod_with_its_version_checks_and_plugins(self):
        [mod] = studio.mods_state(mods_repo(), [])
        self.assertEqual(mod["name"], "book")
        self.assertEqual(mod["version"], "1.2.0")
        self.assertEqual(mod["errors"], 0)
        [p] = mod["plugins"]
        self.assertEqual(p["name"], "Test Book.esp")
        self.assertTrue(p["light"])
        self.assertEqual(p["new"], 1)
        self.assertEqual(p["light_max"], 2048)

    def test_a_plugin_that_cant_be_read_is_shown_not_fatal(self):
        repo = mods_repo()
        write(os.path.join(repo, "book", "mod", "Broken.esp"), b"not a plugin")
        [mod] = studio.mods_state(repo, [])
        broken = [p for p in mod["plugins"] if p["name"] == "Broken.esp"][0]
        self.assertIn("error", broken)

    def test_no_repo(self):
        self.assertEqual(studio.mods_state("", []), [])


class Live(unittest.TestCase):
    def test_journal_running_and_papyrus(self):
        s, folder = make_studio(NOISE + OURS)
        a_run(folder, "book", code=1)
        write(os.path.join(folder, "runs", "20261205-110000-xedit.txt"), "Module Selection answered\nChecking...\n")
        write(os.path.join(folder, "runs", "20261205-110000-xedit.running"),
              json.dumps({"id": "20261205-110000-xedit", "command": "xedit",
                          "args": {"script": "check_errors"}, "started_at": 1000.0}))
        live = s.live(now=1030.0)
        [entry] = live["journal"]
        self.assertEqual(entry["what"], "release book --check")
        self.assertEqual(entry["exit"], 1)
        [run] = live["running"]
        self.assertEqual(run["what"], "xedit check_errors")
        self.assertEqual(run["seconds"], 30)
        self.assertIn("Checking...", run["tail"])
        papyrus = live["papyrus"]
        self.assertEqual(papyrus["errors"], 1)
        self.assertEqual(len(papyrus["entries"]), 1)          # Jaxonz is left out
        self.assertIn("MPM_DuskDreamsEffect.psc", "\n".join(papyrus["entries"][0]["lines"]))

    def test_no_log_yet(self):
        s, _ = make_studio(None)
        self.assertIsNone(s.live()["papyrus"]["written"])

    def test_programs_running(self):
        s, _ = make_studio(None, running=("SkyrimSE.exe", "SSEEdit.exe"))
        pc = s.live()["pc"]
        self.assertTrue(pc["game"])
        self.assertTrue(pc["xedit"])
        self.assertFalse(pc["mo2"])
        self.assertFalse(pc["ck"])

    def test_the_newest_test_run_of_each_mod(self):
        builds = tempfile.mkdtemp(prefix="mpm-builds-")
        a_test_run(builds, "book", "20261205-100000")
        a_test_run(builds, "book", "20261205-120000")
        s, _ = make_studio(builds=builds)
        [run] = s.live()["tests"]
        self.assertEqual((run["mod"], run["run"], run["passed"]), ("book", "20261205-120000", 1))

    def test_what_the_quest_doctor_found_at_a_failed_test(self):
        builds = tempfile.mkdtemp(prefix="mpm-builds-")
        r = testrun.Record(os.path.join(builds, "book", "tests", "20261214-213000"), "book", ["the dusk scene"])
        r.start_test("the dusk scene", steps=1)
        r.step("MPM_MQ_Quest stage 35 done?")
        r.fail("MPM_MQ_Quest stage 35 isn't done after 120 s")
        report = os.path.join(r.folder, "the dusk scene", "quest doctor MPM_MQ_Quest.txt")
        r.doctor("MPM_MQ_Quest", report, ["Luna is sitting"],
                 ["Quest doctor, MPM_MQ_Quest: what's wrong, most likely first", "  1. Luna is sitting"])
        r.finish(0, 1, [])
        s, _ = make_studio(builds=builds)
        [test] = s.live()["tests"][0]["tests"]
        self.assertEqual(test["failure"], "MPM_MQ_Quest stage 35 isn't done after 120 s")
        [found] = test["doctor"]
        self.assertEqual(found["findings"], ["Luna is sitting"])
        self.assertEqual(found["report"], "the dusk scene/quest doctor MPM_MQ_Quest.txt")
        self.assertIn("  1. Luna is sitting", found["lines"])

    def test_a_runs_output_only_by_a_known_id(self):
        s, folder = make_studio()
        a_run(folder)
        run_id = journal.read(folder)[0]["id"]
        self.assertIn("0 error(s)", s.run_output(run_id))
        self.assertIsNone(s.run_output("../../mpm.local"))
        self.assertIsNone(s.run_output("nope"))


    def test_a_run_in_the_journal_isnt_running_any_more(self):
        # its mark couldn't be taken away
        s, folder = make_studio()
        a_run(folder)
        done = journal.read(folder)[0]["id"]
        for run_id in (done, "20261205-110000-xedit"):
            write(os.path.join(folder, "runs", run_id + ".running"),
                  json.dumps({"id": run_id, "command": "test", "args": {}, "started_at": 1000.0}))
        self.assertEqual([r["id"] for r in s.live(now=1030.0)["running"]], ["20261205-110000-xedit"])

    def test_the_journal_is_only_read_again_when_it_changed(self):
        s, folder = make_studio()
        a_run(folder)
        with mock.patch.object(journal, "read", side_effect=journal.read) as read:
            s.live()
            self.assertEqual(len(s.live()["journal"]), 1)
            self.assertEqual(read.call_count, 1)
            a_run(folder)
            self.assertEqual(len(s.live()["journal"]), 2)
            self.assertEqual(read.call_count, 2)

    def test_a_slow_answer_holds_up_nothing_else(self):
        s, _ = make_studio()
        slow = threading.Event()
        going = threading.Event()

        def make():
            going.set()
            slow.wait(10)
        t = threading.Thread(target=s._cached, args=("setup", 300, make))
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(slow.set)
        self.assertTrue(going.wait(5))
        done = threading.Event()
        threading.Thread(target=lambda: (s.live(), done.set()), daemon=True).start()
        self.assertTrue(done.wait(5))

    def test_open_programs_from_one_list(self):
        s, _ = make_studio()
        s.running = None
        with mock.patch.object(programs, "open_now", return_value=lambda exe: exe == "ModOrganizer.exe") as listed:
            pc = s.pc()
        listed.assert_called_once()
        self.assertEqual((pc["mo2"], pc["game"], pc["hung"]), (True, False, []))

    def test_no_list_of_programs_is_unknown_not_closed(self):
        s, _ = make_studio()
        s.running = None
        with mock.patch.object(programs, "open_now", side_effect=OSError("no list")):
            pc = s.pc()
        self.assertEqual([pc[k] for k in ("game", "mo2", "ck", "xedit")], [None] * 4)

    def test_an_old_papyrus_log(self):
        s, _ = make_studio(OURS)
        now = time.time()
        self.assertFalse(s.papyrus(now)["old"])
        self.assertTrue(s.papyrus(now + 25 * 3600)["old"])      # not from this session: its errors are history


class Unattended(unittest.TestCase):
    """What the windows show of a run nobody is watching."""

    def test_the_work_log(self):
        s, _ = make_studio()
        self.assertIsNone(s.live()["run"])              # none set
        s.work_log.path = os.path.join(tempfile.mkdtemp(), "work log.md")
        write(s.work_log.path, "## QUESTIONS\n- Which key?\n## Log\n- 23 Dec: START\n")
        run = s.live()["run"]
        self.assertEqual((run["state"], run["last"], run["questions"]), ("going", "23 Dec: START", ["Which key?"]))

    def test_a_tick_in_the_work_log_doesnt_make_a_dead_run_green(self):
        s, _ = make_studio()
        s.work_log.path = os.path.join(tempfile.mkdtemp(), "work log.md")
        write(s.work_log.path, "## QUESTIONS\n- Which key?\n## Log\n- 23 Dec: START\n")
        os.utime(s.work_log.path, (time.time() - 100 * 60,) * 2)
        self.assertEqual(s.live()["run"]["state"], "silent")
        write(s.work_log.path, "## QUESTIONS\n- [x] Which key?\n## Log\n- 23 Dec: START\n")
        self.assertEqual(s.live()["run"]["state"], "silent")

    def test_a_killed_test_run_isnt_running(self):
        s, folder = make_studio()
        builds = s.cfg.builds
        r = testrun.Record(os.path.join(builds, "book", "tests", "20261223-120000"), "book", ["opens", "closes"])
        r.start_test("opens", steps=1)
        [run] = s.live()["tests"]
        self.assertEqual((run["state"], [t["state"] for t in run["tests"]]), ("stopped", ["stopped", "waiting"]))
        mark = os.path.join(folder, "runs", "20261223-120000-test.running")
        write(mark, json.dumps({"id": "20261223-120000-test", "command": "test", "started_at": time.time()}))
        self.assertEqual(s.live()["tests"][0]["state"], "running")
        os.remove(mark)
        s.cfg.journal = ""                  # no journal: nothing says if it's still going
        self.assertEqual(s.live()["tests"][0]["state"], "running")

    def test_mo2s_drive_is_watched_too(self):
        with mock.patch.object(studio.xedit, "instance_dir", return_value=os.path.join("Q:" + os.sep, "MO2")), \
                mock.patch.object(studio.watch, "Watch") as made:
            make_studio()
        self.assertIn(os.path.join("Q:" + os.sep, "MO2", "mods"), made.call_args.args[0])

    def test_the_last_24_hours(self):
        now = time.mktime((2026, 12, 23, 14, 0, 0, 0, 0, -1))

        def entry(started, command, code, summary=""):
            return {"started": started, "command": command, "exit": code, "summary": summary}
        entries = [entry("2026-12-23 13:00:00", "test", 0), entry("2026-12-23 12:00:00", "test", 1),
                   entry("2026-12-23 11:00:00", "test", 2), entry("2026-12-23 08:12:00", "ck", "crash"),
                   entry("2026-12-22 15:00:00", "find", 1, "the details (send them with a bug report): x.txt"),
                   entry("2026-12-22 13:59:00", "test", 1), entry(None, "test", 1)]
        day = studio.last_day(entries, now)
        self.assertEqual(day["text"], "Last 24 h: 5 runs · mpm test 1 ok, 1 failed · 2 crashes (ck 08:12)")
        self.assertEqual(day["crashes"], 2)
        self.assertEqual(studio.last_day(entries[:1], now)["text"], "Last 24 h: 1 run · mpm test 1 ok, 0 failed")
        self.assertEqual(studio.last_day([], now)["text"], "Last 24 h: no runs")

    def test_what_could_stop_it(self):
        s, _ = make_studio(running=("SkyrimSE.exe",))
        s.hung = lambda exe: exe == "SkyrimSE.exe"
        s.watch.usage = lambda drive: types.SimpleNamespace(free=1024 ** 4)
        self.assertEqual(s.live()["alerts"], [])
        s.watch._since[("hung", "game")] = time.time() - 300
        s._cache.clear()
        self.assertEqual([a["text"] for a in s.live()["alerts"]], ["The game hasn't answered for 5 min"])

    def test_the_lock_says_what_it_is_for(self):
        s, _ = make_studio()
        s.ledger.take("hall session", "ck")
        self.assertEqual(s.live()["lock"]["runs"], "ck")


class Lock(unittest.TestCase):
    """Who has the game/CK/xEdit lock (mpm/lock.py): the page and the moth window only ask."""

    def setUp(self):
        self.clock = Clock()
        self.ledger = a_ledger(now=self.clock)

    def test_free(self):
        state = studio.lock_state(self.ledger, self.clock())
        self.assertEqual((state["state"], state["text"]), ("free", "free"))

    def test_who_has_it_what_for_and_since_when(self):
        self.ledger.take("dusk-wing session", "ck")
        self.clock.t += 5 * 60
        state = studio.lock_state(self.ledger, self.clock())
        self.assertEqual(state["state"], "held")
        self.assertEqual((state["owner"], state["for"], state["since"]), ("dusk-wing session", "Creation Kit", "14:02"))
        self.assertEqual(state["text"], "dusk-wing session, for the Creation Kit since 14:02")
        self.assertIn("active 5 min ago", state["detail"])

    def test_since_another_day_says_the_day(self):
        self.ledger.take("dusk-wing session", "game")
        self.clock.t += 24 * 3600
        self.assertEqual(studio.lock_state(self.ledger, self.clock())["since"], "14 Dec 14:02")

    def test_a_stale_lock_says_so_and_how_to_release_it(self):
        gone = a_ledger(now=self.clock, alive=lambda pid, started: False)
        gone.take("forgotten session", "game", pid=4242)
        self.clock.t += 31 * 60
        state = studio.lock_state(gone, self.clock())
        self.assertEqual(state["state"], "stale")
        self.assertIn("stale", state["text"])
        self.assertIn("lock release-stale", state["detail"])

    def test_who_waits(self):
        self.ledger.take("dusk-wing session", "game")
        with open(self.ledger.path, encoding="utf-8") as f:
            data = json.load(f)
        data["queue"] = [{"owner": "quest session", "runs": "ck", "pid": os.getpid(), "since": self.clock()}]
        with open(self.ledger.path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        state = studio.lock_state(self.ledger, self.clock())
        self.assertTrue(state["text"].endswith("· 1 waiting"), state["text"])
        self.assertIn("quest session", state["detail"])

    def test_a_lock_file_that_cant_be_read_isnt_shown_as_free(self):
        write(self.ledger.path, "not json")
        state = studio.lock_state(self.ledger, self.clock())
        self.assertEqual(state["state"], "unknown")
        self.assertIn("lock.json", state["detail"])

    def test_it_only_asks(self):
        def files():
            """Every file in the lock's folder, with what is in it."""
            found = {}
            for name in sorted(os.listdir(self.ledger.folder)):
                with open(os.path.join(self.ledger.folder, name), "rb") as f:
                    found[name] = f.read()
            return found
        self.ledger.take("dusk-wing session", "game")
        before = files()
        self.assertEqual(studio.lock_state(self.ledger, self.clock())["state"], "held")
        self.assertEqual(files(), before)           # still held, and nothing new in lock-log.jsonl

    def test_its_in_what_the_windows_ask_for(self):
        s, _ = make_studio()
        s.ledger.take("dusk-wing session", "xedit")
        held = s.live()["lock"]
        self.assertEqual((held["state"], held["owner"], held["for"]), ("held", "dusk-wing session", "xEdit"))


class Snapshots(unittest.TestCase):
    """The snapshots `mpm snapshot take` kept: listed, newest first. Taking one stays a command."""

    def a_snapshot(self, cfg, name, at):
        path = os.path.join(cfg.builds, "snapshots", name + ".json")
        snapshot.save({"schema": snapshot.SCHEMA, "taken": "2026-12-14 14:02:00", "quests": {}, "items": {}, "effects": {}}, path)
        os.utime(path, (at, at))

    def test_none_yet(self):
        s, _ = make_studio()
        self.assertEqual(s.live()["snapshots"], [])

    def test_listed_newest_first(self):
        s, _ = make_studio()
        at = Clock().t
        self.a_snapshot(s.cfg, "before", at)
        self.a_snapshot(s.cfg, "after", at + 28 * 60)
        write(os.path.join(s.cfg.builds, "snapshots", "after.json.part"), "half a snapshot")
        self.assertEqual(s.live()["snapshots"], [{"name": "after", "taken": "2026-12-14 14:30"},
                                                 {"name": "before", "taken": "2026-12-14 14:02"}])
        code, text = run_mpm(["snapshot", "diff", "before", "after"], s.cfg)       # the folder mpm snapshot uses
        self.assertEqual(code, 0, text)


class Layouts(unittest.TestCase):
    """The last `mpm layout compare` of each layout, the same lines `mpm ready` and the corner window show."""

    def test_none_yet(self):
        s, _ = make_studio()
        self.assertEqual(s.live()["layouts"], [])

    def test_the_last_compare(self):
        s, _ = make_studio()
        write(os.path.join(s.cfg.builds, "layout", "ruin.compare.json"),
              b'{"layout": "ruin", "when": "2026-12-21 22:00", "in_place": 3, "missing": 1, "moved": 0, "extra": 0}')
        [shown] = s.live()["layouts"]
        self.assertEqual(shown["level"], "warn")
        self.assertIn("Layout ruin: 3 in place, 1 missing", shown["text"])


def a_report(args, cfg):
    """Stands in for mpm quest-doctor: prints a report like its own."""
    print(f"MPM_Q_Quest of {os.path.basename(args.mod)}" + (f", asked for {args.quest}" if args.quest else ""))
    print("What's wrong, most likely first")
    return 1


class QuestDoctor(unittest.TestCase):
    """mpm quest-doctor from the page: its report as text, for a mod of the repo that has Spriggit text."""

    def setUp(self):
        self.studio, self.journal = make_studio()
        spriggit_text(self.studio.cfg.mods_repo)

    def test_the_mods_it_can_be_asked_about(self):
        repo = self.studio.cfg.mods_repo
        write(os.path.join(repo, "lamp", "mod", "Lamp.esp"), b"TES4")          # no Spriggit text: not offered
        self.assertEqual(self.studio.live()["doctor_mods"], ["book"])

    def test_the_report_as_text(self):
        screen = sys.stdout
        with mock.patch.object(doctor_command, "run", side_effect=a_report) as ran:
            text = self.studio.quest_doctor("book")
        self.assertEqual(text.splitlines(), ["MPM_Q_Quest of book", "What's wrong, most likely first"])
        self.assertIs(sys.stdout, screen)                                    # printing goes to the screen again
        args, cfg = ran.call_args.args
        self.assertEqual(args.mod, os.path.join(self.studio.cfg.mods_repo, "book"))    # never a folder elsewhere
        self.assertIs(cfg, self.studio.cfg)

    def test_a_quest_by_its_editor_id(self):
        with mock.patch.object(doctor_command, "run", side_effect=a_report):
            self.assertIn("asked for MPM_Q_Other", self.studio.quest_doctor("book", "MPM_Q_Other"))

    def test_only_a_mod_of_the_repo(self):
        repo = self.studio.cfg.mods_repo
        with mock.patch.object(doctor_command, "run", side_effect=a_report) as ran:
            for mod in ("", "nope", "../book", os.path.join(repo, "book"), "docs"):
                self.assertIsNone(self.studio.quest_doctor(mod), mod)
        ran.assert_not_called()

    def test_waits_for_a_test_run_in_the_game(self):
        write(os.path.join(self.journal, "runs", "20261214-140000-test.running"),
              json.dumps({"id": "20261214-140000-test", "command": "test", "args": {"mod": "book"},
                          "started_at": time.time()}))
        with mock.patch.object(doctor_command, "run", side_effect=a_report) as ran:
            text = self.studio.quest_doctor("book")
        self.assertTrue(text.startswith("Refused: test book is running"), text)
        ran.assert_not_called()

    def test_isnt_written_in_the_journal(self):
        with mock.patch.object(doctor_command, "run", side_effect=a_report):
            self.studio.quest_doctor("book")
        self.assertEqual(journal.read(self.journal), [])
        self.assertEqual(journal.running(self.journal), [])


class Page(unittest.TestCase):
    def test_it_has_the_lock_the_quest_doctor_and_the_snapshots(self):
        with open(studio.PAGE, encoding="utf-8") as f:
            page = f.read()
        for part in ('id="lock"', 'id="tools-box"', 'id="doctor"', 'id="doctor-out"', 'id="snapshots"',
                     "/api/quest-doctor?mod=", "d.lock", "d.doctor_mods", "d.snapshots",
                     'id="layouts"', "d.layouts", 'id="run-box"', "d.run", "d.day", "d.alerts", 'id="silent"'):
            self.assertIn(part, page)

    def test_an_empty_dialogue_part_goes_again_after_an_update_that_failed(self):
        with open(studio.PAGE, encoding="utf-8") as f:
            page = f.read()
        self.assertLess(page.index('"dialogue-box").hidden ='), page.index("now === shownDialogue"))

    def test_the_tests_panel_shows_what_the_quest_doctor_found_at_a_failed_test(self):
        with open(studio.PAGE, encoding="utf-8") as f:
            page = f.read()
        self.assertIn("t.doctor || []", page)       # a run from before this had none: still shown
        self.assertIn("d.lines.join", page)
        self.assertLess(page.index("t.failure"), page.index("t.doctor"))    # under the failure, not instead of it


REPO = os.environ.get("MPM_MODS_REPO", "")


@unittest.skipUnless(REPO and os.path.isdir(os.path.join(REPO, "main-quest", "source", "spriggit")),
                     "MPM_MODS_REPO isn't set to a clone of moth-priest-mods")
class RealMainQuest(unittest.TestCase):
    def test_the_doctors_report_without_the_game(self):
        s = studio.Studio(config.Config(mods_repo=REPO, journal="", devbench="http://127.0.0.1:9"), ledger=a_ledger())
        self.assertIn("main-quest", s.doctor_mods())
        game = mock.Mock()
        game.health.side_effect = ingame.Refused("the game isn't running with DevBench")
        with mock.patch.object(ingame, "DevBench", return_value=game):
            text = s.quest_doctor("main-quest")
        self.assertIn("The Last Dusk", text)
        self.assertIn("isn't running", text)
        game.tool.assert_not_called()


class Setup(unittest.TestCase):
    """The page's Setup part: what mpm doctor finds, and which commands can run."""

    def test_what_doctor_finds(self):
        st, _ = make_studio()
        found = [doctor.Finding("Tools", "Spriggit", "missing", "not set", "download it", ("spriggit",)),
                 doctor.Finding("The kit", "git", "ok", "X:/Git/git.exe", needed_by=("release",))]
        with mock.patch.object(doctor, "findings", return_value=found) as looked:
            setup = st.setup()
            st.setup()                                     # kept a while: doctor runs programs
        self.assertEqual(looked.call_count, 1)
        self.assertEqual(setup["missing"], 1)
        self.assertEqual(setup["findings"][0]["name"], "Spriggit")
        self.assertEqual(setup["findings"][0]["fix"], "download it")
        self.assertEqual(setup["not_yet"], {"spriggit": ["Spriggit"]})
        self.assertIn("release", setup["works"])


class Server(unittest.TestCase):
    def setUp(self):
        self.studio, self.folder = make_studio(OURS)
        a_run(self.folder)
        self.server = studio.make_server(self.studio, 0)
        serve(self.server)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8")

    def status_of(self, path, method="GET", headers=None):
        asked = urllib.request.Request(self.base + path, method=method, data=b"" if method == "POST" else None,
                                       headers=headers or {})
        try:
            with urllib.request.urlopen(asked, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as e:
            e.close()
            return e.code

    def test_only_on_this_pc(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_a_website_cant_read_it_through_a_name_of_its_own(self):
        port = self.server.server_address[1]
        for host, status in ((f"127.0.0.1:{port}", 200), (f"localhost:{port}", 200), (f"evil.example:{port}", 403),
                             ("evil.example", 403), ("127.0.0.1:1", 403)):
            self.assertEqual(self.status_of("/api/live", headers={"Host": host}), status, host)

    def test_on_port_80_a_browser_leaves_the_port_out(self):
        self.assertEqual(studio.own_names(8471), {"127.0.0.1:8471", "localhost:8471"})
        self.assertEqual(studio.own_names(80), {"127.0.0.1:80", "localhost:80", "127.0.0.1", "localhost"})

    def test_a_website_cant_ask_the_quest_doctor(self):
        spriggit_text(self.studio.cfg.mods_repo)
        with mock.patch.object(doctor_command, "run", side_effect=a_report) as asked:
            for site, status in (("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)):
                self.assertEqual(self.status_of("/api/quest-doctor?mod=book", headers={"Sec-Fetch-Site": site}), status, site)
        self.assertEqual(asked.call_count, 2)

    def test_the_page(self):
        status, kind, text = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", kind)
        self.assertIn("mpm studio", text)

    def test_setup_as_json(self):
        found = [doctor.Finding("The kit", "git", "ok", "X:/Git/git.exe")]
        with mock.patch.object(doctor, "findings", return_value=found):
            _, kind, text = self.get("/api/setup")
        self.assertIn("application/json", kind)
        self.assertEqual(json.loads(text)["missing"], 0)

    def test_live_and_mods_as_json(self):
        _, kind, text = self.get("/api/live")
        self.assertIn("application/json", kind)
        self.assertEqual(len(json.loads(text)["journal"]), 1)
        _, _, text = self.get("/api/mods")
        self.assertEqual(json.loads(text)["mods"][0]["name"], "book")

    def test_dialogue_as_json(self):
        repo = self.studio.cfg.mods_repo
        write(os.path.join(repo, "book", "dialogue", "q.md"),
              "# Quest: MPM_Q\n\n| Speaker | Editor ID | Voice type |\n|---|---|---|\n| Luna | MPM_Luna | FemaleYoungEager |\n\n"
              "## MPM_Q_Hello\n> Player: Hello?\n\nLuna: Hello.\n")
        _, kind, text = self.get("/api/dialogue")
        self.assertIn("application/json", kind)
        [mod] = json.loads(text)["dialogue"]
        self.assertEqual(mod["mod"], "book")
        self.assertEqual(mod["topics"][0]["editor_id"], "MPM_Q_Hello")

    def test_a_runs_output(self):
        run_id = journal.read(self.folder)[0]["id"]
        _, kind, text = self.get(f"/api/run?id={run_id}")
        self.assertIn("text/plain", kind)
        self.assertIn("0 error(s)", text)
        self.assertEqual(self.status_of("/api/run?id=nope"), 404)

    def test_a_test_runs_picture(self):
        run = a_test_run(self.studio.cfg.builds)
        with urllib.request.urlopen(f"{self.base}/api/shot?mod=book&run={run.run}&name=opens/the%20page.png", timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers.get("Content-Type"), "image/png")
            self.assertEqual(r.read(), b"PNG picture")
        self.assertEqual(self.status_of(f"/api/shot?mod=book&run={run.run}&name=results.json"), 404)
        self.assertEqual(self.status_of("/api/shot?mod=..&run=..&name=mpm.local.json"), 404)

    def test_the_quest_doctors_report(self):
        spriggit_text(self.studio.cfg.mods_repo)
        with mock.patch.object(doctor_command, "run", side_effect=a_report):
            _, kind, text = self.get("/api/quest-doctor?mod=book&quest=MPM_Q_Other")
            self.assertEqual(self.status_of("/api/quest-doctor?mod=nope"), 404)
            self.assertEqual(self.status_of("/api/quest-doctor?mod=book", method="POST"), 405)
        self.assertIn("text/plain", kind)
        self.assertIn("MPM_Q_Quest of book, asked for MPM_Q_Other", text)

    def test_unknown_paths_and_changes_are_refused(self):
        self.assertEqual(self.status_of("/mpm.local.json"), 404)
        self.assertEqual(self.status_of("/api/live", method="POST"), 405)


class Command(unittest.TestCase):
    def run_cli(self, *argv):
        cfg = config.Config(journal=tempfile.mkdtemp(prefix="mpm-journal-"))
        browser = mock.Mock()
        code, text = run_mpm(["studio", *argv], cfg,
                             mock.patch.object(studio_command.webbrowser, "open", browser),
                             mock.patch.object(studio_command, "serve", side_effect=KeyboardInterrupt))
        return code, text, browser

    def test_starts_opens_the_browser_and_stops_with_ctrl_c(self):
        code, text, browser = self.run_cli("--port", "0")
        self.assertEqual(code, 0)
        self.assertIn("http://127.0.0.1:", text)
        browser.assert_called_once()

    def test_no_browser(self):
        code, text, browser = self.run_cli("--port", "0", "--no-browser")
        browser.assert_not_called()

    def test_a_port_in_use_is_refused(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            code, text, _ = self.run_cli("--port", str(taken.getsockname()[1]), "--no-browser")
        self.assertEqual(code, 2)
        self.assertIn("in use", text)

    def test_isnt_written_in_the_journal(self):
        self.assertFalse(studio_command.RECORDED)


if __name__ == "__main__":
    unittest.main()
