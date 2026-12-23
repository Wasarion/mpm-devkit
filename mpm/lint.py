"""Bethesda's known bug patterns, looked for in a mod's plugin text (Spriggit) and its script sources.

On 8 Dec we read what the Unofficial Patch (USSEP) had to fix in two vanilla quests, Laid to Rest
(Morthal) and Serana's (Dawnguard). The same mistakes came up again and again; this finds them in our own
quests before a player does. Each finding is
- a problem: wrong for sure (a property never filled, a stage or fragment that doesn't exist, `x == 1`
  alone on a line, a script cast to another);
- a warning: very likely wrong, worth a look (an OnUpdate nothing registers, a repeating update never
  stopped, Delete without Disable, Clear on an alias that isn't Optional, an objective that doesn't exist,
  a list set to None);
- a hint: a safer way, or something to glance at (`TryToEnable` instead of `GetRef().Enable()` on an alias
  that may be empty; an OR on the last condition).

Read only. The YAML is read by hand (the kit uses no add-ons), only the keys needed. See the CK knowledge
base, "8 Lessons from other quest mods", for each pattern and where USSEP fixed it.
"""
import os
import re
from dataclasses import dataclass

NUMBERS = {"int", "float", "bool", "string"}
STAGE_PROPS = re.compile(r"stage", re.I)
QUEST_PROP = re.compile(r"quest", re.I)


@dataclass
class Finding:
    level: str      # problem | warning | hint
    where: str      # the record or script, and the line
    what: str       # what is wrong and what to do


@dataclass
class Attached:
    script: str
    record: str             # its file, relative to the plugin text
    owner: str              # the quest it belongs to (form key), or ""
    filled: dict            # property name -> (form key, alias ID or None, int data or None)


@dataclass
class Quest:
    edid: str
    stages: set
    objectives: set
    aliases: dict           # alias ID -> set of flags


@dataclass
class Script:
    name: str
    path: str
    ours: bool
    lines: list             # the code, comments taken out, one entry per line of the file
    properties: dict        # name -> (type, needs filling)
    functions: set


# --- the plugin text ---------------------------------------------------------------------------------------
def _read(path: str) -> str:
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


def _yaml_files(folder: str):
    for root, _, files in os.walk(folder):
        for name in sorted(files):
            if name.endswith(".yaml"):
                yield os.path.join(root, name)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _top(text: str, key: str) -> str:
    m = re.search(rf"^{key}: ?(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def _block(lines: list, start: int) -> list:
    """The list under the key at lines[start] (its items may be at the key's indent, as Spriggit writes them)."""
    ind = _indent(lines[start])
    out = []
    for line in lines[start + 1:]:
        if not line.strip():
            continue
        i = _indent(line)
        if i < ind or (i == ind and not line.lstrip().startswith("- ")):
            break
        out.append(line)
    return out


def _items(block: list) -> list:
    """The list items of a block, each a list of lines, by the indent of the first item."""
    starts = [_indent(x) for x in block if x.lstrip().startswith("- ")]
    if not starts:
        return []
    ind = min(starts)
    items = []
    for line in block:
        if _indent(line) == ind and line.lstrip().startswith("- "):
            items.append([line])
        elif items:
            items[-1].append(line)
    return items


def _quests(text_dir: str) -> dict:
    out = {}
    for path in _yaml_files(os.path.join(text_dir, "Quests")):
        text = _read(path)
        lines = text.splitlines()
        stages, objectives, aliases = set(), set(), {}
        for n, line in enumerate(lines):
            if line in ("Stages:", "Objectives:"):
                found = stages if line == "Stages:" else objectives
                for item in _items(_block(lines, n)):
                    m = re.search(r"^(?:- |  )Index: (\d+)", "\n".join(item), re.M)
                    found.add(int(m.group(1)) if m else 0)
            elif line == "Aliases:":
                for item in _items(_block(lines, n)):
                    body = "\n".join(item)
                    m = re.search(r"^(?:- |  )ID: (\d+)", body, re.M)
                    fl = re.search(r"^  Flags:\n((?:  - \w+\n?)+)", body + "\n", re.M)
                    flags = set(re.findall(r"- (\w+)", fl.group(1))) if fl else set()
                    aliases[int(m.group(1)) if m else 0] = flags
        out[_top(text, "FormKey")] = Quest(_top(text, "EditorID"), stages, objectives, aliases)
    return out


def _owner(text_dir: str, path: str, text: str, quests: dict) -> str:
    rel = os.path.relpath(path, text_dir)
    if rel.startswith("Quests"):
        return _top(text, "FormKey")
    if rel.startswith("DialogTopics") and os.sep + "Responses" + os.sep in rel:
        head = os.path.join(os.path.dirname(os.path.dirname(path)), "RecordData.yaml")
        return _top(_read(head), "Quest") if os.path.isfile(head) else ""
    quest = _top(text, "Quest")
    return quest if quest in quests else ""


def _name(path: str, text: str, text_dir: str) -> str:
    rel = os.path.relpath(path, text_dir)
    if os.sep + "Responses" + os.sep in rel:
        topic = os.path.basename(os.path.dirname(os.path.dirname(path)))
        return f"{topic.split(' - ')[0]} info {_top(text, 'FormKey').split(':')[0]}"
    return _top(text, "EditorID") or rel


def _attached(text_dir: str, quests: dict):
    """Every script the plugin attaches, with the properties it fills, and every fragment it names."""
    scripts, fragments = [], []
    for path in _yaml_files(text_dir):
        text = _read(path)
        if "VirtualMachineAdapter:" not in text and "Scripts:" not in text:
            continue
        name, owner, lines = _name(path, text, text_dir), _owner(text_dir, path, text, quests), text.splitlines()
        for n, line in enumerate(lines):
            if line.strip() != "Scripts:":
                continue
            for item in _items(_block(lines, n)):
                m = re.match(r"\s*- Name: (\S+)", item[0])
                if not m:
                    continue
                filled, props, inside, ind = {}, [], False, 0
                for x in item[1:]:
                    if x.strip() == "Properties:":
                        inside, ind = True, _indent(x)
                    elif inside and (_indent(x) > ind or (_indent(x) == ind and x.lstrip().startswith("- "))):
                        props.append(x)
                    else:
                        inside = False
                for prop in _items(props):
                    body = "\n".join(prop)
                    pn = re.search(r"Name: (\S+)", body)
                    obj, alias, data = (re.search(r"Object: (.+)", body), re.search(r"Alias: (\d+)", body),
                                        re.search(r"Data: (-?\d+)\s*$", body, re.M))
                    if pn:
                        filled[pn.group(1).lower()] = (obj.group(1).strip() if obj else "",
                                                       int(alias.group(1)) if alias else None,
                                                       int(data.group(1)) if data else None)
                scripts.append(Attached(m.group(1), name, owner, filled))
        for script, frag in re.findall(r"ScriptName: (\S+)\n\s*FragmentName: (\S+)", text):
            fragments.append((name, owner, script, frag))
    return scripts, fragments


def _conditions(text_dir: str, quests: dict) -> list:
    found = []
    for path in _yaml_files(text_dir):
        text = _read(path)
        if "Conditions:" not in text:
            continue
        name, lines = _name(path, text, text_dir), text.splitlines()
        for n, line in enumerate(lines):
            if not re.match(r"^\s*(- )?\w*Conditions:$", line):
                continue
            lines[n] = line.replace("- ", "  ", 1)      # "- Conditions:" (a perk's tab 0): the key's own indent counts
            items = [("\n".join(x)) for x in _items(_block(lines, n))]
            group = items and re.search(r"^\s*(- )?Conditions:$", items[-1], re.M)   # a perk's tab: its list comes by itself
            if items and not group and re.search(r"Flags:\n\s*- OR", items[-1]):
                found.append(Finding("hint", name, "the last condition has OR, with nothing after it to OR with "
                                     "(harmless, and common in vanilla): check no condition is missing and the OR "
                                     "groups are the ones meant (Serana's dragon lines played in every fight)."))
            for body in items:
                kind = re.search(r"MutagenObjectType: (Get\w+?)ConditionData", body)
                quest = re.search(r"Quest: (.+)", body)
                if not kind or not quest or quest.group(1).strip() not in quests:
                    continue
                q = quests[quest.group(1).strip()]
                op = (re.search(r"CompareOperator: (\w+)", body) or [None, "EqualTo"])[1]
                value = re.search(r"ComparisonValue: (-?[\d.]+)", body)
                if kind.group(1) == "GetStageDone":
                    stage = re.search(r"Stage: (\d+)", body)
                    if stage and int(stage.group(1)) not in q.stages:
                        found.append(Finding("problem", name, f"GetStageDone {q.edid} {stage.group(1)}: "
                                             f"{q.edid} has no stage {stage.group(1)}, so this is never true"))
                elif kind.group(1) == "GetStage" and op in ("EqualTo", "NotEqualTo"):
                    stage = int(float(value.group(1))) if value else 0
                    if stage not in q.stages:
                        sign = "==" if op == "EqualTo" else "!="
                        found.append(Finding("problem", name, f"GetStage {q.edid} {sign} {stage}: "
                                             f"{q.edid} has no stage {stage}"))
    return found


# --- the scripts -------------------------------------------------------------------------------------------
def _code(text: str) -> list:
    """The file's lines with comments taken out (; to the end of the line, {block} comments), same count."""
    text = re.sub(r"\{[^}]*\}", lambda m: "\n" * m.group(0).count("\n"), text)
    out = []
    for line in text.splitlines():
        quoted, cut = False, len(line)
        for i, ch in enumerate(line):
            if ch == '"':
                quoted = not quoted
            elif ch == ";" and not quoted:
                cut = i
                break
        out.append(line[:cut].rstrip())
    return out


def read_script(path: str, ours: bool) -> Script:
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        lines = _code(f.read())
    name = os.path.splitext(os.path.basename(path))[0]
    props, functions = {}, set()
    for line in lines:
        m = re.match(r"\s*Scriptname\s+(\w+)", line, re.I)
        if m:
            name = m.group(1)
        m = re.match(r"\s*(\w+)(\[\])?\s+Property\s+(\w+)(.*)$", line, re.I)
        if m:
            kind, rest = m.group(1).lower(), m.group(4)
            auto = re.search(r"\bAuto\b", rest, re.I) and not re.search(r"AutoReadOnly", rest, re.I)
            needs = bool(auto) and "=" not in rest and not re.search(r"\bHidden\b", rest, re.I) \
                and (kind not in NUMBERS or bool(m.group(2)))
            props[m.group(3).lower()] = (m.group(1), needs, m.group(3))
        m = re.match(r"\s*(?:\w+(?:\[\])?\s+)?Function\s+(\w+)", line, re.I)
        if m:
            functions.add(m.group(1).lower())
    return Script(name, path, ours, lines, props, functions)


def _scripts(folders: list, ours: bool) -> dict:
    out = {}
    for folder in folders:
        if not os.path.isdir(folder):
            continue
        for file in sorted(os.listdir(folder)):
            if file.lower().endswith(".psc"):
                s = read_script(os.path.join(folder, file), ours)
                out.setdefault(s.name.lower(), s)
    return out


class _ScriptsWhenAsked:
    """The scripts of some folders, each file read only when its script is first asked for.

    The game has some 14,000 script sources and a mod attaches a handful of them: reading them all took
    5 of lint's 6 seconds. So the folders are only listed here (which files there are), and get() reads
    the one file that has the name asked for. As when all were read: an earlier folder comes before a
    later one, and a script's name is the one on its Scriptname line. The game finds a script by its file
    name, so the two only differ in capitals; a file that names another script is passed over.
    """

    def __init__(self, folders: list, ours: bool):
        self.ours = ours
        self.files = {}         # file name without .psc, small letters -> its paths, the earlier folder first
        self.scripts = {}       # name, small letters -> its Script, or None when there is none
        for folder in folders:
            if not os.path.isdir(folder):
                continue
            for file in sorted(os.listdir(folder)):
                if file.lower().endswith(".psc"):
                    self.files.setdefault(file[:-len(".psc")].lower(), []).append(os.path.join(folder, file))

    def get(self, name: str):
        key = name.lower()
        if key not in self.scripts:
            self.scripts[key] = None
            for path in self.files.get(key, []):
                s = read_script(path, self.ours)
                if s.name.lower() == key:
                    self.scripts[key] = s
                    break
        return self.scripts[key]


DECLARED = re.compile(r"\s*(\w+)\s*(\[\s*\])?\s+(?:Property\s+)?(\w+)\s*(?:=|$|Auto\b)", re.I)     # ObjectReference[] moths
SET_NONE = re.compile(r"\s*(self\s*\.\s*)?(\w+)\s*=\s*None\s*$", re.I)
STATEMENT_COMPARE = re.compile(r"^\s*(?!if\b|elseif\b|while\b|return\b)[\w.\[\]()]+\s*==\s*\S", re.I)
SELF_CAST = re.compile(r"\(\s*self\s+as\s+form\s*\)\s+as\s+\w+", re.I)
REF_REGISTER = re.compile(r"\b(GetRef|GetReference|GetActorRef|GetActorReference)\s*\(\s*\)\s*\.\s*"
                          r"(RegisterFor\w*Update\w*)", re.I)
REF_CALL = re.compile(r"\b(GetRef|GetReference|GetActorRef|GetActorReference)\s*\(\s*\)\s*\.\s*"
                      r"(Enable|Disable|MoveTo|EvaluatePackage)\s*\(", re.I)


def _lists_set_to_none(lines: list) -> list:
    """(line number, line) of each `list = None`. A name inside a function is its own: one function's list may be
    called like another's single thing."""
    out, script, here, inside = [], {}, {}, False       # name -> is it a list?
    for n, line in enumerate(lines, 1):
        start = re.match(r"\s*(?:\w+(?:\s*\[\s*\])?\s+)?(?:Function|Event)\s+\w+\s*\((.*)", line, re.I)
        if start:
            native = re.search(r"\bnative\b", start.group(1), re.I)       # has no EndFunction
            inside, here = not native, {m.group(2).lower(): bool(m.group(1)) for m in
                                  re.finditer(r"\w+\s*(\[\s*\])?\s+(\w+)\s*(?==|,|\))", start.group(1))}
        elif re.match(r"\s*End(Function|Event)\b", line, re.I):
            inside, here = False, {}
        else:
            made = DECLARED.match(line)
            if made and made.group(1).lower() not in ("return", "scriptname", "import", "state", "auto"):
                (here if inside else script)[made.group(3).lower()] = bool(made.group(2))
        m = SET_NONE.match(line)
        if m:
            name = m.group(2).lower()
            known = script if m.group(1) or name not in here else here      # self.name is always the script's
            if known.get(name):
                out.append((n, line))
    return out


def _script_checks(s: Script) -> list:
    found, where = [], lambda n: f"{s.name} line {n}"
    code = "\n".join(s.lines)
    for n, line in _lists_set_to_none(s.lines):
        if line:
            found.append(Finding("warning", where(n), f"`{line.strip()}`: a list can't be set to None. The game writes "
                                 "\"Cannot cast from None\" in its log. Set its entries to "
                                 "None, or give it a new list."))
    for n, line in enumerate(s.lines, 1):
        if STATEMENT_COMPARE.match(line):
            found.append(Finding("problem", where(n), f"`{line.strip()}` compares and throws the answer away: "
                                 "was `=` (set it) meant? (Laid to Rest's mob counter never counted for this.)"))
        m = SELF_CAST.search(line)
        if m:
            found.append(Finding("problem", where(n), f"`{m.group(0)}`: a script can't be cast to another one, so "
                                 "this is always None (Serana's mood never changed for 14 lines). "
                                 "Keep the flag on the quest's script and call it there."))
        m = REF_REGISTER.search(line)
        if m:
            found.append(Finding("warning", where(n), f"{m.group(1)}().{m.group(2)} registers the reference, not "
                                 "the alias: an OnUpdate on the alias's script never runs. Register the alias "
                                 "itself (Alias_X.RegisterFor...)."))
    for event, register in (("OnUpdate", "RegisterForSingleUpdate|RegisterForUpdate"),
                            ("OnUpdateGameTime", "RegisterForSingleUpdateGameTime|RegisterForUpdateGameTime")):
        if re.search(rf"^\s*Event\s+{event}\s*\(", code, re.I | re.M):
            mine = re.search(rf"(^|[^.\w]|\bself\s*\.\s*)({register})\s*\(", code, re.I | re.M)
            if not mine:
                found.append(Finding("warning", s.name, f"has `Event {event}` but never registers itself: make "
                                     f"sure another script registers this very object, or it never runs."))
    for repeat, stop in (("RegisterForUpdate", "UnregisterForUpdate"),
                         ("RegisterForUpdateGameTime", "UnregisterForUpdateGameTime")):
        if re.search(rf"(?<!Single)(?<!Un){repeat}\s*\(", code) and not re.search(rf"{stop}\s*\(", code, re.I):
            found.append(Finding("warning", s.name, f"{repeat} repeats until stopped, and nothing here calls "
                                 f"{stop}: stop it at the quest's end or on death (or use "
                                 f"RegisterForSingle{repeat[len('RegisterFor'):]} and register again)."))
    for n, line in enumerate(s.lines, 1):
        m = re.search(r"([\w.()\[\]]*?)\.?\s*\bDelete\s*\(\s*\)", line)
        if m:
            obj = m.group(1).strip()        # what is deleted ("" = this script's own reference)
            disabled = (re.search(re.escape(obj) + r"\s*\.\s*Disable(NoWait)?\s*\(", code, re.I) if obj
                        else re.search(r"(^|[^.\w])Disable(NoWait)?\s*\(", code, re.I | re.M))
            if not disabled:
                found.append(Finding("warning", where(n), f"`{line.strip()}` without Disable() first: a deleted "
                                     "reference stays in the world until the cell unloads (a trigger kept "
                                     "warping Serana for this)."))
        m = REF_CALL.search(line)
        if m:
            found.append(Finding("hint", where(n), f"{m.group(1)}().{m.group(2)}(): if the alias may be empty, "
                                 f"use TryTo{m.group(2)}() (USSEP's fix in Laid to Rest)."))
    return found


def _may_be_none(s: Script, prop: str) -> bool:
    """The script checks the property (or a variable copied from it) against None: it is meant to be
    optional (vanilla's defaultSetStageOnPlayerAcquire uses the alias's own quest when myQST is empty)."""
    names = {prop}
    for line in s.lines:
        m = re.match(rf"\s*\w+\s+(\w+)\s*=\s*{prop}\s*$", line, re.I)
        if m:
            names.add(m.group(1))
    any_name = "|".join(re.escape(n) for n in names)
    code = "\n".join(s.lines)
    return bool(re.search(rf"\b({any_name})\s*[!=]=\s*None\b|\bNone\s*[!=]=\s*({any_name})\b"
                          rf"|\bif\s*\(?\s*!?\s*({any_name})\s*\)?\s*$", code, re.I | re.M))


# --- putting it together -----------------------------------------------------------------------------------
STAGE_CALL = re.compile(r"(?:(\w+(?:\(\))?)\s*\.\s*)?(SetStage|GetStageDone|SetObjectiveDisplayed|"
                        r"SetObjectiveCompleted|SetObjectiveFailed)\s*\(\s*(\d+)", re.I)


def run(text_dir: str, script_folders: list, vanilla_folders: list = ()) -> list:
    quests = _quests(text_dir)
    attached, fragments = _attached(text_dir, quests)
    ours = _scripts(script_folders, True)       # all read: every one of ours is checked line by line below
    vanilla = _ScriptsWhenAsked(vanilla_folders, False)
    found = []

    def source(name):
        return ours.get(name.lower()) or vanilla.get(name)

    for a in attached:
        s = source(a.script)
        if not s:
            continue
        for key, (kind, needs, shown) in s.properties.items():
            if needs and key not in a.filled and not _may_be_none(s, shown):
                level = "problem" if s.ours else "warning"
                tail = "" if s.ours else " (a vanilla script: check it's meant to be empty)"
                found.append(Finding(level, f"{a.record}: {a.script}", f"property {shown} ({kind}) is never filled, "
                                     f"so it is None in the game: fill it in the CK's Properties window{tail}."))
        quest = a.owner
        for key, (obj, _, _) in a.filled.items():
            if QUEST_PROP.search(key) and obj in quests:
                quest = obj
        if quest in quests:
            q = quests[quest]
            for key, (_, _, data) in a.filled.items():
                if data is not None and STAGE_PROPS.search(key) and data >= 0 and data not in q.stages:
                    shown = s.properties.get(key, (0, 0, key))[2]
                    found.append(Finding("problem", f"{a.record}: {a.script}", f"{shown} = {data}, but {q.edid} "
                                         f"has no stage {data}"))
        if s.ours:
            for n, line in enumerate(s.lines, 1):
                for m in STAGE_CALL.finditer(line):
                    target, call, number = m.group(1), m.group(2), int(m.group(3))
                    if target and target.lower() not in ("self", "getowningquest()"):
                        target_quest = a.filled.get(target.lower(), ("",))[0]
                    else:
                        target_quest = a.owner
                    q = quests.get(target_quest)
                    if not q:
                        continue
                    known = q.objectives if "Objective" in call else q.stages
                    kind = "objective" if "Objective" in call else "stage"
                    if number not in known:
                        # a missing stage can stall the quest; a missing objective only does nothing
                        level, tail = ("problem", "") if kind == "stage" else \
                            ("warning", ": this does nothing (a leftover?)")
                        found.append(Finding(level, f"{s.name} line {n}", f"{call}({number}): {q.edid} has "
                                             f"no {kind} {number}{tail}"))
                for m in re.finditer(r"\b(\w+)\s*\.\s*Clear\s*\(\s*\)", line):
                    quest_key, alias, _ = a.filled.get(m.group(1).lower(), ("", None, None))
                    q = quests.get(quest_key)
                    if q and alias is not None and "Optional" not in q.aliases.get(alias, {"Optional"}):
                        found.append(Finding("warning", f"{s.name} line {n}", f"{m.group(1)}.Clear(): the alias "
                                             "isn't Optional, and an empty non-optional alias can stop the quest. "
                                             "Tick Optional on it."))
    for record, owner, script, frag in fragments:
        s = source(script)
        if s and frag.lower() not in s.functions:
            found.append(Finding("problem", f"{record}: {script}", f"the plugin runs {frag}, but {script}.psc has no "
                                 f"such function: compile the fragment again in the CK (or fix its name)."))
    found += _conditions(text_dir, quests)
    for s in ours.values():
        found += _script_checks(s)
    order = {"problem": 0, "warning": 1, "hint": 2}
    seen, out = set(), []
    for x in sorted(found, key=lambda x: (order[x.level], x.where)):
        if (x.level, x.where, x.what) not in seen:
            seen.add((x.level, x.where, x.what))
            out.append(x)
    return out
