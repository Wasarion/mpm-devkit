"""mpm corner [--where top-left]
   mpm corner --shortcut [--force]

Opens the small window that stays in a corner of the screen and shows what the kit is doing:
ready to mod or not, a run going now, the last result, our Papyrus errors, programs open, who
has the game/CK/xEdit lock, and a line to click for the studio's quest doctor and snapshots.
It runs until you close it. Start it with pyw instead of py to have no console window:
    pyw mpm.py corner
Only one is open at a time: starting it again brings the open one to the front. Drag it
anywhere and it opens there next time (the place is kept in the "builds" folder, corner.json).
--shortcut makes "Moth window" shortcuts on the Desktop and in the Start menu, with the moth
icon, that open it (mpm/shortcut.py); it doesn't open the window. It makes the missing ones and
keeps the ones there as they are; --force replaces those too. Run it from the kit you use (the
copy with mpm.local.json): the shortcuts start the copy they were made from.
See mpm/corner.py. Exit codes: 0 closed (or brought forward), 2 no window possible here.
"""
import os
import subprocess
import threading

from .. import build, config, shortcut

NAME = "corner"
HELP = "a small window in a corner of the screen that shows what the kit is doing"
RECORDED = False    # it stays open for hours and only watches


def add_arguments(p):
    p.add_argument("--where", choices=["top-left", "top-right", "bottom-left", "bottom-right"],
                   help="which corner of the screen (default top-left, or the \"corner\" setting); "
                        "you can move it afterwards")
    p.add_argument("--shortcut", action="store_true",
                   help="make \"Moth window\" shortcuts on the Desktop and in the Start menu that open it")
    p.add_argument("--force", action="store_true", help="with --shortcut: replace shortcuts that are there")


def _shortcut(args, cfg) -> int:
    if not shortcut.on_windows():
        print("Refused: shortcuts are made on Windows only.")
        return 2
    kit = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        made, kept = shortcut.make(shortcut.places(), kit, build.builds_dir(cfg), shortcut.pythonw(),
                                   force=args.force)
    except FileNotFoundError as e:
        print(f"Refused: {e}")
        return 2
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"Couldn't make the shortcuts: {e}")
        return 1
    for path in made:
        print(f"  made {path}")
    for path in kept:
        print(f"  kept {path} (it's there already; --force replaces it)")
    if made and not os.path.isfile(config.LOCAL_FILE):
        print(f"Note: this copy of the kit ({kit}) isn't set up (no mpm.local.json), and the shortcuts start "
              "this copy. If you use the kit from another folder, run this there with --force.")
    print("Click \"Moth window\" on the Desktop or in the Start menu to open the corner window "
          "(right-click it in the Start menu to pin it to the taskbar).")
    return 0


def run(args, cfg) -> int:
    if getattr(args, "shortcut", False):
        return _shortcut(args, cfg)
    from .. import corner
    where = args.where or cfg.corner or corner.DEFAULT_WHERE
    if where not in corner.CORNERS:
        print(f"Refused: the \"corner\" setting is '{where}'; it can be " + ", ".join(corner.CORNERS) + ".")
        return 2
    lock = corner.claim(corner.PORT)
    if lock is None:
        if corner.poke(corner.PORT):
            print("mpm corner is already open: brought it to the front.")
            return 0
        print(f"Refused: port {corner.PORT} on this PC is taken by another program, so mpm corner "
              "can't tell whether it's already open.")
        return 2
    try:
        try:
            window = corner.CornerWindow(corner.CornerSource(cfg), where,
                                         keep_file=os.path.join(build.builds_dir(cfg), "corner.json"))
        except Exception as e:      # no Tkinter, or no screen (e.g. over SSH)
            print(f"Refused: can't open a window here ({type(e).__name__}: {e}).")
            return 2
        threading.Thread(target=corner.listen, args=(lock, window.wake), daemon=True).start()
        print("mpm corner is open (close its window to stop it).")
        window.root.mainloop()
        return 0
    finally:
        corner.release(lock)
