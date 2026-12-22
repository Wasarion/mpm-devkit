"""A time limit for work that can hang for good, like driving a program that waits for an answer nobody gives.

    with watchdog.time_limit(3600, "the script", looks=[lambda: f"open windows: {titles()}"], quiet=900) as watch:
        ...                 # the work; watch.beat() after each piece of it, when quiet is given

When the time is up it prints what took too long, then what each look says (where the work was, what is on the
screen), writes the run in the journal and ends the program with exit code 1. It ends the program, not only the
work: a call into Windows that waits for another program can't be stopped from outside. For the same reason each
look gets a few seconds and no more: reading the windows of a program that hangs can hang too.
"""
import contextlib
import os
import sys
import threading
import time

from . import journal

LOOK_SECONDS = 5.0


class Watch:
    """The work's side of it: beat() says that something happened."""

    def __init__(self):
        self.last = time.monotonic()

    def beat(self) -> None:
        self.last = time.monotonic()


def _end(why: str) -> None:
    """Ends the program at once. What was printed is kept, and the journal gets its line."""
    try:
        journal.close_now(1, why)
        sys.stdout.flush()
    finally:
        os._exit(1)


def _ask(look) -> str:
    """What a look says, or "" when it fails or doesn't answer in time."""
    said = []

    def ask():
        try:
            said.append(str(look()))
        except Exception:       # the program it looks at may be gone: the end mustn't wait for that
            pass
    asking = threading.Thread(target=ask, daemon=True)
    asking.start()
    asking.join(LOOK_SECONDS)
    return said[0] if said else ""


@contextlib.contextmanager
def time_limit(limit: float, what: str, looks=(), quiet: float = 0, say=print):
    """Ends the program when the work inside takes longer than `limit` seconds, or (with quiet) when beat() wasn't
    called for that long. limit 0: no limit at all. looks: functions that each return a line to print then, or ""."""
    watch, over = Watch(), threading.Event()
    if not limit:
        yield watch
        return
    end = time.monotonic() + limit

    def wait():
        while True:
            until = min(end, watch.last + quiet) if quiet else end
            left = until - time.monotonic()
            if left <= 0:
                break
            if over.wait(left):
                return
        why = f"{what} took longer than {limit:g} s" if until == end else f"nothing happened for {quiet:g} s in {what}"
        for line in [f"Stopped: {why}, so it was ended."] + ["  " + said for said in map(_ask, looks) if said]:
            try:
                say(line)
            except Exception:           # a letter the pipe can't take: never a reason to let the program hang on
                with contextlib.suppress(Exception):
                    say(line.encode("ascii", "replace").decode())
        if not over.is_set():           # it may have come through while we looked
            _end(why)
    watching = threading.Thread(target=wait, daemon=True)
    watching.start()
    try:
        yield watch
    finally:
        over.set()
