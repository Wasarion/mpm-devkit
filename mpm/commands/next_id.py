"""mpm next-id <plugin or mod> [--apply] [--out FILE] [--force]

Sets a plugin header's next object ID (HEDR) to its newest own record + 1. The Creation Kit resets
it when it saves (to 0x350B in Main Quest B2, past the light range), so the next record it made
would be outside 0x800-0xFFF. release --check warns about it.

A mod's name (main-quest), as pull and deploy take it, means its plugin in the repo. For the one in MO2 give the file.

Without --apply it only says what it would do. With --apply it copies the plugin to the backups
folder first, writes the new bytes next to it, reads them back, and only then replaces the plugin.
--out FILE writes the changed plugin there instead and leaves the plugin alone; a file already
there is only replaced with --force. Only our own plugins (own_plugins in mpm.local.json), and
never while the game or the CK is open.
For a light plugin it also says how many records it has and how many new ones still fit:
a whole dungeon is mostly placed references, and each is a record. Exit codes: 0 done (or already right), 2 refused.
"""
import fnmatch
import os
import shutil
import tempfile
import time

from .. import mo2sync, plugin

NAME = "next-id"
HELP = "set a plugin header's next object ID to its newest record + 1 (shows it first; --apply does it)"


def add_arguments(p):
    p.add_argument("plugin", help="the plugin file (.esp/.esm/.esl), in the repo or in the [WIP] mod in MO2; "
                                  "or a mod's name (e.g. main-quest): its plugin in the repo")
    p.add_argument("--apply", action="store_true", help="really change it (without it: only show it)")
    p.add_argument("--out", metavar="FILE", help="with --apply: write the changed plugin here, not over the plugin")
    p.add_argument("--force", action="store_true", help="with --out: replace a file that is already there")


def _path(given: str, cfg) -> str:
    """The plugin file given, or the plugin in the repo of the mod named."""
    if os.path.isfile(given):
        return os.path.abspath(given)
    if given.lower().endswith(plugin.ENDINGS):
        raise mo2sync.Refused(f"there's no file {os.path.abspath(given)}")
    repo, mod = mo2sync.split_mod(given, cfg.mods_repo)
    folder = os.path.join(repo, mod, "mod")
    names = mo2sync.plugins_of(folder)
    if not names:
        raise mo2sync.Refused(f"{mod} has no plugin in the repo ({folder}).")
    if len(names) > 1:
        raise mo2sync.Refused(f"{mod} has several plugins, give one: "
                              + "; ".join(f'py mpm.py next-id "{os.path.join(folder, n)}"' for n in names))
    return os.path.join(folder, names[0])


def _read(path: str):
    with open(path, "rb") as f:
        data = f.read()
    try:
        return data, plugin.read(data)
    except ValueError as e:
        raise mo2sync.Refused(f"{path} can't be read as a plugin: {e}")


def _check_may_change(path: str, cfg) -> None:
    name = os.path.basename(path)
    if not any(fnmatch.fnmatch(name.lower(), p.lower()) for p in cfg.own_plugins):
        raise mo2sync.Refused(f"'{name}' isn't one of our plugins (own_plugins: {', '.join(cfg.own_plugins)}).")
    why = mo2sync.blocker(mo2sync.GAME_OR_CK)
    if why:
        raise mo2sync.Refused(why)


def _write_checked(path: str, data: bytes, want: int, info) -> None:
    """Write data to path: first into a new file next to it, read that back, then put it in place."""
    new = path + ".mpm-new"
    with open(new, "wb") as f:
        f.write(data)
    _, again = _read(new)
    if again.next_id & 0xFFFFFF != want or again.own_ids != info.own_ids:
        os.remove(new)
        raise OSError(f"the changed plugin didn't read back right, so {path} was left alone")
    os.replace(new, path)


def run(args, cfg) -> int:
    try:
        path = _path(args.plugin, cfg)
        data, info = _read(path)
        now, want = info.next_id & 0xFFFFFF, plugin.wanted_next_id(info)
        newest = f"0x{max(info.own_ids):06X}" if info.own_ids else "none yet"
        if os.path.abspath(args.plugin) != path:
            print(path)
        print(f"{os.path.basename(path)}: next object ID 0x{now:06X}, newest own record {newest}.")
        if info.light:
            used, most, fit, free = plugin.light_room(info)
            when = "" if now == want else " once the next object ID is set right"
            print(f"Light plugin: {used} of {most} records used. {fit} new records fit{when}"
                  + (f"; {free} after Compact Active File Form IDs." if free > fit else "."))
        if now == want:
            print(f"The next object ID is already right (0x{want:06X}). Nothing to do.")
            return 0
        print(f"It should be 0x{want:06X} (the newest record + 1).")
        if not args.apply:
            print(f"Nothing was changed (a preview). To set it: py mpm.py next-id \"{args.plugin}\" --apply")
            return 0
        _check_may_change(path, cfg)
        changed = plugin.with_next_id(data, want)
        if args.out:
            out = os.path.abspath(args.out)
            if os.path.exists(out) and not args.force:
                raise mo2sync.Refused(f"{out} is already there: --force replaces it.")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            _write_checked(out, changed, want, info)
            print(f"Wrote the changed plugin to {out}. The plugin itself was left alone.")
            return 0
        backups = os.path.join(cfg.backups or os.path.join(tempfile.gettempdir(), "mpm-backups"),
                               time.strftime("%Y%m%d-%H%M%S") + "-next-id")
        os.makedirs(backups, exist_ok=True)
        kept = os.path.join(backups, os.path.basename(path))
        shutil.copy2(path, kept)
        _write_checked(path, changed, want, info)
        print(f"Set the next object ID to 0x{want:06X}. The plugin as it was is kept in {kept}")
        return 0
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
