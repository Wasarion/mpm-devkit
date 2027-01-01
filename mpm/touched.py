"""Which of a mod's tests have to do with what changed (mpm test --changed).

A full run of the main quest's tests takes hours, and most changes touch a few of them. This reads what changed in the repo since
a commit (git), down to the piece: this line of dialogue, stage 58 of this quest, this chair in this cell, this script. Then
it looks for the tests that name that piece:

- a record by its editor ID, or by its number ("forms" in a test, a master's number in a console command);
- a quest's stage by the quest and the number together (a big quest itself is in nearly every test);
- a line of dialogue, a topic or an objective by its words (what "heard", "greet", "pick" and "topic" look for);
- a script by the records it is on, and a fragment by its stage or line;
- a voice file by its line; a test that was changed itself.

A name that more than a quarter of the tests have (COMMON) says nothing about a change, so it picks none, and that is said. So is
each changed piece that no test names: that is a place without a test.

--few keeps only as many tests as it takes to have each changed piece in one of them.
"""
import contextlib
import io
import os
import re
import tempfile
from collections import Counter

from . import ingame, mo2sync, release

COMMON = 0.25           # a name in more of the tests than this picks none of them ...
COMMON_FROM = 8         # ... when it is in more than this many
ITSELF = "the test itself"
SHORTEST = 8            # letters: a shorter line of dialogue ("Ho!") would be found anywhere
TOP_ID = re.compile(r"^([0-9A-Fa-f]{6}):(.+)$")
TEXT_KEYS = ("Value", "String", "DisplayText", "Prompt")
HEX = re.compile(r"(?<![0-9A-Za-z])(?:0x)?([0-9A-Fa-f]{6,8})(?![0-9A-Za-z])")


class Piece:
    """One thing that changed: what to call it, and what a test that is about it would have in it."""

    def __init__(self, label: str, names=(), numbers=(), stages=(), texts=()):
        self.label = label
        self.names = {n.lower() for n in names if n}            # editor IDs and names
        self.numbers = set(numbers)                             # (plugin in small letters, object ID)
        self.stages = {(q.lower(), n, form) for q, n, form in stages}       # (quest's editor ID, stage, its number as in numbers)
        self.texts = {t for t in map(plain, texts) if len(t) >= SHORTEST}

    def add(self, other) -> None:
        for what in ("names", "numbers", "stages", "texts"):
            getattr(self, what).update(getattr(other, what))


def plain(text: str) -> str:
    """Words to compare: no case, no double spaces, and one kind of quotes."""
    return re.sub(r"\s+", " ", text.replace("\u2019", "'").replace("\u2018", "'")).strip().strip("'\"").lower()


# What git knows -------------------------------------------------------------------------------------------------------

def start_of_change(repo: str, base: str) -> str:
    said = release.run_git(repo, "merge-base", base, "HEAD")
    if said is None:
        raise mo2sync.Refused(f"git doesn't know \"{base}\" in {repo} (git fetch first?)")
    return said.decode().strip()


def changed_files(repo: str, mod: str, start: str) -> list:
    """The mod's files that differ from the commit, as paths from the repo's top; also those git doesn't have yet."""
    changed = release.run_git(repo, "diff", "--name-only", "--no-renames", "-z", start, "--", mod)
    new = release.run_git(repo, "ls-files", "--others", "--exclude-standard", "-z", "--", mod)
    if changed is None or new is None:
        raise mo2sync.Refused(f"git couldn't say what changed in {repo}: try again")
    return sorted({p for p in (changed + new).decode("utf-8", "replace").split("\0") if p})


def old_texts(repo: str, start: str, paths: list) -> dict:
    """{path: the file as it was in that commit, "" when it wasn't there}, all with one git."""
    if not paths:
        return {}
    asked = "".join(f"{start}:{p}\n" for p in paths).encode("utf-8")
    said = release.run_git(repo, "cat-file", "--batch", given=asked)
    if said is None:
        raise mo2sync.Refused(f"git couldn't read the files of {start[:8]} in {repo}: try again")
    texts, at = {}, 0
    for path in paths:
        end = said.find(b"\n", at)
        head = said[at:end].rsplit(b" ", 2)
        at = end + 1
        if len(head) == 3 and head[1] == b"blob":
            size = int(head[2])
            texts[path] = said[at:at + size].decode("utf-8", "replace")
            at += size + 1
        else:
            texts[path] = ""            # "... missing"
    return texts


def _now(repo: str, path: str) -> str:
    try:
        with open(os.path.join(repo, *path.split("/")), encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


# What changed in a record's text --------------------------------------------------------------------------------------

def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _value(line: str) -> tuple:
    key, colon, value = line.strip().removeprefix("- ").partition(":")
    return (key, _unquoted(value)) if colon else ("", line.strip())


def _unquoted(value: str) -> str:
    """'It''s' and "say \\"no\\"" as YAML means them."""
    value = value.strip()
    if len(value) > 1 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) > 1 and value[0] == value[-1] == '"':
        return re.sub(r"\\(.)", lambda m: {"n": " ", "r": " ", "t": " "}.get(m.group(1), m.group(1)), value[1:-1])
    return value


def _lines(text: str) -> list:
    """The text's lines; one value over many lines ("Value: >-", as of a book) is made one line."""
    out, deep = [], None
    for line in text.splitlines():
        if deep is not None and (not line.strip() or _indent(line) > deep):
            out[-1] += " " + line.strip()
            continue
        deep = None
        m = re.match(r"( *(?:- )?)[\w ]+: [>|][-+]?\d*$", line)
        if m:
            deep, line = len(m.group(1)) if "-" in m.group(1) else _indent(line), line.rpartition(" ")[0]
        out.append(line)
    return out


IDENTITY = ("EditorID", "FormKey", "Index", "ID", "Name")


def lines_with_place(text: str) -> list:
    """[(the items a line is in, outermost first, the line)]. An item is {"EditorID": ..., "FormKey": ..., "Index": ...,
    "under": the list's name}: whatever of these it says itself."""
    out, open_items, keys = [], [{"indent": -1}], {}
    for line in _lines(text):
        if not line.strip():
            continue
        indent, starts = _indent(line), line.lstrip().startswith("- ")
        while len(open_items) > 1 and (indent < open_items[-1]["indent"] or (starts and indent <= open_items[-1]["indent"])):
            open_items.pop()
        keys = {i: k for i, k in keys.items() if i <= indent}
        if starts:
            open_items.append({"indent": indent, "under": keys.get(indent, "")})
        key, value = _value(line)
        level = indent + 2 if starts else indent
        if key in IDENTITY and level == (open_items[-1]["indent"] + 2 if len(open_items) > 1 else 0):
            open_items[-1].setdefault(key, value)
        if key and not value:
            keys[level] = key
        out.append((tuple(open_items), line.strip()))
    return out


def _who(items: tuple) -> tuple:
    return tuple(next((f"{i.get('under', '')}/{i[k]}" for k in IDENTITY if i.get(k)), i.get("under", "")) for i in items)


def changed_lines(old: str, new: str) -> list:
    """[(the items it is in, the line)] of each line that is only in one of the two. Where a whole item only moved (the CK writes
    lists in another order), nothing changed."""
    a, b = lines_with_place(old), lines_with_place(new)
    count_a, count_b = Counter((_who(i), line) for i, line in a), Counter((_who(i), line) for i, line in b)
    out = []
    for lines, less in ((b, count_b - count_a), (a, count_a - count_b)):
        for items, line in lines:
            if less[(_who(items), line)] > 0:
                less[(_who(items), line)] -= 1
                out.append((items, line))
    return out


def _number(form_key: str) -> set:
    m = TOP_ID.match(form_key or "")
    return {(m.group(2).lower(), int(m.group(1), 16))} if m else set()


def _texts(lines) -> set:
    return {value for key, value in map(_value, lines) if key in TEXT_KEYS and value}


def _all_texts(text: str) -> set:
    return _texts(_lines(text))


def _topic_of(path: str) -> str:
    return path.split("/Responses/")[0] + "/RecordData.yaml" if "/Responses/" in path else ""


def piece_of_line(path: str, texts: list, topic: str) -> Piece:
    """One response (or a topic itself). texts: what its file says now and said before; topic: the text of the topic's own file."""
    top = next((lines[0][0][0] for lines in map(lines_with_place, texts) if lines), {})
    words = set().union(*map(_all_texts, texts))
    ask = topic or next(filter(None, texts), "")
    prompt = {value for items, line in lines_with_place(ask) for key, value in [_value(line)] if key == "Value" and len(items) == 1 and value}
    asked = (lines_with_place(topic) or [(({},), "")])[0][0][0]
    say = sorted(words, key=len)[-1:] or sorted(prompt)
    return Piece(f"line \"{say[0][:60]}\"" if say else f"topic {top.get('EditorID') or top.get('FormKey', path)}",
                 names=[top.get("EditorID", ""), asked.get("EditorID", "")],
                 numbers=_number(top.get("FormKey")) | _number(asked.get("FormKey")), texts=[*words, *prompt])


def pieces_of_record(path: str, old: str, new: str, topic: str = "") -> list:
    """The pieces that changed in one file of a plugin's text. topic: the text of the topic's own file, for a response."""
    changes = changed_lines(old, new)
    if not changes:
        return []
    top = (lines_with_place(new) or lines_with_place(old))[0][0][0]
    own = top.get("EditorID", "")
    if "/DialogTopics/" in path:
        return [piece_of_line(path, [new, old], topic)]
    everything, form = [*lines_with_place(new), *lines_with_place(old)], next(iter(_number(top.get("FormKey"))), None)
    found = {}
    for items, line in changes:
        inner = next((i for i in reversed(items[1:]) if i.get("EditorID") or i.get("FormKey") or i.get("under") in ("Stages", "Objectives", "Aliases")),
                     None)
        if inner is None:
            piece = Piece(f"{os.path.basename(os.path.dirname(path)).split(' - ')[0] if path.endswith('RecordData.yaml') else own or top.get('FormKey', path)}",
                          names=[own], numbers=_number(top.get("FormKey")))
        elif inner.get("under") == "Stages":
            stage = int(inner.get("Index", "0"))        # Spriggit leaves a 0 out
            piece = Piece(f"{own} stage {stage}", stages=[(own, stage, form)])
        elif inner.get("under") == "Objectives":
            # by its words, also when something else of it changed
            whole = [x for place, x in everything if any(i.get("under") == "Objectives" and i.get("Index") == inner.get("Index") for i in place)]
            piece = Piece(f"{own} objective {inner.get('Index', '0')}", texts=_texts(whole))
        elif inner.get("under") == "Aliases":
            piece = Piece(f"{own} alias {inner.get('Name', inner.get('ID', '?'))}", names=[inner.get("Name", "")])
        else:
            name = inner.get("EditorID") or inner.get("FormKey")
            piece = Piece(f"{name} in {own}" if own else name, names=[inner.get("EditorID", "")], numbers=_number(inner.get("FormKey")))
        if piece.label in found:
            found[piece.label].add(piece)
        else:
            found[piece.label] = piece
    return list(found.values())


# Scripts and voices ---------------------------------------------------------------------------------------------------

def _functions(source: str) -> dict:
    """{a function's or event's name in small letters: its text}, and "" for what is outside them."""
    out, name = {"": []}, ""
    for line in source.splitlines():
        m = re.match(r"\s*(?:\w+(?:\[\])?\s+)?(?:function|event)\s+(\w+)", line, re.I)
        if m:
            name = m.group(1).lower()
            out.setdefault(name, [])
        out[name].append(line.strip())
        if re.match(r"\s*end(?:function|event)\b", line, re.I):
            name = ""
    return out


def pieces_of_script(name: str, old: str, new: str, records: dict) -> list:
    """The records a changed script is on. records: {path: text} of the plugins' text."""
    a, b = _functions(old), _functions(new)
    changed = {f for f in a.keys() | b.keys() if a.get(f) != b.get(f)}
    fragments = {f for f in changed if f.startswith("fragment_")}
    piece, word, stages = Piece(f"script {name}", names=[name]), re.compile(rf"\b{re.escape(name)}\b", re.I), []
    for path, text in records.items():
        if not word.search(text):
            continue
        lines = lines_with_place(text)
        top = lines[0][0][0]
        if "/DialogTopics/" in path:
            piece.add(piece_of_line(path, [text], records.get(_topic_of(path), "")))
        elif fragments and not changed - fragments - {""} and re.search(r"^Stages:", text, re.M):
            entries = {}                        # "- Stage: 35" ... "FragmentName: Fragment_12"; stage 0 isn't written
            for items, line in lines:
                entry = next((i for i in reversed(items) if i.get("under") == "Fragments"), None)
                if entry is not None:
                    entries.setdefault(id(entry), {}).update([_value(line)])
            own, form = top.get("EditorID", ""), next(iter(_number(top.get("FormKey"))), None)
            for stage in sorted({int(e.get("Stage", "0")) for e in entries.values() if e.get("FragmentName", "").lower() in fragments}):
                stages.append(Piece(f"the script of {own} stage {stage}", stages=[(own, stage, form)]))
        else:
            for items, line in lines:
                if word.search(line):
                    who = next((i for i in reversed(items) if i.get("EditorID") or i.get("FormKey")), top)
                    alias = next((i for i in reversed(items) if i.get("under") == "Aliases"), None)
                    piece.add(Piece("", names=[who.get("EditorID", ""), alias.get("Name", "") if alias else ""],
                                    numbers=_number(who.get("FormKey"))))
    return stages or [piece]


def pieces(repo: str, mod: str, start: str, tests: list) -> tuple:
    """([Piece], {the names of tests that were changed themselves}). tests: as ingame.load_tests gives them now."""
    paths = changed_files(repo, mod, start)
    wanted = [p for p in paths if (p.startswith(f"{mod}/source/spriggit/") and p.endswith(".yaml"))
              or p.lower().endswith(".psc")]
    old = old_texts(repo, start, wanted)
    found, records, edited = [], None, None

    def all_records() -> dict:
        nonlocal records
        if records is None:
            records = {}
            for top, _, names in os.walk(os.path.join(repo, mod, "source", "spriggit")):
                for n in names:
                    if n.endswith(".yaml"):
                        rel = os.path.relpath(os.path.join(top, n), repo).replace(os.sep, "/")
                        records[rel] = _now(repo, rel)
        return records

    for path in paths:
        if path == f"{mod}/mod.json" or path.startswith(f"{mod}/dialogue/"):
            edited = changed_tests(repo, mod, start, tests) if edited is None else edited
        elif path.lower().endswith(".psc") and "/script-tests/" not in path:
            found += pieces_of_script(os.path.splitext(os.path.basename(path))[0], old[path], _now(repo, path), all_records())
        elif path in old and path.endswith(".yaml"):
            topic = _now(repo, _topic_of(path)) if _topic_of(path) else ""
            found += pieces_of_record(path, old[path], _now(repo, path), topic)
        elif "/Sound/Voice/" in path:
            m = re.search(r"/([^/]+\.es[plm])/[^/]+/[^/]*?_([0-9A-Fa-f]{8})_\d+\.\w+$", path, re.I)
            key = f"{int(m.group(2), 16) & 0xFFFFFF:06X}:{m.group(1)}".lower() if m else ""
            said = next((r for r, t in all_records().items() if "/Responses/" in r and f"formkey: {key}" in t[:200].lower()), "") if m else ""
            piece = piece_of_line(said, [all_records()[said]], all_records().get(_topic_of(said), "")) if said else Piece(os.path.basename(path))
            piece.label = "voice of " + piece.label
            found.append(piece)
    by_label = {}
    for p in found:
        if p.label in by_label:
            by_label[p.label].add(p)
        else:
            by_label[p.label] = p
    return list(by_label.values()), edited or set()


def changed_tests(repo: str, mod: str, start: str, tests: list) -> set:
    """The tests that are new, or not as they were in that commit. Some are made from dialogue/*.md, and need the quests' text for
    their forms, so those files are put in a scratch folder as they were, and the tests are read there as always."""
    listed = release.run_git(repo, "ls-tree", "-r", "-z", "--name-only", start, "--", f"{mod}/mod.json", f"{mod}/dialogue", f"{mod}/source/spriggit")
    paths = [p for p in (listed or b"").decode("utf-8", "replace").split("\0") if p and ("/source/spriggit/" not in p or "/Quests/" in p)]
    with tempfile.TemporaryDirectory(prefix="mpm-touched-") as scratch:
        for path, text in old_texts(repo, start, paths).items():
            to = os.path.join(scratch, *path.split("/"))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            with open(to, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):    # its notes are about old files
                before = {t["name"]: t for t in ingame.load_tests(os.path.join(scratch, mod))}
        except ingame.Refused:
            before = {}         # no tests then, or none that could be read: all of them are new
    return {t["name"] for t in tests if before.get(t["name"]) != t}


# The tests ------------------------------------------------------------------------------------------------------------

class InTest:
    """What a test names."""

    def __init__(self, test: dict):
        strings, steps = [], []
        self.numbers = set()
        named = {}
        for name, form in (test.get("forms") or {}).items():
            if isinstance(form, (list, tuple)) and len(form) == 2:
                named[name] = (str(form[0]).lower(), int(str(form[1]), 16) & 0xFFFFFF)
                self.numbers.add(named[name])
            strings += _strings(form)
        for step in test["steps"]:
            own = _strings(step)
            strings += own
            uses = {named[n] for n in re.findall(r"\{(\w+)\}", " ".join(own)) if n in named}
            steps.append((" ".join(own).lower() + " " + " ".join(map(str, _numbers(step))), uses))
        self.steps = steps
        self.text = "\n".join(strings).lower()
        self.words = set(re.findall(r"\w+", self.text))
        self.says = [s for s in map(plain, strings) if len(s) >= SHORTEST]
        self.numbers |= {("skyrim.esm", int(h, 16)) for h in HEX.findall(self.text)
                         if int(h, 16) < 0x1000000 and re.search(r"\d", h)}         # "decade" is a word

    def has(self, kind: str, what) -> bool:
        if kind == "names":
            return what in self.words if re.fullmatch(r"\w+", what) else what in self.text
        if kind == "numbers":
            return what in self.numbers
        if kind == "stages":
            quest, number, form = what
            return any((form in uses or re.search(rf"\b{re.escape(quest)}\b", s)) and re.search(rf"(?<!\d){number}(?!\d)", s)
                       for s, uses in self.steps)
        return any(says in what or what in says for says in self.says)


def _strings(value) -> list:
    if isinstance(value, str):
        return [value]
    values = value.values() if isinstance(value, dict) else value if isinstance(value, (list, tuple)) else ()
    return [s for v in values for s in _strings(v)]


def _numbers(value) -> list:
    if isinstance(value, bool):
        return []
    if isinstance(value, int):
        return [value]
    values = value.values() if isinstance(value, dict) else value if isinstance(value, (list, tuple)) else ()
    return [n for v in values for n in _numbers(v)]


class Choice:
    def __init__(self):
        self.tests = {}         # a test's name: [why]
        self.common = {}        # a name too many tests have: how many
        self.without = []       # the changed pieces no test names


def choose(tests: list, changed: list, edited=()) -> Choice:
    choice, known = Choice(), {t["name"]: InTest(t) for t in tests}
    most = max(COMMON_FROM, COMMON * len(tests))
    why = {name: [] for name in known}
    for name in known:
        if name in edited:
            why[name].append(ITSELF)
    for piece in changed:
        hit, common = set(), False
        for kind in ("names", "numbers", "stages", "texts"):
            for what in getattr(piece, kind):
                has = {name for name, t in known.items() if t.has(kind, what)}
                if len(has) > most:
                    common = True
                    choice.common[what if isinstance(what, str) else f"{what[0]} {what[1]}"] = len(has)
                else:
                    hit |= has
        for name in hit:
            why[name].append(piece.label)
        if not hit and not common:
            choice.without.append(piece.label)
    choice.tests = {name: reasons for name, reasons in why.items() if reasons}
    return choice


def few(choice: Choice, tests: list) -> Choice:
    """The fewest steps that still have each changed piece in one test: again and again the test that adds the most new pieces
    for its length. A test that was changed itself always stays."""
    steps = {t["name"]: len(t["steps"]) + 5 for t in tests}        # 5: loading its save
    left = {label for why in choice.tests.values() for label in why}
    picked = {name for name, why in choice.tests.items() if ITSELF in why}
    for name in picked:
        left -= set(choice.tests[name])
    while left:
        best = max(choice.tests, key=lambda n: (len(left & set(choice.tests[n])) / steps[n], n))
        picked.add(best)
        left -= set(choice.tests[best])
    less = Choice()
    less.tests, less.common, less.without = {n: w for n, w in choice.tests.items() if n in picked}, choice.common, choice.without
    return less


def _by_place(labels: list) -> list:
    """"A in cell", "B in cell" -> "2 things in cell"."""
    def place(label):
        return label.rpartition(" in ")[2] if " in " in label and not label.startswith(("line ", "voice ")) else None
    many = {p: n for p, n in Counter(map(place, labels)).items() if p and n > 2}
    return [f"{n} things in {p}" for p, n in sorted(many.items())] + [label for label in labels if place(label) not in many]


def for_mod(repo: str, mod: str, tests: list, base: str = "origin/main") -> Choice:
    found, edited = pieces(repo, mod, start_of_change(repo, base), tests)
    return choose(tests, found, edited)


def describe(choice: Choice, most: int = 12) -> list:
    """The lines that say why these tests, and what has none."""
    lines = [f"  {name}\n      for {', '.join(why[:3])}" + (f" and {len(why) - 3} more" if len(why) > 3 else "")
             for name, why in choice.tests.items()]
    if choice.common:
        lines.append("Too common to pick a test by: " + ", ".join(f"{n} (in {c} tests)" for n, c in sorted(choice.common.items())))
    if choice.without:
        shown = _by_place(choice.without)
        lines.append(f"Changed, and no test names it ({len(choice.without)}): " + "; ".join(shown[:most])
                     + (f"; and {len(shown) - most} more" if len(shown) > most else ""))
    return lines
