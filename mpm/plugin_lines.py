"""Every spoken line in a plugin as the Creation Kit built it, read from its Spriggit text, with the voice
type each is said in and the voice file name the game looks for: for stand-in voices (mpm stand-in).

Since 7 Dec the Main Quest's dialogue is made in the CK, not from dialogue/*.md, so the lines live in the
plugin. On 8 Dec B5's and B6's stand-ins were made by a one-off script with the voice types written in by
hand; this does what it did, and finds the voice types itself.

Who says a line (the first that applies):
1. its Speaker (a scene line can name one: Velenne's lines, B5);
2. its GetIsID conditions that must be true (== 1): the NPCs they name (Luna's motto; a vanilla scholar;
   "Scouts OR Neetrenaza OR Stands", G2);
3. the scene that says its topic: the action's actor is a quest alias, filled by a forced reference or a
   unique actor (Luna's lines in the dusk scene), by Create Reference to Object (Ulpius, C6), or by an alias
   of another quest of the plugin (External Alias Reference: Jodanya in ending C, I2). An alias
   that a script fills while the game runs (the dock song's Leader, G1) can be any of the quest's other
   actors: then every alias of the quest that is filled with an NPC (or a talking activator) is a speaker.
A line that several people say gets a voice file for each of their voice types (once for all who share
one). A line with none of these (anyone in a faction, the town's line) has no single speaker: it's skipped,
and says so. The speaker's voice type is their NPC's Voice. Someone with no body (Hermaeus Mora, F5) speaks
through a talking activator of our plugin, which has a Voice too: a GetIsID on it, or a scene alias forced
to its placed reference, makes it the speaker (only our plugin's talking activators: the masters are read
for NPCs and voice types only). Records of our plugin come from its text;
a vanilla NPC or voice type is read from its master in the game's Data folder (only the NPC_ and VTYP
groups, by seeking past the others).

Spriggit's YAML is read by hand (the kit uses no add-ons): only the few keys needed, at known places.
"""
import mmap
import os
import re
import struct
from dataclasses import dataclass

from . import dialogue_voice, plugin

TOP_KEY = re.compile(r"^([A-Za-z]+): ?(.*)$")


@dataclass
class Skipped:
    topic: str
    info: str
    text: str
    reason: str


def scalar(raw: str) -> str:
    """A YAML scalar as written by Spriggit: plain, 'single quoted' ('' is one ') or "double quoted"."""
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == "'":
        return raw[1:-1].replace("''", "'")
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        return raw[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape")
    return raw


def form_key(text: str):
    """'013ADC:Skyrim.esm' -> (0x013ADC, 'Skyrim.esm'); None for Null or anything else."""
    m = re.match(r"^([0-9A-Fa-f]{6}):(.+)$", text.strip())
    return (int(m.group(1), 16), m.group(2)) if m else None


def _top(text: str) -> dict:
    """The top-level keys of one record's YAML (no indent), as raw strings."""
    out = {}
    for line in text.splitlines():
        m = TOP_KEY.match(line)
        if m:
            out.setdefault(m.group(1), m.group(2))
    return out


def _read(path: str) -> str:
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


def _yaml_files(folder: str, sub: str):
    base = os.path.join(folder, sub)
    for root, _, files in os.walk(base):
        for name in sorted(files):
            if name.endswith(".yaml"):
                yield os.path.join(root, name)


def _items(text: str, key: str) -> list:
    """The list items (as text, indent taken off) under a top-level key, like "Responses:"."""
    lines = text.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.rstrip() == f"{key}:")
    except StopIteration:
        return []
    items, cur = [], None
    for line in lines[start + 1:]:
        if line.startswith("- "):
            cur = [line[2:]]
            items.append(cur)
        elif line.startswith("  ") and cur is not None:
            cur.append(line[2:])
        else:
            break
    return ["\n".join(i) for i in items]


def _field(item: str, key: str, indent: str = ""):
    m = re.search(rf"^{indent}{key}: ?(.*)$", item, re.M)
    return m.group(1) if m else None


# --- masters ----------------------------------------------------------------------------------------------
class Masters:
    """Reads voice types (VTYP) and NPCs' voices (NPC_ VTCK) from the masters in the game's Data folder."""

    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self._files = {}

    def _load(self, name: str):
        if name in self._files:
            return self._files[name]
        path = os.path.join(self.data_dir or "", name)
        found = None
        if self.data_dir and os.path.isfile(path):
            with open(path, "rb") as f:
                mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                found = self._scan(mm)
            finally:
                mm.close()
        self._files[name] = found
        return found

    @staticmethod
    def _scan(mm) -> dict:
        size = struct.unpack_from("<I", mm, 4)[0]
        masters = [sub[:-1].decode("cp1252") for sig, sub in plugin.subrecords(mm[24:24 + size]) if sig == b"MAST"]
        me = len(masters)
        out = {"masters": masters, "VTYP": {}, "NPC_": {}}
        i = 24 + size
        while i + 24 <= len(mm):
            gsize = struct.unpack_from("<I", mm, i + 4)[0]
            label = bytes(mm[i + 8:i + 12])
            if label in (b"VTYP", b"NPC_"):
                for at, sig, flags, formid, _ in plugin._records(mm, i + 24, i + gsize):
                    if sig != label or formid >> 24 != me:
                        continue
                    subs = dict(plugin.subrecords(plugin.record_data(mm, at)))
                    edid = subs.get(b"EDID", b"\0")[:-1].decode("cp1252", "replace")
                    if sig == b"VTYP":
                        out["VTYP"][formid & 0xFFFFFF] = edid
                    else:
                        vtck = subs.get(b"VTCK")
                        out["NPC_"][formid & 0xFFFFFF] = (edid, struct.unpack("<I", vtck)[0] if vtck else None)
            i += gsize
        return out

    def _owner(self, name: str, formid: int):
        """A FormID inside `name`'s records -> (object ID, the file it belongs to)."""
        data = self._load(name)
        index = formid >> 24
        masters = data["masters"] if data else []
        return formid & 0xFFFFFF, (masters[index] if index < len(masters) else name)

    def voice_type(self, obj: int, name: str):
        data = self._load(name)
        return data["VTYP"].get(obj) if data else None

    def npc(self, obj: int, name: str):
        """(editor ID, its voice type's editor ID or None), or None when the master or NPC isn't there."""
        data = self._load(name)
        if not data or obj not in data["NPC_"]:
            return None
        edid, vtck = data["NPC_"][obj]
        if vtck is None:
            return edid, None
        vobj, vfile = self._owner(name, vtck)
        return edid, self.voice_type(vobj, vfile)

    def has(self, name: str) -> bool:
        return self._load(name) is not None


# --- the plugin's text -------------------------------------------------------------------------------------
class PluginText:
    def _filled_by(self, fill, steps: int = 10):
        """The form that fills an alias, also through aliases of other quests. When none can be named: None for an
        alias of its own quest, (that quest, that alias) for one of another quest."""
        while isinstance(fill, tuple) and steps:
            quest, alias = fill
            further = self.quests.get(quest, ("", {}))[1].get(alias)
            if not further or further == "Null":
                return fill
            fill, steps = further, steps - 1
        return fill

    def __init__(self, folder: str):
        self.folder = folder
        self.plugin = os.path.basename(folder.rstrip("\\/"))
        self.npcs, self.voices, self.quests, self.placed, self.scene_actor = {}, {}, {}, {}, {}
        for path in _yaml_files(folder, "Npcs"):
            top = _top(_read(path))
            self.npcs[top.get("FormKey")] = (top.get("EditorID", ""), top.get("Voice", "Null"))
        # someone with no body (Hermaeus Mora, F5) speaks through a talking activator: it has a voice type too
        for path in _yaml_files(folder, "TalkingActivators"):
            top = _top(_read(path))
            self.npcs[top.get("FormKey")] = (top.get("EditorID", ""), top.get("Voice", "Null"))
        for path in _yaml_files(folder, "VoiceTypes"):
            top = _top(_read(path))
            self.voices[top.get("FormKey")] = top.get("EditorID", "")
        for path in _yaml_files(folder, "Quests"):
            text = _read(path)
            top = _top(text)
            aliases = {}
            for n, item in enumerate(_items(text, "Aliases")):
                aid = _field(item, "ID")
                fill = _field(item, "ForcedReference") or _field(item, "UniqueActor")
                # "Create Reference to Object" names the NPC the quest creates on the line under it, as its Object
                created = re.search(r"^CreateReferenceToObject:\n  Object: (.+)$", item, re.M)
                if not fill and created:
                    fill = created.group(1)
                # "External Alias Reference": whoever fills an alias of another quest (Spriggit leaves out alias 0)
                other = re.search(r"^External:\n((?:  .+\n?)+)", item, re.M)
                if not fill and other and _field(other.group(1), "Quest", "  "):
                    fill = (_field(other.group(1), "Quest", "  ").strip(), int(_field(other.group(1), "AliasID", "  ") or 0))
                aliases[int(aid) if aid is not None else 0] = fill
            self.quests[top.get("FormKey")] = (top.get("EditorID", ""), aliases)
        self.quests = {quest: (edid, {a: self._filled_by(fill) for a, fill in aliases.items()})
                       for quest, (edid, aliases) in self.quests.items()}
        for sub in ("Cells", "Worldspaces"):
            for path in _yaml_files(folder, sub):
                for m in re.finditer(r"^(\s*)- MutagenObjectType: (PlacedNpc|PlacedObject)\n((?:\1  .*\n?)+)",
                                     _read(path), re.M):
                    block = m.group(3)
                    key, base = re.search(r"^\s*FormKey: (.+)$", block, re.M), re.search(r"^\s*Base: (.+)$", block, re.M)
                    if key and base and (m.group(2) == "PlacedNpc" or base.group(1).strip() in self.npcs):
                        self.placed[key.group(1).strip()] = base.group(1).strip()     # a person, or a talking activator
        for path in _yaml_files(folder, "Scenes"):
            text = _read(path)
            quest = _top(text).get("Quest")
            for item in _items(text, "Actions"):
                topic, actor = _field(item, "Topic"), _field(item, "ActorID")
                if topic and actor is not None:
                    self.scene_actor[topic] = (quest, int(actor))

    def topics(self):
        """(topic FormKey, editor ID, quest FormKey, [(info FormKey, info text)]) for each topic."""
        base = os.path.join(self.folder, "DialogTopics")
        for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            head = os.path.join(base, name, "RecordData.yaml")
            if not os.path.isfile(head):
                continue
            top = _top(_read(head))
            infos = [(_top(t).get("FormKey"), t) for t in (_read(p) for p in _yaml_files(os.path.join(base, name), "Responses"))]
            yield top.get("FormKey"), top.get("EditorID", ""), top.get("Quest", "Null"), infos


def _responses(info: str) -> list:
    out = []
    for item in _items(info, "Responses"):
        number = _field(item, "ResponseNumber")
        text = _field(item, "Value", r"\s+")
        if text is not None:
            out.append((int(number) if number else len(out) + 1, scalar(text)))
    return out


def _speakers_by_condition(info: str) -> list:
    """The NPCs a line's GetIsID conditions say must be the speaker (== 1)."""
    out = []
    for item in _items(info, "Conditions"):
        if "GetIsIDConditionData" not in item:
            continue
        op = _field(item, "CompareOperator") or "EqualTo"
        value = _field(item, "ComparisonValue") or "0"     # Spriggit leaves out a value of 0 (the town's line, B1)
        obj = _field(item, "Object", r"\s+")
        if op == "EqualTo" and float(value) == 1 and obj:
            out.append(obj.strip())
    return out


def lines(folder: str, data_dir: str = "") -> tuple:
    """([dialogue_voice.VoiceLine], [Skipped]) for every response of the plugin's own lines."""
    text = PluginText(folder)
    masters = Masters(data_dir)

    def voice_of(npc_key: str):
        """(speaker name, voice type) or (None, why)."""
        if npc_key in text.npcs:
            edid, voice_key = text.npcs[npc_key]
            if voice_key in text.voices:
                return edid, text.voices[voice_key]
            vk = form_key(voice_key)
            if not vk:
                return None, f"{edid} has no voice type"
            if not masters.has(vk[1]):
                return None, f"{edid}'s voice type is in {vk[1]}, which isn't in the game's Data folder"
            vt = masters.voice_type(*vk)
            return (edid, vt) if vt else (None, f"{edid}'s voice type {voice_key} isn't in {vk[1]}")
        key = form_key(npc_key)
        if not key:
            return None, f"{npc_key} isn't a form"
        if key[1] == text.plugin:
            return None, f"{npc_key} isn't an NPC in the plugin's text"
        if not masters.has(key[1]):
            return None, f"the speaker {npc_key} is in {key[1]}, which isn't in the game's Data folder"
        found = masters.npc(*key)
        if not found:
            return None, f"the speaker {npc_key} isn't an NPC in {key[1]}"
        if not found[1]:
            return None, f"{found[0]} ({npc_key}) has no voice type of its own (a template?)"
        return found

    out, skipped = [], []
    for topic_key, topic_edid, quest_key, infos in text.topics():
        quest_edid = text.quests.get(quest_key, ("", {}))[0]
        for info_key, info in infos:
            key = form_key(info_key or "")
            responses = _responses(info)
            if not key or key[1] != text.plugin or not responses:
                continue
            wordless = [n for n, t in responses if not t.strip()]
            if wordless:        # a line without words (MPM_MQ_UlpiusGo, C6) needs no voice file
                skipped += [Skipped(topic_edid, info_key, "", f"response {n} has no words, so it needs no voice file")
                            for n in wordless]
                responses = [(n, t) for n, t in responses if t.strip()]
                if not responses:
                    continue
            speakers, why = _speakers(text, info, topic_key)
            voices, unknown = {}, []
            for speaker in speakers:
                name, vt = voice_of(speaker)
                if name:
                    voices.setdefault(vt, []).append(name)
                else:
                    unknown.append(vt)
            if not voices:
                skipped += [Skipped(topic_edid, info_key, t, "; ".join(unknown) or why) for _, t in responses]
                continue
            if unknown:
                skipped.append(Skipped(topic_edid, info_key, responses[0][1], "voiced for the others, but " + "; ".join(unknown)))
            for vt, names in sorted(voices.items()):
                for n, t in responses:
                    out.append(dialogue_voice.VoiceLine(" / ".join(sorted(set(names))), vt,
                                                        dialogue_voice.file_name(quest_edid, topic_edid, key[0], n),
                                                        t, "", topic_edid, "", info_key))
    return out, skipped


def _speakers(text: "PluginText", info: str, topic_key: str) -> tuple:
    """([speaker FormKey], why none) for one line, by the rules at the top."""
    speaker = (_top(info).get("Speaker") or "Null").strip()
    if speaker != "Null":
        return [speaker], ""
    by_condition = sorted(set(_speakers_by_condition(info)))
    if by_condition:
        return by_condition, ""
    if topic_key in text.scene_actor:
        scene_quest, actor = text.scene_actor[topic_key]
        aliases = text.quests.get(scene_quest, ("", {}))[1]
        fill = aliases.get(actor)
        if isinstance(fill, tuple):     # another quest's alias, that a script fills there, or that we can't follow
            quest, alias = fill
            aliases = text.quests.get(quest, ("", {}))[1]
            if alias not in aliases or isinstance(aliases[alias], tuple):
                return [], f"the scene's actor (alias {actor}) is another quest's (alias {alias} of {quest}), and nobody can be named there"
        elif fill and fill != "Null":
            return [text.placed.get(fill, fill)], ""
        cast = [text.placed.get(f, f) for a, f in sorted(aliases.items()) if f and f != "Null" and not isinstance(f, tuple)]
        if cast:        # filled by a script while the game runs: by one of the quest's actors
            return cast, ""
        return [], f"the scene's actor (alias {actor}) has no forced reference, unique actor or created reference"
    return [], "no single speaker (no Speaker, no GetIsID, no scene): a line for many, e.g. a whole town"
