"""mpm stand-in <mod> [--plugin NAME] [--list] [--out FOLDER] [--force]

Stand-in voices for every line in a mod's plugin as the Creation Kit built it, read from its Spriggit
text (<mod>/source/spriggit/<plugin>/, written by `mpm spriggit save`): Windows' own voice speaks each
line not recorded yet, into <builds>/<mod>/voice-plugin/<voice type>/<file>.wav, with lines.csv beside
them. Then `mpm voice` makes the game's voice files from them, and the game needs a restart to find new
loose files. For dialogue written as text, `mpm dialogue stand-in` does the same from the text.

Each line's voice type comes from its speakers (mpm/plugin_lines.py): a line several people can say gets a
file for each of their voice types. A line with no known speaker (the whole town's) or without words is
skipped and listed. A recording is never replaced (mpm/stand_in.py).
"""
import os

from .. import build, mo2sync, plugin_lines, stand_in, voice
from ..dialogue_voice import write_script

NAME = "stand-in"
HELP = "stand-in voices for every line in a mod's plugin as the CK built it (from its Spriggit text)"


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    p.add_argument("--plugin", help="which plugin, when the mod has several")
    p.add_argument("--list", action="store_true", help="only list the lines, their voice types and what is skipped")
    p.add_argument("--out", help="where the .wav files and lines.csv go (default: <builds>/<mod>/voice-plugin)")
    p.add_argument("--force", action="store_true", help="speak every stand-in again (a recording is never replaced)")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    base = os.path.join(repo, mod, "source", "spriggit")
    found = sorted(n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n))) if os.path.isdir(base) else []
    if args.plugin:
        found = [n for n in found if n.lower() == args.plugin.lower()]
    if len(found) != 1:
        if not found:
            print(f"Refused: no Spriggit text of the plugin in {base}: run `py mpm.py spriggit save {mod}` first.")
        else:
            print("Refused: the mod has several plugins: say which with --plugin (" + ", ".join(found) + ")")
        return 2
    plugin = found[0]
    data_dir = os.path.join(cfg.game_dir, "Data") if cfg.game_dir else ""
    lines, skipped = plugin_lines.lines(os.path.join(base, plugin), data_dir)
    if args.list:
        for x in lines:
            print(f"  {x.voice_type}\\{x.file}  {x.speaker}: {x.text}")
        for s in skipped:
            print(f"  skipped {s.info} ({s.topic or 'no editor ID'}): {s.text}  -- {s.reason}")
        print(f"{len(lines)} line(s) to voice, {len(skipped)} skipped.")
        return 0
    for s in skipped:
        print(f"  skipped {s.info}: {s.text[:60]}  -- {s.reason}")
    if not lines:
        print("No lines to voice.")
        return 1
    out_dir = args.out or os.path.join(build.builds_dir(cfg), mod, "voice-plugin")
    try:
        write_script(out_dir, lines, force=True)      # the kit's own list, in its own folder: always up to date
        ffmpeg = os.path.join(cfg.game_dir, voice.LIPGEN, voice.TOOLS["ffmpeg"]) if cfg.game_dir else ""
        recorded_before = sum(1 for x in lines if stand_in.state(out_dir, x) == "recorded")
        made = stand_in.make(lines, out_dir, ffmpeg if os.path.isfile(ffmpeg) else "", force=args.force)
    except (stand_in.Failed, OSError, ValueError) as e:
        print(e)
        return 1
    for m in made:
        print(f"  spoke {m.line.voice_type}\\{m.line.file}.wav ({m.voice}{', made lower' if m.lowered else ''})")
    print(f"{len(made)} stand-in(s) made, {len(lines) - len(made) - recorded_before} kept, {recorded_before} recorded"
          + (f", {len(skipped)} line(s) skipped." if skipped else "."))
    m = None
    try:
        m = mo2sync.instance_mo2(cfg)
    except mo2sync.Refused:
        pass
    wip = os.path.join(m.mods_dir, "[WIP] " + os.path.splitext(plugin)[0]) if m else ""
    target = wip if wip and os.path.isdir(wip) else "<the [WIP] mod's folder>"
    print(f"Next, the game's voice files: py mpm.py voice \"{out_dir}\" --plugin \"{plugin}\" --out \"{target}\" --missing")
    print("Then restart the game: it finds new loose files only when it starts.")
    return 0
