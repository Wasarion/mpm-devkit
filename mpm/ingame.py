"""mpm test: a mod's tests run in the game, through DevBench.

DevBench (Nexus mod 181326, an SKSE plugin, on in the Mod Dev profile) answers on
http://127.0.0.1:8920 while the game runs: POST /api/tool/<name> with the tool's options as
JSON runs one of its tools (console, inspect, papyrus, menu, wait, capture, game, ...) and
answers with JSON. The kit only talks to it; it's DevBench's own program and isn't bundled.

A mod's tests are in its mod.json, next to its build steps:

    {"tests": [
      {"name": "moths at night",
       "forms": {"spawner": ["Moth Priest - Duskwing Moth.esp", "0x804"]},
       "steps": [
         {"tool": "wait", "args": {"hours": 3}},
         {"tool": "inspect", "args": {"kind": "refs", "model": "Duskwing", "radius": 0},
          "expect": {"count": ">=1"}},
         {"screenshot": "moths"}
       ]}
    ]}

- "forms": our records by plugin and object ID, looked up in the game first
  (Game.GetFormFromFile); "{spawner}" in a step's options becomes its form ID in this game.
  A form can also be whoever fills a quest alias right now, for someone made while the game runs (their
  form ID differs on every run): "forms": {"sword": {"alias": "HiredSword1", "quest": "MPM_MQ_Quest"}}.
  That one is asked of the game (the console's sqv) right before each step that uses "{sword}", and the
  step fails when the alias is empty or can't be read. See mpm/alias_forms.py.
  Where a name goes to the console it is written without 0x (FF000123), as the console wants it: in a
  "talk", "greet" or "activate" step's going there, in a "console" step's "command", and in a snapshot's
  own sqv. Everywhere else it is 0xFF000123, as DevBench and Papyrus take it.
- A step runs one DevBench tool with "args"; "expect" checks its answer: a path into the answer
  ("count", "refs.0.name") and what it must be (a value, or ">=1", "<3", "==2", "!=0").
- {"screenshot": "name"} takes a screenshot and keeps it with the test's results. A test that fails gets
  one by itself, "as it failed" (picture_of_failure).
A failed step ends its test; the next test still runs. When a test ends, passed or failed, the menus
it left open are closed (close_menus: a book, a container, a conversation; never the main menu, a
loading screen or a message box), so the next test doesn't start behind one. If the game stops
answering during a test (a crash), or its frames stand still (frozen: DevBench still answers), that test
fails, and the tests after it aren't tried (DevBench.tool, _give_up_if_frozen, Gone) unless mpm test may start the game again
(started_again). A game that stays busy (the safety gate's Busy) only fails its test: the next one that
loads a save of its own goes on. A call that only reads is asked again on DevBench's 504 (DevBench.tool).
A test save counts as loaded only when the game has loaded it (_Load), and after it the game's own
autosaves are off (NO_AUTOSAVES).

Dialogue steps (probed in the game on 5 Dec; the dialogue menu is read through SKSE's UI functions):
- {"talk": "{jonna}"} goes to stand beside someone, looking at them (a form ID, an alias from "forms", or a reference's editor ID)
  and opens the dialogue with them, as the player does.
- {"topic": "Have you seen any moths tonight?", "offered": true} checks that the topic is in the
  list (false: that it isn't).
- {"pick": "Have you seen any moths tonight?"} chooses that topic: it moves the selection to it with
  the arrow keys and presses E only once the selected entry is that text, so it never picks another.
  Then it waits for the line to end.
- {"bye": true} closes the dialogue. A line's "then:" stage is set when the line ends; with the game
  in the background a line may only end when the dialogue closes, so check stages after "bye".
The topic order in the menu changes between conversations: steps find a topic by its text.
- {"greet": "{solvig}", "says": "You came."} talks to someone and reads the subtitle: they must say
  that ("said": false: they mustn't).

Time and place steps (probed in the game on 7 Dec, with Solvig's day):
- {"time": "19:00"} waits with the game's own Wait until the clock reads 19 (at 18:37: one hour, to
  19:37; at 20:00: till tomorrow's), whole hours, 12 or less at a time, as a player does: it presses
  T, Right and Enter in the Wait menu (DevBench's own `wait hours` froze the game in C8's test).
  Some saves load with the keys dead (MPM_C-Glade, 16 Dec): when T opens nothing, wake_keys opens and
  closes the Dialogue Menu, and T is pressed once more.
  Someone near the player changes package at once (Solvig woke and went out to the marsh); walking
  there takes real time, so check with "where", which waits. Someone in a cell that isn't loaded may
  keep their old package until the player comes near: go near them before passing time.
- {"where": "{luna}", "cell": "MPM_MQ_LunaHouse", "near": "{logs}", "within": 200, "sitting": true,
  "asleep": false, "wait": 90} checks where someone is: their cell (editor ID), how far from a
  reference (in game units), whether they sit (Actor.GetSitState 3) or sleep (GetSleepState 3). Any of
  these, at least one. It looks again every second for "wait" seconds (default 30): they may be walking.
  Sitting and sleeping only read true for someone loaded: the player must be near them, where a
  player could stand (a player.moveto into someone's house at night is trespassing, as in the game).

Starting each test from a save (8 Dec): "test_save" in mod.json names a save in the Mod Dev
profile, and each test loads it first, then turns the player's controls on (epc). So every test finds
the quest as the save has it: in a new game made with coc (8 Dec), our Run Once quest didn't start
again after a test's resetquest, and every test after the first failed. The save itself is never changed.
A save made while a plugin was on that is off now stops at the game's "missing content" question:
the kit answers No (never Yes: that opens the game's mod shop, Creations, which we never use), and
the test fails and says so (turn the plugin back on in Mod Dev, or make a new test save).
The one question it answers Yes is "Creations are currently loaded. Note: Achievements are disabled.
Do you wish to continue loading this save?" (seen 9 Dec on a save mpm test-save made): Yes only goes on
loading, No would cancel it (Wasarion: "Change the rule", for this question only).

    {"test_save": "Save9_00000000_1_...", "tests": [...]}

A conversation open when a test save loads (9 Dec, Main Quest; not tried in the game yet): a test ended
with someone's conversation open, the next test loaded its save on top of the open Dialogue Menu, and from
then on every force-greet in that game session was broken (they walked up to about 300 units and never
spoke) until the game was restarted. The goodbye after a failed test isn't enough: someone with a
force-greet package talks again a second or two later. So right before every load (mpm test and mpm
test-save), the kit looks at the open menus: an open Dialogue Menu is closed, and the load is sent as soon
as a look finds it gone; still or again open after 2 s, it is closed again, 5 times in all; open even
then, the test fails ("a conversation keeps opening ... Restart the game before testing on") and no load
is sent. An open Tutorial Menu popup (it paused a test on 9 Dec) is closed the same way. No other menu is
touched: at the main menu the load goes as before. When it closed something, the load's line in the
output ends with "(closed first: Dialogue Menu)".

A test may start from a save of its own instead ("save": "MPM_C-Glade" on the test), for a test that
would otherwise spend minutes getting to its place (plan t44, C1).

Making test saves (mpm test-save, 8 Dec): the one time the kit saves the game, and only the saves a
mod's mod.json lists, each once, in a new slot:

    {"test_saves": {"MPM_C-Glade": {"from": "Save9_...", "note": "stage 39 done, by the Glade, noon",
                                    "steps": [...the same steps as a test's...]}}}

It loads "from" (default: the mod's "test_save"), runs the steps (a failed one saves nothing), then
saves under the name. Names start with MPM_ (letters, digits, - and _ after it), so they never meet the
game's own Save, Quicksave and Autosave slots, and a name that is already a save is refused: an old
save is never written over. The steps themselves can't save, as in any test.

A mod with dialogue written as text (mpm/dialogue.py) also gets a test per line, made from the
text (mpm/dialogue_tests.py), when its mod.json says where each speaker stands:

    {"dialogue": {"speakers": {"Jonna": "01AA62:Skyrim.esm"}}}

(a placed reference: a form key from a master, or the editor ID of one of ours).

A quest's stage table in the same folder (dialogue/stages.md, mpm/stages.py) gets a test per stage
with an objective or an end, with nothing in mod.json: the objective shows, the earlier ones are
done, the quest completes or fails (mpm/dialogue_tests.py, stage_tests). "stage_tests": false in mod.json
turns them off, for a quest built in the Creation Kit whose stages.md is only the draft it began from.

Steps that wait for the game (8 Dec, from B5 and B6; the game moves on by itself, so a fixed pause is
either too short or too long):
- {"stage": "MPM_MQ_Quest", "done": 35, "wait": 120} waits up to "wait" seconds (default 30) until the
  quest's stage 35 is done. "is": false checks it stays not done for all of "wait" (default: one look).
  A quest is its editor ID, a form ID or an alias from "forms".
- {"scene": "MPM_MQ_DuskScene", "plays": false, "actions": [1, 2, 3], "wait": 300} waits until the
  scene is (true) or isn't (false) playing and the actions (their numbers in the CK) are done; either of
  "plays" and "actions", or both. A scene that doesn't get there says which actions are done, the stage
  and what was said meanwhile: that is how B5's stall (Luna sitting, 8 Dec) was found.
- {"listen": true} starts writing down every subtitle shown, from then to the end of the test (also
  while other steps run: Luna and Solvig say their lines while the player walks up, B6, 8 Dec). They
  are kept as heard.txt with the test's results. A second "listen" starts anew for the "heard" after it.
- {"heard": "Mother wrote down", "wait": 30} passes once that was said since "listen" (case and spaces
  don't count); it waits up to "wait" seconds (default 15) for it. "said": false: it mustn't be said
  within "wait" (default: what was heard so far).
- {"activate": "{luna}"} goes to someone and activates them once as the player (Papyrus Activate, which
  works where DevBench's E key didn't, 7 Dec); "go": false activates from where the player stands.
  Unlike "talk" and "greet" it doesn't wait for a menu or a line: use "heard", "stage" or "scene" after it.

Snapshots (14 Dec, mpm/snapshot.py): {"snapshot": "before", "quests": {"MPM_MQ_Quest": [10, 20, 58]}} reads
our quests' stages, objectives and aliases, the player's items and magic effects (it only reads, and fails
while the game loads); {"snapshot": "after", "since": "before", "changes": ["stage 58 set", "stage 58 done"],
"only": true} reads them again and checks what changed. Both are kept with the test's results. A quest is
its editor ID, a form ID or an alias from "forms" (also as the key: "quests": {"{quest}": [10, 20]}).

The player dying, and the clock going back (18 Dec, Watch): after each step the kit reads the game clock
(GameDaysPassed) and whether the player is dead. When the player died, or the clock went back (the game
quietly loaded an older autosave after a death, as in E3's night test), the test stops and fails with
"the player died; the game loaded an older autosave (at day 6.88; ...)", never with what a step read from
the older game. A save the test loads on purpose (its test save, or a "game" "load" step) is not that, nor
a step that sets the clock itself ("set gamehour to 17.5": sets_clock).

Safety: it runs only when MO2 has the Mod Dev profile open and a save is loaded. It never
saves the game or deletes a save (recipes that would are refused), and changes no files except
its own results; the files a mod's "test_files" lists are put back afterwards (mpm/testfiles.py). Afterwards it reads what the Papyrus log gained during the tests and counts
the errors from our mods.
"""
import contextlib
import http.client
import json
import math
import ntpath
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request

from . import alias_forms, config, mo2live, mo2sync, papyrus_log, snapshot
from .build import RECIPE      # mod.json: the tests are in it too

DEFAULT_URL = config.DEFAULT_DEVBENCH
SCREENSHOT_WAIT = 8.0       # seconds to wait for the game to write a screenshot
FAILED_PICTURE_WAIT = 5.0   # the same for the picture of a failed test: nobody asked for it, so not as long
FAILED_PICTURE = "as it failed"     # its name in the test's results
SAVE_LOAD_SECONDS = 120.0   # how long a test save may take to load
LOAD_BEGIN_SECONDS = 60.0   # how long the game may take to begin loading it, after it was asked
BOX_SECONDS = 10.0          # how long a message box may be open without a text: it has none as it opens or closes
LOAD_POLL = 0.5             # seconds between two looks at a save that loads
FROZEN_LOOK = 20.0          # seconds the frame counter must stand still for a game to count as frozen (a long
                            # loading screen may hold it for some seconds)
# After each load: no autosave of the game's own during a test. Someone who dies then can't bring back an
# older game quietly, and nothing is written in the middle of a step. Live only: Skyrim.ini isn't changed.
NO_AUTOSAVES = ('setini "bDisableAutoSave:SaveGame" 1', 'setini "bAllowScriptedAutosave:SaveGame" 0')
SAVE_WRITE_WAIT = 60.0      # how long a new test save may take to appear on disk
SAVE_NAME = re.compile(r"^MPM_[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
SAVE_RECIPE_KEYS = {"from", "note", "steps"}
IMAGES = (".png", ".bmp", ".jpg", ".jpeg", ".dds")
COMPARE = re.compile(r"^\s*(>=|<=|==|!=|>|<)\s*(-?\d+(?:\.\d+)?)\s*$")
FORM = re.compile(r"\{(\w+)\}")
NEVER = {("game", "save"), ("game", "delete"), ("recordings", "delete")}
SAVE_COMMANDS = {"save", "savegame", "qs", "quicksave", "autosave"}
KINDS = ("tool", "screenshot", "talk", "topic", "pick", "bye", "greet", "time", "where",
         "stage", "scene", "listen", "heard", "activate", "snapshot")

# the dialogue menu, as SKSE's UI functions see it
DIALOGUE = "Dialogue Menu"
TOPICS = "_root.DialogueMenu_mc.TopicListHolder.List_mc"
STATE = "_root.DialogueMenu_mc.eMenuState"     # 1: the topic list is shown
LIST_SHOWN = 1
# What someone says shows in the HUD's subtitle, "Solvig: You came...", also while the dialogue menu is
# open (Jonna, 7 Dec; the dialogue menu's own SubtitleText stayed blank). The game's subtitle settings
# must be on.
HUD = "HUD Menu"
HUD_SUBTITLE = "_root.HUDMovieBaseInstance.SubtitleText.text"
GREET_KEYS = {"greet", "says", "said"}
OWNER = "mpm-test"          # DevBench's owner for the keys we press
TALK_WAIT = 15.0            # seconds for the dialogue to open and show its topics
ACTIVATE_WAIT = 4.0         # seconds before asking someone again to talk
# Seconds for a picked line to end. A short line returns as soon as it ends; Luna's three-response
# book line took about 20 s (6 Dec), and a goodbye before its end skips its "then:" stage (its fragment
# then runs late, in the next test).
LINE_WAIT = 60.0
GREET_WAIT = 15.0           # seconds to listen for a greeting
LIST_WAIT = 2.0             # seconds for a list that is shown to have its topics
PICK_WAIT = 2.0             # seconds for the menu to take a pick (leave its topic list)
PICK_TRIES = 3
MENU_POLL = 0.1
KEY_PAUSE = 0.25            # after each arrow key, for the menu to move
MOVE_PAUSE = 1.5            # after going to someone, for the game to place the player
# A player.moveto puts the player INSIDE the person, where no real player can stand. Seen in the game on
# 24 Dec 2026: someone who greets the player from there often doesn't open a dialogue any more (9 of 54
# tries), until the player has been away for some seconds; from beside them it opened every time (63 of 63).
BESIDE = ((70, -90), (100, 0), (-100, 0), (0, 100), (-70, 90), (0, -100))     # places to try, east and north
BESIDE_PAUSE = 0.6          # for the player to fall, when there is no floor
LOOK_PAUSE = 0.3            # for the player to have turned, before asking whether they see the person
SAME_FLOOR = 45.0           # units up or down
ARMS_LENGTH = (45.0, 170.0)     # units between them: the game can push the player a little
ALIVE_WAIT = 5.0            # seconds for the one look that tells a dead game from one slow call

# closing the menus a test left open, when it ends
LEFT_OPEN_TRIES = 3             # how often a menu is asked to close
LEFT_OPEN_WAIT = 2.0            # seconds each time for it to close
MESSAGE_BOX = "MessageBoxMenu"      # one of the game's questions: never closed, only answered (load_save)
# Never a test's to close: at the main menu no save is loaded, a loading screen ends by itself, and the
# rest is on screen with the game going on.
NEVER_CLOSED = {"Main Menu", "Loading Menu", "Mist Menu", "Fader Menu", "Cursor Menu", HUD}

# Menus the kit closes just before it loads a test save (9 Dec): a save loaded on top of an open
# conversation broke every force-greet until the game was restarted, and a Tutorial Menu popup pauses the
# game. Only these two: the main menu, the pause menu and a message box are not the kit's to close.
TUTORIAL = "Tutorial Menu"
CLOSE_BEFORE_LOAD = (DIALOGUE, TUTORIAL)
LOAD_CLOSE_TRIES = 5        # how often it closes them before it gives up (someone may talk again at once)
LOAD_CLOSE_WAIT = 2.0       # seconds, after each close, for the menu to be gone

# time and place
CLOCK = re.compile(r"^\s*([01]?\d|2[0-3]):([0-5]\d)\s*$")
MOST_HOURS = 12             # time passes in waits of at most this many hours
TIME_SETTLE = 2.0           # seconds after a wait, for the game to catch up
# The game's Wait menu, pressed as a player does: T opens it at 1 hour, each Right adds an hour, Enter
# waits. Not DevBench's own `wait hours`: that froze the game while a script's game-time update was
# waiting (C8, 15 Dec), and the menu never did.
WAIT_MENU = "Sleep/Wait Menu"
WAIT_MENU_OPEN = 5.0        # seconds for the menu to open after T (it doesn't, with enemies near)
WAIT_SECONDS = 20.0         # seconds a wait may take, plus WAIT_SECONDS_PER_HOUR for each hour
WAIT_SECONDS_PER_HOUR = 5.0
READY_WAIT = 60.0           # seconds the readiness check asks again while DevBench answers 504 (the game hasn't drawn a frame yet)
READY_POLL = 2.0
LOOK_AGAIN = 15.0           # seconds a call that only reads is asked again while DevBench answers 504 ("busy just now")
NOT_ASKED_AGAIN = {"wait", "capture"}       # of those: one has a time limit of its own, the other may have taken its picture
WAKE_KEYS_WAIT = 5.0        # seconds for the Dialogue Menu to open, and to close, when wake_keys wakes the keys
WHERE_WAIT = 30.0           # seconds a "where" step waits, by default, for someone to get there
WHERE_POLL = 1.0
WHERE_KEYS = {"where", "cell", "near", "within", "sitting", "asleep", "wait"}

# waiting for the game
WAIT_POLL = 1.0             # seconds between looks in a "stage" or "scene" step
LISTEN_POLL = 0.25          # seconds between looks at the subtitle while listening (a silent line shows ~0.5 s)
LONGEST_WAIT = 25000        # milliseconds: more than this DevBench refuses in one "wait"
STAGE_WAIT = 30.0           # a "stage" step's default "wait"
HEARD_WAIT = 15.0           # a "heard" step's default "wait"
STAGE_KEYS = {"stage", "done", "is", "wait"}
SCENE_KEYS = {"scene", "plays", "actions", "wait"}
HEARD_KEYS = {"heard", "said", "wait"}
ACTIVATE_KEYS = {"activate", "go"}
SITTING, ASLEEP = 3, 3      # Actor.GetSitState / GetSleepState: 3 = sitting / sleeping
LOADING_MENU = "Loading Menu"
MOVE_WAIT = 60.0            # seconds for the loading screen to end after a MoveTo of the player that DevBench gave up on
MOVE_SETTLE = 5.0           # seconds without a loading screen in which the player must turn out to be there
MOVE_POLL = 0.5
MOVE_NEAR = 500             # units: how much the distance may differ from the asked one (the ground, a target that walks)
ELSEWHERE = 1e30            # GetDistance to a reference in another cell: the largest float (3.4e38)


class Refused(mo2sync.Refused):
    pass


class Failed(Exception):
    """code: the HTTP code DevBench answered with, when it answered with an error (DevBench.tool)."""
    code = None


class Gone(Failed):
    """The game answered earlier in this run and then stopped answering: it may have crashed. The test
    it happens in fails, and the tests after it aren't tried (run_test)."""


class Reloaded(Failed):
    """The player died, or the game clock went back (the game loaded an older autosave): the test stops (Watch)."""


class Busy(Exception):
    """The game stayed busy for the safety gate's whole wait, so the call wasn't sent (mpm/gate.py). In a test
    it fails that test (run_test); anywhere else it ends the command with exit code 3.
    frozen: its frames stood still all that time, so waiting longer won't help."""
    frozen = False


def timed_out(error) -> bool:
    """Did this call run out of time (somebody is there, but didn't answer: a frozen game), rather than
    find nobody at DevBench's address (a game that has closed)? urllib wraps some errors: then it's the
    error's "reason" that says."""
    return isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError)


# --- DevBench ----------------------------------------------------------------------------------------
class DevBench:
    """gate: a gate.Gate that each call which acts on the game passes first (mpm test, test-save).
    answered: True once the game has answered a call of this run. From then on, a call that gets no
    answer means the game stopped (Gone, a failed test), not that it was never started (a refused run).
    gone: why, once the game has stopped answering, or froze; after that no call is sent any more.
    busy: why the last test ended, when the game was too busy to go on with it (run_test).
    did: how many saves were loaded and steps done in this run's tests (run_test).
    switched: the console's switches a failed test may have left the other way (switches_as_usual).
    off: what the tests switched off in the world and not on again (remember_what_is_off).
    again: how many seconds a call that only reads is asked again while DevBench answers 504 (default
    LOOK_AGAIN; 0 for a client that asks again by itself, or must be quick)."""

    def __init__(self, url: str, timeout: float = 120, gate=None, again: float = None):
        self.url, self.timeout, self.gate, self.again = url.rstrip("/"), timeout, gate, again
        self.answered = False
        self.gone = self.busy = ""
        self.did = 0
        self.switched = set()
        self.off = set()

    def _ask(self, method: str, path: str, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    self.answered = True
                    return r.status, json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                self.answered = True        # an error is an answer too: DevBench is there
                try:
                    text = e.read().decode("utf-8", "replace")
                finally:
                    e.close()
                try:
                    answer = json.loads(text)
                except ValueError:
                    answer = {"error": text}
                return e.code, answer
        except (http.client.HTTPException, ValueError) as e:
            # half an answer: the game crashed while DevBench was sending it. The same as no answer.
            raise ConnectionError(f"the answer was cut off ({type(e).__name__})") from None

    def health(self) -> dict:
        try:
            code, answer = self._ask("GET", "/api/health")
        except OSError:
            code, answer = 0, {}
        if code != 200:
            raise Refused(f"the game isn't running with DevBench ({self.url} doesn't answer). "
                          "Start the game from MO2 (Mod Dev profile) and load a save.")
        return answer

    def events(self, since: int = 0):
        """(the newest event's number, the events after number `since`) from DevBench's list of what happened in
        the game (GET /api/events: each {"seq", "topic", "data"}; seen on 5 Dec), or None when it can't say (an
        older DevBench). Like /api/health it needs no turn of the game's own main thread."""
        try:
            code, answer = self._ask("GET", f"/api/events?since={since}")
        except OSError:
            return None
        listed = answer.get("events") if code == 200 and isinstance(answer, dict) else None
        if not isinstance(listed, list):
            return None
        new = [e for e in listed if isinstance(e, dict) and isinstance(e.get("seq"), int) and e["seq"] > since]
        head = answer.get("headSeq")
        return max([since, *(e["seq"] for e in new), *([head] if isinstance(head, int) else [])]), new

    def _alive(self) -> bool:
        """One quick look: does DevBench still answer at all? (/api/health needs no turn of the game's
        own main thread, so it answers even while the game is busy.)"""
        try:
            DevBench(self.url, timeout=min(self.timeout, ALIVE_WAIT))._ask("GET", "/api/health")
        except OSError:
            return False
        return True

    def _no_answer(self, what: str, error) -> Failed:
        """The error to raise for a call that got no answer, in a run where the game answered before.
        Gone when DevBench doesn't answer a quick look either; else only this one call failed."""
        late = timed_out(error)
        if self._alive():
            how = f"within {self.timeout:g} s" if late else f"({error})"
            return Failed(f"{what} got no answer {how}, though the game still answers")
        if late:
            self.gone = (f"the game stopped answering: it may have crashed, or be frozen "
                         f"(no answer from {self.url} within {self.timeout:g} s)")
        else:
            self.gone = f"the game stopped answering: it may have crashed (nothing answers at {self.url} any more)"
        return Gone(self.gone)

    def tool(self, name: str, options: dict) -> dict:
        """One of DevBench's tools: its answer. Failed when it answers with an error. A call that only reads is
        asked again when the game's main thread was busy just now (504: a loading screen, a stutter); one that
        acts is never sent twice, as it may still be carried out after its 504."""
        from .gate import acts      # here, not at the top: gate.py itself needs this module
        again = 0 if name in NOT_ASKED_AGAIN or acts(name, options) else LOOK_AGAIN if self.again is None else self.again
        end = time.monotonic() + again
        while True:
            try:
                return self._tool(name, options)
            except Failed as e:
                if e.code != 504 or time.monotonic() >= end:
                    raise
            time.sleep(WAIT_POLL)

    def _tool(self, name: str, options: dict) -> dict:
        if self.gone:               # it stopped answering earlier in this run: don't wait for it again
            raise Gone(self.gone)
        if self.gate is not None:
            try:
                self.gate.before(self, name, options)
            except mo2sync.Refused as e:    # the gate's NotRunning: DevBench didn't answer its look at the game
                if not self.answered:
                    raise                   # and never did in this run: the game isn't running (exit code 2)
                raise self._no_answer("the safety gate's look at the game", getattr(e, "error", None)) from None
        try:
            code, answer = self._ask("POST", f"/api/tool/{name}", options)
        except OSError as e:
            if not self.answered:
                raise Failed(f"DevBench stopped answering ({e}): did the game close?")
            raise self._no_answer(name, e) from None
        if code != 200:
            why = answer.get("error") or answer.get("reason") or json.dumps(answer)[:300]
            error = Failed(f"{name} answered {code}: {why}")
            error.code = code
            raise error
        return answer


# --- the tests in mod.json ---------------------------------------------------------------------------
def _bad(why: str):
    raise Refused(f"{RECIPE}: {why}")


def _strings_in(value):
    """Every text in a value from mod.json. A dict's keys too: a snapshot step names its quests as the keys
    of "quests" ({"{quest}": [10, 20]})."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _strings_in(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings_in(v)


def _names_used(step: dict) -> list:
    """The {names} a step uses, each once, in the order written: in a "tool" step's "args", in who or what a
    step is about ("talk", "greet", "where", "near", "stage", "scene", "activate"), and in a snapshot step's
    "quests" and "changes". These are the places run_test fills them in."""
    named = [step[k] for k in ("talk", "greet", "where", "near", "stage", "scene", "activate")
             if isinstance(step.get(k), str)]
    snapshot_texts = [*_strings_in(step.get("quests", {})), *_strings_in(step.get("changes", []))] \
        if "snapshot" in step else []
    names = []
    for text in [*_strings_in(step.get("args", {})), *named, *snapshot_texts]:
        names += [name for name in FORM.findall(text) if name not in names]
    return names


def _is_load(tool: str, options: dict) -> bool:
    return tool == "game" and str(options.get("action")).lower() == "load"


def _check_step(test: str, step) -> None:
    kinds = [k for k in KINDS if isinstance(step, dict) and k in step]
    if len(kinds) != 1:
        _bad(f"test '{test}': every step is one of " + ", ".join(f'"{k}"' for k in KINDS) +
             " (\"tool\" runs a DevBench tool, \"screenshot\" takes a picture; \"time\" and \"where\" check someone's day; the others are for dialogue)")
    kind = kinds[0]
    if kind in ("talk", "pick", "topic"):
        if not isinstance(step[kind], str) or not step[kind].strip():
            _bad(f"test '{test}': \"{kind}\" needs " + ("someone to talk to" if kind == "talk" else "the topic's text"))
        if kind == "topic" and not isinstance(step.get("offered"), bool):
            _bad(f"test '{test}': a \"topic\" step says \"offered\": true or false")
        return
    if kind == "greet":
        unknown = sorted(set(step) - GREET_KEYS)
        if unknown:
            _bad(f"test '{test}': a \"greet\" step doesn't know " + ", ".join(f'"{k}"' for k in unknown) +
                 "; it has \"says\" and \"said\"")
        if not isinstance(step["greet"], str) or not step["greet"].strip():
            _bad(f"test '{test}': \"greet\" needs someone to talk to")
        if not isinstance(step.get("says"), str) or not step["says"].strip():
            _bad(f"test '{test}': a \"greet\" step says what they should say, like \"says\": \"You came.\"")
        if "said" in step and not isinstance(step["said"], bool):
            _bad(f"test '{test}': \"said\" is true or false (false: they must not say it)")
        return
    if kind == "time":
        if not isinstance(step["time"], str) or not CLOCK.match(step["time"]):
            _bad(f"test '{test}': \"time\" is the hour to pass time to, like \"19:00\"")
        if CLOCK.match(step["time"]).group(2) != "00":
            _bad(f"test '{test}': time passes in whole hours, like the game's Wait: \"19:00\", not \"{step['time']}\"")
        return
    if kind == "where":
        _check_where(test, step)
        return
    if kind in ("stage", "scene", "listen", "heard", "activate"):
        _check_waiting(test, kind, step)
        return
    if kind == "snapshot":
        snapshot.check_step(test, step, _bad)
        return
    if kind == "bye":
        if step["bye"] is not True:
            _bad(f"test '{test}': \"bye\" is true (it closes the dialogue)")
        return
    if "screenshot" in step:
        if not isinstance(step["screenshot"], str) or not step["screenshot"].strip() or re.search(r'[\\/:*?"<>|]', step["screenshot"]):
            _bad(f"test '{test}': a screenshot needs a plain name, like \"moths\"")
        if step["screenshot"].strip().lower() == FAILED_PICTURE:
            _bad(f"test '{test}': \"{FAILED_PICTURE}\" is the name of a failed test's own picture: give this one another")
        return
    tool, args = step["tool"], step.get("args", {})
    if not isinstance(tool, str) or not isinstance(args, dict):
        _bad(f"test '{test}': \"tool\" is a name and \"args\" its options, like {{\"tool\": \"wait\", \"args\": {{\"hours\": 3}}}}")
    if (tool, str(args.get("action", "")).lower()) in NEVER:
        _bad(f"test '{test}': {tool} {args.get('action')} isn't allowed: tests never save or delete")
    if _is_load(tool, args) and not str(args.get("name") or "").strip():
        _bad(f"test '{test}': a step that loads a save needs the save's \"name\"")
    if tool == "console":
        words = str(args.get("command", "")).split()
        if words and words[0].lower() in SAVE_COMMANDS:
            _bad(f"test '{test}': the console command '{args['command']}' isn't allowed: tests never save")
    expect = step.get("expect", {})
    if not isinstance(expect, dict):
        _bad(f"test '{test}': \"expect\" is a list of what to check, like {{\"count\": \">=1\"}}")
    for path, want in expect.items():
        if isinstance(want, str) and want.strip()[:1] in "<>=!~" and want.strip() and not COMPARE.match(want):
            _bad(f"test '{test}': can't compare with {want!r}; use >=, <=, ==, !=, > or < and a number")


def _check_where(test: str, step: dict) -> None:
    def number(key):
        value = step.get(key)
        return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0
    if not isinstance(step["where"], str) or not step["where"].strip():
        _bad(f"test '{test}': \"where\" needs someone: a form ID, an alias from \"forms\", or a reference's editor ID")
    unknown = sorted(set(step) - WHERE_KEYS)
    if unknown:
        _bad(f"test '{test}': a \"where\" step doesn't know " + ", ".join(f'"{k}"' for k in unknown) +
             "; it has \"cell\", \"near\" with \"within\", \"sitting\", \"asleep\" and \"wait\"")
    if not any(k in step for k in ("cell", "near", "sitting", "asleep")):
        _bad(f"test '{test}': a \"where\" step says what to check: \"cell\", \"near\" (with \"within\"), "
             "\"sitting\" or \"asleep\"")
    if "cell" in step and (not isinstance(step["cell"], str) or not step["cell"].strip()):
        _bad(f"test '{test}': \"cell\" is the cell's editor ID")
    if ("near" in step) != ("within" in step):
        _bad(f"test '{test}': \"near\" (a reference) and \"within\" (how many units from it) go together")
    if "near" in step and (not isinstance(step["near"], str) or not step["near"].strip()):
        _bad(f"test '{test}': \"near\" is a reference: a form ID, an alias from \"forms\", or an editor ID")
    if "within" in step and not number("within"):
        _bad(f"test '{test}': \"within\" is a distance in game units, like 200")
    for key in ("sitting", "asleep"):
        if key in step and not isinstance(step[key], bool):
            _bad(f"test '{test}': \"{key}\" is true or false")
    if "wait" in step and not number("wait"):
        _bad(f"test '{test}': \"wait\" is how many seconds to wait for them to get there, like 60")


def _check_waiting(test: str, kind: str, step: dict) -> None:
    """The steps that wait for the game: stage, scene, listen, heard, activate."""
    def seconds_ok():
        w = step.get("wait", 0)
        return isinstance(w, (int, float)) and not isinstance(w, bool) and w >= 0
    def known(keys, says):
        unknown = sorted(set(step) - keys)
        if unknown:
            _bad(f"test '{test}': a \"{kind}\" step doesn't know " + ", ".join(f'"{k}"' for k in unknown) + f"; it has {says}")
    def named(what):
        if not isinstance(step[kind], str) or not step[kind].strip():
            _bad(f"test '{test}': \"{kind}\" needs {what}")
    if not seconds_ok():
        _bad(f"test '{test}': \"wait\" is how many seconds to wait, like 60")
    if kind == "listen":
        known({"listen"}, '"listen": true only')
        if step["listen"] is not True:
            _bad(f"test '{test}': \"listen\" is true (it writes down what is said from then on)")
    elif kind == "stage":
        known(STAGE_KEYS, '"done", "is" and "wait"')
        named("a quest: its editor ID, a form ID or an alias from \"forms\"")
        done = step.get("done")
        if not isinstance(done, int) or isinstance(done, bool) or done < 0:
            _bad(f"test '{test}': a \"stage\" step says which stage, like \"done\": 35")
        if "is" in step and not isinstance(step["is"], bool):
            _bad(f"test '{test}': \"is\" is true or false (false: the stage must not be done)")
    elif kind == "scene":
        known(SCENE_KEYS, '"plays", "actions" and "wait"')
        named("a scene: its editor ID, a form ID or an alias from \"forms\"")
        if "plays" not in step and "actions" not in step:
            _bad(f"test '{test}': a \"scene\" step says \"plays\" (true or false), \"actions\" (a list), or both")
        if "plays" in step and not isinstance(step["plays"], bool):
            _bad(f"test '{test}': \"plays\" is true or false")
        acts = step.get("actions", [1])
        if not isinstance(acts, list) or not acts or not all(isinstance(a, int) and not isinstance(a, bool) and a >= 1 for a in acts):
            _bad(f"test '{test}': \"actions\" is a list of the scene's action numbers, from 1, like [1, 2, 3]")
    elif kind == "heard":
        known(HEARD_KEYS, '"said" and "wait"')
        named("the words to listen for, like \"She's gone\"")
        if "said" in step and not isinstance(step["said"], bool):
            _bad(f"test '{test}': \"said\" is true or false (false: it mustn't be said)")
    elif kind == "activate":
        known(ACTIVATE_KEYS, '"go"')
        named("someone: a form ID, an alias from \"forms\", or a reference's editor ID")
        if "go" in step and not isinstance(step["go"], bool):
            _bad(f"test '{test}': \"go\" is true or false (false: activate from where the player stands)")


def _check_test_steps(test: str, steps: list) -> None:
    """Every step of one test, and their order: "heard" only after "listen"."""
    listening = False
    for step in steps:
        _check_step(test, step)
        if "listen" in step:
            listening = True
        if "heard" in step and not listening:
            _bad(f"test '{test}': a \"heard\" step needs a \"listen\" step before it (from where to listen)")
    snapshot.check_order(test, steps, _bad)


def load_tests(folder: str) -> list:
    path = os.path.join(folder, RECIPE)
    if not os.path.isfile(path):
        raise Refused(f"{os.path.basename(folder)} has no {RECIPE}, so it has no tests. See mpm/ingame.py for how to write them.")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except ValueError as e:
        _bad(f"isn't valid JSON ({e})")
    tests = data.get("tests", []) if isinstance(data, dict) else None
    if isinstance(data, dict) and "dialogue" in data:
        if not isinstance(tests, list):
            _bad("\"tests\" is a list of tests, each with a \"name\" and \"steps\"")
        tests = tests + _dialogue_tests(folder, data["dialogue"])
    switch = data.get("stage_tests", True) if isinstance(data, dict) else True
    if not isinstance(switch, bool):
        _bad("\"stage_tests\" is true or false (false: no tests made from dialogue/stages.md, for a quest "
             "built in the Creation Kit whose stages.md is only its draft)")
    if isinstance(tests, list) and switch:
        tests = tests + _stage_tests(folder)
    if not isinstance(tests, list) or not tests:
        _bad("has no \"tests\" yet: a list of tests, each with a \"name\" and \"steps\"")
    save = data.get("test_save") if isinstance(data, dict) else None
    if save is not None and (not isinstance(save, str) or not save.strip()):
        _bad("\"test_save\" is the name of a save in the Mod Dev profile, like \"Save9_00000000_1_...\"")
    names = set()
    text_quests = None      # the quests in the mod's Spriggit text: read once, and only when a form asks for an alias
    for test in tests:
        if not isinstance(test, dict) or not isinstance(test.get("name"), str) or not test["name"]:
            _bad("every test needs a \"name\"")
        name = test["name"]
        if name in names:
            _bad(f"two tests are called '{name}'")
        names.add(name)
        if "save" in test and (not isinstance(test["save"], str) or not test["save"].strip()):
            _bad(f"test '{name}': \"save\" is the name of a save in the Mod Dev profile to start from, like \"MPM_C-Glade\"")
        if save and isinstance(test, dict):
            test.setdefault("save", save)
        if not isinstance(test.get("steps"), list):
            _bad(f"test '{name}' needs \"steps\": a list")
        forms = test.get("forms", {})
        # a form is [plugin, object ID], or who fills a quest alias: {"alias": ..., "quest": ...} (mpm/alias_forms.py)
        by_alias = alias_forms.asked(forms) if isinstance(forms, dict) else {}
        fixed = [v for v in forms.values() if not isinstance(v, dict)] if isinstance(forms, dict) else [None]
        if not all(isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) for x in v) for v in fixed):
            _bad(f"test '{name}': each form is [plugin, object ID], like [\"Moth Priest - Duskwing Moth.esp\", \"0x804\"], "
                 f"or who fills a quest alias, like {alias_forms.EXAMPLE}")
        for plugin, object_id in fixed:
            try:
                int(object_id, 16)
            except ValueError:
                _bad(f"test '{name}': {object_id!r} isn't an object ID like \"0x804\"")
        if by_alias:
            if text_quests is None:
                text_quests = alias_forms.quests_in_text(folder)
            alias_forms.check(name, forms, text_quests, _bad)
        _check_test_steps(name, test["steps"])
        for step in test["steps"]:
            for alias in _names_used(step):
                if alias not in forms:
                    _bad(f"test '{name}': {{{alias}}} isn't one of its \"forms\"")
    return tests


def load_test_saves(folder: str) -> dict:
    """The test saves a mod's mod.json lists to make ("test_saves"), checked: {name: recipe}, each
    recipe with its "from" (default: the mod's "test_save"), "note" and "steps"."""
    path = os.path.join(folder, RECIPE)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError:
        raise Refused(f"{os.path.basename(folder)} has no {RECIPE}") from None
    except ValueError as e:
        _bad(f"isn't valid JSON ({e})")
    saves = data.get("test_saves", {}) if isinstance(data, dict) else None
    if not isinstance(saves, dict):
        _bad("\"test_saves\" is {\"MPM_<name>\": {\"from\": ..., \"note\": ..., \"steps\": [...]}}")
    out = {}
    for name, recipe in saves.items():
        if not SAVE_NAME.match(name):
            _bad(f"the test save name {name!r} must be MPM_ and then letters, digits, - or _ (like \"MPM_C-Glade\"), "
                 "so it never meets the game's own Save, Quicksave and Autosave slots")
        if not isinstance(recipe, dict) or set(recipe) - SAVE_RECIPE_KEYS or not isinstance(recipe.get("steps"), list):
            _bad(f"test save {name}: it has \"steps\" (a list, as a test's), and may have \"from\" and \"note\"")
        start = recipe.get("from", data.get("test_save"))
        if not isinstance(start, str) or not start.strip():
            _bad(f"test save {name}: \"from\" names the save to start from (or the mod has a \"test_save\")")
        if "note" in recipe and not isinstance(recipe["note"], str):
            _bad(f"test save {name}: \"note\" is text: what the save is for")
        _check_test_steps(f"test save {name}", recipe["steps"])
        out[name] = {"from": start, "note": recipe.get("note", ""), "steps": recipe["steps"]}
    return out


def _dialogue_tests(folder: str, settings) -> list:
    """The tests made from the mod's dialogue text (mpm/dialogue_tests.py)."""
    from . import dialogue, dialogue_tests     # here, so mpm test without dialogue needn't read it
    speakers = settings.get("speakers") if isinstance(settings, dict) else None
    if not isinstance(speakers, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in speakers.items()):
        _bad("\"dialogue\" is {\"speakers\": {\"<name in the text>\": \"<where they stand>\"}}, "
             "like {\"speakers\": {\"Jonna\": \"01AA62:Skyrim.esm\"}}")
    text_dir = os.path.join(folder, "dialogue")
    found, problems = dialogue.check_folder(text_dir) if os.path.isdir(text_dir) else ([], [])
    errors = [p for p in problems if p.level == "error"]
    if errors:
        _bad(f"the dialogue text has {len(errors)} problem(s): run mpm dialogue check first")
    if not found:
        _bad(f"\"dialogue\" is set, but there's no dialogue text in {text_dir}")
    try:
        tests, notes = dialogue_tests.make(found, speakers)
    except ValueError as e:
        _bad(str(e))
    for note in notes:
        print(f"  note: {note}")
    return tests


def _stage_tests(folder: str) -> list:
    """The tests made from the mod's stage tables (dialogue/stages.md; mpm/dialogue_tests.py)."""
    text_dir = os.path.join(folder, "dialogue")
    if not os.path.isdir(text_dir):
        return []
    from . import dialogue_tests, stages
    quests, problems = stages.check_folder(text_dir)
    errors = [p for p in problems if p.level == "error"]
    if errors:
        _bad(f"the stage tables have {len(errors)} problem(s): run mpm dialogue check first")
    return dialogue_tests.stage_tests(quests)


# --- checking answers ----------------------------------------------------------------------------------
def _get(value, path: str):
    for part in path.split("."):
        if isinstance(value, list) and part.lstrip("-").isdigit() and -len(value) <= int(part) < len(value):
            value = value[int(part)]
        elif isinstance(value, dict) and part in value:
            value = value[part]
        else:
            raise KeyError(path)
    return value


def check(answer, path: str, want):
    """(passed, what to show) for one expectation."""
    try:
        got = _get(answer, path)
    except KeyError:
        return False, f"{path} is missing in the answer"
    m = COMPARE.match(want) if isinstance(want, str) else None
    if m:
        op, number = m.group(1), float(m.group(2))
        ok = isinstance(got, (int, float)) and not isinstance(got, bool) and {
            ">=": got >= number, "<=": got <= number, "==": got == number,
            "!=": got != number, ">": got > number, "<": got < number}[op]
        return ok, f"{path} = {got} ({want.strip()})"
    return got == want, f"{path} = {got!r}" + ("" if got == want else f" (wanted {want!r})")


def _fill(value, forms: dict):
    """value with each {alias} replaced by its form ID from forms. In a dict the keys are filled too: a
    snapshot step names its quests as the keys of "quests"."""
    if isinstance(value, str):
        return FORM.sub(lambda m: forms[m.group(1)], value)
    if isinstance(value, dict):
        return {_fill(k, forms): _fill(v, forms) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, forms) for v in value]
    return value


def _bare(form_id: str) -> str:
    """A form ID as the console takes it and writes it: FF000123, not 0xFF000123 (see _go_to)."""
    return form_id[2:] if form_id.lower().startswith("0x") else form_id


def _options(step: dict, forms: dict) -> dict:
    """A "tool" step's options ("args") with each {name} filled in. A name becomes its form ID as DevBench
    and Papyrus take it (0xFF000123); in the "command" of a "console" step, as the console wants it (FF000123)."""
    args = step.get("args", {})
    options = _fill(args, forms)
    if step["tool"] == "console" and isinstance(args.get("command"), str):
        options["command"] = _fill(args["command"], {name: _bare(form) for name, form in forms.items()})
    return options


def _snapshot_step(step: dict, forms: dict, by_alias: dict) -> dict:
    """A "snapshot" step with each {name} filled in. In "changes", a name that is whoever fills an alias
    (by_alias) becomes their form ID as sqv writes it (FF000123): the snapshot's alias lines are sqv's own
    words, so "{sword}" finds a change that names that person. The other names stay 0x...: a quest's
    changes are named the way the step's "quests" names it."""
    filled = _fill(step, forms)
    if "changes" in step:
        as_written = {name: _bare(form) if name in by_alias else form for name, form in forms.items()}
        filled["changes"] = _fill(step["changes"], as_written)
    return filled


# --- screenshots -----------------------------------------------------------------------------------------
def screenshot_dir(cfg, m) -> str:
    """Where the game writes screenshots: "screenshots" in mpm.local.json, else sScreenShotBaseName
    in the Mod Dev profile's Skyrim.ini, else the game folder."""
    if cfg.screenshots:
        return cfg.screenshots
    ini = os.path.join(m.instance_dir, "profiles", mo2sync.PROFILE, "Skyrim.ini") if m else ""
    if ini and os.path.isfile(ini):
        with open(ini, encoding="utf-8", errors="replace") as f:
            for line in f:
                key, _, value = line.partition("=")
                if key.strip().lower() == "sscreenshotbasename" and ntpath.dirname(value.strip()):
                    return ntpath.dirname(value.strip())
    return cfg.game_dir


def _images(folder: str) -> dict:
    found = {}
    if folder and os.path.isdir(folder):
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if name.lower().endswith(IMAGES) and os.path.isfile(path):
                found[path] = os.path.getmtime(path)
    return found


def screenshot(db: DevBench, folder: str, keep_as: str, wait: float | None = None) -> str:
    """A picture of the game, kept as keep_as + its ending. wait: seconds until it must be there (default
    SCREENSHOT_WAIT)."""
    before = _images(folder)
    try:
        answer = db.tool("capture", {"allowNative": True, "checkpointId": os.path.basename(keep_as),
                                     "timeoutMs": 3000})
    except Failed:
        answer = {}         # DevBench looks only in the game folder and may not see it: look ourselves
    made = answer.get("path") if isinstance(answer, dict) else None
    deadline = time.time() + (SCREENSHOT_WAIT if wait is None else wait)
    while not (made and os.path.isfile(made)):
        new = [p for p, t in _images(folder).items() if before.get(p) != t]
        if new:
            made = max(new, key=os.path.getmtime)
            time.sleep(0.3)         # let the game finish writing it
            break
        if time.time() > deadline:
            raise Failed(f"no screenshot appeared in {folder} (\"screenshots\" in mpm.local.json says where the game puts them)")
        time.sleep(0.2)
    target = keep_as + os.path.splitext(made)[1].lower()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copy2(made, target)
    return target


def picture_of_failure(db: DevBench, folder: str, out_dir: str, record) -> None:
    """What the player saw when the test failed: "as it failed.png" in its results. No picture is no
    second failure: the test has said why it failed, so nothing is said or raised here."""
    try:
        kept = screenshot(db, folder, os.path.join(out_dir, FAILED_PICTURE), FAILED_PICTURE_WAIT)
    except (Failed, Busy, OSError):
        if getattr(db, "gone", ""):     # the game stopped answering just now: that must be said somewhere
            print(f"  {db.gone}")
        return
    print(f"  as it failed -> {kept}")
    record.shot(kept)


# --- dialogue ----------------------------------------------------------------------------------------------
def _ui(db: DevBench, function: str, path: str, menu: str = DIALOGUE):
    answer = db.tool("papyrus", {"action": "call", "script": "UI", "function": function, "args": [menu, path]})
    return answer.get("returned")


def _dialogue_open(db: DevBench) -> bool:
    return DIALOGUE in (db.tool("menu", {"action": "list"}).get("openMenus") or [])


def _key(db: DevBench, key: str) -> None:
    db.tool("input", {"action": "tap", "device": "keyboard", "key": key, "owner": OWNER})


def topics(db: DevBench) -> list:
    """The topics the open dialogue offers, in the menu's order."""
    count = _ui(db, "GetInt", f"{TOPICS}.entryList.length") or 0
    return [_ui(db, "GetString", f"{TOPICS}.entryList.{i}.text") or "" for i in range(count)]


def _topics_once_shown(db: DevBench) -> list:
    """The topics offered, once the menu shows them: when somebody greets the player, the dialogue is open
    with an empty list while the first line is said (Jodanya, 25 Dec 2026). With no dialogue open it answers
    at once: nothing is offered."""
    if not _until(lambda: not _dialogue_open(db) or _ui(db, "GetInt", STATE) == LIST_SHOWN, LINE_WAIT):
        raise Failed(f"a dialogue is open, but it didn't show its topics in {LINE_WAIT:.0f} s")
    _until(lambda: not _dialogue_open(db) or topics(db), LIST_WAIT)
    return topics(db)


def _until(test, seconds: float) -> bool:
    deadline = time.time() + seconds
    while True:
        if test():
            return True
        if time.time() > deadline:
            return False
        time.sleep(MENU_POLL)


def bye(db: DevBench) -> None:
    if _dialogue_open(db):
        db.tool("menu", {"action": "close", "name": DIALOGUE})
        if not _until(lambda: not _dialogue_open(db), 5):
            raise Failed("the dialogue didn't close")


def _left_open(db: DevBench) -> tuple:
    """(the menus a test may close, whether a message box is open), from DevBench's menu list: the menus
    it names as blocking ("blockedBy", what the safety gate waits behind), and an open dialogue."""
    answer = db.tool("menu", {"action": "list"})
    if not isinstance(answer, dict):
        return [], False
    names = [b.get("name") for b in answer.get("blockedBy") or [] if isinstance(b, dict) and isinstance(b.get("name"), str)]
    if DIALOGUE in (answer.get("openMenus") or []) and DIALOGUE not in names:
        names.append(DIALOGUE)
    box = bool(answer.get("messageBoxOpen")) or MESSAGE_BOX in names
    return [n for n in names if n not in NEVER_CLOSED and n != MESSAGE_BOX], box


def _menus(names: list) -> str:
    """'the Book Menu', 'the Book Menu and BarterMenu', 'the Book Menu, ContainerMenu and BarterMenu'."""
    return "the " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])


def close_menus(db: DevBench) -> str:
    """Closes the menus a test left open (a book, a container, a shop, a conversation...), so the next
    test doesn't start behind one: its first call that acts would wait there for the safety gate's whole
    60 s and fail it. Each is asked up to LEFT_OPEN_TRIES times. Returns what to say; "" when none was open.
    It never closes the main menu or a loading screen. A message box is one of the game's questions, and
    closing it could answer it: while one is open nothing is closed, it and what is under it are left
    (load_save answers the questions it knows when the next test loads its save)."""
    asked = []
    names, box = _left_open(db)
    for _ in range(LEFT_OPEN_TRIES):
        if box or not names:
            break
        for name in names:
            db.tool("menu", {"action": "close", "name": name})
            if name not in asked:
                asked.append(name)
        _until(lambda: not _left_open(db)[0], LEFT_OPEN_WAIT)
        names, box = _left_open(db)
    said = []
    closed = [n for n in asked if n not in names]
    if closed:
        said.append(f"closed {_menus(closed)}, left open when the test ended")
    if box:
        said.append("a message box is open in the game: it was left alone" +
                    (f", and {_menus(names)} under it" if names else "") + " (answer it in the game)")
    elif names:
        said.append(f"couldn't close {_menus(names)} ({LEFT_OPEN_TRIES} tries): the next test may have to wait behind it")
    return "; ".join(said)


def _go_to(db: DevBench, ref: str) -> None:
    bye(db)
    target = _bare(ref)     # the console wants 0001AA62, not 0x0001AA62
    db.tool("console", {"command": f"player.moveto {target}", "capture": True})
    time.sleep(MOVE_PAUSE)


def _position(db: DevBench, ref: str) -> list:
    return [float(db.tool("papyrus", {"action": "call", "script": "ObjectReference", "function": f"GetPosition{axis}",
                                      "args": [], "self": {"form": ref}}).get("returned")) for axis in "XYZ"]


def _stand_beside(db: DevBench, ref: str) -> bool:
    """Next to `ref` on the same floor, looking at them: the first of the places in BESIDE that has a floor and
    from where the player sees them; else the first with a floor (somebody behind a counter, say). When no place
    has a floor, or the game doesn't say where they are, the player stands where player.moveto puts them, inside
    `ref`, and that is printed: a dialogue that doesn't open may come from it. Returns False then.
    Someone who has begun to talk by themselves is left alone: the player stays where they are."""
    def player(function: str, *args, script: str = "ObjectReference"):
        return db.tool("papyrus", {"action": "call", "script": script, "function": function,
                                   "args": list(args), "self": {"form": "0x14"}}).get("returned")

    def stand(east: float, north: float) -> bool:
        x, y, z = _position(db, ref)
        player("SetPosition", x + east, y + north, z + 10.0)
        time.sleep(BESIDE_PAUSE)
        here, there = _position(db, "0x14"), _position(db, ref)       # they may be walking
        if abs(here[2] - there[2]) > SAME_FLOOR or not ARMS_LENGTH[0] <= math.dist(here[:2], there[:2]) <= ARMS_LENGTH[1]:
            return False
        player("SetAngle", 0.0, 0.0, math.degrees(math.atan2(there[0] - here[0], there[1] - here[1])) % 360)
        time.sleep(LOOK_PAUSE)
        return True

    floors = []
    why = "no floor beside them"
    try:
        for place in BESIDE:
            if _dialogue_open(db):
                return False
            if stand(*place):
                if player("HasLOS", {"form": ref}, script="Actor") is not False:
                    return True
                floors.append(place)
        if floors and not _dialogue_open(db) and stand(*floors[0]):
            return True
    except (Failed, TypeError, ValueError):
        if getattr(db, "gone", ""):
            raise
        why = "the game doesn't say where they are"
    if not _dialogue_open(db):
        _go_to(db, ref)
        print(f"     (the player stands inside {ref}, as {why}: they may not open a dialogue from there)")
    return False


def _activate(db: DevBench, ref: str) -> None:
    db.tool("papyrus", {"action": "call", "script": "ObjectReference", "function": "Activate",
                        "self": {"form": ref}, "args": [{"form": "0x14"}, False]})


def talk(db: DevBench, ref: str, may_say_nothing: bool = False):
    """Goes to `ref` and opens the dialogue with them, as the player does. Returns the topics offered.
    Someone with nothing to say opens no dialogue at all (Luna, who has no vanilla topics, at a stage
    before her lines, 6 Dec): with may_say_nothing that returns None instead of failing."""
    _go_to(db, ref)
    _stand_beside(db, ref)
    # Just after a goodbye someone may still be finishing their farewell and not talk yet (seen in
    # the game on 5 Dec): ask again every ACTIVATE_WAIT seconds, for TALK_WAIT seconds in all.
    # The seconds count from when the first activation is through: it may wait at the safety gate (a long
    # load after the moveto), and that wait must not leave only one instant look for the dialogue.
    deadline = None
    while True:
        _activate(db, ref)
        if deadline is None:
            deadline = time.time() + TALK_WAIT
        if _until(lambda: _dialogue_open(db), min(ACTIVATE_WAIT, max(deadline - time.time(), 0))):
            break
        if time.time() >= deadline:
            if may_say_nothing:
                return None
            raise Failed(f"no dialogue opened with {ref} (is it someone who talks, and are they loaded?)")
        if _dialogue_open(db):      # it opened just now: asking again would wait at the safety gate
            break
    if not _until(lambda: _ui(db, "GetInt", STATE) == LIST_SHOWN, max(deadline - time.time(), ACTIVATE_WAIT)):
        raise Failed(f"the dialogue with {ref} opened, but never showed its topics")
    return topics(db)


def _plain(text: str) -> str:
    """A line as the test compares it: case and spaces don't count."""
    return " ".join((text or "").split()).lower()


def subtitle(db: DevBench) -> str:
    """What is shown as said right now, like "Solvig: You came." (blank when nothing is)."""
    text = _ui(db, "GetString", HUD_SUBTITLE, HUD)
    return text.strip() if isinstance(text, str) else ""


def greet(db: DevBench, ref: str, says: str, said: bool = True) -> str:
    """Goes to `ref`, talks to them as the player does and reads the subtitle for GREET_WAIT seconds.
    Someone with no topics opens no dialogue: they only say their greeting (Solvig, 7 Dec). Not every
    activation is answered, so it asks again every ACTIVATE_WAIT seconds until the line is heard.
    A line without a voice file shows for only half a second: give it a voice (a stand-in will do)."""
    _go_to(db, ref)
    _stand_beside(db, ref)
    heard = []
    # The GREET_WAIT seconds count from when the first activation is through: it may wait at the safety
    # gate (a long load after the moveto), and with "said": false one look after that would hear nothing.
    deadline = None
    asked = 0.0
    while deadline is None or time.time() < deadline:
        if time.time() - asked >= ACTIVATE_WAIT and not _dialogue_open(db):
            _activate(db, ref)
            asked = time.time()
        if deadline is None:        # also when a dialogue was open already and nothing was activated
            deadline = time.time() + GREET_WAIT
        text = subtitle(db)
        if text and text not in heard:
            heard.append(text)
        if said and any(_plain(says) in _plain(t) for t in heard):
            break
        time.sleep(MENU_POLL)
    found = any(_plain(says) in _plain(t) for t in heard)
    what = ("; heard: " + " / ".join(f"'{t}'" for t in heard)) if heard else "; heard nothing"
    if found != said:
        raise Failed(f"{ref} didn't say '{says}'{what}" if said else f"{ref} said '{says}', and shouldn't have")
    return f"{ref} " + ("said" if said else "didn't say") + f" '{says}'  ok"


def _offered(names: list) -> str:
    return "; offered: " + (", ".join(f"'{n}'" for n in names) if names else "nothing")


def pick(db: DevBench, prompt: str) -> None:
    """Chooses the topic `prompt` and waits for the line to end. Presses E only when the selected
    entry is that topic, so it never picks another one (that could rent a room or open a shop)."""
    names = _topics_once_shown(db)
    if prompt not in names:
        raise Failed(f"'{prompt}' isn't offered{_offered(names)}")
    want = names.index(prompt)
    for _ in range(len(names) + 2):
        selected = _ui(db, "GetInt", f"{TOPICS}.selectedIndex")
        if selected == want:
            break
        _key(db, "Down" if (selected or 0) < want else "Up")
        time.sleep(KEY_PAUSE)
    for _ in range(PICK_TRIES):
        if _ui(db, "GetInt", f"{TOPICS}.selectedIndex") != want or \
                _ui(db, "GetString", f"{TOPICS}.entryList.{want}.text") != prompt:
            raise Failed(f"couldn't select '{prompt}' in the dialogue menu, so nothing was picked")
        _key(db, "E")
        # Right after the dialogue opens, the menu may still ignore keys (seen in the game on 5 Dec):
        # a pick that took leaves the topic list (the line is said); one that didn't is tried again.
        if _until(lambda: not _dialogue_open(db) or _ui(db, "GetInt", STATE) != LIST_SHOWN, PICK_WAIT):
            break
    else:
        raise Failed(f"the dialogue menu didn't take the pick of '{prompt}' ({PICK_TRIES} tries)")
    if not _until(lambda: not _dialogue_open(db) or _ui(db, "GetInt", STATE) == LIST_SHOWN, LINE_WAIT):
        print(f"       the line hadn't ended after {LINE_WAIT:.0f} s (it ends when the dialogue closes)")


def _dialogue_step(db: DevBench, step: dict, forms: dict, after=None) -> str:
    """Runs a talk/topic/pick/bye step; returns what to show. after: the next step. A talk followed by
    a check that a topic is NOT offered passes when nobody talks at all: then nothing is offered."""
    if "talk" in step:
        ref = _fill(step["talk"], forms)
        names = talk(db, ref, may_say_nothing=bool(after and "topic" in after and after["offered"] is False))
        if names is None:
            return f"talk to {ref}: no dialogue opened, they have nothing to say"
        return f"talk to {ref}: {len(names)} topic(s)"
    if "topic" in step:
        names = _topics_once_shown(db)
        there = step["topic"] in names
        if not there and step["offered"] and not _dialogue_open(db):
            raise Failed(f"'{step['topic']}' isn't offered; no dialogue is open")
        if there != step["offered"]:
            raise Failed(f"'{step['topic']}' " + ("isn't offered" if not there else "is offered, and shouldn't be") +
                         _offered(names))
        return f"'{step['topic']}' " + ("is offered" if there else "isn't offered") + "  ok"
    if "pick" in step:
        pick(db, step["pick"])
        return f"pick '{step['pick']}'"
    if "greet" in step:
        return greet(db, _fill(step["greet"], forms), step["says"], step.get("said", True))
    bye(db)
    return "bye (the dialogue closed)"


# --- time and place --------------------------------------------------------------------------------------
def _clock(hour: float) -> str:
    minutes = round(hour * 60) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _wait_menu_open(db: DevBench) -> bool:
    return WAIT_MENU in (db.tool("menu", {"action": "list"}).get("openMenus") or [])


def wake_keys(db: DevBench) -> None:
    """Opens the Dialogue Menu and closes it again: that wakes the player's keys in a save that loads
    with them dead (MPM_C-Glade and the Main Quest's first test save, 16 Dec: T, W, Tab, J and E did
    nothing, Escape still worked, and IsMovementControlsEnabled and the others said true). Talking to
    anyone woke them too; opening and closing the Tween or the Wait menu didn't."""
    db.tool("menu", {"action": "open", "name": DIALOGUE})
    _until(lambda: _dialogue_open(db), WAKE_KEYS_WAIT)
    db.tool("menu", {"action": "close", "name": DIALOGUE})
    if not _until(lambda: not _dialogue_open(db), WAKE_KEYS_WAIT):
        raise Failed("opened the Dialogue Menu to wake the game's keys, and it wouldn't close")


def wait_hours(db: DevBench, hours: int) -> str:
    """One wait in the game's Wait menu, pressed as a player does: T, Right for each hour past the
    first, Enter; then waits for the menu to close (it closes when the time has passed). When T opens
    nothing, the keys may be dead (wake_keys): they are woken and T pressed once more, so the game still
    says no where it would (enemies near...). Returns a note when the keys had to be woken, else ""."""
    note = ""
    _key(db, "T")
    if not _until(lambda: _wait_menu_open(db), WAIT_MENU_OPEN):
        wake_keys(db)
        note = "the game's keys were dead: opened and closed the Dialogue Menu to wake them"
        _key(db, "T")
        if not _until(lambda: _wait_menu_open(db), WAIT_MENU_OPEN):
            raise Failed("the game wouldn't open the Wait menu (enemies near, trespassing, in the air, "
                         "or a menu open?)")
    for _ in range(hours - 1):
        _key(db, "Right")
        time.sleep(KEY_PAUSE)
    _key(db, "Enter")
    if not _until(lambda: not _wait_menu_open(db), WAIT_SECONDS + WAIT_SECONDS_PER_HOUR * hours):
        db.tool("menu", {"action": "close", "name": WAIT_MENU})
        raise Failed(f"the Wait menu was still open after {hours} hours' wait (closed it)")
    return note


def pass_time(db: DevBench, when: str) -> str:
    """Waits, as a player does with the game's Wait menu, until the clock reads `when`'s hour ("19:00"):
    whole hours, MOST_HOURS at a time. At 18:37 that's one hour, to 19:37. Time never goes back:
    at 20:00, "19:00" is tomorrow's."""
    target = int(CLOCK.match(when).group(1))
    # The scene's gameHour, not Utility.GetCurrentGameTime: that one only sees a change a frame later (7 Dec).
    now = db.tool("inspect", {"kind": "scene"}).get("gameHour")
    if not isinstance(now, (int, float)):
        raise Failed("couldn't read the game's clock (inspect scene has no gameHour)")
    hours = (target - int(round(now * 60) // 60)) % 24
    if not hours:
        return f"time is {_clock(now)} already"
    left, notes = hours, []
    while left:
        step = min(MOST_HOURS, left)
        note = wait_hours(db, step)
        if note:
            notes.append(note)
        left -= step
    time.sleep(TIME_SETTLE)
    hour = db.tool("inspect", {"kind": "scene"}).get("gameHour", now)
    return f"time {_clock(now)} -> {_clock(hour)} (waited {hours} hours" + \
        "".join(f"; {n}" for n in notes) + ")"


def _look(ask, seconds: float = 0):
    """ask()'s answer, asked again on a 504 for up to `seconds` (LOOK_AGAIN at least): for a step that has longer
    than the LOOK_AGAIN seconds DevBench.tool gives each call that only reads."""
    end = time.monotonic() + max(seconds, LOOK_AGAIN)
    while True:
        try:
            return ask()
        except Failed as e:
            if e.code != 504 or time.monotonic() >= end:
                raise
        time.sleep(WAIT_POLL)


def _member(db: DevBench, script: str, function: str, ref: str, *args):
    call = {"action": "call", "script": script, "function": function, "self": {"form": ref}}
    if args:
        call["args"] = list(args)
    return db.tool("papyrus", call).get("returned")


def _moves_player(tool: str, options: dict) -> bool:
    """Is this step a Papyrus MoveTo that moves the player?"""
    on = options.get("self")
    who = str(on.get("form") if isinstance(on, dict) else on)
    try:
        player = int(who, 16) == int(PLAYER, 16)
    except ValueError:
        player = who.lower() in ("player", "playerref")
    return (tool == "papyrus" and options.get("action") == "call" and player
            and str(options.get("function")).lower() == "moveto" and bool(options.get("args")))


def _far(db: DevBench, options: dict):
    """How far the player stands from the target of this MoveTo now; None when the game doesn't say."""
    try:
        far = _member(db, "ObjectReference", "GetDistance", PLAYER, options["args"][0])
    except Gone:
        raise
    except Failed:
        return None
    return far if isinstance(far, (int, float)) and not isinstance(far, bool) else None


def _arrived(db: DevBench, options: dict, loading: bool, before=None):
    """After a MoveTo of the player that DevBench gave up on: how far they stand from the target once the
    loading screen has ended, when that is where MoveTo should have put them; else None.
    DevBench waits 5 seconds for the game's main thread. MoveTo to a place that isn't loaded opens a loading
    screen, and one that lasts longer than that gets the answer 504, though the player does arrive
    (seen on 22 Dec 2026: the river by Windhelm, 5.7 s the first time, 4 s after that).
    loading: DevBench's answer named the loading screen. before: how far they stood before the move (_far).
    When no loading screen is seen, and they didn't stand clearly somewhere else before, the move never happened:
    the distance afterwards alone doesn't prove it (the player may have stood that far away already)."""
    target, *offset = options["args"]
    asked = math.hypot(*[n for n in offset[:3] if isinstance(n, (int, float))])
    elsewhere = before is not None and abs(before - asked) > 2 * MOVE_NEAR
    deadline = time.monotonic() + MOVE_WAIT
    settled = None                      # when the looks without a loading screen must have shown them there
    while time.monotonic() < deadline and (settled is None or time.monotonic() < settled):
        try:
            if LOADING_MENU in (db.tool("menu", {"action": "list"}).get("openMenus") or []):
                loading, settled = True, None
            else:
                settled = settled or time.monotonic() + MOVE_SETTLE
                far = _member(db, "ObjectReference", "GetDistance", PLAYER, target)
                if (loading or elsewhere) and isinstance(far, (int, float)) and abs(far - asked) <= MOVE_NEAR:
                    return far
        except Gone:
            raise
        except Failed as e:
            if e.code != 504:           # 504: still busy loading, ask again; else MoveTo's own error says more
                return None
        time.sleep(MOVE_POLL)
    return None


def _call(db: DevBench, tool: str, options: dict, between=None):
    """(the answer, a note or "") of a step's call to DevBench. A MoveTo of the player through a slow loading
    screen isn't a failure when they did arrive (_arrived). A wait of more than LONGEST_WAIT is asked for in
    pieces, with between() after each but the last (a test looks there if the player died); the answer is the
    last one's."""
    ms = options.get("ms")
    if tool == "wait" and type(ms) is int and not options.keys() & {"hours", "until"}:
        while ms > LONGEST_WAIT:
            db.tool(tool, {**options, "ms": LONGEST_WAIT})
            ms -= LONGEST_WAIT
            if between:
                between()
        options = {**options, "ms": ms}
    before = _far(db, options) if _moves_player(tool, options) else None
    try:
        return db.tool(tool, options), ""
    except Failed as e:
        if e.code != 504 or not _moves_player(tool, options):
            raise
        far = _arrived(db, options, LOADING_MENU in str(e), before)
        if far is None:
            raise
        return ({"called": True, "returned": None},
                f"a slow loading screen: the player has arrived ({far:.0f} units from the target)")


def _where_now(db: DevBench, ref: str, step: dict, forms: dict):
    """(everything as the step wants, what was seen) for one look at `ref`."""
    ok, seen = True, []
    if "cell" in step:
        cell = _member(db, "ObjectReference", "GetParentCell", ref)
        names = [cell.get(k) for k in ("editorId", "formId", "name")] if isinstance(cell, dict) else []
        here = next((n for n in names if n), "no cell")
        good = any(isinstance(n, str) and n.lower() == step["cell"].lower() for n in names)
        ok &= good
        seen.append(f"in {here}" + ("" if good else f" (wanted {step['cell']})"))
    if "near" in step:
        near = _fill(step["near"], forms)
        far = _member(db, "ObjectReference", "GetDistance", ref, {"form": near})
        good = isinstance(far, (int, float)) and far <= step["within"]
        ok &= good
        if not isinstance(far, (int, float)):
            seen.append(f"no distance to {near}")
        elif far >= ELSEWHERE:      # the game's answer for a reference in another cell or worldspace
            seen.append(f"not in the same space as {near}")
        else:
            seen.append(f"{far:.0f} units from {near}")
        if not good:
            seen[-1] += f" (wanted {step['within']:g} or less)"
    for key, function, state, word in (("sitting", "GetSitState", SITTING, "sitting"),
                                       ("asleep", "GetSleepState", ASLEEP, "asleep")):
        if key in step:
            got = _member(db, "Actor", function, ref) == state
            ok &= got == step[key]
            seen.append(word if got else f"not {word}")
            if got != step[key]:
                seen[-1] += f" (wanted {'' if step[key] else 'not '}{word})"
    return ok, ", ".join(seen)


def _package(db: DevBench, ref: str) -> str:
    """Which package someone runs, to say with a failed "where": someone in a cell that isn't loaded
    can keep an old one (Solvig slept on past 9:00 in her house until the player came in, 7 Dec)."""
    try:
        package = _member(db, "Actor", "GetCurrentPackage", ref)
    except Failed:
        return ""
    if not isinstance(package, dict):
        return "; no package"
    return f"; package {package.get('editorId') or package.get('formId')}"


def _place(db: DevBench, ref: str) -> str:
    """Where someone stands, in the game's units, to say with a failed "where"; "" when the game doesn't say."""
    try:
        spot = [_member(db, "ObjectReference", f"GetPosition{axis}", ref) for axis in "XYZ"]
    except Failed:
        return ""
    if not all(isinstance(v, (int, float)) for v in spot):
        return ""
    return "; at " + ", ".join(f"{v:.0f}" for v in spot)


def where(db: DevBench, step: dict, forms: dict) -> str:
    """Checks where someone is (their cell, how far from a reference, sitting, asleep), looking again
    every WHERE_POLL seconds for "wait" seconds (default WHERE_WAIT): they may still be walking there."""
    ref = _fill(step["where"], forms)
    deadline = time.time() + step.get("wait", WHERE_WAIT)
    while True:
        try:
            ok, seen = _look(lambda: _where_now(db, ref, step, forms), deadline - time.time())
        except Failed as e:
            raise Failed(f"couldn't see where {ref} is: {e}")
        if ok:
            return f"{ref}: {seen}  ok"
        if time.time() >= deadline:
            raise Failed(f"{ref}: {seen}{_place(db, ref)}{_package(db, ref)}")
        time.sleep(WHERE_POLL)


# --- waiting for the game --------------------------------------------------------------------------------
class Listener:
    """Writes down every subtitle shown, from "listen" to the end of the test, in a thread of its own
    with its own DevBench client (a second client polling alongside a test run worked on 8 Dec).
    heard() gives what was said since the last "listen" (again); heard.txt keeps all of it."""

    def __init__(self, url: str):
        self.db = DevBench(url, timeout=10, again=0)       # it looks again by itself, all the time
        self.lines = []             # (seconds since the first listen, text)
        self._from = 0              # how many of them came before the last listen
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._t0 = time.monotonic()
        self._thread = threading.Thread(target=self._run, name="mpm-listen", daemon=True)
        self._thread.start()

    def _run(self):
        last = ""
        while not self._stop.is_set():
            try:
                text = subtitle(self.db)
            except (Failed, OSError, ValueError):
                text = ""
            if text and text != last:
                with self._lock:
                    self.lines.append((time.monotonic() - self._t0, text))
            last = text
            self._stop.wait(LISTEN_POLL)

    def again(self) -> None:
        """A new "listen": heard() forgets what was said until now."""
        with self._lock:
            self._from = len(self.lines)

    def heard(self) -> list:
        with self._lock:
            return [t for _, t in self.lines[self._from:]]

    def stop(self, out_dir: str = "") -> None:
        self._stop.set()
        self._thread.join(5)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "heard.txt"), "w", encoding="utf-8") as f:
                for at, text in self.lines:
                    f.write(f"{at:7.1f} s  {text}\n")


def _heard_text(lines: list) -> str:
    return ("; heard: " + " / ".join(f"'{t}'" for t in lines[-8:])) if lines else "; heard nothing"


def _note_subtitle(db: DevBench, seen: list) -> None:
    try:
        text = subtitle(db)
    except Failed:
        return
    if text and (not seen or seen[-1] != text):
        seen.append(text)


def _stage_done(db: DevBench, quest: str, stage: int) -> bool:
    return _member(db, "Quest", "GetStageDone", quest, stage) is True


def wait_stage(db: DevBench, step: dict, forms: dict) -> str:
    quest, stage = _fill(step["stage"], forms), step["done"]
    want = step.get("is", True)
    deadline = time.time() + step.get("wait", STAGE_WAIT if want else 0)
    seen = []
    while True:
        done = _look(lambda: _stage_done(db, quest, stage), deadline - time.time())
        if want and done:
            return f"{quest} stage {stage} is done  ok"
        if not want and done:
            raise Failed(f"{quest} stage {stage} is done, and shouldn't be{_heard_text(seen)}")
        if time.time() >= deadline:
            if not want:
                return f"{quest} stage {stage} isn't done  ok"
            at = _member(db, "Quest", "GetStage", quest)
            raise Failed(f"{quest} stage {stage} isn't done after {step.get('wait', STAGE_WAIT):g} s "
                         f"(the quest is at stage {at}){_heard_text(seen)}")
        _note_subtitle(db, seen)
        time.sleep(WAIT_POLL)


def wait_scene(db: DevBench, step: dict, forms: dict) -> str:
    scene = _fill(step["scene"], forms)
    acts = step.get("actions", [])
    deadline = time.time() + step.get("wait", 0)
    seen, ever = [], False

    def look():
        return (_member(db, "Scene", "IsPlaying", scene) is True,
                [a for a in acts if _member(db, "Scene", "IsActionComplete", scene, a) is True])
    while True:
        playing, done = _look(look, deadline - time.time())
        ever |= playing
        if ("plays" not in step or playing == step["plays"]) and len(done) == len(acts):
            what = [] if "plays" not in step else ["playing" if playing else "not playing"]
            if acts:
                what.append("actions " + ", ".join(map(str, acts)) + " done")
            return f"{scene}: " + ", ".join(what) + "  ok"
        if time.time() >= deadline:
            if step.get("plays") is True and not playing:
                state = "didn't start"
            elif playing:
                state = "still playing"
            else:
                state = "not playing" + ("" if ever else " (never seen playing)")
            parts = [f"{scene} {state} after {step.get('wait', 0):g} s"]
            if acts:
                parts.append("actions done: " + (", ".join(map(str, done)) or "none"))
                missing = [a for a in acts if a not in done]
                if missing:
                    parts.append("not done: " + ", ".join(map(str, missing)))
            raise Failed("; ".join(parts) + _heard_text(seen))
        _note_subtitle(db, seen)
        time.sleep(WAIT_POLL)


def wait_heard(step: dict, listener: Listener) -> str:
    want, said = _plain(step["heard"]), step.get("said", True)
    deadline = time.time() + step.get("wait", HEARD_WAIT if said else 0)
    while True:
        lines = listener.heard()
        found = any(want in _plain(t) for t in lines)
        if found and said:
            return f"heard '{step['heard']}'  ok"
        if found and not said:
            raise Failed(f"'{step['heard']}' was said, and shouldn't have been{_heard_text(lines)}")
        if time.time() >= deadline:
            if not said:
                return f"didn't hear '{step['heard']}'  ok"
            raise Failed(f"didn't hear '{step['heard']}' within {step.get('wait', HEARD_WAIT):g} s{_heard_text(lines)}")
        time.sleep(LISTEN_POLL)


def activate(db: DevBench, step: dict, forms: dict) -> str:
    ref = _fill(step["activate"], forms)
    if step.get("go", True):
        _go_to(db, ref)
    _activate(db, ref)
    return f"activated {ref}" + ("" if step.get("go", True) else " (from where the player stands)")


# --- running ---------------------------------------------------------------------------------------------
def check_live_profile(link) -> None:
    """While MO2 runs with its Moth Priest plugin, the profile it has open now must be Mod Dev
    (its ini only says which one it opened at start). Without the plugin: nothing to ask."""
    if link is None:
        return
    try:
        status = link.status()
    except (mo2live.NotRunning, mo2live.Failed):
        return
    profile = status.get("profile") if isinstance(status, dict) else None
    if profile and profile != mo2sync.PROFILE:
        raise Refused(f"MO2 has the '{profile}' profile open now: tests run in {mo2sync.PROFILE} only. "
                      f"Switch MO2 to {mo2sync.PROFILE}, start the game from it and load a save.")


def ready(db: DevBench, m, needs_loaded: bool = True) -> None:
    """Refuses unless MO2 has Mod Dev open and the game, with DevBench, has a save loaded
    (needs_loaded False: every test loads its own test save, so the main menu will do)."""
    selected = m.selected_profile() if m else None
    if selected != mo2sync.PROFILE:
        raise Refused(f"MO2 has the '{selected}' profile open: tests run in {mo2sync.PROFILE} only. "
                      f"Switch MO2 to {mo2sync.PROFILE}, start the game from it and load a save.")
    db.health()
    state = _first_state(db)
    if needs_loaded and not state.get("playerLoaded"):
        raise Refused("the game is running, but no save is loaded: load a save (or a test save) first.")


def _first_state(db: DevBench) -> dict:
    """The readiness check's look at the game (inspect state). Right after the main menu shows, the game
    may not have drawn a frame yet, and DevBench answers 504: its task wasn't taken by the game's main
    thread (seen twice on 16 Dec with mpm test --start-game). So a 504 is asked again, every READY_POLL
    seconds for up to READY_WAIT seconds; any other error fails at once, as before."""
    deadline = time.monotonic() + READY_WAIT
    while True:
        try:
            return db.tool("inspect", {"kind": "state"})
        except Gone:
            raise
        except Failed as e:
            if e.code != 504:
                raise
            if time.monotonic() >= deadline:
                raise Failed(f"the game didn't take DevBench's look at it for {READY_WAIT:g} s ({e}): "
                             "it may still be starting, or be stuck. Try again in a moment; if it is stuck: "
                             "py mpm.py game stop --kill (nothing is saved), then start it again.") from None
            time.sleep(READY_POLL)


def _stay_active(db: DevBench):
    """Switches the game's pause in the background off; returns how it was (None: it can't be switched)."""
    try:
        was = db.tool("game", {"action": "getAlwaysActive"}).get("alwaysActive")
        if was is False:
            db.tool("game", {"action": "setAlwaysActive", "enabled": True})
            print("The game keeps running in the background during the tests (put back afterwards).")
        return was
    except Failed:
        print("This DevBench can't keep the game running in the background: keep the game's window in front.")
        return None


def started_again(db: DevBench) -> None:
    """The game was started again in the middle of a run (game.ForTests.restart): the run goes on with it.
    When it doesn't answer after all, db.gone says so, as after a crash."""
    db.gone = db.busy = ""
    db.switched.clear()         # a new game: every switch is as usual, and nothing is switched off
    db.off.clear()
    try:
        _first_state(db)
        _stay_active(db)
    except Failed as e:
        db.gone = db.gone or str(e)


@contextlib.contextmanager
def keep_running(db: DevBench):
    """While the tests run, the game keeps running when its window is in the background (DevBench's
    setAlwaysActive, the game's [General] bAlwaysActive, set live: Skyrim.ini isn't changed). Without it the
    game pauses whenever another window is in front, and lines and waits stall. Put back afterwards, even
    when a test fails. A DevBench without it (before 1.39) still runs the tests, with a note."""
    was = _stay_active(db)
    try:
        yield
    finally:
        if was is False:
            try:
                db.tool("game", {"action": "setAlwaysActive", "enabled": False})
            except Failed as e:
                print(f"Couldn't put back the game's pause in the background ({e}); restarting the game does.")


def _short(options: dict) -> str:
    text = json.dumps(options, ensure_ascii=False)
    return text if len(text) <= 90 else text[:87] + "..."


class _NoRecord:
    """Stands in for a testrun.Record when nobody keeps the results."""

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def _what(step: dict, forms: dict) -> str:
    """What a step is about to do, for the studio and the corner window while it runs."""
    if "screenshot" in step:
        return f"screenshot '{step['screenshot']}'"
    if "tool" in step:
        return f"{step['tool']} {_short(_options(step, forms))}"
    if "talk" in step:
        return f"talk to {_fill(step['talk'], forms)}"
    if "topic" in step:
        return f"'{step['topic']}' " + ("offered?" if step["offered"] else "not offered?")
    if "pick" in step:
        return f"pick '{step['pick']}'"
    if "greet" in step:
        return f"greet {_fill(step['greet'], forms)}: " + ("says" if step.get("said", True) else "doesn't say") + \
            f" '{step['says']}'?"
    if "time" in step:
        return f"pass time to {step['time']}"
    if "where" in step:
        return f"where is {_fill(step['where'], forms)}?"
    if "stage" in step:
        return f"{_fill(step['stage'], forms)} stage {step['done']} " + ("done?" if step.get("is", True) else "not done?")
    if "scene" in step:
        return f"scene {_fill(step['scene'], forms)}?"
    if "listen" in step:
        return "listen to what is said"
    if "heard" in step:
        return f"heard '{step['heard']}'?" if step.get("said", True) else f"not heard '{step['heard']}'?"
    if "activate" in step:
        return f"activate {_fill(step['activate'], forms)}"
    if "snapshot" in step:
        return f"snapshot '{step['snapshot']}'" + (f" since '{step['since']}'" if "since" in step else "")
    return "bye"


def folder_name(name: str) -> str:
    """A test's name as the name of its results folder: Windows refuses : / \\ * ? " < > | in one,
    and a dot or space at the end. "greeting: Jonna" becomes "greeting - Jonna"."""
    name = re.sub(r"\s*:\s*", " - ", name)
    return re.sub(r'[/\\*?"<>|]', "-", name).rstrip(". ")


def is_achievements_question(text: str) -> bool:
    """The game's "Creations are currently loaded. Note: Achievements are disabled. Do you wish to
    continue loading this save?": Yes only goes on loading (No cancels it), so the kit answers Yes to
    this one question (Wasarion, 9 Dec). Any question about missing content stays No."""
    low = " ".join(text.lower().split())
    return ("achievements are disabled" in low and "continue loading this save" in low
            and "missing" not in low)


def is_load_question(text: str) -> bool:
    """Is this message box one the game asks while it loads a save?"""
    return is_achievements_question(text) or "missing content" in " ".join(text.lower().split())


def _close_menus_before_load(db: DevBench, name: str) -> tuple:
    """Closes an open conversation (and a Tutorial Menu popup) just before the test save `name` loads.
    Returns the menus it closed, and its last look at the open ones (menu list's answer); the caller sends
    the load right after.

    Why (9 Dec, Main Quest): a test ended with someone's conversation open, the next test loaded its save
    on top of the open Dialogue Menu, and from then on every force-greet in that game session was broken
    (they walked up to about 300 units and never spoke) until the game was restarted. Closing it when the
    test ends (bye) isn't enough: someone with a force-greet package opens it again a second or two later.
    So it closes, looks every MENU_POLL seconds until the menu is gone, and returns at once; still or again
    open after LOAD_CLOSE_WAIT seconds: it closes again, LOAD_CLOSE_TRIES times in all. Open even then: it
    fails, and no load is sent.

    None of its calls waits at the safety gate (mpm/gate.py): the menu list only reads, and closing a
    menu is in the gate's ALLOWED list. At the main menu neither menu is open, so nothing is closed."""
    answer = {}

    def still_open():
        nonlocal answer
        answer = db.tool("menu", {"action": "list"})
        return [m for m in CLOSE_BEFORE_LOAD if m in (answer.get("openMenus") or [])]

    closed = []
    menus = still_open()            # always the latest look
    for _ in range(LOAD_CLOSE_TRIES):
        if not menus:
            break
        for menu in menus:
            db.tool("menu", {"action": "close", "name": menu})
            if menu not in closed:
                closed.append(menu)
        deadline = time.monotonic() + LOAD_CLOSE_WAIT
        while menus and time.monotonic() < deadline:
            time.sleep(MENU_POLL)
            menus = still_open()
    if not menus:
        return closed, answer
    if DIALOGUE in menus:
        raise Failed(f"a conversation keeps opening: the kit closed the {DIALOGUE} {LOAD_CLOSE_TRIES} times and "
                     f"it was open again each time, so the test save {name} was not loaded (a save loaded on "
                     "top of an open conversation breaks every force-greet until the game restarts). "
                     "Restart the game before testing on.")
    raise Failed(f"the {TUTORIAL} stayed open after {LOAD_CLOSE_TRIES} tries to close it, so the test save "
                 f"{name} was not loaded. Close it in the game, then run this again.")


def _open_box(db: DevBench) -> tuple:
    """(what the open message box says, its buttons). "": it has no text now, as it opens or closes."""
    box = db.tool("menu", {"action": "describe"})
    return " ".join((box.get("bodyText") or "").split()), box.get("buttons") or []


class _Load:
    """Tells whether a load the kit asked for has really happened. DevBench only passes the wish on to the game
    ("fire-and-forget"), and until the game begins, the old game still stands there, player and all: a look at
    that alone would take a load the game never did for one that was very quick. What tells, from sure to less so:
    - DevBench's list of events: the game's own "postLoadGame" after the load was asked for. However quick the
      load was, it is in the list;
    - /api/health's "lastLifecycle", when it wasn't "postLoadGame" before (a first load, from the main menu);
    - a loading screen that opened since, or a main menu that has gone.
    began, done: what was seen so far. can_tell: False with a DevBench that has no list of events: then a load
    of which nothing was seen still counts, as before."""

    def __init__(self, db: DevBench):
        """Just before the load is asked for. menus: the ones open as it is asked for, set by load_save."""
        self.db, self.menus = db, []
        self.number, _ = db.events() or (None, None)
        self.before = self._lifecycle()
        self.can_tell = self.number is not None
        self.screen = self.began = self.done = False

    def _lifecycle(self):
        try:
            return self.db.health().get("lastLifecycle")
        except mo2sync.Refused:         # no answer to this one look: the next call says what is wrong
            return None

    def look(self, menus: list) -> None:
        now = self._lifecycle()
        news = self.db.events(self.number) if self.can_tell else None
        self.number, happened = news or (self.number, [])
        happened = [(e.get("topic"), e["data"]) for e in happened if isinstance(e.get("data"), dict)]
        said = {data.get("event") for topic, data in happened if topic == "lifecycle"}
        self.screen |= (LOADING_MENU in menus and LOADING_MENU not in self.menus) or any(
            topic == "menu" and data.get("name") == LOADING_MENU and data.get("opening") for topic, data in happened)
        self.screen |= "Main Menu" in self.menus and "Main Menu" not in menus
        if now == "preLoadGame":
            said.add(now)
        elif now == "postLoadGame" and self.before not in (None, now):      # None: it couldn't be asked before
            said.add(now)
        self.before = now or self.before
        self.began |= self.screen or bool(said & {"preLoadGame", "postLoadGame"})
        # a loading screen that has been and gone says so too, unless the game says it is still at it
        self.done |= "postLoadGame" in said or (
            self.screen and LOADING_MENU not in menus and now != "preLoadGame")


def _give_up_if_frozen(db: DevBench) -> None:
    """Raises Gone when the game's frames stand still for FROZEN_LOOK seconds: DevBench answers, but the game
    itself is stuck, and no test after this one can work in it. Returns as soon as they move."""
    first, end = None, time.monotonic() + FROZEN_LOOK
    while True:
        try:
            frame = db.health().get("frame")
        except mo2sync.Refused:         # it doesn't answer at all: the next call says so
            return
        first = frame if first is None else first
        if not isinstance(frame, int) or frame != first:
            return
        if time.monotonic() >= end:
            break
        time.sleep(min(0.5, FROZEN_LOOK / 2))
    db.gone = f"the game is frozen: its frames stood still for {FROZEN_LOOK:g} s (frame {first})"
    raise Gone(f"{db.gone}. Quit it with py mpm.py game stop --kill (nothing is saved), then start it again")


def load_save(db: DevBench, name: str) -> str:
    """Loads a test save and waits until the player stands in the world with controls on.
    An open conversation or Tutorial Menu popup is closed first (_close_menus_before_load).
    Fails when the game never began to load it (_Load), stops at a question (a plugin the save needs is off) or
    stays at its main menu. A look that finds the game busy just now (504) is done again."""
    load = _Load(db)
    closed, answer = _look(lambda: _close_menus_before_load(db, name))  # it acts, but closing twice does no harm
    menus = load.menus = answer.get("openMenus") or []
    left_open = _open_box(db)[0] if answer.get("messageBoxOpen") else ""
    if is_load_question(left_open):         # one the load before this one stopped at: answered like this one's own
        left_open = ""
    asked = time.monotonic()
    try:
        db.tool("game", {"action": "load", "name": name})
    except Failed as e:
        if e.code != 504:       # 504: the game may still take it, and asking twice could load it twice
            raise
    box = ""                    # what the last look said about a message box that is still in the way
    readable = asked            # when there was last no box, or one with a text
    while True:
        time.sleep(min(LOAD_POLL, SAVE_LOAD_SECONDS / 4))
        waited = time.monotonic() - asked
        try:
            answer = db.tool("menu", {"action": "list"})
            menus = answer.get("openMenus") or []
            load.look(menus)
            text, buttons = _open_box(db) if answer.get("messageBoxOpen") else ("", [])
            box = ""
            if answer.get("messageBoxOpen") and not text and time.monotonic() - readable < BOX_SECONDS:
                box = "a message box is open that has no text"      # just opening or closing: look again
            elif is_achievements_question(text) and "Yes" in buttons:
                db.tool("menu", {"action": "accept", "index": buttons.index("Yes")})    # go on loading
                box = f"a message box is open: '{text}'"            # until a look finds it gone
            elif answer.get("messageBoxOpen") and (not text or text != left_open):
                if "No" in buttons:     # never Yes: it opens the game's mod shop (Creations), which we never use
                    db.tool("menu", {"action": "accept", "index": buttons.index("No")})
                if not text:
                    raise Failed(f"loading the test save {name} stopped at a message box without a text, "
                                 f"open for {BOX_SECONDS:g} s: the kit answered No, if it could. Look at the game.")
                raise Failed(f"loading the test save {name} stopped at the game's question: '{text}'. "
                             f"Turn the plugin it names back on in {mo2sync.PROFILE}, or make a new test save.")
            readable = readable if box and not text else time.monotonic()
            sure = load.done or (not load.can_tell and waited >= min(2.0, SAVE_LOAD_SECONDS / 4))
            if sure and not box and LOADING_MENU not in menus and "Main Menu" not in menus \
                    and db.tool("inspect", {"kind": "state"}).get("playerLoaded"):
                break
        except Failed as e:
            if e.code != 504:
                raise
        never = load.can_tell and not load.began and waited > min(LOAD_BEGIN_SECONDS, SAVE_LOAD_SECONDS)
        if never or waited > SAVE_LOAD_SECONDS:
            _give_up_if_frozen(db)
            where = ("at its main menu" if "Main Menu" in menus else "still loading" if load.began or not load.can_tell
                     else "where it was before") + (f"; a message box is open: '{left_open}'" if left_open else
                                                      f"; {box}" if box else "")
            raise Failed((f"the load of the test save {name} never began in {waited:.0f} s" if never else
                          f"the test save {name} didn't load within {SAVE_LOAD_SECONDS:.0f} s") +
                         f" (the game is {where}). Is it a save of the {mo2sync.PROFILE} profile?")
    for command in ("epc", *NO_AUTOSAVES):
        db.tool("console", {"command": command, "capture": True})
    return f"loaded the test save {name}" + (f" (closed first: {', '.join(closed)})" if closed else "")


def save_file(folder: str, name: str) -> str:
    return os.path.join(folder, name + ".ess")


def make_save(db: DevBench, name: str, recipe: dict, saves_folder: str, out_dir: str, shots: str) -> str:
    """Loads the recipe's "from", runs its steps and saves the game under `name`, in a new slot only.
    The one place the kit saves the game (mpm test-save)."""
    if not SAVE_NAME.match(name):
        raise Refused(f"{name!r} isn't a test save name (MPM_...)")
    if os.path.exists(save_file(saves_folder, name)):
        raise Refused(f"{name} is a save already ({save_file(saves_folder, name)}): an old save is never written over")
    test = {"name": f"make {name}", "save": recipe["from"], "steps": recipe["steps"]}
    if not run_test(db, test, out_dir, shots):
        if db.busy:
            raise Busy(db.busy)
        raise Failed(f"a step failed, so {name} was not saved")
    if os.path.exists(save_file(saves_folder, name)):      # looked at again, just before saving
        raise Refused(f"{name} appeared while the steps ran: not saved over it")
    db.tool("game", {"action": "save", "name": name})
    deadline = time.monotonic() + SAVE_WRITE_WAIT
    while not os.path.isfile(save_file(saves_folder, name)):
        if time.monotonic() > deadline:
            raise Failed(f"the game was asked to save {name}, but it didn't appear in {saves_folder} "
                         f"within {SAVE_WRITE_WAIT:.0f} s")
        time.sleep(0.5)
    return save_file(saves_folder, name)


# The console's switches a test may use: what each is, what the console says when it is as in normal play, and
# what it says when it isn't (seen in the game on 23 Dec 2026, with the double spaces taken out).
SWITCHES = {"tgm": ("god mode", "god mode disabled", "god mode enabled"),
            "tcl": ("collision", "collision -> on", "collision -> off"),
            "tcai": ("combat AI", "all combat ai processing is on", "all combat ai processing is off"),
            "tdetect": ("AI detection", "ai detection is on", "ai detection is off")}


SWITCH_NAMES = {**{name: name for name in SWITCHES}, "togglegodmode": "tgm", "togglecollision": "tcl",
                "togglecombatai": "tcai", "toggledetection": "tdetect"}


def switches_used(steps: list) -> list:
    """The SWITCHES these steps send to the console (alone, or among commands joined by ';')."""
    sent = set()
    for step in steps:
        command = (step.get("args") or {}).get("command") if step.get("tool") == "console" else None
        if isinstance(command, str):
            sent |= {SWITCH_NAMES.get(word) for part in command.lower().split(";") for word in part.split()[:1]}
    return [name for name in SWITCHES if name in sent]


def as_usual(db: DevBench, command: str) -> str:
    """Makes sure one of the SWITCHES is as in normal play, and returns what to say about it ("" when it was).
    Each is a switch, and the game keeps it through a load (tgm: checked on 16 Dec; tcl: 23 Dec). So a test
    that failed before its own closing tgm left god mode on, and the next test's tgm switched it OFF: the
    player could die in a fight the test had made safe (C7, after a failed C6). After a test that failed
    between its two tcl the player had no collision, so no trigger box noticed them (H8).
    The game can't read a switch without switching it, so the kit sends it and reads the answer. If that is how
    it should be, it wasn't, and is now. If not, a second one puts it back. If the answer says neither, it says
    so and doesn't switch again on a guess."""
    what, usual, other = SWITCHES[command]
    normal, odd = (word.split()[-1].replace("disabled", "off").replace("enabled", "on") for word in (usual, other))

    def switch():
        answer = db.tool("console", {"command": command, "capture": True})
        said = " ".join(" ".join(str(line) for line in (answer.get("lines") or [])).lower().split())
        return True if usual in said else False if other in said else None
    try:
        now = switch()
        if now is None:
            return (f"note: couldn't tell whether {what} is on ({command}'s answer said neither), so it may be "
                    "either now")
        if now:
            return f"{what} was {odd} (left {odd} by an earlier test, or in the game before): turned it {normal}"
        if switch() is not True:
            return f"note: {command} switched {what} {odd} and couldn't tell whether it switched back {normal}"
        return ""
    except Gone:
        raise
    except Failed as e:
        return f"note: couldn't tell whether {what} is on ({e})"


def switches_as_usual(db: DevBench, own=()) -> None:
    """As a test starts: puts the SWITCHES as in normal play that it uses itself (own), and those the last
    test sent before it failed (db.switched). One that couldn't be read is looked at again before the next
    test: a command DevBench gave up on (504) may still be carried out."""
    for command in [name for name in SWITCHES if name in own or name in db.switched]:
        said = as_usual(db, command)
        if said.startswith("note:"):
            db.switched.add(command)
        else:
            db.switched.discard(command)
        if said:
            print(f"  {said}")


def switches_at_the_end(db: DevBench) -> None:
    """After a run's last test: the same for what it left behind when it failed. Never ends the run."""
    if (db.switched or db.off) and not db.gone and not db.busy:
        try:
            switches_as_usual(db)
            switch_on_again(db)
        except (Failed, Busy) as e:
            print(f"  note: couldn't put {', '.join(sorted(db.switched | db.off))} back as in normal play ({e})")


def turned_off_or_on(tool: str, options: dict) -> list:
    """[(what, is it switched off?)] of each thing in the world that this call switches off or on: "X.disable" in the console, or
    Papyrus's Disable. What: an editor ID, or a number as 0x0010716E."""
    found = []
    if tool == "papyrus" and options.get("action") == "call":
        name, form = str(options.get("function")).lower(), options.get("self")
        form = form.get("form") if isinstance(form, dict) else None
        if name in ("disable", "disablenowait", "enable", "enablenowait") and isinstance(form, str):
            found.append((form, name.startswith("disable")))
    elif tool == "console" and isinstance(options.get("command"), str):
        for part in options["command"].split(";"):
            m = re.fullmatch(r'\s*"?(\w+)"?\.(disable|enable)(?:\s+\d+)?\s*', part, re.I)
            if m:
                found.append((m.group(1), m.group(2).lower() == "disable"))
    return [("0x" + what.upper() if re.fullmatch(r"[0-9A-Fa-f]{8}", what) else what, off) for what, off in found]


def _is_off(db: DevBench, what: str):
    """Is this thing in the world switched off? None when the game couldn't say."""
    try:
        said = db.tool("papyrus", {"action": "call", "script": "ObjectReference", "function": "IsDisabled", "self": {"form": what}})
    except Gone:
        raise
    except Failed:
        return None
    return said["returned"] if isinstance(said.get("returned"), bool) else None


def on_at_the_start(db: DevBench, steps: list) -> dict:
    """{what: was it on?} of everything these steps switch off, as the test starts (its save is loaded). Looked at now and not
    just before the step: what the quest itself switches on during the test isn't the kit's to switch on again."""
    found = {}
    for step in steps:
        for what, off in turned_off_or_on(step.get("tool"), step.get("args") or {}):
            if off and what not in found and "{" not in what:
                is_off = _is_off(db, what)
                found[what] = is_off is False
                if is_off is None:
                    print(f"  note: couldn't tell whether {what} is switched on, so it isn't switched on again after this test")
    return found


def remember_what_is_off(db: DevBench, tool: str, options: dict, at_start: dict) -> None:
    """Before a step: notes in db.off what it switches off, if that was on as the test started, and forgets what it switches on again.
    What the test only found on its way (a quest alias) is looked at now."""
    for what, off in turned_off_or_on(tool, options):
        if not off:
            db.off.discard(what)
        elif what not in db.off and (at_start[what] if what in at_start else _is_off(db, what) is False):
            db.off.add(what)


def switch_on_again(db: DevBench) -> None:
    """What the test before switched off and didn't switch on again. The game keeps that through a load (1 Jan 2027: a test had
    switched Jodanya off, and in the next two she never came to her door; each of the two passed in a game of its own). Before the
    next save is loaded, so that the save has the last word. What didn't work stays in db.off, for the next try."""
    for what in sorted(db.off):
        try:
            db.tool("console", {"command": f'"{what[2:]}".enable' if what.startswith("0x") else f"{what}.enable", "capture": True})
            if _is_off(db, what) is False:
                db.off.discard(what)
            else:
                print(f"  note: {what} may still be switched off from an earlier test")
        except Busy as e:
            if e.frozen:
                raise
            print(f"  note: couldn't switch {', '.join(sorted(db.off))} on again yet ({e})")
            return                  # the others would wait just as long
        except Gone:
            raise
        except Failed as e:
            print(f"  note: couldn't switch {what} on again after an earlier test ({e})")


PLAYER = "0x14"
CLOCK_SLACK = 0.0001        # in days (under 9 game seconds): a reading this much lower isn't the clock going back
CLOCK_SETTLE = 0.5          # seconds after a step set the clock, for the game to count the new time (a frame or two)
CLOCK_GLOBALS = {"gamehour", "gameday", "gamemonth", "gameyear", "gamedayspassed"}      # the game's own clock


def sets_clock(tool: str, options: dict) -> bool:
    """Does this step set the game's clock itself ("set gamehour to 10", DevBench's advanceTime, or Papyrus
    setting a global variable: the clock is some of those)? Then a clock that goes back is the step's own doing."""
    if tool == "game":
        return options.get("action") == "advanceTime"
    if tool == "papyrus":
        return str(options.get("script")).lower() == "globalvariable" and \
            str(options.get("function")).lower().startswith(("setvalue", "mod"))
    command = options.get("command")
    if tool != "console" or not isinstance(command, str):
        return False
    words = [part.lower().split() for part in command.split(";")]
    return any(len(w) > 1 and w[0] == "set" and w[1] in CLOCK_GLOBALS for w in words)


def _day_text(days: float) -> str:
    return f"day {days:.2f}"


class Watch:
    """Notices, between a test's steps, when the player died or the game clock went back (18 Dec).
    In E3's night test (moth-priest-mods PR #93) Jodanya killed the player, who was trespassing after a coc.
    The game then quietly loaded its newest autosave (the Wait menu makes one: bSaveOnWait=1), hours older,
    and the test went on reading that older game: its failure blamed her package. So run_test asks the game
    after each step: the clock (inspect scene's daysPassed: whole days and the part of the day) and whether
    the player is dead (Actor.IsDead). A clock lower than the last look means an older save was loaded. Then
    the test stops and fails with that, never with a reading from the older game, and never passes.
    The clock only moves forward in a test (waits, scenes); a test save loaded by the kit or by a step
    ("game" "load") starts the watch again (start). A step that sets the clock itself (sets_clock) isn't watched
    while it does, only asked about a death afterwards (clock_was_set). A DevBench that can't tell the clock: no
    watch, as before."""

    def __init__(self, db: DevBench):
        self.db = db
        self.days = None        # the clock at the last look; None: not watching

    def _clock(self):
        try:
            days = self.db.tool("inspect", {"kind": "scene"}).get("daysPassed")
        except Gone:
            raise
        except Failed:          # one look that didn't work: not a reason to fail the test
            return None
        return days if isinstance(days, (int, float)) and not isinstance(days, bool) else None

    def _dead(self) -> bool:
        try:
            return _member(self.db, "Actor", "IsDead", PLAYER) is True
        except Gone:
            raise
        except Failed:
            return False

    def start(self) -> None:
        """Watches from now on (as a test starts, and after a save was loaded)."""
        self.days = self._clock()

    def pause(self) -> None:
        """The next step sets the clock: whatever it reads until clock_was_set says nothing about a death."""
        self.days = None

    def clock_was_set(self) -> str:
        """After that step: "" and watching again from the new time, or that the player died."""
        time.sleep(CLOCK_SETTLE)
        dead = self._dead()
        self.start()
        return self._died(self.days) if dead else ""

    @staticmethod
    def _died(days) -> str:
        at = f" (at {_day_text(days)})" if days is not None else ""
        return f"the player died{at}: the game will load an older autosave, so the test can't go on"

    def trouble(self) -> str:
        """Why the test can't go on (the player died, or an older save was loaded), or "" when all is well."""
        if self.days is None:
            return ""
        days = self._clock()
        dead = self._dead()
        if days is not None and days < self.days - CLOCK_SLACK:
            older = f"the game loaded an older autosave (at {_day_text(days)}; the test was at {_day_text(self.days)})"
            if dead:
                return f"the player died; {older}"
            return (f"the game clock went back: {older}. Most likely the player died (killed, or a fall) and "
                    "the game loaded its newest autosave: the test can't go on in that older game")
        if dead:
            return self._died(days if days is not None else self.days)
        if days is not None:
            self.days = days
        return ""


def _tidy(db: DevBench) -> None:
    """When a test ends, passed or failed: close the menus it left open (close_menus), and say so."""
    if getattr(db, "gone", ""):     # the game stopped answering: nobody there to ask
        return
    try:
        said = close_menus(db)
    except Gone as e:               # it stopped just now, as the test ended
        said = str(e)
    except Failed as e:
        said = f"couldn't look for menus left open ({e})"
    if said:
        print(f"  {said}")


def _who_fills(db: DevBench, number: int, step: dict, by_alias: dict, forms: dict, out_dir: str, record) -> None:
    """Right before step `number` runs: asks the game who fills the quest aliases its {names} stand for
    (by_alias: the test's forms like {"alias": ..., "quest": ...}; mpm/alias_forms.py) and puts their form
    IDs in forms, so the step is filled in like with any other name. Asked again before each step that uses
    such a name: the alias may only fill in the middle of the test, or be filled again with someone else.
    Says who each is, in a line above the step's own and as a step of its own in the results. Fails the
    test when one of them can't be found (an empty alias, or an answer the kit can't read)."""
    wanted = {name: by_alias[name] for name in _names_used(step) if name in by_alias}
    if not wanted:
        return
    record.step("who fills " + ", ".join(f"alias {form['alias']} of {alias_forms.quest_now(form, forms)}"
                                         for form in wanted.values()) + "?")
    try:
        found = alias_forms.look_up(db, wanted, forms, os.path.join(out_dir, f"step {number} "))
    except alias_forms.Problem as e:
        raise Failed(str(e))
    said = []
    for name, line in found.items():
        forms[name] = line.form_id
        said.append(alias_forms.says(name, wanted[name], alias_forms.quest_now(wanted[name], forms), line))
        print(f"     {said[-1]}")
    record.ok("; ".join(said))


def _stop_if_died(watch: Watch) -> None:
    why = watch.trouble()
    if why:
        raise Reloaded(why)


def why_not_run(db: DevBench, test: dict) -> str:
    """Why this test can't be run after what an earlier one left behind, or ""."""
    if getattr(db, "gone", ""):     # said there, not tried again
        return "not run: the game stopped answering in an earlier test"
    if getattr(db, "busy", "") and not test.get("save"):
        return ("not run: the game was left busy by an earlier test, and this one has no save of its own to load "
                f"({db.busy})")
    return ""


def run_test(db: DevBench, test: dict, out_dir: str, shots: str, record=None, doctor=None) -> bool:
    """Runs one test, printing each step. True when every step and expectation passed.
    record (a testrun.Record) gets each step as it goes, for the studio and the corner window.
    doctor (a doctor_on_failure.Doctor, from mpm test) is asked when the test fails: see there."""
    record = record or _NoRecord()
    by_alias = alias_forms.asked(test.get("forms", {}))     # the names asked of the game before each step that uses one
    fixed = {name: form for name, form in test.get("forms", {}).items() if name not in by_alias}
    record.start_test(test["name"], steps=len(test["steps"]) + (1 if fixed else 0) + (1 if test.get("save") else 0)
                      + sum(1 for step in test["steps"] if any(name in by_alias for name in _names_used(step))))
    why = why_not_run(db, test)
    if why:
        print(f"  FAILED: {why}")
        record.fail(why)
        return False
    db.busy = ""
    db.switched = getattr(db, "switched", set())        # from the test before
    db.off = getattr(db, "off", set())
    forms = {}
    listener = None
    snapshots = {}      # the test's "snapshot" steps, by name
    watch = Watch(db)   # the player dying, or the game loading an older autosave, stops the test
    try:
        switch_on_again(db)
        if test.get("save"):
            record.step(f"load the test save {test['save']}")
            shown = load_save(db, test["save"])
            print(f"  0. {shown}")
            record.ok(shown)
            db.did = getattr(db, "did", 0) + 1
            if db.off:
                switch_on_again(db)         # what the busy game didn't take before the load
        switches_as_usual(db, switches_used(test["steps"]))     # its own tgm must switch god mode on, not off
        at_start = on_at_the_start(db, test["steps"])
        watch.start()
        if fixed:
            record.step("find " + ", ".join(fixed))
        for alias, (plugin, object_id) in fixed.items():
            answer = db.tool("papyrus", {"action": "call", "script": "Game", "function": "GetFormFromFile",
                                         "args": [int(object_id, 16), plugin]})
            returned = answer.get("returned")
            if not isinstance(returned, dict) or not returned.get("formId"):
                raise Failed(f"the game has no {object_id} in {plugin} (is the plugin on in {mo2sync.PROFILE}?)")
            forms[alias] = returned["formId"]
            print(f"    {alias} = {forms[alias]} ({plugin} {object_id})")
        if fixed:
            record.ok("found " + ", ".join(f"{a} = {f}" for a, f in forms.items()))
        for number, step in enumerate(test["steps"], 1):
            if number > 1:
                db.did = getattr(db, "did", 0) + 1
                _stop_if_died(watch)    # after the step before
            _who_fills(db, number, step, by_alias, forms, out_dir, record)
            db.switched.update(switches_used([step]))
            record.step(_what(step, forms))
            if "screenshot" in step:
                kept = screenshot(db, shots, os.path.join(out_dir, step["screenshot"]))
                print(f"  {number}. screenshot -> {kept}")
                record.shot(kept)
                record.ok()
                continue
            if "snapshot" in step:
                try:
                    shown = snapshot.step(db, _snapshot_step(step, forms, by_alias), snapshots, out_dir)
                except snapshot.Problem as e:
                    raise Failed(str(e))
                print(f"  {number}. {shown}")
                record.ok(shown)
                continue
            if any(k in step for k in ("stage", "scene", "listen", "heard", "activate")):
                if "listen" in step:
                    if listener is None:
                        listener = Listener(db.url)
                    else:
                        listener.again()
                    shown = "listening: what is said is written down from now on"
                elif "heard" in step:
                    shown = wait_heard(step, listener)
                elif "stage" in step:
                    shown = wait_stage(db, step, forms)
                elif "scene" in step:
                    shown = wait_scene(db, step, forms)
                else:
                    shown = activate(db, step, forms)
                print(f"  {number}. {shown}")
                record.ok(shown)
                continue
            if "time" in step or "where" in step:
                shown = pass_time(db, step["time"]) if "time" in step else where(db, step, forms)
                print(f"  {number}. {shown}")
                record.ok(shown)
                continue
            if "tool" not in step:
                after = test["steps"][number] if number < len(test["steps"]) else None
                shown = _dialogue_step(db, step, forms, after)
                print(f"  {number}. {shown}")
                record.ok(shown)
                continue
            options = _options(step, forms)
            print(f"  {number}. {step['tool']} {_short(options)}")
            clock = sets_clock(step["tool"], options)
            if clock:
                watch.pause()
            if _is_load(step["tool"], options):     # as a test's own save: with the game's questions answered,
                watch.pause()                       # until the player is there. An older clock is its own doing
                note = load_save(db, options["name"])
                answer = {"loaded": options["name"]}
                watch.start()
            else:
                remember_what_is_off(db, step["tool"], options, at_start)
                answer, note = _call(db, step["tool"], options, lambda: _stop_if_died(watch))
            why = watch.clock_was_set() if clock else ""
            if why:
                raise Reloaded(why)
            if note:
                print(f"       {note}")
            checked = []
            for path, want in step.get("expect", {}).items():
                ok, shown = check(answer, path, want)
                print(f"       {'ok  ' if ok else 'FAIL'} {shown}")
                if not ok:
                    raise Failed(f"{shown}")
                checked.append(shown)
            record.ok(_what(step, forms) + (f"\n  {note}" if note else "") + "".join(f"\n  ok {c}" for c in checked))
        _stop_if_died(watch)            # after the last step
        if listener is not None:        # it hears nothing in a frozen game either: that is no proof of silence
            _give_up_if_frozen(db)
    except (Failed, Busy) as e:
        if isinstance(e, Busy):         # it fails this test; the next one that loads a save of its own goes on
            db.busy = str(e)
            if e.frozen:                # but none can in a game that stands still
                db.gone = str(e)
        elif not isinstance(e, (Gone, Reloaded)) and not getattr(db, "gone", ""):
            try:                        # whatever the step says: in a frozen game most of them only see no change
                _give_up_if_frozen(db)
            except Gone as frozen:
                e = Gone(f"{e}: {frozen}")
        if not isinstance(e, (Gone, Reloaded)) and not getattr(db, "gone", ""):
            # A step that failed on a reading from an older game (it loaded while the step waited) fails
            # for that reason, not for what it read.
            try:
                why = watch.trouble()
            except Gone as gone:
                why, e = "", gone
            if why:
                e = Reloaded(why)
        if listener is not None:
            listener.stop(out_dir)
            listener = None
        print(f"  FAILED: {e}")
        record.fail(str(e))
        if doctor is not None and not isinstance(e, (Gone, Reloaded)) and not getattr(db, "gone", ""):
            # The quest doctor, now, while the game is still as the test failed: before the menus are
            # closed and the next test loads its save. Not after a reload (Reloaded): it would read the older game. It only reads, says what it found under the
            # failure, and never raises or changes the result (mpm/doctor_on_failure.py).
            doctor(db, test, out_dir, record, str(e))
        if not isinstance(e, (Gone, Reloaded)) and not getattr(db, "gone", ""):
            picture_of_failure(db, shots, out_dir, record)      # after the doctor: it can take some seconds
        _tidy(db)       # don't leave the next test behind an open menu, or in the middle of a conversation
        return False
    finally:
        if listener is not None:
            listener.stop(out_dir)
    _tidy(db)
    db.switched.difference_update(switches_used(test["steps"]))     # as the test itself left them
    print("  passed")
    record.passed()
    return True


def log_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return -1


def new_log_errors(path: str, since: int, scripts, plugins) -> list:
    """Our entries that are errors, among what the Papyrus log gained since `since` bytes."""
    if since < 0 or not os.path.isfile(path):
        return []
    with open(path, "rb") as f:
        f.seek(since if os.path.getsize(path) >= since else 0)    # a smaller log: the game started a new one
        text = f.read().decode("cp1252", errors="replace")
    return [e for e in papyrus_log.ours(text, scripts, plugins) if papyrus_log.kind(e) == "error"]
