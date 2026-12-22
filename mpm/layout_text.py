"""A cell's placed pieces as Spriggit text: read them all, change some, add new ones.

`mpm layout write` uses this for what the Creation Kit does slowly (about 14 seconds a piece, mostly typing).
Only the blocks of the pieces that are asked for change: every other line stays as it was.
The plugin keeps a light's radius and fade as the difference from the light it is made from, and turns in radians;
here a piece's turn and tilt are degrees, as the CK shows them, and its light is that difference.
"""
import math
import os
import struct
from collections import namedtuple

from . import records

Standing = namedtuple("Standing", "edid form base x y z turn tilt scale light", defaults=((0.0, 0.0), 1.0, None))
LISTS = ("Persistent:", "Temporary:")


class CantWrite(Exception):
    pass


def cell_file(folder: str, cell: str) -> str:
    """The file of an interior cell (by its editor ID) in a plugin's text folder, or ""."""
    start = cell.lower() + " - "
    for top, dirs, names in os.walk(os.path.join(folder, "Cells")):
        for name in dirs + names:
            if name.lower().startswith(start):
                path = os.path.join(top, name)
                return os.path.join(path, "RecordData.yaml") if os.path.isdir(path) else path
    return ""


def _blocks(lines: list):
    """(first line, line after the last) of each placed reference."""
    i = 0
    while i < len(lines):
        if lines[i].rstrip() in LISTS:
            end, at = records._block_end(lines, i), i + 1
            for j in range(i + 2, end + 1):
                if j == end or lines[j].startswith("- "):
                    yield at, j
                    at = j
            i = end
        else:
            i += 1


def _turns(block: list) -> tuple:
    """The rotation about X, Y and Z in degrees, from a reference's Placement."""
    at = next((i for i, line in enumerate(block) if line.strip() == "Placement:"), None)
    said = records._value(block[at:records._block_end(block, at)], "Rotation") if at is not None else ""
    return tuple(math.degrees(float(n)) % 360 for n in said.split(",")) if said else (0.0, 0.0, 0.0)


def read_block(block: list) -> Standing:
    xyz, _ = records._placement(block)
    x, y, z = _turns(block)
    radius, fade = records._value(block, "Radius"), records._value(block, "FadeOffset")
    return Standing(records._value(block, "EditorID"), records._value(block, "FormKey"), records._value(block, "Base"),
                    *(n or 0.0 for n in xyz), z, (x, y), float(records._value(block, "Scale") or 1),
                    (float(radius or 0), float(fade or 0)) if radius or fade else None)


def outdented(blocks: list) -> list:
    """Reference blocks from deeper in a file (a world's cells), as they would stand in an interior cell's."""
    deep = [len(b[0]) - len(b[0].lstrip()) for b in blocks]
    return [[line[n:] for line in b] for n, b in zip(deep, blocks)]


def standing(text: str) -> list:
    """Everything placed in the cell: [Standing]."""
    lines = text.splitlines()
    return [read_block(lines[a:b]) for a, b in _blocks(lines)]


def number(n: float) -> str:
    """A number as Spriggit writes it: the shortest text that is the same 32-bit number."""
    if abs(n) < 1e-4:
        return "0"
    want = struct.pack("<f", n)
    n, = struct.unpack("<f", want)
    for digits in range(1, 10):
        text = f"{n:.{digits}g}"
        if struct.pack("<f", float(text)) == want:
            break
    return f"{float(text):.10f}".rstrip("0").rstrip(".") if "e" in text else text


def _own_lines(step) -> list:
    """The lines of a piece that say where it stands and how big it is."""
    turns = [number(math.radians(t % 360)) for t in (*step.tilt, step.turn)]
    lines = [f"  Scale: {number(step.scale)}"] if abs(step.scale - 1) > 1e-4 else []
    at, place = [number(n) for n in step.at], []
    if at != ["0", "0", "0"]:
        place.append("    Position: " + ", ".join(at))
    if turns != ["0", "0", "0"]:
        place.append("    Rotation: " + ", ".join(turns))
    return lines + (["  Placement:"] + place if place else ["  Placement: {}"])


def _light_lines(light, old=()) -> list:
    """The lines of a light's own radius and fade. old: the lines inside its LightData so far, whose rest is kept."""
    fade = [f"    FadeOffset: {number(light[1])}"] if number(light[1]) != "0" else []
    rest = [line for line in old if not line.startswith("    FadeOffset:")]
    at = next((i for i, line in enumerate(rest) if line.startswith("    ShadowDepthBias:")), len(rest))
    bias = [] if at < len(rest) else ["    ShadowDepthBias: 1"]
    return [f"  Radius: {number(light[0])}", "  LightData:", *rest[:at], *fade, *rest[at:], *bias]


def _without(block: list, key: str) -> list:
    at = next((i for i, line in enumerate(block) if line.startswith(f"  {key}:")), None)
    return block if at is None else block[:at] + block[records._block_end(block, at):]


def _moved(block: list, step, forms: dict) -> list:
    light = []
    if step.do == "swap":       # another object under the same name: the old one's light goes with it
        block = [f"  Base: {forms[step.base]}" if line.startswith("  Base:") else line for line in block]
        block = _without(_without(block, "Radius"), "LightData")
    if step.light is not None:
        old = next((i for i, line in enumerate(block) if line.startswith("  LightData:")), None)
        light = _light_lines(step.light, block[old + 1:records._block_end(block, old)] if old is not None else ())
        block = _without(_without(block, "Radius"), "LightData")
    block = _without(block, "Scale")
    at = next((i for i, line in enumerate(block) if line.startswith("  Placement:")), len(block))
    after = records._block_end(block, at) if at < len(block) else at
    return block[:at] + light + _own_lines(step) + block[after:]


def changed(text: str, plugin: str, steps, forms: dict, free_ids) -> tuple:
    """(the cell's new text, [object ID of each new piece]). steps: layout_place.Step, their light the difference
    from the base light; forms: base editor ID -> form ID; free_ids: free object IDs, one after the other."""
    lines, added, new, free_ids = text.splitlines(), [], [], iter(free_ids)
    where = {}
    for a, b in _blocks(lines):
        where.setdefault(records._value(lines[a:b], "EditorID").lower(), (a, b))
    moves = []
    for step in steps:
        if step.do == "place":
            number_of_it = next(free_ids, None)
            if number_of_it is None:
                raise CantWrite(f"no number is left for {step.edid}: a light plugin has at most 4096 records")
            added.append(f"{number_of_it:06X}")
            new += ["- MutagenObjectType: PlacedObject", f"  FormKey: {added[-1]}:{plugin}", f"  EditorID: {step.edid}",
                    f"  Base: {forms[step.base]}", *(_light_lines(step.light) if step.light is not None else []), *_own_lines(step)]
        elif step.do in ("move", "swap"):
            moves.append((*where[step.edid.lower()], step))
    at = next((i for i, line in enumerate(lines) if line.rstrip() == "Temporary:"), None)
    if new and at is None:
        raise CantWrite("nothing stands in the cell yet: have the CK place its first piece (layout place)")
    end = records._block_end(lines, at) if at is not None else len(lines)
    for a, b, step in sorted(moves, key=lambda m: -m[0]):
        block = _moved(lines[a:b], step, forms)
        end += (len(block) - (b - a)) if a < end else 0
        lines[a:b] = block
    lines[end:end] = new
    return "\n".join(lines) + ("\n" if text.endswith("\n") else ""), added
