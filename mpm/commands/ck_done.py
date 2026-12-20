"""mpm ck-done <mod> [--from "[WIP] ..."] [--force] [--keep-scripts]

Everything that comes after saving in the Creation Kit, in the right order, with one short report:
0. before anything: a light plugin with new records outside its range means Compact Active File Form IDs was forgotten
   (the CK numbered them like 0x5E82). Then it stops, says how to compact, and changes nothing;
   then the fragment scripts (TIF_, QF_, SF_, PF_...) the plugin names that the CK wrote into the mod "ck_output"
   instead of the [WIP] mod (it does so after compacting, which renames them) are copied into the [WIP] mod;
1. next-id: the plugin header's next object ID, which the CK resets when it saves;
2. pull: the CK's work from the [WIP] mod in MO2 into the repo;
3. compile: each script that changed is compiled again, which takes the paths and names the CK wrote out of it;
4. spriggit save: the plugin as text;
5. deploy: the compiled scripts back into MO2, so the game has what the repo has;
6. release --check;
7. what changed: each record that is new, changed or gone since the last commit, the game's own records apart.
   Every save of the CK also rewrites records nobody touched (lists in another order, noise in unused bits): those are
   only counted.
It stops at the first step that fails and shows everything that step said. Nothing is committed.

The scripts' source in the repo is never lost: when one has changes that aren't committed and MO2 has another
version, it stops before it changes anything (--force goes on). The plugin and its text are replaced: the CK's is
the newest.
Exit codes: 0 done, 1 a step failed or the check found an error, 2 refused (nothing was changed).
"""
import argparse
import contextlib
import io
import os
import re
import shutil

from .. import mo2sync, plugin, release
from . import compile as compile_command
from . import deploy, next_id, pull, spriggit
from . import release as release_command

NAME = "ck-done"
HELP = "after saving in the Creation Kit: next-id, pull, compile, spriggit save, deploy and release --check, in one go"
MOST = 40       # records shown in each list
CK_OUTPUT = "ck_output"     # the MO2 mod the CK writes its compiled fragments and FaceGen into
FRAGMENT = re.compile(r"^(TIF|QF|SF|PF|PRKF|SCEN)_\w+$", re.I)    # the names the CK gives its fragment scripts


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    p.add_argument("--from", dest="source", metavar="MO2_MOD", help="the MO2 mod the CK saved in (default: the one in Mod Dev with its plugin)")
    p.add_argument("--force", action="store_true", help="also replace scripts in the repo with changes that aren't committed")


REWRITTEN = "rewritten"     # by the CK, with nothing changed in it


class Stopped(Exception):
    pass


def _step(title: str, command, cfg, **options) -> str:
    """Runs another command quietly. What it said is shown only when it fails."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = command.run(argparse.Namespace(**options), cfg)
    text = said.getvalue()
    if code:
        print(f"  {title}: stopped\n{text.rstrip()}")
        raise Stopped(title)
    print(f"  {title}: done")
    return text


def not_compacted(path: str) -> str:
    """What to do, when a light plugin has new records outside its range: the CK wasn't told to compact."""
    try:
        with open(path, "rb") as f:
            info = plugin.read(f.read())
    except (OSError, ValueError):
        return ""
    first, last = plugin.light_range(info)
    outside = sorted(i for i in info.own_ids if not first <= i <= last)
    if not info.light or not outside:
        return ""
    shown = ", ".join(f"0x{i:X}" for i in outside[:5]) + (" ..." if len(outside) > 5 else "")
    return (f"{os.path.basename(path)} has {len(outside)} new record(s) outside the light range ({shown}): the form IDs "
            "weren't compacted. Open the CK on the plugin again, File > Compact Active File Form IDs (yes), close its Done "
            "box, File > Save, close the CK, and run ck-done again (it brings the renamed fragment scripts along).")


def _script_names(folder: str) -> dict:
    """{lowercase name: (.psc path, .pex path or None)} of the fragment scripts in an MO2 mod."""
    found = {}
    sources = os.path.join(folder, "Source", "Scripts")
    for n in sorted(os.listdir(sources)) if os.path.isdir(sources) else []:
        name, ext = os.path.splitext(n)
        if ext.lower() == ".psc" and FRAGMENT.match(name):
            pex = os.path.join(folder, "Scripts", name + ".pex")
            found[name.lower()] = (os.path.join(sources, n), pex if os.path.isfile(pex) else None)
    return found


def fragments_from_ck_output(m, source: str, plugins: list) -> list:
    """Copies into the [WIP] mod each fragment script that the plugin names, that is in ck_output and that the [WIP] mod
    has not (or has older). Returns their names."""
    output, wip = m.mod_dir(CK_OUTPUT), m.mod_dir(source)
    if not os.path.isdir(output):
        return []
    named = b""
    for name in plugins:
        path = os.path.join(wip, name)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                named += f.read().lower()
    copied = []
    for key, (psc, pex) in _script_names(output).items():
        if key.encode("ascii", "replace") not in named:
            continue
        for path, part in ((psc, ("Source", "Scripts")), (pex, ("Scripts",))):
            if path is None:
                continue
            target = os.path.join(wip, *part, os.path.basename(path))
            if not os.path.isfile(target) or os.path.getmtime(target) < os.path.getmtime(path):
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copy2(path, target)
                if path == psc:
                    copied.append(os.path.splitext(os.path.basename(psc))[0])
    return copied


def unused_fragments(folder: str, plugins: list) -> list:
    """The fragment scripts in the repo that the plugin doesn't name any more (renamed by compacting): to delete."""
    named = b""
    for name in plugins:
        path = os.path.join(folder, "mod", name)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                named += f.read().lower()
    return [os.path.splitext(os.path.basename(psc))[0] for key, (psc, _) in _script_names(os.path.join(folder, "mod")).items()
            if key.encode("ascii", "replace") not in named]


def changed_scripts(folder: str, items) -> list:
    """The .psc of each script that came in new or changed, or whose .pex did."""
    sources = os.path.join(folder, "mod", "Source", "Scripts")
    names = {os.path.splitext(os.path.basename(i.rel))[0].lower() for i in items
             if i.action in ("copy", "replace") and i.rel.lower().endswith((".psc", ".pex"))}
    return [os.path.join(sources, n) for n in (sorted(os.listdir(sources)) if os.path.isdir(sources) else [])
            if n.lower().endswith(".psc") and n[:-4].lower() in names]


SHUFFLED = re.compile(r"^( *)(Regions|LocationRefTypeReferencesStatic):$")
CELL_FLAGS = re.compile(r"^( +Flags: )(\d+)$")


def settled(text: str) -> list:
    """A record's text without what the CK changes on every save (seen 20 Dec 2026, saving with nothing changed): the
    order of a cell's regions and of a location's references, and the bits of a cell's land flags that mean nothing (only
    the lowest four hide a quarter of the land). The order of other lists, like conditions, does mean something."""
    lines, out, i = text.splitlines(), [], 0
    while i < len(lines):
        line, i = lines[i], i + 1
        flags = CELL_FLAGS.match(line)
        if flags and out and out[-1].strip().startswith(("Grid:", "Point: ")):
            line = flags.group(1) + str(int(flags.group(2)) & 0xF)
        out.append(line)
        head = SHUFFLED.match(line)
        if head:
            entries = []
            while i < len(lines) and lines[i].startswith((head.group(1) + "- ", head.group(1) + "  ")):
                if lines[i].startswith(head.group(1) + "- "):
                    entries.append([])
                entries[-1].append(lines[i])
                i += 1
            out.extend(line for entry in sorted(entries) for line in entry)
    return out


def _only_rewritten(repo: str, path: str) -> bool:
    old = release.run_git(repo, "show", f"HEAD:{path}")
    if old is None:
        return False
    with open(os.path.join(repo, *path.split("/")), encoding="utf-8") as f:
        return settled(old.decode("utf-8", "replace")) == settled(f.read())


def records_changed(repo: str, mod: str, plugins: list) -> list:
    """(new/changed/gone, the record as its file is called, is it our own?) since the last commit, from git."""
    base = f"{mod}/source/spriggit/"
    out = release.run_git(repo, "-c", "core.quotepath=off", "status", "--porcelain", "--no-renames",
                          "--untracked-files=all", "--", base) or b""
    found = []
    for line in out.decode("utf-8", "replace").splitlines():
        code, path = line[:2], line[3:].strip('"')
        rel = path.split("/source/spriggit/", 1)[-1].split("/", 1)[-1]
        if not rel.endswith(".yaml") or rel == "RecordData.yaml" or rel.endswith("GroupRecordData.yaml"):
            continue
        rel = rel[:-len("/RecordData.yaml")] if rel.endswith("/RecordData.yaml") else rel[:-len(".yaml")]
        word = "new" if code in ("??", "A ", "AM") else "gone" if "D" in code else "changed"
        if word == "changed" and _only_rewritten(repo, path):
            word = REWRITTEN
        ours = any(rel.lower().endswith("_" + p.lower()) for p in plugins)
        found.append((word, rel, ours))
    return sorted(found)


def report(changes: list) -> None:
    rewritten = sum(1 for word, _, _ in changes if word == REWRITTEN)
    changes = [c for c in changes if c[0] != REWRITTEN]
    for ours, title in ((True, "Our records"), (False, "The game's own records (check that each one is meant)")):
        these = [(word, rel) for word, rel, mine in changes if mine == ours]
        if these:
            print(f"{title}: " + ", ".join(f"{sum(1 for w, _ in these if w == word)} {word}" for word in ("new", "changed", "gone")
                                             if any(w == word for w, _ in these)))
            for word, rel in these[:MOST]:
                print(f"  {word:<8} {rel}")
            if len(these) > MOST:
                print(f"  ... and {len(these) - MOST} more (git status)")
    if not changes:
        print("No record changed since the last commit.")
    if rewritten:
        print(f"{rewritten} more record(s) only look different: the CK writes some lists in another order on every save.")


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        folder = os.path.join(repo, mod)
        why = mo2sync.blocker(mo2sync.GAME_OR_CK)
        if why:
            raise mo2sync.Refused(why)
        m = mo2sync.instance_mo2(cfg)
        plugins = mo2sync.plugins_of(os.path.join(folder, "mod"))
        source = mo2sync.pick_target(m, plugins, args.source or cfg.mo2_mods.get(mod))
        for name in plugins:
            why = not_compacted(os.path.join(m.mod_dir(source), name))
            if why:
                raise mo2sync.Refused(why)
        items = mo2sync.pull_plan(repo, mod, m.mod_dir(source))
        dirty = [i.rel for i in items if i.action == "replace" and i.rel.lower().endswith(".psc") and mo2sync._uncommitted(repo, i.dst)]
        if dirty and not args.force:
            raise mo2sync.Refused("these scripts have changes in the repo that aren't committed, and MO2 has another version: "
                                  + ", ".join(dirty) + ". Commit or deploy them first, or --force to take MO2's.")
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    print(f"{mod}: the Creation Kit's work from {source}")
    brought = fragments_from_ck_output(m, source, plugins)
    if brought:
        print(f"  {len(brought)} fragment script(s) from {CK_OUTPUT} into {source}: {', '.join(brought)}")
        items = mo2sync.pull_plan(repo, mod, m.mod_dir(source))
        dirty = [i.rel for i in items if i.action == "replace" and i.rel.lower().endswith(".psc") and mo2sync._uncommitted(repo, i.dst)]
        if dirty and not args.force:
            print("Refused: these scripts have changes in the repo that aren't committed, and the CK made another version: "
                  + ", ".join(dirty) + ". Commit them first, or --force to take the CK's.")
            return 2
    try:
        for name in plugins:
            path = os.path.join(m.mod_dir(source), name)
            if os.path.isfile(path):
                _step(f"next-id {name}", next_id, cfg, plugin=path, apply=True, out=None, force=False)
        _step("pull", pull, cfg, mod=folder, source=source, apply=True, force=True)
        scripts = changed_scripts(folder, items)     # after pull: a new script is only in the repo from now on
        if scripts:
            _step(f"compile {len(scripts)} script(s)", compile_command, cfg, sources=scripts, force=True,
                  out=os.path.join(folder, "mod", "Scripts"))
        _step("spriggit save", spriggit, cfg, action="save", mod=folder, force=True)
        _step("deploy", deploy, cfg, mod=folder, to=source, apply=True, force=True, prune=False)
        check = _step("release --check", release_command, cfg, mod=folder, check=True, version=None, out=None, force=False)
    except Stopped as e:
        print(f"Stopped at {e}. Fix that, then run it again: the steps before it are done and do no harm twice.")
        return 1
    print("\n".join(line for line in check.splitlines() if "WARNING" in line or "error(s)" in line))
    report(records_changed(repo, mod, plugins))
    unused = unused_fragments(folder, plugins)
    if unused:
        print(f"The plugin doesn't name these fragment scripts any more (renamed when compacting?): {', '.join(unused)}. "
              "Delete their .psc and .pex from the repo and from MO2 if they are old names.")
    print("Nothing is committed: look at the list above, then commit.")
    return 0
