"""Which copy is newer, the repo's or MO2's? deploy, pull, ck-done and `ck --start` must never put an older one over
a newer one, and never ask for --force when nothing would be lost."""
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import ck, config, game, mo2live, mo2sync, papyrus, spriggit  # noqa: E402
from mpm.commands import ck_done  # noqa: E402
from helpers import git, pex, plugin, run_mpm, write  # noqa: E402
from test_mo2sync import ESP, WIP, in_wip, mo2, mods_repo, read, same_as_repo, states  # noqa: E402

PSC, PEX = "Source/Scripts/MPM_BookScript.psc", "Scripts/MPM_BookScript.pex"
ONE, TWO, THREE = (b"Scriptname MPM_BookScript\n; %s\n" % word for word in (b"one", b"two", b"three"))


def esp(*ids):
    return plugin(light=True, own_ids=ids, next_id=max(ids) + 1)


@unittest.skipUnless(shutil.which("git"), "git isn't installed")
class Base(unittest.TestCase):
    """The repo and MO2 both have version one of the script and the plugin, put there by deploy."""

    def setUp(self):
        self.repo = mods_repo()
        write(os.path.join(self.repo, ".github", "workflows", "release.yml"), "")
        self.commit({PSC: ONE, ESP: esp(0x800, 0x801)})
        self.mo2 = mo2(dict(same_as_repo(self.repo), **{PSC: ONE}))
        self.cfg = config.Config(mods_repo=self.repo, own_plugins=["*Test*"], spriggit=sys.executable,
                                 backups=tempfile.mkdtemp(prefix="mpm-backups-"), builds=tempfile.mkdtemp(prefix="mpm-builds-"))

    def in_repo(self, rel):
        return os.path.join(self.repo, "book", "mod", *rel.split("/"))

    def commit(self, files):
        for rel, data in files.items():
            write(self.in_repo(rel), data)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "work")

    def in_mo2(self, rel, data):
        write(in_wip(self.mo2, rel), data)

    def mpm(self, *argv, compiler=None):
        self.compiled = []

        def compile_scripts(cfg, sources, out, force=False):
            self.compiled += [os.path.basename(s) for s in sources]
            if compiler:
                compiler()
            made = [os.path.join(out, os.path.basename(s)[:-4] + ".pex") for s in sources]
            for path in made:
                write(path, pex(user="anonymous", machine="anonymous"))
            return made
        return run_mpm(argv, self.cfg, mock.patch.object(mo2sync, "instance_mo2", return_value=self.mo2),
                       mock.patch.object(mo2sync, "running", return_value=False),
                       mock.patch.object(mo2live, "refresh_after_change"),
                       mock.patch.object(spriggit, "save", return_value=[]),
                       mock.patch.object(papyrus, "compile_scripts", compile_scripts),
                       mock.patch.object(ck_done.release_command.release, "check", return_value=[]))

    def deploy(self, *more):
        code, said = self.mpm("deploy", "book", "--apply", *more)
        self.assertEqual(code, 0, said)
        return said


class Deploy(Base):
    def test_a_script_put_there_by_deploy_is_replaced_without_force_though_it_was_never_committed(self):
        """66 of 119 deploys on the PC used --force, most for this: edit, deploy, edit again, deploy."""
        write(self.in_repo(PSC), TWO)
        self.deploy()
        write(self.in_repo(PSC), THREE)
        self.assertNotIn("EDITED", self.mpm("deploy", "book")[1])
        self.deploy()
        self.assertEqual(read(in_wip(self.mo2, PSC)), THREE)

    def test_a_script_edited_in_mo2_after_deploy_still_stops_it(self):
        self.deploy()
        self.in_mo2(PSC, THREE)
        write(self.in_repo(PSC), TWO)
        code, said = self.mpm("deploy", "book", "--apply")
        self.assertEqual(code, 2, said)
        self.assertIn("py mpm.py pull book", said)
        self.assertEqual(read(in_wip(self.mo2, PSC)), THREE)

    def test_force_never_takes_a_plugin_the_ck_saved_with_it(self):
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))
        write(self.in_repo(PSC), TWO)
        code, said = self.mpm("deploy", "book", "--apply", "--force")
        self.assertEqual(code, 2, said)
        self.assertIn("py mpm.py ck-done book", said)
        self.assertIn("--force-plugin", said)
        self.assertEqual(read(in_wip(self.mo2, PSC)), ONE)         # nothing at all was changed
        self.deploy("--force-plugin")
        self.assertEqual(read(in_wip(self.mo2, ESP)), read(self.in_repo(ESP)))

    def test_a_plugin_that_git_doesnt_have_is_kept_even_when_it_came_from_a_pull(self):
        """Pulled in one worktree and not committed, then deployed from another: the record alone isn't enough."""
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))
        self.assertEqual(self.mpm("pull", "book", "--apply")[0], 0)
        git(self.repo, "checkout", "-q", "--", ".")
        self.assertEqual(self.mpm("deploy", "book", "--apply")[0], 2)

    def test_a_broken_record_counts_as_none(self):
        self.deploy()
        write(mo2sync.record_file(self.cfg, self.mo2.mod_dir(WIP)), "not json")
        self.assertEqual(mo2sync.read_record(mo2sync.record_file(self.cfg, self.mo2.mod_dir(WIP))), {})
        self.deploy()


class Pull(Base):
    def test_an_older_script_in_mo2_never_replaces_the_repos(self):
        self.commit({PSC: TWO})
        code, said = self.mpm("pull", "book", "--apply")
        self.assertEqual(code, 0, said)
        self.assertIn("kept", said)
        self.assertEqual(read(self.in_repo(PSC)), TWO)
        self.assertEqual(self.mpm("pull", "book", "--apply", "--force")[0], 0)       # asked for by name
        self.assertEqual(read(self.in_repo(PSC)), ONE)

    def test_an_older_plugin_in_mo2_is_refused_with_the_next_command(self):
        self.commit({ESP: esp(0x800, 0x801, 0x802)})
        code, said = self.mpm("pull", "book", "--apply")
        self.assertEqual(code, 2, said)
        self.assertIn("py mpm.py deploy book --apply", said)
        self.assertEqual(read(self.in_repo(ESP)), esp(0x800, 0x801, 0x802))

    def test_names_in_another_case_are_the_same_file(self):
        self.commit({PSC: TWO})
        os.remove(in_wip(self.mo2, PSC))
        self.in_mo2("source/scripts/mpm_bookscript.psc", ONE)
        self.mpm("pull", "book", "--apply")
        self.assertEqual(read(self.in_repo(PSC)), TWO)

    def test_both_changed_since_they_were_the_same_is_refused(self):
        self.deploy()
        self.commit({ESP: esp(0x800, 0x801, 0x810)})
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))
        code, said = self.mpm("pull", "book", "--apply")
        self.assertEqual(code, 2, said)
        self.assertIn("both", said)

    def test_what_the_last_pull_brought_is_replaced_without_force_and_kept_as_a_backup(self):
        """Two rounds in the CK without a commit in between."""
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))
        self.assertEqual(self.mpm("pull", "book", "--apply")[0], 0)
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802, 0x803))
        code, said = self.mpm("pull", "book", "--apply")
        self.assertEqual(code, 0, said)
        self.assertEqual(read(self.in_repo(ESP)), esp(0x800, 0x801, 0x802, 0x803))
        kept = [os.path.join(p, n) for p, _, names in os.walk(self.cfg.backups) for n in names]
        self.assertEqual([read(k) for k in kept], [esp(0x800, 0x801, 0x802)])
        self.assertIn(self.cfg.backups, said)


class CkDone(Base):
    def test_a_script_committed_in_the_repo_is_kept_and_goes_to_mo2(self):
        self.commit({PSC: TWO})
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))
        code, said = self.mpm("ck-done", "book")
        self.assertEqual(code, 0, said)
        self.assertEqual(read(self.in_repo(PSC)), TWO)
        self.assertEqual(read(in_wip(self.mo2, PSC)), TWO)
        self.assertEqual(read(self.in_repo(ESP)), esp(0x800, 0x801, 0x802))
        self.assertIn(f"kept the repo's, MO2's was older: {PSC}", said)

    def test_a_script_that_comes_from_mo2_is_named(self):
        self.in_mo2(PSC, THREE)
        code, said = self.mpm("ck-done", "book")
        self.assertEqual(code, 0, said)
        self.assertIn(f"from MO2: {PSC}", said)

    def test_an_older_plugin_in_mo2_stops_it_before_anything(self):
        self.commit({ESP: esp(0x800, 0x801, 0x802, 0x803)})
        before = esp(0x800, 0x801)
        for more in ((), ("--force",)):
            code, said = self.mpm("ck-done", "book", *more)
            self.assertEqual(code, 2, said)
            self.assertIn("py mpm.py deploy book --apply", said)
        self.assertEqual(read(in_wip(self.mo2, ESP)), before)
        self.assertEqual(read(self.in_repo(ESP)), esp(0x800, 0x801, 0x802, 0x803))

    def test_ck_work_on_an_older_plugin_stops_it_and_force_keeps_a_backup(self):
        self.deploy()
        newer = esp(0x800, 0x801, 0x810)
        self.commit({ESP: newer})
        write(self.in_repo(ESP), esp(0x800, 0x801, 0x810, 0x811))         # and more that isn't committed
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))
        code, said = self.mpm("ck-done", "book")
        self.assertEqual(code, 2, said)
        self.assertIn("0x810", said)                                      # what would be lost
        self.assertIn("--force", said)
        self.assertIn(self.repo, said)                                    # perhaps the wrong worktree
        self.assertEqual(self.mpm("ck-done", "book", "--force")[0], 0)
        kept = [read(os.path.join(p, n)) for p, _, names in os.walk(self.cfg.backups) for n in names if "pull" in p]
        self.assertIn(esp(0x800, 0x801, 0x810, 0x811), kept)

    def test_two_rounds_without_a_commit_need_no_force(self):
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))
        self.assertEqual(self.mpm("ck-done", "book")[0], 0)
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802, 0x803))
        code, said = self.mpm("ck-done", "book")
        self.assertEqual(code, 0, said)
        self.assertEqual(read(self.in_repo(ESP)), esp(0x800, 0x801, 0x802, 0x803))

    def test_a_compile_that_failed_is_done_again_the_next_time(self):
        """The CK's .pex came in with the PC's names in it, compile stopped, and the second run said done."""
        self.in_mo2(PSC, THREE)
        self.in_mo2(PEX, pex(user="someone", machine="PC"))

        def fails():
            raise papyrus.Failed("line 7: no viable alternative")
        self.assertEqual(self.mpm("ck-done", "book", compiler=fails)[0], 1)
        code, said = self.mpm("ck-done", "book")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.compiled, ["MPM_BookScript.psc"])
        self.assertNotIn(b"someone", read(self.in_repo(PEX)))

    def test_a_script_edited_in_the_repo_is_compiled_too(self):
        self.commit({PEX: pex(user="anonymous", machine="anonymous")})
        self.deploy()
        write(self.in_repo(PSC), TWO)
        self.assertEqual(self.mpm("ck-done", "book")[0], 0)
        self.assertEqual(self.compiled, ["MPM_BookScript.psc"])

    def test_nothing_is_compiled_when_every_script_is_right(self):
        self.commit({PEX: pex(user="anonymous", machine="anonymous")})
        self.deploy()
        self.assertEqual(self.mpm("ck-done", "book")[0], 0)
        self.assertEqual(self.compiled, [])


class CkStart(Base):
    """The CK opens MO2's plugin. When the repo's is newer, all work in the CK would be on an old one."""

    def start(self, *more):
        class Reached(Exception):
            pass
        reached = ck.Refused("reached MO2")
        with mock.patch.object(ck, "agent_kit"), mock.patch.object(game, "check_start", side_effect=reached):
            code, said = self.mpm("ck", "--start", ESP, *more)
        self.assertEqual(code, 2, said)
        return "reached MO2" in said, said

    def test_the_same_plugin_opens(self):
        self.assertTrue(self.start()[0])

    def test_an_older_plugin_in_mo2_is_refused_unless_asked(self):
        self.commit({ESP: esp(0x800, 0x801, 0x802)})
        went_on, said = self.start()
        self.assertFalse(went_on)
        self.assertIn("py mpm.py deploy book --apply", said)
        self.assertIn("--as-is", said)
        self.assertTrue(self.start("--as-is")[0])

    def test_ck_work_that_isnt_in_the_repo_yet_is_the_newest_and_opens_with_a_note(self):
        """After a crash: saved in the CK, ck-done not run yet."""
        self.deploy()
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))
        went_on, said = self.start()
        self.assertTrue(went_on, said)
        self.assertIn("ck-done book", said)

    def test_both_changed_is_refused(self):
        self.deploy()
        self.commit({ESP: esp(0x800, 0x801, 0x810)})
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))
        self.assertFalse(self.start()[0])

    def test_a_differing_plugin_of_unknown_origin_is_refused(self):
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))         # no record: nobody can say which came first
        self.assertFalse(self.start()[0])

    def test_what_another_worktree_brought_in_opens_with_a_note(self):
        """The kit runs in its own folder, so it compares with the main clone; the work is on a branch."""
        self.in_mo2(ESP, esp(0x800, 0x801, 0x802))
        self.mpm("pull", "book", "--apply")
        git(self.repo, "checkout", "-q", "--", ".")
        went_on, said = self.start()
        self.assertTrue(went_on, said)
        self.assertIn(self.repo, said)

    def test_a_plugin_no_mod_in_the_repo_has(self):
        self.cfg.mods_repo = ""
        self.assertTrue(self.start()[0])


if __name__ == "__main__":
    unittest.main()
