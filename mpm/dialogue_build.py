"""Build a quest's dialogue records from the text (mpm/dialogue.py) into a plugin's Spriggit text.

Spriggit (a separate program, see mpm/spriggit.py) turns the plugin into text; this writes the
dialogue records into that text as the small YAML files Spriggit reads; Spriggit builds the plugin.
The layout copies what Spriggit 0.41 wrote for an official plugin's dialogue, and what it built and
read back unchanged from hand-written files (plan step 6a, 5 Dec):

  Quests/<EditorID> - <ID>_<plugin>.yaml               the quest (made only when the plugin has none)
  DialogBranches/<topic>Branch - <ID>_<plugin>.yaml    one player branch per topic, with the topic first
  DialogTopics/<topic> - <ID>_<plugin>/RecordData.yaml the topic (DIAL): the player's prompt
  DialogTopics/<topic> - <ID>_<plugin>/Responses/<ID>_<plugin>.yaml   one line (INFO) each

A greeting topic ("## <topic> (greeting)") is a Hello topic, as in HearthFires.esm (seen 6 Dec):
Category Misc, Subtype Hello, and no branch and no name, since the player picks nothing.

A whisper or dream ("(whisper)", "(dream)": said outside a conversation, mpm/whispers.py) is built
the way vanilla says Miraak's voice at the standing stones (Dragonborn.esm, seen 6 Dec):
  Scenes/<topic>Scene - <ID>_<plugin>.yaml             the scene: one phase and one action a line
  DialogTopics/<topic>[_2, _3...] - <ID>_<plugin>/     a Scene topic a line; its one response names the
                                                       NPC as Speaker (their voice) and has vanilla's
                                                       audio override, heard the same anywhere
  Messages/<quest>_<Speaker>Name - <ID>_<plugin>.yaml  the name in the speaker's subtitles
and on the quest, an alias <Speaker>WhisperVoice for each speaker: an invisible marker the quest makes
at the player when it starts, which the scene's actor is. The quest's <quest>_Whispers script brings
the markers to the player and plays the scene; the stage's fragment calls it.

Form IDs stay the same between builds: they are kept in the mod's dialogue/ids.json (a line's ID
is in its voice file's name). A record the plugin already has keeps its ID (found by editor ID).
A line (it has no editor ID) is known by its topic, speaker and first words: change those and it is
a new line, with a new ID; it needs a new recording anyway.

"then: stage N" becomes a script fragment, as the CK makes them: a small Papyrus script
(<quest>_TIF_<ID>, extends TopicInfo) that the line runs when it ends. Its source is returned
with the build; it needs compiling like our other scripts.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field

from . import dialogue, whispers

FIRST_ID = 0x800          # the first object ID a plugin may use
LIGHT_LAST = 0xFFF        # a light plugin (ESL flag, "Small") has 0x800-0xFFF
FULL_LAST = 0xFFFFFF
OPS = {"=": "EqualTo", "!=": "NotEqualTo", ">": "GreaterThan", ">=": "GreaterThanOrEqualTo",
       "<": "LessThan", "<=": "LessThanOrEqualTo"}
FLAG_NAMES = {"goodbye": "Goodbye", "once": "SayOnce"}

_FORMKEY = re.compile(r"^FormKey:\s*([0-9A-Fa-f]{6}):(.+?)\s*$", re.M)
_EDITORID = re.compile(r"^EditorID:\s*(.+?)\s*$", re.M)


@dataclass
class Record:
    form_id: int
    editor_id: str
    path: str        # relative to the text folder: the record's file, or its folder's RecordData.yaml


@dataclass
class Result:
    ids: dict = field(default_factory=dict)          # what ids.json keeps: key -> "000804"
    files: dict = field(default_factory=dict)        # relative path -> YAML text, to write
    remove: list = field(default_factory=list)       # relative paths (files or folders) to take away first
    scripts: dict = field(default_factory=dict)      # fragment script name -> Papyrus source
    errors: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    new: int = 0                                     # how many new form IDs


def q(text: str) -> str:
    """A YAML string in double quotes: safe for any text a line can hold (colons, #, quotes)."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def read_text(text_dir: str):
    """(plugin name, light?, {form ID: Record}) from a plugin's Spriggit text (only our plugin's records)."""
    with open(os.path.join(text_dir, "RecordData.yaml"), encoding="utf-8") as f:
        head = f.read()
    m = re.search(r"^ModKey:\s*(.+?)\s*$", head, re.M)
    if not m:
        raise ValueError(f"{text_dir} isn't a plugin's Spriggit text (its RecordData.yaml has no ModKey)")
    plugin = m.group(1)
    header = head.split("ModHeader:", 1)[1] if "ModHeader:" in head else ""
    flags = re.search(r"^  Flags:\n((?:  - .+\n?)+)", header, re.M)    # the header's own flags list
    light = bool(flags and re.search(r"^  - Small\s*$", flags.group(1), re.M))
    records = {}
    for top, dirs, files in os.walk(text_dir):
        dirs.sort()
        for name in sorted(files):
            if not name.endswith(".yaml") or top == text_dir:
                continue
            path = os.path.join(top, name)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            fk = _FORMKEY.search(text)
            if not fk or fk.group(2).lower() != plugin.lower():
                continue
            eid = _EDITORID.search(text)
            records[int(fk.group(1), 16)] = Record(int(fk.group(1), 16), eid.group(1) if eid else "",
                                                   os.path.relpath(path, text_dir).replace("\\", "/"))
    return plugin, light, records


_INNER = re.compile(r"^(\s+)FormKey:\s*([0-9A-Fa-f]{6}):(.+?)\s*$((?:\n\1(?!FormKey:)\S.*$)*)", re.M)


def inner_records(text_dir: str, plugin: str) -> dict:
    """{form ID: Record} for our records written inside another record's file: a placed reference
    (ACHR, REFR) lives in its cell's file, and a vanilla cell's file starts with the cell's own FormKey
    (Luna's reference in MorthalExterior01, 6 Dec). read_text sees only the first FormKey of a file."""
    found = {}
    for top, dirs, files in os.walk(text_dir):
        dirs.sort()
        for name in sorted(files):
            if not name.endswith(".yaml"):
                continue
            path = os.path.join(top, name)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            for m in _INNER.finditer(text):
                if m.group(3).lower() != plugin.lower():
                    continue
                eid = re.search(r"EditorID:\s*(.+?)\s*$", m.group(4), re.M)
                form_id = int(m.group(2), 16)
                found[form_id] = Record(form_id, eid.group(1) if eid else "",
                                        os.path.relpath(path, text_dir).replace("\\", "/"))
    return found


def header_text(head: str) -> str:
    """The plugin's RecordData.yaml with "INTV: 1" in its header, the way the CK saves our plugins
    (seen 5 Dec), so a CK save shows no diff. Before INCC when there is one; a plugin's own INTV stays."""
    lines = head.splitlines(keepends=True)
    try:
        start = next(i for i, x in enumerate(lines) if x.rstrip() == "ModHeader:")
    except StopIteration:
        return head
    end = start + 1
    while end < len(lines) and (lines[end].startswith(" ") or not lines[end].strip()):
        end += 1
    if any(x.startswith("  INTV:") for x in lines[start + 1:end]):
        return head
    at = next((i for i in range(start + 1, end) if lines[i].startswith("  INCC:")), end)
    if at == len(lines) and lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return "".join(lines[:at] + ["  INTV: 1\n"] + lines[at:])


def _owner(rel: str) -> str:
    """The folder a record lives in when it's a topic or one of its lines, else the record's file."""
    parts = rel.split("/")
    return "/".join(parts[:2]) if parts[0] == "DialogTopics" else rel


def line_key(topic: str, line) -> str:
    return f"{topic}|{line.speaker}|{line.responses[0].text}"


def line_keys(topic):
    """(line, its key in ids.json) for each line of a topic; a second line with the same key gets |2."""
    seen = {}
    for line in topic.lines:
        key = line_key(topic.editor_id, line)
        seen[key] = seen.get(key, 0) + 1
        yield line, key + (f"|{seen[key]}" if seen[key] > 1 else "")


def plan(text_dir: str, dialogues: list, ids: dict, quests=(), find_book=None) -> Result:
    """What to write into the text for these dialogues and stage tables (mpm/stages.py).
    ids: what ids.json had (key -> hex). find_book: for a 'When read:' book the plugin hasn't got,
    editor ID or form key -> (path in the text, its YAML, its plugin) from another plugin, or None."""
    r = Result(ids=dict(ids))   # every ID ids.json had stays in it, so none is ever given to another record
    plugin, light, records = read_text(text_dir)
    by_eid = {rec.editor_id: rec for rec in records.values() if rec.editor_id}
    with open(os.path.join(text_dir, "RecordData.yaml"), encoding="utf-8") as f:
        head = f.read()
    if header_text(head) != head:
        r.files["RecordData.yaml"] = header_text(head)
    last = LIGHT_LAST if light else FULL_LAST
    inner = inner_records(text_dir, plugin)     # placed references: taken, but never replaced by the text
    taken = set(records) | set(inner) | {int(v, 16) for v in ids.values()}
    next_id = [max(taken | {FIRST_ID - 1}) + 1]

    def fk(form_id: int) -> str:
        return f"{form_id:06X}:{plugin}"

    def new_id(key: str, what: str) -> int:
        if next_id[0] > last:
            r.errors.append(f"no form ID left for {what}: a light plugin has 0x800-0xFFF only"
                            if light else f"no form ID left for {what}")
            return 0
        got = next_id[0]
        next_id[0] += 1
        r.new += 1
        r.ids[key] = f"{got:06X}"
        return got

    replaced = set()   # owners (topic folders) the text takes over
    given = {}         # key -> the ID id_for gave it in this build: asked twice, the same answer

    def id_for(key: str, what: str, editor_id: str = "") -> int:
        if key not in given:
            given[key] = _id_for(key, what, editor_id)
        return given[key]

    def _id_for(key: str, what: str, editor_id: str = "") -> int:
        """The record's ID: the plugin's own (by editor ID), else the one ids.json kept, else a new one."""
        if editor_id and editor_id in by_eid:
            rec = by_eid[editor_id]
            r.ids[key] = f"{rec.form_id:06X}"
            return rec.form_id
        if key in ids:
            got = int(ids[key], 16)
            rec = records.get(got)
            if got in inner:
                rec = inner[got]
                r.errors.append(f"{what}: its ID {ids[key]} (in ids.json) is now used by "
                                f"{rec.editor_id or 'a record'} in {rec.path}")
            elif rec and _owner(rec.path) not in replaced:
                r.errors.append(f"{what}: its ID {ids[key]} (in ids.json) is now used by "
                                f"{rec.editor_id or rec.path} in the plugin")
            r.ids[key] = ids[key]
            return got
        return new_id(key, what)

    masters = {plugin.lower(), "skyrim.esm"} | {m.lower() for m in re.findall(r"^\s*- Master:\s*(.+?)\s*$", head, re.M)}
    named = {rec.editor_id: rec for rec in inner.values() if rec.editor_id}
    named.update(by_eid)

    def resolve(st):
        """For a quest's alias table: an editor ID or form key -> the form key, or "" (an error said why)."""
        def find(value: str, what: str) -> str:
            if dialogue.FORM_KEY.match(value):
                number, master = value.split(":", 1)
                if master.lower() not in masters:
                    r.errors.append(f"{st.file}: {what} {value}: {master} isn't a master of {plugin} "
                                    "(add it as a master in xEdit or the CK first)")
                    return ""
                return f"{number.upper()}:{master}"
            if value in named:
                return fk(named[value].form_id)
            r.errors.append(f"{st.file}: {what} {value} isn't in {plugin} (make it first, or give a master's form key)")
            return ""
        return find

    def own(editor_id: str, what: str) -> int:
        """The ID of a record this build writes whole (a scene, a name message): any old file goes first."""
        if editor_id in by_eid:
            r.remove.append(by_eid[editor_id].path)
        return id_for(editor_id, what, editor_id)

    # whispers and dreams, by quest: their scenes, voice markers and the script that plays them
    said = {}
    for d in dialogues:
        said.setdefault(d.quest, []).extend(t for t in d.topics if t.outside)
    whisper_quests = set()      # the quests whose stage table says them (the others are errors below)

    for st in quests:      # first, so the dialogue finds its quest made
        known = st.quest in by_eid
        quest_id = id_for(st.quest, f"quest {st.quest}", st.quest)
        if not quest_id:
            continue
        form_keys = {}
        topics = said.get(st.quest, [])
        if topics:
            whisper_quests.add(st.quest)
            for t in topics:
                scene = whispers.scene_name(t.editor_id)
                form_keys[scene] = fk(own(scene, f"scene {scene}"))
            for speaker in whispers.speakers(topics):
                message = whispers.name_message(st.quest, speaker)
                form_keys[message] = fk(own(message, f"message {message}"))
                r.files[f"Messages/{message} - {form_keys[message].split(':')[0]}_{plugin}.yaml"] = (
                    f"FormKey: {form_keys[message]}\nEditorID: {message}\n"
                    f"Description:\n  TargetLanguage: English\n  Value: {speaker}\n"
                    f"Name:\n  TargetLanguage: English\n  Value: {speaker}\n"
                    f"INAM: 0x00000000\nQuest: {fk(quest_id)}\nFlags:\n- MessageBox\n")
        # a speaker who no longer says a whisper or dream: their name goes (only names made for one)
        talking = {s.name for d in dialogues if d.quest == st.quest for s in d.speakers.values()}
        for speaker in talking - set(whispers.speakers(topics)):
            message = whispers.name_message(st.quest, speaker)
            if message in by_eid and by_eid[message].path.startswith("Messages/"):
                r.remove.append(by_eid[message].path)
        old_saying = f"{st.quest}_Saying"       # what the first whispers (PR #61) were picked by
        if old_saying in by_eid:
            r.remove.append(by_eid[old_saying].path)
            r.notes.append(f"quest {st.quest}: the global {old_saying} goes: whispers are scenes now")
        if known:
            rel = by_eid[st.quest].path
            with open(os.path.join(text_dir, *rel.split("/")), encoding="utf-8") as f:
                old = f.read()
            r.notes.append(f"quest {st.quest}: its stages, journal and objectives come from {st.file} now")
        else:
            rel = f"Quests/{st.quest} - {quest_id:06X}_{plugin}.yaml"
            old = f"FormKey: {fk(quest_id)}\nEditorID: {st.quest}\nNextAliasID: 0\n"
            r.notes.append(f"quest {st.quest} is new" + ("" if st.start and st.aliases is not None else
                            f": give it its start and aliases (Start: and ## Aliases in {st.file}, or the CK)"))
            by_eid[st.quest] = Record(quest_id, st.quest, rel)
        try:
            r.files[rel] = quest_text(old, st, quest_id, plugin, r.scripts, resolve(st), r.notes, topics, form_keys)
        except ValueError as e:
            r.errors.append(f"{st.file}: {e}")
        else:
            voices = _alias_ids(next((t for k, t in _blocks(r.files[rel]) if k == "Aliases"), ""))
            for t in topics:
                scene = whispers.scene_name(t.editor_id)
                line_fks = [fk(id_for(eid, f"topic {eid}", eid)) for eid in
                            (whispers.line_topic(t.editor_id, i) for i in range(len(t.lines)))]
                r.files[f"Scenes/{scene} - {form_keys[scene].split(':')[0]}_{plugin}.yaml"] = scene_text(
                    form_keys[scene], scene, t, line_fks, {s: voices[whispers.voice_alias(s)]
                                                           for s in whispers.speakers([t])}, fk(quest_id))
        _books_read(r, text_dir, st, fk(quest_id), plugin, find_book, masters)

    for d in dialogues:
        # the speakers and globals the lines name must be in the plugin (or be a master's form key)
        speakers = {}
        for s in d.speakers.values():
            if dialogue.FORM_KEY.match(s.editor_id):
                number, master = s.editor_id.split(":", 1)
                speakers[s.name] = f"{number.upper()}:{master}"
            elif s.editor_id in by_eid:
                speakers[s.name] = fk(by_eid[s.editor_id].form_id)
            else:
                r.errors.append(f"{d.file}: {s.name}'s NPC {s.editor_id} isn't in {plugin} "
                                "(make the NPC first, or give a master's form key)")
        globals_ = {}
        for t in d.topics:
            for line in t.lines:
                for c in line.conditions:
                    if c.kind == "global" and c.what not in globals_:
                        if c.what in by_eid:
                            globals_[c.what] = fk(by_eid[c.what].form_id)
                        else:
                            r.errors.append(f"{d.file}:{line.line}: the global {c.what} isn't in {plugin}")
        # topics the plugin has already (from an earlier build, or the CK): the text replaces them
        for t in d.topics:
            if t.editor_id in by_eid:
                owner = _owner(by_eid[t.editor_id].path)
                replaced.add(owner)
        # the quest
        made_quest = d.quest not in by_eid
        quest_id = id_for(d.quest, f"quest {d.quest}", d.quest)
        if made_quest:
            stages = sorted({c.value for t in d.topics for line in t.lines for c in line.conditions
                             if c.kind != "global"} |
                            {line.then_stage for t in d.topics for line in t.lines if line.then_stage is not None})
            body = f"FormKey: {fk(quest_id)}\nEditorID: {d.quest}\n"
            if stages:
                body += "Stages:\n" + "".join(f"- Index: {n}\n  LogEntries:\n  - Flags: []\n" for n in stages)
            body += "NextAliasID: 0\n"
            r.files[f"Quests/{d.quest} - {quest_id:06X}_{plugin}.yaml"] = body
            r.notes.append(f"quest {d.quest} is new: open it in the CK to give it its start, journal and aliases")
        quest_fk = fk(quest_id)

        for t in d.topics:
            if t.outside:
                if d.quest not in whisper_quests:
                    r.errors.append(f"{d.file}:{t.line}: {t.editor_id}: a {t.outside} is said when {d.quest} "
                                    "reaches a stage, so the quest needs its stage table (stages.md)")
                else:
                    _scene_topics(r, text_dir, t, d.file, speakers, quest_fk, by_eid, records, fk, id_for, replaced)
                continue
            branch_eid = t.editor_id + "Branch"
            branch_id = 0 if t.greeting else id_for(branch_eid, f"branch {branch_eid}", branch_eid)
            topic_id = id_for(t.editor_id, f"topic {t.editor_id}", t.editor_id)
            if branch_eid in by_eid:    # also when a player topic became a greeting: it has no branch
                r.remove.append(by_eid[branch_eid].path)
            if t.editor_id in by_eid:
                r.remove.append(_owner(by_eid[t.editor_id].path))
            topic_dir = f"DialogTopics/{t.editor_id} - {topic_id:06X}_{plugin}"
            if t.greeting:
                # a Hello topic, as in HearthFires.esm (6 Dec): Misc, no branch, no name
                r.files[f"{topic_dir}/RecordData.yaml"] = (
                    f"FormKey: {fk(topic_id)}\nEditorID: {t.editor_id}\nQuest: {quest_fk}\nCategory: Misc\n"
                    "Subtype: Hello\nSubtypeName: HELO\n")
            else:
                r.files[f"DialogBranches/{branch_eid} - {branch_id:06X}_{plugin}.yaml"] = (
                    f"FormKey: {fk(branch_id)}\nEditorID: {branch_eid}\nQuest: {quest_fk}\nCategory: Player\n"
                    f"Flags:\n- TopLevel\nStartingTopic: {fk(topic_id)}\n")
                r.files[f"{topic_dir}/RecordData.yaml"] = (
                    f"FormKey: {fk(topic_id)}\nEditorID: {t.editor_id}\n"
                    f"Name:\n  TargetLanguage: English\n  Value: {q(t.prompt)}\nBranch: {fk(branch_id)}\n"
                    f"Quest: {quest_fk}\nSubtypeName: CUST\n")
            previous = "Null"
            ours = set()
            for line, key in line_keys(t):
                info_id = id_for(key, f"{t.editor_id}'s line at {d.file}:{line.line}")
                ours.add(info_id)
                r.files[f"{topic_dir}/Responses/{info_id:06X}_{plugin}.yaml"] = _info(
                    fk(info_id), previous, line, speakers.get(line.speaker, ""), quest_fk, globals_, d.quest,
                    info_id, r.scripts)
                previous = fk(info_id)
            if t.editor_id in by_eid:   # lines the plugin had in this topic that the text doesn't
                owner = _owner(by_eid[t.editor_id].path)
                for rec in records.values():
                    if _owner(rec.path) == owner and rec.path.split("/")[2:3] == ["Responses"] \
                            and rec.form_id not in ours:
                        r.notes.append(f"{t.editor_id}: the line {rec.form_id:06X} in the plugin isn't in the "
                                       "text, so it goes (made in the CK? write it into the text)")
    return r


def _responses(line) -> list:
    out = ["Responses:"]
    for n, resp in enumerate(line.responses, 1):
        out += ["- EmotionValue: 50", f"  ResponseNumber: {n}", "  Text:", "    TargetLanguage: English",
                f"    Value: {q(resp.text)}", f"  ScriptNotes: {q(resp.note)}", "  Edits: ''"]
    return out


def _scene_topics(r, text_dir: str, t, file: str, speakers: dict, quest_fk: str, by_eid: dict, records: dict,
                  fk, id_for, replaced: set) -> None:
    """A whisper's or dream's lines, each a Scene topic of its own with one line (INFO) that names its
    speaker, so the game says it in their voice: as Miraak's DLC2PillarMiraakVoice lines are (6 Dec).
    The line keeps the ID its key had (so its voice file's name stays); its 'then:' is the script's.
    The topics the plugin has for it already (from an earlier build) go, with their lines."""
    branch = t.editor_id + "Branch"         # what the first whispers (PR #61) had
    if branch in by_eid:
        r.remove.append(by_eid[branch].path)
    mine = re.compile(re.escape(t.editor_id) + r"(_\d+)?$")     # also a dream's lines it has no more
    for rec in records.values():
        if mine.match(rec.editor_id) and rec.path.endswith("/RecordData.yaml") and \
                (rec.editor_id == t.editor_id or _is_scene_topic(text_dir, rec.path)):
            replaced.add(_owner(rec.path))
            r.remove.append(_owner(rec.path))
    for i, (line, key) in enumerate(line_keys(t)):
        eid = whispers.line_topic(t.editor_id, i)
        topic_id = id_for(eid, f"topic {eid}", eid)
        info_id = id_for(key, f"{t.editor_id}'s line at {file}:{line.line}")
        folder = f"DialogTopics/{eid} - {fk(topic_id).replace(':', '_')}"
        r.files[f"{folder}/RecordData.yaml"] = (f"FormKey: {fk(topic_id)}\nEditorID: {eid}\nQuest: {quest_fk}\n"
                                                "Category: Scene\nSubtype: Scene\nSubtypeName: SCEN\n")
        r.files[f"{folder}/Responses/{fk(info_id).replace(':', '_')}.yaml"] = "\n".join(
            [f"FormKey: {fk(info_id)}", "Flags:", "  Flags:", "  - AudioOutputOverride",
             "PreviousDialog: Null", "FavorLevel: None"] + _responses(line)
            + [f"Speaker: {speakers.get(line.speaker, '')}", f"AudioOutputOverride: {whispers.AUDIO_OVERRIDE}"]) + "\n"


def _is_scene_topic(text_dir: str, rel: str) -> bool:
    with open(os.path.join(text_dir, *rel.split("/")), encoding="utf-8") as f:
        return bool(re.search(r"^Category: Scene\s*$", f.read(), re.M))


def scene_text(form_key: str, editor_id: str, t, line_fks: list, voices: dict, quest_fk: str) -> str:
    """A whisper's or dream's scene, as Dragonborn.esm's DLC2PillarMiraakVoice scene is written (6 Dec):
    a phase for each line, one after the other; its actors are the speakers' voice markers (alias IDs)."""
    out = [f"FormKey: {form_key}", f"EditorID: {editor_id}", "Flags:", "- ShowAllText", "Phases:"]
    out += ["- Name: ''", "  Unused2: {}", "  EditorWidth: 200"] * len(t.lines)
    out.append("Actors:")
    for speaker in whispers.speakers([t]):
        out += [f"- ID: {voices[speaker]}", "  Flags: []", "  BehaviorFlags:", "  - DeathEnd", "  - CombatEnd",
                "  - DialoguePause"]
    out.append("Actions:")
    for i, (line, topic) in enumerate(zip(t.lines, line_fks)):
        out += [f"- Name: {line.speaker}", f"  ActorID: {voices[line.speaker]}", f"  Index: {i + 1}", "  Flags: []",
                f"  StartPhase: {i}", f"  EndPhase: {i}", f"  Topic: {topic}", "  HeadtrackActorID: -1",
                "  LoopingMax: 10", "  LoopingMin: 1", "  Emotion: Neutral", "  EmotionValue: 0"]
    out += [f"Quest: {quest_fk}", f"LastActionIndex: {len(t.lines)}", "VNAM: 0x03000000030000000300000003000000"]
    return "\n".join(out) + "\n"


# The order Spriggit writes a quest's parts in (from official plugins' quests, 5 Dec).
QUEST_ORDER = ["FormKey", "VersionControl", "EditorID", "Version2", "VirtualMachineAdapter", "Name", "Flags",
               "Priority", "QuestFormVersion", "Unknown", "Type", "Event", "TextDisplayGlobals", "Filter",
               "DialogConditions", "UnusedConditions", "Stages", "Objectives", "NextAliasID", "Aliases",
               "Description"]


def _blocks(text: str) -> list:
    """A record's YAML as [(top-level key, its lines)], in order."""
    blocks = []
    for line in text.splitlines(keepends=True):
        if line.strip() and not line.startswith((" ", "-")):
            blocks.append([line.split(":", 1)[0], line])
        elif blocks:
            blocks[-1][1] += line
    return blocks


# The order Spriggit writes an alias's parts in (Mutagen's QuestAlias).
ALIAS_ORDER = ["MutagenObjectType", "ID", "Name", "Flags", "AliasIDToForceIntoWhenFilled", "SpecificLocation",
               "ForcedReference", "UniqueActor", "Location", "External", "CreateReferenceToObject",
               "FindMatchingRefNearAlias", "FindMatchingRefFromEvent", "Conditions", "Keywords", "Items",
               "SpectatorOverridePackageList", "ObserveDeadBodyOverridePackageList", "GuardWarnOverridePackageList",
               "CombatOverridePackageList", "DisplayName", "Spells", "Factions", "PackageData", "VoiceTypes"]
FILLS = ["ForcedReference", "UniqueActor", "Location", "External", "CreateReferenceToObject",
         "FindMatchingRefNearAlias", "FindMatchingRefFromEvent"]
PLAYER = "000014:Skyrim.esm"
# The quest's own flags, in Mutagen's order (Quest.Flag); the table sets the first two from "Start:".
QUEST_FLAGS = ["StartGameEnabled", "AllowRepeatedStages", "RunOnce", "ExcludeFromDialogExport",
               "WarnOnAliasFillFailure"]


def _put(blocks: list, key: str, text, order=None) -> None:
    """Set a top-level part (None takes it away), in Spriggit's order when it's new."""
    for i, (k, _) in enumerate(blocks):
        if k == key:
            if text is None:
                del blocks[i]
            else:
                blocks[i][1] = text
            return
    if text is None:
        return
    order = order or QUEST_ORDER
    rank = order.index(key)
    for i, (k, _) in enumerate(blocks):
        if k in order and order.index(k) > rank:
            blocks.insert(i, [key, text])
            return
    blocks.append([key, text])


RECORD_HEAD = ("FormKey", "VersionControl", "EditorID", "Version2")   # what comes before a VMAD in a record
_FORM_KEY_IN = re.compile(r"(?<![0-9A-Za-z])[0-9A-Fa-f]{6}:(.+?\.(?:esm|esp|esl))(?=\s*$|,)", re.M | re.I)


# The game's own script for "set a quest's stage when this book is read" (Skyrim.esm's scripts): it
# sets myQuest's stage myStage, which starts the quest when it isn't running. Dragonborn.esm puts it on
# a book record the same way ("Ahzidal's Descent", DLC2Book4RareAhzidalsDescent, seen 6 Dec). A stage
# already set isn't set again, so reading the book twice does nothing.
READ_SCRIPT = "DefaultOnReadSetQuestStageNotAlias"


def first_read_script_name(quest: str) -> str:
    """The script of our own that the first 'When read:' builds (PR #58) put on a book; a build takes it off."""
    return f"{quest}_SetStageOnRead"


def read_script_quest(text: str):
    """The form key of the quest a record's READ_SCRIPT sets a stage of, or None when it hasn't the script."""
    m = re.search(rf"^  - Name: {READ_SCRIPT}\s*\n((?:    .*\n?)*)", text, re.M)
    if not m:
        return None
    quest = re.search(r"Name: myQuest\s*\n\s+Object: (.+?)\s*$", m.group(1), re.M)
    return quest.group(1) if quest else ""


def set_record_script(text: str, name: str, entry) -> str:
    """A record's YAML with the script 'name' in its VirtualMachineAdapter set to entry (its lines, from
    '  - Name: ...'), or taken off when entry is None. The record's other scripts stay."""
    blocks = _blocks(text)
    vmad = next((t for k, t in blocks if k == "VirtualMachineAdapter"), None)
    rest, items, in_scripts = [], [], False
    for line in (vmad.splitlines(keepends=True)[1:] if vmad else []):
        if line.rstrip() == "  Scripts:":
            in_scripts = True
        elif in_scripts and line.startswith("  - "):
            items.append(line)
        elif in_scripts and line.startswith("    ") and items:
            items[-1] += line
        else:
            in_scripts = False
            rest.append(line)
    items = [x for x in items if x.split("\n", 1)[0].strip() != f"- Name: {name}"]
    if entry:
        items.append(entry)
    new = ("VirtualMachineAdapter:\n" + "".join(rest) + ("  Scripts:\n" + "".join(items) if items else "")
           if items or rest else None)
    if vmad is not None:
        _put(blocks, "VirtualMachineAdapter", new)
    elif new:
        at = next((i for i, (k, _) in enumerate(blocks) if k not in RECORD_HEAD), len(blocks))
        blocks.insert(at, ["VirtualMachineAdapter", new])
    return "".join(t if t.endswith("\n") else t + "\n" for _, t in blocks)


def add_masters(head: str, plugins: list) -> tuple:
    """(the plugin's RecordData.yaml with these plugins added to its masters, the ones added)."""
    have = {m.lower() for m in re.findall(r"^  - Master:\s*(.+?)\s*$", head, re.M)}
    added = [p for p in dict.fromkeys(plugins) if p.lower() not in have]
    if not added:
        return head, []
    entries = "".join(f"  - Master: {p}\n    FileSize: 0\n" for p in added)
    lines = head.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    start = next((i for i, x in enumerate(lines) if x.rstrip() == "ModHeader:"), None)
    if start is None:
        raise ValueError("the plugin's RecordData.yaml has no ModHeader")
    end = start + 1
    while end < len(lines) and (lines[end].startswith(" ") or not lines[end].strip()):
        end += 1
    refs = next((i for i in range(start + 1, end) if lines[i].rstrip() == "  MasterReferences:"), None)
    if refs is not None:
        at = refs + 1
        while at < end and lines[at].startswith(("  - ", "    ")):
            at += 1
        lines.insert(at, entries)
    else:
        at = next((i for i in range(start + 1, end) if lines[i].startswith(("  OverriddenForms:", "  INTV:",
                                                                             "  INCC:"))), end)
        lines.insert(at, "  MasterReferences:\n" + entries)
    return "".join(lines), added


def _book_files(text_dir: str) -> list:
    """(path in the text, YAML) of every book record in the plugin's text: its own and its overrides."""
    out = []
    folder = os.path.join(text_dir, "Books")
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".yaml"):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                out.append((f"Books/{name}", f.read()))
    return out


def is_book(text: str, book: str) -> bool:
    if dialogue.FORM_KEY.match(book):
        m = _FORMKEY.search(text)
        number, master = book.split(":", 1)
        return bool(m) and m.group(1).upper() == number.upper() and m.group(2).lower() == master.lower()
    m = _EDITORID.search(text)
    return bool(m) and m.group(1) == book


def _books_read(r, text_dir: str, st, quest_fk: str, plugin: str, find_book, masters: set) -> None:
    """The 'When read:' books of a stage table: each gets the game's READ_SCRIPT, set to the quest and the
    stage (a book from another plugin is copied in as an override, and its plugin becomes a master);
    books in the plugin whose READ_SCRIPT sets this quest's stage but have no line any more lose it."""
    first = first_read_script_name(st.quest)
    ours = _book_files(text_dir)
    for i, (rel, text) in enumerate(ours):     # the script of our own the first builds used goes
        if re.search(rf"^  - Name: {re.escape(first)}\s*$", text, re.M):
            ours[i] = (rel, set_record_script(text, first, None))
            r.files[rel] = ours[i][1]
            r.notes.append(f"{rel}: {first} is taken off; the game's own {READ_SCRIPT} does its work now "
                           "(the mod's Scripts\\ folder no longer needs its .pex)")
    done = set()
    for start in st.read_starts:
        found = next(((rel, text) for rel, text in ours if is_book(text, start.book)), None)
        source = None
        if found is None and find_book:
            got = find_book(start.book)
            if got:
                found, source = got[:2], got[2]
        if found is None:
            r.errors.append(f"{st.file}:{start.line}: the book {start.book} isn't in {plugin} or the mods repo's "
                            "other plugins. Give its form key; for a book of the game's own (Skyrim.esm...), copy it "
                            f"into {plugin} in xEdit first (Copy as override), then build again")
            continue
        rel, text = found
        other = read_script_quest(text)
        if other is not None and other.upper() != quest_fk.upper():
            r.errors.append(f"{st.file}:{start.line}: the book {start.book} already sets a stage of {other or 'a quest'} "
                            f"when read ({READ_SCRIPT}), and a book can have that script only once: set this "
                            "quest's stage another way (from the other quest's stage)")
            continue
        entry = (f"  - Name: {READ_SCRIPT}\n    Properties:\n"
                 "    - MutagenObjectType: ScriptObjectProperty\n      Name: myQuest\n"
                 f"      Object: {quest_fk}\n"
                 "    - MutagenObjectType: ScriptIntProperty\n      Name: myStage\n"
                 f"      Data: {start.stage}\n")
        r.files[rel] = set_record_script(text, READ_SCRIPT, entry)
        done.add(rel)
        # the masters the copy needs: every plugin it names, the book's own plugin last
        needed = [p for p in _FORM_KEY_IN.findall(text) if p.lower() != plugin.lower()]
        needed = [p for p in needed if p.lower() != (source or "").lower()] + ([source] if source else [])
        if needed:
            head_now = r.files.get("RecordData.yaml")
            if head_now is None:
                with open(os.path.join(text_dir, "RecordData.yaml"), encoding="utf-8") as f:
                    head_now = f.read()
            head_new, added = add_masters(head_now, needed)
            if added:
                r.files["RecordData.yaml"] = head_new
                masters.update(p.lower() for p in added)
                r.notes.append(f"{plugin} gets {', '.join(added)} as master(s), for the book {start.book}: "
                               "the plugin now needs them to load")
    for rel, text in ours:
        if rel not in done and (read_script_quest(text) or "").upper() == quest_fk.upper():
            r.files[rel] = set_record_script(text, READ_SCRIPT, None)
            eid = _EDITORID.search(text)
            r.notes.append(f"{eid.group(1) if eid else rel}: no 'When read:' line names it now, so {READ_SCRIPT} is "
                           f"taken off it; the book's copy stays in {plugin} (remove it in xEdit if it isn't needed)")


def _list(block: str) -> list:
    """The items of a YAML list block ("Flags:\n- A\n- B\n" -> ["A", "B"]; "Flags: []" -> [])."""
    return re.findall(r"^- (.+?)\s*$", block, re.M)


def _alias_items(block: str) -> list:
    """The quest's Aliases block as one text per alias, each as its own small YAML (keys at the left)."""
    items = []
    for line in block.splitlines(keepends=True)[1:]:
        if line.startswith("- "):
            items.append("  " + line[2:])
        elif items:
            items[-1] += line
    return ["".join(x[2:] if x.startswith("  ") else x for x in item.splitlines(keepends=True)) for item in items]


def _alias_id(item_blocks: list) -> int:
    got = next((t for k, t in item_blocks if k == "ID"), "")
    m = re.search(r"ID:\s*(\d+)", got)
    return int(m.group(1)) if m else 0


def _alias_name(item_blocks: list) -> str:
    got = next((t for k, t in item_blocks if k == "Name"), "")
    return got.split(":", 1)[1].strip() if got else ""


def aliases_text(old_block: str, next_alias: int, table: list, resolve, notes: list, quest: str) -> tuple:
    """(NextAliasID, the Aliases block) with the table's aliases written over the quest's own ones of the
    same name, keeping their IDs and every part the table doesn't set; the quest's other aliases stay."""
    olds = [_blocks(x) for x in _alias_items(old_block)] if old_block else []
    by_name = {_alias_name(b).lower(): b for b in olds}
    used = [_alias_id(b) for b in olds]
    next_id = max([next_alias] + [i + 1 for i in used])
    wanted = {a.name.lower() for a in table}
    for b in olds:
        if _alias_name(b).lower() not in wanted and not _whisper_owned(_alias_name(b)):
            notes.append(f"quest {quest}: the alias {_alias_name(b)} isn't in the alias table; it stays as it is")
    out = list(olds)
    for a in table:
        b = by_name.get(a.name.lower())
        if b is None:
            b = [["ID", f"ID: {next_id}\n"]] if next_id else []
            b.append(["Name", f"Name: {a.name}\n"])
            next_id += 1
            out.append(b)
        _put(b, "Flags", "Flags:\n" + "".join(f"- {f}\n" for f in a.flags) if a.flags else "Flags: []\n",
             ALIAS_ORDER)
        for k in FILLS:
            _put(b, k, None, ALIAS_ORDER)
        if a.fill_kind == "player":
            _put(b, "ForcedReference", f"ForcedReference: {PLAYER}\n", ALIAS_ORDER)
        else:
            _put(b, "UniqueActor" if a.fill_kind == "unique" else "ForcedReference",
                 f"{'UniqueActor' if a.fill_kind == 'unique' else 'ForcedReference'}: "
                 f"{resolve(a.fill, f'the alias {a.name}: its fill')}\n", ALIAS_ORDER)
        packages = [resolve(p, f"the alias {a.name}: its package") for p in a.packages]
        _put(b, "PackageData", "PackageData:\n" + "".join(f"- {p}\n" for p in packages) if packages else None,
             ALIAS_ORDER)
        if not any(k == "VoiceTypes" for k, _ in b):
            _put(b, "VoiceTypes", "VoiceTypes: Null\n", ALIAS_ORDER)
    return next_id, _aliases_block(out)


def _aliases_block(aliases: list) -> str:
    """The quest's Aliases block from its aliases (each as _blocks gives it)."""
    text = "Aliases:\n"
    for b in aliases:
        if any(k == "ID" for k, _ in b) and _alias_id(b) == 0:
            _put(b, "ID", None, ALIAS_ORDER)     # Spriggit leaves out an ID of 0
        lines = "".join(t if t.endswith("\n") else t + "\n" for _, t in b).splitlines(keepends=True)
        text += "".join(("- " if i == 0 else "  ") + x for i, x in enumerate(lines))
    return text


def _whisper_owned(name: str) -> bool:
    """An alias the build makes for whispers and dreams (not one of the alias table's)."""
    return name == whispers.PLAYER_ALIAS or name.endswith(whispers.VOICE_SUFFIX)


def whisper_aliases(old_block: str, next_alias: int, speakers: list, names: dict) -> tuple:
    """(NextAliasID, the Aliases block) with a voice marker alias for each speaker (<Speaker>WhisperVoice):
    an XMarker the quest makes at the player when it starts, named in subtitles by its message (names:
    speaker -> the message's form key), as vanilla's DLC2PillarMiraakVoice alias is (6 Dec). The marker is
    made at the quest's alias for the player, or at a WhisperPlayer alias of its own. With no speakers,
    the aliases made for them go. The quest's other aliases stay as they are."""
    olds = [_blocks(x) for x in _alias_items(old_block)] if old_block else []
    next_id = max([next_alias] + [_alias_id(b) + 1 for b in olds])
    wanted = {whispers.voice_alias(s) for s in speakers}
    player = next((b for b in olds if not _whisper_owned(_alias_name(b)) and
                   any(k == "ForcedReference" and t.split(":", 1)[1].strip().upper() == PLAYER.upper()
                       for k, t in b)), None)
    if speakers and player is None:
        wanted.add(whispers.PLAYER_ALIAS)
    out = [b for b in olds if not _whisper_owned(_alias_name(b)) or _alias_name(b) in wanted]
    by_name = {_alias_name(b): b for b in out}

    def alias(name: str) -> list:
        nonlocal next_id
        if name not in by_name:
            by_name[name] = [["ID", f"ID: {next_id}\n"], ["Name", f"Name: {name}\n"]]
            next_id += 1
            out.append(by_name[name])
        return by_name[name]

    if speakers and player is None:
        player = alias(whispers.PLAYER_ALIAS)
        _put(player, "Flags", "Flags: []\n", ALIAS_ORDER)
        _put(player, "ForcedReference", f"ForcedReference: {PLAYER}\n", ALIAS_ORDER)
        _put(player, "VoiceTypes", "VoiceTypes: Null\n", ALIAS_ORDER)
    for s in speakers:
        b = alias(whispers.voice_alias(s))
        _put(b, "Flags", "Flags:\n- UsesStoredText\n", ALIAS_ORDER)
        for k in FILLS:
            _put(b, k, None, ALIAS_ORDER)
        _put(b, "CreateReferenceToObject", f"CreateReferenceToObject:\n  Object: {whispers.XMARKER}\n"
             f"  AliasID: {_alias_id(player)}\n", ALIAS_ORDER)
        _put(b, "DisplayName", f"DisplayName: {names[s]}\n", ALIAS_ORDER)
        if not any(k == "VoiceTypes" for k, _ in b):
            _put(b, "VoiceTypes", "VoiceTypes: Null\n", ALIAS_ORDER)
    return next_id, _aliases_block(out) if out else None


def _alias_ids(block: str) -> dict:
    """The quest's Aliases block -> {alias name: its ID}."""
    return {_alias_name(b): _alias_id(b) for b in map(_blocks, _alias_items(block))}


def _objective_targets(block: str) -> dict:
    """The quest's Objectives block -> {objective index: [(alias ID, the target's own lines)]}: each
    objective's markers as Spriggit wrote them ("  - AliasID: 4", "  - {}" for ID 0, and any conditions
    on the lines below), so a rebuild can keep what the CK set on them."""
    found = {}
    index, targets = 0, None
    for line in block.splitlines(keepends=True)[1:]:
        if line.startswith("- "):
            m = re.match(r"- Index: (\d+)", line)
            index, targets = (int(m.group(1)) if m else 0), None
        elif line.startswith("  Targets:"):
            targets = found.setdefault(index, [])
        elif targets is not None and line.startswith("  - "):
            m = re.match(r"  - AliasID: (\d+)", line)
            targets.append([int(m.group(1)) if m else 0, line])
        elif targets is not None and line.startswith("    "):
            targets[-1][1] += line
        elif line.startswith("  ") and not line.startswith("   "):
            targets = None      # the objective's next part
    return {i: [tuple(t) for t in ts] for i, ts in found.items()}


def _targets_text(stage, old: list, ids: dict, quest: str, notes: list) -> str:
    """An objective's Targets lines: the Marker column's aliases (keeping what the CK set on a marker it
    already had), or with no Marker column (stage.markers is None) the quest's own markers as they were."""
    if stage.markers is None:
        chosen = [text for _, text in old]
    else:
        by_lower = {n.lower(): i for n, i in ids.items()}
        chosen = []
        for name in stage.markers:
            if name.lower() not in by_lower:
                raise ValueError(f"quest {quest}: objective {stage.index}'s marker {name} isn't one of the "
                                 "quest's aliases: add it to the alias table (or make it in the CK)")
            alias = by_lower[name.lower()]
            kept = next((text for i, text in old if i == alias), None)
            chosen.append(kept or (f"  - AliasID: {alias}\n" if alias else "  - {}\n"))
        names = {i: n for n, i in ids.items()}
        wanted = {by_lower[n.lower()] for n in stage.markers}
        for i, _ in old:
            if i not in wanted:
                notes.append(f"quest {quest}: objective {stage.index}'s marker on the alias "
                             f"{names.get(i, f'with ID {i}')} isn't in the Marker column, so it goes")
    return "  Targets:\n" + "".join(chosen) if chosen else ""


def _quest_scripts(st, quest_id: int, quest_fk: str, scripts: dict, alias_ids: dict, said: list,
                   form_keys: dict):
    """The quest's VirtualMachineAdapter (or None): its stage fragments and the scripts they reach, the
    one of the 'When time/sleep/days:' lines and the one that says its whispers and dreams (said: those
    topics; form_keys: editor ID -> form key for their scenes). Their sources go in scripts."""
    from . import stages as stages_mod
    by_stage = {}
    for t in said:
        by_stage.setdefault(t.stage, []).append(t.editor_id)
    made = stages_mod.fragment_script(st, quest_id, by_stage)
    if not made:
        return None
    name, source, fragments = made
    scripts[name] = source
    entries = {name: []}
    watcher = stages_mod.trigger_script(st)     # 'When time/sleep/days:' lines: a script of its own on the quest
    if watcher:
        scripts[watcher[0]] = watcher[1]
        entries[watcher[0]] = []
    if said:
        player, source = whispers.script(st.quest, said)
        scripts[player] = source
        props = ["    Properties:"]
        for prop, (kind, about) in whispers.properties(st.quest, said):
            if kind == "scene":
                value = form_keys[about]
            elif kind == "alias":       # an alias is the quest's form key and the alias's ID
                value = quest_fk
            else:
                value = about           # a form of the game's own (the fades)
            props += ["    - MutagenObjectType: ScriptObjectProperty", f"      Name: {prop}", f"      Object: {value}"]
            if kind == "alias":
                props.append(f"      Alias: {alias_ids[whispers.voice_alias(about)]}")
        entries[player] = props
    lines = ["VirtualMachineAdapter:", "  Scripts:"]
    for n in sorted(entries):       # Spriggit writes them in this order
        lines += [f"  - Name: {n}"] + entries[n]
    lines += [f"  FileName: {name}", "  Fragments:"]
    for stage, fragment in fragments:
        lines += ([f"  - Stage: {stage}", "    Unknown2: 1"] if stage else ["  - Unknown2: 1"])
        lines += [f"    ScriptName: {name}", f"    FragmentName: {fragment}"]
    return "\n".join(lines) + "\n"


def quest_text(old: str, st, quest_id: int, plugin: str, scripts: dict, resolve=None, notes=None,
               said=(), form_keys=None) -> str:
    """The quest's YAML with the stage table's name, stages, journal entries, objectives and
    scripts, and (when the file has them) its type, start and aliases; everything else in it (the
    CK's other aliases, flags...) stays as it was. resolve: editor ID or form key -> form key.
    said: the quest's whispers and dreams (topics); form_keys: the form keys of their scenes and names."""
    from . import stages as stages_mod
    notes = notes if notes is not None else []
    blocks = _blocks(old)
    vmad = next((t for k, t in blocks if k == "VirtualMachineAdapter"), "")
    ours = f"QF_{st.quest}_"
    made_here = {stages_mod.trigger_script_name(st.quest), whispers.script_name(st.quest)}
    others = [n for n in re.findall(r"^  - Name: (\S+)", vmad, re.M) if not n.startswith(ours) and n not in made_here]
    if others or re.search(r"^  Aliases:", vmad, re.M):
        raise ValueError(f"quest {st.quest} has scripts the stage table doesn't make ("
                         f"{', '.join(others) or 'alias scripts'}); the build would lose them. "
                         "Take them out in the CK, or write the stages there")
    if st.name:
        _put(blocks, "Name", f"Name:\n  TargetLanguage: English\n  Value: {q(st.name)}\n")
    if st.start is not None:
        flags = _list(next((t for k, t in blocks if k == "Flags"), ""))
        flags = [f for f in flags if f not in ("StartGameEnabled", "RunOnce")]
        flags += ["StartGameEnabled"] * (st.start == "game") + ["RunOnce"] * bool(st.once)
        flags.sort(key=lambda f: QUEST_FLAGS.index(f) if f in QUEST_FLAGS else len(QUEST_FLAGS))
        _put(blocks, "Flags", "Flags:\n" + "".join(f"- {f}\n" for f in flags) if flags else None)
    if st.priority is not None:
        _put(blocks, "Priority", f"Priority: {st.priority}\n")
    if st.type is not None:
        _put(blocks, "Type", f"Type: {st.type}\n")
    out = ["Stages:"]
    for stage in st.stages:
        first = [f"- Index: {stage.index}", "  LogEntries:"] if stage.index else ["- LogEntries:"]
        flag = {"complete": "CompleteQuest", "fail": "FailQuest"}.get(stage.ends)
        entry = ["  - Flags:", f"    - {flag}"] if flag else ["  - Flags: []"]
        if stage.journal:
            entry += ["    Entry:", "      TargetLanguage: English", f"      Value: {q(stage.journal)}"]
        out += first + entry
    _put(blocks, "Stages", "\n".join(out) + "\n")
    if st.aliases is not None:      # the aliases first: the objectives' markers name them by ID
        old_next = re.search(r"\d+", next((t for k, t in blocks if k == "NextAliasID"), "0")).group(0)
        next_alias, text = aliases_text(next((t for k, t in blocks if k == "Aliases"), ""), int(old_next),
                                        st.aliases, resolve or (lambda v, what: v), notes, st.quest)
        _put(blocks, "NextAliasID", f"NextAliasID: {next_alias}\n")
        _put(blocks, "Aliases", text if st.aliases or "Aliases" in dict(blocks) else None)
    old_aliases = next((t for k, t in blocks if k == "Aliases"), "")
    if said or any(_whisper_owned(n) for n in _alias_ids(old_aliases)):     # the whispers' voice markers
        speakers = whispers.speakers(said)
        old_next = re.search(r"\d+", next((t for k, t in blocks if k == "NextAliasID"), "0")).group(0)
        next_alias, text = whisper_aliases(old_aliases, int(old_next), speakers,
                                           {s: form_keys[whispers.name_message(st.quest, s)] for s in speakers})
        _put(blocks, "NextAliasID", f"NextAliasID: {next_alias}\n")
        _put(blocks, "Aliases", text)
    ids = _alias_ids(next((t for k, t in blocks if k == "Aliases"), ""))
    _put(blocks, "VirtualMachineAdapter",
         _quest_scripts(st, quest_id, f"{quest_id:06X}:{plugin}", scripts, ids, list(said), form_keys or {}))
    old_targets = _objective_targets(next((t for k, t in blocks if k == "Objectives"), ""))
    objectives = st.objectives()
    if objectives:
        out = "Objectives:\n"
        for stage in objectives:
            out += (f"- Index: {stage.index}\n  Flags: []\n  DisplayText:\n    TargetLanguage: English\n"
                    f"    Value: {q(stage.objective)}\n"
                    + _targets_text(stage, old_targets.get(stage.index, []), ids, st.quest, notes))
        _put(blocks, "Objectives", out)
    else:
        _put(blocks, "Objectives", None)
    return "".join(t if t.endswith("\n") else t + "\n" for _, t in blocks)


def _info(form_key, previous, line, speaker_fk, quest_fk, globals_, quest, info_id, scripts) -> str:
    out = [f"FormKey: {form_key}"]
    if line.then_stage is not None:
        name = f"{quest}_TIF_{info_id:06X}"
        scripts[name] = fragment_script(name, line.then_stage)
        out += ["VirtualMachineAdapter:", "  Scripts:", f"  - Name: {name}", "  ScriptFragments:",
                "    MutagenObjectType: ScriptFragments", f"    FileName: {name}", "    OnEnd:",
                "      ExtraBindDataVersion: 1", f"      ScriptName: {name}", "      FragmentName: Fragment_0"]
    if line.flags:
        out += ["Flags:", "  Flags:"] + [f"  - {FLAG_NAMES[f]}" for f in sorted(line.flags)]
    else:
        out.append("Flags: {}")      # as the CK saves a line with none (5 Dec), so its save shows no diff
    out += [f"PreviousDialog: {previous}", "FavorLevel: None"]
    if line.voice == "vanilla":
        # A shared line (the CK's "Shared Info", DNAM): no responses of its own; the game says the
        # vanilla line's text, with its voice file from the game's archives.
        hex_id, _, master = line.vanilla.partition(":")
        out.append(f"ResponseData: {hex_id.upper()}:{master}")
    else:
        out += _responses(line)
    out.append("Conditions:")
    conds = [("GetIsIDConditionData", [f"Object: {speaker_fk}"], "=", 1)] if speaker_fk else []
    for c in line.conditions:
        if c.kind == "stage":
            conds.append(("GetStageConditionData", [f"Quest: {quest_fk}"], c.op, c.value))
        elif c.kind in ("stage done", "stage not done"):
            conds.append(("GetStageDoneConditionData", [f"Quest: {quest_fk}", f"Stage: {c.value}"], "=",
                          1 if c.kind == "stage done" else 0))
        else:
            conds.append(("GetGlobalValueConditionData", [f"Global: {globals_.get(c.what, '')}"], c.op, c.value))
    for kind, fields, op, value in conds:
        out += ["- MutagenObjectType: ConditionFloat", f"  CompareOperator: {OPS[op]}", "  Data:",
                f"    MutagenObjectType: {kind}"] + [f"    {x}" for x in fields] + [f"  ComparisonValue: {value}"]
    return "\n".join(out) + "\n"


def fragment_script(name: str, stage: int) -> str:
    """The Papyrus source of a line's fragment, in the CK's own layout (it reads these back)."""
    return (";BEGIN FRAGMENT CODE - Do not edit anything between this and the end comment\n"
            ";NEXT FRAGMENT INDEX 1\n"
            f"Scriptname {name} Extends TopicInfo Hidden\n\n"
            ";BEGIN FRAGMENT Fragment_0\n"
            "Function Fragment_0(ObjectReference akSpeakerRef)\n"
            "Actor akSpeaker = akSpeakerRef as Actor\n"
            ";BEGIN CODE\n"
            f"GetOwningQuest().SetStage({stage})\n"
            ";END CODE\n"
            "EndFunction\n"
            ";END FRAGMENT\n\n"
            ";END FRAGMENT CODE - Do not edit anything between this and the beginning comment\n")


def write(text_dir: str, result: Result) -> None:
    """Apply the plan to the text folder (a scratch copy: Spriggit builds the plugin from it)."""
    for rel in result.remove:
        path = os.path.join(text_dir, *rel.split("/"))
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.isfile(path):
            os.remove(path)
    for rel, text in result.files.items():
        path = os.path.join(text_dir, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)


class IdsError(ValueError):
    """ids.json can't be read: the message says which file and how to fix it."""


def load_ids(path: str) -> dict:
    if not os.path.isfile(path):
        return {}
    how = f"fix it, or take it back as it was with: git checkout -- \"{path}\""
    with open(path, encoding="utf-8") as f:
        try:
            ids = json.load(f)
        except json.JSONDecodeError as e:
            raise IdsError(f"{path} isn't valid JSON ({e.msg} at line {e.lineno}): {how}") from None
    if not isinstance(ids, dict):
        raise IdsError(f"{path} should be editor IDs and form IDs between {{ }}: {how}")
    return ids


def save_ids(path: str, ids: dict, apply: bool) -> bool:
    """Write ids.json (sorted, one key a line, so a pull request shows each new ID). Only with apply."""
    if not apply:
        return False
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(sorted(ids.items())), f, indent=1, ensure_ascii=False)
        f.write("\n")
    return True
