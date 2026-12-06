import io
import json
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import cli, config, spriggit  # noqa: E402
from helpers import fake_repo, write, fake_tools_run_on_windows  # noqa: E402


def setUpModule():
    fake_tools_run_on_windows()


# A stand-in for Spriggit.CLI.exe: logs its arguments and folder, writes a fake result.
FAKE = r'''
import json, os, sys
args = sys.argv[1:]
open(LOG, "a").write(json.dumps([os.getcwd(), args]) + "\n")
if args == ["--version"]:
    print("Spriggit.CLI 0.41.0+Branch.main.Sha.5a68e91")
    sys.exit(1)  # the real Spriggit 0.41 ends --version with exit code 1
value = lambda name: args[args.index(name) + 1]
if args[0] == "convert-from-plugin":
    out = value("--OutputPath")
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "RecordData.yaml"), "w").write("from " + os.path.basename(value("--InputPath")))
elif args[0] == "convert-to-plugin":
    open(value("--OutputPath"), "wb").write(b"TES4 rebuilt")
'''


# What Spriggit 0.41 really printed when it failed (shortened; paths made up).
FAIL_OUTPUT = """Spriggit version 0.41.0+Branch.main.Sha.5a68e91
[21:36:27.654 ERR] The settings file in the tool's NuGet package is invalid: Settings file 'DotnetToolSettings.xml' was not found in the package.
[21:42:48.462 ERR]    at Microsoft.Win32.SafeHandles.SafeFileHandle.CreateFile(String fullPath)
[21:42:48.463 ERR] --- End of stack trace from previous location ---
Error:
System.NotSupportedException: Could not locate entry point for: SpriggitMeta { Source = Spriggit.Yaml.0.41.0, Release = SkyrimSE }
   at Spriggit.Engine.Services.Singletons.SpriggitEngine.Serialize() in D:\\a\\SpriggetEngine.cs:line 58
--- End of stack trace from previous location ---
   at Program.<Main>$(String[] args) in D:\\a\\Program.cs:line 20
"""


def fake_spriggit(fail=False):
    folder = tempfile.mkdtemp(prefix="mpm-spriggit-")
    exe = os.path.join(folder, "Spriggit.CLI.exe")
    log = os.path.join(folder, "calls.jsonl")
    write(exe, "#!" + sys.executable + "\n" + f"LOG = {log!r}\n" + FAKE
          + (f"\nsys.stdout.write({FAIL_OUTPUT!r})\nsys.exit(255)\n" if fail else ""))
    os.chmod(exe, os.stat(exe).st_mode | stat.S_IEXEC)
    return exe, log


def calls(log):
    with open(log, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


class ToText(unittest.TestCase):
    def test_passes_the_documented_arguments(self):
        exe, log = fake_spriggit()
        out = os.path.join(tempfile.mkdtemp(), "text")
        spriggit.to_text(exe, "C:/x/Test Book.esp", out)
        cwd, args = calls(log)[-1]
        self.assertEqual(args, ["convert-from-plugin", "--InputPath", "C:/x/Test Book.esp", "--OutputPath", out,
                                "--GameRelease", "SkyrimSE", "--PackageName", "Spriggit.Yaml",
                                "--PackageVersion", "0.41.0"])
        self.assertTrue(os.path.isfile(os.path.join(out, "RecordData.yaml")))

    def test_runs_in_a_scratch_folder(self):
        exe, log = fake_spriggit()
        here = os.getcwd()
        spriggit.to_text(exe, "a.esp", os.path.join(tempfile.mkdtemp(), "t"))
        self.assertNotEqual(os.path.realpath(calls(log)[0][0]), os.path.realpath(here))

    def test_a_relative_path_is_made_whole(self):
        # Spriggit runs in a scratch folder, so "builds\...\x.esp" was looked for there (6 Dec)
        exe, log = fake_spriggit()
        out = os.path.join(tempfile.mkdtemp(), "t")
        spriggit.to_text(exe, os.path.join("builds", "a.esp"), out)
        self.assertEqual(calls(log)[-1][1][2], os.path.join(os.getcwd(), "builds", "a.esp"))
        target = os.path.join(tempfile.mkdtemp(), "b.esp")
        spriggit.to_plugin(exe, "text", target)
        self.assertEqual(calls(log)[-1][1][2], os.path.join(os.getcwd(), "text"))

    def test_never_overwrites_text_without_force(self):
        exe, log = fake_spriggit()
        out = os.path.join(tempfile.mkdtemp(), "text")
        write(os.path.join(out, "RecordData.yaml"), b"keep me")
        with self.assertRaises(FileExistsError):
            spriggit.to_text(exe, "a.esp", out)
        self.assertFalse(os.path.exists(log) and any(c[1][0] == "convert-from-plugin" for c in calls(log)))
        spriggit.to_text(exe, "a.esp", out, force=True)

    def test_an_empty_folder_is_not_overwriting(self):
        exe, _ = fake_spriggit()
        spriggit.to_text(exe, "a.esp", tempfile.mkdtemp())

    def test_a_failure_shows_spriggits_own_reason(self):
        exe, _ = fake_spriggit(fail=True)
        with self.assertRaises(RuntimeError) as caught:
            spriggit.to_plugin(exe, "x", os.path.join(tempfile.mkdtemp(), "a.esp"))
        text = str(caught.exception)
        self.assertIn("Could not locate entry point", text)
        self.assertIn("DotnetToolSettings.xml", text)
        self.assertNotIn("Program.cs", text)
        self.assertNotIn("SafeFileHandle", text)
        self.assertNotIn("End of stack trace", text)


class PackageVersion(unittest.TestCase):
    def test_read_from_spriggit_itself(self):
        exe, _ = fake_spriggit()
        self.assertEqual(spriggit.package_version(exe), "0.41.0")

    def test_no_version_in_the_answer(self):
        folder = tempfile.mkdtemp()
        exe = os.path.join(folder, "Spriggit.CLI.exe")
        write(exe, "#!" + sys.executable + "\nprint('hello')\n")
        os.chmod(exe, os.stat(exe).st_mode | stat.S_IEXEC)
        with self.assertRaises(RuntimeError):
            spriggit.package_version(exe)


class ToPlugin(unittest.TestCase):
    def test_builds_a_plugin(self):
        exe, log = fake_spriggit()
        target = os.path.join(tempfile.mkdtemp(), "Rebuilt.esp")
        spriggit.to_plugin(exe, "C:/text/Test Book.esp", target)
        self.assertEqual(calls(log)[0][1], ["convert-to-plugin", "--InputPath", "C:/text/Test Book.esp",
                                            "--OutputPath", target])
        with open(target, "rb") as f:
            self.assertEqual(f.read(), b"TES4 rebuilt")

    def test_never_overwrites_without_force(self):
        exe, _ = fake_spriggit()
        target = os.path.join(tempfile.mkdtemp(), "Rebuilt.esp")
        write(target, b"keep me")
        with self.assertRaises(FileExistsError):
            spriggit.to_plugin(exe, "x", target)
        spriggit.to_plugin(exe, "x", target, force=True)


class Save(unittest.TestCase):
    def test_saves_every_plugin_of_a_mod_into_source(self):
        exe, log = fake_spriggit()
        root = fake_repo()
        made = spriggit.save(exe, os.path.join(root, "book"))
        self.assertEqual(calls(log)[0][1], ["--version"])  # asked once, not once per plugin
        target = os.path.join(root, "book", "source", "spriggit", "Test Book.esp")
        self.assertEqual(made, [target])
        with open(os.path.join(target, "RecordData.yaml"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "from Test Book.esp")

    def test_never_overwrites_saved_text_without_force(self):
        exe, log = fake_spriggit()
        root = fake_repo()
        book = os.path.join(root, "book")
        target = os.path.join(book, "source", "spriggit", "Test Book.esp", "RecordData.yaml")
        write(target, b"keep me")
        with self.assertRaises(FileExistsError) as caught:
            spriggit.save(exe, book)
        self.assertIn("--force", str(caught.exception))
        with open(target, "rb") as f:
            self.assertEqual(f.read(), b"keep me")
        spriggit.save(exe, book, force=True)
        with open(target, encoding="utf-8") as f:
            self.assertEqual(f.read(), "from Test Book.esp")

    def test_a_mod_without_plugins(self):
        exe, _ = fake_spriggit()
        root = fake_repo()
        os.remove(os.path.join(root, "book", "mod", "Test Book.esp"))
        self.assertEqual(spriggit.save(exe, os.path.join(root, "book")), [])


class Command(unittest.TestCase):
    def run_cli(self, exe, *argv):
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=config.Config(spriggit=exe)), redirect_stdout(buf):
            code = cli.main(["spriggit", *argv])
        return code, buf.getvalue()

    def test_save(self):
        exe, _ = fake_spriggit()
        root = fake_repo()
        code, text = self.run_cli(exe, "save", os.path.join(root, "book"))
        self.assertEqual(code, 0, text)
        self.assertIn("Test Book.esp", text)

    def test_save_a_mod_by_its_name_with_mods_repo_set(self):
        exe, _ = fake_spriggit()
        root = fake_repo()
        buf = io.StringIO()
        cfg = config.Config(spriggit=exe, mods_repo=root)
        with mock.patch.object(config, "load", return_value=cfg), redirect_stdout(buf):
            code = cli.main(["spriggit", "save", "book"])
        self.assertEqual(code, 0, buf.getvalue())
        self.assertTrue(os.path.isdir(os.path.join(root, "book", "source", "spriggit", "Test Book.esp")))

    def test_save_refuses_a_folder_that_isnt_a_mod(self):
        exe, _ = fake_spriggit()
        code, text = self.run_cli(exe, "save", tempfile.mkdtemp())
        self.assertEqual(code, 2, text)
        self.assertIn("Refused:", text)

    def test_save_refuses_to_overwrite_and_says_so(self):
        exe, _ = fake_spriggit()
        root = fake_repo()
        book = os.path.join(root, "book")
        self.assertEqual(self.run_cli(exe, "save", book)[0], 0)
        code, text = self.run_cli(exe, "save", book)
        self.assertEqual(code, 2, text)
        self.assertIn("Refused", text)
        code, text = self.run_cli(exe, "save", book, "--force")
        self.assertEqual(code, 0, text)

    def test_to_text_refuses_to_overwrite(self):
        exe, _ = fake_spriggit()
        out = tempfile.mkdtemp()
        write(os.path.join(out, "RecordData.yaml"), b"keep me")
        code, text = self.run_cli(exe, "to-text", "a.esp", "--out", out)
        self.assertEqual(code, 2, text)
        self.assertEqual(self.run_cli(exe, "to-text", "a.esp", "--out", out, "--force")[0], 0)

    def test_without_spriggit(self):
        code, text = self.run_cli("", "save", tempfile.mkdtemp())
        self.assertEqual(code, 2)
        self.assertIn("Refused:", text)
        self.assertIn("spriggit", text.lower())


if __name__ == "__main__":
    unittest.main()
