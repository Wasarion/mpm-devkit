"""A layout seen from above, as an SVG picture: one drawing per level, each piece its outline and its name.

Each piece is drawn as its record's Object Bounds (the box the game gives it), turned as it stands. North is up.
A level is the pieces whose height rounds to the same 128 units; the drawings stand side by side, highest first.
"""
import math

from . import joins

LEVEL = 128
GAP = 1024           # units between two levels' drawings
UNKNOWN = ((-64, -64, 0), (64, 64, 128))     # a piece whose bounds aren't known: a small square


def _corners(spot, bounds):
    (x1, y1, _), (x2, y2, _) = bounds.get(spot.base, UNKNOWN)
    out = []
    for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2)):
        dx, dy = joins.to_cell(x, y, spot.turn)
        out.append((round(spot.x + dx), round(-(spot.y + dy))))      # SVG's y grows downwards: north is up
    return out


def svg(spots: list, bounds: dict) -> str:
    """The picture. bounds: base editor ID -> ((x1, y1, z1), (x2, y2, z2))."""
    levels = {}
    for s in spots:
        levels.setdefault(math.floor(s.z / LEVEL + 0.5) * LEVEL, []).append(s)     # halves always up
    groups, left, top, bottom = [], 0, 0, 0
    for height in sorted(levels, reverse=True):
        drawn = [(s, _corners(s, bounds)) for s in levels[height]]
        xs = [x for _, c in drawn for x, _ in c]
        ys = [y for _, c in drawn for _, y in c]
        shift = left - min(xs)
        top, bottom = min(top, min(ys)), max(bottom, max(ys))
        parts = [f'<g transform="translate({shift},0)"><title>height {height}</title>',
                 f'<text x="{min(xs)}" y="{min(ys) - 48}" font-size="96">height {height}</text>']
        for s, c in drawn:
            points = " ".join(f"{x},{y}" for x, y in c)
            parts.append(f'<polygon points="{points}" fill="#d9c9a8" stroke="#5a4a2a" stroke-width="8"/>')
            parts.append(f'<text x="{round(s.x)}" y="{round(-s.y)}" font-size="64" text-anchor="middle">{s.name}</text>')
        groups.append("".join(parts) + "</g>")
        left += max(xs) - min(xs) + GAP
    width, height = max(left - GAP, 1), bottom - top + 256
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 {top - 192} {width} {height}" '
            f'font-family="sans-serif">' + "".join(groups) + "</svg>")
