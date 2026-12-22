"""mpm voice <recordings folder> --plugin <Plugin.esp> --out <mod folder> [options]

The recordings folder holds lines.csv (columns: voicetype, file, text) and one
folder per voice type with the recorded .wav files:
    lines.csv
    FemaleNord\\MPFollower_Greet_00000801_1.wav
`file` is the name the Creation Kit gives the line (shown in the dialogue window).
Out come the game's voice files, where the game looks for them:
    <mod folder>\\Sound\\Voice\\<Plugin.esp>\\FemaleNord\\MPFollower_Greet_00000801_1.fuz
--missing makes only what isn't there yet, or was made from another recording (a .fuz has the date of the recording
it was made from), and leaves the rest alone. A .fuz it replaces is copied to the backups first.
Runs on the PC with the game (it uses the Creation Kit's LipGen tools).
Exit codes: 0 done, 1 a line failed, 2 refused (no game folder, files already there without --force or --missing).
"""
import os
import tempfile
import time

from .. import voice

NAME = "voice"
HELP = "turn recorded lines (.wav) into the game's voice files with lip sync (.fuz)"


def add_arguments(p):
    p.add_argument("recordings", help="folder with lines.csv and <voicetype>\\<file>.wav")
    p.add_argument("--plugin", required=True, help='the plugin the lines belong to, e.g. "Moth Priest - Follower.esp"')
    p.add_argument("--out", required=True, help="the mod folder; files go into Sound\\Voice\\<plugin>\\ inside it")
    p.add_argument("--language", default="USEnglish", help="LipGenerator's language (default USEnglish)")
    p.add_argument("--bitrate", type=int, default=48000, choices=voice.BITRATES, metavar="BITRATE",
                   help="the audio's bitrate: " + ", ".join(map(str, voice.BITRATES)) + " (default 48000)")
    p.add_argument("--with-wav-lip", action="store_true", help="also keep the .wav and .lip (the Creation Kit uses them)")
    p.add_argument("--force", action="store_true", help="replace voice files that are already there")
    p.add_argument("--missing", action="store_true", help="make only the files that aren't there yet, or were made from another recording")


def run(args, cfg) -> int:
    if not cfg.game_dir:
        print("Refused: the game folder isn't known: set game_dir in mpm.local.json (see `mpm doctor`).")
        return 2
    try:
        wordless = []
        lines = voice.read_lines(os.path.join(args.recordings, "lines.csv"), wordless)
        for name in wordless:
            print(f"  left out {name}: no words, so no voice file")
        out, there = os.path.abspath(args.out), 0
        if args.missing and not args.force:
            wanted = voice.still_to_make(lines, args.recordings, out, args.plugin)
            lines, there = wanted, len(lines) - len(wanted)
        backups = os.path.join(cfg.backups or os.path.join(tempfile.gettempdir(), "mpm-backups"),
                               time.strftime("%Y%m%d-%H%M%S") + "-voice") if args.missing and not args.force else ""
        made = voice.make(lines, args.recordings, out, args.plugin, cfg.game_dir, force=args.force or args.missing,
                          bitrate=args.bitrate, language=args.language,
                          keep_wav_lip=args.with_wav_lip, backup_dir=backups)
    except FileExistsError as e:
        print(f"Refused: {e}. To make only the missing ones: the same command with --missing.")
        return 2
    except (OSError, ValueError, RuntimeError) as e:
        print(e)
        return 1
    for path in made:
        print(f"  made {path}")
    if backups and os.path.isdir(backups):
        print(f"The voice files it replaced are kept in {backups}")
    print(f"{len(made)} voice file(s)" + (f", {there} already there." if there else "."))
    return 0
