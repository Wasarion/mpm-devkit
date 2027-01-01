"""mpm text-done <mod> [--to "[WIP] ..."] [--repo-only] [--no-voices] [--force]

Everything that comes after editing a plugin's text (<mod>/source/spriggit/<plugin>/), in the right order, with one
short report. It is the counterpart of ck-done, which does the same after saving in the Creation Kit:
1. compile: each script whose .pex is missing or older than its .psc (as ck-done does);
2. build: the plugin again from its text, in a scratch folder, with the right next object ID. It is turned back into
   text to see what it really holds. Spriggit leaves out a line it doesn't know and says nothing: then this stops, with
   nothing replaced, and names the lines (--drop-lines goes on). Else the plugin and its text are replaced in the repo;
3. deploy: into the [WIP] mod in MO2;
4. voices: a stand-in for each line that has no recording, and the game's voice files that are missing or older;
5. lint, the script tests (when the mod has them), dialogue check (when it has dialogue/*.md) and release --check: they
   are read only, so all of them run, also when one finds a problem;
6. what changed: each record that is new, changed or gone since the last commit.
It stops at the first of steps 1 to 4 that fails and shows everything that step said. Nothing is committed.

--repo-only does nothing in MO2 (no steps 3 and 4), so it also works while somebody plays. Without it the game and the
Creation Kit must be closed.
It refuses, before it changes anything, when the plugin has work its text doesn't know (a CK session that was pulled, say;
mpm/pairs.py), because building it from the text would lose that. --force builds all the same (the plugin is kept in the
backups). It also refuses when MO2 has work the repo doesn't.
Exit codes: 0 done, 1 a step failed or a check found a problem, 2 refused.
"""
import argparse
import contextlib
import fnmatch
import io
import os
import re
import shutil
import tempfile
import time
from collections import Counter

from .. import build as build_folders
from .. import ingame, layout_write, mo2sync, pairs, plugin, release, touched
from .. import spriggit as spriggit_program
from . import compile as compile_command
from . import deploy, dialogue, lint, stand_in, voice
from . import release as release_command
from . import script_test
from .ck_done import MOST, Stopped, _step, _uncommitted_in, records_changed, report, say_backups, scripts_to_compile

NAME = "text-done"
HELP = "after editing a plugin's text: compile, build the plugin, deploy, voices and all checks, in one go"


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    p.add_argument("--to", metavar="MO2_MOD", help="the MO2 mod to deploy into (default: the one in Mod Dev with its plugin)")
    p.add_argument("--repo-only", action="store_true", help="leave MO2 alone: no deploy, no voices (works while the game runs)")
    p.add_argument("--no-voices", action="store_true", help="leave the voice files as they are")
    p.add_argument("--drop-lines", action="store_true", help="go on when Spriggit leaves out lines of the text (they are named)")
    p.add_argument("--force", action="store_true", help="build from the text also when the plugin has work the text doesn't know (it's backed up)")


def _plugins(cfg, folder: str) -> list:
    """The mod's plugins that have text, checked: ours, and each with its text."""
    names = mo2sync.plugins_of(os.path.join(folder, "mod"))
    if not names:
        raise mo2sync.Refused(f"{os.path.basename(folder)} has no plugin in the repo ({os.path.join(folder, 'mod')}).")
    for name in names:
        if not any(fnmatch.fnmatch(name.lower(), p.lower()) for p in cfg.own_plugins):
            raise mo2sync.Refused(f"'{name}' isn't one of our plugins (own_plugins: {', '.join(cfg.own_plugins)}).")
        if not os.path.isfile(os.path.join(_text(folder, name), "RecordData.yaml")):
            raise mo2sync.Refused(f"{name} has no text in {_text(folder, name)}: run py mpm.py spriggit save first.")
    return names


def _text(folder: str, name: str) -> str:
    return os.path.join(folder, "source", "spriggit", name)


def why_newer(cfg, repo: str, folder: str, name: str, given: str) -> str:
    """What to do when the plugin has work its text doesn't know, or ""."""
    if pairs.matches(cfg, repo, os.path.join(folder, "mod", name)):
        return ""
    edited = _uncommitted_in(repo, _text(folder, name))
    return (f"{name} was changed by something other than its text (the Creation Kit, xEdit, a pull), and the text doesn't know it: "
            "building the plugin from the text would lose that work. "
            + (f"You changed {len(edited)} text file(s) too: copy those somewhere else first, then " if edited else "First ")
            + f"save the text: py mpm.py spriggit save {given} --force" + (", and make your changes again" if edited else "")
            + ". (Or --force here, to build from the text all the same.)")


NAMED = re.compile(r"^.* - (?=[0-9A-Fa-f]{6}_)")


def _by_number(texts: dict) -> dict:
    """{a file's path with only the records' numbers in it: its path}. Spriggit names a file after the record's editor ID, so
    a renamed record is in another file."""
    return {"/".join(NAMED.sub("", part) for part in rel.split("/")): rel for rel in texts}


def _alike(line: str) -> str:
    """A line as Spriggit would write it: no quotes that aren't needed, 0.50 as 0.5."""
    key, colon, value = line.strip().partition(": ")
    if not colon:
        key, value = "", key
    value = value.strip()
    if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    try:
        value = repr(float(value)) if re.fullmatch(r"-?[\d.]+", value) else value
    except ValueError:
        pass
    return key + colon + value


def gone_lines(mine: bytes, now: bytes) -> list:
    """The lines of mine that aren't in now, wherever they stand there."""
    left, gone = Counter(_alike(line) for line in now.decode("utf-8", "replace").splitlines()), []
    for line in mine.decode("utf-8", "replace").splitlines():
        if left[_alike(line)]:
            left[_alike(line)] -= 1
        elif line.strip():
            gone.append(line.strip())
    return gone


def _left_out(mine: dict, now: dict) -> str:
    """The lines of the text that the new plugin doesn't have, to show; "" when it has them all."""
    there, said, files = _by_number(now), [], 0
    for number, rel in sorted(_by_number(mine).items()):
        gone = [] if mine[rel] == now.get(there.get(number)) else gone_lines(mine[rel], now.get(there.get(number), b""))
        if gone:
            files += 1
            if files <= MOST:
                said += [f"  {rel}", *(f"    {line[:120]}" for line in gone[:5])]
                said += [f"    ... and {len(gone) - 5} more line(s)"] if len(gone) > 5 else []
    if files > MOST:
        said.append(f"  ... and {files - MOST} more file(s)")
    return "\n".join(said)


def build(cfg, folder: str, name: str, work: str, backups: str, drop_lines: bool) -> None:
    """The plugin again from its text. Nothing in the repo is replaced before the new one was read back."""
    exe, path, text = cfg.spriggit, os.path.join(folder, "mod", name), _text(folder, name)
    made, after = os.path.join(work, "made", name), os.path.join(work, "after", name)
    os.makedirs(os.path.dirname(made), exist_ok=True)
    layout_write.drop_empty_folders(text)
    spriggit_program.to_plugin(exe, text, made)
    with open(made, "rb") as f:
        data = f.read()
    new = plugin.read(data)
    data = plugin.with_next_id(data, plugin.wanted_next_id(new))
    with open(made, "wb") as f:
        f.write(data)
    first, last = plugin.light_range(new)
    outside = [i for i in new.own_ids if not first <= i <= last]
    if new.light and outside:
        raise layout_write.Failed(f"{name} would have {len(outside)} record(s) outside the light range (0x{first:X}-0x{last:X}), "
                                  f"the first is 0x{min(outside):X}. Give them free numbers in the text.")
    spriggit_program.to_text(exe, made, after)
    with open(path, "rb") as f:
        old_data = f.read()
    old = plugin.read(old_data)
    mine, now = layout_write._texts(text), layout_write._texts(after)
    lost = _left_out(mine, now)
    if lost and not drop_lines:
        raise layout_write.Failed(f"Spriggit left these lines out of {name} (a misspelled name, a value it doesn't know, or one that is "
                                  f"the default anyway):\n{lost}\nNothing was replaced. Put them right or take them out; or run it again "
                                  "with --drop-lines, to go on without them.")
    for rel in mine:
        if mine[rel] != now.get(rel):
            keep = os.path.join(backups, "text", name, *rel.split("/"))
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            shutil.copy2(os.path.join(text, *rel.split("/")), keep)
    if data != old_data:
        layout_write.replace_both(made, [path], backups)
    layout_write.keep_text(after, text)
    pairs.remember(cfg, path)
    more, gone = len(set(new.own_ids) - set(old.own_ids)), len(set(old.own_ids) - set(new.own_ids))
    print(f"  build {name}: " + ("done" if data != old_data else "the plugin already is what its text says")
          + (f", {more} new record(s)" if more else "") + (f", {gone} gone" if gone else ""))
    if new.light:
        used, most, _, free = plugin.light_room(new)
        print(f"    {used} of {most} records used, {free} left")
    if lost:
        print(f"    went on without these lines (--drop-lines):\n{lost}")
    if os.path.isdir(backups):
        print(f"    as they were, kept in {backups}")


def _tests_for_it(repo: str, mod: str, given: str) -> None:
    """Which of the mod's tests in the game to run now. Only said: no tests, or no origin/main, and it says nothing."""
    try:
        tests = ingame.load_tests(os.path.join(repo, mod))
        choice = touched.for_mod(repo, mod, tests)
    except (mo2sync.Refused, ingame.Refused):
        return
    if choice.tests:
        print(f"Tests in the game: {len(choice.tests)} of {len(tests)} have to do with what changed since origin/main, and "
              f"{len(touched.few(choice, tests).tests)} are enough: py mpm.py test {given} --changed --few")


def _bytes(path: str) -> bytes:
    if not os.path.isfile(path):
        return b""
    with open(path, "rb") as f:
        return f.read()


def _voices(cfg, folder: str, name: str, wip: str) -> None:
    out = os.path.join(build_folders.builds_dir(cfg), os.path.basename(folder), "voice-plugin")
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = stand_in.run(argparse.Namespace(mod=folder, plugin=name, list=False, out=out, force=False), cfg)
    text = said.getvalue()
    if code and "No lines to voice." in text:
        return
    if code:
        print(f"  stand-in voices: stopped\n{text.rstrip()}")
        raise Stopped("stand-in voices")
    counts = [line for line in text.splitlines() if "stand-in(s) made" in line]
    print(f"  stand-in voices: {counts[0] if counts else 'done'}")
    made = _step("voice files", voice, cfg, recordings=out, plugin=name, out=wip, language="USEnglish", bitrate=48000,
                 with_wav_lip=False, force=False, missing=True)
    print(f"    {made.splitlines()[-1]}")
    say_backups(made)


def _check(title: str, command, cfg, **options) -> int:
    """A check that only reads. What it found is shown; it never stops the other checks."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        try:
            code = command.run(argparse.Namespace(**options), cfg)
        except Exception as e:      # a mistake in one check: the others still run
            code = 1
            print(f"it stopped on an error: {type(e).__name__}: {e}")
    lines = said.getvalue().splitlines()
    print(f"  {title}: " + ("ok" if not code else "FOUND PROBLEMS"))
    for line in lines if code else [x for x in lines if "WARNING" in x or x.strip().startswith("warning:")]:
        print(f"    {line.strip()}")
    return code


def run(args, cfg) -> int:
    try:
        repo, mod = mo2sync.split_mod(args.mod, cfg.mods_repo)
        folder = os.path.join(repo, mod)
        why = mo2sync.blocker(mo2sync.CK_ONLY if args.repo_only else mo2sync.GAME_OR_CK)
        if why:
            raise mo2sync.Refused(why + ("" if args.repo_only else " (--repo-only leaves MO2 alone, and works while the game runs.)"))
        if not cfg.spriggit or not os.path.isfile(cfg.spriggit):
            raise mo2sync.Refused("Spriggit isn't found: download Spriggit's CLI and set \"spriggit\" in mpm.local.json.")
        names = _plugins(cfg, folder)
        newer = [why for why in (why_newer(cfg, repo, folder, n, args.mod) for n in names) if why]
        if newer and not args.force:
            raise mo2sync.Refused(" ".join(newer))
        wip = ""
        if not args.repo_only:
            m = mo2sync.instance_mo2(cfg)
            target = mo2sync.pick_target(m, names, args.to or cfg.mo2_mods.get(mod))
            wip = m.mod_dir(target)
            record = mo2sync.record_file(cfg, wip)
            items = mo2sync.deploy_plan(repo, mod, wip, strict=True, record=record)
            # A plugin the kit built from the text isn't work of MO2's, also when git never had it.
            theirs = [i.rel for i in items if i.action == "edited_in_mo2" and not i.rel.lower().endswith(".pex")
                      and not (mo2sync.is_plugin(i.rel) and pairs.ours(cfg, i.dst))]
            if theirs:
                raise mo2sync.Refused(f"{target} in MO2 has work the repo doesn't have: {', '.join(theirs)}. Bring it into the repo "
                                      f"first: py mpm.py ck-done {args.mod} after the Creation Kit, else py mpm.py pull {args.mod} --apply.")
            plugins_there = {n: _bytes(os.path.join(wip, n)) for n in names}
    except mo2sync.Refused as e:
        print(f"Refused: {e}")
        return 2
    print(f"{mod}: from its text" + (f" to {target}" if wip else ", in the repo only"))
    backups = os.path.join(cfg.backups or os.path.join(tempfile.gettempdir(), "mpm-backups"),
                           time.strftime("%Y%m%d-%H%M%S") + "-text-done-" + mod)
    work = tempfile.mkdtemp(prefix="mpm-text-done-")
    try:
        scripts = scripts_to_compile(repo, folder, [])
        if scripts:
            for psc in scripts:
                pex = os.path.join(folder, "mod", "Scripts", os.path.splitext(os.path.basename(psc))[0] + ".pex")
                if os.path.isfile(pex):
                    os.makedirs(os.path.join(backups, "Scripts"), exist_ok=True)
                    shutil.copy2(pex, os.path.join(backups, "Scripts"))
            _step(f"compile {len(scripts)} script(s)", compile_command, cfg, sources=scripts, force=True,
                  out=os.path.join(folder, "mod", "Scripts"))
        for name in names:
            try:
                build(cfg, folder, name, work, backups, args.drop_lines)
            except (layout_write.Failed, RuntimeError, ValueError) as e:
                print(f"  build {name}: stopped\n{e}")
                raise Stopped(f"build {name}")
        if wip:
            if any(_bytes(os.path.join(wip, n)) != data for n, data in plugins_there.items()):
                print(f"  deploy: stopped, the plugin in {target} changed while this ran: something saved it")
                raise Stopped("deploy")
            # force_plugin: MO2's plugin was looked at above, and it is one the repo or the kit had.
            said = _step("deploy", deploy, cfg, mod=folder, to=target, apply=True, force=True, force_plugin=True, prune=False)
            print("".join(f"    {line}\n" for line in said.splitlines() if line.startswith("Copied ")), end="")
            say_backups(said)
            if not args.no_voices and not cfg.game_dir:
                print("  voices: skipped, the game folder isn't known (see mpm doctor)")
            elif not args.no_voices:
                for name in names:
                    _voices(cfg, folder, name, wip)
    except Stopped as e:
        print(f"Stopped at {e}. Fix that, then run it again: the steps before it are done and do no harm twice.")
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    bad = [_check("lint" + (f" {n}" if len(names) > 1 else ""), lint, cfg, mod=folder, plugin=n, hints=False, text=None, scripts=None)
           for n in names]
    if script_test.has_tests(folder):
        if cfg.papyrus_analyzer:
            bad.append(_check("script tests", script_test, cfg, mod=folder, only="", all=False))
        else:
            print("  script tests: skipped, Papyrus Analyzer isn't set (see mpm doctor)")
    pages = os.path.join(folder, "dialogue")
    if os.path.isdir(pages) and any(n.lower().endswith(".md") for n in os.listdir(pages)):
        bad.append(_check("dialogue check", dialogue, cfg, action="check", mod=folder))
    if os.path.isfile(os.path.join(repo, release.WORKFLOW)):
        bad.append(_check("release --check", release_command, cfg, mod=folder, check=True, version=None, out=None, force=False))
    else:
        print(f"  release --check: skipped, this repo has no {release.WORKFLOW}")
    report(records_changed(repo, mod, names))
    _tests_for_it(repo, mod, args.mod)
    print("Nothing is committed: look at the list above, then commit."
          + (f" MO2 wasn't touched: py mpm.py text-done {args.mod} once the game is closed." if args.repo_only else ""))
    return 1 if any(bad) else 0
