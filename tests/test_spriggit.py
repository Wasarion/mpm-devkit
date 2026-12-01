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
from helpers import fake_repo, write  # noqa: E402

# A stand-in for Spriggit.CLI.exe: logs its arguments and folder, writes a fake result.
FAKE = r'''
import json, os, sys
args = sys.argv[1:]
open(LOG, "a").write(json.dumps([os.getcwd(), args]) + "\n")
value = lambda name: args[args.index(name) + 1]
if args[0] == "convert-from-plugin":
    out = value("--OutputPath")
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "RecordData.yaml"), "w").write("from " + os.path.basename(value("--InputPath")))
elif args[0] == "convert-to-plugin":
    open(value("--OutputPath"), "wb").write(b"TES4 rebuilt")
'''


def fake_spriggit(fail=False):
    folder = tempfile.mkdtemp(prefix="mpm-spriggit-")
    exe = os.path.join(folder, "Spriggit.CLI.exe")
    log = os.path.join(folder, "calls.jsonl")
    write(exe, "#!" + sys.executable + "\n" + f"LOG = {log!r}\n" + FAKE + ("\nsys.exit(3)\n" if fail else ""))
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
        cwd, args = calls(log)[0]
        self.assertEqual(args, ["convert-from-plugin", "--InputPath", "C:/x/Test Book.esp", "--OutputPath", out,
                                "--GameRelease", "SkyrimSE", "--PackageName", "Spriggit.Yaml"])
        self.assertTrue(os.path.isfile(os.path.join(out, "RecordData.yaml")))

    def test_runs_in_a_scratch_folder(self):
        exe, log = fake_spriggit()
        here = os.getcwd()
        spriggit.to_text(exe, "a.esp", os.path.join(tempfile.mkdtemp(), "t"))
        self.assertNotEqual(os.path.realpath(calls(log)[0][0]), os.path.realpath(here))

    def test_a_failure_is_reported(self):
        exe, _ = fake_spriggit(fail=True)
        with self.assertRaises(RuntimeError):
            spriggit.to_text(exe, "a.esp", os.path.join(tempfile.mkdtemp(), "t"))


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
        exe, _ = fake_spriggit()
        root = fake_repo()
        made = spriggit.save(exe, os.path.join(root, "book"))
        target = os.path.join(root, "book", "source", "spriggit", "Test Book.esp")
        self.assertEqual(made, [target])
        with open(os.path.join(target, "RecordData.yaml"), encoding="utf-8") as f:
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

    def test_without_spriggit(self):
        code, text = self.run_cli("", "save", tempfile.mkdtemp())
        self.assertEqual(code, 1)
        self.assertIn("spriggit", text.lower())


if __name__ == "__main__":
    unittest.main()
