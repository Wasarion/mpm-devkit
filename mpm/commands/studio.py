"""mpm studio [--port 8471] [--no-browser]

Opens mpm studio in your browser: a read-only page that shows what's going on while we make a
mod (open programs, who has the game/CK/xEdit lock, a run going right now, the journal, the mods
and their checks, our Papyrus lines, the snapshots taken). Its Quest doctor buttons show
`mpm quest-doctor`'s report for a mod (it only reads). It runs until you press Ctrl+C.
See mpm/studio.py. Exit codes: 0 stopped, 2 port in use.
"""
import webbrowser

from .. import studio

NAME = "studio"
HELP = "open mpm studio in your browser: what's going on while we make a mod (read-only)"
RECORDED = False    # it runs for hours and only reads; the journal is for the work itself
PORT = studio.PORT


def add_arguments(p):
    p.add_argument("--port", type=int, default=PORT, help=f"the port on this PC (default {PORT})")
    p.add_argument("--no-browser", action="store_true", help="don't open the browser (only print the address)")


def serve(server):
    server.serve_forever()


def run(args, cfg) -> int:
    try:
        server = studio.make_server(studio.Studio(cfg), args.port)
    except OSError as e:
        print(f"Refused: port {args.port} is in use (is mpm studio already open? Then use that page, "
              f"or give another --port). ({e})")
        return 2
    url = f"http://{studio.HOST}:{server.server_address[1]}/"
    print(f"mpm studio: {url}")
    print("Only this PC can open it, and it only reads. Ctrl+C stops it.")
    if not cfg.journal:
        print("(The journal is off, so there are no runs to show: see docs/commands.md, 'journal'.)")
    if not cfg.mods_repo:
        print("(No mods repo set, so no mods and plugin names only for Papyrus: set \"mods_repo\" in mpm.local.json.)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        serve(server)
    except KeyboardInterrupt:
        print("mpm studio stopped.")
    finally:
        server.server_close()
    return 0
