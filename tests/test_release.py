import io
import os
import sys
import unittest
import zipfile
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from mpm import release  # noqa: E402
from helpers import fake_repo, write, pex, plugin, dds  # noqa: E402

# The mods repo (Wasarion/moth-priest-mods), for the checks against the real mods. GitHub's test run checks it out
# next to the kit; on a PC without it those tests are skipped.
REPO = os.environ.get("MPM_MODS_REPO", "")


def levels(findings, level):
    return [text for lvl, text in findings if lvl == level]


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
