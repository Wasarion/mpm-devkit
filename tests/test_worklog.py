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
        """The log with this text, last changed this many minutes ago, seen for the first time."""
        return self.change(worklog.WorkLog(self.path), text, 0, minutes)

    def change(self, work_log, text, at, minutes=0):
        """What work_log says at 18:00 plus `at` minutes, when the file was changed `minutes` before that."""
        write(self.path, text)
        now = time.mktime((2026, 12, 23, 18, 0, 0, 0, 0, -1)) + at * 60
        os.utime(self.path, (now - minutes * 60,) * 2)
        return work_log.look(now)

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

    def test_the_words_that_start_and_end_a_run(self):
        def state(*lines):
            return self.look("## Log\n" + "".join(f"- {line}\n" for line in lines))["state"]
        for line in ("23 Dec 11:02: START. Hall 4.", "23 Dec 11:02 START: hall 4", "TAKEOVER", "**23 Dec 11:02**: TAKEOVER: x",
                     "HANDOVER: hall 4 is half done", "2026-12-23 11:02 - START", "[23 Dec, 11:02 PM] START",
                     "Wed 23 December 2026, 11:02: START", "2026-12-23T11:02: START"):
            self.assertEqual(state(line), "going", line)
            for end in ("26 Dec 14:00: END", "26 Dec: FINISHED: all pushed", "END.", "FINISHED"):
                self.assertEqual(state(line, end), "none", end)
                self.assertEqual(state(line, end, "26 Dec 15:00: START"), "going")
        self.assertEqual(state("23 Dec: START", "24 Dec 09:00: HANDOVER", "24 Dec 09:02: TAKEOVER"), "going")

    def test_only_the_first_word_after_the_time_counts(self):
        for line in ("23 Dec 12:10: no END yet", "the scene has no END yet", "23 Dec 12:10: END-to-end test ok",
                     "23 Dec 12:10: Ended the hall", "23 Dec 12:10: H4 END marker placed", "23 Dec: STARTED, see END"):
            self.assertEqual(self.look(LOG.format(questions=NONE) + f"- {line}\n")["state"], "going", line)
            self.assertEqual(self.look(f"## Log\n- {line}\n")["state"], "none", line)

    def test_a_handover_keeps_the_clock_counting(self):
        late = self.look("## Log\n- 23 Dec: START\n- 23 Dec 17:00: HANDOVER\n", 60)
        self.assertEqual((late["state"], late["text"]), ("late", "Work log: quiet for 60 min"))

    def test_a_comment_in_a_block_of_code_is_no_heading(self):
        text = ("## Log\n- 1: START\n```bash\n# build it\n- not a line\n```\n- 2: hall 4\n"
                "  ~~~\n## QUESTIONS\n- no\n  ~~~\n- 3: hall 5\n")
        run = self.look(text)
        self.assertEqual((run["last"], run["state"], run["questions"]), ("3: hall 5", "going", []))
        # a block that never ends hides nothing
        self.assertEqual(self.look("## Log\n- 1: START\n```\n- 2: hall 4\n")["last"], "2: hall 4")

    def test_only_a_new_log_line_is_a_sign_of_life(self):
        log = worklog.WorkLog(self.path)
        asked = LOG.format(questions="- [ ] Which key?")
        self.assertEqual(self.change(log, asked, 0, 50)["state"], "late")
        # you tick the question, in a run that died: the file changed, its log didn't
        ticked = self.change(log, LOG.format(questions="- [x] Which key?"), 60)
        self.assertEqual((ticked["state"], ticked["text"], ticked["questions"]), ("silent", "Work log: quiet for 1 h 50 min", []))
        self.assertEqual(self.change(log, LOG.format(questions=NONE).replace("Hall 4 first", "Hall 5 first"), 61)["state"], "silent")
        self.assertEqual(self.change(log, "", 62)["state"], "none")         # caught while it was being saved
        self.assertEqual(self.change(log, LOG.format(questions=NONE), 63)["state"], "silent")
        alive = self.change(log, LOG.format(questions=NONE) + "- hall 4 is lit\n", 70, 2)
        self.assertEqual((alive["state"], alive["text"]), ("going", "Work log: last line 2 min ago"))
        same = self.change(log, LOG.format(questions=NONE) + "- hall 4 is lit\n" * 2, 140)
        self.assertEqual(same["text"], "Work log: last line 0 min ago")     # the same words, but a new line

    def test_questions(self):
        asked = "- May the bar be **iron**?\n  It was wood.\n- [ ] Which key?\n- [x] Which hall? (answered)\n- ~~Old one~~\n"
        self.assertEqual(self.look(LOG.format(questions=asked))["questions"],
                         ["May the bar be iron? It was wood.", "Which key?"])
        self.assertEqual(self.look(LOG.format(questions="1. One?\n2) Two?"))["questions"], ["One?", "Two?"])
        self.assertEqual(self.look(LOG.format(questions="   - One?\n   - Two?\n     - iron\n     - bronze"))["questions"],
                         ["One?", "Two? - iron - bronze"])

    def test_what_is_no_question(self):
        for none in ("(none yet)", "- none", "- (none right now)", "- N/A", "- n/a.", "- _(nothing yet)_", "- [ ] none",
                     "- No open questions at the moment.", "---", "- - -", "* * *", "", "- [ ]",
                     "Tick a question when you have answered it.", "<!-- one item per question:\n- like this? -->"):
            self.assertEqual(self.look(LOG.format(questions=none))["questions"], [], none)
        asked = "Tick what you answered.\n\n- One?\n---\n\n- None of the bars fit: which?\n\nThat's all.\n<!-- - Old? -->\n"
        self.assertEqual(self.look(LOG.format(questions=asked))["questions"], ["One?", "None of the bars fit: which?"])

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
        run = worklog.WorkLog(self.path + ".not there").look(0)
        self.assertEqual((run["state"], run["text"]), ("unknown", "Work log: it can't be read"))
        self.assertIn("not there", run["last"])

    def test_not_set(self):
        self.assertIsNone(worklog.WorkLog("").look(0))


class Setting(unittest.TestCase):
    def test_work_log(self):
        path = os.path.join(tempfile.mkdtemp(prefix="mpm-cfg-"), "mpm.local.json")
        write(path, '{"work_log": "X:/Plans/work log.md"}')
        cfg = config.load(path, env={})
        self.assertEqual((cfg.work_log, cfg.unknown), ("X:/Plans/work log.md", []))
        self.assertEqual(config.Config().work_log, "")


if __name__ == "__main__":
    unittest.main()
