"""mpm dialogue check <mod>
   mpm dialogue build <mod> [--apply] [--force]

check: reads the quest dialogue written as text in <mod>/dialogue/*.md and checks it: every line
the kit doesn't know, a speaker missing from the table, a condition it can't read, a topic twice.
Each problem is shown with its file and line. Read-only.

build: makes the dialogue's records (quest if new, branches, topics, lines) in the mod's plugin,
through Spriggit: the plugin as text in a scratch folder, the records written into it, Spriggit
builds the plugin. Without --apply it only shows what it would make. With --apply it writes the
plugin and the fragment scripts' sources into <builds>/<mod>/dialogue/, and the form IDs it gave
into <mod>/dialogue/ids.json (commit that file: it keeps every line's ID, and so its voice file
name, the same in the next build). It never changes the repo's plugin or MO2.

The format is in mpm/dialogue.py and the README.
Exit codes: 0 ok, 1 problems found, 2 refused (no dialogue folder, no Spriggit, no plugin...).
"""
import os
import shutil
import tempfile

from .. import build, dialogue, dialogue_build, mo2sync, spriggit

NAME = "dialogue"
HELP = "a quest's dialogue written as text: check it, build its records"


def add_arguments(p):
    sub = p.add_subparsers(dest="action", required=True, metavar="<action>")
    c = sub.add_parser("check", help="read <mod>/dialogue/*.md and show every problem with its file and line")
    c.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    b = sub.add_parser("build", help="make the dialogue's records in the mod's plugin, through Spriggit")
    b.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    b.add_argument("--apply", action="store_true",
                   help="build the plugin into <builds>/<mod>/dialogue/ and save the IDs in dialogue/ids.json")
    b.add_argument("--force", action="store_true", help="replace a plugin built before")


def _check(folder):
    found, problems = dialogue.check_folder(folder)
    for d in found:
        lines = sum(len(t.lines) for t in d.topics)
        print(f"{d.file}: quest {d.quest or '?'}, {len(d.speakers)} speaker(s), "
              f"{len(d.topics)} topic(s), {lines} line(s)")
    for p in sorted(problems, key=lambda p: (p.level != "error", p.file, p.line)):
        mark = "ERROR" if p.level == "error" else "note"
        print(f"  {mark} {p.file}:{p.line}: {p.text}")
    return found, sum(p.level == "error" for p in problems)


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
    if args.action == "build" and not (cfg.spriggit and os.path.isfile(cfg.spriggit)):
        print("Spriggit isn't found: download Spriggit's CLI and set \"spriggit\" in mpm.local.json.")
        return 2
    found, errors = _check(folder)
    if not found:
        print(f"No dialogue files (*.md) in {folder}.")
        return 2
    if errors:
        print(f"Dialogue has {errors} problem(s) to fix.")
        return 1
    if args.action == "check":
        print(f"Dialogue ok: {len(found)} file(s), {sum(len(d.topics) for d in found)} topic(s).")
        return 0
    return _build(args, cfg, repo, mod, folder, found)


def _build(args, cfg, repo, mod, folder, found) -> int:
    plugins = mo2sync.plugins_of(os.path.join(repo, mod, "mod"))
    if len(plugins) != 1:
        print(f"{mod}/mod has {len(plugins)} plugins: dialogue build needs exactly one to put the records in.")
        return 2
    plugin = os.path.join(repo, mod, "mod", plugins[0])
    out_dir = os.path.join(build.builds_dir(cfg), mod, "dialogue")
    target = os.path.join(out_dir, plugins[0])
    if args.apply and os.path.exists(target) and not args.force:
        print(f"{target} is there from an earlier build: add --force to replace it.")
        return 2
    ids_path = os.path.join(folder, "ids.json")
    scratch = tempfile.mkdtemp(prefix="mpm-dialogue-")
    try:
        text = os.path.join(scratch, "text")
        spriggit.to_text(cfg.spriggit, plugin, text)
        result = dialogue_build.plan(text, found, dialogue_build.load_ids(ids_path))
        for note in result.notes:
            print(f"  note: {note}")
        if result.errors:
            for e in result.errors:
                print(f"  ERROR {e}")
            print(f"Can't build: {len(result.errors)} problem(s).")
            return 1
        topics = sum(len(d.topics) for d in found)
        lines = sum(len(t.lines) for d in found for t in d.topics)
        what = (f"{topics} topic(s), {lines} line(s), {len(result.scripts)} fragment script(s), "
                f"{result.new} new form ID(s)")
        if not args.apply:
            print(f"Would build {plugins[0]} with {what}. Nothing written: add --apply.")
            return 0
        dialogue_build.write(text, result)
        os.makedirs(out_dir, exist_ok=True)
        spriggit.to_plugin(cfg.spriggit, text, target, force=args.force)
        sources = os.path.join(out_dir, "Source", "Scripts")
        for name, source in result.scripts.items():
            os.makedirs(sources, exist_ok=True)
            with open(os.path.join(sources, name + ".psc"), "w", encoding="utf-8", newline="\r\n") as f:
                f.write(source)
        dialogue_build.save_ids(ids_path, result.ids, apply=True)
    except (OSError, RuntimeError, ValueError) as e:
        print(e)
        return 1
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    print(f"  IDs kept in {ids_path} (commit it)")
    if result.scripts:
        print(f"  fragment sources in {sources}: compile them with our other scripts")
    print(f"Built {target} with {what}.")
    return 0
