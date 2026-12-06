"""Find a line of the game's own by its words: for 'voice: vanilla <form key>' (docs/dialogue.md).

A master's lines are its INFO records, inside the DIAL group: each topic (DIAL) is followed by a
group holding its lines. A line's responses are NAM1 subrecords. In a localized master (header flag
0x80, like Skyrim.esm and the DLCs) a NAM1 is a 4-byte string ID, and the text is in the master's
strings file: strings\\<master>_<language>.ilstrings, loose in Data\\Strings or in an archive
(Skyrim - Interface.bsa for Skyrim.esm). An .ilstrings file is: count, data size, then (ID, offset)
pairs, then the strings, each as a 4-byte length and the text with a NUL.
Format: https://en.uesp.net/wiki/Skyrim_Mod:Mod_File_Format and .../String_Table_File_Format

The voice types come from the master's VTYP records: their editor IDs name the voice folders,
which the archives keep in lower case. Only reads.
"""
from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass, field

from . import bsa
from .plugin import FLAG_DELETED, record_data, subrecords

FLAG_LOCALIZED = 0x80


@dataclass
class VanillaLine:
    form_key: str               # 0E0CBA:Skyrim.esm
    topic: str                  # its topic's editor ID
    texts: list                 # each response's text, in order
    voice_types: list = field(default_factory=list)   # filled by the caller (dialogue_voice.vanilla_voices)


def _top_groups(data: bytes):
    """(label, start, end) of each top-level group, after the header."""
    i = 24 + struct.unpack_from("<I", data, 4)[0]
    while i + 24 <= len(data):
        size = struct.unpack_from("<I", data, i + 4)[0]
        if data[i:i + 4] != b"GRUP" or size < 24:
            raise ValueError(f"broken top group at byte {i}")
        yield data[i + 8:i + 12], i + 24, i + size
        i += size


def _walk(data: bytes, start: int, end: int):
    """(offset, signature, flags, FormID) of the records in a group, inside its groups too."""
    i = start
    while i + 24 <= end:
        sig = data[i:i + 4]
        size = struct.unpack_from("<I", data, i + 4)[0]
        if sig == b"GRUP":
            yield from _walk(data, i + 24, i + size)
            i += size
        else:
            flags, formid = struct.unpack_from("<II", data, i + 8)
            yield i, sig, flags, formid
            i += 24 + size


def _header(data: bytes):
    """(localized, number of masters)."""
    if len(data) < 24 or data[:4] != b"TES4":
        raise ValueError("not a Skyrim plugin (no TES4 header)")
    size, flags = struct.unpack_from("<II", data, 4)
    masters = sum(1 for sig, _ in subrecords(data[24:24 + size]) if sig == b"MAST")
    return bool(flags & FLAG_LOCALIZED), masters


def _zstring(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("cp1252", "replace")


def read_lines(data: bytes, master: str, strings: dict | None = None) -> list:
    """The master's own lines (not its changes to its masters' lines, not deleted ones), with their text.
    strings: the master's string table, for a localized master."""
    localized, mine = _header(data)
    out, topic = [], ""
    for label, start, end in _top_groups(data):
        if label != b"DIAL":
            continue
        for offset, sig, flags, formid in _walk(data, start, end):
            if sig == b"DIAL":
                topic = next((_zstring(s) for k, s in subrecords(record_data(data, offset)) if k == b"EDID"), "")
            elif sig == b"INFO" and formid >> 24 == mine and not flags & FLAG_DELETED:
                texts = []
                for k, s in subrecords(record_data(data, offset)):
                    if k == b"NAM1":
                        if localized and len(s) == 4:
                            texts.append((strings or {}).get(struct.unpack("<I", s)[0], ""))
                        else:
                            texts.append(_zstring(s))
                out.append(VanillaLine(f"{formid & 0xFFFFFF:06X}:{master}", topic, texts))
    return out


def voice_type_names(data: bytes) -> dict:
    """{lower-case name: editor ID} of the master's voice types (VTYP)."""
    out = {}
    for label, start, end in _top_groups(data):
        if label == b"VTYP":
            for offset, sig, _, _ in _walk(data, start, end):
                for k, s in subrecords(record_data(data, offset)):
                    if k == b"EDID":
                        name = _zstring(s)
                        out[name.lower()] = name
    return out


def read_strings(data: bytes) -> dict:
    """{string ID: text} of an .ilstrings (or .dlstrings) file."""
    count, size = struct.unpack_from("<II", data, 0)
    base = 8 + count * 8
    out = {}
    for n in range(count):
        sid, offset = struct.unpack_from("<II", data, 8 + n * 8)
        length = struct.unpack_from("<I", data, base + offset)[0]
        out[sid] = _zstring(data[base + offset + 4:base + offset + 4 + length])
    return out


def strings_for(data_dir: str, master: str, language: str = "english"):
    """The master's lines' string table: loose in Data\\Strings, else from the game's archives. None if
    there's none (a master that isn't localized needs none)."""
    name = f"{os.path.splitext(master)[0]}_{language}.ilstrings".lower()
    loose = os.path.join(data_dir, "Strings")
    if os.path.isdir(loose):
        for n in os.listdir(loose):
            if n.lower() == name:
                with open(os.path.join(loose, n), "rb") as f:
                    return read_strings(f.read())
    for n in sorted(os.listdir(data_dir)) if os.path.isdir(data_dir) else []:
        if n.lower().endswith(".bsa"):
            path = os.path.join(data_dir, n)
            for entry in bsa.read_index(path):
                if entry.path == "strings\\" + name:
                    return read_strings(bsa.read_file(path, entry))
    return None


def search(lines: list, words: str) -> list:
    """The lines whose text has every word (any order, any case, punctuation ignored)."""
    wanted = re.findall(r"[\w']+", words.lower())
    out = []
    for line in lines:
        said = set(re.findall(r"[\w']+", " ".join(line.texts).lower()))
        if wanted and all(w in said for w in wanted):
            out.append(line)
    return out
