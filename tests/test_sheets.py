"""mpm sheet: a test run's pictures on one page."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, live, sheets  # noqa: E402
from helpers import run_mpm, write  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="mpm-sheet-")
        self.repo = os.path.join(self.root, "mods")
        os.makedirs(os.path.join(self.repo, "book", "mod"))
        self.cfg = config.Config(mods_repo=self.repo, builds=os.path.join(self.root, "builds"))
        self.runs = os.path.join(self.root, "builds", "book", "tests")

    def picture(self, *where, colour=(200, 200, 220), at=1000):
        path = os.path.join(self.runs, *where)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        live._pillow().new("RGB", (320, 180), colour).save(path)
        os.utime(path, (at, at))
        return path

    def mpm(self, *argv):
        return run_mpm(["sheet", *argv], self.cfg)


@unittest.skipUnless(live._pillow(), "Pillow isn't installed")
class Pages(Case):
    def test_the_newest_run_with_pictures(self):
        self.picture("20260101-100000", "old.png")
        self.picture("20260102-100000", "The room", "b.png", at=1000)
        self.picture("20260102-100000", "The room", "a.png", at=2000)
        write(os.path.join(self.runs, "20260103-100000", "results.json"), "{}")      # newer, without pictures
        code, said = self.mpm("book")
        self.assertEqual(code, 0, said)
        self.assertIn("2 picture(s) of", said)
        page = os.path.join(self.runs, "20260102-100000", "sheet.jpg")
        self.assertIn(page, said)
        with live._pillow().open(page) as im:
            self.assertEqual(im.size[0], sheets.WIDTH)
        self.assertEqual([os.path.basename(p) for p in sheets.pictures(os.path.dirname(page))], ["b.png", "a.png"])

    def test_the_name_is_written_on_the_picture(self):
        path = self.picture("r", "mo-porch.png", colour=(255, 255, 255))
        page = live.contact_sheet([path], os.path.join(self.root, "p.jpg"), 1, 320)
        with live._pillow().open(page) as im:
            self.assertLess(sum(im.getpixel((2, 2))), 150)          # the dark strip
            self.assertGreater(sum(im.getpixel((310, 170))), 700)

    def test_more_than_a_page_and_fewer_the_next_time(self):
        for n in range(7):
            self.picture("20260102-100000", f"p{n}.png", at=1000 + n)
        code, said = self.mpm("book", "--run", "20260102-100000")
        self.assertIn("on 2 page(s)", said)
        code, said = self.mpm("book", "--only", "P3")
        self.assertIn("on 1 page(s)", said)
        left = sorted(n for n in os.listdir(os.path.join(self.runs, "20260102-100000")) if n.startswith("sheet"))
        self.assertEqual(left, ["sheet.jpg"])                       # no page of the time before is left

    def test_any_folder(self):
        folder = os.path.dirname(self.picture("20260102-100000", "a.png"))
        mine = self.picture("20260102-100000", "Sheet-3.jpg")       # a person's own picture, with a name like ours
        code, said = self.mpm(folder)
        self.assertEqual(code, 0, said)
        self.assertIn("2 picture(s)", said)
        self.assertEqual(sorted(os.listdir(folder)), ["Sheet-3.jpg", "a.png"])
        self.assertTrue(os.path.isfile(mine))
        self.assertIn(os.path.join(self.root, "builds", "sheets"), said)

    def test_a_broken_picture_is_named_and_the_rest_is_shown(self):
        folder = os.path.dirname(self.picture("20260102-100000", "a.png"))
        self.picture("20260102-100000", "b.png")
        write(os.path.join(folder, "broken.png"), b"not a picture")
        code, said = self.mpm("book")
        self.assertEqual(code, 0, said)
        self.assertIn("broken.png", said)
        self.assertEqual(sheets.after_a_run(folder), [os.path.join(folder, "sheet.jpg")])

    def test_only_a_run_of_this_mod(self):
        self.picture("20260102-100000", "a.png")
        for run in ("..", ".", "../tests"):
            self.assertEqual(self.mpm("book", "--run", run)[0], 2)

    def test_after_a_run_it_never_stops_the_run(self):
        folder = os.path.dirname(self.picture("20260102-100000", "a.png"))
        self.assertEqual(sheets.after_a_run(folder), [])            # one picture needs no page
        write(os.path.join(folder, "broken.png"), b"not a picture")
        self.assertEqual(sheets.after_a_run(folder), [])


class Labels(unittest.TestCase):
    def test_the_tests_name_when_the_pictures_name_isnt_enough(self):
        paths = [os.path.join("run", *p) for p in (("A", "door.png"), ("B", "door.png"), ("B", "lamp.png"), ("C", "as it failed.png"))]
        self.assertEqual(sheets.labels(paths), ["door - A", "door - B", "lamp", "as it failed - C"])


class Refusals(Case):
    def test_what_isnt_there(self):
        with mock.patch.object(live, "_pillow", return_value=object()):
            for argv, word in ((["book"], "no test run"), (["book", "--run", "x"], "no test run x"),
                               (["book", "--run", "..", ], "no test run"), ([self.root, "--run", "x"], "--run"), (["nope"], "nope")):
                code, said = self.mpm(*argv)
                self.assertEqual(code, 2, said)
                self.assertIn(word, said)

    def test_without_pillow(self):
        with mock.patch.object(live, "_pillow", return_value=None):
            code, said = self.mpm("book")
        self.assertEqual(code, 2)
        self.assertIn("pip install pillow", said)


if __name__ == "__main__":
    unittest.main()
