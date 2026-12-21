# `mpm layout`: build a ruin from a written layout, placed by the Creation Kit

Written 21 Dec 2026, for Part H of the Moth Priest main quest (plan t49, pieces H3 and H4).

## Why

Part H builds Kagr-Bthar, a new Dwarven ruin, from Wasarion's sketch of 5 Dec. That takes a few hundred
pieces of the game's Dwarven kit (halls, rooms, walls, doors, stairs). Placing each one by hand in the CK
is slow, and one wrong number leaves a gap into the void (lesson E1). With this tool we write the ruin
down once as a layout, check it and look at it, and then the Creation Kit places the pieces.

## Goals

- A **layout file** a person can read: one line per piece. A piece is placed either at a position, or
  **next to another piece**, and the tool then works out where it goes.
- **Joins learnt from vanilla.** How the game's own ruins put two pieces side by side (distance, side,
  turn) is read from the vanilla cells, so our pieces meet the way Bethesda's do. Wasarion's rule:
  vanilla first.
- **`mpm layout check`**: every piece exists in the game, every "next to" has a vanilla join, no two
  pieces stand in the same place, and the pieces fit in the plugin's free records (`plugin.light_room`,
  mpm-devkit #127). Changes nothing.
- **`mpm layout picture`**: a top-down picture of the layout (SVG) to compare with the sketch, before
  anything goes into the CK.
- **`mpm layout place`**: the Creation Kit places the pieces, driven through `mpm ck`. The CK makes every
  record; Wasarion can watch it happen.
- **`mpm layout compare`**: after the CK save, reads our plugin's Spriggit text and says which pieces of
  the layout stand where they should, which are missing or moved, and what is in the cell that isn't in
  the layout.

## Not goals

- Navmesh, lights, fog, sound, enemies and loot. They stay CK work as in the plan (H4, H5).
- Clutter by the hundred. The tool places any base object, so a few planned things (a door, the plinth)
  can be in the layout, but dressing the rooms stays CK work.
- Other kits than the Dwarven one in the first version. Nothing in the design is Dwarven-only.

## Anti-goals (a failure even if it works)

- **No text-to-plugin.** The tool never writes records into the plugin or its Spriggit text. Wasarion's
  rule of 6 Dec: the mod is built in the CK, the kit only helps around it.
- No work in the CK that he can't see or undo: the CK is in front, saves come at known points, and
  nothing runs without the lock.
- No Main-Quest-only tool: any of our mods can use it for any interior.

## Approaches considered

1. **The CK places the pieces** (`mpm ck`'s `place`, which drags a piece into the cell and types its
   position and turn). Slower, about 10 seconds a piece (not timed yet), but every record is the CK's.
   **Chosen by Wasarion on 21 Dec.**
2. The kit writes the placed pieces as Spriggit text and builds the plugin with `spriggit to-plugin`.
   Fast, but it is the text-to-plugin way he stopped on 6 Dec.
3. Copy whole vanilla rooms between cells with the CK's copy and paste. Still possible for a room that
   fits the sketch (plan t49, question 1), done by hand in the CK. The layout can list it as pieces too.

## What we learnt from the vanilla cells (21 Dec)

- 2,394 placed hall and room pieces in Skyrim.esm. Turns are almost all whole quarters (0, 90, 180, 270);
  a few rooms use 45°.
- Positions are not on one grid for the whole game, but pieces join at their kit's size: large rooms at
  768 units, small rooms at 512, half pieces at 256, big halls at 768. For example a `DweRmLgCorIn01`
  and a `DweRmLgWall01` stand 768 apart 63 times.
- Each piece's size is in its record's Object Bounds, for example `DweHallBg1way01`: 704 by 768, 480 high.
- All of this is in `builds/vanilla-reference/spriggit/Skyrim.esm` (Statics and Cells), which is on the
  PC only and never committed.

## The design

### The layout file

Plain text, one piece per line, `#` starts a comment. It lives with the mod, for example
`main-quest/source/layouts/kagr-bthar.txt` in moth-priest-mods. A sketch of the lines (the exact words are
left to the builder):

```
plugin Moth Priest - Main Quest.esp
cell MPM_KagrBthar01
prefix MPM_KB_
budget 1200

entry     DweHallBg1way01      at 0, 0, 0   turn 0
hall2     DweHallBg1way01      next to entry, north
corner    DweHallBg2way01      next to hall2, north   turn 90
plinth    DweScrollPlinth01    at 1520, 2304, 0   turn 270
```

- Each piece has a short name of its own. **In the plugin it becomes the piece's editor ID**, with the
  layout's prefix (`prefix MPM_KB_` gives `MPM_KB_hall2`). Vanilla kit pieces have none, so this is a
  deliberate break of "like vanilla" (rule 5): without a name the tool can't tell two `DweHallBg1way01`
  apart once one has moved, and form IDs change when the plugin is compacted. An editor ID costs no
  record. *(Claude's call.)*
- `next to A, side` uses the vanilla join between those two pieces. If vanilla has several, `check` lists
  them and the line picks one; if vanilla has none, the line must give `at`.
- Positions in game units, turns in degrees, as the CK's Reference window shows them. **A turn is always
  the piece's turn in the cell**, also on a `next to` line. *(Claude's call.)*
- **Joins are stored in the first piece's own frame** (offset x, y, z and the turn between them), so
  `next to` works when the first piece is itself turned. A `next to` line with a turn picks the vanilla
  join that gives that turn; `check` refuses a turn no vanilla join of that pair and side gives. Strict,
  because a near miss is the gap into the void. *(Claude's call.)*
- **Height is part of a join** (vanilla's offset includes z), so ramps and stairs join like any piece. Sides
  are north, east, south and west of the first piece as it stands; a join that also climbs keeps its z.
  The picture draws one drawing per level (pieces grouped by their height). *(Claude's call.)*
- `plugin` names the plugin (one of ours). `budget` is the most records this layout may use; `check` and
  `place` refuse when the layout is over its budget, or when the pieces don't fit in the plugin's free
  records (`plugin.light_room`), whichever is smaller. A plugin that isn't light has no free-records
  limit, only the budget. *(Claude's call.)*

### The joins

`mpm layout joins <piece>` lists how vanilla places other pieces next to this one: the other piece, the
side, the distance, the turn, and how often vanilla does it. It is read from the vanilla Cells text once
and kept in the build folder (like `mpm find`'s index), rebuilt when the vanilla text changes.

### Placing

- `mpm layout place <layout>` takes the lock, needs the CK open on our plugin with the layout's cell
  open (`mpm ck --start`), and places the pieces in the layout's order.
- **Before it starts it refuses** when the pieces don't fit in the plugin's free records. Compacting first
  (plan t49) is Wasarion's step, not the tool's.
- It **saves every 25 pieces** and at the end, and stops at the first error with what was placed so far.
- **The layout file is the master** (Wasarion, 21 Dec). Every change to the ruin's pieces goes into the
  layout first; a hand nudge in the CK is undone by the next `place` unless it is written into the layout.
  So `place` brings the cell in line with the layout, matching pieces by their editor ID:
  - a piece of the layout that isn't in the cell is **placed**;
  - one that stands elsewhere, or turned otherwise, is **moved back** (`mpm ck`'s `move`);
  - one that stands where it should is left alone, so a run can go on after a stop;
  - a piece with our prefix that the layout no longer has is **only reported**: deleting stays a hand step
    in the CK. *(Claude's call: the tool never deletes.)*
  It reads where the pieces stand from the saved plugin's Spriggit text, as `compare` does.
- Read-only by default: without `--apply` it prints what it would place and where.
- After it: `ck-done`, as after every CK session.

### Checks

`check` and `compare` give a plain list and an exit code like `release --check` (0 fine, 1 problems).
**The studio and the corner window** show the last `compare` (pieces in place, missing, moved) in the last
PR, as each new kit feature does. *(Claude's call.)*

## Constraints

- Python with its standard library only. The picture is SVG written by hand.
- `mpm ck` drives the real CK through AgentCreationKit (IronAdamant, MIT), as now. Its `place` and `move` are
  used as they are (each piece gets an editor ID).
- Tests in `tests/` for everything that can run without the CK: reading the layout, learning the joins
  from a small made-up vanilla text, the positions worked out, `check`, the picture, `compare`, and
  `place` with a stand-in CK (as `tests/test_ck.py` does).
- **The first live step is a try-out:** place five pieces in a test cell and time it, before the whole
  ruin. If it is much slower than 10 seconds a piece, we stop and talk.
- One PR per part (layout and joins; check and picture; place; compare), each with its own review.

## Decided after the builder check (21 Dec)

The layout is the master (Wasarion). Claude's calls, marked above: turns are in the cell and must match a
vanilla join; joins keep their height; one drawing per level; `plugin`, `prefix` and `budget` lines; each
piece gets an editor ID; the tool never deletes; the studio and corner window show the last `compare`.

## Left to the builder

- The exact words of the layout file, and how a side is named (north/east/south/west, or the piece's
  own ends).
- How the joins are matched when vanilla has the same pair at several distances.
- How the picture draws a piece (its bounds turned, with its name).
- How `compare` decides that a piece "stands in its place" (a few units of leeway for the CK's rounding).
