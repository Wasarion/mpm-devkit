"""mpm ready

The check at the start of a modding session: tools, MO2, the mods repo, each mod against its
[WIP] mod in MO2, programs open. Changes nothing. See mpm/ready.py.
Exit codes: 0 ready (maybe with things to look at), 1 not ready (something blocks modding).
"""
from .. import ready

NAME = "ready"
HELP = "is everything ready to mod? tools, MO2, the mods repo, each mod in MO2 (changes nothing)"
MARK = {"ok": "ok  ", "info": "    ", "warn": "LOOK", "bad": "STOP"}


def add_arguments(p):
    pass


def run(args, cfg) -> int:
    found = ready.checks(cfg)
    group = None
    for c in found:
        if c.group != group:
            group = c.group
            print(group)
        print(f"  {MARK[c.level]}  {c.text}")
    bad = sum(1 for c in found if c.level == "bad")
    warn = sum(1 for c in found if c.level == "warn")
    print()
    if bad:
        print(f"Not ready: {bad} problem(s) to fix (STOP), {warn} thing(s) to look at (LOOK).")
        return 1
    print("Ready to mod." if not warn else f"Ready to mod, with {warn} thing(s) to look at (LOOK).")
    return 0
