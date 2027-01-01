import io
import json
import os
import sys
import tempfile
import types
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


class GitBashPaths(unittest.TestCase):
    """Git Bash writes C:\\Mods as /c/Mods, and a command that got one looked for a folder H:\\c\\Mods."""

    @unittest.skipUnless(os.name == "nt", "drives are Windows'")
    def test_a_drive_is_written_as_windows_does(self):
        self.assertEqual(cli.windows_paths(["next-id", "/c/Mods/[WIP] A/A.esp", "--out=/C/x", "/c", "--set=spriggit=/c/S.exe", "spriggit=/c/S.exe"]),
                         ["next-id", "C:/Mods/[WIP] A/A.esp", "--out=C:/x", "C:/", "--set=spriggit=C:/S.exe", "spriggit=C:/S.exe"])

    def test_what_isnt_a_drive_stays(self):
        words = ["/home/me", "a/b/c", "--steps=/12/x", "//server/share", "C:/x", "/"]
        self.assertEqual(cli.windows_paths(words), words)


class StrangeLetters(unittest.TestCase):
    """`mpm find` crashed four times on a Japanese or Russian name: output that goes to another program (a Claude
    session, a file) is in Windows' old encoding, cp1252, which has no such letters."""

    def test_a_letter_the_output_cant_show_is_written_as_its_number(self):
        for name in ("stdout", "stderr"):
            raw = io.BytesIO()
            old = io.TextIOWrapper(raw, encoding="cp1252", newline="\n")
            with mock.patch.object(sys, name, old):
                fake = types.SimpleNamespace(HELP="x", RECORDED=False, run=lambda args, cfg: print("caf\u00e9 \u30b9", file=getattr(sys, name)))
                with mock.patch.object(cli, "load_commands", return_value={"fake": fake}):
                    cli.main(["fake"])
                old.flush()
            self.assertEqual(raw.getvalue(), "caf\u00e9 \\u30b9\n".encode("cp1252"))


class Unexpected(unittest.TestCase):
    """A command that hits something the kit doesn't expect: one clear line, never a traceback."""

    def run_fake(self, error):
        def failing(args, cfg):
            print("working")
            raise error
        module = types.SimpleNamespace(NAME="fake", HELP="a fake", run=failing)
        builds = tempfile.mkdtemp(prefix="mpm-builds-")
        with mock.patch.object(config, "load", return_value=config.Config(builds=builds)), \
                mock.patch.object(cli, "load_commands", return_value={"fake": module}):
            code, text = run("fake")
        return code, text, builds

    def test_an_unexpected_error_is_one_line_and_its_details_are_kept(self):
        code, text, builds = self.run_fake(KeyError("speaker"))
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", text)
        self.assertIn("mpm fake stopped on an error the kit doesn't expect: KeyError: 'speaker'", text)
        [kept] = os.listdir(os.path.join(builds, "crashes"))
        with open(os.path.join(builds, "crashes", kept), encoding="utf-8") as f:
            self.assertIn("Traceback", f.read())
        self.assertIn(kept, text)

    def test_a_file_that_cant_be_written_names_the_file(self):
        code, text, _ = self.run_fake(PermissionError(13, "Permission denied", "X:/out/a.pex"))
        self.assertEqual(code, 1)
        self.assertIn("mpm fake stopped: Permission denied: X:/out/a.pex", text)
        self.assertNotIn("Traceback", text)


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

    def write_local(self, text):
        p = os.path.join(tempfile.mkdtemp(), "mpm.local.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def test_a_single_backslash_says_where_and_how_to_fix_it(self):
        # the commonest typo: a Windows path pasted as it is, so every command crashed (audit, 6 Dec)
        p = self.write_local('{\n  "game_dir": "X:\\Steam\\Skyrim"\n}')
        with self.assertRaises(config.ConfigError) as caught:
            config.load(p, env={})
        text = str(caught.exception)
        self.assertIn(p, text)
        self.assertIn("line 2", text)
        self.assertIn("twice", text)

    def test_not_a_list_of_settings(self):
        with self.assertRaises(config.ConfigError):
            config.load(self.write_local('["game_dir"]'), env={})

    def test_private_words_as_text_is_refused_not_split_into_letters(self):
        with self.assertRaises(config.ConfigError) as caught:
            config.load(self.write_local('{"private_words": "secret"}'), env={})
        self.assertIn('["secret"]', str(caught.exception))

    def test_a_path_setting_must_be_text(self):
        with self.assertRaises(config.ConfigError) as caught:
            config.load(self.write_local('{"xedit": 5}'), env={})
        self.assertIn('"xedit"', str(caught.exception))

    def test_unknown_settings_are_named_with_a_guess(self):
        cfg = config.load(self.write_local('{"gamedir": "X:/G", "zzz": 1}'), env={})
        self.assertEqual(cfg.unknown, [("gamedir", "game_dir"), ("zzz", "")])

    def test_a_broken_local_file_is_a_refusal_not_a_crash(self):
        with mock.patch.object(config, "load", side_effect=config.ConfigError("mpm.local.json isn't valid JSON")):
            code, text = run("journal")
        self.assertEqual(code, 2)
        self.assertIn("Refused: mpm.local.json isn't valid JSON", text)
        self.assertIn("py mpm.py setup", text)               # the way out

    def test_unknown_settings_are_shown(self):
        err = io.StringIO()
        with mock.patch.object(config, "load", return_value=config.Config(unknown=[("gamedir", "game_dir")])), \
                mock.patch("sys.stderr", err):
            code, _ = run("journal")
        self.assertEqual(code, 0)
        self.assertIn('"gamedir"', err.getvalue())
        self.assertIn('"game_dir"', err.getvalue())

    def test_doctor_runs_without_a_game(self):
        with mock.patch.object(config, "load", return_value=config.Config()):
            code, text = run("doctor")
        self.assertEqual(code, 1)
        self.assertIn("Game folder: not found", text)
        self.assertIn("Start with:", text)

    def test_doctor_shows_where_the_kit_writes(self):
        folder = tempfile.mkdtemp(prefix="mpm-journal-")
        with mock.patch.object(config, "load", return_value=config.Config(journal=folder)):
            code, text = run("doctor")
        self.assertIn(f"journal {folder}", text)


if __name__ == "__main__":
    unittest.main()
