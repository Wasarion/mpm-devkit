import io
import json
import os
import sys
import tempfile
import time
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import cli, config, journal  # noqa: E402
from mpm.commands import journal as journal_command  # noqa: E402
from helpers import write  # noqa: E402


def fake_command(code=0, crash=False):
    """A stand-in command: prints two lines, then returns `code` (or crashes)."""
    def add_arguments(p):
        p.add_argument("mod")

    def run(args, cfg):
        print(f"Checking {args.mod}")
        if crash:
            raise RuntimeError("something broke")
        print(f"{args.mod}: 2 warnings")
        return code
    return types.SimpleNamespace(NAME="check", HELP="a fake check", add_arguments=add_arguments, run=run)


def run_cli(folder, argv, command=None):
    """cli.main with only our fake command (plus the real journal command) and the journal in `folder`."""
    cfg = config.Config(journal=folder)
    commands = {"check": command or fake_command(), "journal": journal_command}
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(config, "load", return_value=cfg), \
            mock.patch.object(cli, "load_commands", return_value=commands), \
            redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def read_output(folder, entry):
    with open(os.path.join(folder, entry["output"]), encoding="utf-8") as f:
        return f.read()


def entries(folder):
    with open(os.path.join(folder, "journal.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


class Recording(unittest.TestCase):
    def test_a_run_writes_one_entry_and_its_output(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        code, out, _ = run_cli(folder, ["check", "duskwing-moth"], fake_command(code=1))
        self.assertEqual(code, 1)                                   # the command's own exit code
        self.assertIn("duskwing-moth: 2 warnings", out)              # still printed as before
        [entry] = entries(folder)
        self.assertEqual(entry["command"], "check")
        self.assertEqual(entry["args"], {"mod": "duskwing-moth"})
        self.assertEqual(entry["exit"], 1)
        self.assertEqual(entry["summary"], "duskwing-moth: 2 warnings")   # the last line printed
        self.assertGreaterEqual(entry["seconds"], 0)
        with open(os.path.join(folder, entry["output"]), encoding="utf-8") as f:
            self.assertEqual(f.read(), "Checking duskwing-moth\nduskwing-moth: 2 warnings\n")

    def test_while_it_runs_its_output_and_a_running_mark_are_already_there(self):
        # So mpm studio can show a long run (xEdit, voice) as it goes.
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        seen = {}

        def look(args, cfg):
            print("half way")
            runs = os.path.join(folder, "runs")
            marks = [n for n in os.listdir(runs) if n.endswith(".running")]
            seen["marks"] = marks
            with open(os.path.join(runs, marks[0][:-len(".running")] + ".txt"), encoding="utf-8") as f:
                seen["output"] = f.read()
            with open(os.path.join(runs, marks[0]), encoding="utf-8") as f:
                seen["mark"] = json.load(f)
            return 0
        command = types.SimpleNamespace(NAME="check", HELP="", add_arguments=lambda p: p.add_argument("mod"), run=look)
        run_cli(folder, ["check", "a"], command)
        self.assertEqual(len(seen["marks"]), 1)
        self.assertEqual(seen["output"], "half way\n")
        self.assertEqual(seen["mark"]["command"], "check")
        self.assertEqual(seen["mark"]["args"], {"mod": "a"})
        self.assertEqual([n for n in os.listdir(os.path.join(folder, "runs")) if n.endswith(".running")], [])
        self.assertEqual(journal.running(folder), [])

    def test_running_lists_marks_and_skips_old_ones(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        write(os.path.join(folder, "runs", "new.running"),
              json.dumps({"id": "new", "command": "xedit", "args": {}, "started_at": 1000.0}))
        write(os.path.join(folder, "runs", "old.running"),
              json.dumps({"id": "old", "command": "voice", "args": {}, "started_at": 1000.0 - 13 * 3600}))
        write(os.path.join(folder, "runs", "broken.running"), "{not json")
        self.assertEqual([r["id"] for r in journal.running(folder, now=1060.0)], ["new"])

    def test_a_run_that_was_killed_isnt_running(self):
        # its process is gone, so it never took its mark away
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        for name, pid in (("killed", 111), ("going", 222)):
            write(os.path.join(folder, "runs", name + ".running"),
                  json.dumps({"id": name, "command": "ck", "args": {}, "started_at": 1000.0,
                              "pid": pid, "pid_started": "5"}))
        def alive(pid, started):
            return (pid, started) == (222, "5")
        self.assertEqual([r["id"] for r in journal.running(folder, now=1060.0, alive=alive)], ["going"])
        # a run whose process still goes is shown however long it takes
        self.assertEqual([r["id"] for r in journal.running(folder, now=1000.0 + 20 * 3600, alive=alive)], ["going"])

    def test_the_mark_says_which_process_runs_it(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        seen = []

        def look(args, cfg):
            seen.extend(journal.running(folder))        # with the real check: this process, which runs
            return 0
        run_cli(folder, ["check", "a"], types.SimpleNamespace(
            NAME="check", HELP="", add_arguments=lambda p: p.add_argument("mod"), run=look))
        self.assertEqual([m["pid"] for m in seen], [os.getpid()])
        self.assertNotIn("pid", entries(folder)[0])

    def test_marks_that_make_no_sense_are_skipped(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        for name, text in (("a", "[]"), ("b", "7"), ("c", '{"started_at": "soon", "id": "c"}'), ("d", b"\xc3\n"),
                           ("e", '{"started_at": 1000.0}')):
            write(os.path.join(folder, "runs", name + ".running"), text)
        self.assertEqual(journal.running(folder, now=1060.0), [])

    def test_a_mark_someone_is_reading_is_taken_away_a_moment_later(self):
        # On Windows a file that is open can't be removed, and the Moth window reads the marks.
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        real, tries = os.remove, []

        def remove(path, *args, **kwargs):
            tries.append(path)
            if len(tries) < 3:
                raise PermissionError(13, "in use", path)
            real(path, *args, **kwargs)
        with mock.patch.object(journal.os, "remove", side_effect=remove), mock.patch.object(journal, "MARK_WAITS", (0, 0, 0)):
            _, _, err = run_cli(folder, ["check", "a"])
        self.assertEqual(len(tries), 3)
        self.assertEqual(err, "")
        self.assertEqual(os.listdir(os.path.join(folder, "runs")), [entries(folder)[0]["id"] + ".txt"])

    def test_two_runs_in_the_same_second_get_their_own_ids(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        run_cli(folder, ["check", "a"])
        run_cli(folder, ["check", "b"])
        first, second = entries(folder)
        self.assertNotEqual(first["id"], second["id"])
        self.assertNotEqual(first["output"], second["output"])

    def test_a_crash_is_recorded_as_one_line(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        code, out, _ = run_cli(folder, ["check", "lamp-book"], fake_command(crash=True))
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", out)
        [entry] = entries(folder)
        self.assertEqual(entry["exit"], 1)
        self.assertIn("RuntimeError: something broke", entry["summary"] + read_output(folder, entry))

    def test_a_run_whose_output_is_gone(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        run_cli(folder, ["check", "a"])
        [entry] = entries(folder)
        os.remove(os.path.join(folder, entry["output"]))
        code, out, _ = run_cli(folder, ["journal", "--run", entry["id"]])
        self.assertEqual(code, 1)
        self.assertIn("isn't there any more", out)

    def test_no_journal_when_it_is_off(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        code, out, _ = run_cli("", ["check", "a"])
        self.assertEqual(code, 0)
        self.assertEqual(os.listdir(folder), [])

    def test_a_journal_that_cant_be_written_never_stops_the_command(self):
        blocked = os.path.join(tempfile.mkdtemp(prefix="mpm-journal-"), "a file, not a folder")
        write(blocked, "x")
        code, out, err = run_cli(blocked, ["check", "a"], fake_command(code=0))
        self.assertEqual(code, 0)
        self.assertIn("a: 2 warnings", out)
        self.assertIn("journal", err.lower())


class WhatRan(unittest.TestCase):
    def test_folders_by_their_name_and_switches_that_were_on(self):
        entry = {"command": "release", "args": {"mod": "H:/Repos/moth-priest-mods/lamp-book", "check": True,
                                                "force": False, "out": None, "timeout": 600}}
        self.assertEqual(journal.what_ran(entry), "release lamp-book --check")
        entry = {"command": "xedit", "args": {"script": "check_errors", "plugin": "Moth Priest - Lamp.esp"}}
        self.assertEqual(journal.what_ran(entry), "xedit check_errors Moth Priest - Lamp.esp")
        self.assertEqual(journal.what_ran({"command": "voice", "args": {"recordings": "C:\\Rec\\dusk\\"}}), "voice dusk")


class Reading(unittest.TestCase):
    def test_newest_first_and_a_limit(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        for mod in ("a", "b", "c"):
            run_cli(folder, ["check", mod])
        self.assertEqual([e["args"]["mod"] for e in journal.read(folder)], ["c", "b", "a"])
        self.assertEqual([e["args"]["mod"] for e in journal.read(folder, limit=2)], ["c", "b"])

    def test_a_broken_line_is_skipped(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        run_cli(folder, ["check", "a"])
        with open(os.path.join(folder, "journal.jsonl"), "a", encoding="utf-8") as f:
            f.write("{not json\n")
        self.assertEqual(len(journal.read(folder)), 1)

    def test_a_damaged_line_never_hides_the_rest(self):
        # what a power cut leaves: half a letter, or JSON that isn't an entry
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        run_cli(folder, ["check", "a"])
        with open(os.path.join(folder, "journal.jsonl"), "ab") as f:
            f.write(b'{"id": "x", "summary": "caf\xc3\n7\n["a"]\n')
        run_cli(folder, ["check", "b"])
        self.assertEqual([e["args"]["mod"] for e in journal.read(folder)], ["b", "a"])
        self.assertEqual(journal.what_ran({"command": "check", "args": None}), "check")

    def test_a_line_with_the_wrong_kind_of_values_is_skipped(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        run_cli(folder, ["check", "a"])
        [good] = journal.read(folder)
        with open(os.path.join(folder, "journal.jsonl"), "a", encoding="utf-8") as f:
            for wrong in ({"command": None}, {"command": 7}, {"exit": [1]}, {"exit": {}}, {"id": ["x"]}, {"summary": {"a": 1}}):
                f.write(json.dumps(dict(good, **wrong)) + "\n")
            f.write(json.dumps(dict(good, args={"mod": [1, None], "x": {"y": 2}})) + "\n")
        self.assertEqual([journal.what_ran(e) for e in journal.read(folder)], ["check 1 None", "check a"])
        self.assertEqual(journal.what_ran({"command": None, "args": {"m": [1]}}), "? 1")

    def test_a_mark_with_the_wrong_kind_of_values_is_skipped(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        os.makedirs(os.path.join(folder, "runs"))
        for n, mark in enumerate(({"id": "a", "command": 7}, {"id": ["b"], "command": "check"}, {"id": "c", "command": "check"})):
            with open(os.path.join(folder, "runs", f"{n}.running"), "w", encoding="utf-8") as f:
                json.dump(dict(mark, started_at=time.time()), f)
        self.assertEqual([m["id"] for m in journal.running(folder)], ["c"])

    def test_no_journal_yet(self):
        self.assertEqual(journal.read(tempfile.mkdtemp(prefix="mpm-journal-")), [])


class Words(unittest.TestCase):
    NOW = time.mktime((2026, 12, 23, 14, 0, 0, 0, 0, -1))

    def test_a_time_of_another_day_says_the_day(self):
        for text, said in (("2026-12-23 14:02:11", "14:02"), ("2026-12-20 14:02:11", "20 Dec 14:02"),
                           ("2026-12-14 14:30", "14 Dec 14:30"), ("", "?"), (None, "?"), ("soon", "?")):
            self.assertEqual(journal.clock(journal.moment(text), self.NOW), said, text)

    def test_which_runs_crashed(self):
        # a command that crashes, or meets a file it can't use: the kit catches both and ends with exit code 1
        folder = tempfile.mkdtemp(prefix="mpm-journal-")

        def no_file(args, cfg):
            raise PermissionError(13, "Access denied", "x.esp")
        run_cli(folder, ["check", "a"], fake_command(crash=True))
        run_cli(folder, ["check", "a"], types.SimpleNamespace(
            NAME="check", HELP="", add_arguments=lambda p: p.add_argument("mod"), run=no_file))
        run_cli(folder, ["check", "a"], fake_command(code=1))
        self.assertEqual([journal.crashed(e) for e in entries(folder)], [True, True, False])
        self.assertTrue(journal.crashed({"exit": "crash", "summary": "OSError"}))
        self.assertFalse(journal.crashed({"exit": 1, "summary": "mpm find stopped: Broken pipe"}))   # | head
        # the file for the details couldn't be written: then this is the last line
        self.assertTrue(journal.crashed(
            {"exit": 1, "summary": "mpm test stopped on an error the kit doesn't expect: ValueError: odd"}))
        self.assertFalse(journal.crashed({"exit": 1, "summary": "mpm test stopped on the first failure"}))


class Command(unittest.TestCase):
    def test_lists_runs_and_isnt_recorded_itself(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        run_cli(folder, ["check", "duskwing-moth"], fake_command(code=1))
        code, out, _ = run_cli(folder, ["journal"])
        self.assertEqual(code, 0)
        self.assertIn("check duskwing-moth", out)
        self.assertIn("duskwing-moth: 2 warnings", out)
        self.assertEqual(len(entries(folder)), 1)        # reading the journal adds nothing to it

    def test_shows_one_runs_output(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        run_cli(folder, ["check", "a"])
        run_id = entries(folder)[0]["id"]
        code, out, _ = run_cli(folder, ["journal", "--run", run_id])
        self.assertEqual(code, 0)
        self.assertIn("Checking a\na: 2 warnings", out)

    def test_an_unknown_run(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        code, out, _ = run_cli(folder, ["journal", "--run", "nope"])
        self.assertEqual(code, 2)
        self.assertIn("Refused:", out)

    def test_empty_and_off(self):
        code, out, _ = run_cli(tempfile.mkdtemp(prefix="mpm-journal-"), ["journal"])
        self.assertIn("nothing in the journal yet", out.lower())
        code, out, _ = run_cli("", ["journal"])
        self.assertIn("off", out)


class Settings(unittest.TestCase):
    def test_where_the_journal_goes(self):
        folder = tempfile.mkdtemp(prefix="mpm-cfg-")
        path = os.path.join(folder, "mpm.local.json")
        # no mpm.local.json (this repo, GitHub's tests): off
        self.assertEqual(config.load(path, env={}).journal, "")
        # a kit that's set up on a PC: next to mpm.py
        write(path, "{}")
        self.assertEqual(config.load(path, env={}).journal, config.DEFAULT_JOURNAL)
        write(path, '{"journal": "X:\\\\Logs\\\\mpm"}')
        self.assertEqual(config.load(path, env={}).journal, "X:\\Logs\\mpm")
        self.assertEqual(config.load(path, env={"MPM_JOURNAL": "Y:\\j"}).journal, "Y:\\j")
        write(path, '{"journal": ""}')                                    # turned off on purpose
        self.assertEqual(config.load(path, env={}).journal, "")


if __name__ == "__main__":
    unittest.main()
