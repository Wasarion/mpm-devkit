# MPM dev kit

Command-line tools for making Skyrim Special Edition mods, made for the Moth Priest mods ([moth-priest-mods](https://github.com/Wasarion/moth-priest-mods)). They do the steps around the Creation Kit the same way every time:
- checking a mod before a release;
- copying it into Mod Organizer 2 to try it, and bringing the Creation Kit's work back;
- building its files;
- writing a quest's dialogue as text, and making its voice files;
- testing it in the running game.

A person types them in PowerShell, and Claude runs them the same way: each one says plainly what it did, and ends with the same exit codes.

It runs on Windows, for Skyrim Special Edition (or Anniversary Edition) with Mod Organizer 2 (MO2). It needs Python 3.12 or newer, and uses only Python's own standard library, so the kit itself needs nothing installed. The programs it works with (the Creation Kit, xEdit, Spriggit) are installed apart, and `py mpm.py setup` finds them.

```
py mpm.py              # lists the commands
py mpm.py <command> -h # help for one command
```

The rest of the guide is in `docs\`:
- [commands.md](docs/commands.md): every command, in detail;
- [dialogue.md](docs/dialogue.md): how to write dialogue and quest stages as text;
- [settings.md](docs/settings.md): every setting.

The Moth Priest plugin for MO2 ([moth-priest](https://github.com/Wasarion/moth-priest)) is separate. It gives Claude its MO2 tools and stays focused on mod lists.

https://www.youtube.com/watch?v=wHqImopL7h8

## Your game and your mods are safe

- **It shows before it changes.** A command that changes files first shows what it would do, and changes them only with `--apply`. It never replaces a file without `--force`, and what it replaces is copied to `backups\` first.
- **The game's own files are never changed.** What `vanilla` copies out of the game's archives is for reference on your PC only: never committed, never released.
- **Mod work happens in MO2's Mod Dev profile only**, on `[WIP]` mods that are on in Mod Dev and in no other profile. The profile you play with, and the mods it uses, are never touched. xEdit only ever runs on our own plugins (`Moth Priest - *`).
- **A release can't leak your name.** `release` refuses a mod that holds your Windows user name, your PC's name, any of your `private_words`, or a path into `C:\Users`.
- **git and GitHub stay yours.** The kit never commits or pushes: you see the change and commit it yourself.
- **Your settings stay on your PC.** `mpm.local.json` is ignored by git, so it's never uploaded.
- **Every run is written down** in the journal (`py mpm.py journal`), so you can always see what ran and what came of it.
- **`test` never saves the game**, so what a test changes stays in that game session. The one exception is `test-save`, which makes the test saves a mod lists, once each, in new slots only (never over an old save).

## Start here

By default the kit only works on plugins named `Moth Priest - *` (the `own_plugins` setting changes that). The paths below use `X:\Modding\…` as an example: use your own.

### What you need

You don't need all of it to start: `py mpm.py doctor` says which commands can run with what you have.

| Program | What the kit uses it for | Where to get it |
|---|---|---|
| Python 3.12 or newer | runs the kit | [python.org](https://www.python.org/downloads/) (keep "py launcher" ticked) |
| Git | the repos; `ready`, `deploy`, `pull`, `release` | [git-scm.com](https://git-scm.com/download/win) |
| Skyrim Special Edition | everything in the game | Steam or GOG |
| Mod Organizer 2 | where mods are tried (the Mod Dev profile) | [GitHub](https://github.com/ModOrganizer2/modorganizer/releases) or Nexus mod 6194 |
| Creation Kit | editing plugins; its tools compile scripts, make lip sync and archives | Steam: *Library → Tools* |
| xEdit (SSEEdit) | `xedit`, and texconv for `textures` | Nexus mod 164 |
| Spriggit (its command-line version, `Spriggit.CLI`) and the .NET SDK | `spriggit`, `dialogue build` | [GitHub](https://github.com/Mutagen-Modding/Spriggit/releases); [.NET](https://dotnet.microsoft.com/download) |
| Papyrus Analyzer | `script-test` (script tests without the game); more findings in `lint` | [GitHub](https://github.com/SARDONYX-sard/papyrus_analyzer/releases) |
| SKSE and DevBench | `test` (in the running game); SKSE's script sources (in `papyrus_imports`) compile a quest's whispers, dreams and `When time:` lines | [skse.silverlock.org](https://skse.silverlock.org); Nexus mod 181326 |
| The Moth Priest MO2 plugin | Claude's MO2 tools; `ready` and `test` ask MO2 through it, `xedit` has it start xEdit while MO2 is open, and `game start` the game | [moth-priest](https://github.com/Wasarion/moth-priest) |

### 1. Set it up once

1. **Python 3.12 or newer**, from [python.org](https://www.python.org/downloads/). In the installer, keep "py launcher" ticked: it gives you the `py` and `pyw` commands used below.
2. **The kit:** in PowerShell, `git clone https://github.com/Wasarion/mpm-devkit X:\Modding\Tools\mpm` (needs [Git](https://git-scm.com/download/win)). Or, on this repo's GitHub page, *Code → Download ZIP*, unpack it, and rename the folder `mpm-devkit-main` to `mpm`. That folder is "the kit's folder" below: `mpm.py` is in it.
3. **The mods:** the same way, `git clone https://github.com/Wasarion/moth-priest-mods X:\Modding\Repos\moth-priest-mods`. Many commands read the mods from there.
4. **Your settings:** open PowerShell in the kit's folder (see 3 below) and run `py mpm.py setup`. It looks for everything the kit uses (the game, MO2, xEdit, Spriggit, your clones) and shows what it found and where. For what it can't find, it says what it's for and where to get it, and asks you for its path (paste it as you copy it; Enter skips). It adds your Windows user name and your PC's name to `private_words` (words a release must never contain), without printing them. Then it shows the settings and writes them to `mpm.local.json` only when you say yes, and offers the Moth window shortcut (step 7). Run it again any time: it keeps what's in the file and only adds (see [setup](docs/commands.md#setup)).

   The file stays on your PC: git ignores it, so it's never uploaded. You can also write it by hand (see [Settings](docs/settings.md)).
5. **Check:** open PowerShell in the kit's folder (see 3 below) and run `py mpm.py doctor`. It looks at everything the kit uses and, for each thing missing, says what it's for and exactly how to fix it; then which commands can run on this PC. Fix from the top and run it again until it says "Every command can run on this PC." (see [doctor](docs/commands.md#doctor)).
6. **MO2's Mod Dev profile:** the kit only does mod work in an MO2 profile named **Mod Dev**, never in the profile you play with. In MO2, *Profiles…* → copy your profile and name the copy `Mod Dev`. Each mod you work on gets a working copy there: an MO2 mod named `[WIP] Moth Priest - <name>`, turned on in Mod Dev only (MO2: right-click the mod list → *Create empty mod*). `deploy` fills it from the repo; `pull` brings it back.
7. **The Moth window shortcut:** `py mpm.py setup` offers it; `py mpm.py corner --shortcut` makes it too. It puts a **Moth window** shortcut on your Desktop and in the Start menu.

### 2. Every modding session

1. Open MO2 with the **Mod Dev** profile.
2. Click **Moth window** (Desktop or Start menu; if there's none, do step 1.7 first). The small window shows whether everything is ready, what's running, the last result, test results, our Papyrus errors and who has the game/CK/xEdit lock. While a Claude session works on its own, it also shows in large letters how long ago that session wrote in its work log, and its questions for you ([how to set that up](docs/commands.md#a-run-nobody-is-watching)).
3. Click **Open studio** in it for the full page in your browser; it starts the studio if none is running. **Journal** opens the same page at its journal: the latest runs, and all one printed when you click it. (`py mpm.py studio` starts one by hand; its page is `http://127.0.0.1:8471/`.)
4. Work. Every `mpm` run is written down, so the Moth window, the studio and `py mpm.py journal` show what happened.

### 3. Running a command

You type the kit's commands in PowerShell. The Moth window and the studio only show what's going on: they don't run commands. One exception: the studio's **Quest doctor** buttons run `quest-doctor` for a mod and show its report in the page (it only reads).

- **Open PowerShell in the kit's folder:** in File Explorer, go to the kit's folder, click the address bar, type `powershell` and press Enter (or right-click an empty spot in the folder: *Open in Terminal*).
- `py mpm.py` lists every command; `py mpm.py <command> -h` explains one.
- **From another folder**, give the full path: `py X:\Modding\Tools\mpm\mpm.py ready`.
- `py` shows what a command prints. `pyw` runs it without a console window (that's how the Moth window starts).
- **`<mod>`** in a command is the mod's folder name in moth-priest-mods, such as `duskwing-moth` (this works once `mods_repo` is set; without it, give the folder's full path).
- **Exit codes**, the same for every command: `0` done, `1` problems found (or a step failed), `2` refused, with nothing done and a line `Refused: <why>`. `mpm test`, `mpm test-save` and `mpm live` also have `3`: the game stayed busy (a save loading, a menu open...; `mpm test`: before a single step was done), so wait and run it again, with a line `Busy: <why>`; when the game isn't running at all they say `Refused` (`2`).

### 4. Where everything is

| What | Where |
|---|---|
| The kit | the kit's folder: `mpm.py`, and the code in `mpm\` |
| Your settings | `mpm.local.json`, in the kit's folder |
| What every run did | `journal\` in the kit's folder: `journal.jsonl` (one line a run) and `runs\` (all each run printed). Or `py mpm.py journal`, or the studio's Journal |
| What the kit makes | `builds\` in the kit's folder, one folder per mod: built files, `tests\<when>\` (each test run's screenshots and `results.json`), `dialogue\` (a built plugin), `voice\` (the lines to record, and their stand-in voices), `voice-plugin\` (stand-ins for lines built in the CK, `mpm stand-in`); also `vanilla-reference\` (`mpm vanilla`), `in-mo2\` (what each `[WIP]` mod and the repo both had last: how `deploy`, `pull` and `ck-done` know which side is newer) and `crashes\` (the details of an error the kit didn't expect) |
| Release zips | `out\` in your moth-priest-mods clone (`release` without `--check`; `--out` puts them elsewhere) |
| Files `deploy` replaced in MO2, or moved out of it (`--prune`), and uncommitted files `pull` or `ck-done` replaced in the repo, what `text-done` replaced there, and voice files `voice --missing` replaced | `backups\` in the kit's folder |
| The mods' sources | your clone of moth-priest-mods (`mods_repo` in `mpm.local.json`) |
| The mods in the game | MO2's mods folder, in each `[WIP] Moth Priest - …` mod (MO2: right-click the mod → *Open in Explorer*) |
| The Moth window | Desktop and Start menu shortcut; its place on screen and height are kept in `builds\corner.json`, its icon is `builds\moth.ico` |
| The studio | `http://127.0.0.1:8471/` while it runs (*Open studio* in the Moth window starts it) |
| The game's Papyrus log | `Documents\My Games\Skyrim Special Edition\Logs\Script\Papyrus.0.log`; `py mpm.py papyrus-log show` shows our mods' lines |

`journal\`, `builds\` and `backups\` are made when they're first needed. They're never in the repo.

### 5. I want to…

| I want to… | Run |
|---|---|
| set the kit up on this PC (or add what's new to its settings) | `py mpm.py setup` |
| see what's missing on this PC, and how to fix it | `py mpm.py doctor` (`--for xedit`: only what one command needs) |
| see if everything is ready to mod | `py mpm.py ready` |
| see the kit's state while I work | the Moth window; `py mpm.py studio` |
| see what ran and how it went | `py mpm.py journal` |
| check a mod before a release | `py mpm.py release <mod> --check` |
| look for Bethesda's known bug patterns in a quest | `py mpm.py lint <mod>` |
| find out why a quest is stuck, won't start or shows no objective | `py mpm.py quest-doctor <mod>` (the game running, or not), or the studio's Quest doctor button for the mod. When a test of `mpm test` fails, it is asked by itself, at that moment: its findings are under the failed test |
| build a mod's files from its sources | `py mpm.py build <mod>` (add `--apply` to write) |
| compile Papyrus scripts | `py mpm.py compile <scripts folder> --out <folder>` |
| turn pictures into game textures (.dds) | `py mpm.py textures <pictures> --out <folder>` |
| check a texture: size, format, video memory, other mods' copies | `py mpm.py dds <textures or folder>` |
| put a mod into MO2 to try it | `py mpm.py deploy <mod>` (add `--apply` to copy) |
| build in the Creation Kit by script instead of by mouse (MO2 open on Mod Dev) | `py mpm.py ck --start "<our plugin>"`, then `py mpm.py ck <script>` (`--words` lists what it can say), then `py mpm.py ck --stop` |
| build a ruin from a written layout, placed by the Creation Kit | `py mpm.py layout check <layout file>`, `picture`, then `place` (add `--apply`, with the CK open), then `ck-done` and `compare` ([layout](docs/commands.md#layout)) |
| furnish its rooms as the game does, and write hundreds of things in a minute | `py mpm.py layout furnish <layout file> --room <name>` lists vanilla rooms like it, `--from <N> --apply` adds one's things to the layout; then `layout write --apply`, with the CK closed |
| see whether people can walk in a room: wrong triangles, an old lookup grid, furniture on the path | `py mpm.py navmesh <mod>` (add `--cell <room>`; [navmesh](docs/commands.md#navmesh)) |
| see what floats, hangs in people's faces or stands in a wall, before anybody looks in the game | `py mpm.py measure <mod>` (add `--cell <room>`; [measure](docs/commands.md#measure)) |
| bring the Creation Kit's work back into the repo | `py mpm.py pull <mod>` (add `--apply` to copy), then commit the change with git |
| do everything that comes after saving in the Creation Kit | `py mpm.py ck-done <mod>` (next-id, pull, compile, spriggit save, deploy, the script tests, `release --check`, and a list of the records that changed), then commit |
| do everything that comes after editing a plugin's text | `py mpm.py text-done <mod>` (compile, build the plugin, deploy, voices, `lint`, the script tests, `release --check`, and a list of the records that changed), then commit; add `--repo-only` while the game runs |
| start the game for testing, and quit it (MO2 open on Mod Dev) | `py mpm.py game start`, then `py mpm.py game stop` |
| test a mod in the running game | `py mpm.py test <mod>` (add `--start-game` to have the game started and quit for you, and started again after a crash; `--changed` for only the tests that have to do with what you changed, `--match "(H4)"` for only the ones with that in their name). A test whose player dies, or whose game quietly loads an older autosave (the clock goes back), stops and fails and says so |
| see all pictures of the newest test run that has any at once | `py mpm.py sheet <mod>` (needs Pillow: `py -m pip install pillow`) |
| look at something in the running game | `py mpm.py live <script>`: a short script that loads a save, goes there, asks and takes pictures, all at once (`--words` lists what it can say) |
| make a mod's test saves (new slots only) | `py mpm.py test-save <mod> <name> --apply` |
| check, build or voice a quest's dialogue | `py mpm.py dialogue check <mod>` (then `build`, `script`) |
| have a voice whisper in the player's head, or a dream on a black screen, at a stage | a `(whisper)` or `(dream)` topic in the dialogue text ([how](docs/dialogue.md#whispers-and-dreams)) |
| hear a quest before its lines are recorded | `py mpm.py dialogue stand-in <mod>`, then `py mpm.py voice` |
| hear a quest built in the Creation Kit before its lines are recorded | `py mpm.py stand-in <mod>`, then `py mpm.py voice`, then restart the game |
| write a quest's stages, journal, objectives and their markers, start (from a book, the night, sleep or days) and aliases | a table in `<mod>/dialogue/stages.md`, then `py mpm.py dialogue check <mod>` and `build` |
| make voice files from recordings | `py mpm.py voice <recordings folder> --plugin <plugin> --out <mod folder>` (see [voice](docs/commands.md#voice) for the folder's layout) |
| test what a script does without starting the game | `py mpm.py script-test <mod>` ([how to write a test](docs/commands.md#script-test)) |
| run xEdit's error check on our plugin | `py mpm.py xedit check_errors "<plugin>"` (MO2 may stay open on Mod Dev) |
| turn Papyrus logging on or off | `py mpm.py papyrus-log on` / `off` |
| look up a record: what it is, who uses it, where it stands, who says a line | `py mpm.py find <name, words or form ID>` (add `--uses` or `--placed`; `--near X,Y` for a place) |
| look at a vanilla file for reference | `py mpm.py vanilla "<pattern>" --list` |

Each command's details are in [docs/commands.md](docs/commands.md). Commands that change files show what they'd do first: they change things only with `--apply` (or as their help says), and never replace a file without `--force`.

### 6. When something doesn't work

- **"py is not recognized":** Python isn't installed with the py launcher. Run the Python installer again, choose *Modify*, and tick "py launcher".
- **Nothing happens when I start the Moth window:** use the shortcut, or give `pyw` the full path to `mpm.py`. From the wrong folder, `pyw mpm.py corner` can't find `mpm.py` and, without a console, can't tell you.
- **A command says "Refused: …":** the line says why. Refusing is the kit being careful: a program open that holds the files, the wrong MO2 profile, a file that would be replaced.
- **The kit can't find a tool or folder, or a command refuses:** `py mpm.py doctor` (or `py mpm.py doctor --for <command>`) says what's missing and the fix.
- **"mpm.local.json isn't valid JSON …":** the line says where. The usual cause is a path with single backslashes: in JSON a `\` is written twice (`"X:\\Modding\\Tools"`), or use `/` (`"X:/Modding/Tools"`). Or run `py mpm.py setup`: it makes the file again (and keeps the broken one in `backups\`).
- **"… isn't a setting the kit knows":** a typo in `mpm.local.json`; the line says which setting it may have meant.
- **"stopped on an error the kit doesn't expect":** a bug in the kit. The line says where the details went (`builds\crashes\`): send that file with a bug report.
- **Something went wrong earlier:** `py mpm.py journal` shows each run and all it printed.

## Words used here

- **Creation Kit (CK):** Bethesda's free editor for Skyrim (in Steam: *Library → Tools*). It makes plugins. Its helper programs (the Papyrus compiler, LipGenerator for lip sync, Archive.exe) go into the game folder with it.
- **Plugin:** an `.esp`, `.esm` or `.esl` file holding a mod's records: its items, people, quests, dialogue. A **light plugin** (ESL) holds at most 2,048 new records (4,096 when its header is version 1.71, as the latest Creation Kit writes it) and doesn't use up one of the game's 254 plugin places.
- **Record, form ID, editor ID:** one thing in a plugin (a book, an NPC, a line of dialogue). Its form ID is its number (`0x803`); its editor ID is its name for modders (`MPM_MQ_Luna`).
- **MO2 (Mod Organizer 2):** keeps each mod in a folder of its own, and lays them over the game's `Data` folder only while it runs the game, so the game folder stays clean. A **profile** says which mods are on.
- **Mod Dev:** the MO2 profile for making mods. The kit does mod work there only, never in the profile you play with.
- **`[WIP]` mod:** a mod's working copy in MO2, named `[WIP] Moth Priest - <name>`, on in Mod Dev only. `deploy` fills it from the repo, the CK saves into it, and `pull` brings that back.
- **Overwrite:** MO2's folder for files that programs write and that belong to no mod yet.
- **The mods repo:** your clone of moth-priest-mods: the mods' sources and their history, kept with git and on GitHub.
- **xEdit (SSEEdit):** a free program that reads, checks and edits plugins. The kit runs its scripts without anyone clicking.
- **Spriggit:** a free program that turns a plugin into text files and back, so git can show which records changed.
- **Papyrus:** Skyrim's script language. A script's source is a `.psc` file; the game runs the compiled `.pex`.
- **Fragment:** a small script the CK attaches to a quest stage or a line of dialogue, run when it happens.
- **SKSE (Skyrim Script Extender):** lets plugins written in C++ run inside the game.
- **DevBench:** one such SKSE plugin ([Nexus mod 181326](https://www.nexusmods.com/skyrimspecialedition/mods/181326)). It lets `mpm test` drive the running game: the console, menus, dialogue, screenshots.
- **BSA:** an archive holding a mod's files (meshes, textures, scripts…) in one file.
- **git, clone, commit, pull request:** git keeps every version of the files. A clone is your copy of a repo, a commit is one saved change, and a pull request asks for a change to be taken into the repo on GitHub.

## Commands

Each command in detail is in [docs/commands.md](docs/commands.md).

**Setting up, and keeping an eye on things**

| Command | What it does | Runs where |
|---|---|---|
| [`setup`](docs/commands.md#setup) | Sets the kit up on this PC: finds what it can, asks for the rest, writes `mpm.local.json` when you say yes | on the PC where the kit runs |
| [`doctor`](docs/commands.md#doctor) | Is this PC set up for the kit? What's missing, what it's for, and how to fix it | anywhere |
| [`ready`](docs/commands.md#ready) | Is everything ready to mod? The check at the start of a modding session | on the PC where the kit is set up |
| [`corner`](docs/commands.md#corner) | The Moth window: a small window in a corner of the screen that shows what the kit is doing | on the PC where the kit is set up |
| [`studio`](docs/commands.md#studio) | A page in your browser that shows what's going on while we make a mod | on the PC where the kit is set up |
| [`journal`](docs/commands.md#journal) | The latest mpm runs and what came of them (every run is written down) | on the PC where the kit is set up |
| [`lock`](docs/commands.md#lock) | One game, Creation Kit or xEdit at a time on this PC: Claude sessions take the lock before starting one, and release it after | on the PC where the kit is set up |

**Working on a mod**

| Command | What it does | Runs where |
|---|---|---|
| [`deploy`](docs/commands.md#deploy-and-pull) | Copies a mod from the repo into its `[WIP]` mod in MO2, to try it | on the PC, MO2's Mod Dev profile |
| [`pull`](docs/commands.md#deploy-and-pull) | Brings a `[WIP]` mod in MO2 (the Creation Kit's work) back into the repo | on the PC, MO2's Mod Dev profile |
| [`ck-done`](docs/commands.md#ck-done) | Everything that comes after saving in the Creation Kit, in the right order, with one short report | on the PC, MO2's Mod Dev profile; game and Creation Kit closed |
| [`text-done`](docs/commands.md#text-done) | Everything that comes after editing a plugin's text, in the right order, with one short report. Stops at a line Spriggit would leave out | on the PC, MO2's Mod Dev profile; game and Creation Kit closed (with `--repo-only` only the Creation Kit) |
| [`build`](docs/commands.md#build) | Makes a mod's files from its sources with the steps in its `mod.json`, only what changed | on the PC, in the mods repo |
| [`compile`](docs/commands.md#compile) | Compiles Papyrus scripts (.psc to .pex) with the Creation Kit's compiler, and takes your user name, PC name and paths out of them | on the PC with the Creation Kit |
| [`textures`](docs/commands.md#textures) | Turns pictures (PNG...) into game textures (.dds) with texconv | on the PC with xEdit (texconv comes with it) |
| [`dds`](docs/commands.md#dds) | The facts about textures (.dds): size, format, mipmaps, video memory, and copies of the same path in MO2's mods | anywhere; the copies on the PC with MO2 |
| [`pack`](docs/commands.md#pack) | Packs a mod's loose files into one archive (BSA) named after its plugin, and checks it | anywhere |
| [`dialogue`](docs/commands.md#dialogue) | Reads a quest's dialogue and its stages written as text, checks them, builds them into the plugin (with Spriggit), lists the lines to record, and speaks stand-in voices for them | check anywhere; build where Spriggit is installed |
| [`stand-in`](docs/commands.md#stand-in) | Stand-in voices for every line in a plugin built in the Creation Kit, read from its Spriggit text, each in its speaker's voice type | where the plugin's Spriggit text is; Windows' own speech |
| [`voice`](docs/commands.md#voice) | Turns recorded lines (.wav) into the game's voice files with lip sync (.fuz) | on the PC with the Creation Kit |
| [`spriggit`](docs/commands.md#spriggit) | Plugins as readable text for the repo, and back (needs Spriggit) | wherever Spriggit is installed |
| [`vanilla`](docs/commands.md#vanilla) | Finds files in the game's own archives and copies them out for reference | on the PC with the game |
| [`find`](docs/commands.md#find) | Looks up a record of the game or of our mods in their Spriggit text: short, with a name after each form ID; who uses it, where it stands, what is near a point | where the vanilla Spriggit text is |
| [`navmesh`](docs/commands.md#navmesh) | Checks the paths people walk on in a mod's plugin, and what stands on them; makes an old lookup grid anew | anywhere; what stands on the paths needs the game and its vanilla Spriggit text |
| [`measure`](docs/commands.md#measure) | Measures a mod's rooms on the real meshes: what floats, which lamp hangs in people's faces, what stands in a wall | where the game and its vanilla Spriggit text are |
| [`next-id`](docs/commands.md#next-id) | Sets a plugin header's next object ID to its newest record + 1, after the Creation Kit reset it | anywhere |
| [`xedit`](docs/commands.md#xedit) | Runs an xEdit script on one of our plugins without anyone clicking | on the PC, through MO2's Mod Dev profile |
| [`papyrus-log`](docs/commands.md#papyrus-log) | Turns Papyrus logging on or off, and shows our mods' lines from the log | on the PC, MO2's Mod Dev profile |

**Testing and releasing**

| Command | What it does | Runs where |
|---|---|---|
| [`ck`](docs/commands.md#ck) | Drives the open Creation Kit with a short script (stages, dialogue, conditions, references), and opens and closes it under the lock | on the PC, MO2 open on the Mod Dev profile; needs [AgentCreationKit](https://github.com/IronAdamant/AgentCreationKit) |
| [`game`](docs/commands.md#game) | Starts the game for a test session through the open MO2 and waits for the main menu, quits it again (nothing is saved), and takes and releases the lock along the way | on the PC, MO2 open on the Mod Dev profile |
| [`test`](docs/commands.md#test) | Runs a mod's tests (in its `mod.json`, and one per line of its dialogue text) in the running game, through DevBench | on the PC, the game running from MO2's Mod Dev profile |
| [`sheet`](docs/commands.md#sheet) | Puts the pictures of a test run, or of a folder, on one page, each with its name | anywhere with Pillow |
| [`live`](docs/commands.md#live) | Runs a short script against the running game: load, go, look, ask, take pictures, in one command. Nothing can save | on the PC, the game running from MO2's Mod Dev profile |
| [`snapshot`](docs/commands.md#snapshot) | Takes a snapshot of our quests (stages, objectives, aliases), the player's items and magic effects in the running game, only reading; and says in plain words what changed between two. Tests can do it too | on the PC, the game running from MO2's Mod Dev profile |
| [`test-save`](docs/commands.md#test-save) | Makes the test saves a mod's `mod.json` lists: loads a save, runs steps, saves once in a new `MPM_` slot, never over an old save | on the PC, the game running from MO2's Mod Dev profile |
| [`lint`](docs/commands.md#lint) | Looks for Bethesda's known bug patterns (the ones USSEP fixes) in a mod's plugin text and scripts: properties never filled, stages and fragments that don't exist, updates nothing registers or stops | where the plugin's Spriggit text is |
| [`script-test`](docs/commands.md#script-test) | Runs the tests of a mod's scripts without the game, in about a second | on the PC, with Papyrus Analyzer and the game's script sources |
| [`quest-doctor`](docs/commands.md#quest-doctor) | Why a quest is stuck, won't start or shows no objective: the plugin's stages, aliases and scenes against the running game (who fills each alias, which scene line waits, who sits or talks). Reads only | where the plugin's Spriggit text is; the game running from MO2's Mod Dev profile for the live part |
| [`release`](docs/commands.md#release) | Checks a mod and builds the same zips the GitHub release makes | on a clone of moth-priest-mods |

## Settings

Settings that differ from one PC to the next (where the game is, where your tools are) are in `mpm.local.json`, next to `mpm.py`. `py mpm.py setup` writes it for you, and git ignores it. Every setting, and how to write the file by hand, is in [docs/settings.md](docs/settings.md).

## Tests

The kit's own tests, from the kit's folder (the same command GitHub runs for every pull request):

```
py tests/all.py                 # all of them, on all the processor's cores (about two minutes)
py tests/all.py --changed       # while you work: only the test files for what changed since origin/main
py tests/all.py live voice      # only the files with one of these in their name
```

Each test file runs in a Python of its own; only what failed is shown. Python's own command runs the same tests one file after the other, and takes about ten minutes: `py -W error::ResourceWarning -m unittest discover -s tests`. A file left open counts as a failure in both. `--changed` goes by names: it picks the test files that name a changed module or command, so run all of them before a pull request. `--jobs 4` leaves the other cores free, while you play, say. To include the checks against the real mods, set `MPM_MODS_REPO` to your clone of moth-priest-mods first (in PowerShell: `$env:MPM_MODS_REPO = "X:\Modding\Repos\moth-priest-mods"`). On GitHub they always run that way, followed by `release --check` on each mod, four times over: on Linux and on Windows, each with Python 3.12 (the oldest the kit supports) and 3.14. A few tests need Windows itself (how `mpm xedit` finds SSEEdit, for example): they run on the PC and in GitHub's Windows runs, and are skipped on Linux.

Shared pieces for the tests are in `tests/helpers.py`: fake plugins, scripts, textures, archives and repos, `git` for a test repo, and `run_mpm`, which runs a command as you would and gives back its exit code and what it printed.

The tests should stay quick (under two minutes on the PC). The kit waits for the real game, xEdit and other sessions in many places, and a pretend one answers at once, so a test makes those waits short instead of sitting them out: it sets the module's value for that test (`mock.patch.object(ingame, "SAVE_LOAD_SECONDS", 0.5)`), and the kit's own value doesn't change. `tests/helpers.py` has two helpers for it: `serve(server)` starts a pretend server that stops at once when the test ends, and `short_waits_for_a_pretend_game()` is for a test file that runs `mpm test` against a pretend game. To see the slowest tests, add `--durations 20` to Python's own command.

## Adding a command

Add one file to `mpm/commands/`, with `NAME`, `HELP`, `add_arguments(parser)` and `run(args, cfg)`. Nothing else needs to change. Its runs are written in the journal on their own; a command that only reads the journal says `RECORDED = False`. Add its tests to `tests/`.

Today only Python's standard library is used. Another language (C++, Rust…) may be used where it's clearly better for a task, as a separate program in its own folder that `mpm` runs; such a part says here what it needs to build and run.

## Credits

The checks for the Creation Kit's quiet changes (added masters, the header's next object ID, the navmesh index) follow the ideas of [AgentCreationKit](https://github.com/IronAdamant/AgentCreationKit) by IronAdamant (MIT License), written again for Skyrim SE. Skyrim's navmesh index and navmesh door layouts are from xEdit's record definitions (`wbDefinitionsTES5.pas`; only the layout is used, no code).

The checks of placed objects (the same object twice on one spot, size 0) follow the cell checks of [ForgeKit](https://github.com/Ssicaham/ForgeKit-SSE) by Ssicaham and ForgeKit contributors (MIT License, one of its two), written again in Python.

`mpm lock` (`mpm/lock.py`) follows the ideas of the shared claims ledger and launch queue in [skyrim-ai-assistant-toolkit](https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit) v4.5.0 by WingedGuardian (MIT License; `tools/shared_claims.py`, `tools/skyrim-launch.py`): a holder with its process id, its start time and its last activity, releasing someone else's lock only when its process is gone, no game runs and it has been quiet, and a first-come queue. Written again in our own words and code; nothing is copied.

The moth icon in the corner window's title bar (`mpm/icons/`) is the Moth Priest MO2 plugin's icon, by the same author as the kit.

The safety gate before `mpm test` acts on the game (`mpm/gate.py`: wait while a save loads, the game is paused, a menu is open or the player is in a kill move; exit code 3 for "busy, wait and retry", apart from "not running") follows the ideas of the safety gate in [skyrim-ai-assistant-toolkit](https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit) v4.5.0 by WingedGuardian (MIT License): its `tools/devbench-cli.sh` and its DevBench skill. Only the ideas are used, written again in Python; no code is copied.

The guard on the files a test changes (`mpm/testfiles.py`: back them up when a test starts, put them back three-way when it ends so other sessions' edits are kept, never a save) follows the ideas of the `--test-file`/`--game-file` backup and restore in [skyrim-ai-assistant-toolkit](https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit) v4.5.0 by WingedGuardian (MIT License), written again in our own code.

`mpm xedit` follows the design of AgentCreationKit too: its xEdit runner, the dialog allowlist and its rule format, DONE.txt and the Messages pane. `mpm/win32.py` and `mpm/xedit_scripts/check_errors.pas` are ported from it, with its MIT notice. `mpm ck` uses AgentCreationKit itself, as a separate program on the PC, to read the Creation Kit's windows and place references.

Game snapshots (`mpm snapshot`, the `snapshot` test step, `mpm/snapshot.py`) follow the ideas of `game_snapshot.py` in [skyrim-ai-assistant-toolkit](https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit) v4.5.0 by WingedGuardian (MIT License): a snapshot before and after, refused while a save loads, and a comparison that ignores what always changes. Written again for the kit; no code was copied.

`mpm quest-doctor` follows the idea of the quest-doctor skill of [skyrim-ai-assistant-toolkit](https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit) by WingedGuardian (v4.5.0, MIT License): compare what the plugin defines with what the running game reports. Only the idea is used; the code is our own, and nothing of the toolkit's GPL parts.

MIT license. Written by Claude (Anthropic) for SilentSilo45.
