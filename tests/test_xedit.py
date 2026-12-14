"""mpm xedit: everything but the real xEdit, which a pretend one stands in for.

The pretend xEdit behaves as SSEEdit 4.1.5f did on a throwaway plugin (4 Dec 2026): its main window, Delphi's
hidden window, Module Selection until OK is pressed, then the script, DONE.txt and its Messages pane.
"""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import cli, config, xedit  # noqa: E402
from mpm import plugin as plugin_reader  # noqa: E402
from helpers import plugin, write  # noqa: E402


def setUpModule():
    """The pretend xEdit answers at once: for this test file, watch() doesn't pace itself as it does
    for the real one (0.3 s between looks, 2 s between reads, 1 s before a close)."""
    patcher = mock.patch.multiple(xedit, LOOK_PAUSE=0.01, READ_PAUSE=0.05, CLOSE_PAUSE=0.01)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


@dataclass
class Button:
    text: str
    hwnd: int = 0
    enabled: bool = True


@dataclass
class Win:
    hwnd: int
    title: str
    cls: str
    buttons: list = field(default_factory=list)
    texts: list = field(default_factory=list)


MAIN = Win(1, "SSEScript 4.1.5f", "TfrmMain")
APP = Win(2, "", "TApplication")
MODULES = Win(3, "Module Selection", "TfrmModuleSelect",
              [Button("&Load", 31), Button("&Save", 32), Button("&Delete", 33), Button("OK", 34)])


class PretendXEdit:
    """ending: 'done' (the script writes DONE.txt), 'script_error', 'never' (hangs), 'exits' (quits early).
    extra: a window to show after Module Selection (an unknown dialog)."""

    def __init__(self, run_dir, ending="done", extra=None, close_saves=True, crash_log=""):
        self.run_dir, self.ending, self.extra, self.close_saves = run_dir, ending, extra, close_saves
        self.crash_log = crash_log      # where to write an SSEEditException.log once xEdit is running
        self.is_alive, self.loaded = True, False
        self.clicked, self.closed, self.killed = [], [], False
        self.text = "Background Loader: finished\n"

    def alive(self):
        return self.is_alive

    def windows(self):
        if self.crash_log and not os.path.exists(self.crash_log):
            text = (" *** Application started *** \nComputer: MYPC\nUser: someone\n"
                    'Message: Module "a.esp" requires master "b.esm" which can not be found\n')
            write(self.crash_log, b"\xff\xfe" + text.encode("utf-16-le"))
        if not self.loaded:
            return [MAIN, APP, MODULES]
        if self.extra:
            return [MAIN, APP, self.extra]
        if self.ending == "done":
            write(os.path.join(self.run_dir, "DONE.txt"), "ok")
        elif self.ending == "script_error":
            self.text += 'Exception in unit  line -1: boom\nAborted: Applying script "x"\n'
        elif self.ending == "exits":
            self.is_alive = False
        return [MAIN, APP]

    def click(self, button):
        self.clicked.append(button.text)
        if button.text == "OK":
            self.loaded = True

    def close(self, hwnd):
        self.closed.append(hwnd)
        if self.close_saves:
            self.is_alive = False

    def kill(self):
        self.killed, self.is_alive = True, False

    def messages(self, hwnd):
        return self.text

    def screenshot(self, hwnd):
        return b"BM picture"


def new_run(save=False):
    run_dir = tempfile.mkdtemp(prefix="mpm-xedit-test-")
    return xedit.Report("check_errors", "Moth Priest - Test.esp", save, run_dir)


class Runs(unittest.TestCase):
    def watch(self, fake, report, timeout=20, log=""):
        return xedit.watch(fake, report, xedit.load_rules(), timeout, log)

    def test_read_only_run_is_killed_never_closed(self):
        # In script mode xEdit saves changed plugins on a normal close, without asking.
        report = new_run()
        fake = PretendXEdit(report.run_dir)
        report = self.watch(fake, report)
        self.assertEqual(report.outcome, "done")
        self.assertTrue(fake.killed)
        self.assertEqual(fake.closed, [])
        self.assertEqual(fake.clicked, ["OK"])     # Module Selection's OK, nothing else

    def test_save_run_closes_the_window_so_xedit_saves(self):
        report = new_run(save=True)
        fake = PretendXEdit(report.run_dir)
        report = self.watch(fake, report)
        self.assertEqual(report.outcome, "done")
        self.assertEqual(fake.closed, [MAIN.hwnd])
        self.assertFalse(fake.killed)

    def test_unknown_dialog_is_captured_never_clicked_and_the_run_stops(self):
        dialog = Win(9, "Save changed files?", "TfrmFileSelect", [Button("OK", 91), Button("Cancel", 92)],
                     ["Moth Priest - Test.esp"])
        report = new_run()
        fake = PretendXEdit(report.run_dir, extra=dialog)
        report = self.watch(fake, report)
        self.assertEqual(report.outcome, "unknown_dialog")
        self.assertEqual(fake.clicked, ["OK"])     # only Module Selection's
        self.assertTrue(fake.killed)
        self.assertTrue(os.path.isfile(os.path.join(report.run_dir, "unknown_1.json")))
        self.assertTrue(os.path.isfile(os.path.join(report.run_dir, "unknown_1.bmp")))
        self.assertIn("Save changed files?", report.detail)

    def test_unknown_dialog_in_a_save_run_also_stops_it(self):
        report = new_run(save=True)
        fake = PretendXEdit(report.run_dir, extra=Win(9, "Warning", "TMessageForm", [Button("Yes")]))
        self.assertEqual(self.watch(fake, report).outcome, "unknown_dialog")
        self.assertEqual(fake.closed, [])
        self.assertTrue(fake.killed)

    def test_script_error_from_the_messages_pane(self):
        report = new_run()
        fake = PretendXEdit(report.run_dir, ending="script_error")
        report = self.watch(fake, report)
        self.assertEqual(report.outcome, "script_error")
        self.assertIn("Aborted", report.detail)
        self.assertTrue(fake.killed)

    def test_timeout_stops_xedit(self):
        report = new_run()
        fake = PretendXEdit(report.run_dir, ending="never")
        report = self.watch(fake, report, timeout=0.5)
        self.assertEqual(report.outcome, "timeout")
        self.assertTrue(fake.killed)

    def test_xedit_ending_before_the_script_is_done(self):
        report = new_run()
        report = self.watch(PretendXEdit(report.run_dir, ending="exits"), report)
        self.assertEqual(report.outcome, "exited")

    def test_xedit_exception_log_stops_the_run_and_shows_only_the_message(self):
        report = new_run()
        log = os.path.join(tempfile.mkdtemp(), "SSEEditException.log")
        fake = PretendXEdit(report.run_dir, ending="never", crash_log=log)
        report = self.watch(fake, report, log=log)
        self.assertEqual(report.outcome, "xedit_error")
        self.assertEqual(report.detail, 'Module "a.esp" requires master "b.esm" which can not be found')
        self.assertTrue(fake.killed)

    def test_an_old_exception_log_is_ignored(self):
        log = os.path.join(tempfile.mkdtemp(), "SSEEditException.log")
        write(log, "Message: from yesterday\n")
        os.utime(log, (1000, 1000))
        self.assertIsNone(xedit.exception_message(log, since=2000))

    def test_report_lists_what_the_script_wrote(self):
        report = new_run()
        write(os.path.join(report.run_dir, "errors.txt"), "Checked 3 records, 0 with errors")
        report = self.watch(PretendXEdit(report.run_dir), report)
        self.assertEqual(report.outputs, ["errors.txt"])
        self.assertTrue(os.path.isfile(os.path.join(report.run_dir, "report.json")))


class Rules(unittest.TestCase):
    def setUp(self):
        self.rules = xedit.load_rules()

    def rule_for(self, window, save=False):
        return next((r for r in self.rules if r.applies(save) and r.matches(window)), None)

    def test_the_windows_seen_on_4_1_5f_are_known(self):
        self.assertEqual(self.rule_for(MAIN).action, "main")
        self.assertEqual(self.rule_for(APP).action, "ignore")
        self.assertEqual(self.rule_for(MODULES).action, "click:OK")
        running = Win(1, '[Applying script "mpm_check_errors"] Elapsed Time: 00:00', "TfrmMain", [Button("Cancel")])
        self.assertEqual(self.rule_for(running).action, "main")

    def test_a_look_alike_with_other_buttons_is_unknown(self):
        self.assertIsNone(self.rule_for(Win(3, "Module Selection", "TfrmModuleSelect", [Button("Yes")])))
        self.assertIsNone(self.rule_for(Win(3, "Module Selection", "TMessageForm", MODULES.buttons)))

    def test_no_rule_ever_clicks_a_save_button(self):
        for rule in self.rules:
            self.assertNotIn("save", rule.action.lower())

    def test_when(self):
        rule = xedit.Rule("x", "x", "ignore", when="save")
        self.assertTrue(rule.applies(True))
        self.assertFalse(rule.applies(False))


class Parts(unittest.TestCase):
    def test_script_template(self):
        text = xedit.render_script("T='{{TARGET}}'; O='{{OUT}}'; R='{{RECORDS}}'", "A.esp", "C:\\run",
                                   {"RECORDS": "x,y"})
        self.assertEqual(text, "T='A.esp'; O='C:\\run\\'; R='x,y'")

    def test_script_template_refuses_quotes_and_missing_params(self):
        with self.assertRaises(ValueError):
            xedit.render_script("'{{TARGET}}'", "it's.esp", "C:\\run", {})
        with self.assertRaises(ValueError):
            xedit.render_script("'{{RECORDS}}'", "a.esp", "C:\\run", {})

    def test_bundled_check_errors_script(self):
        name, template = xedit.script_template("check_errors")
        self.assertEqual(name, "check_errors")
        text = xedit.render_script(template, "Moth Priest - Test.esp", "C:\\run", {})
        self.assertIn("TargetFile = 'Moth Priest - Test.esp'", text)
        self.assertIn("DONE.txt", text)
        self.assertNotIn("{{", text)

    def test_plugin_list_has_only_the_target_and_its_masters(self):
        self.assertEqual(xedit.plugin_list(["Skyrim.esm", "Update.esm"], "Moth Priest - Test.esp").splitlines()[1:],
                         ["*Skyrim.esm", "*Update.esm", "*Moth Priest - Test.esp"])

    def test_xedit_command_line(self):
        args = xedit.xedit_args("C:\\run\\plugins.txt", "C:\\run\\mpm_check_errors.pas", "C:\\run")
        self.assertIn("-IKnowWhatImDoing", args)
        self.assertIn("-P:C:\\run\\plugins.txt", args)
        self.assertIn("-script:C:\\run\\mpm_check_errors.pas", args)   # a full path: nothing in Edit Scripts
        self.assertFalse(any(a.lower() in ("-autoload", "-autoexit") for a in args))   # ignored in script mode

    def test_mo2_command_uses_the_mod_dev_profile(self):
        cmd = xedit.mo2_command("M:\\MO2\\ModOrganizer.exe", "Skyrim Special Edition", "X:\\SSEEdit.exe", ["-a", "-b"])
        self.assertEqual(cmd[:6], ["M:\\MO2\\ModOrganizer.exe", "-i", "Skyrim Special Edition", "-p", "Mod Dev", "run"])
        self.assertEqual(cmd[-1], "X:\\SSEEdit.exe")

    def test_messages(self):
        self.assertEqual(xedit.messages_outcome('Aborted: Applying script "x"'), "script_error")
        self.assertEqual(xedit.messages_outcome("Error saving Moth Priest - Test.esp"), "save_error")
        self.assertIsNone(xedit.messages_outcome('Done: Applying script "x"'))

    def test_save_is_refused_while_the_game_or_the_ck_runs(self):
        self.assertIn("game", xedit.save_blocker(lambda exe: [1] if exe == "SkyrimSE.exe" else []))
        self.assertIn("Creation Kit", xedit.save_blocker(lambda exe: [1] if exe == "CreationKit.exe" else []))
        self.assertEqual(xedit.save_blocker(lambda exe: []), "")

    def test_refused_while_mo2_is_open(self):
        # An open MO2 takes over the start and could use the profile it has open, not Mod Dev.
        self.assertIn("MO2 is open", xedit.mo2_blocker(lambda exe: [1] if exe == "ModOrganizer.exe" else []))
        self.assertEqual(xedit.mo2_blocker(lambda exe: []), "")


def fake_mo2():
    """An MO2 instance with a Mod Dev profile, two mods and a game Data folder."""
    root = tempfile.mkdtemp(prefix="mpm-mo2-")
    inst, game = os.path.join(root, "instance"), os.path.join(root, "game")
    write(os.path.join(inst, "profiles", "Mod Dev", "modlist.txt"),
          "# comment\n+Moth Priest - Test (new)\n+Moth Priest - Test (old)\n-Disabled Mod\n")
    write(os.path.join(inst, "mods", "Moth Priest - Test (new)", "Moth Priest - Test.esp"), b"new")
    write(os.path.join(inst, "mods", "Moth Priest - Test (old)", "Moth Priest - Test.esp"), b"old")
    write(os.path.join(inst, "mods", "Disabled Mod", "Other.esp"), b"x")
    write(os.path.join(game, "Data", "Skyrim.esm"), b"x")
    return xedit.Profile(inst, game)


class ModDev(unittest.TestCase):
    def test_finds_the_winning_copy(self):
        profile = fake_mo2()
        self.assertIn("(new)", xedit.check_target("Moth Priest - Test.esp", ["Moth Priest - *"], profile))
        write(os.path.join(profile.instance_dir, "overwrite", "Moth Priest - Test.esp"), b"ow")
        self.assertIn("overwrite", profile.find("Moth Priest - Test.esp"))

    def test_refuses_another_authors_plugin(self):
        with self.assertRaises(xedit.Refused):
            xedit.check_target("Other.esp", ["Moth Priest - *"], fake_mo2())

    def test_refuses_bethesdas_masters_whatever_the_patterns(self):
        with self.assertRaises(xedit.Refused):
            xedit.check_target("Skyrim.esm", ["*"], fake_mo2())

    def test_refuses_a_path_or_a_plugin_not_in_the_profile(self):
        with self.assertRaises(xedit.Refused):
            xedit.check_target("C:\\x\\Moth Priest - Test.esp", ["Moth Priest - *"], fake_mo2())
        with self.assertRaises(xedit.Refused):
            xedit.check_target("Moth Priest - Missing.esp", ["Moth Priest - *"], fake_mo2())

    def test_refuses_without_the_mod_dev_profile(self):
        profile = xedit.Profile(tempfile.mkdtemp(), tempfile.mkdtemp())
        with self.assertRaises(xedit.Refused):
            xedit.check_target("Moth Priest - Test.esp", ["Moth Priest - *"], profile)

    def test_a_save_needs_a_mod_on_in_mod_dev_alone(self):
        profile = fake_mo2()
        path = xedit.check_target("Moth Priest - Test.esp", ["Moth Priest - *"], profile)
        xedit.check_save(path, profile)                     # on in Mod Dev only: fine
        write(os.path.join(profile.instance_dir, "profiles", "Step Guide 3.0", "modlist.txt"),
              "+Moth Priest - Test (new)\n")
        with self.assertRaises(xedit.Refused) as e:
            xedit.check_save(path, profile)
        self.assertIn("Step Guide 3.0", str(e.exception))

    def test_a_save_refuses_a_copy_in_overwrite_or_the_game_folder(self):
        profile = fake_mo2()
        write(os.path.join(profile.instance_dir, "overwrite", "Moth Priest - Test.esp"), b"ow")
        path = xedit.check_target("Moth Priest - Test.esp", ["Moth Priest - *"], profile)
        with self.assertRaises(xedit.Refused):
            xedit.check_save(path, profile)
        with self.assertRaises(xedit.Refused):
            xedit.check_save(os.path.join(profile.game_dir, "Data", "Moth Priest - Test.esp"), profile)

    def test_masters_from_disabled_mods_are_missing(self):
        self.assertEqual(xedit.missing_masters(["Skyrim.esm", "Other.esp"], fake_mo2()), ["Other.esp"])


def is_light(path):
    with open(path, "rb") as f:
        return plugin_reader.read(f.read()).light


class LightFlag(unittest.TestCase):
    """xEdit's scripts didn't work on our light plugin in Main Quest B2: a --save run clears its ESL flag
    (TES4 flag 0x200) before xEdit starts and always sets it back afterwards."""

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="mpm-light-")
        self.esp = os.path.join(self.folder, "Moth Priest - Test.esp")
        self.before = plugin(light=True, own_ids=(0x800, 0x801), next_id=0x802)
        write(self.esp, self.before)
        self.run_dir = tempfile.mkdtemp(prefix="mpm-xedit-test-")

    def test_cleared_during_the_run_and_set_back_after(self):
        with xedit.light_flag_off(self.esp, self.run_dir) as cleared:
            self.assertTrue(cleared)
            self.assertFalse(is_light(self.esp))
        self.assertTrue(is_light(self.esp))
        with open(self.esp, "rb") as f:
            self.assertEqual(f.read(), self.before)

    def test_what_xedit_saved_is_kept_with_the_flag_back(self):
        saved = plugin(own_ids=(0x800, 0x801, 0x802), next_id=0x803)       # xEdit's save: no ESL flag
        with xedit.light_flag_off(self.esp, self.run_dir):
            write(self.esp, saved)
        with open(self.esp, "rb") as f:
            info = plugin_reader.read(f.read())
        self.assertTrue(info.light)
        self.assertEqual(info.own_ids, [0x800, 0x801, 0x802])

    def test_set_back_when_the_run_fails(self):
        with self.assertRaises(RuntimeError):
            with xedit.light_flag_off(self.esp, self.run_dir):
                raise RuntimeError("xEdit crashed")
        self.assertTrue(is_light(self.esp))

    def test_a_broken_save_brings_back_the_plugin_as_it_was(self):
        with xedit.light_flag_off(self.esp, self.run_dir):
            write(self.esp, b"half written")
        with open(self.esp, "rb") as f:
            self.assertEqual(f.read(), self.before)

    def test_a_copy_of_the_plugin_is_kept_in_the_run_folder(self):
        with xedit.light_flag_off(self.esp, self.run_dir):
            pass
        kept = os.path.join(self.run_dir, xedit.BEFORE_DIR, "Moth Priest - Test.esp")
        with open(kept, "rb") as f:
            self.assertEqual(f.read(), self.before)
        self.assertIn(xedit.BEFORE_DIR, xedit.OUR_FILES)       # not listed as the script's output

    def test_a_full_plugin_is_left_alone(self):
        full = plugin(own_ids=(0x800,))
        write(self.esp, full)
        with xedit.light_flag_off(self.esp, self.run_dir) as cleared:
            self.assertFalse(cleared)
        with open(self.esp, "rb") as f:
            self.assertEqual(f.read(), full)
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, xedit.BEFORE_DIR)))

    def test_set_light_flag_on_a_copy_saved_elsewhere(self):
        # If xEdit's save lands somewhere else (MO2's overwrite folder), that copy gets the flag too.
        other = os.path.join(self.folder, "overwrite", "Moth Priest - Test.esp")
        write(other, plugin(own_ids=(0x800,)))
        self.assertTrue(xedit.set_light_flag(other))
        self.assertTrue(is_light(other))
        self.assertFalse(xedit.set_light_flag(other))          # already light: nothing written
        write(other, b"not a plugin")
        self.assertFalse(xedit.set_light_flag(other))

    def test_only_the_flag_byte_changes(self):
        with xedit.light_flag_off(self.esp, self.run_dir):
            with open(self.esp, "rb") as f:
                during = f.read()
        changed = [i for i in range(len(self.before)) if during[i] != self.before[i]]
        self.assertEqual(changed, [9])      # TES4 flags start at byte 8; 0x200 is in the second byte


class LightFlagCommand(unittest.TestCase):
    """py mpm.py xedit <script> <light plugin> --save, with a pretend xEdit."""

    def setUp(self):
        root = tempfile.mkdtemp(prefix="mpm-xedit-cmd-")
        self.inst, game = os.path.join(root, "instance"), os.path.join(root, "game")
        write(os.path.join(self.inst, "profiles", "Mod Dev", "modlist.txt"), "+[WIP] Test\n")
        self.esp = os.path.join(self.inst, "mods", "[WIP] Test", "Moth Priest - Test.esp")
        write(self.esp, plugin(light=True, own_ids=(0x800,), next_id=0x801))
        write(os.path.join(game, "Data", "Skyrim.esm"), b"x")
        for exe in ("SSEEdit.exe", "ModOrganizer.exe"):
            write(os.path.join(root, exe), b"")
        self.out = os.path.join(root, "runs")
        self.cfg = config.Config(xedit=os.path.join(root, "SSEEdit.exe"), mo2=os.path.join(root, "ModOrganizer.exe"),
                                 game_dir=game)
        self.light_during_run = []

    def start(self, ending, saves):
        def start(command):
            run_dir = os.path.join(self.out, os.listdir(self.out)[0])
            fake = PretendXEdit(run_dir, ending=ending)
            self.light_during_run.append(is_light(self.esp))
            closing = fake.close

            def close(hwnd):                # xEdit's save: what the script made, without the ESL flag
                if saves:
                    write(self.esp, plugin(own_ids=(0x800, 0x801), next_id=0x802))
                closing(hwnd)
            fake.close = close
            return fake
        return start

    def run_cli(self, ending="done", saves=True):
        windows = mock.Mock(start=self.start(ending, saves))
        buf = io.StringIO()
        import mpm
        with redirect_stdout(buf), mock.patch.object(config, "load", return_value=self.cfg), \
                mock.patch.object(xedit, "instance_dir", return_value=self.inst), \
                mock.patch("platform.system", return_value="Windows"), \
                mock.patch("mpm.programs.running", return_value=False), \
                mock.patch.object(mpm, "xedit_windows", windows, create=True), \
                mock.patch.dict(sys.modules, {"mpm.xedit_windows": windows}):
            code = cli.main(["xedit", "check_errors", "Moth Priest - Test.esp", "--save", "--out", self.out,
                             "--timeout", "20"])
        return code, buf.getvalue()

    def test_flag_cleared_for_the_run_and_set_back_in_what_xedit_saved(self):
        code, text = self.run_cli()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.light_during_run, [False])
        with open(self.esp, "rb") as f:
            info = plugin_reader.read(f.read())
        self.assertTrue(info.light)
        self.assertEqual(info.own_ids, [0x800, 0x801])          # xEdit's work is kept
        self.assertIn("ESL flag", text)

    def test_set_back_when_the_script_fails(self):
        code, text = self.run_cli(ending="script_error", saves=False)
        self.assertEqual(code, 1, text)
        self.assertEqual(self.light_during_run, [False])
        self.assertTrue(is_light(self.esp))

    def test_refused_while_another_session_has_the_lock(self):
        from mpm import lock
        self.cfg.lock_dir = tempfile.mkdtemp(prefix="mpm-xedit-lock-")
        lock.Ledger(self.cfg.lock_dir).take("dusk-wing session", "game", pid=os.getpid())
        code, text = self.run_cli()
        self.assertEqual(code, 2, text)
        self.assertIn("Refused: dusk-wing session has it for the game", text)
        self.assertEqual(self.light_during_run, [])             # xEdit never started

    def test_holds_the_lock_while_xedit_runs_and_releases_it(self):
        from mpm import lock
        self.cfg.lock_dir = tempfile.mkdtemp(prefix="mpm-xedit-lock-")
        ledger = lock.Ledger(self.cfg.lock_dir)
        during = []
        start = self.start("done", True)

        def start_and_look(command):
            during.append(ledger.status()["holder"])
            return start(command)
        self.start = lambda ending, saves: start_and_look
        code, text = self.run_cli()
        self.assertEqual(code, 0, text)
        self.assertEqual((during[0]["owner"], during[0]["runs"], during[0]["pid"]),
                         (lock.default_owner("mpm xedit"), "xedit", os.getpid()))    # a name of this run's own
        self.assertIsNone(ledger.status()["holder"])


class Command(unittest.TestCase):
    def test_refused_without_settings(self):
        buf = io.StringIO()
        with redirect_stdout(buf), mock.patch.object(config, "load", return_value=config.Config()):
            code = cli.main(["xedit", "check_errors", "Moth Priest - Test.esp"])
        self.assertEqual(code, 2)
        self.assertIn("Refused", buf.getvalue())

    def test_settings_have_safe_defaults(self):
        cfg = config.load(os.path.join(tempfile.mkdtemp(), "none.json"), env={})
        self.assertEqual(cfg.own_plugins, ["Moth Priest - *"])
        self.assertEqual(cfg.mo2_instance, "Skyrim Special Edition")


if __name__ == "__main__":
    unittest.main()
