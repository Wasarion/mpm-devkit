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
GRID = 7                # and so many times so many places over its ground plan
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
            for a, b, c in self.triangles:
                d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
                if abs(d) < 1e-6:       # seen from above it is a line
                    continue
                low, high = ((f(a[0], b[0], c[0]), f(a[1], b[1], c[1])) for f in (min, max))
                near = (low[0] - 0.2, high[0] + 0.2, low[1] - 0.2, high[1] + 0.2, a, b, c, d)
                for square in _squares(low, high):
                    self._squares.setdefault(square, []).append(near)
        return self._squares.get((math.floor(x / SQUARE), math.floor(y / SQUARE)), [])

    def heights(self, x: float, y: float) -> list:
        """The height of every surface over (or under) this point."""
        return [h for h, _ in self.surfaces(x, y)]

    def surfaces(self, x: float, y: float) -> list:
        """[(height, does its front look up?)] of every surface over (or under) this point."""
        found = []
        for x0, x1, y0, y1, a, b, c, d in self._over(x, y):
            if x < x0 or x > x1 or y < y0 or y > y1:
                continue
            u = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / d
            v = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / d
            if u >= -1e-4 and v >= -1e-4 and u + v <= 1.0001:
                found.append((u * a[2] + v * b[2] + (1 - u - v) * c[2], d > 0))
        return found


class Placed:
    """A thing with its mesh where it stands."""
    def __init__(self, thing: Thing):
        self.thing, self.scale = thing, thing.scale or 1.0
        self.matrix = layout_furnish._matrix(thing.turns)
        self.upright = all(abs((t + 180) % 360 - 180) < TILTED for t in thing.turns[:2])
        mesh, self._walls = thing.mesh, None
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
        x, y, z = p
        return tuple(self.scale * (a * x + b * y + c * z) + at for (a, b, c), at in zip(self.matrix, self.thing.at))

    @property
    def points(self) -> list:
        if self._points is None:
            self._points = [self.put(p) for p in self.thing.mesh.points]
        return self._points

    def over(self, x: float, y: float) -> bool:
        return self.low[0] <= x <= self.high[0] and self.low[1] <= y <= self.high[1]

    def heights(self, x: float, y: float) -> list:
        return [h for h, _ in self.surfaces(x, y)]

    def surfaces(self, x: float, y: float) -> list:
        """As Mesh.surfaces, where the thing stands."""
        if not self.upright:
            return self._own.surfaces(x, y)
        dx, dy = (x - self.thing.at[0]) / self.scale, (y - self.thing.at[1]) / self.scale
        m = self.matrix         # the way back: the matrix turned over
        return [(self.scale * h + self.thing.at[2], up)
                for h, up in self._own.surfaces(m[0][0] * dx + m[1][0] * dy, m[0][1] * dx + m[1][1] * dy)]

    def _steep(self) -> dict:
        """{square: [(its box's low, high, triangle)]} of its steep triangles, where they stand. Made once: a room asks for the
        same walls round every thing in it."""
        if self._walls is None:
            self._walls = {}
            placed = {p: self.put(p) for p in self.thing.mesh.points} if self.upright else None
            for t in self._own.triangles:       # already in place when the thing is tilted
                t = tuple(placed[p] for p in t) if placed else t
                n = _cross(_minus(t[1], t[0]), _minus(t[2], t[0]))
                if abs(n[2]) >= 0.5 * math.sqrt(_dot(n, n)):
                    continue
                low, high = (tuple(f(t[0][i], t[1][i], t[2][i]) for i in range(3)) for f in (min, max))
                for square in _squares(low, high):
                    self._walls.setdefault(square, []).append((low, high, t))
        return self._walls

    def walls(self, low: tuple, high: tuple) -> list:
        """Its steep triangles that come inside this box."""
        steep, found = self._steep(), {}
        for square in _squares(tuple(map(max, low, self.low)), tuple(map(min, high, self.high))):
            for begins, ends, t in steep.get(square, ()):
                if (begins[0] <= high[0] and ends[0] >= low[0] and begins[1] <= high[1] and ends[1] >= low[1]
                        and begins[2] <= high[2] and ends[2] >= low[2]):
                    found[t] = None
        return list(found)


def _squares(low: tuple, high: tuple):
    """The squares of the ground this box lies over."""
    return ((i, j) for i in range(math.floor(low[0] / SQUARE), math.floor(high[0] / SQUARE) + 1)
            for j in range(math.floor(low[1] / SQUARE), math.floor(high[1] / SQUARE) + 1))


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


def _underside(me: Placed) -> list:
    """[(x, y, its lowest height there, its highest)] where the thing comes down to within 3 units of its lowest: its
    lowest corners, and a grid over its ground plan (what lies on a narrow shelf has all its corners outside it)."""
    low = me.low[2]
    spots = [(x, y, z) for x, y, z in _some([p for p in me.points if p[2] < low + 2], POINTS)]
    spots += [(me.low[0] + (i + 0.5) / GRID * (me.high[0] - me.low[0]), me.low[1] + (j + 0.5) / GRID * (me.high[1] - me.low[1]), None)
              for i in range(GRID) for j in range(GRID)]
    found = []
    for x, y, z in spots:
        own = me.heights(x, y) + ([] if z is None else [z])
        if own and min(own) < low + 3:
            found.append((x, y, min(own), max(own)))
    return found


def under(me: Placed, others: list) -> tuple:
    """(how far the thing is above what is under it, that thing), or (None, None) when nothing is. Less than 0: half of
    it or more is that far down in something. Two things that float side by side don't hold each other up: only what
    begins lower counts, or a floor, or a rug."""
    low = me.low[2]
    near = [o for o in others if o is not me and o.low[0] <= me.high[0] and o.high[0] >= me.low[0]
            and o.low[1] <= me.high[1] and o.high[1] >= me.low[1] and o.low[2] < me.high[2]
            and (o.shell or o.low[2] < low - 1 or FLAT.search(o.thing.base))]
    gaps, spots = [], _underside(me)
    for x, y, z, top in spots:
        found = [(z - h, o) for o in near if o.over(x, y) for h in o.heights(x, y) if h <= max(top, z + 2)]
        if found:
            gaps.append(min(found, key=lambda f: f[0]))
    if not gaps:
        return None, None
    gaps.sort(key=lambda g: g[0])
    gap, on = gaps[0]
    if gap < -FLOATS:       # a corner in something is how things touch; half of it is not
        gap, on = gaps[len(gaps) // 2]
        gap = min(gap, 0.0)
    return gap, on.thing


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
    low, high = (a[0] - SEES, a[1] - SEES, a[2]), (a[0] + SEES, a[1] + SEES, a[2])      # level: only what is at that height
    walls = [t for o in shell if o is not me and all(o.low[i] <= high[i] and o.high[i] >= low[i] for i in range(3))
             for t in o.walls(low, high)]
    backs = seen = 0
    for k in range(LOOKS):
        turn = 2 * math.pi * (k + 0.3) / LOOKS
        b = a[0] + SEES * math.cos(turn), a[1] + SEES * math.sin(turn), a[2]
        hits = [(far, t) for t in walls for far in (_where(a, b, t),) if far is not None]
        if hits:
            seen += 1
            _, t = min(hits, key=lambda hit: hit[0])
            backs += _dot(_cross(_minus(t[1], t[0]), _minus(t[2], t[0])), _minus(b, a)) > 0
    return seen >= LOOKS / 2 and backs > 0.6 * seen


def _furniture_under(me: Placed, others: list, free: float) -> bool:
    """Stands a table or the like under the lamp, so that nobody walks there?"""
    x, y = me.thing.at[:2]
    return any(me.low[2] - free + 20 < h < me.low[2] for o in others if o is not me and not o.shell and o.over(x, y)
               for h in o.heights(x, y))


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
            if LAMP.search(t.base) and 0 < free < LOW and not _furniture_under(me, placed, free):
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
