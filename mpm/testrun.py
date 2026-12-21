"""A test run's results, kept as results.json for `mpm studio` and the corner window.

`mpm test` already keeps its screenshots in builds\\<mod>\\tests\\<when>\\. Next to them it now
writes results.json, and writes it again after every step, so the studio and the corner window
can show a run while it's going, not only when it's done:
    mod, run       e.g. "lamp-book", "20261205-213000" (the run's folder name)
    started        "2026-12-05 21:30:00"; finished: when it ended ("" while it runs)
    state          "running", "done", or "stopped" (it ended early: Ctrl+C, a crash)
    passed, failed how many tests
    papyrus_errors our Papyrus log errors during the run, each a list of lines
    tests          one per test, in order:
        name, state ("waiting", "running", "passed", "failed", "stopped")
        steps_planned  how many steps it has
        steps          the steps done so far: {"text": what it did, "state": "running"/"ok"/"failed"}
        failure        why it failed ("" if it didn't)
        screenshots    its pictures, as paths inside the run's folder ("opens/the page.png")
        doctor         only on a failed test the quest doctor was asked about (mpm/doctor_on_failure.py),
                       one per quest: {"quest": its editor ID, "report": the whole report, a path inside
                       the run's folder ("opens/quest doctor MPM_MQ_Quest.txt"), "findings": what's wrong,
                       most likely first, "lines": what `mpm test` printed under the test}. For a line
                       with no report ("The quest doctor couldn't run: ..."), quest and report are ""
It only writes inside the run's folder, and only reads results.json files elsewhere.
"""
import json
import os
import sys
import time

RESULTS = "results.json"
TESTS = "tests"
RETRY_WAITS = (0.05, 0.1, 0.2, 0.4, 0.8)    # seconds between tries, when a reader holds results.json
LAST_WAITS = RETRY_WAITS + (1, 2, 4)         # the run's last write has no next one to catch up, so it tries longer


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Record:
    """Writes one run's results.json as the run goes."""

    def __init__(self, folder: str, mod: str, names: list):
        self.folder = folder
        self.path = os.path.join(folder, RESULTS)
        self.run = os.path.basename(os.path.normpath(folder))
        self.data = {"mod": mod, "run": self.run, "started": _now(), "finished": "", "state": "running",
                     "passed": 0, "failed": 0, "papyrus_errors": [],
                     "tests": [{"name": n, "state": "waiting", "steps_planned": 0, "steps": [], "failure": "",
                                "screenshots": []} for n in names]}
        self.test = None
        self._save()

    def _save(self, waits=RETRY_WAITS):
        os.makedirs(self.folder, exist_ok=True)
        part = self.path + ".part"
        with open(part, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        # Swapped in whole, so the studio never reads a half-written file. On Windows the swap is
        # refused ("access denied") while the studio or the corner window has results.json open:
        # wait a little and try again, once more after each wait. The file is only for showing the
        # run, so if it stays locked the run goes on, says so, and the next write brings it up to date.
        for wait in waits + (None,):
            try:
                os.replace(part, self.path)
                return
            except PermissionError:
                if wait is not None:
                    time.sleep(wait)
        print(f"  (results.json is held by another program; the studio shows this run a step late: {self.path})",
              file=sys.stderr)

    def start_test(self, name: str, steps: int):
        self.test = next(t for t in self.data["tests"] if t["name"] == name and t["state"] == "waiting")
        self.test.update(state="running", steps_planned=steps)
        self._save()

    def step(self, text: str):
        self.test["steps"].append({"text": text, "state": "running"})
        self._save()

    def ok(self, text: str = None):
        last = self.test["steps"][-1]
        last["state"] = "ok"
        if text:
            last["text"] = text
        self._save()

    def shot(self, path: str):
        self.test["screenshots"].append(os.path.relpath(path, self.folder).replace("\\", "/"))
        self._save()

    def fail(self, why: str):
        steps = self.test["steps"]
        if steps and steps[-1]["state"] == "running":
            steps[-1]["state"] = "failed"
        self.test.update(state="failed", failure=why)
        self._save()

    def doctor(self, quest: str, report: str, findings: list, lines: list):
        """What the quest doctor said at this test's failure. report: the path of its whole report
        ("" when it wrote none); lines: what was printed under the test."""
        inside = os.path.relpath(report, self.folder).replace("\\", "/") if report else ""
        self.test.setdefault("doctor", []).append({"quest": quest, "report": inside, "findings": list(findings),
                                                   "lines": list(lines)})
        self._save()

    def passed(self):
        self.test["state"] = "passed"
        self._save()

    def finish(self, passed: int, failed: int, papyrus_errors: list):
        self.data.update(state="done", finished=_now(), passed=passed, failed=failed,
                         papyrus_errors=[list(e) for e in papyrus_errors])
        self._save(LAST_WAITS)

    def stop(self):
        """The run ended before finish(): what was going is marked stopped."""
        for t in self.data["tests"]:
            if t["state"] == "running":
                t["state"] = "stopped"
        self.data.update(state="stopped", finished=_now())
        self._save(LAST_WAITS)


def _read(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def latest(builds: str) -> list:
    """The newest run of each mod that has one (by its folder's name, which is when it ran), newest first."""
    found = []
    mods = sorted(os.listdir(builds)) if os.path.isdir(builds) else []
    for mod in mods:
        runs = os.path.join(builds, mod, TESTS)
        if not os.path.isdir(runs):
            continue
        for run in sorted(os.listdir(runs), reverse=True):
            data = _read(os.path.join(runs, run, RESULTS))
            if data is not None:
                found.append(dict(data, mod=mod, run=run))
                break
    return sorted(found, key=lambda d: d["run"], reverse=True)


def picture(builds: str, mod: str, run: str, name: str):
    """The path of a screenshot the run lists, or None (never any other file)."""
    if not mod or not run or mod in (".", "..") or run in (".", "..") or "/" in mod + run or "\\" in mod + run:
        return None
    folder = os.path.join(builds, mod, TESTS, run)
    data = _read(os.path.join(folder, RESULTS))
    if data is None:
        return None
    listed = {s for t in data.get("tests", []) for s in t.get("screenshots", [])}
    if name not in listed:
        return None
    path = os.path.normpath(os.path.join(folder, name))
    if not path.startswith(os.path.normpath(folder) + os.sep) or not os.path.isfile(path):
        return None
    return path


def progress(data: dict) -> str:
    """e.g. "Test 2/3 'opens' · step 1/4: talk to {jonna}" while a run goes; "" otherwise."""
    if not data or data.get("state") != "running":
        return ""
    tests = data.get("tests", [])
    for number, t in enumerate(tests, 1):
        if t.get("state") == "running":
            line = f"Test {number}/{len(tests)} '{t.get('name')}'"
            steps = t.get("steps", [])
            if steps:
                line += f" · step {len(steps)}/{t.get('steps_planned') or len(steps)}: {steps[-1].get('text', '')}"
            return line
    return ""
