"""Game snapshots: what our quests, the player's things and their magic effects are now, read from the
running game through DevBench, and what changed between two of them, in plain words.

A snapshot only reads (DevBench's inspect, menu list, Papyrus getters and the console's sqv). It never
saves the game and changes nothing in it. A snapshot is refused, and nothing is written, while the game
is loading or at its main menu, with no player loaded, or when a load starts while it is being taken:
a half snapshot would say "nothing changed" where something did.

What one holds (JSON, schema 1):
    taken       "2026-12-14 21:30:00"
    quests      per quest asked for (its editor ID, or a form ID):
        running, completed   Quest.IsRunning / IsCompleted
        stage                Quest.GetStage
        stages_done          {"10": true, "58": false}: Quest.GetStageDone for each stage asked for
        objectives           {"10": "completed", "20": "shown"}: from DevBench's journal (inspect quests),
                             found by the quest's form ID (Form.GetFormID, which Papyrus gives as a number with
                             a sign: see _form_id); only the objectives the journal has
        aliases              {"Courier": "'Jonna' (0001AA62)", "Book": ""}: who fills each, as the console's sqv
                             wrote it ("" = empty, None = the kit can't tell for that alias); None for the
                             whole list when sqv's answer had none the kit could read. Read by mpm/sqv.py
    items       the player's inventory (inspect inventory): {form ID: {"name", "count"}}
    effects     the player's active magic effects (inspect effects): {"spell / effect": how many}

Which readings were seen in the game: GetStage and GetStageDone (the "stage" test step, 8 Dec); IsRunning,
IsCompleted and menu list's "Loading Menu" (the tests made from stages.md and loading test saves). Seen in
the game on 14 Dec 2026 (Skyrim SE 1.7.104.0, DevBench 1.41.0), with mpm snapshot take on MPM_MQ_Quest, a
quest of a light plugin (FE046D65): its objectives from the journal ({"30": "shown"}), so GetFormID does
match the journal's form IDs; its 19 aliases from sqv, 15 filled and 4 empty (the real answer is a sample in
tests/sqv_samples); 30 kinds of item (inspect inventory) and 10 effects (inspect effects). At the main menu
the menu list has "Main Menu" among its "openMenus" and inspect state says "playerLoaded": false, as
_settled expects. Not seen yet: /api/health's "lastLifecycle" as "preLoadGame" (seen there: "dataLoaded" at
the main menu, null while the game starts). sqv's raw lines are still kept next to each snapshot, as
"<snapshot> sqv <quest>.txt" (keep_sqv): they show what the console really answered.

In a test (mod.json), a "snapshot" step takes one, and one with "since" compares it with an earlier one:
    {"snapshot": "before", "quests": {"MPM_MQ_Quest": [10, 20, 58]}}
    ...the steps being tested...
    {"snapshot": "after", "since": "before", "changes": ["stage 58 set", "stage 58 done"], "only": true}
"quests" is a list of quests, or each quest with the stages to check as done; a quest is its editor ID, a
form ID or an {alias} from the test's "forms". "since" takes the same quests as the earlier snapshot.
"changes" must each be found among the changes; "only": true fails on any other change ("changes": [] with
"only": true: nothing may change).

How an expected change is matched (Change, _found): by whole words in a row, where case and punctuation
don't count: "stage 58 set", "MPM_MQ_Quest: stage 58" and "stage 58" are all found in
"MPM_MQ_Quest: stage 58 set (was at stage 20)", and "stage 5 set" isn't. Two things never match:
- what something was before, the "(was ...)" at a line's end: "stage 20" isn't found in that line;
- half a name: an item's, a spell's or an effect's name is one piece, so "Gold" isn't found in
  "item added: Gold Necklace x1" ("Gold Necklace" is, and "Gold" in "item added: Gold x5").
A stage that is set and now done is two changes, "stage 58 set" and "stage 58 done" ("stage 58" finds both).

Only what both snapshots looked at is compared. A stage is "done" or "no longer done" only when both asked
about that stage. What only one of them looked at (a stage, a whole quest, or the aliases when one of the
two couldn't read them) is no change: the kit can't tell. It is said once, on a line of its own
(not_compared): "MPM_MQ_Quest: stage 30: only 'live-b' looked at it, so no change can be told". Why: on
14 Dec 2026 a snapshot taken without stages was compared with one taken with stages 30 and 32, and the diff
said "stage 30 done", though stage 30 was done before both. Such a line is not a change, so a test's
"changes" never finds it and "only": true doesn't fail on it.

The idea (a snapshot before and after, refusing one taken during a load, a diff that ignores what always
changes, such as an effect's elapsed time) comes from game_snapshot.py in WingedGuardian's
skyrim-ai-assistant-toolkit v4.5.0 (MIT License), https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit.
This is our own code, written again for the kit's tests: no code was copied.
"""
import json
import os
import re
import time

from . import sqv

SCHEMA = 1
READ_TOOLS = {"inspect", "papyrus", "menu", "console"}
READ_FUNCTIONS = {"GetStage", "GetStageDone", "IsRunning", "IsCompleted", "GetFormID"}
NOT_LOADED_MENUS = ("Loading Menu", "Main Menu")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,59}$")
STEP_KEYS = {"snapshot", "quests", "since", "changes", "only"}
HEX_ID = re.compile(r"0[xX]([0-9A-Fa-f]{1,8})$")     # a form ID as the kit writes it: 0xFE000D62
# the game's objective states (CommonLibSSE's QUEST_OBJECTIVE_STATE), when DevBench gives a number
OBJECTIVE_STATES = {0: "dormant", 1: "shown", 2: "completed", 3: "completed", 4: "failed", 5: "failed"}


class Problem(Exception):
    """A snapshot that can't be written, read or compared."""


class NotReady(Problem):
    """The game isn't in a state to read a whole snapshot from."""


# --- reading the game ------------------------------------------------------------------------------------
def _read(db, name: str, options: dict) -> dict:
    """Every call a snapshot makes goes through here: only reading calls get through."""
    if name not in READ_TOOLS or (name == "menu" and options.get("action") != "list") \
            or (name == "console" and not options.get("command", "").startswith("sqv ")) \
            or (name == "papyrus" and options.get("function") not in READ_FUNCTIONS):
        raise Problem(f"a snapshot only reads; {name} {options} isn't reading")
    answer = db.tool(name, options)
    return answer if isinstance(answer, dict) else {}


def _quest_call(db, quest: str, function: str, *args):
    call = {"action": "call", "script": "Quest" if function != "GetFormID" else "Form", "function": function,
            "self": {"form": quest}}
    if args:
        call["args"] = list(args)
    return _read(db, "papyrus", call).get("returned")


def _settled(db, when: str):
    """Refuses while a load is going or no player is loaded; returns the game's pid, to compare."""
    try:
        health = db.health() or {}
    except Exception:       # health() refuses when DevBench doesn't answer: the state below says so too
        health = {}
    if isinstance(health, dict) and health.get("lastLifecycle") == "preLoadGame":
        raise NotReady(f"a save was loading {when} the snapshot: wait until it has loaded, then take it again")
    menus = _read(db, "menu", {"action": "list"}).get("openMenus") or []
    for menu in NOT_LOADED_MENUS:
        if menu in menus:
            where = "loading" if menu == "Loading Menu" else "at its main menu"
            raise NotReady(f"the game was {where} {when} the snapshot: load a save and wait until it has loaded")
    state = _read(db, "inspect", {"kind": "state"})
    if not state.get("playerLoaded"):
        raise NotReady(f"no save is loaded ({when} the snapshot): load one first")
    return state.get("pid")


def _form_id(value):
    """A form ID as a number from 0 to FFFFFFFF, or None when value isn't one.
    DevBench's journal writes it as hex text ("0xFE000D62"). Papyrus (Form.GetFormID) hands back an Int, and
    a Papyrus Int is 32 bits with a sign: a form at 80000000 or above, like every form of a light plugin
    (FExxxxxx), comes back as a number below 0 (FE000D62 as -33550750). "& 0xFFFFFFFF" keeps the same 32 bits
    and reads them without the sign, so both ways of writing it give the same number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value & 0xFFFFFFFF
    if isinstance(value, str):
        try:
            return int(value, 16) & 0xFFFFFFFF      # form IDs are hex, with or without 0x
        except ValueError:
            return None
    return None


def _for_console(quest: str) -> str:
    """A quest as the console takes it: an editor ID as it is, a form ID without its 0x ("sqv FE000D62").
    The console wants 0001AA62, not 0x0001AA62 (see _go_to in mpm/ingame.py)."""
    form_id = HEX_ID.match(quest)
    return form_id.group(1) if form_id else quest


def _objective_state(state) -> str:
    if isinstance(state, int) and not isinstance(state, bool):
        return OBJECTIVE_STATES.get(state, f"state {state}")
    text = str(state).lower()
    if "fail" in text:
        return "failed"
    if "complet" in text:
        return "completed"
    if "display" in text or "shown" in text:
        return "shown"
    return text


def parse_aliases(lines: list):
    """The aliases in sqv's answer: {name: who fills it, as sqv wrote it; "" if nobody; None if the kit can't
    tell for that alias}. None if the answer lists no alias the kit can read. The reading is mpm/sqv.py's
    (sqv's real layout was seen on 14 Dec 2026: there the game writes no name, so a filled alias is
    "'' (FF000E77)")."""
    found = sqv.read_aliases(lines)
    if found is None:
        return None
    return {a.name: "" if a.state == sqv.EMPTY else (a.text or None) for a in found}


def _quest(db, quest: str, stages: list, journal: dict, raw: dict) -> dict:
    form = _form_id(_quest_call(db, quest, "GetFormID"))
    entry = journal.get(form) if form is not None else None
    objectives = {}
    for o in (entry or {}).get("objectives") or []:
        index = o.get("index") if isinstance(o, dict) else None
        if isinstance(index, int) and not isinstance(index, bool):
            objectives[str(index)] = _objective_state(o.get("state"))
    raw[quest] = _read(db, "console", {"command": f"sqv {_for_console(quest)}", "capture": True})
    return {"running": _quest_call(db, quest, "IsRunning") is True,
            "completed": _quest_call(db, quest, "IsCompleted") is True,
            "stage": _quest_call(db, quest, "GetStage"),
            "stages_done": {str(s): _quest_call(db, quest, "GetStageDone", s) is True for s in stages},
            "objectives": objectives,
            "aliases": parse_aliases(raw[quest])}


def _name(value) -> str:
    if isinstance(value, dict):
        return str(value.get("name") or value.get("editorId") or value.get("formId") or "?")
    return str(value) if value not in (None, "") else "?"


def take(db, quests: dict, raw: dict = None) -> dict:
    """A snapshot of the quests ({quest: [stages to check as done]}), the player's items and effects.
    Raises NotReady (and gives nothing back) when the game is loading, before or during it.
    raw: a dict to put what the console answered to each quest's sqv in ({quest: DevBench's answer, with its
    "lines"}), for keep_sqv."""
    raw = {} if raw is None else raw
    pid = _settled(db, "at the start of")
    journal = {}
    for q in _read(db, "inspect", {"kind": "quests", "limit": 10000}).get("quests") or []:
        if isinstance(q, dict) and _form_id(q.get("formId")) is not None:
            journal[_form_id(q["formId"])] = q
    snap = {"schema": SCHEMA, "taken": time.strftime("%Y-%m-%d %H:%M:%S"),
            "quests": {quest: _quest(db, quest, stages, journal, raw) for quest, stages in quests.items()},
            "items": {}, "effects": {}}
    for item in _read(db, "inspect", {"kind": "inventory", "limit": 100000}).get("items") or []:
        if isinstance(item, dict) and item.get("formId") is not None:
            key = str(item["formId"])
            had = snap["items"].get(key, {"name": _name(item.get("name") or key), "count": 0})
            had["count"] += item.get("count") or 0
            snap["items"][key] = had
    for effect in _read(db, "inspect", {"kind": "effects"}).get("activeEffects") or []:
        if isinstance(effect, dict):
            key = f"{_name(effect.get('spell'))} / {_name(effect.get('effect'))}"
            snap["effects"][key] = snap["effects"].get(key, 0) + 1
    if _settled(db, "at the end of") != pid:
        raise NotReady("the game DevBench answers for changed while the snapshot was taken: take it again")
    return snap


# --- comparing ---------------------------------------------------------------------------------------------
def _words(text: str) -> list:
    """The words of a text, in small letters: "Stage 58: set" -> ["stage", "58", "set"]."""
    return re.findall(r"\w+", str(text).lower())


class Name(str):
    """A name inside a change (an item's, a spell's, an effect's): it is matched whole, never by half."""


class Change:
    """One change between two snapshots, made from its parts: Change("item added: ", Name("Gold Necklace"), " x1").
    line:   as printed: "MPM_MQ_Quest: stage 58 set (was at stage 20)"
    pieces: what a test's "changes" are matched against: the words of the change itself, with each Name as
            one piece: ["mpm_mq_quest", "stage", "58", "set"], ["item", "added", "gold necklace", "x1"]
    was: what it was before ("was at stage 20"). It is printed in brackets at the line's end, and is not
    among the pieces: what something was isn't what changed."""

    def __init__(self, *parts, was: str = ""):
        self.line = "".join(parts) + (f" ({was})" if was else "")
        self.pieces = []
        for part in parts:
            self.pieces += [" ".join(_words(part))] if isinstance(part, Name) else _words(part)
        self.pieces = [p for p in self.pieces if p]


def _quest_changes(name: str, a: dict, b: dict) -> list:
    found = []

    def say(text: str, was: str = ""):
        found.append(Change(f"{name}: {text}", was=was))
    if a.get("running") != b.get("running"):
        say("started" if b.get("running") else "stopped")
    if a.get("completed") != b.get("completed"):
        say("completed" if b.get("completed") else "no longer completed")
    if a.get("stage") != b.get("stage"):
        say(f"stage {b.get('stage')} set", was=f"was at stage {a.get('stage')}")
    # Only the stages both snapshots asked about: a stage one of them didn't look at is in not_compared.
    # "is False" and not "not ...": a stage that isn't in the other snapshot is not a stage that wasn't done.
    done_a, done_b = a.get("stages_done") or {}, b.get("stages_done") or {}
    for s in sorted((s for s in done_b if done_b[s] and done_a.get(s) is False), key=int):
        say(f"stage {s} done")      # a line of its own, also for the stage just set: "set" and "done" are two changes
    for s in sorted((s for s in done_a if done_a[s] and done_b.get(s) is False), key=int):
        say(f"stage {s} no longer done")
    obj_a, obj_b = a.get("objectives") or {}, b.get("objectives") or {}
    for i in sorted(set(obj_a) | set(obj_b), key=lambda x: int(x) if x.isdigit() else 0):
        was, now = obj_a.get(i), obj_b.get(i)
        if was == now:
            continue
        if now is None:
            say(f"objective {i} gone", was=f"was {was}")
        elif was is None:
            say(f"objective {i} {now}")
        else:
            say(f"objective {i} {now}", was=f"was {was}")
    al_a, al_b = a.get("aliases"), b.get("aliases")
    if isinstance(al_a, dict) and isinstance(al_b, dict):
        for alias in sorted(set(al_a) | set(al_b)):
            was, now = al_a.get(alias, ""), al_b.get(alias, "")
            if was == now:
                continue
            if now is None:         # None: the kit couldn't tell from sqv's line, so not "cleared" or "filled"
                say(f"alias {alias} can't be read now", was=f"was {was or 'empty'}")
            elif was is None:
                say(f"alias {alias} couldn't be read before", was=f"now {now or 'empty'}")
            elif not now:
                say(f"alias {alias} cleared", was=f"was {was}")
            elif not was:
                say(f"alias {alias} filled: {now}")
            else:
                say(f"alias {alias} now {now}", was=f"was {was}")
    return found


def changes(a: dict, b: dict) -> list:
    """What changed from snapshot a to snapshot b, as a list of Change; [] when nothing did.
    Only what both looked at: a quest or a stage in one of them alone is not a change (see not_compared)."""
    found = []
    qa, qb = a.get("quests") or {}, b.get("quests") or {}
    for name in qa:
        if name in qb:
            found += _quest_changes(name, qa[name], qb[name])
    ia, ib = a.get("items") or {}, b.get("items") or {}
    for key in sorted(set(ia) | set(ib), key=lambda k: (ib.get(k) or ia.get(k))["name"].lower()):
        was, now = (ia.get(key) or {}).get("count", 0), (ib.get(key) or {}).get("count", 0)
        name = Name((ib.get(key) or ia.get(key))["name"])
        if was == now:
            continue
        if not was:
            found.append(Change("item added: ", name, f" x{now}"))
        elif not now:
            found.append(Change("item gone: ", name, was=f"had {was}"))
        else:
            found.append(Change("item ", name, f": {was} -> {now}"))
    ea, eb = a.get("effects") or {}, b.get("effects") or {}
    for key in sorted(set(ea) | set(eb)):
        was, now = ea.get(key, 0), eb.get(key, 0)
        if was == now:
            continue
        spell, slash, effect = key.partition(" / ")     # the key is "spell / effect" (take)
        times = f" (x{abs(now - was)})" if abs(now - was) > 1 else ""
        found.append(Change("effect added: " if now > was else "effect gone: ", Name(spell), slash, Name(effect), times))
    return found


def diff(a: dict, b: dict) -> list:
    """What changed from snapshot a to snapshot b, one plain line each; [] when nothing did."""
    return [change.line for change in changes(a, b)]


def _stages(stages) -> str:
    """Stages in words: "stage 30", "stages 30 and 32", "stages 10, 20 and 58"."""
    numbers = [str(s) for s in sorted(stages, key=int)]
    if len(numbers) == 1:
        return f"stage {numbers[0]}"
    return "stages " + ", ".join(numbers[:-1]) + " and " + numbers[-1]


def not_compared(a: dict, b: dict, a_name: str, b_name: str) -> list:
    """What only one of the two snapshots looked at, one plain line each; [] when both looked at the same.
    These are not changes: the snapshot that didn't look can't say what it was, so the kit can't tell.
    a_name, b_name: what the two snapshots are called, to say which one looked ("live-a", "live-b")."""
    lines = []

    def only(what: str, who: str, did: str = "looked at", many: bool = False):
        lines.append(f"{what}: only '{who}' {did} {'them' if many else 'it'}, so no change can be told")
    qa, qb = a.get("quests") or {}, b.get("quests") or {}
    for name in list(qa) + [q for q in qb if q not in qa]:
        if name not in qa or name not in qb:
            only(name, a_name if name in qa else b_name)
            continue
        done_a, done_b = qa[name].get("stages_done") or {}, qb[name].get("stages_done") or {}
        for mine, others, who in ((done_a, done_b, a_name), (done_b, done_a, b_name)):
            alone = [s for s in mine if s not in others]
            if alone:
                only(f"{name}: {_stages(alone)}", who, many=len(alone) > 1)
        # aliases: None when sqv's answer had none the kit could read (take). Neither could: nothing to compare.
        read_a, read_b = isinstance(qa[name].get("aliases"), dict), isinstance(qb[name].get("aliases"), dict)
        if read_a != read_b:
            only(f"{name}: aliases", a_name if read_a else b_name, did="could read", many=True)
    return lines


def _found(want: str, change: Change) -> bool:
    """Is this change the expected one? Yes when the expected words are pieces of the change in a row, each
    piece whole: "stage 58 set" and "stage 58" are found in MPM_MQ_Quest: stage 58 set (was at stage 20);
    "stage 5 set" and "stage 20" aren't, and "Gold" isn't found in item added: Gold Necklace x1."""
    wanted, pieces = " ".join(_words(want)), change.pieces
    return any(" ".join(pieces[first:last]) == wanted
               for first in range(len(pieces)) for last in range(first + 1, len(pieces) + 1))


def unexpected(found: list, wanted: list, only: bool) -> list:
    """What doesn't match between the changes found (from changes) and the ones a test expects: each expected
    change missing ("didn't change: ..."), and with only, each change no expected one matches
    ("also changed: ..."). [] when the changes are as expected."""
    problems = [f"didn't change: {want}" for want in wanted if not any(_found(want, c) for c in found)]
    if only:
        problems += [f"also changed: {c.line}" for c in found if not any(_found(want, c) for want in wanted)]
    return problems


# --- files -------------------------------------------------------------------------------------------------
def save(snap: dict, path: str, force: bool = False) -> None:
    if os.path.exists(path) and not force:
        raise Problem(f"{path} is there already: give another name, or --force to write over it")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    part = path + ".part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    os.replace(part, path)      # never a half-written snapshot


def keep_sqv(raw: dict, snap: dict, path: str, told=()) -> list:
    """Keeps each quest's sqv lines, as the console gave them (raw, from take), next to the snapshot at path
    (its .json): "<snapshot> sqv <quest>.txt". They show what the console really answered, when a reading looks wrong.
    Returns what to tell: a line for each quest with no alias the kit could read in the answer (not for the
    quests in told: that was said already)."""
    notes = []
    for quest, answer in raw.items():
        kept = sqv.keep(answer, path.removesuffix(".json") + " " + sqv.file_name(quest))
        if snap["quests"][quest]["aliases"] is None and quest not in told:
            notes.append(sqv.note(quest, answer, kept))
    return notes


def load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            snap = json.load(f)
    except OSError:
        raise Problem(f"there's no snapshot {path}")
    except ValueError as e:
        raise Problem(f"{path} isn't a snapshot ({e})")
    if not isinstance(snap, dict) or snap.get("schema") != SCHEMA or \
            not all(isinstance(snap.get(k), dict) for k in ("quests", "items", "effects")):
        raise Problem(f"{path} isn't a whole snapshot (schema {SCHEMA} with quests, items and effects)")
    return snap


# --- the "snapshot" test step --------------------------------------------------------------------------------
def quests_of(value) -> dict:
    """A step's "quests" (a list of quests, or {quest: [stages]}) as {quest: [stages]}."""
    if isinstance(value, list):
        return {q: [] for q in value}
    return {q: sorted(set(stages)) for q, stages in value.items()}


def check_step(test: str, step: dict, bad) -> None:
    """One "snapshot" step's own shape; bad(why) refuses."""
    unknown = sorted(set(step) - STEP_KEYS)
    if unknown:
        bad(f"test '{test}': a \"snapshot\" step doesn't know " + ", ".join(f'"{k}"' for k in unknown) +
            "; it has \"quests\", \"since\", \"changes\" and \"only\"")
    if not isinstance(step["snapshot"], str) or not NAME.match(step["snapshot"]):
        bad(f"test '{test}': a snapshot needs a plain name, like \"before\"")
    quests = step.get("quests")
    if "since" not in step and not quests:
        bad(f"test '{test}': snapshot '{step['snapshot']}' says which quests to read: \"quests\": "
            "[\"MPM_MQ_Quest\"], or with the stages to check, {\"MPM_MQ_Quest\": [10, 20]}")
    if quests is not None:
        good = (isinstance(quests, list) and quests and all(isinstance(q, str) and q.strip() for q in quests)) or \
               (isinstance(quests, dict) and quests and all(
                   isinstance(q, str) and q.strip() and isinstance(s, list) and
                   all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in s)
                   for q, s in quests.items()))
        if not good:
            bad(f"test '{test}': \"quests\" is a list of quests, or each quest with its stages, like "
                "{\"MPM_MQ_Quest\": [10, 20, 58]}")
    if "changes" in step and (not isinstance(step["changes"], list) or
                              not all(isinstance(c, str) and _words(c) for c in step["changes"])):
        bad(f"test '{test}': \"changes\" is a list of what must have changed, in words, like [\"stage 58 set\"]")
    if "only" in step and not isinstance(step["only"], bool):
        bad(f"test '{test}': \"only\" is true or false (true: nothing else may change)")
    if ("changes" in step or "only" in step) and "since" not in step:
        bad(f"test '{test}': \"changes\" and \"only\" compare with an earlier snapshot: say which, "
            "with \"since\": \"before\"")


def check_order(test: str, steps: list, bad) -> None:
    """Snapshot names are used once in a test, and "since" names one taken before it."""
    taken = set()
    for step in steps:
        if not isinstance(step, dict) or "snapshot" not in step:
            continue
        if step["snapshot"] in taken:
            bad(f"test '{test}': two snapshots are called '{step['snapshot']}'")
        if "since" in step and step["since"] not in taken:
            bad(f"test '{test}': snapshot '{step['snapshot']}' compares with '{step['since']}', "
                "but no snapshot of that name is taken before it")
        taken.add(step["snapshot"])


def step(db, step: dict, taken: dict, out_dir: str) -> str:
    """Runs a "snapshot" step (its forms already filled in): takes it, keeps it with the test's results
    ("snapshot <name>.json", "snapshot <name>.txt" for what changed, and "snapshot <name> sqv <quest>.txt"
    for the console's raw sqv lines), and checks the changes.
    Raises Problem when the changes aren't as expected or the snapshot couldn't be taken."""
    name = step["snapshot"]
    earlier = taken.get(step.get("since")) if "since" in step else None
    quests = quests_of(step["quests"]) if step.get("quests") else \
        {q: sorted(int(s) for s in v.get("stages_done", {})) for q, v in earlier["quests"].items()}
    raw = {}
    snap = take(db, quests, raw)
    # said once in a test: not again for a quest whose aliases an earlier snapshot couldn't read either
    told = {q for s in taken.values() for q, v in s["quests"].items() if v.get("aliases") is None}
    taken[name] = snap
    path = os.path.join(out_dir, f"snapshot {name}.json")
    save(snap, path, force=True)
    notes = "".join(f"; {note}" for note in keep_sqv(raw, snap, path, told))
    if earlier is None:
        return f"snapshot '{name}' taken{notes}"
    found = changes(earlier, snap)
    lines = [change.line for change in found]
    untold = not_compared(earlier, snap, step["since"], name)   # what only one of the two looked at: no change
    with open(os.path.join(out_dir, f"snapshot {name}.txt"), "w", encoding="utf-8") as f:
        f.write(f"Changes since '{step['since']}':\n" + ("".join(f"  {l}\n" for l in lines) or "  nothing\n"))
        if untold:
            f.write("Not compared:\n" + "".join(f"  {l}\n" for l in untold))
    shown = f"snapshot '{name}' since '{step['since']}': " + ("; ".join(lines) or "nothing changed") + \
        "".join(f"; {l}" for l in untold)
    problems = unexpected(found, step.get("changes", []), step.get("only", False))
    if problems:
        raise Problem(f"{shown}. Not as expected: " + "; ".join(problems) + notes)
    return (shown + "  ok" if "changes" in step or "only" in step else shown) + notes
