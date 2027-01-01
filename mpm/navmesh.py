"""Navmeshes (the paths people walk on) as Spriggit writes them in a cell's text: what is wrong with one, and its lookup grid.

A navmesh is triangles on the floor. Each has three corners and, for each side, the triangle next to it (-1: none; Spriggit leaves a 0
out). The game finds the triangle under somebody's feet with the lookup grid: a board of N x N squares over the whole navmesh, with
the numbers of the triangles that touch each square. The Creation Kit makes it when a navmesh is finalised; a corner moved in the
text (or by a script) leaves it behind, and then people stand still in the squares whose triangles it doesn't know.

The grid's layout was read from navmeshes the Creation Kit finalised, in the game's own text: for each square, row by row from the
lowest Y and in a row from the lowest X, a 4-byte count and then that many 2-byte triangle numbers.
"""
import os
import re
import struct
from collections import Counter, namedtuple

from . import records

SIDES = ((0, 1), (1, 2), (2, 0))
EXTERNAL = {0: "EdgeLink_0_1", 1: "EdgeLink_1_2", 2: "EdgeLink_2_0"}     # flags: that side leads into another navmesh
EDGE = 0.5              # units: a triangle that only touches a square's side by less doesn't have to be in it
SLIVER = 1.0            # square units: a triangle smaller than this is a line
SAME_PLACE = 0.5        # units between two corners that should be one

Triangle = namedtuple("Triangle", "corners links flags")
Finding = namedtuple("Finding", "kind triangle text")       # triangle: its number, or -1 for the whole navmesh


class Broken(ValueError):
    """The text isn't a navmesh this can read."""


class Navmesh:
    def __init__(self, block: list):
        """block: one item of a cell's NavigationMeshes list, as lines."""
        self.form = records._value(block, "FormKey")
        self.corners, self.triangles, self.doors = [], [], []
        try:
            self._read(block)
        except (ValueError, IndexError, struct.error) as e:
            raise Broken(f"{self.form}: {e}") from None
        if any(not 0 <= c < len(self.corners) for t in self.triangles for c in t.corners):
            raise Broken(f"{self.form}: a triangle has a corner that isn't there")

    def _read(self, block: list) -> None:
        where = ""
        for line in block:
            text = line.strip()
            if re.match(r" {4}\w+:", line):
                where = text.split(":")[0]
            if where == "Vertices" and text.startswith("- "):
                self.corners.append(tuple(float(n) for n in text[2:].split(",")))
            elif where == "Triangles":
                if text.startswith("- Vertices:"):
                    self.triangles.append(Triangle(tuple(int(n) for n in text[11:].split(",")), [0, 0, 0], set()))
                elif (m := re.match(r"EdgeLink_(0_1|1_2|2_0): (-?\d+)", text)):
                    self.triangles[-1].links[("0_1", "1_2", "2_0").index(m.group(1))] = int(m.group(2))
                elif text.startswith("- "):
                    self.triangles[-1].flags.add(text[2:])
            elif where == "DoorTriangles" and (m := re.match(r"(?:- )?TriangleBeforeDoor: (\d+)", text)):
                self.doors.append(int(m.group(1)))
        said = {key: records._value(block, key) for key in ("NavmeshGridDivisor", "MaxDistanceX", "MaxDistanceY", "Min", "Max", "NavmeshGrid")}
        self.divisor = int(said["NavmeshGridDivisor"] or 0)
        self.step = (float(said["MaxDistanceX"] or 0), float(said["MaxDistanceY"] or 0))
        self.low, self.high = (tuple(float(n) for n in said[k].split(",")) if said[k] else (0.0,) * 3 for k in ("Min", "Max"))
        self.grid = read_grid(said["NavmeshGrid"])

    def points(self, n: int) -> list:
        return [self.corners[c] for c in self.triangles[n].corners]

    def middle(self, n: int) -> tuple:
        return tuple(sum(p[k] for p in self.points(n)) / 3 for k in range(3))


def in_text(text: str) -> list:
    """The navmeshes of a cell's text."""
    lines = text.splitlines()
    at = next((i for i, line in enumerate(lines) if line.rstrip() == "NavigationMeshes:"), None)
    if at is None:
        return []
    blocks = []
    for line in lines[at + 1:]:
        if line[:1] not in (" ", "-"):
            break
        if line.startswith("- "):
            blocks.append([])
        blocks[-1].append(line)
    return [Navmesh(b) for b in blocks if any(line.startswith("    Triangles:") for line in b)]


def read_grid(said: str) -> list:
    data, at, squares = bytes.fromhex(said.removeprefix("0x")), 0, []
    while at < len(data):
        count, = struct.unpack_from("<I", data, at)
        squares.append(struct.unpack_from(f"<{count}H", data, at + 4))
        at += 4 + 2 * count
    return squares


def write_grid(squares: list) -> str:
    return "0x" + "".join(struct.pack(f"<I{len(s)}H", len(s), *s).hex().upper() for s in squares)


def _touches(points: list, x0: float, y0: float, x1: float, y1: float) -> bool:
    """Does a triangle, seen from above, have a part in this square?"""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    if max(xs) < x0 or min(xs) > x1 or max(ys) < y0 or min(ys) > y1:
        return False
    for i, j in SIDES:
        a, b, c = points[i], points[j], points[3 - i - j]
        nx, ny = a[1] - b[1], b[0] - a[0]
        side = (c[0] - a[0]) * nx + (c[1] - a[1]) * ny
        if side < 0:
            nx, ny = -nx, -ny
        if side and max((x - a[0]) * nx + (y - a[1]) * ny for x in (x0, x1) for y in (y0, y1)) < 0:
            return False
    return True


def wanted_grid(nav: Navmesh, edge: float = 0.0) -> list:
    """The grid as it should be for the triangles as they stand now. edge: leave out what only touches a square by so much."""
    squares, n = [[] for _ in range(nav.divisor ** 2)], nav.divisor
    (x0, y0), (dx, dy) = nav.low[:2], nav.step
    if not n or dx <= 0 or dy <= 0:
        return squares
    for number in range(len(nav.triangles)):
        points = nav.points(number)
        cols, rows = (range(max(0, int((min(p[k] for p in points) - low) / step) - 1),
                            min(n, int((max(p[k] for p in points) - low) / step) + 2)) for k, low, step in ((0, x0, dx), (1, y0, dy)))
        for row in rows:
            for col in cols:
                if _touches(points, x0 + col * dx + edge, y0 + row * dy + edge, x0 + (col + 1) * dx - edge, y0 + (row + 1) * dy - edge):
                    squares[row * n + col].append(number)
    return squares


def _area(points: list) -> float:
    (ax, ay, _), (bx, by, _), (cx, cy, _) = points
    return ((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) / 2


def parts(nav: Navmesh) -> list:
    """The pieces that hang together, each a set of triangle numbers, the largest first."""
    left, found = set(range(len(nav.triangles))), []
    while left:
        todo, part = [left.pop()], set()
        while todo:
            n = todo.pop()
            part.add(n)
            t = nav.triangles[n]
            for side, link in enumerate(t.links):
                if EXTERNAL[side] not in t.flags and link in left:
                    left.discard(link)
                    todo.append(link)
        found.append(part)
    return sorted(found, key=len, reverse=True)


def check(nav: Navmesh) -> list:
    """[Finding] of what the game can't walk on as it was meant."""
    found, count = [], len(nav.triangles)
    for n, t in enumerate(nav.triangles):
        points = nav.points(n)
        area = _area(points)
        if abs(area) < SLIVER:
            found.append(Finding("a line, not a triangle", n, f"area {abs(area):.1f}"))
        elif area < 0:
            found.append(Finding("upside down", n, "its corners go round the wrong way: nobody can walk on it"))
        for side, link in enumerate(t.links):
            if EXTERNAL[side] in t.flags or link == -1:
                continue
            if link >= count:
                found.append(Finding("wrong neighbour", n, f"side {side + 1} leads to triangle {link}, and there are {count}"))
                continue
            mine = {t.corners[c] for c in SIDES[side]}
            there = nav.triangles[link]
            if not mine <= set(there.corners):
                found.append(Finding("wrong neighbour", n, f"side {side + 1} leads to triangle {link}, which doesn't have that side"))
            elif n not in there.links:
                found.append(Finding("one-way side", n, f"side {side + 1} leads to triangle {link}, which doesn't lead back"))
    found += _open_seams(nav)
    if nav.divisor and len(nav.grid) == nav.divisor ** 2:
        lacks = Counter(n for square, wanted in zip(nav.grid, wanted_grid(nav, EDGE)) for n in set(wanted) - set(square))
        found += [Finding("not in the lookup grid", n, f"in {k} of its square(s): people stand still there") for n, k in sorted(lacks.items())]
    elif count:
        found.append(Finding("no lookup grid", -1, f"{len(nav.grid)} squares where {nav.divisor} x {nav.divisor} should be"))
    for k, axis in enumerate("XYZ"):
        used = [nav.corners[c][k] for t in nav.triangles for c in t.corners]
        if used and (min(used) < nav.low[k] - 1 or max(used) > nav.high[k] + 1):
            found.append(Finding("outside its own box", -1, f"{axis} goes from {min(used):.0f} to {max(used):.0f}, "
                                                            f"and the box from {nav.low[k]:.0f} to {nav.high[k]:.0f}"))
    return found


def _open_seams(nav: Navmesh) -> list:
    """Two triangles side by side that don't know of each other: people walk round, or not at all."""
    sides, found = {}, []
    for n, t in enumerate(nav.triangles):
        for side, link in enumerate(t.links):
            if link == -1 and EXTERNAL[side] not in t.flags:
                ends = frozenset(tuple(round(v / SAME_PLACE) for v in nav.corners[t.corners[c]]) for c in SIDES[side])
                if len(ends) == 2:
                    sides.setdefault(ends, []).append(n)
    for together in sides.values():
        if len(together) == 2:
            found.append(Finding("open seam", together[0], f"it lies against triangle {together[1]}, and the two aren't joined"))
    return found


def with_new_grid(text: str, form: str, squares: list) -> str:
    """The cell's text with another lookup grid for this navmesh."""
    at = text.index(f"- FormKey: {form}", text.index("NavigationMeshes:"))
    start = text.index("NavmeshGrid: ", at) + len("NavmeshGrid: ")
    end = re.compile(r"\r?\n").search(text, start)
    return text[:start] + write_grid(squares) + text[end.start() if end else len(text):]


# In a plugin's text --------------------------------------------------------------------------------------------------

def cells(folder: str, part: str) -> list:
    """[(a name to show, the path)] of the plugin's cells with a navmesh."""
    found = []
    for kind in ("Cells", "Worldspaces"):
        for top, _, names in os.walk(os.path.join(folder, kind)):
            if "RecordData.yaml" in names and "," not in os.path.basename(top):
                path = os.path.join(top, "RecordData.yaml")
                name = os.path.basename(top).rpartition("_")[0] if " - " not in os.path.basename(top) else os.path.basename(top).split(" - ")[0]
                if part.lower() in name.lower() and "\nNavigationMeshes:" in read_text(path):
                    found.append((name, path))
    return sorted(found)


def read_text(path: str) -> str:
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def games_own(reference: str, folder: str, path: str) -> dict:
    """{form: Navmesh} of the same cell in the game's own plugins, the last one that has it."""
    found, rel = {}, os.path.relpath(path, folder)
    for plugin in sorted(os.listdir(reference), key=records.load_rank) if os.path.isdir(reference) else []:
        same = os.path.join(reference, plugin, rel)
        if os.path.isfile(same):
            found.update({nav.form: nav for nav in in_text(read_text(same))})
    return found


def new_faults(nav: Navmesh, games: dict) -> list:
    """check(), without what the game's own navmesh of that number has too. games: what games_own() gave."""
    found = check(nav)
    before = {(f.kind, f.triangle) for f in check(games[nav.form])} if nav.form in games and found else ()
    return [f for f in found if (f.kind, f.triangle) not in before]


# With the room's things (mpm/standing.py) ------------------------------------------------------------------------------

STEP_UP = 30            # units: what is lower is walked over
HEAD = 100              # and what is higher, walked under (a doorway is 128 and more)
NO_FLOOR = 40           # units down from the path to the floor, and so far up (a path over stairs lies over their edges)
PASSES = re.compile(r"Door|Gate|Curtain|Cobweb|Load|Grass|Plant|Light(?!house)|Smoke|Fog|Glow|Beam|Dust|Water", re.IGNORECASE)


def _spots(points: list) -> list:
    """The middle of a triangle, and a place towards each corner."""
    middle = tuple(sum(p[k] for p in points) / 3 for k in range(3))
    return [middle, *(tuple((p[k] + middle[k]) / 2 for k in range(3)) for p in points)]


def _in_the_way(surfaces: list, z: float) -> bool:
    """Is there something at a person's height over this place of the path? A surface there, or the inside of something tall: the
    first surface over one's head then looks up (the top of a wardrobe), where a ceiling looks down."""
    if any(STEP_UP < h - z < HEAD for h, _ in surfaces):
        return True
    over = min((s for s in surfaces if s[0] - z >= HEAD), default=None)
    return bool(over and over[1] and any(h - z <= STEP_UP and not up for h, up in surfaces))


def against(nav: Navmesh, placed: list) -> list:
    """[Finding]: things that stand on the paths, and paths with no floor under them. placed: [standing.Placed]."""
    blocked, empty = {}, []
    for n in range(len(nav.triangles)):
        bare = 0
        spots = _spots(nav.points(n))
        for x, y, z in spots:
            floor = False
            for thing in placed:
                if not thing.over(x, y) or thing.low[2] > z + HEAD or thing.high[2] < z - NO_FLOOR:
                    continue
                surfaces = thing.surfaces(x, y)
                floor = floor or any(abs(h - z) <= NO_FLOOR for h, _ in surfaces)
                if not PASSES.search(thing.thing.base) and _in_the_way(surfaces, z):
                    spots_on = blocked.setdefault(thing.thing, {})
                    spots_on[n] = spots_on.get(n, 0) + 1
            bare += not floor
        if bare == len(spots):
            empty.append(n)
    found = []
    for thing, where in sorted(blocked.items(), key=lambda b: -sum(b[1].values())):
        name = f"{thing.name} = {thing.base}" if thing.name else thing.base
        found.append(Finding("something stands on the path", min(where), f"{name} ({thing.form[:6]}) at "
                             f"{', '.join(f'{c:.0f}' for c in thing.at)}, on {len(where)} triangle(s)"))
    found += [Finding("no floor under it", n, "nothing within {} units of its height".format(NO_FLOOR)) for n in empty]
    return found
