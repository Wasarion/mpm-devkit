"""mpm doctor: shows which tools and folders the kit can find on this PC."""
import os
import platform
import sys

from .. import VERSION, config, papyrus, texconv

NAME = "doctor"
HELP = "show which tools and folders the kit can find on this PC"

LIPGEN = os.path.join("Tools", "LipGen", "LipGenerator")
WANTED = [  # (what, path inside the game folder)
    ("LipGenerator (lip files)", os.path.join(LIPGEN, "LipGenerator.exe")),
    ("FonixData.cdf (lip files)", os.path.join(LIPGEN, "FonixData.cdf")),
    ("xWMAEncode (voice audio)", os.path.join(LIPGEN, "xWMAEncode.exe")),
    ("ffmpeg (audio conversion)", os.path.join(LIPGEN, "ffmpeg.exe")),
    ("Archive.exe (BSA packing)", os.path.join("Tools", "Archive", "Archive.exe")),
    ("Skyrim - Meshes0.bsa (vanilla assets)", os.path.join("Data", "Skyrim - Meshes0.bsa")),
]


def run(args, cfg) -> int:
    print(f"MPM dev kit {VERSION}, Python {platform.python_version()} on {platform.system()}")
    print(f"Settings file: {cfg.source or 'none (optional: mpm.local.json)'}")
    print(f"Private words to block in releases: {len(cfg.private_words)}")
    game = cfg.game_dir
    print(f"Game folder: {game or 'not found (set game_dir in mpm.local.json)'}")
    for what, rel in WANTED:
        ok = bool(game) and os.path.exists(os.path.join(game, rel))
        print(f"  {'found    ' if ok else 'not found'}  {what}")
    spriggit = cfg.spriggit and os.path.isfile(cfg.spriggit)
    print(f"Spriggit: {'found' if spriggit else 'not found (optional; see the README)'}")
    for what, path in (("xEdit (SSEEdit.exe)", cfg.xedit), ("MO2 (ModOrganizer.exe)", cfg.mo2)):
        found = bool(path) and os.path.isfile(path)
        print(f"{what}: {'found' if found else 'not found (for mpm xedit; see the README)'}")
    exe = papyrus.compiler(cfg)
    found = bool(exe) and os.path.isfile(exe)
    print(f"Papyrus compiler: {'found' if found else 'not found (for mpm compile; comes with the Creation Kit)'}")
    sources = papyrus.game_sources(cfg)
    found = bool(sources) and os.path.isfile(os.path.join(sources, papyrus.FLAGS))
    print(f"  {'found    ' if found else 'not found'}  the game's script sources (Data/Source/Scripts, from the CK's Scripts.zip)")
    for folder in cfg.papyrus_imports:
        print(f"  {'found    ' if os.path.isdir(folder) else 'not found'}  more script sources: {folder}")
    exe = texconv.find(cfg)
    found = bool(exe) and os.path.isfile(exe)
    print(f"texconv: {'found' if found else 'not found (for mpm textures; comes with xEdit, or set texconv)'}")
    print(f"Our own plugins (mpm xedit runs on no others): {', '.join(cfg.own_plugins)}")
    print(f"Journal: {cfg.journal or 'off (on when the kit has mpm.local.json)'}")
    return 0
