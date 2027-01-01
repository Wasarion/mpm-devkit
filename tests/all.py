"""The kit's tests on all the processor's cores:  py tests/all.py

Each test file runs in a Python of its own, several at a time, the slowest first. It runs the same tests as
    python -W error::ResourceWarning -m unittest discover -s tests
only faster. What a file printed is shown when something in it failed. One that runs for over ten minutes is stopped, and failed.

    py tests/all.py                     every test file
    py tests/all.py live voice          only the files with one of these in their name
    py tests/all.py --changed           only the files that have to do with what changed since origin/main: a changed
                                        test file, and each test file that names a changed module or command (or, when
                                        none does, one that uses it)
    py tests/all.py --jobs 2            two at a time (while you play, say)

--changed is for while you work: run all of them before a pull request. Exit codes: 0 all passed, 1 something failed
(or no file has that name), 2 wrong options.
"""
import argparse
import ast
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TIMES = os.path.join(tempfile.gettempdir(), "mpm-test-times.json")      # how long each file took last time
RAN = re.compile(r"^Ran (\d+) tests? in", re.M)
TEXT = (".gitignore", ".gitattributes", "LICENSE")
SECONDS = 600           # a test file that takes longer hangs (the slowest takes under a minute)
SKIPPED = re.compile(r"skipped=(\d+)")


def files() -> list:
    return sorted(n for n in os.listdir(HERE) if re.fullmatch(r"test\w*\.py", n))


def named(names: list, words: list) -> list:
    return [n for n in names if any(w.lower() in n.lower() for w in words)] if words else names


def _imports(text: str) -> set:
    """The last part of each module's name that a file imports: "from . import plugin, lz4" -> {"plugin", "lz4"}."""
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom):
            found |= {(node.module or "").rpartition(".")[2], *(a.name for a in node.names)}
        elif isinstance(node, ast.Import):
            found |= {a.name.rpartition(".")[2] for a in node.names}
    return found


def for_changes(names: list, changed: list, tests: dict, modules: dict) -> list:
    """The test files for these changed files (paths from the repository's top). tests and modules: {path: what is in it} of the files
    in tests/ and mpm/. What no test file names is looked for in the modules that use it, and so on outwards. helpers.py, and a file
    that can't be tied to a test that way, mean all of them; a file with only text for people (Markdown) means none."""
    words = {n: set(re.findall(r"\w+", tests[n].replace("-", "_"))) | {n[len("test_"):-len(".py")]} for n in names}
    uses = {path: _imports(text) if path.endswith(".py") else set() for path, text in modules.items()}
    said = {path: set(re.findall(r"\w+", text)) for path, text in modules.items()}
    picked = set()
    for path in changed:
        folder, _, name = path.rpartition("/")
        stem = os.path.splitext(name)[0]
        if name.endswith(".md") or name in TEXT or folder.startswith(".github"):
            continue
        if folder == "tests" and re.fullmatch(r"test\w*\.py", name):
            picked |= {name} & set(names)           # a deleted one is no longer there to run
            continue
        if folder == "tests" and f"test_{name}" in names:
            picked.add(f"test_{name}")              # this program itself
            continue
        if path in ("tests/helpers.py", "mpm.py") or not path.startswith(("mpm/", "tests/")):
            return sorted(names)
        if folder.startswith("tests/"):
            stem = folder.split("/")[1]             # a folder with samples
        look, seen, hit = {stem}, set(), set()
        while look and not hit:
            hit = {n for n in names if words[n] & look}
            seen |= look
            by = uses if name.endswith(".py") or len(seen) > 1 else said        # a file with data is only named in a text
            look = {os.path.splitext(os.path.basename(p))[0] for p, what in by.items() if what & look} - seen
        if not hit:
            return sorted(names)
        picked |= hit
    while True:             # a test file that takes its pretend things from another one goes with it
        more = {n for n in names if _imports(tests[n]) & {p[:-3] for p in picked}} - picked
        if not more:
            return sorted(picked)
        picked |= more


def changed_files() -> list:
    """Paths changed since the branch left origin/main, also those not committed yet."""
    def git(*args):
        done = subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode:
            sys.exit(f"git {args[0]} failed: {done.stderr.strip()}")
        return done.stdout.splitlines()
    return sorted({*git("diff", "--name-only", "--no-renames", git("merge-base", "origin/main", "HEAD")[0]),
                   *git("ls-files", "--others", "--exclude-standard")})


def run_file(name: str) -> tuple:
    """(name, did it pass, tests, skipped, seconds, what it printed)"""
    start = time.monotonic()
    with tempfile.TemporaryFile() as out:       # not a pipe: a program that a test started could keep that open
        try:
            code = subprocess.run([sys.executable, "-W", "error::ResourceWarning", "-m", "unittest", "discover", "-s", "tests", "-p", name],
                                  cwd=ROOT, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, timeout=SECONDS,
                                  env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=False).returncode
        except subprocess.TimeoutExpired:
            code = None
        out.seek(0)
        said = out.read().decode("utf-8", "replace").replace("\r\n", "\n")
    if code is None:
        said += f"\nStopped: it ran for more than {SECONDS} seconds."
    ran, skipped = RAN.findall(said), SKIPPED.findall(said[-500:])
    return (name, code == 0 and bool(ran), int(ran[-1]) if ran else 0, int(skipped[-1]) if skipped else 0, time.monotonic() - start, said)


def _read(folder: str) -> dict:
    """{path in the folder: text} of the files in it, and in mpm/commands."""
    found = {}
    for top, folders, names in os.walk(folder):
        folders[:] = [f for f in folders if f != "__pycache__"]
        for n in names:
            with open(os.path.join(top, n), encoding="utf-8", errors="replace") as f:
                found[os.path.relpath(os.path.join(top, n), folder).replace(os.sep, "/")] = f.read()
    return found


def _times() -> dict:
    try:
        with open(TIMES, encoding="utf-8") as f:
            data = json.load(f)
        return {k: float(v) for k, v in data.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def main(argv: list) -> int:
    p = argparse.ArgumentParser(prog="py tests/all.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("words", nargs="*", help="only the test files with one of these in their name")
    p.add_argument("--changed", action="store_true", help="only the test files for what changed since origin/main")
    p.add_argument("--jobs", type=int, default=os.cpu_count() or 2, help="how many at a time (default: one for each core)")
    args = p.parse_args(argv)
    if args.jobs < 1:
        p.error("--jobs must be 1 or more")
    picked = named(files(), args.words)
    if args.changed:
        picked = for_changes(picked, changed_files(), _read(HERE), _read(os.path.join(ROOT, "mpm")))
        if not picked:
            print("No test file has to do with what changed.")
            return 0
    if not picked:
        print("No test file to run.")
        return 1
    times, start = _times(), time.monotonic()
    picked.sort(key=lambda n: -times.get(n, 1e6))       # a new one first: nobody knows how long it takes
    print(f"{len(picked)} test file(s), {min(args.jobs, len(picked))} at a time")
    failed, tests, skipped = [], 0, 0
    pool = concurrent.futures.ThreadPoolExecutor(args.jobs)
    try:
        for done in concurrent.futures.as_completed([pool.submit(run_file, n) for n in picked]):
            name, ok, count, left, seconds, said = done.result()
            tests, skipped, times[name] = tests + count, skipped + left, round(seconds, 1)
            if not ok:
                failed.append(name)
                print(f"\nFAILED {name}:\n{said.strip()}\n", flush=True)
    finally:
        pool.shutdown(cancel_futures=True)      # Ctrl+C ends what runs, and starts no other
    try:
        with open(TIMES, "w", encoding="utf-8") as f:
            json.dump(times, f)
    except OSError:
        pass        # only the order of the next run
    print(f"Ran {tests} tests in {time.monotonic() - start:.0f} s" + (f" ({skipped} skipped)" if skipped else "")
          + (f". FAILED: {', '.join(sorted(failed))}" if failed else ": all passed"))
    return 1 if failed else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="backslashreplace")
    sys.exit(main(sys.argv[1:]))
