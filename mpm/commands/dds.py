"""mpm dds <textures or folders>

The facts about textures (.dds), read from their headers: size, format, mipmaps, cube map or array,
and the video memory each takes (see mpm/dds.py). For a texture inside a "textures" folder it also
lists MO2's mods that have a file at the same game path, and whether it is byte for byte the same
(another mod's copy that differs wins or loses by MO2's mod order). A folder means every .dds in it.
It looks and changes nothing.
Exit codes: 0 done, 1 no texture found (or one can't be read).
"""
import os

from .. import dds, mo2sync

NAME = "dds"
HELP = "the facts about textures (.dds): size, format, mipmaps, video memory, copies in MO2's mods"


def add_arguments(p):
    p.add_argument("paths", nargs="+", help=".dds files, or folders of them")


def _textures(paths: list) -> list:
    found = []
    for path in paths:
        if os.path.isdir(path):
            for root, _, files in os.walk(path):
                found += [os.path.join(root, f) for f in sorted(files) if f.lower().endswith(".dds")]
        elif os.path.isfile(path):
            found.append(path)
    return found


def _mod_of(m, path: str) -> str:
    """The MO2 mod the file is in, or ''."""
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(m.mods_dir))
    return "" if rel.startswith("..") or os.path.isabs(rel) else rel.split(os.sep)[0]


def run(args, cfg) -> int:
    textures = _textures(args.paths)
    if not textures:
        print("No .dds texture found there.")
        return 1
    try:
        m = mo2sync.instance_mo2(cfg)
    except Exception:
        m = None
    total, bad = 0, 0
    for path in textures:
        try:
            with open(path, "rb") as f:
                data = f.read()
            t = dds.facts(data)
        except (OSError, dds.NotDds) as e:
            print(f"{path}: {e}")
            bad += 1
            continue
        total += t.vram
        shape = " cube map" if t.cube else (f" array of {t.array}" if t.array > 1 else "")
        memory = dds.size_text(t.vram) if t.vram else "unknown"
        print(f"{path}\n  {t.width}x{t.height} {t.format}{shape}, {t.mips} mipmaps, video memory {memory}")
        rel = dds.game_path(path)
        if m and rel:
            for mod, same in dds.copies(m, rel, data, leave_out=_mod_of(m, path)):
                print(f"  also in {mod}: {'the same bytes' if same else 'different'}")
    print(f"{len(textures) - bad} texture(s), video memory {dds.size_text(total)} in all.")
    return 1 if bad else 0
