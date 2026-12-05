"""mpm corner [--where top-left]

Opens the small window that stays in a corner of the screen and shows what the kit is doing:
ready to mod or not, a run going now, the last result, our Papyrus errors, programs open.
It runs until you close it. Start it with pyw instead of py to have no console window:
    pyw mpm.py corner
Only one is open at a time: starting it again brings the open one to the front. Drag it
anywhere and it opens there next time (the place is kept in the "builds" folder, corner.json).
See mpm/corner.py. Exit codes: 0 closed (or brought forward), 2 no window possible here.
"""
import os
import threading

from .. import build

NAME = "corner"
HELP = "a small window in a corner of the screen that shows what the kit is doing"
RECORDED = False    # it stays open for hours and only watches


def add_arguments(p):
    p.add_argument("--where", choices=["top-left", "top-right", "bottom-left", "bottom-right"],
                   help="which corner of the screen (default top-left, or the \"corner\" setting); "
                        "you can move it afterwards")


def run(args, cfg) -> int:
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
