"""mpm quest-doctor <mod> [--quest EDID] [--plugin NAME]

Why a quest is stuck, won't start or shows no objective. Shows what the plugin says (its Spriggit text,
<mod>/source/spriggit/<plugin>/: stages, objectives and their markers, aliases, scenes, what starts it), then
what the running game says through DevBench (stages done, objectives shown, who fills each alias, scenes
playing and their actions done, and whether each actor sits, talks, fights, is disabled or dead), then what
is most likely wrong, first. See mpm/quest_doctor.py.

Read only: it never changes the game, the mod or the plugin. Without the game it shows the plugin's part and
says so. The one file it writes is its own note in the builds folder: what the console answered to
`sqv <quest>`, as builds\\quest-doctor\\sqv <quest>.txt (the kit hasn't seen sqv's real layout yet: mpm/sqv.py).
Exit codes: 0 nothing found wrong (or the game isn't running: only the plugin's part), 1 something found,
2 refused (no such mod, quest or Spriggit text).
"""
import os

from .. import build, ingame, mo2sync, quest_doctor

NAME = "quest-doctor"
HELP = "why a quest is stuck, won't start or shows no objective: the plugin against the running game (reads only)"


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    p.add_argument("--quest", metavar="EDID", help="the quest's editor ID, when the plugin has several (e.g. MPM_MQ_Quest)")
    p.add_argument("--plugin", help="which plugin, when the mod has several")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    base = os.path.join(repo, mod, "source", "spriggit")
    found = sorted(n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n))) if os.path.isdir(base) else []
    if args.plugin:
        found = [n for n in found if n.lower() == args.plugin.lower()]
    if len(found) != 1:
        print(f"Refused: no Spriggit text of the plugin in {base}: run `py mpm.py spriggit save {mod}` first."
              if not found else "Refused: the mod has several plugins: say which with --plugin (" + ", ".join(found) + ")")
        return 2
    scripts = [os.path.join(repo, mod, "mod", "Source", "Scripts"), os.path.join(repo, mod, "mod", "Scripts", "Source")]
    quests = quest_doctor.read_quests(os.path.join(base, found[0]), scripts)
    if not quests:
        print(f"Refused: the plugin {found[0]} has no quest in its Spriggit text.")
        return 2
    try:
        quest, note = quest_doctor.choose(quests, args.quest or "")
    except LookupError as e:
        print(f"Refused: {e}")
        return 2
    if note:
        print(note)
    keep_in = os.path.join(build.builds_dir(cfg), "quest-doctor")     # for the console's raw sqv lines
    return quest_doctor.run(quest, ingame.DevBench(cfg.devbench, timeout=30), keep_in)
