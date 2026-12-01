"""Read what a release check needs from a Skyrim SE plugin (.esp/.esm/.esl).

Only reads: the header flags, the masters, and the FormIDs of the records.
Format: https://en.uesp.net/wiki/Skyrim_Mod:Mod_File_Format
"""
import struct
from dataclasses import dataclass, field

FLAG_MASTER = 0x1
FLAG_LIGHT = 0x200
LIGHT_FIRST, LIGHT_LAST = 0x800, 0xFFF     # the object IDs a light plugin may use
LIGHT_MAX = LIGHT_LAST - LIGHT_FIRST + 1     # 2048 new records


@dataclass
class PluginInfo:
    master: bool
    light: bool
    masters: list
    own_ids: list = field(default_factory=list)   # object IDs (low 24 bits) of the plugin's own new records
    overrides: int = 0                             # records that change a master's record


def _records(data: bytes, start: int, end: int):
    """Yield (offset, FormID) for every record, inside groups too."""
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
            yield i, struct.unpack_from("<I", data, i + 12)[0]
            i += 24 + size


def read(data: bytes) -> PluginInfo:
    if len(data) < 24 or data[:4] != b"TES4":
        raise ValueError("not a Skyrim plugin (no TES4 header)")
    size, flags = struct.unpack_from("<II", data, 4)
    masters = []
    pos, end = 24, 24 + size
    while pos + 6 <= end:
        sig = data[pos:pos + 4]
        length = struct.unpack_from("<H", data, pos + 4)[0]
        if sig == b"MAST":
            masters.append(data[pos + 6:pos + 6 + length].split(b"\0", 1)[0].decode("cp1252"))
        pos += 6 + length
    info = PluginInfo(master=bool(flags & FLAG_MASTER), light=bool(flags & FLAG_LIGHT), masters=masters)
    mine = len(masters)
    for _offset, formid in _records(data, end, len(data)):
        if formid >> 24 >= mine:
            info.own_ids.append(formid & 0xFFFFFF)
        else:
            info.overrides += 1
    return info


def problems(info: PluginInfo) -> list:
    """(level, text) pairs: 'error' blocks a release, 'warning' is worth a look."""
    found = []
    if info.light:
        outside = sorted(i for i in info.own_ids if not LIGHT_FIRST <= i <= LIGHT_LAST)
        if outside:
            shown = ", ".join(f"0x{i:06X}" for i in outside[:5]) + (" …" if len(outside) > 5 else "")
            found.append(("error", f"light plugin with {len(outside)} record(s) outside 0x800-0xFFF: {shown}"))
    elif len(info.own_ids) <= LIGHT_MAX:
        found.append(("warning", f"{len(info.own_ids)} new record(s): it could be a light plugin (ESL flag)"))
    return found
