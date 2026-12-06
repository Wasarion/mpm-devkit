"""What the studio's Dialogue panel shows: each mod's dialogue text, line by line.

For each mod with a dialogue/ folder (the text of mpm/dialogue.py), it reads:
    - the topics and their lines: who says what, the note for the actor, when (the
      conditions, as written), then (the stage it sets) and the flags;
    - each line's voice: an actor's, an AI's or a vanilla line's ('voice:' in the text);
    - each response's voice file: there in the mod ("have"), made from a stand-in voice ("stand-in",
      mpm/stand_in.py), not yet ("missing"), the game's own ("vanilla": a vanilla line, nothing to
      make), or no name yet because the line has no form ID ("no id": run `mpm dialogue build --apply` first);
    - each line's test (mpm/dialogue_tests.py): passed / failed in the mod's newest `mpm test`
      run, "not run" yet, or "none" with why no test can be made for it;
    - each quest's stage table (stages.md, mpm/stages.py): its stages with their notes, journal
      entries and objectives, and each stage's test (an objective shows, the quest ends) the
      same way as the lines' tests;
    - the problems `mpm dialogue check` would show.
It only reads.
"""
import json
import os

from . import dialogue, dialogue_build, dialogue_tests, dialogue_voice, mo2sync, stages, stand_in, testrun
from .build import RECIPE      # mod.json

DIALOGUE_DIR = "dialogue"


def _when(conditions) -> str:
    """The conditions as the text writes them ("stage 20-30, global MPM_X = 1")."""
    parts, stages = [], [c for c in conditions if c.kind == "stage"]
    if len(stages) == 2 and [c.op for c in stages] == [">=", "<="]:
        parts.append(f"stage {stages[0].value}-{stages[1].value}")
    else:
        parts += [f"stage {c.value}" if c.op == "=" else f"stage {c.op} {c.value}" for c in stages]
    for c in conditions:
        if c.kind in ("stage done", "stage not done"):
            parts.append(f"{c.kind} {c.value}")
        elif c.kind == "global":
            parts.append(f"global {c.what} {c.op} {c.value}")
    return ", ".join(parts)


def _speakers(mod_dir: str) -> dict:
    try:
        with open(os.path.join(mod_dir, RECIPE), encoding="utf-8") as f:
            settings = json.load(f).get("dialogue") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    speakers = settings.get("speakers") if isinstance(settings, dict) else None
    return speakers if isinstance(speakers, dict) else {}


def _voices(mod_dir: str, found: list, recordings: str = "") -> dict:
    """{(where, response number): (state, file)}; empty when the lines have no form IDs yet.
    A voice file made from a stand-in (its .wav in the recordings folder is one, mpm/stand_in.py) is "stand-in"."""
    ids = dialogue_build.load_ids(os.path.join(mod_dir, DIALOGUE_DIR, "ids.json"))
    plugins = mo2sync.plugins_of(os.path.join(mod_dir, "mod"))
    if not ids or len(plugins) != 1:
        return {}
    lines, _ = dialogue_voice.voice_lines(found, ids)
    missing, _ = dialogue_voice.compare(os.path.join(mod_dir, "mod"), plugins[0], lines)
    gone = {id(x) for x in missing}
    made = stand_in.read_made(recordings) if recordings else {}
    out, number = {}, {}
    for x in lines:
        number[x.where] = number.get(x.where, 0) + 1
        if id(x) in gone:
            state = "missing"
        elif made and stand_in.state(recordings, x, made) in ("stand-in", "old stand-in"):
            state = "stand-in"
        else:
            state = "have"
        out[(x.where, number[x.where])] = (state, f"{x.voice_type}\\{x.file}.fuz")
    return out


def _tests(found: list, speakers: dict, last_run) -> dict:
    """{where: {"state", "why"}} for each line."""
    try:
        tests, notes = dialogue_tests.make(found, speakers)
    except ValueError as e:
        return {"": {"state": "none", "why": str(e)}}
    out = {}
    for note in notes:
        where, _, why = note.partition(": no test: ")
        out[where] = {"state": "none", "why": why}
    out.update(_results(tests, last_run))
    return out


def _results(tests: list, last_run) -> dict:
    """{where: {"state", "why"}} for tests named "... (<file>:<line>)"."""
    ran = {t.get("name"): t for t in (last_run or {}).get("tests", [])}
    out = {}
    for t in tests:
        where = t["name"].rsplit("(", 1)[-1].rstrip(")")
        result = ran.get(t["name"])
        if result and result.get("state") in ("passed", "failed"):
            out[where] = {"state": result["state"], "why": result.get("failure", "")}
        else:
            out[where] = {"state": "not run", "why": "run mpm test to try it in the game"}
    return out


def _quests(quests: list, last_run, errors) -> list:
    """Each stage table, with each stage's test."""
    tests = _results(dialogue_tests.stage_tests(quests), last_run) if not errors else {}
    none = {"state": "none", "why": "fix the problems first" if errors else "no objective and no end: nothing to check"}
    out = []
    for q in quests:
        rows = []
        for s in q.stages:
            where = f"{q.file}:{s.line}"
            rows.append({"stage": s.index, "where": where, "note": s.note, "journal": s.journal,
                         "objective": s.objective, "markers": s.markers, "ends": s.ends,
                         "test": tests.get(where, none)})
        aliases = None if q.aliases is None else [
            {"alias": a.name, "fill": stages.fill_words(a), "flags": stages.flag_words(a),
             "packages": ", ".join(a.packages), "where": f"{q.file}:{a.line}"} for a in q.aliases]
        out.append({"quest": q.quest, "name": q.name, "file": q.file, "stages": rows,
                    "about": stages.about(q), "aliases": aliases})
    return out


def mod_dialogue(repo: str, mod: str, builds: str):
    """The panel's data for one mod, or None when it has no dialogue folder."""
    mod_dir = os.path.join(repo, mod)
    folder = os.path.join(mod_dir, DIALOGUE_DIR)
    if not os.path.isdir(folder):
        return None
    found, problems = dialogue.check_folder(folder)
    quests, more = stages.check_folder(folder)
    problems = problems + more + stages.cross_check(found, quests)
    errors = [f"{p.file}:{p.line}: {p.text}" for p in problems if p.level == "error"]
    voices = _voices(mod_dir, found, os.path.join(builds, mod, "voice")) if not errors else {}
    last_run = next((r for r in testrun.latest(builds) if r.get("mod") == mod), None)
    speakers = _speakers(mod_dir)
    if not speakers:
        tests = {}
        none = {"state": "none", "why": "no speaker has a place in the game in mod.json "
                                        "(\"dialogue\": {\"speakers\": {...}})"}
    else:
        tests = _tests(found, speakers, last_run) if not errors else {}
        none = {"state": "none", "why": "fix the dialogue text's problems first" if errors else ""}

    topics, counts = [], {"topics": 0, "lines": 0, "responses": 0, "voiced": 0, "stand_ins": 0, "ai": 0, "vanilla": 0,
                          "tests": 0, "passed": 0, "failed": 0}
    for d in found:
        for t in d.topics:
            lines = []
            for line in t.lines:
                where = f"{d.file}:{line.line}"
                responses = []
                for n, r in enumerate(line.responses, 1):
                    if line.voice == "vanilla":
                        state, file = "vanilla", line.vanilla
                    else:
                        state, file = voices.get((where, n), ("no id", ""))
                    responses.append({"text": r.text, "note": r.note, "voice": state, "file": file})
                    counts["responses"] += 1
                    counts["voiced"] += state in ("have", "stand-in", "vanilla")
                    counts["ai"] += line.voice == "ai"
                    counts["stand_ins"] += state == "stand-in"
                counts["vanilla"] += line.voice == "vanilla"
                test = tests.get(where, none)
                counts["tests"] += test["state"] != "none"
                counts["passed"] += test["state"] == "passed"
                counts["failed"] += test["state"] == "failed"
                lines.append({"speaker": line.speaker, "where": where, "responses": responses,
                              "when": _when(line.conditions), "then": line.then_stage,
                              "flags": sorted(line.flags), "test": test,
                              "voice": line.voice, "vanilla": line.vanilla})
            counts["lines"] += len(lines)
            topics.append({"editor_id": t.editor_id, "quest": d.quest, "prompt": t.prompt, "greeting": t.greeting,
                           "outside": t.outside, "stage": t.stage, "where": f"{d.file}:{t.line}", "lines": lines})
    counts["topics"] = len(topics)
    quest_rows = _quests(quests, last_run, errors)
    counts["stages"] = 0
    for q in quest_rows:
        for s in q["stages"]:
            counts["stages"] += 1
            counts["tests"] += s["test"]["state"] != "none"
            counts["passed"] += s["test"]["state"] == "passed"
            counts["failed"] += s["test"]["state"] == "failed"
    return {"mod": mod, "files": [{"file": d.file, "quest": d.quest} for d in found],
            "errors": errors, "topics": topics, "quests": quest_rows, "counts": counts,
            "test_run": (last_run or {}).get("run", "")}


def all_mods(repo: str, builds: str) -> list:
    """The panel's data for every mod in the repo that has dialogue text."""
    if not repo or not os.path.isdir(repo):
        return []
    found = []
    for name in sorted(os.listdir(repo)):
        if name.startswith("."):
            continue
        state = mod_dialogue(repo, name, builds)
        if state is not None:
            found.append(state)
    return found
