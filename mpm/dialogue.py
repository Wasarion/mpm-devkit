"""A quest's dialogue written as text: read it and check it.

One Markdown file per quest, in the mod's dialogue/ folder (e.g. main-quest/dialogue/luna.md).
It reads like a script:

    # Quest: MPM_MQ_Quest

    | Speaker | Editor ID | Voice type |
    |---|---|---|
    | Luna | MPM_MQ_Luna | FemaleYoungEager |

    ## MPM_MQ_LunaAskScroll
    > Player: What is the Scroll of the Last Dusk?

    Luna: It was my grandmother's. (whispered)
    Luna: She kept it under the lamp.
    when: stage 20-30
    then: stage 40
    flags: once, goodbye

    Luna: I told you already.
    when: stage >= 40, global MPM_MQ_ActiveCompanion = 1

    ## MPM_MQ_Hellos (greeting)

    Luna: You came back.
    when: stage 40

- "# Quest: <editor ID>" names the quest the dialogue belongs to (once, at the top).
- The table names each speaker: the name used in the lines, the NPC's editor ID (or, for an NPC from
  a master, its form key: 01A6B1:Skyrim.esm), its voice type.
- "## <editor ID>" starts a topic (a DIAL record). "> Player: ..." is what the player picks.
- "## <editor ID> (greeting)" is the quest's greeting topic (a Hello topic, as the CK's Misc tab
  makes them): what the NPC says when the player starts talking to them. It has no prompt, and a
  quest has one; the lines in it are for all its speakers, picked like any other topic's.
- "## <editor ID> (whisper)" and "## <editor ID> (dream)" are said outside a conversation, when the
  quest reaches a stage: "when: stage 20" under the first line says which (it isn't a condition
  then), "then:" under the last line sets a stage when all of it has been said. A whisper is one
  line, heard as if in the player's head; a dream is several, one after the other, on a black
  screen. Neither has a prompt or flags. Built as scenes, the way vanilla does it (mpm/whispers.py).
- A paragraph of "<Speaker>: ..." lines is one line of dialogue (an INFO record); each of its
  lines is one response, said one after the other. "(...)" at the end is a note for the actor.
  A blank line starts the next one: the game picks the first whose conditions are true.
- Under it, "when:" (all must be true, separated by commas), "then:" and "flags:":
    when:  stage 20 | stage 20-30 | stage >= 20 (also = != < <= >) | stage done 10
           | stage not done 10 | global <editor ID> = 1 (any of the comparisons)
    then:  stage 40          (sets the quest's stage when the line ends)
    flags: once, goodbye     (said only once; ends the conversation)
    voice: actor | ai | vanilla 0E0D45:Skyrim.esm
                             (where its voice comes from; actor when it's left out: see VOICES)
- Before the first topic, any text is a note for the reader. Inside topics, a line the reader
  doesn't know is an error: a typo must never become a silently wrong condition.
  An HTML comment on its own line (<!-- ... -->) is skipped anywhere.

How a person writes it is in docs/dialogue.md. Building
the records from this text is in mpm/dialogue_build.py (6c); this module only reads and checks.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

EDITOR_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
FORM_KEY = re.compile(r"^[0-9A-Fa-f]{6}:[^:|]+\.(esm|esp|esl)$", re.I)   # a record in a master: 01A6B1:Skyrim.esm
OPS = ("!=", "<=", ">=", "=", "<", ">")
FLAGS = ("once", "goodbye")
# Where a line's voice comes from. actor: recorded by a person (a stand-in until then); ai: made by a
# speech program (so the mod's page can say it has AI voices); vanilla: a line of the game's own, whose
# voice the line plays (the CK's shared line), so nothing of Bethesda's is in the mod.
VOICES = ("actor", "ai", "vanilla")
# Lines said outside a conversation, when the quest reaches a stage: a whisper is one line, heard as if
# in the player's head; a dream is several, one after the other, on a black screen.
OUTSIDE = ("whisper", "dream")
MAX_STAGE = 65535   # a quest stage's index is 16 bits
PREFIX = "MPM_"     # every record we make starts with it


@dataclass
class Problem:
    level: str      # "error" or "info"
    file: str
    line: int
    text: str


@dataclass
class Speaker:
    name: str
    editor_id: str
    voice_type: str


@dataclass
class Condition:
    kind: str       # "stage", "stage done", "stage not done", "global"
    what: str       # the global's editor ID ("" for stages)
    op: str
    value: int


@dataclass
class Response:
    text: str
    note: str = ""


@dataclass
class Line:
    speaker: str
    line: int
    responses: list = field(default_factory=list)
    conditions: list = field(default_factory=list)
    then_stage: int | None = None
    then_line: int = 0          # the file line of its 'then:'
    flags: set = field(default_factory=set)
    voice: str = "actor"        # see VOICES
    vanilla: str = ""           # for voice "vanilla": the game's line, as a form key (0E0D45:Skyrim.esm)
    voice_line: int = 0         # the file line of its 'voice:'


@dataclass
class Topic:
    editor_id: str
    line: int
    prompt: str = ""
    lines: list = field(default_factory=list)
    greeting: bool = False      # a Hello topic: said when the player starts talking; it has no prompt
    outside: str = ""           # "whisper" or "dream": said outside a conversation (see OUTSIDE)
    stage: int | None = None    # for those: the stage the quest reaches when it is said


@dataclass
class Dialogue:
    file: str
    quest: str = ""
    speakers: dict = field(default_factory=dict)
    topics: list = field(default_factory=list)


def _number(text: str) -> int | None:
    return int(text) if re.fullmatch(r"\d+", text) else None


def _condition(part: str):
    """One "when:" item as Conditions, or an error text."""
    words = part.split()
    low = [w.lower() for w in words]
    if low[:1] == ["stage"]:
        rest = words[1:]
        if low[1:2] == ["done"] or low[1:3] == ["not", "done"]:
            kind = "stage done" if low[1] == "done" else "stage not done"
            rest = words[2:] if kind == "stage done" else words[3:]
            n = _number(rest[0]) if len(rest) == 1 else None
            return [Condition(kind, "", "=", n)] if n is not None else f"'{part}': say 'stage done <number>'"
        if len(rest) == 1 and re.fullmatch(r"\d+-\d+", rest[0]):
            lo, hi = (int(x) for x in rest[0].split("-"))
            if lo > hi:
                return f"'{part}': the first stage must be the lower one"
            return [Condition("stage", "", ">=", lo), Condition("stage", "", "<=", hi)]
        if len(rest) == 1 and _number(rest[0]) is not None:
            return [Condition("stage", "", "=", int(rest[0]))]
        if len(rest) == 2 and rest[0] in OPS and _number(rest[1]) is not None:
            return [Condition("stage", "", rest[0], int(rest[1]))]
        return f"'{part}': say 'stage 20', 'stage 20-30' or 'stage >= 20'"
    if low[:1] == ["global"]:
        if len(words) == 4 and EDITOR_ID.match(words[1]) and words[2] in OPS and _number(words[3]) is not None:
            return [Condition("global", words[1], words[2], int(words[3]))]
        return f"'{part}': say 'global <editor ID> = <number>'"
    return f"'{part}' isn't a condition the kit knows (stage, stage done, stage not done, global)"


def _text_problem(text: str) -> str:
    try:
        text.encode("cp1252")
    except UnicodeEncodeError:
        return "has letters a plugin can't hold (only Western European ones)"
    return ""


def _voice(line: Line, value: str, n: int) -> str:
    """Reads 'voice:' into the line; an error text, or "" when it's fine."""
    if line.voice_line:
        return "a line has one voice ('voice:' twice)"
    words = value.split()
    kind = words[0].lower() if words else ""
    if kind not in VOICES:
        return f"'{value}' isn't a voice the kit knows: {', '.join(VOICES[:2])} or 'vanilla <form key>'"
    if kind == "vanilla":
        if len(words) != 2 or not FORM_KEY.match(words[1]):
            return "'voice: vanilla' needs the game's line as a form key, like 'voice: vanilla 0E0D45:Skyrim.esm'"
        line.vanilla = words[1]
    elif len(words) != 1:
        return f"'voice: {kind}' takes nothing after it (only a vanilla line has a form key)"
    line.voice, line.voice_line = kind, n
    return ""


def parse(text: str, file: str = "") -> tuple[Dialogue, list]:
    """The dialogue in one file, and the problems found in it."""
    d = Dialogue(file)
    problems: list[Problem] = []
    topic: Topic | None = None
    current: Line | None = None      # the line (INFO) being read; None after a blank line

    def error(n, msg):
        problems.append(Problem("error", file, n, msg))

    for n, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s:
            current = None
            continue
        if s.startswith("<!--") and s.endswith("-->"):
            continue
        if s.startswith("# ") and not s.startswith("## "):
            m = re.fullmatch(r"#\s+Quest:\s*(\S+)", s)
            if not m:
                error(n, "the first heading must be '# Quest: <editor ID>'")
            elif d.quest:
                error(n, "one quest per file: '# Quest:' is here twice")
            elif not EDITOR_ID.match(m.group(1)):
                error(n, f"'{m.group(1)}' isn't an editor ID (letters, digits and _ only)")
            else:
                d.quest = m.group(1)
            continue
        if s.startswith("## "):
            name = s[3:].strip()
            kind = re.fullmatch(r"(\S+)\s+\((greeting|whisper|dream)\)", name, re.I)
            if kind:
                name = kind.group(1)
            kind = kind.group(2).lower() if kind else ""
            if not EDITOR_ID.match(name):
                error(n, f"'{name}' isn't an editor ID (letters, digits and _ only)"
                         + (", or an editor ID and (greeting), (whisper) or (dream)" if " " in name else ""))
            topic = Topic(name, n, greeting=kind == "greeting", outside=kind if kind in OUTSIDE else "")
            if topic.greeting:
                first = next((t for t in d.topics if t.greeting), None)
                if first:
                    error(n, f"{name}: a quest has one greeting topic, and {first.editor_id} is it "
                             "(put all the greetings in it)")
            d.topics.append(topic)
            current = None
            continue
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if topic is not None:
                error(n, "the speaker table belongs before the first topic")
            elif all(set(c) <= set("-: ") for c in cells) or cells[0].lower() == "speaker":
                pass   # the table's header and its --- row
            elif len(cells) != 3:
                error(n, "a speaker row has three cells: name | editor ID | voice type")
            else:
                name, eid, voice = cells
                if not (EDITOR_ID.match(eid) or FORM_KEY.match(eid)):
                    error(n, f"{name}: '{eid}' isn't an editor ID (letters, digits and _ only) "
                             "or a form key from a master (like 01A6B1:Skyrim.esm)")
                elif not voice:
                    error(n, f"{name} has no voice type")
                elif name in d.speakers:
                    error(n, f"{name} is in the speaker table twice")
                else:
                    d.speakers[name] = Speaker(name, eid, voice)
            continue
        if topic is None:
            continue   # notes before the first topic
        if s.startswith(">"):
            m = re.fullmatch(r">\s*Player:\s*(.+)", s)
            if topic.greeting:
                error(n, f"{topic.editor_id} is a greeting: the NPC speaks first, so it has no prompt")
            elif topic.outside:
                error(n, f"{topic.editor_id} is a {topic.outside}: the player picks nothing, so it has no prompt")
            elif not m:
                error(n, "a prompt line is '> Player: <what the player says>'")
            elif topic.prompt:
                error(n, f"{topic.editor_id} has two prompts")
            else:
                topic.prompt = m.group(1).strip()
                why = _text_problem(topic.prompt)
                if why:
                    error(n, f"the prompt {why}")
            continue
        key, colon, value = s.partition(":")
        key_low = key.strip().lower()
        value = value.strip()
        if key_low in ("when", "then", "flags", "voice"):
            if current is None:
                error(n, f"'{key_low}:' comes before any line it could belong to")
                continue
            if key_low == "when" and topic.outside:
                # a whisper's or a dream's 'when:' is the stage it is said at, not a condition of its line
                m = re.fullmatch(r"stage\s+(\d+)", value, re.I)
                if current is not topic.lines[0]:
                    error(n, f"a {topic.outside}'s 'when: stage <number>' belongs to its first line")
                elif not m:
                    error(n, f"a {topic.outside} is said when the quest reaches one stage: 'when: stage 20'")
                elif topic.stage is not None:
                    error(n, f"a {topic.outside} is said at one stage ('when:' twice)")
                elif int(m.group(1)) > MAX_STAGE:
                    error(n, f"stage {m.group(1)} is past the last one a quest can have ({MAX_STAGE})")
                else:
                    topic.stage = int(m.group(1))
            elif key_low == "when":
                for part in (p.strip() for p in value.split(",")):
                    got = _condition(part) if part else "an empty condition"
                    if isinstance(got, str):
                        error(n, got)
                    else:
                        for c in got:
                            if c.kind != "global" and c.value > MAX_STAGE:
                                error(n, f"stage {c.value} is past the last one a quest can have ({MAX_STAGE})")
                        current.conditions.extend(got)
            elif key_low == "then":
                m = re.fullmatch(r"stage\s+(\d+)", value, re.I)
                if not m:
                    error(n, "'then:' is 'then: stage <number>'")
                elif current.then_stage is not None:
                    error(n, "a line sets one stage ('then:' twice)")
                elif int(m.group(1)) > MAX_STAGE:
                    error(n, f"stage {m.group(1)} is past the last one a quest can have ({MAX_STAGE})")
                else:
                    current.then_stage = int(m.group(1))
                    current.then_line = n
            elif key_low == "voice":
                why = _voice(current, value, n)
                if why:
                    error(n, why)
                elif topic.outside and current.voice == "vanilla":
                    error(n, f"a {topic.outside} can't play a vanilla line: the game says nothing for it "
                             "outside a conversation (seen 6 Dec); give it 'voice: actor' or 'voice: ai'")
            elif topic.outside:
                error(n, f"a {topic.outside} takes no flags: it is said once, when its stage is reached")
            else:
                for word in (w.strip().lower() for w in value.split(",")):
                    if word not in FLAGS:
                        error(n, f"'{word}' isn't a flag the kit knows ({', '.join(FLAGS)})")
                    else:
                        current.flags.add(word)
            continue
        speaker = key.strip()
        if not colon or (" " in speaker and speaker not in d.speakers):
            error(n, f"'{s[:40]}' isn't a line the kit knows: '<Speaker>: ...', 'when:', 'then:', 'flags:' or 'voice:'")
            continue
        if speaker not in d.speakers:
            error(n, f"'{speaker}' isn't in the speaker table")
            continue
        said = value
        note = ""
        m = re.fullmatch(r"(.*?)\s*\(([^()]*)\)", said)
        if m:
            said, note = m.group(1), m.group(2).strip()
        if not said:
            error(n, f"{speaker} says nothing here")
            continue
        why = _text_problem(said + note)
        if why:
            error(n, f"{speaker}'s line {why}")
        if current is None:
            current = Line(speaker, n)
            topic.lines.append(current)
        elif current.conditions or current.then_stage is not None or current.flags or current.voice_line:
            error(n, "a new line starts after a blank line (this one follows the last one's 'when:')")
            continue
        elif current.speaker != speaker:
            error(n, f"one line has one speaker: {current.speaker}, then {speaker} (a blank line starts a new one)")
            continue
        current.responses.append(Response(said, note))

    if not d.quest:
        error(1, "the file has no '# Quest: <editor ID>' heading")
    for t in d.topics:
        if not t.prompt and not t.greeting and not t.outside:
            error(t.line, f"{t.editor_id} has no prompt ('> Player: ...'; a greeting is '## {t.editor_id} (greeting)')")
        if not t.lines:
            error(t.line, f"{t.editor_id} has no lines")
        if not t.outside or not t.lines:
            continue
        if t.stage is None:
            error(t.line, f"{t.editor_id}: a {t.outside} needs the stage it is said at: 'when: stage <number>' "
                          "under its first line")
        if t.outside == "whisper" and len(t.lines) > 1:
            error(t.lines[1].line, f"{t.editor_id}: a whisper is one line (a dream has several)")
        for line in t.lines[:-1]:
            if line.then_stage is not None:
                error(line.then_line, f"{t.editor_id}: 'then:' belongs to the {t.outside}'s last line "
                                      "(the stage is set when all of it has been said)")
    return d, problems


def check_folder(folder: str) -> tuple[list, list]:
    """Every dialogue file in the folder, and the problems in and across them."""
    found, problems = [], []
    seen: dict[str, str] = {}
    greetings: dict[str, str] = {}      # quest -> where its greeting topic is
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(".md") or name.lower() == "stages.md" or name.lower().endswith(".stages.md"):
            continue    # a quest's stages: mpm/stages.py reads those
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            d, more = parse(f.read(), name)
        found.append(d)
        problems += more
        used = {line.speaker for t in d.topics for line in t.lines}
        for s in d.speakers:
            if s not in used:
                problems.append(Problem("info", name, 1, f"{s} is in the speaker table but says nothing"))
        for t in d.topics:
            if t.editor_id in seen:
                problems.append(Problem("error", name, t.line,
                                        f"topic {t.editor_id} is there twice (also in {seen[t.editor_id]})"))
            else:
                seen[t.editor_id] = f"{name}:{t.line}"
            if t.greeting and d.quest:
                if d.quest in greetings and not greetings[d.quest].startswith(name + ":"):
                    problems.append(Problem("error", name, t.line, f"{t.editor_id}: a quest has one greeting "
                                            f"topic, and {d.quest}'s is at {greetings[d.quest]}"))
                greetings.setdefault(d.quest, f"{name}:{t.line}")
            if EDITOR_ID.match(t.editor_id) and not t.editor_id.startswith(PREFIX):
                problems.append(Problem("info", name, t.line, f"{t.editor_id} doesn't start with {PREFIX}, "
                                        "like every record we make"))
    return found, problems
