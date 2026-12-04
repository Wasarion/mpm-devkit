"""mpm papyrus-log on|off|status

Turns Papyrus logging on or off for MO2's Mod Dev profile (its own skyrimcustom.ini),
for testing scripts. See mpm/papyrus_log.py. Exit codes: 0 done, 2 refused.
"""
import os

from .. import papyrus_log

NAME = "papyrus-log"
HELP = "turn Papyrus logging on or off in MO2's Mod Dev profile (for testing scripts)"


def add_arguments(p):
    p.add_argument("switch", choices=["on", "off", "status"],
                   help="on: write Papyrus.0.log; off: don't; status: only show which it is")


def run(args, cfg) -> int:
    folder = papyrus_log.profile_dir(cfg)
    try:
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
