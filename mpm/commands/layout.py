"""mpm layout joins <piece> [--all] [--kit Dwe] | check <layout> | picture <layout> [--out FILE] [--force]
                 | place <layout> [--apply] | compare <layout>

Builds a ruin (or any interior) from a written layout file (mpm/layout.py says how one is written), with the
pieces joined the way the game's own ruins join them (mpm/joins.py).

    py mpm.py layout joins DweRmLgCorIn01     how vanilla puts other pieces next to this one
                                              (--all: also the joins it uses only once)
    py mpm.py layout check <layout file>      every line read, every piece known and joined, the record count
    py mpm.py layout picture <layout file>    the layout seen from above (SVG), one drawing per level
    py mpm.py layout place <layout file>      what the CK would place and move (--apply: it does it)
    py mpm.py layout compare <layout file>    after ck-done: which pieces stand where the layout says

The joins are learnt once from the game's text (<builds>/vanilla-reference/spriggit, made with
`mpm spriggit to-text`) and kept in <builds>/layout/, made again when that text changes.
`check` counts the pieces against the layout's budget and against the new records that still fit in its plugin
(a light plugin: see `next-id`). `picture` writes <builds>/layout/<layout>.svg, or --out FILE; a file already
there is only replaced with --force. `place --apply` needs the CK open on the layout's plugin, under the lock
(`py mpm.py ck --start <plugin>`): the CK places what is missing and moves back what has moved, saving every
25 changes; after it, `ck-done` as after every CK session. Nothing here writes to a plugin itself.
Exit codes: 0 fine, 1 nothing found or problems, 2 refused.
"""
import os
import time
import types

from .. import build, ck, joins, layout, layout_picture, layout_place, lock, mo2sync, plugin, records, \
    watchdog
from . import find
from .ck import WORD_SECONDS

NAME = "layout"
HELP = "build a ruin from a written layout: the joins vanilla uses, check it, draw it, have the CK place it, compare"


def add_arguments(p):
    sub = p.add_subparsers(dest="action", required=True, metavar="<action>")
    j = sub.add_parser("joins", help="how vanilla puts other pieces next to this one",
                       description="how vanilla puts other pieces next to this one")
    j.add_argument("piece", help="a kit piece's editor ID, e.g. DweHallBg1way01")
    j.add_argument("--all", action="store_true", help="also the joins vanilla uses only once")
    j.add_argument("--kit", default="Dwe", help="the letters the editor IDs of the kit's pieces start with (default: Dwe, the Dwarven kit and its clutter)")
    c = sub.add_parser("check", help="read a layout and say what is wrong with it", description="read a layout and say what is wrong with it")
    c.add_argument("layout", help="the layout file")
    c.add_argument("--kit", default="Dwe", help="the kit whose joins `next to` uses (default: Dwe)")
    d = sub.add_parser("picture", help="the layout seen from above, as an SVG picture", description="the layout seen from above, as an SVG picture")
    d.add_argument("layout", help="the layout file")
    d.add_argument("--out", help="where to write it (default: <builds>/layout/<layout>.svg)")
    d.add_argument("--force", action="store_true", help="replace a file already there")
    d.add_argument("--kit", default="Dwe", help="the kit whose joins `next to` uses (default: Dwe)")
    pl = sub.add_parser("place", help="have the open Creation Kit place the layout's pieces",
                        description="have the open Creation Kit place the layout's pieces, and move back what has moved")
    pl.add_argument("layout", help="the layout file")
    pl.add_argument("--apply", action="store_true", help="do it (without: only says what it would do)")
    pl.add_argument("--owner", help="whose CK lock it is (default: whoever has it)")
    pl.add_argument("--kit", default="Dwe", help="the kit whose joins `next to` uses (default: Dwe)")
    cm = sub.add_parser("compare", help="which pieces stand where the layout says (after ck-done)",
                        description="which pieces stand where the layout says, read from the plugin's text (after ck-done)")
    cm.add_argument("layout", help="the layout file")
    cm.add_argument("--kit", default="Dwe", help="the kit whose joins `next to` uses (default: Dwe)")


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


def _sources(cfg) -> list:
    return (records.sources_in(os.path.join(build.builds_dir(cfg), "vanilla-reference", "spriggit"))
            + find.mod_sources(cfg.mods_repo or ""))


def _plugin_path(cfg, name: str) -> str:
    """Our plugin of this name in the mods repo (<mod>/mod/<name>), or "" when it isn't there."""
    repo = cfg.mods_repo or ""
    for mod in sorted(os.listdir(repo)) if os.path.isdir(repo) else []:
        path = os.path.join(repo, mod, "mod", name)
        if os.path.isfile(path):
            return path
    return ""


def room_of(cfg, name: str):
    """(how many new records fit in this plugin, or None when it has no such limit, and a line saying so)."""
    path = _plugin_path(cfg, name)
    if not path:
        return None, f"{name} isn't in the mods repo: its free records weren't counted"
    try:
        with open(path, "rb") as f:
            info = plugin.read(f.read())
    except ValueError as e:
        raise mo2sync.Refused(f"{path} can't be read as a plugin: {e}")
    if not info.light:
        return None, f"{name} isn't a light plugin: no limit but the budget"
    used, most, fit, free = plugin.light_room(info)
    return fit, f"{name}: {used} of {most} records used, {fit} new records fit"


def _read_layout(path: str):
    with open(path, encoding="utf-8") as f:
        return layout.read(f.read())


def _known(cfg, spots, with_bounds=False):
    """(base editor ID -> form ID, and with_bounds: base editor ID -> its Object Bounds)."""
    index = records.Index(os.path.join(build.builds_dir(cfg), "records.sqlite"), say=lambda t: print(f"  {t}"))
    try:
        sources = _sources(cfg)
        index.refresh(sources)
        folders = {s.plugin: s.folder for s in sources}
        bases, bounds = {}, {}
        for base in sorted({s.base for s in spots}):
            found = index.by_edid(base)
            bases[base] = found[0].form if found else ""
            if with_bounds and found:
                box = _bounds(records.text_of(folders[found[0].plugin], found[0]))
                if box:
                    bounds[base] = box
        return bases, bounds
    finally:
        index.close()


def _bounds(lines: list):
    """((x1, y1, z1), (x2, y2, z2)) from a record's ObjectBounds lines, or None."""
    try:
        at = lines.index("ObjectBounds:")
        first, second = (tuple(float(n) for n in lines[at + i].split(":", 1)[1].split(",")) for i in (1, 2))
        return first, second
    except (ValueError, IndexError):
        return None


def _check(args, cfg) -> int:
    lay = _read_layout(args.layout)
    spots, problems = layout.resolve(lay, vanilla_joins(cfg, args.kit))
    bases, _ = _known(cfg, spots)
    room, said = room_of(cfg, lay.plugin)
    problems = sorted(problems + layout.check(lay, spots, bases, room, _placed_count(cfg, lay)))
    print(said)
    for line, text in problems:
        print(f"  line {line}: {text}" if line else f"  {text}")
    if problems:
        print(f"{len(lay.pieces)} pieces, {len(problems)} problem(s).")
        return 1
    print(f"{len(lay.pieces)} pieces, all fine.")
    return 0


def _picture(args, cfg) -> int:
    lay = _read_layout(args.layout)
    spots, problems = layout.resolve(lay, vanilla_joins(cfg, args.kit))
    name = os.path.splitext(os.path.basename(args.layout))[0]
    out = os.path.abspath(args.out) if args.out else os.path.join(build.builds_dir(cfg), "layout", f"{name}.svg")
    if os.path.exists(out) and not args.force:
        raise mo2sync.Refused(f"{out} is already there: --force replaces it.")
    _, bounds = _known(cfg, spots, with_bounds=True)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(layout_picture.svg(spots, bounds))
    print(f"Wrote {out} ({len(spots)} pieces)" + (f"; {len(problems)} line(s) left out: see layout check" if problems else "."))
    return 0


def _checked(args, cfg):
    """(layout, spots) of a layout that check finds fine; Refused with its problems otherwise."""
    lay = _read_layout(args.layout)
    spots, problems = layout.resolve(lay, vanilla_joins(cfg, args.kit))
    bases, _ = _known(cfg, spots)
    room, _ = room_of(cfg, lay.plugin)
    problems = sorted(problems + layout.check(lay, spots, bases, room, _placed_count(cfg, lay)))
    if problems:
        raise mo2sync.Refused("the layout has problems (py mpm.py layout check):\n"
                              + "\n".join(f"  line {n}: {t}" if n else f"  {t}" for n, t in problems))
    return lay, spots


def _placed_count(cfg, lay) -> int:
    """How many of the layout's pieces already stand in the cell: they need no new record."""
    edids = {(lay.prefix + p.name).lower() for p in lay.pieces}
    return sum(1 for p in _standing(cfg, lay) if p.edid.lower() in edids)


def _standing(cfg, lay) -> list:
    """Our plugin's references in the layout's cell, from its Spriggit text in the mods repo."""
    index = records.Index(os.path.join(build.builds_dir(cfg), "records.sqlite"), say=lambda t: print(f"  {t}"))
    try:
        index.refresh(find.mod_sources(cfg.mods_repo or ""))
        return [p for p in index.placed_in(lay.cell) if p.plugin.lower() == lay.plugin.lower()]
    finally:
        index.close()


def _placed_stamp(cfg, args) -> str:
    """The file `place --apply` touches when it starts: the plugin's text must be newer than it (ck-done ran)."""
    name = os.path.splitext(os.path.basename(args.layout))[0]
    return os.path.join(build.builds_dir(cfg), "layout", f"{name}.placed")


def _text_is_fresh(cfg, args, lay) -> None:
    """Refuses when the plugin's Spriggit text is older than the last `place --apply`: then what stands in the
    cell can't be known, and every piece placed since would be placed again."""
    stamp = _placed_stamp(cfg, args)
    if not os.path.exists(stamp):
        return
    folders = [s.folder for s in find.mod_sources(cfg.mods_repo or "") if s.plugin.lower() == lay.plugin.lower()]
    newest = max((os.stat(os.path.join(top, n)).st_mtime_ns for f in folders for top, _, names in os.walk(f)
                  for n in names), default=0)
    if newest <= os.stat(stamp).st_mtime_ns:
        raise mo2sync.Refused(f"{lay.plugin}'s text is older than the last layout place: run py mpm.py ck-done "
                              "first, so it knows what the CK placed (else every piece would be placed again)")


def _place(args, cfg) -> int:
    lay, spots = _checked(args, cfg)
    if args.apply:
        _text_is_fresh(cfg, args, lay)
    todo, extra = layout_place.steps(spots, lay.prefix, _standing(cfg, lay))
    changes = [s for s in todo if s.do != "keep"]
    for name in extra:
        print(f"  {name} is in the cell but no longer in the layout: delete it by hand in the CK if it should go")
    if not args.apply:
        for s in changes:
            print(f"  {s.do} {s.edid} ({s.base}) at {', '.join(f'{n:g}' for n in s.at)}, turned {s.turn:g}")
        print(f"{len(changes)} to do, {len(todo) - len(changes)} already in place. --apply has the Creation Kit do it.")
        return 0
    holder = lock.Ledger(lock.folder(cfg)).status()["holder"]
    if not holder or holder.get("runs") != "ck":
        raise mo2sync.Refused("nobody has the lock for the Creation Kit: open it with py mpm.py ck --start, which takes it")
    if args.owner and holder.get("owner") != args.owner:
        raise mo2sync.Refused(f"the lock is another session's: {lock.describe(holder, time.time())}.")
    if not changes:
        print(f"All {len(todo)} pieces are in place. Nothing to do.")
        return 0
    kit = ck.attach(cfg, out=os.path.join(build.builds_dir(cfg), "ck", time.strftime("%Y%m%d-%H%M%S")))
    if kit is None:
        raise mo2sync.Refused("the Creation Kit isn't open: py mpm.py ck --start <plugin> opens it")
    if lay.plugin.lower() not in kit.title().lower():
        raise mo2sync.Refused(f"the Creation Kit's active file isn't {lay.plugin} (its title: {kit.title()}): "
                              f"open it with py mpm.py ck --start \"{lay.plugin}\"")
    stamp = _placed_stamp(cfg, args)
    os.makedirs(os.path.dirname(stamp), exist_ok=True)
    with open(stamp, "w", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S\n"))
    try:
        with watchdog.time_limit(1800 + 60 * len(changes), "layout place", quiet=WORD_SECONDS,
                                 looks=[lambda: f"the last word: {kit.last_word}",
                                        lambda: "open windows: " + ", ".join(kit.windows())]) as watch:
            kit._beat = watch.beat
            done = layout_place.run(types.SimpleNamespace(**kit.words()), lay.cell, changes)
    except layout_place.Stopped as e:
        print(f"Stopped: {e}")
        print(f"  {e.done} done; the CK saved after every {layout_place.EVERY}. Look at the CK, save if it is right, "
              "run ck-done, then place again: it goes on where it stopped.")
        return 1
    print(f"{done} done, saved. Next: py mpm.py ck-done (then layout place again says what is left, if anything).")
    return 0


def _compare(args, cfg) -> int:
    lay, spots = _checked(args, cfg)
    _text_is_fresh(cfg, args, lay)
    name = os.path.splitext(os.path.basename(args.layout))[0]
    code, lines, _ = layout_place.compare(name, spots, lay.prefix, _standing(cfg, lay), build.builds_dir(cfg))
    print("\n".join(lines))
    return code


def _times(n: int) -> str:
    return f"{n} time" + ("" if n == 1 else "s")


def run(args, cfg) -> int:
    try:
        if args.action == "check":
            return _check(args, cfg)
        if args.action == "picture":
            return _picture(args, cfg)
        if args.action == "place":
            return _place(args, cfg)
        if args.action == "compare":
            return _compare(args, cfg)
        found = vanilla_joins(cfg, args.kit).around(args.piece)
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    except layout.Wrong as e:
        print(f"The layout: {e}")
        return 1
    except OSError as e:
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
