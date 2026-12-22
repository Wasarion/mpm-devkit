"""The work log of a long run: is it alive, what is it on, and what waits for you.

When a Claude session works on its own for hours or days, it writes what it does in a Markdown file.
The "work_log" setting says where that file is. The Moth window and the studio show its last line,
how long ago that line was written, and the questions in it. They only read it.

The file has these two headings (any case, any level; the rest of the file is left alone):
    ## QUESTIONS for ...    one question per list item; text outside the list isn't one. "(none yet)" or
                            "N/A" is no question, and one that is ticked ("- [x]") or crossed out
                            ("~~...~~") is answered
    ## Log                  one list item per line of the log, the newest last: "- 23 Dec 11:02: START ..."

Is a run going on? The log says so itself, with one of these words (in capitals, with or without a
colon) as the first word of a line, after its date and time:
    START, TAKEOVER         a run begins; another session goes on with it
    HANDOVER                a session ends and the run goes on: the next one should write a line soon
    END, FINISHED           the run is over
Only while a run is going on does the time since the last line matter: a run that is quiet for more than
LATE_MINUTES may be stuck, for more than SILENT_MINUTES it probably is. A log without such a word, with
END or FINISHED as the last one, or without a new line for a day, is calm: no run going on.

Only a new last line counts as a sign of life, not any change of the file: you tick a question in it too.
"""
import os
import re

from .journal import clock

LATE_MINUTES = 45           # a run writes a line at least this often
SILENT_MINUTES = 90
OVER_HOURS = 24

HEADING = re.compile(r"#{1,6}\s+(.*)")
ITEM = re.compile(r"(\s*)(?:[-*+]|\d+[.)])\s+(.*)")
RULE = re.compile(r"\s*([-*_])(?:\s*\1){2,}\s*")                        # ---, a line across the page
FENCE = re.compile(r"\s*(`{3,}(?!.*`)|~{3,})")                          # ``` begins and ends a block of code
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
NOTHING = re.compile(r"[\W_]*(?:n[/.]?a|none|nothing|no (?:open |new |more )?questions)"
                     r"(?: (?:yet|now|right now|for now|so far|today|open|left|waiting|at the moment))*[\W_]*",
                     re.IGNORECASE)
MONTH = ("Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|"
         "Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?")
DAY = "(?:Mon|Tue(?:s)?|Wed(?:nes)?|Thu(?:rs)?|Fri|Sat(?:ur)?|Sun)(?:day)?"
WORD = re.compile(r"[^\W_][\w-]*")
OF_A_TIME = re.compile(rf"\d.*|{MONTH}|{DAY}|AM|PM", re.IGNORECASE)      # a word of the date and time before a line
GOING, OVER = ("START", "TAKEOVER", "HANDOVER"), ("END", "FINISHED")


def _plain(text: str) -> str:
    return re.sub(r"\*\*|`", "", text).strip()


def _without_code(lines: list) -> list:
    """The lines outside blocks of code: "# a comment" in one is no heading. A block that never ends
    is no block, so a forgotten ``` hides nothing."""
    out, block, fence = [], [], ""
    for line in lines:
        mark = FENCE.match(line)
        if fence:
            block.append(line)
            if mark and mark.group(1).startswith(fence) and line.strip() == mark.group(1):
                block, fence = [], ""
        elif mark:
            block, fence = [line], mark.group(1)
        else:
            out.append(line)
    return out + block


def _items(lines: list) -> list:
    """The list items, each as one line of text; an item in an item belongs to the outer one."""
    found, joined, margin = [], False, 0        # joined: does the next line belong to the last item?
    for line in lines:
        item = ITEM.fullmatch(line)
        if not line.strip() or RULE.fullmatch(line):
            joined = False
        elif item and (not found or len(item.group(1)) <= margin + 1):
            margin = len(item.group(1))
            found.append(item.group(2).strip())
            joined = True
        elif joined or (found and line.startswith("  ")):
            found[-1] += " " + line.strip()
    return found


def parse(text: str) -> tuple:
    """(the open questions, the lines of the log, oldest first)."""
    parts, part = {"questions": [], "log": []}, None
    level = 0
    for line in _without_code(COMMENT.sub("", text).splitlines()):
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
    questions = [_plain(re.sub(r"^\[ ?\]\s*", "", q)) for q in _items(parts["questions"])
                 if not q.lower().startswith(("[x]", "~~"))]
    return ([q for q in questions if q and not NOTHING.fullmatch(q)], [_plain(line) for line in _items(parts["log"])])


def _mark(line: str) -> str:
    """The line's first word after its date and time, if it is one that starts or ends a run; else ""."""
    first = next((w for w in WORD.findall(line) if not OF_A_TIME.fullmatch(w)), "")
    return first if first in GOING + OVER else ""


def going_on(log: list) -> bool:
    """Does the log say a run is going on? The last of the words above says so."""
    marks = [mark for mark in map(_mark, log) if mark]
    return bool(marks) and marks[-1] in GOING


def _long(minutes: int) -> str:
    return f"{minutes} min" if minutes < 90 else f"{minutes // 60} h {minutes % 60} min"


class WorkLog:
    """The work log at `path` ("": none is set). It remembers when its last line changed; at the first
    look only the file's date can tell."""

    def __init__(self, path: str):
        self.path = path
        self._newest, self._changed = None, 0

    def _last_line_changed(self, log: list, changed: float) -> float:
        newest = (log[-1], log.count(log[-1])) if log else None     # the same words again are a new line too
        if newest and newest != self._newest:       # no line at all: caught while it was being saved
            self._newest, self._changed = newest, changed
        return self._changed if newest else changed

    def look(self, now: float):
        """What the windows show, or None when no work log is set:
        state      "going", "late", "silent", "none" (no run going on) or "unknown" (it can't be read)
        text       the same in a few words; last: the log's last line; questions: the open ones."""
        if not self.path:
            return None
        try:
            changed = os.path.getmtime(self.path)
            with open(self.path, encoding="utf-8-sig", errors="replace") as f:
                questions, log = parse(f.read())
        except OSError as e:
            return {"state": "unknown", "text": "Work log: it can't be read", "last": str(e), "questions": []}
        changed = self._last_line_changed(log, changed)
        minutes = max(0, int((now - changed) // 60))
        if not going_on(log) or minutes >= OVER_HOURS * 60:
            state, text = "none", f"No run going on (last line {clock(changed, now)})" if log else "No run going on"
        elif minutes <= LATE_MINUTES:
            state, text = "going", f"Work log: last line {_long(minutes)} ago"
        else:
            state = "silent" if minutes > SILENT_MINUTES else "late"
            text = f"Work log: quiet for {_long(minutes)}"
        return {"state": state, "text": text, "last": log[-1] if log else "", "questions": questions}
