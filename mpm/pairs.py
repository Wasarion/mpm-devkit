"""Which plugins in the repo are known to match their text (<mod>/source/spriggit/<plugin>/).

`text-done` builds the plugin from the text, so it must know that the text isn't the older of the two: the CK, xEdit or a
`pull` change the plugin alone, and building it then would lose their work. Whatever writes both sides (`text-done`,
`spriggit save`, `layout write`) remembers the plugin's id here, in <builds>/pairs.json. A committed plugin counts as
matching too: we commit the two together.
"""
import json
import os

from . import build, mo2sync, release

MOST = 200          # ids kept, the newest last


def _file(cfg) -> str:
    return os.path.join(build.builds_dir(cfg), "pairs.json")


def _ids(cfg) -> list:
    try:
        with open(_file(cfg), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return [i for i in data if isinstance(i, str)] if isinstance(data, list) else []


def _id(path: str) -> str:
    return mo2sync.git_blob(mo2sync.content_of(path))


def remember(cfg, path: str) -> None:
    """This plugin and its text are the same now."""
    own = _id(path)
    ids = [i for i in _ids(cfg) if i != own] + [own]
    os.makedirs(os.path.dirname(_file(cfg)), exist_ok=True)
    with open(_file(cfg) + ".new", "w", encoding="utf-8") as f:
        json.dump(ids[-MOST:], f, indent=1)
    os.replace(_file(cfg) + ".new", _file(cfg))


def ours(cfg, path: str) -> bool:
    """Did the kit write this plugin together with its text?"""
    return _id(path) in _ids(cfg)


def matches(cfg, repo: str, path: str) -> bool:
    """Does the text know everything in this plugin of the repo?"""
    if ours(cfg, path):
        return True
    committed = release.run_git(repo, "show", "HEAD:" + os.path.relpath(path, repo).replace(os.sep, "/"))
    return committed is not None and mo2sync.git_blob(committed) == _id(path)
