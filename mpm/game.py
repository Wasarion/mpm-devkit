"""Starting and quitting the game for a test session: `mpm game start|stop|status`, and
`mpm test --start-game`.

By hand, a test session is some eight steps: take the lock, check MO2's profile, have MO2 start
SKSE, wait for the main menu, run the tests, quit the game, wait until it has gone, release the
lock. Each one can be forgotten. Here the kit does them.

start:
1. Refuses unless MO2 runs with its Moth Priest plugin (mpm/mo2live.py), has the Mod Dev profile
   open (the kit never switches MO2's profile) and isn't set to look-only; no game, Creation Kit or
   xEdit is running (the lock's own way to tell: lock.programs_running); and the "game_executable"
   setting (default "SKSE") names an entry of MO2's list of executables that runs the game.
2. Takes the PC's lock for the game (mpm/lock.py). Like `mpm lock take`, the lock follows the
   session's own program (lock.session_process), not this command, which ends in a minute.
3. Asks MO2 to run that entry, with the arguments set in MO2.
4. Waits until DevBench answers in the game, its menu list shows the Main Menu, and the game has
   loaded its data (at_main_menu). The Main Menu alone isn't enough: the game opens it early, behind
   its logo, while the data still loads.
   Seen on the PC, 14 Dec 2026: about 40 s. At the main menu /api/health gives a rising "frame" and
   "lastLifecycle": "dataLoaded", and the menu list gives "openMenus": ["Cursor Menu", "Mist Menu",
   "Fader Menu", "Main Menu"].
If a step after 2 fails and no game is running, the lock is released again. While a game runs, the
lock stays: `game stop` quits it.

stop: sends the console's qqq through DevBench (the game ends within a few seconds, and never
saves), waits until the game's process has gone, then releases the lock if this owner holds it for the
game (a lock for the Creation Kit or xEdit is left as it is). If
DevBench doesn't answer, or the process stays, it says so and leaves the lock held. It stops a
process only with --kill, and then only the game's own (SkyrimSE.exe). A game that another
session holds the lock for is not quit.

mpm test --start-game (ForTests) quits the game it started also when it is frozen (as --kill does), and
starts it again when it crashes or freezes in the middle of the run, twice at most. In a long run it also
gives the tests a fresh game after every FRESH_AFTER of them, because the game keeps some memory at every
loaded save and in every test (24 Dec 2026: 0.14 GB for a load alone, about 0.4 GB for a whole test; after some
150 tests Windows had no memory left, and the game crashed).

use_lock: mpm test, live and test-save look at the lock before they use a game that runs already.

Neither loads a save or changes a file. Both do something only when asked by name; `mpm test`
without --start-game starts nothing.
"""
import os
import time

from . import ingame, lock, mo2live, mo2sync, xedit

PROFILE = mo2sync.PROFILE       # "Mod Dev": the only MO2 profile the game is started in
MAIN_MENU = "Main Menu"
LOADING_MENU = "Loading Menu"
DATA_LOADED = "dataLoaded"      # /api/health's "lastLifecycle" once the game has loaded its data
QUIT = "qqq"                    # the console's quit: the game ends at once and never saves
GAME_EXE = "SkyrimSE.exe"       # the game's own process: the only one --kill ever stops

# The waits, in seconds. The tests make them short (helpers.short_waits_for_a_pretend_game).
PROCESS_SECONDS = 60.0          # for the game's process to show up after MO2 was asked
START_SECONDS = 180.0           # from asking MO2 until the main menu shows (seen: about 40 s)
START_POLL = 2.0                # between two looks while the game starts
STOP_SECONDS = 60.0             # for the game's process to end after qqq (seen: a few seconds)
STOP_POLL = 0.5                 # between two looks while the game quits
LOOK_SECONDS = 10.0             # how long one look at DevBench may take


class Refused(ingame.Refused):
    """Nothing was started or stopped. Exit code 2."""


class Failed(ingame.Failed):
    """Something went wrong after MO2 was asked to start the game, or the game to quit. Exit code 1."""


# ---------------------------------------------------------------- the PC (the tests replace these)

def is_open(kind: str) -> bool:
    """Is the game ("game"), the Creation Kit ("ck") or xEdit ("xedit") running? Asked the way the
    lock asks (lock.RUNS names each kind's programs). If that can't be told, it counts as running."""
    return lock.programs_running(kind)


def game_pids() -> list:
    """The process ids of the game's own process (SkyrimSE.exe)."""
    from . import win32     # Windows only
    return win32.pids_of(GAME_EXE)


def kill(pid: int) -> bool:
    """Stop one process at once. A stopped game writes nothing more: no save."""
    from . import win32     # Windows only
    return win32.kill(pid)


# ---------------------------------------------------------------- who and where

def default_owner(session=None) -> str:
    """The lock's owner name when --owner isn't given: MPM_LOCK_OWNER (a session's own name), else
    "mpm game (session N)". N is the process id of the session's own program (lock.session_process),
    the same for every command of one session: so `game stop` finds the lock `game start` took,
    and two sessions never share a name. session: that process id, when the caller has it already. It can't be
    found any more once the shell a run was started from has ended, so a run settles its name once (ForTests)."""
    named = os.environ.get("MPM_LOCK_OWNER")
    if named:
        return named
    session = session or lock.session_process()
    return f"mpm game (session {session})" if session else "mpm game"


def look(url: str) -> tuple:
    """One look at the game through DevBench. Only reads. Returns (health, menus):
    health: what /api/health says ({"frame": 9301, "lastLifecycle": "dataLoaded", ...}), or None
            when DevBench doesn't answer (the game isn't running, or is only just starting);
    menus:  the names of the open menus, or None when DevBench gives no list (too busy to answer)."""
    db = ingame.DevBench(url, timeout=LOOK_SECONDS, again=0)
    try:
        health = db.health()
    except mo2sync.Refused:
        return None, None
    try:
        menus = db.tool("menu", {"action": "list"}).get("openMenus") or []
    except ingame.Failed:
        return health, None
    return health, [m for m in menus if isinstance(m, str)]


def at_main_menu(health, menus) -> bool:
    """Is the game at its main menu, ready for a save to be loaded? The Main Menu is open, nothing
    is loading, and the game's data is loaded: /api/health's "lastLifecycle" says "dataLoaded" (a
    DevBench that doesn't say what happened last isn't asked that)."""
    if health is None or menus is None or MAIN_MENU not in menus or LOADING_MENU in menus:
        return False
    return health.get("lastLifecycle") in (None, DATA_LOADED)


def status_lines(cfg) -> list:
    """Two lines: is the game running, and where is it (main menu, in a save); who has the lock.
    Only reads: MO2 isn't asked, and the lock isn't taken or released."""
    if not is_open("game"):
        where = "The game isn't running."
    else:
        health, menus = look(cfg.devbench)
        if menus is None:
            where = (f"The game is running, but DevBench doesn't answer at {cfg.devbench} (still starting or "
                     "loading, or DevBench is off).")
        elif MAIN_MENU in menus:
            where = "The game is running, at the main menu (no save is loaded)."
        else:
            try:
                state = ingame.DevBench(cfg.devbench, timeout=LOOK_SECONDS, again=0).tool("inspect", {"kind": "state"})
                loaded = state.get("playerLoaded")
            except (mo2sync.Refused, ingame.Failed):
                loaded = None
            where = ("The game is running, and a save is loaded." if loaded else
                     "The game is running, with no save loaded (it may be loading one).")
    try:
        state = lock.Ledger(lock.folder(cfg)).status()
    except lock.LedgerError as e:
        return [where, f"Lock: {e}"]
    holder = state["holder"]
    if not holder:
        return [where, "Lock: free."]
    return [where, f"Lock: {lock.describe(holder, time.time())}" + ("" if state["stale"] else " (stale)") + "."]


def use_lock(cfg, owner: str = "") -> None:
    """Before mpm test, live or test-save uses a game that runs already: refused while another session that
    still runs holds the PC's lock, or two of them would play in one game. Our own lock is marked as in use.
    Nobody holds it (a game started by hand), or it was forgotten: go on, and take nothing.
    Ours: our name, or one the kit made up (lock.is_default_name: one session gets "mpm game", "mpm ck (session
    N)"... for its different commands), unless it follows another process that still runs."""
    ledger = lock.Ledger(lock.folder(cfg))
    try:
        state = ledger.status()
        holder = state["holder"]
        if not holder or not state["stale"]:
            return
        name, session = holder.get("owner"), lock.session_process()
        ours = name == (owner or default_owner(session))
        theirs = holder.get("pid")
        if (ours or lock.is_default_name(name)) and (
                not theirs or theirs == session or not ledger.alive(theirs, holder.get("pid_started"))
                or (ours and session is None)):         # our name, and this command can't tell its own session
            ledger.touch(name)
            return
        forgotten = ledger.if_forgotten(holder)
    except lock.LedgerError as e:
        raise Refused(str(e)) from None
    who = lock.describe(holder, time.time())
    raise Refused((f"{who}{lock.same_name(name)}." if ours else
                   f"the game is another session's now: {who}. Wait until it is done with it. If that is you: "
                   f"--owner \"{name}\".") + (f" {forgotten}" if forgotten else ""))


# ---------------------------------------------------------------- start

def _program(binary: str) -> str:
    """A path's file name, whichever way its slashes go."""
    return binary.replace("\\", "/").rsplit("/", 1)[-1]


def check_start(cfg, may_run: bool = False) -> tuple:
    """Everything checked before the game may be started. Returns (the link to MO2, the title of the
    game's entry in MO2's list of executables), or raises Refused. Starts and changes nothing.
    may_run: the game may be running now (it is about to be quit, to start a fresh one)."""
    link = mo2live.find(cfg.mo2)
    try:
        status = link.status() if link else None
    except mo2live.NotRunning:
        status = None
    except mo2live.Failed as e:
        raise Refused(f"MO2's Moth Priest plugin won't say which profile MO2 has open ({e})") from None
    if not isinstance(status, dict):
        raise Refused("MO2 isn't running with its Moth Priest plugin: open MO2 on the "
                      f"{PROFILE} profile first (the game is started through it)"
                      + ("." if cfg.mo2 else ', and set "mo2" in mpm.local.json to the path of ModOrganizer.exe.'))
    profile = status.get("profile")
    if profile != PROFILE:
        raise Refused(f"MO2 has the '{profile}' profile open: the kit starts the game in {PROFILE} only, and "
                      f"never switches MO2's profile. Switch MO2 to {PROFILE} yourself.")
    theirs, ours = status.get("instance_dir"), xedit.instance_dir(cfg.mo2_instance)
    if theirs and not mo2live.same_file(theirs, ours):
        raise Refused(f"the open MO2 works in another instance ({theirs}) than the kit's ({ours}, the "
                      "\"mo2_instance\" setting). Open the kit's instance in MO2.")
    if (status.get("safety") or {}).get("read_only"):
        raise Refused("MO2's Moth Priest plugin is set to look-only, so it may not start the game. Turn "
                      "look-only off in MO2 (the Moth Priest tab).")
    if is_open("game") and not may_run:
        raise Refused("the game is already running (py mpm.py game status says where it is; "
                      "py mpm.py game stop quits it).")
    for kind in ("ck", "xedit"):
        if is_open(kind):
            raise Refused(f"{'the Creation Kit' if kind == 'ck' else 'xEdit'} is running: one of the game, the "
                          "Creation Kit and xEdit at a time. Close it first.")
    try:
        executables = link.executables()
    except (mo2live.NotRunning, mo2live.Failed) as e:
        raise Refused(f"MO2's Moth Priest plugin didn't give MO2's list of executables ({e})") from None
    title = cfg.game_executable
    entry = next((e for e in executables if e.get("title") == title), None)
    if entry is None:
        raise Refused(f"MO2's list of executables has no \"{title}\" (the \"game_executable\" setting in "
                      "mpm.local.json; default \"SKSE\"). Its titles: "
                      + ", ".join(str(e.get("title")) for e in executables) + ".")
    program = _program(str(entry.get("binary", "")))
    if program.lower() not in [exe.lower() for exe in lock.RUNS["game"]]:
        raise Refused(f"MO2's \"{title}\" entry runs {program or 'nothing'}, not the game "
                      f"({' or '.join(lock.RUNS['game'])}): set \"game_executable\" to the game's entry.")
    return link, title


def _mo2_says(link, started: dict) -> str:
    """What MO2 knows of the program it started, as a sentence (or "")."""
    try:
        run = link.run_info(started.get("run_id")) or {}
    except (mo2live.NotRunning, mo2live.Failed):
        return ""
    if run.get("status") == "finished":
        return (f" MO2 says the program it started ended after {run.get('seconds', 0):g} s "
                f"(exit code {run.get('exit_code')}).")
    return f" MO2 says the program it started is {run.get('status')} (pid {run.get('pid')})." if run else ""


def _wait_for_main_menu(cfg, link, started: dict) -> float:
    """Wait until the game shows its main menu; returns how many seconds that took. Failed when no
    game process shows up, the game closes again, or the main menu doesn't show in time."""
    begin = time.monotonic()
    seen, missing = False, 0        # the game's process was seen; looks in a row without it since
    while True:
        running = is_open("game")
        seen = seen or running
        missing = 0 if running else missing + 1
        health, menus = look(cfg.devbench) if running else (None, None)
        if at_main_menu(health, menus):
            return time.monotonic() - begin
        waited = time.monotonic() - begin
        if seen and missing >= 2:
            raise Failed("the game closed again before it reached the main menu (a crash while starting, or a "
                         "message from SKSE: look at the screen).")
        if not seen and waited > PROCESS_SECONDS:
            raise Failed(f"no game process showed up within {PROCESS_SECONDS:.0f} s of asking MO2."
                         + _mo2_says(link, started) + " Look for a message from MO2 or SKSE on the screen.")
        if waited > START_SECONDS:
            if health is None:
                where = f"DevBench doesn't answer at {cfg.devbench}: is DevBench on in {PROFILE}?"
            elif menus is None:
                where = "DevBench answers, but the game is too busy to list its menus: still loading?"
            else:
                where = (f"its open menus: {', '.join(menus) or 'none'}; the last thing DevBench saw: "
                         f"{health.get('lastLifecycle')}")
            raise Failed(f"the game didn't reach the main menu within {START_SECONDS:.0f} s ({where}).")
        time.sleep(START_POLL)


def start(cfg, owner: str = "", say=print, session=None) -> None:
    """Start the game through the open MO2 and wait for its main menu, holding the lock for owner
    (default: default_owner()). Refused: nothing was started. Failed: MO2 was asked, and it went
    wrong; the lock is released again unless a game is running.
    session: the process the lock follows (default: lock.session_process())."""
    session = session or lock.session_process()
    owner = owner or default_owner(session)
    link, title = check_start(cfg)
    ledger = lock.Ledger(lock.folder(cfg))
    try:
        before = ledger.status()["holder"]
        had_it = bool(before) and before.get("owner") == owner      # taken by hand before: left to its owner
        held = ledger.take(owner, "game", pid=session)
    except (lock.Busy, lock.LedgerError) as e:
        raise Refused(str(e)) from None
    say(f"The lock is yours: {lock.describe(held, time.time())}.")
    reached = False
    try:
        try:
            started = mo2live.start(link, title, say=say)       # no arguments of ours: the ones set in MO2
        except mo2live.TimedOut as e:
            raise Failed(f"{e}, so the game wasn't started. If MO2 still shows a question about starting "
                         "it, answer No.") from None
        except mo2live.Failed as e:
            raise Refused(f"MO2 didn't start \"{title}\" ({e})") from None
        except mo2live.NotRunning:
            raise Failed("MO2 stopped answering before it started the game (was it closed?).") from None
        say(f"MO2 started \"{title}\" in the {PROFILE} profile. Waiting for the main menu "
            f"(up to {START_SECONDS:.0f} s)...")
        seconds = _wait_for_main_menu(cfg, link, started)
        reached = True
    finally:
        if not reached:
            _after_a_failed_start(ledger, owner, had_it, say)
    say(f"The game is at the main menu ({seconds:.0f} s). No save is loaded. "
        f"When you're done: py mpm.py game stop --owner \"{owner}\"")


def _after_a_failed_start(ledger, owner: str, had_it: bool, say) -> None:
    """The lock after a start that went wrong: released if no game runs (unless its owner held it
    before); kept while a game runs."""
    if is_open("game"):
        say(f"A game is running, so the lock stays yours. To quit it: py mpm.py game stop --owner \"{owner}\"")
    elif had_it:
        say("No game is running. You held the lock before, so it stays yours.")
    else:
        try:
            ledger.release(owner)
            say("No game is running: the lock is released.")
        except (lock.Busy, lock.LedgerError) as e:
            say(f"The lock couldn't be released: {e}")


# ---------------------------------------------------------------- stop

def _wait_until_gone(seconds: float) -> bool:
    """Wait up to this long for the game's process to end. True when it has."""
    end = time.monotonic() + seconds
    while is_open("game"):
        if time.monotonic() > end:
            return False
        time.sleep(STOP_POLL)
    return True


def stop(cfg, owner: str = "", force: bool = False, say=print) -> None:
    """Quit the game (qqq: nothing is saved), wait until its process has gone, and release the lock
    if owner holds it. force (--kill): if the game can't be asked, or doesn't go, stop its process.
    Refused: another session holds the lock for the game. Failed: the game is still running; the
    lock stays held."""
    owner = owner or default_owner()
    ledger = lock.Ledger(lock.folder(cfg))
    try:
        holder = ledger.status()["holder"]
    except lock.LedgerError as e:
        raise Refused(str(e)) from None
    if not is_open("game"):
        say("The game isn't running.")
    else:
        if holder and holder.get("owner") != owner and holder.get("runs") == "game":
            raise Refused(f"this game is another session's: {lock.describe(holder, time.time())}. Only its "
                          f"owner quits it (py mpm.py game stop --owner \"{holder['owner']}\", if that is you).")
        _quit(cfg.devbench, force, say)
    _give_back(ledger, holder, owner, say)


def _give_back(ledger, holder, owner: str, say) -> None:
    """Releases the lock if owner holds it for the game; else says whose it is."""
    if holder and holder.get("owner") == owner and holder.get("runs") != "game":
        say(f"Your lock isn't for the game, so it is left as it is: {lock.describe(holder, time.time())}.")
    elif holder and holder.get("owner") == owner:
        try:
            ledger.release(owner)
            say("The lock is released.")
        except (lock.Busy, lock.LedgerError) as e:
            say(f"The lock couldn't be released: {e}")
    elif holder:
        say(f"The lock isn't yours, so it is left as it is: {lock.describe(holder, time.time())}.")


def _quit(url: str, force: bool, say) -> None:
    """Ask the running game to quit, and wait for its process to end. Failed if it is still there."""
    db = ingame.DevBench(url, timeout=LOOK_SECONDS)
    why = ""
    try:
        db.health()
        db.tool("console", {"command": QUIT})
        say(f"Asked the game to quit ({QUIT}: nothing is saved).")
    except mo2sync.Refused:
        why = f"DevBench doesn't answer at {url}, so the game can't be asked to quit"
    except ingame.Failed:
        pass                    # it may have closed before it answered: the wait below tells
    gone = not why and _wait_until_gone(STOP_SECONDS)
    if not gone and not why:
        why = f"the game is still running {STOP_SECONDS:.0f} s after it was asked to quit"
    if not gone and force:
        try:
            pids = game_pids()
        except OSError as e:
            raise Failed(f"{why}, and its process can't be stopped ({e}). The lock stays held. "
                         "Try again, or close the game by hand.") from None
        for pid in pids:
            kill(pid)
        say(f"{why[0].upper()}{why[1:]}: stopped {GAME_EXE} (--kill). A stopped game saves nothing.")
        gone = _wait_until_gone(STOP_SECONDS)
        why = f"{GAME_EXE} is still running after --kill"
    if not gone:
        raise Failed(f"{why}. The lock stays held. Close the game by hand, or stop its process with "
                     "py mpm.py game stop --kill (nothing is saved); then run game stop again.")
    say("The game has quit.")


# ---------------------------------------------------------------- mpm test --start-game

class ForTests:
    """What `mpm test --start-game` needs: start the game for a test run when it isn't running, start it
    again when it crashes or freezes, and quit it when the run ends, however it ends. A game that runs
    already (or wanted False: no --start-game) isn't this run's to start or quit: then it only looks at the
    PC's lock (use_lock)."""
    RESTARTS = 2                    # in one run: a game that keeps crashing has something wrong with it
    FRESH_AFTER = 30                # tests in one game: more, and it takes more and more memory

    def __init__(self, cfg, wanted: bool, owner: str = ""):
        self.cfg, self.wanted, self.owner = cfg, wanted, owner
        self.session = None         # the process the lock follows
        if wanted:                  # both settled now, for the whole run: see default_owner
            self.session = lock.session_process()
            self.owner = owner or default_owner(self.session)
        self.started = False        # did this run start the game (so it is this run's to quit)?
        self.pids = None            # the process ids of the game this run started (None: can't be told)
        self.restarts = 0
        self.tests = 0              # begun in the game that runs now

    def start(self, needs_loaded: bool) -> None:
        """needs_loaded: a test has no save of its own to load, so it needs a save loaded already."""
        if not self.wanted:
            use_lock(self.cfg, self.owner)
            return
        if is_open("game"):
            use_lock(self.cfg, self.owner)
            print("--start-game: the game is already running, so the tests run in it, and it is left "
                  "running afterwards.")
            return
        if needs_loaded:
            raise Refused("--start-game starts the game at its main menu and loads no save, so each test must "
                          "load a save of its own (\"save\" on the test, or \"test_save\" in mod.json).")
        try:
            self._start()
            self.started = True
        except Failed:
            self.started = is_open("game")      # started, but stuck: quit it when the run ends
            raise

    def _start(self) -> None:
        self.tests = 0
        try:
            start(self.cfg, self.owner, session=self.session)
        finally:
            self.pids = (set(game_pids()) or None) if is_open("game") else set()

    def _another(self) -> bool:
        """Does a game run now that this run didn't start (opened by hand after the run's own had gone)?"""
        now = set(game_pids()) if self.pids is not None and is_open("game") else set()
        if not now or now & self.pids:
            return False
        print("A game is running that this run didn't start: it is left alone.")
        return True

    def restart(self, what: str = "The game crashed or froze") -> bool:
        """The game crashed or froze in the middle of the run (or what says): start it again, with the lock held all along.
        False when it isn't this run's game, was started again often enough, or doesn't come back."""
        if not self.started:
            return False
        if self.restarts >= self.RESTARTS:
            print(f"The game was started again {self.RESTARTS} times in this run already: not again.")
            return False
        if self._another():
            return False
        self.restarts += 1
        print(f"{what}: starting it again ({self.restarts} of at most {self.RESTARTS} times in a run).")
        try:
            if is_open("game"):
                _quit(self.cfg.devbench, True, print)
            self._start()
        except (Refused, Failed) as e:
            print(f"The game couldn't be started again: {e}")
            return False
        return True

    def fresh_due(self) -> bool:
        """Has the game this run started had its FRESH_AFTER tests? (Asked before each test.)"""
        return self.started and self.tests >= self.FRESH_AFTER

    def fresh(self) -> bool:
        """Quit the game this run started and start a new one, with the lock held all along. It isn't one of the
        RESTARTS: nothing went wrong. Everything that can refuse a start is looked at first: then False, and the
        tests go on in the old game. Failed: the old game is gone (or going), and the new one didn't come."""
        self.tests = 0              # whatever comes of it, not again before every test
        if self._another():
            return False
        try:
            check_start(self.cfg, may_run=True)
            holder = lock.Ledger(lock.folder(self.cfg)).status()["holder"]
            if not holder or holder.get("owner") != self.owner:
                raise Refused("the lock isn't this run's any more")
        except (Refused, lock.LedgerError) as e:
            print(f"No fresh game now, the tests go on in this one: {e}")
            return False
        print(f"{self.FRESH_AFTER} tests in this game: a fresh one for the next (the game keeps memory at every loaded save).")
        try:
            _quit(self.cfg.devbench, True, print)
            self._start()
        except (Refused, Failed) as e:
            raise Failed(f"the fresh game didn't come: {e}") from None
        return True

    def stop(self) -> None:
        """Quit the game if this run started it (once: asking again does nothing). A game that is frozen, and
        doesn't go when asked, is stopped (--kill): left there, it would hold the lock and block every run after
        this one. It is only ever the game this run started, and nothing is saved either way."""
        if not self.started:
            return
        self.started = False
        try:
            if self._another():         # only the lock is this run's
                ledger = lock.Ledger(lock.folder(self.cfg))
                _give_back(ledger, ledger.status()["holder"], self.owner, print)
            else:
                stop(self.cfg, self.owner, force=True)
        except (Refused, Failed, lock.LedgerError) as e:
            print(f"The game wasn't quit: {e}")
