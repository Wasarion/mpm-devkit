"""mpm ck: a script drives the open Creation Kit, and the kit opens and closes it.

No Creation Kit here: a pretend one stands in (its windows, and what was asked of it). What the words do to the
real windows was tried on the PC; here it is the rules around them: the lock, our plugins only, nothing unsaved lost.
"""
import io
import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import ck, config, lock, mo2sync, watchdog  # noqa: E402
from mpm.commands import ck as ck_command  # noqa: E402
from helpers import plugin, run_mpm, write  # noqa: E402

PLUGIN = "Moth Priest - Main Quest.esp"
LIVE_PID = os.getppid()     # a process that runs and isn't this one: another session's


class Kit:
    """AgentCreationKit's CreationKit, as far as these tests need it."""

    main, pid = 1, 77

    def __init__(self, title):
        self.title, self.closed, self.asked, self.open, self.pressed = title, False, [], [], []

    def windows(self, visible_only=True):
        return [types.SimpleNamespace(title="Cell View", hwnd=2, cls="#32770", controls=[])] + self.open

    def window(self, title=None, cls=None, visible_only=True):
        return next((w.hwnd for w in self.open if w.title.startswith(title)), None)

    def press(self, dialog, text, post=False):
        self.pressed.append((next(w.title for w in self.open if w.hwnd == dialog), text))
        self.open = [w for w in self.open if w.hwnd != dialog]

    def close(self, force=False):
        self.closed = True

    def menu(self, path):
        self.asked.append(path)


def message_box(title, text, hwnd=50, buttons=("OK",)):
    """A box as Windows shows it: its buttons, an icon without text, and the message."""
    parts = [("Button", b) for b in buttons] + [("Static", ""), ("Static", text)]
    return types.SimpleNamespace(title=title, hwnd=hwnd, cls="#32770",
                                 controls=[types.SimpleNamespace(cls=c, text=t, visible=True, hwnd=hwnd + n)
                                           for n, (c, t) in enumerate(parts, 1)])


def window(title, hwnd=60):
    return types.SimpleNamespace(title=title, hwnd=hwnd, cls="#32770",
                                 controls=[types.SimpleNamespace(cls="Edit", text="x", visible=True, hwnd=hwnd + 1),
                                           types.SimpleNamespace(cls="Button", text="OK", visible=True, hwnd=hwnd + 2)])


CLOSE_ALL = message_box("Warning", "You must close all open Dialog Boxes before saving.")


class Base(unittest.TestCase):
    def setUp(self):
        self.lock_dir = tempfile.mkdtemp()
        self.ledger = lock.Ledger(self.lock_dir)
        self.cfg = config.Config(lock_dir=self.lock_dir, builds=tempfile.mkdtemp())
        self.kit = Kit(f"Creation Kit - [{PLUGIN}]")
        self.ck = ck.Ck.__new__(ck.Ck)      # without its windows
        self.ck._kit, self.ck._cfg, self.ck._say, self.ck._made, self.ck._start, self.ck._out = self.kit, self.cfg, print, [], 0, ""
        self.ck._win = types.SimpleNamespace(process_alive=lambda pid: running["ck"])
        self.running = running = {"ck": True}
        self.ck.picture = mock.Mock(side_effect=ck.Refused("a picture needs Pillow"))

    def run_ck(self, *argv, script="", running=True):
        return run_mpm(["ck", *argv], self.cfg, mock.patch.object(sys, "stdin", io.StringIO(script)),
                       mock.patch.object(ck, "attach", lambda cfg, say=print, out="": self.ck if running else None),
                       mock.patch.object(ck.time, "sleep"),
                       mock.patch.object(ck.lock, "programs_running", lambda kind: running and not self.kit.closed))

    def take(self, owner="tester", runs="ck", pid=None):
        self.ledger.take(owner, runs, pid=pid or os.getpid())

    def holder(self):
        return self.ledger.status()["holder"]


class Scripts(Base):
    def test_a_script_uses_the_words(self):
        self.take()
        code, said = self.run_ck("-", script='show(windows(), unsaved())\n')
        self.assertEqual(code, 0, said)
        self.assertIn("['Cell View'] False", said)

    def test_title_names_the_active_file(self):
        self.assertEqual(self.ck.title(), f"Creation Kit - [{PLUGIN}]")

    def test_a_mistake_names_its_line_and_the_open_windows(self):
        self.take()
        self.kit.title += "*"
        code, said = self.run_ck("-", script='show("one")\ntab("Quest Stages")\nshow("never")\n')
        self.assertEqual(code, 1)
        self.assertIn("Stopped in line 2: Failed: no quest is open", said)
        self.assertIn("open windows: Cell View  (work isn't saved)", said)
        self.assertNotIn("never", said)

    def test_needs_the_lock_for_the_creation_kit(self):
        for runs in (None, "game"):
            if runs:
                self.take(runs=runs)
            code, said = self.run_ck("-", script='show("hello")')
            self.assertEqual(code, 2)
            self.assertIn("nobody has the lock for the Creation Kit", said)

    def test_another_sessions_creation_kit_is_left_alone(self):
        self.take("somebody")
        code, said = self.run_ck("-", "--owner", "tester", script='show("hello")')
        self.assertEqual(code, 2)
        self.assertIn("another session's", said)

    def test_a_script_that_is_not_python_does_nothing(self):
        self.take()
        code, said = self.run_ck("-", script='show("hello")\nif so:\n')
        self.assertEqual(code, 2)
        self.assertNotIn("hello", said)

    def test_no_creation_kit_open(self):
        self.take()
        code, said = self.run_ck("-", script="1", running=False)
        self.assertEqual(code, 2)
        self.assertIn("isn't open", said)

    def test_a_script_that_hangs_is_ended_with_its_line_its_word_and_the_open_windows(self):
        """Two runs on 22 Dec never ended: a word waited for an answer that no box would give."""
        self.take()
        self.kit.open = [CLOSE_ALL]
        ended = threading.Event()
        self.ck.stages = lambda: ended.wait(20)
        with mock.patch.object(watchdog, "_end", side_effect=lambda why: ended.set()):
            code, said = self.run_ck("-", "--timeout", "0.3", script='show("one")\nstages()\n')
        self.assertIn("the script took longer than 0.3 s", said)
        self.assertIn("in line 2", said)
        self.assertIn("the last word: stages()", said)
        self.assertIn("open windows: Cell View, Warning", said)
        self.assertIn("Warning: You must close all open Dialog Boxes before saving.", said)
        self.assertIn("--stop", said)

    def test_the_time_limit_is_longer_than_any_real_run_so_far(self):
        self.assertGreater(ck_command.TIMEOUT, 2628)

    def test_a_creation_kit_that_is_gone_is_said_so(self):
        """22 Dec 07:23: it crashed, and the script said the plugin "wasn't written"."""
        self.take()
        self.running["ck"] = False
        code, said = self.run_ck("-", script='tab("Quest Stages")')
        self.assertEqual(code, 1)
        self.assertIn("the Creation Kit isn't running any more", said)
        self.assertIn("since the last save() is lost", said)
        self.assertIn('py mpm.py ck --stop --owner "tester"', said)
        self.assertNotIn("open windows", said)

    def test_one_whose_windows_went_before_its_process_is_gone_too(self):
        """22 Dec, killed in the middle of a script: its windows were away, its process not yet, and the script
        said "no quest is open"."""
        self.take()
        for ends in (True, False):
            self.kit.windows, looks = (lambda: []), []

            def alive(pid):
                looks.append(pid)
                return not ends or len(looks) < 4
            self.ck._win.process_alive = alive
            with mock.patch.object(ck, "GONE_SECONDS", 0.2):
                code, said = self.run_ck("-", script='tab("Quest Stages")')
            self.assertEqual(code, 1)
            self.assertIn("isn't running any more" if ends else "has no window left", said)
            self.assertIn("since the last save() is lost", said)

    def test_a_script_can_reach_the_kit_behind_a_word(self):
        """`show.__self__` is how scripts drive a window there's no word for (CK knowledge base, lesson of G2)."""
        self.take()
        code, said = self.run_ck("-", script="show(show.__self__._kit.pid)")
        self.assertEqual(code, 0, said)
        self.assertIn("77", said)

    def test_a_creation_kit_with_its_crash_report_open_has_crashed(self):
        """22 Dec 08:09: its process still ran, and the script said the active file wasn't ours."""
        self.take()
        self.kit.open = [window("Crash Report")]
        self.kit.title = "Creation Kit Skyrim Special Edition"
        for script in ("save()", 'tab("Quest Stages")'):
            code, said = self.run_ck("-", script=script)
            self.assertEqual(code, 1, said)
            self.assertIn("the Creation Kit crashed", said)
            self.assertIn('py mpm.py ck --stop --owner "tester"', said)

    def test_one_word_may_take_longer_when_asked(self):
        """The navmesh of a large cell takes longer than the 15 minutes a word gets."""
        self.take()
        with mock.patch.object(watchdog, "time_limit", wraps=watchdog.time_limit) as limit:
            self.run_ck("-", "--word-timeout", "3000", script="show(1)")
        self.assertEqual(limit.call_args.kwargs["quiet"], 3000)

    def test_words_are_listed_without_the_inner_ones(self):
        code, said = self.run_ck("--words")
        self.assertEqual(code, 0)
        self.assertIn("  stages()   The stages", said)
        for inner in ck.NOT_WORDS:
            self.assertNotIn(f"  {inner}(", said)
        self.assertEqual(set(self.ck.words()), {line.split("(")[0].strip() for line in said.splitlines()})


class OurPlugin(Base):
    """Our plugin is the active file, and lies in its [WIP] mod."""

    def setUp(self):
        super().setUp()
        self.instance = tempfile.mkdtemp()
        self.path = os.path.join(self.instance, "mods", "[WIP] Moth Priest - Main Quest", PLUGIN)
        write(self.path, "TES4")
        os.utime(self.path, (1, 1))
        patcher = mock.patch.object(mo2sync, "instance_mo2", return_value=types.SimpleNamespace(instance_dir=self.instance))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.take()


class Saving(OurPlugin):
    def test_saves_our_plugin_and_waits_for_the_file(self):
        self.kit.menu = lambda path: write(self.path, "TES4 and more")
        code, said = self.run_ck("-", script="save()")
        self.assertEqual(code, 0, said)
        self.assertIn(f"saved {PLUGIN}: 13 bytes", said)

    def test_a_box_in_the_way_is_quoted_and_closed_at_once(self):
        """Five times on the PC save() waited its 90 seconds with this box open, and said "wasn't written"."""
        self.kit.menu = lambda path: self.kit.open.extend([CLOSE_ALL, window("Reference")])
        code, said = self.run_ck("-", script="save()")
        self.assertEqual(code, 1)
        self.assertIn("You must close all open Dialog Boxes before saving.", said)
        self.assertIn("Reference", said)
        self.assertEqual(self.kit.pressed, [("Warning", "OK")])

    def test_a_box_that_was_only_a_warning_doesnt_stop_a_save(self):
        def menu(path):
            self.kit.open.append(message_box("Warning", "The navmesh isn't finalized."))
            write(self.path, "TES4 and more")
        self.kit.menu = menu
        code, said = self.run_ck("-", script="save()")
        self.assertEqual(code, 0, said)
        self.assertIn("The navmesh isn't finalized.", said)

    def test_a_question_is_never_answered_by_save(self):
        self.kit.menu = lambda path: self.kit.open.append(message_box("Question", "Overwrite?", buttons=("&Ja", "N&ej")))
        code, said = self.run_ck("-", script="save()")
        self.assertEqual(code, 1)
        self.assertIn("Overwrite?", said)
        self.assertIn('answer("Question"', said)
        self.assertEqual(self.kit.pressed, [])

    def test_a_crash_while_saving_is_said_so(self):
        self.kit.menu = lambda path: self.running.update(ck=False)
        code, said = self.run_ck("-", script="save()")
        self.assertEqual(code, 1)
        self.assertIn("the Creation Kit isn't running any more", said)

    def test_another_authors_plugin_is_never_saved(self):
        write(os.path.join(self.instance, "mods", "Other", "Other.esp"), "TES4")
        self.kit.title = "Creation Kit - [Other.esp]*"
        code, said = self.run_ck("-", script="save()")
        self.assertEqual(code, 2)
        self.assertIn("isn't one of our plugins", said)
        self.assertEqual(self.kit.asked, [])


class Compacting(OurPlugin):
    """The boxes are as the real CK showed them on 20 to 22 Dec. compact() itself hasn't run on it yet."""
    QUESTION = "Compact all form IDs in the active file? This will invalidate any saves made off of this file."
    DONE = "Done. Maximum form ID in active file is now (06000D81)."

    def setUp(self):
        super().setUp()
        self.kit.menu_items = lambda: {"FILE/Save": 1, "FILE/Compact Active File Form IDs": 2,
                                       "FILE/Convert Active File to Light Master": 3}
        self.after, self.question, press = plugin(light=True, own_ids=(0x800, 0x801)), self.QUESTION, self.kit.press

        def menu(path):
            self.kit.asked.append(path)
            if path == "FILE/Save":
                write(self.path, self.after)
            else:
                self.kit.open.append(message_box("Confirm", self.question, 70, ("&Ja", "N&ej")))

        def pressed(dialog, text, post=False):
            press(dialog, text, post)
            if text == "Yes":
                self.kit.open.append(message_box("Done", self.DONE, 80))
        self.kit.menu, self.kit.press = menu, pressed

    def test_the_creation_kit_writes_the_file_itself(self):
        """As seen on the PC every time: after Done the file is new and nothing is left to save."""
        press = self.kit.press

        def pressed(dialog, text, post=False):
            press(dialog, text, post)
            if text == "Yes":
                write(self.path, self.after)
        self.kit.press = pressed
        code, said = self.run_ck("-", script="compact()")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.kit.asked, ["FILE/Compact Active File Form IDs"])
        self.assertIn("every new record is inside the light range", said)

    def test_a_bad_end_says_that_the_file_may_be_changed(self):
        self.DONE = "Something went wrong."
        code, said = self.run_ck("-", script="compact()")
        self.assertEqual(code, 1)
        self.assertIn("may already be renumbered", said)
        self.assertNotIn("nothing was saved", said)

    def test_the_navmesh_toolbar_counts_as_an_open_window(self):
        self.kit.open = [window("Navmesh")]
        code, said = self.run_ck("-", script="compact()")
        self.assertEqual(code, 2)
        self.assertIn("Navmesh", said)

    def test_it_asks_answers_closes_its_box_saves_and_looks(self):
        code, said = self.run_ck("-", script="compact()")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.kit.asked, ["FILE/Compact Active File Form IDs", "FILE/Save"])
        self.assertEqual(self.kit.pressed, [("Confirm", "Yes"), ("Done", "OK")])
        self.assertIn("every new record is inside the light range", said)

    def test_another_question_is_answered_no(self):
        """*Convert Active File to Light Master* sits right beneath it in the menu."""
        self.question = "Convert this file to a light master?"
        code, said = self.run_ck("-", script="compact()")
        self.assertEqual(code, 1)
        self.assertEqual(self.kit.pressed, [("Confirm", "No")])
        self.assertIn("Convert this file", said)
        self.assertNotIn("FILE/Save", self.kit.asked)

    def test_nothing_is_done_while_a_window_is_open_or_work_isnt_saved(self):
        self.kit.open = [window("Reference")]
        code, said = self.run_ck("-", script="compact()")
        self.assertEqual(code, 2)
        self.assertIn("Reference", said)
        self.kit.open = []
        self.kit.title += "*"
        code, said = self.run_ck("-", script="compact()")
        self.assertEqual(code, 2)
        self.assertIn("save() first", said)
        self.assertEqual(self.kit.asked, [])

    def test_another_authors_plugin_is_never_compacted(self):
        write(os.path.join(self.instance, "mods", "Other", "Other.esp"), "TES4")
        self.kit.title = "Creation Kit - [Other.esp]"
        self.assertEqual(self.run_ck("-", script="compact()")[0], 2)
        self.assertEqual(self.kit.asked, [])

    def test_records_still_outside_the_range_are_a_failure(self):
        self.after = plugin(light=True, own_ids=(0x800, 0x5E82))
        code, said = self.run_ck("-", script="compact()")
        self.assertEqual(code, 1)
        self.assertIn("0x5E82", said)


class OpeningAndClosing(Base):
    def test_only_our_plugins_are_opened(self):
        code, said = self.run_ck("--start", "Skyrim.esm", running=False)
        self.assertEqual(code, 2)
        self.assertIn("isn't one of our plugins", said)
        self.assertIsNone(self.holder())

    def test_without_agentcreationkit_it_says_where_to_get_it(self):
        code, said = self.run_ck("--start", PLUGIN, running=False)
        self.assertEqual(code, 2)
        self.assertIn("github.com/IronAdamant/AgentCreationKit", said)
        self.assertIsNone(self.holder())

    def test_unsaved_work_is_only_thrown_away_when_asked(self):
        self.take()
        self.kit.title += "*"
        code, said = self.run_ck("--stop", "--owner", "tester")
        self.assertEqual(code, 2)
        self.assertFalse(self.kit.closed)
        self.assertEqual(self.holder()["owner"], "tester")
        code, said = self.run_ck("--stop", "--discard", "--owner", "tester")
        self.assertEqual(code, 0, said)
        self.assertTrue(self.kit.closed)
        self.assertIsNone(self.holder())

    def test_the_refusal_names_the_command_that_works(self):
        self.take("G1 song", pid=LIVE_PID)
        code, said = self.run_ck("--stop", "--owner", "tester")
        self.assertEqual(code, 2)
        self.assertIn('py mpm.py ck --stop --owner "G1 song"', said)

    def test_a_lock_for_the_game_is_left_alone(self):
        self.take("H1", runs="game")
        for running in (False, True):
            code, said = self.run_ck("--stop", "--owner", "H1", running=running)
            self.assertEqual(code, 2)
            self.assertIn("game stop", said)
            self.assertEqual(self.holder()["owner"], "H1")
        self.assertFalse(self.kit.closed)

    def test_a_crashed_one_is_closed_and_the_lock_released(self):
        self.take()
        self.kit.title += "*"
        self.kit.open = [window("Crash Report")]
        self.ck._win.close = lambda handle: setattr(self.kit, "closed", handle == 60)
        code, said = self.run_ck("--stop", "--owner", "tester")
        self.assertEqual(code, 0, said)
        self.assertIsNone(self.holder())

    def test_a_session_that_isnt_known_gets_the_command_that_works(self):
        """Seven of the locks of 22 Dec have no session: whose they are can't be known then, so it stays a refusal."""
        for owner, pid, now in (("mpm ck", None, 4), ("mpm ck (session 4)", LIVE_PID, None)):
            with self.subTest(owner):
                self.ledger = lock.Ledger(tempfile.mkdtemp())
                self.cfg.lock_dir = self.ledger.folder
                self.ledger.take(owner, "ck", pid=pid)
                with mock.patch.object(ck.lock, "session_process", return_value=now):
                    code, said = self.run_ck("--stop", "--owner", "another")
                self.assertEqual(code, 2)
                self.assertIn(f'py mpm.py ck --stop --owner "{owner}"', said)

    def test_a_session_closes_its_own_under_whatever_name_it_took_the_lock(self):
        """When Windows tells which session took it: a chosen name is no reason to refuse it."""
        self.take("G1 song")
        with mock.patch.object(ck.lock, "session_process", return_value=os.getpid()):
            code, said = self.run_ck("--stop")
        self.assertEqual(code, 0, said)
        self.assertIsNone(self.holder())

    def test_a_lock_with_the_kits_own_name_is_free_once_its_session_is_gone(self):
        for owner, code in (("mpm ck (session 4)", 0), ("G1 song", 2)):     # a chosen name: somebody may come back for it
            with self.subTest(owner):
                self.ledger = lock.Ledger(tempfile.mkdtemp())
                self.cfg.lock_dir, self.kit.closed = self.ledger.folder, False
                self.take(owner)
                with mock.patch.object(ck, "_gone", return_value=True):
                    self.assertEqual(self.run_ck("--stop", "--owner", "mpm ck (session 9)")[0], code)

    def test_another_persons_creation_kit_is_not_closed(self):
        code, said = self.run_ck("--stop", "--owner", "tester")     # nobody has the lock: opened by hand
        self.assertEqual(code, 2)
        self.take("somebody", pid=LIVE_PID)
        code, said = self.run_ck("--stop", "--discard", "--owner", "tester")
        self.assertEqual(code, 2)
        self.assertFalse(self.kit.closed)
        self.assertEqual(self.holder()["owner"], "somebody")


class Words(Base):
    def test_a_line_that_is_too_long_is_refused_before_anything_is_made(self):
        with self.assertRaisesRegex(ck.Refused, "a line of 151 characters"):
            self.ck.info("Topic", ["x" * 151])

    def test_cancel_says_that_the_changes_are_kept(self):
        """The X of the quest window keeps them (G1): the word's own text said it didn't."""
        said = []
        self.ck._say = lambda *what: said.append(" ".join(map(str, what)))
        self.kit.open = [window("Quest: MPM_MQ_Quest")]
        self.ck._user = types.SimpleNamespace(SetForegroundWindow=lambda h: 1, IsWindow=lambda h: 0)
        self.ck._win.close = lambda h: None
        self.ck.cancel()
        self.assertIn("ck --stop --discard", said[0])
        self.assertNotIn("without keeping", ck.Ck.cancel.__doc__)

    def test_boxes_and_answer(self):
        self.kit.open = [window("Reference"), message_box("Form Editor ID Error", "That ID is taken.")]
        self.ck._user = types.SimpleNamespace(SetForegroundWindow=lambda h: 1, ShowWindow=lambda h, how: 1)
        self.assertEqual(self.ck.boxes(), ["Form Editor ID Error: That ID is taken."])
        with mock.patch.object(ck.time, "sleep"):
            self.ck.answer("Form Editor ID Error")
        self.assertEqual(self.kit.pressed, [("Form Editor ID Error", "OK")])

    def test_answer_means_the_message_box_with_this_very_title(self):
        self.kit.open = [window("Warnings", 60), message_box("Warning", "Look out.", 50)]
        self.ck._user = types.SimpleNamespace(SetForegroundWindow=lambda h: 1, ShowWindow=lambda h, how: 1)
        with mock.patch.object(ck.time, "sleep"):
            self.ck.answer("Warning")
        self.assertEqual(self.kit.pressed, [("Warning", "OK")])

    def test_ok_in_a_smaller_window_looks_that_it_closed(self):
        self.ck._button = lambda window, text: None
        self.kit.before_ok = lambda window: ("Topic Info", set())
        self.kit.looks_closed = mock.Mock(side_effect=ck.Failed("'Topic Info' is still open after OK"))
        self.kit.open = [window("Topic Info")]
        with self.assertRaisesRegex(ck.Failed, "still open"):
            self.ck._ok(60)
        self.assertEqual(self.kit.looks_closed.call_args.args, (60, "Topic Info", set()))

    def test_loading_a_plugin_doesnt_look_at_its_window_after_ok(self):
        """The Data window may stay in sight while the plugin loads."""
        seen = []
        self.kit.load = lambda plugins, active, timeout: seen.append(self.kit.strict)
        self.ck.load_plugin(PLUGIN)
        self.assertEqual((seen, self.kit.strict), ([False], True))

    def test_nothing_is_clicked_when_another_window_covers_the_place(self):
        clicks = []
        user = types.SimpleNamespace(WindowFromPoint=mock.Mock(return_value=9), GetAncestor=lambda h, flag: {1: 10, 9: 90}[h],
                                     SetWindowPos=mock.Mock(), SetForegroundWindow=mock.Mock())
        self.ck._user = user
        self.ck._session = types.SimpleNamespace(W=types.SimpleNamespace(POINT=lambda x, y: (x, y), HWND=int))
        self.ck._in = types.SimpleNamespace(click=lambda *a, **k: clicks.append(a))
        self.ck._win = types.SimpleNamespace(control_text=lambda h: "Render Window")
        with mock.patch.object(ck.time, "sleep"), self.assertRaisesRegex(ck.Failed, "'Render Window' covers"):
            self.ck._click_at(1, 5, 5)
        self.assertEqual(clicks, [])
        user.SetWindowPos.side_effect = lambda *a: setattr(user.WindowFromPoint, "return_value", 1)     # it comes forward
        with mock.patch.object(ck.time, "sleep"):
            self.ck._click_at(1, 5, 5)
        self.assertEqual(clicks, [(5, 5)])


class Box:
    """An edit box of the CK. busy: it drops the letters that come after one it took, until somebody reads it (a
    filter box looking up its list)."""

    def __init__(self, busy=0, multiline=False, lag=False):
        self.text, self.busy, self.dropping, self.multiline, self.keys = "", busy, False, multiline, []
        self.lag, self.waiting = lag, []

    def letter(self, char):
        self.keys.append(char)
        if self.lag:
            self.waiting.append(char)
        elif not self.dropping:
            self.text += char
            self.dropping = self.busy

    def read(self):
        """lag: the letters typed wait in line, and one more shows up each time somebody looks."""
        if self.waiting:
            self.text += self.waiting.pop(0)
        self.dropping = self.busy == "always"
        return self.text.replace("\n", "\r\n")


class Typing(Base):
    def setUp(self):
        super().setUp()
        self.box = Box()
        box = lambda: self.box     # noqa: E731

        def send(event):
            ki = event.u.ki
            if ki.dwFlags & 0x0004 and not ki.dwFlags & 0x0002:     # a letter, down
                box().letter(chr(ki.wScan))

        def tap(vk, mods=()):
            if vk == ord("A") and mods == ("ctrl",):
                box().text = ""
            elif vk == VK["enter"]:
                box().letter("\n")
            elif vk == VK["tab"]:
                box().keys.append("<tab>")
        VK = {"enter": 13, "tab": 9, "delete": 46}
        self.ck._in = types.SimpleNamespace(VK=VK, tap=tap, _send=send, INPUT=lambda kind, u: types.SimpleNamespace(u=u),
                                            _Union=lambda ki: types.SimpleNamespace(ki=ki),
                                            KEYBDINPUT=lambda vk, scan, flags, t, extra: types.SimpleNamespace(wScan=scan, dwFlags=flags))
        self.ck._win = types.SimpleNamespace(control_text=lambda h: self.box.read())
        self.ck._user = types.SimpleNamespace(GetWindowLongW=lambda h, i: 0x4 if self.box.multiline else 0)
        self.ck._click = lambda h: None
        self.sleep = mock.patch.object(ck.time, "sleep")
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def test_dollar_and_every_letter_are_typed_as_letters_whatever_the_keyboard(self):
        self.ck._type(1, "Game.GetPlayer().AddItem(Gold001, 5) ; $ å")
        self.assertEqual(self.box.text, "Game.GetPlayer().AddItem(Gold001, 5) ; $ å")
        self.assertEqual(self.box.keys[-1], "<tab>")

    def test_a_box_that_drops_letters_is_typed_again_one_letter_at_a_time(self):
        self.box = Box(busy=True)      # the Add Script filter: "MPM_MQ_DocksTellerScript" came out as "MP"
        with mock.patch.object(ck.time, "monotonic", side_effect=range(10 ** 6)):
            self.ck._type(1, "MPM_MQ_DocksTellerScript")
        self.assertEqual(self.box.text, "MPM_MQ_DocksTellerScript")

    def test_letters_that_show_up_late_are_waited_for_not_typed_again(self):
        """The Add Script filter in the real CK (20 Dec): every letter arrived, seconds later. Typing again gave
        'MMPPPMMM___'."""
        self.box = Box(lag=True)
        with mock.patch.object(ck.time, "monotonic", side_effect=range(10 ** 6)):
            self.ck._type(1, "MPM_MQ_DocksTellerScript")
        self.assertEqual(self.box.text, "MPM_MQ_DocksTellerScript")
        self.assertEqual("".join(k for k in self.box.keys if k != "<tab>"), "MPM_MQ_DocksTellerScript")

    def test_a_box_that_never_takes_the_text_is_a_failure(self):
        self.box = Box(busy="always")
        with mock.patch.object(ck.time, "monotonic", side_effect=range(10 ** 6)), \
                self.assertRaisesRegex(ck.Failed, "typed 'MPM', but the box holds ''"):
            self.ck._type(1, "MPM")

    def test_a_number_box_may_show_the_number_its_own_way(self):
        for typed, shown, right in (("800", "800.0000", True), ("0.333333", "0.3333", True), ("800", "80.0000", False),
                                    ("Luna", "800.0000", False), ("1.5", "1", False), ("1.4", "1", False),
                                    ("1234.56", "1234.5601", True), ("16000.1", "16000.0996", True)):
            with self.subTest(typed=typed, shown=shown):
                self.box = Box()
                self.box.read = lambda: shown
                with mock.patch.object(ck.time, "monotonic", side_effect=range(10 ** 6)):
                    if right:
                        self.ck._type(1, typed)
                    else:
                        with self.assertRaises(ck.Failed):
                            self.ck._type(1, typed)

    def test_a_fragment_keeps_its_lines_and_gets_no_tab(self):
        self.box = Box(multiline=True)
        self.ck._type(1, "SetStage(82)\nGetOwningQuest().SetObjectiveDisplayed(82)")
        self.assertEqual(self.box.text, "SetStage(82)\nGetOwningQuest().SetObjectiveDisplayed(82)")
        self.assertNotIn("<tab>", self.box.keys)


class Controls(Base):
    def test_a_list_is_found_by_its_kind_when_a_button_has_the_same_number(self):
        controls = [types.SimpleNamespace(hwnd=1, visible=True, cls="Button", text="Spends Favor Points"),
                    types.SimpleNamespace(hwnd=2, visible=True, cls="SysListView32", text="")]
        self.ck._win = types.SimpleNamespace(child_controls=lambda w: controls)
        self.ck._user = types.SimpleNamespace(GetDlgCtrlID=lambda h: ck.SCRIPTS)
        self.assertEqual(self.ck._control(0, ck.SCRIPTS), 1)
        self.assertEqual(self.ck._control(0, ck.SCRIPTS, cls=ck.LIST), 2)


class YesAndNo(unittest.TestCase):
    """Our CK asks its Yes/No questions in Swedish (Ja, Nej), so AgentCreationKit's press(dialog, "Yes") found no
    button, and Compact Active File Form IDs stopped at its question (G3). Windows numbers those two buttons 6 and 7
    in every language."""

    def setUp(self):
        class CKError(Exception):
            pass

        class CreationKit:
            def __init__(self):
                self.pressed = []

            def press(self, dialog, text, post=False):     # as AgentCreationKit's: by the button's text only
                if text not in buttons[dialog]:
                    raise CKError(f"no {text!r} button")
                self.pressed.append((dialog, text))

        buttons = {1: {"Ja": 106, "Nej": 107}, 2: {"Yes": 206, "No": 207}, 3: {"OK": 306}, 4: {"Spara": 406}}
        self.clicked = []
        numbers = {(1, 6): 106, (1, 7): 107, (2, 6): 206, (2, 7): 207, (4, 6): 406}
        kinds = {406: "Edit"}       # dialog 4's control number 6 is a text box, not a button

        def class_name(h, buffer, size):
            buffer.value = kinds.get(h, "Button")
            return len(buffer.value)

        user = types.SimpleNamespace(GetDlgItem=lambda dialog, n: numbers.get((dialog, n), 0), GetClassNameW=class_name,
                                     SendMessageW=lambda h, msg, w, l: self.clicked.append(("sent", h, msg)),
                                     PostMessageW=lambda h, msg, w, l: self.clicked.append(("posted", h, msg)))
        session = types.SimpleNamespace(CreationKit=CreationKit, CKError=CKError)
        self.kit = ck._our_kit(session, user, lambda h: None)()
        self.CKError = CKError

    def test_yes_and_no_are_found_in_swedish(self):
        self.kit.press(1, "Yes")
        self.kit.press(1, "No", post=True)
        self.assertEqual(self.clicked, [("sent", 106, 0xF5), ("posted", 107, 0xF5)])

    def test_an_english_question_is_answered_by_its_text_as_before(self):
        self.kit.press(2, "Yes")
        self.assertEqual(self.kit.pressed, [(2, "Yes")])
        self.assertEqual(self.clicked, [])

    def test_a_dialog_without_yes_still_says_so(self):
        with self.assertRaises(self.CKError):
            self.kit.press(3, "Yes")

    def test_a_number_6_that_isnt_a_button_is_never_clicked(self):
        with self.assertRaises(self.CKError):
            self.kit.press(4, "Yes")
        self.assertEqual(self.clicked, [])


class PressingOk(unittest.TestCase):
    """place, move, copy and ok all end with this press. It said nothing when the window stayed open."""

    def setUp(self):
        class CreationKit:
            def press(self, dialog, text, post=False):
                pressed.append(text)

            def windows(self, visible_only=True):
                return list(self.open)

            def window(self, title=None, cls=None, visible_only=True):
                return next((w.hwnd for w in self.open if w.title.startswith(title)), None)
        self.pressed = pressed = []
        user = types.SimpleNamespace(IsWindow=lambda h: any(w.hwnd == h for w in self.kit.open), IsWindowVisible=lambda h: 1,
                                     GetDlgItem=lambda dialog, n: 306, PostMessageW=lambda h, *a: self.answered())
        self.kit = ck._our_kit(types.SimpleNamespace(CreationKit=CreationKit, CKError=RuntimeError), user, lambda h: None)()
        self.reference = window("Reference", 60)
        self.kit.open, self.looks = [self.reference], 0
        sleep = mock.patch.object(ck.time, "sleep", side_effect=lambda s: self.passes())
        sleep.start()
        self.addCleanup(sleep.stop)
        self.happens = {}

    def passes(self):
        self.looks += 1
        if self.looks in self.happens:
            self.kit.open = self.happens[self.looks]

    def answered(self):
        self.kit.open = []

    def test_a_window_that_closes_is_right_also_when_it_is_slow(self):
        self.happens = {60: []}
        self.kit.press(60, "OK")
        self.assertEqual(self.looks, 60)

    def test_a_window_that_stays_open_is_a_failure(self):
        with self.assertRaisesRegex(ck.Failed, "'Reference' is still open"):
            self.kit.press(60, "OK")

    def test_the_box_that_keeps_it_open_is_quoted_soon(self):
        """22 Dec 10:53: "Form Editor ID Error" lay open, and the script went on."""
        self.happens = {2: [self.reference, message_box("Form Editor ID Error", "That editor ID is taken.")]}
        with self.assertRaisesRegex(ck.Failed, 'Form Editor ID Error: That editor ID is taken.*answer\\("Form Editor ID Error"'):
            self.kit.press(60, "OK")
        self.assertLess(self.looks, 10)

    def test_without_strict_it_only_presses(self):
        self.kit.strict = False
        self.kit.press(60, "OK", True)
        self.assertLess(self.looks, 30)

    def test_a_rename_is_confirmed_as_before(self):
        self.happens = {2: [self.reference, message_box("Rename Confirmation", "Rename it?", buttons=("&Ja", "N&ej"))]}
        self.kit.press(60, "OK")

    def test_a_box_that_was_open_before_isnt_its_doing(self):
        self.kit.open = [self.reference, CLOSE_ALL]
        self.happens = {2: [CLOSE_ALL]}
        self.kit.press(60, "OK")


if __name__ == "__main__":
    unittest.main()
