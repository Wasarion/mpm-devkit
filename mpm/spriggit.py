"""Spriggit: turn a plugin into readable text files and back.

With the text in the repo, a pull request shows exactly which records changed.
Spriggit (Mutagen-Modding, GPL-3.0) is a separate program; we only call it:
https://mutagen-modding.github.io/Spriggit/cli
The first run downloads its text-format package from NuGet, so it needs the internet once,
and the .NET SDK that package was built for (.NET 10 for Spriggit 0.41).
"""
import os
import re
import shutil
import subprocess
import tempfile

from . import plugin as plugin_file



def _reason(output: str) -> str:
    """Spriggit's own words about what went wrong, without its stack trace."""
    lines = output.splitlines()
    found = []
    for line in lines:
        if " ERR] " in line:
            said = line.split(" ERR] ", 1)[1].strip()
            if said and not said.startswith(("at ", "---", "File name:")):  # skip the stack trace
                found.append(said)
    if "Error:" in lines:
        after = lines[lines.index("Error:") + 1:]
        if after:
            found.append(after[0].strip())
    if not found:
        found = [line.strip() for line in lines if line.strip()][-1:] or ["no message"]
    return "\n  ".join(found)


def _run(exe: str, args: list, check: bool = True) -> str:
    scratch = tempfile.mkdtemp(prefix="mpm-spriggit-")
    try:
        done = subprocess.run([exe, *args], cwd=scratch, capture_output=True, text=True)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    output = (done.stdout or "") + (done.stderr or "")
    if check and done.returncode != 0:
        raise RuntimeError(f"Spriggit failed ({args[0]}):\n  {_reason(output)}")
    return output


def package_version(exe: str) -> str:
    """The text-format package to use: the one made for this Spriggit (it asks for it by number)."""
    # Spriggit 0.41 ends --version with exit code 1, so the answer is read whatever the code.
    found = re.search(r"\d+\.\d+\.\d+", _run(exe, ["--version"], check=False))
    if not found:
        raise RuntimeError("Spriggit didn't say its version (tried --version).")
    return found.group(0)


def _whole(path: str) -> str:
    """A relative path made whole: Spriggit runs in a scratch folder, so it would look for it there.
    A Windows path (C:/...) counts as whole on any system."""
    return path if os.path.isabs(path) or re.match(r"^[A-Za-z]:[\\/]", path) else os.path.abspath(path)


def _has_text(folder: str) -> bool:
    return os.path.isdir(folder) and bool(os.listdir(folder))


def to_text(exe: str, plugin: str, out_dir: str, version: str = "", force: bool = False) -> None:
    if _has_text(out_dir) and not force:
        raise FileExistsError(f"{out_dir} already holds text (use --force to replace it)")
    plugin, out_dir = _whole(plugin), _whole(out_dir)
    _run(exe, ["convert-from-plugin", "--InputPath", plugin, "--OutputPath", out_dir,
               "--GameRelease", "SkyrimSE", "--PackageName", "Spriggit.Yaml",
               "--PackageVersion", version or package_version(exe)])


def to_plugin(exe: str, text_dir: str, target: str, force: bool = False) -> None:
    if os.path.exists(target) and not force:
        raise FileExistsError(f"{target} is already there (use --force to replace)")
    text_dir, target = _whole(text_dir), _whole(target)
    _run(exe, ["convert-to-plugin", "--InputPath", text_dir, "--OutputPath", target])


def save(exe: str, mod_folder: str, force: bool = False) -> list:
    """Every plugin in <mod>/mod/ as text in <mod>/source/spriggit/<plugin name>/.
    Text already there is replaced only with force: commit it first, then git keeps the old version.
    All the targets are checked before anything is written, so a refusal leaves every one as it was."""
    mod_dir = os.path.join(mod_folder, "mod")
    plugins = sorted(n for n in os.listdir(mod_dir) if n.lower().endswith(plugin_file.ENDINGS)) \
        if os.path.isdir(mod_dir) else []
    targets = [os.path.join(mod_folder, "source", "spriggit", name) for name in plugins]
    there = [t for t in targets if _has_text(t)]
    if there and not force:
        raise FileExistsError(f"saved text is already there: {', '.join(there)}. "
                              "Commit it first (git keeps the old version), then use --force to replace it.")
    made = []
    version = package_version(exe) if plugins else ""
    for name, out in zip(plugins, targets):
        to_text(exe, os.path.join(mod_dir, name), out, version, force=True)
        made.append(out)
    return made
