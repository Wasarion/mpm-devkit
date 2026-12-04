# MPM dev kit

Small command-line tools for making the Moth Priest mods. They join the tools we already use (the Creation Kit's helpers, Spriggit, our own build scripts), so the boring steps are done the same way every time.

It is kept apart from the Moth Priest plugin for MO2, which stays focused on mod lists. The mods themselves are in [moth-priest-mods](https://github.com/Wasarion/moth-priest-mods); the kit moved here from that repo's `tools/` folder on 4 Dec 2026, with its history.

```
python mpm.py              # lists the commands
python mpm.py <command> -h # help for one command
```

Only Python's standard library is used, so there is nothing to install.

## Commands

| Command | What it does | Runs where |
|---|---|---|
| `release` | Checks a mod and builds the same zips the GitHub release makes | on a clone of moth-priest-mods |
| `doctor` | Shows which tools and folders the kit can find | anywhere |
| `vanilla` | Finds files in the game's own archives and copies them out for reference | on the PC with the game |
| `voice` | Turns recorded lines (.wav) into the game's voice files with lip sync (.fuz) | on the PC with the game |
| `spriggit` | Plugins as readable text for the repo, and back (needs Spriggit) | wherever Spriggit is installed |

### `release`

```
python mpm.py release ../moth-priest-mods/duskwing-moth --check   # only check
python mpm.py release ../moth-priest-mods/duskwing-moth           # check, then build the zips in out/
```

It checks everything that goes into the zips: `mod/` and each folder in `optional/`.

**Errors** (nothing is built):
- the CHANGELOG has no section for the version;
- work files: Thumbs.db, .psd, .bak and similar;
- a path into a Windows user folder (`C:\Users\…`), or one of your private words (see *Settings*), in any file;
- a compiled script (.pex) that still holds a full source path, a user name or a PC name;
- a light plugin with records outside the light range (0x800–0xFFF);
- a navmesh the plugin adds that is missing from the navmesh index (NAVI), or a navmesh index without the plugin's navmeshes at all: the game can crash entering that cell.

**Warnings:**
- the CHANGELOG still says "Not released yet";
- a full plugin that could be light;
- a script without its .psc source;
- a texture without mipmaps, or with a size that isn't a power of two;
- a master the plugin didn't have before: in the Spriggit text in `<mod>/source/spriggit/`, or in the last release (the git tag `<mod>-v<version>`). The Creation Kit quietly adds a plugin as a master when you touch its navmesh while it's loaded;
- a light plugin whose header says the next new record gets an ID past 0xFFF (the CK would make it out of range);
- navmesh index entries for navmeshes the plugin doesn't have.

**Info:** each plugin's masters and record counts.

The zip names come from `.github/workflows/release-zip.yml`, so a local build and the GitHub release always agree. Zips are never overwritten without `--force`.

### `vanilla`

```
python mpm.py vanilla "*mothpriest*" --list                      # what is there
python mpm.py vanilla "textures/dlc01/clothes/blindmothpriest/*" --out "Moth Robe reference"
```

It searches only Bethesda's archives (`Skyrim - *.bsa`, Update, the DLCs, Creation Club), in the order the game loads them, so when two archives have the same file you get the one the game uses. Patterns use `*` wildcards; case and `/` or `\` don't matter. Files keep their game paths under `--out`, and are never overwritten without `--force`.

What comes out is Bethesda's: for reference on your PC only, never committed or released.

### `voice`

Put the recordings in a folder like this (`file` is the name the Creation Kit gives each line in its dialogue window):

```
Follower recordings\
  lines.csv
  FemaleNord\MPFollower_Greet_00000801_1.wav
```

`lines.csv` (Excel can save it):

```
voicetype,file,text
FemaleNord,MPFollower_Greet_00000801_1,"The lamps still burn."
```

```
py mpm.py voice "Follower recordings" --plugin "Moth Priest - Follower.esp" --out "<the mod's folder>" --with-wav-lip
```

For each line it makes the audio mono, 44.1 kHz and 16-bit (ffmpeg), makes the lip sync from the audio and the text (LipGenerator), compresses the audio (xWMAEncode), and packs both into the `.fuz` the game plays. The files land in `Sound\Voice\<plugin>\<voice type>\` in the mod. `--with-wav-lip` also keeps the `.wav` and `.lip`, which the Creation Kit uses. The tools come with the Creation Kit (`<game>\Tools\LipGen`) and run in a scratch folder that is removed afterwards. Nothing is overwritten without `--force`.

### `spriggit`

```
py mpm.py spriggit save lamp-book                     # every plugin in lamp-book/mod/ as text in lamp-book/source/spriggit/
py mpm.py spriggit to-text "My Mod.esp" --out "My Mod text"
py mpm.py spriggit to-plugin "My Mod text" --out "My Mod rebuilt.esp"
```

Commit the text with the plugin: the pull request then shows exactly which records changed. Spriggit is a separate free program (Mutagen-Modding, GPL-3.0); download its command-line version (`Spriggit.CLI.exe`, not the window version `Spriggit.exe`) and put the path to that file in `mpm.local.json` as `"spriggit"`. Its first run downloads its text format from NuGet, so it needs the internet once and the .NET SDK that format was built for (.NET 10 for Spriggit 0.41; the runtime alone isn't enough). The kit asks Spriggit for its version and uses the text format of the same version. `to-plugin` never overwrites without `--force`.

The text is for reviewing changes. Ship the plugin made in the CK or xEdit, not one rebuilt from the text: tested with Spriggit 0.41.0, a Lamp Book plugin rebuilt from its text had the same records and values, but the book text got Windows line breaks, one cell's fields came out in a different order, and the header's record count changed.

## On your PC

Clone this repo (or copy it, without the tests) to a folder next to the other modding tools, e.g. `<your modding folder>\Tools\mpm`. Run it from there with `py mpm.py <command>`.

## Settings

Things that differ per PC never go in the repo. Put them in `mpm.local.json` (next to `mpm.py`), which git ignores:

```json
{
  "game_dir": "X:\\Steam\\steamapps\\common\\Skyrim Special Edition",
  "spriggit": "X:\\Modding\\Tools\\Spriggit\\Spriggit.CLI.exe",
  "private_words": ["your Windows user name", "your PC's name"]
}
```

`game_dir` is found on its own on Windows when Skyrim is installed normally.

## Adding a command

Add one file to `mpm/commands/`, with `NAME`, `HELP`, `add_arguments(parser)` and `run(args, cfg)`. Nothing else needs to change. Add its tests to `tests/`.

## Tests

```
python -m unittest discover -s tests
```

To include the checks against the real mods, point `MPM_MODS_REPO` at a clone of moth-priest-mods. On GitHub they run for every pull request, with moth-priest-mods checked out next to the kit, followed by `release --check` on each mod.

## Credits

The checks for the Creation Kit's quiet changes (added masters, the header's next object ID, the navmesh index) follow the ideas of [AgentCreationKit](https://github.com/IronAdamant/AgentCreationKit) by IronAdamant (MIT License), written again for Skyrim SE. Skyrim's navmesh index layout is from xEdit's record definitions.

MIT license. Written by Claude (Anthropic) for SilentSilo45.
