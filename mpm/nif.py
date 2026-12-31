"""The shape of a mesh (.nif) of Skyrim Special Edition: its triangles, as they stand in the mesh's own space.

Just enough of the format to answer "where is this thing's surface?": the header, the nodes' places and turns, and
the vertices and triangles of its shapes. Left out: shapes that are hidden, and those with an effect shader (glows and
beams, which nothing rests on). The outermost node's own place and turn are left out too: the game puts the placed
thing's in their stead (about one mesh in twelve has a turn there, Solitude's walls for example). A thing that bends, like a book that opens, keeps its vertices with its bones; for
those we take its collision boxes, the shape the game itself lets lie on a shelf.

The layout of the blocks was worked out from the game's files with NifSkope's field names. Only reads.
"""
import math
import struct

HAVOK = 69.99125        # game units in one unit of the collision's
HIDDEN = 1
SHAPES = ("BSTriShape", "BSMeshLODTriShape", "BSLODTriShape")
BOX_SIDES = ((0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
             (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3))


def _is_node(kind: str) -> bool:
    return kind.endswith("Node") and kind != "BSFurnitureMarkerNode"      # that one only says where people sit


def _blocks(data: bytes) -> list:
    """[(type, bytes)] of every block, from the header's lists."""
    at = data.index(b"\n") + 1
    version, _, _, count, stream = struct.unpack_from("<IBIII", data, at)
    if version != 0x14020007 or stream != 100:
        raise ValueError(f"not a mesh of Skyrim Special Edition (version {version:#x}, stream {stream})")
    at += 17
    for _ in range(3):      # author, process script, export script
        at += 1 + data[at]
    types, at = [], at + 2
    for _ in range(struct.unpack_from("<H", data, at - 2)[0]):
        n = struct.unpack_from("<I", data, at)[0]
        types.append(data[at + 4:at + 4 + n].decode("latin-1"))
        at += 4 + n
    which = struct.unpack_from(f"<{count}H", data, at)
    at += 2 * count
    sizes = struct.unpack_from(f"<{count}I", data, at)
    at += 4 * count
    strings = struct.unpack_from("<I", data, at)[0]
    at += 8
    for _ in range(strings):
        at += 4 + struct.unpack_from("<I", data, at)[0]
    at += 4 + 4 * struct.unpack_from("<I", data, at)[0]
    out = []
    for w, size in zip(which, sizes):
        out.append((types[w & 0x7FFF], data[at:at + size]))
        at += size
    return out


def _turn(m, p) -> tuple:
    return tuple(m[3 * r] * p[0] + m[3 * r + 1] * p[1] + m[3 * r + 2] * p[2] for r in range(3))


def _object(block: bytes) -> tuple:
    """(flags, move, turn as 9 numbers, scale, where the rest begins) of a node or a shape."""
    at = 8 + 4 * struct.unpack_from("<I", block, 4)[0] + 4
    flags, *n = struct.unpack_from("<I13f", block, at)
    return flags, n[:3], n[3:12], n[12], at + 60


def _shape(block: bytes, at: int, blocks: list) -> list:
    """The triangles of a shape in its own space ([] when they aren't here, or when it is only a glow)."""
    shader = struct.unpack_from("<i", block, at + 20)[0]
    if 0 <= shader < len(blocks) and "Effect" in blocks[shader][0]:
        return []
    layout, triangles, vertices, size = struct.unpack_from("<QHHI", block, at + 28)
    step, at = (layout & 15) * 4, at + 44
    if not size or not vertices:
        return []
    points = [struct.unpack_from("<3f", block, at + step * i) for i in range(vertices)]
    corners = struct.iter_unpack("<3H", block[at + step * vertices:at + step * vertices + 6 * triangles])
    return [(points[a], points[b], points[c]) for a, b, c in corners]


def _box(blocks: list, block: bytes) -> tuple:
    """(the node it belongs to, its triangles) of a collision object that is a box, else (-1, [])."""
    target, _, body = struct.unpack_from("<iHi", block)
    kind, data = blocks[body] if 0 <= body < len(blocks) else ("", b"")
    if not kind.startswith("bhkRigidBody"):
        return -1, []
    shape = struct.unpack_from("<i", data)[0]
    if not 0 <= shape < len(blocks) or blocks[shape][0] != "bhkBoxShape":
        return -1, []
    half = struct.unpack_from("<3f", blocks[shape][1], 16)
    points = [tuple(s * h for s, h in zip((x, y, z), half)) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    if kind == "bhkRigidBodyT":     # the T: it has a place and a turn of its own
        mx, my, mz, _, x, y, z, w = struct.unpack_from("<8f", data, 52)
        m = (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
             2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
             2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y))
        points = [tuple(a + b for a, b in zip(_turn(m, p), (mx, my, mz))) for p in points]
    points = [tuple(HAVOK * c for c in p) for p in points]
    return target, [tuple(points[i] for i in side) for side in BOX_SIDES]


def triangles(data: bytes) -> list:
    """Every triangle that can be seen, as three points in the mesh's own space. ValueError: not such a mesh."""
    try:
        return _triangles(_blocks(data))
    except (struct.error, IndexError) as e:
        raise ValueError(f"the mesh is cut short or damaged ({e})") from None


def _triangles(blocks: list) -> list:
    nodes, parent, found = {}, {}, []
    for i, (kind, block) in enumerate(blocks):
        if _is_node(kind):
            nodes[i] = _object(block)
            at = nodes[i][4]        # then the collision, and the children
            for child in struct.unpack_from(f"<{struct.unpack_from('<I', block, at)[0]}i", block, at + 4):
                parent[child] = i
        elif kind in SHAPES:
            nodes[i] = _object(block)
            found.append((i, _shape(block, nodes[i][4], blocks)))
    if not any(t for _, t in found):
        found = [_box(blocks, block) for kind, block in blocks if kind == "bhkCollisionObject"]
    out = []
    for i, shape in found:
        hidden, chain, been = False, [], set()
        while i in nodes and i not in been:
            been.add(i)     # a damaged mesh may have a node inside itself
            flags, move, turn, scale, _ = nodes[i]
            hidden |= bool(flags & HIDDEN)
            if i:       # 0 is the outermost
                chain.append((move, turn, scale))
            i = parent.get(i, -1)
        if hidden:
            continue
        moved = {}
        for triangle in shape:
            for p in triangle:
                if p not in moved:
                    q = p
                    for move, turn, scale in chain:
                        q = tuple(scale * c + m for c, m in zip(_turn(turn, q), move))
                    moved[p] = q
            out.append(tuple(moved[p] for p in triangle))
    return [t for t in out if all(math.isfinite(c) for p in t for c in p)]
