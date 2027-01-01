"""The kit's tests on all the processor's cores:  py tests/all.py

Each test file runs in a Python of its own, several at a time, the slowest first. It is the same as
    python -W error::ResourceWarning -m unittest discover -s tests
only faster. What a file printed is shown when something in it failed.

    py tests/all.py                     every test file
    py tests/all.py live voice          only the files with one of these in their name
    py tests/all.py --changed           only the files that have to do with what changed since origin/main: a changed
                                        test file, and each test file that names a changed module or command
    py tests/all.py --jobs 2            two at a time (while you play, say)

--changed is for while you work: run all of them before a pull request. Exit codes: 0 all passed, 1 something failed
(or nothing ran), 2 wrong options.
"""
import argparse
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
SKIPPED = re.compile(r"skipped=(\d+)")


def files() -> list:
    return sorted(n for n in os.listdir(HERE) if re.fullmatch(r"test\w*\.py", n))


def named(names: list, words: list) -> list:
    return [n for n in names if any(w.lower() in n.lower() for w in words)] if words else names


def for_changes(names: list, changed: list, text_of) -> list:
    """The test files for these changed files (paths from the repository's top). text_of(name): what is in a test file.
    helpers.py, and a file the tests can't be tied to by a module's name, mean all of them."""
    modules, picked = set(), set()
    for path in changed:
        folder, _, name = path.rpartition("/")
        if folder == "tests" and name in names:
            picked.add(name)
        elif path == "tests/helpers.py" or path == "mpm.py":
            return names
        elif path.startswith("mpm/"):
            modules.add(os.path.splitext(name)[0])
    for name in names:
        words = set(re.findall(r"\w+", text_of(name).replace("-", "_"))) | {name[len("test_"):-len(".py")]}
        if words & modules:
            picked.add(name)
    return sorted(picked)


def changed_files() -> list:
    """Paths changed since the branch left origin/main, also those not committed yet."""
    def git(*args):
        done = subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode:
            sys.exit(f"git {args[0]} failed: {done.stderr.strip()}")
        return done.stdout.splitlines()
    return sorted({*git("diff", "--name-only", git("merge-base", "origin/main", "HEAD")[0]),
                   *git("ls-files", "--others", "--exclude-standard")})


def run_file(name: str) -> tuple:
    """(name, did it pass, tests, skipped, seconds, what it printed)"""
    start = time.monotonic()
    done = subprocess.run([sys.executable, "-W", "error::ResourceWarning", "-m", "unittest", "discover", "-s", "tests", "-p", name],
                          cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                          errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    ran, skipped = RAN.findall(done.stdout), SKIPPED.findall(done.stdout[-500:])
    return (name, done.returncode == 0 and bool(ran), int(ran[-1]) if ran else 0, int(skipped[-1]) if skipped else 0,
            time.monotonic() - start, done.stdout)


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

    def text_of(name):
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            return f.read()
    picked = named(files(), args.words)
    if args.changed:
        picked = for_changes(picked, changed_files(), text_of)
    if not picked:
        print("No test file to run.")
        return 1
    times, start = _times(), time.monotonic()
    picked.sort(key=lambda n: -times.get(n, 1e6))       # a new one first: nobody knows how long it takes
    print(f"{len(picked)} test file(s), {min(args.jobs, len(picked))} at a time")
    failed, tests, skipped = [], 0, 0
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for done in concurrent.futures.as_completed([pool.submit(run_file, n) for n in picked]):
            name, ok, count, left, seconds, said = done.result()
            tests, skipped, times[name] = tests + count, skipped + left, round(seconds, 1)
            if not ok:
                failed.append(name)
                print(f"\nFAILED {name}:\n{said.strip()}\n", flush=True)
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
