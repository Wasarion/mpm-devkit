"""mpm dialogue check <mod>

Reads the quest dialogue written as text in <mod>/dialogue/*.md and checks it: every line the kit
doesn't know, a speaker missing from the table, a condition it can't read, a topic twice. Each
problem is shown with its file and line. Read-only. The format is in mpm/dialogue.py and the README.
Exit codes: 0 ok, 1 problems found, 2 no dialogue folder.
"""
import os

from .. import dialogue, mo2sync

NAME = "dialogue"
HELP = "a quest's dialogue written as text: check it"


def add_arguments(p):
    sub = p.add_subparsers(dest="action", required=True, metavar="<action>")
    c = sub.add_parser("check", help="read <mod>/dialogue/*.md and show every problem with its file and line")
    c.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
    except mo2sync.Refused as e:
        print(e)
        return 2
    folder = os.path.join(repo, mod, "dialogue")
    if not os.path.isdir(folder):
        print(f"{mod} has no dialogue folder ({folder}): the dialogue text goes in <mod>/dialogue/<quest>.md")
        return 2
    found, problems = dialogue.check_folder(folder)
    for d in found:
        lines = sum(len(t.lines) for t in d.topics)
        print(f"{d.file}: quest {d.quest or '?'}, {len(d.speakers)} speaker(s), "
              f"{len(d.topics)} topic(s), {lines} line(s)")
    for p in sorted(problems, key=lambda p: (p.level != "error", p.file, p.line)):
        mark = "ERROR" if p.level == "error" else "note"
        print(f"  {mark} {p.file}:{p.line}: {p.text}")
    errors = sum(p.level == "error" for p in problems)
    if not found:
        print(f"No dialogue files (*.md) in {folder}.")
        return 2
    if errors:
        print(f"Dialogue has {errors} problem(s) to fix.")
        return 1
    print(f"Dialogue ok: {len(found)} file(s), {sum(len(d.topics) for d in found)} topic(s).")
    return 0
