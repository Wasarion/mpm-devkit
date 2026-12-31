"""mpm spriggit save <mod> [--force]
   mpm spriggit to-text <plugin> --out <folder> [--force]
   mpm spriggit to-plugin <text folder> --out <plugin> [--force]

Nothing already there is replaced without --force. Exit codes: 0 done, 1 failed, 2 refused.

Needs Spriggit's command-line program (free; GitHub Mutagen-Modding/Spriggit).
Tell the kit where it is with "spriggit" in mpm.local.json.
"""
import os

from .. import mo2sync, pairs, spriggit

NAME = "spriggit"
HELP = "plugins as readable text (for the repo) and back, with Spriggit"


def add_arguments(p):
    sub = p.add_subparsers(dest="action", required=True, metavar="<action>")
    s = sub.add_parser("save", help="every plugin in <mod>/mod/ as text in <mod>/source/spriggit/", description="every plugin in <mod>/mod/ as text in <mod>/source/spriggit/")
    s.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. lamp-book)")
    s.add_argument("--force", action="store_true", help="replace text saved before (commit it first)")
    t = sub.add_parser("to-text", help="one plugin as text", description="one plugin as text")
    t.add_argument("plugin", help="the plugin file (.esp, .esm or .esl)")
    t.add_argument("--out", required=True, help="the folder for the text")
    t.add_argument("--force", action="store_true", help="replace text already in that folder")
    b = sub.add_parser("to-plugin", help="text back into a plugin", description="text back into a plugin")
    b.add_argument("text", help="the folder of text (made by save or to-text)")
    b.add_argument("--out", required=True, help="the plugin file to write")
    b.add_argument("--force", action="store_true", help="replace the plugin if it is already there")


def run(args, cfg) -> int:
    exe = cfg.spriggit
    if not exe or not os.path.isfile(exe):
        print("Refused: Spriggit isn't found: download Spriggit's CLI and set \"spriggit\" in mpm.local.json.")
        return 2
    try:
        if args.action == "save":
            repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
            made = spriggit.save(exe, os.path.join(repo, mod), force=args.force)
            for path in made:
                print(f"  saved {path}")
                pairs.remember(cfg, os.path.join(repo, mod, "mod", os.path.basename(path)))
            print(f"{len(made)} plugin(s) saved as text." if made else "No plugins in this mod's mod/ folder.")
        elif args.action == "to-text":
            spriggit.to_text(exe, os.path.abspath(args.plugin), os.path.abspath(args.out), force=args.force)
            print(f"  saved {os.path.abspath(args.out)}")
        else:
            spriggit.to_plugin(exe, os.path.abspath(args.text), os.path.abspath(args.out), force=args.force)
            print(f"  built {os.path.abspath(args.out)}")
    except (FileExistsError, mo2sync.Refused) as e:
        print(f"Refused: {e}")
        return 2
    except (OSError, RuntimeError) as e:
        print(e)
        return 1
    return 0
