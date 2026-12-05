"""mpm textures: pictures (PNG, TGA...) into game textures (DDS), with Microsoft's texconv.

texconv (Texconv.exe / Texconvx64.exe, from Microsoft's DirectXTex, MIT) comes with xEdit, in its
"Edit Scripts" folder, and with DynDOLOD and xLODGen. The kit uses the one next to "xedit", or the
one set as "texconv" in mpm.local.json. It is run as a separate program, never part of the kit.

Every texture gets all its mipmaps (-m 0). The format is one of FORMATS:
    BC7_UNORM   colour and normal maps (_d, _n), the best quality; the default
    BC1_UNORM   no alpha, smaller (glow maps _g, for example)
    BC3_UNORM   with alpha, for older tools
    BC5_UNORM   normal maps, two channels
    B8G8R8A8_UNORM   no compression
"""
import os
import subprocess

FORMATS = ("BC7_UNORM", "BC1_UNORM", "BC3_UNORM", "BC5_UNORM", "B8G8R8A8_UNORM")
DEFAULT_FORMAT = "BC7_UNORM"
NAMES = ("Texconvx64.exe", "Texconv.exe", "texconv.exe")


class Refused(Exception):
    """Nothing was run: something is missing, or a file would be replaced without --force."""


class Failed(Exception):
    """texconv ran and failed, or didn't make every texture."""


def find(cfg) -> str:
    """The setting, else texconv in the "Edit Scripts" folder next to xEdit. "" when not found."""
    if cfg.texconv:
        return cfg.texconv
    if cfg.xedit:
        scripts = os.path.join(os.path.dirname(cfg.xedit), "Edit Scripts")
        for name in NAMES:
            if os.path.isfile(os.path.join(scripts, name)):
                return os.path.join(scripts, name)
    return ""


def run_program(cmd: list) -> tuple:
    """Runs texconv without a console window; returns (exit code, what it printed)."""
    done = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def convert(cfg, pictures: list, out: str, fmt: str = DEFAULT_FORMAT, force: bool = False, run=None) -> list:
    """Each picture into out as a .dds with the same name. Returns the .dds files made.
    Refuses to replace a .dds that's there without force."""
    run = run or run_program
    if fmt not in FORMATS:
        raise Refused(f"{fmt} isn't one of the formats the kit makes: {', '.join(FORMATS)}.")
    exe = find(cfg)
    if not exe or not os.path.isfile(exe):
        raise Refused("texconv isn't found" + (f" ({exe})" if exe else "")
                      + ': set "texconv" in mpm.local.json, or "xedit" (texconv comes with xEdit, in Edit Scripts).')
    missing = [p for p in pictures if not os.path.isfile(p)]
    if missing:
        raise Refused("Not there: " + ", ".join(missing))
    if not pictures:
        raise Refused("No pictures given.")
    names = [os.path.splitext(os.path.basename(p))[0] + ".dds" for p in pictures]
    there = [n for n in names if os.path.exists(os.path.join(out, n))]
    if there and not force:
        raise Refused(f"{', '.join(there)} already in {out}; use --force to replace.")
    os.makedirs(out, exist_ok=True)
    cmd = [exe, "-nologo", "-f", fmt, "-m", "0", "-o", out, "-y"] + [os.path.abspath(p) for p in pictures]
    code, said = run(cmd)
    if code != 0:
        raise Failed(said.strip() or f"texconv stopped with code {code}.")
    made = [os.path.join(out, n) for n in names]
    lost = [n for n, path in zip(names, made) if not os.path.isfile(path)]
    if lost:
        raise Failed(f"texconv didn't make {', '.join(lost)}.\n{said.strip()}")
    return made
