"""Small builders for the tests: fake plugins, scripts, textures, archives and repos, and run_mpm to
run a command as a person would and see what it printed.

Everything here is made from scratch in the test. No Bethesda files.

Importing this module also gives the test run one scratch folder in the temp folder
(mpm-tests-...): every temp folder the tests (and the kit under test, and the programs they
start) make goes inside it, and it is removed when the run ends. Every test file that makes
temp folders imports this module. If a run is killed, only that one folder is left behind.
"""
import atexit
import contextlib
import io
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib
from unittest import mock

_REAL_RUN = subprocess.run


def _remove_read_only(func, path, _error):
    """Windows won't delete a read-only file (git makes its object files read-only): make it
    writable and try once more. Anything still in use is left; the rest goes."""
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def _remove_run_folder(run):
    shutil.rmtree(run, onexc=_remove_read_only)


def _one_scratch_folder_per_run():
    run = tempfile.mkdtemp(prefix="mpm-tests-")
    tempfile.tempdir = run                      # tempfile.mkdtemp() and gettempdir() use it from now on
    for name in ("TMP", "TEMP", "TMPDIR"):      # and the programs the tests start
        os.environ[name] = run
    os.environ["MPM_LOCK_DIR"] = os.path.join(run, "lock")     # never the PC's real lock (mpm/lock.py)
    atexit.register(_remove_run_folder, run)


if not os.path.basename(tempfile.gettempdir()).startswith("mpm-tests-"):    # once per run
    _one_scratch_folder_per_run()


def _run_fakes_with_python(cmd, *args, **kwargs):
    """subprocess.run, but a fake tool (a Python script that starts with '#!') is run as 'python <fake>'."""
    if isinstance(cmd, (list, tuple)) and cmd and os.path.isfile(cmd[0]):
        with open(cmd[0], "rb") as f:
            if f.read(2) == b"#!":
                cmd = [sys.executable, *cmd]
    return _REAL_RUN(cmd, *args, **kwargs)


def fake_tools_run_on_windows():
    """Call from setUpModule. The fake tools (ffmpeg.exe, Spriggit.CLI.exe...) are Python scripts with a
    '#!' line, which Linux runs but Windows can't. On Windows, start them with Python for the rest of
    that test file. The kit's own code is unchanged; on Linux nothing changes."""
    if os.name == "nt":
        patcher = mock.patch("subprocess.run", _run_fakes_with_python)
        patcher.start()
        unittest.addModuleCleanup(patcher.stop)


def serve(server) -> None:
    """Starts a server for a test (a pretend DevBench or MO2 plugin, or the studio's own) in a thread
    of its own.
    Left to itself, serve_forever() looks only twice a second whether it was asked to stop, so each
    server.shutdown() at the end of a test waited up to half a second: with some 150 pretend servers
    in a test run, over a minute in all. Here it looks every 0.01 s. What the server answers, and
    when, doesn't change."""
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()


def short_waits_for_a_pretend_game() -> None:
    """Call from setUpModule, in a test file that runs `mpm test` or `mpm test-save` against a pretend
    game. For the rest of that test file, these waits of the kit for the real game are short:
    - gate.GAP, the safety gate's pause between its two looks at the game's frame counter, before
      every call that acts on the game (0.3 s in the kit);
    - ingame.SAVE_LOAD_SECONDS, how long a test save may take to load (120 s in the kit): a quarter
      of it, at most 2 s, is also the pause before each look at whether the save has loaded;
    - ingame.LEFT_OPEN_WAIT, how long a menu a test left open gets to close, each of the three
      times it is asked (2 s in the kit): a pretend menu closes at once, or never;
    - ingame.LOOK_AGAIN, how long a call that only reads is asked again while the game is busy (15 s in the
      kit): only a pretend game that stays busy waits it out;
    - ingame.FAILED_PICTURE_WAIT, how long the picture of a failed test gets (5 s in the kit): a pretend
      game takes one at once, or never;
    - the waits of `mpm game start` and `stop` (mpm/game.py): the pauses between two looks at the
      starting or quitting game (2 s and 0.5 s in the kit), and how long the game's process gets to
      show up and to end (60 s each). A pretend game is there, or gone, at once; only the tests of
      a game that never shows up or never goes wait these out. The main menu still gets 5 s to show
      (180 s in the kit) and one look at DevBench 2 s (10 s), so a slow test machine fails no test.
    A pretend game answers at once, so every test checks what it checked before, only sooner. The
    kit's own values don't change, and a test that sets one of these itself (mock.patch) still
    gets its own value."""
    from mpm import game, gate, ingame
    for patcher in (mock.patch.object(gate, "GAP", 0.01), mock.patch.object(ingame, "SAVE_LOAD_SECONDS", 0.4),
                    mock.patch.object(ingame, "LEFT_OPEN_WAIT", 0.1), mock.patch.object(ingame, "LOOK_AGAIN", 0.5),
                    mock.patch.object(ingame, "FAILED_PICTURE_WAIT", 0.05),
                    mock.patch.multiple(game, START_POLL=0.01, STOP_POLL=0.01, PROCESS_SECONDS=0.2,
                                        STOP_SECONDS=0.2, START_SECONDS=5.0, LOOK_SECONDS=2.0)):
        patcher.start()
        unittest.addModuleCleanup(patcher.stop)


def subrecord(sig: bytes, data: bytes) -> bytes:
    return sig + struct.pack("<H", len(data)) + data


def record(sig: bytes, formid: int, data: bytes = b"", flags: int = 0) -> bytes:
    # type, data size, flags, FormID, version control, form version, unknown
    return sig + struct.pack("<IIIIHH", len(data), flags, formid, 0, 44, 0) + data


def group(label: bytes, body: bytes, kind: int = 0) -> bytes:
    # type, size, label, group type (0 = top, 6 = cell children, 8/9 = persistent/temporary children),
    # stamp, version control, unknown: 24 bytes
    return b"GRUP" + struct.pack("<I", 24 + len(body)) + label + struct.pack("<iHHI", kind, 0, 0, 0) + body


TAMRIEL = 0x0000003C   # Skyrim.esm's main worldspace


def nvnm(cell=0, doors=(), worldspace=0) -> bytes:
    """A navmesh's geometry (NVNM) with no vertices or triangles, only door triangles: one per door
    reference (full FormIDs). worldspace=0 is an interior: then the parent is the cell.
    Layout from xEdit 4.1.5's wbDefinitionsTES5.pas."""
    body = struct.pack("<IIII", 12, 0, worldspace, cell)   # version, CRC, worldspace, cell (or grid)
    body += struct.pack("<III", 0, 0, 0)                     # vertices, triangles, edge links: none
    body += struct.pack("<I", len(doors))
    body += b"".join(struct.pack("<hII", 0, 0, d) for d in doors)   # triangle, door type, door reference
    body += struct.pack("<I", 0)                             # cover triangles: none
    body += struct.pack("<I8f", 0, 0, 0, 0, 0, 0, 0, 0, 0)   # grid divisor, distances, bounds; no grid
    return subrecord(b"NVNM", body)


def interior_cell(cell, refs=(), navmeshes=None, compressed=False) -> bytes:
    """An interior cell (CELL, DATA flag 0x1) and its children group (type 6) with a temporary children
    group (type 9): the references (REFR, full FormIDs) in refs, and navmeshes {FormID: door references}
    whose NVNM names this cell as parent, as the Creation Kit stores them."""
    navm = b""
    for formid, doors in (navmeshes or {}).items():
        body, flags = nvnm(cell, doors), 0
        if compressed:
            body, flags = struct.pack("<I", len(body)) + zlib.compress(body), 0x40000
        navm += record(b"NAVM", formid, body, flags)
    temp = b"".join(record(b"REFR", r) for r in refs) + navm
    label = struct.pack("<I", cell)
    return (record(b"CELL", cell, subrecord(b"DATA", b"\x01\x00"))
            + group(label, group(label, temp, kind=9), kind=6))


def plugin(masters=("Skyrim.esm",), light=False, master=False, own_ids=(0x800,), other=(),
           next_id=0x1000, extra=b"", version=1.7) -> bytes:
    """A tiny plugin: a TES4 header, then one MISC group with our own records
    (object IDs in own_ids) and records from masters (full FormIDs in other).
    next_id is the header's next object ID; extra is more groups (e.g. navmesh_groups());
    version is the header's version (1.71: a light plugin may use 0x000-0xFFF)."""
    hedr = struct.pack("<fiI", version, len(own_ids) + len(other), next_id)
    body = subrecord(b"HEDR", hedr)
    for m in masters:
        body += subrecord(b"MAST", m.encode("cp1252") + b"\0")
        body += subrecord(b"DATA", b"\0" * 8)
    flags = (0x200 if light else 0) | (0x1 if master else 0)
    head = record(b"TES4", 0, body, flags)
    me = len(masters) << 24
    recs = b"".join(record(b"MISC", me | oid) for oid in own_ids)
    recs += b"".join(record(b"MISC", f) for f in other)
    return head + group(b"MISC", recs) + extra


def nvmi(formid, cell=None, doors=()) -> bytes:
    """One navmesh index entry (NVMI), laid out as xEdit 4.1.5's wbDefinitionsTES5.pas: the navmesh, 4 bytes,
    X Y Z, a flag, merged-to and preferred-merges lists (empty), linked doors, 'is island' (no), and the
    pathing cell. cell=None: an exterior navmesh in Tamriel; else an interior one in that cell."""
    body = struct.pack("<I4s3fI", formid, b"\0" * 4, 0, 0, 0, 0)
    body += struct.pack("<II", 0, 0)
    body += struct.pack("<I", len(doors)) + b"".join(struct.pack("<4sI", b"\0" * 4, d) for d in doors)
    body += b"\0"                                              # not an island
    if cell is None:
        body += struct.pack("<IIhh", 0, TAMRIEL, 0, 0)          # CRC, worldspace, grid Y, grid X
    else:
        body += struct.pack("<III", 0, 0, cell)                 # CRC, no worldspace, cell
    return subrecord(b"NVMI", body)


def navmesh_groups(navmeshes=(), index=None, deleted=(), compressed=False, gen_cell=(), index_doors=None) -> bytes:
    """Navmeshes (full FormIDs) and the navmesh index (NAVI) listing the FormIDs in index.
    index=None leaves the NAVI out. Laid out as Skyrim SE's NAVI: NVER, then one NVMI per
    navmesh whose first 4 bytes are the navmesh's FormID (xEdit 4.1.5, wbDefinitionsTES5.pas).
    index_doors: {navmesh FormID: (cell, door references)} for interior entries with linked doors."""
    navm = b"".join(record(b"NAVM", f) for f in navmeshes)
    navm += b"".join(record(b"NAVM", f, flags=0x20) for f in deleted)   # 0x20: deleted
    navm += b"".join(record(b"NAVM", f, flags=0x80000000) for f in gen_cell)   # never indexed
    out = group(b"NAVM", navm) if navm else b""   # (really they sit in the cells; the reader doesn't care)
    if index is not None:
        body = subrecord(b"NVER", struct.pack("<I", 12))
        for f in index:
            cell, doors = (index_doors or {}).get(f, (None, ()))
            body += nvmi(f, cell, doors)
        flags = 0
        if compressed:
            body, flags = struct.pack("<I", len(body)) + zlib.compress(body), 0x40000
        out += group(b"NAVI", record(b"NAVI", 0x00012FB4, body, flags))   # Skyrim.esm's one NAVI record
    return out


def _wstring(text: str) -> bytes:
    raw = text.encode("cp1252")
    return struct.pack(">H", len(raw)) + raw


def pex(source="MyScript.psc", user="", machine="") -> bytes:
    """The start of a compiled Papyrus script (big-endian, as Skyrim SE writes it)."""
    return (struct.pack(">IBBHQ", 0xFA57C0DE, 3, 2, 1, 0)
            + _wstring(source) + _wstring(user) + _wstring(machine) + b"\0" * 16)


DXGI = {"BC1": 71, "BC1_SRGB": 72, "BC3": 77, "BC4": 80, "BC5": 83, "BC6H": 95, "BC7": 98, "BC7_SRGB": 99,
        "RGBA16F": 10}


def dds(width=256, height=256, mips=9, fmt="DXT5", cube=False) -> bytes:
    """A DDS header (no pixels). fmt: a FourCC (DXT1, DXT5, ATI2...), a DX10 format (BC7, BC7_SRGB...),
    or "raw24" / "raw32A" for uncompressed."""
    head = struct.pack("<4sIIIIIII", b"DDS ", 124, 0x1007 | 0x20000, height, width, 0, 0, mips)
    head += b"\0" * (76 - len(head))
    if fmt.startswith("raw"):
        alpha = fmt.endswith("A")
        pf = struct.pack("<II4sI", 32, 0x40 | (0x1 if alpha else 0), b"\0\0\0\0", 32 if alpha else 24)
    else:
        four = b"DX10" if fmt in DXGI else fmt.encode("ascii")
        pf = struct.pack("<II4sI", 32, 0x4, four, 0)
    pf += b"\0" * (32 - len(pf))
    caps = struct.pack("<IIII", 0x1000, 0xFE00 if cube else 0, 0, 0) + b"\0" * 4
    data = head + pf + caps
    if fmt in DXGI:
        data += struct.pack("<IIIII", DXGI[fmt], 3, 0x4 if cube else 0, 1, 0)
    return data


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


def run_mpm(argv, cfg, *patches) -> tuple:
    """Runs `mpm <argv>` as `py mpm.py` would, with cfg as its settings (mpm.local.json isn't read), and
    returns (exit code, what it printed). patches: more mock.patch(...) to have in place while it runs."""
    from mpm import cli, config
    printed = io.StringIO()
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(config, "load", return_value=cfg))
        for patch in patches:
            stack.enter_context(patch)
        stack.enter_context(contextlib.redirect_stdout(printed))
        code = cli.main(list(argv))
    return code, printed.getvalue()


def git(root: str, *args) -> None:
    """git in the repo at root, as a test user (never the PC's own name), with no signing and no line-ending changes,
    and without git's tidying in the background (it would change .git while a test copies it)."""
    subprocess.run(["git", "-C", root, "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false",
                    "-c", "maintenance.auto=false", "-c", "gc.auto=0", *args], check=True, capture_output=True)


def _lz4_more(out: bytearray, n: int) -> None:
    """A length of 15 or more: the 15 is in the token, the rest follows as bytes of 255 and one smaller byte."""
    n -= 15
    while n >= 255:
        out.append(255)
        n -= 255
    out.append(n)


def _lz4_sequence(out: bytearray, literals: bytes, offset: int = 0, length: int = 0) -> None:
    """One sequence: token, literal length, literals, then (unless it's the last) offset and match length."""
    match = length - 4 if offset else 0
    out.append(min(len(literals), 15) << 4 | min(match, 15))
    if len(literals) >= 15:
        _lz4_more(out, len(literals))
    out += literals
    if offset:
        out += struct.pack("<H", offset)
        if match >= 15:
            _lz4_more(out, match)


def lz4_block(data: bytes) -> bytes:
    """LZ4-compress one block. A small, slow compressor, written for the tests from the format description
    (github.com/lz4/lz4, doc/lz4_Block_format.md): it looks for the last place the next 4 bytes were seen
    and makes the match as long as it goes. As the format asks, the last 5 bytes are always literals and
    the last match starts at least 12 bytes before the end."""
    out, seen = bytearray(), {}
    pos = anchor = 0
    while pos + 12 <= len(data):
        key = data[pos:pos + 4]
        before = seen.get(key)
        seen[key] = pos
        if before is None or pos - before > 0xFFFF:
            pos += 1
            continue
        length = 4
        while pos + length < len(data) - 5 and data[before + length] == data[pos + length]:
            length += 1
        _lz4_sequence(out, data[anchor:pos], pos - before, length)
        pos = anchor = pos + length
    _lz4_sequence(out, data[anchor:])
    return bytes(out)


def lz4_frame(data: bytes, block_size: int = 0x10000, stored=False) -> bytes:
    """An LZ4 frame (doc/lz4_Frame_format.md) of blocks of block_size bytes, each compressed on its own
    (or kept as it is, with stored=True). No checksums; the header checksum byte is left 0 (the kit skips it)."""
    frame = bytearray(struct.pack("<I", 0x184D2204) + bytes([0x60, 0x40, 0]))   # version 1, independent blocks; 64 KB
    for at in range(0, len(data), block_size):
        piece = data[at:at + block_size]
        body = piece if stored else lz4_block(piece)
        frame += struct.pack("<I", len(body) | (0x80000000 if stored else 0)) + body
    return bytes(frame + struct.pack("<I", 0))


def bsa(files: dict, compress=()) -> bytes:
    """A small SSE (v105) archive. files: {"folder\\\\name.ext": bytes}. Paths in compress
    are stored LZ4-compressed (lz4_frame)."""
    folders = {}
    for path, data in files.items():
        folder, name = path.replace("/", "\\").rsplit("\\", 1)
        folders.setdefault(folder.lower(), []).append((name.lower(), data, path in compress))
    order = sorted(folders)
    nfold, nfile = len(order), len(files)
    ldir = sum(len(f) + 1 for f in order)
    names = b"".join(n.encode("cp1252") + b"\0" for f in order for n, _, _ in folders[f])
    head_len, rec_len = 36, 24
    index_len = nfold * rec_len + ldir + nfold + nfile * 16 + len(names)
    data_at = head_len + index_len
    blobs, file_recs = b"", []
    for f in order:
        recs = []
        for name, data, packed in folders[f]:
            if packed:
                stored = struct.pack("<I", len(data)) + lz4_frame(data)
                size = len(stored) | 0x40000000   # opposite of the archive default (uncompressed)
            else:
                stored, size = data, len(data)
            recs.append(struct.pack("<QII", 0, size, data_at + len(blobs)))
            blobs += stored
        file_recs.append(recs)
    folder_recs = b"".join(struct.pack("<QIIQ", 0, len(folders[f]), 0, 0) for f in order)
    blocks = b""
    for f, recs in zip(order, file_recs):
        blocks += bytes([len(f) + 1]) + f.encode("cp1252") + b"\0" + b"".join(recs)
    head = b"BSA\0" + struct.pack("<8I", 105, 36, 0x1 | 0x2, nfold, nfile, ldir, len(names), 0)
    out = head + folder_recs + blocks + names
    assert len(out) == data_at, (len(out), data_at)
    return out + blobs
