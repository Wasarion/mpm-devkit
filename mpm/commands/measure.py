"""mpm measure <mod> [--cell NAME] [--only WORDS] [--game-only] [--limit N]

Measures how the things in a mod's own rooms stand, on the real surfaces of their meshes (mpm/standing.py):
what floats, which hanging lamp is in people's faces, and what stands in a wall. Run it after furnishing a room and
before anybody looks at it in the game.

Reads the mod's Spriggit text, the records' models, and the meshes: the mod's own, else the one the game would load in
MO2's Mod Dev profile (another mod there may replace the game's; --game-only leaves those out). Only the mod's own rooms:
outside, the ground isn't a mesh, and a room of the game that the mod adds to isn't whole in the mod's text.
Only reads. Exit codes: 0 nothing found, 1 something to look at, 2 refused.
"""
import math
import os
import re
from collections import Counter

from .. import bsa, build, mo2sync, nif, records, standing, vanilla
from . import find

NAME = "measure"
HELP = "measure a mod's rooms on the real meshes: what floats, hangs in people's faces or stands in a wall"
MODEL = re.compile(r"^ +File: (.+\.nif)\s*$", re.IGNORECASE | re.MULTILINE)
SKIP = re.compile(r"Marker|^FX|Trigger|^Critter", re.IGNORECASE)
HIDDEN = 0x800 | 0x20       # record flags: starts disabled, deleted


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the mods repo, such as main-quest")
    p.add_argument("--cell", default="", help="only this room (a part of its editor ID)")
    p.add_argument("--only", default="", metavar="WORDS", help="only things with this in their name")
    p.add_argument("--game-only", action="store_true", help="the game's own meshes, also where a mod in Mod Dev replaces one")
    p.add_argument("--limit", type=int, default=40, metavar="N", help="at most so many of each kind (default: 40)")


def references(text: str) -> list:
    """[(form, editor ID, base's form, (x, y, z), turns in degrees, scale)] of what stands in a cell's text."""
    found = []
    for ref in records._split(text)[1]:
        form, base = records._value(ref[:8], "FormKey"), records._value(ref, "Base")
        flags = records._value(ref, "MajorRecordFlagsRaw")
        if not form or not base or (flags.isdigit() and int(flags) & HIDDEN):
            continue
        at = next((i for i, line in enumerate(ref) if line.strip().startswith("Placement:")), None)
        block = ref[at + 1:records._block_end(ref, at)] if at is not None else []
        place, turns = records._value(block, "Position"), records._value(block, "Rotation")
        if not place:       # it stands nowhere
            continue
        found.append((form, records._value(ref, "EditorID"), base, tuple(float(n) for n in place.split(",")),
                      tuple(math.degrees(float(n)) for n in turns.split(",")) if turns else (0.0,) * 3,
                      float(records._value(ref, "Scale") or 1)))
    return found


def mods_in_use(mo2, own: str = "") -> tuple:
    """(the folders of the mods that are on in Mod Dev, the strongest first; their archives in the order the game loads them).
    MO2 writes its mod list with the strongest at the top, and what is in overwrite beats them all. The game loads
    an archive when a plugin of that name is on ("Name.bsa"; "Name - Textures.bsa" has no meshes). own: the folder of the mod
    that is measured. Its copy in MO2 is left out: a mesh that is only there would be missing from the release."""
    profile = os.path.join(mo2.instance_dir, "profiles", mo2sync.PROFILE)
    lists = []
    for name, mark in (("modlist.txt", "+"), ("plugins.txt", "*")):
        path = os.path.join(profile, name)
        if not os.path.isfile(path):
            return [], []
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            lists.append([line.strip()[1:] for line in f if line.startswith(mark)])
    plugins = mo2sync.plugins_of(own)
    folders = [d for d in (mo2.overwrite, *(mo2.mod_dir(name) for name in lists[0])) if os.path.isdir(d)
               and not any(os.path.isfile(os.path.join(d, p)) for p in plugins)]
    archives = [next((path for d in folders if os.path.isfile(path := os.path.join(d, os.path.splitext(name)[0] + ".bsa"))), "")
                for name in lists[1]]
    return folders, [a for a in archives if a]


class Meshes:
    """Every mesh once: from the mod's own folder, else as the game would load it: a loose file from the strongest mod
    that has it, then the last archive that has it. mods: what mods_in_use gave."""
    def __init__(self, data_dir: str, own: str, mods: tuple = ((), ())):
        self.own, self.folders, self.kept, self.unread = own, mods[0], {}, {}
        self.where, self.others = {}, {}        # others: {path: the mod whose mesh it is}, for those that aren't the game's
        for archive in (*vanilla.archives(data_dir), *mods[1]):
            try:
                entries = bsa.read_index(archive)
            except ValueError as e:
                if archive not in mods[1]:
                    raise
                print(f"  {os.path.basename(archive)} left out: {e}")
                continue
            for entry in entries:
                if entry.path.endswith(".nif"):
                    self.where[entry.path] = archive, entry
        self.added = set(mods[1])

    def get(self, model: str):
        path = model.strip().replace("/", "\\").lower()
        path = path if path.startswith("meshes\\") else "meshes\\" + path
        if path not in self.kept:
            self.kept[path] = None
            inside = path.split("\\")
            folder = next((d for d in (self.own, *self.folders) if d and os.path.isfile(os.path.join(d, *inside))), "")
            loose = os.path.join(folder, *inside) if folder else ""
            if folder and folder != self.own:
                self.others[path] = os.path.basename(folder)
            elif not folder and path in self.where and self.where[path][0] in self.added:
                self.others[path] = os.path.basename(os.path.dirname(self.where[path][0]))
            try:
                if loose:
                    with open(loose, "rb") as f:
                        data = f.read()
                elif path in self.where:
                    data = bsa.read_file(*self.where[path])
                else:
                    raise ValueError("in no archive, the mod's folder or another mod")
                self.kept[path] = standing.Mesh(nif.triangles(data))
            except ValueError as e:
                self.unread[path] = str(e)
        return self.kept[path]


def say_meshes(meshes: Meshes, unknown: set) -> None:
    """Whose meshes were measured, when not all are the game's or the mod's own, and which things couldn't be measured."""
    if meshes.others:
        count = Counter(meshes.others.values())
        print(f"  {len(meshes.others)} of the meshes are another mod's in {mo2sync.PROFILE}: "
              + ", ".join(f"{name} ({n})" for name, n in count.most_common()) + " (measure --game-only measures the game's)")
    for path, why in sorted(meshes.unread.items()):
        print(f"  not measured: {path} ({why})")
    if unknown:
        print(f"  not measured: things made from {', '.join(sorted(unknown))} (no text of that record here)")


def things_in(text: str, index, folders: dict, meshes: Meshes, unknown: set) -> list:
    """The room's things that have a mesh, as standing.Thing. Bases we have no text of go into unknown."""
    models, found = {}, []
    for form, name, base, at, turns, scale in references(text):
        if base not in models:
            r = max(index.by_form(base), key=lambda r: records.load_rank(r.plugin), default=None)
            model = MODEL.search("\n".join(records.text_of(folders[r.plugin], r))) if r and r.type != "ref" else None
            models[base] = r.edid if r else base, model and model.group(1)
            if not r:
                unknown.add(base)
        edid, model = models[base]
        if not model or SKIP.search(edid) or "marker" in model.lower():
            continue
        mesh = meshes.get(model)
        if mesh:
            found.append(standing.Thing(form, name, edid, at, turns, scale, mesh))
    return found


def rooms(folder: str, part: str) -> list:
    """[(editor ID, path)] of the plugin's own interior cells whose name has this in it. A room of the game that the
    plugin only adds to isn't one: its text has our things only, without the walls and floors they stand on."""
    found, plugin = [], os.path.basename(folder)
    for top, _, names in os.walk(os.path.join(folder, "Cells")):
        name = os.path.basename(top).split(" - ")[0]
        if "RecordData.yaml" in names and top.endswith("_" + plugin) and part.lower() in name.lower():
            found.append((name, os.path.join(top, "RecordData.yaml")))
    return sorted(found)


def _show(room: str, things: list, args) -> int:
    found = [f for f in standing.check(things) if args.only.lower() in f"{f.thing.name} {f.thing.base}".lower()]
    print(f"{room}: {len(things)} things measured, {len(found)} to look at")
    for kind in dict.fromkeys(f.kind for f in found):
        same = [f for f in found if f.kind == kind]
        print(f"  {kind}: {len(same)}")
        for f in same[:args.limit]:
            t = f.thing
            print(f"    {t.form[:6]} {t.name + ' = ' if t.name else ''}{t.base} at {', '.join(f'{c:.0f}' for c in t.at)}: {f.text}")
        if len(same) > args.limit:
            print(f"    ... and {len(same) - args.limit} more: --limit {len(same)}")
    return len(found)


def run(args, cfg) -> int:
    index = None
    try:
        repo = mo2sync.mods_repo_here(cfg.mods_repo or "")
        mod = os.path.join(repo, args.mod) if repo else ""
        sources = records.sources_in(os.path.join(mod, "source", "spriggit"))
        if not sources:
            raise mo2sync.Refused(f"no plugin text of {args.mod} in the mods repo ({repo or 'not found'})")
        if not cfg.game_dir:
            raise mo2sync.Refused("the game's folder isn't known: py mpm.py setup finds it")
        cells = [(name, path) for s in sources for name, path in rooms(s.folder, args.cell)]
        if not cells:
            raise mo2sync.Refused(f"{args.mod} has no room of its own" + (f" with '{args.cell}' in its name" if args.cell else ""))
        game = records.sources_in(os.path.join(build.builds_dir(cfg), "vanilla-reference", "spriggit"))
        if not game:
            raise mo2sync.Refused("the game's text isn't in the builds folder's vanilla-reference\\spriggit: "
                                  "make it with py mpm.py spriggit to-text")
        everything = game + find.mod_sources(repo)
        index = records.Index(os.path.join(build.builds_dir(cfg), "records.sqlite"), say=lambda t: print(f"  {t}", flush=True))
        index.refresh(everything)
        folders = {s.plugin: s.folder for s in everything}
        meshes, wrong = Meshes(os.path.join(cfg.game_dir, "Data"), os.path.join(mod, "mod"),
                               ((), ()) if args.game_only else mods_in_use(mo2sync.instance_mo2(cfg), os.path.join(mod, "mod"))), 0
        unknown = set()
        for name, path in cells:
            with open(path, encoding="utf-8") as f:
                wrong += _show(name, things_in(f.read(), index, folders, meshes, unknown), args)
        say_meshes(meshes, unknown)
        return 1 if wrong else 0
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    finally:
        if index:
            index.close()
