"""Read the header of a compiled Papyrus script (.pex).

The compiler writes the source file's path, the Windows user name and the PC's
name into every script. Released scripts should carry none of them.
Format (Skyrim SE, big-endian): https://en.uesp.net/wiki/Skyrim_Mod:Compiled_Script_File_Format
"""
import re
import struct
from dataclasses import dataclass

MAGIC = 0xFA57C0DE


@dataclass
class PexInfo:
    source: str
    user: str
    machine: str


def _wstring(data: bytes, pos: int):
    (length,) = struct.unpack_from(">H", data, pos)
    raw = data[pos + 2:pos + 2 + length]
    if len(raw) < length:
        raise ValueError("script header is cut short")
    return raw.decode("cp1252", "replace"), pos + 2 + length


def read(data: bytes) -> PexInfo:
    if len(data) < 16 or struct.unpack_from(">I", data, 0)[0] != MAGIC:
        raise ValueError("not a compiled Skyrim SE script")
    pos = 16   # magic, major, minor, game id, compile time
    source, pos = _wstring(data, pos)
    user, pos = _wstring(data, pos)
    machine, pos = _wstring(data, pos)
    return PexInfo(source, user, machine)


# What Moth Priest's compile_papyrus writes in place of the names (empty is fine too).
PLACEHOLDERS = ("", "anonymous")


def problems(info: PexInfo) -> list:
    found = []
    if re.match(r"^([A-Za-z]:[\\/]|[\\/])", info.source):
        found.append("the source name is a full path on someone's PC")
    if info.user.lower() not in PLACEHOLDERS:
        found.append("the Windows user name of the person who compiled it is inside")
    if info.machine.lower() not in PLACEHOLDERS:
        found.append("the name of the PC it was compiled on is inside")
    return found
