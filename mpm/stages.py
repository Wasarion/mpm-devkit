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
- "Marker" (optional column, plan step 16): where the objective's marker points on the compass and
  the map: one or more aliases of the quest, by name, comma separated ("Luna, Solvig"). Empty: no
  marker. Without the column, each objective keeps the markers the Creation Kit gave it.
- "Ends" (optional column): "complete" or "fail" ends the quest there: its journal entry is the
  last one, and every objective is marked done (or failed).
- The optional columns come after Objective, in either order.
- Any text before the table is a note for the reader. An HTML comment line (<!-- ... -->) is skipped.

The quest's start, its journal tab and its aliases (plan step 15a), all optional; what's left out
stays as the quest has it (from the Creation Kit, or nothing for a new quest):

    Type: main                        the journal's tab: main, side, misc, daedric, civil war, ...
    Start: game start, once           or "when a stage is set": the quest runs from a new game on
                                      (Start Game Enabled), or waits until a script or a dialogue
                                      line sets one of its stages. "once": it never runs twice
                                      (Run Once).

    ## Aliases

    | Alias | Fill | Flags | Packages |
    |---|---|---|---|
    | Luna | MPM_MQ_LunaRef | essential, quest object | MPM_MQ_LunaFollow |
    | Player | player | | |
    | Elder | unique MPM_MQ_Elder | optional | |

- An alias is a role in the quest that a reference fills while it runs; dialogue and scripts name
  the role, and its flags and AI packages hold only while the quest runs.
- "Fill": a placed reference (editor ID, or a master's form key like 01A6B1:Skyrim.esm), "player",
  or "unique <NPC>" (a unique actor, wherever it is).
- "Flags": the Creation Kit's words, comma separated (ALIAS_FLAGS below).
- "Packages": AI packages the alias runs (editor IDs or form keys), in order; the first one whose
  conditions fit wins. The Flags and Packages columns may be left out.
- Each alias keeps its ID between builds (dialogue conditions and scripts name an alias by its ID).
  An alias the quest has that the table doesn't name (one the CK fills by conditions, say) stays.

A book that starts the quest (plan step 15b), one line per book, before the table:

    When read: MPM_BookWhatTheLampSaw sets stage 10

- The book by editor ID (the plugin's own book, or one in another plugin of the mods repo) or form key.
  Reading it sets the stage (a stage already set isn't set again); a quest that isn't running starts.
- The builder puts the game's own script on the book (DefaultOnReadSetQuestStageNotAlias, with the
  quest and the stage as properties), as Dragonborn.esm's "Ahzidal's Descent" has it. A book from
  another plugin is copied into ours with the script added (an override), and that plugin becomes a
  master of ours.

A time of day, the player's sleep, or days passing (plan feature 17), one line each, before the table:

    When time: 20:00 to 05:00, after stage 10, sets stage 20
    When sleep: after stage 20, sets stage 22
    When days: 3 after stage 10, sets stage 27

- Each waits until the quest has done the "after" stage, and sets its stage when the quest hasn't
  reached it yet (so the courier of stage 27 never comes once the player is at stage 30).
- "When time:" sets it between those hours; the hours may run past midnight. "When sleep:" when the
  player wakes up. "When days:" that many game days after the script first saw the "after" stage
  done. The script sleeps in between: the game wakes it in game hours (RegisterForSingleUpdateGameTime,
  as vanilla quests wait), so waiting, sleeping and travel count. Only the game's own Papyrus.
- The builder writes one script for them (<quest>_Triggers) and puts it on the quest; the fragment
  of each "after" stage starts its watch.

The builder (mpm/dialogue_build.py, through Spriggit) makes the stages, the journal entries, the
objectives, and the quest's script fragment that shows the objectives (QF_<quest>_<ID>, the way the
Creation Kit names it). Its source needs compiling like our other scripts (mpm compile).
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from . import whispers
from .dialogue import EDITOR_ID, FORM_KEY, MAX_STAGE, Problem, _text_problem

ENDS = ("complete", "fail")
HEADER = ("stage", "what happens", "journal", "objective")      # then the optional columns, in either order
OPTIONAL_COLUMNS = ("marker", "ends")
ALIAS_HEADER = ("alias", "fill", "flags", "packages")

# The journal's tabs (the quest's Type), in Mutagen's names.
TYPES = {"none": "None", "main": "MainQuest", "mages guild": "MageGuild", "thieves guild": "ThievesGuild",
         "dark brotherhood": "DarkBrotherhood", "companions": "CompanionQuests", "misc": "Misc",
         "daedric": "Daedric", "side": "SideQuest", "civil war": "CivilWar", "dawnguard": "Vampire",
         "dragonborn": "Dragonborn"}
STARTS = {"game start": "game", "when a stage is set": "stage"}
# A reference alias's flags: the CK's words, in Mutagen's names (QuestAlias.Flag).
ALIAS_FLAGS = {"reserves reference": "ReservesLocationOrReference", "optional": "Optional",
               "quest object": "QuestObject", "allow reuse in quest": "AllowReuseInQuest",
               "allow dead": "AllowDead", "in loaded area": "MatchingRefInLoadedArea", "essential": "Essential",
               "allow disabled": "AllowDisabled", "stores text": "StoresText", "allow reserved": "AllowReserved",
               "protected": "Protected", "allow destroyed": "AllowDestroyed", "closest": "MatchingRefClosest",
               "uses stored text": "UsesStoredText", "initially disabled": "InitiallyDisabled",
               "allow cleared": "AllowCleared", "clear name when removed": "ClearNamesWhenRemoved"}


@dataclass
class Stage:
    index: int
    line: int
    note: str = ""
    journal: str = ""
    objective: str = ""
    ends: str = ""        # "", "complete" or "fail"
    markers: list | None = None     # alias names the objective points at; None: no Marker column, the CK's stay


@dataclass
class ReadStart:
    book: str       # editor ID or form key
    stage: int
    line: int


@dataclass
class Trigger:
    """A 'When time:', 'When sleep:' or 'When days:' line: once stage 'after' is done, it sets 'stage'."""
    kind: str       # "time", "sleep" or "days"
    after: int
    stage: int
    line: int
    start: float = 0.0      # time: the hours it runs between (20.0 and 5.0 runs past midnight)
    end: float = 0.0
    days: float = 0.0       # days: how many game days after the stage


@dataclass
class Alias:
    name: str
    line: int
    fill_kind: str          # "ref" (a placed reference), "unique" (a unique actor) or "player"
    fill: str = ""          # editor ID or form key ("" for the player)
    flags: list = field(default_factory=list)       # Mutagen's names, in the order written
    packages: list = field(default_factory=list)    # editor IDs or form keys


@dataclass
class Stages:
    file: str
    quest: str = ""
    name: str = ""
    priority: int | None = None     # None: the quest keeps the priority it has
    stages: list = field(default_factory=list)
    type: str | None = None         # the journal tab (TYPES' values); None: kept as it is
    start: str | None = None        # "game" or "stage"; None: kept as it is
    once: bool | None = None        # Run Once; None (no Start: line): kept as it is
    aliases: list | None = None     # None: no "## Aliases" section, the quest's aliases stay as they are
    read_starts: list = field(default_factory=list)    # ReadStart: books that set a stage when read
    triggers: list = field(default_factory=list)       # Trigger: a time, sleep or days that set a stage

    def objectives(self) -> list:
        return [s for s in self.stages if s.objective]


def about(s: Stages) -> str:
    """How the quest starts and its journal tab, in words ("" when the file leaves both to the CK)."""
    parts = []
    if s.start:
        parts.append(("starts with a new game" if s.start == "game" else "starts when a stage is set")
                     + (", runs once" if s.once else ""))
    if s.type:
        word = next(k for k, v in TYPES.items() if v == s.type)
        parts.append("no journal tab" if word == "none" else f"{word} quest")
    parts += [f"stage {r.stage} when {r.book} is read" for r in s.read_starts]
    parts += [f"stage {t.stage} {trigger_words(t)} after stage {t.after}" for t in s.triggers]
    return "; ".join(parts)


def _clock(hours: float) -> str:
    return f"{int(hours):02d}:{round(hours % 1 * 60):02d}"


def as_written(t: Trigger) -> str:
    """The line as stages.md has it (in its tidy form)."""
    what = {"time": f"{_clock(t.start)} to {_clock(t.end)}, ", "days": f"{t.days:g} "}.get(t.kind, "")
    return f"When {t.kind}: {what}after stage {t.after}, sets stage {t.stage}"


def trigger_words(t: Trigger) -> str:
    """What sets the stage, in words: "between 20:00 and 05:00", "when the player sleeps", "3 days"."""
    if t.kind == "time":
        return f"between {_clock(t.start)} and {_clock(t.end)}"
    if t.kind == "sleep":
        return "when the player sleeps"
    return f"{t.days:g} day" + "s" * (t.days != 1)


def fill_words(a: Alias) -> str:
    return {"player": "the player", "unique": f"unique {a.fill}"}.get(a.fill_kind, a.fill)


def flag_words(a: Alias) -> str:
    names = {v: k for k, v in ALIAS_FLAGS.items()}
    return ", ".join(names[f] for f in a.flags)


def is_stages_file(name: str) -> bool:
    low = name.lower()
    return low == "stages.md" or low.endswith(".stages.md")


def parse(text: str, file: str = "") -> tuple[Stages, list]:
    """The stages in one file, and the problems found in it."""
    s = Stages(file)
    problems: list[Problem] = []
    columns: list = []      # the stage table's column names, from its header
    header_seen = False     # a wrong header is named once, not again on every row below it
    section = "stages"      # or "aliases", after "## Aliases"
    alias_columns = 0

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
        if line.startswith("## "):
            title = line[3:].strip().lower()
            if title in ("aliases", "stages"):
                section = title
                if title == "aliases":
                    if s.aliases is not None:
                        error(n, "'## Aliases' is here twice")
                    s.aliases = []
            else:
                error(n, f"'{line}': the headings a stages file may have are '## Stages' and '## Aliases'")
            continue
        if section == "aliases":
            alias_columns = _alias_row(line, n, s, alias_columns, error)
            continue
        if not header_seen and re.match(r"type\s*:", line, re.I):
            value = " ".join(line.split(":", 1)[1].lower().split())
            value = value[:-len(" quest")] if value.endswith(" quest") else value
            if value in TYPES:
                s.type = TYPES[value]
            else:
                error(n, f"'Type: {value}': the quest's type is one of: {', '.join(TYPES)}")
            continue
        if not header_seen and re.match(r"start\s*:", line, re.I):
            parts = [" ".join(x.lower().split()) for x in line.split(":", 1)[1].split(",")]
            once = parts[1:] == ["once"]
            if parts[0] in STARTS and (once or len(parts) == 1):
                s.start, s.once = STARTS[parts[0]], once
            else:
                error(n, f"'{line}': say 'Start: game start' or 'Start: when a stage is set', "
                         "with ', once' after it if the quest never runs twice")
            continue
        if not header_seen and re.match(r"when\s+read\s*:", line, re.I):
            m = re.fullmatch(r"when\s+read\s*:\s*(.+?)\s+sets\s+stage\s+(\d+)", line, re.I)   # plugin names have spaces
            if not m or not (EDITOR_ID.match(m.group(1)) or FORM_KEY.match(m.group(1))):
                error(n, f"'{line}': say 'When read: <the book's editor ID or form key> sets stage <number>'")
            elif any(r.book.lower() == m.group(1).lower() for r in s.read_starts):
                error(n, f"the book {m.group(1)} is named twice in 'When read:' lines")
            else:
                s.read_starts.append(ReadStart(m.group(1), int(m.group(2)), n))
            continue
        if not header_seen and re.match(r"when\s[^:|]*:", line, re.I):
            _trigger(line, n, s, error)
            continue
        if not header_seen and re.match(r"name\s*:", line, re.I):
            s.name = line.split(":", 1)[1].strip()
            why = _text_problem(s.name)
            if why:
                error(n, f"the quest's name {why}")
            continue
        if not header_seen and re.match(r"priority\s*:", line, re.I):
            value = line.split(":", 1)[1].strip()
            if re.fullmatch(r"\d+", value) and int(value) <= 255:
                s.priority = int(value)
            else:
                error(n, f"'Priority: {value}': the quest's priority is a number from 0 to 255")
            continue
        if not line.startswith("|"):
            if header_seen:
                error(n, f"'{line[:40]}' isn't a row of the stage table (rows start with '|')")
            continue    # notes before the table
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and cells[0].lower() == "stage":
            columns, header_seen = _header(cells, n, error), True
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue    # the --- row
        if not columns:
            if not header_seen:
                error(n, "a stage row comes before the table's header (| Stage | What happens | Journal | Objective |)")
            continue
        if len(cells) != len(columns):
            error(n, f"a stage row has {len(columns)} cells here, this one has {len(cells)}")
            continue
        row = dict(zip(columns, cells))
        number, note, journal, objective = (row[c] for c in HEADER)
        ends = row.get("ends", "").lower()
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
            error(n, f"'{row['ends']}' isn't how a quest ends: say complete or fail (or leave it empty)")
            continue
        for what, value in (("journal entry", journal), ("objective", objective)):
            why = _text_problem(value)
            if why:
                error(n, f"the {what} {why}")
        markers = _markers(row["marker"], objective, index, n, error) if "marker" in row else None
        s.stages.append(Stage(index, n, note, journal, objective, ends, markers))

    if not s.quest:
        error(1, "the file has no '# Quest: <editor ID>' heading")
    if not s.stages and not any(p.level == "error" for p in problems):
        error(1, "the file has no stage table")
    if not s.name and any(x.journal or x.objective for x in s.stages):
        error(1, "the quest needs a 'Name: ...' line: the journal shows it with the entries and objectives")
    have = {x.index for x in s.stages}
    for r in s.read_starts:
        if s.stages and r.stage not in have:
            error(r.line, f"'When read: {r.book}' sets stage {r.stage}, which isn't in the stage table")
    for t in s.triggers:
        missing = [x for x in (t.after, t.stage) if x not in have]
        if s.stages and missing:
            error(t.line, f"'When {t.kind}:' names stage {missing[0]}, which isn't in the stage table")
        elif t.stage <= t.after:
            error(t.line, f"'When {t.kind}:' sets stage {t.stage} after stage {t.after}: the stage it sets comes "
                          "later in the quest (a higher number)")
    _check_markers(s, problems)
    s.stages.sort(key=lambda x: x.index)
    return s, problems


_AFTER_WORDS = r"after\s+stage\s+(\d+),?\s+sets\s+stage\s+(\d+)"
_AFTER = r",?\s+" + _AFTER_WORDS
_TRIGGERS = {   # each line's words, and how to say it right
    "time": (r"(\d{1,2}):(\d{2})\s+to\s+(\d{1,2}):(\d{2})" + _AFTER,
             "'When time: 20:00 to 05:00, after stage <number>, sets stage <number>'"),
    "sleep": (_AFTER_WORDS, "'When sleep: after stage <number>, sets stage <number>'"),
    "days": (r"(\d+(?:\.\d+)?)(?:\s+days?)?" + _AFTER, "'When days: 3 after stage <number>, sets stage <number>'"),
}


def _trigger(line: str, n: int, s: Stages, error) -> None:
    """Read a 'When time:', 'When sleep:' or 'When days:' line into s.triggers."""
    kind, rest = (x.strip() for x in line.split(":", 1))
    kind = " ".join(kind.lower().split()[1:])
    if kind not in _TRIGGERS:
        error(n, f"'{line[:50]}': the lines that set a stage are When read, When time, When sleep and When days")
        return
    pattern, say = _TRIGGERS[kind]
    m = re.fullmatch(pattern, rest, re.I)
    if not m:
        error(n, f"'{line}': say {say}")
        return
    *values, after, stage = m.groups()
    t = Trigger(kind, int(after), int(stage), n)
    if kind == "time":
        h1, m1, h2, m2 = (int(v) for v in values)
        for h, mins in ((h1, m1), (h2, m2)):
            if h > 23 or mins > 59:
                error(n, f"'{h}:{mins:02d}' isn't a time of day (00:00 to 23:59)")
                return
        t.start, t.end = h1 + m1 / 60, h2 + m2 / 60
        if t.start == t.end:
            error(n, f"'{line}': the time starts and ends at the same hour")
            return
    elif kind == "days":
        t.days = float(values[0])
        if t.days <= 0:
            error(n, f"'{line}': the number of days must be more than 0")
            return
    s.triggers.append(t)


def _names(cell: str) -> list:
    return [x.strip() for x in cell.split(",") if x.strip()]


def _header(cells: list, n: int, error) -> list:
    """The stage table's column names (lower case) from its header row; [] when the header is wrong."""
    names = [" ".join(c.lower().split()) for c in cells]
    extra = names[len(HEADER):]
    wrong = next((cells[i] for i, c in enumerate(names) if i >= len(HEADER) and c not in OPTIONAL_COLUMNS), None)
    if tuple(names[:len(HEADER)]) != HEADER or wrong is not None:
        error(n, "the table's columns are: Stage | What happens | Journal | Objective, then Marker and Ends if "
                 f"needed{f' (not {wrong!r})' if wrong else ''}")
        return []
    twice = next((c for c in extra if extra.count(c) > 1), None)
    if twice:
        error(n, f"the column {twice.capitalize()} is in the table's header twice")
        return []
    return names


def _markers(cell: str, objective: str, stage: int, n: int, error) -> list:
    """The alias names in a Marker cell."""
    names = _names(cell)
    if names and not objective:
        error(n, f"stage {stage} has a marker but no objective: a marker belongs to an objective")
    for name in names:
        if not EDITOR_ID.match(name):
            error(n, f"'{name}' isn't an alias name (letters, digits and _ only)")
        elif [x.lower() for x in names].count(name.lower()) > 1:
            error(n, f"the marker {name} is named twice")
            break
    return names


def _check_markers(s: Stages, problems: list) -> None:
    """A note for each marker the alias table doesn't list: the build looks for it among the quest's own
    aliases (one made in the CK, filled by conditions, say), and stops if it isn't there either."""
    if s.aliases is None:
        return
    listed = {a.name.lower() for a in s.aliases}
    for stage in s.stages:
        for name in stage.markers or ():
            if name.lower() not in listed:
                problems.append(Problem("info", s.file, stage.line, f"the marker {name} isn't in the alias table: "
                                        "the build looks for it among the quest's own aliases (made in the CK)"))


def _alias_row(line: str, n: int, s: Stages, columns: int, error) -> int:
    """Read one line of the '## Aliases' section into s.aliases; returns the table's column count."""
    if not line.startswith("|"):
        if columns:
            error(n, f"'{line[:40]}' isn't a row of the alias table (rows start with '|')")
        return columns      # a note before the table
    cells = [c.strip() for c in line.strip("|").split("|")]
    if cells and cells[0].lower() == "alias":
        if tuple(c.lower() for c in cells) not in (ALIAS_HEADER[:2], ALIAS_HEADER[:3], ALIAS_HEADER):
            error(n, "the alias table's columns are: Alias | Fill (| Flags | Packages)")
            return columns
        return len(cells)
    if all(set(c) <= set("-: ") for c in cells):
        return columns
    if not columns:
        error(n, "an alias row comes before the table's header (| Alias | Fill | Flags | Packages |)")
        return columns
    if len(cells) != columns:
        error(n, f"an alias row has {columns} cells here, this one has {len(cells)}")
        return columns
    cells += [""] * (4 - len(cells))
    name, fill, flags, packages = cells
    if not EDITOR_ID.match(name):
        error(n, f"'{name}' isn't an alias name (letters, digits and _ only)")
        return columns
    if any(a.name.lower() == name.lower() for a in s.aliases):
        error(n, f"the alias {name} is in the table twice")
        return columns
    words = fill.split()
    if fill.lower() == "player":
        kind, what = "player", ""
    elif len(words) == 2 and words[0].lower() == "unique":
        kind, what = "unique", words[1]
    else:
        kind, what = "ref", fill
    if kind != "player" and not (EDITOR_ID.match(what) or FORM_KEY.match(what)):
        error(n, f"{name}: '{fill}' isn't a fill: a reference's editor ID or form key, 'player', "
                 "or 'unique <NPC>'")
        return columns
    got = []
    for word in _names(flags.lower()):
        word = " ".join(word.split())
        if word not in ALIAS_FLAGS:
            error(n, f"{name}: '{word}' isn't an alias flag (the flags: {', '.join(ALIAS_FLAGS)})")
            return columns
        got.append(ALIAS_FLAGS[word])
    if "Essential" in got and "Protected" in got:
        error(n, f"{name}: an alias is essential or protected, not both")
        return columns
    for p in _names(packages):
        if not (EDITOR_ID.match(p) or FORM_KEY.match(p)):
            error(n, f"{name}: '{p}' isn't a package's editor ID or form key")
            return columns
    order = list(ALIAS_FLAGS.values())     # the game's own order (the flag bits), as Spriggit writes them
    s.aliases.append(Alias(name, n, kind, what, sorted(got, key=order.index), _names(packages)))
    return columns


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
            if t.stage is not None and t.stage not in have:     # a whisper's or dream's 'when: stage N'
                problems.append(Problem("error", d.file, t.line,
                                        f"{t.editor_id}: stage {t.stage} isn't in {d.quest}'s stage table"))
            for line in t.lines:
                used = [c.value for c in line.conditions if c.kind != "global"]
                if line.then_stage is not None:
                    used.append(line.then_stage)
                for n in sorted(set(used) - have):
                    at = line.then_line if n == line.then_stage and line.then_line else line.line
                    problems.append(Problem("error", d.file, at, f"stage {n} isn't in {d.quest}'s stage table"))
    return problems


def trigger_script_name(quest: str) -> str:
    return f"{quest}_Triggers"


def trigger_script(s: Stages):
    """(name, Papyrus source) of the script that sets the stages of the 'When time:', 'When sleep:' and
    'When days:' lines, or None when the file has none. It goes on the quest itself; the fragment of
    each stage a line waits for calls its Watch(). For a time or days it asks the game to wake it when
    the next line's time comes (RegisterForSingleUpdateGameTime, in game hours, the way vanilla quests
    wait: MGCollegeLecturesQuestScript); for sleep the game tells it when the player wakes up
    (RegisterForSleep, as PlayerSleepQuest). Only the game's own Papyrus, no SKSE."""
    if not s.triggers:
        return None
    name = trigger_script_name(s.quest)
    timed = [t for t in s.triggers if t.kind != "sleep"]
    slept = [t for t in s.triggers if t.kind == "sleep"]

    def armed(t):
        return f"GetStageDone({t.after}) && GetStage() < {t.stage}"

    out = [f"Scriptname {name} extends Quest",
           "{Sets stages of the quest at a time of day, when the player sleeps, or some days after a stage.",
           " Made by mpm dialogue build from the quest's stages.md ('When time:', 'When sleep:', 'When days:');",
           " a change here is lost at the next build.}", ""]
    for after in dict.fromkeys(t.after for t in timed if t.kind == "days"):
        out.append(f"Float Since{after} = -1.0   ; the game day this script first saw stage {after} done")
    out += ["", "Function Watch()", "\t{The quest's fragment calls this when a stage these lines wait for is set.}"]
    out += ["\tRegisterForSleep()"] * bool(slept) + ["\tLook()"] * bool(timed)
    out += ["EndFunction", ""]
    if timed:
        out += ["Event OnUpdateGameTime()", "\tLook()", "EndEvent", "",
                "Function Look()",
                "\t{Sets the stage of each line whose time has come, then asks the game to wake this script",
                "\t when the next one's time comes (in game hours: waiting, sleeping and travel count).}",
                "\tFloat wait = -1.0     ; game hours to the next look; below 0: no line left to wait for",
                "\tFloat now", "\tFloat hour", "\tFloat left",
                "\tBool again = True     ; a stage just set may start another line",
                "\tWhile again && IsRunning()",
                "\t\tagain = False", "\t\twait = -1.0",
                "\t\tnow = Utility.GetCurrentGameTime()     ; in days",
                "\t\thour = (now - Math.Floor(now)) * 24.0"]
        for t in timed:
            out += [f"\t\t; {as_written(t)}", f"\t\tIf {armed(t)}"]
            if t.kind == "days":
                out += [f"\t\t\tIf Since{t.after} < 0.0", f"\t\t\t\tSince{t.after} = now", "\t\t\tEndIf",
                        f"\t\t\tleft = (Since{t.after} + {t.days!r} - now) * 24.0", "\t\t\tIf left <= 0.0"]
                later = "left"
            else:
                joint = "||" if t.start > t.end else "&&"
                out.append(f"\t\t\tIf hour >= {t.start!r} {joint} hour < {t.end!r}")
                later = f"HoursUntil(hour, {t.start!r})"
            out += [f"\t\t\t\tSetStage({t.stage})", "\t\t\t\tagain = True", "\t\t\tElse",
                    f"\t\t\t\twait = Sooner(wait, {later})", "\t\t\tEndIf", "\t\tEndIf"]
        out += ["\tEndWhile", "\tIf wait > 0.0", "\t\tRegisterForSingleUpdateGameTime(wait)", "\tEndIf",
                "EndFunction", "",
                "Float Function Sooner(Float a, Float b)",
                "\t{The sooner of two waits; a is below 0 when there is none yet.}",
                "\tIf a < 0.0 || b < a", "\t\tReturn b", "\tEndIf", "\tReturn a", "EndFunction", ""]
        if any(t.kind == "time" for t in timed):
            out += ["Float Function HoursUntil(Float hour, Float start)",
                    "\t{Game hours from hour to the next start (today's or tomorrow's).}",
                    "\tIf start > hour", "\t\tReturn start - hour", "\tEndIf", "\tReturn start + 24.0 - hour",
                    "EndFunction", ""]
    if slept:
        out.append("Event OnSleepStop(Bool abInterrupted)")
        for t in slept:
            out += [f"\t; {as_written(t)}", f"\tIf {armed(t)}", f"\t\tSetStage({t.stage})", "\tEndIf"]
        out += ["EndEvent", ""]
    return name, "\n".join(out)


def fragment_script(s: Stages, quest_id: int, said: dict | None = None):
    """(name, Papyrus source, [(stage, fragment name)]) for the stages that show objectives, end the
    quest, start the watch of a 'When time/sleep/days:' line or say a whisper or dream, in the Creation
    Kit's own layout (it reads these back); None when no stage has any. said: {stage: [topic editor IDs]}
    of the whispers and dreams said at each stage (mpm/whispers.py's script says them)."""
    name = f"QF_{s.quest}_{quest_id:08X}"
    watched = {t.after for t in s.triggers}
    said = said or {}
    shown = []
    parts, fragments = [], []
    for stage in s.stages:
        code = []
        if stage.index in watched or said.get(stage.index):     # the CK's own way to reach another script
            code.append("Quest __temp = Self as Quest")
        if stage.index in watched:
            watcher = trigger_script_name(s.quest)
            code += [f"{watcher} kmyQuest = __temp as {watcher}", "kmyQuest.Watch()"]
        if stage.ends:
            code.append("CompleteAllObjectives()" if stage.ends == "complete" else "FailAllObjectives()")
        elif stage.objective:
            for earlier in shown:
                code += [f"If IsObjectiveDisplayed({earlier})", f"  SetObjectiveCompleted({earlier})", "EndIf"]
            code.append(f"SetObjectiveDisplayed({stage.index})")
        if stage.objective:
            shown.append(stage.index)
        if said.get(stage.index):   # last: it waits for a quiet moment, so it may take a while
            player = whispers.script_name(s.quest)
            code.append(f"{player} whispers = __temp as {player}")
            code += [f"whispers.Play_{topic}()" for topic in said[stage.index]]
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
