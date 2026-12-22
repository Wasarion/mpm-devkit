"""Deploy and pull: our mods between the repo and their working copies in MO2.

Each mod in moth-priest-mods (<mod>/mod/) has a working copy in MO2, a mod like
"[WIP] Moth Priest - Duskwing Moth", that is on in the Mod Dev profile only.
    deploy: repo -> MO2, to test what's in the repo in the game or the CK.
    pull:   MO2 -> repo, to bring the Creation Kit's work (it saves into the MO2 mod) back
            into the repo, where git shows what changed before anything is committed.

The rules that keep this safe:
    - The MO2 mod must be on in Mod Dev and in no other profile (Step Guide 3.0 uses the
      released mods, never the working copies). It's found by our plugin in it, or named.
    - Both show what they would do and change nothing, until --apply.
    - Which copy is newer is never guessed from dates. Git knows every committed version of a file, and
      the kit keeps a record of what both sides had when they were last the same (after a deploy or a
      pull, with the repo folder and the moment: <builds>/in-mo2/<the MO2 mod>.json). A file that is still as
      recorded wasn't changed there since. So every copy of the kit must have the same "builds" folder.
    - deploy never overwrites a file that was edited in MO2: a file there that differs from the
      repo, isn't any version git has of it and isn't what the record says stops it (e.g. a CK save).
      Pull it first, or --force. A plugin is only replaced when git has it, and only with --force-plugin
      otherwise: it is the CK's work. Every file it replaces is copied to a backup folder first.
    - pull never replaces a newer file in the repo with an older one from MO2: it keeps the repo's, and brings in the
      rest. It stops when both sides changed, at uncommitted changes in the repo that MO2 never had, and (without a
      record) at a plugin that lacks records the repo's has; --force takes MO2's, --keep-scripts keeps the repo's
      files (never the plugin). An uncommitted file it replaces is copied to a backup folder first. It never commits:
      you look at the changes before committing.
    - Neither deletes a file. MO2's own meta.ini and junk like Thumbs.db are never copied.
    - pull leaves out what the mod's mod.json lists (files that live in the MO2 mod only, which
      the repo doesn't want, like the CK's placeholder voices):
          {"pull": {"leave_out": ["Sound/Voice", "Scripts/MPM_Test*.pex"]}}
      Paths are inside the mod folder, any case. A folder covers everything in it; * is any text.
    - deploy lists the files that are only in the MO2 mod (the game still loads them), and says
      which of them the repo no longer has (git still knows the very file: it is left over
      from an earlier deploy) and which were never in the repo (the CK may have made them: pull
      first). It leaves them alone. Asked to (prune), it moves them out of the MO2 mod into the
      backup folder; a file that was never in the repo stops that, unless forced.
      Never listed and never moved: meta.ini, the voices (Sound/Voice: stand-in voices stay on
      the PC, by rule) and what mod.json's "leave_out" lists.
    - Text files (scripts...) that differ only in line ends count as the same: git gives Windows
      line ends on checkout, the CK writes Unix ones.
"""
import fnmatch
import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass

from . import plugin, release, xedit
from .programs import running   # is the game or the CK open? (tests patch mo2sync.running)

PROFILE = xedit.PROFILE
TEXT_ENDINGS = (".psc", ".txt", ".ini", ".json", ".xml", ".md", ".yaml", ".yml", ".csv")
IGNORED = {"meta.ini"} | release.JUNK_NAMES
RECIPE = "mod.json"     # the mod's recipe (mpm/build.py); its "pull" part is read here
MO2_ONLY = ("Sound/Voice",)     # lives in the MO2 mod only, by rule: deploy never calls it left over


class Refused(Exception):
    """Nothing was changed, because it couldn't be done safely. Exit code 2."""


class Mo2:
    """An MO2 instance's folders: mods, overwrite, and its profiles' mod lists."""

    def __init__(self, instance_dir: str):
        self.instance_dir = instance_dir
        self.mods_dir = os.path.join(instance_dir, "mods")
        self.overwrite = os.path.join(instance_dir, "overwrite")

    def mod_dir(self, name: str) -> str:
        return os.path.join(self.mods_dir, name)

    def selected_profile(self):
        """The profile MO2 opens (ModOrganizer.ini: selected_profile=@ByteArray(Mod Dev)), or None."""
        path = os.path.join(self.instance_dir, "ModOrganizer.ini")
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.strip().lower().startswith("selected_profile="):
                    value = line.split("=", 1)[1].strip()
                    return value[len("@ByteArray("):-1] if value.startswith("@ByteArray(") else value
        return None

    def profiles(self) -> dict:
        """{profile name: set of the mods it has on} (the '+' lines of its modlist.txt)."""
        found = {}
        folder = os.path.join(self.instance_dir, "profiles")
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            path = os.path.join(folder, name, "modlist.txt")
            if os.path.isfile(path):
                with open(path, encoding="utf-8", errors="replace") as f:
                    found[name] = {line.strip()[1:] for line in f if line.startswith("+")}
        return found


def instance_mo2(cfg) -> Mo2:
    return Mo2(xedit.instance_dir(cfg.mo2_instance))


def _check_profiles(m: Mo2, name: str) -> None:
    profiles = m.profiles()
    if name not in profiles.get(PROFILE, set()):
        raise Refused(f"'{name}' isn't on in MO2's {PROFILE} profile: deploy and pull only use a mod that is.")
    others = sorted(p for p, mods in profiles.items() if p != PROFILE and name in mods)
    if others:
        raise Refused(f"'{name}' is also on in {', '.join(others)}: deploy and pull only use a working copy "
                      f"that is on in {PROFILE} alone (turn it off there, or pick the [WIP] mod).")


def pick_target(m: Mo2, plugin_names: list, to: str = None) -> str:
    """The MO2 mod for this repo mod: the one named (to), or the one in Mod Dev that has its plugin."""
    if to:
        if not os.path.isdir(m.mod_dir(to)):
            raise Refused(f"MO2 has no mod '{to}' in {m.mods_dir}")
        _check_profiles(m, to)
        return to
    if not plugin_names:
        raise Refused("this mod has no plugin to find its MO2 mod by: name it (--to / --from \"[WIP] ...\").")
    on = m.profiles().get(PROFILE, set())
    found = sorted(name for name in on
                   if any(os.path.isfile(os.path.join(m.mod_dir(name), p)) for p in plugin_names))
    if not found:
        raise Refused(f"no mod that is on in {PROFILE} has {', '.join(plugin_names)}: name it (--to / --from).")
    if len(found) > 1:
        raise Refused(f"more than one mod in {PROFILE} has {', '.join(plugin_names)}: {'; '.join(found)}. Name one.")
    _check_profiles(m, found[0])
    return found[0]


def _files(top: str) -> dict:
    """{relative path in lower case: relative path} of a folder's files, without MO2's and junk files."""
    found = {}
    for path, rel in release.files_under(top) if os.path.isdir(top) else []:
        if os.path.basename(rel).lower() not in IGNORED:
            found[rel.lower()] = rel
    return found


def content_of(path: str) -> bytes:
    """A file's bytes, text files with Unix line ends (as git keeps them)."""
    with open(path, "rb") as f:
        data = f.read()
    return data.replace(b"\r\n", b"\n") if path.lower().endswith(TEXT_ENDINGS) else data


def git_blob(data: bytes) -> str:
    """The id git gives these bytes (how git names every version of every file)."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _known_versions(repo: str, path_in_repo: str, where: str = "--all") -> dict:
    """{the id of each version of this file that git has: (the commit it's from, when that was made)}, in any branch
    (or in `where`, e.g. HEAD: the versions before the one we have), also one that a merge left out."""
    out = release.run_git(repo, "log", where, "--full-history", "-m", "--format=%h %ct", "--raw", "--no-abbrev",
                          "--", path_in_repo) or b""
    found, commit = {}, None
    for line in out.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if line.startswith(":") and len(parts) >= 4:
            found[parts[3]] = commit        # the newest commit comes first, so the oldest one, that made it, stays
        elif parts:
            commit = (parts[0][:9], int(parts[1]))
    return found


def _in_git(mod: str, rel: str) -> str:
    """A mod's file as git finds it. icase: MO2's folder names may differ in case from the repo's; literal: [ and *
    in a name mean themselves."""
    return f":(icase,literal){mod}/mod/{rel}"


def record_file(cfg, mo2_mod_dir: str) -> str:
    """Where the record of what an MO2 mod and the repo both had is kept, or "" (no builds folder set: no record)."""
    return os.path.join(cfg.builds, "in-mo2", os.path.basename(mo2_mod_dir) + ".json") if cfg.builds else ""


def read_record(path: str) -> dict:
    """{a file's path in the mod, in lower case: {"id": of what both sides had, "repo": the folder it was in, "time":
    when}}. {} when there's none to read: then git's history alone decides. That can't tell which side is newer when MO2
    has something git doesn't, so pull and ck-done look closer there (pull_plan: lacks_records)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return {rel: last for rel, last in data.items() if isinstance(last, dict)} if isinstance(data, dict) else {}


def _folder_id(repo: str) -> str:
    return os.path.normcase(os.path.abspath(repo))


def write_record(path: str, repo: str, same: dict) -> None:
    """Adds {path in the mod: file} to the record: this repo folder and MO2 both have these files now."""
    if not path or not same:
        return
    now, folder = int(time.time()), _folder_id(repo)
    record = {**read_record(path), **{rel.lower(): {"id": git_blob(content_of(file)), "repo": folder, "time": now}
                                      for rel, file in same.items()}}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(record, f, indent=1, sort_keys=True)
    os.replace(path + ".new", path)


@dataclass
class Item:
    rel: str        # the file's path in the mod, e.g. "textures/book/cover.dds"
    action: str     # deploy: copy, replace, edited_in_mo2, same, only_in_mo2, kept_in_mo2 (a voice,
                    #         or mod.json's "leave_out": it lives in MO2 only), moved_out (pruned);
                    # pull: copy, replace, same, only_in_repo, left_out (mod.json says so),
                    #       older_in_mo2 (the repo's is newer, or MO2's is another branch's), both_changed,
                    #       kept_in_repo (--keep-scripts)
    src: str = ""   # where it comes from
    dst: str = ""   # where it goes
    repo_had_it: bool = False   # only_in_mo2: git knows this very file (the repo had it, and no longer has)
    unchanged: bool = False     # pull, replace: the repo's is what both had last, so nothing of the repo's is lost
    why: str = ""               # replace (deploy), older_in_mo2: how we know that MO2's isn't new work;
                                # both_changed: why we can't tell, when there's no record
    earlier: bool = False       # with why: the repo's is the newer one (not only another one)
    in_git: bool = False        # with why: git has MO2's version


def is_plugin(rel: str) -> bool:
    return rel.lower().endswith(plugin.ENDINGS)


def _compare(src_dir: str, dst_dir: str):
    """(rel, src path or None, dst path or None, same?) for every file in either folder."""
    src, dst = _files(src_dir), _files(dst_dir)
    for key in sorted(set(src) | set(dst)):
        s = os.path.join(src_dir, src[key]) if key in src else None
        d = os.path.join(dst_dir, dst[key]) if key in dst else None
        rel = src.get(key) or dst[key]
        same = bool(s and d and content_of(s) == content_of(d))
        yield rel, s, d, same


def _mo2_only(folder: str, strict: bool) -> list:
    """The patterns of files that live in the MO2 mod only: the voices, and what the mod's mod.json
    lists for pull to leave out. A broken mod.json stops it (Refused) when strict; else the voices alone."""
    try:
        return list(MO2_ONLY) + pull_leave_out(folder)
    except Refused:
        if strict:
            raise
        return list(MO2_ONLY)


def _repo_had(repo: str, mod: str, rel: str, path: str) -> bool:
    """Is this file, which is only in MO2, a version git has of it (in any branch)? Then the repo had it
    and no longer has."""
    return git_blob(content_of(path)) in _known_versions(repo, _in_git(mod, rel))


def deploy_plan(repo: str, mod: str, mo2_mod_dir: str, strict: bool = False, record: str = "") -> list:
    """What deploy would do with every file. strict: a mod.json whose "leave_out" list can't be read
    stops it (deploy itself asks for that; mpm ready, which only counts, doesn't). record: record_file()."""
    items, records = [], read_record(record)
    mo2_only = _mo2_only(os.path.join(repo, mod), strict)
    for rel, s, d, same in _compare(os.path.join(repo, mod, "mod"), mo2_mod_dir):
        dst = d or os.path.join(mo2_mod_dir, *rel.split("/"))
        if s is None and left_out(rel, mo2_only):
            items.append(Item(rel, "kept_in_mo2", "", d))       # a voice, or mod.json says so
        elif s is None:
            items.append(Item(rel, "only_in_mo2", "", d, repo_had_it=_repo_had(repo, mod, rel, d)))
        elif d is None:
            items.append(Item(rel, "copy", s, dst))
        elif same:
            items.append(Item(rel, "same", s, d))
        else:
            why, earlier, in_git = _older(repo, mod, rel, d, s, records.get(rel.lower()))
            # A plugin from another folder that git doesn't have may be the only copy of work in the CK.
            safe = why and (earlier or in_git or not is_plugin(rel))
            items.append(Item(rel, "replace" if safe else "edited_in_mo2", s, d, why=why, earlier=earlier, in_git=in_git))
    return items


def _copy(item: Item, backup_dir: str = None) -> None:
    if backup_dir and os.path.isfile(item.dst):
        keep = os.path.join(backup_dir, *item.rel.split("/"))
        os.makedirs(os.path.dirname(keep), exist_ok=True)
        shutil.copy2(item.dst, keep)
    os.makedirs(os.path.dirname(item.dst), exist_ok=True)
    shutil.copy2(item.src, item.dst)
    with open(item.src, "rb") as a, open(item.dst, "rb") as b:
        if a.read() != b.read():
            raise OSError(f"the copy of {item.rel} isn't the same as the original")


def _move_out(item: Item, mo2_mod_dir: str, backup_dir: str) -> None:
    """Moves a file that is only in MO2 into the backup folder (at the same path as in the mod):
    copied, the copy checked, and only then removed from the MO2 mod. Folders left empty go too."""
    keep = os.path.join(backup_dir, *item.rel.split("/"))
    os.makedirs(os.path.dirname(keep), exist_ok=True)
    shutil.copy2(item.dst, keep)
    with open(item.dst, "rb") as a, open(keep, "rb") as b:
        if a.read() != b.read():
            raise OSError(f"the backup of {item.rel} isn't the same as the original: it was left in MO2")
    os.remove(item.dst)
    folder = os.path.dirname(item.dst)
    while os.path.abspath(folder) != os.path.abspath(mo2_mod_dir) and not os.listdir(folder):
        os.rmdir(folder)
        folder = os.path.dirname(folder)


def deploy(repo: str, mod: str, mo2_mod_dir: str, backup_dir: str, force: bool = False, prune: bool = False,
           force_plugin: bool = False, record: str = "") -> list:
    """Copies the repo's files into the MO2 mod. prune: also moves the files that are only in MO2
    into the backup folder (never a voice, meta.ini, or what mod.json's "leave_out" lists)."""
    items = deploy_plan(repo, mod, mo2_mod_dir, strict=True, record=record)
    edited = [i.rel for i in items if i.action == "edited_in_mo2"]
    plugins = [rel for rel in edited if is_plugin(rel)]
    edited = [rel for rel in edited if rel not in plugins]
    said = []
    if plugins and not force_plugin:
        said.append(f"the Creation Kit saved {', '.join(plugins)} in MO2, and git doesn't have that version: deploying "
                    f"would lose it. Bring it into the repo first: py mpm.py ck-done {mod} (or py mpm.py pull {mod} --apply).")
    if edited and not force:
        said.append("edited in MO2, and not in the repo: " + ", ".join(edited)
                    + f". Deploying would lose that work: pull it first (py mpm.py pull {mod} --apply).")
    if said:
        raise Refused(" ".join(said) + f" To put the repo's over MO2's all the same (MO2's are backed up): py mpm.py deploy {mod} "
                      "--apply" + (" --force" if edited else "") + (" --force-plugin (--force alone never replaces a plugin like "
                                                                    "that)." if plugins else "."))
    never = [i.rel for i in items if i.action == "only_in_mo2" and not i.repo_had_it]
    if prune and never and not force:
        raise Refused("only in MO2, and never in the repo: " + ", ".join(never)
                      + ". The CK may have made them: pull first (mpm pull). If they belong in MO2 only, list "
                        f"them in {RECIPE} (\"pull\": {{\"leave_out\": [...]}}). Or --force, to move them out too.")
    same = {i.rel: i.src for i in items if i.action == "same"}
    try:
        for item in items:
            if item.action in ("copy", "replace", "edited_in_mo2"):
                _copy(item, backup_dir)
                same[item.rel] = item.src
        for item in items:
            if prune and item.action == "only_in_mo2":
                _move_out(item, mo2_mod_dir, backup_dir)
                item.action = "moved_out"
    finally:            # also when it failed halfway: the files that were copied are the same now
        write_record(record, repo, same)
    return items


def pull_leave_out(folder: str) -> list:
    """The patterns in the mod's mod.json that pull leaves out: {"pull": {"leave_out": [...]}}.
    [] when there's no mod.json, or it has no "pull"."""
    path = os.path.join(folder, RECIPE)
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except ValueError as e:
        raise Refused(f"{RECIPE} isn't valid JSON ({e})")
    settings = data.get("pull", {}) if isinstance(data, dict) else {}
    patterns = settings.get("leave_out", []) if isinstance(settings, dict) else None
    if not isinstance(patterns, list) or not all(isinstance(p, str) and p for p in patterns):
        raise Refused(f'{RECIPE}: "pull" must be like {{"leave_out": ["Sound/Voice", "Scripts/MPM_Old*.pex"]}}')
    for p in patterns:
        if p.startswith(("/", "\\")) or ":" in p or ".." in p.replace("\\", "/").split("/"):
            raise Refused(f'{RECIPE}: "leave_out": {p!r} must be a path inside the mod folder, with no "..".')
    return patterns


def left_out(rel: str, patterns: list) -> bool:
    """Does one of the patterns name this file (rel: its path in the mod), or a folder it's in?"""
    rel = rel.lower()
    for p in patterns:
        p = p.replace("\\", "/").strip("/").lower()
        if fnmatch.fnmatchcase(rel, p) or rel.startswith(p + "/"):
            return True
    return False


def _older(repo: str, mod: str, rel: str, in_mo2: str, in_repo: str, last: dict) -> tuple:
    """(why MO2's file isn't new work, or ""; is the repo's the newer one?; does git have MO2's?). last: what the
    record says. MO2's still as recorded, and the repo's changed since in the very same folder: the repo's is newer.
    But not when git had the repo's version before that: then the folder went back to it (git checkout), and MO2 may have
    the only copy of newer work."""
    path, theirs, ours = _in_git(mod, rel), git_blob(content_of(in_mo2)), git_blob(content_of(in_repo))
    known = _known_versions(repo, path)
    recorded, here = bool(last) and last.get("id") == theirs, bool(last) and last.get("repo") == _folder_id(repo)
    commit = known.get(theirs)
    if commit and theirs in _known_versions(repo, path, "HEAD"):
        return f"MO2 has the version of commit {commit[0]}, and the repo has a newer one", True, True
    if recorded and here and (ours not in known or known[ours][1] >= last.get("time", 0)):
        return "MO2 still has what they had when they were last the same, and the repo's was changed since", True, bool(commit)
    if commit:
        return f"MO2 has the version of commit {commit[0]}, which isn't in this branch", False, True
    if recorded and here:
        return (f"MO2 still has what they had when they were last the same, and since then the repo went back to the version of "
                f"commit {known[ours][0]}"), False, False
    if recorded:
        return f"MO2 still has what {last.get('repo')} had too when they were last the same, and {repo} has another one", False, False
    return "", False, False


def lacks_records(newer: str, older: str) -> bool:
    """Does this plugin (newer: a file) lack records that the other one has? False when one can't be read."""
    try:
        with open(newer, "rb") as f, open(older, "rb") as g:
            new, old = plugin.read(f.read()), plugin.read(g.read())
    except Exception:
        return False
    return bool(set(old.own_ids) - set(new.own_ids)) or new.overrides < old.overrides


def pull_plan(repo: str, mod: str, mo2_mod_dir: str, record: str = "") -> list:
    """What pull would do with every file. record: record_file()."""
    items, records = [], read_record(record)
    repo_mod = os.path.join(repo, mod, "mod")
    leave_out = pull_leave_out(os.path.join(repo, mod))
    for rel, s, d, same in _compare(mo2_mod_dir, repo_mod):
        dst = d or os.path.join(repo_mod, *rel.split("/"))
        if s is None:
            items.append(Item(rel, "only_in_repo", "", d))
        elif left_out(rel, leave_out):
            items.append(Item(rel, "left_out", s, dst))
        elif d is None:
            items.append(Item(rel, "copy", s, dst))
        elif same:
            items.append(Item(rel, "same", s, d))
        else:
            last = records.get(rel.lower())
            why, earlier, in_git = _older(repo, mod, rel, s, d, last)
            unchanged = bool(last) and last.get("id") == git_blob(content_of(d))
            action = "older_in_mo2" if why else "both_changed" if last and not unchanged else "replace"
            if action == "replace" and not last and is_plugin(rel) and lacks_records(s, d):
                action, why = "both_changed", "there's no record of which is newer, and MO2's lacks records that the repo's has"
            items.append(Item(rel, action, s, d, unchanged=unchanged, why=why, earlier=earlier, in_git=in_git))
    return items


def _uncommitted(repo: str, path: str) -> bool:
    out = release.run_git(repo, "status", "--porcelain", "--", os.path.relpath(path, repo))
    return bool(out and out.strip())


def would_be_lost(repo: str, items: list) -> list:
    """The items of a pull plan whose file in the repo has work that MO2 never had: both sides changed, or
    it isn't committed and there's no record to say that MO2 had it."""
    return [i for i in items if i.action == "both_changed"
            or i.action == "replace" and not i.unchanged and _uncommitted(repo, i.dst)]


def keep_the_repos(repo: str, items: list) -> list:
    """--keep-scripts: a file that both sides changed stays as the repo has it, and a kept script's .pex with it. Never
    the plugin: that still stops."""
    kept = [i for i in would_be_lost(repo, items) if not is_plugin(i.rel)]
    stems = {_stem(i.rel) for i in kept if i.rel.lower().endswith(".psc")}
    for item in items:
        if item in kept or item.action == "replace" and item.rel.lower().endswith(".pex") and _stem(item.rel) in stems:
            item.action = "kept_in_repo"
    return items


def _stem(rel: str) -> str:
    return os.path.splitext(os.path.basename(rel))[0].lower()


def in_the_way(lost: list, mod: str, command: str) -> list:
    """What stands against each other in would_be_lost(), and the two ways on. command: what was asked for, e.g.
    "pull book --apply"."""
    said, plugins = [], [i for i in lost if is_plugin(i.rel)]
    for action, text in (("both_changed", "Changed both in the repo and in MO2 since they were last the same: {}."),
                         ("replace", "Changed in the repo and not committed, and MO2 has another version: {}. (Committing it isn't "
                                     "enough: MO2's would then come over it.)")):
        names = ", ".join(i.rel for i in lost if i.action == action and not (i in plugins and action == "both_changed"))
        if names:
            said.append(text.format(names))
    if lost:
        said.append((f"To keep the repo's: py mpm.py deploy {mod} --apply --force --force-plugin (it puts all of the repo's files over "
                     "MO2's, which are backed up)." if plugins else f"To keep the repo's: py mpm.py {command} --keep-scripts.")
                    + f" To take MO2's: py mpm.py {command} --force (what isn't committed is backed up).")
    return said


def older_plugin(repo: str, mod: str, items: list, pulled: bool = False) -> str:
    """What to do when the plugin in MO2 isn't newer than the repo's, or "". pulled: the rest is in already."""
    rest = not pulled and any(i.action in ("copy", "replace", "both_changed") and not is_plugin(i.rel) for i in items)
    return " ".join(f"{i.rel}: {i.why}. "
                    + ("The CK saved nothing new there. " if i.earlier else
                       f"The repo here is {repo}: if the work belongs to another worktree, run it there. ")
                    + "To give MO2 the repo's: " + (f"first py mpm.py pull {mod} --apply (it brings in the rest and keeps the repo's "
                                                    "plugin), then " if rest else "")
                    + f"py mpm.py deploy {mod} --apply" + ("" if i.earlier or i.in_git else " --force-plugin") + ". "
                    f"To take MO2's all the same: py mpm.py pull {mod} --apply --force."
                    for i in items if i.action == "older_in_mo2" and is_plugin(i.rel))


def both_changed_plugin(repo: str, item: Item) -> str:
    """What stands against each other when the repo's plugin and MO2's both changed."""
    with open(item.dst, "rb") as old, open(item.src, "rb") as new:
        changes = plugin_changes(old.read(), new.read())
    return ((f"{item.rel}: {item.why}" if item.why else
             f"{item.rel} was changed both in MO2 and in the repo since they were last the same: the CK didn't work on the plugin "
             "that the repo has now")
            + f" ({repo}: is that the right worktree?). From the repo's to MO2's: {'; '.join(changes)}.")


def what_stops(repo: str, mod: str, lost: list, command: str) -> str:
    """The files in `lost` in words, and the ways on, or "" when there are none."""
    return " ".join([both_changed_plugin(repo, i) for i in lost if i.action == "both_changed" and is_plugin(i.rel)]
                    + in_the_way(lost, mod, command))


def pull_stops(repo: str, mod: str, items: list) -> str:
    """Why a pull would stop without --force, and what to do, or ""."""
    return what_stops(repo, mod, would_be_lost(repo, items), f"pull {mod} --apply")


def pull(repo: str, mod: str, mo2_mod_dir: str, force: bool = False, keep_newer: bool = False, backup_dir: str = None,
         record: str = "", keep_scripts: bool = False) -> list:
    """Copies MO2's files into the repo, but never an older one over a newer one, and nothing that would lose work
    in the repo, unless forced. keep_newer: with force, still keep what is newer in the repo (ck-done). keep_scripts:
    keep_the_repos(). An uncommitted file that is replaced is copied to backup_dir first."""
    items = pull_plan(repo, mod, mo2_mod_dir, record)
    if keep_scripts:
        keep_the_repos(repo, items)
    why = pull_stops(repo, mod, items)
    if why and not force:
        raise Refused(why)
    same = {i.rel: i.src for i in items if i.action == "same"}
    try:
        for item in items:
            if item.action in ("copy", "replace", "both_changed") or item.action == "older_in_mo2" and force and not keep_newer:
                keep = os.path.isfile(item.dst) and _uncommitted(repo, item.dst)
                _copy(item, backup_dir if keep else None)
                if item.rel.lower().endswith(".psc"):
                    os.utime(item.dst)      # new here, whenever it was written: ck-done compiles what is newer than its .pex
                item.action = "copy" if item.action == "copy" else "replace"
                same[item.rel] = item.src
    finally:            # also when it failed halfway: the files that were copied are the same now
        write_record(record, repo, same)
    return items


def before_the_ck(cfg, name: str) -> str:
    """Before the Creation Kit opens one of our plugins: is MO2's, which it opens, the newest? Raises Refused when it isn't,
    or when nobody can say. Returns what to know when they differ and MO2's is the newest, "" when they're the same
    (then the record says so) or no mod in the repo has the plugin."""
    root = mods_repo_here(cfg.mods_repo)
    for mod in sorted(os.listdir(root)) if root and os.path.isdir(root) else []:
        ours = os.path.join(root, mod, "mod", name)
        if not os.path.isfile(ours):
            continue
        m = instance_mo2(cfg)
        try:
            folder = m.mod_dir(pick_target(m, [name], cfg.mo2_mods.get(mod)))
        except Refused as e:
            raise Refused(f"{e} For the CK, name it in mpm.local.json: \"mo2_mods\": {{\"{mod}\": \"[WIP] ...\"}}. Or open "
                          "what MO2 has, without comparing it with the repo's: the same command with --as-is.") from None
        record = record_file(cfg, folder)
        item = next((i for i in pull_plan(root, mod, folder, record) if i.rel.lower() == name.lower()), None)
        if item is None or item.action not in ("older_in_mo2", "both_changed", "replace"):
            if item is not None and item.action == "same":
                write_record(record, root, {item.rel: item.src})
            return ""
        way_out = " To open MO2's as it is: the same command with --as-is."
        if item.action == "both_changed":
            raise Refused(what_stops(root, mod, [item], f"ck-done {mod}") + way_out)
        if item.earlier:
            raise Refused(f"{name}: {item.why}: work in the CK would be on the old one. Give MO2 the repo's first: "
                          f"py mpm.py deploy {mod} --apply." + way_out)
        if item.why:
            return (f"Note: {name} in MO2 isn't what {root} has ({item.why}). The CK opens MO2's. Run ck-done in the "
                    "worktree that this work belongs to.")
        if item.unchanged:
            return (f"Note: {name} in MO2 has CK work that isn't in the repo yet. The CK goes on from there; "
                    f"py mpm.py ck-done {mod} brings it in.")
        raise Refused(f"{name} in MO2 isn't the one in the repo ({root}), git doesn't have it, and there's no record of which "
                      f"is newer. If it is CK work, bring it in first: py mpm.py ck-done {mod}. If the repo's is right: "
                      f"py mpm.py deploy {mod} --apply --force-plugin." + way_out)
    return ""


def _hex_list(ids, most=12) -> str:
    ids = sorted(ids)
    shown = ", ".join(f"0x{i:X}" for i in ids[:most])
    return shown + (f" and {len(ids) - most} more" if len(ids) > most else "")


def plugin_changes(old: bytes, new: bytes) -> list:
    """What changed between two versions of a plugin, in words, plus what our checks say about the new one."""
    try:
        a, b = plugin.read(old), plugin.read(new)
    except Exception as e:
        return [f"can't read it as a plugin: {e}"]
    lines = []
    for m in b.masters:
        if m not in a.masters:
            lines.append(f"new master: {m} (did the CK add it?)")
    for m in a.masters:
        if m not in b.masters:
            lines.append(f"master gone: {m}")
    added, gone = set(b.own_ids) - set(a.own_ids), set(a.own_ids) - set(b.own_ids)
    if added:
        lines.append(f"new records ({len(added)}): {_hex_list(added)}")
    if gone:
        lines.append(f"records gone ({len(gone)}): {_hex_list(gone)}")
    if a.overrides != b.overrides:
        lines.append(f"overrides of others' records: {a.overrides} -> {b.overrides}")
    if a.next_id != b.next_id:
        lines.append(f"next object ID: 0x{a.next_id & 0xFFFFFF:X} -> 0x{b.next_id & 0xFFFFFF:X}")
    if a.light != b.light:
        lines.append(f"light plugin (ESL flag): {a.light} -> {b.light}")
    if not lines:
        lines.append("the same records (only details inside them changed)")
    lines += [f"{level}: {text}" for level, text in plugin.problems(b)]
    return lines


def ours_in_overwrite(m: Mo2, plugin_names: list, script_names) -> list:
    """Files in MO2's overwrite folder that look like this mod's: under a folder named after its
    plugin (FaceGen), or a script of its. The CK puts new files there (compiled scripts...)."""
    plugins = {p.lower() for p in plugin_names}
    scripts = {s.lower() for s in script_names}
    found = []
    for path, rel in release.files_under(m.overwrite) if os.path.isdir(m.overwrite) else []:
        parts = [p.lower() for p in rel.split("/")]
        stem = os.path.splitext(parts[-1])[0]
        if plugins & set(parts[:-1]) or (stem in scripts and parts[-1].endswith((".pex", ".psc"))):
            found.append(rel)
    return found


def _git_home(folder: str) -> str:
    """The .git folder a checkout belongs to: its own, or for a worktree (where .git is a small file) the main clone's."""
    git = os.path.join(folder, ".git")
    if os.path.isfile(git):
        with open(git, encoding="utf-8", errors="replace") as f:
            line = f.read().strip()
        git = os.path.join(folder, line.partition("gitdir: ")[2])
        above, name = os.path.split(os.path.dirname(os.path.normpath(git)))
        if name != "worktrees":
            return ""
        git = above
    return os.path.normcase(os.path.realpath(git)) if os.path.isdir(git) else ""


def mods_repo_here(mods_repo: str) -> str:
    """The mods repo to use: the worktree of it we stand in, when we stand in one, else "mods_repo" itself.
    Claude sessions work in their own worktrees: a mod's plain name must mean the copy they are working on."""
    home = _git_home(mods_repo) if mods_repo else ""
    here = os.getcwd()
    while home:
        if os.path.exists(os.path.join(here, ".git")):
            return here if _git_home(here) == home else mods_repo
        if os.path.dirname(here) == here:
            break
        here = os.path.dirname(here)
    return mods_repo


def split_mod(folder: str, mods_repo: str = ""):
    """(repo, mod) for a mod's folder in the mods repo, e.g. H:/Repos/moth-priest-mods/duskwing-moth,
    or just its name (duskwing-moth) when mods_repo is set (mods_repo_here: the worktree we stand in wins)."""
    mods_repo = mods_repo_here(mods_repo)
    if not os.path.isdir(os.path.join(folder, "mod")) and mods_repo and os.path.isdir(os.path.join(mods_repo, folder, "mod")):
        folder = os.path.join(mods_repo, folder)
    given, folder = folder, os.path.abspath(folder)
    if not os.path.isdir(os.path.join(folder, "mod")):
        a_name = not os.path.exists(folder) and os.sep not in given and "/" not in given
        if a_name and not mods_repo:
            raise Refused(f"'{given}' isn't a folder here, and \"mods_repo\" isn't set: give the mod's full path, "
                          f"or set \"mods_repo\" in mpm.local.json to your clone of moth-priest-mods.")
        if a_name:
            raise Refused(f"there's no mod '{given}' in the mods repo ({mods_repo}).")
        raise Refused(f"'{folder}' isn't a mod folder of the mods repo (it has no 'mod' folder).")
    return os.path.dirname(folder), os.path.basename(folder)


def plugins_of(folder: str) -> list:
    return sorted(n for n in os.listdir(folder) if n.lower().endswith(plugin.ENDINGS)) \
        if os.path.isdir(folder) else []


def blocker(exes) -> str:
    """Why changing files now isn't safe (a program that holds them open or saves over them), or ''."""
    for exe, why in exes:
        if running(exe):
            return why
    return ""


GAME_OR_CK = [(e, f"the game is running ({e}): it holds the mod's files open. Close it first.") for e in xedit.GAME_EXES] + \
             [(e, f"the Creation Kit is running ({e}): it could save over what's copied. Save, close it, then try again.")
              for e in xedit.CK_EXES]
CK_ONLY = GAME_OR_CK[len(xedit.GAME_EXES):]
