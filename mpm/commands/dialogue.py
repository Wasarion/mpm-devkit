"""mpm dialogue check <mod>
   mpm dialogue build <mod> [--apply] [--force]
   mpm dialogue script <mod> [--out FOLDER] [--force]
   mpm dialogue stand-in <mod> [--out FOLDER] [--force]
   mpm dialogue vanilla "<words>" [--voice-type TYPE] [--master Skyrim.esm] [--limit N]

check: reads the quest dialogue written as text in <mod>/dialogue/*.md and checks it: every line
the kit doesn't know, a speaker missing from the table, a condition it can't read, a topic twice.
Each problem is shown with its file and line. Read-only.

build: makes the dialogue's records (quest if new, branches, topics, lines) in the mod's plugin,
through Spriggit: the plugin as text in a scratch folder, the records written into it, Spriggit
builds the plugin. Without --apply it only shows what it would make. With --apply it writes the
plugin into <builds>/<mod>/dialogue/, the fragment scripts' sources into its Source/Scripts/ (where
the CK reads them) and, when the Papyrus compiler is set up, the compiled scripts into its Scripts/;
and the form IDs it gave into <mod>/dialogue/ids.json (commit that file: it keeps every line's ID,
and so its voice file name, the same in the next build). It never changes the repo's plugin or MO2.
An earlier build in that folder is replaced only with --force, and then all of it, so no
fragment script of a topic since removed is left behind.

script: the recording list for the built lines: lines.csv (what mpm voice reads) and a page per
speaker, with each response's voice file name the way the CK names it (mpm/dialogue_voice.py).
Into <builds>/<mod>/voice/ or --out; refuses to replace them without --force. check also says which
lines have no voice file in the mod yet, and which voice files no line uses.

stand-in: stand-in voices (mpm/stand_in.py). Windows' own voice speaks each line that has no recording
yet into the recordings folder (as script, it writes lines.csv there when it isn't there yet), so
`mpm voice` can make the game's voice files and the quest is heard before anyone records it. A man's
line is made lower when Windows has only a woman's voice. A recording is never replaced; a stand-in
is spoken again when its line's text changed, or with --force.

vanilla: finds a line of the game's own by its words (mpm/vanilla_lines.py), with the voice types
that have a voice file for it, to use as 'voice: vanilla <form key>'. Reads the master and its
strings from the game's Data folder (game_dir); needs no mod.

A quest's stages, journal entries and objectives go in the same folder as a table, stages.md (or
<name>.stages.md; see mpm/stages.py): check reads them too, and build makes them in the quest, with the
quest's fragment script that shows the objectives.

The format is in mpm/dialogue.py, mpm/stages.py and docs/dialogue.md.
Exit codes: 0 ok, 1 problems found, 2 refused (no dialogue folder, no Spriggit, no plugin...).
"""
import os
import shutil
import tempfile

from .. import (build, dialogue, dialogue_build, dialogue_voice, mo2sync, papyrus, spriggit, stages, stand_in,
                vanilla_lines, voice)

NAME = "dialogue"
HELP = "a quest's dialogue written as text: check it, build its records, list its lines to record, stand-in voices"


def add_arguments(p):
    sub = p.add_subparsers(dest="action", required=True, metavar="<action>")
    c = sub.add_parser("check", help="read <mod>/dialogue/*.md and show every problem with its file and line", description="read <mod>/dialogue/*.md and show every problem with its file and line")
    c.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    b = sub.add_parser("build", help="make the dialogue's records in the mod's plugin, through Spriggit", description="make the dialogue's records in the mod's plugin, through Spriggit")
    b.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    b.add_argument("--apply", action="store_true",
                   help="build the plugin into <builds>/<mod>/dialogue/ and save the IDs in dialogue/ids.json")
    b.add_argument("--force", action="store_true", help="replace the earlier build: its plugin and fragment scripts")
    s = sub.add_parser("script", help="the lines to record: lines.csv for mpm voice and a page per speaker", description="the lines to record: lines.csv for mpm voice and a page per speaker")
    s.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    s.add_argument("--out", help="the recordings folder (default: <builds>/<mod>/voice)")
    s.add_argument("--force", action="store_true", help="replace lines.csv and the pages made before")
    what = "stand-in voices: Windows' own voice speaks each line not recorded yet, into the recordings folder"
    v = sub.add_parser("stand-in", help=what, description=what)
    v.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    v.add_argument("--out", help="the recordings folder (default: <builds>/<mod>/voice)")
    v.add_argument("--force", action="store_true",
                   help="speak every stand-in again (a recording is never replaced, with or without it)")
    what = "find a line of the game's own by its words, for 'voice: vanilla <form key>'"
    f = sub.add_parser("vanilla", help=what, description=what)
    f.add_argument("words", help="words the line says, in any order (e.g. \"just this once\")")
    f.add_argument("--voice-type", help="only lines this voice type has a voice file for (e.g. FemaleYoungEager)")
    f.add_argument("--master", default="Skyrim.esm", help="the master to look in (default Skyrim.esm; e.g. Dawnguard.esm)")
    f.add_argument("--limit", type=int, default=20, help="show at most this many lines (default 20)")


def _check(folder):
    """(dialogues, stage tables, errors) of the folder, with every problem shown."""
    found, problems = dialogue.check_folder(folder)
    quests, more = stages.check_folder(folder)
    problems += more + stages.cross_check(found, quests)
    for s in quests:
        marked = sum(bool(x.markers) for x in s.objectives())
        more = f" ({marked} with a marker)" if marked else ""
        more += f", {len(s.aliases)} alias(es)" if s.aliases is not None else ""
        said = stages.about(s)
        print(f"{s.file}: quest {s.quest or '?'}, {len(s.stages)} stage(s), {len(s.objectives())} objective(s)"
              + more + (f"; {said}" if said else ""))
    for d in found:
        lines = sum(len(t.lines) for t in d.topics)
        print(f"{d.file}: quest {d.quest or '?'}, {len(d.speakers)} speaker(s), "
              f"{len(d.topics)} topic(s), {lines} line(s)")
        kinds = [x.voice for t in d.topics for x in t.lines]
        if any(k != "actor" for k in kinds):
            print("  voices: " + ", ".join(f"{kinds.count(k)} {k}" for k in dialogue.VOICES))
    for p in sorted(problems, key=lambda p: (p.level != "error", p.file, p.line)):
        mark = "ERROR" if p.level == "error" else "note"
        print(f"  {mark} {p.file}:{p.line}: {p.text}")
    return found, quests, sum(p.level == "error" for p in problems)


def run(args, cfg) -> int:
    if args.action == "vanilla":
        return _vanilla(args, cfg)
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    folder = os.path.join(repo, mod, "dialogue")
    if not os.path.isdir(folder):
        print(f"Refused: {mod} has no dialogue folder ({folder}): the dialogue text goes in <mod>/dialogue/<quest>.md")
        return 2
    if args.action == "build" and not (cfg.spriggit and os.path.isfile(cfg.spriggit)):
        print("Refused: Spriggit isn't found: download Spriggit's CLI and set \"spriggit\" in mpm.local.json.")
        return 2
    found, quests, errors = _check(folder)
    if not found and not quests:
        print(f"Refused: no dialogue files (*.md) or stage tables (stages.md) in {folder}.")
        return 2
    if errors:
        print(f"Dialogue has {errors} problem(s) to fix.")
        return 1
    try:
        if args.action == "check":
            _voice_status(repo, mod, folder, found)
            _vanilla_status(cfg, found)
            print(f"Dialogue ok: {len(found)} file(s), {sum(len(d.topics) for d in found)} topic(s), "
                  f"{len(quests)} stage table(s).")
            return 0
        if args.action == "script":
            return _script(args, cfg, mod, folder, found)
        if args.action == "stand-in":
            return _stand_in(args, cfg, mod, folder, found)
        return _build(args, cfg, repo, mod, folder, found, quests)
    except dialogue_build.IdsError as e:
        print(e)
        return 1


def _voice_status(repo, mod, folder, found):
    """With ids.json (after a build): the lines with no voice file in the mod, the voice files no line uses."""
    ids_path = os.path.join(folder, "ids.json")
    plugins = mo2sync.plugins_of(os.path.join(repo, mod, "mod"))
    if not os.path.isfile(ids_path) or len(plugins) != 1:
        return
    lines, _ = dialogue_voice.voice_lines(found, dialogue_build.load_ids(ids_path))
    missing, unused = dialogue_voice.compare(os.path.join(repo, mod, "mod"), plugins[0], lines)
    if missing:
        print(f"  note: {len(missing)} response(s) have no voice file yet (mpm dialogue script lists them)")
    for rel in unused:
        print(f"  note: no line uses the voice file {rel}")


def _vanilla(args, cfg) -> int:
    """mpm dialogue vanilla: the game's lines with these words, and who can say them."""
    data = os.path.join(cfg.game_dir, "Data") if cfg.game_dir else ""
    path = os.path.join(data, args.master) if data else ""
    if not path or not os.path.isfile(path):
        print(f"Refused: {args.master} isn't found: set \"game_dir\" in mpm.local.json to the game's folder.")
        return 2
    try:
        with open(path, "rb") as f:
            master = f.read()
        lines = vanilla_lines.read_lines(master, args.master, vanilla_lines.strings_for(data, args.master))
        names = vanilla_lines.voice_type_names(master)
        if args.master.lower() != "skyrim.esm" and os.path.isfile(os.path.join(data, "Skyrim.esm")):
            with open(os.path.join(data, "Skyrim.esm"), "rb") as f:     # a DLC's lines use Skyrim's voice types too
                names = {**vanilla_lines.voice_type_names(f.read()), **names}
        voices = dialogue_voice.vanilla_voices(data, args.master)
    except (OSError, ValueError) as e:
        print(e)
        return 1
    by_line = {}
    for voice_type, object_id in voices:
        by_line.setdefault(object_id, []).append(names.get(voice_type, voice_type))
    found = []
    for line in vanilla_lines.search(lines, args.words):
        line.voice_types = sorted(by_line.get(int(line.form_key.split(":")[0], 16), []), key=str.lower)
        if args.voice_type and args.voice_type.lower() not in (v.lower() for v in line.voice_types):
            continue
        found.append(line)
    if not found:
        who = f" that {args.voice_type} has a voice for" if args.voice_type else ""
        print(f"No line in {args.master}{who} says all of: {args.words}")
        return 1
    for line in found[:args.limit]:
        print(f"{line.form_key}  (topic {line.topic or '?'})")
        for text in line.texts:
            print(f"  \"{text}\"")
        if line.voice_types:
            print(f"  voices ({len(line.voice_types)}): {', '.join(line.voice_types)}")
            print(f"  use it: voice: vanilla {line.form_key}")
        else:
            print("  no voice file in the game for any voice type: the game would say it silently")
    if len(found) > args.limit:
        print(f"... and {len(found) - args.limit} more: add words, or --voice-type.")
    print(f"{len(found)} line(s) found in {args.master}.")
    return 0


def _vanilla_status(cfg, found):
    """'voice: vanilla' lines the speaker's voice type has no voice file for, in the game's archives.
    Notes, not errors: the game here may have another language's voices. Needs game_dir."""
    data = os.path.join(cfg.game_dir, "Data") if cfg.game_dir else ""
    if data and os.path.isdir(data) and any(x.voice == "vanilla" for d in found for t in d.topics for x in t.lines):
        for text in dialogue_voice.check_vanilla(found, data):
            print(f"  note: {text}")


def _script(args, cfg, mod, folder, found) -> int:
    lines, errors = dialogue_voice.voice_lines(found, dialogue_build.load_ids(os.path.join(folder, "ids.json")))
    for e in errors:
        print(f"  ERROR {e}")
    if errors:
        print(f"{len(errors)} line(s) have no form ID, so no voice file name yet.")
        return 1
    out_dir = args.out or os.path.join(build.builds_dir(cfg), mod, "voice")
    try:
        made = dialogue_voice.write_script(out_dir, lines, force=args.force)
    except FileExistsError as e:
        print(f"Refused: {e}")
        return 2
    except OSError as e:
        print(e)
        return 1
    for path in made:
        print(f"  wrote {path}")
    plugins = mo2sync.plugins_of(os.path.join(os.path.dirname(folder), "mod"))
    plugin = plugins[0] if len(plugins) == 1 else "<the plugin>"
    print(f"Record each line as <voice type>\\<file>.wav in {out_dir}, then: "
          f"mpm voice \"{out_dir}\" --plugin \"{plugin}\" --out <the mod folder> --missing")
    actor = [x for x in lines if x.voice == "actor"]
    vanilla = sum(x.voice == "vanilla" for d in found for t in d.topics for x in t.lines)
    if len(actor) == len(lines) and not vanilla:
        print(f"{len(lines)} response(s) to record, for {len({x.speaker for x in lines})} speaker(s).")
    else:
        print(f"{len(actor)} response(s) for an actor to record, {len(lines) - len(actor)} for an AI voice "
              f"(in lines.csv, not on the actors' pages); {vanilla} line(s) play the game's own voice.")
    return 0


def _stand_in(args, cfg, mod, folder, found) -> int:
    lines, errors = dialogue_voice.voice_lines(found, dialogue_build.load_ids(os.path.join(folder, "ids.json")))
    for e in errors:
        print(f"  ERROR {e}")
    if errors:
        print(f"{len(errors)} line(s) have no form ID, so no voice file name yet.")
        return 1
    out_dir = args.out or os.path.join(build.builds_dir(cfg), mod, "voice")
    listed = os.path.join(out_dir, "lines.csv")
    try:
        if not os.path.isfile(listed):
            dialogue_voice.write_script(out_dir, lines)
            print(f"  wrote {listed} and a page per speaker")
        elif {(x.voicetype, x.file, x.text) for x in voice.read_lines(listed)} != \
                {(x.voice_type, x.file, x.text) for x in lines}:
            print(f"  note: {listed} is older than the dialogue: `mpm dialogue script {mod} --force` writes it again")
        before = {x.file: stand_in.state(out_dir, x) for x in lines}
        ffmpeg = os.path.join(cfg.game_dir, voice.LIPGEN, voice.TOOLS["ffmpeg"]) if cfg.game_dir else ""
        made = stand_in.make(lines, out_dir, ffmpeg if os.path.isfile(ffmpeg) else "", force=args.force)
    except (stand_in.Failed, OSError, ValueError) as e:
        print(e)
        return 1
    for m in made:
        how = ", made lower" if m.lowered else ""
        print(f"  spoke {m.line.voice_type}\\{m.line.file}.wav ({m.voice}{how})")
        if stand_in.gender(m.line.voice_type) == "Male" and not m.lowered and "female" in m.voice.lower():
            print("    note: a woman's voice for a man: set \"game_dir\" so the Creation Kit's ffmpeg can make it lower")
    recorded = sum(1 for s in before.values() if s == "recorded")
    plugins = mo2sync.plugins_of(os.path.join(os.path.dirname(folder), "mod"))
    plugin = plugins[0] if len(plugins) == 1 else "<the plugin>"
    print(f"{len(made)} stand-in(s) made, {len(lines) - len(made) - recorded} kept, {recorded} recorded.")
    print(f"Next, the game's voice files from them: mpm voice \"{out_dir}\" --plugin \"{plugin}\" --out <the mod folder> --missing")
    return 0


def _book_finder(cfg, repo, mod, scratch):
    """For 'When read:' books the mod's plugin hasn't got: a function (editor ID or form key) ->
    (path in the text, YAML, plugin) or None. It looks in the plugins of the mods repo's other mods,
    each turned into text with Spriggit once, when first needed. A game master (Skyrim.esm...) is far
    too big for that: its books are copied in with xEdit instead (the build's error says so)."""
    candidates = []
    for name in sorted(os.listdir(repo)) if os.path.isdir(repo) else []:
        if name != mod:
            folder = os.path.join(repo, name, "mod")
            candidates += [(p, os.path.join(folder, p)) for p in mo2sync.plugins_of(folder)]
    texts = {}

    def text_of(name, path):
        if name not in texts:
            texts[name] = os.path.join(scratch, f"book-source-{len(texts)}")
            spriggit.to_text(cfg.spriggit, path, texts[name])
        return texts[name]

    def find(book):
        wanted = book.split(":", 1)[1].lower() if dialogue.FORM_KEY.match(book) else None
        for name, path in candidates:
            if wanted and name.lower() != wanted:
                continue
            text = text_of(name, path)
            folder = os.path.join(text, "Books")
            for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
                if f.endswith(".yaml"):
                    with open(os.path.join(folder, f), encoding="utf-8") as fh:
                        yaml = fh.read()
                    if dialogue_build.is_book(yaml, book):
                        return f"Books/{f}", yaml, name
        return None
    return find


def _build(args, cfg, repo, mod, folder, found, quests=()) -> int:
    plugins = mo2sync.plugins_of(os.path.join(repo, mod, "mod"))
    if len(plugins) != 1:
        print(f"Refused: {mod}/mod has {len(plugins)} plugins: dialogue build needs exactly one to put the records in.")
        return 2
    plugin = os.path.join(repo, mod, "mod", plugins[0])
    out_dir = os.path.join(build.builds_dir(cfg), mod, "dialogue")
    target = os.path.join(out_dir, plugins[0])
    earlier = os.path.isdir(out_dir) and os.listdir(out_dir)
    if args.apply and earlier and not args.force:
        print(f"Refused: {out_dir} holds an earlier build ({', '.join(sorted(earlier))}): "
              "add --force to replace all of it.")
        return 2
    ids_path = os.path.join(folder, "ids.json")
    scratch = tempfile.mkdtemp(prefix="mpm-dialogue-")
    try:
        text = os.path.join(scratch, "text")
        spriggit.to_text(cfg.spriggit, plugin, text)
        result = dialogue_build.plan(text, found, dialogue_build.load_ids(ids_path), quests,
                                     find_book=_book_finder(cfg, repo, mod, scratch))
        for note in result.notes:
            print(f"  note: {note}")
        _vanilla_status(cfg, found)
        if result.errors:
            for e in result.errors:
                print(f"  ERROR {e}")
            print(f"Can't build: {len(result.errors)} problem(s).")
            return 1
        topics = sum(len(d.topics) for d in found)
        lines = sum(len(t.lines) for d in found for t in d.topics)
        stage_count = sum(len(s.stages) for s in quests)
        what = (f"{topics} topic(s), {lines} line(s), {stage_count} stage(s), {len(result.scripts)} script(s), "
                f"{result.new} new form ID(s)")
        if not args.apply:
            print(f"Would build {plugins[0]} with {what}. Nothing written: add --apply.")
            return 0
        dialogue_build.write(text, result)
        if earlier:   # --force: the whole earlier build goes, so no fragment of a topic since removed is left in it
            shutil.rmtree(out_dir)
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
        _compile(cfg, sources, os.path.join(out_dir, "Scripts"))
    print(f"Built {target} with {what}.")
    print(f"To try it: copy everything in {out_dir} into the mod's folder (the plugin, Scripts\\ and "
          "Source\\Scripts\\, where the CK reads the fragments' code).")
    return 0


def _compile(cfg, sources, out):
    """The fragments compiled next to the plugin (Scripts\\), when the Papyrus compiler is set up.
    Without it the build still counts: the sources are there to compile later (mpm compile)."""
    try:
        made = papyrus.compile_scripts(cfg, [sources], out, force=True)
    except (papyrus.Refused, papyrus.Failed) as e:
        print(f"  fragments not compiled: {e}")
        print(f"  their sources are in {sources}: py mpm.py compile \"{sources}\" --out \"{out}\"")
        return
    print(f"  compiled {len(made)} script(s) into {out}")
