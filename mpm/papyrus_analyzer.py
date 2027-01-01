"""Papyrus Analyzer: a second pair of eyes on our scripts, and their tests without the game.

papyrus_analyzer.exe (SARDONYX-sard/papyrus_analyzer on GitHub, MIT or Apache-2.0) is a separate program; the kit only
runs it. Set "papyrus_analyzer" in mpm.local.json. The kit uses two of the things it can do:
- lint: a local variable nobody reads, a state that doesn't exist, code after a Return, an event with a typing error...
  `mpm lint` shows these among its own findings;
- test: it runs functions of a script in a small copy of the game's script engine, where the game's own functions
  (natives) do nothing, or what the test says. `mpm script-test` uses that.

It looks only at scripts in the project folder it is started in, and says "0 errors" about any others (seen with 0.6.0).
So each run gets a scratch folder with copies of our scripts, and the number of scripts it looked at is checked.
It says "0 errors" about a script with a syntax error too, so its compiler goes over the scripts first (nothing it makes is
kept: `mpm compile` uses the Creation Kit's).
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
ERROR = re.compile(r"^(.+?)\((\d+),(\d+)\): (.*)$")                     # a compiler's line
NOT_COMPILED = re.compile(r"^cannot compile ([^:]+): Diagnostics\((.*)\)$", re.M)
DIAGNOSTIC = re.compile(r'range: (\d+)\.\.\d+, severity: Error, message: "((?:[^"\\]|\\.)*)"')
SCRIPTS, TESTS = "_mpm_scripts", "_mpm_tests"       # the scratch folders. Not a word somebody gives to --only: that may be a folder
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
    game = papyrus.game_sources(cfg)
    if not os.path.isfile(os.path.join(game, papyrus.FLAGS)):
        raise Refused(f"The game's script sources aren't there ({game or 'no game folder'}): unpack the Creation Kit's Scripts.zip in "
                      "Data, so Data\\Source\\Scripts has them.")
    ours = _copy(scripts, os.path.join(work, SCRIPTS))
    theirs = _copy([tests], os.path.join(work, TESTS)) if tests else {}
    lines = ["[package]", 'name = "mpm"', 'version = "0.0.0"', "[build]", f'sources = ["{SCRIPTS}"]',
             "imports = " + json.dumps([p.replace("\\", "/") for p in [*cfg.papyrus_imports, game] if p]),
             "flags = " + json.dumps(os.path.join(game, papyrus.FLAGS).replace("\\", "/"))]
    if tests:
        lines += ["[test]", f'sources = ["{TESTS}"]']
    with open(os.path.join(work, "papyrus.toml"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return ours, theirs


def _name(path: str) -> str:
    return os.path.splitext(re.split(r"[\\/]", path)[-1])[0]


def _run(cmd: list, work: str) -> str:
    return run_program(cmd, cwd=work, encoding="utf-8")[1]


def _compile_errors(cfg, exe: str, work: str) -> list:
    """(script, line, what is wrong) of each mistake that keeps one of our scripts from compiling."""
    imports = ";".join([SCRIPTS, *(p for p in cfg.papyrus_imports if p), papyrus.game_sources(cfg)])
    said = _run([exe, "compile", SCRIPTS, "-all", "-q", "-diagnostics=official", f"-i={imports}", f"-f={papyrus.FLAGS}", "-o=compiled"], work)
    return [(_name(m.group(1)), int(m.group(2)), m.group(4)) for m in map(ERROR.match, said.splitlines()) if m]


def lint(cfg, folder: str) -> list:
    """What it finds in the scripts of this folder: (warning or error, script name, line, its name for it, the words)."""
    exe, work = program(cfg), tempfile.mkdtemp(prefix="mpm-analyzer-")
    try:
        ours, _ = _project(cfg, work, [folder])
        if not ours:
            return []
        broken = _compile_errors(cfg, exe, work)
        said = _run([exe, "lint", SCRIPTS], work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    looked = LOOKED.search(said)
    if not looked or int(looked.group(1)) != len(ours):
        raise Failed(f"Papyrus Analyzer didn't look at all {len(ours)} scripts. It said:\n{said.strip()[-1000:]}")
    found = [("error", script, line, "doesn't compile", what) for script, line, what in broken]
    for m in map(LINE.match, said.splitlines()):
        if m:
            found.append((m.group(4), _name(m.group(1)), int(m.group(2)), m.group(5) or "", m.group(6)))
    return found


def _with_lines(said: str, scripts: dict) -> str:
    """"cannot compile t1: Diagnostics([... range: 74..79 ...])" as a compiler says it: the script, the line and the words."""
    def plain(m):
        path = scripts.get(m.group(1).strip().lower() + ".psc")
        if not path or not os.path.isfile(path):
            return m.group(0)
        with open(path, "rb") as f:
            data = f.read()
        lines = [f"{path}({data[:int(at)].count(b'\n') + 1}): {what}" for at, what in DIAGNOSTIC.findall(m.group(2))]
        return "\n".join([f"{_name(path)} doesn't compile:", *lines]) if lines else m.group(0)
    return NOT_COMPILED.sub(plain, said)


def not_native(cfg, folder: str, tests: str) -> list:
    """(test script, line, Script.Function) of each mock that does nothing: only the game's native functions can be replaced,
    and the program says nothing about another. IsInLocation, say, is an ordinary function that calls GetCurrentLocation."""
    places, kept, found = [folder, *(p for p in cfg.papyrus_imports if p), papyrus.game_sources(cfg)], {}, []

    def ordinary(script: str, function: str) -> bool:
        """Is this function of the script, or of one it extends, not native? (One nobody has: not our question.)"""
        for _ in range(20):
            if script not in kept:
                path = next((p for d in places if os.path.isfile(p := os.path.join(d, script + ".psc"))), "")
                kept[script] = ""
                if path:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        kept[script] = f.read()
            m = re.search(rf"^[ \t]*(?:[\w\[\]]+[ \t]+)?Function[ \t]+{re.escape(function)}[ \t]*\([^)]*\)([^\r\n;]*)", kept[script], re.I | re.M)
            if m:
                return not re.search(r"\bnative\b", m.group(1), re.I)
            parent = re.search(r"^[ \t]*ScriptName[ \t]+\w+[ \t]+extends[ \t]+(\w+)", kept[script], re.I | re.M)
            if not parent:
                return False
            script = parent.group(1)
        return False
    for name in sorted(os.listdir(tests)):
        if name.lower().endswith(".psc"):
            with open(os.path.join(tests, name), encoding="utf-8", errors="replace") as f:
                for number, line in enumerate(f, 1):
                    m = re.match(r"\s*;\s*#\[mock\((\w+)\.(\w+)\)\]", line)
                    if m and ordinary(*m.groups()):
                        found.append((name, number, f"{m.group(1)}.{m.group(2)}"))
    return found


def test(cfg, folder: str, tests: str, only: str = "") -> tuple:
    """Runs the tests in the tests folder. (passed, failed, what it said, with the real paths of the scripts)"""
    if only.startswith("-"):
        raise Refused(f"--only \"{only}\": a part of a test's name doesn't begin with -")
    exe, work = program(cfg), tempfile.mkdtemp(prefix="mpm-analyzer-")
    try:
        ours, theirs = _project(cfg, work, [folder], tests)
        both = sorted(ours.keys() & theirs.keys())
        if both:
            raise Refused(f"{', '.join(both)}: a test script has the same name as a script of the mod. Call it something else.")
        broken = _compile_errors(cfg, exe, work)
        if broken:
            raise Failed("No test ran: the mod's own scripts don't compile.\n"
                         + "\n".join(f"{ours.get(script.lower() + '.psc', script)}({line}): {what}" for script, line, what in broken))
        said = _run([exe, "test", *([only] if only else [])], work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    result = RAN.findall(said)
    if not result:
        raise Failed(f"Papyrus Analyzer didn't say how the tests went. It said:\n{said.strip()[-3000:]}")

    def real(m):
        return (ours if m.group(1) == SCRIPTS else theirs).get(m.group(2).lower()) or m.group(0)
    for start in {work, os.path.realpath(work)}:
        said = re.sub(re.escape(start) + rf"[\\/]({SCRIPTS}|{TESTS})[\\/]([^\\/()]+\.psc)", real, said, flags=re.I)
    return sum(int(p) for p, _ in result), sum(int(f) for _, f in result), _with_lines(said, {**ours, **theirs})
