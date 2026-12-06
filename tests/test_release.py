import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from mpm import release  # noqa: E402
from helpers import dds, fake_repo, git, pex, plugin, write  # noqa: E402

# The mods repo (Wasarion/moth-priest-mods), for the checks against the real mods. GitHub's test run checks it out
# next to the kit; on a PC without it those tests are skipped.
REPO = os.environ.get("MPM_MODS_REPO", "")


def levels(findings, level):
    return [text for lvl, text in findings if lvl == level]


def dialogue(stand_ins=0, ai=0, missing=0, no_id=0, errors=()):
    """What dialogue_state.mod_dialogue gives, with only what the release check reads."""
    responses = ([{"voice": "stand-in"}] * stand_ins + [{"voice": "missing"}] * missing
                 + [{"voice": "no id"}] * no_id + [{"voice": "have"}])
    return {"errors": list(errors), "topics": [{"lines": [{"responses": responses}]}],
            "counts": {"stand_ins": stand_ins, "ai": ai}}


class Voices(unittest.TestCase):
    """A mod with dialogue: stand-in voices about to ship, AI voices, lines with no voice."""

    def check(self, state, readme=None):
        root = fake_repo()
        if readme is not None:
            write(os.path.join(root, "book", "README.md"), readme)
        with mock.patch("mpm.dialogue_state.mod_dialogue", return_value=state) as seen:
            found = release.check(root, "book", "1.2.0", private_words=[], builds="X:\\builds")
        seen.assert_called_once_with(root, "book", "X:\\builds")
        return found

    def test_no_dialogue_no_voice_findings(self):
        found = self.check(None)
        self.assertFalse([t for _, t in found if "voice" in t.lower()])

    def test_stand_ins_about_to_ship(self):
        warnings = levels(self.check(dialogue(stand_ins=3)), "warning")
        self.assertTrue(any("3 voice file(s)" in w and "stand-in" in w for w in warnings), warnings)

    def test_lines_with_no_voice(self):
        found = self.check(dialogue(missing=2, no_id=1))
        self.assertTrue(any("2 response(s) have no voice file" in w for w in levels(found, "warning")), found)
        self.assertTrue(any("1 response(s)" in i and "dialogue build" in i for i in levels(found, "info")), found)

    def test_ai_voices_must_be_said(self):
        warnings = levels(self.check(dialogue(ai=2)), "warning")
        self.assertTrue(any("2 response(s) have an AI voice" in w and "README" in w for w in warnings), warnings)
        found = self.check(dialogue(ai=2), readme="# Book\n\nSome lines use an AI voice.\n")
        self.assertFalse([w for w in levels(found, "warning") if "AI" in w])
        self.assertTrue(any("AI voice" in i for i in levels(found, "info")))

    def test_dialogue_with_errors_is_left_to_dialogue_check(self):
        found = self.check(dialogue(stand_ins=3, errors=["luna.md:3: oops"]))
        self.assertTrue(any("mpm dialogue check" in w for w in levels(found, "warning")), found)
        self.assertFalse([t for _, t in found if "stand-in" in t])

    def test_without_builds_no_voice_check(self):
        with mock.patch("mpm.dialogue_state.mod_dialogue") as seen:
            release.check(fake_repo(), "book", "1.2.0", private_words=[])
        seen.assert_not_called()


class ZipNames(unittest.TestCase):
    def test_names_come_from_the_release_workflow(self):
        names = release.zip_names(fake_repo())
        self.assertEqual(names, {"main-menu": "Moth-Priest-Main-Menu-Logo", "book": "Moth-Priest-Test-Book"})

    @unittest.skipUnless(REPO and os.path.isdir(REPO), "MPM_MODS_REPO isn't set to a clone of moth-priest-mods")
    def test_the_real_workflow_names_every_mod(self):
        names = release.zip_names(REPO)
        for mod in ("main-menu", "lamp-book", "duskwing-moth"):
            self.assertIn(mod, names)

    def test_optional_zip_name_capitalises_like_bash(self):
        # release-zip.yml uses ${PART^}: only the first letter is upper case
        self.assertEqual(release.optional_zip_name("Name", "music", "1.0.0"), "Name-Music-1.0.0.zip")
        self.assertEqual(release.optional_zip_name("Name", "extra hd", "1.0.0"), "Name-Extra hd-1.0.0.zip")


class Versions(unittest.TestCase):
    def test_latest_version_is_the_first_heading(self):
        self.assertEqual(release.latest_version(fake_repo(), "book"), "1.2.0")

    def test_no_version_heading(self):
        self.assertIsNone(release.latest_version(fake_repo("# Changelog\n\nNothing yet.\n"), "book"))


class Checks(unittest.TestCase):
    def test_a_clean_mod_has_no_errors_or_warnings(self):
        findings = release.check(fake_repo(), "book", "1.2.0", private_words=[])
        self.assertEqual(levels(findings, "error"), [])
        self.assertEqual(levels(findings, "warning"), [])

    def test_missing_changelog_section(self):
        findings = release.check(fake_repo(), "book", "2.0.0", private_words=[])
        self.assertTrue(any("2.0.0" in e for e in levels(findings, "error")))

    def test_not_released_yet_note_warns(self):
        root = fake_repo("# Changelog\n\n## 1.0.0\nNot released yet.\n- New.\n")
        self.assertTrue(levels(release.check(root, "book", "1.0.0", private_words=[]), "warning"))

    def test_junk_files(self):
        root = fake_repo()
        write(os.path.join(root, "book", "mod", "Thumbs.db"), b"x")
        write(os.path.join(root, "book", "mod", "textures", "cover.psd"), b"x")
        self.assertEqual(len(levels(release.check(root, "book", "1.2.0", private_words=[]), "error")), 2)

    def test_windows_user_path_in_a_file(self):
        root = fake_repo()
        write(os.path.join(root, "book", "mod", "notes.txt"), "made in C:\\Users\\someone\\Desktop")
        errors = levels(release.check(root, "book", "1.2.0", private_words=[]), "error")
        self.assertTrue(any("notes.txt" in e for e in errors))

    def test_windows_user_path_in_utf16(self):
        root = fake_repo()
        write(os.path.join(root, "book", "mod", "notes.bin"), "x C:\\Users\\a".encode("utf-16-le"))
        self.assertTrue(levels(release.check(root, "book", "1.2.0", private_words=[]), "error"))

    def test_private_words_from_the_local_config(self):
        root = fake_repo()
        write(os.path.join(root, "book", "mod", "readme.txt"), "by SecretName")
        errors = levels(release.check(root, "book", "1.2.0", private_words=["secretname"]), "error")
        self.assertTrue(any("readme.txt" in e for e in errors))
        # the word itself is never printed
        self.assertFalse(any("secretname" in e.lower() for e in errors))

    def test_script_with_user_name(self):
        root = fake_repo()
        write(os.path.join(root, "book", "mod", "scripts", "x.pex"), pex("x.psc", "someone", "PC"))
        write(os.path.join(root, "book", "mod", "source", "scripts", "x.psc"), "ScriptName x")
        self.assertEqual(len(levels(release.check(root, "book", "1.2.0", private_words=[]), "error")), 2)

    def test_script_without_source_warns(self):
        root = fake_repo()
        write(os.path.join(root, "book", "mod", "scripts", "x.pex"), pex("x.psc"))
        warnings = levels(release.check(root, "book", "1.2.0", private_words=[]), "warning")
        self.assertTrue(any("x.psc" in w for w in warnings))

    def test_plugin_problems_are_included(self):
        root = fake_repo()
        write(os.path.join(root, "book", "mod", "Test Book.esp"), plugin(light=True, own_ids=(0x2000,)))
        self.assertTrue(levels(release.check(root, "book", "1.2.0", private_words=[]), "error"))

    def test_texture_without_mipmaps_warns(self):
        root = fake_repo()
        write(os.path.join(root, "book", "mod", "textures", "book", "cover.dds"), dds(mips=1))
        self.assertTrue(levels(release.check(root, "book", "1.2.0", private_words=[]), "warning"))

    def test_masters_are_listed(self):
        infos = levels(release.check(fake_repo(), "book", "1.2.0", private_words=[]), "info")
        self.assertTrue(any("Skyrim.esm" in i for i in infos))


SPRIGGIT_HEADER = """SpriggitSource:
  PackageName: Spriggit.Yaml.Skyrim
  Version: 0.41
ModKey: Test Book.esp
GameRelease: SkyrimSE
ModHeader:
  Flags:
  - Small
  Author: SilentSilo45
  MasterReferences:
  - Master: Skyrim.esm
    FileSize: 0
"""


class AddedMasters(unittest.TestCase):
    """The CK adds a master when a navmesh of another loaded plugin is touched. Compare with before."""

    def esp(self, root, masters):
        write(os.path.join(root, "book", "mod", "Test Book.esp"), plugin(masters=masters, light=True))

    def test_master_added_since_the_spriggit_text(self):
        root = fake_repo()
        write(os.path.join(root, "book", "source", "spriggit", "Test Book.esp", "RecordData.yaml"), SPRIGGIT_HEADER)
        self.esp(root, ("Skyrim.esm", "Dawnguard.esm"))
        warnings = levels(release.check(root, "book", "1.2.0", private_words=[]), "warning")
        self.assertTrue(any("Dawnguard.esm" in w and "Spriggit" in w for w in warnings), warnings)

    def test_same_masters_as_the_spriggit_text(self):
        root = fake_repo()
        write(os.path.join(root, "book", "source", "spriggit", "Test Book.esp", "RecordData.yaml"), SPRIGGIT_HEADER)
        findings = release.check(root, "book", "1.2.0", private_words=[])
        self.assertEqual(levels(findings, "warning"), [])
        self.assertTrue(any("no new master" in i for i in levels(findings, "info")))

    def test_spriggit_masters_are_read_from_the_header(self):
        text = SPRIGGIT_HEADER + "  - Master: Update.esm\n    FileSize: 0\nModStats:\n  - Master: not a master\n"
        self.assertEqual(release.spriggit_masters(text), ["Skyrim.esm", "Update.esm"])

    @unittest.skipUnless(shutil.which("git"), "git isn't installed")
    def test_master_added_since_the_last_release(self):
        root = fake_repo()
        git(root, "init", "-q")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "1.0.0")
        git(root, "tag", "book-v1.0.0")
        self.esp(root, ("Skyrim.esm", "Dawnguard.esm"))
        warnings = levels(release.check(root, "book", "1.2.0", private_words=[]), "warning")
        self.assertTrue(any("Dawnguard.esm" in w and "book-v1.0.0" in w for w in warnings), warnings)

    def test_the_newest_release_tag_not_after_this_version_is_used(self):
        self.assertEqual(release.last_release_tag(["book-v1.0.0", "book-v1.10.0", "book-v1.2.0", "other-v9.0.0",
                                                   "book-v2.0.0"], "book", "1.10.0"), "book-v1.10.0")
        self.assertEqual(release.last_release_tag(["book-v1.0.0", "book-v1.2.0"], "book", "1.1.0"), "book-v1.0.0")
        self.assertIsNone(release.last_release_tag(["book-v2.0.0"], "book", "1.0.0"))

    def test_nothing_to_compare_with_says_so(self):
        infos = levels(release.check(fake_repo(), "book", "1.2.0", private_words=[]), "info")
        self.assertTrue(any("nothing to compare the masters with" in i for i in infos), infos)


class Zips(unittest.TestCase):
    def test_builds_main_and_optional_zips(self):
        root = fake_repo()
        write(os.path.join(root, "book", "optional", "music", "music", "track.xwm"), b"abc")
        out = os.path.join(root, "out")
        made = release.build_zips(root, "book", "1.2.0", out)
        self.assertEqual([os.path.basename(p) for p in made],
                         ["Moth-Priest-Test-Book-1.2.0.zip", "Moth-Priest-Test-Book-Music-1.2.0.zip"])
        with zipfile.ZipFile(made[0]) as z:
            self.assertEqual(z.namelist(), ["Test Book.esp", "textures/book/cover.dds"])
        with zipfile.ZipFile(made[1]) as z:
            self.assertEqual(z.namelist(), ["music/track.xwm"])

    def test_zips_are_the_same_every_time(self):
        root = fake_repo()
        a = release.build_zips(root, "book", "1.2.0", os.path.join(root, "a"))[0]
        b = release.build_zips(root, "book", "1.2.0", os.path.join(root, "b"))[0]
        with open(a, "rb") as fa, open(b, "rb") as fb:
            self.assertEqual(fa.read(), fb.read())
        with zipfile.ZipFile(a) as z:
            # a fixed date, not the build time, so a rebuild gives the same zip
            self.assertEqual({i.date_time for i in z.infolist()}, {(1980, 1, 1, 0, 0, 0)})

    def test_refuses_to_overwrite(self):
        root = fake_repo()
        out = os.path.join(root, "out")
        release.build_zips(root, "book", "1.2.0", out)
        with self.assertRaises(FileExistsError):
            release.build_zips(root, "book", "1.2.0", out)
        release.build_zips(root, "book", "1.2.0", out, force=True)


class Command(unittest.TestCase):
    def run_cli(self, *argv):
        from mpm import cli
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(list(argv))
        return code, buf.getvalue()

    def test_check_only_makes_no_zip(self):
        root = fake_repo()
        code, text = self.run_cli("release", os.path.join(root, "book"), "--check")
        self.assertEqual(code, 0, text)
        self.assertFalse(os.path.exists(os.path.join(root, "out")))
        self.assertIn("1.2.0", text)

    def test_a_mod_by_its_name_with_mods_repo_set(self):
        from mpm import cli, config
        root = fake_repo()
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=config.Config(mods_repo=root)), redirect_stdout(buf):
            code = cli.main(["release", "book", "--check"])
        self.assertEqual(code, 0, buf.getvalue())
        self.assertIn("1.2.0", buf.getvalue())

    def test_not_a_mod_folder_is_a_refusal(self):
        code, text = self.run_cli("release", tempfile.mkdtemp())
        self.assertEqual(code, 2, text)
        self.assertIn("Refused:", text)

    def test_zips_already_there_are_a_refusal(self):
        root = fake_repo()
        self.assertEqual(self.run_cli("release", os.path.join(root, "book"))[0], 0)
        code, text = self.run_cli("release", os.path.join(root, "book"))
        self.assertEqual(code, 2, text)
        self.assertIn("Refused:", text)

    def test_errors_stop_the_build(self):
        root = fake_repo()
        write(os.path.join(root, "book", "mod", "Thumbs.db"), b"x")
        code, text = self.run_cli("release", os.path.join(root, "book"))
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(os.path.join(root, "out")))

    def test_builds_into_out(self):
        root = fake_repo()
        code, text = self.run_cli("release", os.path.join(root, "book"))
        self.assertEqual(code, 0, text)
        self.assertTrue(os.path.exists(os.path.join(root, "out", "Moth-Priest-Test-Book-1.2.0.zip")))


if __name__ == "__main__":
    unittest.main()
