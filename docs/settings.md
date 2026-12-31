# Settings

Back to the [README](../README.md).

Things that differ per PC never go in the repo. They're in `mpm.local.json` (next to `mpm.py`), which git ignores. `py mpm.py setup` writes it for you (see [setup](commands.md#setup)); by hand, it looks like this:

```json
{
  "game_dir": "X:\\Steam\\steamapps\\common\\Skyrim Special Edition",
  "spriggit": "X:\\Modding\\Tools\\Spriggit\\Spriggit.CLI.exe",
  "private_words": ["your Windows user name", "your PC's name"],
  "mods_repo": "X:\\Modding\\Repos\\moth-priest-mods",
  "work_log": "X:\\Modding\\Plans\\work log.md"
}
```

`game_dir` is found on its own on Windows when Skyrim is installed normally.

Every setting (leave out the ones you don't need; `py mpm.py doctor` shows what the kit finds):

| Setting | What it is | Needed by |
|---|---|---|
| `mods_repo` | your clone of moth-priest-mods, so commands take a mod by its name (`duskwing-moth`) | most commands |
| `private_words` | words that must never be in a released mod (your Windows user name, your PC's name); a list, may be `[]` | `release`, `ready`, `studio` |
| `game_dir` | Skyrim Special Edition's folder, the one with `SkyrimSE.exe` (found on its own when installed normally; `setup` finds it in your Steam libraries too) | `vanilla`, `voice`, `compile`, `test`, `xedit`, `build` (`{game}`, `{data}`) |
| `spriggit` | `Spriggit.CLI.exe` | `spriggit`, `dialogue build` |
| `xedit` | `SSEEdit.exe` | `xedit`, `textures` (texconv is next to it) |
| `papyrus_analyzer` | `papyrus_analyzer.exe` | `script-test`, `lint` (more findings, when it is set) |
| `papyrus_compiler` | `PapyrusCompiler.exe`, if it isn't in the game folder's `Papyrus Compiler` | `compile`, `dialogue build` (its fragments) |
| `papyrus_imports` | more folders of script sources your scripts use (SKSE's, say); a list | `compile` |
| `agent_creation_kit` | the folder of your clone of [AgentCreationKit](https://github.com/IronAdamant/AgentCreationKit) (with its own `config.local.json`, as its README says) | `ck` |
| `texconv` | `texconv.exe`, if not the one that comes with xEdit | `textures` |
| `mo2` | `ModOrganizer.exe` | `xedit` (starts xEdit through MO2); `test` and `ready` (ask the running MO2 which profile is open) |
| `mo2_instance` | MO2's instance name (default `Skyrim Special Edition`): the folder in `%LOCALAPPDATA%\ModOrganizer` with your profiles and mods | `deploy`, `pull`, `xedit`, `test`, `ready`, `papyrus-log` |
| `mo2_mods` | for a mod without a plugin, its `[WIP]` mod in MO2, e.g. `{"main-menu": "[WIP] Moth Priest - Main Menu"}` | `deploy`, `pull`, `ready` |
| `own_plugins` | name patterns of the plugins the kit may work on (default `["Moth Priest - *"]`) | `xedit`, `papyrus-log`, `test` |
| `devbench` | where `test` reaches DevBench in the game (default `http://127.0.0.1:8920`) | `test` |
| `screenshots` | where the game writes screenshots, if `test` can't tell from the profile's `Skyrim.ini` | `test` |
| `journal`, `builds`, `backups` | other folders for these (default: in the kit's folder; `""` turns the journal off; `"builds": ""` also turns off the record of what MO2 and the repo both had, so `deploy`, `pull` and `ck-done` stop more often). **Every copy of the kit must have the same `builds`**: the record is only right when each deploy and pull is in it | all |
| `corner` | the corner the Moth window opens in: `top-left` (default), `top-right`, `bottom-left`, `bottom-right` | `corner` |
| `work_log` | the Markdown file in which a Claude session that works on its own for hours writes what it does: the Moth window and the studio show its last line and its questions (see [A run nobody is watching](commands.md#a-run-nobody-is-watching)) | `corner`, `studio` |
| `lock_dir` | the folder of the lock that lets one game, CK or xEdit run at a time (default `%USERPROFILE%\.mpm-devkit\lock`; every clone of the kit on the PC must use the same one, and not one in AppData: the Claude app sees its own copy of that) | `lock`, `xedit` |
| `kit_repo` | your clone of mpm-devkit, when the kit runs from a copy: `ready` then says whether the copy matches GitHub | `ready` |

Lists are written as lists (`"private_words": ["word"]`, not `"word"`) and paths as text. A file the kit can't read stops every command with a line saying where and why; a setting it doesn't know is named on every run, with a guess at the one meant.

Environment variables win over the file: `MPM_MODS_REPO`, `MPM_GAME_DIR`, `MPM_SPRIGGIT`, `MPM_JOURNAL`, `MPM_BUILDS`, `MPM_BACKUPS`, `MPM_DEVBENCH`, `MPM_LOCK_DIR` (and `MPM_LOCK_OWNER`, your name for the lock when `xedit` takes it). More on each in `mpm/config.py`.
