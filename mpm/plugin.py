"""Read what a release check needs from a Skyrim SE plugin (.esp/.esm/.esl).

Only reads: the header (flags, masters, next object ID), the FormIDs of the records,
and the navmesh index (NAVI).
Format: https://en.uesp.net/wiki/Skyrim_Mod:Mod_File_Format

The checks for what a Creation Kit save quietly changes (header next object ID, navmesh index)
follow the ideas in AgentCreationKit's plugin/check.py (IronAdamant, MIT License,
https://github.com/IronAdamant/AgentCreationKit). That code is for Fallout 4; this is our own,
for Skyrim SE. Skyrim's NAVI layout is from xEdit 4.1.5's wbDefinitionsTES5.pas: an NVER
(version), then one NVMI per navmesh whose first 4 bytes are that navmesh's FormID.
"""
import struct
import zlib

ENDINGS = (".esp", ".esm", ".esl")     # a plugin's file name ends so
from dataclasses import dataclass, field

FLAG_MASTER = 0x1
FLAG_LIGHT = 0x200
FLAG_DELETED = 0x20
FLAG_COMPRESSED = 0x40000   # the record's data is zlib, after a 4-byte uncompressed size
# A navmesh with this record flag ("NavmeshGenCell" in xEdit) is never in a navmesh index: in Skyrim.esm
# (read 4 Dec 2026), exactly the 505 navmeshes with it are unindexed and all 15461 others are indexed.
FLAG_NAVMESH_GEN_CELL = 0x80000000
LIGHT_FIRST, LIGHT_LAST = 0x800, 0xFFF     # the object IDs a light plugin may use
LIGHT_MAX = LIGHT_LAST - LIGHT_FIRST + 1     # 2048 new records
# A header of version 1.71 (the Creation Kit of game 1.6.1130 and later writes it) lets a light plugin
# start at 0x000 too: 4096 records. The game before 1.6.1130 can't load such records, so a plugin that
# uses them needs game 1.6.1130 or newer. (The CK's "Compact Active File Form IDs" moves records there.)
LIGHT_FIRST_171 = 0x000
GAME_FOR_171 = "1.6.1130"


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


def _records(data: bytes, start: int, end: int):
    """Yield (offset, signature, flags, FormID) for every record, inside groups too."""
    i = start
    while i + 24 <= end:
        sig = data[i:i + 4]
        size = struct.unpack_from("<I", data, i + 4)[0]
        if sig == b"GRUP":
            if size < 24:
                raise ValueError(f"broken group at byte {i}")
            yield from _records(data, i + 24, i + size)
            i += size
        else:
            flags, formid = struct.unpack_from("<II", data, i + 8)
            yield i, sig, flags, formid
            i += 24 + size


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
    for offset, sig, rec_flags, formid in _records(data, end, len(data)):
        own = formid >> 24 >= mine
        if own:
            info.own_ids.append(formid & 0xFFFFFF)
        else:
            info.overrides += 1
        if sig == b"NAVM" and own and not rec_flags & (FLAG_DELETED | FLAG_NAVMESH_GEN_CELL):
            info.new_navmeshes.append(formid)
        elif sig == b"NAVI":
            if info.navmesh_index is None:
                info.navmesh_index = []
            for sub_sig, sub in subrecords(record_data(data, offset)):
                if sub_sig == b"NVMI" and len(sub) >= 4:
                    info.navmesh_index.append(struct.unpack_from("<I", sub)[0])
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
        low = sorted(i for i in info.own_ids if first <= i < LIGHT_FIRST)
        if low:
            found.append(("warning", f"{len(low)} record(s) below 0x800 (allowed by the 1.71 header): the mod "
                                     f"needs game {GAME_FOR_171} or newer. Say so on the mod page"))
        # The CK gives the next new record this ID. 0x1000 (just after the range) is fine until a record is
        # made; past it, the CK has already handed out an ID outside the range at least once (it once went to 0x1010).
        if (info.next_id & 0xFFFFFF) > last + 1:
            found.append(("warning", f"header's next object ID is 0x{info.next_id & 0xFFFFFF:06X}, past the light "
                                     f"range: the next record the CK makes will be outside {span}"))
    elif len(info.own_ids) <= LIGHT_MAX:
        found.append(("warning", f"{len(info.own_ids)} new record(s): it could be a light plugin (ESL flag)"))
    # The header should name an ID after the newest record (the CK writes the highest + 1). xEdit skips
    # IDs already taken (TwbFile.NewFormID, 4.1.5f); whether the Creation Kit does isn't known, so: a warning.
    newest = max(info.own_ids, default=None)
    if newest is not None and (info.next_id & 0xFFFFFF) <= newest:
        found.append(("warning", f"header's next object ID is 0x{info.next_id & 0xFFFFFF:06X}, behind the newest "
                                 f"record (0x{newest:06X}): a new record the Creation Kit makes might reuse a "
                                 f"used ID. Set it to 0x{newest + 1:06X} (xEdit: File Header > HEDR)"))
    found += _navmesh_problems(info)
    return found


def _ids(formids) -> str:
    return ", ".join(f"{f:08X}" for f in formids[:5]) + (" …" if len(formids) > 5 else "")


def _navmesh_problems(info: PluginInfo) -> list:
    """Every navmesh the plugin adds needs its entry (NVMI) in the navmesh index (NAVI), or the game can
    crash entering that cell. The CK writes them when it saves a finalized navmesh."""
    found = []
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
