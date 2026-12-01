"""Small builders for the tests: fake plugins, scripts, textures and repos.

Everything here is made from scratch in the test. No Bethesda files.
"""
import os
import struct
import tempfile


def subrecord(sig: bytes, data: bytes) -> bytes:
    return sig + struct.pack("<H", len(data)) + data


def record(sig: bytes, formid: int, data: bytes = b"", flags: int = 0) -> bytes:
    # type, data size, flags, FormID, version control, form version, unknown
    return sig + struct.pack("<IIIIHH", len(data), flags, formid, 0, 44, 0) + data


def group(label: bytes, body: bytes) -> bytes:
    # type, size, label, group type (0 = top), stamp, version control, unknown: 24 bytes
    return b"GRUP" + struct.pack("<I", 24 + len(body)) + label + struct.pack("<iHHI", 0, 0, 0, 0) + body


def plugin(masters=("Skyrim.esm",), light=False, master=False, own_ids=(0x800,), other=()) -> bytes:
    """A tiny plugin: a TES4 header, then one MISC group with our own records
    (object IDs in own_ids) and records from masters (full FormIDs in other)."""
    hedr = struct.pack("<fiI", 1.7, len(own_ids) + len(other), 0x1000)
    body = subrecord(b"HEDR", hedr)
    for m in masters:
        body += subrecord(b"MAST", m.encode("cp1252") + b"\0")
        body += subrecord(b"DATA", b"\0" * 8)
    flags = (0x200 if light else 0) | (0x1 if master else 0)
    head = record(b"TES4", 0, body, flags)
    me = len(masters) << 24
    recs = b"".join(record(b"MISC", me | oid) for oid in own_ids)
    recs += b"".join(record(b"MISC", f) for f in other)
    return head + group(b"MISC", recs)


def _wstring(text: str) -> bytes:
    raw = text.encode("cp1252")
    return struct.pack(">H", len(raw)) + raw


def pex(source="MyScript.psc", user="", machine="") -> bytes:
    """The start of a compiled Papyrus script (big-endian, as Skyrim SE writes it)."""
    return (struct.pack(">IBBHQ", 0xFA57C0DE, 3, 2, 1, 0)
            + _wstring(source) + _wstring(user) + _wstring(machine) + b"\0" * 16)


def dds(width=256, height=256, mips=9) -> bytes:
    head = struct.pack("<4sIIIIIII", b"DDS ", 124, 0x1007 | 0x20000, height, width, 0, 0, mips)
    return head + b"\0" * (128 - len(head))


WORKFLOW = """name: Release zip
jobs:
  zip:
    steps:
      - run: |
          case "$MOD" in
            main-menu) NAME="Moth-Priest-Main-Menu-Logo" ;;
            book) NAME="Moth-Priest-Test-Book" ;;
            *) echo "Unknown"; exit 1 ;;
          esac
"""


def write(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(data, bytes) else "w"
    with open(path, mode, **({} if isinstance(data, bytes) else {"encoding": "utf-8"})) as f:
        f.write(data)


def fake_repo(changelog="# Changelog\n\n## 1.2.0\n- Something.\n\n## 1.0.0\nFirst.\n") -> str:
    """A repo with the release workflow and one mod folder, 'book'."""
    root = tempfile.mkdtemp(prefix="mpm-test-")
    write(os.path.join(root, ".github", "workflows", "release-zip.yml"), WORKFLOW)
    write(os.path.join(root, "book", "CHANGELOG.md"), changelog)
    write(os.path.join(root, "book", "mod", "Test Book.esp"), plugin(light=True))
    write(os.path.join(root, "book", "mod", "textures", "book", "cover.dds"), dds())
    return root
