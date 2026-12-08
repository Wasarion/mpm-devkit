"""Facts about a texture (.dds): format, size, mipmaps, cube map or array, and how much video memory it takes;
and which of MO2's mods have a file at the same game path, the same bytes or not.

Only the header is read, never the pixels. The header itself is read by release.dds_info, which the
release check uses too. Video memory is what the texture takes on the graphics card: for each mipmap
level, 4x4 blocks of 8 bytes (BC1, BC4) or 16 bytes (BC2, BC3, BC5, BC6H, BC7), or bytes per pixel for
plain colour; times 6 for a cube map, times the array size.
"""
import os
import struct
from dataclasses import dataclass

from .release import dds_info

BLOCK_BYTES = {"BC1": 8, "BC4": 8, "BC2": 16, "BC3": 16, "BC5": 16, "BC6H": 16, "BC7": 16}
PIXEL_BYTES = {"RGBA8": 4, "BGRA8": 4, "BGRX8": 4, "R8": 1, "RGBA32F": 16, "RGBA16F": 8, "R32F": 4, "R16F": 2,
               "plain 24-bit": 4, "plain 32-bit": 4, "plain 32-bit with alpha": 4}   # 24-bit is padded to 4 on the card


class NotDds(Exception):
    """Not a DDS texture."""


@dataclass
class Facts:
    width: int
    height: int
    mips: int
    format: str
    cube: bool
    array: int
    vram: int       # bytes, 0 when the format is unknown


def _level_bytes(fmt: str, width: int, height: int) -> int:
    base = fmt.replace(" sRGB", "")
    if base in BLOCK_BYTES:
        return BLOCK_BYTES[base] * max(1, (width + 3) // 4) * max(1, (height + 3) // 4)
    return PIXEL_BYTES.get(base, 0) * width * height


def facts(data: bytes) -> Facts:
    if len(data) < 128 or data[:4] != b"DDS ":
        raise NotDds("not a DDS texture")
    width, height, mips, fmt, cube = dds_info(data)
    array = 1
    if data[84:88] == b"DX10" and len(data) >= 148:
        array = max(1, struct.unpack_from("<I", data, 140)[0])
    mips = max(1, mips)
    vram, w, h = 0, width, height
    for _ in range(mips):
        vram += _level_bytes(fmt, w, h)
        w, h = max(1, w // 2), max(1, h // 2)
    return Facts(width, height, mips, fmt, cube, array, vram * (6 if cube else 1) * array)


def size_text(n: int) -> str:
    if n < 1024:
        return f"{n} bytes"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def game_path(path: str) -> str:
    """The path the game knows the file by ("textures/..."), from the 'textures' folder on; '' if it isn't in one."""
    parts = os.path.normpath(path).split(os.sep)
    for i in range(len(parts) - 1, -1, -1):
        if parts[i].lower() == "textures":
            return "/".join(parts[i:])
    return ""


def copies(m, rel: str, data: bytes, leave_out: str = "") -> list:
    """[(mod, same bytes?)]: MO2's mods (on or off in any profile) that have a file at the game path rel."""
    found = []
    folder = m.mods_dir
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name == leave_out:
            continue
        path = os.path.join(m.mod_dir(name), *rel.replace("\\", "/").split("/"))
        if os.path.isfile(path):
            with open(path, "rb") as f:
                found.append((name, f.read() == data))
    return found
