"""mpm layout joins <piece> [--all] [--kit Dwe] | check <layout> | picture <layout> [--out FILE] [--force]
                 | place <layout> [--apply] | write <layout> [--apply] | compare <layout>
                 | furnish <layout> --room <name> [--from N] [--apply]

Builds a ruin (or any interior) from a written layout file (mpm/layout.py says how one is written), with the
pieces joined the way the game's own ruins join them (mpm/joins.py).

    py mpm.py layout joins DweRmLgCorIn01     how vanilla puts other pieces next to this one
                                              (--all: also the joins it uses only once)
    py mpm.py layout check <layout file>      every line read, every piece known and joined, the record count
    py mpm.py layout picture <layout file>    the layout seen from above (SVG), one drawing per level
    py mpm.py layout place <layout file>      what the CK would place and move (--apply: it does it)
    py mpm.py layout write <layout file>      the same, written into the plugin through its text: seconds instead of
                                              14 s a piece, with tilt, scale and light (--apply: it does it)
    py mpm.py layout compare <layout file>    after ck-done: which pieces stand where the layout says
    py mpm.py layout furnish <layout file> --room no     the vanilla rooms built like this one (no1, no2 ...), and with
                                              --from N the lines that furnish it as the Nth is (--apply: adds them)

The joins are learnt once from the game's text (<builds>/vanilla-reference/spriggit, made with
`mpm spriggit to-text`) and kept in <builds>/layout/, made again when that text changes.
`check` counts the pieces against the layout's budget and against the new records that still fit in its plugin
(a light plugin: see `next-id`). `picture` writes <builds>/layout/<layout>.svg, or --out FILE; a file already
there is only replaced with --force. `place --apply` needs the CK open on the layout's plugin, under the lock
(`py mpm.py ck --start <plugin>`): the CK places what is missing and moves back what has moved, saving every
25 changes; after it, `ck-done` as after every CK session. `write --apply` needs the game and the CK closed: it makes
the new plugin in a scratch folder with Spriggit, checks that nothing but the pieces changed, keeps the old plugin in
the backups folder, and replaces the plugin and its text in the repo and the plugin in MO2 (mpm/layout_write.py).
Exit codes: 0 fine, 1 nothing found or problems, 2 refused.
"""
import os
import re
import shutil
import tempfile
import time
import types
from collections import namedtuple

from .. import (build, ck, joins, layout, layout_furnish, layout_picture, layout_place, layout_text, layout_write, lock, mo2sync, pairs,
                plugin, records, watchdog)
from . import find
from .ck import WORD_SECONDS

NAME = "layout"
HELP = "build a ruin from a written layout: the joins vanilla uses, check it, draw it, have the CK place it or write it, compare, furnish"
PEOPLE = ("Npcs", "LeveledNpcs")        # placed as another kind of record: the CK's work

Known = namedtuple("Known", "forms bounds lights people")     # by base editor ID; people: a set of them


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
    w = sub.add_parser("write", help="write the layout's pieces into the plugin, without the Creation Kit",
                       description="write what is missing or has moved into the plugin through its text (Spriggit), with the CK closed")
    w.add_argument("layout", help="the layout file")
    w.add_argument("--apply", action="store_true", help="do it (without: only says what it would do)")
    w.add_argument("--kit", default="Dwe", help="the kit whose joins `next to` uses (default: Dwe)")
    cm = sub.add_parser("compare", help="which pieces stand where the layout says (after ck-done)",
                        description="which pieces stand where the layout says, read from the plugin's text (after ck-done)")
    cm.add_argument("layout", help="the layout file")
    cm.add_argument("--kit", default="Dwe", help="the kit whose joins `next to` uses (default: Dwe)")
    fu = sub.add_parser("furnish", help="copy the things of a vanilla room built like one of ours, as layout lines",
                        description="find the vanilla rooms built like a room of the layout, and copy what stands in one as layout lines")
    fu.add_argument("layout", help="the layout file")
    fu.add_argument("--room", required=True, metavar="NAME", help="the room: its pieces are called NAME1, NAME2 ...")
    fu.add_argument("--from", dest="source", type=int, metavar="N", help="the vanilla room to copy: its number in the list shown without --from")
    fu.add_argument("--skip", metavar="REGEX", help="leave out things whose editor ID matches")
    fu.add_argument("--take", metavar="REGEX", help="also take things that are left out by themselves (containers, activators ...)")
    fu.add_argument("--apply", action="store_true", help="with --from: add the lines to the layout file (without: only show them)")
    fu.add_argument("--kit", default="Dwe", help="the letters the editor IDs of the kit's pieces start with (default: Dwe)")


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
            + find.mod_sources(_repo(cfg)))


def _repo(cfg) -> str:
    """The mods repo: the worktree of it we stand in, when we stand in one (as pull and ck-done do)."""
    return mo2sync.mods_repo_here(cfg.mods_repo or "")


def _plugin_path(cfg, name: str) -> str:
    """Our plugin of this name in the mods repo (<mod>/mod/<name>), or "" when it isn't there."""
    repo = _repo(cfg)
    for mod in sorted(os.listdir(repo)) if os.path.isdir(repo) else []:
        path = os.path.join(repo, mod, "mod", name)
        if os.path.isfile(path):
            return path
    return ""


def room_of(cfg, name: str, by_ck=False):
    """(how many new records fit in this plugin, or None when it has no such limit, and a line saying so). by_ck: made
    by the Creation Kit, which only gives numbers after the newest record; layout write takes the gaps too."""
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
    used, most, fit, _ = plugin.light_room(info)
    free = sum(1 for _ in plugin.free_ids(info))
    return fit if by_ck else free, (f"{name}: {used} of {most} records used, {free} new records fit"
                  + (f" ({fit} from the CK before its compact() is needed)" if fit < free else ""))


def _read_layout(path: str):
    with open(path, encoding="utf-8") as f:
        return layout.read(f.read())


def _known(cfg, spots, with_bounds=False) -> Known:
    """What the game and our mods know of the pieces' bases (their Object Bounds only when asked for)."""
    index = records.Index(os.path.join(build.builds_dir(cfg), "records.sqlite"), say=lambda t: print(f"  {t}"))
    try:
        sources = _sources(cfg)
        index.refresh(sources)
        folders = {s.plugin: s.folder for s in sources}
        known = Known({}, {}, {}, set())
        for base in sorted({s.base for s in spots}):
            found = max(index.by_edid(base), key=lambda r: records.load_rank(r.plugin), default=None)    # as the game has it
            known.forms[base] = found.form if found else ""
            if not found:
                continue
            if found.type in PEOPLE:
                known.people.add(base)
            if with_bounds or found.type == "Lights":
                lines = records.text_of(folders[found.plugin], found)
                box = _bounds(lines)
                if box:
                    known.bounds[base] = box
                if found.type == "Lights":
                    known.lights[base] = _light(lines)
        return known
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
    known = _known(cfg, spots)
    room, said = room_of(cfg, lay.plugin)
    problems = sorted(problems + layout.check(lay, spots, known.forms, room, _placed_count(cfg, lay), known.lights))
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
    bounds = _known(cfg, spots, with_bounds=True).bounds
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(layout_picture.svg(spots, bounds))
    print(f"Wrote {out} ({len(spots)} pieces)" + (f"; {len(problems)} line(s) left out: see layout check" if problems else "."))
    return 0


def _checked(args, cfg, by_ck=False):
    """(layout, spots, what is known of its bases) of a layout that check finds fine; Refused with its problems otherwise."""
    lay = _read_layout(args.layout)
    spots, problems = layout.resolve(lay, vanilla_joins(cfg, args.kit))
    known = _known(cfg, spots)
    room, said = room_of(cfg, lay.plugin, by_ck)
    problems = sorted(problems + layout.check(lay, spots, known.forms, room, _placed_count(cfg, lay), known.lights))
    if problems:
        raise mo2sync.Refused("the layout has problems (py mpm.py layout check):\n"
                              + "\n".join(f"  line {n}: {t}" if n else f"  {t}" for n, t in problems)
                              + (f"\n  ({said}: layout write uses them all)" if by_ck and room is not None else ""))
    return lay, spots, known


def _placed_count(cfg, lay) -> int:
    """How many of the layout's pieces already stand in the cell: they need no new record."""
    edids = {(lay.prefix + p.name).lower() for p in lay.pieces}
    return sum(1 for p in _standing(cfg, lay) if p.edid.lower() in edids)


def _standing(cfg, lay) -> list:
    """What our plugin has in the layout's cell (layout_text.Standing), from its Spriggit text in the mods repo."""
    for s in find.mod_sources(_repo(cfg)):
        path = layout_text.cell_file(s.folder, lay.cell) if s.plugin.lower() == lay.plugin.lower() else ""
        if path:
            with open(path, encoding="utf-8") as f:
                return layout_text.standing(f.read())
    return []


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
    folders = [s.folder for s in find.mod_sources(_repo(cfg)) if s.plugin.lower() == lay.plugin.lower()]
    newest = max((os.stat(os.path.join(top, n)).st_mtime_ns for f in folders for top, _, names in os.walk(f)
                  for n in names), default=0)
    if newest <= os.stat(stamp).st_mtime_ns:
        raise mo2sync.Refused(f"{lay.plugin}'s text is older than the last layout place: run py mpm.py ck-done "
                              "first, so it knows what the CK placed (else every piece would be placed again)")


def _to_do(lay, spots, standing, apply: bool, how: str, forms: dict, lights=None) -> tuple:
    """(the steps, those that change something). Says what is in the cell but not in the layout, and without --apply
    what each step would do."""
    todo, extra = layout_place.steps(spots, lay.prefix, standing, lights, forms)
    changes = [s for s in todo if s.do != "keep"]
    for name in extra:
        print(f"  {name} is in the cell but no longer in the layout: delete it by hand in the CK if it should go")
    if not apply:
        for s in changes:
            more = (f", tilted {s.tilt[0]:g}, {s.tilt[1]:g}" if any(s.tilt) else "") + (f", scale {s.scale:g}" if s.scale != 1 else "")
            print(f"  {s.do} {s.edid} ({s.base}) at {', '.join(f'{n:g}' for n in s.at)}, turned {s.turn:g}{more}")
        print(f"{len(changes)} to do, {len(todo) - len(changes)} already in place. {how}")
    return todo, changes


def _place(args, cfg) -> int:
    lay, spots, known = _checked(args, cfg, by_ck=True)
    if args.apply:
        _text_is_fresh(cfg, args, lay)
    todo, changes = _to_do(lay, spots, _standing(cfg, lay), args.apply, "--apply has the Creation Kit do it.", known.forms)
    for s in [s for s in changes if s.do == "swap"]:
        print(f"  {s.edid} is made from another object than {s.base}: layout write changes that, or delete it in the CK first")
        changes.remove(s)
    if any(s.light for s in spots):
        print("  note: the CK isn't told the lights' radius and fade here: layout write sets them, with the CK closed")
    if not args.apply:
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


def _write(args, cfg) -> int:
    lay, spots, known = _checked(args, cfg)
    people = sorted({s.base for s in spots} & known.people)
    if people:
        raise mo2sync.Refused(f"{', '.join(people)}: people and creatures are placed in the CK, not written")
    _text_is_fresh(cfg, args, lay)
    path = _plugin_path(cfg, lay.plugin)
    if not path:
        raise mo2sync.Refused(f"{lay.plugin} isn't in the mods repo")
    with open(path, "rb") as f:
        ours = {m.lower() for m in plugin.read(f.read()).masters} | {lay.plugin.lower()}
    strange = sorted({s.base for s in spots if known.forms[s.base].split(":", 1)[1].lower() not in ours})
    if strange:
        raise mo2sync.Refused("these come from plugins that aren't masters of ours: "
                              + ", ".join(f"{b} ({known.forms[b].split(':', 1)[1]})" for b in strange)
                              + ". Take their lines out of the layout: a new master is a decision of its own.")
    if not args.apply:
        _to_do(lay, spots, _standing(cfg, lay), False, "--apply writes it into the plugin.", known.forms, known.lights)
        return 0
    if not cfg.spriggit or not os.path.isfile(cfg.spriggit):
        raise mo2sync.Refused("Spriggit isn't found: download Spriggit's CLI and set \"spriggit\" in mpm.local.json.")
    m = mo2sync.instance_mo2(cfg)
    folder = os.path.dirname(os.path.dirname(path))
    wip = os.path.join(m.mod_dir(mo2sync.pick_target(m, [lay.plugin], cfg.mo2_mods.get(os.path.basename(folder)))), lay.plugin)
    _may_replace(path, wip)
    text = os.path.join(folder, "source", "spriggit", lay.plugin)
    backups = os.path.join(cfg.backups or os.path.join(tempfile.gettempdir(), "mpm-backups"),
                           time.strftime("%Y%m%d-%H%M%S") + "-layout-write")
    work = tempfile.mkdtemp(prefix="mpm-layout-write-")
    try:
        made, new_text, changes = layout_write.build(cfg.spriggit, path, lay.cell, lay.prefix, spots, known.forms, known.lights, work)
        if made:
            _may_replace(path, wip)         # again: a minute has passed
            layout_write.replace_both(made, [wip, path], backups)
        layout_write.keep_text(new_text, text)
        pairs.remember(cfg, path)
        try:        # both sides are equal here (_may_replace), also when nothing was written
            mo2sync.write_record(mo2sync.record_file(cfg, os.path.dirname(wip)), os.path.dirname(folder), {lay.plugin: path})
        except OSError as e:
            print(f"  note: the record of what MO2 has wasn't written ({e}): the next deploy --apply does it")
    except (layout_write.Failed, layout_text.CantWrite, RuntimeError) as e:
        print(f"Stopped: {e}")
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not changes:
        print(f"All {len(spots)} pieces are in place. Nothing to do.")
        return 0
    print(f"{len(changes)} written into {lay.plugin}, in the repo (with its text) and in MO2. The plugin as it was is in {backups}")
    print("Nothing is committed. Open the cell in the CK before it goes into a release: the navmesh is its work.")
    return 0


def _may_replace(path: str, wip: str) -> None:
    """Refuses while the game or the CK is open, or when MO2 has another plugin than the repo."""
    why = mo2sync.blocker(mo2sync.GAME_OR_CK)
    if why:
        raise mo2sync.Refused(why)
    if not os.path.isfile(wip) or mo2sync.content_of(wip) != mo2sync.content_of(path):
        raise mo2sync.Refused(f"the {os.path.basename(path)} in MO2 isn't the one in the repo: run ck-done (the CK's is newer) "
                              "or deploy (the repo's is newer) first")


def _compare(args, cfg) -> int:
    lay, spots, known = _checked(args, cfg)
    _text_is_fresh(cfg, args, lay)
    name = os.path.splitext(os.path.basename(args.layout))[0]
    code, lines, _ = layout_place.compare(name, spots, lay.prefix, _standing(cfg, lay), build.builds_dir(cfg), known.lights,
                                          known.forms)
    print("\n".join(lines))
    return code


def _furnish(args, cfg) -> int:
    lay = _read_layout(args.layout)
    spots, problems = layout.resolve(lay, vanilla_joins(cfg, args.kit))
    called = re.compile(re.escape(args.room) + r"\d+")
    bad = [f"line {n}: {t}" for n, t in problems if any(p.line == n and called.fullmatch(p.name) for p in lay.pieces)]
    if bad:
        raise mo2sync.Refused(f"pieces of {args.room} have problems (py mpm.py layout check): " + "; ".join(bad))
    room = [s for s in spots if called.fullmatch(s.name)]
    if not room:
        raise mo2sync.Refused(f"the layout has no room {args.room}: no piece is called {args.room}1, {args.room}2 ...")
    try:
        skip, take = (re.compile(p) if p else None for p in (args.skip, args.take))
    except re.error as e:
        raise mo2sync.Refused(f"--skip or --take isn't a pattern: {e}")
    shell = layout_furnish.shell_of(layout_furnish.built(spots))
    room_box = layout_furnish.box(room, _known(cfg, room, with_bounds=True).bounds)
    index = records.Index(os.path.join(build.builds_dir(cfg), "records.sqlite"), say=lambda t: print(f"  {t}"))
    try:
        sources = records.sources_in(os.path.join(build.builds_dir(cfg), "vanilla-reference", "spriggit"))
        index.refresh(sources)
        found = layout_furnish.matches(room, index.kit_pieces(args.kit))
        if not found:
            print(f"No vanilla room is built like {args.room} ({len(room)} pieces).")
            return 1
        folders = {s.plugin: s.folder for s in sources}
        base, blocks, texts = {}, {}, {}

        def of(form):
            if form not in base:
                records_ = [r for r in index.by_form(form) if r.type != "ref"]
                base[form] = max(records_, key=lambda r: records.load_rank(r.plugin), default=None)
            return base[form]

        def split(m):
            """(what to copy, the names of what is left out, how many only appear later) of the things in this room."""
            all_ = [(r, at, of(r.base)) for r, at in layout_furnish.inside(index.placed_in(m.place), m, room_box)]
            keep = [i for i in all_ if i[2] and layout_furnish.wanted(i[2].edid, i[2].type, shell, skip, take)]
            left = sorted({i[2].edid for i in all_ if i[2] and i[2].edid} - {i[2].edid for i in keep})
            now = [i for i in keep if not layout_furnish.hidden(_block_of(index, folders, i[0], blocks))]
            return now, left, len(keep) - len(now)
        if args.source is None:
            print(f"Vanilla rooms built like {args.room} ({len(room)} pieces), the best first:")
            for n, m in enumerate(found, 1):
                print(f"  {n}. {m.place}  {m.same} of {len(room)} pieces alike, {m.filled} filled, {len(split(m)[0])} things "
                      f"(turned {m.turn}, moved {m.dx + 0:g}, {m.dy + 0:g}, {m.dz + 0:g})")
            print("--from N shows the lines that furnish it as the Nth is.")
            return 0
        if not 1 <= args.source <= len(found):
            raise mo2sync.Refused(f"--from {args.source}: there are {len(found)} rooms in the list")
        m = found[args.source - 1]
        keep, left, waiting = split(m)
        things = []
        for r, at, b in sorted(keep, key=lambda i: (i[2].edid.lower(), i[1])):
            light = None
            if b.type == "Lights":
                if b.form not in texts:
                    texts[b.form] = _light(records.text_of(folders[b.plugin], b))
                light = texts[b.form]
            things.append(layout_furnish.thing(b.edid, at, m, _block_of(index, folders, r, blocks), light))
    finally:
        index.close()
    names = [f"{args.room}_{n:02d}" for n in range(1, len(things) + 1)]
    lines = [layout_furnish.line_of(name, t) for name, t in zip(names, things)]
    print("\n".join(lines))
    print(f"{len(lines)} things from {m.place}." + (f" Left out: {', '.join(left)}." if left else "")
          + (f" Also {waiting} that only appear later in the game." if waiting else ""))
    if not args.apply:
        print("Nothing was changed. --apply adds these lines to the layout.")
        return 0
    there = sorted({p.name for p in lay.pieces} & set(names))
    if there:
        raise mo2sync.Refused(f"the layout already has {', '.join(there[:5])}: delete the old lines of this room first")
    with open(args.layout, encoding="utf-8", newline="") as f:
        text = f.read()
    end = "\r\n" if "\r\n" in text else "\n"
    more = [f"# {args.room}: furnished as {m.place} (mpm layout furnish)", *lines]
    with open(args.layout, "w", encoding="utf-8", newline="") as f:
        f.write(text + ("" if text.endswith("\n") or not text else end) + end + end.join(more) + end)
    print(f"Added to {args.layout}. Next: layout check, then layout write.")
    return 0


def _block_of(index, folders: dict, r, blocks: dict) -> list:
    """The lines of a placed reference. blocks: those of each file read so far (a cell's file is read once)."""
    rec = next(x for x in index.by_form(r.form) if x.type == "ref" and x.plugin == r.plugin)
    key = (r.plugin, rec.path)
    if key not in blocks:
        with open(os.path.join(folders[r.plugin], *rec.path.split("/")), encoding="utf-8", errors="replace") as f:
            blocks[key] = {records._value(b[:8], "FormKey"): b for b in layout_text.outdented(records._split(f.read())[1])}
    return blocks[key][r.form]


def _light(lines: list) -> tuple:
    """A light record's own (radius, fade)."""
    own = [line for line in lines if line[:1] != " "]
    return tuple(float(records._value(own, k) or 0) for k in ("Radius", "FadeValue"))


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
        if args.action == "write":
            return _write(args, cfg)
        if args.action == "compare":
            return _compare(args, cfg)
        if args.action == "furnish":
            return _furnish(args, cfg)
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
