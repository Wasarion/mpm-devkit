"""Which plugins a Skyrim SE save needs (the list the game checks when it loads the save).

The game asks "This save relies on content that is no longer present..." when one of them is
off, and stops loading (we always answer No: Yes opens the game's mod shop). `mpm ready` reads
each mod's test save with this, to say so before `mpm test` runs into it.

The .ess layout (UESP's "Skyrim Mod:Save File Format", SE version 12):
    "TESV_SAVEGAME", header size (u32), the header (version, save number, player name, level,
    location, game date, race, sex, xp, file time, screenshot width and height, compression),
    the screenshot (width * height * 4 bytes), then the rest, LZ4-compressed when compression is 2:
    uncompressed size (u32), compressed size (u32), one LZ4 block.
    The rest starts: form version (u8), plugin info size (u32), plugin count (u8) and their names,
    then (form version 78 and later) light plugin count (u16) and their names.
Strings are a u16 length and the text. Only the start is decompressed: the lists come first.
"""
import struct

from . import lz4

MAGIC = b"TESV_SAVEGAME"
LIGHT_FROM = 78         # form versions from here have the light plugins' list
ENOUGH = 64 * 1024      # bytes of the rest to decompress: 255 + 4096 names of up to ~16 characters fit easily


class Unreadable(Exception):
    """Not a Skyrim SE save, or one cut short."""


class _Reader:
    def __init__(self, data: bytes, pos: int = 0):
        self.data, self.pos = data, pos

    def take(self, fmt: str):
        try:
            values = struct.unpack_from("<" + fmt, self.data, self.pos)
        except struct.error:
            raise Unreadable("the save ends too soon") from None
        self.pos += struct.calcsize("<" + fmt)
        return values if len(values) > 1 else values[0]

    def text(self) -> str:
        n = self.take("H")
        if self.pos + n > len(self.data):
            raise Unreadable("the save ends too soon")
        self.pos += n
        return self.data[self.pos - n:self.pos].decode("cp1252", "replace")


def plugins(path: str) -> list:
    """The save's plugins, in its order: the full ones, then the light ones."""
    with open(path, "rb") as f:
        data = f.read()
    if not data.startswith(MAGIC):
        raise Unreadable("not a Skyrim save")
    r = _Reader(data, len(MAGIC))
    header_size = r.take("I")
    start = r.pos
    r.take("II")                        # version, save number
    r.text()                            # player name
    r.take("I")                         # level
    r.text(), r.text(), r.text()        # location, game date, race
    r.take("HffQ")                      # sex, xp, xp to the next level, file time
    width, height, compression = r.take("IIH")
    if r.pos != start + header_size:
        raise Unreadable("a header this kit doesn't know (not Skyrim SE?)")
    r.pos += width * height * 4         # the screenshot
    if compression == 2:
        _, size = r.take("II")
        block = data[r.pos:r.pos + size]
        out = bytearray()
        try:
            lz4._decode(block, out, limit=ENOUGH)
        except ValueError as e:
            raise Unreadable(str(e)) from None
        rest = _Reader(bytes(out))
    elif compression == 0:
        rest = _Reader(data, r.pos)
    else:
        raise Unreadable(f"compression {compression} (only none and LZ4 are read)")
    form_version = rest.take("B")
    rest.take("I")                      # the lists' size
    names = [rest.text() for _ in range(rest.take("B"))]
    if form_version >= LIGHT_FROM:
        names += [rest.text() for _ in range(rest.take("H"))]
    return names
