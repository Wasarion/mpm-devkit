"""mpm sheet <mod or folder> [--run WHEN] [--only TEXT] [--columns N]

Puts the pictures of a test run on one page, each with its name; six on a page, then the next one.
For a mod: its newest test run with pictures, or --run 20261231-222545 (the run's folder in <builds>/<mod>/tests/).
For a folder: the pictures in it and below it. The pages (sheet.jpg, or sheet-1.jpg ...) go into that folder, over the
pages made there before; the pictures stay as they are. mpm test makes them itself at the end of a run.
Needs Pillow (py -m pip install pillow). Exit codes: 0 done, 2 refused.
"""
import os

from .. import build, live, mo2sync, sheets

NAME = "sheet"
HELP = "the pictures of a test run (or of a folder) on one page, each with its name"


def add_arguments(p):
    p.add_argument("what", metavar="mod or folder", help="a mod's name (its newest test run with pictures), or a folder of pictures")
    p.add_argument("--run", metavar="WHEN", help="with a mod: this run, e.g. 20261231-222545")
    p.add_argument("--only", metavar="TEXT", default="", help="only pictures with this in their name, or in the name of their test")
    p.add_argument("--columns", type=int, default=2, choices=(1, 2, 3), help="pictures next to each other (default 2)")


def _folder(args, cfg) -> str:
    given = args.what
    if os.path.isdir(given) and not os.path.isdir(os.path.join(given, "mod")):
        if args.run:
            raise mo2sync.Refused("--run goes with a mod's name, not with a folder")
        return os.path.abspath(given)
    _, mod = mo2sync.split_mod(given, cfg.mods_repo)
    runs = os.path.join(build.builds_dir(cfg), mod, "tests")
    if args.run:
        folder = os.path.join(runs, args.run)
        if os.path.basename(args.run) != args.run or not os.path.isdir(folder):
            raise mo2sync.Refused(f"{mod} has no test run {args.run} in {runs}")
        return folder
    folder = sheets.latest_run(runs)
    if not folder:
        raise mo2sync.Refused(f"{mod} has no test run with pictures in {runs}")
    return folder


def run(args, cfg) -> int:
    try:
        if live._pillow() is None:
            raise mo2sync.Refused("a page of pictures needs Pillow: py -m pip install pillow")
        folder = _folder(args, cfg)
        found = sheets.pictures(folder, args.only)
        if not found:
            raise mo2sync.Refused(f"no pictures in {folder}" + (f" with \"{args.only}\" in their name" if args.only else ""))
        pages = sheets.make(found, folder, args.columns)
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    print(f"{len(found)} picture(s) on {len(pages)} page(s):")
    for page in pages:
        print(f"  {page}")
    return 0
