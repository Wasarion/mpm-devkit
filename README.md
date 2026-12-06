# MPM dev kit

Small command-line tools for making mods. They join tools already in use (the Creation Kit's helpers, Spriggit, build scripts), so the boring steps are done the same way every time.

It is kept apart from the Moth Priest plugin for MO2, which stays focused on mod lists. The mods themselves are in [moth-priest-mods](https://github.com/Wasarion/moth-priest-mods); the kit moved here from that repo's `tools/` folder on 4 Dec 2026, with its history.

```
py mpm.py              # lists the commands
py mpm.py <command> -h # help for one command
```

Today only Python's standard library is used, so there is nothing to install. Other languages (C++, Rust…) may be used where they are clearly better for a task; such a part says in this README what it needs to build and run.

## Start here

The kit is made for the Moth Priest mods ([moth-priest-mods](https://github.com/Wasarion/moth-priest-mods)): by default it only works on plugins named `Moth Priest - *` (the `own_plugins` setting changes that). It's for Skyrim Special Edition on Windows, with Mod Organizer 2 (MO2).

The paths below use `X:\Modding\…` as an example: use your own.

### 1. Set it up once

1. **Python 3.12 or newer**, from [python.org](https://www.python.org/downloads/). In the installer, keep "py launcher" ticked: it gives you the `py` and `pyw` commands used below.
2. **The kit:** in PowerShell, `git clone https://github.com/Wasarion/mpm-devkit X:\Modding\Tools\mpm` (needs [Git](https://git-scm.com/download/win)). Or, on this repo's GitHub page, *Code → Download ZIP*, unpack it, and rename the folder `mpm-devkit-main` to `mpm`. That folder is "the kit's folder" below: `mpm.py` is in it.
3. **The mods:** the same way, `git clone https://github.com/Wasarion/moth-priest-mods X:\Modding\Repos\moth-priest-mods`. Many commands read the mods from there.
4. **Your settings:** open PowerShell in the kit's folder (see 3 below) and run `py mpm.py setup`. It looks for everything the kit uses (the game, MO2, xEdit, Spriggit, your clones) and shows what it found and where. For what it can't find, it says what it's for and where to get it, and asks you for its path (paste it as you copy it; Enter skips). It adds your Windows user name and your PC's name to `private_words` (words a release must never contain), without printing them. Then it shows the settings and writes them to `mpm.local.json` only when you say yes, and offers the Moth window shortcut (step 7). Run it again any time: it keeps what's in the file and only adds (see [setup](#setup)).

   The file stays on your PC: git ignores it, so it's never uploaded. You can also write it by hand (see [Settings](#settings)).
5. **Check:** open PowerShell in the kit's folder (see 3 below) and run `py mpm.py doctor`. It looks at everything the kit uses and, for each thing missing, says what it's for and exactly how to fix it; then which commands can run on this PC. Fix from the top and run it again until it says "Every command can run on this PC." (see [doctor](#doctor)).
6. **MO2's Mod Dev profile:** the kit only does mod work in an MO2 profile named **Mod Dev**, never in the profile you play with. In MO2, *Profiles…* → copy your profile and name the copy `Mod Dev`. Each mod you work on gets a working copy there: an MO2 mod named `[WIP] Moth Priest - <name>`, turned on in Mod Dev only (MO2: right-click the mod list → *Create empty mod*). `deploy` fills it from the repo; `pull` brings it back.
7. **The Moth window shortcut:** `py mpm.py setup` offers it; `py mpm.py corner --shortcut` makes it too. It puts a **Moth window** shortcut on your Desktop and in the Start menu.

### 2. Every modding session

1. Open MO2 with the **Mod Dev** profile.
2. Click **Moth window** (Desktop or Start menu; if there's none, do step 1.7 first). The small window shows whether everything is ready, what's running, the last result, test results and our Papyrus errors.
3. Click **Open studio** in it for the full page in your browser; it starts the studio if none is running. **Journal** opens the same page at its journal: the latest runs, and all one printed when you click it. (`py mpm.py studio` starts one by hand; its page is `http://127.0.0.1:8471/`.)
4. Work. Every `mpm` run is written down, so the Moth window, the studio and `py mpm.py journal` show what happened.

### 3. Running a command

You type the kit's commands in PowerShell. The Moth window and the studio only show what's going on: they don't run commands.

- **Open PowerShell in the kit's folder:** in File Explorer, go to the kit's folder, click the address bar, type `powershell` and press Enter (or right-click an empty spot in the folder: *Open in Terminal*).
- `py mpm.py` lists every command; `py mpm.py <command> -h` explains one.
- **From another folder**, give the full path: `py X:\Modding\Tools\mpm\mpm.py ready`.
- `py` shows what a command prints. `pyw` runs it without a console window (that's how the Moth window starts).
- **`<mod>`** in a command is the mod's folder name in moth-priest-mods, such as `duskwing-moth` (this works once `mods_repo` is set; without it, give the folder's full path).
- **Exit codes**, the same for every command: `0` done, `1` problems found (or a step failed), `2` refused, with nothing done and a line `Refused: <why>`.

### 4. Where everything is

| What | Where |
|---|---|
| The kit | the kit's folder: `mpm.py`, and the code in `mpm\` |
| Your settings | `mpm.local.json`, in the kit's folder |
| What every run did | `journal\` in the kit's folder: `journal.jsonl` (one line a run) and `runs\` (all each run printed). Or `py mpm.py journal`, or the studio's Journal |
| What the kit makes | `builds\` in the kit's folder, one folder per mod: built files, `tests\<when>\` (each test run's screenshots and `results.json`), `dialogue\` (a built plugin), `voice\` (the lines to record); also `vanilla-reference\` (`mpm vanilla`) and `crashes\` (the details of an error the kit didn't expect) |
| Release zips | `out\` in your moth-priest-mods clone (`release` without `--check`; `--out` puts them elsewhere) |
| Files `deploy` replaced in MO2 | `backups\` in the kit's folder |
| The mods' sources | your clone of moth-priest-mods (`mods_repo` in `mpm.local.json`) |
| The mods in the game | MO2's mods folder, in each `[WIP] Moth Priest - …` mod (MO2: right-click the mod → *Open in Explorer*) |
| The Moth window | Desktop and Start menu shortcut; its place on screen and height are kept in `builds\corner.json`, its icon is `builds\moth.ico` |
| The studio | `http://127.0.0.1:8471/` while it runs (*Open studio* in the Moth window starts it) |
| The game's Papyrus log | `Documents\My Games\Skyrim Special Edition\Logs\Script\Papyrus.0.log`; `py mpm.py papyrus-log show` shows our mods' lines |

`journal\`, `builds\` and `backups\` are made when they're first needed. They're never in the repo.

### 5. I want to…

| I want to… | Run |
|---|---|
| see if everything is ready to mod | `py mpm.py ready` |
| see the kit's state while I work | the Moth window; `py mpm.py studio` |
| see what ran and how it went | `py mpm.py journal` |
| check a mod before a release | `py mpm.py release <mod> --check` |
| build a mod's files from its sources | `py mpm.py build <mod>` (add `--apply` to write) |
| compile Papyrus scripts | `py mpm.py compile <scripts folder> --out <folder>` |
| turn pictures into game textures (.dds) | `py mpm.py textures <pictures> --out <folder>` |
| put a mod into MO2 to try it | `py mpm.py deploy <mod>` (add `--apply` to copy) |
| bring the Creation Kit's work back into the repo | `py mpm.py pull <mod>` (add `--apply` to copy), then commit the change with git |
| test a mod in the running game | `py mpm.py test <mod>` |
| check, build or voice a quest's dialogue | `py mpm.py dialogue check <mod>` (then `build`, `script`) |
| write a quest's stages, journal and objectives | a table in `<mod>/dialogue/stages.md`, then `py mpm.py dialogue check <mod>` and `build` |
| make voice files from recordings | `py mpm.py voice <recordings folder> --plugin <plugin> --out <mod folder>` (see [voice](#voice) for the folder's layout) |
| run xEdit's error check on our plugin | close MO2, then `py mpm.py xedit check_errors "<plugin>"` |
| turn Papyrus logging on or off | `py mpm.py papyrus-log on` / `off` |
| look at a vanilla file for reference | `py mpm.py vanilla "<pattern>" --list` |
| set the kit up on this PC (or add what's new to its settings) | `py mpm.py setup` |
| see what's missing on this PC, and how to fix it | `py mpm.py doctor` (`--for xedit`: only what one command needs) |

Each command's details are below, under [Commands](#commands). Commands that change files show what they'd do first: they change things only with `--apply` (or as their help says), and never replace a file without `--force`.

### 6. When something doesn't work

- **"py is not recognized":** Python isn't installed with the py launcher. Run the Python installer again, choose *Modify*, and tick "py launcher".
- **Nothing happens when I start the Moth window:** use the shortcut, or give `pyw` the full path to `mpm.py`. From the wrong folder, `pyw mpm.py corner` can't find `mpm.py` and, without a console, can't tell you.
- **A command says "Refused: …":** the line says why. Refusing is the kit being careful: a program open that holds the files, the wrong MO2 profile, a file that would be replaced.
- **The kit can't find a tool or folder, or a command refuses:** `py mpm.py doctor` (or `py mpm.py doctor --for <command>`) says what's missing and the fix.
- **"mpm.local.json isn't valid JSON …":** the line says where. The usual cause is a path with single backslashes: in JSON a `\` is written twice (`"X:\\Modding\\Tools"`), or use `/` (`"X:/Modding/Tools"`). Or run `py mpm.py setup`: it makes the file again (and keeps the broken one in `backups\`).
- **"… isn't a setting the kit knows":** a typo in `mpm.local.json`; the line says which setting it may have meant.
- **"stopped on an error the kit doesn't expect":** a bug in the kit. The line says where the details went (`builds\crashes\`): send that file with a bug report.
- **Something went wrong earlier:** `py mpm.py journal` shows each run and all it printed.

## Commands

| Command | What it does | Runs where |
|---|---|---|
| `release` | Checks a mod and builds the same zips the GitHub release makes | on a clone of moth-priest-mods |
| `setup` | Sets the kit up on this PC: finds what it can, asks for the rest, writes `mpm.local.json` when you say yes | on the PC where the kit runs |
| `doctor` | Is this PC set up for the kit? What's missing, what it's for, and how to fix it | anywhere |
| `vanilla` | Finds files in the game's own archives and copies them out for reference | on the PC with the game |
| `pack` | Packs a mod's loose files into one archive (BSA) named after its plugin, and checks it | anywhere |
| `voice` | Turns recorded lines (.wav) into the game's voice files with lip sync (.fuz) | on the PC with the game |
| `spriggit` | Plugins as readable text for the repo, and back (needs Spriggit) | wherever Spriggit is installed |
| `dialogue` | Reads a quest's dialogue and its stages (journal, objectives) written as text, checks them, builds its records into the plugin (with Spriggit), and lists its lines to record | check anywhere; build where Spriggit is installed |
| `xedit` | Runs an xEdit script on one of our plugins without anyone clicking | on the PC, through MO2's Mod Dev profile |
| `papyrus-log` | Turns Papyrus logging on or off, and shows our mods' lines from the log, for testing scripts | on the PC, MO2's Mod Dev profile |
| `journal` | Shows the latest mpm runs and what came of them (every run is written down) | on the PC where the kit is set up |
| `studio` | A page in your browser that shows what's going on while we make a mod | on the PC where the kit is set up |
| `deploy` | Copies a mod from the repo into its `[WIP]` mod in MO2, to test it | on the PC, MO2's Mod Dev profile |
| `pull` | Brings a `[WIP]` mod in MO2 (the Creation Kit's work) back into the repo | on the PC, MO2's Mod Dev profile |
| `compile` | Compiles Papyrus scripts (.psc to .pex) with the Creation Kit's compiler, and takes your user name, PC name and paths out of them | on the PC with the Creation Kit |
| `textures` | Turns pictures (PNG...) into game textures (.dds) with texconv | on the PC with xEdit (texconv comes with it) |
| `build` | Makes a mod's files from its sources with the steps in its `mod.json`, only what changed | on the PC, in the mods repo |
| `test` | Runs a mod's tests (in its `mod.json`, and one per line of its dialogue text) in the running game, through DevBench | on the PC, the game running from MO2's Mod Dev profile |
| `ready` | Is everything ready to mod? The check at the start of a modding session | on the PC where the kit is set up |
| `corner` | A small window in a corner of the screen that shows what the kit is doing | on the PC where the kit is set up |

### `release`

```
py mpm.py release duskwing-moth --check   # only check (a name needs "mods_repo"; a full path always works)
py mpm.py release duskwing-moth           # check, then build the zips in out/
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
- a texture in an sRGB format, in a format Skyrim SE's textures don't use (BC6H, float), or larger than 4096;
- a normal map (`_n`) in BC4, which has one channel where a normal map needs three. A normal map without alpha (BC1, BC5, 24-bit) is only a note: Skyrim keeps the shine (specular) mask in a normal map's alpha, so without it the surface stays matte. An environment map (`_e`) that isn't a cube map is a note too. These rules follow what the game's own textures use: in a sample of about 8,000 vanilla textures, every normal map was BC3 with alpha, nearly all `_e` were cube maps, none was sRGB, and one was larger than 4096;
- a master the plugin didn't have before: in the Spriggit text in `<mod>/source/spriggit/`, or in the last release (the git tag `<mod>-v<version>`). The Creation Kit quietly adds a plugin as a master when you touch its navmesh while it's loaded;
- a light plugin whose header says the next new record gets an ID past 0xFFF (the CK would make it out of range);
- a plugin whose header's next object ID is behind its newest record (a plugin written by a script can leave it so; xEdit skips used IDs, the CK might not);
- navmesh index entries for navmeshes the plugin doesn't have.

**Info:** each plugin's masters and record counts.

The zip names come from `.github/workflows/release-zip.yml`, so a local build and the GitHub release always agree. Zips are never overwritten without `--force`.

### `vanilla`

```
python mpm.py vanilla "*mothpriest*" --list                      # what is there
python mpm.py vanilla "textures/dlc01/clothes/blindmothpriest/*" --out "Moth Robe reference"
```

It searches only Bethesda's archives (`Skyrim - *.bsa`, Update, the DLCs, Creation Club), in the order the game loads them, so when two archives have the same file you get the one the game uses. Patterns use `*` wildcards; case and `/` or `\` don't matter. Files keep their game paths under `--out` (without it, `vanilla-reference` in the builds folder: never the folder you are in, which may be a repo), and are never overwritten without `--force`.

What comes out is Bethesda's: for reference on your PC only, never committed or released.

### `pack`

```
py mpm.py pack duskwing-moth                 # into builds\duskwing-moth\pack\Moth Priest - Duskwing Moth.bsa
py mpm.py pack duskwing-moth --out <folder>  # somewhere else
```

It packs a mod's loose files (meshes, textures, scripts, sounds...) from its `mod` folder into one Skyrim SE archive (BSA, version 105). That's one file instead of hundreds for a big mod. The archive is named after the mod's plugin, so the game loads it together with that plugin. These stay loose, next to it: plugins, files at the top of `mod`, and SKSE plug-ins, which the game can't load from an archive. Then it reads the archive back and checks every file against the original. It writes only into mpm's `builds` folder (or `--out`), never into the repo or MO2, and doesn't replace an archive without `--force`.

The archive isn't compressed. That's valid for the game: its own Interface and Voices archives aren't compressed either, and sounds and voices must never be. Names are kept the way the game finds them, by Bethesda's name hash (from UESP's archive format page). Our hash matched every folder and file name in seven of the game's own archives, about 130,000 names. Names must use Western European letters only, which is all an archive can hold.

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
py mpm.py spriggit save lamp-book --force             # every plugin in lamp-book/mod/ as text in lamp-book/source/spriggit/
py mpm.py spriggit to-text "My Mod.esp" --out "My Mod text"
py mpm.py spriggit to-plugin "My Mod text" --out "My Mod rebuilt.esp"
```

Commit the text with the plugin: the pull request then shows exactly which records changed. Spriggit is a separate free program (Mutagen-Modding, GPL-3.0); download its command-line version (`Spriggit.CLI.exe`, not the window version `Spriggit.exe`) and put the path to that file in `mpm.local.json` as `"spriggit"`. Its first run downloads its text format from NuGet, so it needs the internet once and the .NET SDK that format was built for (.NET 10 for Spriggit 0.41; the runtime alone isn't enough). The kit asks Spriggit for its version and uses the text format of the same version. Nothing already there is replaced without `--force` (exit code 2, nothing written): for `save`, commit the text from before first, so git keeps it, then save again with `--force`.

The text is for reviewing changes. Ship the plugin made in the CK or xEdit, not one rebuilt from the text: tested with Spriggit 0.41.0, a Lamp Book plugin rebuilt from its text had the same records and values, but the book text got Windows line breaks, one cell's fields came out in a different order, and the header's record count changed.

### `dialogue`

```
py mpm.py dialogue check main-quest            # reads main-quest/dialogue/*.md and shows every problem with its file and line
py mpm.py dialogue build main-quest            # shows what it would make in the plugin
py mpm.py dialogue build main-quest --apply    # builds it, through Spriggit, into the builds folder
py mpm.py dialogue script main-quest           # the lines to record: lines.csv for mpm voice, and a page per speaker
```

A quest's dialogue written as text, one Markdown file per quest in the mod's `dialogue` folder. It reads like a script:

```
# Quest: MPM_MQ_Quest

| Speaker | Editor ID | Voice type |
|---|---|---|
| Luna | MPM_MQ_Luna | FemaleYoungEager |

## MPM_MQ_LunaAskScroll
> Player: What is the Scroll of the Last Dusk?

Luna: It was my grandmother's. (whispered)
Luna: She kept it under the lamp.
when: stage 20-30
then: stage 40
flags: once, goodbye

Luna: I told you already.
when: stage >= 40, global MPM_MQ_ActiveCompanion = 1

## MPM_MQ_Hellos (greeting)

Luna: You came back.
when: stage 40
```

- `# Quest:` names the quest. The table names each speaker: the name used in the lines, the NPC's editor ID and its voice type.
- `##` starts a topic, and `> Player:` is what the player picks.
- `## <editor ID> (greeting)` is the quest's greeting: what the NPC says when the player starts talking to them. It has no `> Player:` line, and a quest has one greeting topic, holding the greetings of all its speakers. It is a Hello topic, like the ones the CK's Misc tab makes. Give the quest a priority (`Priority: 60` in its `stages.md`): the game takes the greeting from the quest with the highest priority, and at 0 Jonna's own innkeeper greeting won (seen in the game on 6 Dec). `check` notes a greeting whose quest has none.
- A paragraph of `Luna: ...` lines is one line of dialogue, and each of its lines is one response, said one after the other. `(...)` at the end is a note for the actor. A blank line starts the next one: the game says the first one whose conditions are true.
- Under it:
  - `when:` lists conditions that must all be true: `stage 20`, `stage 20-30`, `stage >= 20` (also `=`, `!=`, `<`, `<=`, `>`), `stage done 10`, `stage not done 10`, or `global <editor ID> = 1`.
  - `then: stage 40` sets the stage when the line ends.
  - `flags: once, goodbye` means the line is said only once and ends the conversation.
- Text before the first topic is a note for the reader. A comment on its own line (`<!-- ... -->`) is skipped.

Anything else inside a topic is an error, so a typo never becomes a silently wrong condition. The check also finds:
- a speaker missing from the table;
- two speakers in one line;
- a topic without a prompt or without lines;
- a greeting with a prompt;
- the same topic twice across files;
- two greeting topics for one quest;
- letters a plugin can't hold.

Notes, which aren't errors: a speaker who says nothing, and a topic that doesn't start with `MPM_`. Read-only.

In the speaker table, an NPC from a master (a vanilla NPC) is given by its form key instead of an editor ID, like `01A6B1:Skyrim.esm`.

**`build`** makes the records in the mod's one plugin, through Spriggit (it needs `"spriggit"` set, like `mpm spriggit`):
1. Spriggit turns the plugin into text in a scratch folder.
2. The kit writes the dialogue into that text, in the files Spriggit reads: a player branch and a topic for each `##` (a greeting gets no branch: it is a Hello topic, made the way HearthFires.esm has them), one record for each line, with the speaker, its conditions and its flags. It also makes the quest, with the stages the lines use, when the plugin has none; the CK then gives it its start, journal and aliases.
3. Spriggit builds the plugin from the text.

Without `--apply` it only shows what it would make. With `--apply` it writes:
- the plugin to `builds\<mod>\dialogue\`, never into the repo or MO2. An earlier build there is refused; `--force` replaces all of it (plugin, `Scripts\`, `Source\Scripts\`), so no fragment of a topic since removed is left behind;
- `then: stage N` as a small fragment script, the way the CK makes them (`<quest>_TIF_<ID>`, extends TopicInfo, sets the stage when the line ends): its source goes to `builds\<mod>\dialogue\Source\Scripts\` (where the CK looks for a fragment's code), and the kit compiles it into `builds\<mod>\dialogue\Scripts\` when the Papyrus compiler is set up (as for `mpm compile`). Without the compiler the build still works and says how to compile them later;
- `<mod>\dialogue\ids.json`, the form IDs it gave. **Commit it:** each line keeps its ID, and so its voice file's name, in every build. New IDs come after every ID the plugin uses, also those of references placed in a vanilla cell (Luna in Morthal), which Spriggit writes inside that cell's file.

To try it, copy everything in `builds\<mod>\dialogue\` (the plugin, `Scripts\` and `Source\Scripts\`) into the `[WIP]` mod's folder.

The plugin is written the way the CK saves it: a line with no flags gets `Flags: {}`, and the plugin's header gets `INTV: 1`. So when you open the build in the CK and save, Spriggit's text of the saved plugin shows only what you changed there.

How IDs stay the same:
- A record the plugin already has keeps its ID, found by its editor ID.
- A line is known by its topic, speaker and first words: change those and it's a new line with a new ID. It needs a new recording anyway.
- An ID is never given twice, even after its line is gone.
- A topic the plugin already has is replaced by the text's, and lines in it that aren't in the text are named as they go.

Tried on 5 Dec with Spriggit 0.41: the example above (with two vanilla speakers) built into a plugin, and read back with every field kept. The fragment script compiled with the CK's Papyrus compiler.

**`script`** lists the lines to record, after a build has given them their IDs:
- `lines.csv` is the file `mpm voice` reads: voice type, file name, text, plus the speaker and the note.
- There's one page per speaker (`Luna.md`), with each topic's prompt, every response with its note, and the `.wav` name to save it as.

They go to `builds\<mod>\voice\` (or `--out`), and `--force` replaces them. Record each response as `<voice type>\<file>.wav` in that folder, then run `mpm voice` on it, as the command says at the end. `check` also says how many responses have no voice file in the mod yet, and which voice files no line uses.

**The voice file names** are the ones the CK gives, so the game finds them: `<quest>_<topic>_<form ID>_<response>`, in `Sound\Voice\<plugin>\<voice type>\`. Quest and topic together get 25 letters at most; when they're longer, the quest is cut to 10 letters and the topic to the rest, e.g. `MPM_MQ_Que_MPM_MQ_LunaAskS_00000803_1`. The rule was checked on 5 Dec against the game itself: Skyrim.esm's lines against `Skyrim - Voices_en0.bsa` matched 34,334 of 34,818 names, and the rest belong to lines Bethesda deleted or renamed after recording. Tried on the PC: the list, then test tones as recordings, then `mpm voice` made the four `.fuz` files under those names, and `check` then found none missing.

**A quest's stages** go in the same folder, in `stages.md` (or `<name>.stages.md` for more quests): its stages, journal entries and objectives as one table. `check` reads it, and `build` makes it in the quest along with the dialogue:

```
# Quest: MPM_MQ_Quest
Name: The Last Dusk
Priority: 60

| Stage | What happens | Journal | Objective | Ends |
|---|---|---|---|---|
| 0 | Not started | | | |
| 10 | The player reads the book | I have read a strange book. | Learn more about the Dusk Wing | |
| 30 | Morthal | | Find Luna | |
| 200 | The end | I helped the Dusk Wing. | | complete |
```

- `Name:` is the quest's name in the journal.
- `Priority:` (optional, 0 to 255) is the quest's priority. When several quests have a line for the same moment, a greeting above all, the game takes the one from the highest. Without it the quest keeps its own (a new quest gets 0).
- *What happens* is a note for you; the game never shows it.
- *Journal* is the stage's journal entry.
- *Objective* is shown when the quest reaches that stage. It takes the stage's number (objective 10 for stage 10), and the objectives shown before it are marked done then.
- *Ends* (the column is optional): `complete` or `fail` ends the quest at that stage, marking every objective done (or failed).

What `build` makes from it:
- The quest's stages, journal entries and objectives.
- The quest's fragment script, the way the CK makes them (`QF_<quest>_<ID>`): at each stage it shows the objective and marks the earlier ones done. Its source goes to `builds\<mod>\dialogue\Source\Scripts\` with the other fragments, and is compiled with them into `Scripts\`.
- When the plugin has no such quest yet, it makes the quest; the CK then gives it its start and aliases. When the quest is there, only its name, stages, objectives and fragment script are replaced; its flags, aliases and the rest stay as the CK made them. A quest that has other scripts (or alias scripts) is refused, because the build would lose them.

`check` also names a dialogue line that uses a stage the table doesn't have (`when: stage 45` or `then: stage 45`).

Tried on 5 Dec with Spriggit 0.41:
- The design draft's stages (`main-quest/docs/design/stages.md`) built into Main Quest's plugin, and read back with every field kept.
- A second build onto that quest changed nothing.
- The fragment script compiled with the CK's compiler.

**In the game:** `py mpm.py test <mod>` also runs a test for each stage with an objective or an end, made from the table (no `mod.json` entry needed; `--list` shows them). Each resets and starts the quest, sets the stages with objectives before it one by one (the way a player gets there), then that stage, and asks the game:
- an objective stage: its objective shows and isn't done yet, and every earlier one is done;
- a `complete` stage: every objective is done and the quest is completed;
- a `fail` stage: every objective is failed.

They need the quest built from the table (`dialogue build --apply`) with its fragment script compiled, both in the game. A failed one names what the game answered (`IsObjectiveDisplayed` … wanted True). The studio's Dialogue panel shows each quest's stages, journal entries and objectives with these tests' results.

### `xedit`

```
py mpm.py xedit check_errors "Moth Priest - Duskwing Moth.esp"            # xEdit's Check for Errors, read-only
py mpm.py xedit "my script.pas" "Moth Priest - Duskwing Moth.esp" --save  # a script that changes the plugin
```

It starts xEdit (SSEEdit) through MO2 in the **Mod Dev** profile, loads only the plugin and its masters, runs the script, and prints what happened. The script's own output (for `check_errors`: `errors.txt`) is in the run folder it names.

- **Read-only unless `--save`.** In script mode xEdit saves every changed plugin when its window closes, without asking, so a read-only run always ends by *stopping* xEdit, never closing it.
- **Dialogs only from a list.** `mpm/xedit_rules.json` lists the windows it may answer (today: the Module Selection's OK). Any other window is never clicked: it is saved as a picture and a text file (`unknown_*.bmp`, `unknown_*.json`) in the run folder, and the run stops.
- **It refuses** (exit code 2, nothing started) a plugin that isn't ours (`own_plugins`, default `Moth Priest - *`), one of Bethesda's masters, a plugin or master that isn't in the Mod Dev profile, a run while MO2 or xEdit is already open (an open MO2 could run it in another profile), and a `--save` run while the game or the Creation Kit is open. A `--save` run also needs the plugin in one of MO2's mods (not in overwrite or the game folder) that is on in the Mod Dev profile alone, so a save can never change what another profile plays: use the `[WIP]` mod.
- A script error ("Aborted: Applying script" in xEdit's Messages) stops the run at once, and so does a crash xEdit writes to `SSEEditException.log`.
- Your own scripts are templates: `{{TARGET}}` becomes the plugin's name, `{{OUT}}` the run folder, and `--param NAME=value` fills `{{NAME}}`. The script must write `DONE.txt` into `{{OUT}}` when it's finished (see `mpm/xedit_scripts/check_errors.pas`).

Settings in `mpm.local.json`: `"xedit"` (the path to SSEEdit.exe), `"mo2"` (the path to ModOrganizer.exe), and if needed `"mo2_instance"` (default `Skyrim Special Edition`) and `"own_plugins"`.

What SSEEdit 4.1.5f does in script mode was found on a throwaway plugin: `-autoload` and `-autoexit` are ignored, so the Module Selection dialog always shows; a missing master makes xEdit wait forever without a dialog (so the kit checks the masters first).

### `papyrus-log`

```
py mpm.py papyrus-log on       # the game writes Papyrus.0.log from its next start
py mpm.py papyrus-log off
py mpm.py papyrus-log status   # only shows which it is, and where the log is
py mpm.py papyrus-log show     # only the log's lines about our mods
```

It sets `bEnableLogging`, `bEnableTrace` and `bLoadDebugInformation` in a `[Papyrus]` section of the **Mod Dev** profile's own `skyrimcustom.ini`, which wins over `skyrim.ini`. Only those lines change; nothing else in the file, and `skyrim.ini` is never touched. It refuses while the game is running (the game reads its inis only when it starts), and when the profile has no inis of its own (then they'd be every profile's). The log is in `Documents\My Games\Skyrim Special Edition\Logs\Script\`.

`show` reads `Papyrus.0.log` and changes nothing. The log is mostly other mods' lines, so it prints only the entries about ours: an entry (a time-stamped line plus an error's `stack:` lines under it) that names one of our scripts or one of our plugins (`own_plugins`, default `Moth Priest - *`). Our script names are the `.psc` files in a clone of moth-priest-mods: give it with `--mods <folder>`, `MPM_MODS_REPO` or `"mods_repo"` in `mpm.local.json`. Without one it matches plugin names only, and says so. It ends with a count of our errors and warnings. Exit code 1 when one of our entries is an error, 2 when there's no log yet.

### `journal`

```
py mpm.py journal                # the latest 20 runs, newest first
py mpm.py journal -n 50
py mpm.py journal --run <id>     # everything that run printed
```

Every mpm run is written down: one line in `journal\journal.jsonl` (what ran, with what, its exit code, how long, the last line it printed) and its whole output in `journal\runs\<id>.txt`. So you, I and a Claude session that wasn't there can all see what ran and what came of it, without the chat. While a run is going, its output is already in its file, and a mark `journal\runs\<id>.running` says it's going (taken away when it ends), so `mpm studio` can show it live.

The journal is on where the kit is set up on a PC (it has `mpm.local.json`): in a `journal` folder next to `mpm.py`. `"journal"` in `mpm.local.json` puts it elsewhere, and `"journal": ""` turns it off. It's never in the repo (git ignores it), so the paths in it stay on your PC. Reading the journal isn't written in it, and a journal that can't be written never stops a command.

### `studio`

```
py mpm.py studio                 # opens http://127.0.0.1:8471/ in your browser; Ctrl+C stops it
py mpm.py studio --no-browser    # only prints the address (e.g. for Claude's browser pane)
py mpm.py studio --port 8480
```

A page that shows what's going on while we make a mod, updated every 2 seconds:
- which of our programs are open (the game, MO2, the Creation Kit, xEdit) and whether Papyrus logging is on;
- a run that's going right now (a long xEdit or voice run), with its output as it's printed;
- the journal: the latest runs and what came of them; click one for everything it printed;
- each mod in the moth-priest-mods clone (`"mods_repo"`): its version, the release checks (every 30 seconds), and its plugins: how much of the light range they use and the header's next object ID;
- the Papyrus log's entries about our mods, as `papyrus-log show` finds them;
- **Tests**: each mod's newest `test` run: each test passed or failed, its steps (a failed or running test shows them open), why one failed, and its screenshots (click one for the full picture). While `mpm test` runs, you see the step it's on;
- **Dialogue**: for each mod with dialogue written as text (`dialogue/*.md`), its topics (a greeting shows as "Greeting") and lines: who says what, the note for the actor, when, then and the flags. Each response shows whether its voice file is in the mod ("♪ voice", "♪ no voice yet", or "not built yet" before `dialogue build --apply` gives it a name). Each line shows its test's last result (passed, failed with why, not run yet) or why it has no test. Topics with a failed test open by themselves; the ones you open stay open.
- **Setup**: what `mpm doctor` finds on this PC (every 5 minutes): the things missing first, each with what it's for and the fix, which commands can run, and everything doctor looked at.

It's served by Python itself (no installs, no internet), only on this PC (`127.0.0.1`: nothing on the network can open it), and it only reads: it never changes a file or starts a program, and refuses anything but reading. It isn't written in the journal (it runs for hours and only watches). If the port is in use (another studio open), it says so and stops.

### `deploy` and `pull`

```
py mpm.py deploy <mods repo>\duskwing-moth            # shows what it would copy into MO2
py mpm.py deploy <mods repo>\duskwing-moth --apply    # copies it
py mpm.py pull <mods repo>\duskwing-moth              # shows what the CK changed in MO2
py mpm.py pull <mods repo>\duskwing-moth --apply      # brings it into the repo (never commits)
py mpm.py deploy <mods repo>\main-menu --to "[WIP] Moth Priest - Main Menu"    # a mod without a plugin
```

Each mod in the repo has a working copy in MO2, like `[WIP] Moth Priest - Duskwing Moth`, that is on in the Mod Dev profile only. `deploy` copies the repo's `mod` folder into it, to test what's in the repo in the game or the CK. `pull` brings it back: the Creation Kit saves into that MO2 mod, so this is how its work gets into the repo, where git shows what changed before you commit. For a plugin, `pull` also says what changed in words: masters the CK added, new and removed records (by object ID), the next object ID, and what `release --check` would say about it.

What keeps it safe:
- The MO2 mod is found by our plugin in it (or named with `--to` / `--from`), and must be on in Mod Dev and in no other profile. The released mods that Step Guide 3.0 uses are never touched.
- Both only show what they would do, until `--apply`.
- `deploy` never overwrites a file that was edited in MO2. A file there that differs from the repo, and isn't any version git has of it (a CK save, say), stops it: pull it first, or use `--force`. Every file it replaces is copied to `backups\` next to `mpm.py` first. It refuses while the game or the CK is open.
- `pull` never replaces a repo file with changes that aren't committed (unless `--force`), and never commits. It refuses while the CK is open (a save could be half written).
- Neither deletes anything: files on one side only are listed and left alone. MO2's `meta.ini` is never copied.
- Text files (scripts) that differ only in line ends count as the same: git gives Windows line ends, the CK writes Unix ones.

After `deploy --apply` copies files, it asks MO2 to refresh (like F5), if MO2 is running. MO2 only sees new files in a mod after a refresh, so a game started from MO2 would miss them otherwise. See "MO2 while it runs" below.
- `pull` also lists files in MO2's overwrite folder that look like this mod's (its scripts, a FaceGen folder named after its plugin): the CK puts new files there. Move them into the `[WIP]` mod in MO2, then pull again.

With `"mods_repo"` set in `mpm.local.json`, a mod's name is enough: `py mpm.py deploy duskwing-moth`. A mod without a plugin (Main Menu, say) can have its MO2 mod named once in `mpm.local.json`, instead of `--to` / `--from` every time:

```
"mo2_mods": {"main-menu": "[WIP] Moth Priest - Main Menu"}
```

### `build`

```
py mpm.py build duskwing-moth                  # shows which steps would run, and why
py mpm.py build duskwing-moth --apply          # runs them
py mpm.py build duskwing-moth --apply --step plugin     # only that step
py mpm.py build duskwing-moth --again          # every step, even those that are up to date
```

A mod's recipe is a `mod.json` in its folder (next to `mod`). It lists the steps that make the mod's files from its sources, in order. For example:

```json
{"build": [
  {"name": "plugin",
   "run": ["{python}", "source/make_plugin.py", "{data}", "{work}/vanilla/strings", "source/spawns.json", "{out}/Moth Priest - Duskwing Moth.esp"],
   "inputs": ["source/make_plugin.py", "source/espw.py", "source/spawns.json"],
   "outputs": ["Moth Priest - Duskwing Moth.esp"]},
  {"name": "check", "mpm": ["release", "--check", "{folder}"], "inputs": ["mod/**"]}
]}
```

- A step runs a program (`"run"`) or one of mpm's own commands (`"mpm"`).
- `"inputs"`: the files it reads, in the mod's folder (`**` means any folders). A step runs again only when one of them changed, its own lines in `mod.json` changed, or what it made last time is missing from `mod/`. A step without inputs (a check) runs every time.
- `"outputs"`: what the program writes into `{out}`, a fresh scratch folder for each run. When the step worked, they are copied into `mod/`; when it failed, nothing is copied and the steps after it don't run.
- Placeholders: `{python}`, `{out}`, `{work}` (a scratch folder kept between builds, for in-between files such as vanilla extracts), `{folder}` (the mod's folder), `{repo}`, `{name}`, `{game}` and `{data}` (the game folder and its Data folder).

What keeps it safe:
- Without `--apply` nothing runs.
- It never replaces a file in `mod/` that the last build didn't make: a plugin the Creation Kit saved (and `mpm pull` brought in), say. It stops and says which file; `--force` replaces it (git still has the old one).
- The programs run in a scratch folder (`builds\` next to `mpm.py`, or `"builds"` in `mpm.local.json`). What was built is remembered there too, never in the repo. It never commits.

### `compile`

```
py mpm.py compile main-quest\source\scripts --out scratch\Scripts
py mpm.py compile one\MPM_Script.psc --out scratch\Scripts --force    # replace the .pex that's there
```

Compiles each `.psc` (a folder means all the `.psc` in it) with the Creation Kit's own compiler, `PapyrusCompiler.exe`, from the game folder's `Papyrus Compiler` folder. The compiler needs the game's script sources: unpack the Creation Kit's `Scripts.zip` in `Data`, so `Data\Source\Scripts` has them (`py mpm.py doctor` says if they're there). Scripts that use SKSE or another mod's scripts need those sources too: put their folders in `papyrus_imports` in `mpm.local.json`.

The compiler writes the full path of the script, your Windows user name and your PC's name into every `.pex`. Right after compiling, `compile` takes them out (the path becomes the file name, the names become `anonymous`); nothing else in the script changes. When the compile fails, the compiler's own lines say where (`MPM_Script.psc(3,2): variable Foo is undefined`).

In a recipe: `{"name": "scripts", "mpm": ["compile", "{folder}/source/scripts", "--out", "{out}/Scripts"], "inputs": ["source/scripts/*.psc"], "outputs": ["Scripts/MPM_Script.pex"]}`.

### `textures`

```
py mpm.py textures tablet_d.png tablet_n.png --out scratch\textures             # BC7, the default
py mpm.py textures tablet_g.png --out scratch\textures --format BC1_UNORM        # no alpha, smaller
```

Turns each picture into a `.dds` with the same name and all its mipmaps, with Microsoft's texconv. texconv comes with xEdit (in its `Edit Scripts` folder), so `xedit` in `mpm.local.json` is enough; or set `texconv` to another one. Formats: `BC7_UNORM` (colour and normal maps, the best quality), `BC1_UNORM` (no alpha), `BC3_UNORM`, `BC5_UNORM`, `B8G8R8A8_UNORM` (no compression).

In a recipe: `{"name": "textures", "mpm": ["textures", "{work}/tablet_d.png", "--out", "{out}/textures/x"], "outputs": ["textures/x/tablet_d.dds"]}`.

### `test`

```
py mpm.py test duskwing-moth --list                     # the mod's tests (the game needn't run)
py mpm.py test duskwing-moth                            # runs them all in the game
py mpm.py test duskwing-moth --test "moths at night"    # only that one
```

Runs a mod's tests in the game while you have it open: start the game from MO2 (Mod Dev profile) and load a save first. It talks to [DevBench](https://www.nexusmods.com/skyrimspecialedition/mods/181326), an SKSE plugin that is on in Mod Dev and answers on `http://127.0.0.1:8920` (only this PC can reach it) while the game runs. The tests are in the mod's `mod.json`, next to its build steps:

```json
{"tests": [
  {"name": "moths at night",
   "forms": {"spawner": ["Moth Priest - Duskwing Moth.esp", "0x82A"]},
   "steps": [
     {"tool": "console", "args": {"command": "player.moveto {spawner}"}},
     {"tool": "wait", "args": {"hours": 3}},
     {"tool": "inspect", "args": {"kind": "refs", "model": "MothPriest\\Duskwing", "radius": 3000},
      "expect": {"count": ">=1"}},
     {"screenshot": "moths"}
   ]}
]}
```

- `"forms"`: our records by plugin and object ID. The test looks them up in the game first, and `{spawner}` in a step becomes its form ID in this game.
- A step runs one of DevBench's tools (`console`, `inspect`, `papyrus`, `menu`, `wait`, `capture`...) with its options in `"args"`. `"expect"` checks the answer: a path in it (`count`, `refs.0.base.name`) and what it must be: a value, or `>=1`, `<3`, `==2`, `!=0`.
- `{"screenshot": "name"}` takes a screenshot and keeps it with the results, in `builds\<mod>\tests\`.
- A failed step ends its test; the next test still runs. Afterwards it counts the errors from our mods that the Papyrus log gained during the tests (with Papyrus logging on: `py mpm.py papyrus-log on`).
- Each run keeps a `results.json` next to its screenshots (`builds\<mod>\tests\<when>\`), written again after every step: each test, its steps, why one failed, its screenshots. `studio` and `corner` read it, so they show a run while it's going. See `mpm/testrun.py`.

**Dialogue.** Four more kinds of step talk to people, the way the player does:

```json
{"talk": "{jonna}"}                                            go to her and open the dialogue
{"topic": "Have you seen any moths tonight?", "offered": true}  the topic is in the list (false: it isn't)
{"pick": "Have you seen any moths tonight?"}                    choose it, and wait for her line to end
{"bye": true}                                                   close the dialogue
```

The kit reads the dialogue menu's list through SKSE (`UI.GetString`), finds a topic by its text (the order changes from one conversation to the next), moves the selection to it with the arrow keys and presses E only when the selected entry is that text, so it never picks another topic by mistake (that could rent a room or open a shop). A line's `then:` stage is set when the line ends; check stages after `bye`.

A mod with dialogue written as text (see `dialogue` above) gets **a test per line, made from the text**, once `mod.json` says where each speaker stands in the game:

```json
{"dialogue": {"speakers": {"Jonna": "01AA62:Skyrim.esm"}}}
```

(a placed reference: a form key from a master, or the editor ID of one of ours). Each test resets and starts the quest at a stage where the line's conditions are false and checks that the topic isn't offered; then at a stage (and globals) where they are true, it checks that it is offered, picks it, says goodbye and checks the line's `then:` stage. The stages tried are the ones the text uses, and 0. A line that needs "stage done", a greeting, and a line after a `once` line get no test yet (resetting the quest makes a `once` line sayable again, so it would always come first: write that test by hand, picking the topic twice); `--list` says which lines got none and why. Tried on the PC on 5 Dec with a test plugin and Jonna in Morthal's inn: the made test passed 8 times in a row.

Tried on 6 Dec with the same test plugin, in tests written by hand in its `mod.json`: a `once` line was said once, and picking the topic again gave the next line; a `goodbye` line closed the dialogue by itself; Jonna's greeting was said with the quest at priority 60. The topic list shows while a greeting is still being said, so a test of one waits a few seconds (`{"tool": "wait", "args": {"ms": 4000}}`) before `bye`: a goodbye cuts the greeting short, and its `then:` stage is never set. Opened in the CK and saved without changes, the plugin's Spriggit text didn't change at all.

Tried on 6 Dec with Luna, the first NPC of our own (plan step 11), standing in Morthal: the speaker given by her reference's editor ID (`"Luna": "MPM_MQ_LunaRef"`), a `global` condition, and a test written to fail (it failed, as it should). All the made tests passed. Two things learned:
- Someone with nothing to say opens no dialogue at all: Luna has no vanilla topics, and before stage 30 none of hers. So when a `talk` is followed by a check that a topic is *not* offered, no dialogue counts as "not offered". Any other step after it still fails with "no dialogue opened".
- A long line (Luna's three responses, about 20 s) must end before the goodbye, or its `then:` stage isn't set in time and is set later, in the next test. A pick now waits up to 60 s for its line to end (a short line returns as soon as it ends).

What keeps it safe: it runs only when MO2 has the Mod Dev profile open (asked of MO2 itself while it runs, see "MO2 while it runs" below) and a save is loaded. It never saves the game (a test that would save or delete a save is refused), so what the tests change stays in that game session. It changes no files except its own results. Settings: `"devbench"` (another address) and `"screenshots"` (where the game writes screenshots, when the Mod Dev profile's `Skyrim.ini` doesn't say).

### `setup`

```
py mpm.py setup
py mpm.py setup --set spriggit=X:\Tools\Spriggit\Spriggit.CLI.exe --apply     # without a keyboard
```

Sets the kit up on this PC: it makes `mpm.local.json`, so you don't write it by hand. In three steps:
1. **What setup found**: each setting, and where it was found. The game folder: the one MO2 uses, else your Steam libraries, Windows' record of the game, or GOG. MO2: from MO2's own download handler. xEdit: from MO2's list of programs. Spriggit, xEdit, MO2 and your moth-priest-mods and mpm-devkit clones: in the folders near the kit. `private_words`: your Windows user name, your PC's name and your user folder's name (counted, never printed). `mo2_instance` only when your MO2 instance isn't the usual `Skyrim Special Edition`.
2. **What setup couldn't find**: what each one is for and where to get it, then it asks for its path. Paste it as you copy it (quotes and single `\` are fine; a folder that holds the program is fine too). A path that isn't there, or isn't the right thing, is asked again; Enter skips it.
3. **The settings to write**: then *Write them?* Nothing is written unless you say yes. Then *Make the Moth window shortcut?*, and the last line says what `mpm doctor` still finds missing.

What's in `mpm.local.json` already stays as it is: setup only adds what's missing, so it's safe to run again (after installing a tool, say). When the file is there, the old one is copied to `backups\` first. A broken file (not valid JSON) is shown, and replaced only when you say yes.

Without a keyboard (Claude, a script) nothing is asked and nothing is written: it shows what it would write. `--set KEY=VALUE` gives a setting it can't find (`game_dir`, `mo2`, `mo2_instance`, `xedit`, `spriggit`, `mods_repo`, `kit_repo`; `private_words` as words with commas), `--apply` writes, and `--force` is needed too when `mpm.local.json` is there already. Exit code 0 done (or nothing to add), 2 refused (a value it can't use, or the file there without `--force`).

### `doctor`

```
py mpm.py doctor
py mpm.py doctor --for xedit      # only what one command needs
```

Is this PC set up for the kit? It looks at everything the kit uses, and changes nothing:
- **The kit**: the settings file (a broken one too: doctor is the one command that still runs, and says where it's broken), unknown settings, Python 3.12 or newer, `pythonw` (for the Moth window), the `py` launcher, git, the folders the kit writes, and whether `private_words` has your Windows user name, your PC's name and your user folder's name (without printing them).
- **Game**: the game folder, the Creation Kit, its voice tools, `Archive.exe`, the vanilla archives, the Papyrus compiler and the game's script sources, SKSE.
- **MO2**: `ModOrganizer.exe`, the Moth Priest MO2 plugin (Claude's MO2 tools), the instance, the Mod Dev profile, whether Mod Dev keeps its own INI files, DevBench on in Mod Dev.
- **Tools**: Spriggit and the .NET SDK it needs, xEdit, texconv.
- **Repos**: your moth-priest-mods and mpm-devkit clones.
- **Moth window**: its shortcut.

Each line is `ok`, `MISSING`, `BROKEN` or a `note`. A missing or broken one also says what it's **for** (the commands that need it) and the **fix**: what to install and where to get it, or the line to add to `mpm.local.json`. When a program isn't set but doctor can see it (in the folders next to the kit, or in MO2's list of programs), the fix is the line with its path, ready to paste. Then **What runs on this PC**: the commands that can run, and the ones that can't yet, with what each is missing. It ends with **Start with:** the first thing to fix. Exit code 0 when everything is found, 1 when something is missing or broken.

`mpm ready` and the Moth window show doctor's quick checks too; `mpm studio` shows all of them in its Setup part.

### `ready`

```
py mpm.py ready
py mpm.py ready --fetch     # ask GitHub what's new first
```

The check at the start of a modding session. It looks, and changes nothing:
- **Setup**: what `mpm doctor` checks, the quick ones (it runs no program): one line for each thing missing, and `py mpm.py doctor` for the fix.
- **MO2**: the instance, the Mod Dev profile, which profile MO2 opens, Papyrus logging. While MO2 runs, it also asks MO2 itself (see "MO2 while it runs" below): is the Moth Priest plugin there, so Claude's MO2 tools work; which profile is open right now; is the plugin set to look only.
- **Mods repo**: the branch, files changed and not committed, commits not pushed or pulled.
- **Mods**: each mod against its `[WIP]` mod in MO2: in sync, to deploy, edited in MO2 (to pull), files only in MO2, and our files left in MO2's overwrite folder.
- **Programs**: which of our programs are open.
- **Kit**: whether this copy of the kit matches GitHub's `main`, file by file. It needs `"kit_repo"` in `mpm.local.json`: your clone of mpm-devkit.
- **In game**: SKSE in the game folder, and DevBench on in Mod Dev, which `mpm test` needs. With the game open, it also checks that DevBench answers.
- **Python**: the add-ons (Pillow, numpy...) that the mods' build scripts import, and whether they're installed. If one is missing, it gives the `pip install` line.

`--fetch` runs `git fetch` in the mods repo and the kit clone first. That asks GitHub what's new and changes none of your files, so "commits not pulled yet" and the kit check are up to date. The Claude session-start hook in moth-priest-mods runs `ready --fetch` when a Claude session opens there, and opens the corner window.

Each line is marked `ok`, `LOOK` (worth a look; what to do is in the line) or `STOP` (blocks modding). It ends with "Ready to mod." (exit 0) or "Not ready: ..." (exit 1).

### `corner`

```
pyw mpm.py corner                      # no console window; opens top-left
pyw mpm.py corner --where top-right    # another corner
py mpm.py corner --shortcut            # "Moth window" shortcuts on the Desktop and in the Start menu
```

A small dark window, with the Moth Priest moth in its title bar, that stays on top in a corner of the screen, beside MO2, the CK and the browser, and shows at a glance:
- a coloured dot and a headline: green "Ready to mod", yellow "Ready, with N thing(s) to look at", red "Not ready", purple "Running: ..." with the run's latest line;
- the `ready` checks that need a look, worst first;
- the last run in the journal and what came of it;
- the newest `test` run: "Tests: lamp-book 2/2 passed (21:30)", and the first test that failed with why. While `mpm test` runs, the line under the headline says which test and step it's on ("Test 1/2 'opens' · step 3/6: talk to {jonna}");
- our Papyrus errors and warnings, with the latest one;
- which of our programs are open.

It asks for news every 2 seconds and runs the `ready` checks every 2 minutes ("Check again" runs them at once). "Open studio" opens the full studio page (it starts one if none is open); "Journal" opens it at its journal (`http://127.0.0.1:8471/#journal-box`). "On top" can be switched off. It only reads, like `studio`, and isn't written in the journal. It's Python's own Tkinter: nothing to install.

It opens in the top-left corner. To have another corner every time, put `"corner": "bottom-right"` (or `top-right`, `bottom-left`) in `mpm.local.json`. Drag it anywhere and it stays there, and opens there next time (the place is kept in `builds\corner.json`; if that place is off the screen now, say on a monitor that's unplugged, it opens in its corner instead). It's never taller than the screen. Drag its bottom edge to make it shorter and it keeps that height (also in `builds\corner.json`). When what it shows doesn't fit, a scrollbar shows on the right (the mouse wheel scrolls too), and the buttons stay at the bottom, always in sight.

Only one is open at a time, for the whole session: starting it again (say, Claude runs `pyw mpm.py corner` when it's already open, or it's minimized) brings the open one to the front instead of opening a second. The open window listens on 127.0.0.1:8472 for that, on this PC only.

`--shortcut` makes a **Moth window** shortcut, with the moth icon, on your Desktop and in the Start menu (right-click it there to pin it to the taskbar). The shortcut opens the window (or brings it forward) without a console; `--shortcut` itself doesn't open the window. The shortcuts start this kit's `mpm.py` with Python's `pythonw.exe`; the icon is `builds\moth.ico`, made from the moth pictures. Windows makes the shortcuts, through PowerShell (nothing to install). It makes the missing shortcuts and keeps the ones there as they are (it says which); `--force` replaces those too. Run it from the kit you use, the copy with your `mpm.local.json`: the shortcuts start the copy they were made from (from a copy that isn't set up, it says so). Windows only.

Started without a console (`pyw`, or the shortcut), the kit can't print anything you'd see. So when a command refuses or fails then, it shows why in a message box ("mpm corner: didn't work"). Only a wrong path to `mpm.py` stays silent, because then Python stops before the kit runs. Use the full path (e.g. `pyw X:\Modding\Tools\mpm\mpm.py corner`) or the shortcut.

A modding session can start like this: open MO2 (Mod Dev) and the Claude app; Claude runs `py mpm.py ready` and opens `pyw mpm.py corner`; then work begins.

### MO2 while it runs

mpm reads MO2's files on disk, so it works whether MO2 is open or not. While MO2 runs, mpm also asks MO2 itself, through the Moth Priest MO2 plugin (the same plugin that gives Claude its MO2 tools):
- **hello**: is MO2 running with the plugin? This shows nothing in MO2.
- **status**: the profile MO2 has open right now. Its ini only says which profile it opens at start. Used by `ready` and `test`.
- **refresh**: after `deploy` puts files into a mod.

It finds the plugin through the `"mo2"` setting: `plugins\mo2_mcp\connection.json` next to `ModOrganizer.exe` is there while MO2 runs. The plugin first proves it's really MO2 on that port, and only then does mpm send it the token. The token is new at every MO2 start, lives in your own `LOCALAPPDATA`, and is never printed or kept. Everything stays on 127.0.0.1.

A status or refresh shows in MO2's activity list (the Moth Priest tab), the same as Claude's calls. So the corner window, which checks every 2 minutes, only says hello. With MO2 closed, or without the plugin, everything works as before. See `mpm/mo2live.py`.

## On your PC

See [Start here](#start-here): how to set the kit up, where it keeps its files, and how to run it.

## Settings

Things that differ per PC never go in the repo. They're in `mpm.local.json` (next to `mpm.py`), which git ignores. `py mpm.py setup` writes it for you (see [setup](#setup)); by hand, it looks like this:

```json
{
  "game_dir": "X:\\Steam\\steamapps\\common\\Skyrim Special Edition",
  "spriggit": "X:\\Modding\\Tools\\Spriggit\\Spriggit.CLI.exe",
  "private_words": ["your Windows user name", "your PC's name"],
  "mods_repo": "X:\\Modding\\Repos\\moth-priest-mods"
}
```

`game_dir` is found on its own on Windows when Skyrim is installed normally.

Every setting (leave out the ones you don't need; `py mpm.py doctor` shows what the kit finds):

| Setting | What it is | Needed by |
|---|---|---|
| `mods_repo` | your clone of moth-priest-mods, so commands take a mod by its name (`duskwing-moth`) | most commands |
| `private_words` | words that must never be in a released mod (your Windows user name, your PC's name); a list, may be `[]` | `release`, `ready`, `studio` |
| `game_dir` | Skyrim Special Edition's folder (found on its own when installed normally) | `vanilla`, `voice`, `test`, `compile` |
| `spriggit` | `Spriggit.CLI.exe` | `spriggit`, `dialogue build` |
| `xedit` | `SSEEdit.exe` | `xedit`, `textures` (texconv is next to it) |
| `papyrus_compiler` | `PapyrusCompiler.exe`, if it isn't in the game folder's `Papyrus Compiler` | `compile` |
| `papyrus_imports` | more folders of script sources your scripts use (SKSE's, say); a list | `compile` |
| `texconv` | `texconv.exe`, if not the one that comes with xEdit | `textures` |
| `mo2` | `ModOrganizer.exe` | `xedit`, `deploy`, `pull`, `test`, `ready`, `papyrus-log` |
| `mo2_instance` | MO2's instance name (default `Skyrim Special Edition`) | the same as `mo2` |
| `mo2_mods` | for a mod without a plugin, its `[WIP]` mod in MO2, e.g. `{"main-menu": "[WIP] Moth Priest - Main Menu"}` | `deploy`, `pull`, `ready` |
| `own_plugins` | name patterns of the plugins the kit may work on (default `["Moth Priest - *"]`) | `xedit`, `papyrus-log`, `test` |
| `devbench` | where `test` reaches DevBench in the game (default `http://127.0.0.1:8920`) | `test` |
| `screenshots` | where the game writes screenshots, if `test` can't tell from the profile's `Skyrim.ini` | `test` |
| `journal`, `builds`, `backups` | other folders for these (default: in the kit's folder; `""` turns the journal off) | all |
| `corner` | the corner the Moth window opens in: `top-left` (default), `top-right`, `bottom-left`, `bottom-right` | `corner` |
| `kit_repo` | your clone of mpm-devkit, when the kit runs from a copy: `ready` then says whether the copy matches GitHub | `ready` |

Lists are written as lists (`"private_words": ["word"]`, not `"word"`) and paths as text. A file the kit can't read stops every command with a line saying where and why; a setting it doesn't know is named on every run, with a guess at the one meant.

Environment variables win over the file: `MPM_MODS_REPO`, `MPM_GAME_DIR`, `MPM_SPRIGGIT`, `MPM_JOURNAL`, `MPM_BUILDS`, `MPM_BACKUPS`, `MPM_DEVBENCH`. More on each in `mpm/config.py`.

## Adding a command

Add one file to `mpm/commands/`, with `NAME`, `HELP`, `add_arguments(parser)` and `run(args, cfg)`. Nothing else needs to change. Its runs are written in the journal on their own; a command that only reads the journal says `RECORDED = False`. Add its tests to `tests/`.

## Tests

```
python -m unittest discover -s tests
```

To include the checks against the real mods, point `MPM_MODS_REPO` at a clone of moth-priest-mods. On GitHub they run for every pull request, with moth-priest-mods checked out next to the kit, followed by `release --check` on each mod.

## Credits

The checks for the Creation Kit's quiet changes (added masters, the header's next object ID, the navmesh index) follow the ideas of [AgentCreationKit](https://github.com/IronAdamant/AgentCreationKit) by IronAdamant (MIT License), written again for Skyrim SE. Skyrim's navmesh index layout is from xEdit's record definitions.

The moth icon in the corner window's title bar (`mpm/icons/`) is the Moth Priest MO2 plugin's icon, by the same author as the kit.

`mpm xedit` follows the design of AgentCreationKit too: its xEdit runner, the dialog allowlist and its rule format, DONE.txt and the Messages pane. `mpm/win32.py` and `mpm/xedit_scripts/check_errors.pas` are ported from it, with its MIT notice.

MIT license. Written by Claude (Anthropic) for SilentSilo45.
