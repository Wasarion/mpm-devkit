"""mpm lock take|status|release|release-stale

One game, Creation Kit or xEdit at a time on this PC, across Claude sessions: the lock is a small
file for the whole PC (see mpm/lock.py). Take it before starting the game or the CK yourself (MO2's
run_executable, say), and release it when the program has closed. mpm xedit takes it on its own, and
so do mpm game start and stop for the game.

    py mpm.py lock take --owner NAME [--for game|ck|xedit] [--wait SECONDS] [--pid N]
    py mpm.py lock status
    py mpm.py lock release --owner NAME
    py mpm.py lock release-stale [--by NAME]

NAME is your session's own name: no other session's. take follows your session's own program (not
py.exe, which ends with the command; see lock.session_process). Taking it again under the same name
only marks it as still in use, and keeps what it was taken for unless --for says something new.

Exit codes: 0 done, 2 refused (someone else has it, or it isn't stale; nothing changed).
"""
import time

from .. import lock

NAME = "lock"
HELP = "one game, Creation Kit or xEdit at a time on this PC: take, show or release the lock"


def add_arguments(p):
    sub = p.add_subparsers(dest="action", metavar="<action>", required=True)
    take = sub.add_parser("take", help="take the lock before starting the game, the CK or xEdit")
    take.add_argument("--owner", required=True, help="who takes it: your session's own name (the same one "
                                                     "releases it; no other session's name)")
    take.add_argument("--for", dest="runs", choices=sorted(lock.RUNS), default=None,
                      help="what you are going to run (default: game; when you take it again: what it was for)")
    take.add_argument("--wait", type=float, default=0, metavar="SECONDS",
                      help="wait in the queue this long if someone else has it (default: refuse at once)")
    take.add_argument("--pid", type=int, help="the process the lock follows (default: your session's own "
                                              "program: the first one above mpm that isn't py.exe, Python or a shell)")
    sub.add_parser("status", help="who has the lock, and who waits")
    release = sub.add_parser("release", help="release your lock, once the game or CK has closed")
    release.add_argument("--owner", required=True, help="the name you took it with")
    stale = sub.add_parser("release-stale", help="release a lock its owner forgot (only when it's stale)")
    stale.add_argument("--by", default="", help="your name, for the log")


NO_PROCESS = (f"It follows no process (none was found to follow): it counts as in use for {lock.QUIET_MINUTES} "
              "min after its last take, so take it again now and then.")


def run(args, cfg) -> int:
    ledger = lock.Ledger(lock.folder(cfg))
    try:
        if args.action == "take":
            notes = []
            # Not os.getppid(): under `py mpm.py` that is py.exe, which ends with this command.
            pid = args.pid or lock.session_process()
            held = ledger.take(args.owner, args.runs, pid=pid, wait=args.wait, notes=notes)
            for note in notes:
                print(f"  ({note})")
            print(f"The lock is yours: {lock.describe(held, time.time())}.")
            if not held.get("pid"):
                print(f"  {NO_PROCESS}")
            print(f"  Release it when the {lock.RUNS_WORDS[held['runs']]} has closed: "
                  f"py mpm.py lock release --owner \"{held['owner']}\"")
            return 0
        if args.action == "release":
            print("Released." if ledger.release(args.owner) else "You didn't hold the lock; nothing to release.")
            return 0
        if args.action == "release-stale":
            holder, why = ledger.release_stale(by=args.by)
            if why:
                print(f"Refused: {why}" + (f": {lock.describe(holder, time.time())}" if holder else ""))
                if holder and ledger.if_forgotten(holder):
                    print(f"  {ledger.if_forgotten(holder)}")
                return 2
            print(f"Released {holder['owner']}'s stale lock ({lock.RUNS_WORDS.get(holder.get('runs'))}).")
            return 0
        return _status(ledger)
    except lock.Busy as e:
        print(f"Refused: {e}")
        return 2
    except (lock.LedgerError, ValueError) as e:
        print(f"Refused: {e}")
        return 2


def _status(ledger) -> int:
    state = ledger.status()
    now = time.time()
    print(f"Lock file: {ledger.path}")
    if not state["holder"]:
        print("Free: nobody has it.")
    else:
        print(lock.describe(state["holder"], now) + ".")
        if not state["holder"].get("pid"):
            print(f"  {NO_PROCESS}")
        print("  stale: anyone may release it (py mpm.py lock release-stale)" if not state["stale"]
              else f"  not stale: {state['stale']}")
        if state["stale"] and ledger.if_forgotten(state["holder"]):
            print(f"  {ledger.if_forgotten(state['holder'])}")
    for n, ticket in enumerate(state["queue"], 1):
        print(f"  waiting {n}: {ticket['owner']}, for the {lock.RUNS_WORDS.get(ticket.get('runs'))}, "
              f"since {time.strftime('%H:%M', time.localtime(ticket['since']))}")
    return 0
