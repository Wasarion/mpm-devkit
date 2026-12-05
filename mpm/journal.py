"""The journal: every mpm run, written down on the PC.

Each run adds one line to journal.jsonl (one JSON object per line):
    id        e.g. "20261205-101502-release"; also the name of its output file
    started   when it started, e.g. "2026-12-05 10:15:02"
    seconds   how long it took
    command   e.g. "release"
    args      what it was given, e.g. {"mod": "duskwing-moth", "check": true}
    exit      its exit code (0 fine, 1 problems found, 2 refused), "crash" or "stopped" (Ctrl+C)
    summary   the last line it printed, or the error it crashed with
    output    "runs/<id>.txt": everything it printed
So both of us (and a Claude session that wasn't there) can see what ran and what came of it,
without the chat. `mpm journal` reads it; later, `mpm studio` shows it.

The journal is on where the kit is set up on a PC (it has mpm.local.json): in a "journal"
folder next to mpm.py, or where "journal" in mpm.local.json says (MPM_JOURNAL wins; "" turns
it off). It's never in the repo. A journal that can't be written never stops a command.
"""
import io
import json
import os
import sys
import time
from contextlib import redirect_stdout

INDEX = "journal.jsonl"
RUNS = "runs"
SUMMARY_LENGTH = 300


class Tee(io.TextIOBase):
    """Stands in for the screen while a command runs: prints as before, and keeps a copy."""

    def __init__(self, screen):
        self.screen = screen
        self.copy = io.StringIO()

    def write(self, text):
        self.screen.write(text)
        self.copy.write(text)
        return len(text)

    def flush(self):
        self.screen.flush()

    @property
    def encoding(self):
        return getattr(self.screen, "encoding", "utf-8")


def _plain(value):
    """Argument values as JSON can hold them."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return str(value)


def _last_line(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[-1].strip()[:SUMMARY_LENGTH] if lines else ""


def _new_id(folder: str, started: float, command: str) -> str:
    base = time.strftime("%Y%m%d-%H%M%S", time.localtime(started)) + "-" + command
    run_id, n = base, 1
    while os.path.exists(os.path.join(folder, RUNS, run_id + ".txt")):
        n += 1
        run_id = f"{base}-{n}"
    return run_id


def _write(folder, command, args, started, exit_value, summary, output):
    os.makedirs(os.path.join(folder, RUNS), exist_ok=True)
    run_id = _new_id(folder, started, command)
    with open(os.path.join(folder, RUNS, run_id + ".txt"), "w", encoding="utf-8") as f:
        f.write(output)
    entry = {
        "id": run_id,
        "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started)),
        "seconds": round(time.time() - started, 1),
        "command": command,
        "args": {k: _plain(v) for k, v in vars(args).items() if k != "command"},
        "exit": exit_value,
        "summary": summary,
        "output": f"{RUNS}/{run_id}.txt",
    }
    with open(os.path.join(folder, INDEX), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def recorded(folder: str, command: str, args, run):
    """Calls run() (the command), and writes it in the journal in `folder` ("" = no journal)."""
    if not folder:
        return run()
    tee = Tee(sys.stdout)
    started = time.time()
    exit_value, summary = "crash", ""
    try:
        with redirect_stdout(tee):
            exit_value = run()
        summary = _last_line(tee.copy.getvalue())
        return exit_value
    except KeyboardInterrupt:
        exit_value, summary = "stopped", "stopped with Ctrl+C"
        raise
    except Exception as e:
        summary = f"{type(e).__name__}: {e}"[:SUMMARY_LENGTH]
        raise
    finally:
        try:
            _write(folder, command, args, started, exit_value, summary, tee.copy.getvalue())
        except OSError as e:
            print(f"(The journal couldn't be written, in {folder}: {e})", file=sys.stderr)


def read(folder: str, limit=None) -> list:
    """The journal's entries, newest first. Lines that aren't valid JSON are skipped."""
    path = os.path.join(folder, INDEX)
    if not os.path.isfile(path):
        return []
    found = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                found.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    found.reverse()
    return found[:limit] if limit else found
