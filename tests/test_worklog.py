import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, worklog  # noqa: E402
from helpers import write  # noqa: E402

LOG = """# a work log (newest line last)

Shared notes: somewhere.

## QUESTIONS for the author

{questions}

## Log

- 23 Dec 11:02: START. Hall 4 first.
- 23 Dec 11:40: hall 4 is **placed** (`layout compare` says so).
  Next: its lights.
"""
NONE = "(none yet)"


class Look(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(prefix="mpm-worklog-"), "work log.md")

    def look(self, text, minutes=5):
        """The log with this text, last changed this many minutes ago."""
        write(self.path, text)
        now = time.mktime((2026, 12, 23, 18, 0, 0, 0, 0, -1))
        os.utime(self.path, (now - minutes * 60,) * 2)
        return worklog.look(self.path, now)

    def test_a_run_going_on(self):
        run = self.look(LOG.format(questions=NONE))
        self.assertEqual((run["state"], run["text"]), ("going", "Work log: last line 5 min ago"))
        self.assertEqual(run["last"], "23 Dec 11:40: hall 4 is placed (layout compare says so). Next: its lights.")
        self.assertEqual(run["questions"], [])

    def test_quiet_for_too_long(self):
        self.assertEqual(self.look(LOG.format(questions=NONE), 45)["state"], "going")
        late = self.look(LOG.format(questions=NONE), 52)
        self.assertEqual((late["state"], late["text"]), ("late", "Work log: quiet for 52 min"))
        silent = self.look(LOG.format(questions=NONE), 100)
        self.assertEqual((silent["state"], silent["text"]), ("silent", "Work log: quiet for 1 h 40 min"))

    def test_a_log_nobody_uses_is_calm(self):
        # no START line: notes from before the run
        run = self.look("## Log\n\n- 22 Dec: all merged.\n", 300)
        self.assertEqual((run["state"], run["text"]), ("none", "No run going on (last line 13:00)"))
        # an END line after the last START
        ended = self.look(LOG.format(questions=NONE) + "- 23 Dec 14:00: END. All pushed.\n", 100)
        self.assertEqual(ended["state"], "none")
        again = self.look(LOG.format(questions=NONE) + "- 23 Dec 14:00: END.\n- 23 Dec 17:55: START, hall 5.\n")
        self.assertEqual(again["state"], "going")
        # nothing for a day: whatever it was, it's over
        old = self.look(LOG.format(questions=NONE), 25 * 60)
        self.assertEqual((old["state"], old["text"]), ("none", "No run going on (last line 22 Dec 17:00)"))

    def test_start_and_end_only_count_near_the_beginning_of_a_line(self):
        text = LOG.format(questions=NONE) + "- 23 Dec 12:10: the walls stand and the door opens, but the scene has no END yet.\n"
        self.assertEqual(self.look(text)["state"], "going")

    def test_questions(self):
        asked = "- May the bar be **iron**?\n  It was wood.\n- [ ] Which key?\n- [x] Which hall? (answered)\n- ~~Old one~~\n"
        self.assertEqual(self.look(LOG.format(questions=asked))["questions"],
                         ["May the bar be iron? It was wood.", "Which key?"])
        self.assertEqual(self.look(LOG.format(questions="1. One?\n2) Two?"))["questions"], ["One?", "Two?"])
        self.assertEqual(self.look(LOG.format(questions="May I use the\nbronze door?\n\nAnd the key?"))["questions"],
                         ["May I use the bronze door?", "And the key?"])
        for none in ("(none yet)", "None.", "- none", "_(nothing yet)_", ""):
            self.assertEqual(self.look(LOG.format(questions=none))["questions"], [], none)

    def test_headings_in_any_case_and_none_at_all(self):
        run = self.look("## questions\n- Q?\n### later\n- R?\n## LOG of the run\n- 1: START\n## Notes\n- not a log line\n")
        self.assertEqual((run["questions"], run["last"], run["state"]), (["Q?", "R?"], "1: START", "going"))
        empty = self.look("")
        self.assertEqual((empty["state"], empty["last"], empty["questions"]), ("none", "", []))

    def test_half_written_and_odd_bytes(self):
        run = self.look(b"\xef\xbb\xbf## Log\r\n- 1: START caf\xc3")
        self.assertEqual(run["state"], "going")
        self.assertTrue(run["last"].startswith("1: START caf"))

    def test_a_log_that_cant_be_read_is_never_calm(self):
        run = worklog.look(self.path + ".not there", 0)
        self.assertEqual((run["state"], run["text"]), ("unknown", "Work log: it can't be read"))
        self.assertIn("not there", run["last"])

    def test_not_set(self):
        self.assertIsNone(worklog.look("", 0))


class Setting(unittest.TestCase):
    def test_work_log(self):
        path = os.path.join(tempfile.mkdtemp(prefix="mpm-cfg-"), "mpm.local.json")
        write(path, '{"work_log": "X:/Plans/work log.md"}')
        cfg = config.load(path, env={})
        self.assertEqual((cfg.work_log, cfg.unknown), ("X:/Plans/work log.md", []))
        self.assertEqual(config.Config().work_log, "")


if __name__ == "__main__":
    unittest.main()
