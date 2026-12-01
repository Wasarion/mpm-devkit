# MPM dev kit

Small command-line tools for making the Moth Priest mods. They join the tools we already use (the Creation Kit's helpers, Spriggit, our own build scripts), so the boring steps are done the same way every time.

It is kept apart from the Moth Priest plugin for MO2, which stays focused on mod lists.

```
python tools/mpm.py              # lists the commands
python tools/mpm.py <command> -h # help for one command
```

Only Python's standard library is used, so there is nothing to install.

## Commands

| Command | What it does | Runs where |
|---|---|---|
| `release` | Checks a mod and builds the same zips the GitHub release makes | in the repo (Claude's workspace, or any clone) |
| `doctor` | Shows which tools and folders the kit can find | anywhere |
| `vanilla` | Finds files in the game's own archives and copies them out for reference | on the PC with the game |

Coming next, one pull request each:
- `voice`: recorded lines into lip-synced voice files;
- `spriggit`: plugins as readable text in the repo.

### `release`

```
python tools/mpm.py release witch-moth --check   # only check
python tools/mpm.py release witch-moth           # check, then build the zips in out/
```

It checks everything that goes into the zips: `mod/` and each folder in `optional/`.

**Errors** (nothing is built):
- the CHANGELOG has no section for the version;
- work files: Thumbs.db, .psd, .bak and similar;
- a path into a Windows user folder (`C:\Users\…`), or one of your private words (see *Settings*), in any file;
- a compiled script (.pex) that still holds a full source path, a user name or a PC name;
- a light plugin with records outside the light range (0x800–0xFFF).

**Warnings:**
- the CHANGELOG still says "Not released yet";
- a full plugin that could be light;
- a script without its .psc source;
- a texture without mipmaps, or with a size that isn't a power of two.

**Info:** each plugin's masters and record counts.

The zip names come from `.github/workflows/release-zip.yml`, so a local build and the GitHub release always agree. Zips are never overwritten without `--force`.

### `vanilla`

```
python mpm.py vanilla "*mothpriest*" --list                      # what is there
python mpm.py vanilla "textures/dlc01/clothes/blindmothpriest/*" --out "Moth Robe reference"
```

It searches only Bethesda's archives (`Skyrim - *.bsa`, Update, the DLCs, Creation Club), in the order the game loads them, so when two archives have the same file you get the one the game uses. Patterns use `*` wildcards; case and `/` or `\` don't matter. Files keep their game paths under `--out`, and are never overwritten without `--force`.

What comes out is Bethesda's: for reference on your PC only, never committed or released.

## On your PC

The PC has no git, so after each merged change the kit is copied (without the tests) to a folder next to the other modding tools, e.g. `<your modding folder>\Tools\mpm`. Run it from there with `py mpm.py <command>`.

## Settings

Things that differ per PC never go in the repo. Put them in `tools/mpm.local.json`, which git ignores:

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
python -m unittest discover -s tools/tests
```

They also run on GitHub for every pull request that touches `tools/`.

MIT license. Written by Claude (Anthropic) for SilentSilo45.
