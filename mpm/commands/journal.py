"""mpm journal [-n 20] [--run ID]

Shows the journal: the latest mpm runs, newest first, or everything one run printed.
See mpm/journal.py. Reading the journal isn't written in it. Exit codes: 0 done, 1 the run's output is gone, 2 no such run.
"""
import os

from .. import journal

NAME = "journal"
HELP = "show the latest mpm runs (what ran, the result), or everything one run printed"
RECORDED = False    # reading the journal isn't a run worth writing down


def add_arguments(p):
    p.add_argument("-n", type=int, default=20, help="how many runs to show (default 20)")
    p.add_argument("--run", metavar="ID", help="print everything this run printed (its id from the list)")


def run(args, cfg) -> int:
    if not cfg.journal:
        print("The journal is off (the kit has no mpm.local.json, or it says \"journal\": \"\").")
        return 0
    if args.run:
        entry = next((e for e in journal.read(cfg.journal) if e.get("id") == args.run), None)
        if entry is None:
            print(f"Refused: no run '{args.run}' in the journal: {cfg.journal}")
            return 2
        output = os.path.join(cfg.journal, entry.get("output") or "")
        if not (entry.get("output") and os.path.isfile(output)):
            print(f"What run '{args.run}' printed isn't there any more ({output}): it may have been cleaned up.")
            return 1
        with open(output, encoding="utf-8", errors="replace") as f:
            print(f.read(), end="")
        return 0
    entries = journal.read(cfg.journal, limit=args.n)
    if not entries:
        print(f"Nothing in the journal yet: {cfg.journal}")
        return 0
    for e in entries:
        print(f"{e.get('started', '?')}  {journal.what_ran(e)}  -> exit {e.get('exit')} ({e.get('seconds', '?')} s)")
        if e.get("summary"):
            print(f"    {e['summary']}")
        print(f"    id: {e.get('id')}")
    print(f"\nThe journal: {cfg.journal}  (py mpm.py journal --run <id> shows everything a run printed)")
    return 0
