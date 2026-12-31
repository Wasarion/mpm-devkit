"""mpm sheet <mod or folder> [--run WHEN] [--only TEXT] [--columns N]

Puts the pictures of a test run on one page, each with its name; six on a page, then the next one.
For a mod: its newest test run with pictures, or --run 20261231-222545 (the run's folder in <builds>/<mod>/tests/).
The pages (sheet.jpg, or sheet-1.jpg ...) go into the run's folder, over the pages made there before. mpm test makes them
itself at the end of a run.
For a folder: the pictures in it and below it. Nothing is written there: the pages go into <builds>/sheets/<time>/.
A picture that can't be opened is named and left out.
Needs Pillow (py -m pip install pillow). Exit codes: 0 done, 2 refused.
"""
import os
import time

from .. import build, live, mo2sync, sheets

NAME = "sheet"
HELP = "the pictures of a test run (or of a folder) on one page, each with its name"


def add_arguments(p):
    p.add_argument("what", metavar="mod or folder", help="a mod's name (its newest test run with pictures), or a folder of pictures")
    p.add_argument("--run", metavar="WHEN", help="with a mod: this run, e.g. 20261231-222545")
    p.add_argument("--only", metavar="TEXT", default="", help="only pictures with this in their name, or in the name of their test")
    p.add_argument("--columns", type=int, default=2, choices=(1, 2, 3), help="pictures next to each other (default 2)")


def _folder(args, cfg) -> tuple:
    """(the folder with the pictures, where the pages go). A mod's name wins over a folder of that name here."""
    given = args.what
    a_mod = given == os.path.basename(given) and cfg.mods_repo and os.path.isdir(os.path.join(cfg.mods_repo, given, "mod"))
    if not a_mod and os.path.isdir(given) and not os.path.isdir(os.path.join(given, "mod")):
        if args.run:
            raise mo2sync.Refused("--run goes with a mod's name, not with a folder")
        return os.path.abspath(given), os.path.join(build.builds_dir(cfg), "sheets", time.strftime("%Y%m%d-%H%M%S"))
    mod = given if a_mod else mo2sync.split_mod(given, cfg.mods_repo)[1]
    runs = os.path.join(build.builds_dir(cfg), mod, "tests")
    if args.run:
        if args.run not in (os.listdir(runs) if os.path.isdir(runs) else []):
            raise mo2sync.Refused(f"{mod} has no test run {args.run} in {runs}")
        return (os.path.join(runs, args.run),) * 2
    folder = sheets.latest_run(runs)
    if not folder:
        raise mo2sync.Refused(f"{mod} has no test run with pictures in {runs}")
    return folder, folder


def run(args, cfg) -> int:
    try:
        if live._pillow() is None:
            raise mo2sync.Refused("a page of pictures needs Pillow: py -m pip install pillow")
        folder, out = _folder(args, cfg)
        found, broken = sheets.readable(sheets.pictures(folder, args.only, a_run=folder == out))
        for path in broken:
            print(f"  left out, it can't be opened: {path}")
        if not found:
            raise mo2sync.Refused(f"no pictures in {folder}" + (f" with \"{args.only}\" in their name" if args.only else ""))
        pages = sheets.make(found, out, args.columns)
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    print(f"{len(found)} picture(s) of {folder} on {len(pages)} page(s):")
    for page in pages:
        print(f"  {page}")
    return 0
