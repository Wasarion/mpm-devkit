"""mpm vanilla <pattern> [<pattern> ...] [--list] [--out folder] [--force]

Finds files in the game's own archives and copies them out, keeping their game
paths. Patterns are like file names with * wildcards, e.g.
    "meshes/clothes/mothpriest/*"   "*mothpriest*.dds"
Mod archives are never searched. Run it on the PC with the game (see `mpm doctor`).
Exit codes: 0 done, 1 nothing found or an archive can't be read, 2 refused.
"""
import os

from .. import build, vanilla

NAME = "vanilla"
HELP = "find vanilla files in the game's archives and copy them out for reference"


def add_arguments(p):
    p.add_argument("patterns", nargs="+", help='e.g. "meshes/clothes/mothpriest/*"')
    p.add_argument("--list", action="store_true", help="only list what matches, copy nothing")
    p.add_argument("--out", help="where the files go (default: vanilla-reference in the builds folder, "
                                 "never the folder you are in, which may be a repo)")
    p.add_argument("--force", action="store_true", help="replace files that are already there")


def run(args, cfg) -> int:
    if not cfg.game_dir:
        print("Refused: the game folder isn't known: set game_dir in mpm.local.json (see `mpm doctor`).")
        return 2
    data = os.path.join(cfg.game_dir, "Data")
    try:
        found = vanilla.find(data, args.patterns)
    except (OSError, ValueError) as e:
        print(e)
        return 1
    if not found:
        print("Nothing matches in the vanilla archives.")
        return 1
    for m in found:
        print(f"  {m.path}   ({os.path.basename(m.archive)})")
    print(f"{len(found)} file(s).")
    if args.list:
        return 0
    out = os.path.abspath(args.out) if args.out else os.path.join(build.builds_dir(cfg), "vanilla-reference")
    try:
        made = vanilla.extract(found, out, force=args.force)
    except FileExistsError as e:
        print(f"Refused: {e}")
        return 2
    print(f"Copied {len(made)} file(s) to {out}")
    print("These are Bethesda's files: for reference only. Never commit or release them.")
    return 0
