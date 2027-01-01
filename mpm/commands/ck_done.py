"""mpm ck-done <mod> [--from "[WIP] ..."] [--force] [--keep-scripts]

Everything that comes after saving in the Creation Kit, in the right order, with one short report:
0. before anything: a light plugin with new records outside its range means Compact Active File Form IDs was forgotten
   (the CK numbered them like 0x5E82). Then it stops, says how to compact, and changes nothing;
   then the fragment scripts (TIF_, QF_, SF_, PF_...) the plugin names that the CK wrote into the mod "ck_output"
   instead of the [WIP] mod (it does so after compacting, which renames them) are copied into the [WIP] mod;
1. next-id: the plugin header's next object ID, which the CK resets when it saves;
2. pull: the CK's work from the [WIP] mod in MO2 into the repo. What is newer in the repo stays (a script committed
   since the last deploy, say), and goes to MO2 in step 5; both kinds are named;
3. compile: each script that changed is compiled again, which takes the paths and names the CK wrote out of it. So is
   each one whose .pex is missing, still has those names in it, or is older than the .psc (a compile that failed, or a
   .psc committed without its .pex). Not one whose .pex mod.json's "leave_out" lists;
4. spriggit save: the plugin as text;
5. deploy: the compiled scripts back into MO2, so the game has what the repo has;
6. the script tests (when the mod has them and Papyrus Analyzer is set), and release --check;
7. what changed: each record that is new, changed or gone since the last commit, the game's own records apart.
   Every save of the CK also rewrites records nobody touched (lists in another order, noise in unused bits): those are
   only counted.
It stops at the first step that fails and shows everything that step said. Nothing is committed.

Work in the repo is never lost. It stops before it changes anything when the plugin in MO2 is an older one than the
repo's (deploy first), or when both sides have changes the other never had: a script changed in the repo and in MO2, or
a plugin the CK worked on while the repo's got newer. --force then takes MO2's; --keep-scripts keeps the repo's files
(never the plugin) and gives them to MO2. What is replaced and isn't in git is copied to the backups first, and it says
where. How it knows which is newer: mpm/mo2sync.py.
Exit codes: 0 done, 1 a step failed or the check found an error, 2 refused (nothing was changed).
"""
import argparse
import contextlib
import io
import os
import re
import shutil

from .. import mo2sync, pex, plugin, release
from . import compile as compile_command
from . import deploy, next_id, pull, spriggit
from . import release as release_command
from . import script_test

NAME = "ck-done"
HELP = "after saving in the Creation Kit: next-id, pull, compile, spriggit save, deploy, the script tests and release --check, in one go"
MOST = 40       # records shown in each list
CK_OUTPUT = "ck_output"     # the MO2 mod the CK writes its compiled fragments and FaceGen into
FRAGMENT = re.compile(r"^(TIF|QF|SF|PF|PRKF|SCEN)_\w+$", re.I)    # the names the CK gives its fragment scripts


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    p.add_argument("--from", dest="source", metavar="MO2_MOD", help="the MO2 mod the CK saved in (default: the one in Mod Dev with its plugin)")
    p.add_argument("--force", action="store_true", help="when both the repo and MO2 have changes: take MO2's (what isn't committed is backed up)")
    p.add_argument("--keep-scripts", action="store_true", help="when both have changes: keep the repo's files (never the plugin), and give "
                                                                "them to MO2 (its own are backed up)")


TAKEN = ("copy", "replace", "both_changed")     # pull's words for a file that came from MO2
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


def _uncommitted_in(repo: str, folder: str) -> set:
    """The files in this folder that aren't committed as they are (their paths in the repo, in lower case)."""
    out = release.run_git(repo, "-c", "core.quotepath=off", "status", "--porcelain", "--no-renames", "--untracked-files=all",
                          "--", os.path.relpath(folder, repo)) or b""
    return {line[3:].strip('"').lower() for line in out.decode("utf-8", "replace").splitlines()}


def _last_commits(repo: str, folder: str) -> dict:
    """{a file of this mod's scripts, its path in the repo in lower case: how many commits ago it last changed, 0 = the
    newest}. A merge counts only for a file it changed itself (a conflict that was put right there)."""
    mod = os.path.relpath(folder, repo).replace(os.sep, "/")
    out = release.run_git(repo, "-c", "core.quotepath=off", "log", "HEAD", "--topo-order", "-c", "--format=%x00", "--name-only",
                          "--no-renames", "--", f":(icase){mod}/mod/Source/Scripts", f":(icase){mod}/mod/Scripts") or b""
    found = {}
    for ago, commit in enumerate(out.decode("utf-8", "replace").split("\0")[1:]):
        for path in commit.splitlines():
            if path:
                found.setdefault(path.strip('"').lower(), ago)
    return found


def _pex_is_right(psc: str, compiled: str, psc_changed: bool, pex_changed: bool, committed_later: bool) -> bool:
    """Is this script's .pex there, without the PC's names in it, and made from the .psc as it is now? File dates say
    nothing after a checkout, so they only count for files that were changed since the last commit. committed_later: the
    .psc's last commit came after the .pex's."""
    if not os.path.isfile(compiled):
        return False
    try:
        with open(compiled, "rb") as f:
            if pex.problems(pex.read(f.read())):
                return False
    except ValueError:
        return False
    if not psc_changed:
        return pex_changed or not committed_later
    return pex_changed and os.path.getmtime(compiled) >= os.path.getmtime(psc)


def scripts_to_compile(repo: str, folder: str, items) -> list:
    """The .psc of each script that came in new or changed, or whose .pex did or isn't right (after a compile that failed).
    Not when mod.json leaves its .pex out: the repo doesn't want that one."""
    sources = os.path.join(folder, "mod", "Source", "Scripts")
    names = {os.path.splitext(os.path.basename(i.rel))[0].lower() for i in items
             if i.action in TAKEN and i.rel.lower().endswith((".psc", ".pex"))}
    changed, base = _uncommitted_in(repo, os.path.join(folder, "mod")), f"{os.path.basename(folder)}/mod/".lower()
    ago, not_wanted, found = _last_commits(repo, folder), mo2sync.pull_leave_out(folder), []
    for n in sorted(os.listdir(sources)) if os.path.isdir(sources) else []:
        name, ext = os.path.splitext(n)
        psc, compiled = os.path.join(sources, n), os.path.join(folder, "mod", "Scripts", name + ".pex")
        if ext.lower() != ".psc" or mo2sync.left_out(f"Scripts/{name}.pex", not_wanted):
            continue
        psc_path, pex_path = f"{base}source/scripts/{n}".lower(), f"{base}scripts/{name}.pex".lower()
        if name.lower() in names or not _pex_is_right(psc, compiled, psc_path in changed, pex_path in changed,
                                                      ago.get(psc_path, 0) < ago.get(pex_path, 0)):
            found.append(psc)
    return found


def stops(repo: str, mod: str, items: list) -> str:
    """Why ck-done can't take MO2's files, or "". A .pex never stops it (it is made again from its .psc), and neither does a
    plugin that is only not committed: that is the last round in the CK, and it is backed up."""
    lost = [i for i in mo2sync.would_be_lost(repo, items) if not i.rel.lower().endswith(".pex")
            and (i.action == "both_changed" or i.rel.lower().endswith(".psc"))]
    why = mo2sync.what_stops(repo, mod, lost, f"ck-done {mod}")
    return why and why + f" To look closer: py mpm.py pull {mod}."


def say_what_came(items: list) -> None:
    """The files that came from MO2, and those where the repo's stayed. (Each .pex goes with its .psc.)"""
    kept = "kept the repo's, "
    for title, wanted in (("from MO2", lambda i: i.action in TAKEN),
                          (kept + "MO2's was older", lambda i: i.action == "older_in_mo2" and i.earlier),
                          (kept + "MO2 had another version, from another branch or worktree", lambda i: i.action == "older_in_mo2" and not i.earlier),
                          (kept + "both had changes", lambda i: i.action == "kept_in_repo")):
        these = [i.rel for i in items if wanted(i) and not i.rel.lower().endswith(".pex")]
        if these:
            print(f"    {title}: {', '.join(these[:MOST])}" + (f" and {len(these) - MOST} more" if len(these) > MOST else ""))


def say_backups(said: str) -> None:
    """Where a step put the files it replaced (pull and deploy say so themselves)."""
    for line in said.splitlines():
        if " kept in " in line:
            print(f"    {line}")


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
        record = mo2sync.record_file(cfg, m.mod_dir(source))

        def plan():
            found = mo2sync.pull_plan(repo, mod, m.mod_dir(source), record)
            return mo2sync.keep_the_repos(repo, found) if args.keep_scripts else found
        items = plan()
        why = mo2sync.older_plugin(repo, mod, items) or ("" if args.force else stops(repo, mod, items))
        if why:
            raise mo2sync.Refused(why)
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    print(f"{mod}: the Creation Kit's work from {source}")
    brought = fragments_from_ck_output(m, source, plugins)
    if brought:
        print(f"  {len(brought)} fragment script(s) from {CK_OUTPUT} into {source}: {', '.join(brought)}")
        items = plan()
        why = "" if args.force else stops(repo, mod, items)
        if why:
            print(f"Refused: {why}")
            return 2
    try:
        for name in plugins:
            path = os.path.join(m.mod_dir(source), name)
            if os.path.isfile(path):
                _step(f"next-id {name}", next_id, cfg, plugin=path, apply=True, free=None, out=None, force=False)
        pulled = _step("pull", pull, cfg, mod=folder, source=source, apply=True, force=True, keep_newer=True,
                       keep_scripts=args.keep_scripts)
        say_backups(pulled)
        say_what_came(items)
        scripts = scripts_to_compile(repo, folder, items)     # after pull: a new script is only in the repo from now on
        if scripts:
            _step(f"compile {len(scripts)} script(s)", compile_command, cfg, sources=scripts, force=True,
                  out=os.path.join(folder, "mod", "Scripts"))
        _step("spriggit save", spriggit, cfg, action="save", mod=folder, force=True)
        say_backups(_step("deploy", deploy, cfg, mod=folder, to=source, apply=True, force=True, force_plugin=False, prune=False))
        if script_test.has_tests(folder) and cfg.papyrus_analyzer:
            said = _step("script tests", script_test, cfg, mod=folder, only="", all=False)
            print("".join(f"    {line}\n" for line in said.splitlines() if "WARNING" in line), end="")
        elif script_test.has_tests(folder):
            print("  script tests: skipped, Papyrus Analyzer isn't set (see mpm doctor)")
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
