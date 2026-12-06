"""mpm build: a mod's recipe (mod.json) and running only the steps whose inputs changed.

Each mod folder in the mods repo can have a mod.json next to its mod folder, with the steps that
make the mod's files from its sources, in order:

    {"build": [
      {"name": "meshes",
       "run": ["{python}", "source/make_meshes.py", "{work}/vanilla", "{out}"],
       "inputs": ["source/make_meshes.py", "source/nifio.py"],
       "outputs": ["meshes/MothPriest/Duskwing/*.nif"]},
      {"name": "check", "mpm": ["release", "--check", "{folder}"], "inputs": ["mod/**"]}
    ]}

A step either runs a program ("run") or one of mpm's own commands ("mpm").
- "inputs": files in the mod's folder (patterns, ** for any folders). A step runs again only
  when one of them changed, its recipe changed, or one of its outputs in mod/ is missing.
  A step with no inputs runs every time (a check, say).
- "outputs": the files the program writes into {out}, a fresh scratch folder for each run.
  They are copied into mod/ after the step worked. A file there that the last build didn't make
  (the CK saved it, say, and it came in with mpm pull) is never replaced without --force.
- Placeholders: {python} (the Python running mpm), {out}, {work} (a scratch folder kept between
  builds, for in-between files such as vanilla extracts), {folder} (the mod's folder), {repo},
  {name} (the mod's name), {game} and {data} (the game folder and its Data folder).

What was built is kept in <builds>/<mod>/stamps.json on this PC (never in the repo): for every
step, what its inputs were and what it put in mod/. Without --apply nothing runs: it only says
which steps would run and why.
"""
import argparse
import fnmatch
import glob
import hashlib
import io
import json
import os
import shutil
import string
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from dataclasses import dataclass, field

from . import mo2sync

RECIPE = "mod.json"
PLACEHOLDERS = {"python", "out", "work", "folder", "repo", "name", "game", "data"}
NOT_AS_STEPS = {"build", "corner", "studio"}       # a build inside a build, or windows that stay open


class Refused(mo2sync.Refused):
    pass


class Failed(Exception):
    pass


@dataclass
class Step:
    name: str
    run: list = field(default_factory=list)
    mpm: list = field(default_factory=list)
    inputs: list = field(default_factory=list)
    outputs: list = field(default_factory=list)
    recipe: str = ""        # a hash of the step as written, to notice when it's changed


def builds_dir(cfg) -> str:
    return cfg.builds or os.path.join(tempfile.gettempdir(), "mpm-builds")


# --- the recipe --------------------------------------------------------------------------------
def _bad(why: str):
    raise Refused(f"{RECIPE}: {why}")


def _strings(step: dict, key: str) -> list:
    value = step.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        _bad(f"step '{step.get('name')}': \"{key}\" must be a list of texts, like [\"source/make_plugin.py\"]")
    return value


def _inside(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    return bool(path) and not path.startswith(("/", "\\")) and ":" not in path and ".." not in parts


def _placeholders(texts: list, name: str) -> None:
    for text in texts:
        try:
            fields = [f for _, f, _, _ in string.Formatter().parse(text) if f is not None]
        except ValueError as e:
            _bad(f"step '{name}': {text!r}: {e}")
        for f in fields:
            if f not in PLACEHOLDERS:
                _bad(f"step '{name}': no placeholder {{{f}}}; there are " + ", ".join(f"{{{p}}}" for p in sorted(PLACEHOLDERS)))


def load_recipe(folder: str) -> list:
    path = os.path.join(folder, RECIPE)
    if not os.path.isfile(path):
        raise Refused(f"{os.path.basename(folder)} has no {RECIPE} yet, so there's nothing to build. "
                      f"It lists the steps that make the mod's files; see mpm/build.py for how to write one.")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except ValueError as e:
        _bad(f"isn't valid JSON ({e})")
    raw = data.get("build") if isinstance(data, dict) else None
    if not isinstance(raw, list) or not raw:
        _bad("needs a \"build\" list of steps")
    steps, names = [], set()
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"]:
            _bad("every step needs a \"name\"")
        name = item["name"]
        if name in names:
            _bad(f"two steps are called '{name}'")
        names.add(name)
        if ("run" in item) == ("mpm" in item):
            _bad(f"step '{name}' needs either \"run\" (a program) or \"mpm\" (an mpm command), not both")
        step = Step(name, _strings(item, "run"), _strings(item, "mpm"), _strings(item, "inputs"), _strings(item, "outputs"),
                    hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest())
        if "run" in item and not step.run or "mpm" in item and not step.mpm:
            _bad(f"step '{name}': the command is empty")
        if step.mpm and step.mpm[0] in NOT_AS_STEPS:
            _bad(f"step '{name}': mpm {step.mpm[0]} can't be a step")
        for path in step.inputs + step.outputs:
            if not _inside(path):
                _bad(f"step '{name}': {path!r} must be a path inside the mod's folder, with no '..'")
        _placeholders(step.run + step.mpm, name)
        steps.append(step)
    return steps


# --- what changed --------------------------------------------------------------------------------
def _blob(path: str) -> str:
    return mo2sync.git_blob(mo2sync.content_of(path))


def input_files(folder: str, step: Step) -> dict:
    """{path in the mod's folder: its id} for every file the step's inputs name."""
    found = {}
    for pattern in step.inputs:
        for path in glob.glob(os.path.join(folder, *pattern.split("/")), recursive=True):
            if os.path.isfile(path):
                found[os.path.relpath(path, folder).replace("\\", "/")] = _blob(path)
    return dict(sorted(found.items()))


def _changed_outputs(folder: str, stamp: dict) -> tuple:
    """(missing, changed since the last build) among the files the last build put in mod/."""
    missing, changed = [], []
    for rel, blob in (stamp.get("outputs") or {}).items():
        path = os.path.join(folder, "mod", *rel.split("/"))
        if not os.path.isfile(path):
            missing.append(rel)
        elif _blob(path) != blob:
            changed.append(rel)
    return missing, changed


def why_run(folder: str, step: Step, stamp, again: bool = False) -> list:
    """Why this step has to run ([] = it's up to date)."""
    if again:
        return ["--again"]
    if not step.inputs:
        return ["always runs (no inputs)"]
    if not stamp:
        return ["never built"]
    why = []
    if stamp.get("recipe") != step.recipe:
        why.append(f"its recipe in {RECIPE} changed")
    now, then = input_files(folder, step), stamp.get("inputs") or {}
    why += [f"{rel} changed" for rel in now if rel in then and now[rel] != then[rel]]
    why += [f"{rel} is new" for rel in now if rel not in then]
    why += [f"{rel} is gone" for rel in then if rel not in now]
    missing, changed = _changed_outputs(folder, stamp)
    why += [f"mod/{rel} is missing" for rel in missing]
    why += [f"mod/{rel} changed since the last build (needs --force)" for rel in changed]
    return why


def feeds(earlier: Step, later: Step) -> bool:
    """Does an earlier step's output (in mod/) match one of a later step's inputs?"""
    for out in earlier.outputs:
        made = "mod/" + out
        if any(fnmatch.fnmatch(made, i) or fnmatch.fnmatch(i, made) for i in later.inputs):
            return True
    return False


# --- stamps ------------------------------------------------------------------------------------------
def _stamps_path(cfg, name: str) -> str:
    return os.path.join(builds_dir(cfg), name, "stamps.json")


def read_stamps(cfg, name: str) -> dict:
    try:
        with open(_stamps_path(cfg, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_stamps(cfg, name: str, stamps: dict) -> None:
    path = _stamps_path(cfg, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(stamps, f, indent=1, sort_keys=True)


# --- running ---------------------------------------------------------------------------------------
def _values(cfg, folder: str, out: str, work: str) -> dict:
    game = cfg.game_dir or ""
    return {"python": sys.executable, "out": out, "work": work, "folder": folder, "repo": os.path.dirname(folder),
            "name": os.path.basename(folder), "game": game, "data": os.path.join(game, "Data") if game else ""}


def _run_program(cmd: list, folder: str) -> None:
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    try:
        with subprocess.Popen(cmd, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env) as proc:
            for line in proc.stdout:
                print("    | " + line.decode("utf-8", "replace").rstrip())
            code = proc.wait()
    except OSError as e:
        raise Failed(f"couldn't start {cmd[0]}: {e}")
    if code != 0:
        raise Failed(f"it stopped with exit code {code}")


class _Indented(io.TextIOBase):
    """Prints through to the screen (and the journal), each line starting with '    | '."""

    def __init__(self, to):
        self.to, self.at_start = to, True

    def write(self, text):
        for piece in text.splitlines(keepends=True):
            if self.at_start:
                self.to.write("    | ")
            self.to.write(piece)
            self.at_start = piece.endswith("\n")
        return len(text)

    def flush(self):
        self.to.flush()


def _run_mpm(argv: list, cfg) -> None:
    from . import cli          # here: cli loads every command, this one too
    commands = cli.load_commands()
    if argv[0] not in commands:
        raise Failed(f"there's no mpm command '{argv[0]}'")
    module = commands[argv[0]]
    parser = argparse.ArgumentParser(prog=f"mpm {argv[0]}")
    if hasattr(module, "add_arguments"):
        module.add_arguments(parser)
    try:
        args = parser.parse_args(argv[1:])
    except SystemExit:
        raise Failed(f"mpm {' '.join(argv)}: those options are wrong (see above)")
    args.command = argv[0]
    with redirect_stdout(_Indented(sys.stdout)):
        code = module.run(args, cfg)
    if code != 0:
        raise Failed(f"mpm {argv[0]} ended with exit code {code}")


def _made_files(step: Step, out: str) -> dict:
    """{path in mod/: the file in out} for the step's outputs; every output must be there."""
    made = {}
    for pattern in step.outputs:
        found = [p for p in glob.glob(os.path.join(out, *pattern.split("/")), recursive=True) if os.path.isfile(p)]
        if not found:
            raise Failed(f"it made no {pattern}")
        for path in found:
            made[os.path.relpath(path, out).replace("\\", "/")] = path
    return dict(sorted(made.items()))


def _plan_copies(folder: str, made: dict, stamp: dict, force: bool) -> list:
    """[(rel, from, to, word)] to copy into mod/. Refuses to replace a file the last build didn't make."""
    earlier = (stamp or {}).get("outputs") or {}
    copies, not_ours = [], []
    for rel, src in made.items():
        dst = os.path.join(folder, "mod", *rel.split("/"))
        if not os.path.isfile(dst):
            copies.append((rel, src, dst, "new"))
        elif mo2sync.content_of(src) == mo2sync.content_of(dst):
            continue
        elif earlier.get(rel) == _blob(dst) or force:
            copies.append((rel, src, dst, "changed"))
        else:
            not_ours.append(rel)
    if not_ours:
        raise Refused("in mod/, " + ", ".join(not_ours) + " isn't what the last build made (the CK's work? "
                      "pulled from MO2?), so the build won't replace it. Look at it first; to replace it: --force.")
    return copies


def run_step(cfg, folder: str, step: Step, stamp: dict, force: bool = False) -> list:
    """Runs one step and copies what it made into mod/. Returns ([(rel, 'new' or 'changed')], its new stamp)."""
    work = os.path.join(builds_dir(cfg), os.path.basename(folder), "work")
    out = os.path.join(builds_dir(cfg), os.path.basename(folder), "steps", step.name)
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)
    os.makedirs(work, exist_ok=True)
    _, changed = _changed_outputs(folder, stamp or {})
    if changed and not force:
        raise Refused("in mod/, " + ", ".join(changed) + " changed since the last build (the CK's work? pulled "
                      "from MO2?), so the build won't replace it. Look at it first; to replace it: --force.")
    inputs = input_files(folder, step)
    values = _values(cfg, folder, out, work)
    if step.run:
        _run_program([part.format(**values) for part in step.run], folder)
    else:
        _run_mpm([part.format(**values) for part in step.mpm], cfg)
    made = _made_files(step, out)
    copies = _plan_copies(folder, made, stamp, force)
    for rel, src, dst, _ in copies:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    outputs = {rel: _blob(os.path.join(folder, "mod", *rel.split("/"))) for rel in made}
    new_stamp = {"recipe": step.recipe, "inputs": inputs, "outputs": outputs}
    return [(rel, word) for rel, _, _, word in copies], new_stamp
