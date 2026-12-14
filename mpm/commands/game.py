"""mpm game start|stop|status

Starts the game for a test session, and quits it again, with the PC's lock taken and released
along the way (see mpm/game.py for each step, and mpm/lock.py for the lock).

    py mpm.py game start [--owner NAME]     take the lock, have the open MO2 (Mod Dev) start the game,
                                            wait for the main menu. It loads no save.
    py mpm.py game stop [--owner NAME] [--kill]
                                            quit the game (the console's qqq: nothing is saved), wait
                                            until its process has gone, release the lock
    py mpm.py game status                   is the game running, where is it, who has the lock

NAME is your session's own name for the lock (default: MPM_LOCK_OWNER, else a name made from your
session's process id, the same for start and stop). `mpm test <mod> --start-game` does start, the
tests and stop in one go.

Exit codes: 0 done, 1 it went wrong after the game was asked to start or to quit (the message says
what, and what became of the lock), 2 refused (nothing was started or stopped).
"""
from .. import game

NAME = "game"
HELP = "start the game through the open MO2 (Mod Dev) and take the lock; quit it and release the lock; or say where it is"


def add_arguments(p):
    sub = p.add_subparsers(dest="action", metavar="<action>", required=True)
    owner = "your session's own name for the PC's lock (default: MPM_LOCK_OWNER, else a name made from your session's process id)"
    start = sub.add_parser("start", help="take the lock, have the open MO2 start the game, wait for the main menu")
    start.add_argument("--owner", help=owner)
    stop = sub.add_parser("stop", help="quit the game (qqq: nothing is saved) and release the lock")
    stop.add_argument("--owner", help=owner)
    stop.add_argument("--kill", action="store_true",
                      help="if the game can't be asked to quit, or doesn't go: stop its process (SkyrimSE.exe only)")
    sub.add_parser("status", help="is the game running, at the main menu or in a save, and who has the lock")


def run(args, cfg) -> int:
    try:
        if args.action == "start":
            game.start(cfg, args.owner or "")
        elif args.action == "stop":
            game.stop(cfg, args.owner or "", force=args.kill)
        else:
            for line in game.status_lines(cfg):
                print(line)
        return 0
    except game.Refused as e:
        print(f"Refused: {e}")
        return 2
    except game.Failed as e:
        print(f"Failed: {e}")
        return 1
