"""mpm find <name, words or form ID> [--type T] [--uses | --placed] [--all] [--limit N]
   mpm find --near X,Y[,Z] [--in CELL] [--within N] [<part of a name>]

Looks a record up in the game's own plugins and ours, from their Spriggit text (mpm/records.py), and
answers in a few lines:
- a name, a form ID, or words from a name or a spoken line: the one record, short and with names after the
  form IDs; or a list, when several match;
- --uses: which records name it;  --placed: where it stands;
- --near: what stands around a point (in Tamriel, or in the cell or worldspace --in names).
The vanilla text is in <builds>/vanilla-reference/spriggit/<plugin>/ (made once with mpm spriggit to-text), ours
in the mods repo. The first run reads them all, which takes some minutes; after that only what changed.
Only reads. Exit codes: 0 found, 1 nothing found, 2 refused.
"""
import os

from .. import build, mo2sync, records

NAME = "find"
HELP = "look up a record of the game or of our mods: what it is, who uses it, where it stands"


def add_arguments(p):
    p.add_argument("text", nargs="?", default="", help="an editor ID or part of one, a name, words someone says, or a form ID")
    p.add_argument("--type", default="", help="only this type, as Spriggit's folder is called (Npcs, Packages, Quests...)")
    p.add_argument("--uses", action="store_true", help="the records that name it")
    p.add_argument("--placed", action="store_true", help="where it stands in the world")
    p.add_argument("--near", metavar="X,Y[,Z]", help="what stands around this point")
    p.add_argument("--in", dest="place", default="Tamriel", metavar="CELL", help="with --near: the cell or worldspace (default: Tamriel)")
    p.add_argument("--within", type=float, default=500, metavar="N", help="with --near: so many units around it (default: 500)")
    p.add_argument("--all", action="store_true", help="every line of the record as it is, nothing left out")
    p.add_argument("--limit", type=int, default=30, metavar="N", help="at most so many in a list (default: 30)")


def mod_sources(repo: str) -> list:
    """The Spriggit text of each of our mods in the repo."""
    found = []
    for name in sorted(os.listdir(repo)) if repo and os.path.isdir(repo) else []:
        found += records.sources_in(os.path.join(repo, name, "source", "spriggit"))
    return found


def line_of(r, index) -> str:
    what = f'{r.edid or "(no name)"}' + (f' "{r.name[:90]}"' if r.name else "")
    if r.type == "ref":
        at = f" at {r.x:.0f}, {r.y:.0f}, {r.z:.0f}" if r.x is not None else ""
        what = (r.edid + " " if r.edid else "") + f"= {index.name_of(r.base) or r.base} in {r.place}{at}"
    owner = "" if r.form.endswith(":" + r.plugin) else f"  [changed by {r.plugin}]"
    return f"{r.form}  {r.type:<10} {what}{owner}"


def show(found: list, limit: int, text) -> None:
    for item in found[:limit]:
        print(text(item))
    if len(found) > limit:
        print(f"... and {len(found) - limit} more: --limit {len(found)}, or ask for less")


def run(args, cfg) -> int:
    index = None
    try:
        at = None
        if args.near:
            try:
                at = tuple(float(n) for n in args.near.split(","))
            except ValueError:
                at = ()
            if len(at) not in (2, 3):
                raise mo2sync.Refused("--near needs two or three numbers: --near 140269,34150 (or --near=-13595,7200)")
        elif not args.text:
            raise mo2sync.Refused("say what to look for: a name, words or a form ID (or --near X,Y)")
        vanilla = os.path.join(build.builds_dir(cfg), "vanilla-reference", "spriggit")
        sources = records.sources_in(vanilla) + mod_sources(mo2sync.mods_repo_here(cfg.mods_repo))
        if not sources:
            raise mo2sync.Refused(f"no plugin text to look in: {vanilla} is empty (mpm spriggit to-text makes it), and no mods repo was found.")
        index = records.Index(os.path.join(build.builds_dir(cfg), "records.sqlite"), say=lambda t: print(f"  {t}", flush=True))
        index.refresh(sources)
        folders = {s.plugin: s.folder for s in sources}
        if at:
            found = index.near(args.place, at, args.within)
            texts = [(d, line_of(r, index)) for d, r in found]
            texts = [(d, t) for d, t in texts if args.text.lower() in t.lower()]
            print(f"{len(texts)} within {args.within:g} of {args.near} in {args.place}")
            show(texts, args.limit, lambda pair: f"{pair[0]:5.0f}  {pair[1]}")
            return 0 if texts else 1
        found = index.find(args.text, args.type)
        if not found:
            print(f"Nothing called '{args.text}'" + (f" among the {args.type}" if args.type else "") + ".")
            return 1
        forms = list(dict.fromkeys(r.form for r in found))
        if len(forms) > 1:
            print(f"{len(forms)} match" + (": ask again with a form ID" if args.uses or args.placed else ""))
            show(found, args.limit, lambda r: line_of(r, index))
            return 0
        if args.uses or args.placed:
            hits = index.uses(forms[0]) if args.uses else index.placed(forms[0])
            print(f"{line_of(found[0], index)}\n{len(hits)} " + ("record(s) name it" if args.uses else "placed"))
            show(hits, args.limit, lambda r: line_of(r, index))
            return 0
        for r in found:
            lines = records.text_of(folders[r.plugin], r)
            print(f"{line_of(r, index)}\n  {os.path.normpath(os.path.join(folders[r.plugin], r.path))}")
            print("\n".join("  " + t for t in (lines if args.all else records.compact(lines, index.name_of))))
        return 0
    except (mo2sync.Refused, records.NotFound) as e:
        print(f"Refused: {e}")
        return 2
    finally:
        if index:
            index.close()
