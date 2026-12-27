"""Read what a release check needs from a Skyrim SE plugin (.esp/.esm/.esl).

Reads (and changes only the header's next object ID, for mpm next-id): the header (flags, masters, next object ID), the FormIDs of the records,
the navmesh index (NAVI), and the doors of the navmeshes (NAVM's NVNM).
Format: https://en.uesp.net/wiki/Skyrim_Mod:Mod_File_Format

The checks for what a Creation Kit save quietly changes (header next object ID, navmesh index)
follow the ideas in AgentCreationKit's plugin/check.py (IronAdamant, MIT License,
https://github.com/IronAdamant/AgentCreationKit). That code is for Fallout 4; this is our own,
for Skyrim SE. Skyrim's NAVI layout is from xEdit 4.1.5's wbDefinitionsTES5.pas: an NVER
(version), then one NVMI per navmesh whose first 4 bytes are that navmesh's FormID. The rest of
NVMI (linked doors, pathing cell) and the navmesh geometry NVNM (parent cell, door triangles) are
read by the layouts in that same file (xEdit, MPL 2.0: only the layout is used, no code).

The checks of placed objects (two on one spot, size 0) and what counts as the same spot follow
ForgeKit's cell checks (crates/fk-core/src/reports.rs; Ssicaham and ForgeKit contributors, MIT License,
chosen from its MIT or Apache-2.0, https://github.com/Ssicaham/ForgeKit-SSE). Written again in Python.
"""
import itertools
import math
import struct
import zlib

ENDINGS = (".esp", ".esm", ".esl")     # a plugin's file name ends so
from dataclasses import dataclass, field

FLAG_MASTER = 0x1
FLAG_LIGHT = 0x200
FLAG_DELETED = 0x20
FLAG_INITIALLY_DISABLED = 0x800   # of a placed object: it isn't there when the game starts
FLAG_COMPRESSED = 0x40000   # the record's data is zlib, after a 4-byte uncompressed size
# A navmesh with this record flag ("NavmeshGenCell" in xEdit) is never in a navmesh index: in Skyrim.esm
# (read 4 Dec 2026), exactly the 505 navmeshes with it are unindexed and all 15461 others are indexed.
FLAG_NAVMESH_GEN_CELL = 0x80000000
LIGHT_FIRST, LIGHT_LAST = 0x800, 0xFFF     # the object IDs a light plugin may use
LIGHT_MAX = LIGHT_LAST - LIGHT_FIRST + 1     # 2048 new records
# A header of version 1.71 (the Creation Kit of game 1.6.1130 and later writes it) lets a light plugin
# start at 0x000 too: 4096 records. The game before 1.6.1130 can't load such records, so a plugin that
# uses them needs game 1.6.1130 or newer. Our mods assume the latest game, so that isn't warned about.
# (The CK's "Compact Active File Form IDs" moves records there.)
LIGHT_FIRST_171 = 0x000


@dataclass
class PluginInfo:
    master: bool
    light: bool
    masters: list
    version: float = 1.7                           # header (HEDR) version: 1.7, or 1.71 from newer CKs
    own_ids: list = field(default_factory=list)   # object IDs (low 24 bits) of the plugin's own new records
    overrides: int = 0                             # records that change a master's record
    next_id: int = 0                               # header (HEDR): the object ID the CK gives the next new record
    new_navmeshes: list = field(default_factory=list)  # FormIDs of the plugin's own navmeshes (NAVM), not deleted
    navmesh_index: list = None                     # FormIDs listed in the navmesh index (NAVI); None: no NAVI
    deleted_master_navmeshes: list = field(default_factory=list)  # FormIDs of masters' navmeshes marked deleted
    cell_refs: dict = field(default_factory=dict)  # cell FormID: the references (REFR) the plugin has in it
    # where the plugin's own interior navmeshes' doors lead: (navmesh, cell, door reference, from), where
    # from is "NVNM" (the navmesh's door triangles) or "NAVI" (its navmesh index entry)
    interior_doors: list = field(default_factory=list)
    zero_size: list = field(default_factory=list)  # FormIDs of placed objects scaled to 0
    # (cell, base object, where) -> FormIDs of the placed objects there that are always shown
    spots: dict = field(default_factory=dict)


def subrecords(data: bytes):
    """Yield (signature, data). An XXXX subrecord gives the size of the next one when it's over 65535 bytes."""
    i, big = 0, None
    while i + 6 <= len(data):
        sig = data[i:i + 4]
        size = struct.unpack_from("<H", data, i + 4)[0]
        i += 6
        if sig == b"XXXX":
            big = struct.unpack_from("<I", data, i)[0]
            i += size
            continue
        if big is not None:
            size, big = big, None
        yield sig, data[i:i + size]
        i += size


def record_data(data: bytes, offset: int) -> bytes:
    size, flags = struct.unpack_from("<II", data, offset + 4)
    body = data[offset + 24:offset + 24 + size]
    if flags & FLAG_COMPRESSED:
        body = zlib.decompress(body[4:])
    return body


CELL_GROUPS = (6, 8, 9)   # group types whose label is a cell: its children, persistent and temporary children


def _records(data: bytes, start: int, end: int, cell: int = 0):
    """Yield (offset, signature, flags, FormID, cell) for every record, inside groups too.
    cell: the cell whose children group the record is in (references, navmeshes), else 0."""
    i = start
    while i + 24 <= end:
        sig = data[i:i + 4]
        size = struct.unpack_from("<I", data, i + 4)[0]
        if sig == b"GRUP":
            if size < 24:
                raise ValueError(f"broken group at byte {i}")
            label, kind = struct.unpack_from("<Ii", data, i + 8)
            yield from _records(data, i + 24, i + size, label if kind in CELL_GROUPS else cell)
            i += size
        else:
            flags, formid = struct.unpack_from("<II", data, i + 8)
            yield i, sig, flags, formid, cell
            i += 24 + size


def _count(body: bytes, at: int, item: int) -> int:
    """Skip a list that starts with its length (4 bytes): return where the data after it starts."""
    return at + 4 + struct.unpack_from("<I", body, at)[0] * item


def navmesh_doors(body: bytes):
    """(worldspace, cell, door references) from a navmesh's geometry (NVNM). worldspace 0 is an interior,
    and then cell is its cell. Layout from xEdit 4.1.5's wbDefinitionsTES5.pas: version, CRC, worldspace,
    cell (or grid), then lists of vertices (12 bytes each), triangles (16), edge links (10), and door
    triangles (10: triangle, door type, door reference)."""
    _, _, worldspace, cell = struct.unpack_from("<IIII", body)
    at = _count(body, 16, 12)
    at = _count(body, at, 16)
    at = _count(body, at, 10)
    n = struct.unpack_from("<I", body, at)[0]
    doors = [struct.unpack_from("<I", body, at + 4 + k * 10 + 6)[0] for k in range(n)]
    return worldspace, cell, doors


def index_entry_doors(sub: bytes):
    """(navmesh, worldspace, cell, linked doors) from one navmesh index entry (NVMI). Layout from xEdit
    4.1.5's wbDefinitionsTES5.pas: navmesh, 4 bytes, X Y Z, a flag (24 bytes); merged-to and preferred-merges
    lists (4 bytes each); linked doors (8: 4 bytes, door reference); 'is island' (1 byte), and if so the
    island (24 bytes, triangles of 6, vertices of 12); then CRC, worldspace and cell (or grid)."""
    navmesh = struct.unpack_from("<I", sub)[0]
    at = _count(sub, 24, 4)
    at = _count(sub, at, 4)
    n = struct.unpack_from("<I", sub, at)[0]
    doors = [struct.unpack_from("<I", sub, at + 4 + k * 8 + 4)[0] for k in range(n)]
    at += 4 + n * 8
    if sub[at]:
        at = _count(sub, at + 1 + 24, 6)
        at = _count(sub, at, 12)
    else:
        at += 1
    _, worldspace, cell = struct.unpack_from("<III", sub, at)
    return navmesh, worldspace, cell, doors


def _placed(info: PluginInfo, formid: int, flags: int, cell: int, body: bytes) -> None:
    """Note a placed object (REFR or ACHR): its size, and where it stands. One that is switched off, deleted,
    or shown and hidden by another object (XESP) may share its spot: two of them take turns."""
    if flags & FLAG_DELETED:
        return
    fields = dict(subrecords(body))
    scale = 1.0
    if len(fields.get(b"XSCL", b"")) >= 4:
        scale = struct.unpack_from("<f", fields[b"XSCL"])[0]
        if not math.isfinite(scale):
            return
        if scale <= 0:
            info.zero_size.append(formid)
    if flags & FLAG_INITIALLY_DISABLED or b"XESP" in fields:
        return
    if len(fields.get(b"NAME", b"")) < 4 or len(fields.get(b"DATA", b"")) < 24:
        return
    at = struct.unpack_from("<6f", fields[b"DATA"])
    if not all(map(math.isfinite, at)):
        return
    # to half a unit, a hundredth of a radian and a hundredth of the size
    spot = tuple(round(v * 2) for v in at[:3]) + tuple(round(v * 100) for v in (*at[3:], scale))
    base = struct.unpack_from("<I", fields[b"NAME"])[0]
    # XPRM is the box or ball of a trigger: two of different sizes are two different things
    info.spots.setdefault((cell, base, spot, fields.get(b"XPRM")), []).append(formid)


def read(data: bytes) -> PluginInfo:
    if len(data) < 24 or data[:4] != b"TES4":
        raise ValueError("not a Skyrim plugin (no TES4 header)")
    size, flags = struct.unpack_from("<II", data, 4)
    masters, next_id, version = [], 0, 1.7
    end = 24 + size
    for sig, sub in subrecords(data[24:end]):
        if sig == b"MAST":
            masters.append(sub.split(b"\0", 1)[0].decode("cp1252"))
        elif sig == b"HEDR" and len(sub) >= 12:
            version, _, next_id = struct.unpack_from("<fiI", sub)   # version, record count, next object ID
    info = PluginInfo(master=bool(flags & FLAG_MASTER), light=bool(flags & FLAG_LIGHT), masters=masters,
                      version=version, next_id=next_id)
    mine = len(masters)
    for offset, sig, rec_flags, formid, cell in _records(data, end, len(data)):
        own = formid >> 24 >= mine
        if own:
            info.own_ids.append(formid & 0xFFFFFF)
        else:
            info.overrides += 1
        if sig == b"REFR" and cell:
            info.cell_refs.setdefault(cell, set()).add(formid)
        if sig in (b"REFR", b"ACHR") and cell:
            try:
                _placed(info, formid, rec_flags, cell, record_data(data, offset))
            except (zlib.error, struct.error):
                pass   # a broken record: nothing to say about where it stands
        if sig == b"NAVM" and not own and rec_flags & FLAG_DELETED:
            info.deleted_master_navmeshes.append(formid)
        if sig == b"NAVM" and own and not rec_flags & FLAG_DELETED:
            if not rec_flags & FLAG_NAVMESH_GEN_CELL:
                info.new_navmeshes.append(formid)
            for sub_sig, sub in subrecords(record_data(data, offset)):
                if sub_sig == b"NVNM" and len(sub) >= 16:
                    try:
                        worldspace, parent, doors = navmesh_doors(sub)
                    except struct.error:
                        continue   # shorter than xEdit's layout: its doors can't be read
                    if worldspace == 0:
                        info.interior_doors += [(formid, parent, d, "NVNM") for d in doors]
        elif sig == b"NAVI":
            if info.navmesh_index is None:
                info.navmesh_index = []
            for sub_sig, sub in subrecords(record_data(data, offset)):
                if sub_sig == b"NVMI" and len(sub) >= 4:
                    navmesh = struct.unpack_from("<I", sub)[0]
                    info.navmesh_index.append(navmesh)
                    if navmesh >> 24 >= mine:
                        try:
                            _, worldspace, parent, doors = index_entry_doors(sub)
                        except (struct.error, IndexError):
                            continue   # an entry shorter than xEdit's layout: its doors can't be read
                        if worldspace == 0:
                            info.interior_doors += [(navmesh, parent, d, "NAVI") for d in doors]
    return info


def light_range(info: PluginInfo) -> tuple:
    """(first, last): the object IDs a light plugin with this header may use."""
    if round(info.version, 2) >= 1.71:    # the header stores a float: 1.71 reads as 1.7100000381
        return LIGHT_FIRST_171, LIGHT_LAST
    return LIGHT_FIRST, LIGHT_LAST


def light_max(info: PluginInfo) -> int:
    """How many new records a light plugin with this header may have: 2048, or 4096 with a 1.71 header."""
    first, last = light_range(info)
    return last - first + 1


def light_room(info: PluginInfo) -> tuple:
    """(records used, the most it may have, new records that fit, free after compacting) for a light plugin.
    The CK hands out the header's next object ID, which `mpm next-id` sets to the newest record + 1 (0x800 when
    there is none yet), so "fit" counts from there to the end of the range: so many the CK makes with a right number.
    Gaps lower down are filled by Compact Active File Form IDs: it gives the records outside the range the lowest free
    numbers, and leaves those inside it where they are (tried on 22 Dec 2026). So in the end every gap can be used."""
    first, last = light_range(info)
    used, most = len(info.own_ids), last - first + 1
    after_compact = max(0, most - used)
    fit = max(0, last - wanted_next_id(info) + 1)
    return used, most, min(fit, after_compact), after_compact


def free_ids(info: PluginInfo):
    """The free object IDs for new records, in the order Compact Active File Form IDs takes them: the lowest first in a
    light plugin (0 is never used), which leaves those after the newest record for the CK. Else: after the newest."""
    if not info.light:
        yield from itertools.count(wanted_next_id(info))
    used, (first, last) = set(info.own_ids), light_range(info)
    yield from (i for i in range(max(first, 1), last + 1) if i not in used)


FIX = "To set it to the newest record + 1: py mpm.py next-id <plugin> --apply"


def wanted_next_id(info: PluginInfo) -> int:
    """The next object ID the header should have: the newest own record + 1 (what the CK itself writes
    when it makes a record), or 0x800 when the plugin has no records of its own yet."""
    return max(info.own_ids, default=LIGHT_FIRST - 1) + 1


def with_next_id(data: bytes, object_id: int) -> bytes:
    """The plugin's bytes with the header's next object ID (the last 4 bytes of HEDR) set to object_id.
    Nothing else changes: same size, same records. The top byte of the old value is kept."""
    if len(data) < 24 or data[:4] != b"TES4":
        raise ValueError("not a Skyrim plugin (no TES4 header)")
    end = 24 + struct.unpack_from("<I", data, 4)[0]
    i = 24
    while i + 6 <= end:                 # the header's subrecords: signature, size, data
        sig, size = data[i:i + 4], struct.unpack_from("<H", data, i + 4)[0]
        if sig == b"HEDR" and size >= 12:
            at = i + 6 + 8              # HEDR: version (4 bytes), record count (4), next object ID (4)
            old = struct.unpack_from("<I", data, at)[0]
            return data[:at] + struct.pack("<I", (old & 0xFF000000) | (object_id & 0xFFFFFF)) + data[at + 4:]
        i += 6 + size
    raise ValueError("the header has no HEDR")


def problems(info: PluginInfo) -> list:
    """(level, text) pairs: 'error' blocks a release, 'warning' is worth a look."""
    found = []
    if info.light:
        first, last = light_range(info)
        span = f"0x{first:03X}-0x{last:03X}"
        outside = sorted(i for i in info.own_ids if not first <= i <= last)
        if outside:
            shown = ", ".join(f"0x{i:06X}" for i in outside[:5]) + (" …" if len(outside) > 5 else "")
            found.append(("error", f"light plugin with {len(outside)} record(s) outside {span}: {shown}"))
        # The CK gives the next new record this ID. 0x1000 (just after the range) is fine until a record is
        # made; past it, the CK has already handed out an ID outside the range at least once (it once went to 0x1010).
        if (info.next_id & 0xFFFFFF) > last + 1:
            found.append(("warning", f"header's next object ID is 0x{info.next_id & 0xFFFFFF:06X}, past the light "
                                     f"range: the next record the CK makes will be outside {span}. "
                                     f"{FIX}"))
    elif len(info.own_ids) <= LIGHT_MAX:
        found.append(("warning", f"{len(info.own_ids)} new record(s): it could be a light plugin (ESL flag)"))
    # The header should name an ID after the newest record (the CK writes the highest + 1). xEdit skips
    # IDs already taken (TwbFile.NewFormID, 4.1.5f); whether the Creation Kit does isn't known, so: a warning.
    newest = max(info.own_ids, default=None)
    if newest is not None and (info.next_id & 0xFFFFFF) <= newest:
        found.append(("warning", f"header's next object ID is 0x{info.next_id & 0xFFFFFF:06X}, behind the newest "
                                 f"record (0x{newest:06X}): a new record the Creation Kit makes might reuse a "
                                 f"used ID. {FIX}"))
    found += _placed_problems(info)
    found += _navmesh_problems(info)
    return found


def _ids(formids) -> str:
    return ", ".join(f"{f:08X}" for f in formids[:5]) + (" …" if len(formids) > 5 else "")


def _placed_problems(info: PluginInfo) -> list:
    """What goes unnoticed in the CK's render window: the same object twice on one spot (Ctrl+D leaves the
    copy right on top of the first one), and an object of size 0, which can't be seen."""
    found = []
    mine = len(info.masters)
    twins = []
    for ids in info.spots.values():
        # Only what we placed can be our leftover copy: a master's objects aren't ours to delete.
        ids = sorted(ids)   # masters' FormIDs sort before ours
        first, copies = ids[0], [i for i in ids[1:] if i >> 24 >= mine]
        if copies:
            twins.append(f"{_ids(copies)} on {first:08X}")
    if twins:
        shown = "; ".join(sorted(twins)[:3]) + (" …" if len(twins) > 3 else "")
        found.append(("warning", f"the same object is placed more than once on one spot, in {len(twins)} place(s): "
                                 f"{shown}. Is one a copy that was never moved (Ctrl+D)? If so, delete ours in the CK"))
    if info.zero_size:
        found.append(("warning", f"{len(info.zero_size)} placed object(s) of size 0, which can't be seen: "
                                 f"{_ids(info.zero_size)}"))
    return found


def _navmesh_problems(info: PluginInfo) -> list:
    """Every navmesh the plugin adds needs its entry (NVMI) in the navmesh index (NAVI), or the game can
    crash entering that cell. The CK writes them when it saves a finalized navmesh."""
    found = _deleted_master_navmeshes(info) + _interior_door_problems(info)
    mine = len(info.masters)
    if info.navmesh_index is None:
        if info.new_navmeshes:
            found.append(("error", f"{len(info.new_navmeshes)} new navmesh(es) but no navmesh index (NAVI): "
                                   "finalize the navmesh in the Creation Kit and save"))
        return found
    no_file = [f for f in info.navmesh_index if f >> 24 > mine]
    if no_file:
        found.append(("error", f"navmesh index entries for a file the plugin doesn't have: {_ids(no_file)}"))
    listed = {f for f in info.navmesh_index if f >> 24 == mine}
    missing = [f for f in info.new_navmeshes if f not in listed]
    if missing:
        found.append(("error", f"{len(missing)} new navmesh(es) missing from the navmesh index (NAVI): "
                               f"{_ids(missing)}. The game can crash in that cell: finalize the navmesh in the CK"))
    stray = sorted(listed - set(info.new_navmeshes))
    if stray:
        found.append(("warning", f"navmesh index entries for navmeshes the plugin doesn't have: {_ids(stray)}"))
    return found


def _deleted_master_navmeshes(info: PluginInfo) -> list:
    """A master's navmesh marked deleted (the CK's "Cut Selected Object" does it) is a known cause of crashes."""
    if not info.deleted_master_navmeshes:
        return []
    by_file = {}
    for f in info.deleted_master_navmeshes:
        name = info.masters[f >> 24] if f >> 24 < len(info.masters) else f"master {f >> 24:02X}"
        by_file.setdefault(name, []).append(f)
    shown = "; ".join(f"{name}'s {_ids(ids)}" for name, ids in by_file.items())
    return [("error", f"{len(info.deleted_master_navmeshes)} navmesh(es) of a master deleted: {shown}. "
                      "Deleted vanilla navmeshes can crash the game: take the deletion out again (in xEdit, "
                      "remove the record from the plugin) and change the navmesh in the CK instead of cutting it")]


def _interior_door_problems(info: PluginInfo) -> list:
    """A door triangle of one of the plugin's own interior navmeshes must lead to a door in that same cell,
    and so must the doors its navmesh index entry lists. A cell duplicated from another in the CK keeps the
    other cell's doors: NPCs then can't leave. A door the plugin doesn't place anywhere, in a master's cell,
    is most likely that master's own door there: it can't be checked without reading the master."""
    placed = {r for refs in info.cell_refs.values() for r in refs}
    mine = len(info.masters)
    found = []
    for navmesh, cell, door, where in info.interior_doors:
        if door in info.cell_refs.get(cell, ()):
            continue
        if cell >> 24 < mine and door not in placed:
            continue
        what = "door triangle" if where == "NVNM" else "navmesh index (NAVI) entry"
        found.append(("error", f"interior navmesh {navmesh:08X} in cell {cell:08X}: its {what} leads to door "
                               f"{door:08X}, which isn't in that cell. Was the cell duplicated from another? "
                               "Redo the door triangles in the CK's navmesh editor and finalize the navmesh"))
    return found
