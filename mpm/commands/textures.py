"""mpm textures <pictures> --out <folder> [--format BC7_UNORM] [--force]

Turns pictures (PNG, TGA...) into game textures (.dds, all mipmaps) with texconv, which comes
with xEdit (see mpm/texconv.py). In a recipe (mod.json), a step like
    {"mpm": ["textures", "{work}/tablet_d.png", "--out", "{out}/textures/x", "--format", "BC7_UNORM"],
     "outputs": ["textures/x/tablet_d.dds"]}
Exit codes: 0 done, 1 the tool failed (or a file can't be written), 2 refused.
"""
from .. import texconv

NAME = "textures"
HELP = "turn pictures (PNG...) into game textures (.dds) with texconv"


def add_arguments(p):
    p.add_argument("pictures", nargs="+", help="the pictures; each makes a .dds with the same name")
    p.add_argument("--out", required=True, help="where the .dds files go")
    p.add_argument("--format", default=texconv.DEFAULT_FORMAT, choices=texconv.FORMATS,
                   help=f"the DDS format (default {texconv.DEFAULT_FORMAT}; BC1_UNORM for pictures without alpha)")
    p.add_argument("--force", action="store_true", help="replace .dds files that are already there")


def run(args, cfg) -> int:
    try:
        made = texconv.convert(cfg, args.pictures, args.out, args.format, force=args.force)
    except texconv.Refused as e:
        print(f"Refused: {e}")
        return 2
    except texconv.Failed as e:
        print(f"texconv failed:\n{e}")
        return 1
    for path in made:
        print(f"  {path}")
    print(f"Made {len(made)} texture(s) as {args.format}.")
    return 0
