"""mpm text-done <mod> [--to "[WIP] ..."] [--repo-only] [--no-voices] [--force]

Everything that comes after editing a plugin's text (<mod>/source/spriggit/<plugin>/), in the right order, with one
short report. It is the counterpart of ck-done, which does the same after saving in the Creation Kit:
1. compile: each script whose .pex is missing or older than its .psc (as ck-done does);
2. build: the plugin again from its text, in a scratch folder, with the right next object ID. It is turned back into
   text to see what it really holds: a line of yours that Spriggit left out or wrote in another way is named, and your
   own file is kept in the backups. Then the plugin and its text are replaced in the repo;
3. deploy: into the [WIP] mod in MO2;
4. voices: a stand-in for each line that has no recording, and the game's voice files that are missing or older;
5. lint, dialogue check (when the mod has dialogue/*.md) and release --check: they are read only, so all three run,
   also when one finds a problem;
6. what changed: each record that is new, changed or gone since the last commit.
It stops at the first of steps 1 to 4 that fails and shows everything that step said. Nothing is committed.

--repo-only does nothing in MO2 (no steps 3 and 4), so it also works while somebody plays. Without it the game and the
Creation Kit must be closed.
It refuses, before it changes anything, when the plugin has changes that aren't committed and its text has none: then the
plugin is the newer one (a CK session that was pulled, say) and building it from the text would lose that work.
--force builds all the same (the plugin is kept in the backups). It also refuses when MO2 has work the repo doesn't.
Exit codes: 0 done, 1 a step failed or a check found a problem, 2 refused.
"""
import argparse
import contextlib
import fnmatch
import io
import os
import shutil
import tempfile
import time
from collections import Counter

from .. import build as build_folders
from .. import layout_write, mo2sync, plugin, release
from .. import spriggit as spriggit_program
from . import compile as compile_command
from . import deploy, dialogue, lint, stand_in, voice
from . import release as release_command
from .ck_done import MOST, Stopped, _step, _uncommitted_in, records_changed, report, say_backups, scripts_to_compile

NAME = "text-done"
HELP = "after editing a plugin's text: compile, build the plugin, deploy, voices and all checks, in one go"


def add_arguments(p):
    p.add_argument("mod", help="the mod's folder in the repo, or its name when \"mods_repo\" is set (e.g. main-quest)")
    p.add_argument("--to", metavar="MO2_MOD", help="the MO2 mod to deploy into (default: the one in Mod Dev with its plugin)")
    p.add_argument("--repo-only", action="store_true", help="leave MO2 alone: no deploy, no voices (works while the game runs)")
    p.add_argument("--no-voices", action="store_true", help="leave the voice files as they are")
    p.add_argument("--force", action="store_true", help="build from the text also when only the plugin was changed (it's backed up)")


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


def newer_than_its_text(repo: str, folder: str, name: str) -> bool:
    """The plugin was changed since the last commit and its text wasn't: the text doesn't know about that work."""
    path = os.path.relpath(os.path.join(folder, "mod", name), repo).replace(os.sep, "/").lower()
    return path in _uncommitted_in(repo, os.path.join(folder, "mod")) and not _uncommitted_in(repo, _text(folder, name))


def gone_lines(mine: bytes, now: bytes) -> list:
    """The lines of mine that aren't in now, wherever they stand there."""
    left, gone = Counter(line.strip() for line in now.decode("utf-8", "replace").splitlines()), []
    for line in mine.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if left[line]:
            left[line] -= 1
        elif line:
            gone.append(line)
    return gone


def build(exe: str, folder: str, name: str, work: str, backups: str) -> None:
    """The plugin again from its text. Nothing in the repo is replaced before the new one was read back."""
    path, text = os.path.join(folder, "mod", name), _text(folder, name)
    made, after = os.path.join(work, "made", name), os.path.join(work, "after", name)
    os.makedirs(os.path.dirname(made), exist_ok=True)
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
    other = sorted(rel for rel in mine.keys() | now.keys() if mine.get(rel) != now.get(rel))
    for rel in other:
        if rel in mine:
            keep = os.path.join(backups, "text", name, *rel.split("/"))
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            shutil.copy2(os.path.join(text, *rel.split("/")), keep)
    if data != old_data:
        layout_write.replace_both(made, [path], backups)
    layout_write.keep_text(after, text)
    more, gone = len(set(new.own_ids) - set(old.own_ids)), len(set(old.own_ids) - set(new.own_ids))
    print(f"  build {name}: " + ("done" if data != old_data else "the plugin already is what its text says")
          + (f", {more} new record(s)" if more else "") + (f", {gone} gone" if gone else ""))
    if new.light:
        used, most, _, free = plugin.light_room(new)
        print(f"    {used} of {most} records used, {free} left")
    left_out = {rel: gone_lines(mine[rel], now.get(rel, b"")) for rel in other if rel in mine}
    lost = [rel for rel in other if left_out.get(rel)]
    if lost:
        print(f"    LEFT OUT by Spriggit, or written in another way, in {len(lost)} text file(s) (a misspelled name, say): look at each")
        for rel in lost[:MOST]:
            print(f"      {rel}")
            for line in left_out[rel][:5]:
                print(f"        {line[:120]}")
            if len(left_out[rel]) > 5:
                print(f"        ... and {len(left_out[rel]) - 5} more line(s)")
        if len(lost) > MOST:
            print(f"      ... and {len(lost) - MOST} more file(s)")
    if len(other) > len(lost):
        print(f"    {len(other) - len(lost)} text file(s) only got their lines in Spriggit's own order")
    if os.path.isdir(backups):
        print(f"    as they were, kept in {backups}")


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
        code = command.run(argparse.Namespace(**options), cfg)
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
        newer = [n for n in names if newer_than_its_text(repo, folder, n)]
        if newer and not args.force:
            raise mo2sync.Refused(f"{', '.join(newer)} was changed since the last commit and its text wasn't, so the plugin is the newer "
                                  f"one: building it from the text would lose that work. Save its text first: py mpm.py spriggit "
                                  f"save {args.mod} --force. (Or --force here, to build from the text all the same.)")
        wip = ""
        if not args.repo_only:
            m = mo2sync.instance_mo2(cfg)
            target = mo2sync.pick_target(m, names, args.to or cfg.mo2_mods.get(mod))
            wip = m.mod_dir(target)
            record = mo2sync.record_file(cfg, wip)
            items = mo2sync.deploy_plan(repo, mod, wip, strict=True, record=record)
            theirs = [i.rel for i in items if i.action == "edited_in_mo2" and not i.rel.lower().endswith(".pex")]
            if theirs:
                raise mo2sync.Refused(f"{target} in MO2 has work the repo doesn't have: {', '.join(theirs)}. Bring it into the repo "
                                      f"first: py mpm.py ck-done {args.mod} after the Creation Kit, else py mpm.py pull {args.mod} --apply.")
            # What both have now, so deploy knows the plugin it replaces is the one from before this build.
            mo2sync.write_record(record, repo, {i.rel: i.src for i in items if i.action == "same"})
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
            _step(f"compile {len(scripts)} script(s)", compile_command, cfg, sources=scripts, force=True,
                  out=os.path.join(folder, "mod", "Scripts"))
        for name in names:
            try:
                build(cfg.spriggit, folder, name, work, backups)
            except (layout_write.Failed, RuntimeError, ValueError) as e:
                print(f"  build {name}: stopped\n{e}")
                raise Stopped(f"build {name}")
        if wip:
            said = _step("deploy", deploy, cfg, mod=folder, to=target, apply=True, force=True, force_plugin=False, prune=False)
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
    pages = os.path.join(folder, "dialogue")
    if os.path.isdir(pages) and any(n.lower().endswith(".md") for n in os.listdir(pages)):
        bad.append(_check("dialogue check", dialogue, cfg, action="check", mod=folder))
    if os.path.isfile(os.path.join(repo, release.WORKFLOW)):
        bad.append(_check("release --check", release_command, cfg, mod=folder, check=True, version=None, out=None, force=False))
    report(records_changed(repo, mod, names))
    print("Nothing is committed: look at the list above, then commit."
          + (f" MO2 wasn't touched: py mpm.py text-done {args.mod} once the game is closed." if args.repo_only else ""))
    return 1 if any(bad) else 0
