"""MPM dev kit. Start here:  py mpm.py --help   (and the "Start here" part of README.md)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mpm import cli, no_console  # noqa: E402

if __name__ == "__main__":
    # Without a console (pyw, the Moth window shortcut), a refusal or crash is shown in a message box.
    sys.exit(no_console.run(cli.main, sys.argv[1:]))
