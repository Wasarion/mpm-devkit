# Dialogue and quest stages, written as text

How to write a quest's dialogue and its stages as text, and what `py mpm.py dialogue check`, `build`, `script` and `stand-in` do with them. The command itself is in [commands.md](commands.md#dialogue); the tests made from the text are under [`test`](commands.md#test).

```
py mpm.py dialogue check main-quest            # reads main-quest/dialogue/*.md and shows every problem with its file and line
py mpm.py dialogue build main-quest            # shows what it would make in the plugin
py mpm.py dialogue build main-quest --apply    # builds it, through Spriggit, into the builds folder
py mpm.py dialogue script main-quest           # the lines to record: lines.csv for mpm voice, and a page per speaker
py mpm.py dialogue stand-in main-quest         # Windows' own voice speaks the lines not recorded yet
py mpm.py dialogue vanilla "just this once" --voice-type FemaleYoungEager   # a line of the game's own, by its words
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
- `## <editor ID> (greeting)` is the quest's greeting: what the NPC says when the player starts talking to them. It has no `> Player:` line, and a quest has one greeting topic, holding the greetings of all its speakers. It is a Hello topic, like the ones the CK's Misc tab makes. Give the quest a priority (`Priority: 60` in its `stages.md`): the game takes the greeting from the quest with the highest priority, so at 0 an innkeeper's own greeting wins over yours. `check` notes a greeting whose quest has none.
- A paragraph of `Luna: ...` lines is one line of dialogue, and each of its lines is one response, said one after the other. `(...)` at the end is a note for the actor. A blank line starts the next one: the game says the first one whose conditions are true.
- Under it:
  - `when:` lists conditions that must all be true: `stage 20`, `stage 20-30`, `stage >= 20` (also `=`, `!=`, `<`, `<=`, `>`), `stage done 10`, `stage not done 10`, or `global <editor ID> = 1`.
  - `then: stage 40` sets the stage when the line ends.
  - `flags: once, goodbye` means the line is said only once and ends the conversation.
  - `voice:` says where the line's voice comes from (see [Whose voice](#whose-voice)): `actor` (the default, so it's usually left out), `ai`, or `vanilla 0E0D45:Skyrim.esm`.
- `## <editor ID> (whisper)` and `## <editor ID> (dream)` are said outside a conversation, when the quest reaches a stage (see [Whispers and dreams](#whispers-and-dreams)).
- Text before the first topic is a note for the reader. A comment on its own line (`<!-- ... -->`) is skipped.

Anything else inside a topic is an error, so a typo never becomes a silently wrong condition. The check also finds:
- a speaker missing from the table;
- two speakers in one line;
- a topic without a prompt or without lines;
- a greeting with a prompt;
- the same topic twice across files;
- two greeting topics for one quest;
- a whisper or dream with a prompt, flags, `voice: vanilla`, or without its `when: stage N`; a whisper with more than one line;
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

**`script`** lists the lines to record, after a build has given them their IDs:
- `lines.csv` is the file `mpm voice` reads: voice type, file name, text, plus the speaker and the note.
- There's one page per speaker (`Luna.md`), made to hand to a voice actor: how to record (mono .wav, 44.1 kHz, 16-bit, no reverb or pitch effects), how many lines there are, then each topic's prompt and every response numbered (so an actor can say "line 4, take 2"), with its note and the `.wav` name to save it as.

They go to `builds\<mod>\voice\` (or `--out`), and `--force` replaces them. Record each response as `<voice type>\<file>.wav` in that folder, then run `mpm voice` on it, as the command says at the end. `check` also says how many responses have no voice file in the mod yet, and which voice files no line uses.

**`stand-in`** gives every line a voice before anyone records it, so the quest can be heard and tested in the game:
- Windows' own voice speaks each line that has no recording yet, into the recordings folder (`builds\<mod>\voice\`, or `--out`), as `<voice type>\<file>.wav`. It writes `lines.csv` and the pages there too, if `script` hasn't yet. Then `mpm voice` makes the game's voice files from them, with lip sync, as from real recordings.
- It uses Windows' speech (System.Speech, through PowerShell): nothing to install, and nothing is played aloud. A voice type starting with `Male` gets a man's voice and `Female` a woman's.
- Windows often has only a woman's voice (Microsoft Zira). A man's line is then made lower with the Creation Kit's ffmpeg (the one `mpm voice` uses, so `game_dir` must be set): about 190 Hz down to 135 Hz, at the same speed.
- A recording is never replaced. `stand-ins.json`, in the same folder, lists each stand-in with its text and a fingerprint (SHA-256) of its file, so a `.wav` that isn't in the list, or that you recorded over a stand-in, counts as a recording.
- A stand-in whose line's text has changed is spoken again; `--force` speaks every stand-in again.
- The studio's Dialogue panel marks a voice file made from a stand-in as "stand-in voice", so you can see what's still to record. `release --check` warns when stand-ins are about to ship.

### Whose voice

A mod can mix voices, line by line, with `voice:` under the line:

| `voice:` | What it is | What the kit does with it |
|---|---|---|
| `actor` (or left out) | A person records it | On the speaker's page for the actor (`script`); a stand-in until it's recorded |
| `ai` | A speech program makes it | In `lines.csv` but not on the actor's page; a stand-in until you put the AI's `.wav` in its place |
| `vanilla <form key>` | A line of the game's own (the CK's *shared line*): its voice plays, so no Bethesda file is in the mod | Nothing to record, and no voice file in the mod |

`check` counts them (`voices: 6 actor, 1 ai, 1 vanilla`), and `script` says how many are for an actor and how many for an AI voice.

**A vanilla line** is built as the CK's shared line: the line keeps its own conditions, flags and `then:`, but has no text of its own; the game says the vanilla line's text with its voice. Write the vanilla line's words in the text anyway, so the reader knows what's heard (they only go into the line's key, which keeps its ID). To find one:
- **`py mpm.py dialogue vanilla "just this once" --voice-type FemaleYoungEager`** searches the game's lines by their words (every word, any order, any case) and shows each line's form key, its text, its topic, and the voice types that have a voice file for it, ending with the `voice: vanilla ...` line to copy. `--master Dawnguard.esm` looks in a DLC (or any master in Data); `--limit` shows more than 20. It reads the master and its strings file from the game's folder (`game_dir`), in about a second for Skyrim.esm. Only the master's own lines, in English.
  ```
  0E0CBA:Skyrim.esm  (topic DialogueGenericSharedInfo)
    "Okay. Just this once."
    voices (40): FemaleArgonian, FemaleChild, ..., FemaleYoungEager, ..., MaleSoldier
    use it: voice: vanilla 0E0CBA:Skyrim.esm
  ```
- Or in xEdit: find the line (an INFO record) and copy its form ID with its plugin, like `0E0CBA:Skyrim.esm`.
- A line from a DLC is `xxxxxx:Dawnguard.esm`, and the plugin must have that DLC as a master.
- The speaker must have a voice for it: a vanilla line is recorded only for some voice types. With `game_dir` set, `check` and `build` look in the game's voice archives (and loose files) and name a vanilla line the speaker's voice type has no file for, since the game would say it silently. That's a note, not an error, since another language's voice archive may differ.

Seen in the game (6 Dec): Luna's greeting as `voice: vanilla 0E0CBA:Skyrim.esm` showed the vanilla line's text, "Okay. Just this once.", in place of hers.

### Whispers and dreams

Some lines aren't part of a conversation: a voice the player hears in their head, or a dream. They're said when the quest reaches a stage:

```
## MPM_MQ_NightWhisper (whisper)

Luna: Who reads the Lamp? (whispered)
when: stage 20

## MPM_MQ_MarshDream (dream)

Luna: The water is still.
Luna: The moons are in it.
when: stage 30

Shelur: Wake up.
then: stage 40
```

- A **whisper** is one line (a paragraph, which may have several responses). The player hears it as if in their head, with the speaker's name in the subtitle.
- A **dream** is several lines, said one after the other on a black screen: the screen fades to black, the lines are said, and it fades back. The player can't move meanwhile.
- `when: stage N`, under the first line, is the stage it is said at; it isn't a condition. The stage must be in the quest's stage table (`stages.md`), which a quest with whispers needs.
- `then: stage N`, under the last line, sets the stage after everything has been said.
- No prompt, no flags, no `voice: vanilla`, and no other `when:`.
- It waits for a quiet moment: no fight, no menu and no conversation.
- A line is said in the speaker's own voice (their NPC's voice type), so record it as usual: `script` puts it on the speaker's page, under the whisper's or dream's name.
- Its subtitle is the game's own, so it follows the player's subtitle setting.

How it's built: the way the game says Miraak's voice at the standing stones, and Meridia's at her beacon (found in Dragonborn.esm and the game's scripts, 6 Dec):

- Each whisper and dream is a **scene** (`<topic>Scene`), with a phase for each line.
- Each line is a **scene topic** of its own (`<topic>`, then `<topic>_2`, `<topic>_3`... for a dream's later lines; the voice files are named after them). Its response names the speaker's NPC, so the game uses their voice, and the game's own audio setting that is heard the same anywhere.
- The scene's actor is an invisible marker, one for each speaker: an alias `<Speaker>WhisperVoice` on the quest, which the quest makes at the player when it starts (at the alias table's player alias, or at a `WhisperPlayer` alias of its own). The marker's name in subtitles is a message, `<quest>_<Speaker>Name`.
- The quest's script `<quest>_Whispers` brings the markers to the player and plays the scene, and for a dream it does it inside the game's own fade to black. The stage's fragment calls it.

The build makes and updates all of these; a speaker, line or dream taken out of the text loses its records. A whisper or dream taken out altogether keeps its scene and topics in the plugin (remove them in the CK). The script waits out a fight or a menu with the game's own Papyrus. It uses SKSE for one thing only, by choice: to wait until no conversation is open (`UI.IsMenuOpen("Dialogue Menu")`). The game itself can't tell that the player is talking to someone, and a scene started during a conversation plays over it (tried in the game, 6 Dec). Vanilla's own voices in the head don't guard against this, because they start only when the player touches something; ours start at a stage, which a line's `then:` often sets mid-conversation. So put SKSE's script sources in `papyrus_imports` (see [settings](settings.md)) to compile it; the mod needs SKSE. `test` makes no test for them yet (a note says so). The studio's Dialogue panel shows them as "Whisper" and "Dream", with their stage.

The studio's Dialogue panel shows each line's voice: an "AI voice" mark on `voice: ai` lines, and "the game's own line" on a vanilla line (with its form key when you point at it), and counts them. `release --check` warns about `voice: ai` lines when the mod's `README.md` doesn't say AI, so players know.

**The voice file names** are the ones the CK gives, so the game finds them: `<quest>_<topic>_<form ID>_<response>`, in `Sound\Voice\<plugin>\<voice type>\`. Quest and topic together get 25 letters at most; when they're longer, the quest is cut to 10 letters and the topic to the rest, e.g. `MPM_MQ_Que_MPM_MQ_LunaAskS_00000803_1`. The rule is the game's own: by it, 34,334 of Skyrim.esm's 34,818 lines have their voice file in `Skyrim - Voices_en0.bsa`, and the rest are lines Bethesda deleted or renamed after recording. The form ID part is the record's own number without the plugin's place in the load order, for a light plugin too (seen in the game with Main Quest, a light plugin: Luna's lines played).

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
- *Marker* (the column is optional; it and *Ends* come after *Objective*, in either order): where the objective's marker points on the compass and the map. It names the quest's aliases, one or more, comma separated:

  ```
  | Stage | What happens | Journal | Objective | Marker | Ends |
  |---|---|---|---|---|---|
  | 22 | The dream | I dreamed of reeds and cold water. | Find the place from the dream | Morthal | |
  | 32 | The mill at dusk | | Meet Luna and Solvig | Luna, Solvig | |
  ```

  A marker points at whatever fills the alias while the quest runs: a person (`MPM_MQ_LunaRef`), a placed object, or a town's map marker (an alias filled with the marker's form key: the compass then leads to the town). An empty cell means no marker. **Without the column**, each objective keeps the markers the CK gave it, so a quest made in the CK loses nothing. With it, the column decides: a marker the CK had on the same alias keeps its conditions, and one the column doesn't name goes (`build` says so). `check` notes a marker that isn't in the alias table; `build` then looks for it among the quest's other aliases (made in the CK), and stops if the quest has no alias of that name.

What `build` makes from it:
- The quest's stages, journal entries and objectives.
- The quest's fragment script, the way the CK makes them (`QF_<quest>_<ID>`): at each stage it shows the objective and marks the earlier ones done. Its source goes to `builds\<mod>\dialogue\Source\Scripts\` with the other fragments, and is compiled with them into `Scripts\`.
- When the plugin has no such quest yet, it makes the quest. When the quest is there, only what the file says is replaced (its name, stages, objectives and fragment script, and the start, type and aliases below when written); everything else stays as the CK made it. A quest that has other scripts (or alias scripts) is refused, because the build would lose them.

**How the quest starts, its journal tab and its aliases** can go in the same file. Each is optional; left out, the quest keeps what it has (from the CK, or nothing for a new quest):

```
# Quest: MPM_MQ_Quest
Name: The Last Dusk
Priority: 60
Type: main
Start: when a stage is set, once

| Stage | What happens | Journal | Objective | Ends |
...

## Aliases

| Alias | Fill | Flags | Packages |
|---|---|---|---|
| Luna | MPM_MQ_LunaRef | essential, quest object | MPM_MQ_LunaFollow |
| Player | player | | |
| Elder | unique MPM_MQ_Elder | optional | |
```

- `Type:` is the journal's tab: `main`, `side`, `misc`, `daedric`, `civil war`, `mages guild`, `thieves guild`, `dark brotherhood`, `companions`, `dawnguard`, `dragonborn` or `none`.
- `Start:` is `game start` (the quest runs from a new game on: the CK's *Start Game Enabled*) or `when a stage is set` (it waits until a script or a dialogue line sets one of its stages, e.g. a book's script when it's read). Add `, once` and the quest never runs a second time (*Run Once*). The quest's other flags stay.
- An **alias** is a role in the quest that a reference fills while it runs. Dialogue and scripts name the role, and its flags and AI packages hold only while the quest runs, so a quest can make someone essential, or have them follow the player, without changing the NPC itself.
- *Fill*: a placed reference by editor ID (the plugin's own, placed anywhere, a vanilla cell too) or a master's form key (`01A6B1:Skyrim.esm`); `player`; or `unique <NPC>` for a unique actor wherever it is. "Find matching reference" (filled by conditions) isn't written as text yet: make that alias in the CK, and the build keeps it.
- *Flags*, comma separated, in the CK's words: `optional`, `essential`, `protected`, `quest object`, `allow dead`, `allow disabled`, `initially disabled`, `reserves reference`, `allow reserved`, `allow reuse in quest`, `stores text`, `uses stored text`, `allow destroyed`, `allow cleared`, `clear name when removed`, `in loaded area`, `closest`. An alias is essential or protected, not both.
- *Packages*: the AI packages the alias runs, in order (editor IDs or form keys); the first whose conditions fit wins. Make the packages in the CK. The *Flags* and *Packages* columns may be left out.
- Each alias keeps its ID between builds, matched by name: dialogue conditions and scripts name an alias by its ID. An alias the quest has that the table doesn't name stays as it is (`build` notes it).
- A form key must come from the plugin itself or one of its masters; `build` refuses one from a plugin that isn't a master yet.

Tried in the game (6 Dec, Main Quest): with `Start: when a stage is set, once`, `Type: main` and the Luna and Player aliases above (without packages), `setstage MPM_MQ_Quest 10` started the quest, both aliases filled, the journal showed it as a main quest, and a killing blow from the player only made Luna bleed out: essential through the alias.

**A book that starts the quest:** one line per book, above the table:

```
When read: MPM_BookWhatTheLampSaw sets stage 10
```

- The book is named by editor ID (in the mod's own plugin, or in the plugin of another mod in your mods repo) or by form key (`000800:Moth Priest - What the Lamp Saw.esp`). The stage must be in the table.
- Reading the book sets the stage. A quest that isn't running starts. A stage already set isn't set again, so reading the book a second time does nothing. Give the book the quest's first stage: a stage set after a later one would become the quest's current stage.
- `build` puts the game's own script on the book, `DefaultOnReadSetQuestStageNotAlias`, with the quest (`myQuest`) and the stage (`myStage`): the way Dragonborn.esm's book *Ahzidal's Descent* starts its quest. Nothing of ours to compile or ship. A book can have that script only once, so a book that already sets another quest's stage when read is an error.
- Books built before (with the kit's own `<quest>_SetStageOnRead` script) get the game's script at the next build; the mod's `Scripts\` folder no longer needs that script's `.pex`.
- A book from another plugin is copied into the mod's plugin with the script added (an *override*: the game uses the copy). That plugin, and any plugin the book's record names, become masters of the mod's plugin, so it needs them to load; `build` says which. The copy is made again at every build, so a change to the book in its own mod comes along when you build again.
- A book of the game's own (in Skyrim.esm or a DLC) is too big to turn into text: copy it into your plugin in xEdit first (*Copy as override into*), then build; the build adds the script to that copy.
- Take the line out, and the next build takes the script off the book (the copy itself stays: remove it in xEdit if it isn't needed).
- Spriggit, on Windows, writes the book's line breaks as `\r\n` (the Lamp Book's own text has `\n`). The game's own books use `\r\n` too (23,953 times in Skyrim.esm's texts), so it reads them the same.

Tried in the game (6 Dec, Main Quest, the Lamp Book's book): the book placed in the world carried the script; activating it opened the book, and the quest started at stage 10 with its aliases filled. Set to 30 and read again, it stayed at 30.

**Night, sleep and days:** lines that set a stage by themselves, one each, above the table:

```
When time: 20:00 to 05:00, after stage 10, sets stage 20
When sleep: after stage 20, sets stage 22
When days: 3 after stage 10, sets stage 27
```

- Each line waits until the quest has done its *after* stage. Then it sets its stage, if the quest hasn't reached it yet: once the player is at stage 30, the courier of stage 27 never comes.
- `When time:` sets the stage between those hours. The hours may run past midnight (20:00 to 05:00) or not (09:30 to 14:00). Setting a stage needs no quiet moment, the way vanilla quests set theirs; a whisper or dream said at that stage still waits for one.
- `When sleep:` sets the stage when the player wakes up.
- `When days:` sets it that many game days (`1.5` works too) after the stage was done.
- Both stages must be in the table, and the stage set has the higher number.
- `build` writes one script for these lines, `<quest>_Triggers`, and puts it on the quest. The fragment of each *after* stage starts its watch.
- The script doesn't keep looking at the clock. It asks the game to wake it when the next line's time comes, in game hours (`RegisterForSingleUpdateGameTime`, the way vanilla quests such as the College lectures wait), so waiting, sleeping and fast travel count. Sleep is the game's own event (`RegisterForSleep`, as the vanilla sleep quest). The script uses only the game's own Papyrus, no SKSE.
- Take the lines out, and the next build takes the script off the quest.

Tried in the game (6 Dec, Main Quest, nothing saved), with the script on game time and the lines setting 20, 25 and 27 (`When days: 1`): stage 10 set at 19:02; after waiting 2 hours the quest was at 20. Sleeping 8 hours set 25. At 18:02 the next day it was still 25; at 20:02 it was 27.

`check` also names a dialogue line that uses a stage the table doesn't have (`when: stage 45` or `then: stage 45`).

Building again onto the same quest, with the same table, changes nothing.

**In the game:** `py mpm.py test <mod>` also runs a test for each stage with an objective or an end, made from the table (no `mod.json` entry needed; `--list` shows them). Each resets and starts the quest, sets the stages with objectives before it one by one (the way a player gets there), then that stage, and asks the game:
- an objective stage: its objective shows and isn't done yet, and every earlier one is done;
- a `complete` stage: every objective is done and the quest is completed;
- a `fail` stage: every objective is failed.

They need the quest built from the table (`dialogue build --apply`) with its fragment script compiled, both in the game. A failed one names what the game answered (`IsObjectiveDisplayed` … wanted True). The studio's Dialogue panel shows each quest's stages, journal entries and objectives with these tests' results.
