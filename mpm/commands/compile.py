"""mpm compile <scripts or folders> --out <folder> [--force]

Compiles Papyrus scripts (.psc) with the Creation Kit's compiler, then takes the source path,
your Windows user name and your PC's name out of each .pex (see mpm/papyrus.py).
A folder means every .psc in it. In a recipe (mod.json), a step like
    {"mpm": ["compile", "{folder}/source/scripts", "--out", "{out}/Scripts"],
     "inputs": ["source/scripts"], "outputs": ["Scripts"]}
Exit codes: 0 done, 1 the tool failed (or a file can't be written), 2 refused.
"""
from .. import papyrus

NAME = "compile"
HELP = "compile Papyrus scripts (.psc -> .pex) with the CK's compiler, names and paths taken out"


def add_arguments(p):
    p.add_argument("sources", nargs="+", help=".psc files, or folders of them")
    p.add_argument("--out", required=True, help="where the .pex files go")
    p.add_argument("--force", action="store_true", help="replace .pex files that are already there")


def run(args, cfg) -> int:
    try:
        made = papyrus.compile_scripts(cfg, args.sources, args.out, force=args.force)
    except papyrus.Refused as e:
        print(f"Refused: {e}")
        return 2
    except papyrus.Failed as e:
        print(f"The compile failed:\n{e}")
        return 1
    for path in made:
        print(f"  {path}")
    print(f"Compiled {len(made)} script(s); source paths, user and PC names taken out.")
    return 0
