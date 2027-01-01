# The commands

Every command of the MPM dev kit, in the order you'd meet them. `py mpm.py <command> -h` shows a command's options too. Back to the [README](../README.md).

- **Setting up, and keeping an eye on things:** [`setup`](#setup), [`doctor`](#doctor), [`ready`](#ready), [`corner`](#corner), [`studio`](#studio), [`journal`](#journal), [`lock`](#lock)
- **Working on a mod:** [`deploy`/`pull`](#deploy-and-pull), [`build`](#build), [`compile`](#compile), [`textures`](#textures), [`pack`](#pack), [`dialogue`](#dialogue), [`voice`](#voice), [`spriggit`](#spriggit), [`vanilla`](#vanilla), [`xedit`](#xedit), [`papyrus-log`](#papyrus-log)
- **Testing and releasing:** [`game`](#game), [`test`](#test), [`snapshot`](#snapshot), [`lint`](#lint), [`quest-doctor`](#quest-doctor), [`release`](#release)
- **[MO2 while it runs](#mo2-while-it-runs)**: how the kit talks to MO2 while it's open.

# Setting up, and keeping an eye on things

## `setup`

```
py mpm.py setup
py mpm.py setup --set spriggit=X:\Tools\Spriggit\Spriggit.CLI.exe --apply     # without a keyboard
```

Sets the kit up on this PC: it makes `mpm.local.json`, so you don't write it by hand. In three steps:
1. **What setup found**: each setting, and where it was found. The game folder: the one MO2 uses, else your Steam libraries, Windows' record of the game, or GOG. MO2: from MO2's own download handler. xEdit: from MO2's list of programs. Spriggit, xEdit, MO2, Papyrus Analyzer and your moth-priest-mods and mpm-devkit clones: in the folders near the kit. `private_words`: your Windows user name, your PC's name and your user folder's name (counted, never printed). `mo2_instance` only when your MO2 instance isn't the usual `Skyrim Special Edition`.
2. **What setup couldn't find**: what each one is for and where to get it, then it asks for its path. Paste it as you copy it (quotes and single `\` are fine; a folder that holds the program is fine too). A path that isn't there, or isn't the right thing, is asked again; Enter skips it.
3. **The settings to write**: then *Write them?* Nothing is written unless you say yes. Then *Make the Moth window shortcut?*, and the last line says what `mpm doctor` still finds missing.

What's in `mpm.local.json` already stays as it is: setup only adds what's missing, so it's safe to run again (after installing a tool, say). When the file is there, the old one is copied to `backups\` first. A broken file (not valid JSON) is shown, and replaced only when you say yes.

Without a keyboard (Claude, a script) nothing is asked and nothing is written: it shows what it would write. `--set KEY=VALUE` gives a setting it can't find (`game_dir`, `mo2`, `mo2_instance`, `xedit`, `spriggit`, `papyrus_analyzer`, `mods_repo`, `kit_repo`; `private_words` as words with commas), `--apply` writes, and `--force` is needed too when `mpm.local.json` is there already. Exit code 0 done (or nothing to add), 2 refused (a value it can't use, or the file there without `--force`).

## `doctor`

```
py mpm.py doctor
py mpm.py doctor --for xedit      # only what one command needs
```

Is this PC set up for the kit? It looks at everything the kit uses, and changes nothing:
- **The kit**: the settings file (a broken one too: doctor is the one command that still runs, and says where it's broken), unknown settings, Python 3.12 or newer, `pythonw` (for the Moth window), the `py` launcher, git, the folders the kit writes, and whether `private_words` has your Windows user name, your PC's name and your user folder's name (without printing them).
- **Game**: the game folder, the Creation Kit, its voice tools, `Archive.exe`, the vanilla archives, the Papyrus compiler and the game's script sources, SKSE.
- **MO2**: `ModOrganizer.exe`, the Moth Priest MO2 plugin (Claude's MO2 tools), the instance, the Mod Dev profile, whether Mod Dev keeps its own INI files, DevBench on in Mod Dev.
- **Tools**: Spriggit and the .NET SDK it needs, xEdit, texconv, Papyrus Analyzer (only `script-test` needs it).
- **Repos**: your moth-priest-mods and mpm-devkit clones.
- **Moth window**: its shortcut.

Each line is `ok`, `MISSING`, `BROKEN` or a `note`. A missing or broken one also says what it's **for** (the commands that need it) and the **fix**: what to install and where to get it, or the line to add to `mpm.local.json`. When a program isn't set but doctor can see it (in the folders next to the kit, or in MO2's list of programs), the fix is the line with its path, ready to paste. Then **What runs on this PC**: the commands that can run, and the ones that can't yet, with what each is missing. It ends with **Start with:** the first thing to fix. Exit code 0 when everything is found, 1 when something is missing or broken.

`mpm ready` and the Moth window show doctor's quick checks too; `mpm studio` shows all of them in its Setup part.

## `ready`

```
py mpm.py ready
py mpm.py ready --fetch     # ask GitHub what's new first
```

The check at the start of a modding session. It looks, and changes nothing:
- **Setup**: what `mpm doctor` checks, the quick ones (it runs no program): one line for each thing missing, and `py mpm.py doctor` for the fix.
- **MO2**: the instance, the Mod Dev profile, which profile MO2 opens, Papyrus logging. While MO2 runs, it also asks MO2 itself (see [MO2 while it runs](#mo2-while-it-runs)): is the Moth Priest plugin there, so Claude's MO2 tools work; which profile is open right now; is the plugin set to look only.
- **Mods repo**: the branch, files changed and not committed, commits not pushed or pulled.
- **Mods**: each mod against its `[WIP]` mod in MO2: in sync, to deploy, edited in MO2 (to pull), files only in MO2, and our files left in MO2's overwrite folder.
- **Programs**: which of our programs are open.
- **Kit**: whether this copy of the kit matches GitHub's `main`, file by file. It needs `"kit_repo"` in `mpm.local.json`: your clone of mpm-devkit.
- **In game**: SKSE in the game folder, and DevBench on in Mod Dev, which `mpm test` needs. With the game open, it also checks that DevBench answers. For each mod with a `"test_save"` in its mod.json (and each test's own `"save"`), it reads that save and warns when the save isn't there or needs a plugin that's off in Mod Dev: loading it would stop at the game's missing-content question (answer No).
- **Python**: the add-ons (Pillow, numpy...) that the mods' build scripts import, and whether they're installed. If one is missing, it gives the `pip install` line.

`--fetch` runs `git fetch` in the mods repo and the kit clone first. That asks GitHub what's new and changes none of your files, so "commits not pulled yet" and the kit check are up to date. The Claude session-start hook in moth-priest-mods runs `ready --fetch` when a Claude session opens there, and opens the corner window.

Each line is marked `ok`, `LOOK` (worth a look; what to do is in the line) or `STOP` (blocks modding). It ends with "Ready to mod." (exit 0) or "Not ready: ..." (exit 1).

## `corner`

```
pyw mpm.py corner                      # no console window; opens top-left
pyw mpm.py corner --where top-right    # another corner
py mpm.py corner --shortcut            # "Moth window" shortcuts on the Desktop and in the Start menu
```

A small dark window, with the Moth Priest moth in its title bar, that stays on top in a corner of the screen, beside MO2, the CK and the browser, and shows at a glance:
- a coloured dot and a headline: green "Ready to mod", yellow "Ready, with N thing(s) to look at", red "Not ready", purple "Running: ..." with the run's latest line;
- in large letters, how a Claude session does that works on its own for hours or days ("Work log: last line 6 min ago"), and the questions it has for you: see [A run nobody is watching](#a-run-nobody-is-watching);
- what could stop such a run: the game, the Creation Kit or xEdit not answering for 3 minutes ("Not responding"); a lock held for 10 minutes while its program is closed; less than 10 GB left on a drive the kit, the mods repo, MO2's mods, the game or your Windows user folder is on;
- the `ready` checks that need a look, worst first;
- the last run in the journal and what came of it, and the last 24 hours in one line: "Last 24 h: 214 runs · mpm test 12 ok, 5 failed · 1 crash (ck 11:52)", yellow when a run crashed;
- the newest `test` run: "Tests: lamp-book 2/2 passed (21:30)", and the first test that failed with why. While `mpm test` runs, the line under the headline says which test and step it's on ("Test 1/2 'opens' · step 3/6: talk to {jonna}");
- our Papyrus errors and warnings, with the latest one. A log from more than a day ago is only named ("an old one, 15 Dec 20:09"): its errors aren't counted;
- which of our programs are open;
- who has the [lock](#lock) for the game, the Creation Kit or xEdit: "Lock: free", or "Lock: dusk-wing session, for the game since 14:02" (purple). A lock its owner forgot says "(stale)" in yellow (nothing else warns about it: the next `lock take` releases it by itself), and "· 1 waiting" when a session waits for its turn. The window only asks, as `lock status` does: it never takes or releases the lock;
- a line you can click, "Quest doctor, snapshots ›": it opens the studio page at that part (`http://127.0.0.1:8471/#tools-box`), where you ask the [quest doctor](#quest-doctor) about a mod. When [snapshots](#snapshot) were taken, it says how many and the newest: "Quest doctor, snapshots (2, newest 'after' 14:30) ›".

Times from another day show the day ("20 Dec 14:02").

It asks for news every 2 seconds (the lock and the open programs: every 5) and runs the `ready` checks every 2 minutes ("Check again" runs them at once). At the bottom it says when the last news came ("updated 14:02:11"). When none came for 30 seconds the headline turns red, "No news since 14:02": what's below it is from then. "Open studio" opens the full studio page (it starts one if none is open); "Journal" opens it at its journal (`http://127.0.0.1:8471/#journal-box`). "On top" can be switched off. "Check again" then only changes the line about the checks. It only reads, like `studio`, and isn't written in the journal. It's Python's own Tkinter: nothing to install.

It opens in the top-left corner. To have another corner every time, put `"corner": "bottom-right"` (or `top-right`, `bottom-left`) in `mpm.local.json`. Drag it anywhere and it stays there, and opens there next time (the place is kept in `builds\corner.json`; if that place is off the screen now, say on a monitor that's unplugged, it opens in its corner instead). It's never taller than the screen. Drag its bottom edge to make it shorter and it keeps that height (also in `builds\corner.json`); while questions wait for you it grows as far as it needs to show them, and then goes back. A size Windows gives it, because you look through remote desktop or on another screen, isn't kept. When what it shows doesn't fit, a scrollbar shows on the right (the mouse wheel scrolls too), and the buttons stay at the bottom, always in sight.

Only one is open at a time, for the whole session: starting it again (say, Claude runs `pyw mpm.py corner` when it's already open, or it's minimized) brings the open one to the front instead of opening a second. The open window listens on 127.0.0.1:8472 for that, on this PC only.

`--shortcut` makes a **Moth window** shortcut, with the moth icon, on your Desktop and in the Start menu (right-click it there to pin it to the taskbar). The shortcut opens the window (or brings it forward) without a console; `--shortcut` itself doesn't open the window. The shortcuts start this kit's `mpm.py` with Python's `pythonw.exe`; the icon is `builds\moth.ico`, made from the moth pictures. Windows makes the shortcuts, through PowerShell (nothing to install). It makes the missing shortcuts and keeps the ones there as they are (it says which); `--force` replaces those too. Run it from the kit you use, the copy with your `mpm.local.json`: the shortcuts start the copy they were made from (from a copy that isn't set up, it says so). Windows only.

Started without a console (`pyw`, or the shortcut), the kit can't print anything you'd see. So when a command refuses or fails then, it shows why in a message box ("mpm corner: didn't work"). Only a wrong path to `mpm.py` stays silent, because then Python stops before the kit runs. Use the full path (e.g. `pyw X:\Modding\Tools\mpm\mpm.py corner`) or the shortcut.

### A run nobody is watching

When a Claude session works on its own for hours or days, it writes what it does in a Markdown file, its work log. Say where that file is in `mpm.local.json`:

```json
"work_log": "X:/Plans/work log.md"
```

Start the Moth window (and the studio) again after that. Both then show the log's last line, how long ago that line was written, and the questions in it. They only read it. The file has these two headings (capitals or not):

```
## QUESTIONS for the author

- May the bar be bronze?

## Log

- 23 Dec 11:02: START. Hall 4 first.
- 23 Dec 11:40: Hall 4 is placed. Next: its lights.
```

- **Log**: one list item per line, the newest last. One of these words, in capitals, as the first word after the date and time (with or without a colon) says how the run goes:

  | Word | What it says |
  |---|---|
  | `START` | a run begins |
  | `HANDOVER` | a session ends, but the run goes on: the clock keeps counting until the next line |
  | `TAKEOVER` | another session goes on with it |
  | `END` or `FINISHED` | the run is over |

- **QUESTIONS**: one list item per question; text outside the list isn't shown. "(none yet)", "N/A" and the like aren't questions. Tick a question (`- [x]`) or cross it out (`~~...~~`) and it's gone from the windows.

HTML comments (`<!-- ... -->`) and blocks of code between two ` ``` ` lines are skipped.

| The window says | Colour | When |
|---|---|---|
| Work log: last line 6 min ago | green | a run is going on, and its last line is at most 45 minutes old |
| Work log: quiet for 52 min | yellow | no new line for more than 45 minutes: it may be stuck |
| Work log: quiet for 1 h 40 min | red | no new line for more than 90 minutes: it probably is |
| No run going on (last line 22 Dec 16:03) | grey, small | the log has no `START`, or an `END` after it, or no new line for 24 hours |
| Work log: it can't be read | yellow | the file isn't there, or can't be opened |

Only a new last line counts, not any change of the file: when you tick a question, a run that died stays red. (Just after the window was started, only the file's date is known.) A log that isn't in use never turns red. But a run that died also turns grey after 24 hours: the time of the last line shows it. **Without a `START` line (or `TAKEOVER`, `HANDOVER`) there's no warning at all**, so whoever starts a run writes one first. Questions are always yellow, also when no run is going on.

Without `"work_log"`, these lines aren't there.

## `studio`

```
py mpm.py studio                 # opens http://127.0.0.1:8471/ in your browser; Ctrl+C stops it
py mpm.py studio --no-browser    # only prints the address (e.g. for Claude's browser pane)
py mpm.py studio --port 8480
```

A page that shows what's going on while we make a mod, updated every 2 seconds:
- at the top, [a run nobody is watching](#a-run-nobody-is-watching): the work log's last line, all its questions, what could stop the run, and the last 24 hours in one line;
- which of our programs are open (the game, MO2, the Creation Kit, xEdit) and whether Papyrus logging is on;
- who has the [lock](#lock) for the game, the Creation Kit or xEdit, at the top next to the programs: "lock: free", or "lock: dusk-wing session, for the game since 14:02" (the day too when that wasn't today). Hold the mouse over it for more: when it was last active, why it isn't stale, who waits. A lock its owner forgot turns yellow and says "(stale)", and the hint gives the command that releases it (`py mpm.py lock release-stale`). The page only asks, as `lock status` does, every 5 seconds: it never takes or releases the lock;
- a run that's going right now (a long xEdit or voice run), with its output as it's printed;
- the journal: the latest runs and what came of them; click one for everything it printed;
- each mod in the moth-priest-mods clone (`"mods_repo"`): its version, the release checks (every 30 seconds), and its plugins: how much of the light range they use and the header's next object ID;
- the Papyrus log's entries about our mods, as `papyrus-log show` finds them;
- **Tests**: each mod's newest `test` run: each test passed or failed, its steps (a failed or running test shows them open), why one failed, and its screenshots (click one for the full picture). While `mpm test` runs, you see the step it's on;
- **Dialogue**: for each mod with dialogue written as text (`dialogue/*.md`), its topics (a greeting shows as "Greeting") and lines: who says what, the note for the actor, when, then and the flags. Each response shows whether its voice file is in the mod ("♪ voice", "♪ no voice yet", or "not built yet" before `dialogue build --apply` gives it a name). Each line shows its test's last result (passed, failed with why, not run yet) or why it has no test. Topics with a failed test open by themselves; the ones you open stay open.
- **Quest doctor and snapshots**:
  - **Quest doctor**: a button for each mod whose plugin is in the repo as Spriggit text (`<mod>/source/spriggit/<plugin>/`, from `spriggit save`). Click one and the page runs [`quest-doctor <mod>`](#quest-doctor) and shows its report as text, the same as in PowerShell: what the plugin says, what the running game says, and what's wrong. Without the game it shows the plugin's part. It only reads, like the command. It's the one command the page runs. It's refused while `mpm test` or `mpm test-save` is driving the game (ask again when that has ended), and the report isn't written in the journal. When a plugin has several quests with stages, the report says so: use the command with `--quest` (or the page's address `/api/quest-doctor?mod=<mod>&quest=<editor ID>`).
  - **Snapshots**: the [snapshots](#snapshot) you took with `snapshot take` (the files in `builds\snapshots`), newest first, each with when it was taken, and the two commands (take one, compare two). Taking one stays a command: it needs a name and the quests to read.
- **Setup**: what `mpm doctor` finds on this PC (every 5 minutes): the things missing first, each with what it's for and the fix, which commands can run, and everything doctor looked at.

It's served by Python itself (no installs, no internet), only on this PC (`127.0.0.1`: nothing on the network can open it), and it only reads: it never changes a file or starts a program, and refuses anything but reading. It isn't written in the journal (it runs for hours and only watches). It answers only to its own address (`127.0.0.1` or `localhost`), so a website open in your browser can't read it. When it stops answering, a red bar at the top says since when, and the page dims; a part that can't be updated says so itself. If the port is in use (another studio open), it says so and stops.

## `journal`

```
py mpm.py journal                # the latest 20 runs, newest first
py mpm.py journal -n 50
py mpm.py journal --run <id>     # everything that run printed
```

Every mpm run is written down: one line in `journal\journal.jsonl` (what ran, with what, its exit code, how long, the last line it printed) and its whole output in `journal\runs\<id>.txt`. So you, I and a Claude session that wasn't there can all see what ran and what came of it, without the chat. While a run is going, its output is already in its file, and a mark `journal\runs\<id>.running` says it's going (taken away when it ends), so `mpm studio` can show it live. A run that was killed can't take its mark away, so the mark also names the run's process: once that has gone, the run no longer shows as running.

The journal is on where the kit is set up on a PC (it has `mpm.local.json`): in a `journal` folder next to `mpm.py`. `"journal"` in `mpm.local.json` puts it elsewhere, and `"journal": ""` turns it off. It's never in the repo (git ignores it), so the paths in it stay on your PC. Reading the journal isn't written in it, and a journal that can't be written never stops a command.

# Working on a mod

## `lock`

```
py mpm.py lock take --owner "dusk-wing session" --for game   # before starting the game
py mpm.py lock status                                         # who has it, who waits
py mpm.py lock release --owner "dusk-wing session"            # once the game has closed
py mpm.py lock take --owner "quest session" --for ck --wait 1800   # wait up to 30 min for your turn
py mpm.py lock release-stale --by "quest session"             # a lock someone forgot (only when stale)
```

Several Claude sessions can work on this PC at once. Only one of them may run the game, the Creation Kit or xEdit at a time: two of them on the same MO2 profile hold each other's files open, or one saves over the other. The lock says whose turn it is. It's one small file for the whole PC, `%USERPROFILE%\.mpm-devkit\lock\lock.json`, outside every repo, so every clone of the kit shares it (the `lock_dir` setting, or `MPM_LOCK_DIR`, moves it). Until 15 Dec 2026 it was in `%LOCALAPPDATA%`, but Windows gives the Claude app its own private copy of what it makes there: a lock taken by Claude's tools didn't show in your own Terminal, and the other way round. A copy of the kit from before that still looks in the old place: update it. Every take and release is written in `lock-log.jsonl` next to it.

- **take** makes it yours, and records your name, what you run (`--for game`, `ck` or `xedit`; default `game`), a process id and the time. If someone else has it, it refuses (exit code 2) and names them. With `--wait SECONDS` you join a queue instead and get it when it's your turn: first come, first served.
- **The process it follows** is your session's own program: the first one above mpm that isn't `py.exe`, Python or a shell (for a Claude session: `claude.exe`). Not `py.exe` itself, which ends with the command. While that program runs, the lock is never stale. `--pid` names another process to follow. If no such program is found, `take` and `status` say "It follows no process", and the lock then counts as in use for 30 minutes after its last take. Seen on the PC on 14 Dec 2026: `lock take --owner "kit tune-up" --for game`, run by a Claude session from its Bash tool, recorded a process that `lock status` then showed as still running, and `release` freed the lock.
- **Taking it again** with the same name only marks it as still in use (also while others wait in the queue), and keeps what it was taken for: `--for` is only needed to change that.
- **A name is one session's.** The same name counts as yours only if the lock wasn't taken by another process that still runs. A second session using your name is refused like anyone else ("the same name as yours..."): give each session a name of its own. If it really is the same session, from another window, release the lock first and take it again there.
- **release** gives it back. Only the name that took it can release it.
- **release-stale** releases a lock someone forgot. Only when all three are true: its process has gone, nobody has used it for 30 minutes, and no program of its kind is open (`SkyrimSE.exe` or `skse64_loader.exe` for the game, `CreationKit.exe`, `SSEEdit.exe`). Anything the kit can't tell counts as "still in use". `take` releases a stale lock by the same rules.
- **A session that ended without releasing it:** the Claude app can be the process of many sessions, so it may run on when the one that took the lock has ended, and the lock never becomes stale. When nobody has used such a lock for 30 minutes and no program of its kind is open, `status`, `take` and `release-stale` say how to free it: `If you know that session has ended: py mpm.py lock release --owner "H3"`. The kit never does that by itself.
- **`mpm xedit` takes it on its own** (`--owner`, or the `MPM_LOCK_OWNER` environment variable; default "mpm xedit (N)", N being that run's process id, so two runs at once never share a name), and releases it when xEdit has finished, also when the run fails. If your session already holds the lock under the same name, it uses yours and leaves it held.

**For the game, [`game start` and `game stop`](#game) take and release it for you.** A Claude session that starts the game another way, or the CK (MO2's `run_executable` tool, which the kit can't see), takes the lock by hand first, and releases it after the program has closed:

```
py mpm.py lock take --owner "<this session's name>" --for game     # refused? wait, or ask; never start anyway
# ... run_executable, play the test, close the game ...
py mpm.py lock release --owner "<this session's name>"
```

## `deploy` and `pull`

```
py mpm.py deploy <mods repo>\duskwing-moth            # shows what it would copy into MO2
py mpm.py deploy <mods repo>\duskwing-moth --apply    # copies it
py mpm.py pull <mods repo>\duskwing-moth              # shows what the CK changed in MO2
py mpm.py pull <mods repo>\duskwing-moth --apply      # brings it into the repo (never commits)
py mpm.py deploy <mods repo>\main-menu --to "[WIP] Moth Priest - Main Menu"    # a mod without a plugin
py mpm.py deploy <mods repo>\duskwing-moth --apply --prune    # also moves files that are only in MO2 into the backup folder
```

Each mod in the repo has a working copy in MO2, like `[WIP] Moth Priest - Duskwing Moth`, that is on in the Mod Dev profile only. `deploy` copies the repo's `mod` folder into it, to test what's in the repo in the game or the CK. `pull` brings it back: the Creation Kit saves into that MO2 mod, so this is how its work gets into the repo, where git shows what changed before you commit. For a plugin, `pull` also says what changed in words: masters the CK added, new and removed records (by object ID), the next object ID, and what `release --check` would say about it.

What keeps it safe:
- The MO2 mod is found by our plugin in it (or named with `--to` / `--from`), and must be on in Mod Dev and in no other profile. The released mods that Step Guide 3.0 uses are never touched.
- Both only show what they would do, until `--apply`.
- `deploy` never overwrites a file that was edited in MO2. A file there that differs from the repo, isn't any version git has of it and isn't what the last deploy put there stops it: pull it first, or use `--force`. Editing a script in the repo and deploying it time after time needs no `--force`, and no commit in between. When what it replaces came from another branch or another worktree, it says so next to the file: that one may be the newer one (git has it, or `backups\` does).
- **A plugin the CK saved in MO2 is never replaced by `--force`**, only by `--force-plugin`: it is the CK's work, and `ck-done` brings it into the repo.
- Every file `deploy` replaces is copied to `backups\` next to `mpm.py` first. It refuses while the game or the CK is open.
- `pull` never puts an older file over a newer one. When the repo's is newer it is kept, and listed as "kept" with the reason, and the rest comes in. When that file is the plugin, it also says how to give MO2 the repo's. (To take MO2's all the same: `--force`.)
- `pull` stops at a file with changes in the repo that MO2 never had: changed on both sides since they were last the same, or not committed. Then `--keep-scripts` keeps the repo's files (never the plugin) and brings in the rest, and `--force` takes MO2's; an uncommitted file it replaces is copied to `backups\` first. Committing first isn't enough: MO2's would then come over it. It never commits. It refuses while the CK is open (a save could be half written).
- Neither deletes anything: files on one side only are listed and left alone. MO2's `meta.ini` is never copied. Only `deploy --apply --prune` takes files out of the MO2 mod, and it moves them into the backup folder (see [below](#files-that-are-only-in-the-mo2-mod)).
- Text files (scripts) that differ only in line ends count as the same: git gives Windows line ends, the CK writes Unix ones.

How they know which side is newer: from git's history, and from a small record the kit keeps of what both sides had when they were last the same (`builds\in-mo2\<the MO2 mod>.json`, written by every `deploy --apply` and `pull --apply`). Never from file dates: a git checkout sets those to now. The record also says which repo folder it was, and when. So when the repo's file changed after that in the same folder, the repo's is the newer one; from another folder (a worktree) nobody can say, and a plugin like that is never replaced without `--force-plugin`.

Without the record (the first time, or when `"builds"` is `""`) git's history alone decides. When MO2 then has a plugin that git doesn't have, `pull` and `ck-done` take it only if it has every record the repo's has; else they stop and say which are missing.

Two things to keep right when you work in more than one place: every copy of the kit must have the same `"builds"` folder (a kit in a worktree of its own would start an empty record), and each command compares with the repo folder it is told, so give it the worktree you work in.

After `deploy --apply` copies files (or `--prune` moves some out), it asks MO2 to refresh (like F5), if MO2 is running. MO2 only sees new and removed files in a mod after a refresh, so a game started from MO2 would miss them otherwise. See [MO2 while it runs](#mo2-while-it-runs).

- `pull` leaves out what the mod's `mod.json` lists under `"pull"`: files that live in the `[WIP]` mod only, which the repo doesn't want, like the CK's placeholder voices or a script only used for testing. They show as "left out", and are neither copied nor replaced. `deploy` never calls them left over, and `--prune` never moves them:

  ```
  {"pull": {"leave_out": ["Sound/Voice", "Scripts/MPM_MQ_Test*.pex", "Source/Scripts/MPM_MQ_Test*.psc"]}}
  ```

  Paths are inside the `mod` folder, in any case. A folder covers everything in it, and `*` stands for any text (`Scripts/MPM_MQ_Test*.pex`). Don't list a script the repo removed here: that hides it from `deploy`, and the game goes on loading it. Move it out with `deploy --apply --prune` instead.
- `pull` also lists files in MO2's overwrite folder that look like this mod's (its scripts, a FaceGen folder named after its plugin): the CK puts new files there. Move them into the `[WIP]` mod in MO2, then pull again.

With `"mods_repo"` set in `mpm.local.json`, a mod's name is enough: `py mpm.py deploy duskwing-moth`. A mod without a plugin (Main Menu, say) can have its MO2 mod named once in `mpm.local.json`, instead of `--to` / `--from` every time:

```
"mo2_mods": {"main-menu": "[WIP] Moth Priest - Main Menu"}
```

### Files that are only in the MO2 mod

`deploy` copies files into the MO2 mod and never removes one. So a file the repo has removed (an old script, say) stays in the MO2 mod from an earlier deploy, and the game still loads it. `deploy` lists these files, with or without `--apply`, as "only in MO2", and says which kind each is:

- "no longer in the repo, git still has it": git knows this very file, so it was in the repo once (or it is on another branch) and the repo as it is now doesn't have it. It is left over.
- "never in the repo": git has never had it. The Creation Kit may have made it, and it wasn't pulled yet. Pull first if so: `py mpm.py pull <mod>`.

They are left alone, unless you add `--prune` to `--apply`. Then they are moved out of the MO2 mod into the same backup folder as the files `deploy` replaces (`backups\<date>-<time>-deploy-<mod>\`, at the same path as in the mod). Each is copied there and checked before it is removed from MO2. To put one back, copy it from there into the MO2 mod.

- `--prune` without `--apply` changes nothing: it shows what would be moved.
- `--prune` stops, and changes nothing at all, when one of the files was never in the repo: moving it could take away CK work that isn't in the repo yet. Pull first, or add `--force` to move those out too (they are in the backup folder like the rest). The preview ends with exit code 1 then, as it does for a file edited in MO2.
- Never listed and never moved: MO2's `meta.ini`, the voices (everything under `Sound\Voice\`: stand-in voices stay on the PC, by rule), and what the mod's `mod.json` lists under `"pull"`: `"leave_out"` (above). `deploy` only counts them: "3 file(s) that live in MO2 only".
- How `deploy` tells the two kinds apart: by git's history, the same way it tells an earlier deploy from a CK save. It doesn't go by the files' dates or by when the last deploy was: git's answer is exact (the very same file or not), and it needs no record of earlier deploys.

## `ck-done`

`py mpm.py ck-done <mod>`, after you saved in the Creation Kit and closed it. It runs the steps we used to do by hand:

1. `next-id` on the plugin in the `[WIP]` mod;
2. `pull` into the repo (what `mod.json` lists under `"pull": {"leave_out": [...]}` stays out: the CK's silent voice files, say). A script that is newer in the repo stays, and goes to MO2 in step 5. The report names both kinds: "from MO2" and "kept the repo's, MO2's was older" (or "MO2 had another version", when that came from another branch or worktree);
3. `compile` for each script that came in new or changed: the CK writes your user name, PC name and paths into a `.pex`, and this takes them out. Also for each script whose `.pex` is missing, still has those names in it, or is older than the `.psc` (after a compile that failed, or when the `.psc` was committed without its `.pex`). Not for a script whose `.pex` `mod.json` leaves out;
4. `spriggit save`;
5. `deploy`, so the compiled scripts are in MO2 too;
6. the script tests ([`script-test`](#script-test)), when the mod has them and Papyrus Analyzer is set, and `release --check`;
7. a list of the records that are new, changed or gone since the last commit. **The game's own records are listed apart**: each one should be a change we meant to make. The CK also rewrites records nobody touched on every save (regions in another order, noise in unused bits); those are only counted, so they don't hide the real changes.

Each step is one line; a step that fails shows everything it said, and the rest isn't run. It's safe to run again. Nothing is committed.

When several MO2 mods have the plugin, name the one the CK saved in: `--from "[WIP] ..."`. It stops before changing anything when:

- the plugin in MO2 is an older one than the repo's: nothing was saved on it. It says how to give MO2 the repo's (when MO2 also has other new files: `pull` first, which brings those in and keeps the repo's plugin);
- the plugin changed on both sides: the CK worked on an older one than the repo's (or you stand in the wrong worktree). The same when there is no record yet and MO2's lacks records that the repo's has. It names the records that differ;
- a script has changes in the repo that MO2 never had, and MO2 has another version of it.

For the last two, `--force` takes MO2's. To keep the repo's: `--keep-scripts` for scripts and other files (it gives them to MO2 too), and for a plugin the `deploy` command it prints. Whatever is replaced and isn't in git is copied to `backups\` first, and `ck-done` says in which folder.

## `text-done`

```
py mpm.py text-done main-quest                  # after editing files in main-quest/source/spriggit/
py mpm.py text-done main-quest --repo-only      # leaves MO2 alone: works while the game runs
```

The counterpart of `ck-done`: there the Creation Kit changed the plugin and the text follows; here you (or a Claude session) changed the plugin's text, and the plugin follows. It runs these steps:

1. `compile` for each script whose `.pex` is missing or older than its `.psc`;
2. the plugin is built again from its text, in a scratch folder, and gets the right next object ID. Then it is turned back into text, to see what it really holds. **Spriggit doesn't complain about a misspelled line, it leaves it out**: then `text-done` stops, with the plugin and its text as they were, and names the lines. Put them right, or take them out; a line that only repeats a default is left out too, and `--drop-lines` goes on without them. Else the plugin and its text in the repo are replaced;
3. `deploy` into the `[WIP]` mod;
4. voices: a stand-in for each line without a recording (`stand-in`), then the game's voice files that are missing or older (`voice --missing`). `--no-voices` skips this;
5. `lint`, the script tests ([`script-test`](#script-test), when the mod has them), `dialogue check` (when it has `dialogue/*.md`) and `release --check`. All of them run, also when one finds a problem;
6. a list of the records that are new, changed or gone since the last commit.

It stops at the first of steps 1 to 4 that fails, and it's safe to run again. Nothing is committed. What it replaces in the repo is copied to `backups\` first. The exit code is 1 when a step failed or a check found a problem.

It refuses, before it changes anything:

- while the game or the Creation Kit is open. With `--repo-only` it skips steps 3 and 4, so only the Creation Kit must be closed;
- when the plugin has work its text doesn't know: you saved in the Creation Kit or xEdit and pulled, without `spriggit save`. Building it from the text would lose that work. It says what to do first; `--force` builds from the text all the same. (`text-done`, `spriggit save` and `layout write` remember each plugin they wrote together with its text, in `builds\pairs.json`; a committed plugin counts as matching its text);
- when MO2 has work the repo doesn't have (you saved in the Creation Kit and didn't run `ck-done`).

A record with a number outside the light range stops it at step 2, with the plugin and its text as they were.

## `build`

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

## `compile`

```
py mpm.py compile main-quest\source\scripts --out scratch\Scripts
py mpm.py compile one\MPM_Script.psc --out scratch\Scripts --force    # replace the .pex that's there
```

Compiles each `.psc` (a folder means all the `.psc` in it) with the Creation Kit's own compiler, `PapyrusCompiler.exe`, from the game folder's `Papyrus Compiler` folder. The compiler needs the game's script sources: unpack the Creation Kit's `Scripts.zip` in `Data`, so `Data\Source\Scripts` has them (`py mpm.py doctor` says if they're there). Scripts that use SKSE or another mod's scripts need those sources too: put their folders in `papyrus_imports` in `mpm.local.json`.

The compiler writes the full path of the script, your Windows user name and your PC's name into every `.pex`. Right after compiling, `compile` takes them out (the path becomes the file name, the names become `anonymous`); nothing else in the script changes. When the compile fails, the compiler's own lines say where (`MPM_Script.psc(3,2): variable Foo is undefined`).

In a recipe: `{"name": "scripts", "mpm": ["compile", "{folder}/source/scripts", "--out", "{out}/Scripts"], "inputs": ["source/scripts/*.psc"], "outputs": ["Scripts/MPM_Script.pex"]}`.

## `textures`

```
py mpm.py textures tablet_d.png tablet_n.png --out scratch\textures             # BC7, the default
py mpm.py textures tablet_g.png --out scratch\textures --format BC1_UNORM        # no alpha, smaller
```

Turns each picture into a `.dds` with the same name and all its mipmaps, with Microsoft's texconv. texconv comes with xEdit (in its `Edit Scripts` folder), so `xedit` in `mpm.local.json` is enough; or set `texconv` to another one. Formats: `BC7_UNORM` (colour and normal maps, the best quality), `BC1_UNORM` (no alpha), `BC3_UNORM`, `BC5_UNORM`, `B8G8R8A8_UNORM` (no compression).

In a recipe: `{"name": "textures", "mpm": ["textures", "{work}/tablet_d.png", "--out", "{out}/textures/x"], "outputs": ["textures/x/tablet_d.dds"]}`.

## `dds`

```
py mpm.py dds "<MO2 mods>\[WIP] Moth Priest - Duskwing Moth\textures"
```

The facts about textures, from their headers: size, format, mipmaps, cube map or array, and the video memory each takes. For a texture in a `textures` folder it also lists MO2's mods with a file at the same game path, and whether that copy is byte for byte the same (a different copy wins or loses by MO2's mod order). A folder means every `.dds` in it. It reads only and changes nothing. Idea from t39 (houseCARL): the pixel statistics and PNG previews are not in it yet.

## `pack`

```
py mpm.py pack duskwing-moth                 # into builds\duskwing-moth\pack\Moth Priest - Duskwing Moth.bsa
py mpm.py pack duskwing-moth --out <folder>  # somewhere else
```

It packs a mod's loose files (meshes, textures, scripts, sounds...) from its `mod` folder into one Skyrim SE archive (BSA, version 105). That's one file instead of hundreds for a big mod. The archive is named after the mod's plugin, so the game loads it together with that plugin. These stay loose, next to it: plugins, files at the top of `mod`, and SKSE plug-ins, which the game can't load from an archive. Then it reads the archive back and checks every file against the original. It writes only into mpm's `builds` folder (or `--out`), never into the repo or MO2, and doesn't replace an archive without `--force`.

The archive isn't compressed. That's valid for the game: its own Interface and Voices archives aren't compressed either, and sounds and voices must never be. Names are kept the way the game finds them, by Bethesda's name hash (from UESP's archive format page). Our hash matched every folder and file name in seven of the game's own archives, about 130,000 names. Names must use Western European letters only, which is all an archive can hold.

## `dialogue`

```
py mpm.py dialogue check main-quest            # reads main-quest/dialogue/*.md and shows every problem with its file and line
py mpm.py dialogue build main-quest            # shows what it would make in the plugin
py mpm.py dialogue build main-quest --apply    # builds it, through Spriggit, into the builds folder
py mpm.py dialogue script main-quest           # the lines to record: lines.csv for mpm voice, and a page per speaker
py mpm.py dialogue stand-in main-quest         # Windows' own voice speaks the lines not recorded yet
py mpm.py dialogue vanilla "just this once" --voice-type FemaleYoungEager   # a line of the game's own, by its words
```

A quest's dialogue and its stages, written as text: how to write them, and what `check`, `build`, `script` and `stand-in` do with them, is in [dialogue.md](dialogue.md).

## `voice`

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

For each line it makes the audio mono, 44.1 kHz and 16-bit (ffmpeg), makes the lip sync from the audio and the text (LipGenerator), compresses the audio (xWMAEncode), and packs both into the `.fuz` the game plays. The files land in `Sound\Voice\<plugin>\<voice type>\` in the mod. `--with-wav-lip` also keeps the `.wav` and `.lip`, which the Creation Kit uses. The tools come with the Creation Kit (`<game>\Tools\LipGen`) and run in a scratch folder that is removed afterwards. Nothing is overwritten without `--force`. `--missing` makes only the files that aren't there yet, or were made from another recording (a stand-in spoken again, or a real recording in its place), so it needs no `--force`. A `.fuz` gets the date of the recording it was made from; when the two dates differ, newer or older, it is made again, and the old one is copied to `backups\` first. (So the first time, files made before this rule are all made again.) A line with no text in `lines.csv` needs no voice file: it is left out, and named. `--language` is LipGenerator's language (default `USEnglish`) and `--bitrate` the audio's (default 48000).

## `stand-in`

```
py mpm.py stand-in main-quest --list        # every line in the plugin, its voice type and file name, and what is skipped
py mpm.py stand-in main-quest               # Windows' own voice speaks each line not recorded yet
```

Stand-in voices for a plugin built in the Creation Kit. It reads the lines from the plugin's Spriggit text (`<mod>/source/spriggit/<plugin>/`, written by `mpm spriggit save`), so it needs no dialogue text: since 7 Dec the Main Quest's lines are made in the CK. The `.wav` files and `lines.csv` go to `builds\<mod>\voice-plugin\`; then `mpm voice` makes the game's voice files from them (the command it prints has the paths), and **the game must be restarted** to find new loose files.

Each line's voice type comes from who says it, the first of:
1. the line's Speaker (a scene line can name one: Velenne's lines in the dusk scene);
2. one GetIsID condition that must be true: the NPC it names (Luna's motto; Urag, Farengar and Lami);
3. the scene that says the line's topic: its actor's quest alias, filled by a forced reference or a unique actor (Luna's lines in the dusk scene), by Create Reference to Object (Brother Ulpius in the ambush scene), or by an alias of another quest in the plugin (*External Alias Reference*: Jodanya in ending C). When nobody can be named that way, the line is skipped.

Then that NPC's voice type. Our NPCs and voice types come from the plugin's text; a vanilla one is read from its master in the game's `Data` folder. A line with no single speaker, like the town's line that anyone in Morthal says, is skipped and listed with the reason (it needs a file per voice type; that's for when the voices are decided). A recording is never replaced, and a stand-in is only spoken again when its text changed (or with `--force`). `--plugin` picks the plugin when a mod has several; `--out` puts the files elsewhere.

## `spriggit`

```
py mpm.py spriggit save lamp-book --force             # every plugin in lamp-book/mod/ as text in lamp-book/source/spriggit/
py mpm.py spriggit to-text "My Mod.esp" --out "My Mod text"
py mpm.py spriggit to-plugin "My Mod text" --out "My Mod rebuilt.esp"
```

Commit the text with the plugin: the pull request then shows exactly which records changed. Spriggit is a separate free program (Mutagen-Modding, GPL-3.0); download its command-line version (`Spriggit.CLI.exe`, not the window version `Spriggit.exe`) and put the path to that file in `mpm.local.json` as `"spriggit"`. Its first run downloads its text format from NuGet, so it needs the internet once and the .NET SDK that format was built for (.NET 10 for Spriggit 0.41; the runtime alone isn't enough). The kit asks Spriggit for its version and uses the text format of the same version. Nothing already there is replaced without `--force` (exit code 2, nothing written): for `save`, commit the text from before first, so git keeps it, then save again with `--force`.

The text is for reviewing changes. Ship the plugin made in the CK or xEdit, not one rebuilt from the text: with Spriggit 0.41, a plugin rebuilt from its text has the same records and values, but a book's text gets Windows line breaks, some fields come out in another order, and the header's record count changes.

## `find`

`py mpm.py find <text>` looks a record up in the game's own plugins and in ours, and answers in a few lines. It is made to be read by a Claude session: one language, no version numbers, face shapes or skill tables, and a name after each form ID (`Voice: 013AEE:Skyrim.esm (MaleArgonian)`).

| Ask | What you get |
|---|---|
| `find ScoutsManyMarshes` | the record |
| `find 01B140` or `find 01B140:Skyrim.esm` | the same by form ID; a placed reference too |
| `find "swamp-folk"` | by its name in the game, or by words someone says |
| `find Windhelm --type Packages` | only one type, called as Spriggit's folders are |
| `find ScoutsManyMarshes --uses` | the records that name it |
| `find CommonShelf01 --placed` | where it stands |
| `find --near 140269,34150 --within 300` | what stands around a point in Tamriel; `--in <cell>` for a house or another worldspace. Write `--near=-13595,7200` when the first number is negative |
| `--all` | every line as it is |

Several matches give a list of at most 30 (`--limit`). A record that another plugin changes too (USSEP) is shown once per plugin.

**The text it reads:** the vanilla plugins in `<builds>/vanilla-reference/spriggit/<plugin>/` (made once each with `py mpm.py spriggit to-text`; they are Bethesda's, so they stay on the PC), and the Spriggit text of each of our mods. The first run reads it all into one file, `<builds>/records.sqlite` (about a minute for the game, its DLC and USSEP); after that an answer takes about a second, and only a mod that changed is read again. If you delete the file, the next run makes it again.

**Whose mods?** A plain mod name (`main-quest`), here and in every other command, means the worktree of the mods repo you stand in, when you stand in one; else `mods_repo` from the settings.

## `vanilla`

```
py mpm.py vanilla "*mothpriest*" --list                      # what is there
py mpm.py vanilla "textures/dlc01/clothes/blindmothpriest/*" --out "Moth Robe reference"
```

It searches only Bethesda's archives (`Skyrim - *.bsa`, Update, the DLCs, Creation Club), in the order the game loads them, so when two archives have the same file you get the one the game uses. Patterns use `*` wildcards; case and `/` or `\` don't matter. Files keep their game paths under `--out` (without it, `vanilla-reference` in the builds folder: never the folder you are in, which may be a repo), and are never overwritten without `--force`.

What comes out is Bethesda's: for reference on your PC only, never committed or released.

## `next-id`

```
py mpm.py next-id main-quest                       # shows what it would set in the mod's plugin in the repo
py mpm.py next-id main-quest --apply               # sets it
py mpm.py next-id "<MO2>\mods\[WIP] Moth Priest - The Last Dusk\Moth Priest - The Last Dusk.esp" --apply    # one plugin file, here MO2's
py mpm.py next-id main-quest --free 20             # 20 numbers that are free for new records
```

A plugin's header (HEDR) names the object ID the Creation Kit gives the next new record. The CK resets it when it saves (in Main Quest B2 to 0x350B, past the light range 0x800–0xFFF), so the next record it made would be out of range. `release --check` warns about it; `next-id` sets it to the newest of the plugin's own records + 1 (0x800 when it has none yet). Only those 4 bytes change.

- Only shows what it would do, until `--apply`.
- `--apply` first copies the plugin to `backups\` next to `mpm.py` (the folder it names), writes the new bytes next to the plugin, reads them back, and only then replaces the plugin.
- `--out FILE` writes the changed plugin there instead and leaves the plugin alone. A file already there is only replaced with `--force`.
- `--free` shows numbers for records you write in the plugin's text yourself (10, or as many as you say). In a light plugin it takes the lowest first, so the gaps that the Creation Kit never fills are used; in another it begins after the newest record. It leaves out a number that is only in the plugin's text in the mods repo so far, and says so when there is no such text. Nothing is changed. Exit code 1 when the plugin has fewer.
- The plugin's own name (`"Moth Priest - The Last Dusk.esp"`) works from any folder: it means the one in the mods repo.
- It refuses a plugin that isn't ours (`own_plugins`), and runs while the game or the CK is open.

Fix it where the CK will read it next: the `[WIP]` mod in MO2 (before the next CK round), and the repo's copy after `pull`.

## `layout`

```
py mpm.py layout joins DweRmLgCorIn01          # how the game's own ruins put pieces next to this one
py mpm.py layout joins DweRmLgCorIn01 --all    # also the joins vanilla uses only once
py mpm.py layout check <layout file>           # what is wrong with a layout, and the record count
py mpm.py layout picture <layout file>         # the layout seen from above, as an SVG picture
py mpm.py layout place <layout file>           # what the CK would place and move back
py mpm.py layout place <layout file> --apply   # the CK does it (open it first: ck --start)
py mpm.py layout write <layout file>           # the same, written into the plugin without the CK (--apply: do it)
py mpm.py layout compare <layout file>         # after ck-done: which pieces stand where the layout says
py mpm.py layout furnish <layout file> --room no             # the vanilla rooms built like our room no1, no2 ...
py mpm.py layout furnish <layout file> --room no --from 3    # the lines that furnish it as the 3rd is (--apply: add them)
```

For building a ruin (or any interior) from a written layout file, one piece per line, and having the Creation Kit place the pieces, or writing them into the plugin. How a layout is written is in `mpm/layout.py`; the design is `docs/superpowers/specs/2026-12-21-layout-design.md`.

`joins` lists how vanilla puts other kit pieces next to this one: on which side (north = +y in the piece's own frame, however it is turned in its cell), how far, turned how, and how often. It learns this once from the game's text in `builds\vanilla-reference\spriggit` (made with `spriggit to-text`) and keeps it in `builds\layout\`; the first time takes about two minutes. `--kit` names the letters a kit's pieces start with (default `Dwe`, the Dwarven kit). Only reads.

`check` reads the lines and stops at the first it can't read, saying which; then it says whether every piece is a record of the game or our mods, whether vanilla has a join for every `next to` (with its turn, if the line gives one), whether two pieces of one kind stand in the same place, and whether the pieces fit in the layout's `budget` and in the new records its plugin still has room for (a light plugin, as `next-id` counts them). Exit code 0 when all is fine, 1 with problems.

`picture` draws the layout from above (north up): each piece the outline of its record's Object Bounds, turned as it stands, with its name; one drawing per level (heights rounded to 128 units), side by side. It writes `builds\layout\<layout>.svg`, or `--out FILE`; a file already there is only replaced with `--force`. Open it in a web browser. A piece whose `next to` can't be worked out, or whose name is given twice, is left out; an unknown piece is drawn as a small square.

`place` brings the cell in line with the layout, through the open Creation Kit: **the layout file is the master**. Each piece gets the editor ID `prefix` + its name (`MPM_KB_hall2`), and that is how the pieces in the cell are matched to the layout. A piece that isn't in the cell is placed (dragged in from the Object Window, then its position and turn typed into its Reference window); one that stands elsewhere or is turned otherwise (more than 2 units or half a degree) is moved back, so a nudge by hand in the CK is undone unless it is written into the layout; one in its place is left alone. One that is made from another object than the layout says (a name used again) is only named: `write` changes it. A piece with the prefix that the layout no longer has is only named: delete it by hand in the CK. Where the pieces stand is read from the plugin's Spriggit text, so run `ck-done` after every CK session.

- Without `--apply` it only says what it would do.
- It refuses a layout that doesn't pass `check`, with or without `--apply`.
- `--apply` refuses unless the CK is open under the lock with the layout's plugin as its active file (`py mpm.py ck --start "<plugin>"`), and until `ck-done` has written the plugin's text again since the last `place --apply` (else it couldn't know what the CK placed, and would place it twice). It moves the mouse: nobody should use the PC meanwhile. A piece takes about 14 seconds, so run a large layout in the background; when one step takes longer than 15 minutes, it is ended as a hanging `ck` script is.
- Turn, tilt and scale are compared and set. A light's radius and fade are not (a note says so): `write` sets those.
- The CK saves every 25 changes and at the end. When a step, opening the cell or a save fails, it stops there, says how many changes it made, and saves nothing more; look at the CK, save if it is right, run `ck-done`, and `place` again goes on where it stopped.

`write` does the same as `place` without the Creation Kit: in about a minute for hundreds of things, where the CK takes about 14 seconds each. It is meant for a room's many small things (what `furnish` copies), and it is the only one that sets a light's radius and fade. The plugin is turned into text with Spriggit in a scratch folder, only the layout's pieces are changed in it, and it is turned back into a plugin. That plugin is then read back and checked: the same header and masters, every other record's text unchanged, the new records and no others, and each piece where the layout says. When anything else differs, it stops and nothing is replaced. When all is right, the old plugin is copied to the backups folder, and the plugin and its text in the repo and the plugin in MO2 are replaced. Nothing is committed.

- Without `--apply` it only says what it would do.
- `--apply` refuses while the game or the CK is open, and when the plugin in MO2 isn't the one in the repo (run `ck-done` or `deploy` first).
- It works out what to do from the plugin itself, not from the repo's text, so an old text can't make it place things twice.
- A name used again for another object (after furnishing a room anew) gets the new object, in the same record.
- It refuses things from a plugin that isn't a master of ours (a Dawnguard thing needs Dawnguard.esm as master).
- It never writes people or creatures: place those in the CK. The first thing in an empty cell must come from the CK too.
- Afterwards open the cell in the CK, look at it, and make the navmesh there: a navmesh doesn't know about things written after it.
- New records get the lowest free numbers of a light plugin, as the CK's own *Compact Active File Form IDs* gives them. So the numbers after the newest record stay free for the CK, which hands out only those. (Compact moves records from outside the light range into the gaps; it doesn't move one that is inside.)

`furnish` copies the things of a vanilla room. The room is the layout's pieces with one name and a number (`--room no`: no1, no2 ...). Without `--from` it lists the vanilla rooms built like it, best first: how many pieces are the same kind and stand alike, how many places are filled by any piece of the same set, and how many things stand there. A room in `Tamriel` is one outside, like a ruin's tower. With `--from N` it shows the layout lines for the things of the Nth room, moved and turned to ours, with tilt, scale and each light's own radius and fade; `--apply` adds them to the layout file, named `no_01`, `no_02` ... Then `check` and `write` (or `place`).

- Left out: the rooms' and halls' own walls, doors, containers, activators (traps, buttons), sounds, markers, enemies and bodies, and what only appears later in the game's own quests. The names left out are shown. `--take REGEX` takes some of them after all, `--skip REGEX` leaves out more.
- The copied things are as Bethesda placed them, so something may stand in a doorway that their room didn't have. Look at the room, delete lines, and `write` again. A thing whose line is deleted isn't deleted from the cell: `write` names it, and you delete it in the CK.

`compare` says, from the plugin's Spriggit text (so after `ck-done`), how many pieces stand where the layout says, which are missing, which have moved, and which pieces with the prefix the layout no longer has. Exit code 0 when all are in place, 1 otherwise. The counts are kept in `builds\layout\<layout>.compare.json`: `mpm ready`, the corner window and the studio show the last compare of each layout (a warning while some are missing or moved). That line is the last compare's result, with its time, not a fresh look: after changing the cell, run `ck-done` and `compare` again.

## `navmesh`

```
py mpm.py navmesh main-quest                     # every cell of the mod with a navmesh
py mpm.py navmesh main-quest --cell Library      # only cells with this in their name
py mpm.py navmesh main-quest --no-things         # only the navmesh itself, not what stands on it
py mpm.py navmesh main-quest --fix-grid          # make old lookup grids anew in the mod's text
```

A navmesh is the floor as the people in the game see it: triangles side by side. Somebody who stands still, walks in circles or never comes is often on a navmesh with a fault, and the fault can't be seen in the game. This reads the navmeshes in the mod's plugin text and says what is wrong:

- **not in the lookup grid:** the game finds the triangle under somebody's feet with a board of squares (the lookup grid), which the Creation Kit makes when you finalise the navmesh. A corner that was moved afterwards, in the text, leaves it behind: people stand still there. `--fix-grid` makes it anew, in the text and nothing else; then build the plugin with `py mpm.py text-done <mod>`;
- **upside down** and **a line, not a triangle:** nobody can walk on those;
- **wrong neighbour**, **one-way side** and **open seam:** two triangles lie side by side, but one or both don't know it, or the wrong one is named, so people don't cross there;
- **no lookup grid** and **outside its own box:** the navmesh was never finalised after the last change;
- **something stands on the path:** furniture or a wall on a triangle, at a height between 30 and 100 units above it (lower is walked over, higher is walked under);
- **no floor under it:** a path in the air.

The last two are only for the mod's own rooms, and look at the real meshes as [`measure`](#measure) does, so they need what it needs. They are there to be looked at: a triangle of which only a corner is under a table is mostly fine.

Some of the game's own navmeshes have faults too. Where the mod changes one of those, only faults that the game's doesn't have are shown; `--all` shows all. A navmesh in two or more parts is named too (it isn't counted as a fault): nobody walks from the one to the other, unless a door joins them. `--limit` says how many of each kind are listed (15).

`release --check`, and so `text-done` and `ck-done`, also warns about a navmesh with a fault (not about what stands on it). Without `--fix-grid` it only reads. Exit code 0 when nothing is found, 1 when there is something to look at, 2 when it refuses.

## `measure`

```
py mpm.py measure main-quest                     # every room of the mod
py mpm.py measure main-quest --cell Library      # only rooms with this in their name
py mpm.py measure main-quest --only book         # only things with this in their name
py mpm.py measure main-quest --game-only         # with the game's own meshes, whatever mods are on
```

Measures how the things in a mod's own rooms stand. Run it after you furnish a room, and before you look at it in the game.

A record only says how big a box its thing fits in. The box doesn't say where a table's top is, or where a bookcase has its feet, so things placed by those numbers may float. `measure` reads the meshes themselves and says, for each room:

- **in the wall:** how much of a thing is in or behind a wall or a pillar. A thing that is quite inside one is found by looking round from its middle: whoever stands in the room sees the fronts of the walls, whoever is inside a pillar sees their backs;
- **low:** a hanging lamp with less than 140 units of free height under it (a person is 128 high), unless furniture stands there;
- **floats:** how far a thing is above what is under it, and the height (z) at which it would stand. Less than 2.5 units isn't named;
- **sunk:** a third of the thing or more is down in what is under it;
- **nothing under:** no surface under it at all.

A thing on the list isn't always wrong. The game's own rooms have a few too: a pot that hangs over a fire, a pile sunk into the floor. Look at each one, in the Creation Kit or in the game.

What it doesn't see: places outdoors (the ground isn't a mesh), rooms of the game that the mod only adds things to (the mod's text doesn't have their walls and floors), whether something meant to hang (a painting, a wall shelf, a sconce) touches its wall, and which way a thing faces. The mod's own meshes, in the repo, come first (its copy in MO2 isn't looked at). For the rest it takes the mesh that the game would load with the mods that are on in Mod Dev, and says whose those are: USSEP, say, mends some of the game's. Players without that mod see the game's own mesh, so look with `--game-only` too before a release. A book is measured by its collision box. At the end it names the meshes it couldn't read. `--limit` says how many of each kind are listed (40).

It needs the game's text in `builds\vanilla-reference\spriggit` (made with `spriggit to-text`). Only reads. Exit code 0 when nothing is found, 1 when there is something to look at, 2 when it refuses.

## `xedit`

```
py mpm.py xedit check_errors "Moth Priest - Duskwing Moth.esp"            # xEdit's Check for Errors, read-only
py mpm.py xedit "my script.pas" "Moth Priest - Duskwing Moth.esp" --save  # a script that changes the plugin
```

It starts xEdit (SSEEdit) through MO2 in the **Mod Dev** profile, loads only the plugin and its masters, runs the script, and prints what happened. The script's own output (for `check_errors`: `errors.txt`) is in the run folder it names.

- **MO2 may stay open.** When MO2 is open with its Moth Priest plugin and has the Mod Dev profile open, the kit asks that MO2 to start xEdit: the entry in MO2's list of executables whose program is your `"xedit"` setting, with this run's own arguments in place of the ones set there. No second MO2 is started, and MO2 is still open afterwards, for the game. When MO2 is closed, the kit starts MO2 for the run (`ModOrganizer.exe -p "Mod Dev" run ...`), as before. If MO2 first asks you whether it may start the program, the kit says so and waits up to 5 minutes for the answer; without one the run stops and the lock is released (then answer No in MO2).
- **Read-only unless `--save`.** In script mode xEdit saves every changed plugin when its window closes, without asking, so a read-only run always ends by *stopping* xEdit, never closing it.
- **Dialogs only from a list.** `mpm/xedit_rules.json` lists the windows it may answer (today: the Module Selection's OK). Any other window is never clicked: it is saved as a picture and a text file (`unknown_*.bmp`, `unknown_*.json`) in the run folder, and the run stops.
- **It refuses** (exit code 2, nothing started) a plugin that isn't ours (`own_plugins`, default `Moth Priest - *`), one of Bethesda's masters, a plugin or master that isn't in the Mod Dev profile, a run while xEdit is already open, and a `--save` run while the game or the Creation Kit is open. It also refuses while MO2 is open but can't be asked to start xEdit, and says what to do: MO2 has another profile open (the kit never switches MO2's profile: do that yourself), the Moth Priest plugin doesn't answer or is set to look-only, or MO2's list of executables has no entry for your xEdit (add it in MO2: the list next to the Run button > `<Edit...>` > `+` > "Add from file..."). Closing MO2 and running again always works. A `--save` run also needs the plugin in one of MO2's mods (not in overwrite or the game folder) that is on in the Mod Dev profile alone, so a save can never change what another profile plays: use the `[WIP]` mod.
- **A light plugin (ESL flag) in a `--save` run:** xEdit's scripts didn't work on our light plugin (Main Quest B2) until its ESL flag was cleared. So the kit clears the flag before xEdit starts and always sets it back afterwards, in what xEdit saved, also when the run fails or is stopped. The plugin as it was is kept in the run folder (`plugin before the run\`). If what's there afterwards isn't a whole plugin (a save cut short), that copy is put back. Read-only runs don't touch the plugin.
- A script error ("Aborted: Applying script" in xEdit's Messages) stops the run at once, and so does a crash xEdit writes to `SSEEditException.log`.
- Your own scripts are templates: `{{TARGET}}` becomes the plugin's name, `{{OUT}}` the run folder, and `--param NAME=value` fills `{{NAME}}`. The script must write `DONE.txt` into `{{OUT}}` when it's finished (see `mpm/xedit_scripts/check_errors.pas`).

Settings in `mpm.local.json`: `"xedit"` (the path to SSEEdit.exe), `"mo2"` (the path to ModOrganizer.exe), and if needed `"mo2_instance"` (default `Skyrim Special Edition`) and `"own_plugins"`.

In script mode SSEEdit 4.1.5f ignores `-autoload` and `-autoexit`, so the Module Selection dialog always shows (the kit answers it), and a missing master makes it wait forever without a dialog (so the kit checks the masters first).

`--timeout` stops a run after that many seconds (default 600). `--out` puts the run folders somewhere else (default: a folder in your temp folder).

## `papyrus-log`

```
py mpm.py papyrus-log on       # the game writes Papyrus.0.log from its next start
py mpm.py papyrus-log off
py mpm.py papyrus-log status   # only shows which it is, and where the log is
py mpm.py papyrus-log show     # only the log's lines about our mods
```

It sets `bEnableLogging`, `bEnableTrace` and `bLoadDebugInformation` in a `[Papyrus]` section of the **Mod Dev** profile's own `skyrimcustom.ini`, which wins over `skyrim.ini`. Only those lines change; nothing else in the file, and `skyrim.ini` is never touched. It refuses while the game is running (the game reads its inis only when it starts), and when the profile has no inis of its own (then they'd be every profile's). The log is in `Documents\My Games\Skyrim Special Edition\Logs\Script\`.

`show` reads `Papyrus.0.log` and changes nothing. The log is mostly other mods' lines, so it prints only the entries about ours: an entry (a time-stamped line plus an error's `stack:` lines under it) that names one of our scripts or one of our plugins (`own_plugins`, default `Moth Priest - *`). Our script names are the `.psc` files in a clone of moth-priest-mods: give it with `--mods <folder>`, `MPM_MODS_REPO` or `"mods_repo"` in `mpm.local.json`. Without one it matches plugin names only, and says so. It ends with a count of our errors and warnings. Exit code 1 when one of our entries is an error, 2 when there's no log yet.

# Testing and releasing

## `ck`

`py mpm.py ck` drives the open Creation Kit with a short Python script. It is still the CK that does the work: the script opens its windows, types in its boxes and presses its buttons. What is gone is finding each button on a picture of the screen.

```
py mpm.py ck --start "Moth Priest - The Last Dusk.esp" --owner "G1 song"
py mpm.py ck - <<'END'
quest("MPM_MQ_Mora"); tab("Player Dialogue"); branch("MPM_MQ_MoraBranch")
info("MPM_MQ_MoraTopicWhy", ["Bring it to me."], [("GetIsID", "MPM_MQ_MoraVoice")], links=["MPM_MQ_MoraTopicGet"])
ok(); save()
END
py mpm.py ck --stop --owner "G1 song"
```

- `--start` opens it through the open MO2 on Mod Dev, takes the lock, and loads one of our plugins as the active file (about two minutes). `--stop` closes it and releases the lock. While work isn't saved it refuses; `--discard` throws that work away.
- The CK opens the plugin **in MO2**. `--start` refuses when the repo's is newer (it says how to deploy it first), when both changed, or when nobody can say which is newer; `--as-is` opens MO2's all the same. It compares with the repo in `"mods_repo"`, or with the worktree you run it in: **run it from the worktree you work in**, or it compares with the main clone. When two MO2 mods have the plugin, say which one is this mod's with `"mo2_mods"` in `mpm.local.json`. When MO2's is the newest (CK work that `ck-done` hasn't brought in yet) it opens, with a note.
- `--words` lists what a script can use: stages, aliases, branches, topics, answers with conditions, links and end scripts; cells, references, trigger boxes, scripts on references; `save()`, and `controls("window title")` for a window there's no word for yet.
- `info()` and `stage()` read back what the CK holds after typing it, so a wrong or lost text is noticed at once.
- **Before every click it looks what lies there.** When another window covers the place it brings the right one forward, and else stops without clicking.
- `--stop`: give the `--owner` you gave `--start`. Without it, a session's own CK is still recognised when Windows can tell which session took the lock; else the refusal names the owner, and so the exact command. It never touches a lock that is for the game or xEdit, and it closes a crashed CK (one with its *Crash Report* open) without asking about unsaved work: that is lost already.
- `save()` saves our plugins only, and waits until the file is written. When the CK shows a message box instead ("You must close all open Dialog Boxes before saving."), it stops at once, quotes it and closes it. A question is quoted and left open.
- `place()`, `move()`, `copy()` `info()` and `ok()` fail when their window is still open after OK, or when a message box comes up ("Form Editor ID Error"), and quote the box. `boxes()` lists the open message boxes; `answer("Form Editor ID Error")` presses OK, and `answer("Reference", "Cancel")` another button.
- `cancel()` closes the open quest with its X, and **the CK keeps what was changed in it**. To drop changes: `ck --stop --discard`.
- `compact()` does *File > Compact Active File Form IDs*, closes its Done box (the CK writes the file itself; it saves only when that didn't happen), and looks in the file that every new record is inside the light range. Make it the last thing before `ck-done`, and do it before exporting FaceGen. It refuses while work isn't saved or a window is open, and answers No to any other question. **Not tried in the real CK yet:** it is written from what the CK's boxes said when sessions did these steps by hand.
- When a word fails, the script stops, names the line, the open windows and what the message boxes say, and leaves a picture in `<builds>/ck/<time>/`. When the CK is gone, or its *Crash Report* is open, it says so: the work since the last `save()` is lost.
- **A script that hangs is ended**: after an hour (`--timeout SECONDS`; `0` is never), or when one word takes longer than 15 minutes (`--word-timeout SECONDS`: give it for the navmesh of a large cell, or for a script with a long loop of its own that uses no words). It says the line, the last word and the open windows, and exits with code 1. The CK stays open and the lock stays yours. So give a script that does many things a longer `--timeout`, or split it.

It moves the real mouse, so nobody should use the PC meanwhile. After the last `save()`: the usual steps that bring the work back into the repo.

It needs [AgentCreationKit](https://github.com/IronAdamant/AgentCreationKit) (MIT), cloned on the PC, with `"agent_creation_kit"` in `mpm.local.json` naming its folder.

## `game`

```
py mpm.py game start                      # take the lock, have MO2 start the game, wait for the main menu
py mpm.py game status                     # is it running, at the main menu or in a save, who has the lock
py mpm.py game stop                       # quit the game (nothing is saved), release the lock
py mpm.py game start --owner "dusk-wing session"     # with your session's own name for the lock
py mpm.py game stop --owner "dusk-wing session"
py mpm.py game stop --kill                # if the game can't be asked to quit, or doesn't go
```

Starts the game for a test session and quits it again, so that a session needn't remember each step (take the lock, check the profile, start SKSE, wait, ..., quit, wait, release). MO2 must be open, with its Moth Priest plugin, on the **Mod Dev** profile. [`test --start-game`](#test) does start, the tests and stop in one go.

- **start** first checks, and refuses (exit code 2, nothing started) unless all of this holds: MO2 runs with its Moth Priest plugin, it has the Mod Dev profile open (the kit never switches MO2's profile: do that yourself), the plugin isn't set to look-only, and no game, Creation Kit or xEdit is running. Then it takes the [lock](#lock) for the game, asks MO2 to run the game's entry in its list of executables, and waits until [DevBench](https://www.nexusmods.com/skyrimspecialedition/mods/181326) answers in the game, the main menu shows and the game has loaded its data (the menu opens early, behind the logo): about 40 seconds on the PC, 3 minutes at most. It loads no save and changes no file.
- **Which entry:** the one titled `SKSE` in MO2's list of executables. If yours has another title, set `"game_executable"` in `mpm.local.json` to it. A title that isn't in MO2's list is refused, and so is an entry that doesn't run the game (`skse64_loader.exe` or `SkyrimSE.exe`).
- **If the start goes wrong** after the lock was taken (MO2 says no or doesn't answer, no game shows up, the game closes again), the lock is released again, unless you held it before. If a game is running but never reached the main menu, the lock stays yours and the message says so: `game stop` quits it.
- **stop** sends the console's `qqq` through DevBench: the game ends within a few seconds and never saves. It waits until the game's process has gone, then releases the lock if it's yours. If DevBench doesn't answer, or the game is still there after a minute, it says so and leaves the lock held (exit code 1). It stops a process only with `--kill`, and then only the game's own, `SkyrimSE.exe`. A stopped game saves nothing either. A game that another session holds the lock for isn't quit (exit code 2). When no game is running, `stop` only releases your lock. A lock you hold for the Creation Kit or xEdit is left as it is.
- **status** only reads: "The game is running, at the main menu (no save is loaded)." and "Lock: free." or who has it.
- **The owner name** is your session's own name for the lock: `--owner`, else the `MPM_LOCK_OWNER` environment variable, else "mpm game (session N)", N being the process id of your session's own program (the one the lock follows: see [lock](#lock)). That last one is the same for every command of one session, so `stop` finds the lock `start` took. From another window, give the same `--owner`.

Exit codes: 0 done, 1 it went wrong after the game was asked to start or to quit, 2 refused. See `mpm/game.py`.

## `test-save`

```
py mpm.py test-save main-quest --list                     # the mod's test saves, and whether each is made
py mpm.py test-save main-quest MPM_C-Glade                # show what it would do
py mpm.py test-save main-quest MPM_C-Glade --apply        # make it: load, run the steps, save
```

Makes the test saves a mod's mod.json lists, so its tests can start near their place instead of walking there from one save (plan t44, C1). It is the only time the kit saves the game, and only like this:

```json
{"test_saves": {
   "MPM_C-Glade": {"from": "Save9_...", "note": "stage 39 done, by the Ancestor Glade, noon",
                   "steps": [{"tool": "console", "args": {"command": "setstage MPM_MQ_Quest 39", "capture": true}},
                             {"tool": "console", "args": {"command": "player.moveto MPM_MQ_GladeMarker", "capture": true}}]}}}
```

- Only the saves the mod lists. Their names start with `MPM_` (then letters, digits, `-` and `_`), so they can never be the game's own Save, Quicksave or Autosave slots.
- Only in a new slot: a name that is a save already is refused, before the game is asked anything. An old save is never written over; to make one again, delete it yourself in the game first.
- Only with MO2 on Mod Dev, and only with `--apply`.
- It loads `"from"` (default: the mod's `"test_save"`), runs the steps (the same steps as a test's; like a test's, they can't save), and saves only when every step passed. Then it waits for the file to appear in Mod Dev's saves folder.
- When another session holds the [lock](#lock), it is refused, as for [`test`](#test) (`--owner NAME`: your own name for it).
- `ready` warns about a listed save that isn't made yet, with the command that makes it.
- The mod's `"test_files"` (see [`test`](#test)) are backed up first and put back afterwards, as after its tests.

## `test`

```
py mpm.py test duskwing-moth --list                     # the mod's tests (the game needn't run)
py mpm.py test duskwing-moth                            # runs them all in the game
py mpm.py test duskwing-moth --test "moths at night"    # only that one
py mpm.py test main-quest --match "(H4)"                # the tests with this in their name (any case)
py mpm.py test main-quest --changed --list              # the tests that have to do with what changed since origin/main, and why
py mpm.py test main-quest --changed --few               # as few of them as it takes to have each changed thing in one test
py mpm.py test main-quest --start-game                  # start the game first if it isn't running, quit it afterwards
py mpm.py test --restore                                # put back the test files of a run that couldn't
py mpm.py test --restore --force                        # also a stopped run's file that has changed since (a copy is kept)
```

Runs a mod's tests in the game while you have it open: start the game from MO2 (Mod Dev profile) and load a save first. With `--start-game` the kit does that part itself: when the game isn't running, it starts it as [`game start`](#game) does (MO2 open on Mod Dev, the lock taken), runs the tests, and quits it when the run ends, also when a test fails or the run is refused or busy (a game that is frozen by then is stopped, as `game stop --kill` does: it is always the one this run started); the exit code stays the run's own. The game starts at its main menu and no save is loaded for you, so each test must load a save of its own (`"save"` on the test, or the mod's `"test_save"`); otherwise it refuses before starting anything. When the game is running already, the tests run in it as without the flag, and it is left running. Right after the main menu shows, the game may not have drawn a frame yet, and DevBench answers the kit's first look with 504 (16 Dec): the kit asks again every 2 s for up to a minute, and only then stops and says so. `--owner` names the lock's owner, as for `game start`. Without `--start-game`, `test` never starts anything.

**Only what a change touches:** `--changed` looks at what changed in the repo since `origin/main` (committed or not; `--changed COMMIT` for another start), down to the piece: this line of dialogue, stage 58 of this quest, this chair, this script. It picks the tests that name that piece, and says why for each. A name that more than a quarter of the tests have (the main quest itself) picks none, and is listed. So is each changed thing that **no test names**: there you may want a test, or a look in the game. `--few` keeps as few tests as it takes to have each changed thing in one of them. It can only know what a test names: a change with an effect somewhere else (a faction, a door two cells away) needs your own `--match` with it. They go together: `--changed --few --match "(E4)"`. `text-done` ends with the command.

**Which tests:** `--test NAME` is one test by its whole name, `--match TEXT` every test with that text in its name. Both can be given more than once and together. It says how many it picked (`2 of the mod's 41 tests picked.`), and refuses a text that no test has. With `--list` it only shows them.

**When the game crashes or freezes in the middle** of a run with `--start-game`, the test it happened in has failed, the kit starts the game again (keeping the lock) and goes on with the next test: `The game crashed or froze: starting it again (1 of at most 2 times in a run).` A game you started yourself is never stopped or started again, also when you opened it after the run's own crashed. Tests that weren't run are counted at the end, with the command that runs just those (two commands when some of them have no save of their own: those need the game open with a save loaded).

**A fresh game in a long run:** the game keeps some memory at every save it loads, and more in every test it plays (measured on 24 Dec 2026: 0.14 GB for a load alone, about 0.4 GB for a whole test). After some 150 tests in one game Windows had no memory left, and the game crashed. So a run with `--start-game` quits the game after every 30 tests and starts a new one, which takes about a minute: `30 tests in this game: a fresh one for the next (the game keeps memory at every loaded save).` This isn't one of the two restarts after a crash. If a new game can't be started just then (the Creation Kit is open, say, or MO2 was closed), the kit says so and the tests go on in the old one. If the old game has quit and the new one doesn't come, the kit tries again as after a crash, and that does count as one of the two.

A game you started yourself is never closed for this. For a run of more than about 100 tests, close the game first and use `--start-game`.

**Another session's game** is left alone: `test`, `test-save` and [`live`](#live) refuse (exit code 2) while another session that still runs holds the [lock](#lock). When nobody holds it they go on, and take nothing. When it is yours they mark it as still in use. A run settles its name and the process it follows once, at its start. A name the kit made up itself (`mpm ck`, `mpm game (session N)`) counts as yours when it follows your session's program, or one that has gone. Refused by your own lock? Give its name: `--owner "<name>"`.
 
The kit talks to [DevBench](https://www.nexusmods.com/skyrimspecialedition/mods/181326), an SKSE plugin that is on in Mod Dev and answers on `http://127.0.0.1:8920` (only this PC can reach it) while the game runs. The tests are in the mod's `mod.json`, next to its build steps:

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
- A form can also be whoever fills a quest alias right now, for someone who is only made while the game runs: `"sword": {"alias": "HiredSword1", "quest": "MPM_MQ_Quest"}`. See **Someone made while the game runs**, below.
- A step runs one of DevBench's tools (`console`, `inspect`, `papyrus`, `menu`, `wait`, `capture`...) with its options in `"args"`. `"expect"` checks the answer: a path in it (`count`, `refs.0.base.name`) and what it must be: a value, or `>=1`, `<3`, `==2`, `!=0`.
- `{"screenshot": "name"}` takes a screenshot and keeps it with the results, in `builds\<mod>\tests\`.
- **A test that fails gets a picture by itself**: `as it failed.png`, what the player saw a few seconds later (the quest doctor looks first), next to the test's other pictures (the studio shows it too). When the game gives no picture within about 10 seconds the run goes on without one. There is none when the game crashed or froze, when the player died or an older save was loaded, and for a test that was not run. A failed `where` step also says where the person stands, in the game's units: `not asleep (wanted asleep); at 1107, 815, 168`.
- A failed step ends its test; the next test still runs.
- When a test ends, passed or failed, the kit closes the menus it left open (a book, a container, a shop, a conversation: the ones DevBench lists as blocking), asking each up to three times, and says so: `closed the Book Menu, left open when the test ended`, or `couldn't close ...`. So the next test doesn't start behind a menu. It never closes the main menu or a loading screen. While a message box is open it closes nothing: that is one of the game's questions, and the kit only answers the ones it knows, when a test save loads (see `"test_save"` below). Seen in the game on 14 Dec 2026: `closed the Book Menu, left open when the test ended`, and the next test ran.
- **A step may load another save** in the middle of a test: `{"tool": "game", "args": {"action": "load", "name": "MPM_H-Casing"}}`. The kit loads it as it loads a test's own save (see `"test_save"` below): it says Yes to the achievements question and waits until the player stands in the world. The step's answer is `{"loaded": "<the save's name>"}`.
- **The Papyrus log** is read at the end of a run: errors from our scripts during the tests are printed under `Papyrus log:`. No single test is marked as failed for them, but the run ends with exit code 1. When logging is off in Mod Dev, or the kit can't tell whether it is on, it says that instead of "no errors", since nobody can know then whether there were any (on: `py mpm.py papyrus-log on`, then restart the game).
- If the game stops answering during the tests (a crash, or frozen), that test fails with `the game stopped answering: it may have crashed (...)`, the tests after it are marked `FAILED: not run` without being tried (unless the kit may start the game again: see above), and the run still ends with the Papyrus log check, its summary and exit code 1. The words in brackets tell a game that has closed (`nothing answers at ... any more`) from one that is there but stuck (`no answer ... within 120 s`). One call that gets no answer while DevBench itself still answers only fails its step. DevBench can also answer while the game is stuck: when its frame counter stands still for 20 s, that counts as frozen too. The kit looks at that after every failed step, and before a test that listened passes (nothing is heard in a frozen game either). A 504 ("the game's main thread didn't take the task") on a call that only reads isn't a failure at once: it is asked again for up to 15 s (not a `wait` step, which has its own time limit, nor a screenshot). Seen in the game on 14 Dec 2026, with the game quit in the middle of a test (console `qqq`): `FAILED: the game stopped answering: it may have crashed (nothing answers at http://127.0.0.1:8920 any more)`, the next test `FAILED: not run: the game stopped answering in an earlier test`, then the Papyrus log's line, `0 passed, 2 failed.` and exit code 1, 22 s in all. A frozen game (the time-out) is not tried in the game yet.
- **Moving the player far with Papyrus `MoveTo`** opens a loading screen. DevBench gives up on the call after 5 seconds, also when the player does arrive. So when that happens the kit waits for the loading screen to end (up to 60 s) and asks how far the player stands from the target. Within 500 units of the distance the step asked for, the test goes on and says so: `a slow loading screen: the player has arrived (2700 units from the target)`. The kit also asks for that distance before the move. A player who stood somewhere else before and is there now has arrived, whether or not the kit saw a loading screen (a short one can slip past). Otherwise the test fails with DevBench's own words. The move is never sent twice, and only a move of the player (`"self": {"form": "0x14"}`) is treated like this.
- **A wait in milliseconds may be as long as you like:** `{"tool": "wait", "args": {"ms": 60000}}` waits a minute. DevBench takes 25 seconds at most in one call, so the kit asks for a longer wait in pieces.
- While the tests run (and while `test-save` makes a save), the game keeps running when its window is in the background, so you can work in another window: without it Skyrim pauses, and lines and waits stall. DevBench sets the game's `bAlwaysActive` live (`Skyrim.ini` isn't changed), and the kit puts it back when the run ends, even after a failed test. An older DevBench without it still runs the tests; then keep the game's window in front.
- `"test_save": "<a save's name>"` next to `"tests"` makes each test load that save first (from the Mod Dev profile's saves), then turn the controls on (`epc`). So every test finds the quest as the save has it: in a new game made with `coc` (8 Dec), our Run Once quest didn't start again after a test's `resetquest`, and every test after the first failed. The save is never changed. DevBench only passes a load on to the game, so the kit makes sure it happened: the game's own "loaded" in DevBench's list of events (`/api/events`), or its health, or a loading screen that came and went. A game that hasn't begun loading after 60 s fails the test, instead of the test going on in the old game. After each load the game's own autosaves are off until the game is started again (two `setini` lines, `bDisableAutoSave` and `bAllowScriptedAutosave`; no ini file is changed), so that a death can't bring back an older autosave. Whether that also stops the autosave of the Wait menu (`time` steps) hasn't been checked in the game. A save that needs a plugin that is off now stops at the game's "missing content" question: the kit answers No (never Yes, which opens the game's mod shop) and the test fails and says so. Afterwards it counts the errors from our mods that the Papyrus log gained during the tests (with Papyrus logging on: `py mpm.py papyrus-log on`).
- `"save": "<a save's name>"` on one test makes that test start from its own save instead (a test at the Ancestor Glade needn't walk there from Morthal first).
- Right before each load of a test save (here and in `test-save`), the kit looks at the open menus. **An open conversation is closed first.** On 9 Dec a test ended with someone's conversation open, the next test loaded its save on top of the open Dialogue Menu, and from then on every force-greet in that game session was broken (they walked up to about 300 units and never spoke) until the game was restarted. Someone with a force-greet package talks again a second or two after a goodbye, so the kit closes the Dialogue Menu and sends the load as soon as a look finds it gone; if it is still or again open after 2 s it closes it again, 5 times in all. Open even then, the test fails with `a conversation keeps opening ... Restart the game before testing on` and **no load is sent**. An open Tutorial Menu popup (it pauses the game) is closed the same way; if that one stays open, the test fails and says to close it in the game. No other menu is touched (the main menu, the pause menu, a message box), so a load from the main menu works as before. When it closed something, the load's line says so: `loaded the test save ... (closed first: Dialogue Menu)`. None of this waits at the safety gate (below): looking at the menus only reads, and closing a menu is on the gate's list. Not tried in the game yet: when the Main Quest's 21 tests ran on 14 Dec 2026, `closed first: Dialogue Menu` never showed, because the kit now closes a conversation when the test before ends (the three force-greet tests passed one after another).
- `"test_files"` next to `"tests"` lists the files outside the repo the tests may change (an INI setting, a file in the Mod Dev profile, a mod's settings file the game writes). Each starts with a place on this PC: `{profile}` (Mod Dev's profile folder), `{game}`, `{data}` (the game's Data folder) or `{overwrite}` (MO2's overwrite), so no personal paths go in the mods repo:

  ```json
  {"test_files": ["{profile}/Skyrim.ini", "{data}/SKSE/Plugins/MothPriest.ini"], "tests": [...]}
  ```

  They are backed up when the run starts (in `builds\test-files\`; the run prints each path) and put back when it ends, even after a failed test or Ctrl+C; `test-save` does the same. A file that can't be read at the start is refused, and no test runs. A save is never a test file (`.ess`, `.skse`, or anything in a Saves folder): putting one back would undo a save, so it is refused. Without `"test_files"` nothing is backed up.

  **`{data}` with MO2.** The game doesn't read the real Data folder: MO2 puts Data together from its overwrite folder, the profile's mods and the real folder. So a `{data}` file is guarded where it really is: the copy that wins (overwrite, then the mods that are on from the highest priority down, then the real Data folder), and also its place in the overwrite folder, because a file the game makes anew lands there. A file that is nowhere yet is guarded in overwrite alone. `{game}/Data/...` means the same; the rest of `{game}` is the real game folder, which MO2 leaves alone.

  **How a file is put back.** A file that is the same at the end as at the start is left alone, and the run says so. A file that changed is put back *whole*, as it was when the run started. The kit can't tell who changed it: the game for the test, or another session meanwhile. So an edit another session made to that file *during the run* is undone with it. It is not lost: what the file held just before it was put back is kept as a copy (`builds\test-files\<run>\0.replaced`), the run prints where, and the folder stays until you delete it.

  The finer way, undoing only the test's own lines and keeping another session's lines in the same file (a three-way merge, as git does; when both changed the same lines the file is left as it is and the run says which lines), needs the step that wrote the file to tell the guard right after it wrote (`Guard.wrote`). No step does today: the game writes these files, not the kit. It is there for a kit step that comes to write a file itself.

  **When putting back didn't happen.** A file that can't be put back (in use, say) is reported with a WARNING, the exit code is 1 (also when the run was refused or the game was busy), and `py mpm.py test --restore` tries again. A run that was killed leaves its backup too, and the next run with the same files is refused until `--restore`. That may be days later and the file may hold edits made since, so for such a file `--restore` first changes nothing: it shows the lines it would replace, and `--restore --force` does it (again keeping a copy of what it replaces). To keep the file as it is now instead, delete that run's folder in `builds\test-files\`. A file that is still as the run found it needs no `--force`. A run still going is left alone; it is known by its process number and when that process started. See `mpm/testfiles.py`.
- Each run keeps a `results.json` next to its screenshots (`builds\<mod>\tests\<when>\`), written again after every step: each test, its steps, why one failed, its screenshots. `studio` and `corner` read it, so they show a run while it's going. See `mpm/testrun.py`.

**Dialogue.** Five more kinds of step talk to people, the way the player does:

```json
{"talk": "{jonna}"}                                            stand beside her and open the dialogue
{"topic": "Have you seen any moths tonight?", "offered": true}  the topic is in the list (false: it isn't)
{"pick": "Have you seen any moths tonight?"}                    choose it, and wait for her line to end
{"bye": true}                                                   close the dialogue
{"greet": "{solvig}", "says": "You came."}                      talk to her: she must say that
```

The kit reads the dialogue menu's list through SKSE (`UI.GetString`), finds a topic by its text (the order changes from one conversation to the next), moves the selection to it with the arrow keys and presses E only when the selected entry is that text, so it never picks another topic by mistake (that could rent a room or open a shop). A line's `then:` stage is set when the line ends; check stages after `bye`. `topic` and `pick` first wait until the line being said has ended and the list is there. They need an open dialogue: with none, nothing is offered. When somebody walks up and greets the player, put a `heard` step with their first line before them.

A mod with dialogue written as text (see [dialogue.md](dialogue.md)) gets **a test per line, made from the text**, once `mod.json` says where each speaker stands in the game:

```json
{"dialogue": {"speakers": {"Jonna": "01AA62:Skyrim.esm"}}}
```

(a placed reference: a form key from a master, or the editor ID of one of ours). Each test resets and starts the quest at a stage where the line's conditions are false and checks that the topic isn't offered; then at a stage (and globals) where they are true, it checks that it is offered, picks it, says goodbye and checks the line's `then:` stage. A greeting's line is tested the same way with `greet`: not said at the first stage, said (its first response) at the second. The stages tried are the ones the text uses, and 0. A line that needs "stage done", and a line after a `once` line, get no test (resetting the quest makes a `once` line sayable again, so it would always come first): write those tests by hand. Nor does a whisper or dream; `--list` says which lines got none and why.

**Where the player stands:** `talk` and `greet` bring the player to the person by themselves, so you write no step for it. They look for a place an arm's length away, on the same floor, from where the player sees the person, and turn the player to them. Why: the console command they first use, `player.moveto`, puts the player *inside* the person, where no real player can stand. From there, 9 of 54 tries ended with a greeting and no dialogue (24 Dec 2026); from beside them, all 63 tries opened it. When there is no such place, the player stays inside the person and the test's output says so: `(the player stands inside ...)`. If that test then fails with `no dialogue opened`, look at the place in the game first. An `activate` step doesn't do this: it is also for doors and other things, and still puts the player at the reference itself.

`greet` goes to the person, talks to them as the player does and reads the subtitle (the game's subtitles must be on). Seen in the game (7 Dec):
- Someone with no topics of their own opens no dialogue: they only say their greeting.
- A line without a voice file shows for only half a second. Give it a voice, as a finished mod has: a stand-in (`dialogue stand-in`) will do.
- Not every "talk" is answered, so `greet` asks again every 4 seconds, for up to 15. Those 15 seconds (and `talk`'s 15) start once the first "talk" has gone to the game: a wait at the safety gate before it (a long load after going to them) doesn't use them up.
- Where the line's conditions are false, people say the game's own greetings ("Yes?", "Need something?").

What the game does, for tests you write by hand:
- A `once` line is said once; picking the topic again gives the next line. A `goodbye` line closes the dialogue by itself.
- The topic list shows while a greeting is still being said, so a test of a greeting with a `then:` stage waits a few seconds (`{"tool": "wait", "args": {"ms": 6000}}`) before `bye`: a goodbye cuts the greeting short, and its `then:` stage is never set. The tests made from the text do this.
- Someone with nothing to say opens no dialogue at all (an NPC of our own with no vanilla topics, before the stage of their first line). So when a `talk` is followed by a check that a topic is *not* offered, no dialogue counts as "not offered". Any other step after it still fails with "no dialogue opened".
- A long line must end before the goodbye, or its `then:` stage is set too late, in the next test. A `pick` waits up to 60 s for its line to end (a short line returns as soon as it ends).

**Time and place.** Two kinds of step check someone's day, as their packages say it:

```json
{"time": "19:00"}                                            wait until the clock reads 19
{"where": "{luna}", "cell": "MorthalExterior05", "near": "{logs}", "within": 200, "sitting": true, "wait": 90}
```

- `time` waits with the game's own Wait menu, as a player does, until the clock reads that hour: whole hours, 12 or less at a time. It presses the keys: T opens the menu at 1 hour, Right adds an hour, Enter waits. At 18:37, `"19:00"` waits one hour, to 19:37; at 20:00 it waits till tomorrow's. Time never goes back, and only whole hours can be given (`"19:30"` is refused). Where the game won't open the Wait menu (enemies near, trespassing), the test fails and says so. (It used DevBench's own `wait hours` until 15 Dec: that froze the game while one of the mod's scripts was waiting for a game-time update, and the menu never did.) Some saves load with the player's keys dead: in the Main Quest's `MPM_C-Glade` and its first test save (16 Dec) T, W, Tab, J and E did nothing, Escape still worked, and the game's `Is...ControlsEnabled` all said true. Talking to anyone wakes them. So when T opens nothing, the step opens the Dialogue Menu, closes it again, and presses T once more; the step's line then says so. Where the game itself says no (enemies near), it still fails.
- **God mode:** the console's `tgm` is a switch, and the game keeps god mode through a load (16 Dec). So a test that failed before its own closing `tgm` left god mode on, and the next test's `tgm` switched it *off*: in the Main Quest the player could die in C7's fight, and Ulpius never yielded. A test whose own steps send `tgm` now starts with god mode off. The game can't read god mode without switching it, so the kit sends `tgm` once, reads its answer (`God Mode enabled.` means it was off, and a second `tgm` puts it back), and says so when it found god mode on. A test that never sends `tgm` leaves god mode as it is. For a fight a test must survive, `player.setav health 100000` is simpler still: a load undoes it.
- **The other switches** are treated the same way: `tcl` (collision), `tcai` (combat AI) and `tdetect` (AI detection). A load doesn't put them back either. After a test that failed between its two `tcl`, the player walked through walls, and no trigger box noticed them in the tests that followed (23 Dec). So a test starts with every switch it uses as in normal play, and with those the test before it sent and then failed. After the last test the kit looks once more. `tgm` is treated the same way.
- **What a test switches off in the world** (`X.disable` in the console, or Papyrus's `Disable`) is switched on again before the next test (before it loads its save), and after the last test. The game keeps it off through a load: a test switched Jodanya off so that she wouldn't interfere, and in the next two tests she never came to her door, though each of them passed in a game of its own (1 Jan 2027). What was off as the test started stays off, and what the test switches on again itself is left alone. The two-command form (`prid X`, then `disable`) isn't noticed, and neither is a recipe of `test-save`: start the game anew after that one if it switches something off.
- Someone near the player changes package at once, then walks to the new place in real time. Someone in a cell that isn't loaded can keep their old package: Solvig stayed in bed in her house past 9:00 until the player came in, and then got up within 10 seconds. So go near the person before passing time.
- `where` checks someone (a form ID, an alias from `"forms"`, or a reference's editor ID): `"cell"` their cell's editor ID, `"near"` a reference with `"within"` the most game units from it, `"sitting"` and `"asleep"` true or false. Give at least one. It looks again every second for `"wait"` seconds (default 30), because they may still be on the way; when it fails, it says where they were and which package they ran. Someone in another cell is "not in the same space" as the reference (the game gives no distance then).
- Sitting and sleeping can only be seen in someone loaded, so go near them first, where a player could stand (`{"tool": "console", "args": {"command": "player.moveto MPM_MQ_MillLogPileRef", "capture": true}}`). Being in someone's house at night is trespassing, in the game too (seen in Solvig's house at 19:47 and at midnight): they attack, the hold puts a bounty on you, and the Wait refuses. If a test fails for that, it's about the quest (should the player be welcome there?), not something for the test to get around.

Luna at the mill in the evening, and in bed after midnight:

```json
{"name": "Luna's evening",
 "steps": [
   {"tool": "console", "args": {"command": "player.moveto MPM_MQ_MillLogPileRef", "capture": true}},
   {"time": "12:00"},
   {"time": "19:00"},
   {"where": "MPM_MQ_LunaRef", "near": "MPM_MQ_MillLogPileRef", "within": 150, "sitting": true, "wait": 120},
   {"tool": "console", "args": {"command": "player.moveto MPM_MQ_LunaHouseMarker", "capture": true}},
   {"time": "1:00"},
   {"where": "MPM_MQ_LunaRef", "cell": "MPM_MQ_LunaHouse", "asleep": true, "wait": 120}
 ]}
```

(The editor IDs of the log pile and Luna's house are made up here: use the ones the Creation Kit has.)

**Waiting for the game.** The game moves on by itself: a line ends, a scene goes to its next action, a fragment sets a stage. A fixed pause is either too short or wastes time, so these steps wait only as long as needed:

```json
{"stage": "MPM_MQ_Quest", "done": 35, "wait": 120}                       wait until stage 35 is done
{"stage": "MPM_MQ_Quest", "done": 38, "is": false}                       stage 38 isn't done
{"scene": "MPM_MQ_DuskScene", "plays": false, "actions": [1, 2, 3], "wait": 300}   the scene has played to its end
{"listen": true}                                                          write down what is said from now on
{"heard": "Mother wrote down", "wait": 30}                                that was said since "listen"
{"activate": "MPM_MQ_LunaRef"}                                            go to Luna and activate her once
```

- `stage` takes a quest (its editor ID, a form ID or an alias from `"forms"`) and waits up to `"wait"` seconds (default 30). When it fails it says which stage the quest is at and what was said meanwhile. `"is": false` checks the stage stays not done for all of `"wait"` (default: one look).
- `scene` waits until the scene is (`"plays": true`) or isn't (`false`) playing and the `"actions"` (their numbers in the CK) are done; give either or both. To check a scene played through: `"plays": true`, then `"plays": false` with its actions. When it fails it says which actions are done, which aren't, and what was said: that is how B5's stall was found (8 Dec: Velenne spoke, Luna, sitting, never did).
- `listen` writes down every subtitle shown from then to the end of the test (a second `listen` starts anew: `heard` then only knows what came after it), also while other steps run, in a second connection to DevBench. Someone may say their line while the player walks up to them (Luna and Solvig in B6, 8 Dec), before a `greet` starts listening. The lines are kept with the test's results as `heard.txt`.
- `heard` passes once those words were said since `listen` (case and spaces don't count), waiting up to `"wait"` seconds (default 15). `"said": false`: they mustn't be said. A `heard` without a `listen` before it is refused.
- `activate` goes to someone and activates them once as the player, with Papyrus `Activate` (DevBench's E key only opens a conversation when the player looks at the person); `"go": false` activates from where the player stands. It doesn't wait for anything: follow it with `heard`, `stage` or `scene`.

Supper at Solvig's, with these steps:

```json
{"name": "Supper",
 "steps": [
   {"tool": "console", "args": {"command": "setstage MPM_MQ_Quest 35", "capture": true}},
   {"listen": true},
   {"activate": "MPM_MQ_SolvigRef"},
   {"heard": "Eat. Whatever she told you", "wait": 30},
   {"stage": "MPM_MQ_Quest", "done": 39, "wait": 60}
 ]}
```

**Someone made while the game runs.** Most forms have a fixed ID. Some people don't: the Main Quest's hired swords are created into quest aliases when their stage comes, so their form IDs (`FF...`) differ on every run, and a test couldn't go to them, talk to them or check them. The game knows who fills an alias, so a form can ask it:

```json
{"name": "the hired sword talks",
 "forms": {"sword": {"alias": "HiredSword1", "quest": "MPM_MQ_Quest"}},
 "steps": [
   {"tool": "console", "args": {"command": "setstage MPM_MQ_Quest 60", "capture": true}},
   {"talk": "{sword}"}
 ]}
```

(The alias's name and the stage are made up here: use the ones the Creation Kit has.)

- `"alias"` is the alias's name in the quest. `"quest"` is the quest's editor ID, its form ID, or another form of the test in braces (`"quest": "{quest}"`, a form given as `[plugin, object ID]`).
- **Checked when the tests load** (also with `--list`; the game needn't run): the form's shape, and, when the mod's Spriggit text (`<mod>/source/spriggit/`, from `mpm spriggit save`) has that quest, that the quest has an alias of that name. A near miss is refused with `did you mean "HiredSword1"?` and the quest's aliases. A quest the text doesn't have (a vanilla quest, or one given by its form ID) is accepted unchecked. If the alias is new in the plugin, run `py mpm.py spriggit save <mod>` first, or the check reads the old text.
- **Looked up right before each step that uses the name**, not when the test starts: the alias may only fill in the middle of the test (here, after the `setstage`). It is looked up again before each later step that uses it, because the alias may be filled again with someone else. The kit asks the console `sqv <quest>` through DevBench and reads the answer with `mpm/sqv.py`, the same reader as the snapshots' and `quest-doctor`'s (Papyrus through DevBench can't do it: an alias isn't a form). `sqv` only prints, so it doesn't wait at the safety gate; two names of one step that ask the same quest ask it once. The lookup is one look, it doesn't wait: if the alias fills a moment after a stage is set, put a step that waits before the one that uses the name (a `stage` step with `"wait"`, or `{"tool": "wait", "args": {"ms": 2000}}`).
- It works wherever a name from `"forms"` works: `talk`, `greet`, `activate`, `where` (also as `"near"`), `stage` and `scene`, a `tool` step's `"args"`, and a `snapshot` step.
- **How the ID is written** (for every name from `"forms"`): `0xFF000123` where it goes to DevBench or Papyrus (`"self": {"form": "{sword}"}`, `"formId": "{sword}"`), and `FF000123`, without `0x`, where it goes to the console: when `talk`, `greet` and `activate` go to someone, and in a `console` step's `"command"` (`player.moveto {sword}`). In a snapshot's `"changes"`, a name like `{sword}` is also written `FF000123`, the way `sqv` writes it in the snapshot's alias lines, so `"{sword}"` finds a change that names that person.
- The output says who it is, in a line above the step that uses the name: `sword = 0xFF000123 'Hired Sword' (fills alias HiredSword1 of MPM_MQ_Quest now)` (the name only when `sqv` wrote one). In `results.json` that line is a step of its own, so the studio shows it too. What the console answered is kept with the test's results each time, as `step 2 sqv MPM_MQ_Quest.txt`.
- **When nobody can be found, the step fails** (a failed test like any other; the next test still runs): the alias is empty, `sqv`'s answer has no line for it, or the kit can't tell who fills it. The message names the alias, the quest, what `sqv` wrote for it and where the whole answer is: `{sword} is whoever fills alias HiredSword1 of MPM_MQ_Quest, and that alias is empty now (sqv MPM_MQ_Quest wrote for it: NONE). The console's whole answer is in ...\step 2 sqv MPM_MQ_Quest.txt`. It never guesses: going to the wrong person would test nothing.
- There is no way to say "this step passes when the alias is empty": no kind of step checks that someone *isn't* there. To check that an alias is empty, filled or cleared, use a `snapshot` step (`"changes": ["alias HiredSword1 cleared"]`).
- `test-save` recipes have no `"forms"` (of either kind), so this is for tests only.
- **Not tried in a test in the game yet.** The reader it rests on was: on 14 Dec 2026 `mpm quest-doctor` read the real `sqv MPM_MQ_Quest` answer right, all 19 aliases, the hired swords' `FF...` IDs too (see [the aliases and `sqv`](#snapshot)). Still to see: a step using such a name (going there, talking, a Papyrus call on a reference made while the game runs). If a lookup fails with `the kit couldn't read the aliases from sqv ...`, the kept file shows what the game answered: make it a sample in `tests/sqv_samples/` and teach the reader.

**Snapshots: what changed.** A `snapshot` step reads what the game holds now, and a later one says what changed since:

```json
{"snapshot": "before", "quests": {"MPM_MQ_Quest": [10, 20, 58]}}
{"tool": "console", "args": {"command": "setstage MPM_MQ_Quest 58", "capture": true}}
{"snapshot": "after", "since": "before", "changes": ["stage 58 set", "stage 58 done"], "only": true}
```

- A snapshot holds our quests (each one's stage, whether it runs or is completed, the stages listed done or not, its objectives as the journal shows them, and its aliases and who fills them), the player's items with their counts, and the player's active magic effects. See [`snapshot`](#snapshot) for which of these readings are seen in the game yet.
- `"quests"` is a list of quests (`["MPM_MQ_Quest"]`), or each quest with the stages to check as done. A quest is its editor ID, a form ID or an alias from `"forms"` (`"quests": {"{quest}": [10, 20, 58]}`; the snapshot and its lines then name it by its form ID, `0xFE000D62: stage 58 set`). A snapshot with `"since"` reads the same quests as the earlier one.
- What changed is written in plain words, one change a line: `MPM_MQ_Quest: stage 58 set (was at stage 20)`, `MPM_MQ_Quest: stage 58 done`, `MPM_MQ_Quest: objective 20 completed (was shown)`, `MPM_MQ_Quest: objective 58 shown`, `MPM_MQ_Quest: alias Courier filled: 'Jonna' (0001AA62)`, `item added: Dusk Letter x1`, `item Gold: 100 -> 90`, `item gone: Moth Lamp (had 1)`, `effect gone: Moth Blessing / MPM_MothBlessingEffect`. An effect's time running down isn't a change. A stage that is set and now done is two lines: `set` (the quest's stage is now 58) and `done` (stage 58 is among the stages you listed, and wasn't done before).
- Only what both snapshots looked at is compared. A stage is `done` only when the earlier snapshot asked about that stage too, and it wasn't done then. A stage (or a whole quest) that only one of the two looked at is no change, because the kit can't tell; it is said once, after the changes: `MPM_MQ_Quest: stage 58: only 'after' looked at it, so no change can be told`. That line is not a change: `"changes"` never matches it, and `"only": true` doesn't fail on it. So list the stages in the first snapshot, as above (a later one with `"since"` and no `"quests"` of its own reads the same quests and stages).
- `"changes"`: each must be among what changed. `"only": true`: nothing else may change, so list every line you expect. `"changes": [], "only": true`: nothing may change at all. Without either, the step only writes down what changed. An alias from `"forms"` can be used here too (`"{quest} stage 58 set"`); one that isn't in `"forms"` is refused before the run.
- How an expected change is matched: by whole words in a row; case and punctuation don't count. So `"stage 58 set"`, `"MPM_MQ_Quest: stage 58 set"` and the shorter `"stage 58"` (which finds both `stage 58 set` and `stage 58 done`) all match, and `"stage 5 set"` doesn't match stage 58. Two things never match:
  - what something was before, the `(was ...)` or `(had ...)` at the end of a line: `"stage 20"` doesn't match `stage 58 set (was at stage 20)`, and `"shown"` doesn't match `objective 20 completed (was shown)`;
  - half a name: the name of an item, a spell or an effect matches whole. `"Gold"` and `"item added: Gold"` match `item added: Gold x5`, but not `item added: Gold Necklace x1`.
- It only reads: the game isn't saved or changed. While the game is loading, at its main menu or has no save loaded, the step fails instead of keeping half a snapshot.
- Each snapshot is kept with the test's results, as `snapshot before.json`, and what changed as `snapshot after.txt`. What the console answered to `sqv` for each quest is kept there too, as it came: `snapshot before sqv MPM_MQ_Quest.txt` (see [`snapshot`](#snapshot)).

What keeps it safe: it runs only when MO2 has the Mod Dev profile open (asked of MO2 itself while it runs, see [MO2 while it runs](#mo2-while-it-runs)) and a save is loaded. It never saves the game (a test that would save or delete a save is refused), so what the tests change stays in that game session. It changes no files except its own results, and the files in `"test_files"` are put back afterwards. Settings: `"devbench"` (another address) and `"screenshots"` (where the game writes screenshots, when the Mod Dev profile's `Skyrim.ini` doesn't say).

**The quest doctor at a failed test** (`mpm/doctor_on_failure.py`). When a test fails, `mpm test` asks the [quest doctor](#quest-doctor) by itself, at that moment: before it closes the menus the test left open and before the next test loads its save, so the game is still as it failed. Under the test's `FAILED:` line it prints what the doctor found wrong, most likely first (the first five, and how many more there are), and the full path of the whole report: `quest doctor <quest>.txt` in that test's results folder, next to its screenshots and snapshots (what the console answered to `sqv` goes there too, as `sqv <quest>.txt`). The studio's Tests panel shows the same lines under the failed test (they are in the run's `results.json`, with the report's name and the findings). Which quest: each quest of the mod that the test names: its editor ID anywhere in the test's steps or `"forms"` (a `stage` step, a `snapshot` step's `"quests"`, a Papyrus call on it, `setstage MPM_MQ_Quest 30` in a console command), a scene of the quest (a `scene` step), or a form in `"forms"` that is the quest itself. A test that names none gets the mod's only quest with stages (or, when several have them, the only one with objectives too), as `quest-doctor <mod>` picks it; when that can't be decided, one line says so (`Quest doctor skipped: ...`). A mod whose plugin isn't in the repo as Spriggit text, or has no quest, gets nothing, silently. It only reads, like the command, and none of its calls waits at the safety gate, also with a conversation open; a call that would act is refused before it is sent. It never changes a test's result or the exit code: anything that goes wrong in it is one line, `The quest doctor couldn't run: ...`, and it stops after 15 s for one failed test (5 s for one question to the game; the report takes about 3 s). It isn't asked when the game has stopped answering, nor for the tests marked "not run" after that. `py mpm.py test <mod> --no-doctor` switches it off. `test-save` doesn't use it.

**The safety gate** (`mpm/gate.py`, for `test` and `test-save`). A console command or a key press that lands while a save loads, behind an open menu or in a kill move can wedge the game, or go nowhere. So before each call that **acts** on the game (console commands, `moveto`, `setstage`, passing time, activating someone, opening a book, saving), the kit looks first, and waits while:

- a save or a door is loading (DevBench's health says `preLoadGame`, or the `Loading Menu` is open);
- the game doesn't move on: its frame counter is the same twice, 0.3 s apart (paused, or its window in the background without "keep running");
- a menu is open: one DevBench lists as blocking (`blockedBy`: the Tutorial Menu, a message box, the Journal, the map, the dialogue, the main menu...), or any other in its list but the ones always on screen (HUD, cursor, fader, mist). With no save loaded the game is at its main menu, so that is caught here;
- the player is in a kill move (Papyrus `Actor.IsInKillMove`).

It looks every second, for up to 60 s, and while it waits the output says why (`waiting: the game is busy (a menu is open: Tutorial Menu)`). When the game is still busy after that, that call isn't sent and **the test fails** (exit code 1). The message says what to do about it, and for a message box its words and buttons. The next test that loads a save of its own goes on; one without is marked `not run`. Only when a busy game is all that stopped every test, and not one step got through, does the run end with **`Busy: ...` and exit code 3**: nothing was tested, so wait until the game is free and run it again. That's apart from **the game not running** (DevBench doesn't answer when the run starts): `Refused: ...` and exit code 2, and retrying alone won't help: start the game. A game that answered and then stops during the tests is a failed test, not a refused run: the run ends with its summary and exit code 1 (see the list of steps above). A test save is never saved after a `Busy`.

Calls that only **read** never wait: looking at the game (`inspect`, but not its `draws`, which puts hooks in the renderer, nor a kind a mod added to DevBench), the menu list, one screenshot (a `capture` burst and `"cleanup": true` act), a `wait` with `ms` or `until`, the console's `sqv <quest>` (it only prints; a `snapshot` step sends it, so a snapshot never waits at the gate), and a Papyrus `Get...`/`Is...`/`Has...` function on one of the game's own script types (`Quest`, `Actor`, `ObjectReference`, `Scene`, `Form`, `Game`, `Utility`, `UI`, `Cell`, `Location`, `GlobalVariable`). On any other script, a mod's own too, the name proves nothing, so that call waits like one that acts; so does anything the kit doesn't know. Neither do the calls that must act while a menu is open, or they would wait for themselves: closing a menu (`bye`, `{"tool": "menu", "args": {"action": "close", ...}}`), answering a message box (the game's question while a test save loads), `autoDismiss`, loading a test save (from the main menu), keeping the game running in the background, and the kit's own key presses in the dialogue it opened (`pick`: one tap of Up, Down or E; any other `input` step waits, whatever owner it names). The list is `ALLOWED` in `mpm/gate.py`, each with its reason. So a test that does something else while a menu it opened is still open (a `console` step with the Book Menu up) now waits and fails: close the menu first.

A DevBench whose health has no frame counter, or that gives no true/false for the kill move, gets that one check skipped, said once. The idea comes from the safety gate in skyrim-ai-assistant-toolkit (see the README's credits).

Seen in the game on 14 Dec 2026 (Skyrim SE 1.7.104.0, DevBench 1.41.0): `mpm test main-quest` ran all 21 tests through the gate in about 20 minutes (18 passed, 3 failed for reasons outside the kit). Loads went through from the main menu and from inside the game. After a `player.moveto` the output said `waiting: the game is busy (loading: the Loading Menu is open)`, and the step then went on. At the main menu the frame counter is above 0 and goes up (833, then 1409 a few seconds later) and DevBench's health says `"lastLifecycle": "dataLoaded"`; what tells the main menu is the menu list, which names the `Main Menu` in `blockedBy`. No check was skipped. Not seen in the game yet: `preLoadGame`, a kill move, a frame counter below 0 (the gate would read that as "no save is loaded"), and a frozen game.

## `live`

`py mpm.py live <script.py>` runs a short Python script against the running game, through DevBench. A look at the game used to be many small calls; here it is one script with one answer. `-` reads the script from a pipe:

```
py mpm.py live - <<'END'
load("MPM_G-Docks")
go("0x1B140")
show("Scouts", where("0x1B140"), people(1500))
shot("docks")
face("0x1B13F"); shot("bench")
show(door("0x1B1F3"))
sheet()
END
```

`py mpm.py live --words` lists every word with what it does: `load`, `go`, `door`, `hour`, `walk`, `face`, `use`, `show`, `where`, `people`, `near`, `locked`, `stages`, `objective`, `running`, `has`, `listen`, `heard`, `fly`, `shot`, `sheet`, and `con` (console), `pap` (Papyrus) and `tool` (any DevBench tool) for the rest.

- **It never saves:** the save commands, DevBench's save and Papyrus's `RequestSave` are refused.
- Every call that acts waits at the safety gate until the game is free, as in `mpm test`.
- **`door(ref)`** goes through a load door as the player and returns the new cell and position: it walks up to it, faces it, presses E (a script's `Activate` did nothing on a load door on 19 Dec, so that is only its last try) and waits for the loading screen. It fails when the player is still where they were, and at once, with the level, at a locked door they have no key for (E would open the Lockpicking Menu). A door that only a key opens (level 255) is tried, since a script may open it, as the one of Kagr-Bthar does. **`go(ref)`** fails too when the player doesn't get there.
- A question to a game that is busy just now (504) is asked again, as in `mpm test`. `listen()` a second time starts a new list for `heard()`.
- The free camera is put back at the end, also when the script fails.
- **Pictures** go to `<builds>/live/<time>/`, 1280 wide. `sheet()` puts all of them on one page, each with its name in the corner: one picture to look at costs a Claude session far less than six. Both need [Pillow](https://pypi.org/project/pillow/) (`py -m pip install pillow`), the one package from outside Python the kit can use. Without it the pictures stay as the game made them, and `sheet()` says so.
- A mistake names the line in your script.

It is for looking. What must stay true belongs in a test in `mod.json`. It doesn't take the [lock](#lock) itself (start the game with `mpm game start`, which does), but it refuses while another session has it, as [`test`](#test) does (`--owner NAME`: your own name for it).

## `sheet`

```
py mpm.py sheet main-quest                          # the newest test run that has pictures
py mpm.py sheet main-quest --only porch             # only pictures with this in their name, or in their test's name
py mpm.py sheet main-quest --run 20261231-222545    # that run (its folder in builds\main-quest\tests\)
py mpm.py sheet "X:/any/folder of pictures"
```

Puts the pictures on one page, two next to each other (`--columns` 1 to 3), each with its name in the corner (and its test's name, when two tests have a picture of the same name, or the test failed). After six pictures a new page begins. The pages are `sheet.jpg` (or `sheet-1.jpg`, `sheet-2.jpg` ...) in the run's folder; making them again replaces them. For a folder of your own nothing is written there: its pages go into `builds\sheets\<time>\`. A picture that can't be opened is named and left out.

[`test`](#test) makes the page itself at the end of a run with two or more pictures, and says where it is. Needs [Pillow](https://pypi.org/project/pillow/) (`py -m pip install pillow`), as the pictures of [`live`](#live) do. Without Pillow `test` runs as always and makes no page.

## `snapshot`

```
py mpm.py snapshot take before --quest MPM_MQ_Quest:10,20,58     # now, as builds\snapshots\before.json
py mpm.py snapshot take after --quest MPM_MQ_Quest:10,20,58
py mpm.py snapshot diff before after                             # what changed, in plain words
```

The same snapshot as the `snapshot` step in a [test](#test), taken by hand while you play: our quests (stage, running, completed, the stages you list done or not, objectives, aliases), the player's items and their active magic effects, read through DevBench. It only reads: the game isn't saved or changed. It needs MO2 on the Mod Dev profile and a save loaded, and is refused while the game is loading (also when a load starts while it is being taken: it never writes half a snapshot). A snapshot of the same name is never written over without `--force`. `--quest` can be given more than once.

Seen in the game on 14 Dec 2026 (Skyrim SE 1.7.104.0, DevBench 1.41.0), on `MPM_MQ_Quest`, a quest of a light plugin: `snapshot take` read its stage, its objectives from the journal (`'objectives': {'30': 'shown'}`), its 19 aliases from the console's `sqv`, 30 kinds of item and 10 effects. After `setstage MPM_MQ_Quest 32`, `snapshot diff` said `stage 32 set (was at stage 30)`, `stage 30 done`, `stage 32 done`, `objective 30 completed (was shown)` and `objective 32 shown`. The stage and stages done, running and completed are the same Papyrus calls as the `stage` step and the tests made from `stages.md`. If a reading looks wrong, the snapshot file shows it.

**Only what both snapshots looked at is compared.** The `stage 30 done` of that first run was no change: the first snapshot was taken without stages (`--quest MPM_MQ_Quest`), the second with `--quest MPM_MQ_Quest:30,32`, and stage 30 was done before both. The first snapshot just hadn't looked. So a stage is `done` (or `no longer done`) only when both snapshots asked about it. What only one of them looked at (a stage, a whole quest, or the aliases when one of the two couldn't read them) is not a change; `diff` says it once, on a line of its own after the changes, and doesn't count it. The same two snapshots now give:

```
From 'live-a' (...) to 'live-b' (...):
  MPM_MQ_Quest: stage 32 set (was at stage 30)
  MPM_MQ_Quest: objective 30 completed (was shown)
  MPM_MQ_Quest: objective 32 shown
  MPM_MQ_Quest: stages 30 and 32: only 'live-b' looked at them, so no change can be told
3 change(s) in what both looked at.
```

`stage 32 done` is gone too: stage 32 did get done in between, but the first snapshot hadn't looked at it either. To see it, give both snapshots the same stages (`--quest MPM_MQ_Quest:30,32` for each).

**The aliases and `sqv`.** Papyrus can't reach a quest's aliases from outside the quest, so the kit asks the console `sqv <quest>` (ShowQuestVars) and reads its answer. One reader does that for snapshots and for [`quest-doctor`](#quest-doctor): `mpm/sqv.py`. The game's real answer was seen on 14 Dec 2026, and is kept as a test sample (`tests/sqv_samples/real - MPM_MQ_Quest at stage 30, 14 Dec 2026.txt`). Under the heading `- 19 Aliases for quest 'MPM_MQ_Quest' (FE046D65)-` it has one line an alias: `REF 'Ulpius'-> '' (FF000E77)` when filled (the game writes the form ID and no name) and `REF 'SolvigLetter'-> NONE` when empty. The alias's name can differ in case from the plugin's (`'luna'` for the alias Luna). The reader was written before that was seen and still reads loosely: a line with `->` is an alias line; a form ID after the arrow means filled, only `NONE` there means empty, and anything else is "can't tell", never a guessed "empty". In a snapshot an alias is who fills it as `sqv` wrote it, `""` when empty and `null` when the kit can't tell; a change to or from "can't tell" is written as `alias Courier can't be read now (was ...)`, not as cleared or filled.

The console's raw lines are kept each time, as they came, so a reading that looks wrong can be checked against what the console really answered:

| Who asked | Where the raw lines are kept |
|---|---|
| `mpm snapshot take before` | `builds\snapshots\before sqv <quest>.txt`, next to `before.json` |
| a `snapshot` step in a test | `snapshot before sqv <quest>.txt`, in the test's results folder |
| `mpm quest-doctor` | `builds\quest-doctor\sqv <quest>.txt` (the latest answer replaces the one before) |

When the console answered but the kit could read no alias in it, the output says so once: `the kit couldn't read the aliases from sqv MPM_MQ_Quest; the raw text is in ...`. When DevBench's answer had no lines at all, it says `the console gave no lines back for sqv MPM_MQ_Quest ...` instead, and the file shows DevBench's whole answer on one line (that the lines come back as `"lines"` was seen in the game on 14 Dec 2026). To teach the reader another layout: copy that file into `tests/sqv_samples/`, write a `.json` of the same name next to it with what it should read as (a list of `[alias, "filled" / "empty" / "unknown", form ID, who]`, or `null`), and the tests check it from then on (`tests/test_sqv.py`).

The idea comes from `game_snapshot.py` in WingedGuardian's [skyrim-ai-assistant-toolkit](https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit) (MIT License), written again for the kit.

## `lint`

```
py mpm.py lint main-quest            # Bethesda's known bug patterns in the mod's plugin and scripts
py mpm.py lint main-quest --hints    # and the hints (safer ways), not only how many
py mpm.py lint --text "<a plugin's Spriggit text>" --scripts "<a folder of .psc>"   # any plugin, e.g. a vanilla quest
```

Looks for the mistakes the Unofficial Patch (USSEP) had to fix in vanilla quests (we read its fixes to Laid to Rest and to Serana's quests on 8 Dec), in a mod's plugin text (`<mod>/source/spriggit/<plugin>/`, from `mpm spriggit save`) and its script sources (`<mod>/mod/Source/Scripts/`). It also reads the game's own sources (`Data\Source\Scripts`) for the vanilla scripts the plugin attaches. Read only.

- **Problems** (wrong for sure; the command then ends with 1): a script property never filled (None in the game; a property the script checks against `None` is meant to be optional and is left alone), a fragment the plugin runs that its script doesn't have, `SetStage`, `GetStageDone` or `GetStage ==` with a stage the quest doesn't have, a stage number in a vanilla script's properties (`StageToSet`) the quest doesn't have, `x == 1` alone on a line (a comparison where `=` was meant), `(self as Form) as SomeScript`.
- **Warnings** (very likely wrong): `Event OnUpdate` in a script that never registers itself, `GetRef().RegisterForUpdate` (registers the reference, not the alias), a repeating `RegisterForUpdate` nothing stops, `Delete()` without `Disable()`, `Clear()` on an alias that isn't Optional, a list set to `None` (the game can't do it and writes an error in the Papyrus log), an objective that doesn't exist, an empty property of a vanilla script.
- **Hints**: `TryToEnable`/`TryToMoveTo`/`TryToEvaluatePackage` instead of `GetRef().…` on an alias that may be empty; an OR on the last condition.

With `papyrus_analyzer` set in `mpm.local.json`, `lint` also shows what [Papyrus Analyzer](https://github.com/SARDONYX-sard/papyrus_analyzer) finds in the mod's scripts, with its name for it in brackets: a local variable nobody reads (`[unused-local]`), a state that doesn't exist (`[unknown-state]`), an event with a typing error (`[unknown-event]`), code after a `Return`, and a script that doesn't compile (`[doesn't compile]`): that one gets no other checks until it's put right. It needs the game's script sources (`Data\Source\Scripts`). With `--text` it isn't used.

Tried on vanilla Laid to Rest, it finds the bugs USSEP fixed or still lists (the mob counter `MobArrived == 1`, `CurrentFollowerFaction` never filled, the OnUpdate scripts nothing registers). The patterns, and where each came from, are in the CK knowledge base ("8 Lessons from other quest mods").

## `script-test`

```
py mpm.py script-test main-quest                    # every test
py mpm.py script-test main-quest --only Choice      # only tests with this in the script's or the function's name
py mpm.py script-test main-quest --all              # also names the tests that passed
```

Runs tests of our scripts **without the game**, in about a second. [Papyrus Analyzer](https://github.com/SARDONYX-sard/papyrus_analyzer) (a separate free program: MIT or Apache-2.0) has a small copy of the game's script engine, in which the game's own functions do nothing, or what the test says. Use it for a script's thinking: which branch it takes, what it does the second time, what it does when something is empty. `test` in the running game stays for the rest: quests, aliases, scenes, people.

A test is a Papyrus script in `<mod>/source/script-tests/`. It never goes into a release or into MO2. It extends the script it tests, so it can fill that script's properties and call its functions:

```papyrus
ScriptName ChoiceTests extends MPM_MQ_ChoiceScript
Import PapyrusAnalyzer

; #[mock(Quest.IsStageDone)]
Bool Function OnlyStage100(Quest which, Int stage)
    Return stage == 100
EndFunction

; #[test]
Function ThePlayerMayChooseAtStage100()
    MPM_MQ_Quest = NewObject("Quest") as Quest
    AssertTrue(MayChoose())
EndFunction
```

- `; #[test]` on the line above makes a function a test. Each one starts with a new, empty script.
- `; #[mock(Quest.IsStageDone)]` makes the function below it answer instead of the game. Only the game's native functions can be replaced (the ones marked `native` in `Data\Source\Scripts`): `GetStageDone` calls the native `IsStageDone`, and `SetStage` calls `SetCurrentStageID`. A mock of anything else does nothing, and `script-test` warns about it. Name the script that has the native function itself: `ObjectReference.GetCurrentLocation`, not `Actor.GetCurrentLocation`.
- A function of the script itself can be replaced by writing it again in the test script.
- `NewObject("Quest") as Quest` makes something to put in a property; `NewAlias("ReferenceAlias") as ReferenceAlias` makes an alias.
- The checks: `AssertTrue`, `AssertFalse`, `AssertIntEq`, `AssertStringEq`, `AssertNone`, `AssertNotNone`, `AssertCalled("Message.Show", 1)`, `AssertNotCalled("Actor.Disable")` and more (its [readme](https://github.com/SARDONYX-sard/papyrus_analyzer#tests) has them all).
- **A test also fails on every error the game would write in the Papyrus log**, such as a call on `None`.
- A code example (```` ```papyrus ````) in a documentation comment of the mod's scripts runs as a test too.

It refuses when a test script has the name of a script of the mod. When one of the mod's own scripts doesn't compile, no test runs, and it says which script and line. The exit code is 1 when a test failed, and also when no test ran at all.

## `quest-doctor`

```
py mpm.py quest-doctor main-quest                         # the mod's quest (the one with stages)
py mpm.py quest-doctor main-quest --quest MPM_MQ_Quest    # a quest by its editor ID, when there are several
```

Why a quest is stuck, won't start or shows no objective. It prints three parts:

1. **What the plugin says**, from its Spriggit text (`<mod>/source/spriggit/<plugin>/`, from `mpm spriggit save`): the flags (Run Once), what starts it (Start Game Enabled, a Story Manager event, or a script on another record that points at the quest, like our books' "set stage on read"), each stage with its journal entry and where it is set (`SetStage(30)` in a script, a `myStage` property), each objective and its marker (target alias, or none), each alias and how it fills, and each scene: its phases and actions, with who says each line.
2. **What the game says**, through DevBench: running or completed, the stage, the stages done, the objectives shown, who fills each alias (from the console's `sqv <quest>`), each scene playing or not and which actions are done, and for each actor in an alias: sitting in furniture, talking with the player, in combat, disabled, dead, not loaded, and the package they run.
3. **What's wrong, most likely first** (or `Nothing found wrong.`). For example B5's stall (8 Dec): *scene MPM_MQ_DuskScene is running, phase 1 waits on Luna's line; Luna is sitting (furniture), and a seated actor in a Sandbox package doesn't start a scene line: give Luna a scene package that forbids sitting.* It also finds a quest that isn't running (and what should start it, and the aliases that must fill for it to start), a Run Once quest that stopped, an alias that isn't Optional but is empty, an objective shown with no marker (no target, or its target alias is empty), and no objective shown at the stage. When the game can't read the quest at all, that is the finding: *the game doesn't know this quest: is its plugin on in Mod Dev?*

Two more headings follow when there is something to say, and neither counts as something wrong:

- **Worth a look (may be nothing)**: a scene that waits on a line of someone who stands free (the line may just be playing), or on an alias the kit couldn't see.
- **What comes next**: the next stage of a quest that runs, and what sets it (`the next stage is 30: it is set in: TIF__00000813.psc`).

It only reads: Papyrus functions that only read, DevBench's `inspect`, and `sqv`. It never sets a stage, starts or stops anything, or saves, and it changes no file of the mod. The one file it writes is its own note: what the console answered to `sqv`, as `builds\quest-doctor\sqv <quest>.txt` (see [the aliases and `sqv`](#snapshot)). Without the game (or with no save loaded) it prints the plugin's part and says the game isn't running, and keeps nothing.

What it can't read: the phase a scene is in (Papyrus has no function for it; the waiting phase is worked out from the actions done), and an alias whose line it can't find or read in `sqv`'s output ("can't tell": with what `sqv` wrote, when its line was found). When it could read no alias at all, it says so once, with where the raw text is. Exit codes: 0 nothing found wrong (or no game; "worth a look" and the next stage don't count), 1 something wrong found (also when the game doesn't know the quest), 2 refused (no such mod or quest, no Spriggit text).

Seen in the game on 14 Dec 2026: `quest-doctor main-quest --quest MPM_MQ_Quest`, with the quest at stage 30, said `Running: yes; completed: no; stage: 30`, `Stages done: 30`, `Objectives shown: 30`, each of the 19 aliases as `sqv` had it (15 filled with their form IDs, 4 empty), `Nothing found wrong.` and ended with exit code 0.

The idea comes from the quest-doctor skill of [skyrim-ai-assistant-toolkit](https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit) by WingedGuardian (MIT License): compare what the plugin defines with what the running game reports. Our own code.

## `release`

```
py mpm.py release duskwing-moth --check   # only check (a name needs "mods_repo"; a full path always works)
py mpm.py release duskwing-moth           # check, then build the zips in out/
py mpm.py release duskwing-moth --version 1.2.0 --out X:\Releases    # another version, another folder
```

`--version` is the version to release (default: the newest in the mod's `CHANGELOG.md`); `--out` is where the zips go (default: `out\` in the mods repo).

It checks everything that goes into the zips: `mod/` and each folder in `optional/`.

**Errors** (nothing is built):
- the CHANGELOG has no section for the version;
- work files: Thumbs.db, .psd, .bak and similar;
- a path into a Windows user folder (`C:\Users\…`), or one of your private words (see [settings.md](settings.md)), in any file;
- a compiled script (.pex) that still holds a full source path, a user name or a PC name;
- a light plugin with records outside the light range: 0x800–0xFFF, or 0x000–0xFFF when the header's version is 1.71 (the Creation Kit of game 1.6.1130 and later writes it; its *Compact Active File Form IDs* moves records there). Our mods assume the latest game, so records below 0x800 are fine;
- a navmesh the plugin adds that is missing from the navmesh index (NAVI), or a navmesh index without the plugin's navmeshes at all: the game can crash entering that cell;
- a master's navmesh marked deleted (the Creation Kit's *Cut Selected Object* does this to a vanilla navmesh): deleted vanilla navmeshes can crash the game. Take the deletion out again (in xEdit, remove the record from the plugin) and change the navmesh instead;
- one of the plugin's interior navmeshes with a door triangle, or a navmesh index entry, that leads to a door in another cell. It happens when an interior is made by duplicating another in the CK: the copy keeps the old cell's door, and NPCs can't leave. It names the navmesh and the door. (A navmesh the plugin adds to a master's cell, with that master's own doors, can't be checked without reading the master, so it is left alone.)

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
- navmesh index entries for navmeshes the plugin doesn't have;
- the same object placed more than once on one spot in a cell (same object, position, turn, size and, for a trigger, box: usually a Ctrl+D copy that was never moved). It only warns when at least one of them is the plugin's own, since a master's objects aren't ours to delete. Look before deleting: a quest or script may use either one. Objects that are off from the start, deleted, or shown and hidden by another object don't count. A copy that was nudged even slightly may be missed: the check is for copies that weren't moved;
- a placed object of size 0, which can't be seen. Both checks look only at what is in the plugin, not at what the masters have placed there;
- for a mod with dialogue written as text ([dialogue.md](dialogue.md)): voice files in the mod that are still stand-ins (`dialogue stand-in`); responses with no voice file, which the game says silently; lines with `voice: ai` when the mod's `README.md` doesn't say AI. The studio's Mods panel shows these too.

**Info:** each plugin's masters and record counts; dialogue not built yet, so its voices can't be checked.

The zip names come from `.github/workflows/release-zip.yml`, so a local build and the GitHub release always agree. Zips are never overwritten without `--force`.

# MO2 while it runs

mpm reads MO2's files on disk, so it works whether MO2 is open or not. While MO2 runs, mpm also asks MO2 itself, through the Moth Priest MO2 plugin (the same plugin that gives Claude its MO2 tools):
- **hello**: is MO2 running with the plugin? This shows nothing in MO2.
- **status**: the profile MO2 has open right now. Its ini only says which profile it opens at start. Used by `ready` and `test`.
- **refresh**: after `deploy` puts files into a mod.
- **run**: `xedit` asks MO2 to start xEdit from MO2's own list of executables (only a title in that list can be started), so MO2 needn't be closed for it. `game start` (and `test --start-game`) ask it to start the game the same way.

It finds the plugin through the `"mo2"` setting: `plugins\mo2_mcp\connection.json` next to `ModOrganizer.exe` is there while MO2 runs. The plugin first proves it's really MO2 on that port, and only then does mpm send it the token. The token is new at every MO2 start, lives in your own `LOCALAPPDATA`, and is never printed or kept. Everything stays on 127.0.0.1.

A status, refresh or run shows in MO2's activity list (the Moth Priest tab), the same as Claude's calls. So the corner window, which checks every 2 minutes, only says hello. With MO2 closed, or without the plugin, everything works as before. See `mpm/mo2live.py`.
