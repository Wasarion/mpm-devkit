"""mpm pack <mod folder> [--out FOLDER] [--force]

Packs a mod's loose files (meshes, textures, scripts, sounds...) into one Skyrim SE archive
(BSA), named after the mod's plugin, so the game loads it with the plugin: for a big mod, one
archive instead of hundreds of loose files. Plugins, files at the top of mod/ and SKSE plug-ins
stay loose (the game can't load those from an archive). Then it reads the archive back and
checks every file against the original.

Writes into mpm's builds folder (<builds>/<mod>/pack/) unless --out says otherwise; never into the
repo or MO2. Refuses to replace an archive without --force. See mpm/bsa.py.
Exit codes: 0 packed and checked, 1 the read-back check failed, 2 refused.
"""
import os

from .. import bsa, build, mo2sync

NAME = "pack"
HELP = "pack a mod's loose files into one archive (BSA) named after its plugin, and check it"


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. duskwing-moth)")
    p.add_argument("--out", help="the folder for the archive (default: <builds>/<mod>/pack)")
    p.add_argument("--force", action="store_true", help="replace an archive that's already there")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        folder = os.path.join(repo, mod, "mod")
        if not os.path.isdir(folder):
            raise mo2sync.Refused(f"{folder} isn't there (a mod keeps its files in its mod folder)")
        plugins = mo2sync.plugins_of(folder)
        if not plugins:
            raise mo2sync.Refused("the mod has no plugin: the game loads an archive only together with the plugin "
                                  "of the same name")
        name = os.path.splitext(plugins[0])[0] + ".bsa"
        out_dir = args.out or os.path.join(build.builds_dir(cfg), mod, "pack")
        target = os.path.join(out_dir, name)
        try:
            packed, loose = bsa.pack(folder, target, force=args.force)
        except FileExistsError as e:
            raise mo2sync.Refused(str(e)) from None
        except ValueError as e:
            raise mo2sync.Refused(str(e)) from None
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2

    print(f"{mod}: packed {len(packed)} file(s) into {target} ({os.path.getsize(target):,} bytes)")
    for path in packed:
        print(f"  {path}")
    if loose:
        print("Stay loose (next to the archive): " + ", ".join(loose))
    if len(plugins) > 1:
        print(f"Named after {plugins[0]}; the other plugin(s) don't load it: " + ", ".join(plugins[1:]))

    # read it back: every file must come out as it went in
    # (the archive's names are lower case; the files on disk keep their own case, which matters off Windows)
    on_disk = bsa.pack_plan(folder)[0]
    entries = {e.path: e for e in bsa.read_index(target)}
    wrong = []
    for path in packed:
        with open(on_disk[path], "rb") as f:
            original = f.read()
        if path not in entries or bsa.read_file(target, entries[path]) != original:
            wrong.append(path)
    if wrong or len(entries) != len(packed):
        print(f"The read-back check FAILED for {len(wrong) or 'some'} file(s): " + ", ".join(wrong))
        return 1
    print(f"Read back: all {len(packed)} file(s) match the originals.")
    return 0
