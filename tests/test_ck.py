"""mpm ck: a script drives the open Creation Kit, and the kit opens and closes it.

No Creation Kit here: a pretend one stands in (its windows, and what was asked of it). What the words do to the
real windows was tried on the PC; here it is the rules around them: the lock, our plugins only, nothing unsaved lost.
"""
import io
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import ck, config, lock, mo2sync  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

PLUGIN = "Moth Priest - Main Quest.esp"


class Kit:
    """AgentCreationKit's CreationKit, as far as these tests need it."""

    def __init__(self, title):
        self.title, self.closed, self.asked = title, False, []

    def windows(self, visible_only=True):
        return [types.SimpleNamespace(title="Cell View", hwnd=2, cls="#32770", controls=[])]

    def window(self, title=None, cls=None, visible_only=True):
        return None

    def close(self, force=False):
        self.closed = True

    def menu(self, path):
        self.asked.append(path)


class Base(unittest.TestCase):
    def setUp(self):
        self.lock_dir = tempfile.mkdtemp()
        self.ledger = lock.Ledger(self.lock_dir)
        self.cfg = config.Config(lock_dir=self.lock_dir, builds=tempfile.mkdtemp())
        self.kit = Kit(f"Creation Kit - [{PLUGIN}]")
        self.ck = ck.Ck.__new__(ck.Ck)      # without its windows
        self.ck._kit, self.ck._cfg, self.ck._say, self.ck._made, self.ck._start, self.ck._out = self.kit, self.cfg, print, [], 0, ""
        self.ck.picture = mock.Mock(side_effect=ck.Refused("a picture needs Pillow"))

    def run_ck(self, *argv, script="", running=True):
        return run_mpm(["ck", *argv], self.cfg, mock.patch.object(sys, "stdin", io.StringIO(script)),
                       mock.patch.object(ck, "attach", lambda cfg, say=print, out="": self.ck if running else None),
                       mock.patch.object(ck.time, "sleep"),
                       mock.patch.object(ck.lock, "programs_running", lambda kind: running and not self.kit.closed))

    def take(self, owner="tester", runs="ck"):
        self.ledger.take(owner, runs, pid=os.getpid())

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

    def test_words_are_listed_without_the_inner_ones(self):
        code, said = self.run_ck("--words")
        self.assertEqual(code, 0)
        self.assertIn("  stages()   The stages", said)
        for inner in ck.NOT_WORDS:
            self.assertNotIn(f"  {inner}(", said)
        self.assertEqual(set(self.ck.words()), {line.split("(")[0].strip() for line in said.splitlines()})


class Saving(Base):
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

    def test_saves_our_plugin_and_waits_for_the_file(self):
        self.kit.menu = lambda path: write(self.path, "TES4 and more")
        code, said = self.run_ck("-", script="save()")
        self.assertEqual(code, 0, said)
        self.assertIn(f"saved {PLUGIN}: 13 bytes", said)

    def test_another_authors_plugin_is_never_saved(self):
        write(os.path.join(self.instance, "mods", "Other", "Other.esp"), "TES4")
        self.kit.title = "Creation Kit - [Other.esp]*"
        code, said = self.run_ck("-", script="save()")
        self.assertEqual(code, 2)
        self.assertIn("isn't one of our plugins", said)
        self.assertEqual(self.kit.asked, [])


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

    def test_another_persons_creation_kit_is_not_closed(self):
        code, said = self.run_ck("--stop", "--owner", "tester")     # nobody has the lock: opened by hand
        self.assertEqual(code, 2)
        self.take("somebody")
        code, said = self.run_ck("--stop", "--discard", "--owner", "tester")
        self.assertEqual(code, 2)
        self.assertFalse(self.kit.closed)
        self.assertEqual(self.holder()["owner"], "somebody")


class Words(Base):
    def test_a_line_that_is_too_long_is_refused_before_anything_is_made(self):
        with self.assertRaisesRegex(ck.Refused, "a line of 151 characters"):
            self.ck.info("Topic", ["x" * 151])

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


if __name__ == "__main__":
    unittest.main()
