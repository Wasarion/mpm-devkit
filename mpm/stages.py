"""A quest's stages written as text: its stages, journal entries and objectives. Read and check them.

One Markdown file per quest, in the mod's dialogue/ folder next to the dialogue: stages.md, or
<anything>.stages.md for more quests (e.g. main-quest/dialogue/stages.md). It reads like a table:

    # Quest: MPM_MQ_Quest
    Name: The Last Dusk
    Priority: 60

    | Stage | What happens | Journal | Objective | Ends |
    |---|---|---|---|---|
    | 0 | Not started | | | |
    | 10 | The player reads the book | I have read a strange book. | Learn more about the Dusk Wing | |
    | 200 | The end | I helped Luna. | | complete |

- "# Quest: <editor ID>" names the quest (once, at the top); "Name:" is the quest's name in the
  journal (needed when a stage has a journal entry or an objective; without it the quest keeps the
  name the Creation Kit gave it). "Priority: 60" (optional, 0-255) sets the quest's priority: when
  several quests have a line for the same moment, a greeting above all, the game takes the one from
  the quest with the highest priority (at 0 a vanilla greeting won, seen 6 Dec). Without it the
  quest keeps its own (a new quest gets 0).
- One row per stage, in any order. "What happens" is a note for the reader; the game never shows it.
- "Journal": the stage's journal entry (empty: none).
- "Objective": the objective shown when the quest reaches this stage. It gets the stage's number as
  its own (objective 10 for stage 10), and the objectives shown before it are marked done then.
- "Ends" (optional column): "complete" or "fail" ends the quest there: its journal entry is the
  last one, and every objective is marked done (or failed).
- Any text before the table is a note for the reader. An HTML comment line (<!-- ... -->) is skipped.

The builder (mpm/dialogue_build.py, through Spriggit) makes the stages, the journal entries, the
objectives, and the quest's script fragment that shows the objectives (QF_<quest>_<ID>, the way the
Creation Kit names it). Its source needs compiling like our other scripts (mpm compile).
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from .dialogue import EDITOR_ID, MAX_STAGE, Problem, _text_problem

ENDS = ("complete", "fail")
HEADER = ("stage", "what happens", "journal", "objective", "ends")


@dataclass
class Stage:
    index: int
    line: int
    note: str = ""
    journal: str = ""
    objective: str = ""
    ends: str = ""        # "", "complete" or "fail"


@dataclass
class Stages:
    file: str
    quest: str = ""
    name: str = ""
    priority: int | None = None     # None: the quest keeps the priority it has
    stages: list = field(default_factory=list)

    def objectives(self) -> list:
        return [s for s in self.stages if s.objective]


def is_stages_file(name: str) -> bool:
    low = name.lower()
    return low == "stages.md" or low.endswith(".stages.md")


def parse(text: str, file: str = "") -> tuple[Stages, list]:
    """The stages in one file, and the problems found in it."""
    s = Stages(file)
    problems: list[Problem] = []
    columns = 0

    def error(n, msg):
        problems.append(Problem("error", file, n, msg))

    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or (line.startswith("<!--") and line.endswith("-->")):
            continue
        if line.startswith("# "):
            m = re.fullmatch(r"#\s+Quest:\s*(\S+)", line)
            if not m:
                error(n, "the first heading must be '# Quest: <editor ID>'")
            elif s.quest:
                error(n, "one quest per file: '# Quest:' is here twice")
            elif not EDITOR_ID.match(m.group(1)):
                error(n, f"'{m.group(1)}' isn't an editor ID (letters, digits and _ only)")
            else:
                s.quest = m.group(1)
            continue
        if not columns and re.match(r"name\s*:", line, re.I):
            s.name = line.split(":", 1)[1].strip()
            why = _text_problem(s.name)
            if why:
                error(n, f"the quest's name {why}")
            continue
        if not columns and re.match(r"priority\s*:", line, re.I):
            value = line.split(":", 1)[1].strip()
            if re.fullmatch(r"\d+", value) and int(value) <= 255:
                s.priority = int(value)
            else:
                error(n, f"'Priority: {value}': the quest's priority is a number from 0 to 255")
            continue
        if not line.startswith("|"):
            if columns:
                error(n, f"'{line[:40]}' isn't a row of the stage table (rows start with '|')")
            continue    # notes before the table
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and cells[0].lower() == "stage":
            if tuple(c.lower() for c in cells) not in (HEADER[:4], HEADER):
                error(n, "the table's columns are: Stage | What happens | Journal | Objective (| Ends)")
            columns = len(cells)
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue    # the --- row
        if not columns:
            error(n, "a stage row comes before the table's header (| Stage | What happens | Journal | Objective |)")
            continue
        if len(cells) != columns:
            error(n, f"a stage row has {columns} cells here, this one has {len(cells)}")
            continue
        number, note, journal, objective = cells[:4]
        ends = cells[4].lower() if columns == 5 else ""
        if not re.fullmatch(r"\d+", number):
            error(n, f"'{number}' isn't a stage number")
            continue
        index = int(number)
        if index > MAX_STAGE:
            error(n, f"stage {index} is past the last one a quest can have ({MAX_STAGE})")
            continue
        if any(x.index == index for x in s.stages):
            error(n, f"stage {index} is in the table twice")
            continue
        if ends and ends not in ENDS:
            error(n, f"'{cells[4]}' isn't how a quest ends: say complete or fail (or leave it empty)")
            continue
        for what, value in (("journal entry", journal), ("objective", objective)):
            why = _text_problem(value)
            if why:
                error(n, f"the {what} {why}")
        s.stages.append(Stage(index, n, note, journal, objective, ends))

    if not s.quest:
        error(1, "the file has no '# Quest: <editor ID>' heading")
    if not s.stages and not any(p.level == "error" for p in problems):
        error(1, "the file has no stage table")
    if not s.name and any(x.journal or x.objective for x in s.stages):
        error(1, "the quest needs a 'Name: ...' line: the journal shows it with the entries and objectives")
    s.stages.sort(key=lambda x: x.index)
    return s, problems


def check_folder(folder: str) -> tuple[list, list]:
    """Every stages file in the folder (stages.md first), and the problems in and across them."""
    found, problems = [], []
    seen: dict[str, str] = {}
    names = sorted((n for n in os.listdir(folder) if is_stages_file(n)), key=lambda n: (n.lower() != "stages.md", n))
    for name in names:
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            s, more = parse(f.read(), name)
        problems += more
        if s.quest and s.quest in seen:
            problems.append(Problem("error", name, 1, f"the stages of {s.quest} are written twice (also in {seen[s.quest]})"))
            continue
        seen[s.quest] = name
        found.append(s)
    found.sort(key=lambda s: (s.file.lower() == "stages.md", s.file))
    return found, problems


def cross_check(dialogues: list, quests: list) -> list:
    """A dialogue line that uses a stage its quest's stage table doesn't have (quests without one are fine),
    and a note for a greeting whose quest has no priority above 0: in the game a vanilla greeting won then
    (6 Dec, Jonna at priority 0; ours at 60)."""
    tables = {q.quest: {s.index for s in q.stages} for q in quests}
    priority = {q.quest: q.priority for q in quests}
    problems = []
    for d in dialogues:
        greeting = next((t for t in d.topics if t.greeting), None)
        if greeting and not priority.get(d.quest):
            problems.append(Problem("info", d.file, greeting.line, f"{greeting.editor_id}: give {d.quest} a "
                                    "priority ('Priority: 60' in its stages.md), or other quests' greetings win"))
        have = tables.get(d.quest)
        if have is None:
            continue
        for t in d.topics:
            for line in t.lines:
                used = [c.value for c in line.conditions if c.kind != "global"]
                if line.then_stage is not None:
                    used.append(line.then_stage)
                for n in sorted(set(used) - have):
                    at = line.then_line if n == line.then_stage and line.then_line else line.line
                    problems.append(Problem("error", d.file, at, f"stage {n} isn't in {d.quest}'s stage table"))
    return problems


def fragment_script(s: Stages, quest_id: int):
    """(name, Papyrus source, [(stage, fragment name)]) for the stages that show objectives or end
    the quest, in the Creation Kit's own layout (it reads these back); None when no stage has any."""
    name = f"QF_{s.quest}_{quest_id:08X}"
    shown = []
    parts, fragments = [], []
    for stage in s.stages:
        code = []
        if stage.ends:
            code.append("CompleteAllObjectives()" if stage.ends == "complete" else "FailAllObjectives()")
        elif stage.objective:
            for earlier in shown:
                code += [f"If IsObjectiveDisplayed({earlier})", f"  SetObjectiveCompleted({earlier})", "EndIf"]
            code.append(f"SetObjectiveDisplayed({stage.index})")
        if stage.objective:
            shown.append(stage.index)
        if not code:
            continue
        fragment = f"Fragment_{len(fragments)}"
        fragments.append((stage.index, fragment))
        parts.append(f";BEGIN FRAGMENT {fragment}\nFunction {fragment}()\n;BEGIN CODE\n" + "\n".join(code)
                     + "\n;END CODE\nEndFunction\n;END FRAGMENT\n\n")
    if not fragments:
        return None
    source = (";BEGIN FRAGMENT CODE - Do not edit anything between this and the end comment\n"
              f";NEXT FRAGMENT INDEX {len(fragments)}\n"
              f"Scriptname {name} Extends Quest Hidden\n\n" + "".join(parts) +
              ";END FRAGMENT CODE - Do not edit anything between this and the beginning comment\n")
    return name, source, fragments
