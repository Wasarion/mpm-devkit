"""What `mpm layout place` does: bring a cell in line with its layout, through the Creation Kit.

The layout file is the master (Wasarion, 21 Dec 2026). Each piece's editor ID is the layout's prefix + its
name, so the pieces in the cell are matched to the layout by editor ID:
- a piece of the layout that isn't in the cell is placed (the CK's Object Window, dragged in, then its
  Reference window: mpm/ck.py's place);
- one that stands elsewhere, or is turned otherwise, is moved back (its Reference window: move);
- one that stands where it should is kept, so a run can go on after a stop;
- a piece with our prefix that the layout no longer has is only reported: the tool never deletes.
Where the pieces stand now is read from our plugin's Spriggit text (after the CK saved and `ck-done` ran).
Only the turn about Z is compared and set: kit pieces stand upright, so a tilt about X or Y isn't seen.
The CK saves every 25 changes and at the end. The CK makes every record: nothing here writes a plugin.
"""
import json
import os
import time
from collections import namedtuple

EVERY = 25          # changes between two saves
LEEWAY = 2          # units on each axis: the CK rounds what it is given
TURN_LEEWAY = 0.5   # degrees

Step = namedtuple("Step", "do edid base at turn")


class Stopped(Exception):
    """The CK failed on one step. done: how many changes it made before that (those up to the last save are saved)."""

    def __init__(self, step, done: int, cause: Exception):
        """step: the Step that failed, or a text for what else failed (opening the cell, a save)."""
        what = f"{step.do} {step.edid}" if isinstance(step, Step) else step
        super().__init__(f"stopped at {what}: {cause}")
        self.step, self.done, self.cause = step, done, cause


def _turned_alike(a: float, b: float) -> bool:
    return abs((a - b + 180) % 360 - 180) <= TURN_LEEWAY


def steps(spots: list, prefix: str, standing: list) -> tuple:
    """([Step] in the layout's order, [editor IDs with our prefix the layout no longer has]).
    standing: the references in the cell now (records.Placed)."""
    now = {p.edid.lower(): p for p in standing if p.edid and p.edid.lower().startswith(prefix.lower())}
    out, wanted = [], set()
    for s in spots:
        edid = prefix + s.name
        wanted.add(edid.lower())
        there = now.get(edid.lower())
        if there is None:
            do = "place"
        elif (all(abs(a - b) <= LEEWAY for a, b in zip((there.x, there.y, there.z), (s.x, s.y, s.z)))
              and _turned_alike(there.turn, s.turn)):
            do = "keep"
        else:
            do = "move"
        out.append(Step(do, edid, s.base, (s.x, s.y, s.z), s.turn))
    extra = sorted(p.edid for key, p in now.items() if key not in wanted)
    return out, extra


def run(kit, cell: str, todo: list, say=print, every: int = EVERY) -> int:
    """Does the steps in the open CK (a mpm.ck.Ck): opens the cell, places and moves, saves every so many
    changes and at the end. Returns how many changes it made; raises Stopped at the first that fails
    (nothing is saved after it: the CK may have a window open that a save would get wrong)."""
    try:
        kit.cell(cell)
    except Exception as e:
        raise Stopped(f"opening the cell {cell}", 0, e) from e
    done = 0
    for step in todo:
        if step.do == "keep":
            continue
        turned = (0, 0, step.turn)
        try:
            if step.do == "place":
                kit.place(step.base, step.edid, step.at, turned)
            else:
                kit.move(step.edid, step.at, turned)
        except Exception as e:
            raise Stopped(step, done, e) from e
        done += 1
        say(f"  {'placed' if step.do == 'place' else 'moved back'} {step.edid} at {_at(step.at)}, turned {step.turn:g}")
        if done % every == 0:
            _save(kit, done)
            say(f"  saved ({done} so far)")
    if done % every:
        _save(kit, done)
    return done


def _save(kit, done: int) -> None:
    try:
        kit.save()
    except Exception as e:
        raise Stopped("the save", done, e) from e


def _at(at: tuple) -> str:
    return ", ".join(f"{n:g}" for n in at)


def compare(name: str, spots: list, prefix: str, standing: list, builds: str) -> tuple:
    """(exit code, lines to show, counts) of how the cell stands against the layout: 0 when every piece is in
    place. The counts are kept in <builds>/layout/<name>.compare.json for `mpm ready`, the studio and the corner window."""
    todo, extra = steps(spots, prefix, standing)
    missing = [s.edid for s in todo if s.do == "place"]
    moved = [s.edid for s in todo if s.do == "move"]
    counts = {"layout": name, "when": time.strftime("%Y-%m-%d %H:%M"), "in_place": len(todo) - len(missing) - len(moved),
              "missing": len(missing), "moved": len(moved), "extra": len(extra)}
    lines = ([f"  missing: {e}" for e in missing] + [f"  moved: {e}" for e in moved]
             + [f"  not in the layout: {e}" for e in extra])
    lines.append(f"{counts['in_place']} in place, {len(missing)} missing, {len(moved)} moved, "
                 f"{len(extra)} not in the layout.")
    folder = os.path.join(builds, "layout")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"{name}.compare.json"), "w", encoding="utf-8") as f:
        json.dump(counts, f)
    return (0 if not (missing or moved or extra) else 1), lines, counts
