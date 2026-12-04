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


if __name__ == "__main__":
    unittest.main()
