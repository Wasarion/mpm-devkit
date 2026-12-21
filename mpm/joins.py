"""How the game's own ruins put two kit pieces side by side, learnt from the vanilla cells.

For every pair of kit pieces (base editor IDs that start with the kit's letters, "Dwe" for the Dwarven kit)
that stand in one cell at most NEAR units apart, the second piece's offset is turned into the first piece's
own frame, so a pair counts the same however the two stand in their cell. Together with the turn between
them, that is a join. `mpm layout` uses the joins to put a piece "next to" another as Bethesda would.

A side is the offset's direction in the first piece's frame: north +y, east +x, south -y, west -x, and only
when it is clearly one of them (the larger of |dx| and |dy| at least twice the smaller).

Skyrim's turn about Z is clockwise seen from above (90 faces east). A point (x, y) in a piece's frame stands in
the cell at (px + x cos r + y sin r, py - x sin r + y cos r); to_frame() is the way back.
Only reads: the joins are kept as JSON in the builds folder, made again when the vanilla text changes.
"""
import json
import math
import os
from collections import Counter, defaultdict, namedtuple

NEAR = 1100
VERSION = 1          # of how joins are learnt: another number means the kept joins are learnt again
SIDES = ("north", "east", "south", "west")
Join = namedtuple("Join", "other dx dy dz turn count")


def to_cell(x: float, y: float, turn: float) -> tuple:
    """A point in a piece's own frame, as an offset in the cell when the piece is turned so."""
    r = math.radians(turn)
    return x * math.cos(r) + y * math.sin(r), -x * math.sin(r) + y * math.cos(r)


def to_frame(dx: float, dy: float, turn: float) -> tuple:
    """An offset in the cell, as a point in the frame of a piece turned so."""
    r = math.radians(turn)
    return dx * math.cos(r) - dy * math.sin(r), dx * math.sin(r) + dy * math.cos(r)


def side_of(x: float, y: float) -> str:
    """north, east, south or west for a point in a piece's frame; "" when it is between two."""
    if abs(y) >= 2 * abs(x) and y:
        return "north" if y > 0 else "south"
    if abs(x) >= 2 * abs(y) and x:
        return "east" if x > 0 else "west"
    return ""


class Joins:
    def __init__(self, found: dict, names: dict = None, stamp: str = ""):
        """found: {(base, other, side): Counter({(dx, dy, dz, turn): count})}, editor IDs in lower case;
        names: lower case -> as the game writes it."""
        self.stamp, names = stamp, names or {}
        self._by = {key: [Join(names.get(key[1], key[1]), *where, n)
                          for where, n in sorted(c.items(), key=lambda i: (-i[1], i[0]))]
                    for key, c in found.items()}

    def of(self, base: str, other: str, side: str) -> list:
        """The joins of other on this side of base, the most common first."""
        return list(self._by.get((base.lower(), other.lower(), side), []))

    def around(self, base: str) -> list:
        """(side, join) for every join of base, by side, then the most common first."""
        out = [(side, j) for (b, _, side), js in self._by.items() if b == base.lower() for j in js]
        return sorted(out, key=lambda sj: (SIDES.index(sj[0]), -sj[1].count, sj[1].other.lower()))

    def rows(self) -> list:
        return [[b, o, side, j.other, j.dx, j.dy, j.dz, j.turn, j.count] for (b, o, side), js in self._by.items() for j in js]


def learn(index, kit_prefix: str = "Dwe", stamp: str = "") -> Joins:
    """The joins of every pair of kit pieces in the cells the index has read."""
    found, names = defaultdict(Counter), {}
    for pieces in index.kit_pieces(kit_prefix).values():
        for a in pieces:
            names[a.edid.lower()] = a.edid
            for b in pieces:
                if a is b or math.hypot(b.x - a.x, b.y - a.y) > NEAR:
                    continue
                x, y = (round(n) for n in to_frame(b.x - a.x, b.y - a.y, a.turn))
                side = side_of(x, y)
                if side:
                    where = (x, y, round(b.z - a.z), round(b.turn - a.turn) % 360)
                    found[(a.edid.lower(), b.edid.lower(), side)][where] += 1
    return Joins(found, names, stamp)


def save(joins: Joins, path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"stamp": joins.stamp, "joins": joins.rows()}, f)


def load(path: str) -> Joins:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    joins = Joins({}, stamp=data["stamp"])
    for b, o, side, other, dx, dy, dz, turn, count in data["joins"]:
        joins._by.setdefault((b, o, side), []).append(Join(other, dx, dy, dz, turn, count))
    return joins
