"""The command line: finds the commands in mpm/commands/ and runs one.

A command is a module there with:
    NAME = "release"            the word you type
    HELP = "one line of help"
    def add_arguments(parser)   its own options
    def run(args, cfg) -> int   0 = fine, 1 = problems found
New commands only add a file; this one never needs to change.
Every run is written in the journal (mpm/journal.py), unless the command says RECORDED = False.
"""
import argparse
import importlib
import pkgutil

from . import VERSION, config, journal
from . import commands as commands_pkg


def load_commands() -> dict:
    found = {}
    for info in sorted(pkgutil.iter_modules(commands_pkg.__path__), key=lambda i: i.name):
        module = importlib.import_module(f"{commands_pkg.__name__}.{info.name}")
        if hasattr(module, "NAME") and hasattr(module, "run"):
            found[module.NAME] = module
    return found


def main(argv: list) -> int:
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
    cfg = config.load()
    if not getattr(module, "RECORDED", True):
        return module.run(args, cfg)
    return journal.recorded(cfg.journal, args.command, args, lambda: module.run(args, cfg))
