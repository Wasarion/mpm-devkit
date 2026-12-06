"""mpm doctor [--for COMMAND]

Is this PC set up for the kit? Every program, folder and setting the kit uses: found or not, what
it is for, and the exact fix (what to install and where to get it, or the line to add to
mpm.local.json). Then which commands can run on this PC, and where to start. Changes nothing.
It runs even when mpm.local.json is broken, and says what's wrong with it. See mpm/doctor.py.
--for COMMAND: only what that command needs.
Exit codes: 0 everything found, 1 something missing or broken, 2 refused (no such command).
"""
import platform

from .. import VERSION, cli
from .. import doctor as checks

NAME = "doctor"
HELP = "is this PC set up for the kit? what's missing, what it's for, and how to fix it (changes nothing)"
RUNS_WITH_BROKEN_SETTINGS = True
WANTED = checks.GAME_TOOLS          # the game folder's tools (mpm ready's tests use them)
MARK = {"ok": "ok     ", "missing": "MISSING", "bad": "BROKEN ", "note": "note   "}
INDENT = " " * 11


def add_arguments(p):
    p.add_argument("--for", dest="only", metavar="COMMAND", help="only what this command needs (e.g. xedit)")


def _for(f) -> str:
    return ", ".join("every command" if n == checks.EVERY else n for n in f.needed_by)


def run(args, cfg) -> int:
    names = sorted(cli.load_commands())
    wanted = getattr(args, "only", None)
    if wanted and wanted not in names:
        print(f"Refused: there's no command '{wanted}'; the commands: {', '.join(names)}")
        return 2
    found = checks.findings(cfg)
    if wanted:
        found = [f for f in found if wanted in f.needed_by or checks.EVERY in f.needed_by]
        names = [wanted]
    print(f"MPM dev kit {VERSION} on {platform.system()}: is this PC set up"
          + (f" for mpm {wanted}?" if wanted else " for the kit?") + " (doctor looks; it changes nothing)")
    group = None
    for f in found:
        if f.group != group:
            group = f.group
            print(f"\n{group}")
        print(f"  {MARK[f.state]}  {f.name}: {f.detail}")
        if f.state != "ok":
            if f.needed_by:
                print(f"{INDENT}for: {_for(f)}")
            if f.fix:
                print(f"{INDENT}fix: {f.fix}")
    works, not_yet = checks.commands(found, names)
    problems = checks.problems(found)
    print()
    if not wanted:
        print("What runs on this PC")
        print(f"  ready    {', '.join(works) if works else 'nothing yet'}")
        if not_yet:
            print("  not yet  " + "; ".join(f"{n} ({', '.join(why)})" for n, why in not_yet.items()))
        print()
    if not problems:
        print(f"mpm {wanted} can run on this PC." if wanted else "Every command can run on this PC.")
        return 0
    first = problems[0]
    print(f"Start with: {first.name}: {first.fix}")
    print(f"{len(problems)} thing(s) missing or broken. Fix them from the top, then run py mpm.py doctor again.")
    return 1
