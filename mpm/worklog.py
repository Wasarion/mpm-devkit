"""The work log of a long run: is it alive, what is it on, and what waits for you.

When a Claude session works on its own for hours or days, it writes what it does in a Markdown file.
The "work_log" setting says where that file is. The Moth window and the studio show its last line,
how long ago the file was changed, and the questions in it. They only read it.

The file has these two headings (any case, any level; the rest of the file is left alone):
    ## QUESTIONS for ...    one question per list item (or per paragraph). "(none yet)" is no question,
                            and one that is ticked ("- [x]") or crossed out ("~~...~~") is answered
    ## Log                  one list item per line of the log, the newest last: "- 23 Dec 11:02: START ..."

Is a run going on? The log says so itself: a line with START near its beginning starts one, a line
with END ends it (in capitals). Only then does the time since the last change matter: a run that is
quiet for more than LATE_MINUTES may be stuck, for more than SILENT_MINUTES it probably is. A log
without a START, with an END after it, or that nobody changed for a day, is calm: no run going on.
"""
import os
import re

from .journal import clock

LATE_MINUTES = 45           # a run writes a line at least this often
SILENT_MINUTES = 90
OVER_HOURS = 24
MARK_WITHIN = 40            # START and END count in the first so many letters of a line (after its date)

HEADING = re.compile(r"#{1,6}\s+(.*)")
ITEM = re.compile(r" ?(?:[-*+]|\d+[.)])\s+(.*)")
NOTHING = re.compile(r"[(*_\s]*(none|nothing|no questions)( yet)?[)*_.\s]*", re.IGNORECASE)
MARK = re.compile(r"\b(START|END)\b")


def _plain(text: str) -> str:
    return re.sub(r"\*\*|`", "", text).strip()


def _items(lines: list, paragraphs: bool) -> list:
    """The list items, each as one line of text; with paragraphs also the text outside a list."""
    found, joined = [], False       # joined: does the next line belong to the last item?
    for line in lines:
        item = ITEM.match(line)
        if item:
            found.append(item.group(1).strip())
            joined = True
        elif not line.strip():
            joined = False
        elif joined or (found and line.startswith("  ")):
            found[-1] += " " + line.strip()
        elif paragraphs:
            found.append(line.strip())
            joined = True
    return found


def parse(text: str) -> tuple:
    """(the open questions, the lines of the log, oldest first)."""
    parts, part = {"questions": [], "log": []}, None
    level = 0
    for line in text.splitlines():
        heading = HEADING.match(line)
        if not heading:
            if part:
                parts[part].append(line)
            continue
        depth = len(line) - len(line.lstrip("#"))
        name = heading.group(1).strip().lower()
        found = next((key for key in parts if re.match(rf"{key}\b", name)), None)
        if found or depth <= level or not part:     # a smaller heading inside a part doesn't end it
            part, level = found, depth
    questions = [_plain(re.sub(r"^\[ \]\s*", "", q)) for q in _items(parts["questions"], paragraphs=True)
                 if not NOTHING.fullmatch(q) and not q.lower().startswith(("[x]", "~~"))]
    return [q for q in questions if q], [_plain(line) for line in _items(parts["log"], paragraphs=False)]


def going_on(log: list) -> bool:
    """Does the log say a run is going on: a START with no END after it?"""
    marks = [mark for line in log for mark in MARK.findall(line[:MARK_WITHIN])]
    return bool(marks) and marks[-1] == "START"


def _long(minutes: int) -> str:
    return f"{minutes} min" if minutes < 90 else f"{minutes // 60} h {minutes % 60} min"


def look(path: str, now: float):
    """What the windows show of the work log at path, or None when none is set:
    state      "going", "late", "silent", "none" (no run going on) or "unknown" (it can't be read)
    text       the same in a few words; last: the log's last line; questions: the open ones."""
    if not path:
        return None
    try:
        changed = os.path.getmtime(path)
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            questions, log = parse(f.read())
    except OSError as e:
        return {"state": "unknown", "text": "Work log: it can't be read", "last": str(e), "questions": []}
    minutes = max(0, int((now - changed) // 60))
    if not going_on(log) or minutes >= OVER_HOURS * 60:
        state, text = "none", f"No run going on (last line {clock(changed, now)})" if log else "No run going on"
    elif minutes <= LATE_MINUTES:
        state, text = "going", f"Work log: last line {_long(minutes)} ago"
    else:
        state = "silent" if minutes > SILENT_MINUTES else "late"
        text = f"Work log: quiet for {_long(minutes)}"
    return {"state": state, "text": text, "last": log[-1] if log else "", "questions": questions}
