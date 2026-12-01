"""Spriggit: turn a plugin into readable text files and back.

With the text in the repo, a pull request shows exactly which records changed.
Spriggit (Mutagen-Modding, GPL-3.0) is a separate program; we only call it:
https://mutagen-modding.github.io/Spriggit/cli
The first run downloads its text-format package from NuGet, so it needs the internet once.
"""
import os
import shutil
import subprocess
import tempfile

PLUGIN_ENDINGS = (".esp", ".esm", ".esl")


def _run(exe: str, args: list) -> None:
    scratch = tempfile.mkdtemp(prefix="mpm-spriggit-")
    try:
        done = subprocess.run([exe, *args], cwd=scratch, capture_output=True, text=True)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip().splitlines()[-1:] or ["no message"]
        raise RuntimeError(f"Spriggit failed ({args[0]}): {detail[0]}")


def to_text(exe: str, plugin: str, out_dir: str) -> None:
    _run(exe, ["convert-from-plugin", "--InputPath", plugin, "--OutputPath", out_dir,
               "--GameRelease", "SkyrimSE", "--PackageName", "Spriggit.Yaml"])


def to_plugin(exe: str, text_dir: str, target: str, force: bool = False) -> None:
    if os.path.exists(target) and not force:
        raise FileExistsError(f"{target} is already there (use --force to replace)")
    _run(exe, ["convert-to-plugin", "--InputPath", text_dir, "--OutputPath", target])


def save(exe: str, mod_folder: str) -> list:
    """Every plugin in <mod>/mod/ as text in <mod>/source/spriggit/<plugin name>/.
    The text is meant to be committed, so it is refreshed each time (git keeps the old versions)."""
    mod_dir = os.path.join(mod_folder, "mod")
    plugins = sorted(n for n in os.listdir(mod_dir) if n.lower().endswith(PLUGIN_ENDINGS)) \
        if os.path.isdir(mod_dir) else []
    made = []
    for name in plugins:
        out = os.path.join(mod_folder, "source", "spriggit", name)
        to_text(exe, os.path.join(mod_dir, name), out)
        made.append(out)
    return made
