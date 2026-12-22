import argparse
import io
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, corner, ready  # noqa: E402
from mpm.commands import corner as corner_command  # noqa: E402
import helpers  # noqa: E402,F401  (one scratch folder for the test run, removed at the end)


def live(running=(), journal=(), papyrus=None, pc=None, tests=(), lock=None, snapshots=()):
    return {"kit": "0.1.0", "pc": pc or {"game": False, "mo2": True, "ck": False, "xedit": False,
                                         "papyrus_logging": "off"},
            "running": list(running), "journal": list(journal),
            "papyrus": papyrus or {"written": None, "entries": [], "errors": 0, "warnings": 0},
            "tests": list(tests), "lock": lock, "snapshots": list(snapshots)}


HELD = {"state": "held", "owner": "dusk-wing session", "for": "game", "since": "14:02",
        "text": "dusk-wing session, for the game since 14:02"}


def test_run(state="done", passed=2, failed=0, tests=None):
    return {"mod": "lamp-book", "run": "20261205-213000", "started": "2026-12-05 21:30:00", "state": state,
            "passed": passed, "failed": failed, "papyrus_errors": [],
            "tests": tests or [{"name": "opens", "state": "passed", "steps": [], "steps_planned": 1}]}


OK = [ready.Check("Tools", "ok", "Game folder found"), ready.Check("Mods", "ok", "book: in sync")]


NOW = time.mktime((2026, 12, 5, 22, 0, 0, 0, 0, -1))       # half an hour after the test run above


def look(state, checks, now=NOW, **kw):
    return corner.view(state, checks, now, **kw)


class View(unittest.TestCase):
    def test_all_well(self):
        v = look(live(journal=[{"what": "release book --check", "exit": 0, "summary": "0 error(s)",
                                       "started": "2026-12-05 10:00:00"}]), OK)
        self.assertEqual(v["status"], "ok")
        self.assertIn("Ready", v["headline"])
        self.assertIn("2 checks ok", v["ready"])
        self.assertEqual(v["problems"], [])
        self.assertIn("release book --check", v["last"])
        self.assertIn("ok", v["last"])

    def test_a_run_going_comes_first(self):
        run = {"what": "xedit check_errors Moth Priest - Duskwing Moth.esp", "seconds": 42,
               "tail": "Module Selection answered\nChecking record 30 of 83\n"}
        v = look(live(running=[run]), OK)
        self.assertEqual(v["status"], "busy")
        self.assertIn("xedit check_errors", v["headline"])
        self.assertIn("42 s", v["headline"])
        self.assertEqual(v["progress"], "Checking record 30 of 83")

    def test_problems_first_worst_first(self):
        checks = OK + [ready.Check("Mods", "warn", "lamp-book: 1 edited in MO2 (pull it)"),
                       ready.Check("Tools", "bad", "Game folder not found")]
        v = look(live(), checks)
        self.assertEqual(v["status"], "bad")
        self.assertEqual([p[0] for p in v["problems"]], ["bad", "warn"])
        self.assertIn("Not ready", v["headline"])

    def test_our_papyrus_errors(self):
        papyrus = {"written": "2026-12-05 10:24:01", "errors": 2, "warnings": 1,
                   "entries": [{"kind": "error", "lines": ["[12/05/2026 - 10:24:01AM] error: Cannot call Cast() on a None object"]}]}
        v = look(live(papyrus=papyrus), OK)
        self.assertEqual(v["status"], "warn")
        self.assertIn("2 error(s)", v["papyrus"])
        self.assertIn("Cannot call Cast()", v["papyrus_last"])

    def test_programs_line(self):
        v = look(live(pc={"game": True, "mo2": True, "ck": False, "xedit": None, "papyrus_logging": "on"}), OK)
        self.assertIn("Game", v["programs_on"])
        self.assertIn("MO2", v["programs_on"])
        self.assertNotIn("CK", v["programs_on"])
        self.assertIn("Papyrus log on", v["programs_on"])

    def test_the_last_test_run(self):
        v = look(live(tests=[test_run()]), OK)
        self.assertEqual(v["tests"], "Tests: lamp-book 2/2 passed (21:30)")
        self.assertEqual(v["tests_status"], "ok")
        self.assertEqual(v["tests_failed"], "")

    def test_a_failed_test_is_named(self):
        tests = [{"name": "opens", "state": "passed", "steps": []},
                 {"name": "moths at night", "state": "failed", "failure": "count = 0, wanted >= 1", "steps": []}]
        v = look(live(tests=[test_run(passed=1, failed=1, tests=tests)]), OK)
        self.assertEqual(v["tests"], "Tests: lamp-book 1/2 passed (21:30)")
        self.assertEqual(v["tests_status"], "bad")
        self.assertEqual(v["tests_failed"], "✗ moths at night: count = 0, wanted >= 1")

    def test_no_tests_run_yet(self):
        v = look(live(), OK)
        self.assertEqual(v["tests"], "")

    def test_a_test_run_going_shows_its_step(self):
        tests = [{"name": "opens", "state": "running", "steps_planned": 3,
                  "steps": [{"text": "talk to {jonna}", "state": "running"}]}]
        run = {"what": "test lamp-book", "seconds": 12, "tail": "Test 'opens'\n"}
        v = look(live(running=[run], tests=[test_run(state="running", tests=tests)]), OK)
        self.assertEqual(v["status"], "busy")
        self.assertEqual(v["progress"], "Test 1/1 'opens' · step 1/3: talk to {jonna}")
        self.assertEqual(v["tests"], "Tests: lamp-book running…")

    def test_not_checked_yet(self):
        v = look(live(), None)
        self.assertIn("checking", v["ready"].lower())

    def test_who_has_the_lock(self):
        v = look(live(lock={"state": "free", "text": "free"}), OK)
        self.assertEqual((v["lock"], v["lock_status"]), ("Lock: free", "info"))
        v = look(live(lock=HELD), OK)
        self.assertEqual((v["lock"], v["lock_status"]), ("Lock: dusk-wing session, for the game since 14:02", "busy"))
        self.assertEqual(v["status"], "ok")                 # someone having the lock isn't a problem
        stale = dict(HELD, state="stale", text=HELD["text"] + " (stale)")
        self.assertEqual(look(live(lock=stale), OK)["lock_status"], "warn")
        unknown = {"state": "unknown", "text": "can't be read"}
        self.assertEqual(look(live(lock=unknown), OK)["lock_status"], "warn")

    def test_no_word_about_the_lock_shows_no_line(self):
        self.assertEqual(look(live(), OK)["lock"], "")

    def test_the_quest_doctor_and_the_snapshots(self):
        self.assertEqual(look(live(), OK)["tools"], "Quest doctor, snapshots ›")
        taken = [{"name": "after", "taken": "2026-12-14 14:30"}, {"name": "before", "taken": "2026-12-14 14:02"}]
        self.assertEqual(look(live(snapshots=taken), OK)["tools"],
                         "Quest doctor, snapshots (2, newest 'after' 14 Dec 14:30) ›")


    def test_what_happened_on_another_day_says_the_day(self):
        tomorrow = NOW + 24 * 3600
        run = {"what": "release book", "exit": 0, "started": "2026-12-05 10:00:00"}
        v = look(live(journal=[run], tests=[test_run()], snapshots=[{"name": "a", "taken": "2026-12-05 14:30"}]), OK, tomorrow)
        self.assertIn("(5 Dec 10:00)", v["last"])
        self.assertIn("(5 Dec 21:30)", v["tests"])
        self.assertIn("5 Dec 14:30", v["tools"])
        stopped = look(live(tests=[test_run(state="stopped")]), OK, tomorrow)
        self.assertIn("(5 Dec 21:30)", stopped["tests"])

    def test_an_old_papyrus_log_isnt_a_clean_bill_and_isnt_counted(self):
        papyrus = {"written": "2026-11-28 20:09:24", "old": True, "errors": 2, "warnings": 0,
                   "entries": [{"kind": "error", "lines": ["error: old"]}]}
        v = look(live(papyrus=papyrus), OK)
        self.assertEqual((v["papyrus"], v["papyrus_last"]), ("Papyrus log: an old one, 28 Nov 20:09", ""))
        self.assertEqual(v["status"], "ok")
        fresh = dict(papyrus, written="2026-12-05 21:50:00", old=False)
        self.assertEqual(look(live(papyrus=fresh), OK)["papyrus"], "Our Papyrus lines: 2 error(s), 0 warning(s) (21:50)")

    def test_programs_that_cant_be_seen_arent_closed(self):
        v = look(live(pc=dict.fromkeys(("game", "mo2", "ck", "xedit"))), OK)
        self.assertEqual(v["programs_on"], "Open: can't tell")

    def test_when_the_checks_were_done(self):
        self.assertEqual(look(live(), OK, checked=NOW - 3600)["ready"], "2 checks ok (checked 21:00)")

    def test_no_work_log_no_run_lines(self):
        v = look(live(), OK)
        self.assertEqual((v["run"], v["day"]), ([], ""))

    def test_a_run_nobody_is_watching(self):
        run = {"state": "going", "text": "Work log: last line 5 min ago", "last": "hall 4 is placed", "questions": []}
        v = look(dict(live(), run=run), OK)
        self.assertEqual([(line.text, line.status) for line in v["run"]],
                         [("Work log: last line 5 min ago", "ok"), ("hall 4 is placed", "")])
        self.assertGreater(v["run"][0].size, v["run"][1].size)
        for state, status in (("late", "warn"), ("silent", "bad"), ("none", "info"), ("unknown", "warn")):
            self.assertEqual(look(dict(live(), run=dict(run, state=state)), OK)["run"][0].status, status)

    def test_no_run_is_said_quietly(self):
        run = {"state": "none", "text": "No run going on", "last": "", "questions": []}
        [line] = look(dict(live(), run=run), OK)["run"]
        self.assertEqual((line.status, line.bold, line.size), ("info", False, 10))

    def test_questions_are_always_amber(self):
        run = {"state": "none", "text": "No run going on", "last": "", "questions": ["Q1?"]}
        [_, heading, first] = look(dict(live(), run=run), OK)["run"]
        self.assertEqual((heading.text, heading.status), ("1 question waits for you", "warn"))
        self.assertEqual(first.text, "• Q1?")
        many = look(dict(live(), run=dict(run, questions=[f"Q{n}?" for n in range(5)])), OK)["run"]
        self.assertEqual(many[1].text, "5 questions wait for you")
        self.assertEqual(many[-1].text, "+ 2 more in the studio")

    def test_a_long_line_is_cut(self):
        run = {"state": "going", "text": "Run", "last": "word " * 100, "questions": []}
        text = look(dict(live(), run=run), OK)["run"][1].text
        self.assertLess(len(text), 200)
        self.assertTrue(text.endswith("…"))

    def test_what_could_stop_it_comes_first(self):
        warn = [ready.Check("Mods", "warn", "lamp-book: 1 to deploy")]
        state = dict(live(), alerts=[{"level": "warn", "text": "The game hasn't answered for 5 min"}])
        v = look(state, OK + warn)
        self.assertEqual([p[2] for p in v["problems"]], ["The game hasn't answered for 5 min", "lamp-book: 1 to deploy"])
        self.assertIn("2 thing(s)", v["headline"])
        self.assertEqual(len(look(state, None)["problems"]), 1)     # also before the first check is done

    def test_the_last_24_hours(self):
        v = look(dict(live(), day={"text": "Last 24 h: 5 runs", "crashes": 0}), OK)
        self.assertEqual((v["day"], v["day_status"]), ("Last 24 h: 5 runs", "info"))
        self.assertEqual(look(dict(live(), day={"text": "x", "crashes": 1}), OK)["day_status"], "warn")

    def test_no_news(self):
        run = {"state": "going", "text": "Work log: last line 5 min ago", "last": "", "questions": ["Q?"]}
        v = corner.no_news(look(dict(live(), run=run), OK), NOW - 600, NOW, "OSError: gone")
        self.assertEqual((v["status"], v["headline"]), ("bad", "No news since 21:50"))
        self.assertIn("OSError: gone", v["progress"])
        self.assertEqual([line.status for line in v["run"]], ["info", "warn", ""])   # not green any more
        for state in ("going", "late", "silent", "unknown"):        # and not in large letters: it's old
            first = corner.no_news(look(dict(live(), run=dict(run, state=state)), OK), NOW - 600, NOW)["run"][0]
            self.assertEqual((first.status, first.size, first.bold), ("info", 10, False), state)


class FakeRoot:
    def __init__(self):
        self.booked = []

    def after(self, ms, what):
        self.booked.append(what)


def window_without_a_screen(source=None):
    """A CornerWindow whose drawing is only written down: `shown` holds each view it was given."""
    w = object.__new__(corner.CornerWindow)
    w.source, w.root, w.shown = source, FakeRoot(), []
    w.tk = mock.Mock(TclError=RuntimeError)
    w.show = w.shown.append
    w._start_news()
    return w


class News(unittest.TestCase):
    def test_news_is_shown_and_the_next_look_is_booked(self):
        w = window_without_a_screen()
        w.news.put(("live", live()))
        w._poll()
        self.assertEqual(len(w.shown), 1)
        self.assertRegex(w.shown[0]["updated"], r"^updated \d\d:\d\d:\d\d$")
        w._poll()
        self.assertEqual(len(w.shown), 1)               # nothing new: nothing drawn
        self.assertEqual(len(w.root.booked), 2)

    def test_a_view_that_fails_doesnt_stop_the_window(self):
        w = window_without_a_screen()
        w.headline = w.dot = w.progress = mock.Mock()
        w.news.put(("live", live(tests=[dict(test_run(), passed=None)])))
        w._poll()
        self.assertEqual(len(w.root.booked), 1)
        self.assertIn("can't show", str(w.headline.configure.call_args_list))
        w.news.put(("live", live()))
        w._poll()
        self.assertEqual(len(w.shown), 1)

    def test_when_the_news_stops_the_window_says_so_once(self):
        w = window_without_a_screen()
        w.news.put(("live", live()))
        w._poll()
        w._news_at -= corner.NO_NEWS_SECONDS + 1
        w._poll()
        w._poll()
        self.assertEqual(len(w.shown), 2)
        self.assertIn("No news since", w.shown[-1]["headline"])
        w.news.put(("live", live()))
        w._poll()
        self.assertNotIn("No news", w.shown[-1]["headline"])

    def test_no_news_at_all(self):
        w = window_without_a_screen()
        w._news_at -= corner.NO_NEWS_SECONDS + 1
        w.news.put(("error", "ValueError: odd"))
        w._poll()
        self.assertIn("No news since", w.shown[-1]["headline"])
        self.assertIn("ValueError: odd", w.shown[-1]["progress"])

    def test_checks_that_come_without_any_live_news_are_shown(self):
        w = window_without_a_screen()
        w._news_at -= corner.NO_NEWS_SECONDS + 1
        w._poll()
        w.news.put(("ready", OK))
        w._poll()
        self.assertEqual(len(w.shown), 2)
        self.assertIn("2 checks ok", w.shown[-1]["ready"])
        self.assertIn("No news since", w.shown[-1]["headline"])
        w.news.put(("error", "OSError: gone"))          # why, also when that comes later
        w._poll()
        w.news.put(("error", "OSError: gone"))
        w._poll()
        self.assertEqual(len(w.shown), 3)
        self.assertIn("OSError: gone", w.shown[-1]["progress"])

    def test_check_again_leaves_no_news_since_alone(self):
        w = window_without_a_screen()
        w.headline, w.ready_line = mock.Mock(), mock.Mock()
        w._quiet = True
        w.check_again()
        self.assertTrue(w.check_now.is_set())
        w.headline.configure.assert_not_called()
        self.assertIn("Checking", w.ready_line.configure.call_args.kwargs["text"])
        w._quiet = False
        w.check_again()
        w.headline.configure.assert_called_once()

    def test_checks_that_fail_are_one_line_and_not_asked_again_at_once(self):
        source = mock.Mock()
        source.ready.side_effect = PermissionError(13, "in use")
        w = window_without_a_screen(source)
        w._ask_ready()
        kind, [check] = w.news.get()
        self.assertEqual((kind, check.level), ("ready", "warn"))
        self.assertIn("in use", check.text)

    def test_slow_checks_dont_hold_up_the_news(self):
        hold = threading.Event()
        source = mock.Mock()

        def end():
            source.live.side_effect = source.ready.side_effect = SystemExit     # ends the two threads
            hold.set()
        self.addCleanup(end)
        source.live.return_value = live()
        source.ready.side_effect = lambda: hold.wait(20) and []
        w = window_without_a_screen(source)
        with mock.patch.object(corner, "LIVE_SECONDS", 0.01):
            w._start_threads()
            kinds = [w.news.get(timeout=5)[0] for _ in range(3)]
        self.assertEqual(kinds, ["live"] * 3)


class Placement(unittest.TestCase):
    def test_corners_stay_on_screen(self):
        self.assertEqual(corner.place("bottom-right", 1920, 1080, 340, 300), (1920 - 340 - 16, 1080 - 300 - 64))
        self.assertEqual(corner.place("top-left", 1920, 1080, 340, 300), (16, 16))

    def test_top_left_is_the_default(self):
        self.assertEqual(corner.DEFAULT_WHERE, "top-left")

    def test_where_you_put_it_is_kept(self):
        path = os.path.join(tempfile.mkdtemp(), "corner.json")
        self.assertIsNone(corner.load_position(path))
        corner.save_position(path, 500, 120)
        self.assertEqual(corner.load_position(path), (500, 120))
        with open(path, "w", encoding="utf-8") as f:
            f.write("not json")
        self.assertIsNone(corner.load_position(path))

    def test_never_taller_than_the_screen(self):
        self.assertEqual(corner.fit_height(300, 1080), 300)
        self.assertEqual(corner.fit_height(2000, 1080), 1080 - 16 - 64)

    def test_a_height_you_chose_is_kept(self):
        self.assertEqual(corner.fit_height(600, 1080, chosen=400), 400)
        self.assertEqual(corner.fit_height(300, 1080, chosen=400), 300)     # shorter content: no empty space
        self.assertEqual(corner.fit_height(600, 1080, chosen=20), corner.MIN_HEIGHT)

    def test_the_height_is_kept_with_the_place(self):
        path = os.path.join(tempfile.mkdtemp(), "corner.json")
        self.assertIsNone(corner.load_height(path))
        corner.save_position(path, 500, 120)
        corner.save_height(path, 420)
        self.assertEqual(corner.load_height(path), 420)
        corner.save_position(path, 600, 130)            # moving it keeps the height
        self.assertEqual(corner.load_height(path), 420)
        self.assertEqual(corner.load_position(path), (600, 130))

    def test_a_kept_place_off_the_screen_isnt_used(self):
        # e.g. it was on a second monitor that isn't there now
        self.assertEqual(corner.start_position("top-left", (500, 120), 1920, 1080, 340, 300), (500, 120))
        self.assertEqual(corner.start_position("top-left", (2500, 120), 1920, 1080, 340, 300), (16, 16))
        self.assertEqual(corner.start_position("top-left", None, 1920, 1080, 340, 300), (16, 16))


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class OneWindow(unittest.TestCase):
    def test_only_one_can_be_open(self):
        port = _free_port()
        first = corner.claim(port)
        self.assertIsNotNone(first)
        try:
            self.assertIsNone(corner.claim(port))
            woken = []
            threading.Thread(target=corner.listen, args=(first, lambda: woken.append(1)), daemon=True).start()
            self.assertTrue(corner.poke(port))
            for _ in range(50):
                if woken:
                    break
                time.sleep(0.05)
            self.assertEqual(woken, [1])
        finally:
            corner.release(first)
        self.assertFalse(corner.poke(port))         # nothing open any more


class Command(unittest.TestCase):
    def test_isnt_written_in_the_journal(self):
        self.assertFalse(corner_command.RECORDED)

    def test_a_second_start_brings_the_open_window_forward(self):
        buf = io.StringIO()
        args = argparse.Namespace(where=None)
        with mock.patch.object(corner, "claim", return_value=None), \
                mock.patch.object(corner, "poke", return_value=True) as poke, \
                mock.patch.object(corner, "CornerWindow") as window, redirect_stdout(buf):
            code = corner_command.run(args, config.Config())
        self.assertEqual(code, 0, buf.getvalue())
        self.assertIn("already open", buf.getvalue())
        poke.assert_called_once()
        window.assert_not_called()

    def test_the_corner_setting(self):
        folder = tempfile.mkdtemp()
        local = os.path.join(folder, "mpm.local.json")
        with open(local, "w", encoding="utf-8") as f:
            f.write('{"corner": "bottom-right"}')
        self.assertEqual(config.load(local, env={}).corner, "bottom-right")
        self.assertEqual(config.Config().corner, "")


class Studio(unittest.TestCase):
    def test_the_studio_and_its_journal(self):
        self.assertEqual(corner.studio_url(), "http://127.0.0.1:8471/")
        self.assertEqual(corner.studio_url(corner.JOURNAL_PART), "http://127.0.0.1:8471/#journal-box")

    def test_the_page_has_the_journal_part(self):
        page = os.path.join(os.path.dirname(corner.__file__), "studio_page.html")
        with open(page, encoding="utf-8") as f:
            self.assertIn(f'id="{corner.JOURNAL_PART}"', f.read())

    def test_the_studios_quest_doctor_and_snapshots(self):
        self.assertEqual(corner.studio_url(corner.TOOLS_PART), "http://127.0.0.1:8471/#tools-box")
        page = os.path.join(os.path.dirname(corner.__file__), "studio_page.html")
        with open(page, encoding="utf-8") as f:
            self.assertIn(f'id="{corner.TOOLS_PART}"', f.read())


class Icon(unittest.TestCase):
    def test_the_moth_icons_are_there(self):
        self.assertTrue(corner.ICONS)
        for path in corner.ICONS:
            with open(path, "rb") as f:
                self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n", path)


def _display():
    try:
        import tkinter
        root = tkinter.Tk()
        root.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(_display(), "no screen for a window here (GitHub's test run)")
class Window(unittest.TestCase):
    def test_builds_and_shows_a_view(self):
        w = corner.CornerWindow(source=None, where="bottom-right", start_threads=False)
        try:
            w.show(look(live(), OK))
            w.root.update()
            self.assertIn("Ready", w.headline.cget("text"))
            self.assertTrue(w.root.attributes("-topmost"))
            self.assertEqual(len(w.icons), len(corner.ICONS))     # the moth in the title bar
        finally:
            w.root.destroy()

    def test_the_buttons(self):
        w = corner.CornerWindow(source=None, start_threads=False)
        try:
            texts = [b.cget("text") for b in w.buttons.winfo_children() if b.winfo_class() == "Button"]
            self.assertEqual(texts, ["Open studio", "Journal", "Check again"])
            with mock.patch.object(corner.webbrowser, "open") as browser:
                w.open_journal()
            browser.assert_called_once_with(corner.studio_url(corner.JOURNAL_PART))
        finally:
            w.root.destroy()

    def test_the_lock_and_the_tools_line(self):
        w = corner.CornerWindow(source=None, start_threads=False)
        try:
            w.show(look(live(lock=HELD), OK))
            w.root.update()
            self.assertEqual(w.lock.cget("text"), "Lock: dusk-wing session, for the game since 14:02")
            self.assertEqual(w.tools.cget("text"), "Quest doctor, snapshots ›")
            with mock.patch.object(corner.webbrowser, "open") as browser:
                w.open_tools()                      # what a click on the line does
            browser.assert_called_once_with(corner.studio_url(corner.TOOLS_PART))
        finally:
            w.root.destroy()

    def test_a_scrollbar_when_it_doesnt_fit(self):
        w = corner.CornerWindow(source=None, start_threads=False)
        try:
            w.show(look(live(), OK))
            w.root.update()
            self.assertFalse(w.scrollbar.winfo_ismapped())      # all of it fits: no scrollbar
            w.chosen_h = corner.MIN_HEIGHT                      # made short by hand
            w.show(look(live(), OK))
            w.root.update()
            self.assertTrue(w.scrollbar.winfo_ismapped())
            self.assertTrue(w.buttons.winfo_ismapped())         # the buttons stay in sight
        finally:
            w.root.destroy()

    def test_its_own_resizes_arent_taken_for_yours(self):
        # Two sizes right after each other: Windows reports the first when the second is already set. Taken
        # for a height chosen by hand, the two chased each other for ever and the window froze.
        w = corner.CornerWindow(source=None, start_threads=False)
        try:
            places, real = [], w._place

            def place():
                places.append(1)
                if len(places) < 50:
                    real()
            w._place = place
            w.show(look(live(), OK))
            w.show(look(live(), OK + [ready.Check("Mods", "warn", f"problem {n}") for n in range(4)]))
            end = time.monotonic() + 2 * corner.SETTLE_MS / 1000 + 0.2
            while time.monotonic() < end:
                w.root.update()
            self.assertLess(len(places), 10)
            self.assertIsNone(w.chosen_h)
        finally:
            w.root.destroy()

    def test_a_height_dragged_by_hand_is_kept(self):
        keep = os.path.join(tempfile.mkdtemp(), "corner.json")
        w = corner.CornerWindow(source=None, start_threads=False, keep_file=keep)
        try:
            w.show(look(live(), OK))
            w.root.update()
            w.root.geometry(f"{corner.WIDTH}x200")          # what dragging the bottom edge does
            w.root.update()
            w.show(look(live(), OK))                        # news while you drag doesn't pull it back
            end = time.monotonic() + 2 * corner.SETTLE_MS / 1000 + 0.2
            while time.monotonic() < end:
                w.root.update()
            self.assertEqual((w.chosen_h, w.root.winfo_height()), (200, 200))
            self.assertEqual(corner.load_height(keep), 200)
        finally:
            w.root.destroy()

    def settle(self, w):
        end = time.monotonic() + 2 * corner.SETTLE_MS / 1000 + 0.2
        while time.monotonic() < end:
            w.root.update()

    def test_a_size_that_windows_gave_it_isnt_yours(self):
        # remote desktop, or another screen: Windows makes the window shorter, and nobody dragged it
        keep = os.path.join(tempfile.mkdtemp(), "corner.json")
        w = corner.CornerWindow(source=None, start_threads=False, keep_file=keep)
        try:
            w.show(look(live(), OK))
            self.settle(w)
            full = w.root.winfo_height()
            with mock.patch.object(w, "_screen", return_value=(800, 600)):
                w.root.geometry(f"{corner.WIDTH}x200+300+300")
                self.settle(w)
                w.show(look(live(), OK))
                self.settle(w)
                self.assertIsNone(w.chosen_h)
                self.assertFalse(w.by_hand)
                self.assertEqual(w.root.winfo_height(), corner.fit_height(full, 600))
            self.assertFalse(os.path.exists(keep))
        finally:
            w.root.destroy()

    def test_it_grows_while_questions_wait(self):
        keep = os.path.join(tempfile.mkdtemp(), "corner.json")
        corner.save_height(keep, corner.MIN_HEIGHT)
        w = corner.CornerWindow(source=None, start_threads=False, keep_file=keep)
        run = {"state": "going", "text": "Work log: last line 6 min ago", "last": "hall 4", "questions": []}
        try:
            w.show(look(dict(live(), run=run), OK))
            self.settle(w)
            self.assertEqual(w.root.winfo_height(), corner.MIN_HEIGHT)
            asked = dict(run, questions=["The bar on the one-way door: iron or the bronze one?"] * 3)
            w.show(look(dict(live(), run=asked), OK))
            self.settle(w)
            self.assertGreaterEqual(w.canvas.winfo_height(), w.run.winfo_y() + w.run.winfo_height())
            self.assertTrue(w.scrollbar.winfo_ismapped())       # no taller than the questions need
            w.show(look(dict(live(), run=run), OK))
            self.settle(w)
            self.assertEqual(w.root.winfo_height(), corner.MIN_HEIGHT)
            self.assertEqual((w.chosen_h, corner.load_height(keep)), (corner.MIN_HEIGHT,) * 2)
        finally:
            w.root.destroy()

    def test_lines_that_couldnt_be_drawn_are_drawn_again(self):
        w = corner.CornerWindow(source=None, start_threads=False)
        try:
            lines = [corner.Line("one"), corner.Line("two")]
            w._fill(w.problems, lines)
            with mock.patch.object(w, "_label", side_effect=RuntimeError("odd")), self.assertRaises(RuntimeError):
                w._fill(w.problems, [corner.Line("three")])
            w._fill(w.problems, lines)
            self.assertEqual([c.cget("text") for c in w.problems.winfo_children()], ["one", "two"])
        finally:
            w.root.destroy()

    def test_the_run_is_larger_than_the_rest_and_leaves_no_gap(self):
        w = corner.CornerWindow(source=None, start_threads=False)
        try:
            w.show(look(live(), OK))
            w.root.update()
            without = w.box.winfo_reqheight()
            run = {"state": "silent", "text": "Work log: quiet for 1 h 40 min", "last": "hall 4", "questions": ["Q?"]}
            w.show(look(dict(live(), run=run), OK))
            w.root.update()
            first, last = w.run.winfo_children()[:2]
            self.assertEqual(first.cget("text"), "Work log: quiet for 1 h 40 min")
            self.assertEqual(first.cget("fg"), corner.STATUS["bad"])
            self.assertGreater(first.winfo_reqheight(), last.winfo_reqheight())
            w.show(look(dict(live(), run=run), OK))
            self.assertIs(w.run.winfo_children()[0], first)     # the same lines aren't drawn again
            w.show(look(live(), OK))
            w.root.update()
            self.assertEqual(w.box.winfo_reqheight(), without)
            w.show(dict(look(live(), OK), progress="a line"))       # an empty line takes (almost) no room
            w.root.update()
            self.assertGreater(w.box.winfo_reqheight(), without + 5)
        finally:
            w.root.destroy()


if __name__ == "__main__":
    unittest.main()
