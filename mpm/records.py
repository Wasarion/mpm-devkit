"""A quick index of plugin records, from their Spriggit text: who is this, where is it, who uses it.

The game's own plugins as text are about 250,000 files. Searching them with grep takes minutes and prints far
too much. This reads each file once into one small database (SQLite, part of Python) in the builds folder, and
then every question takes a moment:
- find():   records and placed references by name, by what they're called in the game, by words someone says, or by form ID;
- uses():   the records that name this one;
- placed(): where it stands;
- near():   what stands around a point.
compact() shows one record without the lines nobody reads (other languages, version numbers, face shapes), and
with each form ID followed by its name.

A source is one plugin's text folder. One that changed since it was read (Source.stamp) is read again by itself.
Only text is read; nothing here writes to a plugin.
"""
import math
import os
import re
import sqlite3
from collections import namedtuple
from concurrent.futures import ProcessPoolExecutor

FORM = re.compile(r"\b([0-9A-Fa-f]{6}):([^\n:'\"]+?\.es[mpl])\b")
ITEM = re.compile(r"^( *)- (?:MutagenObjectType: \w+|FormKey: .*)$")
VERSION = 4         # of the database's own layout: another number means it is made again
CHUNK = 400         # files per piece of work
NOISE = {"FormVersion", "VersionControl", "Version2", "MajorRecordFlagsRaw", "IsCompressed", "SkyrimMajorRecordFlags",
         "Fluff", "FaceMorph", "FaceParts", "TintLayers", "TextureLighting", "HeadTexture", "ObjectBounds",
         "NavigationMeshes", "Landscape", "OcclusionData", "Persistent", "Temporary", "PersistentTimestamp",
         "TemporaryTimestamp", "PersistentUnknownGroupData", "TemporaryUnknownGroupData", "LargeReferences",
         "SubCells", "TopCell", "OffsetData", "MaxHeight", "PlayerSkills"}
NOISE_START = re.compile(r"^(Unknown|Unused|Timestamp|UnknownGroup)")

Source = namedtuple("Source", "plugin folder stamp")
Record = namedtuple("Record", "plugin form edid name type path place base x y z")
Placed = namedtuple("Placed", "plugin form edid base place x y z turn")    # turn: degrees about Z, as the CK shows it


class NotFound(Exception):
    pass


# --- reading the text ---------------------------------------------------------------------------------
def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _block_end(lines: list, start: int) -> int:
    """The line after the block that lines[start] opens ("Name:" and everything under it)."""
    level, i = _indent(lines[start]), start + 1
    while i < len(lines):
        line = lines[i]
        if line.strip():
            n = _indent(line)
            # a list may stand at its key's own indent: "Values:" / "- Language: ..."
            if n < level or (n == level and not (line.lstrip().startswith("- ") and not lines[start].lstrip().startswith("- "))):
                break
        i += 1
    return i


def _words(text: str) -> str:
    text = " ".join(text.split())
    if len(text) > 1 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1].replace("''", "'") if text[0] == "'" else text[1:-1]
    return text


def english(block: list) -> str:
    """The English words of a text in every language, or of one with only a Value."""
    for i, line in enumerate(block):
        key, _, value = line.strip().partition(": ")
        if key.rstrip(":") == "Value" or (key == "String" and i and block[i - 1].strip() == "- Language: English"):
            value = value if _ else ""
            level, more = _indent(line), []
            for after in block[i + 1:]:
                if after.strip() and _indent(after) <= level:
                    break
                more.append(after.strip())
            if value.strip() in (">-", ">", "|-", "|", ">+", "|+"):
                value = ""
            return _words(" ".join([value, *more]))
    return ""


def _localised(lines: list, i: int) -> bool:
    return lines[i].rstrip().endswith(":") and i + 1 < len(lines) and lines[i + 1].lstrip().startswith("TargetLanguage:")


def _split(text: str):
    """(the record's own lines, [the lines of each placed reference in it])."""
    lines, own, refs, i = text.splitlines(), [], [], 0
    while i < len(lines):
        if lines[i].strip() in ("Persistent:", "Temporary:") and i + 1 < len(lines) and ITEM.match(lines[i + 1]):
            end, level, at = _block_end(lines, i), _indent(lines[i + 1]), i + 1
            for j in range(i + 2, end + 1):
                if j == end or (lines[j].startswith(" " * level + "- ")):
                    refs.append(lines[at:j])
                    at = j
            own.append(lines[i])
            i = end
        else:
            own.append(lines[i])
            i += 1
    return own, refs


def _value(lines: list, key: str) -> str:
    for line in lines:
        if line.lstrip(" -").startswith(key + ": "):
            return line.split(": ", 1)[1].strip()
    return ""


def _placement(ref: list) -> tuple:
    """([x, y, z], turn about Z in degrees) from a reference's Placement block. A door's TeleportDestination
    has a Position and Rotation too: those say where it leads, not where it stands. Spriggit leaves out what is
    0, 0, 0 (and writes "Placement: {}" when both are); a reference without a Placement stands nowhere."""
    at = next((i for i, line in enumerate(ref) if line.strip() in ("Placement:", "Placement: {}")), None)
    block = ref[at + 1:_block_end(ref, at)] if at is not None else []
    position, rotation = _value(block, "Position"), _value(block, "Rotation")
    xyz = [float(n) for n in position.split(",")] if position else [None if at is None else 0.0] * 3
    turn = math.degrees(float(rotation.split(",")[2])) % 360 if rotation else 0.0
    return xyz, round(turn, 4) % 360


def _forms(lines: list, own: str) -> set:
    return {f"{a.upper()}:{b}" for line in lines for a, b in FORM.findall(line)} - {own}


def read_file(path: str, rel: str):
    """(record row or None, reference rows, {(form, used form)}) from one file."""
    with open(path, encoding="utf-8", errors="replace") as f:
        own, refs = _split(f.read())
    top = [line for line in own if line[:1] not in (" ", "-")]
    form = _value(top, "FormKey")
    if not form:
        return None, [], set()
    parts = rel.split("/")
    kind, edid = parts[0], _value(top, "EditorID")
    said = [english(own[i:_block_end(own, i)]) for i in range(len(own))
            if _localised(own, i) and own[i].strip() in (("Text:", "Prompt:") if "Responses" in parts else ("Name:",))
            and (_indent(own[i]) == 0 or "Responses" in parts)]
    world = parts[1].split(" - ")[0] if kind == "Worldspaces" and len(parts) > 2 else ""
    row = (form, edid, " / ".join(s for s in said if s), "DialogResponses" if "Responses" in parts else kind, rel, world)
    use = {(form, f) for f in _forms([line for line in own if not line.startswith("FormKey:")], form)}
    places = []
    for ref in refs:
        its = _value(ref[:8], "FormKey")
        base = _value(ref, "Base")
        if not its or not base:
            continue
        at, turn = _placement(ref)
        places.append((its, _value(ref, "EditorID"), base, world or edid or form, rel, *at, turn))
        use |= {(its, f) for f in _forms(ref, its) if f != base}
    return row, places, use


def _read_some(job):
    folder, rels = job
    return [read_file(os.path.join(folder, rel), rel) for rel in rels]


GAME_ORDER = ["skyrim.esm", "update.esm", "dawnguard.esm", "hearthfires.esm", "dragonborn.esm"]


def load_rank(plugin: str) -> tuple:
    """Where a plugin stands in the load order: the game's own masters first in the game's order, then the
    others by name (USSEP and ours). A later one wins."""
    name = plugin.lower()
    return (GAME_ORDER.index(name), "") if name in GAME_ORDER else (len(GAME_ORDER), name)


# --- the database -------------------------------------------------------------------------------------
def source(folder: str) -> Source:
    """A plugin's text folder, with a stamp that changes when its files do. The vanilla text is written once
    by Spriggit, so its folder's meta file is enough; a mod of ours is small, so each file counts."""
    name = os.path.basename(os.path.normpath(folder))
    if name.lower().startswith("moth priest"):
        files = [os.stat(os.path.join(top, n)) for top, _, names in os.walk(folder) for n in names]
        stamp = f"{len(files)} {max((s.st_mtime_ns for s in files), default=0)} {sum(s.st_size for s in files)}"
    else:
        meta = os.path.join(folder, "spriggit-meta.json")
        stamp = str(os.stat(meta if os.path.isfile(meta) else folder).st_mtime_ns)
    return Source(name, os.path.abspath(folder), stamp)


def sources_in(folder: str) -> list:
    """Each plugin's text folder inside this one, in name order."""
    if not os.path.isdir(folder):
        return []
    return [source(os.path.join(folder, n)) for n in sorted(os.listdir(folder))
            if n.lower().endswith((".esm", ".esp", ".esl")) and os.path.isdir(os.path.join(folder, n))]


class Index:
    def __init__(self, path: str, say=lambda text: None, workers: int = 0):
        self.say, self.workers = say, workers
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, timeout=600)
        if self.db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
            for name in ("sources", "records", "refs", "uses"):
                self.db.execute(f"DROP TABLE IF EXISTS {name}")
            self.db.executescript(f"""
                CREATE TABLE sources(id INTEGER PRIMARY KEY, plugin TEXT, folder TEXT UNIQUE, stamp TEXT);
                CREATE TABLE records(src INT, form TEXT, edid TEXT, name TEXT, type TEXT, path TEXT, world TEXT);
                CREATE TABLE refs(src INT, form TEXT, edid TEXT, base TEXT, place TEXT, path TEXT, x REAL, y REAL, z REAL, rz REAL);
                CREATE TABLE uses(src INT, form TEXT, used TEXT);
                CREATE INDEX r_form ON records(form); CREATE INDEX r_edid ON records(edid COLLATE NOCASE);
                CREATE INDEX p_form ON refs(form); CREATE INDEX p_base ON refs(base); CREATE INDEX p_place ON refs(place COLLATE NOCASE, x);
                CREATE INDEX p_edid ON refs(edid COLLATE NOCASE) WHERE edid <> '';
                CREATE INDEX u_used ON uses(used);
                PRAGMA user_version = {VERSION};""")
        self.use = []

    def close(self):
        self.db.close()

    def refresh(self, sources: list) -> None:
        """Reads each source that is new or changed, and asks only these from now on."""
        self.use = []
        for s in sources:
            row = self.db.execute("SELECT id, stamp FROM sources WHERE folder = ?", (s.folder,)).fetchone()
            if not row or row[1] != s.stamp:
                self._read(s, row and row[0])
            self.use.append(self.db.execute("SELECT id FROM sources WHERE folder = ?", (s.folder,)).fetchone()[0])

    def _read(self, s: Source, old) -> None:
        rels = [os.path.relpath(os.path.join(top, n), s.folder).replace(os.sep, "/")
                for top, _, names in os.walk(s.folder) for n in names
                if n.endswith(".yaml") and n != "GroupRecordData.yaml"]
        jobs = [(s.folder, rels[i:i + CHUNK]) for i in range(0, len(rels), CHUNK)]
        self.say(f"reading {s.plugin}: {len(rels)} files (only when it has changed)")
        with self.db:       # all of it or nothing
            if old:
                for table in ("records", "refs", "uses"):
                    self.db.execute(f"DELETE FROM {table} WHERE src = ?", (old,))
                self.db.execute("DELETE FROM sources WHERE id = ?", (old,))
            src = self.db.execute("INSERT INTO sources(plugin, folder, stamp) VALUES(?, ?, ?)", tuple(s)).lastrowid
            if len(jobs) > 8 and self.workers != 1:
                with ProcessPoolExecutor(self.workers or None) as pool:
                    for done in pool.map(_read_some, jobs):
                        self._keep(src, done)
            else:
                for job in jobs:
                    self._keep(src, _read_some(job))

    def _keep(self, src: int, done: list) -> None:
        self.db.executemany("INSERT INTO records VALUES(?,?,?,?,?,?,?)", [(src, *row) for row, _, _ in done if row])
        self.db.executemany("INSERT INTO refs VALUES(?,?,?,?,?,?,?,?,?,?)", [(src, *p) for _, places, _ in done for p in places])
        self.db.executemany("INSERT INTO uses VALUES(?,?,?)", [(src, *u) for _, _, use in done for u in use])

    # --- asking ---
    def _ask(self, kind: str, where: str, values=(), limit: int = 500) -> list:
        ids = ",".join(map(str, self.use)) or "0"
        what = ("s.plugin, t.form, t.edid, t.name, t.type, t.path, t.world, '', NULL, NULL, NULL" if kind == "records"
                else "s.plugin, t.form, t.edid, '', 'ref', t.path, t.place, t.base, t.x, t.y, t.z")
        return [Record(*r) for r in self.db.execute(
            f"SELECT {what} FROM {kind} t JOIN sources s ON s.id = t.src WHERE t.src IN ({ids}) AND ({where}) LIMIT {int(limit)}", values)]

    def by_form(self, form: str) -> list:
        return self._ask("records", "t.form = ?", (form,)) + self._ask("refs", "t.form = ?", (form,))

    def find(self, text: str, kind: str = "") -> list:
        """Exact matches alone when there are any; else everything that has the text in it."""
        more, extra = (" AND t.type LIKE ?", (kind + "%",)) if kind else ("", ())
        form = re.fullmatch(r"(?:0x)?([0-9A-Fa-f]{6,8})(?::(.+))?", text.strip())
        if form and form.group(2):
            return self.by_form(f"{form.group(1)[-6:].upper()}:{form.group(2)}")
        found = []
        if form:
            end = form.group(1)[-6:].upper() + ":%"
            found = self._ask("records", "t.form LIKE ?" + more, (end, *extra)) + ([] if kind else self._ask("refs", "t.form LIKE ?", (end,)))
        found = found or self._ask("records", "t.edid = ? COLLATE NOCASE" + more, (text, *extra)) \
            + ([] if kind else self._ask("refs", "t.edid <> '' AND t.edid = ? COLLATE NOCASE", (text,)))
        if found:
            return found
        like = "%" + text.replace("*", "%") + "%"
        return self._ask("records", "(t.edid LIKE ? OR t.name LIKE ?)" + more, (like, like, *extra)) \
            + ([] if kind else self._ask("refs", "t.edid <> '' AND t.edid LIKE ?", (like,)))

    def name_of(self, form: str) -> str:
        for r in self.by_form(form):
            if r.edid or r.name:
                return r.edid or f'"{r.name}"'
        return ""

    def uses(self, form: str) -> list:
        ids = ",".join(map(str, self.use)) or "0"
        forms = [f for f, in self.db.execute(f"SELECT DISTINCT form FROM uses WHERE used = ? AND src IN ({ids})", (form,))]
        return [r for f in forms for r in self.by_form(f)[:1]]

    def by_edid(self, edid: str, kind: str = "") -> list:
        """The records with exactly this editor ID (any case), only of this type when one is given."""
        if kind:
            return self._ask("records", "t.edid = ? COLLATE NOCASE AND t.type = ?", (edid, kind))
        return self._ask("records", "t.edid = ? COLLATE NOCASE", (edid,))

    def placed_in(self, place: str) -> list:
        """Every reference in a cell (by its editor ID) or worldspace, with its turn: [Placed]."""
        ids = ",".join(map(str, self.use)) or "0"
        return [Placed(*r) for r in self.db.execute(
            "SELECT s.plugin, t.form, t.edid, t.base, t.place, t.x, t.y, t.z, t.rz FROM refs t JOIN sources s ON s.id = t.src "
            f"WHERE t.src IN ({ids}) AND t.place = ? COLLATE NOCASE", (place,))]

    def kit_pieces(self, prefix: str) -> dict:
        """{cell or worldspace: [Placed]} of every reference whose base's editor ID starts with these letters
        ("Dwe": the Dwarven kit's pieces, and its clutter too). The Placed's edid is the base's editor ID.
        A record or reference that a later plugin changes (Update.esm, a DLC, USSEP) counts once, as that
        plugin has it: the game's load order decides, as it does in the game."""
        ids = ",".join(map(str, self.use)) or "0"
        rank = {plugin: load_rank(plugin) for plugin, in self.db.execute(f"SELECT plugin FROM sources WHERE id IN ({ids})")}
        names = {}
        for plugin, form, edid in self.db.execute(
                f"SELECT s.plugin, t.form, t.edid FROM records t JOIN sources s ON s.id = t.src WHERE t.src IN ({ids})"
                " AND lower(substr(t.edid, 1, ?)) = lower(?)", (len(prefix), prefix)):
            if form not in names or rank[plugin] >= names[form][0]:
                names[form] = (rank[plugin], edid)
        if not names:
            return {}
        best = {}
        for r in self.db.execute(
                "SELECT s.plugin, t.form, '', t.base, t.place, t.x, t.y, t.z, t.rz FROM refs t JOIN sources s ON s.id = t.src "
                f"WHERE t.src IN ({ids}) AND t.x IS NOT NULL"):
            if r[3] in names and (r[1] not in best or rank[r[0]] >= best[r[1]][0]):
                best[r[1]] = (rank[r[0]], r)
        out = {}
        for _, r in best.values():
            out.setdefault(r[4], []).append(Placed(*r[:2], names[r[3]][1], *r[3:]))
        return out

    def placed(self, form: str) -> list:
        return self._ask("refs", "t.base = ?", (form,))

    def near(self, place: str, at: tuple, within: float) -> list:
        """What stands within so many units of a point (across, or in all three directions when a height is given),
        in a cell or a worldspace (Tamriel); nearest first."""
        x, y = at[:2]
        found = self._ask("refs", "t.place = ? COLLATE NOCASE AND t.x BETWEEN ? AND ? AND t.y BETWEEN ? AND ?",
                          (place, x - within, x + within, y - within, y + within), limit=100000)

        def away(r):
            return sum((a - b) ** 2 for a, b in zip((r.x, r.y, r.z), at)) ** 0.5
        return sorted(((away(r), r) for r in found if away(r) <= within), key=lambda pair: pair[0])


# --- showing one record -------------------------------------------------------------------------------
def text_of(folder: str, r: Record) -> list:
    """The lines of this record, or of this one reference out of its cell's file."""
    with open(os.path.join(folder, r.path), encoding="utf-8", errors="replace") as f:
        own, refs = _split(f.read())
    if r.type != "ref":
        return own
    for ref in refs:
        if _value(ref[:8], "FormKey") == r.form:
            level = _indent(ref[0])
            return [(" " if i == 0 else line[level:level + 1]) + line[level + 1:] for i, line in enumerate(ref)]
    raise NotFound(f"{r.form} isn't in {r.path} any more")


def compact(lines: list, name_of=lambda form: "", long: int = 300) -> list:
    """The lines worth reading: one language, no version numbers or face shapes, a name after each form ID."""
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        key = line.strip().lstrip("- ").split(":")[0]
        if key in NOISE or NOISE_START.match(key):
            i = _block_end(lines, i)
            continue
        if _localised(lines, i):
            end = _block_end(lines, i)
            words = english(lines[i + 1:end])
            out.append(f"{line} {words[:long]}" + ("..." if len(words) > long else ""))
            i = end
            continue

        def named(m):
            name = name_of(f"{m.group(1).upper()}:{m.group(2)}") if key != "FormKey" else ""
            return m.group(0) + (f" ({name})" if name else "")
        out.append(FORM.sub(named, line))
        i += 1
    return out
