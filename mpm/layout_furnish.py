"""Furnish a room as the game does: find vanilla rooms built like it, and copy what stands in one of them.

A room of a layout is the pieces with one name and a number (no1, no2 ... of the room "no"). A vanilla room is built
like it when the same kinds of pieces stand the same way to each other, the whole turned by 0, 90, 180 or 270
degrees. What stands inside the same box there becomes layout lines, moved and turned with the room: position, turn,
tilt, scale and a light's own radius and fade.
Left out: walls and doors (the layout's own), containers and anything with a script or a trap (their loot and
their quests are ours to choose), markers, enemies, and what only appears later in the game's own quests.

Only the layout file is written, and only with --apply.
"""
import math
import re
from collections import Counter, defaultdict, namedtuple

from . import joins, layout_text, records

SNAP = 12           # units: a vanilla piece this near is in the same place
ROOF, FLOOR = 300, 100      # units above and below the room's pieces that still belong to it
COPIED = {"Statics", "MoveableStatics", "Lights", "Furniture", "MiscItems", "Florae", "Trees", "Ingestibles", "Ingredients"}
SKIP = re.compile(r"Marker|Corpse|Decal|^Lvl|defaultAct|^Dummy|Door|FXcamera|Portal|^FXWaterfall", re.IGNORECASE)
SHELL = re.compile(r"(Cor|Wall|Mid|[1-4]way|EndCap|Ramp|Facade)(?!.*(Shelf|Counter))")     # in the name of a room's or hall's own piece
HIDDEN = 0x800 | 0x20       # record flags: starts disabled, deleted

Match = namedtuple("Match", "place turn dx dy dz same filled")      # ours = vanilla turned by `turn`, then moved
Thing = namedtuple("Thing", "base at turns scale light form")


def _matrix(turns: tuple) -> list:
    """Where a reference's own axes point, as a matrix. The game turns clockwise about the world's axes: Z first, then Y, then X."""
    a, b, c = (-math.radians(t) for t in turns)
    ca, sa, cb, sb, cc, sc = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(c), math.sin(c)
    return [[cb * cc, -cb * sc, sb],
            [ca * sc + sa * sb * cc, ca * cc - sa * sb * sc, -sa * cb],
            [sa * sc - ca * sb * cc, sa * cc + ca * sb * sc, ca * cb]]


def pointing(turns: tuple, axis: tuple) -> tuple:
    """Where a direction of the reference's own points in the cell."""
    return tuple(sum(row[k] * axis[k] for k in range(3)) for row in _matrix(turns))


def turned(turns: tuple, by: float) -> tuple:
    """A reference's three turns (degrees) after its whole room is turned about Z."""
    if not (turns[0] % 360 or turns[1] % 360):
        return 0, 0, round((turns[2] + by) % 360, 2)
    r = math.radians(by)
    m = _matrix(turns)
    m = [[math.cos(r) * m[0][k] + math.sin(r) * m[1][k] for k in range(3)],
         [-math.sin(r) * m[0][k] + math.cos(r) * m[1][k] for k in range(3)], m[2]]
    b = math.asin(max(-1.0, min(1.0, m[0][2])))
    if abs(m[0][2]) > 0.99999:          # straight up or down: only one of the other two turns counts
        a, c = math.atan2(m[2][1], m[1][1]), 0.0
    else:
        a, c = math.atan2(-m[1][2], m[2][2]), math.atan2(-m[0][1], m[0][0])
    return tuple(round(-math.degrees(v) % 360, 2) % 360 for v in (a, b, c))


def kind(base: str) -> str:
    """A piece's kind: its name without the number at the end (DweRmLgWall01 and 02 are the same wall to us)."""
    return re.sub(r"\d+$", "", base).lower()


def family(base: str) -> str:
    """The set a piece belongs to: the first three words of its name (DweRmLg)."""
    return "".join(re.findall(r"[A-Z][a-z]*", base)[:3]).lower()


def shell_of(bases: list) -> tuple:
    """How the names of the kit's rooms and halls start (DweRm, DweHall): the first two words of our own pieces."""
    return tuple(sorted({"".join(re.findall(r"[A-Z][a-z]*", b)[:2]) for b in bases}))


def built(spots: list) -> list:
    """The bases of the layout's own pieces, without the things copied into its rooms before (called room_01, room_02 ...)."""
    return [s.base for s in spots if not re.search(r"_\d+$", s.name)]


def newest(refs: list) -> list:
    """Each reference once, as the last plugin that changes it has it."""
    best = {}
    for r in refs:
        if r.form not in best or records.load_rank(r.plugin) >= records.load_rank(best[r.form].plugin):
            best[r.form] = r
    return list(best.values())


def _right(turn: float) -> int:
    return round(turn) % 360


def matches(room: list, places: dict, most: int = 12) -> list:
    """The vanilla rooms built like this one ([Match], best first). room: Spots; places: records.Index.kit_pieces()."""
    found = []
    for place, pieces in places.items():
        by_kind = defaultdict(list)
        for p in pieces:
            by_kind[(kind(p.edid), _right(p.turn))].append(p)
        for t in (0, 90, 180, 270):
            votes, at = Counter(), {}
            for ours in room:
                for p in by_kind.get((kind(ours.base), _right(ours.turn - t)), ()):
                    x, y = joins.to_cell(p.x, p.y, t)
                    shift = (ours.x - x, ours.y - y, ours.z - p.z)
                    key = tuple(round(n / 32) for n in shift)
                    votes[key] += 1
                    at.setdefault(key, shift)
            for key, n in votes.most_common(3):
                if n * 3 >= len(room):
                    found.append(_score(room, pieces, place, t, at[key]))
    found.sort(key=lambda m: (-(m.same + m.filled), -m.same, m.place.lower(), m.turn, m.dx, m.dy))
    out, seen = [], set()
    for m in found:
        key = (m.place, m.turn, round(m.dx / 64), round(m.dy / 64), round(m.dz / 64))
        if key not in seen:
            seen.add(key)
            out.append(m)
    return out[:most]


def _score(room, pieces, place, t, shift) -> Match:
    """same: pieces of ours with the same kind there, turned alike; filled: with any piece of the same set."""
    near = defaultdict(list)
    for p in pieces:
        x, y = joins.to_cell(p.x, p.y, t)
        x, y, z = x + shift[0], y + shift[1], p.z + shift[2]
        near[(round(x / 64), round(y / 64))].append((x, y, z, p))
    same = filled = 0
    for ours in room:
        cx, cy = round(ours.x / 64), round(ours.y / 64)
        there = [p for i in (-1, 0, 1) for j in (-1, 0, 1) for x, y, z, p in near.get((cx + i, cy + j), ())
                 if abs(x - ours.x) <= SNAP and abs(y - ours.y) <= SNAP and abs(z - ours.z) <= SNAP]
        same += any(kind(p.edid) == kind(ours.base) and _right(p.turn + t - ours.turn) == 0 for p in there)
        filled += any(family(p.edid) == family(ours.base) for p in there)
    return Match(place, t, *(round(n, 2) for n in shift), same, filled)


def box(room: list, bounds: dict) -> tuple:
    """((x1, y1, z1), (x2, y2, z2)) of the room, from its pieces' Object Bounds as they stand."""
    points = []
    for s in room:
        (x1, y1, z1), (x2, y2, z2) = bounds.get(s.base, ((-256, -256, 0), (256, 256, 256)))
        for x, y in ((x1, y1), (x1, y2), (x2, y1), (x2, y2)):
            dx, dy = joins.to_cell(x, y, s.turn)
            points += [(s.x + dx, s.y + dy, s.z + z1), (s.x + dx, s.y + dy, s.z + z2)]
    low, high = (tuple(f(p[k] for p in points) for k in range(3)) for f in (min, max))
    return (low[0], low[1], low[2] - FLOOR), (high[0], high[1], high[2] + ROOF)


def inside(refs: list, m: Match, room_box: tuple) -> list:
    """[(reference, where it stands in our room)] of what stands in the vanilla room, before anything is left out."""
    low, high = room_box
    out = []
    for r in newest(refs):
        if r.x is None:
            continue
        x, y = joins.to_cell(r.x, r.y, m.turn)
        at = (x + m.dx, y + m.dy, r.z + m.dz)
        if all(a <= n <= b for a, n, b in zip(low, at, high)):
            out.append((r, at))
    return out


def wanted(edid: str, type_: str, shell: tuple, skip, take) -> bool:
    """Is this base something to copy? shell: shell_of() the layout; skip and take: the user's own patterns, or None."""
    if not edid or (skip and skip.search(edid)):
        return False
    if take and take.search(edid):
        return True
    return type_ in COPIED and not SKIP.search(edid) and not (edid.startswith(shell) and SHELL.search(edid))


def hidden(block: list) -> bool:
    """Does this reference start disabled, or only appear with another?"""
    return bool(int(records._value(block, "MajorRecordFlagsRaw") or 0) & HIDDEN) or any(
        line.startswith("  EnableParent:") for line in block)


def thing(base: str, at: tuple, m: Match, block: list, light: tuple = None) -> Thing:
    """One thing as it will stand in our room. light: the base's own (radius, fade), when it is a light."""
    s = layout_text.read_block(block)
    own = (light[0] + s.light[0], light[1] + s.light[1]) if light and s.light else None
    return Thing(base, at, turned((*s.tilt, s.turn), m.turn), s.scale, own, s.form)


def line_of(name: str, t: Thing) -> str:
    """The thing as a line of a layout file."""
    x, y, turn = t.turns
    return (f"{name:<8} {t.base:<24} at {', '.join(_short(n, 1) for n in t.at)}  turn {_short(turn, 2)}"
            + (f" tilt {_short(x, 2)}, {_short(y, 2)}" if x or y else "")
            + (f" scale {_short(t.scale, 3)}" if abs(t.scale - 1) > 1e-4 else "")
            + (f" light {_short(t.light[0], 1)}, {_short(t.light[1], 3)}" if t.light else ""))


def _short(n: float, digits: int) -> str:
    text = f"{n:.{digits}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text
