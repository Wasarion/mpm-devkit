"""The checks `mpm ready` added for the start of a session: GitHub fetched first (--fetch), the
kit copy against GitHub's main, SKSE and DevBench for in-game tests, Python add-ons the builds need."""
import argparse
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
from mpm import config, ready  # noqa: E402
from mpm.commands import ready as ready_command  # noqa: E402
from helpers import write  # noqa: E402
from test_mo2sync import git  # noqa: E402


def texts(checks, level=None):
    return "\n".join(c.text for c in checks if level is None or c.level == level)


def kit_clone():
    """A kit clone with main committed: mpm.py, mpm/a.py, a picture, and tests (which aren't copied)."""
    repo = tempfile.mkdtemp(prefix="mpm-kitrepo-")
    write(os.path.join(repo, "mpm.py"), b"print('mpm')\n")
    write(os.path.join(repo, "mpm", "a.py"), b"A = 1\n")
    write(os.path.join(repo, "mpm", "icons", "moth-16.png"), b"\x89PNG\r\n\x1a\nbinary\r\n")
    write(os.path.join(repo, "tests", "test_a.py"), b"# test\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "kit")
    return repo


def copy_of(repo):
    """The kit as it's copied onto the PC: everything but tests/ and .github/, text with Windows line ends."""
    kit = tempfile.mkdtemp(prefix="mpm-kit-")
    write(os.path.join(kit, "mpm.py"), b"print('mpm')\r\n")
    write(os.path.join(kit, "mpm", "a.py"), b"A = 1\r\n")
    write(os.path.join(kit, "mpm", "icons", "moth-16.png"), b"\x89PNG\r\n\x1a\nbinary\r\n")
    write(os.path.join(kit, "mpm.local.json"), b"{}")      # not in the repo: ignored
    return kit


@unittest.skipUnless(shutil.which("git"), "git isn't installed")
class KitCopy(unittest.TestCase):
    def test_a_copy_that_matches_main(self):
        repo = kit_clone()
        found = ready.kit_copy(copy_of(repo), repo, ref="main")
        self.assertEqual([c.level for c in found], ["ok"], texts(found))
        self.assertIn("matches", found[0].text)

    def test_a_copy_behind_main(self):
        repo = kit_clone()
        kit = copy_of(repo)
        write(os.path.join(repo, "mpm", "a.py"), b"A = 2\n")
        write(os.path.join(repo, "mpm", "b.py"), b"B = 1\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "newer")
        found = ready.kit_copy(kit, repo, ref="main")
        self.assertEqual([c.level for c in found], ["warn"])
        self.assertIn("2 file(s)", found[0].text)

    def test_no_kit_repo_setting(self):
        found = ready.kit_copy(tempfile.mkdtemp(), "", ref="main")
        self.assertEqual([c.level for c in found], ["info"])
        self.assertIn("kit_repo", found[0].text)

    def test_running_from_the_clone_itself(self):
        repo = kit_clone()
        found = ready.kit_copy(repo, repo, ref="main")
        self.assertEqual([c.level for c in found], ["info"])
        self.assertIn("clone", found[0].text)


class FakeMo2:
    def __init__(self, mods_dir, on):
        self.mods_dir, self.on = mods_dir, on

    def mod_dir(self, name):
        return os.path.join(self.mods_dir, name)

    def profiles(self):
        return {"Mod Dev": set(self.on), "Step Guide 3.0": {"DevBench"}}


def ingame_setup(skse=True, devbench_on=True):
    game = tempfile.mkdtemp(prefix="mpm-game-")
    if skse:
        write(os.path.join(game, "skse64_loader.exe"), b"x")
    mods = tempfile.mkdtemp(prefix="mpm-mods-")
    write(os.path.join(mods, "DevBench", "SKSE", "Plugins", "devbench.dll"), b"x")
    return config.Config(game_dir=game), FakeMo2(mods, ["DevBench"] if devbench_on else ["Something else"])


class InGame(unittest.TestCase):
    def test_all_there_game_closed(self):
        cfg, m = ingame_setup()
        found = ready.ingame(cfg, m, game_open=False, health=None)
        self.assertEqual({c.level for c in found}, {"ok"}, texts(found))
        self.assertIn("SKSE", texts(found))
        self.assertIn("DevBench is on in Mod Dev", texts(found))

    def test_no_skse(self):
        cfg, m = ingame_setup(skse=False)
        self.assertIn("SKSE", texts(ready.ingame(cfg, m, game_open=False, health=None), "warn"))

    def test_devbench_not_on_in_mod_dev(self):
        cfg, m = ingame_setup(devbench_on=False)
        self.assertIn("DevBench", texts(ready.ingame(cfg, m, game_open=False, health=None), "warn"))

    def test_game_open_and_devbench_answers(self):
        cfg, m = ingame_setup()
        found = ready.ingame(cfg, m, game_open=True, health=lambda: {"playerLoaded": True})
        self.assertIn("DevBench answers", texts(found, "ok"))

    def test_game_open_and_devbench_silent(self):
        cfg, m = ingame_setup()

        def silent():
            raise ready.ingame_mod.Refused("doesn't answer")
        found = ready.ingame(cfg, m, game_open=True, health=silent)
        self.assertIn("DevBench doesn't answer", texts(found, "warn"))


def mod_with_build(repo, name, script):
    folder = os.path.join(repo, name)
    write(os.path.join(folder, "mod", "x.txt"), b"x")
    write(os.path.join(folder, "source", "make.py"), script)
    write(os.path.join(folder, "source", "helper.py"), b"import json\n")
    with open(os.path.join(folder, "mod.json"), "w", encoding="utf-8") as f:
        json.dump({"build": [{"name": "make", "run": ["{python}", "source/make.py", "{out}"],
                              "inputs": ["source/make.py", "source/helper.py"], "outputs": ["x.nif"]}]}, f)


class AddOns(unittest.TestCase):
    def test_what_the_builds_import(self):
        repo = tempfile.mkdtemp(prefix="mpm-repo-")
        mod_with_build(repo, "moth", b"import os\nimport numpy as np\nfrom PIL import Image\nimport helper\n"
                                     b"from scipy.spatial import cKDTree\n")
        mod_with_build(repo, "book", b"import struct\n")
        self.assertEqual(ready.addons_needed(repo), {"numpy": ["moth"], "Pillow": ["moth"], "scipy": ["moth"]})

    def test_one_missing(self):
        repo = tempfile.mkdtemp(prefix="mpm-repo-")
        mod_with_build(repo, "moth", b"import numpy\nfrom PIL import Image\n")
        found = ready.addons(repo, installed=lambda module: module != "numpy")
        self.assertEqual([c.level for c in found], ["warn"])
        self.assertIn("numpy", found[0].text)
        self.assertIn("pip install numpy", found[0].text)

    def test_all_installed(self):
        repo = tempfile.mkdtemp(prefix="mpm-repo-")
        mod_with_build(repo, "moth", b"from PIL import Image\n")
        found = ready.addons(repo, installed=lambda module: True)
        self.assertEqual([c.level for c in found], ["ok"])
        self.assertIn("Pillow", found[0].text)

    def test_no_builds_need_any(self):
        repo = tempfile.mkdtemp(prefix="mpm-repo-")
        mod_with_build(repo, "book", b"import struct\n")
        self.assertEqual(ready.addons(repo, installed=lambda module: False), [])


class Fetch(unittest.TestCase):
    def test_fetch_asks_github_first(self):
        cfg = config.Config(mods_repo="R1", kit_repo="R2")
        calls = []
        with mock.patch.object(ready.release, "run_git", side_effect=lambda repo, *a: calls.append((repo, a)) or b""), \
                mock.patch.object(ready, "checks", return_value=[ready.Check("Tools", "ok", "fine")]), \
                redirect_stdout(io.StringIO()) as out:
            ready_command.run(argparse.Namespace(fetch=True), cfg)
        self.assertIn(("R1", ("fetch", "--quiet")), calls)
        self.assertIn(("R2", ("fetch", "--quiet")), calls)
        self.assertIn("Fetched", out.getvalue())

    def test_no_fetch_without_asking(self):
        with mock.patch.object(ready.release, "run_git") as g, \
                mock.patch.object(ready, "checks", return_value=[]), redirect_stdout(io.StringIO()):
            ready_command.run(argparse.Namespace(fetch=False), config.Config(mods_repo="R1"))
        g.assert_not_called()

    def test_the_kit_repo_setting(self):
        local = os.path.join(tempfile.mkdtemp(), "mpm.local.json")
        with open(local, "w", encoding="utf-8") as f:
            f.write('{"kit_repo": "H:/x/mpm-devkit"}')
        self.assertEqual(config.load(local, env={}).kit_repo, "H:/x/mpm-devkit")


if __name__ == "__main__":
    unittest.main()
