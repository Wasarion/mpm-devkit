"""mpm quest-doctor: why a quest is stuck, won't start or shows no objective.

It puts two things side by side:
- what the plugin says, read from its Spriggit text (<mod>/source/spriggit/<plugin>/): the quest's stages,
  objectives and their markers (target aliases), aliases and how each fills, its scenes (phases, actions,
  who says each line), and what starts it (Start Game Enabled, a Story Manager event, a script property
  of another record that points at the quest, as our books' "set stage on read" scripts do);
- what the running game says, through DevBench (mpm/ingame.py): running or completed, the stage, the stages
  done, the objectives shown, whether each alias is filled and with whom, whether each scene plays and which
  actions are done, and for each actor in an alias: sitting, in dialogue with the player, in combat,
  disabled, dead, loaded, and the package they run.
Then it says what is most likely wrong, first. The first case it knows is B5's stall (8 Dec): the dusk scene
ran, its first line waited, and Luna, who says it, sat in furniture: a seated actor whose package lets her
sit doesn't start a scene line. What may be nothing ("worth a look") and the stage that comes next are shown
under their own headings: they aren't something wrong. When the game can't read the quest at all (its plugin
is off in Mod Dev), that is said as what's wrong, never "nothing found wrong".

It only reads. The game is asked with Papyrus functions that only read (Quest.IsRunning, GetStageDone,
IsObjectiveDisplayed, Scene.IsPlaying, IsActionComplete, Actor.GetSitState...), DevBench's inspect, and the
console's `sqv <quest>` (ShowQuestVars: it prints the quest's aliases and who fills them; Papyrus has no way
to reach an alias from outside the quest). Nothing is set, started, stopped or saved. The one file it writes
is its own note: what the console answered to sqv, as builds\\quest-doctor\\sqv <quest>.txt (the latest answer
replaces the one before).

What can't be read: the phase a scene is in (Papyrus has no function for it): the phase that waits is worked
out from the actions done; and how `sqv` writes its lines is the game's own (seen on 14 Dec 2026, see
mpm/sqv.py): an alias whose line can't be found or read is said to be "can't tell". The lines are read by
mpm/sqv.py (the same reader as the snapshots'), and the raw lines are kept so what it answered can be seen.
Seen in the game on 14 Dec 2026, on MPM_MQ_Quest at stage 30: running, stage 30, stages done 30, objective 30
shown, all 19 aliases as sqv had them (15 filled, 4 empty), "Nothing found wrong.", exit code 0.

Ideas from the quest-doctor skill of WingedGuardian's skyrim-ai-assistant-toolkit (v4.5.0, MIT License,
https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit): compare what the plugins define with what the
running game reports, and sort a stuck quest into "never starts", "stuck on a stage", "no objective shown"
and "completed". Only the ideas: the code is our own, and nothing of its GPL parts is used.
"""
import contextlib
import io
import os
import re
from dataclasses import dataclass, field

from . import ingame, sqv
from . import plugin_lines as text_of

SITTING = {2: "about to sit down", 3: "sitting (furniture)", 4: "getting up from furniture"}


# --- what the plugin says ----------------------------------------------------------------------------------
@dataclass
class Stage:
    index: int
    log: str            # its first journal entry, or ""
    completes: bool     # an entry with Complete Quest


@dataclass
class Objective:
    index: int
    text: str
    targets: list       # alias IDs (Spriggit leaves out 0: "- {}"); None for one with no alias (-1 in the file; none seen yet)


@dataclass
class Alias:
    id: int
    name: str
    kind: str           # "reference" or "location"
    flags: list
    fill: str           # forced reference, unique actor, created, location, conditions, nothing
    forced: str = ""    # the form key it fills with, when forced/unique/created
    packages: list = field(default_factory=list)


@dataclass
class Action:
    index: int
    kind: str           # Dialogue, Package, Timer, ...
    actor: int          # the alias ID
    start: int          # phases, counted from 0 (the CK shows them from 1)
    end: int
    name: str
    topic: str
    line: str           # the first response of its topic, or ""


@dataclass
class Scene:
    edid: str
    key: str
    phases: int
    actions: list
    actor_flags: dict   # alias ID -> behaviour flags (DialoguePause, DeathEnd...)


@dataclass
class Quest:
    key: str
    edid: str
    name: str
    flags: list
    kind: str
    event: str
    stages: list
    objectives: list
    aliases: dict       # ID -> Alias
    scenes: list = field(default_factory=list)
    started_by: list = field(default_factory=list)
    stage_setters: dict = field(default_factory=dict)       # stage -> [where it is set]
    objective_shown_by: dict = field(default_factory=dict)  # objective -> [script files]


def _list_under(item: str, key: str) -> list:
    """The "- x" lines right under "key:" (at the item's own indent)."""
    out, on = [], False
    for line in item.splitlines():
        if line.rstrip() == f"{key}:":
            on = True
            continue
        if on:
            if line.startswith("- "):
                out.append(line[2:].strip())
            elif not line.startswith("  "):
                break
    return out


def _int(raw, default=0) -> int:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return default


def _value(item: str) -> str:
    m = re.search(r"^\s*Value: (.*)$", item, re.M)
    return text_of.scalar(m.group(1)) if m else ""


def _alias(item: str) -> Alias:
    aid = _int(text_of._field(item, "ID"))
    name = text_of.scalar(text_of._field(item, "Name") or "")
    kind = "location" if (text_of._field(item, "Type") or "").strip() == "Location" else "reference"
    flags = _list_under(item, "Flags")
    forced = (text_of._field(item, "ForcedReference") or "").strip()
    unique = (text_of._field(item, "UniqueActor") or "").strip()
    created = re.search(r"^CreateReferenceToObject:\n  Object: (.+)$", item, re.M)
    specific = (text_of._field(item, "SpecificLocation") or "").strip()
    if forced and forced != "Null":
        fill, what = "forced reference", forced
    elif unique and unique != "Null":
        fill, what = "unique actor", unique
    elif created:
        fill, what = "created", created.group(1).strip()
    elif specific and specific != "Null":
        fill, what = "location", specific
    elif re.search(r"^(Conditions|Location|FindMatchingRefFromEvent|External):", item, re.M):
        fill, what = "conditions", ""
    else:
        fill, what = "nothing", ""
    return Alias(aid, name, kind, flags, fill, what, _list_under(item, "PackageData"))


def _topic_lines(folder: str) -> dict:
    """topic form key -> the text of its first response."""
    out = {}
    try:
        topics = list(text_of.PluginText(folder).topics())
    except OSError:
        return out
    for key, _, _, infos in topics:
        for _, info in infos:
            responses = text_of._responses(info)
            if responses:
                out[key] = responses[0][1]
                break
    return out


def _scenes(folder: str, quest_key: str, lines: dict) -> list:
    out = []
    for path in text_of._yaml_files(folder, "Scenes"):
        text = text_of._read(path)
        top = text_of._top(text)
        if top.get("Quest", "").strip() != quest_key:
            continue
        actions = []
        for item in text_of._items(text, "Actions"):
            start = _int(text_of._field(item, "StartPhase"))
            topic = (text_of._field(item, "Topic") or "").strip()
            actions.append(Action(_int(text_of._field(item, "Index")), (text_of._field(item, "Type") or "Dialogue").strip(),
                                  _int(text_of._field(item, "ActorID")), start, _int(text_of._field(item, "EndPhase"), start),
                                  text_of.scalar(text_of._field(item, "Name") or ""), topic, lines.get(topic, "")))
        flags = {_int(text_of._field(item, "ID")): _list_under(item, "BehaviorFlags") for item in text_of._items(text, "Actors")}
        out.append(Scene(top.get("EditorID", "").strip(), top.get("FormKey", "").strip(),
                         len(text_of._items(text, "Phases")), actions, flags))
    return sorted(out, key=lambda s: s.edid)


def _rel(folder: str, path: str) -> str:
    return os.path.relpath(path, folder).replace("\\", "/")


def _short(path_rel: str) -> str:
    """Books/MPM_TQ_Book - 000830_Test Quest.esp.yaml -> Books/MPM_TQ_Book; a cell's RecordData.yaml (where its
    placed references are) -> "a placed reference in <the cell>"."""
    parts = path_rel.split("/")
    if parts[-1] == "RecordData.yaml" and len(parts) > 1:
        cell = parts[-2].split(" - ")[0]
        return f"a placed reference in {cell}" if parts[0] in ("Cells", "Worldspaces") else f"{parts[0]}/{cell}"
    return parts[0] + "/" + parts[-1].split(" - ")[0].removesuffix(".yaml") if len(parts) > 1 else parts[0]


def _record_links(folder: str, quest: Quest, own_file: str) -> None:
    """Other records' script properties that point at the quest (they may start it or set its stages),
    and int properties named like a stage (a stage they set: our books' myStage)."""
    key = re.escape(quest.key)
    points = re.compile(rf"^( *)- MutagenObjectType: ScriptObjectProperty\n\s+Name: (\S+)\n\s+Object: {key}[ \t]*(?:\n(?!\1  Alias:)|\Z)", re.M)
    stage_prop = re.compile(r"^\s+Name: (\w*[Ss]tage\w*)\n\s+Data: (\d+)$", re.M)
    for path in text_of._yaml_files(folder, ""):
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(own_file)):
            continue
        text = text_of._read(path)
        found = points.findall(text)
        if not found:
            continue
        rel = _short(_rel(folder, path))
        for _, prop in found:
            quest.started_by.append(f"{rel} (script property {prop})")
        for prop, stage in stage_prop.findall(text):
            quest.stage_setters.setdefault(int(stage), []).append(f"{rel} ({prop} = {stage})")


def _script_links(quest: Quest, script_dirs: list) -> None:
    """SetStage(N) and SetObjectiveDisplayed(N) written with a plain number in the mod's .psc sources."""
    set_stage = re.compile(r"SetStage\(\s*(\d+)\s*\)")
    shown = re.compile(r"SetObjectiveDisplayed\(\s*(\d+)\s*(?:,\s*(?:True|1)\s*)?\)", re.I)
    for folder in script_dirs:
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            if not name.lower().endswith(".psc"):
                continue
            with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
                code = "\n".join(line.split(";")[0] for line in f.read().splitlines())
            for n in sorted({int(x) for x in set_stage.findall(code)}):
                quest.stage_setters.setdefault(n, []).append(name)
            for n in sorted({int(x) for x in shown.findall(code)}):
                quest.objective_shown_by.setdefault(n, []).append(name)


def read_quests(folder: str, script_dirs: list = ()) -> dict:
    """editor ID -> Quest, for every quest in a plugin's Spriggit text."""
    lines = _topic_lines(folder)
    out = {}
    for path in text_of._yaml_files(folder, "Quests"):
        text = text_of._read(path)
        top = text_of._top(text)
        name_m = re.search(r"^Name:\n(?:  .*\n)*?  Value: (.*)$", text, re.M)
        stages = []
        for item in text_of._items(text, "Stages"):
            stages.append(Stage(_int(text_of._field(item, "Index")), _value(item), "CompleteQuest" in item))
        objectives = []
        for item in text_of._items(text, "Objectives"):
            targets = []
            for t in _list_under(item, "Targets"):
                m = re.search(r"^AliasID: (-?\d+)", t, re.M)
                alias = int(m.group(1)) if m else 0
                targets.append(alias if alias >= 0 else None)
            objectives.append(Objective(_int(text_of._field(item, "Index")), _value(item), targets))
        aliases = {}
        for item in text_of._items(text, "Aliases"):
            a = _alias(item)
            aliases[a.id] = a
        q = Quest(top.get("FormKey", "").strip(), top.get("EditorID", "").strip(),
                  text_of.scalar(name_m.group(1)) if name_m else "", _list_under(text, "Flags"),
                  top.get("Type", "").strip(), top.get("Event", "").strip(),
                  sorted(stages, key=lambda s: s.index), sorted(objectives, key=lambda o: o.index), aliases)
        q.scenes = _scenes(folder, q.key, lines)
        if "StartGameEnabled" in q.flags:
            q.started_by.insert(0, "it starts with the game (Start Game Enabled)")
        if q.event and q.event not in ("Null", "None"):
            q.started_by.insert(0, f"the Story Manager starts it on the event {q.event} (a quest node must point at it)")
        _record_links(folder, q, path)
        _script_links(q, list(script_dirs))
        out[q.edid] = q
    return out


def choose(quests: dict, wanted: str = ""):
    """(the quest, a note), or raises LookupError with why (no such quest, or several to choose from)."""
    if wanted:
        for edid, q in quests.items():
            if edid.lower() == wanted.lower():
                return q, ""
        raise LookupError(f"the plugin has no quest '{wanted}'; its quests: " + ", ".join(sorted(quests)))
    if len(quests) == 1:
        return next(iter(quests.values())), ""
    staged = [q for q in quests.values() if q.stages]
    # helper quests can have stages too; objectives belong to a quest the player follows in the journal
    followed = [q for q in staged if q.objectives]
    for found, what in ((staged, "stages"), (followed, "stages and objectives")):
        if len(found) == 1:
            return found[0], f"(the plugin's only quest with {what}; the others: " + \
                ", ".join(sorted(e for e in quests if e != found[0].edid)) + "; pick one with --quest)"
    raise LookupError("the plugin has several quests: say which with --quest (" + ", ".join(sorted(quests)) + ")")


# --- showing what the plugin says ---------------------------------------------------------------------------
def _alias_name(q: Quest, aid) -> str:
    a = q.aliases.get(aid)
    return f"alias {aid} {a.name}" if a else f"alias {aid} (not in the quest)"


def _fill_words(a: Alias) -> str:
    if a.fill == "created":
        return f"created from {a.forced}"
    if a.fill in ("forced reference", "unique actor", "location"):
        return f"{a.fill} {a.forced}"
    return {"conditions": "found by its conditions", "nothing": "filled by a script, or nothing"}[a.fill]


def _starts(q: Quest) -> str:
    """What may start the quest: its own flags or event, and the records whose scripts point at it (a script
    that sets a stage of a quest that isn't running starts it)."""
    own = [s for s in q.started_by if s.startswith(("it starts", "the Story Manager"))]
    records = [s for s in q.started_by if s not in own]
    if records:
        own.append("a script on " + ", ".join(records) + " that points at the quest (setting a stage starts it)")
    return "; ".join(own)


def print_plugin(q: Quest) -> None:
    print(f"{q.edid}" + (f' "{q.name}"' if q.name else "") + f" ({q.key})")
    print("What the plugin says")
    flags = ", ".join("Run Once" if f == "RunOnce" else f for f in q.flags) or "none"
    print(f"  Flags: {flags}" + (f"; type {q.kind}" if q.kind else ""))
    print("  What starts it: " + (_starts(q) if q.started_by else
                                  "nothing in the plugin text (a script elsewhere, or the console, must start it)"))
    if q.stages:
        print("  Stages:")
        for s in q.stages:
            words = (s.log[:90] + ("..." if len(s.log) > 90 else "")) if s.log else ""
            setters = q.stage_setters.get(s.index)
            print(f"    {s.index:>4}" + (" (completes the quest)" if s.completes else "") + (f"  {words}" if words else "")
                  + (f"  [set in: {', '.join(setters)}]" if setters else ""))
    if q.objectives:
        print("  Objectives:")
        for o in q.objectives:
            if not o.targets:
                marker = "no target (no marker)"
            else:
                marker = ", ".join("a target with no alias (no marker)" if t is None else f"marker on {_alias_name(q, t)}"
                                   for t in o.targets)
            print(f"    {o.index:>4}  {o.text}  -> {marker}")
    if q.aliases:
        print("  Aliases:")
        for a in sorted(q.aliases.values(), key=lambda a: a.id):
            flags = f" [{', '.join(a.flags)}]" if a.flags else ""
            print(f"    {a.id:>4}  {a.name} ({a.kind}): {_fill_words(a)}{flags}")
    for sc in q.scenes:
        print(f"  Scene {sc.edid}: {sc.phases} phase" + ("" if sc.phases == 1 else "s"))
        for act in sorted(sc.actions, key=lambda x: (x.start, x.index)):
            phases = f"phase {act.start + 1}" + (f"-{act.end + 1}" if act.end != act.start else "")
            what = f' says "{act.line}"' if act.line else (f" ({act.name})" if act.name else "")
            print(f"    action {act.index} ({act.kind}, {phases}): {_alias_name(q, act.actor)}{what}")


# --- what the game says --------------------------------------------------------------------------------------
UNREAD = object()


@dataclass
class ActorState:
    ref: str
    name: str = ""
    cell: str = ""
    sit: object = UNREAD
    dialogue: object = UNREAD
    combat: object = UNREAD
    disabled: object = UNREAD
    dead: object = UNREAD
    loaded: object = UNREAD
    package: object = UNREAD

    def words(self) -> str:
        out = []
        if self.dead is True:
            out.append("dead")
        if self.disabled is True:
            out.append("disabled")
        if self.loaded is False:
            out.append("not loaded (far from the player)")
        if self.sit in SITTING:
            out.append(SITTING[self.sit])
        if self.dialogue is True:
            out.append("in dialogue with the player")
        if self.combat is True:
            out.append("in combat")
        if not out:
            out.append("standing, free")
        if isinstance(self.package, str):
            out.append(f"package {self.package}")
        unread = [k for k in ("sit", "dialogue", "combat", "disabled", "dead", "package") if getattr(self, k) is UNREAD]
        if unread:
            out.append("couldn't read: " + ", ".join(unread))
        return ", ".join(out)


@dataclass
class Live:
    running: object = UNREAD
    completed: object = UNREAD
    stage: object = UNREAD
    done: set = field(default_factory=set)
    objectives: dict = field(default_factory=dict)      # index -> (shown, completed)
    aliases: dict = field(default_factory=dict)         # ID -> ("filled", ref) | ("empty", None) | ("unknown", None)
    scenes: dict = field(default_factory=dict)          # edid -> (playing, {actions done})
    actors: dict = field(default_factory=dict)          # alias ID -> ActorState
    unread: list = field(default_factory=list)
    sqv: object = None                                  # DevBench's answer to sqv (its "lines"); None: none came
    said: dict = field(default_factory=dict)            # alias ID -> what sqv wrote, for a line we can't read


def _only(kind, value):
    """value when it is of the kind asked for (bool: yes or no; int: a number), else UNREAD. DevBench
    answering with nothing (None) about a quest the game doesn't have means "couldn't read", not "no"."""
    if isinstance(value, bool) and kind is not bool:
        return UNREAD
    return value if isinstance(value, kind) else UNREAD


class Reader:
    def __init__(self, db):
        self.db = db
        self.unread = []

    def call(self, script: str, function: str, form: str, *args):
        options = {"action": "call", "script": script, "function": function, "self": {"form": form}}
        if args:
            options["args"] = list(args)
        try:
            return self.db.tool("papyrus", options).get("returned")
        except ingame.Failed as e:
            self.unread.append(f"{script}.{function} on {form}: {e}")
            return UNREAD


def _fill(alias) -> tuple:
    """An alias as mpm/sqv.py read it (None: not in sqv's lines) as ("filled", "0x...") or (state, None)."""
    if alias is None:
        return sqv.UNKNOWN, None
    return alias.state, alias.form_id or None


def alias_fill(lines: list, name: str) -> tuple:
    """From the console's sqv lines: ("filled", "0x..."), ("empty", None) or ("unknown", None) for an alias.
    The lines are read by mpm/sqv.py: the alias's own line ("Name -> who") decides. A form ID after the arrow
    (8 hex digits) is the reference that fills it; only "NONE" there means empty; anything else: unknown."""
    return _fill(sqv.find(sqv.read_aliases(lines), name))


def _actor(r: Reader, ref: str):
    """An ActorState for the reference, or None when it isn't an actor (a marker, a letter)."""
    try:
        seen = r.db.tool("inspect", {"kind": "refs", "formId": ref})
    except ingame.Failed as e:
        r.unread.append(f"inspect refs {ref}: {e}")
        seen = {}
    info = seen.get("actor") if isinstance(seen, dict) else None
    if seen and not isinstance(info, dict) and seen.get("formType") != "Actor":
        return None
    a = ActorState(ref, str(seen.get("name") or ""), str(seen.get("cell") or ""))
    if isinstance(info, dict):
        a.loaded = info.get("loaded3D", UNREAD)
    a.sit = r.call("Actor", "GetSitState", ref)
    a.dialogue = r.call("ObjectReference", "IsInDialogueWithPlayer", ref)
    a.combat = r.call("Actor", "IsInCombat", ref)
    a.disabled = r.call("ObjectReference", "IsDisabled", ref)
    a.dead = r.call("Actor", "IsDead", ref)
    package = r.call("Actor", "GetCurrentPackage", ref)
    if isinstance(package, dict):
        a.package = package.get("editorId") or package.get("formId") or "a package"
    elif package is None:
        a.package = "none"
    return a


def read_live(db, q: Quest) -> Live:
    r = Reader(db)
    live = Live()
    live.running = _only(bool, r.call("Quest", "IsRunning", q.edid))
    live.completed = _only(bool, r.call("Quest", "IsCompleted", q.edid))
    live.stage = _only(int, r.call("Quest", "GetStage", q.edid))
    live.done = {s.index for s in q.stages if r.call("Quest", "GetStageDone", q.edid, s.index) is True}
    for o in q.objectives:
        live.objectives[o.index] = (r.call("Quest", "IsObjectiveDisplayed", q.edid, o.index),
                                    r.call("Quest", "IsObjectiveCompleted", q.edid, o.index))
    try:
        live.sqv = db.tool("console", {"command": f"sqv {q.edid}", "capture": True})
    except ingame.Failed as e:
        r.unread.append(f"console sqv {q.edid}: {e}")
    found = sqv.read_aliases(live.sqv)
    for aid, a in q.aliases.items():
        alias = sqv.find(found, a.name)
        live.aliases[aid] = _fill(alias)
        if alias and alias.state == sqv.UNKNOWN and alias.text:
            live.said[aid] = alias.text
    for sc in q.scenes:
        playing = _only(bool, r.call("Scene", "IsPlaying", sc.edid))
        done = {act.index for act in sc.actions if playing is True and r.call("Scene", "IsActionComplete", sc.edid, act.index) is True}
        live.scenes[sc.edid] = (playing, done)
    for aid, (state, ref) in live.aliases.items():
        if state == "filled" and q.aliases[aid].kind == "reference":
            actor = _actor(r, ref)
            if actor:
                live.actors[aid] = actor
    live.unread = r.unread
    return live


def _yes(v) -> str:
    return "can't tell" if v is UNREAD else ("yes" if v else "no")


def print_live(q: Quest, live: Live, raw_path: str = "") -> None:
    """raw_path: where sqv's raw lines were kept (run does that), to point at when no alias could be read from them."""
    print("In the game")
    print(f"  Running: {_yes(live.running)}; completed: {_yes(live.completed)}; stage: "
          + ("can't tell" if live.stage is UNREAD else str(live.stage)))
    print("  Stages done: " + (", ".join(map(str, sorted(live.done))) or "none"))
    shown = [f"{i}" + (" (completed)" if c is True else "") for i, (s, c) in sorted(live.objectives.items()) if s is True]
    print("  Objectives shown: " + (", ".join(shown) or "none"))
    for aid, (state, ref) in sorted(live.aliases.items()):
        a = q.aliases[aid]
        if state == "filled":
            actor = live.actors.get(aid)
            who = f"{actor.name or ref} ({ref})" if actor else ref
            print(f"  Alias {aid} {a.name}: {who}" + (f": {actor.words()}" if actor else ""))
        elif state == "empty":
            print(f"  Alias {aid} {a.name}: empty")
        elif aid in live.said:
            print(f"  Alias {aid} {a.name}: can't tell (sqv {q.edid} says: {live.said[aid]})")
        else:
            print(f"  Alias {aid} {a.name}: can't tell (not found in sqv {q.edid}'s lines)")
    none_read = live.aliases and all(state == sqv.UNKNOWN for state, _ in live.aliases.values())
    if none_read and raw_path:      # said once, not for each alias
        note = sqv.note(q.edid, live.sqv, raw_path)
        print("  " + note[:1].upper() + note[1:])
    for edid, (playing, done) in sorted(live.scenes.items()):
        print(f"  Scene {edid}: " + ("playing, actions done: " + (", ".join(map(str, sorted(done))) or "none")
                                     if playing is True else "can't tell" if playing is UNREAD else "not playing"))
    if live.unread:
        print(f"  Couldn't read {len(live.unread)} thing(s): " + "; ".join(live.unread[:5]))


# --- what is wrong -------------------------------------------------------------------------------------------
@dataclass
class Finding:
    rank: int       # 1: most likely the cause, 2: likely (both: something is wrong), 3: worth a look, may be nothing
    text: str


WRONG = (1, 2)      # the ranks that count as something wrong (exit code 1)


def _waiting(sc: Scene, done: set):
    """(phase, [the actions that wait in it]): the first phase with an action not done. Package and timer
    actions that run past their phase don't hold it."""
    left = [a for a in sc.actions if a.index not in done and (a.kind == "Dialogue" or a.end == a.start)]
    if not left:
        return None, []
    phase = min(a.start for a in left)
    return phase, sorted((a for a in left if a.start == phase), key=lambda a: a.index)


def _why_actor_waits(q: Quest, live: Live, sc: Scene, act: Action) -> tuple:
    """(rank, why) for an actor whose scene action doesn't happen."""
    alias = q.aliases.get(act.actor)
    name = alias.name if alias else f"alias {act.actor}"
    state, ref = live.aliases.get(act.actor, ("unknown", None))
    if state == "empty":
        return 1, f"{_alias_name(q, act.actor)} is empty, so nobody can say it: fill the alias (or give it a forced reference)"
    a = live.actors.get(act.actor)
    if not a:
        return 3, f"couldn't see who fills {_alias_name(q, act.actor)} (sqv {q.edid}), so not why they wait"
    package = f" (package {a.package})" if isinstance(a.package, str) and a.package != "none" else ""
    if a.dead is True:
        return 1, f"{name} is dead"
    if a.disabled is True:
        return 1, f"{name} is disabled: enable them (or the stage that enables them hasn't run)"
    if a.sit in SITTING:
        return 1, (f"{name} is {SITTING[a.sit]}{package}, and a seated actor in a Sandbox package doesn't start a scene "
                   f"line: give {name} a scene package that forbids sitting")
    if a.dialogue is True:
        pause = " (Dialogue Pause)" if "DialoguePause" in sc.actor_flags.get(act.actor, []) else ""
        return 2, f"{name} is talking with the player: the scene waits until that conversation ends{pause}"
    if a.combat is True:
        return 2, f"{name} is in combat: scene lines wait (or the scene ends, with Combat End)"
    if a.loaded is False:
        return 2, f"{name} isn't loaded (far from the player): a scene line needs its speaker loaded"
    return 3, (f"{name} is free{package}: check the line's conditions, and that it has a voice file "
               "(a line without one shows for only half a second)")


def diagnose(q: Quest, live: Live) -> list:
    out = []
    if not isinstance(live.running, bool):
        # Nothing about the quest could be read: every check below would find "nothing", which isn't "healthy".
        said = next((u.split(": ", 1)[1] for u in live.unread if u.startswith("Quest.IsRunning")), "")
        out.append(Finding(1, "the game doesn't know this quest: is its plugin on in Mod Dev? It couldn't say whether "
                              f"{q.edid} is running" + (f" ({said})" if said else "") + ". If the plugin is on, the game "
                              "may have an older build of it, from before this quest: deploy the mod (mpm deploy) and "
                              "start the game again"))
        return out
    if live.running is False and live.completed is True:
        out.append(Finding(1, f"{q.edid} is completed (stage {live.stage}): nothing more happens in it"))
        return out
    if live.running is False:
        if "RunOnce" in q.flags and live.done - {0}:
            out.append(Finding(1, f"{q.edid} isn't running, and it's Run Once and ran before (stages done: "
                                  + ", ".join(map(str, sorted(live.done))) + "): a Run Once quest that stopped doesn't start "
                                  "again in this save; load a save from before it stopped"))
        else:
            starts = _starts(q) if q.started_by else "nothing in the plugin starts it"
            out.append(Finding(1, f"{q.edid} isn't running: what should start it: {starts}"))
        risky = [a for a in q.aliases.values() if "Optional" not in a.flags and a.fill in ("conditions", "nothing")]
        if risky:
            out.append(Finding(2, "when it starts, every alias that isn't Optional must fill, or the quest doesn't start: "
                                  + ", ".join(f"{a.id} {a.name} ({_fill_words(a)})" for a in risky)
                                  + ": make sure they can fill, or tick Optional"))
        return out
    for sc in q.scenes:
        playing, done = live.scenes.get(sc.edid, (False, set()))
        if playing is not True:
            continue
        phase, waiting = _waiting(sc, done)
        if not waiting:
            out.append(Finding(2, f"scene {sc.edid} is running and all its actions are done, but it hasn't ended"))
            continue
        for act in waiting:
            rank, why = _why_actor_waits(q, live, sc, act)
            alias = q.aliases.get(act.actor)
            whose = f"{alias.name}'s" if alias else f"alias {act.actor}'s"
            what = f'line (action {act.index}: "{act.line}")' if act.kind == "Dialogue" and act.line else \
                f"{'line' if act.kind == 'Dialogue' else act.kind.lower()} (action {act.index})"
            out.append(Finding(rank, f"scene {sc.edid} is running, phase {phase + 1} waits on {whose} {what}; {why}"))
    for aid, (state, _) in sorted(live.aliases.items()):
        a = q.aliases[aid]
        if state == "empty" and "Optional" not in a.flags:
            out.append(Finding(1, f"alias {aid} {a.name} is empty while the quest runs, and it's not Optional "
                                  f"({_fill_words(a)}): what uses it (packages, lines, markers) does nothing"))
    for aid, actor in sorted(live.actors.items()):
        if any(act.actor == aid for sc in q.scenes for act in sc.actions if live.scenes.get(sc.edid, (False,))[0] is True):
            continue        # said with the scene above
        if actor.dead is True or actor.disabled is True:
            out.append(Finding(2, f"alias {aid} {q.aliases[aid].name} ({actor.ref}) is " + ("dead" if actor.dead is True else "disabled")))
    shown = [o for o in q.objectives if live.objectives.get(o.index, (False, False))[0] is True
             and live.objectives[o.index][1] is not True]
    for o in shown:
        if not o.targets or all(t is None for t in o.targets):
            out.append(Finding(2, f"objective {o.index} (\"{o.text}\") is shown but has no target alias: no marker on the "
                                  "map or compass; give it a target in the CK's Quest Objectives tab"))
            continue
        for t in o.targets:
            if t is not None and live.aliases.get(t, ("unknown",))[0] == "empty":
                out.append(Finding(1, f"objective {o.index} (\"{o.text}\") points its marker at {_alias_name(q, t)}, "
                                      "which is empty: no marker shows"))
    if not shown and isinstance(live.stage, int) and not (q.stages and live.stage in {s.index for s in q.stages if s.completes}):
        here = [o for o in q.objectives if o.index == live.stage]
        hint = ""
        if here:
            by = q.objective_shown_by.get(live.stage)
            hint = (f": objective {live.stage} (\"{here[0].text}\") would fit; SetObjectiveDisplayed({live.stage}) is in "
                    + ", ".join(by) if by else
                    f": objective {live.stage} (\"{here[0].text}\") would fit, and no script shows it (SetObjectiveDisplayed({live.stage}))")
        out.append(Finding(2, f"no objective is shown at stage {live.stage}{hint}"))
    return out


def next_stage(q: Quest, live: Live) -> str:
    """For a quest that runs: its next stage and what sets it, in a line; "" when it has none (or the stage
    can't be read). A later stage to come isn't something wrong, so this is no Finding."""
    if live.running is not True or not isinstance(live.stage, int):
        return ""
    later = [s for s in q.stages if s.index > live.stage and s.index not in live.done]
    if not later:
        return ""
    nxt = later[0]
    setters = q.stage_setters.get(nxt.index)
    return (f"the next stage is {nxt.index}" + (f" (\"{nxt.log[:60]}\")" if nxt.log else "") + ": "
            + (("it is set in: " + ", ".join(setters)) if setters else
               "no script or property sets it with a plain number (a dialogue line's fragment, or a "
               "script that uses a property): check what should set it"))


def print_findings(findings: list, coming: str = "") -> None:
    """What's wrong (ranks 1 and 2, numbered, most likely first) or "Nothing found wrong."; then, each under
    its own heading, what is only worth a look (rank 3) and the stage that comes next (coming)."""
    wrong = sorted((f for f in findings if f.rank in WRONG), key=lambda f: f.rank)
    if wrong:
        print("What's wrong, most likely first")
        for n, f in enumerate(wrong, 1):
            print(f"  {n}. {f.text}")
    else:
        print("Nothing found wrong.")
    look = [f for f in findings if f.rank not in WRONG]
    if look:
        print()
        print("Worth a look (may be nothing)")
        for f in look:
            print(f"  {f.text}")
    if coming:
        print()
        print("What comes next")
        print(f"  {coming}")


def run(q: Quest, db, keep_in: str = "") -> int:
    """Prints the plugin's part, then the game's and the findings. 0: nothing wrong found (or no game),
    1: something wrong found (a finding of rank 1 or 2; the game not knowing the quest is one). What is only
    worth a look, and the next stage, don't make it 1.
    keep_in: the folder to keep the console's raw sqv lines in ("sqv <quest>.txt")."""
    return look(q, db, keep_in)[0]


def as_text(q: Quest, db, keep_in: str = "") -> tuple:
    """The report run prints, as text, for a caller that keeps it (mpm test, at a failed test:
    mpm/doctor_on_failure.py). Nothing is printed. Returns (the text, the findings, why not), the last
    two as look gives them."""
    printed = io.StringIO()
    # redirect_stdout catches what is printed anywhere in this program while the report is made: fine in
    # a program that does one thing at a time (the studio, which doesn't, asks one doctor at a time).
    with contextlib.redirect_stdout(printed):
        _, findings, why_not = look(q, db, keep_in)
    return printed.getvalue(), findings, why_not


def look(q: Quest, db, keep_in: str = "") -> tuple:
    """run's work: it prints the report, and returns (run's exit code, the findings, why not).
    The findings are every Finding, also what is only worth a look (rank 3). They are None when the game
    couldn't be read (it isn't running, or no save is loaded): then only the plugin's part was printed, and
    "why not" is the line that says so. None is not "nothing wrong": that is an empty list."""
    print_plugin(q)
    print()
    try:
        db.health()
    except ingame.Refused as e:
        why = str(e)
        why = why[:1].upper() + why[1:]
        print(why)
        print("So only what the plugin says is shown; run this again with the game running.")
        return 0, None, why
    try:
        loaded = db.tool("inspect", {"kind": "state"}).get("playerLoaded")
    except ingame.Failed as e:
        why = f"DevBench answered, but couldn't say if a save is loaded: {e}"
        print(why)
        return 0, None, why
    if not loaded:
        why = "The game runs, but no save is loaded: load a save, and run this again."
        print(why)
        return 0, None, why
    live = read_live(db, q)
    raw_path = ""
    if keep_in and live.sqv is not None:
        raw_path = sqv.keep(live.sqv, os.path.join(keep_in, sqv.file_name(q.edid)))
    print_live(q, live, raw_path)
    print()
    findings = diagnose(q, live)
    print_findings(findings, next_stage(q, live))
    print()
    print("(Read only: nothing in the game was changed.)")
    return (1 if any(f.rank in WRONG for f in findings) else 0), findings, ""
