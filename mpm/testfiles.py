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
- When the run starts, each is copied into a journal folder (<builds>/test-files/<when>-<pid>/,
  with journal.json saying what it holds). A file that isn't there yet is noted as missing.
- When the run ends, even after a failed test or Ctrl+C, each is put back. Only the test's own
  changes are undone: lines another session changed in the same file meanwhile are kept. When both
  changed the same lines (a clash), the file is left as it is now and the clash is reported, with
  the original kept in the journal folder.
- Save files are never test files (.ess, .skse, or anything in a folder called Saves or save):
  putting one back would undo a save. They are refused.
- A file that can't be put back (in use, say) is reported loudly and its journal stays:
  `py mpm.py test --restore` tries again. So does a run that was killed before it could put
  its files back. A run that is still going is left alone.

How "only the test's changes" works (a three-way merge, line by line, as git merges):
- "before": the file when the test started; "test": the file as the test left it (a step that
  changes a file itself calls wrote() just after, which records this; for a file the game changes
  during the run it is the file when the run ends); "now": the file when it is put back.
- What changed from "test" to "before" is undone; what changed from "test" to "now" (another
  session's edits since) is kept; both on the same lines is a clash.
- So for a file the game changes during the run, an edit another session makes while the run is
  going can't be told from the test's own and is undone with it. Edits after that are kept.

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
import sys
import tempfile
import time

from . import mo2sync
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
    game = cfg.game_dir or ""
    return {"profile": os.path.join(m.instance_dir, "profiles", mo2sync.PROFILE) if m else "",
            "game": game, "data": os.path.join(game, "Data") if game else "",
            "overwrite": m.overwrite if m else ""}


def _resolve(entry, where: dict, said: str) -> str:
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
    path = os.path.normpath(os.path.join(where[parsed[0][1]], *rest.split("/")))
    _refuse_save(path, f"{said}: ")
    return path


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
    return [_resolve(e, where, f"{RECIPE}: \"test_files\"") for e in files]


def files_for(folder: str, where: dict) -> list:
    """The kit's own test files and the mod's."""
    return [_resolve(e, where, "the kit's test files") for e in KIT_FILES] + from_recipe(folder, where)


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


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        from . import win32
        return win32.alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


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
    return (None, clashes) if clashes else (out, [])


def _lines_said(clashes: list) -> str:
    return ", ".join(f"line {a}" if a == b else f"lines {a}-{b}" for a, b in clashes)


# --- the report -----------------------------------------------------------------------------------------
class Report:
    def __init__(self, owner: str = ""):
        self.owner = owner
        self.restored, self.unchanged, self.merged = [], [], []
        self.clashes, self.failed, self.kept_at = [], [], []

    @property
    def ok(self) -> bool:
        return not self.clashes and not self.failed

    def lines(self) -> list:
        out = []
        done = self.restored + self.merged
        if done:
            out.append(f"Put back {len(done)} file(s) the tests changed"
                       + (f" (keeping other edits in {len(self.merged)})." if self.merged else "."))
        for path, why in self.clashes:
            out.append(f"WARNING: {path}: the test and someone else both changed {why}: kept as it is now, "
                       "not put back. Check it by hand.")
        for path, why in self.failed:
            out.append(f"WARNING: {path} was NOT put back ({why}). Try again with: {RETRY}")
        for folder in self.kept_at:
            out.append(f"  The originals are kept in {folder}")
        return out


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
        os.makedirs(journals, exist_ok=True)
        folder = tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}-", dir=journals)
        files = []
        for n, p in enumerate(wanted):
            files.append({"path": p, "before": _copy_in(folder, f"{n}.before", _read(p)),
                          "sealed": False, "test": None, "state": "open"})
        _save(folder, {"owner": owner, "pid": os.getpid(), "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "state": "open", "files": files})
        return cls(folder, owner)

    @property
    def paths(self) -> list:
        return [e["path"] for e in _load(self.folder)["files"]] if self.folder else []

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


def _restore_one(folder: str, n: int, entry: dict, report: Report, data: dict) -> None:
    path = entry["path"]
    now = _read(path)
    if not entry["sealed"]:         # the game changed it during the run: the test's version is how it is now
        entry.update(sealed=True, test=_copy_in(folder, f"{n}.test", now))
        _save(folder, data)
    before, test = _kept(folder, entry["before"]), _kept(folder, entry["test"])
    if now == before or test == before:         # back already, or the test didn't change it
        entry["state"] = "done"
        report.unchanged.append(path)
        return
    if now == test:
        _put(path, before)
        entry["state"] = "done"
        report.restored.append(path)
        return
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


def restore(folder: str) -> Report:
    """Put back one journal's files that aren't back yet."""
    try:
        data = _load(folder)
    except (OSError, ValueError) as e:
        report = Report()
        report.failed.append((folder, f"its journal can't be read: {e}"))
        return report
    report = Report(data.get("owner", ""))
    for n, entry in enumerate(data["files"]):
        if entry["state"] not in ("open", "retry"):
            continue
        try:
            _restore_one(folder, n, entry, report, data)
        except OSError as e:
            entry["state"] = "retry"
            report.failed.append((entry["path"], str(e)))
    data["state"] = "retry" if report.failed else "clash" if report.clashes else "done"
    try:
        _save(folder, data)
    except OSError as e:
        report.failed.append((folder, f"its journal couldn't be saved: {e}"))
    if report.ok:
        shutil.rmtree(folder, ignore_errors=True)
    else:
        report.kept_at.append(folder)
    return report


def restore_pending(journals: str, alive=None, skipped: list = None) -> list:
    """Put back the files of every run that didn't (a failed restore, a killed run). A run still going is
    left alone (and listed in skipped)."""
    alive = alive or _alive
    reports = []
    for folder in pending(journals):
        data = _load(folder)
        if data.get("state") == "open" and alive(int(data.get("pid") or 0)):
            if skipped is not None:
                skipped.append((folder, data.get("owner", "")))
            continue
        reports.append(restore(folder))
    return reports


@contextlib.contextmanager
def guarded(journals: str, paths: list, owner: str):
    """Back the files up, run what's inside, put them back (also after a failure or Ctrl+C), say how it went."""
    guard = Guard.start(journals, paths, owner)
    if guard.folder:
        print(f"Backed up {len(guard.paths)} file(s) the tests may change; they're put back when the run ends.")
    try:
        yield guard
    finally:
        guard.report = guard.finish()
        for line in guard.report.lines():
            print(line)
