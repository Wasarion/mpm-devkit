"""mpm navmesh <mod> [--cell NAME] [--all] [--no-things] [--fix-grid] [--limit N]

Checks the navmeshes in a mod's plugin text, the paths people walk on: triangles upside down, or that are only a line; sides that
lead to the wrong triangle, or one way only; triangles side by side that aren't joined; a lookup grid that doesn't know
every triangle (people stand still there; it happens when a corner was moved after the Creation Kit finalised the
navmesh); and, in the mod's own rooms, things that stand on a path and paths with no floor under them (mpm/navmesh.py).

Some of the game's own navmeshes have such faults too. In one of the game's that the mod changes, only what the game's doesn't
have is shown; --all shows everything.

--fix-grid makes the lookup grids anew in the text, and nothing else. Then build the plugin: py mpm.py text-done <mod>.
Without it this only reads. Exit codes: 0 nothing found, 1 something to look at, 2 refused.
"""
import os

from .. import build, mo2sync, navmesh, records, standing
from . import find, measure

NAME = "navmesh"
HELP = "check the paths people walk on in a mod's plugin: wrong triangles, an old lookup grid, things in the way"
GRID = "not in the lookup grid"


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    p.add_argument("--cell", default="", metavar="NAME", help="only cells with this in their name")
    p.add_argument("--all", action="store_true", help="also the faults that the game's own navmesh has")
    p.add_argument("--no-things", action="store_true", help="only the navmesh itself, not what stands on it (quicker; needs no game files)")
    p.add_argument("--fix-grid", action="store_true", help="make the lookup grids anew in the mod's text")
    p.add_argument("--limit", type=int, default=15, metavar="N", help="at most so many of each kind (default: 15)")


def _show(title: str, found: list, limit: int) -> None:
    print(title)
    for kind in dict.fromkeys(f.kind for f in found):
        same = [f for f in found if f.kind == kind]
        print(f"    {kind}: {len(same)}")
        for f in same[:limit]:
            print("      " + (f"triangle {f.triangle}: " if f.triangle >= 0 else "") + f.text)
        if len(same) > limit:
            print(f"      ... and {len(same) - limit} more: --limit {len(same)}")


class Things:
    """The things of the mod's own rooms with their meshes, read only when a room needs them."""

    def __init__(self, cfg, repo: str, folder: str):
        self.cfg, self.index, self.why = cfg, None, ""
        game = records.sources_in(os.path.join(build.builds_dir(cfg), "vanilla-reference", "spriggit"))
        if not cfg.game_dir or not game:
            self.why = ("the game's folder isn't known" if not cfg.game_dir else
                        "the game's text isn't in the builds folder's vanilla-reference\\spriggit: make it with py mpm.py spriggit to-text")
            return
        everything = game + find.mod_sources(repo)
        self.index = records.Index(os.path.join(build.builds_dir(cfg), "records.sqlite"), say=lambda t: print(f"  {t}", flush=True))
        self.index.refresh(everything)
        self.folders = {s.plugin: s.folder for s in everything}
        self.meshes = measure.Meshes(os.path.join(cfg.game_dir, "Data"), os.path.join(folder, "mod"),
                                     measure.mods_in_use(mo2sync.instance_mo2(cfg), os.path.join(folder, "mod")))
        self.unknown = set()

    def placed(self, text: str) -> list:
        things = measure.things_in(text, self.index, self.folders, self.meshes, self.unknown)
        return [standing.Placed(t) for t in things if t.mesh.triangles]

    def close(self) -> None:
        if self.index:
            self.index.close()


def run(args, cfg) -> int:
    things = None
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        folder = os.path.join(repo, mod)
        sources = records.sources_in(os.path.join(folder, "source", "spriggit"))
        if not sources:
            raise mo2sync.Refused(f"no plugin text in {os.path.join(folder, 'source', 'spriggit')}: py mpm.py spriggit save {args.mod}")
        wanted = [(s, name, path) for s in sources for name, path in navmesh.cells(s.folder, args.cell)]
        if not wanted:
            print(f"{mod}: no navmesh" + (f" in a cell with '{args.cell}' in its name." if args.cell else "."))
            return 0
        reference = os.path.join(build.builds_dir(cfg), "vanilla-reference", "spriggit")
        if not args.no_things:
            things = Things(cfg, repo, folder)
            if things.why:
                print(f"What stands on the paths isn't looked at: {things.why}.")
        if not os.path.isdir(reference) and not args.all:
            print("The game's text isn't here to compare with: a fault in one of the game's navmeshes may be the game's own.")
        wrong = count = triangles = 0
        for source, name, path in wanted:
            text, own = navmesh.read_text(path), {}
            try:
                navs = navmesh.in_text(text)
            except navmesh.Broken as e:
                print(f"{name}: can't read a navmesh of it: {e}")
                wrong += 1
                continue
            if not args.all:
                own = navmesh.games_own(reference, source.folder, path)
            ours = os.path.basename(os.path.dirname(path)).endswith("_" + source.plugin) and os.sep + "Cells" + os.sep in path
            placed = things.placed(text) if things and things.index and ours else []
            for nav in navs:
                pieces = len(navmesh.parts(nav))
                if pieces > 1 and (nav.form not in own or pieces > len(navmesh.parts(own[nav.form]))):
                    print(f"  {name}, navmesh {nav.form[:6]}: in {pieces} parts. Nobody walks from one to another, unless a door joins them.")
                count, triangles = count + 1, triangles + len(nav.triangles)
                found = navmesh.new_faults(nav, own)
                if args.fix_grid and any(f.kind == GRID for f in found):
                    text = navmesh.with_new_grid(text, nav.form, navmesh.wanted_grid(nav))
                    print(f"{name}, navmesh {nav.form[:6]}: made its lookup grid anew ({sum(f.kind == GRID for f in found)} "
                          "triangle(s) weren't all in it)")
                    with open(path, "w", encoding="utf-8", newline="") as f:
                        f.write(text)
                    found = [f for f in found if f.kind != GRID]
                if placed:
                    found += navmesh.against(nav, placed)
                if found:
                    wrong += len(found)
                    _show(f"  {name}, navmesh {nav.form[:6]} ({len(nav.triangles)} triangles):", found, args.limit)
        if things and things.index:
            measure.say_meshes(things.meshes, things.unknown)
        print(f"{mod}: {count} navmesh(es) with {triangles} triangles in {len(wanted)} cell(s): "
              + (f"{wrong} thing(s) to look at." if wrong else "nothing wrong."))
        return 1 if wrong else 0
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    finally:
        if things:
            things.close()
