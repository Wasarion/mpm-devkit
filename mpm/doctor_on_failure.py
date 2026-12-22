"""The quest doctor, asked by `mpm test` at the moment a test fails.

What explains a failed test is in the game right then: the stage the quest is at, who fills each alias,
whether a scene waits on someone who sits. A moment later it is gone: the kit closes the menus the test left
open, and the next test loads its save. So at the failure, before any of that, `mpm test` asks the quest
doctor (mpm/quest_doctor.py) about the quest the test is about, prints what it found wrong under the test,
and keeps the whole report with the test's results:

    Test 'the dusk scene'
      1. MPM_MQ_Quest stage 35 isn't done after 120 s (the quest is at stage 32)...
      FAILED: MPM_MQ_Quest stage 35 isn't done after 120 s (the quest is at stage 32)
      Quest doctor, MPM_MQ_Quest: what's wrong, most likely first
        1. scene MPM_MQ_DuskScene is running, phase 1 waits on Luna's line (action 1: ...); Luna is sitting...
        The whole report: ...\\builds\\main-quest\\tests\\20261214-213000\\the dusk scene\\quest doctor MPM_MQ_Quest.txt

Which quest (choose): each quest of the mod that the test names: its editor ID as a word anywhere in the
test's steps or "forms" (a "stage" step, a "snapshot" step's "quests", a Papyrus call on it, "setstage
MPM_MQ_Quest 30" in a console command), a scene of the quest named the same way (a "scene" step), or a form
in "forms" that is the quest's own record. A test that names none gets the mod's only quest with stages (or,
when several have them, the only one with objectives too), as `mpm quest-doctor <mod>` picks it; when that can't be decided, one line says so and the game isn't asked.
The quests are read from the mod's Spriggit text (<mod>/source/spriggit/<plugin>/), at the run's first
failed test. A mod without Spriggit text, or with no quest in it, has nothing to ask about: nothing is said.

What is shown: the report's "What's wrong" lines, the first MOST_FINDINGS of them and how many more there
are, and the full path of the whole report: "quest doctor <quest>.txt" in the test's results folder, next
to its screenshots and snapshots (the console's raw sqv lines go next to it, as "sqv <quest>.txt"). The
same lines, the report's name and the findings go into the run's results.json (testrun.Record.doctor),
where the studio's Tests panel shows them under the failed test.

It never gets in the way of the tests:
- it only reads. Its calls go through a DevBench client of its own that refuses, before the game hears of
  it, any call the safety gate (mpm/gate.py) classes as acting. So none of them waits at the gate either,
  also with a conversation or a book open, and the game stays as the test left it;
- it has a time limit: SECONDS for all the quests of one failed test, and CALL_SECONDS for one question
  (the report took about 3 s by hand, for at most some 200 short questions);
- whatever goes wrong in it becomes one line, "The quest doctor couldn't run: ...". It never changes a
  test's result or the run's exit code, and the failure itself is printed first, as before;
- it isn't asked when the game has stopped answering (ingame.Gone), for a test that was not run, or with
  `mpm test --no-doctor`. `mpm test-save` doesn't use it: a recipe's steps are a few console commands.
"""
import os
import re
import time
from dataclasses import dataclass, field

from . import gate, ingame, quest_doctor

SECONDS = 15.0              # all the doctor may take at one failed test, for all its quests together
CALL_SECONDS = 5.0          # how long one of its questions may wait for the game's answer
LEAST_CALL_SECONDS = 1.0    # ... and never less than this, so a slow answer isn't taken for a dead game
MOST_FINDINGS = 5           # the findings printed under the test; the rest are counted, and in the report
WORD = re.compile(r"\w+")
COULDNT = "The quest doctor couldn't run: "


class Stop(Exception):
    """The doctor stops asking: its time is up, the game has gone, or a call wasn't reading."""


@dataclass
class Said:
    """What the doctor says under a failed test, about one quest (or one line about none)."""
    quest: str = ""
    report: str = ""            # the path of the whole report; "" when none was written
    findings: list = field(default_factory=list)    # what's wrong, most likely first
    lines: list = field(default_factory=list)       # what is printed under the test


# --- which quest ---------------------------------------------------------------------------------------------
def quests_of(folder: str) -> dict:
    """editor ID -> Quest (quest_doctor.read_quests), for every quest in the mod's Spriggit text: each
    plugin folder in <mod>/source/spriggit/. {} for a mod without Spriggit text, or with no quest in it."""
    base = os.path.join(folder, "source", "spriggit")
    scripts = [os.path.join(folder, "mod", "Source", "Scripts"), os.path.join(folder, "mod", "Scripts", "Source")]
    found = {}
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        if os.path.isdir(os.path.join(base, name)):
            found.update(quest_doctor.read_quests(os.path.join(base, name), scripts))
    return found


def _strings(value):
    """Every piece of text in a test's steps or forms, the names of its settings too (a "snapshot" step
    names its quests that way: "quests": {"MPM_MQ_Quest": [10, 20]})."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, inner in value.items():
            yield from _strings(key)
            yield from _strings(inner)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from _strings(inner)


def _form_key(form) -> str:
    """A form of a test's "forms" ([plugin, object ID]) as Spriggit writes a record's key, in lower case:
    ["Moth Priest - Main Quest.esp", "0xD65"] -> "000d65:moth priest - main quest.esp". "" when it isn't one."""
    if not isinstance(form, (list, tuple)) or len(form) != 2 or not all(isinstance(part, str) for part in form):
        return ""
    plugin, object_id = form
    try:
        return f"{int(object_id, 16) & 0xFFFFFF:06X}:{plugin}".lower()
    except ValueError:
        return ""


def named(test: dict, quests: dict) -> list:
    """The quests the test names (see the top of this file), in the order of their editor IDs."""
    forms = test.get("forms") if isinstance(test.get("forms"), dict) else {}
    words = {word.lower() for text in _strings([test.get("steps", []), forms]) for word in WORD.findall(text)}
    keys = {_form_key(form) for form in forms.values()}
    return [q for edid, q in sorted(quests.items())
            if edid.lower() in words or q.key.lower() in keys or any(scene.edid.lower() in words for scene in q.scenes)]


def choose(test: dict, quests: dict) -> tuple:
    """(the quests to ask about, why not). The quests the test names; else the mod's only quest with
    stages, as `mpm quest-doctor <mod>` picks it. When that can't be decided: ([], why, in a few words)."""
    found = named(test, quests)
    if found:
        return found, ""
    try:
        return [quest_doctor.choose(quests)[0]], ""
    except LookupError:
        return [], "the test names no quest, and the mod has several to choose from (" + ", ".join(sorted(quests)) + ")"


# --- asking the game -----------------------------------------------------------------------------------------
class _Reads:
    """What the doctor asks the game through: a DevBench client of its own, at the test's address and with
    the test's safety gate. Only calls that read get through, and only until the time is up.
    A client of its own, so that nothing that happens to it (a question that got no answer in its short
    time) is taken by the test run for the game having stopped."""

    def __init__(self, db, seconds: float):
        self.seconds = seconds
        self.until = time.monotonic() + seconds
        self.db = ingame.DevBench(db.url, timeout=CALL_SECONDS, gate=db.gate, again=0)
        self.db.answered = True     # the game answered this run's test: no answer now means it has stopped

    def _ask(self, ask):
        left = self.until - time.monotonic()
        if left <= 0:
            raise Stop(f"it took longer than {self.seconds:g} s")
        self.db.timeout = max(LEAST_CALL_SECONDS, min(CALL_SECONDS, left))
        try:
            return ask()
        except ingame.Gone as e:    # not a "couldn't read this one": nothing more can be read
            raise Stop(str(e)) from None

    def health(self) -> dict:
        return self._ask(self.db.health)

    def tool(self, name: str, options: dict) -> dict:
        if gate.acts(name, options):
            raise Stop(f"it wanted to send {gate._short(name, options)}, which isn't only reading, so that wasn't sent")
        return self._ask(lambda: self.db.tool(name, options))


def _why(error: Exception) -> str:
    return str(error) if isinstance(error, Stop) else f"{type(error).__name__}: {error}"


def _report_name(quest: str) -> str:
    """"quest doctor MPM_MQ_Quest.txt": the file the whole report about a quest is kept in."""
    return "quest doctor " + re.sub(r"[^A-Za-z0-9 _.-]", "_", quest) + ".txt"


class Doctor:
    """`mpm test` makes one for a run, Doctor(the mod's folder, its name), and run_test (mpm/ingame.py)
    calls it at each failed test: doctor(db, test, out_dir, record, failure)."""

    def __init__(self, folder: str, mod: str = ""):
        self.folder = folder
        self.mod = mod or os.path.basename(os.path.normpath(folder))
        self._quests = None         # the mod's quests, read at the run's first failed test

    def __call__(self, db, test: dict, out_dir: str, record, failure: str = "") -> None:
        """Asks about the failed test's quest(s), prints what was found under the test, and gives it to
        record (a testrun.Record). db: the test's DevBench; out_dir: the test's results folder;
        failure: why the test failed (for the report's first lines). Never raises."""
        try:
            said = self._ask(db, test, out_dir, failure)
        except Exception as e:      # whatever goes wrong in here must not change the test's result
            said = [Said(lines=[COULDNT + _why(e)])]
        for one in said:
            for line in one.lines:
                print("  " + line)
        try:
            for one in said:
                record.doctor(one.quest, one.report, one.findings, one.lines)
        except Exception as e:
            print(f"  {COULDNT}what it found wasn't kept in the results ({_why(e)})")

    def _ask(self, db, test: dict, out_dir: str, failure: str) -> list:
        if self._quests is None:
            self._quests = quests_of(self.folder)
        if not self._quests:
            return []               # no Spriggit text, or no quest in it: nothing to ask about
        quests, why_not = choose(test, self._quests)
        if not quests:
            return [Said(lines=[f"Quest doctor skipped: {why_not}. By hand: py mpm.py quest-doctor {self.mod} --quest EDID"])]
        reads = _Reads(db, SECONDS)
        said = []
        for q in quests:
            which = f" (at {q.edid})" if len(quests) > 1 else ""
            try:
                said.append(self._one(reads, q, test, out_dir, failure))
            except Stop as e:       # out of time, or the game has gone: the same for the quests after it
                said.append(Said(lines=[COULDNT + _why(e) + which]))
                break
            except Exception as e:
                said.append(Said(lines=[COULDNT + _why(e) + which]))
        return said

    def _one(self, reads: _Reads, q, test: dict, out_dir: str, failure: str) -> Said:
        """Asks about one quest, writes the whole report, and returns what to say under the test."""
        text, findings, why_not = quest_doctor.as_text(q, reads, out_dir)
        head = f"Quest doctor, {q.edid}: "
        if findings is None:        # the game couldn't be read (no save is loaded): the report has nothing about it
            return Said(q.edid, lines=[head + "the game wasn't read. " + why_not])
        path = os.path.abspath(os.path.join(out_dir, _report_name(q.edid)))
        os.makedirs(out_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"mpm test: '{test.get('name', '')}' failed, and the quest doctor was asked at once, "
                    f"with the game as the test left it. The test failed with:\n  {failure}\n\n{text}")
        wrong = [f.text for f in sorted(findings, key=lambda f: f.rank) if f.rank in quest_doctor.WRONG]
        if wrong:
            lines = [head + "what's wrong, most likely first"]
            lines += [f"  {number}. {found}" for number, found in enumerate(wrong[:MOST_FINDINGS], 1)]
            if len(wrong) > MOST_FINDINGS:
                lines.append(f"  (and {len(wrong) - MOST_FINDINGS} more in the report)")
        else:
            look = len(findings)    # what is only worth a look: in the report, under its own heading
            lines = [head + "nothing found wrong" + (f" ({look} thing(s) worth a look, in the report)" if look else "")]
        lines.append(f"  The whole report: {path}")
        return Said(q.edid, path, wrong, lines)
