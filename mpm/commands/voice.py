"""mpm voice <recordings folder> --plugin <Plugin.esp> --out <mod folder> [options]

The recordings folder holds lines.csv (columns: voicetype, file, text) and one
folder per voice type with the recorded .wav files:
    lines.csv
    FemaleNord\\MPFollower_Greet_00000801_1.wav
`file` is the name the Creation Kit gives the line (shown in the dialogue window).
Out come the game's voice files, where the game looks for them:
    <mod folder>\\Sound\\Voice\\<Plugin.esp>\\FemaleNord\\MPFollower_Greet_00000801_1.fuz
Runs on the PC with the game (it uses the Creation Kit's LipGen tools).
Exit codes: 0 done, 1 a line failed, 2 refused (no game folder, files already there without --force).
"""
import os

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


def run(args, cfg) -> int:
    if not cfg.game_dir:
        print("Refused: the game folder isn't known: set game_dir in mpm.local.json (see `mpm doctor`).")
        return 2
    try:
        wordless = []
        lines = voice.read_lines(os.path.join(args.recordings, "lines.csv"), wordless)
        for name in wordless:
            print(f"  left out {name}: no words, so no voice file")
        made = voice.make(lines, args.recordings, os.path.abspath(args.out), args.plugin, cfg.game_dir,
                          force=args.force, bitrate=args.bitrate, language=args.language,
                          keep_wav_lip=args.with_wav_lip)
    except FileExistsError as e:
        print(f"Refused: {e}")
        return 2
    except (OSError, ValueError, RuntimeError) as e:
        print(e)
        return 1
    for path in made:
        print(f"  made {path}")
    print(f"{len(made)} voice file(s).")
    return 0
