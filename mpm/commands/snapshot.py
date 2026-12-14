"""mpm snapshot take <name> --quest QUEST[:10,20,58] [--force]   |   mpm snapshot diff <before> <after>

take: reads our quests (stage, stages done, objectives, aliases), the player's items and active magic
effects from the running game, through DevBench, and keeps them as builds\\snapshots\\<name>.json. It only
reads: the game isn't saved or changed. Refused while the game is loading or has no save loaded, and never
over an existing snapshot without --force. Next to it, the console's raw answer to sqv for each quest is
kept as builds\\snapshots\\<name> sqv <quest>.txt (what the console really answered; read by mpm/sqv.py).
diff: what changed between two of them, in plain words. A stage or a quest only one of the two looked at is
not a change: it is said on a line of its own, after the changes. See mpm/snapshot.py.
Exit codes: 0 done, 1 the game stopped answering, 2 refused.
"""
import os

from .. import build, ingame, mo2live, mo2sync, snapshot

NAME = "snapshot"
HELP = "take a snapshot of our quests, the player's items and effects in the running game, or compare two"


def add_arguments(p):
    sub = p.add_subparsers(dest="action", metavar="take|diff", required=True)
    take = sub.add_parser("take", help="take a snapshot now (read-only), as builds\\snapshots\\<name>.json")
    take.add_argument("name", help="the snapshot's name, like before")
    take.add_argument("--quest", action="append", required=True, metavar="QUEST[:STAGES]",
                      help="a quest to read, by editor ID or form ID, with the stages to check as done after a "
                           "colon: MPM_MQ_Quest:10,20,58 (can be given more than once)")
    take.add_argument("--force", action="store_true", help="write over a snapshot of the same name")
    diff = sub.add_parser("diff", help="what changed between two snapshots")
    diff.add_argument("before", help="the earlier snapshot's name (or a path to its .json)")
    diff.add_argument("after", help="the later one")


def _folder(cfg) -> str:
    return os.path.join(build.builds_dir(cfg), "snapshots")


def _path(cfg, name: str) -> str:
    if name.lower().endswith(".json") and os.path.isfile(name):
        return name
    if not snapshot.NAME.match(name):
        raise mo2sync.Refused(f"{name!r} isn't a snapshot name: letters, digits, spaces, - _ and ., like before")
    return os.path.join(_folder(cfg), name + ".json")


def _quests(given: list) -> dict:
    quests = {}
    for text in given:
        quest, _, stages = text.partition(":")
        try:
            quests[quest.strip()] = sorted({int(s) for s in stages.split(",") if s.strip()})
        except ValueError:
            raise mo2sync.Refused(f"--quest {text}: the stages are numbers, like MPM_MQ_Quest:10,20,58")
        if not quest.strip():
            raise mo2sync.Refused(f"--quest {text}: which quest?")
    return quests


def run(args, cfg) -> int:
    try:
        if args.action == "diff":
            before, after = snapshot.load(_path(cfg, args.before)), snapshot.load(_path(cfg, args.after))
            lines = snapshot.diff(before, after)
            untold = snapshot.not_compared(before, after, args.before, args.after)
            print(f"From '{args.before}' ({before['taken']}) to '{args.after}' ({after['taken']}):")
            for line in lines + untold:     # what only one of the two looked at comes last, and isn't counted
                print(f"  {line}")
            counted = f"{len(lines)} change(s)" if lines else "Nothing changed"
            print(counted + (" in what both looked at." if untold else "."))
            return 0
        path = _path(cfg, args.name)
        quests = _quests(args.quest)
        if os.path.exists(path) and not args.force:
            raise snapshot.Problem(f"{path} is there already: give another name, or --force to write over it")
        db = ingame.DevBench(cfg.devbench)
        ingame.check_live_profile(mo2live.find(cfg.mo2))
        ingame.ready(db, mo2sync.instance_mo2(cfg))
        raw = {}        # what the console answered to each quest's sqv
        snap = snapshot.take(db, quests, raw)
        snapshot.save(snap, path, force=args.force)
        notes = snapshot.keep_sqv(raw, snap, path)
        print(f"{len(snap['quests'])} quest(s), {len(snap['items'])} kind(s) of item, "
              f"{sum(snap['effects'].values())} effect(s). The game wasn't saved or changed.")
        print(f"Snapshot '{args.name}': {path}")
        for note in notes:
            print(note[:1].upper() + note[1:])
        return 0
    except (mo2sync.Refused, snapshot.Problem) as e:
        print(f"Refused: {e}")
        return 2
    except ingame.Failed as e:
        print(f"Stopped: {e}")
        return 1
