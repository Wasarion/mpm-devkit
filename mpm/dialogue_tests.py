"""In-game tests made from a quest's dialogue text (mpm/dialogue.py), for mpm test (mpm/ingame.py).

One test per line of dialogue whose speaker has a place in the game (mod.json's "dialogue"):

1. the quest is reset and started, at a stage where the line's conditions are false: the player
   talks to the speaker, and the topic must not be offered (skipped when no stage makes them false);
2. the quest is reset and started again, at a stage (and with the globals) that make them true:
   the topic must be offered, the player picks it, says goodbye, and the quest must be at the
   line's "then:" stage.

A greeting's line is tested the same way with a "greet" step (mpm/ingame.py): at the stage where it is
false the speaker must not say its first response, at the stage where it is true they must.

The stages tried are the ones the text uses, and 0 (a quest that has just started): the dialogue
builder makes exactly those, so the console's setstage finds them. A line that needs "stage done 30"
gets the quest at 30 or later, with 30 set on the way ("stage not done 30": never set). Where it must
be false, the quest is only set straight to one stage, so only that one is done.

A line after a "once" line gets no test (a note says so): resetting the quest makes a "once" line
sayable again (seen in the game, 6 Dec), so the earlier line would always be said first.

A whisper's or dream's lines (mpm/whispers.py) get no test yet (a note says so): the quest's script
says them, nothing is picked.

When a topic has several lines, the game says the first whose conditions are true; a test for a
later line then fails if an earlier line is also true at the stage chosen. That's worth knowing.

A quest's stage table (mpm/stages.py) gets tests too (stage_tests): one per stage with an objective,
and one per stage that ends the quest. Each resets and starts the quest, then sets the stages with
objectives before it, one by one, the way a player gets there (a stage's fragment only marks done
the objectives that are shown), then the stage itself. Then it asks the game:
- an objective stage: its objective is shown and not done yet, and every earlier one is done;
- a "complete" stage: every objective is done and the quest is completed;
- a "fail" stage: every objective is failed.
These need the quest built from the table (mpm dialogue build) and its fragment script compiled
and in the game.
"""
from __future__ import annotations

from .dialogue import FORM_KEY

CHECK = {"=": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b,
         "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}


def _true(conditions, value) -> bool:
    return all(CHECK[c.op](value, c.value) for c in conditions)


def _stages(d) -> list:
    """The stages the text uses (as the builder makes them), and 0."""
    used = {c.value for t in d.topics for line in t.lines for c in line.conditions if c.kind.startswith("stage")}
    used |= {line.then_stage for t in d.topics for line in t.lines if line.then_stage is not None}
    return sorted(used | {0})


def _global_value(conditions):
    """A value that makes every condition on one global true, or None."""
    for c in conditions:
        for v in (c.value, c.value - 1, c.value + 1):
            if _true(conditions, v):
                return v
    return None


def _console(command: str) -> dict:
    # "capture" makes DevBench wait until the command has run: queued without it, a startquest
    # could run before the resetquest had finished, and the quest stayed stopped (seen on 5 Dec).
    return {"tool": "console", "args": {"command": command, "capture": True}}


def _quest(quest: str, function: str, want, *args) -> dict:
    call = {"action": "call", "script": "Quest", "function": function, "self": {"form": quest}}
    if args:
        call["args"] = list(args)
    return {"tool": "papyrus", "args": call, "expect": {"returned": want}}


def _true_at(conditions, stage: int, done: set) -> bool:
    """Whether a line's stage conditions are true with the quest at `stage` and the stages `done` done."""
    for c in conditions:
        if c.kind == "stage" and not CHECK[c.op](stage, c.value):
            return False
        if c.kind == "stage done" and c.value not in done:
            return False
        if c.kind == "stage not done" and c.value in done:
            return False
    return True


def _start(quest: str, stage: int, before=()) -> list:
    """The quest reset, started, with the stages `before` set on the way, and at `stage`; checked
    before anyone talks."""
    steps = [_console(f"resetquest {quest}"), _console(f"startquest {quest}")]
    steps += [_console(f"setstage {quest} {n}") for n in before]
    if stage:
        steps.append(_console(f"setstage {quest} {stage}"))
    return steps + [_quest(quest, "IsRunning", True), _quest(quest, "GetStage", stage)]


GREETING_END_MS = 6000     # a greeting with a "then:" stage: let it end before the goodbye
FRAGMENT_WAIT_MS = 500      # after a setstage: the stage's fragment runs on Papyrus' own time


def _set_stage(quest: str, stage: int) -> list:
    return [_console(f"setstage {quest} {stage}"), {"tool": "wait", "args": {"ms": FRAGMENT_WAIT_MS}}]


def stage_tests(quests: list) -> list:
    """The tests made from stage tables (mpm/stages.py), in mod.json's form."""
    tests = []
    for q in quests:
        objectives = [s.index for s in q.objectives()]
        for stage in q.stages:
            if not (stage.objective or stage.ends):
                continue
            before = [n for n in objectives if n < stage.index]
            if stage.ends:
                what = "the quest completes" if stage.ends == "complete" else "the quest fails"
            else:
                what = f"objective {stage.index} shows"
            steps = [_console(f"resetquest {q.quest}"), _console(f"startquest {q.quest}")]
            for n in before:
                steps += _set_stage(q.quest, n)
            steps += _set_stage(q.quest, stage.index)
            steps.append(_quest(q.quest, "GetStage", stage.index))
            if stage.ends == "complete":
                steps += [_quest(q.quest, "IsObjectiveCompleted", True, n) for n in before]
                steps.append(_quest(q.quest, "IsCompleted", True))
            elif stage.ends == "fail":
                steps += [_quest(q.quest, "IsObjectiveFailed", True, n) for n in before]
            else:
                steps += [_quest(q.quest, "IsObjectiveDisplayed", True, stage.index),
                          _quest(q.quest, "IsObjectiveCompleted", False, stage.index)]
                steps += [_quest(q.quest, "IsObjectiveCompleted", True, n) for n in before]
            tests.append({"name": f"stage {q.quest} {stage.index}: {what} ({q.file}:{stage.line})", "steps": steps})
    return tests


def make(dialogues: list, speakers: dict) -> tuple[list, list]:
    """(tests in mod.json's form, notes on the lines that got none)."""
    tests, notes = [], []
    for d in dialogues:
        stages = _stages(d)
        for t in d.topics:
            for i, line in enumerate(t.lines):
                where = f"{d.file}:{line.line}"
                if any("once" in earlier.flags for earlier in t.lines[:i]):
                    notes.append(f"{where}: no test: a line before it is said once, and resetting the quest for "
                                 "the test makes it sayable again; write this test by hand (pick the topic twice)")
                    continue
                if t.outside:
                    notes.append(f"{where}: no test: a {t.outside} can't be tested yet (the quest's script says "
                                 f"it at stage {t.stage}, nothing is picked)")
                    continue
                ref = speakers.get(line.speaker)
                if not ref:
                    notes.append(f"{where}: no test: {line.speaker} has no place in the game in mod.json "
                                 f"(\"dialogue\": {{\"speakers\": {{\"{line.speaker}\": \"<form key or editor ID>\"}}}})")
                    continue
                need = sorted({c.value for c in line.conditions if c.kind == "stage done"})
                globals_ = {}
                for c in line.conditions:
                    if c.kind == "global":
                        globals_.setdefault(c.what, []).append(c)
                values = {g: _global_value(cs) for g, cs in globals_.items()}
                # in: a stage at or after every stage that must be done, which are set on the way
                stage_in = next((s for s in stages if all(n <= s for n in need)
                                 and _true_at(line.conditions, s, set(need) | {s})), None)
                if stage_in is None or None in values.values():
                    notes.append(f"{where}: no test: no stage or global value the text uses makes its conditions true")
                    continue
                # out: a stage set straight after the start, where they are false
                staged = any(c.kind.startswith("stage") for c in line.conditions)
                stage_out = next((s for s in stages if not _true_at(line.conditions, s, {s})), None) if staged else None

                kind = "greeting" if t.greeting else "dialogue"
                test = {"name": f"{kind} {t.editor_id}: {line.speaker} ({where})"}
                if FORM_KEY.match(ref):
                    object_id, plugin = ref.split(":", 1)
                    test["forms"] = {"speaker": [plugin, f"0x{object_id.upper()}"]}
                    who = "{speaker}"
                else:
                    who = ref
                before = [n for n in need if n != stage_in]
                if t.greeting:
                    says = line.responses[0].text
                    out = [{"greet": who, "says": says, "said": False}, {"bye": True}]
                    said = [{"greet": who, "says": says}]
                    if line.then_stage is not None:     # a goodbye cuts the greeting short, and its stage isn't set
                        said.append({"tool": "wait", "args": {"ms": GREETING_END_MS}})
                    said.append({"bye": True})
                else:
                    out = [{"talk": who}, {"topic": t.prompt, "offered": False}, {"bye": True}]
                    said = [{"talk": who}, {"topic": t.prompt, "offered": True}, {"pick": t.prompt}, {"bye": True}]
                steps = []
                if stage_out is not None:
                    steps += _start(d.quest, stage_out) + out
                steps += _start(d.quest, stage_in, before)
                steps += [_console(f"set {g} to {v}") for g, v in values.items()]
                steps += said
                if line.then_stage is not None:
                    steps.append(_quest(d.quest, "GetStage", line.then_stage))
                test["steps"] = steps
                tests.append(test)
    return tests, notes
