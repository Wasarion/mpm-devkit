"""Checks a mod before release and builds its zips, the same way the GitHub release does.

The zip names come from .github/workflows/release-zip.yml, so the two can never disagree.
"""
import os
import re
import struct
import zipfile

from . import pex, plugin

WORKFLOW = os.path.join(".github", "workflows", "release-zip.yml")
JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}
JUNK_ENDINGS = (".psd", ".xcf", ".kra", ".bak", ".tmp", ".blend", ".blend1", "~")
PLUGIN_ENDINGS = (".esp", ".esm", ".esl")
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


def _files(top: str):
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


def _check_dds(data: bytes):
    if len(data) < 128 or data[:4] != b"DDS ":
        return "not a valid DDS texture"
    height, width = struct.unpack_from("<II", data, 12)
    mips = struct.unpack_from("<I", data, 28)[0]
    if width & (width - 1) or height & (height - 1):
        return f"size {width}x{height} is not a power of two"
    if mips <= 1 and max(width, height) > 64:
        return "has no mipmaps (it will shimmer at a distance)"
    return None


def check(repo: str, mod: str, version: str, private_words: list) -> list:
    """(level, text) pairs. level: 'error' (blocks a release), 'warning', 'info'."""
    out = []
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
        if not os.path.isdir(top) or not any(True for _ in _files(top)):
            out.append(("error", f"{mod}/{where}/ is missing or empty"))
            continue
        for path, rel in _files(top):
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
                sources = [p for p, r in _files(top) if os.path.basename(r).lower() == stem.lower()]
                if not sources:
                    out.append(("warning", f"{shown}: no source {stem} in the release (players can't read or fix it)"))
            elif low.endswith(PLUGIN_ENDINGS):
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
            elif low.endswith(".dds"):
                problem = _check_dds(data)
                if problem:
                    out.append(("warning", f"{shown}: {problem}"))
    return out


def _zip_folder(top: str, target: str) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for path, rel in _files(top):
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
