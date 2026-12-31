"""Papyrus Analyzer: a second pair of eyes on our scripts, and their tests without the game.

papyrus_analyzer.exe (SARDONYX-sard/papyrus_analyzer on GitHub, MIT or Apache-2.0) is a separate program; the kit only
runs it. Set "papyrus_analyzer" in mpm.local.json. The kit uses two of the things it can do:
- lint: a local variable nobody reads, a state that doesn't exist, code after a Return, an event with a typing error...
  `mpm lint` shows these among its own findings;
- test: it runs functions of a script in a small copy of the game's script engine, where the game's own functions
  (natives) do nothing, or what the test says. `mpm script-test` uses that.

It looks only at scripts in the project folder it is started in, and says "0 errors" about any others (seen with 0.6.0).
So each run gets a scratch folder with copies of our scripts, and the number of scripts it looked at is checked.
"""
import json
import os
import re
import shutil
import tempfile

from . import papyrus, programs

LINE = re.compile(r"^(.+?)\((\d+),(\d+)\): (warning|error)(?:\[([\w-]+)\])?: (.*)$")
LOOKED = re.compile(r"^\d+ errors?, \d+ warnings? in (\d+) scripts?", re.M)
RAN = re.compile(r"^test result: .*?(\d+) passed; (\d+) failed", re.M)
WHERE = "github.com/SARDONYX-sard/papyrus_analyzer/releases"

run_program = programs.run_without_window       # the tests replace it with a fake


class Refused(Exception):
    """Nothing was run: something is missing."""


class Failed(Exception):
    """The program ran, and its answer can't be used."""


def program(cfg) -> str:
    """Its path, or Refused with what to do."""
    exe = cfg.papyrus_analyzer
    if not exe or not os.path.isfile(exe):
        raise Refused("Papyrus Analyzer isn't " + (f"there ({exe})" if exe else "set") + f": download it from {WHERE}, unzip it, and "
                      'set "papyrus_analyzer" in mpm.local.json to papyrus_analyzer.exe.')
    return exe


def _copy(folders: list, to: str) -> dict:
    """Copies of the .psc files of these folders in one folder. {file name in lower case: where it came from}.
    A script in two folders: the first one counts."""
    os.makedirs(to)
    found = {}
    for folder in folders:
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if name.lower().endswith(".psc") and name.lower() not in found:
                shutil.copyfile(os.path.join(folder, name), os.path.join(to, name))
                found[name.lower()] = os.path.join(folder, name)
    return found


def _project(cfg, work: str, scripts: list, tests: str = "") -> tuple:
    """A project in the work folder. ({script: where it came from}, {test script: where it came from})"""
    ours = _copy(scripts, os.path.join(work, "scripts"))
    theirs = _copy([tests], os.path.join(work, "tests")) if tests else {}
    game = papyrus.game_sources(cfg)
    lines = ["[package]", 'name = "mpm"', 'version = "0.0.0"', "[build]", 'sources = ["scripts"]',
             "imports = " + json.dumps([p.replace("\\", "/") for p in [*cfg.papyrus_imports, game] if p])]
    if game:
        lines.append("flags = " + json.dumps(os.path.join(game, papyrus.FLAGS).replace("\\", "/")))
    if tests:
        lines += ["[test]", 'sources = ["tests"]']
    with open(os.path.join(work, "papyrus.toml"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return ours, theirs


def lint(cfg, folders: list) -> list:
    """What it finds in the scripts of these folders: (warning or error, script name, line, its name for it, the words)."""
    exe, work = program(cfg), tempfile.mkdtemp(prefix="mpm-analyzer-")
    try:
        ours, _ = _project(cfg, work, folders)
        if not ours:
            return []
        _, said = run_program([exe, "lint", "scripts"], cwd=work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    looked = LOOKED.search(said)
    if not looked or int(looked.group(1)) != len(ours):
        raise Failed(f"Papyrus Analyzer didn't look at all {len(ours)} scripts. It said:\n{said.strip()[-1000:]}")
    found = []
    for line in said.splitlines():
        m = LINE.match(line)
        if m:
            name = os.path.splitext(re.split(r"[\\/]", m.group(1))[-1])[0]
            found.append((m.group(4), name, int(m.group(2)), m.group(5) or "", m.group(6)))
    return found


def test(cfg, folders: list, tests: str, only: str = "") -> tuple:
    """Runs the tests in the tests folder. (passed, failed, what it said, with the real paths of the scripts)"""
    exe, work = program(cfg), tempfile.mkdtemp(prefix="mpm-analyzer-")
    try:
        ours, theirs = _project(cfg, work, folders, tests)
        both = sorted(ours.keys() & theirs.keys())
        if both:
            raise Refused(f"{', '.join(both)}: a test script has the same name as a script of the mod. Call it something else.")
        _, said = run_program([exe, "test", *([only] if only else [])], cwd=work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    result = RAN.findall(said)
    if not result:
        raise Failed(f"Papyrus Analyzer didn't say how the tests went. It said:\n{said.strip()[-3000:]}")

    def real(m):
        came = (ours if m.group(1) == "scripts" else theirs).get(m.group(2).lower())
        return came or m.group(0)
    for start in {work, os.path.realpath(work)}:
        said = re.sub(re.escape(start) + r"[\\/](scripts|tests)[\\/]([^\\/()]+\.psc)", real, said, flags=re.I)
    return sum(int(p) for p, _ in result), sum(int(f) for _, f in result), said
