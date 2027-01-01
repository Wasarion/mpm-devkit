"""Checks a mod before release and builds its zips, the same way the GitHub release does.

The zip names come from .github/workflows/release-zip.yml, so the two can never disagree.
"""
import os
import re
import struct
import subprocess
import tempfile
import zipfile

from . import navmesh, pex, plugin

WORKFLOW = os.path.join(".github", "workflows", "release-zip.yml")
JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}
JUNK_ENDINGS = (".psd", ".xcf", ".kra", ".bak", ".tmp", ".blend", ".blend1", "~")
_USER_PATH = re.compile(rb"[A-Za-z]:[\\/]+Users[\\/]+", re.IGNORECASE)
_USER_PATH16 = re.compile(rb"[A-Za-z]\x00:\x00(?:[\\/]\x00)+U\x00s\x00e\x00r\x00s\x00[\\/]\x00", re.IGNORECASE)
ZIP_DATE = (1980, 1, 1, 0, 0, 0)   # fixed, so the same files always give the same zip


def zip_names(repo: str) -> dict:
    """{mod folder: zip base name} from the release workflow's case block."""
    with open(os.path.join(repo, WORKFLOW), encoding="utf-8") as f:
        text = f.read()
    return dict(re.findall(r'^\s*([\w-]+)\)\s*NAME="([^"]+)"', text, re.MULTILINE))


def optional_zip_name(name: str, part: str, version: str) -> str:
    # like bash ${PART^}: upper-case only the first letter
    return f"{name}-{part[:1].upper()}{part[1:]}-{version}.zip"


def _changelog(repo: str, mod: str) -> str:
    path = os.path.join(repo, mod, "CHANGELOG.md")
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as f:
        return f.read()


def latest_version(repo: str, mod: str):
    m = re.search(r"^## (\d+\.\d+\.\d+)", _changelog(repo, mod), re.MULTILINE)
    return m.group(1) if m else None


def files_under(top: str):
    for folder, dirs, names in os.walk(top):
        dirs.sort()
        for name in sorted(names):
            path = os.path.join(folder, name)
            yield path, os.path.relpath(path, top).replace(os.sep, "/")


def _release_folders(repo: str, mod: str):
    """The folders that become zips: mod/ and every optional/<part>/."""
    folders = [("", os.path.join(repo, mod, "mod"))]
    opt = os.path.join(repo, mod, "optional")
    if os.path.isdir(opt):
        for part in sorted(os.listdir(opt)):
            if os.path.isdir(os.path.join(opt, part)):
                folders.append((part, os.path.join(opt, part)))
    return folders


def spriggit_masters(text: str) -> list:
    """The masters in Spriggit's RecordData.yaml (the plugin header as text):
    the '- Master: <name>' lines under 'MasterReferences:'."""
    masters, inside = [], False
    for line in text.splitlines():
        if line.strip() == "MasterReferences:":
            inside = True
        elif inside:
            found = re.match(r"\s*- Master:\s*(.+?)\s*$", line)
            if found:
                masters.append(found.group(1))
            elif not line.startswith("    "):   # anything but a list item's other fields ends the list
                break
    return masters


def last_release_tag(tags: list, mod: str, version: str):
    """The newest '<mod>-v<X.Y.Z>' tag that isn't newer than the version being checked."""
    def number(v):
        return tuple(int(n) for n in v.split("."))
    found = [(number(m.group(1)), tag) for tag in tags
             if (m := re.fullmatch(rf"{re.escape(mod)}-v(\d+\.\d+\.\d+)", tag))
             and number(m.group(1)) <= number(version)]
    return max(found)[1] if found else None


GIT_SECONDS = 120       # long enough for a fetch; a git that takes longer hangs (on a question nobody sees, say)


def run_git(repo: str, *args, given: bytes = b""):
    """git's output as bytes, or None when git isn't there, hangs or says no (not a clone, no such file). given: what it reads.
    GIT_OPTIONAL_LOCKS=0: `git status` would lock the repo for a moment to tidy its index, and a
    commit made at that moment by someone else would fail.
    Its output goes to a file, not a pipe: a program that git started can outlive it, and a pipe is
    read until that one has ended too, so a git that hangs would never be given up on."""
    try:
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as asked:
            asked.write(given)
            asked.seek(0)
            # no window: from the corner window (pyw, no console) each git would flash one up
            done = subprocess.run(["git", "-C", repo, *args], stdin=asked, stdout=out,
                                  stderr=subprocess.DEVNULL, timeout=GIT_SECONDS,
                                  env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out.seek(0)
            return out.read() if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _earlier_masters(repo: str, mod: str, where: str, rel: str, version: str):
    """[(what we compared with, its masters)]: the Spriggit text in <mod>/source/spriggit/,
    and the plugin as it was in the last release (its git tag)."""
    earlier = []
    yaml = os.path.join(repo, mod, "source", "spriggit", os.path.basename(rel), "RecordData.yaml")
    if os.path.isfile(yaml):
        with open(yaml, encoding="utf-8") as f:
            earlier.append(("the Spriggit text in source/spriggit/", spriggit_masters(f.read())))
    tags = run_git(repo, "tag", "--list", f"{mod}-v*")
    tag = last_release_tag(tags.decode("utf-8", "replace").split(), mod, version) if tags else None
    if tag:
        old = run_git(repo, "show", f"{tag}:{mod}/{where}/{rel}")
        if old:
            try:
                earlier.append((f"the last release ({tag})", plugin.read(old).masters))
            except ValueError:
                pass
    return earlier


def _check_masters(shown: str, masters: list, earlier: list) -> list:
    if not earlier:
        return [("info", f"{shown}: nothing to compare the masters with (no Spriggit text, no release tag)")]
    out = []
    for source, before in earlier:
        added = [m for m in masters if m not in before]
        if added:
            out.append(("warning", f"{shown}: master(s) not in {source}: {', '.join(added)}. The Creation Kit adds "
                                   "a plugin as a master when you touch its navmesh while it's loaded: unless you "
                                   "meant it, remove it (xEdit: Clean Masters) before release"))
        else:
            out.append(("info", f"{shown}: no new master since {source}"))
    return out


# What a texture is for, from its name's ending, and what Skyrim SE's own textures of that kind use
# (sampled from the vanilla archives, 5 Dec 2026): every normal map (_n) is BC3, with the shine
# (specular) mask in its alpha; environment maps (_e) are cube maps; nothing is sRGB; above 4096 is
# next to none (one at 8192).
DDS_FOURCC = {b"DXT1": "BC1", b"DXT3": "BC2", b"DXT5": "BC3", b"ATI1": "BC4", b"BC4U": "BC4",
              b"ATI2": "BC5", b"BC5U": "BC5"}
DDS_DXGI = {71: "BC1", 72: "BC1 sRGB", 74: "BC2", 75: "BC2 sRGB", 77: "BC3", 78: "BC3 sRGB", 80: "BC4", 81: "BC4",
            83: "BC5", 84: "BC5", 98: "BC7", 99: "BC7 sRGB", 28: "RGBA8", 29: "RGBA8 sRGB", 87: "BGRA8",
            91: "BGRA8 sRGB", 88: "BGRX8", 93: "BGRX8 sRGB", 61: "R8", 95: "BC6H", 96: "BC6H",
            2: "RGBA32F", 10: "RGBA16F", 41: "R32F", 54: "R16F"}
DDS_THE_GAME_USES = {"BC1", "BC2", "BC3", "BC4", "BC5", "BC7", "RGBA8", "BGRA8", "BGRX8", "R8",
                     "plain 24-bit", "plain 32-bit", "plain 32-bit with alpha"}
DDS_NO_ALPHA = {"BC1", "BC4", "BC5", "BGRX8", "R8", "plain 24-bit", "plain 32-bit"}
DDS_BIGGEST = 4096


def dds_info(data: bytes):
    """(width, height, mipmaps, format, cube map) of a DDS file, from its header."""
    height, width = struct.unpack_from("<II", data, 12)
    mips = struct.unpack_from("<I", data, 28)[0]
    flags, fourcc, bits = struct.unpack_from("<I4sI", data, 80)
    cube = bool(struct.unpack_from("<I", data, 112)[0] & 0x200)
    if fourcc == b"DX10" and len(data) >= 148:
        dxgi = struct.unpack_from("<I", data, 128)[0]
        fmt = DDS_DXGI.get(dxgi, f"DXGI format {dxgi}")
        cube = cube or bool(struct.unpack_from("<I", data, 136)[0] & 0x4)
    elif flags & 0x4:
        fmt = DDS_FOURCC.get(fourcc, fourcc.decode("latin-1").strip("\0") or "an unknown format")
    else:
        fmt = {24: "plain 24-bit", 32: "plain 32-bit with alpha" if flags & 0x1 else "plain 32-bit"}.get(bits, f"plain {bits}-bit")
    return width, height, mips, fmt, cube


def _texture_kind(rel: str) -> str:
    stem = os.path.splitext(os.path.basename(rel))[0].lower()
    for ending in ("_msn", "_n", "_e"):
        if stem.endswith(ending):
            return ending
    return ""


def _check_dds(data: bytes, rel: str = "") -> list:
    """(level, text) pairs about one texture. rel is its path in the mod: its name's ending says what it's for."""
    if len(data) < 128 or data[:4] != b"DDS ":
        return [("warning", "not a valid DDS texture")]
    width, height, mips, fmt, cube = dds_info(data)
    out = []
    if width & (width - 1) or height & (height - 1):
        out.append(("warning", f"size {width}x{height} is not a power of two"))
    if mips <= 1 and max(width, height) > 64:
        out.append(("warning", "has no mipmaps (it will shimmer at a distance)"))
    if max(width, height) > DDS_BIGGEST:
        out.append(("warning", f"{width}x{height}: heavy on video memory; the game's own textures are "
                               f"nearly all {DDS_BIGGEST} or smaller (save it at {DDS_BIGGEST} or less)"))
    if fmt.endswith("sRGB"):
        out.append(("warning", f"{fmt}: an sRGB format; none of the game's own textures is sRGB, so colours can come "
                               "out wrong (save it without sRGB)"))
    elif fmt not in DDS_THE_GAME_USES:
        out.append(("warning", f"{fmt}: not a format Skyrim SE's textures use (BC1, BC3, BC5, BC7 or plain 8-bit "
                               "colour); the game may not show it"))
    kind = _texture_kind(rel)
    if kind == "_n" and fmt == "BC4":
        out.append(("warning", "a normal map in BC4, which has one channel: a normal map needs three (BC3 or BC7)"))
    elif kind == "_n" and fmt in DDS_NO_ALPHA:
        out.append(("info", f"a normal map in {fmt}, which has no alpha: Skyrim keeps the shine (specular) mask "
                            "in a normal map's alpha, so the surface stays matte. Fine if that's meant; "
                            "otherwise save it as BC3 or BC7 with the mask in alpha"))
    if kind == "_e" and not cube:
        out.append(("info", "an environment map (_e) that isn't a cube map; the game's own _e textures nearly all are"))
    return out


def _check_voices(repo: str, mod: str, builds: str) -> list:
    """A mod with dialogue text (mpm/dialogue.py): stand-in voices about to ship, lines with no voice,
    and AI voices the mod's README doesn't mention. Read from what the studio shows (mpm/dialogue_state.py)."""
    from . import dialogue_state    # here: it reads the whole dialogue, which most releases don't have
    state = dialogue_state.mod_dialogue(repo, mod, builds)
    if not state:
        return []
    if state["errors"]:
        return [("warning", f"dialogue: the text has {len(state['errors'])} problem(s), so its voices weren't "
                            f"checked: run mpm dialogue check {mod}")]
    voices = [r["voice"] for t in state["topics"] for line in t["lines"] for r in line["responses"]]
    out = []
    n = state["counts"]["stand_ins"]
    if n:
        out.append(("warning", f"dialogue: {n} voice file(s) in the mod are stand-ins (Windows' own speech, "
                               "mpm dialogue stand-in): record them, or mark the line 'voice: ai' if a speech "
                               "program's voice is meant"))
    n = voices.count("missing")
    if n:
        out.append(("warning", f"dialogue: {n} response(s) have no voice file: the game says them silently"))
    n = voices.count("no id")
    if n:
        out.append(("info", f"dialogue: {n} response(s) aren't built yet, so their voice files can't be "
                            "checked: run mpm dialogue build --apply"))
    n = state["counts"]["ai"]
    if n:
        readme = os.path.join(repo, mod, "README.md")
        text = ""
        if os.path.isfile(readme):
            with open(readme, encoding="utf-8", errors="replace") as f:
                text = f.read()
        if re.search(r"\bAI\b", text):
            out.append(("info", f"dialogue: {n} response(s) have an AI voice, and README.md says AI"))
        else:
            out.append(("warning", f"dialogue: {n} response(s) have an AI voice ('voice: ai'): say so in "
                                   "README.md and on the mod's page, so players know"))
    return out


def _check_navmeshes(repo: str, mod: str, builds: str) -> list:
    """One warning for each navmesh of the mod's plugins with a fault the game's own doesn't have (mpm navmesh tells more)."""
    top, out = os.path.join(repo, mod, "source", "spriggit"), []
    reference = os.path.join(builds, "vanilla-reference", "spriggit") if builds else ""
    without = "" if os.path.isdir(reference) else " (or a fault of the game's own: its text isn't here to compare with)"
    for name in sorted(os.listdir(top)) if os.path.isdir(top) else []:
        folder = os.path.join(top, name)
        for cell, path in navmesh.cells(folder, ""):
            try:
                games = navmesh.games_own(reference, folder, path)
                for nav in navmesh.in_text(navmesh.read_text(path)):
                    found = navmesh.new_faults(nav, games)
                    if found:
                        kinds = ", ".join(f"{kind} ({sum(f.kind == kind for f in found)})" for kind in dict.fromkeys(f.kind for f in found))
                        out.append(("warning", f"{cell}, navmesh {nav.form[:6]}: {kinds}: py mpm.py navmesh {mod} --cell {cell}"
                                               + ("" if nav.form.endswith(name) else without)))
            except navmesh.Broken as e:
                out.append(("warning", f"{cell}: can't read a navmesh of it: {e}"))
    return out


def check(repo: str, mod: str, version: str, private_words: list, builds: str = "") -> list:
    """(level, text) pairs. level: 'error' (blocks a release), 'warning', 'info'.
    With builds (the kit's builds folder), a mod's dialogue voices are checked too (_check_voices)."""
    out = _check_voices(repo, mod, builds) if builds else []
    out += _check_navmeshes(repo, mod, builds)
    names = zip_names(repo)
    if mod not in names:
        out.append(("error", f"{WORKFLOW} has no zip name for '{mod}': add it to the case block"))
    text = _changelog(repo, mod)
    section = re.search(rf"^## {re.escape(version)}\b(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not section:
        out.append(("error", f"{mod}/CHANGELOG.md has no section '## {version}'"))
    elif re.search(r"not released yet", section.group(1), re.IGNORECASE):
        out.append(("warning", f"CHANGELOG {version} still says 'Not released yet'"))
    words = [w.lower().encode("utf-8") for w in private_words]
    words16 = [w.lower().encode("utf-16-le") for w in private_words]
    for part, top in _release_folders(repo, mod):
        where = f"optional/{part}" if part else "mod"
        if not os.path.isdir(top) or not any(True for _ in files_under(top)):
            out.append(("error", f"{mod}/{where}/ is missing or empty"))
            continue
        for path, rel in files_under(top):
            shown = f"{where}/{rel}"
            low = rel.lower()
            if os.path.basename(low) in JUNK_NAMES or low.endswith(JUNK_ENDINGS):
                out.append(("error", f"{shown}: a work file that should not be released"))
                continue
            with open(path, "rb") as f:
                data = f.read()
            if _USER_PATH.search(data) or _USER_PATH16.search(data):
                out.append(("error", f"{shown}: contains a path into a Windows user folder"))
            low_data = data.lower()
            if any(w in low_data for w in words) or any(w in low_data for w in words16):
                out.append(("error", f"{shown}: contains one of your private words (mpm.local.json)"))
            if low.endswith(".pex"):
                try:
                    for problem in pex.problems(pex.read(data)):
                        out.append(("error", f"{shown}: {problem}"))
                except ValueError as e:
                    out.append(("error", f"{shown}: {e}"))
                stem = os.path.splitext(os.path.basename(rel))[0] + ".psc"
                sources = [p for p, r in files_under(top) if os.path.basename(r).lower() == stem.lower()]
                if not sources:
                    out.append(("warning", f"{shown}: no source {stem} in the release (players can't read or fix it)"))
            elif low.endswith(plugin.ENDINGS):
                try:
                    info = plugin.read(data)
                except ValueError as e:
                    out.append(("error", f"{shown}: {e}"))
                    continue
                kind = "light" if info.light else ("master" if info.master else "full")
                out.append(("info", f"{shown}: {kind} plugin, {len(info.own_ids)} new record(s), "
                                    f"{info.overrides} override(s), masters: {', '.join(info.masters) or 'none'}"))
                for level, problem in plugin.problems(info):
                    out.append((level, f"{shown}: {problem}"))
                out += _check_masters(shown, info.masters, _earlier_masters(repo, mod, where, rel, version))
            elif low.endswith(".dds"):
                for level, problem in _check_dds(data, rel):
                    out.append((level, f"{shown}: {problem}"))
    return out


def _zip_folder(top: str, target: str) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for path, rel in files_under(top):
            info = zipfile.ZipInfo(rel, ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with open(path, "rb") as f:
                z.writestr(info, f.read())


def build_zips(repo: str, mod: str, version: str, out_dir: str, force: bool = False) -> list:
    name = zip_names(repo)[mod]
    plan = []
    for part, top in _release_folders(repo, mod):
        zip_name = optional_zip_name(name, part, version) if part else f"{name}-{version}.zip"
        plan.append((top, os.path.join(out_dir, zip_name)))
    taken = [t for _, t in plan if os.path.exists(t)]
    if taken and not force:
        raise FileExistsError("already there (use --force to replace): " + ", ".join(taken))
    os.makedirs(out_dir, exist_ok=True)
    for top, target in plan:
        _zip_folder(top, target)
    return [t for _, t in plan]
