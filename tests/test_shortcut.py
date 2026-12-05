import argparse
import io
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, corner, shortcut  # noqa: E402
from mpm.commands import corner as corner_command  # noqa: E402
from helpers import write  # noqa: E402


class Icon(unittest.TestCase):
    def test_an_ico_with_the_moth_pictures(self):
        out = os.path.join(tempfile.mkdtemp(), "moth.ico")
        shortcut.make_icon(corner.ICONS, out)
        with open(out, "rb") as f:
            data = f.read()
        reserved, kind, count = struct.unpack_from("<HHH", data, 0)
        self.assertEqual((reserved, kind, count), (0, 1, len(corner.ICONS)))
        sizes = []
        for n in range(count):
            w, h, _, _, planes, bits, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * n)
            sizes.append(w)
            self.assertEqual(data[offset:offset + 8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(offset + size <= len(data), True)
        self.assertEqual(sorted(sizes), [16, 32, 48])


class Script(unittest.TestCase):
    def test_quotes_are_safe(self):
        text = shortcut.script(r"C:\Users\x\Desktop\Moth window.lnk", r"C:\Py\pythonw.exe",
                               "\"H:\\it's here\\mpm.py\" corner", r"H:\it's here", r"H:\b\moth.ico", "The window")
        self.assertIn("'H:\\it''s here'", text)        # a ' inside a PowerShell '...' is doubled
        self.assertIn("CreateShortcut('C:\\Users\\x\\Desktop\\Moth window.lnk')", text)
        self.assertIn(".Save()", text)


class Make(unittest.TestCase):
    def setUp(self):
        self.desktop = tempfile.mkdtemp(prefix="desk-")
        self.start = tempfile.mkdtemp(prefix="start-")
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")
        self.kit = tempfile.mkdtemp(prefix="mpm-kit-")
        write(os.path.join(self.kit, "mpm.py"), "")
        self.pythonw = os.path.join(tempfile.mkdtemp(prefix="py-"), "pythonw.exe")
        write(self.pythonw, b"")
        self.scripts = []

    def fake_powershell(self, text):
        """Stands in for PowerShell: remembers the script and makes the .lnk files it names."""
        self.scripts.append(text)
        for line in text.splitlines():
            if "CreateShortcut(" in line:
                path = line.split("CreateShortcut('", 1)[1].split("')", 1)[0].replace("''", "'")
                write(path, b"LNK")

    def make(self, force=False):
        return shortcut.make([self.desktop, self.start], self.kit, self.builds, self.pythonw,
                             force=force, powershell=self.fake_powershell)

    def test_makes_both_shortcuts_and_the_icon(self):
        made, kept = self.make()
        self.assertEqual(made, [os.path.join(self.desktop, shortcut.NAME), os.path.join(self.start, shortcut.NAME)])
        self.assertEqual(kept, [])
        self.assertTrue(os.path.isfile(os.path.join(self.builds, shortcut.ICON)))
        [text] = self.scripts
        self.assertIn(self.pythonw.replace("'", "''"), text)
        self.assertIn(os.path.join(self.kit, "mpm.py"), text)
        self.assertIn(" corner", text)

    def test_makes_the_missing_one_and_keeps_the_other(self):
        old = os.path.join(self.start, shortcut.NAME)
        write(old, b"old")
        made, kept = self.make()
        self.assertEqual(made, [os.path.join(self.desktop, shortcut.NAME)])
        self.assertEqual(kept, [old])
        [text] = self.scripts
        self.assertNotIn(self.start, text)                # the one there wasn't touched
        with open(old, "rb") as f:
            self.assertEqual(f.read(), b"old")

    def test_force_replaces_them(self):
        write(os.path.join(self.start, shortcut.NAME), b"old")
        made, kept = self.make(force=True)
        self.assertEqual(len(made), 2)
        self.assertEqual(kept, [])

    def test_all_there_makes_nothing(self):
        for folder in (self.desktop, self.start):
            write(os.path.join(folder, shortcut.NAME), b"old")
        made, kept = self.make()
        self.assertEqual((made, len(kept)), ([], 2))
        self.assertEqual(self.scripts, [])

    def test_no_pythonw(self):
        os.remove(self.pythonw)
        with self.assertRaises(FileNotFoundError):
            self.make()


class Command(unittest.TestCase):
    def run_cmd(self, **kw):
        args = argparse.Namespace(where=None, shortcut=True, force=kw.get("force", False))
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = corner_command.run(args, config.Config(builds=tempfile.mkdtemp()))
        return code, buf.getvalue()

    def test_shortcut_makes_them_and_opens_no_window(self):
        with mock.patch.object(shortcut, "on_windows", return_value=True), \
                mock.patch.object(shortcut, "places", return_value=["D", "S"]), \
                mock.patch.object(shortcut, "make", return_value=(["D\\Moth window.lnk"], ["S\\Moth window.lnk"])) as make, \
                mock.patch.object(corner, "CornerWindow") as window:
            code, text = self.run_cmd()
        self.assertEqual(code, 0, text)
        self.assertIn("made D\\Moth window.lnk", text)
        self.assertIn("kept S\\Moth window.lnk", text)
        self.assertIn("--force", text)                       # says how to replace the one kept
        self.assertFalse(make.call_args.kwargs["force"])
        window.assert_not_called()

    def test_a_copy_that_isnt_set_up_is_named(self):
        with mock.patch.object(shortcut, "on_windows", return_value=True), \
                mock.patch.object(shortcut, "places", return_value=["D"]), \
                mock.patch.object(shortcut, "make", return_value=(["D\\Moth window.lnk"], [])), \
                mock.patch.object(config, "LOCAL_FILE", os.path.join(tempfile.mkdtemp(), "mpm.local.json")):
            code, text = self.run_cmd()
        self.assertEqual(code, 0, text)
        self.assertIn("mpm.local.json", text)
        self.assertIn("this copy", text)

    def test_only_on_windows(self):
        with mock.patch.object(shortcut, "on_windows", return_value=False):
            code, text = self.run_cmd()
        self.assertEqual(code, 2, text)
        self.assertIn("Windows", text)


if __name__ == "__main__":
    unittest.main()
