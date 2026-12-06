import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import cli, config  # noqa: E402
import helpers  # noqa: E402,F401  (one scratch folder for the test run, removed at the end)


def run(*argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cli.main(list(argv))
    return code, buf.getvalue()


class Cli(unittest.TestCase):
    def test_help_lists_the_commands(self):
        code, text = run()
        self.assertEqual(code, 0)
        for name in ("release", "doctor"):
            self.assertIn(name, text)

    def test_unknown_command(self):
        with mock.patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.main(["nonsense"])


class Config(unittest.TestCase):
    def test_reads_the_local_file(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "mpm.local.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"game_dir": "X:\\Game", "private_words": ["a"]}, f)
        cfg = config.load(p, env={})
        self.assertEqual(cfg.game_dir, "X:\\Game")
        self.assertEqual(cfg.private_words, ["a"])

    def test_environment_wins(self):
        cfg = config.load(os.path.join(tempfile.mkdtemp(), "none.json"), env={"MPM_GAME_DIR": "Y:\\G"})
        self.assertEqual(cfg.game_dir, "Y:\\G")

    def test_missing_file_is_fine(self):
        cfg = config.load(os.path.join(tempfile.mkdtemp(), "none.json"), env={})
        self.assertEqual(cfg.private_words, [])

    def test_local_file_is_ignored_by_git(self):
        repo = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        with open(os.path.join(repo, ".gitignore"), encoding="utf-8") as f:
            self.assertIn("mpm.local.json", f.read().splitlines())

    def test_doctor_runs_without_a_game(self):
        with mock.patch.object(config, "load", return_value=config.Config()):
            code, text = run("doctor")
        self.assertEqual(code, 0)
        self.assertIn("not found", text)
        self.assertIn("Journal: off", text)

    def test_doctor_shows_the_journal(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        with mock.patch.object(config, "load", return_value=config.Config(journal=folder)):
            code, text = run("doctor")
        self.assertIn(f"Journal: {folder}", text)


if __name__ == "__main__":
    unittest.main()
