"""A layout file: a ruin (or any interior) written down one piece per line, for `mpm layout`.

    plugin Moth Priest - The Last Dusk.esp      # the plugin the pieces go in (one of ours)
    cell MPM_KagrBthar01                     # the interior cell, by its editor ID
    prefix MPM_KB_                           # each piece's editor ID is this + its name
    budget 1200                              # the most records the layout may use (may be left out)

    entry  DweHallBg1way01  at 0, 0, 0  turn 0
    hall2  DweHallBg1way01  next to entry, north
    bend   DweHallBg2way01  next to hall2, north  turn 90

    lamp   DwarvenOmniLight  at 0, 400, 230  light 460, 1.8
    jug    DwarvenPlate01    at 90, 380, 64  turn 30 tilt 0, 85 scale 0.9

A line is a piece: its name (letters, digits, _), its base object's editor ID, and either `at x, y, z` or
`next to <an earlier name>, <north|east|south|west>`. `turn` is degrees in the cell, as the CK's Reference
window shows it. `#` starts a comment. A `next to` piece goes where the game's own ruins put that piece on that
side of the other one (mpm/joins.py); with a turn, the join that gives that turn. After the turn, in this order and
each only when needed: `tilt` (degrees about X and Y, as the CK shows them), `scale`, and `light` (a light's radius
and fade, as the CK shows them).
The pieces come into the plugin through the Creation Kit (`mpm layout place`) or, the many small things of a room,
through its text (`mpm layout write`). Nothing here writes to a plugin.
"""
import re
from collections import namedtuple

from . import joins as joins_mod

Piece = namedtuple("Piece", "name base at turn next_to side line tilt scale light", defaults=((0, 0), 1, None))
Layout = namedtuple("Layout", "plugin cell prefix budget pieces")
Spot = namedtuple("Spot", "name base x y z turn tilt scale light", defaults=((0, 0), 1, None))

NUMBER = r"-?\d+(?:\.\d+)?"
PIECE = re.compile(
    rf"^(?P<name>\w+)\s+(?P<base>\w+)\s+(?:at\s+(?P<x>{NUMBER})\s*,\s*(?P<y>{NUMBER})\s*,\s*(?P<z>{NUMBER})"
    rf"|next\s+to\s+(?P<other>\w+)\s*,\s*(?P<side>north|east|south|west))(?:\s+turn\s+(?P<turn>{NUMBER}))?"
    rf"(?:\s+tilt\s+(?P<tx>{NUMBER})\s*,\s*(?P<ty>{NUMBER}))?(?:\s+scale\s+(?P<scale>{NUMBER}))?"
    rf"(?:\s+light\s+(?P<radius>{NUMBER})\s*,\s*(?P<fade>{NUMBER}))?$", re.IGNORECASE)
HEADS = ("plugin", "cell", "prefix", "budget")


class Wrong(Exception):
    """A line of the layout that can't be read (line 0: the layout as a whole)."""

    def __init__(self, line: int, text: str):
        super().__init__(f"line {line}: {text}" if line else text)
        self.line, self.text = line, text


def _number(text: str):
    n = float(text)
    return int(n) if n == int(n) else n


def read(text: str) -> Layout:
    heads, heads_at, pieces = {}, {}, []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        word, rest = (line.split(None, 1) + [""])[:2]
        if word in HEADS:
            if not rest.strip():
                raise Wrong(number, f"`{word}` needs a value")
            if word in heads:
                raise Wrong(number, f"a second `{word}` line (the first is line {heads_at[word]})")
            heads_at[word] = number
            if word == "budget" and not rest.strip().isdigit():
                raise Wrong(number, f"the budget must be a whole number, not {rest.strip()!r}")
            heads[word] = rest.strip()
            continue
        m = PIECE.match(line)
        if not m:
            raise Wrong(number, f"can't read {line!r}: write `<name> <base> at x, y, z [turn t]` "
                                "or `<name> <base> next to <name>, <north|east|south|west> [turn t]`, "
                                "then [tilt x, y] [scale s] [light radius, fade]")
        at = tuple(_number(m[k]) for k in "xyz") if m["x"] is not None else None
        turn = _number(m["turn"]) if m["turn"] is not None else None
        side = m["side"].lower() if m["side"] else None
        tilt = (_number(m["tx"]), _number(m["ty"])) if m["tx"] is not None else (0, 0)
        scale = _number(m["scale"]) if m["scale"] is not None else 1
        if scale <= 0:
            raise Wrong(number, "the scale must be more than 0")
        light = (_number(m["radius"]), _number(m["fade"])) if m["radius"] is not None else None
        pieces.append(Piece(m["name"], m["base"], at, turn, m["other"], side, number, tilt, scale, light))
    for word in ("plugin", "cell", "prefix"):
        if word not in heads:
            raise Wrong(0, f"the layout has no `{word}` line")
    budget = int(heads["budget"]) if "budget" in heads else None
    return Layout(heads["plugin"], heads["cell"], heads["prefix"], budget, pieces)


def _same_turn(a: float, b: float) -> bool:
    return abs((a - b + 180) % 360 - 180) < 0.5


def resolve(lay: Layout, joins: joins_mod.Joins) -> tuple:
    """([Spot], [(line, problem)]): where each piece goes. A piece with a problem gets no spot."""
    spots, problems, given, failed = [], [], {}, {}
    for p in lay.pieces:
        if p.name in given:
            problems.append((p.line, f"the name {p.name} is given twice (first on line {given[p.name][0]})"))
            continue
        if p.at is not None:
            spot = Spot(p.name, p.base, *p.at, (p.turn or 0) % 360, p.tilt, p.scale, p.light)
        elif p.next_to in failed:
            problems.append((p.line, f"next to {p.next_to}, but {p.next_to} has a problem of its own (line {failed[p.next_to]})"))
            failed[p.name] = p.line
            continue
        elif p.next_to not in given:
            problems.append((p.line, f"next to {p.next_to}, but no piece called {p.next_to} comes before this line"))
            continue
        else:
            other = given[p.next_to][1]
            found = joins.of(other.base, p.base, p.side)
            if p.turn is not None:
                found = [j for j in found if _same_turn((other.turn + j.turn) % 360, p.turn)]
            if not found:
                turned = f" turned {_number(str(p.turn))}" if p.turn is not None else ""
                problems.append((p.line, f"vanilla never puts {p.base}{turned} {p.side} of {other.base}: give `at` instead"))
                failed[p.name] = p.line
                continue
            j = found[0]
            dx, dy = joins_mod.to_cell(j.dx, j.dy, other.turn)
            spot = Spot(p.name, p.base, _round(other.x + dx), _round(other.y + dy), _round(other.z + j.dz),
                        (other.turn + j.turn) % 360, p.tilt, p.scale, p.light)
        given[p.name] = (p.line, spot)
        spots.append(spot)
    return spots, problems


def _round(n: float):
    """Whole units when it is near one (the turns' sines aren't exact), else two decimals."""
    return int(round(n)) if abs(n - round(n)) < 0.01 else round(n, 2)


SAME_PLACE = (8, 8, 2)      # units: two pieces of one base closer than this on every axis, turned alike, are one too
                            # many (up and down less: vanilla stacks books 4 apart)


def check(lay: Layout, spots: list, bases: dict, room, placed: int = 0, lights: dict = None) -> list:
    """[(line, problem)] of a layout whose spots are worked out (line 0: the layout as a whole).
    bases: base editor ID -> form ID ("" or missing: the game has no such record); room: how many new records
    still fit in the plugin (None when it has no such limit); placed: how many of the layout's pieces already
    stand in the cell, so need no new record; lights: base editor ID -> (radius, fade) of the bases that are lights."""
    lines = {}
    for p in lay.pieces:
        lines.setdefault(p.name, p.line)      # resolve keeps the first piece of a name given twice
    problems = [(lines[s.name], f"{s.name}: there is no record called {s.base} in the game or our mods")
                for s in spots if not bases.get(s.base)]
    problems += [(lines[s.name], f"{s.name}: {s.base} isn't a light, so it can't have `light`")
                 for s in spots if s.light and bases.get(s.base) and s.base not in (lights or {})]
    for i, s in enumerate(spots):
        for t in spots[:i]:
            if (s.base == t.base and _same_turn(s.turn, t.turn) and s.tilt == t.tilt and s.scale == t.scale
                    and all(abs(a - b) < near for a, b, near in zip((s.x, s.y, s.z), (t.x, t.y, t.z), SAME_PLACE))):
                problems.append((lines[s.name], f"{s.name} stands where {t.name} (line {lines[t.name]}) stands"))
                break
    count = len(lay.pieces)
    if lay.budget is not None and count > lay.budget:
        problems.append((0, f"{count} pieces, the budget is {lay.budget}"))
    new = count - placed
    if room is not None and new > room:
        what = f"{count} pieces" if not placed else f"{new} pieces not placed yet"
        problems.append((0, f"{what}, only {room} new records fit in {lay.plugin}"))
    return sorted(problems)
