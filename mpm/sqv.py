"""One reader for the console's `sqv <quest>` (ShowQuestVars): who fills each alias of a quest.

Snapshots (mpm/snapshot.py), mpm quest-doctor (mpm/quest_doctor.py) and a test's forms that name whoever fills
an alias (mpm/alias_forms.py) all ask the game `sqv <quest>` through DevBench, because Papyrus can't reach a
quest's aliases from outside the quest. All read the answer here, so there is one place to fix when the layout
turns out different.

The game's real text was seen on 14 Dec 2026 (Skyrim SE 1.7.104.0, through DevBench 1.41.0). The whole answer
is a test sample: tests/sqv_samples/"real - MPM_MQ_Quest at stage 30, 14 Dec 2026.txt". sqv prints three parts:
    --- Papyrus ---------------------------------
    QF_MPM_MQ_Quest_00000D65:
        ::Alias_Luna_var = alias luna on quest MPM_MQ_Quest (FE046D65)     a script variable: not an alias line
    - 19 Aliases for quest 'MPM_MQ_Quest' (FE046D65)-
    REF 'luna'-> '' (FE046D64)             filled: that reference's form ID (the game writes no name: '')
    LOC 'MorthalLoc'-> '' (00018A53)       a location alias
    REF 'SolvigLetter'-> NONE              empty
    --- Quest state -----------------------------
    Current stage:  30
The alias's name is in single quotes, and its case can differ from the plugin's ('luna' for the alias Luna:
find doesn't mind the case). The reader was written before this was seen, from what was publicly known, and
it stays loose about everything around the arrow, so a layout that differs a little still reads, or says
"can't tell":
- an alias line has "->". Left of it is the alias's name, in quotes or as the last word ("REF" or "LOC"
  before it is its kind). Right of it is who fills it;
- filled:  a form ID (8 hex digits, with or without 0x or brackets) is right of the arrow;
- empty:   only NONE, empty or null is right of the arrow (any case, any brackets);
- unknown: anything else ("can't tell"): nothing after the arrow, a name without a form ID, a form ID of
  zeros, or the same alias written twice with different answers. Never "empty" on a guess: an alias wrongly
  said to be empty sends us looking for a bug that isn't there;
- when the answer has a heading with "alias" in it (the game's "- 19 Aliases for quest 'X' (...)-", or
  "-- QUEST ALIASES ---", "Aliases:"), only the lines under it are read (a script variable can be named like
  an alias); with no such heading, every line with "->" is read.

The raw lines are kept as a text file each time (keep): it shows what the console really answered when a
reading looks wrong. To make one a test: copy the file into tests/sqv_samples/ with a .json next to it (see
tests/test_sqv.py). That DevBench hands the console's lines back as {"lines": [...]} was seen on 14 Dec 2026
too; when an answer has no lines, the file shows the whole answer instead.
"""
import json
import os
import re
from dataclasses import dataclass

FILLED, EMPTY, UNKNOWN = "filled", "empty", "unknown"
ARROW = "->"
HEADING = re.compile(r"^(-{2,}|={2,}|\*{2,}|#+)")
FORM_ID = re.compile(r"(?<![0-9A-Za-z])(?:0x)?([0-9A-Fa-f]{8})(?![0-9A-Za-z])")
NOBODY = re.compile(r"^[(\[<]?\s*(none|empty|null)\s*[)\]>]?$", re.I)
QUOTED = re.compile(r"['\"](.+)['\"]")
QUOTES = "'\""
NO_LINES = "(no lines in DevBench's answer) "


@dataclass
class Alias:
    name: str
    state: str          # FILLED, EMPTY or UNKNOWN
    form_id: str = ""   # who fills it, like "0xFE046D64" (only when filled)
    who: str = ""       # their name, when sqv wrote one
    text: str = ""      # what sqv wrote after the arrow, as it is
    kind: str = ""      # "REF", "LOC"..., when sqv wrote one


def _heading(text: str) -> bool:
    """A line that starts a part of the answer: "-- QUEST ALIASES ---", "=== Scripts ===", "Aliases:", and the
    game's own "- 19 Aliases for quest 'MPM_MQ_Quest' (FE046D65)-" (one dash at each end)."""
    return bool(HEADING.match(text)) or (text.endswith(":") and ARROW not in text) \
        or (text.startswith("-") and text.endswith("-"))


def _alias_line(text: str, under_aliases: bool):
    """The Alias a line is about, or None when it isn't an alias line."""
    left, arrow, right = text.partition(ARROW)
    quoted = QUOTED.search(left)
    if quoted:
        name, kind = quoted.group(1), left[:quoted.start()].strip()
    elif arrow and left.split():
        words = left.split()
        name, kind = words[-1], " ".join(words[:-1])
    else:
        return None
    if not arrow:       # 'Name' alone: an alias only under the aliases heading, and then we can't tell
        return Alias(name, UNKNOWN, kind=kind) if under_aliases else None
    said = right.strip()
    ids = list(FORM_ID.finditer(said))
    if ids and int(ids[-1].group(1), 16) != 0:
        who = said[:ids[-1].start()].rstrip(" ([").strip(QUOTES)
        return Alias(name, FILLED, "0x" + ids[-1].group(1).upper(), who, said, kind)
    if not ids and NOBODY.match(said):
        return Alias(name, EMPTY, text=said, kind=kind)
    return Alias(name, UNKNOWN, text=said, kind=kind)


def _one_each(found: list) -> list:
    """Each alias once, in the order written. Written twice with different answers: we can't tell."""
    by_name = {}
    for alias in found:
        first = by_name.setdefault(alias.name, alias)
        if (first.state, first.form_id) != (alias.state, alias.form_id):
            by_name[alias.name] = Alias(alias.name, UNKNOWN, kind=first.kind)
    return list(by_name.values())


def lines_of(answer) -> list:
    """sqv's lines in what DevBench answered to the console call ({"lines": [...]}), or in a plain list of
    lines; [] when there are none."""
    lines = answer.get("lines") if isinstance(answer, dict) else answer
    if isinstance(lines, str):
        lines = lines.splitlines()
    return list(lines) if isinstance(lines, (list, tuple)) else []


def read_aliases(answer):
    """The aliases in sqv's lines (or in DevBench's answer that has them), as a list of Alias. None when the
    kit can't read an alias list in them (not a quest, a layout it doesn't know, no lines); [] when there is
    an aliases heading with nothing under it (a quest without aliases)."""
    heading_seen, under = False, False
    under_heading, anywhere, not_read = [], [], 0
    for line in lines_of(answer):
        text = line.strip() if isinstance(line, str) else ""
        if not text:
            continue
        if _heading(text):
            under = "alias" in text.lower()
            heading_seen = heading_seen or under
            continue
        alias = _alias_line(text, under)
        if alias:
            anywhere.append(alias)
            if under:
                under_heading.append(alias)
        elif under:
            not_read += 1
    found = under_heading if heading_seen else anywhere
    if not found and (not_read or not heading_seen):
        return None
    return _one_each(found)


def find(aliases, name: str):
    """The Alias of that name (its exact name first, then whatever the case), or None."""
    for same in (lambda a: a.name == name, lambda a: a.name.lower() == name.lower()):
        for alias in aliases or []:
            if same(alias):
                return alias
    return None


def has_text(answer) -> bool:
    """Did the console answer any line with text?"""
    return any(isinstance(line, str) and line.strip() for line in lines_of(answer))


# --- keeping the raw lines ----------------------------------------------------------------------------------
def file_name(quest: str) -> str:
    """"sqv MPM_MQ_Quest.txt": the file the raw lines of a quest are kept in."""
    return "sqv " + re.sub(r"[^A-Za-z0-9 _.-]", "_", quest) + ".txt"


def keep(answer, path: str) -> str:
    """Writes sqv's lines as the console gave them, one a line and nothing else (so the file can be used as
    a test sample as it is). When DevBench's answer has no lines, the file shows the whole answer on one
    line instead, so it tells what did come. The kit's own note of the latest answer: it replaces the one
    before."""
    text = "".join(f"{line}\n" for line in lines_of(answer))
    if not text and isinstance(answer, dict):
        text = NO_LINES + json.dumps(answer, ensure_ascii=False, default=str) + "\n"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def read_file(path: str) -> list:
    """The lines of a file written by keep (or of a sample in tests/sqv_samples)."""
    with open(path, encoding="utf-8") as f:
        return f.read().splitlines()


def note(quest: str, answer, path: str) -> str:
    """What to tell, once, when the kit could read no alias in the console's answer (kept at path)."""
    if has_text(answer):
        return f"the kit couldn't read the aliases from sqv {quest}; the raw text is in {path}"
    return (f"the console gave no lines back for sqv {quest}, so its aliases weren't read; "
            f"what DevBench answered is in {path}")
