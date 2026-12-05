"""mpm build <mod folder> [--apply] [--force] [--again] [--step NAME]

Makes a mod's files from its sources with the steps in its mod.json (the mod's recipe),
running only the steps whose inputs changed. Without --apply it only says which steps would
run and why. What it makes goes into the mod's mod/ folder in the repo; it never commits.
See mpm/build.py for how to write a mod.json. Exit codes: 0 done, 1 a step failed, 2 refused.
"""
import os

from .. import build, mo2sync

NAME = "build"
HELP = "make a mod's files from its sources with the steps in its mod.json, only what changed (--apply does it)"


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. duskwing-moth)")
    p.add_argument("--apply", action="store_true", help="really run the steps (without it: only show which would run)")
    p.add_argument("--force", action="store_true", help="also replace files in mod/ that the last build didn't make")
    p.add_argument("--again", action="store_true", help="run every step, even those that are up to date")
    p.add_argument("--step", action="append", metavar="NAME", help="only this step (can be given more than once)")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        folder = os.path.join(repo, mod)
        steps = build.load_recipe(folder)
        names = [s.name for s in steps]
        for wanted in args.step or []:
            if wanted not in names:
                raise build.Refused(f"there's no step '{wanted}' in {build.RECIPE}; its steps: " + ", ".join(names))
        chosen = [s for s in steps if not args.step or s.name in args.step]
        stamps = build.read_stamps(cfg, mod)
        width = max(len(n) for n in names) + 2
        print(f"{mod}: {len(steps)} step(s) in {build.RECIPE} (builds kept in {build.builds_dir(cfg)})")
        will_run = []
        failed, copied_any = None, False
        for step in chosen:
            why = build.why_run(folder, step, stamps.get(step.name), args.again)
            after = [e.name for e in will_run if build._feeds(e, step)]
            if not why:
                note = f" (unless {', '.join(after)} changes its outputs)" if after and not args.apply else ""
                print(f"  {step.name:<{width}} up to date{note}")
                continue
            reason = "; ".join(why) + (f" (after {', '.join(after)})" if after else "")
            if not args.apply:
                print(f"  {step.name:<{width}} would run: {reason}")
                will_run.append(step)
                continue
            print(f"  {step.name:<{width}} running: {reason}")
            try:
                copied, stamps[step.name] = build.run_step(cfg, folder, step, stamps.get(step.name), args.force)
            except build.Failed as e:
                print(f"  {step.name} failed: {e}. The steps after it didn't run; nothing of it was copied.")
                failed = step.name
                break
            build._write_stamps(cfg, mod, stamps)
            for rel, word in copied:
                print(f"    -> mod/{rel} ({word})")
                copied_any = True
            if step.outputs and not copied:
                print(f"    (what it made is the same as what mod/ has)")
            will_run.append(step)
        if failed:
            return 1
        if not args.apply:
            if will_run:
                print(f"Nothing was run (a preview). To build: py mpm.py build {args.mod} --apply")
            else:
                print("Everything is up to date.")
        elif copied_any:
            print("Built. Nothing is committed: look at the changes (git diff, or GitHub Desktop), then commit.")
            print(f"To try it in the game: py mpm.py deploy {mod}")
        elif will_run:
            print(f"Ran {len(will_run)} step(s); mod/ already had what they made, so nothing in the repo changed.")
        else:
            print("Everything is up to date: nothing to build.")
        return 0
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
