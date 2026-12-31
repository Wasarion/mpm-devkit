"""mpm lint <mod> [--plugin NAME] [--hints]
mpm lint --text <plugin text folder> --scripts <folder> [--scripts <folder> ...]

Looks for Bethesda's known bug patterns in a mod's plugin, as Spriggit text (<mod>/source/spriggit/<plugin>/,
written by `mpm spriggit save`), and its script sources (<mod>/mod/Source/Scripts/): properties never
filled, stages, objectives and fragments that don't exist, `x == 1` alone on a line, updates nothing
registers or nothing stops, and more (mpm/lint.py). The game's own script sources (Data/Source/Scripts) are
read too, for the vanilla scripts the plugin attaches. When "papyrus_analyzer" is set in mpm.local.json, what Papyrus
Analyzer finds in the mod's scripts is listed too, its name for it in [brackets] (mpm/papyrus_analyzer.py). Read only. With --text and --scripts it reads any
plugin text, a vanilla quest's for one.
"""
import os

from .. import lint, mo2sync, papyrus_analyzer

NAME = "lint"
HELP = "look for Bethesda's known bug patterns in a mod's plugin text and scripts"


def add_arguments(p):
    p.add_argument("mod", nargs="?", help="the mod's folder in the repo, or its name when \"mods_repo\" is set")
    p.add_argument("--plugin", help="which plugin, when the mod has several")
    p.add_argument("--hints", action="store_true", help="also list the hints (safer ways), not only count them")
    p.add_argument("--text", help="instead of a mod: a plugin's Spriggit text folder")
    p.add_argument("--scripts", action="append", help="with --text: a folder of .psc sources (may be given again)")


def _game_sources(cfg) -> list:
    if not cfg.game_dir:
        return []
    folders = [os.path.join(cfg.game_dir, "Data", "Source", "Scripts"), os.path.join(cfg.game_dir, "Data", "Scripts", "Source")]
    return [f for f in folders if os.path.isdir(f)]


def run(args, cfg) -> int:
    if args.text:
        text, scripts = args.text, args.scripts or []
        if not os.path.isdir(text):
            print(f"Refused: {text} isn't a folder.")
            return 2
    else:
        if not args.mod:
            print("Refused: name a mod (or give --text and --scripts).")
            return 2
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
        text = os.path.join(base, found[0])
        scripts = [os.path.join(repo, mod, "mod", "Source", "Scripts"), os.path.join(repo, mod, "mod", "Scripts", "Source")]
    findings = lint.run(text, scripts, _game_sources(cfg))
    if cfg.papyrus_analyzer and not args.text:
        try:
            findings += [lint.Finding("problem" if level == "error" else "warning", f"{script} line {line}", f"{what} [{name}]")
                         for level, script, line, name, what in papyrus_analyzer.lint(cfg, scripts[0])]
        except (papyrus_analyzer.Refused, papyrus_analyzer.Failed) as e:
            findings.append(lint.Finding("warning", "Papyrus Analyzer", f"its checks were left out: {e}"))
    counts = {k: sum(1 for x in findings if x.level == k) for k in ("problem", "warning", "hint")}
    for x in findings:
        if x.level != "hint" or args.hints:
            print(f"  {x.level}: {x.where}: {x.what}")
    if counts["hint"] and not args.hints:
        print(f"  ({counts['hint']} hint(s) for safer ways: add --hints to list them)")
    print(f"{counts['problem']} problem(s), {counts['warning']} warning(s), {counts['hint']} hint(s).")
    return 1 if counts["problem"] else 0
