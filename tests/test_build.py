import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import build, cli, config  # noqa: E402
from helpers import write  # noqa: E402
from test_mo2sync import git, mods_repo, read  # noqa: E402

# A source script like the mods' own: writes its file into the out folder it's given.
MAKE_NOTE = b"""import os, sys
out = sys.argv[1]
text = open(os.path.join(os.path.dirname(__file__), 'note.txt'), encoding='utf-8').read()
os.makedirs(os.path.join(out, 'interface'), exist_ok=True)
open(os.path.join(out, 'interface', 'note.txt'), 'w', encoding='utf-8').write(text.upper())
print('made the note')
"""
# The next step reads the first step's output (in mod/) and makes a second file from it.
MAKE_COPY = b"""import os, sys
src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
open(os.path.join(out, 'copy.txt'), 'w', encoding='utf-8').write(open(src, encoding='utf-8').read() + '!')
"""
FAILS = b"import sys\nprint('something went wrong')\nsys.exit(3)\n"

NOTE_STEP = {"name": "note", "run": ["{python}", "source/make_note.py", "{out}"],
             "inputs": ["source/make_note.py", "source/note.txt"], "outputs": ["interface/note.txt"]}
COPY_STEP = {"name": "copy", "run": ["{python}", "source/make_copy.py", "mod/interface/note.txt", "{out}"],
             "inputs": ["source/make_copy.py", "mod/interface/note.txt"], "outputs": ["copy.txt"]}


@unittest.skipUnless(shutil.which("git"), "git isn't installed")
class Build(unittest.TestCase):
    def setUp(self):
        self.repo = mods_repo()
        self.book = os.path.join(self.repo, "book")
        write(os.path.join(self.book, "source", "make_note.py"), MAKE_NOTE)
        write(os.path.join(self.book, "source", "make_copy.py"), MAKE_COPY)
        write(os.path.join(self.book, "source", "note.txt"), b"hello moth")
        self.recipe([NOTE_STEP, COPY_STEP])
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")

    def recipe(self, steps):
        with open(os.path.join(self.book, "mod.json"), "w", encoding="utf-8") as f:
            json.dump({"build": steps}, f)

    def run_cli(self, *argv, mods_repo=""):
        cfg = config.Config(builds=self.builds, mods_repo=mods_repo, game_dir=os.path.join(self.repo, "game"))
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=cfg), redirect_stdout(buf):
            code = cli.main(["build", *argv])
        return code, buf.getvalue()

    def out(self, *rel):
        return os.path.join(self.book, "mod", *rel)

    # --- previews --------------------------------------------------------------------------------
    def test_the_preview_says_what_would_run_and_changes_nothing(self):
        code, text = self.run_cli(self.book)
        self.assertEqual(code, 0, text)
        self.assertIn("note", text)
        self.assertIn("never built", text)
        self.assertIn("after note", text)        # copy reads note's output: it runs if note changes it
        self.assertIn("--apply", text)
        self.assertFalse(os.path.exists(self.out("interface", "note.txt")))
        self.assertEqual(os.listdir(self.builds), [])

    def test_a_mod_by_its_name_with_mods_repo_set(self):
        code, text = self.run_cli("book", mods_repo=self.repo)
        self.assertEqual(code, 0, text)

    # --- building --------------------------------------------------------------------------------
    def test_apply_builds_into_mod_then_everything_is_up_to_date(self):
        code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 0, text)
        self.assertIn("made the note", text)     # the program's own output is shown
        self.assertEqual(read(self.out("interface", "note.txt")), b"HELLO MOTH")
        self.assertEqual(read(self.out("copy.txt")), b"HELLO MOTH!")
        self.assertIn("never commits", text.lower().replace("nothing is committed", "never commits"))
        code, text = self.run_cli(self.book)
        self.assertEqual(code, 0, text)
        self.assertIn("up to date", text)
        self.assertNotIn("would run", text)

    def test_only_the_steps_whose_inputs_changed_run_again(self):
        self.run_cli(self.book, "--apply")
        write(os.path.join(self.book, "source", "note.txt"), b"hello lamp")
        code, text = self.run_cli(self.book)
        self.assertIn("source/note.txt changed", text)
        code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 0, text)
        self.assertEqual(read(self.out("copy.txt")), b"HELLO LAMP!")   # the next step saw the new note

    def test_an_unchanged_output_doesnt_make_the_next_step_run(self):
        self.run_cli(self.book, "--apply")
        with open(os.path.join(self.book, "source", "make_note.py"), "ab") as f:
            f.write(b"# a comment only\n")
        code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 0, text)
        self.assertRegex(text, r"copy\s+up to date")
        self.assertIn("nothing in the repo changed", text)

    def test_again_runs_every_step(self):
        self.run_cli(self.book, "--apply")
        code, text = self.run_cli(self.book, "--again")
        self.assertNotIn("up to date", text)

    def test_one_step_only(self):
        code, text = self.run_cli(self.book, "--apply", "--step", "note")
        self.assertEqual(code, 0, text)
        self.assertTrue(os.path.isfile(self.out("interface", "note.txt")))
        self.assertFalse(os.path.exists(self.out("copy.txt")))
        code, text = self.run_cli(self.book, "--step", "nothing")
        self.assertEqual(code, 2, text)

    def test_outputs_can_be_patterns(self):
        self.recipe([dict(NOTE_STEP, outputs=["interface/*.txt"])])
        code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 0, text)
        self.assertTrue(os.path.isfile(self.out("interface", "note.txt")))

    def test_placeholders_for_the_game_and_the_work_folder(self):
        script = b"import sys\nprint('game:', sys.argv[1]); print('work:', sys.argv[2])\n"
        write(os.path.join(self.book, "source", "show.py"), script)
        self.recipe([{"name": "show", "run": ["{python}", "source/show.py", "{data}", "{work}"],
                      "inputs": ["source/show.py"]}])
        code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 0, text)
        self.assertIn(os.path.join(self.repo, "game", "Data"), text)
        self.assertIn(os.path.join(self.builds, "book", "work"), text)

    # --- safety ----------------------------------------------------------------------------------
    def test_a_file_in_mod_changed_since_the_build_isnt_replaced(self):
        self.run_cli(self.book, "--apply")
        write(self.out("interface", "note.txt"), b"edited in the CK")     # pulled from MO2, say
        code, text = self.run_cli(self.book)
        self.assertIn("changed since the last build", text)
        code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 2, text)
        self.assertIn("--force", text)
        self.assertEqual(read(self.out("interface", "note.txt")), b"edited in the CK")
        code, text = self.run_cli(self.book, "--apply", "--force")
        self.assertEqual(code, 0, text)
        self.assertEqual(read(self.out("interface", "note.txt")), b"HELLO MOTH")

    def test_a_file_no_build_made_isnt_replaced(self):
        write(self.out("interface", "note.txt"), b"made by hand")
        code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 2, text)
        self.assertEqual(read(self.out("interface", "note.txt")), b"made by hand")

    def test_a_file_no_build_made_but_the_same_is_fine(self):
        write(self.out("interface", "note.txt"), b"HELLO MOTH")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "note")
        code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 0, text)

    def test_a_failing_step_stops_the_build(self):
        write(os.path.join(self.book, "source", "fails.py"), FAILS)
        self.recipe([dict(NOTE_STEP, run=["{python}", "source/fails.py"]), COPY_STEP])
        code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 1, text)
        self.assertIn("something went wrong", text)
        self.assertIn("exit code 3", text)
        self.assertFalse(os.path.exists(self.out("copy.txt")))
        code, text = self.run_cli(self.book)
        self.assertIn("never built", text)           # a failed step isn't counted as built

    def test_a_missing_output_is_a_failure(self):
        self.recipe([dict(NOTE_STEP, outputs=["interface/note.txt", "interface/other.txt"])])
        code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 1, text)
        self.assertIn("interface/other.txt", text)
        self.assertFalse(os.path.exists(self.out("interface", "note.txt")))   # nothing half copied

    # --- mpm commands as steps -------------------------------------------------------------------
    def test_an_mpm_command_as_a_step(self):
        calls = []

        def fake_run(args, cfg):
            calls.append(args.mod)
            print("checked", args.mod)
            return 0
        self.recipe([NOTE_STEP, {"name": "check", "mpm": ["pull", "{folder}"], "inputs": ["mod/**"]}])
        with mock.patch("mpm.commands.pull.run", side_effect=fake_run):
            code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 0, text)
        self.assertEqual(calls, [self.book])
        self.assertIn("    | checked", text)          # indented under its step, like a program's output

    def test_a_failing_mpm_command_stops_the_build(self):
        self.recipe([{"name": "check", "mpm": ["pull", "{folder}"]}, NOTE_STEP])
        with mock.patch("mpm.commands.pull.run", return_value=2):
            code, text = self.run_cli(self.book, "--apply")
        self.assertEqual(code, 1, text)
        self.assertFalse(os.path.exists(self.out("interface", "note.txt")))

    def test_a_step_without_inputs_always_runs(self):
        self.recipe([{"name": "check", "mpm": ["pull", "{folder}"]}])
        with mock.patch("mpm.commands.pull.run", return_value=0):
            self.run_cli(self.book, "--apply")
            code, text = self.run_cli(self.book)
        self.assertIn("always runs", text)

    # --- recipes ---------------------------------------------------------------------------------
    def test_no_recipe(self):
        os.remove(os.path.join(self.book, "mod.json"))
        code, text = self.run_cli(self.book)
        self.assertEqual(code, 2, text)
        self.assertIn("mod.json", text)

    def test_bad_recipes_are_refused(self):
        bad = [
            [{"run": ["x"]}],                                                   # no name
            [NOTE_STEP, NOTE_STEP],                                             # the same name twice
            [{"name": "x"}],                                                    # neither run nor mpm
            [{"name": "x", "run": ["a"], "mpm": ["b"]}],                        # both
            [dict(NOTE_STEP, outputs=["../outside.txt"])],                      # out of mod/
            [dict(NOTE_STEP, outputs=["C:/outside.txt"])],
            [dict(NOTE_STEP, run=["{python}", "{nothing}"])],                   # no such placeholder
            [dict(NOTE_STEP, outputs="interface/note.txt")],                    # not a list
            [{"name": "x", "mpm": ["build", "{folder}"]}],                      # a build inside a build
        ]
        for steps in bad:
            with self.subTest(steps=steps):
                self.recipe(steps)
                code, text = self.run_cli(self.book, "--apply")
                self.assertEqual(code, 2, text)
                self.assertIn("mod.json", text)
        self.assertFalse(os.path.exists(self.out("interface", "note.txt")))


class Settings(unittest.TestCase):
    def test_builds_folder(self):
        folder = tempfile.mkdtemp()
        local = os.path.join(folder, "mpm.local.json")
        self.assertEqual(config.load(local, env={}).builds, "")
        with open(local, "w", encoding="utf-8") as f:
            f.write("{}")
        self.assertEqual(config.load(local, env={}).builds, config.DEFAULT_BUILDS)
        self.assertEqual(config.load(local, env={"MPM_BUILDS": "X"}).builds, "X")

    def test_the_build_folder_without_settings_is_in_temp(self):
        self.assertTrue(build.builds_dir(config.Config()).startswith(tempfile.gettempdir()))


if __name__ == "__main__":
    unittest.main()
