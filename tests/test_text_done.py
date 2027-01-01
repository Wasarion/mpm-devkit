"""mpm text-done: everything after editing a plugin's text, in one go."""
import json
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, mo2live, mo2sync, papyrus, papyrus_analyzer, spriggit  # noqa: E402
from mpm.commands import dialogue, lint, release, stand_in, text_done, voice  # noqa: E402
from helpers import git, plugin, run_mpm, write  # noqa: E402
from test_mo2sync import ESP, WIP, mo2, mods_repo, read, same_as_repo  # noqa: E402


@unittest.skipUnless(shutil.which("git"), "git isn't installed")
class TextDone(unittest.TestCase):
    def setUp(self):
        self.repo = mods_repo()
        write(os.path.join(self.repo, ".github", "workflows", "release.yml"), "")
        self.text = os.path.join(self.repo, "book", "source", "spriggit", ESP)
        self.esp = os.path.join(self.repo, "book", "mod", ESP)
        self.book = os.path.join(self.text, "Books", f"Old - 000801_{ESP}.yaml")
        write(os.path.join(self.text, "RecordData.yaml"), "header\n")
        write(self.book, "a\n")
        write(self.esp, plugin(light=True, own_ids=(0x800,)))
        write(os.path.join(self.repo, "book", "mod", "Scripts", "MPM_BookScript.pex"), b"old")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "text")
        self.mo2 = mo2(same_as_repo(self.repo))
        self.wip = self.mo2.mod_dir(WIP)
        self.calls, self.new_ids, self.drops = [], (0x800, 0x801, 0x802), b""
        self.found = {"lint": 0, "release": 0}

    def run_it(self, *more, open_program="", analyzer=""):
        def to_plugin(exe, text, target, force=False):
            self.calls.append("build")
            write(target, plugin(light=True, own_ids=self.new_ids))

        def to_text(exe, path, out, version="", force=False):
            shutil.copytree(self.text, out)
            book = os.path.join(out, "Books", os.path.basename(self.book))
            write(book, read(book).replace(self.drops, b"") if self.drops else read(book))

        def compile_scripts(cfg, sources, out, force=False):
            self.calls.append("compile")
            made = [os.path.join(out, os.path.basename(s)[:-4] + ".pex") for s in sources]
            for path in made:
                write(path, b"clean")
            return made

        def says(name, text, key=None):
            def run(args, cfg):
                self.calls.append(name)
                print(text)
                return self.found[key] if key else 0
            return run
        cfg = config.Config(mods_repo=self.repo, own_plugins=["*Test*"], spriggit=sys.executable, game_dir=self.repo, papyrus_analyzer=analyzer,
                            backups=os.path.join(self.repo, "..", "b"), builds=os.path.join(self.repo, "..", "builds" + os.path.basename(self.repo)))
        return run_mpm(["text-done", "book", *more], cfg,
                       mock.patch.object(mo2sync, "instance_mo2", return_value=self.mo2),
                       mock.patch.object(mo2sync, "running", side_effect=lambda exe: exe.lower() == open_program),
                       mock.patch.object(mo2live, "refresh_after_change"),
                       mock.patch.object(spriggit, "to_plugin", to_plugin), mock.patch.object(spriggit, "to_text", to_text),
                       mock.patch.object(papyrus, "compile_scripts", compile_scripts),
                       mock.patch.object(stand_in, "run", says("stand-in", "2 stand-in(s) made, 0 kept, 5 recorded.")),
                       mock.patch.object(voice, "run", says("voice", "2 voice file(s), 5 already there.")),
                       mock.patch.object(lint, "run", says("lint", "  problem: Quest: no stage 20", "lint")),
                       mock.patch.object(release, "run", says("release", "  ERROR  no changelog", "release")))

    def edit(self, text="b\n"):
        write(self.book, text)

    def test_all_the_steps_in_order_and_one_report(self):
        self.edit()
        code, said = self.run_it()
        self.assertEqual(code, 0, said)
        self.assertEqual(self.calls, ["compile", "build", "stand-in", "voice", "lint", "release"])
        self.assertEqual(read(self.esp), read(os.path.join(self.wip, ESP)))
        self.assertEqual(read(os.path.join(self.wip, "Scripts", "MPM_BookScript.pex")), b"clean")
        with open(self.esp, "rb") as f:
            info = mo2sync.plugin.read(f.read())
        self.assertEqual(info.next_id & 0xFFFFFF, 0x803)
        self.assertIn("2 new record(s)", said)
        self.assertIn(f"changed  Books/Old - 000801_{ESP}", said)
        self.assertNotIn("no stage 20", said)       # a check that finds nothing is one line

    def test_it_ends_with_the_tests_in_the_game_to_run(self):
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        write(os.path.join(self.repo, "book", "mod.json"), json.dumps({"tests": [
            {"name": "the book", "steps": [{"activate": "MPM_OldBook"}]}, {"name": "the lamp", "steps": [{"activate": "MPM_Lamp"}]}]}))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "tests")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.edit(f"FormKey: 000801:{ESP}\nEditorID: MPM_OldBook\n")
        code, said = self.run_it()
        self.assertEqual(code, 0, said)
        self.assertIn("1 of 2 have to do with what changed since origin/main, and 1 are enough: py mpm.py test book --changed --few", said)

    def test_a_second_run_without_a_commit_works_too(self):
        self.edit()
        self.assertEqual(self.run_it()[0], 0)
        self.new_ids = (0x800, 0x801, 0x802, 0x803)
        self.edit("c\n")
        code, said = self.run_it()
        self.assertEqual(code, 0, said)
        self.assertEqual(read(self.esp), read(os.path.join(self.wip, ESP)))

    def test_repo_only_works_while_the_game_runs_and_leaves_mo2_alone(self):
        self.edit()
        before = read(os.path.join(self.wip, ESP))
        self.assertEqual(self.run_it(open_program="skyrimse.exe")[0], 2)
        self.assertEqual(self.calls, [])
        code, said = self.run_it("--repo-only", open_program="skyrimse.exe")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.calls, ["compile", "build", "lint", "release"])
        self.assertEqual(read(os.path.join(self.wip, ESP)), before)
        self.assertEqual(self.run_it("--repo-only", open_program="creationkit.exe")[0], 2)

    def test_a_line_spriggit_leaves_out_stops_it_and_nothing_is_replaced(self):
        self.edit("b\nNaem: typo\n")
        self.drops, before = b"Naem: typo", read(self.esp)
        for _ in range(2):          # the second time too: the line is still in the text
            code, said = self.run_it()
            self.assertEqual(code, 1, said)
            self.assertIn("    Naem: typo", said)
            self.assertIn("--drop-lines", said)
        self.assertEqual(read(self.esp), before)
        self.assertIn(b"Naem", read(self.book))
        code, said = self.run_it("--drop-lines")
        self.assertEqual(code, 0, said)
        kept = said.split("as they were, kept in ")[1].splitlines()[0]
        self.assertIn(b"Naem", read(os.path.join(kept, "text", ESP, "Books", os.path.basename(self.book))))
        self.assertNotIn(b"Naem", read(self.book))

    def test_only_a_line_that_is_really_gone_counts(self):
        self.assertEqual(text_done.gone_lines(b"a: 1\nb: 2\n- c\n- c\n", b"b: 2\n- c\na: 1\n"), ["- c"])
        self.assertEqual(text_done.gone_lines(b"a: 0.50\nb: 'x'\nn: 1.0\n", b"b: x\nn: 1\na: 0.5\n"), [])

    def test_a_renamed_record_is_the_same_record(self):
        old, new = f"DialogTopics/Old - 0001CD_{ESP}/Responses/0001CE_{ESP}.yaml", f"DialogTopics/New - 0001CD_{ESP}/Responses/0001CE_{ESP}.yaml"
        self.assertEqual(text_done._left_out({old: b"a: 1\n"}, {new: b"a: 1\n"}), "")
        self.assertIn("a: 1", text_done._left_out({old: b"a: 1\n"}, {new: b"b: 1\n"}))

    def test_an_empty_folder_a_rename_left_is_taken_away(self):
        self.edit()
        empty = os.path.join(self.text, "DialogTopics", f"Old - 0001CD_{ESP}", "Responses")
        os.makedirs(empty)
        self.assertEqual(self.run_it()[0], 0)
        self.assertFalse(os.path.exists(os.path.join(self.text, "DialogTopics")))

    def test_work_the_text_doesnt_know_is_refused(self):
        """A CK session that was pulled and not saved as text, also when a text file was edited after it."""
        newer = plugin(light=True, own_ids=(0x800, 0x801, 0x805))
        write(self.esp, newer)
        write(os.path.join(self.wip, ESP), newer)
        code, said = self.run_it()
        self.assertEqual(code, 2, said)
        self.assertIn("spriggit save", said)
        self.edit()
        code, said = self.run_it()
        self.assertEqual(code, 2, said)
        self.assertIn("1 text file(s) too: copy those somewhere else", said)
        self.assertEqual((read(self.esp), self.calls), (newer, []))
        code, said = self.run_it("--force")
        self.assertEqual(code, 0, said)

    def test_undoing_an_edit(self):
        """The text back as it was committed, the plugin still from the edit: build and deploy the old one again."""
        self.new_ids = (0x800,)
        self.assertEqual(self.run_it()[0], 0)       # so the committed plugin is what the text builds
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "built")
        committed = read(self.esp)
        self.new_ids = (0x800, 0x801)
        self.edit()
        self.assertEqual(self.run_it()[0], 0)
        git(self.repo, "checkout", "--", "book/source")
        self.new_ids = (0x800,)
        code, said = self.run_it()
        self.assertEqual(code, 0, said)
        self.assertEqual((read(self.esp), read(os.path.join(self.wip, ESP))), (committed, committed))

    def test_after_spriggit_save_the_text_knows_the_plugin(self):
        write(self.esp, plugin(light=True, own_ids=(0x800, 0x805)))
        cfg = config.Config(mods_repo=self.repo, spriggit=sys.executable,
                            builds=os.path.join(self.repo, "..", "builds" + os.path.basename(self.repo)))
        with mock.patch.object(spriggit, "package_version", return_value="1"), mock.patch.object(spriggit, "to_text"):
            self.assertEqual(run_mpm(["spriggit", "save", "book", "--force"], cfg)[0], 0)
        self.edit()
        self.assertEqual(self.run_it("--repo-only")[0], 0)

    def test_work_only_mo2_has_is_refused_before_anything_changes(self):
        self.edit()
        write(os.path.join(self.wip, ESP), plugin(light=True, own_ids=(0x800, 0x850)))
        before = read(self.esp)
        code, said = self.run_it()
        self.assertEqual(code, 2, said)
        self.assertIn("ck-done book", said)
        self.assertEqual((read(self.esp), self.calls), (before, []))

    def test_a_record_outside_the_light_range_stops_it_and_replaces_nothing(self):
        self.edit()
        self.new_ids, before = (0x800, 0x1801), read(self.esp)
        code, said = self.run_it()
        self.assertEqual(code, 1, said)
        self.assertIn("0x1801", said)
        self.assertEqual(read(self.esp), before)

    def test_a_check_that_finds_something_fails_it_but_the_others_run(self):
        self.edit()
        self.found["lint"] = 1
        code, said = self.run_it()
        self.assertEqual(code, 1, said)
        self.assertIn("no stage 20", said)
        self.assertEqual(self.calls[-2:], ["lint", "release"])

    def test_the_script_tests_run_when_the_mod_has_them(self):
        self.edit()
        write(os.path.join(self.repo, "book", "source", "script-tests", "BookTests.psc"), "ScriptName BookTests extends Form")
        code, said = self.run_it()
        self.assertEqual(code, 0, said)
        self.assertIn("script tests: skipped", said)
        self.edit("c\n")
        with mock.patch.object(papyrus_analyzer, "test", return_value=(3, 1, "BookTests.Opens ... FAILED", [])):
            code, said = self.run_it(analyzer="papyrus_analyzer.exe")
        self.assertEqual(code, 1, said)
        self.assertIn("script tests: FOUND PROBLEMS", said)
        self.assertIn("BookTests.Opens ... FAILED", said)

    def test_an_error_inside_a_check_doesnt_stop_the_others(self):
        self.edit()
        os.makedirs(os.path.join(self.repo, "book", "dialogue"))
        write(os.path.join(self.repo, "book", "dialogue", "luna.md"), "# Luna")
        with mock.patch.object(dialogue, "run", side_effect=KeyError("x")):
            code, said = self.run_it()
        self.assertEqual(code, 1, said)
        self.assertIn("dialogue check: FOUND PROBLEMS", said)
        self.assertEqual(self.calls[-1], "release")
        self.assertIn("Our records:", said)

    def test_no_voices(self):
        self.edit()
        self.assertEqual(self.run_it("--no-voices")[0], 0)
        self.assertNotIn("stand-in", self.calls)


if __name__ == "__main__":
    unittest.main()
