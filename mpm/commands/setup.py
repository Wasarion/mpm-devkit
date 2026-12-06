"""mpm setup [--set KEY=VALUE ...] [--apply] [--force]

Sets the kit up on this PC: makes mpm.local.json, the kit's settings, so nobody writes it by hand.
  1. It looks for what the kit uses (the game, MO2, xEdit, Spriggit, your clones, your private
     words) and shows what it found, and where.
  2. It asks for what it couldn't find, after saying what it is for and where to get it
     (Enter skips one).
  3. It shows the settings it would write and writes them only when you say yes. Then it offers the
     Moth window shortcut, and ends with what mpm doctor still finds missing.
What is in mpm.local.json already stays as it is: setup only adds. The old file is kept in backups\\.
A broken mpm.local.json is shown, and replaced only when you say so (it is kept in backups\\ too).

Without a keyboard (Claude, a script): nothing is asked and nothing is written. --set fills in what
setup can't find (paths as you copy them, single \\ is fine), --apply writes, and --force is needed
when mpm.local.json is there already. See mpm/setup.py for where each setting is looked for.
Exit codes: 0 done (or nothing to do), 2 refused (a value setup can't use, or a file there without --force).
"""
import os
import subprocess
import sys

from .. import build, config, setup

NAME = "setup"
HELP = "set the kit up on this PC: finds what it can, asks for the rest, writes mpm.local.json when you say yes"
RUNS_WITH_BROKEN_SETTINGS = True    # it is how a broken file gets fixed


def add_arguments(p):
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="a setting setup can't find, e.g. --set spriggit=X:\\Tools\\Spriggit\\Spriggit.CLI.exe "
                        "(more than one --set is fine)")
    p.add_argument("--apply", action="store_true", help="write mpm.local.json (without a keyboard, nothing is "
                                                         "written without it)")
    p.add_argument("--force", action="store_true", help="with --apply: add to an mpm.local.json that is there "
                                                         "(the old one is kept in backups)")


def interactive() -> bool:
    """Is a person at the keyboard? (Claude's and a script's runs have no keyboard.)"""
    return sys.stdin.isatty() and sys.stdout.isatty()


def make_shortcut(cfg) -> str:
    """The Moth window shortcuts (as mpm corner --shortcut makes them); what happened, in a line."""
    from .. import shortcut
    if not shortcut.on_windows():
        return "the Moth window shortcut is made on Windows only"
    try:
        made, kept = shortcut.make(shortcut.places(), config.KIT_DIR, build.builds_dir(cfg), shortcut.pythonw())
    except FileNotFoundError as e:
        return f"no shortcut: {e}"
    except (OSError, subprocess.CalledProcessError) as e:
        return f"couldn't make the shortcut: {e}"
    if made:
        return "made the Moth window shortcut on the Desktop and in the Start menu"
    return "the Moth window shortcut is there already" if kept else "no place for a shortcut found"


def doctor_line(path: str) -> str:
    """What mpm doctor's quick checks still find missing, in a line."""
    from .. import doctor
    try:
        cfg = config.load(path)
    except config.ConfigError as e:
        return f"mpm.local.json still can't be read: {e}"
    missing = doctor.problems(doctor.findings(cfg, deep=False))
    if not missing:
        return "mpm doctor's quick checks find everything. Run py mpm.py doctor for the full check."
    return (f"Still missing ({len(missing)}): {', '.join(f.name for f in missing)}. "
            "py mpm.py doctor says what each is for and how to fix it.")


def _sets(pairs: list) -> dict:
    out = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key.strip():
            raise setup.Refused(f"--set wants KEY=VALUE, like --set spriggit=X:\\Tools\\Spriggit.CLI.exe (not \"{pair}\")")
        out[key.strip()] = value
    return out


def _shown(item) -> str:
    """An item's value as it is shown: private words are counted, never shown."""
    if item.key == "private_words":
        text = f"{len(item.value)} word(s) a release must never contain"
        return text + (" (new: " + ", ".join(item.added) + ")" if item.added else "")
    return str(item.value)


def _yes(question: str, default: bool) -> bool:
    answer = input(question + (" [Y/n] " if default else " [y/N] ")).strip().lower()
    return default if not answer else answer.startswith("y")


def _ask(item, look) -> None:
    """Asks a person for one setting until it is one the kit can use, or skipped (Enter)."""
    while True:
        answer = input(f"  {item.ask} (Enter to skip): ")
        if not answer.strip():
            print("  skipped")
            return
        try:
            item.value = setup.check(item.key, answer, look)
        except setup.Refused as e:
            print(f"  {e}. Try again, or Enter to skip.")
            continue
        item.where, item.new = "you gave it", True
        return


def run(args, cfg) -> int:
    path = config.LOCAL_FILE
    person = interactive() and not args.apply
    print("mpm setup: the kit's settings for this PC (mpm.local.json).")
    print("It looks for what the kit uses, asks for what it can't find, shows you the settings, and writes them "
          + ("only when you say yes." if person else "only with --apply."))
    current, broken = {}, ""
    if os.path.isfile(path):
        try:
            current = config._read(path)
        except config.ConfigError as e:
            broken = str(e)
    if broken:
        print(f"\nYour mpm.local.json can't be read: {broken}")
        print("  setup starts again from nothing; the broken file is kept in backups\\ when the new one is written.")
    try:
        look = setup.this_pc()
        items = setup.plan(current, look, _sets(args.set))
    except setup.Refused as e:
        print(f"Refused: {e}")
        return 2

    step = 1
    print(f"\n{step}. What setup found")
    for item in items:
        if item.value is not None:
            print(f"  {item.label}: {_shown(item)}")
            print(f"      ({item.where}{'' if item.new else ', kept as it is'})")
    missing = [i for i in items if i.value is None]
    if missing:
        step += 1
        print(f"\n{step}. What setup couldn't find")
        for item in missing:
            print(f"  {item.label}: not found. The kit uses it for {item.what}.")
            print(f"      to get it: {item.get}")
            if person and item.ask:
                _ask(item, look)
            elif item.ask:
                print(f"      then: py mpm.py setup --set {item.key}=<its path>")

    new = setup.changes(items)
    if not new:
        print("\nNothing to add: mpm.local.json has everything setup can find." if os.path.isfile(path)
              else "\nNothing to add: setup found nothing to write.")
        print(doctor_line(path))
        return 0
    step += 1
    print(f"\n{step}. The settings to write ({path})")
    for item in new:
        print(f'  "{item.key}": {_shown(item)}')
    exists = os.path.isfile(path)
    if exists:
        print(f"  The {len(current)} setting(s) in it now stay as they are" if current else "  The broken file is replaced",
              "(the old file is kept in backups\\).")
    if person:
        if not _yes("Write them?", default=False):
            print("Nothing written.")
            return 0
    elif not args.apply:
        print("\nNothing written. To write them: py mpm.py setup --apply" + (" --force" if exists else "")
              + "  (with the same --set, if you gave any)")
        return 0
    elif exists and not args.force:
        print(f"Refused: {path} is there already. Add --force to add these settings to it (the old one is kept "
              "in backups\\).")
        return 2
    backup = setup.write(path, setup.merged(current, items), cfg.backups or config.DEFAULT_BACKUPS)
    print(f"Written: {path}" + (f" (the old one is in {backup})" if backup else ""))
    if not person or _yes("Make the Moth window shortcut (Desktop and Start menu)?", default=True):
        print(make_shortcut(cfg))
    print(doctor_line(path))
    return 0
