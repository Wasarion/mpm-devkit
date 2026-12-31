"""The pictures of a test run on one page (or a few), each with its name: one look instead of twelve.

A Claude session pays for every picture it opens, and a person has to click through folders. `mpm test` makes the
page itself at the end of a run; `mpm sheet` makes it for an earlier run or for any folder of pictures.
Needs Pillow, as `mpm live` does (mpm/live.py: contact_sheet draws the page).
"""
import os
import re

from . import live

ON_A_PAGE = 6           # more, and the things in them get too small to see
WIDTH = 1560            # a picture wider than this is made smaller before a Claude session sees it
PICTURES = (".png", ".jpg", ".jpeg", ".bmp")
PAGE = re.compile(r"^sheet(-\d+)?\.jpg$", re.I)     # what this module writes


def pictures(folder: str, only: str = "") -> list:
    """The pictures in this folder and those below it, by folder and in the order they were taken. Never our own pages."""
    found = []
    for top, dirs, names in os.walk(folder):
        dirs.sort()
        here = [os.path.join(top, n) for n in names if n.lower().endswith(PICTURES) and not PAGE.match(n)
                and only.lower() in os.path.join(os.path.relpath(top, folder), n).lower()]
        found += sorted(here, key=lambda p: (os.path.getmtime(p), p))
    return found


def latest_run(runs: str) -> str:
    """The newest run in <builds>/<mod>/tests that has pictures, or ""."""
    for name in sorted(os.listdir(runs), reverse=True) if os.path.isdir(runs) else []:
        if os.path.isdir(os.path.join(runs, name)) and pictures(os.path.join(runs, name)):
            return os.path.join(runs, name)
    return ""


def make(paths: list, folder: str, columns: int = 2) -> list:
    """The pages, in this folder: sheet.jpg, or sheet-1.jpg, sheet-2.jpg ... The pages of an earlier time go first."""
    for name in os.listdir(folder):
        if PAGE.match(name):
            os.remove(os.path.join(folder, name))
    pages = [paths[i:i + ON_A_PAGE] for i in range(0, len(paths), ON_A_PAGE)]
    return [live.contact_sheet(page, os.path.join(folder, f"sheet-{n}.jpg" if len(pages) > 1 else "sheet.jpg"), columns, WIDTH)
            for n, page in enumerate(pages, 1)]


def after_a_run(folder: str) -> list:
    """The pages of a run that just ended. [] when it has fewer than two pictures, or a page can't be made: a test
    run's result must never hang on this."""
    try:
        found = pictures(folder)
        return make(found, folder) if len(found) > 1 and live._pillow() else []
    except Exception:
        return []
