"""The journal: every mpm run, written down on the PC.

Each run adds one line to journal.jsonl (one JSON object per line):
    id        e.g. "20261205-101502-release"; also the name of its output file
    started   when it started, e.g. "2026-12-05 10:15:02"
    seconds   how long it took
    command   e.g. "release"
    args      what it was given, e.g. {"mod": "duskwing-moth", "check": true}
    exit      its exit code (0 fine, 1 problems found, 2 refused, 3 the game was busy), "crash" or "stopped" (Ctrl+C)
    summary   the last line it printed, or the error it crashed with
    output    "runs/<id>.txt": everything it printed
So both of us (and a Claude session that wasn't there) can see what ran and what came of it,
without the chat. `mpm journal` reads it; `mpm studio` shows it.

While a run is going, its output is written to runs/<id>.txt as it's printed, and a mark
runs/<id>.running says it's going (gone when it ends). So `mpm studio` can show a long run
(xEdit, voice) live. The mark holds the process id of the run: a run that was killed leaves its
mark behind, and isn't shown as running once that process has gone.

The journal is on where the kit is set up on a PC (it has mpm.local.json): in a "journal"
folder next to mpm.py, or where "journal" in mpm.local.json says (MPM_JOURNAL wins; "" turns
it off). It's never in the repo. A journal that can't be written never stops a command.
"""
import io
import json
import os
import re
import sys
import time
from contextlib import redirect_stdout

from . import lock

INDEX = "journal.jsonl"
RUNS = "runs"
RUNNING = ".running"
SUMMARY_LENGTH = 300
STALE_HOURS = 12        # a mark without a process id (from an older kit) counts as killed after this
MARK_WAITS = (0.05, 0.1, 0.2, 0.4, 0.8)     # seconds between tries, when a reader holds the mark


class Tee(io.TextIOBase):
    """Stands in for the screen while a command runs: prints as before, keeps a copy,
    and writes it to the run's output file as it goes."""

    def __init__(self, screen, file=None):
        self.screen = screen
        self.file = file
        self.copy = io.StringIO()

    def write(self, text):
        self.screen.write(text)
        self.copy.write(text)
        if self.file:
            self.file.write(text)
            self.file.flush()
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


def last_line(text: str) -> str:
    """The last line with something on it (the line a run ends with)."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def crashed(entry: dict) -> bool:
    """Did this run end on an error instead of an answer? cli._guarded catches most of those: then the
    exit code is 1 and the last line says so. ("Broken pipe" is only `mpm ... | head`.)"""
    summary = str(entry.get("summary") or "")
    return entry.get("exit") == "crash" or summary.startswith("the details (send them with a bug report)") or (
        re.match(r"mpm \S+ stopped( on an error the kit doesn't expect)?: ", summary) is not None and not summary.endswith("Broken pipe"))


def moment(text):
    """The time in a text such as an entry's "started" ("2026-12-05 10:15:02"), or None if there is none."""
    for form in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return time.mktime(time.strptime(text, form))
        except (TypeError, ValueError, OverflowError):
            continue
    return None


def clock(at, now: float) -> str:
    """'14:02', or '13 Dec 14:02' when that was another day; '?' when at is None."""
    if at is None:
        return "?"
    then = time.localtime(at)
    if then[:3] == time.localtime(now)[:3]:
        return time.strftime("%H:%M", then)
    return f"{then.tm_mday} " + time.strftime("%b %H:%M", then)


def _new_id(folder: str, started: float, command: str) -> str:
    base = time.strftime("%Y%m%d-%H%M%S", time.localtime(started)) + "-" + command
    run_id, n = base, 1
    while os.path.exists(os.path.join(folder, RUNS, run_id + ".txt")):
        n += 1
        run_id = f"{base}-{n}"
    return run_id


def _short(value: str) -> str:
    """A path by its last name ("H:/Repos/moth-priest-mods/lamp-book" -> "lamp-book"); other text as it is."""
    if "/" in value or "\\" in value:
        # both kinds of slash, also on Linux (GitHub's tests), where basename only knows "/"
        return value.rstrip("/\\").replace("\\", "/").split("/")[-1] or value
    return value


def what_ran(entry: dict) -> str:
    """e.g. "release duskwing-moth --check": the command, its text values (a folder by its name)
    and its switches that were on. The full values stay in the entry's "args"."""
    command = entry.get("command")
    words = [command if isinstance(command, str) else "?"]
    args = entry.get("args")
    for key, value in args.items() if isinstance(args, dict) else ():
        if value is True:
            words.append("--" + key.replace("_", "-"))
        elif isinstance(value, str):
            words.append(_short(value))
        elif isinstance(value, list):
            words += map(str, value)
    return " ".join(words)


def _start(folder, command, args, started):
    """Opens the run's output file and leaves the 'running' mark. Returns (entry so far, open file)."""
    os.makedirs(os.path.join(folder, RUNS), exist_ok=True)
    run_id = _new_id(folder, started, command)
    out = open(os.path.join(folder, RUNS, run_id + ".txt"), "w", encoding="utf-8")
    entry = {
        "id": run_id,
        "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started)),
        "command": command,
        "args": {k: _plain(v) for k, v in vars(args).items() if k != "command"},
    }
    pid = os.getpid()
    try:
        with open(os.path.join(folder, RUNS, run_id + RUNNING), "w", encoding="utf-8") as f:
            json.dump(dict(entry, started_at=started, pid=pid, pid_started=lock.process_started(pid)), f)
    except OSError:
        out.close()
        raise
    return entry, out


def _finish(folder, entry, started, exit_value, summary):
    """Writes the run's line in journal.jsonl and takes the 'running' mark away."""
    entry = dict(entry, seconds=round(time.time() - started, 1), exit=exit_value, summary=summary,
                 output=f"{RUNS}/{entry['id']}.txt")
    order = ("id", "started", "seconds", "command", "args", "exit", "summary", "output")
    with open(os.path.join(folder, INDEX), "a", encoding="utf-8") as f:
        f.write(json.dumps({k: entry[k] for k in order}, ensure_ascii=False) + "\n")
    _take_away(os.path.join(folder, RUNS, entry["id"] + RUNNING))


def _take_away(mark):
    """Removes a 'running' mark. Windows refuses while the Moth window or the studio reads it: then
    it's tried again after each wait."""
    for wait in MARK_WAITS:
        try:
            return os.remove(mark)
        except PermissionError:
            time.sleep(wait)
    os.remove(mark)


def _warn(folder, error):
    print(f"(The journal couldn't be written, in {folder}: {error})", file=sys.stderr)


_going_on = []      # what writes the line of the run going on now (none, or one)


def close_now(exit_value, summary: str) -> None:
    """Writes the line of the run going on now, because the program is about to end at once (mpm/watchdog.py)."""
    if _going_on:
        _going_on[-1](exit_value, summary)


def recorded(folder: str, command: str, args, run):
    """Calls run() (the command), and writes it in the journal in `folder` ("" = no journal)."""
    if not folder:
        return run()
    started = time.time()
    try:
        entry, out = _start(folder, command, args, started)
    except OSError as e:
        _warn(folder, e)
        return run()
    tee = Tee(sys.stdout, out)
    exit_value, summary, closed = "crash", "", []

    def close(exit_value, summary):
        if closed:      # once: the watchdog may have come first
            return
        closed.append(True)
        out.close()
        try:
            _finish(folder, entry, started, exit_value, summary[:SUMMARY_LENGTH])
        except OSError as e:
            _warn(folder, e)
    _going_on.append(close)
    try:
        with redirect_stdout(tee):
            exit_value = run()
        summary = last_line(tee.copy.getvalue())[:SUMMARY_LENGTH]
        return exit_value
    except KeyboardInterrupt:
        exit_value, summary = "stopped", "stopped with Ctrl+C"
        raise
    except Exception as e:
        summary = f"{type(e).__name__}: {e}"[:SUMMARY_LENGTH]
        raise
    finally:
        _going_on.remove(close)
        close(exit_value, summary)


def _sound(entry) -> bool:
    """Is this an entry (or a mark) as the kit writes them? One odd line must not stop all news."""
    plain = ("id", "started", "seconds", "exit", "summary")
    return (isinstance(entry, dict) and isinstance(entry.get("command"), str)
            and not any(isinstance(entry.get(key), (list, dict)) for key in plain))


def read(folder: str, limit=None) -> list:
    """The journal's entries, newest first. Damaged lines (a power cut leaves them) are skipped."""
    path = os.path.join(folder, INDEX)
    if not os.path.isfile(path):
        return []
    found = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if _sound(entry):
                found.append(entry)
    found.reverse()
    return found[:limit] if limit else found


def running(folder: str, now=None, alive=None) -> list:
    """The runs going right now (their 'running' marks), newest first. Left out: marks whose process
    has gone (alive(pid, started) says so), and marks without a process id older than STALE_HOURS.
    Those runs were killed and never took their mark away."""
    alive = alive or lock.process_alive
    now = time.time() if now is None else now
    runs = os.path.join(folder, RUNS)
    found = []
    if os.path.isdir(runs):
        for name in os.listdir(runs):
            if not name.endswith(RUNNING):
                continue
            try:
                with open(os.path.join(runs, name), encoding="utf-8") as f:
                    mark = json.load(f)
            except (OSError, ValueError):
                continue
            if not _sound(mark) or not mark.get("id") or not isinstance(mark.get("started_at"), (int, float)):
                continue
            if isinstance(mark.get("pid"), int):
                going = alive(mark["pid"], mark.get("pid_started"))
            else:
                going = now - mark["started_at"] < STALE_HOURS * 3600
            if going:
                found.append(mark)
    return sorted(found, key=lambda m: m["started_at"], reverse=True)
