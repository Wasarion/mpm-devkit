"""mpm release <mod> [--check] [--version X.Y.Z] [--out folder] [--force]

Checks a mod and builds the same zips the GitHub release makes, so you can test
them in MO2 before tagging. Nothing is built if a check finds an error.
Exit codes: 0 done, 1 a check found an error, 2 refused (not a mod folder, zips already there).
"""
import os

from .. import build, mo2sync, release

NAME = "release"
HELP = "check a mod and build its release zips (like the GitHub release does)"
MARK = {"error": "ERROR  ", "warning": "WARNING", "info": "info   "}


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. duskwing-moth)")
    p.add_argument("--check", action="store_true", help="only check, build no zips")
    p.add_argument("--version", help="the version to release (default: the newest in CHANGELOG.md)")
    p.add_argument("--out", help="where the zips go (default: <repo>/out)")
    p.add_argument("--force", action="store_true", help="replace zips that are already there")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    if not os.path.isfile(os.path.join(repo, release.WORKFLOW)):
        print(f"Refused: '{args.mod}' is not a mod folder in the repo (no {release.WORKFLOW} next to it).")
        return 2
    version = args.version or release.latest_version(repo, mod)
    if not version:
        print(f"Refused: {mod}/CHANGELOG.md has no '## X.Y.Z' heading: add one, or give --version.")
        return 2
    print(f"{mod} {version}")
    findings = release.check(repo, mod, version, cfg.private_words, build.builds_dir(cfg))
    for level in ("error", "warning", "info"):
        for lvl, text in findings:
            if lvl == level:
                print(f"  {MARK[level]}  {text}")
    errors = sum(1 for lvl, _ in findings if lvl == "error")
    warnings = sum(1 for lvl, _ in findings if lvl == "warning")
    print(f"{errors} error(s), {warnings} warning(s).")
    if errors:
        print("Nothing built: fix the errors first.")
        return 1
    if args.check:
        return 0
    out = os.path.abspath(args.out) if args.out else os.path.join(repo, "out")
    try:
        made = release.build_zips(repo, mod, version, out, force=args.force)
    except FileExistsError as e:
        print(f"Refused: {e}")
        return 2
    for path in made:
        print(f"  built {path}")
    return 0
