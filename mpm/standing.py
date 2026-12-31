"""Does each thing in a room stand where it seems to? Measured on the real surfaces of the meshes.

A record's Object Bounds are only a box: a bookcase whose box begins at 0 may have its feet at -2, a table's box says
nothing about where its top is. Things placed by such numbers float, or stand in a wall. Here every thing's own
triangles are used:
- floats: how far its lowest points are above what is under them, and the height at which it would stand;
- sunk: a third of it or more is down in what is under it;
- low: a hanging lamp whose underside a grown person walks into;
- in the wall: how much of it is on the other side of a wall or a pillar, seen from its own middle.

A room's walls and floors (its shell) are known by their names (SHELL) or their size. What hangs on purpose
(HANGS) isn't said to float. A thing in both lists of a room that the game made itself is mostly fine: the numbers
are there to be looked at, not to be obeyed.
"""
import math
import re
from collections import namedtuple

from . import layout_furnish

FLOATS = 2.5            # units: less can't be seen
LOW = 140               # units of free height under a lamp: a person is 128 high
SQUARE = 64             # of the grid a mesh's triangles are kept in
POINTS = 40             # of a thing, looked at
IN_WALL = 0.12          # of those points beyond a wall
SEES = 120              # how far a thing looks for walls round it
LOOKS = 12              # and in how many directions
SHELL = re.compile(r"^(S(Lg|Md|Sm)[A-G]|Farm(house)?Int|Imp(Hall|Rm|Lg|Sm)|Nor(Hall|Rm|Lg|Sm|Cat)"
                   r"|Dwe(Hall|Rm|Lg|Sm|Ptn|Plat|Facade|Wall(?!Sconce)|Civ))", re.IGNORECASE)
HANGS = re.compile(r"Chandel|Sconc?e|TrapSpear|Hanging|Mounted|Wreath|Banner|Rope|Cobweb|Curtain|Tapestry|Painting|WallShelf"
                   r"|WallBasket|WallCap|WallArch|Pipe|Bust|Vine|Gear|Cog|Button|DeadBolt|Sign", re.IGNORECASE)
LAMP = re.compile(r"Chandel|Lantern|Hanging.*(Light|Lamp)", re.IGNORECASE)
FLAT = re.compile(r"Rug|Carpet|Runner|Pelt", re.IGNORECASE)

Thing = namedtuple("Thing", "form name base at turns scale mesh")       # mesh: a Mesh; turns: degrees
Finding = namedtuple("Finding", "kind thing amount text")
TILTED = 0.01           # degrees


class Mesh:
    """A mesh's triangles, kept by the squares of its own ground plan they lie over."""
    def __init__(self, triangles: list):
        self.triangles = triangles
        self.points = sorted({p for t in triangles for p in t})
        self.low = tuple(min((p[i] for p in self.points), default=0.0) for i in range(3))
        self.high = tuple(max((p[i] for p in self.points), default=0.0) for i in range(3))
        self._squares = None

    def _over(self, x: float, y: float) -> list:
        if self._squares is None:
            self._squares = {}
            for t in self.triangles:
                xs, ys = [p[0] for p in t], [p[1] for p in t]
                for i in range(math.floor(min(xs) / SQUARE), math.floor(max(xs) / SQUARE) + 1):
                    for j in range(math.floor(min(ys) / SQUARE), math.floor(max(ys) / SQUARE) + 1):
                        self._squares.setdefault((i, j), []).append(t)
        return self._squares.get((math.floor(x / SQUARE), math.floor(y / SQUARE)), [])

    def heights(self, x: float, y: float) -> list:
        """The height of every surface over (or under) this point."""
        found = []
        for a, b, c in self._over(x, y):
            d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(d) < 1e-6:
                continue
            u = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / d
            v = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / d
            if u >= -1e-4 and v >= -1e-4 and u + v <= 1.0001:
                found.append(u * a[2] + v * b[2] + (1 - u - v) * c[2])
        return found


class Placed:
    """A thing with its mesh where it stands."""
    def __init__(self, thing: Thing):
        self.thing, self.scale = thing, thing.scale or 1.0
        self.matrix = layout_furnish._matrix(thing.turns)
        self.upright = all(abs((t + 180) % 360 - 180) < TILTED for t in thing.turns[:2])
        mesh = thing.mesh
        if self.upright:        # its grid may stay as it is: up is up
            corners = [(x, y, z) for x in (mesh.low[0], mesh.high[0]) for y in (mesh.low[1], mesh.high[1])
                       for z in (mesh.low[2], mesh.high[2])]
            self._points, self._own = None, mesh
        else:
            moved = {p: self.put(p) for p in mesh.points}
            self._points = list(moved.values())
            self._own = Mesh([tuple(moved[p] for p in t) for t in mesh.triangles])
            corners = [self._own.low, self._own.high]
        corners = [self.put(p) for p in corners] if self.upright else corners
        self.low = tuple(min(p[i] for p in corners) for i in range(3))
        self.high = tuple(max(p[i] for p in corners) for i in range(3))
        name = thing.base
        self.shell = bool(SHELL.match(name)) or sum(self.high[i] - self.low[i] > 250 for i in range(3)) >= 2

    def put(self, p: tuple) -> tuple:
        return tuple(self.scale * sum(row[k] * p[k] for k in range(3)) + at for row, at in zip(self.matrix, self.thing.at))

    @property
    def points(self) -> list:
        if self._points is None:
            self._points = [self.put(p) for p in self.thing.mesh.points]
        return self._points

    def over(self, x: float, y: float) -> bool:
        return self.low[0] <= x <= self.high[0] and self.low[1] <= y <= self.high[1]

    def heights(self, x: float, y: float) -> list:
        if not self.upright:
            return self._own.heights(x, y)
        dx, dy = (x - self.thing.at[0]) / self.scale, (y - self.thing.at[1]) / self.scale
        m = self.matrix         # the way back: the matrix turned over
        return [self.scale * h + self.thing.at[2]
                for h in self._own.heights(m[0][0] * dx + m[1][0] * dy, m[0][1] * dx + m[1][1] * dy)]

    def walls(self, low: tuple, high: tuple) -> list:
        """Its steep triangles that come inside this box."""
        found = []
        for t in self.thing.mesh.triangles:
            t = [self.put(p) for p in t] if self.upright else t
            if any(max(p[i] for p in t) < low[i] or min(p[i] for p in t) > high[i] for i in range(3)):
                continue
            n = _cross(_minus(t[1], t[0]), _minus(t[2], t[0]))
            if abs(n[2]) < 0.5 * math.sqrt(sum(c * c for c in n)):
                found.append(t)
        return found


def _minus(a, b):
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _cross(a, b):
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _some(points: list, most: int) -> list:
    return points if len(points) <= most else points[::math.ceil(len(points) / most)]


def _where(a: tuple, b: tuple, t: tuple):
    """How far along the line from a to b (0 to 1) it goes through the triangle, or None. (Möller and Trumbore's way.)"""
    way, e1, e2 = _minus(b, a), _minus(t[1], t[0]), _minus(t[2], t[0])
    p = _cross(way, e2)
    d = _dot(e1, p)
    if abs(d) < 1e-9:
        return None
    s = _minus(a, t[0])
    u = _dot(s, p) / d
    q = _cross(s, e1)
    v = _dot(way, q) / d
    far = _dot(e2, q) / d
    return far if u >= 0 and v >= 0 and u + v <= 1 and 0.001 < far <= 1 else None


def _crosses(a: tuple, b: tuple, t: tuple) -> bool:
    return (_where(a, b, t) or 1) < 0.98


def under(me: Placed, others: list) -> tuple:
    """(how far the thing is above what is under it, that thing), or (None, None) when nothing is. Less than 0: it is
    sunk in. A surface that cuts it above the lower half (or 40 units up) only counts when there is nothing lower.
    Two things that float side by side don't hold each other up: only what begins lower counts, or a floor, or a rug."""
    low, deep = me.low[2], min(40.0, max(6.0, (me.high[2] - me.low[2]) / 2))
    near = [o for o in others if o is not me and o.low[0] <= me.high[0] and o.high[0] >= me.low[0]
            and o.low[1] <= me.high[1] and o.high[1] >= me.low[1] and o.low[2] < low + deep
            and (o.shell or o.low[2] < low - 3 or FLAT.search(o.thing.base))]
    near += [o for o in others if o is not me and o.shell and o not in near]
    best = sunk = None, None
    for x, y, z in _some([p for p in me.points if p[2] < low + 2], POINTS):
        for o in near:
            for h in o.heights(x, y) if o.over(x, y) else ():
                if h < z + deep:
                    if best[0] is None or z - h < best[0]:
                        best = z - h, o.thing
                elif h < me.high[2] and (sunk[0] is None or z - h > sunk[0]):
                    sunk = z - h, o.thing
    return sunk if best[0] is None else best


def beyond_walls(me: Placed, shell: list) -> float:
    """The share of the thing's points that a wall or pillar parts from its middle."""
    middle = tuple((a + b) / 2 for a, b in zip(me.low, me.high))
    walls = [t for o in shell if o is not me and all(o.low[i] <= me.high[i] and o.high[i] >= me.low[i] for i in range(3))
             for t in o.walls(me.low, me.high)]
    points = _some(me.points, POINTS)
    return sum(any(_crosses(middle, p, t) for t in walls) for p in points) / len(points) if walls and points else 0.0


def inside(me: Placed, shell: list) -> bool:
    """Is the whole thing inside a pillar or behind a wall? A surface has a front only. Looking level all round from
    the thing's middle, somebody in the room sees fronts, and somebody inside a pillar sees backs."""
    a = tuple((p + q) / 2 for p, q in zip(me.low, me.high))
    low, high = tuple(c - SEES for c in a), tuple(c + SEES for c in a)
    walls = [t for o in shell if o is not me and all(o.low[i] <= high[i] and o.high[i] >= low[i] for i in range(3))
             for t in o.walls(low, high)]
    backs = seen = 0
    for k in range(LOOKS):
        turn = 2 * math.pi * (k + 0.3) / LOOKS
        b = a[0] + SEES * math.cos(turn), a[1] + SEES * math.sin(turn), a[2]
        hits = [(far, t) for t in walls for far in (_where(a, b, t),) if far is not None]
        if hits:
            seen += 1
            _, t = min(hits)
            backs += _dot(_cross(_minus(t[1], t[0]), _minus(t[2], t[0])), _minus(b, a)) > 0
    return seen >= LOOKS / 2 and backs > 0.6 * seen


def check(things: list) -> list:
    """What is wrong in one room, the worst of each kind first: [Finding]."""
    placed = [Placed(t) for t in things if t.mesh.triangles]
    shell = [p for p in placed if p.shell]
    found = []
    for me in placed:
        t = me.thing
        if me.shell or FLAT.search(t.base):
            continue
        gap, on = under(me, placed)
        hangs = HANGS.search(t.base)
        if gap is None:
            if not hangs:
                found.append(Finding("nothing under", t, math.inf, "nothing under it at all"))
        elif hangs or (LAMP.search(t.base) and gap > 60):
            free = me.low[2] - max((h for o in shell for h in (o.heights(*t.at[:2]) if o.over(*t.at[:2]) else ())
                                    if h < me.low[2]), default=-math.inf)
            if LAMP.search(t.base) and 0 < free < LOW:
                found.append(Finding("low", t, LOW - free, f"hangs {free:.0f} above the floor: people walk into it"))
        elif gap < -max(6.0, (me.high[2] - me.low[2]) / 3):
            found.append(Finding("sunk", t, -gap, f"{-gap:.1f} down in {on.base}: it would stand at z {t.at[2] - gap:.2f}"))
        elif gap > FLOATS:
            found.append(Finding("floats", t, gap, f"{gap:.1f} above {on.base}: it would stand at z {t.at[2] - gap:.2f}"))
        if not hangs:
            share = beyond_walls(me, shell)
            if inside(me, shell):
                found.append(Finding("in the wall", t, 1.0, "all of it is inside a pillar or behind a wall"))
            elif share >= IN_WALL:
                found.append(Finding("in the wall", t, share, f"{share:.0%} of it is in or behind a wall"))
    order = ("in the wall", "low", "floats", "sunk", "nothing under")
    return sorted(found, key=lambda f: (order.index(f.kind), -f.amount, f.thing.form))
