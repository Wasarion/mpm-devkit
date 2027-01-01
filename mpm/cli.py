"""The command line: finds the commands in mpm/commands/ and runs one.

A command is a module there with:
    NAME = "release"            the word you type
    HELP = "one line of help"
    def add_arguments(parser)   its own options
    def run(args, cfg) -> int   0 = done, 1 = problems found (or a step failed),
                                2 = refused, nothing done (it prints a line "Refused: <why>")
                                3 = the game stayed busy, wait and run it again (test, test-save:
                                    mpm/gate.py; it prints a line "Busy: <why>")
New commands only add a file; this one never needs to change.
Every run is written in the journal (mpm/journal.py), unless the command says RECORDED = False.
An error the command doesn't expect never shows a traceback: see _guarded.
A broken mpm.local.json stops every command, except one that says RUNS_WITH_BROKEN_SETTINGS = True (doctor).
"""
import argparse
import importlib
import io
import os
import pkgutil
import re
import sys
import time
import traceback

from . import VERSION, config, journal
from . import commands as commands_pkg


def load_commands() -> dict:
    found = {}
    for info in sorted(pkgutil.iter_modules(commands_pkg.__path__), key=lambda i: i.name):
        module = importlib.import_module(f"{commands_pkg.__name__}.{info.name}")
        if hasattr(module, "NAME") and hasattr(module, "run"):
            found[module.NAME] = module
    return found


def _any_letter() -> None:
    """A letter the output can't show (Japanese, when Windows gives cp1252) is written as its number, \\u30b9,
    and doesn't stop the command."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):        # not a test's own, and not None (no console)
            stream.reconfigure(errors="backslashreplace")


def windows_paths(argv: list) -> list:
    """Git Bash writes C:\\Mods as /c/Mods. It changes that for a program only when the whole word is a path; from a file, a
    variable or behind a = it comes as it is, and Windows would look for a folder named c on the drive we are on."""
    def one(word: str) -> str:
        start, equals, rest = word.partition("=") if word.startswith("--") else ("", "", word)
        m = re.match(r"/([A-Za-z])(/.*)?$", rest, re.DOTALL)
        drive = m and m.group(1).upper() + ":"
        if not m or os.path.exists(rest) or not os.path.exists(drive + "/"):
            return word
        return start + equals + drive + (m.group(2) or "/")
    return [one(word) for word in argv] if os.name == "nt" else list(argv)


def main(argv: list) -> int:
    _any_letter()
    argv = windows_paths(argv)
    commands = load_commands()
    parser = argparse.ArgumentParser(prog="mpm", description=f"MPM dev kit {VERSION}: tools for the Moth Priest mods.")
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    for name, module in commands.items():
        p = sub.add_parser(name, help=module.HELP, description=module.HELP)
        if hasattr(module, "add_arguments"):
            module.add_arguments(p)
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    module = commands[args.command]
    try:
        cfg = config.load()
    except config.ConfigError as e:
        if not getattr(module, "RUNS_WITH_BROKEN_SETTINGS", False):
            print(f"Refused: {e}")
            print("  (or run py mpm.py setup: it makes the file again and keeps the broken one in backups)")
            return 2
        cfg = config.load(path="")      # the defaults, so doctor can say what's wrong and check the rest
        cfg.problem = str(e)
    for key, meant in cfg.unknown:
        print(f'mpm.local.json: "{key}" isn\'t a setting the kit knows, so it is left alone'
              + (f' (did you mean "{meant}"?)' if meant else "") + ".", file=sys.stderr)

    def run():
        return _guarded(args.command, cfg, lambda: module.run(args, cfg))
    if not getattr(module, "RECORDED", True):
        return run()
    return journal.recorded(cfg.journal, args.command, args, run)


def _guarded(name: str, cfg, run) -> int:
    """run(), but what the kit doesn't expect ends in one clear line, never a traceback.
    A file that can't be read or written is named; anything else keeps its details (the traceback)
    in a file in <builds>/crashes/, for a bug report or a Claude session. Exit code 1."""
    try:
        return run()
    except OSError as e:
        where = f": {e.filename}" if e.filename else ""
        print(f"mpm {name} stopped: {e.strerror or e}{where}")
        return 1
    except Exception as e:
        print(f"mpm {name} stopped on an error the kit doesn't expect: {type(e).__name__}: {e}")
        kept = _keep_details(cfg, name)
        if kept:
            print(f"  the details (send them with a bug report): {kept}")
        return 1


def _keep_details(cfg, name: str) -> str:
    from . import build
    folder = os.path.join(build.builds_dir(cfg), "crashes")
    path = os.path.join(folder, f"{time.strftime('%Y%m%d-%H%M%S')}-{name}.txt")
    try:
        os.makedirs(folder, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
    except OSError:
        return ""
    return path
