"""The voice files for the dialogue written as text (mpm/dialogue.py): their names and a recording list.

The game finds a line's voice at Sound\\Voice\\<plugin>\\<voice type>\\<name>.fuz, one file per response.
The CK names it from the quest's and the topic's editor IDs, the line's form ID and the response number:

    <quest>_<topic>_<form ID, 8 hex digits>_<response>

Quest and topic together get 25 letters at most: when they are longer, the quest is cut to 10 and
the topic to what's left (25 minus the quest's length). Found on 5 Dec from the game itself:
Skyrim.esm's lines against the names in Skyrim - Voices_en0.bsa, 34,334 of 34,818 names; the rest
belong to lines Bethesda deleted or renamed after recording.

The form ID part is the object ID alone (no load order), for a light plugin too: seen in the game
on 6 Dec, when Moth Priest - Main Quest.esp (light, slot FE) played its line from
MPM_MQ_Que_MPM_MQ_LunaBook_00000D6B_1.fuz, with Luna's lips moving.
"""
from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass

from . import bsa, whispers
from .dialogue_build import line_keys

NAME_BUDGET = 25    # letters for quest + topic in a voice file's name
QUEST_CUT = 10

# At the top of each speaker's page, for a voice actor. mpm voice turns any .wav into mono 44.1 kHz
# 16-bit itself; recording that way from the start just means nothing is lost on the way.
HOW_TO_RECORD = [
    "## How to record",
    "",
    "- One .wav file per line, named as written under the line: mono, 44.1 kHz, 16-bit.",
    "- A quiet room, with about half a second of silence before and after the line.",
    "- No music, no reverb and no pitch effects: the game adds its own. Light noise removal is fine.",
    "- The words in brackets after a line say how to say it; they aren't spoken.",
]


@dataclass
class VoiceLine:
    speaker: str
    voice_type: str
    file: str        # the name without .fuz/.wav
    text: str
    note: str
    topic: str       # the topic's editor ID
    prompt: str      # what the player said before it
    where: str       # file:line in the dialogue text
    voice: str = "actor"   # "actor" or "ai" (dialogue.VOICES); a vanilla line has no file of its own
    outside: str = ""      # "whisper" or "dream": said outside a conversation (mpm/whispers.py)
    stage: int | None = None   # for those: the stage it is said at
    heading: str = ""      # the topic as the text names it, when the line has a scene topic of its own


def file_name(quest: str, topic: str, object_id: int, response: int) -> str:
    q = quest[:QUEST_CUT] if len(quest) + len(topic) > NAME_BUDGET else quest
    return f"{q}_{topic[:NAME_BUDGET - len(q)]}_{object_id & 0xFFFFFF:08X}_{response}"


def voice_lines(dialogues: list, ids: dict) -> tuple[list, list]:
    """Every response that needs a voice file in the mod, in the text's order, and the lines that have
    no form ID yet. A line with 'voice: vanilla' plays the game's own file, so it isn't listed."""
    out, errors = [], []
    for d in dialogues:
        for t in d.topics:
            for i, (line, key) in enumerate(line_keys(t)):
                if line.voice == "vanilla":
                    continue
                where = f"{d.file}:{line.line}"
                if key not in ids:
                    errors.append(f"{where}: this line has no form ID yet: run 'mpm dialogue build --apply' first")
                    continue
                speaker = d.speakers[line.speaker]
                # a whisper's or dream's line is said by a scene topic of its own (mpm/whispers.py)
                topic = whispers.line_topic(t.editor_id, i) if t.outside else t.editor_id
                for n, resp in enumerate(line.responses, 1):
                    out.append(VoiceLine(line.speaker, speaker.voice_type,
                                         file_name(d.quest, topic, int(ids[key], 16), n),
                                         resp.text, resp.note, topic, t.prompt, where, line.voice,
                                         t.outside, t.stage, t.editor_id if topic != t.editor_id else ""))
    return out, errors


def game_path(plugin: str, line: VoiceLine) -> str:
    """Where the game looks for the line, inside the mod's folder."""
    return os.path.join("Sound", "Voice", plugin, line.voice_type, line.file + ".fuz")


PAGE_NAMES = 3          # names in a page's file name; a line many can say names the first three "and N more"
LONGEST_PAGE_NAME = 100


def page_name(speaker: str) -> str:
    """The file name of a speaker's page. A line several people can say has the speaker "A / B / C", and Windows
    takes no / or \\ : * ? " < > | in a file name, so "A / B / C" becomes "A, B, C.md" and the rest become -.
    A line many can say is named after the first three ("A, B, C and 9 more.md"), so the name stays short."""
    names = speaker.split(" / ")
    name = ", ".join(names[:PAGE_NAMES]) + (f" and {len(names) - PAGE_NAMES} more" if len(names) > PAGE_NAMES else "")
    name = "".join("-" if c in '<>:"/\\|?*' else c for c in name)[:LONGEST_PAGE_NAME].rstrip(" .")
    return (name or "-") + ".md"


def _pages(speakers: list) -> dict:
    """Each speaker's page name. Two speakers whose names come out the same ("A / B" and "A, B") get
    "(2)" and so on, so no page writes over another (Windows doesn't tell upper and lower case apart)."""
    pages, taken = {}, set()
    for s in speakers:
        name, n = page_name(s), 1
        while name.lower() in taken:
            n += 1
            name = page_name(s)[:-3] + f" ({n}).md"
        taken.add(name.lower())
        pages[s] = name
    return pages


def write_script(out_dir: str, lines: list, force: bool = False) -> list:
    """lines.csv (what mpm voice reads: voicetype, file, text, plus speaker, note and voice) with every
    line, and a page per speaker with the lines an actor records ('voice: ai' lines aren't on it).
    Refuses to replace them without force. Returns the files written."""
    speakers = sorted({x.speaker for x in lines if x.voice == "actor"})
    pages = _pages(speakers)
    targets = [os.path.join(out_dir, "lines.csv")] + [os.path.join(out_dir, pages[s]) for s in speakers]
    there = [t for t in targets if os.path.exists(t)]
    if there and not force:
        raise FileExistsError(f"{there[0]} is there already (add --force to replace it)")
    os.makedirs(out_dir, exist_ok=True)
    with open(targets[0], "w", encoding="utf-8-sig", newline="") as f:   # utf-8-sig: Excel opens it right
        w = csv.writer(f)
        w.writerow(["voicetype", "file", "text", "speaker", "note", "voice"])
        for x in lines:
            w.writerow([x.voice_type, x.file, x.text, x.speaker, x.note, x.voice])
    for s in speakers:
        mine = [x for x in lines if x.speaker == s and x.voice == "actor"]
        page = [f"# {s}: lines to record", "",
                f"Voice type {mine[0].voice_type}. Save each recording as the .wav named under it, in the "
                "recordings folder next to lines.csv; then `mpm voice` makes the game's files.", "",
                *HOW_TO_RECORD, "",
                f"{len(mine)} line{'s' if len(mine) != 1 else ''}, numbered so you can say which one "
                "(\"line 4, take 2\").", ""]
        topic = None
        for n, x in enumerate(mine, 1):
            if (x.heading or x.topic) != topic:
                topic = x.heading or x.topic
                if x.outside == "whisper":
                    said = f"(a whisper: said in the player's head at stage {x.stage})"
                elif x.outside == "dream":
                    said = f"(a dream: said on a black screen at stage {x.stage})"
                elif x.prompt:
                    said = f"> Player: {x.prompt}"
                else:
                    said = f"(greeting: said when the player starts talking to {s})"
                page += [f"## {topic}", "", said, ""]
            page += [f"**{n}.** {x.text}" + (f" ({x.note})" if x.note else ""),
                     f"`{x.voice_type}\\{x.file}.wav`", ""]
        with open(os.path.join(out_dir, pages[s]), "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(page))
    return targets


_ID_IN_NAME = re.compile(r"_([0-9a-f]{8})_\d+\.fuz$", re.I)


def vanilla_voices(data_dir: str, master: str) -> set:
    """(voice type, object ID) of every voice file a master's lines have, from the game's voice archives
    (any "... Voices ...bsa": Skyrim SE keeps Skyrim.esm's and the DLCs' voices in Skyrim - Voices_en0.bsa),
    the master's own archive (a mod's X.esp in X.bsa) and loose files in Data\\Sound\\Voice.
    Read from the file names, which end in the line's object ID (see file_name), so the master
    itself needn't be read. Lower-case voice types."""
    stem = os.path.splitext(master)[0].lower()
    prefix = f"sound\\voice\\{master.lower()}\\"
    names = []
    for n in (sorted(os.listdir(data_dir)) if os.path.isdir(data_dir) else []):
        low = n.lower()
        if low.endswith(".bsa") and (low == stem + ".bsa" or "voices" in low):
            names += bsa.names(os.path.join(data_dir, n))
    loose = _folder(data_dir, "Sound", "Voice", master)
    if os.path.isdir(loose):
        for top, _, files in os.walk(loose):
            names += [prefix + os.path.relpath(os.path.join(top, f), loose) for f in files]
    have = set()
    for name in names:
        low = name.replace("/", "\\").lower()
        if not low.startswith(prefix):
            continue
        parts = low[len(prefix):].split("\\")
        m = _ID_IN_NAME.search(parts[-1])
        if len(parts) == 2 and m:
            have.add((parts[0], int(m.group(1), 16) & 0xFFFFFF))
    return have


def check_vanilla(dialogues: list, data_dir: str) -> list:
    """'voice: vanilla' lines whose speaker's voice type has no voice file for that vanilla line in the
    game: the game would say it silently (with its subtitle). One text per such line."""
    found, out = {}, []
    for d in dialogues:
        for t in d.topics:
            for line in t.lines:
                if line.voice != "vanilla" or line.speaker not in d.speakers:
                    continue
                hex_id, _, master = line.vanilla.partition(":")
                if master.lower() not in found:
                    found[master.lower()] = vanilla_voices(data_dir, master)
                voice_type = d.speakers[line.speaker].voice_type
                if (voice_type.lower(), int(hex_id, 16)) not in found[master.lower()]:
                    out.append(f"{d.file}:{line.line}: {line.vanilla} has no voice file for {line.speaker}'s "
                               f"voice type {voice_type} in the game: the line would be silent. Pick a line "
                               f"that {voice_type} says (xEdit's Referenced By, or the names in the game's "
                               "voice archive)")
    return out


def _folder(base: str, *names: str) -> str:
    """base/names..., each folder found whatever its case (Windows doesn't care, Linux does)."""
    path = base
    for name in names:
        found = [n for n in os.listdir(path) if n.lower() == name.lower()] if os.path.isdir(path) else []
        path = os.path.join(path, found[0] if found else name)
    return path


def compare(mod_dir: str, plugin: str, lines: list) -> tuple[list, list]:
    """(lines whose .fuz isn't in the mod, .fuz files in the plugin's voice folder no line uses).
    Case doesn't matter, as in the game."""
    root = _folder(mod_dir, "Sound", "Voice", plugin)
    have = {}
    if os.path.isdir(root):
        for top, dirs, files in os.walk(root):
            for name in files:
                if name.lower().endswith(".fuz"):
                    rel = os.path.relpath(os.path.join(top, name), root)
                    have[rel.lower()] = rel
    wanted = {os.path.join(x.voice_type, x.file + ".fuz").lower() for x in lines}
    missing = [x for x in lines if os.path.join(x.voice_type, x.file + ".fuz").lower() not in have]
    unused = sorted(rel for low, rel in have.items() if low not in wanted)
    return missing, unused
