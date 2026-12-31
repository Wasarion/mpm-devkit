"""What `mpm layout write` does: the layout's changes written into our plugin through its text (Spriggit).

For the many small things of a room, which the Creation Kit takes about 14 seconds each to place. The CK stays the
one that makes everything else, and it opens the plugin afterwards for the navmesh, so it checks the result too.

The plugin is turned into text, what stands in the cell is read from that (the repo's own text may be older), only the
pieces that differ from the layout are changed (mpm/layout_text.py), and the text is turned
back into a new plugin, all in a scratch folder. That plugin is then read back and must be exactly the old one
plus those changes: the same text in every other file, the same header, the new records and no others.
Only then does the command replace anything.
"""
import os
import shutil

from . import layout_place, layout_text, plugin, spriggit


class Failed(Exception):
    """The new plugin isn't what it should be. Nothing was replaced."""


def _texts(folder: str) -> dict:
    found = {}
    for top, _, names in os.walk(folder):
        for n in names:
            path = os.path.join(top, n)
            with open(path, "rb") as f:
                found[os.path.relpath(path, folder).replace(os.sep, "/")] = f.read().replace(b"\r\n", b"\n")
    return found


def build(exe: str, path: str, cell: str, prefix: str, spots: list, forms: dict, lights: dict, work: str) -> tuple:
    """(the new plugin or "" when nothing differs, its text folder, the Steps that changed something), in work and checked.
    path: our plugin now; forms and lights: base editor ID -> form ID, and -> a light's own (radius, fade)."""
    name = os.path.basename(path)
    before, after = os.path.join(work, "before", name), os.path.join(work, "after", name)
    made = os.path.join(work, "made", name)
    with open(path, "rb") as f:
        old = plugin.read(f.read())
    spriggit.to_text(exe, path, before)
    was = _texts(before)
    file = layout_text.cell_file(before, cell)
    if not file:
        raise layout_text.CantWrite(f"{name} has no cell {cell}")
    with open(file, encoding="utf-8", newline="") as f:
        text = f.read()
    todo = [s for s in layout_place.steps(spots, prefix, layout_text.standing(text), lights, forms)[0] if s.do != "keep"]
    if not todo:
        return "", before, []
    new, added = layout_text.changed(text.replace("\r\n", "\n"), name, todo, forms, plugin.free_ids(old))
    with open(file, "w", encoding="utf-8", newline="") as f:
        f.write(new.replace("\n", "\r\n") if "\r\n" in text else new)
    os.makedirs(os.path.dirname(made), exist_ok=True)
    spriggit.to_plugin(exe, before, made)
    with open(made, "rb") as f:
        data = f.read()
    data = plugin.with_next_id(data, plugin.wanted_next_id(plugin.read(data)))
    with open(made, "wb") as f:
        f.write(data)
    spriggit.to_text(exe, made, after)
    _same_but_for(old, plugin.read(data), [int(i, 16) for i in added])
    rel = os.path.relpath(file, before).replace(os.sep, "/")
    now = _texts(after)
    others = sorted(k for k in was.keys() | now.keys() if k != rel and was.get(k) != now.get(k))
    if others:
        raise Failed(f"{len(others)} other file(s) of its text changed too: {', '.join(others[:5])}")
    _cell_is_right(text, now.get(rel, b"").decode("utf-8"), todo, forms)
    return made, after, todo


def replace_both(made: str, targets: list, backups: str) -> None:
    """Puts the new plugin in every place, or in none: when one can't be replaced, those done are put back."""
    os.makedirs(backups, exist_ok=True)
    kept = []
    for n, target in enumerate(targets):
        kept.append(os.path.join(backups, *(["2"] if n else []), os.path.basename(target)))
        os.makedirs(os.path.dirname(kept[-1]), exist_ok=True)
        shutil.copy2(target, kept[-1])
    done = []
    try:
        for target in targets:
            shutil.copy2(made, target + ".mpm-new")
        for target, old in zip(targets, kept):
            os.replace(target + ".mpm-new", target)
            done.append((target, old))
    except OSError as e:
        for target, old in done:
            shutil.copy2(old, target)
        raise Failed(f"{e}. Nothing was replaced (the plugins are as they were).")
    finally:
        for target in targets:
            if os.path.exists(target + ".mpm-new"):
                os.remove(target + ".mpm-new")


def keep_text(made: str, folder: str) -> None:
    """Makes the repo's text folder the same as the new plugin's, writing only the files that differ."""
    new, old = _texts(made), _texts(folder)
    for rel in old.keys() - new.keys():
        os.remove(os.path.join(folder, *rel.split("/")))
    for rel, data in new.items():
        if old.get(rel) != data:
            target = os.path.join(folder, *rel.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(made, *rel.split("/")), target)
    drop_empty_folders(folder)


def drop_empty_folders(folder: str) -> None:
    """Spriggit can't read a text with an empty folder in it (what is left of a record that was renamed or deleted),
    and git doesn't show one."""
    for top, _, _ in os.walk(folder, topdown=False):
        if top != folder and not os.listdir(top):
            os.rmdir(top)


def _same_but_for(old, new, added: list) -> None:
    for what in ("master", "light", "masters", "overrides", "new_navmeshes", "navmesh_index", "interior_doors"):
        if getattr(old, what) != getattr(new, what):
            raise Failed(f"the plugin's {what.replace('_', ' ')} changed")
    if round(old.version, 2) != round(new.version, 2):
        raise Failed(f"the header's version changed from {old.version:.2f} to {new.version:.2f}")
    if sorted(new.own_ids) != sorted(old.own_ids + added):
        raise Failed("the plugin's records aren't the old ones and the new pieces")


def _cell_is_right(old: str, new: str, todo: list, forms: dict) -> None:
    """Every piece asked for stands where it should, and every other line of the cell is as it was."""
    asked = {s.edid.lower() for s in todo}
    if _others(old, asked) != _others(new, asked):
        raise Failed("something else in the cell changed too")
    now = {s.edid.lower(): s for s in layout_text.standing(new)}
    for step in todo:
        there = now.get(step.edid.lower())
        if there is None or there.base != forms[step.base] or not layout_place.as_it_should(there, step):
            raise Failed(f"{step.edid} isn't what or where it should be in the new plugin")


def _others(text: str, asked: set) -> list:
    lines = text.splitlines()
    for a, b in reversed(list(layout_text._blocks(lines))):
        if layout_text.read_block(lines[a:b]).edid.lower() in asked:
            del lines[a:b]
    return lines
