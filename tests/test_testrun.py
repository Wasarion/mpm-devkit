import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import testrun  # noqa: E402
from helpers import write  # noqa: E402


def a_record(builds, mod="moth", stamp="20261205-213000", names=("moths at night", "read the book")):
    return testrun.Record(os.path.join(builds, mod, "tests", stamp), mod, list(names))


def saved(record):
    with open(record.path, encoding="utf-8") as f:
        return json.load(f)


class Record(unittest.TestCase):
    def setUp(self):
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")

    def test_written_from_the_start(self):
        r = a_record(self.builds)
        d = saved(r)
        self.assertEqual(d["mod"], "moth")
        self.assertEqual(d["run"], "20261205-213000")
        self.assertEqual(d["state"], "running")
        self.assertEqual([t["name"] for t in d["tests"]], ["moths at night", "read the book"])
        self.assertEqual({t["state"] for t in d["tests"]}, {"waiting"})

    def test_a_reader_holding_the_file_doesnt_stop_the_run(self):
        # G7: the studio or the corner window had results.json open, and Windows refused the swap
        # ("access denied" on results.json.part). The run must wait a little and try again.
        r = a_record(self.builds)
        real_replace, calls = os.replace, []

        def busy_twice(src, dst):
            calls.append(src)
            if len(calls) <= 2:
                raise PermissionError(5, "Access is denied", dst)
            real_replace(src, dst)

        with mock.patch.object(testrun.os, "replace", busy_twice), mock.patch.object(testrun.time, "sleep"):
            r.start_test("moths at night", 2)
        self.assertEqual(len(calls), 3)
        self.assertEqual(saved(r)["tests"][0]["state"], "running")

    def test_a_file_held_for_long_is_left_for_the_next_write(self):
        # results.json is only for showing the run: if it stays locked, the run goes on without it.
        r = a_record(self.builds)
        calls = []

        def always_busy(src, dst):
            calls.append(src)
            raise PermissionError(5, "Access is denied", dst)

        with mock.patch.object(testrun.os, "replace", always_busy), \
                mock.patch.object(testrun.time, "sleep") as slept, \
                mock.patch.object(testrun.sys, "stderr", io.StringIO()) as err:
            r.start_test("moths at night", 2)       # no error
        self.assertEqual(len(calls), len(testrun.RETRY_WAITS) + 1)     # one try, then one after each wait
        self.assertEqual([c.args[0] for c in slept.call_args_list], list(testrun.RETRY_WAITS))
        self.assertIn("results.json is held by another program", err.getvalue())
        r.step("looked at the moths")                # the next write works again and has everything
        self.assertEqual(saved(r)["tests"][0]["state"], "running")

    def test_the_last_write_tries_longer(self):
        # finish() and stop() have no next write to catch up, so they wait longer before giving up.
        for end in (lambda r: r.finish(1, 0, []), lambda r: r.stop()):
            r = a_record(self.builds)
            with mock.patch.object(testrun.os, "replace", side_effect=PermissionError(5, "Access is denied")), \
                    mock.patch.object(testrun.time, "sleep") as slept, \
                    mock.patch.object(testrun.sys, "stderr", io.StringIO()):
                end(r)
            self.assertEqual([c.args[0] for c in slept.call_args_list], list(testrun.LAST_WAITS))

    def test_each_step_as_it_goes(self):
        r = a_record(self.builds)
        r.start_test("moths at night", steps=2)
        r.step("wait {\"hours\": 3}")
        d = saved(r)
        test = d["tests"][0]
        self.assertEqual(test["state"], "running")
        self.assertEqual(test["steps_planned"], 2)
        self.assertEqual(test["steps"], [{"text": "wait {\"hours\": 3}", "state": "running"}])
        r.ok("wait {\"hours\": 3}  ok")
        r.step("inspect refs")
        r.fail("count = 0, wanted >= 1")
        test = saved(r)["tests"][0]
        self.assertEqual(test["state"], "failed")
        self.assertEqual([s["state"] for s in test["steps"]], ["ok", "failed"])
        self.assertEqual(test["steps"][0]["text"], "wait {\"hours\": 3}  ok")
        self.assertEqual(test["failure"], "count = 0, wanted >= 1")

    def test_a_pass_screenshots_and_the_end(self):
        r = a_record(self.builds)
        r.start_test("read the book", steps=1)
        r.step("screenshot 'the page'")
        r.shot(os.path.join(r.folder, "read the book", "the page.png"))
        r.ok("screenshot 'the page'")
        r.passed()
        r.finish(passed=1, failed=1, papyrus_errors=[["error: Cannot call Foo()"]])
        d = saved(r)
        test = d["tests"][1]
        self.assertEqual(test["state"], "passed")
        self.assertEqual(test["screenshots"], ["read the book/the page.png"])
        self.assertEqual(d["state"], "done")
        self.assertEqual((d["passed"], d["failed"]), (1, 1))
        self.assertEqual(d["papyrus_errors"], [["error: Cannot call Foo()"]])
        self.assertTrue(d["finished"])

    def test_stopped_before_the_end(self):
        r = a_record(self.builds)
        r.start_test("moths at night", steps=1)
        r.stop()
        d = saved(r)
        self.assertEqual(d["state"], "stopped")
        self.assertEqual(d["tests"][0]["state"], "stopped")
        self.assertEqual(d["tests"][1]["state"], "waiting")

    def test_a_failure_before_any_step(self):
        r = a_record(self.builds)
        r.start_test("moths at night", steps=1)
        r.fail("the game has no 0x804")
        test = saved(r)["tests"][0]
        self.assertEqual(test["state"], "failed")
        self.assertEqual(test["failure"], "the game has no 0x804")


class TheQuestDoctorAtAFailure(unittest.TestCase):
    def setUp(self):
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")

    def test_what_it_found_is_kept_with_the_failed_test(self):
        r = a_record(self.builds)
        r.start_test("moths at night", steps=1)
        r.step("stage 35 done?")
        r.fail("stage 35 isn't done")
        report = os.path.join(r.folder, "moths at night", "quest doctor MPM_MQ_Quest.txt")
        lines = ["Quest doctor, MPM_MQ_Quest: what's wrong, most likely first", "  1. Luna is sitting",
                 f"  The whole report: {report}"]
        r.doctor("MPM_MQ_Quest", report, ["Luna is sitting"], lines)
        test = saved(r)["tests"][0]
        self.assertEqual((test["state"], test["failure"]), ("failed", "stage 35 isn't done"))
        self.assertEqual(test["doctor"], [{"quest": "MPM_MQ_Quest", "report": "moths at night/quest doctor MPM_MQ_Quest.txt",
                                           "findings": ["Luna is sitting"], "lines": lines}])

    def test_a_line_without_a_report(self):
        r = a_record(self.builds)
        r.start_test("moths at night", steps=1)
        r.fail("stage 35 isn't done")
        r.doctor("", "", [], ["The quest doctor couldn't run: boom"])
        self.assertEqual(saved(r)["tests"][0]["doctor"],
                         [{"quest": "", "report": "", "findings": [], "lines": ["The quest doctor couldn't run: boom"]}])

    def test_a_test_it_wasnt_asked_about_has_none(self):
        r = a_record(self.builds)
        r.start_test("moths at night", steps=1)
        r.passed()
        self.assertNotIn("doctor", saved(r)["tests"][0])


class Reading(unittest.TestCase):
    def setUp(self):
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")

    def test_the_newest_run_of_each_mod_newest_first(self):
        a_record(self.builds, "moth", "20261205-100000").finish(1, 0, [])
        a_record(self.builds, "moth", "20261205-120000").finish(0, 2, [])
        a_record(self.builds, "book", "20261205-110000").finish(2, 0, [])
        write(os.path.join(self.builds, "moth", "tests", "20261205-130000", "notes.txt"), "no results here")
        write(os.path.join(self.builds, "book", "tests", "20261205-140000", testrun.RESULTS), "{broken")
        runs = testrun.latest(self.builds)
        self.assertEqual([(r["mod"], r["run"]) for r in runs], [("moth", "20261205-120000"), ("book", "20261205-110000")])

    def test_no_builds_folder(self):
        self.assertEqual(testrun.latest(os.path.join(self.builds, "nope")), [])

    def test_a_picture_only_when_the_run_lists_it(self):
        r = a_record(self.builds)
        r.start_test("read the book", steps=1)
        picture = os.path.join(r.folder, "read the book", "the page.png")
        write(picture, b"\x89PNG")
        r.shot(picture)
        r.finish(1, 0, [])
        write(os.path.join(r.folder, "other.png"), b"\x89PNG")
        self.assertEqual(testrun.picture(self.builds, "moth", r.run, "read the book/the page.png"), picture)
        self.assertIsNone(testrun.picture(self.builds, "moth", r.run, "other.png"))
        self.assertIsNone(testrun.picture(self.builds, "moth", "..", "read the book/the page.png"))
        self.assertIsNone(testrun.picture(self.builds, "..", r.run, "read the book/the page.png"))
        self.assertIsNone(testrun.picture(self.builds, "moth", "20991231-000000", "x.png"))

    def test_progress_line(self):
        r = a_record(self.builds)
        r.start_test("moths at night", steps=1)
        r.step("wait")
        r.ok("wait  ok")
        r.passed()
        r.start_test("read the book", steps=3)
        r.step("talk to {jonna}")
        d = saved(r)
        self.assertEqual(testrun.progress(d), "Test 2/2 'read the book' · step 1/3: talk to {jonna}")
        r.finish(2, 0, [])
        self.assertEqual(testrun.progress(saved(r)), "")


if __name__ == "__main__":
    unittest.main()
