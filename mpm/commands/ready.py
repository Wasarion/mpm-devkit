"""mpm ready [--fetch]

The check at the start of a modding session: tools, MO2, the mods repo, each mod against its
[WIP] mod in MO2, programs open, the kit copy, SKSE and DevBench, Python add-ons for the builds.
Changes nothing. --fetch asks GitHub what's new first (git fetch in the mods repo and the kit
clone), so "not pulled yet" and the kit check are up to date. See mpm/ready.py.
Exit codes: 0 ready (maybe with things to look at), 1 not ready (something blocks modding).
"""
from .. import ready

NAME = "ready"
HELP = "is everything ready to mod? tools, MO2, the mods repo, each mod in MO2 (changes nothing)"
MARK = {"ok": "ok  ", "info": "    ", "warn": "LOOK", "bad": "STOP"}


def add_arguments(p):
    p.add_argument("--fetch", action="store_true",
                   help="ask GitHub what's new first (git fetch; your files don't change)")


def run(args, cfg) -> int:
    if getattr(args, "fetch", False):
        repos = [r for r in (cfg.mods_repo, cfg.kit_repo) if r]
        failed = [r for r in repos if not ready.fetch(r)]
        if repos and not failed:
            print("Fetched from GitHub: the mods repo" + (" and the kit clone." if cfg.kit_repo else "."))
        for r in failed:
            print(f"Couldn't fetch from GitHub in {r} (offline?): the checks use the last fetch.")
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
