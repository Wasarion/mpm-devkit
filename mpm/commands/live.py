"""mpm live <script.py | -> | --words

Runs a short Python script against the running game (through DevBench), so a whole look at the game is one
command with one answer. "-" reads the script from the keyboard or a pipe:

    py mpm.py live - <<'END'
    load("MPM_G-Docks")
    go("0x1B140"); show(where("0x1B140"), people(1500)); shot("docks")
    END

--words lists what a script can use (mpm/live.py). Every call that acts passes the safety gate, as in mpm test;
nothing can save the game. Pictures go to <builds>/live/<time>/. It runs only with MO2 on Mod Dev. It doesn't take
the PC's lock (mpm game start does), but refuses while another session holds it, and marks your own as in use
(--owner NAME, default as for mpm game).
Exit codes: 0 done, 1 the script failed, 2 refused (also: the game isn't running), 3 the game stayed busy.
"""
import inspect
import os
import sys
import time
import traceback

from .. import build, game, gate, ingame, live, mo2live, mo2sync

NAME = "live"
HELP = "run a short script against the running game: load, go, look, ask, take pictures, all in one command"


def add_arguments(p):
    p.add_argument("script", nargs="?", help="a Python file, or - to read it from a pipe")
    p.add_argument("--owner", help="your name for the PC's lock (as for py mpm.py game start)")
    p.add_argument("--words", action="store_true", help="list the words a script can use")


def words() -> str:
    lines = []
    for name, word in inspect.getmembers(live.Live, inspect.isfunction):
        if name.startswith("_") or name == "words":
            continue
        takes = str(inspect.signature(word)).replace("self, ", "").replace("(self)", "()").replace("/, ", "").split(" ->")[0]
        about = " ".join((inspect.getdoc(word) or "").split())
        lines.append(f"  {name}{takes}" + (f"   {about}" if about else ""))
    return "\n".join(lines) + "\n  PLAYER   0x14"


def run(args, cfg) -> int:
    if args.words:
        print(words())
        return 0
    look = None
    try:
        if not args.script:
            raise mo2sync.Refused("name a script, or - to read it from a pipe (--words: what it can use)")
        if args.script == "-":
            text, name = sys.stdin.read(), "<script>"
        elif os.path.isfile(args.script):
            name = args.script
            with open(name, encoding="utf-8") as f:
                text = f.read()
        else:
            raise mo2sync.Refused(f"there's no file {args.script}")
        try:
            code = compile(text, name, "exec")
        except SyntaxError as e:
            raise mo2sync.Refused(f"the script has a mistake in line {e.lineno}: {e.msg}")
        game.use_lock(cfg, args.owner or "")
        m = mo2sync.instance_mo2(cfg)
        db = ingame.DevBench(cfg.devbench, gate=gate.Gate())
        ingame.check_live_profile(mo2live.find(cfg.mo2))
        ingame.ready(db, m, needs_loaded=False)
        out = os.path.join(build.builds_dir(cfg), "live", time.strftime("%Y%m%d-%H%M%S"))
        look = live.Live(db, out, ingame.screenshot_dir(cfg, m))
        with ingame.keep_running(db):
            try:
                exec(code, {"__name__": "__main__", **look.words()})
            finally:
                look._finish()
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    except gate.Busy as e:
        print(f"Busy: {e}")
        return 3
    except Exception as e:      # the script's own mistake, or the game's answer: where in the script, and what
        lines = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == name]
        print(f"Stopped in line {lines[-1] if lines else '?'}: {type(e).__name__}: {e}")
        return 1
    finally:
        if look and look._made:
            print(f"{len(look._made)} picture(s) in {look._out}")
    return 0
