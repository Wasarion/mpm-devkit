"""mpm compile: Papyrus scripts (.psc) into compiled scripts (.pex), with the Creation Kit's own compiler.

The compiler (PapyrusCompiler.exe) comes with the Creation Kit, in the game folder's
"Papyrus Compiler" folder. It needs the game's own script sources (Data\\Source\\Scripts, from the
CK's Scripts.zip) to know Quest, Actor, Debug and the rest, and the flags file that's there too.
Scripts that use SKSE or other mods' scripts need those sources as well: list their folders in
"papyrus_imports" in mpm.local.json.

The compiler writes the full path of the source file, the Windows user name and the PC's name into
every .pex. Right after compiling, the kit cleans them: the path becomes the bare file name, the
names become "anonymous" (the same as Moth Priest's compile_papyrus does). Nothing else in the
script changes.

The compiler is run as a separate program (it is Bethesda's, never part of the kit).
"""
import os
import struct
import subprocess

from . import pex

FLAGS = "TESV_Papyrus_Flags.flg"
ANONYMOUS = "anonymous"


class Refused(Exception):
    """Nothing was run: something is missing, or a file would be replaced without --force."""


class Failed(Exception):
    """The compiler ran and failed; the message has what it said."""


def _wstring(text: str) -> bytes:
    raw = text.encode("cp1252", "replace")
    return struct.pack(">H", len(raw)) + raw


def clean(data: bytes) -> bytes:
    """The same compiled script with the source's bare file name and no user or PC name in it."""
    info = pex.read(data)                       # raises ValueError if it isn't a script
    pos = 16
    for _ in range(3):                          # skip the three names to find where the rest starts
        (length,) = struct.unpack_from(">H", data, pos)
        pos += 2 + length
    source = info.source.replace("/", "\\").rsplit("\\", 1)[-1]
    return data[:16] + _wstring(source) + _wstring(ANONYMOUS) + _wstring(ANONYMOUS) + data[pos:]


def compiler(cfg) -> str:
    """Where PapyrusCompiler.exe is: the setting, else the game folder's "Papyrus Compiler"."""
    if cfg.papyrus_compiler:
        return cfg.papyrus_compiler
    if cfg.game_dir:
        return os.path.join(cfg.game_dir, "Papyrus Compiler", "PapyrusCompiler.exe")
    return ""


def game_sources(cfg) -> str:
    return os.path.join(cfg.game_dir, "Data", "Source", "Scripts") if cfg.game_dir else ""


def run_program(cmd: list) -> tuple:
    """Runs the compiler without a console window; returns (exit code, what it printed)."""
    done = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _scripts(sources: list) -> list:
    """(the .psc files, their folders) for the files and folders given."""
    files = []
    for src in sources:
        if os.path.isdir(src):
            files += [os.path.join(src, n) for n in sorted(os.listdir(src)) if n.lower().endswith(".psc")]
        elif os.path.isfile(src) and src.lower().endswith(".psc"):
            files.append(src)
    return files


def compile_scripts(cfg, sources: list, out: str, force: bool = False, run=None) -> list:
    """Compiles the .psc files (and the .psc files in the folders) given into out, then cleans each
    .pex. Returns the .pex files made. Refuses to replace a .pex that's there without force."""
    run = run or run_program
    exe = compiler(cfg)
    if not exe or not os.path.isfile(exe):
        raise Refused("The Papyrus compiler isn't found"
                      + (f" ({exe})" if exe else "")
                      + ': install the Creation Kit, or set "papyrus_compiler" in mpm.local.json.')
    imports_game = game_sources(cfg)
    flags = os.path.join(imports_game, FLAGS) if imports_game else ""
    if not flags or not os.path.isfile(flags):
        raise Refused(f"The game's script sources aren't there ({flags or 'no game folder'}): "
                      "unpack the Creation Kit's Scripts.zip in Data, so Data\\Source\\Scripts has them.")
    files = _scripts(sources)
    if not files:
        raise Refused("No .psc scripts in " + ", ".join(sources))
    names = [os.path.splitext(os.path.basename(f))[0] + ".pex" for f in files]
    there = [n for n in names if os.path.exists(os.path.join(out, n))]
    if there and not force:
        raise Refused(f"{', '.join(there)} already in {out}; use --force to replace.")
    os.makedirs(out, exist_ok=True)

    folders = []
    for f in files:
        folder = os.path.dirname(os.path.abspath(f))
        if folder not in folders:
            folders.append(folder)
    imports = folders + [p for p in cfg.papyrus_imports if p] + [imports_game]
    common = [f"-f={FLAGS}", "-i=" + ";".join(imports), f"-o={out}"]
    for src in sources:                       # one run per folder (-all) or file, as the compiler takes them
        if os.path.isdir(src):
            if not _scripts([src]):
                continue
            cmd = [exe, os.path.abspath(src), "-all"] + common
        else:
            cmd = [exe, os.path.abspath(src)] + common
        code, said = run(cmd)
        if code != 0:
            raise Failed(said.strip() or f"The compiler stopped with code {code}.")

    made = []
    for n in names:
        path = os.path.join(out, n)
        if not os.path.isfile(path):
            raise Failed(f"The compiler said it was done, but {n} isn't in {out}.")
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:
            f.write(clean(data))
        made.append(path)
    return made
