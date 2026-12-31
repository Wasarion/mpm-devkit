"""The pictures of a test run on one page (or a few), each with its name: one look instead of twelve.

A Claude session pays for every picture it opens, and a person has to click through folders. `mpm test` makes the
page itself at the end of a run; `mpm sheet` makes it for an earlier run or for any folder of pictures.
Needs Pillow, as `mpm live` does (mpm/live.py: contact_sheet draws the page).
"""
import os
import re
import shutil
import tempfile

from . import ingame, live

ON_A_PAGE = 6           # more, and the things in them get too small to see
WIDTH = 1560            # a picture wider than this is made smaller before a Claude session sees it
PICTURES = (".png", ".jpg", ".jpeg", ".bmp")
PAGE = re.compile(r"^sheet(-\d+)?\.jpg$", re.I)     # what this module writes at the top of a run's folder


def pictures(folder: str, only: str = "", a_run: bool = True) -> list:
    """The pictures in this folder and those below it, by folder and in the order they were taken.
    a_run: a folder the kit made. There a sheet.jpg at the top is a page of ours, so it is left out."""
    found = []
    for top, dirs, names in os.walk(folder):
        dirs.sort()
        here = [os.path.join(top, n) for n in names if n.lower().endswith(PICTURES)
                and not (a_run and top == folder and PAGE.match(n))
                and only.lower() in os.path.join(os.path.relpath(top, folder), n).lower()]
        found += sorted(here, key=lambda p: (os.path.getmtime(p), p))
    return found


def latest_run(runs: str) -> str:
    """The newest run in <builds>/<mod>/tests that has pictures, or ""."""
    for name in sorted(os.listdir(runs), reverse=True) if os.path.isdir(runs) else []:
        if os.path.isdir(os.path.join(runs, name)) and pictures(os.path.join(runs, name)):
            return os.path.join(runs, name)
    return ""


def labels(paths: list) -> list:
    """What to write on each picture: its name, and its test (the folder) when the name alone doesn't say enough: two
    tests with the same name for a picture, or the picture of a test that failed."""
    names = [os.path.splitext(os.path.basename(p))[0] for p in paths]
    return [f"{name} - {os.path.basename(os.path.dirname(path))}" if names.count(name) > 1 or name == ingame.FAILED_PICTURE else name
            for path, name in zip(paths, names)]


def readable(paths: list) -> tuple:
    """(the pictures that can be opened, the others)"""
    good, bad = [], []
    for path in paths:
        try:
            with live._pillow().open(path) as im:
                im.load()
            good.append(path)
        except (OSError, ValueError, SyntaxError):      # what Pillow says about a broken picture
            bad.append(path)
    return good, bad


def make(paths: list, folder: str, columns: int = 2) -> list:
    """The pages, in this folder of the kit's own: sheet.jpg, or sheet-1.jpg, sheet-2.jpg ... They are all drawn before
    the pages of an earlier time go."""
    names, work = labels(paths), tempfile.mkdtemp(prefix="mpm-sheet-")
    try:
        starts = range(0, len(paths), ON_A_PAGE)
        drawn = [live.contact_sheet(paths[i:i + ON_A_PAGE], os.path.join(work, f"sheet-{n}.jpg" if len(starts) > 1 else "sheet.jpg"),
                                    columns, WIDTH, names[i:i + ON_A_PAGE]) for n, i in enumerate(starts, 1)]
        os.makedirs(folder, exist_ok=True)
        for name in os.listdir(folder):
            if PAGE.match(name):
                os.remove(os.path.join(folder, name))
        return [shutil.move(page, os.path.join(folder, os.path.basename(page))) for page in drawn]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def after_a_run(folder: str) -> list:
    """The pages of a run that just ended. [] when it has fewer than two pictures, or a page can't be made: a test
    run's result must never hang on this."""
    try:
        found = readable(pictures(folder))[0] if live._pillow() else []
        return make(found, folder) if len(found) > 1 else []
    except Exception:
        return []
