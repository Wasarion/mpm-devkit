import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import cli, config, papyrus_log  # noqa: E402
from helpers import write  # noqa: E402

# Like the Mod Dev profile's files on the PC (4 Dec 2026): Windows line ends, no [Papyrus] in the custom ini.
CUSTOM = "[General]\r\nsLocalSavePath=__MO_Saves\\\r\nbUseMyGamesDirectory=1\r\n"
SKYRIM = ("[Display]\r\nfGamma=1.0\r\n\r\n[Papyrus]\r\nbEnableLogging=0\r\nbEnableProfiling=0\r\nbEnableTrace=0\r\n"
          "bLoadDebugInformation=0\r\nfPostLoadUpdateTimeMS=2000\r\n")


class Ini(unittest.TestCase):
    def test_adds_the_section_and_keeps_everything_else(self):
        text = papyrus_log.set_values(CUSTOM, "Papyrus", {"bEnableLogging": "1", "bEnableTrace": "1"})
        self.assertTrue(text.startswith(CUSTOM))   # nothing before it changed
        self.assertEqual(text[len(CUSTOM):], "\r\n[Papyrus]\r\nbEnableLogging=1\r\nbEnableTrace=1\r\n")

    def test_changes_keys_in_place(self):
        text = papyrus_log.set_values(SKYRIM, "Papyrus", {"bEnableLogging": "1"})
        self.assertEqual(text, SKYRIM.replace("bEnableLogging=0", "bEnableLogging=1"))

    def test_section_and_key_names_ignore_case(self):
        text = papyrus_log.set_values("[papyrus]\nbenablelogging=0\n", "Papyrus", {"bEnableLogging": "1"})
        self.assertEqual(text, "[papyrus]\nbenablelogging=1\n")

    def test_a_missing_key_goes_at_the_end_of_its_section(self):
        text = papyrus_log.set_values("[Papyrus]\nbEnableLogging=0\n\n[Other]\nx=1\n", "Papyrus",
                                      {"bEnableLogging": "1", "bEnableTrace": "1"})
        self.assertEqual(text, "[Papyrus]\nbEnableLogging=1\nbEnableTrace=1\n\n[Other]\nx=1\n")

    def test_a_file_without_a_last_line_end(self):
        text = papyrus_log.set_values("[General]\nx=1", "Papyrus", {"bEnableLogging": "1"})
        self.assertEqual(text, "[General]\nx=1\n\n[Papyrus]\nbEnableLogging=1\n")

    def test_reads_values(self):
        self.assertEqual(papyrus_log.get_values(SKYRIM, "papyrus"),
                         {"benablelogging": "0", "benableprofiling": "0", "benabletrace": "0",
                          "bloaddebuginformation": "0", "fpostloadupdatetimems": "2000"})


def profile():
    """A Mod Dev profile with its own inis, as on the PC."""
    inst = tempfile.mkdtemp(prefix="mpm-mo2-")
    folder = os.path.join(inst, "profiles", "Mod Dev")
    write(os.path.join(folder, "settings.ini"), "[General]\nLocalSaves=true\nLocalSettings=true\n")
    write(os.path.join(folder, "skyrimcustom.ini"), CUSTOM.encode("cp1252"))
    write(os.path.join(folder, "skyrim.ini"), SKYRIM.encode("cp1252"))
    return folder


def read(path):
    with open(path, "rb") as f:
        return f.read().decode("cp1252")


class Switch(unittest.TestCase):
    def test_on_then_off(self):
        folder = profile()
        self.assertEqual(papyrus_log.state(folder), "off")
        self.assertTrue(papyrus_log.switch(folder, True))
        self.assertEqual(papyrus_log.state(folder), "on")
        custom = read(os.path.join(folder, "skyrimcustom.ini"))
        for key in papyrus_log.KEYS:
            self.assertIn(f"{key}=1\r\n", custom)
        self.assertEqual(read(os.path.join(folder, "skyrim.ini")), SKYRIM)   # never touched
        self.assertTrue(papyrus_log.switch(folder, False))
        self.assertEqual(papyrus_log.state(folder), "off")

    def test_switching_to_what_it_already_is_writes_nothing(self):
        folder = profile()
        path = os.path.join(folder, "skyrimcustom.ini")
        os.utime(path, (1000, 1000))
        self.assertFalse(papyrus_log.switch(folder, False))
        self.assertEqual(os.path.getmtime(path), 1000)

    def test_on_from_skyrim_ini_alone_counts(self):
        folder = profile()
        write(os.path.join(folder, "skyrim.ini"), SKYRIM.replace("=0", "=1").encode("cp1252"))
        self.assertEqual(papyrus_log.state(folder), "on")

    def test_partly_on(self):
        folder = profile()
        write(os.path.join(folder, "skyrimcustom.ini"), (CUSTOM + "[Papyrus]\r\nbEnableLogging=1\r\n").encode("cp1252"))
        self.assertEqual(papyrus_log.state(folder), "partly on")

    def test_refuses_a_profile_without_its_own_inis(self):
        # Then the game's inis are shared with every profile (Step Guide too): never change those.
        folder = profile()
        write(os.path.join(folder, "settings.ini"), "[General]\nLocalSettings=false\n")
        with self.assertRaises(papyrus_log.Refused):
            papyrus_log.switch(folder, True)

    def test_creates_the_custom_ini_if_missing(self):
        folder = profile()
        os.remove(os.path.join(folder, "skyrimcustom.ini"))
        papyrus_log.switch(folder, True)
        self.assertEqual(papyrus_log.state(folder), "on")


class Command(unittest.TestCase):
    def run_cli(self, *argv, running=()):
        folder = profile()
        cfg = config.Config()
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=cfg), \
                mock.patch.object(papyrus_log, "profile_dir", return_value=folder), \
                mock.patch.object(papyrus_log, "running", side_effect=lambda exe: exe in running), \
                redirect_stdout(buf):
            code = cli.main(["papyrus-log", *argv])
        return code, buf.getvalue(), folder

    def test_on(self):
        code, text, folder = self.run_cli("on")
        self.assertEqual(code, 0, text)
        self.assertIn("on", text)
        self.assertEqual(papyrus_log.state(folder), "on")

    def test_status_changes_nothing(self):
        code, text, folder = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("off", text)
        self.assertEqual(read(os.path.join(folder, "skyrimcustom.ini")), CUSTOM)

    def test_refused_while_the_game_runs(self):
        code, text, folder = self.run_cli("on", running=("SkyrimSE.exe",))
        self.assertEqual(code, 2)
        self.assertEqual(papyrus_log.state(folder), "off")


# Lines shaped like the real Papyrus.0.log of 4 Dec 2026 (other mods' noise), plus lines our scripts would write.
NOISE = (
    "[12/04/2026 - 10:22:47PM] Papyrus log opened (PC)\r\n"
    "[12/04/2026 - 10:22:51PM] error: Unable to bind script JaxonzConsolePlugIn to JaxonzEnhGrabUpdateQuest "
    "(10000D62) because their base types do not match\r\n"
    "[12/04/2026 - 10:23:23PM] warning: Variable ::Heimskr_var on script uskpretroactive203script loaded from save "
    "not found within the actual object. This variable will be skipped.\r\n"
)
OURS_ERROR = (
    "[12/04/2026 - 10:24:01PM] error: Cannot call Cast() on a None object, aborting function call\r\n"
    "stack:\r\n"
    "\t[Active effect 1 on  (00000014)].mpm_duskdreamseffect.OnEffectStart() - \"MPM_DuskDreamsEffect.psc\" Line 12\r\n"
)
OURS_TRACE = "[12/04/2026 - 10:24:02PM] MPM_MQ_BookReadScript: the book was read\r\n"
OURS_PLUGIN = ("[12/04/2026 - 10:24:03PM] warning: Property Moth on script Foo attached to "
               "(FE00180A) from Moth Priest - Duskwing Moth.esp cannot be initialized\r\n")
CLOSED = "[12/04/2026 - 10:25:20PM] Log closed\r\n"
LOG = NOISE + OURS_ERROR + OURS_TRACE + OURS_PLUGIN + CLOSED


def mods_repo():
    """A moth-priest-mods clone, shaped like the real one: scripts in source/scripts (and a built copy in mod/)."""
    repo = tempfile.mkdtemp(prefix="mpm-mods-")
    write(os.path.join(repo, "duskwing-moth", "source", "scripts", "MPM_DuskDreamsEffect.psc"), "Scriptname MPM_DuskDreamsEffect\n")
    write(os.path.join(repo, "duskwing-moth", "mod", "Source", "Scripts", "MPM_DuskDreamsEffect.psc"), "x\n")
    write(os.path.join(repo, "main-quest", "source", "scripts", "MPM_MQ_BookReadScript.psc"), "x\n")
    write(os.path.join(repo, ".git", "Other.psc"), "x\n")     # never from inside .git
    return repo


class Show(unittest.TestCase):
    def test_script_names_from_the_mods_repo(self):
        self.assertEqual(papyrus_log.script_names(mods_repo()), {"MPM_DuskDreamsEffect", "MPM_MQ_BookReadScript"})

    def test_entries_keep_their_stack_lines(self):
        entries = papyrus_log.entries(LOG)
        self.assertEqual(len(entries), 7)
        self.assertEqual(entries[3], OURS_ERROR.splitlines())

    def test_only_our_entries(self):
        ours = papyrus_log.ours(LOG, {"MPM_DuskDreamsEffect", "MPM_MQ_BookReadScript"}, ["Moth Priest - *"])
        self.assertEqual(ours, [OURS_ERROR.splitlines(), OURS_TRACE.splitlines(), OURS_PLUGIN.splitlines()])

    def test_script_names_match_whole_words_in_any_case(self):
        # "MPM_Dusk" must not match "MPM_DuskDreamsEffect"; the log writes script names in lower case too.
        self.assertEqual(papyrus_log.ours(LOG, {"MPM_Dusk"}, []), [])
        self.assertEqual(len(papyrus_log.ours(LOG, {"mpm_duskdreamseffect"}, [])), 1)

    def test_without_script_names_only_plugin_names(self):
        self.assertEqual(papyrus_log.ours(LOG, set(), ["Moth Priest - *"]), [OURS_PLUGIN.splitlines()])

    def test_kinds(self):
        kinds = [papyrus_log.kind(e) for e in papyrus_log.entries(LOG)]
        self.assertEqual(kinds, [None, "error", "warning", "error", None, "warning", None])


class ShowCommand(unittest.TestCase):
    def run_show(self, log_text, repo=None, *argv):
        log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")
        if log_text is not None:
            write(log, log_text.encode("cp1252"))
        cfg = config.Config(mods_repo=repo or "")
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=cfg), \
                mock.patch.object(papyrus_log, "log_path", return_value=log), \
                redirect_stdout(buf):
            code = cli.main(["papyrus-log", "show", *argv])
        return code, buf.getvalue()

    def test_shows_ours_and_counts(self):
        code, text = self.run_show(LOG, mods_repo())
        self.assertEqual(code, 1, text)            # one of our lines is an error
        self.assertIn("MPM_DuskDreamsEffect.psc\" Line 12", text)
        self.assertIn("the book was read", text)
        self.assertNotIn("Jaxonz", text)
        self.assertIn("1 error, 1 warning", text)

    def test_nothing_of_ours_is_fine(self):
        code, text = self.run_show(NOISE + CLOSED, mods_repo())
        self.assertEqual(code, 0, text)
        self.assertIn("nothing from our mods", text)

    def test_mods_option_wins_over_the_settings(self):
        code, text = self.run_show(LOG, "/nowhere", "--mods", mods_repo())
        self.assertIn("the book was read", text)

    def test_without_a_mods_repo_it_says_so(self):
        code, text = self.run_show(LOG)
        self.assertIn("plugin names only", text.lower())
        self.assertNotIn("the book was read", text)
        self.assertIn("Moth Priest - Duskwing Moth.esp", text)

    def test_a_mods_folder_that_isnt_there_is_refused(self):
        code, text = self.run_show(LOG, None, "--mods", os.path.join(tempfile.gettempdir(), "no-such-mpm-mods"))
        self.assertEqual(code, 2)

    def test_no_log_yet(self):
        code, text = self.run_show(None, mods_repo())
        self.assertEqual(code, 2)
        self.assertIn("papyrus-log on", text)


class Settings(unittest.TestCase):
    def test_mods_repo_from_the_environment_or_the_file(self):
        folder = tempfile.mkdtemp(prefix="mpm-cfg-")
        path = os.path.join(folder, "mpm.local.json")
        write(path, '{"mods_repo": "from-file"}')
        self.assertEqual(config.load(path, env={}).mods_repo, "from-file")
        self.assertEqual(config.load(path, env={"MPM_MODS_REPO": "from-env"}).mods_repo, "from-env")


if __name__ == "__main__":
    unittest.main()
