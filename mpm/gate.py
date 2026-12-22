"""The safety gate: before mpm test (and mpm test-save) asks the game to DO something, it waits until
the game is free to take it.

A console command, a Papyrus call or a key press that lands while a save loads, while the game is
paused, behind an open menu or in the middle of a kill move can wedge a live game, or simply go
nowhere. So before each DevBench call that acts on the game, the gate looks, and while any of these
holds it waits and looks again (every POLL seconds, for up to WAIT seconds):
- a save (or a door) is loading: DevBench's /api/health says "lastLifecycle": "preLoadGame", or the
  menu list has the "Loading Menu" open;
- no save is loaded: the game is at its main menu, and the menu list names the "Main Menu" in "blockedBy",
  so it is caught as an open menu (below). The frame counter is no sign of it: at the main menu it is above
  0 and goes up. A "frame" below 0 is still read as "no save is loaded", but was never seen;
- the game doesn't move on: /api/health's "frame" is the same twice, GAP seconds apart (paused,
  its window in the background, a load or a save holding it);
- a menu is open: one DevBench names in the menu list's "blockedBy" (the Tutorial Menu, a message box,
  the Journal, the map, the dialogue...), or any menu in "openMenus" but the ones always on screen
  (OVERLAYS: the HUD, the cursor, the fader, the main menu's mist);
- the player is in a kill move: Papyrus Actor.IsInKillMove on the player (0x14) is true;
- DevBench answers a look with an error (504: the game's main thread didn't take the task).
When the wait runs out it raises Busy, which names what blocked it, and what to do about it (a message
box with its words and buttons). In mpm test that fails the test, and the next one that loads a save of its
own goes on; the run ends with exit code 3 (wait, and run it again) only when nothing was done at all, and
so does mpm test-save. When every look found the frames standing still, Busy says the game is frozen. When DevBench
doesn't answer at all it's NotRunning, a Refused: exit code 2 (the game isn't running: start it,
retrying alone won't help). Its message tells "nobody at DevBench's address" from "no answer in time"
(a frozen game). That is for a game that never answered in this run. One that answered and then
stopped has died mid-run: DevBench.tool (mpm/ingame.py) makes that the failure of the test it happens
in (ingame.Gone), the tests after it aren't tried, and the run ends as usual: summary, exit code 1.

Calls that only read are never gated: they're safe at any time, and the steps that wait for the game
read while it is busy. That includes the console commands that only print (PRINT_COMMANDS: sqv <quest>,
which a "snapshot" step sends for each quest); every other console command acts. What reads is listed
below, tool by tool, and kept narrow: a burst of screenshots, inspect's "draws", a Get.../Is.../Has...
function on a script type that isn't the game's own, and anything the kit doesn't know all act.

Some calls that act must not be gated either, or they would wait for themselves forever: closing a
menu, answering the game's question while a save loads, and the steps whose whole point is to act on
an open menu. They're in ALLOWED, each with its reason; of the key presses only the kit's own in a menu
it opened go through (pick's in the dialogue, and Right and Enter in the Wait menu of a "time" step).

What DevBench answers was seen on this PC (5 Dec, DevBench for SE): /api/health {"frame": 9301,
"lastLifecycle": "postLoadGame", "pendingTasks": 0, ...}; menu list {"openMenus": ["HUD Menu",
"Book Menu"], "blockedBy": [{"name": "Book Menu", "hint": ...}], "messageBoxOpen": false}.
Seen on 14 Dec 2026 (Skyrim SE 1.7.104.0, DevBench 1.41.0), when the Main Quest's 21 tests ran through
the gate for the first time:
- at the main menu /api/health's "frame" is above 0 and goes up (833, then 1409 a few seconds later) and
  "lastLifecycle" is "dataLoaded"; while the game starts they are 0 and null. The menu list there:
  {"openMenus": ["Cursor Menu", "Mist Menu", "Fader Menu", "Main Menu"], "blockedBy": [{"name": "Main Menu",
  "hint": "the game is at the main menu; load a save with game action=load or loadLast"}]};
- loads went through from the main menu and from inside the game; after a player.moveto the gate said
  "waiting: the game is busy (loading: the Loading Menu is open)" and the step then went on;
- IsInKillMove answered false each time (no check was skipped).
Not seen yet: a frame below 0, "preLoadGame", IsInKillMove answering true, and a frozen game. A DevBench that
leaves out the frame counter, or refuses IsInKillMove or gives no true/false for it, gets that check skipped,
said once.

The idea, its states and the exit codes 7 (busy) and 1 (not running) come from the safety gate in
skyrim-ai-assistant-toolkit v4.5.0 by WingedGuardian (MIT License): tools/devbench-cli.sh and its
DevBench skill. Only the ideas are used, written again in Python for the kit; no code is copied.
"""
import time

from . import mo2sync
from .ingame import MESSAGE_BOX, OWNER, Busy, timed_out     # OWNER: the owner pick() presses its keys as

WAIT = 60.0         # seconds a call waits for the game to be free
POLL = 1.0          # seconds between looks
GAP = 0.3           # seconds between the two looks at the frame counter

LOADING_MENU = "Loading Menu"
MAIN_MENU = "Main Menu"
PAUSED = "paused: the game's frames don't advance"
OVERLAYS = {"HUD Menu", "Cursor Menu", "Fader Menu", "Mist Menu"}   # on screen with the game going on
PLAYER = "0x14"

# Tools and actions that only read. Everything else acts: a tool, an action, a kind of inspect or a
# script type the kit doesn't know too.
READ_TOOLS = {"ping"}
READ_ACTIONS = {"menu": {"list", "describe"},
                "game": {"list", "getAlwaysActive", "getTimeScale", "getDifficulty"},
                "input": {"capabilities", "status"},
                "console": {"read"},        # gives the last captured output again; it runs nothing
                "papyrus": {"list", "describe"}}
# capture: one frame (no action, "capture" or "screenshot") and a burst's progress ("status") only read.
# A burst acts (with "fixedFps" it changes the engine's time step while it runs), and so does
# "cleanup": true (it deletes the game's own screenshot file).
CAPTURE_READS = {None, "capture", "screenshot", "status"}
# inspect: the kinds that only read. Not "draws" (its first call puts hooks in the renderer, and "reset"
# starts its count again), and not a kind some mod added to DevBench: the kit can't know what that does.
READ_KINDS = {"state", "health", "vm", "scene", "mods", "player", "inventory", "quests", "effects", "refs",
              "lights", "nodes", "budget", "registrants", "screenshots", "extensions"}
# Papyrus: a function named Get..., Is... or Has... only reads, on the game's own script types (and
# SKSE's UI). On any other script, a mod's own too, the name proves nothing: that call acts.
READ_FUNCTIONS = ("Get", "Is", "Has")
READ_SCRIPTS = {"quest", "actor", "objectreference", "scene", "form", "game", "utility", "ui",
                "cell", "location", "globalvariable"}       # lower case: Papyrus doesn't mind the case
# Console commands that only print, by their first word. Short on purpose: only what the kit sends itself,
# sqv <quest> (ShowQuestVars: a "snapshot" step in mpm/snapshot.py, mpm/quest_doctor.py, and a test's forms
# that name whoever fills an alias, mpm/alias_forms.py).
PRINT_COMMANDS = {"sqv", "showquestvars"}

# Calls that act, but must go through while the game is busy: (tool, action) -> why.
ALLOWED = {
    ("menu", "close"): "closes a menu: waiting for no menu to be open would never end (bye)",
    ("menu", "accept"): "answers the open message box, like the game's question while a save loads (load_save)",
    ("menu", "autoDismiss"): "hides menus as they open: a Tutorial Menu may be open already",
    # At the main menu the frames do go on (seen 14 Dec 2026): what would hold a load back there is the
    # "Main Menu" itself, which DevBench lists in "blockedBy". A load must also go while another menu is open.
    ("game", "load"): "loads a test save: also from the main menu, which the gate takes for an open menu",
    ("game", "setAlwaysActive"): "a setting of the game's window, not of the world (keep_running, also at the main menu)",
}
KIT_KEYS = "the kit's own key presses in a menu it opened (pick's dialogue, wait_hours' Wait menu)"
# All pick presses: the arrows to the topic, and E to choose it. And wait_hours' in the Wait menu it saw
# open: Right for another hour, Enter to wait. Not T, which opens that menu: it waits for a free game.
PICK_KEYS = {"Up", "Down", "E", "Right", "Enter"}


class NotRunning(mo2sync.Refused):
    """DevBench doesn't answer: the game isn't running. Exit code 2.
    error: what the look failed with (DevBench.tool reads it, for a game that stops mid-run)."""

    def __init__(self, text: str, error=None):
        super().__init__(text)
        self.error = error


def acts(name: str, options: dict) -> bool:
    """Does this DevBench call change the game (True), or only read it?"""
    action = options.get("action")
    if action is not None and not isinstance(action, str):
        return True                                 # no action DevBench has: it acts, to be safe
    if name in READ_TOOLS or action in READ_ACTIONS.get(name, ()):
        return False
    if name == "capture":
        return action not in CAPTURE_READS or bool(options.get("cleanup"))
    if name == "inspect":
        kind = options.get("kind")
        return not (isinstance(kind, str) and kind in READ_KINDS)
    if name == "wait":
        return "hours" in options                   # "ms" and "until" only pause; "hours" passes game time
    if name == "console":
        return not (action in (None, "exec") and _only_prints(options.get("command")))
    if name == "papyrus":
        script, function = options.get("script"), options.get("function")
        reads = (action == "call" and isinstance(script, str) and script.lower() in READ_SCRIPTS
                 and isinstance(function, str) and function.startswith(READ_FUNCTIONS))
        return not reads
    return True


def _only_prints(command) -> bool:
    """Is this console command one that only prints (PRINT_COMMANDS)? One command, not several with ';'."""
    if not isinstance(command, str) or ";" in command:
        return False
    words = command.split()
    return bool(words) and words[0].lower() in PRINT_COMMANDS


def allowed(name: str, options: dict):
    """Why this call that acts goes through without waiting, or None when it waits."""
    if name == "input":
        return KIT_KEYS if _pick_key(options) else None
    action = options.get("action")
    return ALLOWED.get((name, action)) if isinstance(action, str) else None


def _pick_key(options: dict) -> bool:
    """Is this a key press exactly as pick or wait_hours sends it (ingame._key)? One tap of one of
    PICK_KEYS on the keyboard, as the kit's owner, and nothing more: naming the kit's owner alone lets
    nothing through."""
    key = options.get("key")
    return isinstance(key, str) and key in PICK_KEYS and \
        options == {"action": "tap", "device": "keyboard", "key": key, "owner": OWNER}


class Gate:
    def __init__(self, wait: float = None, poll: float = None, gap: float = None, say=print):
        self.wait = WAIT if wait is None else wait
        self.poll = POLL if poll is None else poll
        self.gap = GAP if gap is None else gap
        self.say = say
        self.skipped = set()        # checks this DevBench can't do, said once
        self.menus = []             # the menus that blocked at the last look

    def before(self, db, name: str, options: dict) -> None:
        """Returns once the call may go; raises Busy or NotRunning."""
        if not acts(name, options) or allowed(name, options):
            return
        deadline = time.monotonic() + self.wait
        said, still = "", True      # still: at every look so far, the game's frames stood still
        while True:
            why = self.busy(db)
            if not why:
                return
            still = still and why.startswith(PAUSED)
            if why != said:
                self.say(f"       waiting: the game is busy ({why})")
                said = why
            if time.monotonic() >= deadline:
                busy = Busy(f"the game was busy for {self.wait:.0f} s ({why}), so {_short(name, options)} wasn't "
                            f"sent. {self._what_to_do(db, still)}")
                busy.frozen = still
                raise busy
            time.sleep(self.poll)

    def _what_to_do(self, db, still: bool) -> str:
        """What gets the game free again, for what blocked it at the last look."""
        if still:
            return ("Its frames stood still all that time: most likely the game is frozen. Quit it with "
                    "py mpm.py game stop --kill (nothing is saved), then start it again.")
        if MESSAGE_BOX in self.menus:
            code, box = self._look(db, "POST", "/api/tool/menu", {"action": "describe"})
            if code != 200 or not isinstance(box, dict) or not box.get("bodyText"):
                return "A message box is open: answer it in the game."
            text = " ".join(str(box["bodyText"]).split())
            buttons = ", ".join(f"{n} = {b}" for n, b in enumerate(box.get("buttons") or []))
            return (f"The message box asks: '{text}' (its buttons: {buttons}). Answer it with "
                    "{\"tool\": \"menu\", \"args\": {\"action\": \"accept\", \"index\": N}} as a step, or "
                    "tool(\"menu\", action=\"accept\", index=N) in mpm live; or load a save.")
        if MAIN_MENU in self.menus:
            return "No save is loaded: load a save first (\"save\" on the test, or load() in mpm live)."
        return "Wait until the game is free, then run it again."

    def _look(self, db, method: str, path: str, body=None):
        try:
            return db._ask(method, path, body)
        except OSError as e:
            if timed_out(e):        # somebody is at the address, but gave no answer in time
                raise NotRunning(f"the game didn't answer DevBench's look within {db.timeout:g} s ({db.url}): it is "
                                 "frozen, still starting, or has crashed. Look at the game; start it again from "
                                 "MO2 (Mod Dev profile) if it's gone.", e) from None
            raise NotRunning(f"the game isn't running with DevBench ({db.url} doesn't answer). "
                             "Start the game from MO2 (Mod Dev profile) and load a save.", e) from None

    def _skip(self, check: str, why: str) -> None:
        if check not in self.skipped:
            self.skipped.add(check)
            self.say(f"       note: {why}, so the gate can't check {check}")

    def busy(self, db) -> str:
        """What keeps the game busy right now, in words; "" when it's free."""
        self.menus = []
        code, first = self._look(db, "GET", "/api/health")
        if code != 200:
            return f"DevBench answered {code}: {_error(first)}"
        time.sleep(self.gap)
        code, health = self._look(db, "GET", "/api/health")
        if code != 200:
            return f"DevBench answered {code}: {_error(health)}"
        if health.get("lastLifecycle") == "preLoadGame":
            return "a save is loading"
        frame, before = health.get("frame"), first.get("frame")
        if isinstance(frame, int) and isinstance(before, int):
            if frame < 0:       # never seen in the game (14 Dec 2026): the main menu is caught by "blockedBy" below
                return "no save is loaded"
            if frame == before:
                return f"{PAUSED} (frame {frame})"
        else:
            self._skip("whether the game is paused", "this DevBench's /api/health has no frame counter")

        code, menus = self._look(db, "POST", "/api/tool/menu", {"action": "list"})
        if code != 200:
            return f"DevBench answered {code}: {_error(menus)}"
        open_menus = [m for m in menus.get("openMenus") or [] if isinstance(m, str)]
        if LOADING_MENU in open_menus:
            return "loading: the Loading Menu is open"
        blocking = [b.get("name") for b in menus.get("blockedBy") or [] if isinstance(b, dict) and b.get("name")]
        blocking += [m for m in open_menus if m not in OVERLAYS and m not in blocking]
        self.menus = blocking
        if blocking:
            return ("a menu is open: " if len(blocking) == 1 else "menus are open: ") + ", ".join(blocking)

        code, answer = self._look(db, "POST", "/api/tool/papyrus", {"action": "call", "script": "Actor",
                                                                   "function": "IsInKillMove", "self": {"form": PLAYER}})
        if 400 <= code < 500:       # DevBench refused the call itself: asking again won't change that
            self._skip("for a kill move", f"DevBench refused Actor.IsInKillMove ({code}: {_error(answer)})")
            return ""
        if code != 200:
            return f"DevBench answered {code}: {_error(answer)}"
        if answer.get("returned") is True:
            return "the player is in a kill move"
        if answer.get("returned") is not False:
            self._skip("for a kill move", "Actor.IsInKillMove gave no true or false")
        return ""


def _error(answer) -> str:
    if not isinstance(answer, dict):
        return str(answer)[:200]
    return str(answer.get("error") or answer.get("reason") or answer)[:200]


def _short(name: str, options: dict) -> str:
    what = options.get("command") or options.get("function") or options.get("action") or ""
    return f"'{name} {what}'" if what else f"'{name}'"
