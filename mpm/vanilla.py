"""Find and pull vanilla files out of the game's own archives (Bethesda's BSAs only).

Used for our "vanilla first" rule: look at the vanilla mesh, texture or effect we
reuse. What comes out is Bethesda's: for reference on your PC only, never released.
"""
import fnmatch
import os
from dataclasses import dataclass

from . import bsa

DLC_ORDER = ["update.bsa", "dawnguard.bsa", "hearthfires.bsa", "dragonborn.bsa"]


@dataclass
class Match:
    archive: str      # full path of the BSA
    path: str         # path inside the game's Data folder, lower case, backslashes
    entry: object     # bsa.BsaEntry


def archives(data_dir: str) -> list:
    """Bethesda's archives in the order the game loads them; a later one wins for the same file."""
    names = sorted(os.listdir(data_dir)) if os.path.isdir(data_dir) else []
    by_lower = {n.lower(): n for n in names if n.lower().endswith(".bsa")}
    base = sorted(n for low, n in by_lower.items() if low.startswith("skyrim - "))
    dlc = [by_lower[low] for low in DLC_ORDER if low in by_lower]
    cc = sorted(n for low, n in by_lower.items() if low.startswith("cc"))
    return [os.path.join(data_dir, n) for n in base + dlc + cc]


def _normal(pattern: str) -> str:
    return pattern.replace("/", "\\").lower()


def find(data_dir: str, patterns: list) -> list:
    wanted = [_normal(p) for p in patterns]
    winners = {}
    for archive in archives(data_dir):
        try:
            index = bsa.read_index(archive)
        except ValueError as e:
            raise ValueError(f"{archive} can't be read ({e}): check the game's files in Steam") from None
        for entry in index:
            if any(fnmatch.fnmatchcase(entry.path, p) for p in wanted):
                winners[entry.path] = Match(archive, entry.path, entry)
    return [winners[p] for p in sorted(winners)]


def extract(matches: list, out_dir: str, force: bool = False) -> list:
    targets = [(m, os.path.join(out_dir, *m.path.split("\\"))) for m in matches]
    taken = [t for _, t in targets if os.path.exists(t)]
    if taken and not force:
        raise FileExistsError(f"{len(taken)} file(s) already there (use --force to replace), e.g. {taken[0]}")
    made = []
    for m, target in targets:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(bsa.read_file(m.archive, m.entry))
        made.append(target)
    return made
