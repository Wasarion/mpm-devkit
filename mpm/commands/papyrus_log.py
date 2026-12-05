"""mpm papyrus-log on|off|status|show

Turns Papyrus logging on or off for MO2's Mod Dev profile (its own skyrimcustom.ini),
for testing scripts, and shows the log's lines about our mods. See mpm/papyrus_log.py.
Exit codes: 0 done (show: none of our lines is an error), 1 show found errors of ours,
2 refused (show: no log, or the mods folder isn't there).
"""
import os
import time

from .. import papyrus_log

NAME = "papyrus-log"
HELP = "turn Papyrus logging on or off in MO2's Mod Dev profile, or show our mods' lines from the log"


def add_arguments(p):
    p.add_argument("switch", choices=["on", "off", "status", "show"],
                   help="on: write Papyrus.0.log; off: don't; status: only show which it is; "
                        "show: the log's lines about our mods")
    p.add_argument("--mods", metavar="FOLDER",
                   help="show: a clone of moth-priest-mods, where our script names are read from "
                        "(default: MPM_MODS_REPO, or \"mods_repo\" in mpm.local.json)")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def show(args, cfg) -> int:
    repo = args.mods or cfg.mods_repo
    if repo and not os.path.isdir(repo):
        raise papyrus_log.Refused(f"the mods folder isn't there: {repo}")
    log = papyrus_log.log_path()
    if not os.path.isfile(log):
        raise papyrus_log.Refused(f"no Papyrus log yet: {log}\n"
                                  "Turn logging on (py mpm.py papyrus-log on), then start the game.")
    written = time.strftime("%d %b %Y, %H:%M", time.localtime(os.path.getmtime(log)))
    print(f"The log: {log} (written {written})")
    if repo:
        scripts = papyrus_log.script_names(repo)
        print(f"Our scripts: {len(scripts)}, from {repo}; our plugins: {', '.join(cfg.own_plugins)}")
    else:
        scripts = set()
        print(f"Plugin names only ({', '.join(cfg.own_plugins)}): no moth-priest-mods clone given "
              "(--mods, MPM_MODS_REPO or \"mods_repo\" in mpm.local.json), so lines naming our scripts aren't found.")
    found = papyrus_log.ours(papyrus_log.read_log(log), scripts, cfg.own_plugins)
    if not found:
        print("There's nothing from our mods in this log.")
        return 0
    print()
    for entry in found:
        print("\n".join(entry))
    kinds = [papyrus_log.kind(e) for e in found]
    errors, warnings = kinds.count("error"), kinds.count("warning")
    print()
    entries = "1 entry" if len(found) == 1 else f"{len(found)} entries"
    print(f"{entries} from our mods: {_plural(errors, 'error')}, {_plural(warnings, 'warning')}.")
    return 1 if errors else 0


def run(args, cfg) -> int:
    try:
        if args.switch == "show":
            return show(args, cfg)
        folder = papyrus_log.profile_dir(cfg)
        if args.switch != "status":
            if papyrus_log.running("SkyrimSE.exe"):
                raise papyrus_log.Refused("the game is running: it reads its inis only when it starts. "
                                          "Close it, switch, then start it again.")
            changed = papyrus_log.switch(folder, args.switch == "on")
            if not changed:
                print(f"Papyrus logging was already {args.switch} (nothing changed).")
            else:
                print(f"Papyrus logging is now {args.switch}: {os.path.join(folder, 'skyrimcustom.ini')}")
                print("It counts from the next start of the game through MO2's Mod Dev profile.")
        else:
            papyrus_log._check_profile(folder)
            print(f"Papyrus logging in the Mod Dev profile: {papyrus_log.state(folder)}")
    except papyrus_log.Refused as e:
        print(f"Refused: {e}")
        return 2
    log = papyrus_log.log_path()
    print(f"The log: {log}" + ("" if os.path.isfile(log) else " (not there yet)"))
    return 0
