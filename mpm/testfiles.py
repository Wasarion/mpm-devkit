"""The files a test changes: backed up when the test starts, put back when it ends.

`mpm test` and `mpm test-save` run in the game while other things go on on the PC (another Claude
session may be editing the same INI file). A test may change files outside the repo: an INI setting,
a file in the Mod Dev profile, a mod's own settings file the game writes. So a test lists them, and
the kit guards them:

- A mod lists them in its mod.json, next to its tests, starting with a place on this PC:

      {"test_files": ["{profile}/Skyrim.ini", "{data}/SKSE/Plugins/MothPriest.ini"], "tests": [...]}

  {profile} is MO2's Mod Dev profile folder, {game} the game folder, {data} its Data folder,
  {overwrite} MO2's overwrite folder. Nothing else: no personal paths in the mods repo.
  The kit's own steps list theirs in KIT_FILES below (none today: see there).
- {data} is the Data folder as the game sees it, and with MO2 that is not the real Data folder: MO2
  puts it together from its overwrite folder, the profile's mods and the real Data folder. So a
  {data} file is guarded where it really is: the copy that wins (overwrite, then the mods that are on
  from the highest priority down, then the real Data folder: xedit.Profile.find), and also its place
  in the overwrite folder, because a file the game makes anew lands there. A file that is nowhere
  yet is guarded in overwrite alone. {game}/Data/... is the same folder; the rest of {game} is real.
  The run prints the paths it backed up, so you see which copy it took.
- When the run starts, each is copied into a journal folder (<builds>/test-files/<when>-<pid>/,
  with journal.json saying what it holds). A file that isn't there yet is noted as missing. A file
  that can't be read then is refused: nothing is backed up and no test runs.
- When the run ends, even after a failed test or Ctrl+C, each is put back, in one of two ways (below).
  A file that is the same as when the run started is left alone, not written again.
- Save files are never test files (.ess, .skse, or anything in a folder called Saves or save):
  putting one back would undo a save. They are refused.
- A file that can't be put back (in use, say) is reported loudly and its journal stays:
  `py mpm.py test --restore` tries again. By then the journal holds the file as it was when the run
  ended, so the second go is a merge (way 2 below): edits made after the run ended are kept.
  A run that is still going is left alone (known by its process number and when that process
  started, so a new program with the same number doesn't count).

The two ways a file is put back. Which one applies depends on one thing: did the step that changed
the file tell the guard, with Guard.wrote(path), right after it wrote?

1. Nobody called wrote() (today that is every file: no step of the kit writes files itself, the
   game does, see KIT_FILES). The kit then can't know which changes were the test's. The whole file
   is put back as it was when the run started. An edit another session made to it during the run is
   undone with it: that can't be told apart. But nothing is lost: what the file held just before it
   was put back is kept in the journal folder (as <n>.replaced), the journal folder stays, and the
   output names the copy. Take your edit from there.
2. A step called wrote(). Then "the test's version" is known, and only the test's own changes are
   undone, with a three-way merge, line by line, as git merges:
   - "before": the file when the run started; "test": the file as wrote() found it; "now": the
     file when it is put back.
   - What changed from "test" to "before" is undone; what changed from "test" to "now" (another
     session's edits since) is kept; both on the same lines is a clash: the file is left as it is
     now and the clash is reported, with the original kept in the journal folder.

A run that was killed leaves its journal, and the next run with the same files is refused until
`py mpm.py test --restore`. That may be days later, and the file may hold edits made since. So for
a file of way 1, --restore changes nothing at first: it shows what putting the file back would
replace, and does it only with --force (keeping the copy, as above). A file that is still as the
run found it just closes the journal; a file of way 2 is merged as above, which loses nothing.

The idea (backing up a test's listed files and restoring them three-way, keeping other sessions'
edits, refusing saves) is from WingedGuardian's skyrim-ai-assistant-toolkit v4.5.0 (MIT License,
https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit): the --test-file/--game-file backup
and restore in tools/shared_claims.py and tools/skyrim-launch.py. Written again here in our own
code; nothing of it is copied.
"""
import contextlib
import difflib
import json
import os
import shutil
import string
import tempfile
import time

from . import lock, mo2sync, xedit
from .build import RECIPE

JOURNAL = "journal.json"
FOLDER = "test-files"           # inside the builds folder
PLACES = ("profile", "game", "data", "overwrite")
SAVE_ENDINGS = (".ess", ".skse")
SAVE_FOLDERS = ("saves", "save")
RETRY = "py mpm.py test --restore"

# The files the kit's own test steps change, with the same places as mod.json. None today (checked
# 14 Dec): the game's background running (PR #83) is set live through DevBench, not in Skyrim.ini;
# screenshots are new files the game makes, copied into the run's results; test-save's save is a new
# slot (and saves are never test files). A kit step that comes to change a file lists it here and
# calls Guard.wrote(path) right after it writes.
KIT_FILES = ()


class Refused(mo2sync.Refused):
    pass


def is_save(path: str) -> bool:
    """A save or SKSE co-save, or anything in a Saves folder."""
    parts = os.path.normpath(path).replace("\\", "/").split("/")
    return (os.path.splitext(path)[1].lower() in SAVE_ENDINGS
            or any(p.lower() in SAVE_FOLDERS for p in parts[:-1]))


def _refuse_save(path: str, where: str = "") -> None:
    if is_save(path):
        raise Refused(f"{where}{path} is a save (or in a Saves folder): saves are never test files, "
                      "putting one back would undo a save")


# --- which files ----------------------------------------------------------------------------------------
def places(cfg, m) -> dict:
    """The folder each place stands for on this PC. "mo2" is not a place a mod can name: it is how MO2 puts
    the game's Data folder together (None when MO2 or the game folder isn't known), for _in_data."""
    game = cfg.game_dir or ""
    return {"profile": os.path.join(m.instance_dir, "profiles", mo2sync.PROFILE) if m else "",
            "game": game, "data": os.path.join(game, "Data") if game else "",
            "overwrite": m.overwrite if m else "",
            "mo2": xedit.Profile(m.instance_dir, game) if m and game else None}


def _in_data(where: dict, rel: str) -> list:
    """Where a Data file really is when MO2 runs the game: the copy that wins (the game reads it, and writes
    it when it changes the file in place), and its place in the overwrite folder (a file the game makes
    anew lands there). A file that is nowhere yet: overwrite alone."""
    in_overwrite = os.path.join(where["overwrite"], rel)
    winner = where["mo2"].find(rel)         # overwrite, then the mods that are on, then the real Data folder
    if winner is None or os.path.normcase(os.path.normpath(winner)) == os.path.normcase(os.path.normpath(in_overwrite)):
        return [in_overwrite]
    return [winner, in_overwrite]


def _resolve(entry, where: dict, said: str) -> list:
    """The file(s) on this PC one "test_files" entry stands for (two for a {data} file under MO2: _in_data)."""
    if not isinstance(entry, str):
        raise Refused(f"{said}: {entry!r} isn't a path like \"{{profile}}/Skyrim.ini\"")
    try:
        parsed = list(string.Formatter().parse(entry))
    except ValueError as e:
        raise Refused(f"{said}: {entry!r}: {e}")
    fields = [f for _, f, _, _ in parsed if f is not None]
    if (not parsed or parsed[0][0] or parsed[0][1] not in PLACES or len(fields) != 1
            or not entry.startswith("{" + parsed[0][1] + "}")):
        raise Refused(f"{said}: {entry!r} must start with a place on this PC: "
                      + ", ".join("{" + p + "}" for p in PLACES) + " (no other paths: the mods repo is public)")
    rest = entry[len(parsed[0][1]) + 2:].replace("\\", "/").strip("/")
    if not rest or ".." in rest.split("/") or ":" in rest:
        raise Refused(f"{said}: {entry!r} must name a file inside {{{parsed[0][1]}}}")
    if not where.get(parsed[0][1]):
        raise Refused(f"{said}: {entry!r}: {{{parsed[0][1]}}} isn't known on this PC (is MO2 found, "
                      "and the game folder set in mpm.local.json?)")
    place, parts = parsed[0][1], rest.split("/")
    if place == "game" and parts[0].lower() == "data" and len(parts) > 1:       # {game}/Data/... is {data}/...
        place, parts = "data", parts[1:]
    if place == "data" and where.get("mo2"):
        paths = _in_data(where, os.path.join(*parts))
    else:
        paths = [os.path.join(where[place], *parts)]
    paths = [os.path.normpath(p) for p in paths]
    for path in paths:
        _refuse_save(path, f"{said}: ")
    return paths


def from_recipe(folder: str, where: dict) -> list:
    """The files a mod's mod.json says its tests change ("test_files"), as paths on this PC."""
    path = os.path.join(folder, RECIPE)
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except ValueError as e:
        raise Refused(f"{RECIPE} isn't valid JSON ({e})")
    files = data.get("test_files", []) if isinstance(data, dict) else []
    if not isinstance(files, list):
        raise Refused(f"{RECIPE}: \"test_files\" is a list, like [\"{{profile}}/Skyrim.ini\"]")
    return [path for e in files for path in _resolve(e, where, f"{RECIPE}: \"test_files\"")]


def files_for(folder: str, where: dict) -> list:
    """The kit's own test files and the mod's."""
    return [path for e in KIT_FILES for path in _resolve(e, where, "the kit's test files")] + from_recipe(folder, where)


def journals_dir(cfg) -> str:
    from .build import builds_dir
    return os.path.join(builds_dir(cfg), FOLDER)


# --- reading and writing --------------------------------------------------------------------------------
def _read(path: str):
    """The file's bytes, or None when there's no such file."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _put(path: str, data) -> None:
    """Make the file hold data (None: no file), never half-written."""
    if data is None:
        if os.path.lexists(path):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    part = path + ".mpm-restore"
    with open(part, "wb") as f:
        f.write(data)
    try:
        os.replace(part, path)
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(part)
        raise


def _load(folder: str) -> dict:
    with open(os.path.join(folder, JOURNAL), encoding="utf-8") as f:
        return json.load(f)


def _save(folder: str, data: dict) -> None:
    part = os.path.join(folder, JOURNAL + ".part")
    with open(part, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(part, os.path.join(folder, JOURNAL))


def _copy_in(folder: str, name: str, data):
    """Keep data in the journal folder as name; None (no file) keeps nothing."""
    if data is None:
        return None
    with open(os.path.join(folder, name), "wb") as f:
        f.write(data)
    return name


def _kept(folder: str, name):
    """A copy kept in the journal folder (None: there was no file). A lost copy is an error, never "no file"."""
    if name is None:
        return None
    with open(os.path.join(folder, name), "rb") as f:
        return f.read()


def _alive(pid: int, started: str) -> bool:
    """Is the run that wrote a journal still going? Its process number alone doesn't say: Windows gives the
    number of a program that ended to a new one. So the journal also holds when the process started, and
    the lock's check compares both (mpm/lock.py; anything unclear counts as still going)."""
    return lock.process_alive(pid, started)


# --- the three-way merge --------------------------------------------------------------------------------
def _hunks(origin: list, other: list, side: str) -> list:
    """What changed from origin to other, each as (start, end, i1, i2, j1, j2, side, new lines). start and
    end place it on one line: line k of origin is 2k+1, the gap before it 2k, so two changes touch the
    same lines (or add at the same place) exactly when these overlap."""
    found = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, origin, other, autojunk=False).get_opcodes():
        if tag != "equal":
            start, end = (2 * i1, 2 * i1) if i1 == i2 else (2 * i1 + 1, 2 * i2 - 1)
            found.append((start, end, i1, i2, j1, j2, side, other[j1:j2]))
    return found


def merge3(before: list, test: list, now: list):
    """Undo the test's changes (test -> before) and keep the others' (test -> now), line by line.
    Returns (lines, []) or, when both changed the same lines, (None, [(first, last) line in now, ...])."""
    hunks = sorted(_hunks(test, before, "undo") + _hunks(test, now, "now"), key=lambda h: (h[0], h[1]))
    groups = []
    for h in hunks:
        if groups and h[0] <= groups[-1][0]:
            groups[-1][0] = max(groups[-1][0], h[1])
            groups[-1][1].append(h)
        else:
            groups.append([h[1], [h]])
    out, pos, clashes = [], 0, []
    for _, hs in groups:
        same = len(hs) == 2 and hs[0][2:4] == hs[1][2:4] and hs[0][7] == hs[1][7]
        if len(hs) > 1 and not same:
            theirs = [h for h in hs if h[6] == "now"]
            first, last = min(h[4] for h in theirs) + 1, max(h[5] for h in theirs)
            clashes.append((first, max(first, last)))
            continue
        i1, i2 = hs[0][2], hs[0][3]
        out += test[pos:i1] + hs[0][7]
        pos = i2
    out += test[pos:]
    return (None, clashes) if clashes else (_end_lines(out, before + test + now), [])


def _end_lines(lines: list, like: list) -> list:
    """Every line but the last ends with a line ending. A file's last line may have none; when the merge
    puts lines after such a line, it would join them ("b=2" + "d=4" = "b=2d=4"). So it gets the line ending
    the file uses. (The lines are bytes, as the files are read.)"""
    ending = b"\r\n" if any(line.endswith(b"\r\n") for line in like) else b"\n"
    return [line if line.endswith((b"\n", b"\r")) else line + ending for line in lines[:-1]] + lines[-1:]


def _lines_said(clashes: list) -> str:
    return ", ".join(f"line {a}" if a == b else f"lines {a}-{b}" for a, b in clashes)


def _difference(now, before, most: int = 12) -> list:
    """In a few lines, what putting a file back would replace: "-" lines would go, "+" lines would come back."""
    if now is None:
        return ["(the file isn't there now: it would be made again)"]
    if before is None:
        return ["(the file wasn't there before that run: it would be removed)"]
    if b"\0" in now or b"\0" in before:
        return [f"(not a text file: {len(now)} bytes now, {len(before)} before that run)"]
    old, new = (data.decode("utf-8", errors="replace").splitlines() for data in (now, before))
    diff = list(difflib.unified_diff(old, new, lineterm="", n=0))[2:]      # without the two lines naming the files
    lines = [line for line in diff if not line.startswith("@@")]
    if not lines:
        return ["(only the line endings differ)"]
    more = len(lines) - most
    return lines[:most] + ([f"... and {more} more line(s)"] if more > 0 else [])


# --- the report -----------------------------------------------------------------------------------------
class Report:
    def __init__(self, owner: str = "", folder: str = "", started: str = ""):
        self.owner, self.folder, self.started = owner, folder, started      # whose run, its journal, when it started
        self.restored, self.unchanged, self.merged = [], [], []
        self.replaced = []      # (path, the copy of what was in it before it was put back)
        self.held = []          # (path, what putting it back would replace): a stopped run's, waits for --force
        self.clashes, self.failed, self.kept_at = [], [], []

    @property
    def ok(self) -> bool:
        return not self.clashes and not self.failed and not self.held

    def lines(self) -> list:
        out = []
        done = self.restored + self.merged
        if done:
            out.append(f"Put back {len(done)} file(s) the tests changed"
                       + (f" (keeping other edits in {len(self.merged)})." if self.merged else "."))
        for path, copy in self.replaced:
            out.append(f"  {path}: what it replaced is kept, as {copy}")
        for path in self.unchanged:
            out.append(f"Left alone, the tests didn't change it: {path}")
        for path, why in self.clashes:
            out.append(f"WARNING: {path}: the test and someone else both changed {why}: kept as it is now, "
                       "not put back. Check it by hand.")
        for path, why in self.failed:
            out.append(f"WARNING: {path} was NOT put back ({why}). Try again with: {RETRY}")
        for path, what in self.held:
            out.append(f"WARNING: {path} was NOT put back: it isn't as that run found it"
                       + (f" (it started {self.started})" if self.started else "")
                       + ", and the run was stopped before it could put it back. It may hold edits made since.")
            out.append("  Putting it back would replace this (- would go, + would come back):")
            out += ["    " + line for line in what]
        if self.held:
            out.append(f"  To put it back as it was before that run (what it replaces is kept as a copy): {RETRY} --force")
            out.append(f"  To keep it as it is now instead: delete the folder {self.folder}")
        for folder in self.kept_at:
            out.append(f"  The originals are kept in {folder}")
        return out


def exit_code(code: int, guard) -> int:
    """A command's exit code: 1 when a test file wasn't put back, whatever else ended the run (refused, the
    game busy); else code. guard: the run's Guard, or None when the run stopped before it had one."""
    report = getattr(guard, "report", None)
    return 1 if report is not None and not report.ok else code


# --- the guard ------------------------------------------------------------------------------------------
def pending(journals: str) -> list:
    """The journal folders whose files aren't all put back yet (a run going, killed, or a failed restore)."""
    found = []
    if os.path.isdir(journals):
        for name in sorted(os.listdir(journals)):
            folder = os.path.join(journals, name)
            try:
                state = _load(folder).get("state")
            except (OSError, ValueError):
                continue
            if state in ("open", "retry"):
                found.append(folder)
    return found


class Guard:
    """One run's guard on its files. start() backs them up, wrote() records the test's version, finish()
    puts them back."""

    def __init__(self, folder, owner: str):
        self.folder = folder        # None: no files listed, nothing to do
        self.owner = owner
        self.report = None          # how putting back went, once the run has ended (guarded() sets it)

    @classmethod
    def start(cls, journals: str, paths: list, owner: str, alive=None) -> "Guard":
        wanted = []
        for p in paths:
            p = os.path.abspath(p)
            _refuse_save(p)
            if os.path.isdir(p):
                raise Refused(f"{p} is a folder: a test lists files")
            if os.path.normcase(p) not in map(os.path.normcase, wanted):
                wanted.append(p)
        if not wanted:
            return cls(None, owner)
        mine = {os.path.normcase(p) for p in wanted}
        for folder in pending(journals):
            data = _load(folder)
            for entry in data["files"]:
                if entry["state"] in ("open", "retry") and os.path.normcase(entry["path"]) in mine:
                    raise Refused(f"{entry['path']} is a test file of {data['owner']} ({folder}), not put back yet: "
                                  f"that run is still going, or its files need {RETRY}")
        folder, files, made = None, [], False
        try:
            os.makedirs(journals, exist_ok=True)
            folder = tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}-", dir=journals)
            for n, p in enumerate(wanted):
                try:
                    data = _read(p)
                except OSError as e:        # in use, or no rights to read it
                    raise Refused(f"{p} can't be read ({e.strerror or e}), so it can't be backed up: "
                                  "nothing was backed up and no test was run") from None
                files.append({"path": p, "before": _copy_in(folder, f"{n}.before", data),
                              "sealed": False, "test": None, "replaced": None, "state": "open"})
            _save(folder, {"owner": owner, "pid": os.getpid(), "pid_started": lock.process_started(os.getpid()) or "",
                           "started": time.strftime("%Y-%m-%d %H:%M:%S"), "state": "open", "files": files})
            made = True
        except OSError as e:                # the journal folder itself couldn't be written
            raise Refused(f"the test files couldn't be backed up in {journals} ({e}): no test was run") from None
        finally:
            if folder and not made:         # never leave half a journal behind
                shutil.rmtree(folder, ignore_errors=True)
        return cls(folder, owner)

    @property
    def paths(self) -> list:
        return [e["path"] for e in _load(self.folder)["files"]] if self.folder else []

    def backed_up(self) -> list:
        """(path, was it there when the run started) for each file."""
        return [(e["path"], e["before"] is not None) for e in _load(self.folder)["files"]] if self.folder else []

    def wrote(self, path: str) -> None:
        """A test step changed path itself: record how the test left it."""
        data = _load(self.folder)
        for n, entry in enumerate(data["files"]):
            if os.path.normcase(entry["path"]) == os.path.normcase(os.path.abspath(path)):
                entry.update(sealed=True, test=_copy_in(self.folder, f"{n}.test", _read(entry["path"])))
                _save(self.folder, data)
                return
        raise Refused(f"{path} isn't one of this run's test files")

    def finish(self) -> Report:
        """Put the files back. Never raises: what couldn't be done is in the report."""
        return restore(self.folder) if self.folder else Report(self.owner)


def _restore_one(folder: str, n: int, entry: dict, report: Report, data: dict, hold: bool) -> None:
    path = entry["path"]
    now, before = _read(path), _kept(folder, entry["before"])
    if now == before:                   # nobody changed it, or it is back already: not written again
        entry["state"] = "done"
        report.unchanged.append(path)
        return
    if not entry["sealed"]:
        # Nobody called wrote(), so which changes were the test's can't be told (way 1 in the module's docstring).
        if hold:                        # a stopped run's file, maybe days later: only show what would go
            report.held.append((path, _difference(now, before)))
            return
        # The whole file goes back. What it holds now is kept first, and noted on disk before the file is touched.
        copy = _copy_in(folder, f"{n}.replaced", now)
        entry.update(sealed=True, test=copy, replaced=copy)
        _save(folder, data)
    test = _kept(folder, entry["test"])
    if test == before:                  # the test didn't change it: what differs now is someone else's
        entry["state"] = "done"
        report.unchanged.append(path)
        return
    if now == test:
        _put(path, before)
        entry["state"] = "done"
        report.restored.append(path)
    else:                               # way 2: undo the test's changes, keep the others'
        if None in (before, test, now):
            merged, clashes = None, None
        else:
            merged, clashes = merge3(before.splitlines(keepends=True), test.splitlines(keepends=True),
                                     now.splitlines(keepends=True))
        if merged is None:
            entry["state"] = "clash"
            report.clashes.append((path, _lines_said(clashes) if clashes else "whether the file is there"))
            return
        _put(path, b"".join(merged))
        entry["state"] = "done"
        report.merged.append(path)
    if entry.get("replaced"):
        report.replaced.append((path, os.path.join(folder, entry["replaced"])))


def restore(folder: str, hold: bool = False) -> Report:
    """Put back one journal's files that aren't back yet. hold: a file nobody called wrote() for is not put
    back, only shown (for a stopped run's journal: see restore_pending)."""
    try:
        data = _load(folder)
    except (OSError, ValueError) as e:
        report = Report(folder=folder)
        report.failed.append((folder, f"its journal can't be read: {e}"))
        return report
    report = Report(data.get("owner", ""), folder, data.get("started", ""))
    for n, entry in enumerate(data["files"]):
        if entry["state"] not in ("open", "retry"):
            continue
        try:
            _restore_one(folder, n, entry, report, data, hold)
        except OSError as e:
            entry["state"] = "retry"
            report.failed.append((entry["path"], str(e)))
    data["state"] = "retry" if report.failed or report.held else "clash" if report.clashes else "done"
    try:
        _save(folder, data)
    except OSError as e:
        report.failed.append((folder, f"its journal couldn't be saved: {e}"))
    if report.clashes or report.failed:
        report.kept_at.append(folder)
    elif not report.held and not any(e.get("replaced") for e in data["files"]):
        shutil.rmtree(folder, ignore_errors=True)       # all back and no copy to keep: nothing left to hold
    return report


def restore_pending(journals: str, alive=None, skipped: list = None, force: bool = False) -> list:
    """Put back the files of every run that didn't (a failed restore, a stopped run). A run still going is
    left alone (and listed in skipped). A file nobody called wrote() for that isn't as its run found it is
    only shown, and put back with force: the journal may be days old and the file edited since."""
    alive = alive or _alive
    reports = []
    for folder in pending(journals):
        data = _load(folder)
        if data.get("state") == "open" and alive(int(data.get("pid") or 0), data.get("pid_started") or ""):
            if skipped is not None:
                skipped.append((folder, data.get("owner", "")))
            continue
        reports.append(restore(folder, hold=not force))
    return reports


@contextlib.contextmanager
def guarded(journals: str, paths: list, owner: str):
    """Back the files up, run what's inside, put them back (also after a failure or Ctrl+C), say how it went."""
    guard = Guard.start(journals, paths, owner)
    if guard.folder:
        print(f"Backed up {len(guard.paths)} file(s) the tests may change; they're put back when the run ends.")
        for path, there in guard.backed_up():
            print(f"  {path}" + ("" if there else "  (not there yet: removed again if the run makes it)"))
    try:
        yield guard
    finally:
        guard.report = guard.finish()
        for line in guard.report.lines():
            print(line)
