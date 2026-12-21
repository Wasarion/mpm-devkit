"""mpm layout joins <piece> [--all] [--kit Dwe]

Builds a ruin (or any interior) from a written layout file (mpm/layout.py says how one is written), with the
pieces joined the way the game's own ruins join them (mpm/joins.py).

    py mpm.py layout joins DweRmLgCorIn01     how vanilla puts other pieces next to this one
                                              (--all: also the joins it uses only once)

The joins are learnt once from the game's text (<builds>/vanilla-reference/spriggit, made with
`mpm spriggit to-text`) and kept in <builds>/layout/, made again when that text changes.
Only reads. Exit codes: 0 fine, 1 nothing found, 2 refused.
"""
import os

from .. import build, joins, mo2sync, records

NAME = "layout"
HELP = "build a ruin from a written layout: the joins vanilla uses, and (later) check, picture, place"


def add_arguments(p):
    sub = p.add_subparsers(dest="action", required=True, metavar="<action>")
    j = sub.add_parser("joins", help="how vanilla puts other pieces next to this one",
                       description="how vanilla puts other pieces next to this one")
    j.add_argument("piece", help="a kit piece's editor ID, e.g. DweHallBg1way01")
    j.add_argument("--all", action="store_true", help="also the joins vanilla uses only once")
    j.add_argument("--kit", default="Dwe", help="the letters the editor IDs of the kit's pieces start with (default: Dwe, the Dwarven kit and its clutter)")


def vanilla_joins(cfg, kit: str, say=print) -> joins.Joins:
    """The joins of a kit, from the kept file when the vanilla text hasn't changed since, else learnt again."""
    folder = os.path.join(build.builds_dir(cfg), "vanilla-reference", "spriggit")
    sources = records.sources_in(folder)
    if not sources:
        raise mo2sync.Refused(f"the game's text isn't in {folder}: make it with py mpm.py spriggit to-text")
    stamp = f"v{joins.VERSION} " + " ".join(f"{s.plugin}={s.stamp}" for s in sources)
    path = os.path.join(build.builds_dir(cfg), "layout", f"joins-{kit}.json")
    if os.path.isfile(path):
        kept = joins.load(path)
        if kept.stamp == stamp:
            return kept
    say(f"  learning how vanilla joins the {kit} pieces (only when the game's text has changed)")
    index = records.Index(os.path.join(build.builds_dir(cfg), "records.sqlite"), say=lambda t: say(f"  {t}"))
    try:
        index.refresh(sources)
        learnt = joins.learn(index, kit, stamp)
    finally:
        index.close()
    joins.save(learnt, path)
    return learnt


def _times(n: int) -> str:
    return f"{n} time" + ("" if n == 1 else "s")


def run(args, cfg) -> int:
    try:
        found = vanilla_joins(cfg, args.kit).around(args.piece)
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    if not found:
        print(f"Vanilla never puts a {args.kit} piece next to {args.piece} (or there is no such piece).")
        return 1
    shown = [(side, j) for side, j in found if args.all or j.count > 1]
    print(f"How the game's own ruins put pieces next to {args.piece} (offset in its own frame, north = +y):")
    for side, j in shown:
        print(f"  {side}: {j.other} at {j.dx}, {j.dy}, {j.dz}, turned {j.turn} ({_times(j.count)})")
    if len(shown) < len(found):
        print(f"  ... and {len(found) - len(shown)} that vanilla uses only once (--all shows them)")
    return 0
