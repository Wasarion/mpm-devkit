"""mpm corner [--where bottom-right]

Opens the small window that stays in a corner of the screen and shows what the kit is doing:
ready to mod or not, a run going now, the last result, our Papyrus errors, programs open.
It runs until you close it. Start it with pyw instead of py to have no console window:
    pyw mpm.py corner
See mpm/corner.py. Exit codes: 0 closed, 2 no window possible here.
"""
NAME = "corner"
HELP = "a small window in a corner of the screen that shows what the kit is doing"
RECORDED = False    # it stays open for hours and only watches


def add_arguments(p):
    p.add_argument("--where", default="bottom-right", choices=["bottom-right", "top-right", "bottom-left", "top-left"],
                   help="which corner of the screen (default bottom-right); you can move it afterwards")


def run(args, cfg) -> int:
    from .. import corner
    try:
        window = corner.CornerWindow(corner.CornerSource(cfg), args.where)
    except Exception as e:      # no Tkinter, or no screen (e.g. over SSH)
        print(f"Refused: can't open a window here ({type(e).__name__}: {e}).")
        return 2
    print("mpm corner is open (close its window to stop it).")
    window.root.mainloop()
    return 0
