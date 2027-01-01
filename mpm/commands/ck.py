"""mpm ck <script.py | -> | --words | --start PLUGIN [--owner NAME] [--as-is] | --stop [--owner NAME] [--discard]

Drives the open Creation Kit with a short Python script, instead of clicking through pictures of the screen:

    py mpm.py ck --start "Moth Priest - The Last Dusk.esp" --owner "G1 song"
    py mpm.py ck - <<'END'
    quest("MPM_MQ_Quest"); tab("Quest Stages"); show(stages()); cancel()
    END
    py mpm.py ck --stop --owner "G1 song"

--start opens it through the open MO2 (Mod Dev) under the lock and loads one of our plugins as the active file.
It opens the plugin in MO2, so it refuses when the repo's is newer (deploy first), or both changed; --as-is opens it all the same.
--stop closes it and releases the lock, and refuses while work isn't saved (--discard throws it away).
--words lists what a script can use (mpm/ck.py). When a word fails, the script stops there: it says which line
and which windows are open, and takes a picture of the screen. A script that takes longer than --timeout (an hour), or
where one word takes longer than --word-timeout (15 minutes), hangs: it is ended with its line, its last word and the open windows, and
the Creation Kit stays open. A script moves the mouse: nobody should use the PC.
Needs AgentCreationKit on the PC ("agent_creation_kit" in mpm.local.json). Exit codes: 0 done, 1 failed, 2 refused.
"""
import inspect
import os
import sys
import threading
import time
import traceback

from .. import build, ck, game, lock, mo2live, mo2sync, watchdog

NAME = "ck"
TIMEOUT = 3600          # seconds for a script: the longest that did its work took 2628 (22 Dec 2026)
WORD_SECONDS = 900      # and for one word of it: opening a cell or saving may take a few minutes
START_SECONDS, STOP_SECONDS = 1800, 300
HELP = "drive the open Creation Kit with a short script; open it on one of our plugins, and close it"


def add_arguments(p):
    p.add_argument("script", nargs="?", help="a Python file, or - to read it from a pipe")
    p.add_argument("--words", action="store_true", help="list the words a script can use")
    p.add_argument("--start", metavar="PLUGIN", help="open the Creation Kit through MO2 with this plugin of ours as the active file")
    p.add_argument("--as-is", action="store_true", help="with --start: open MO2's plugin also when the repo has a newer one")
    p.add_argument("--stop", action="store_true", help="close it and release the lock")
    p.add_argument("--discard", action="store_true", help="with --stop: also when work isn't saved (it is lost)")
    p.add_argument("--timeout", type=float, default=TIMEOUT, metavar="SECONDS",
                   help=f"end a script that takes longer (default {TIMEOUT}; 0: never)")
    p.add_argument("--word-timeout", type=float, default=WORD_SECONDS, metavar="SECONDS",
                   help=f"or where one word takes longer (default {WORD_SECONDS}; 0: no limit for a word)")
    p.add_argument("--owner", help="whose lock it is (default: this session's own name)")


def words() -> str:
    lines = []
    for name, word in inspect.getmembers(ck.Ck, inspect.isfunction):
        if name.startswith("_") or name in ck.NOT_WORDS:
            continue
        takes = str(inspect.signature(word)).replace("(self, ", "(").replace("(self)", "()").split(" ->")[0]
        about = " ".join((inspect.getdoc(word) or "").split())
        lines.append(f"  {name}{takes}" + (f"   {about}" if about else ""))
    return "\n".join(lines)


def _looks(kit, name: str, thread: int, owner: str) -> list:
    """What to say about a script that hangs, one line each (mpm/watchdog.py asks): from the surest to the one that may
    hang itself, because it reads the CK's windows."""
    def line():
        frame, found = sys._current_frames().get(thread), 0
        while frame:
            if frame.f_code.co_filename == name:
                found = frame.f_lineno
            frame = frame.f_back
        return f"in line {found}" if found else ""
    return [line, lambda: f"the last word: {kit.last_word}" if kit.last_word else "",
            lambda: f"The Creation Kit stays open and the lock stays yours. Look at it, then run a new script, or "
                    f"py mpm.py ck --stop --owner \"{owner}\"",
            lambda: "open windows: " + ", ".join(kit.windows()) + ("  (work isn't saved)" if kit.unsaved() else ""),
            lambda: "message box: " + "; ".join(kit.boxes()) if kit.boxes() else ""]


def _run_script(args, cfg) -> int:
    if args.script == "-":
        text, name = sys.stdin.read(), "<script>"
    elif args.script and os.path.isfile(args.script):
        name = args.script
        with open(name, encoding="utf-8") as f:
            text = f.read()
    else:
        raise ck.Refused(f"there's no file {args.script}" if args.script else "name a script, or - (--words: what it can use)")
    try:
        code = compile(text, name, "exec")
    except SyntaxError as e:
        raise ck.Refused(f"the script has a mistake in line {e.lineno}: {e.msg}")
    ledger = lock.Ledger(lock.folder(cfg))
    holder = ledger.status()["holder"]
    if not holder or holder.get("runs") != "ck":
        raise ck.Refused("nobody has the lock for the Creation Kit: open it with --start, which takes it")
    if args.owner:
        ck.check_owner(ledger, holder, args.owner, args.script)
    kit = ck.attach(cfg, out=os.path.join(build.builds_dir(cfg), "ck", time.strftime("%Y%m%d-%H%M%S")))
    if kit is None:
        raise ck.Refused("the Creation Kit isn't open: --start PLUGIN opens it")
    try:
        with watchdog.time_limit(args.timeout, "the script", quiet=args.word_timeout,
                                 looks=_looks(kit, name, threading.get_ident(), holder["owner"])) as watch:
            kit._beat = watch.beat
            exec(code, {"__name__": "__main__", **kit.words()})
    except mo2sync.Refused:
        raise
    except Exception as e:
        lines = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == name]
        print(f"Stopped in line {lines[-1] if lines else '?'}: {type(e).__name__}: {e}")
        gone = kit.gone()
        if gone:
            print("  " + ck.GONE.format(what=gone, owner=f" --owner \"{holder['owner']}\""))
            return 1
        print(f"  open windows: {', '.join(kit.windows())}" + ("  (work isn't saved)" if kit.unsaved() else ""))
        for box in kit.boxes():
            print(f"  message box: {box}")
        try:
            kit.picture("stopped")
        except (mo2sync.Refused, ck.Failed, OSError):
            pass
        return 1
    finally:
        if kit._made:
            print("pictures: " + ", ".join(kit._made))
    return 0


def run(args, cfg) -> int:
    limit = START_SECONDS if args.start else STOP_SECONDS if args.stop else 0       # a script has its own limit
    with watchdog.time_limit(limit, f"{'opening' if args.start else 'closing'} the Creation Kit",
                             looks=[lambda: "py mpm.py ck --stop closes it and releases the lock"]):
        return _run(args, cfg)


def _run(args, cfg) -> int:
    if args.words:
        print(words())
        return 0
    owner = args.owner or game.default_owner().replace("mpm game", "mpm ck")
    try:
        if args.start:
            ck.start(cfg, args.start, owner, as_is=args.as_is)
        elif args.stop:
            ck.stop(cfg, owner, discard=args.discard)
        else:
            return _run_script(args, cfg)
        return 0
    except (mo2sync.Refused, game.Refused) as e:
        print(f"Refused: {e}")
        return 2
    except (ck.Failed, mo2live.Failed, mo2live.NotRunning, lock.Busy, lock.LedgerError) as e:
        print(f"Failed: {e}")
        return 1
