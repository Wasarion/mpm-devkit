"""What `mpm layout place` does: bring a cell in line with its layout, through the Creation Kit.

The layout file is the master (Wasarion, 21 Dec 2026). Each piece's editor ID is the layout's prefix + its
name, so the pieces in the cell are matched to the layout by editor ID:
- a piece of the layout that isn't in the cell is placed (the CK's Object Window, dragged in, then its
  Reference window: mpm/ck.py's place);
- one that stands elsewhere, or is turned otherwise, is moved back (its Reference window: move);
- one that is made from another object than the layout says (a name used again) is only reported: `layout write`
  gives it the right one, or delete it by hand in the CK;
- one that stands where it should is kept, so a run can go on after a stop;
- a piece with our prefix that the layout no longer has is only reported: the tool never deletes.
Where the pieces stand now is read from our plugin's Spriggit text (after the CK saved and `ck-done` ran).
Turn, tilt and scale are compared and set. A light's radius and fade are only compared when asked for (`write` and
`compare` do): the CK isn't told them here.
The CK saves every 25 changes and at the end. The CK makes every record: nothing here writes a plugin.
"""
import json
import os
import time
from collections import namedtuple

EVERY = 25          # changes between two saves
LEEWAY = 2          # units on each axis: the CK rounds what it is given
TURN_LEEWAY = 0.5   # degrees
SCALE_LEEWAY = 0.01
LIGHT_LEEWAY = (1, 0.01)    # radius, fade

# light: what the plugin keeps, the difference from the base light's (radius, fade); None: not said
Step = namedtuple("Step", "do edid base at turn tilt scale light", defaults=((0, 0), 1, None))


class Stopped(Exception):
    """The CK failed on one step. done: how many changes it made before that (those up to the last save are saved)."""

    def __init__(self, step, done: int, cause: Exception):
        """step: the Step that failed, or a text for what else failed (opening the cell, a save)."""
        what = f"{step.do} {step.edid}" if isinstance(step, Step) else step
        super().__init__(f"stopped at {what}: {cause}")
        self.step, self.done, self.cause = step, done, cause


def _turned_alike(a: float, b: float) -> bool:
    return abs((a - b + 180) % 360 - 180) <= TURN_LEEWAY


def as_it_should(there, step) -> bool:
    """Does this piece (layout_text.Standing) stand as the step wants it?"""
    light = there.light or (0, 0)
    return (all(abs(a - b) <= LEEWAY for a, b in zip((there.x, there.y, there.z), step.at))
            and all(_turned_alike(a, b) for a, b in zip((there.turn, *there.tilt), (step.turn, *step.tilt)))
            and abs(there.scale - step.scale) <= SCALE_LEEWAY
            and (step.light is None or all(abs(a - b) <= most for a, b, most in zip(light, step.light, LIGHT_LEEWAY))))


def steps(spots: list, prefix: str, standing: list, lights: dict = None, forms: dict = None) -> tuple:
    """([Step] in the layout's order, [editor IDs with our prefix the layout no longer has]).
    standing: the references in the cell now (layout_text.Standing); lights: base editor ID -> its (radius, fade),
    None when the lights' own settings aren't looked at; forms: base editor ID -> form ID, to find the pieces
    made from another object ("swap")."""
    now = {p.edid.lower(): p for p in standing if p.edid and p.edid.lower().startswith(prefix.lower())}
    out, wanted = [], set()
    for s in spots:
        edid = prefix + s.name
        wanted.add(edid.lower())
        there = now.get(edid.lower())
        light = tuple(a - b for a, b in zip(s.light, lights[s.base])) if s.light and lights else None
        step = Step("place", edid, s.base, (s.x, s.y, s.z), s.turn, s.tilt, s.scale, light)
        if there is not None:
            other = forms and forms.get(s.base, "").lower() != there.base.lower()
            step = step._replace(do="swap" if other else "keep" if as_it_should(there, step) else "move")
        out.append(step)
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
        turned = (*step.tilt, step.turn)
        try:
            if step.do == "place":
                kit.place(step.base, step.edid, step.at, turned, step.scale if step.scale != 1 else None)
            else:
                kit.move(step.edid, step.at, turned, step.scale)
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


def compare(name: str, spots: list, prefix: str, standing: list, builds: str, lights: dict = None,
            forms: dict = None) -> tuple:
    """(exit code, lines to show, counts) of how the cell stands against the layout: 0 when every piece is in
    place. The counts are kept in <builds>/layout/<name>.compare.json for `mpm ready`, the studio and the corner window."""
    todo, extra = steps(spots, prefix, standing, lights, forms)
    missing = [s.edid for s in todo if s.do == "place"]
    moved = [s.edid for s in todo if s.do in ("move", "swap")]
    other = {s.edid for s in todo if s.do == "swap"}
    counts = {"layout": name, "when": time.strftime("%Y-%m-%d %H:%M"), "in_place": len(todo) - len(missing) - len(moved),
              "missing": len(missing), "moved": len(moved), "extra": len(extra)}
    lines = ([f"  missing: {e}" for e in missing] + [f"  {'another thing' if e in other else 'moved'}: {e}" for e in moved]
             + [f"  not in the layout: {e}" for e in extra])
    lines.append(f"{counts['in_place']} in place, {len(missing)} missing, {len(moved)} moved, "
                 f"{len(extra)} not in the layout.")
    folder = os.path.join(builds, "layout")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"{name}.compare.json"), "w", encoding="utf-8") as f:
        json.dump(counts, f)
    return (0 if not (missing or moved or extra) else 1), lines, counts
