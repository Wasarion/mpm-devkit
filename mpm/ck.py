"""Driving the open Creation Kit by code, with the words a script for `mpm ck` can use.

The Creation Kit stays the tool we build in: this opens the same windows, types in the same boxes and presses
the same buttons as a person. What it saves is the looking. Clicking through pictures of the screen took a Claude
session four tenths of all its work (16 to 20 Dec 2026); Part F's dialogue, stages and aliases were then made
with the first version of these words, without clicking on a single picture.

    quest("MPM_MQ_Mora"); tab("Player Dialogue"); branch("MPM_MQ_MoraBranch"); show(topics())
    info("MPM_MQ_MoraTopicWhy", ["Bring it to me."], [("GetIsID", "MPM_MQ_MoraVoice")], links=["MPM_MQ_MoraTopicGet"])
    ok(); save()

It stands on AgentCreationKit by IronAdamant (MIT License, https://github.com/IronAdamant/AgentCreationKit): a
separate program on the PC ("agent_creation_kit" in mpm.local.json is its folder), never part of the kit. That
reads the CK's lists and places references; the quest, dialogue and alias windows here are ours.

Some boxes only take real typing and clicks, so a script moves the mouse: nobody should use the PC meanwhile.
"""
import ctypes
import fnmatch
import functools
import math
import os
import sys
import time

from . import game, lock, mo2live, mo2sync, xedit
from . import plugin as plugin_file

START_SECONDS = 240.0
LOAD_SECONDS = 600.0
# The numbers the CK gives its boxes and lists (read from its windows, CK 1.7.99)
TABS, SCRIPTS, SCRIPT_FILTER = 1777, 5401, 5507
STAGES, LOG_ENTRIES, JOURNAL, ALIASES, TOPICS, INFOS = 2172, 2173, 1445, 5299, 1448, 1449
RESPONSES, CONDITIONS, LINKS, GOODBYE, RESPONSE_TEXT, FRAGMENT = 1454, 4000, 1456, 2202, 2167, 5463
FUNCTION, FUNCTION_PARAM, PARAM_1, PARAM_2, COMPARE_VALUE = 4001, 2186, 4011, 4012, 4004
CELL_FILTER, INITIALLY_DISABLED, BOX_ACTIVATION, BOX_SIZE = 2584, 4019, 5741, (2601, 2602, 2603)
BRANCHES = 5338
OBJECT_TREE, OBJECT_LIST, OBJECT_FILTER = 2093, 1041, 2581
LONGEST_LINE = 150
OK_LOOKS = 120      # how often a window is looked at after OK, four times a second: 30 seconds
LIST = "SysListView32"
YES_NO = {"Yes": 6, "No": 7}    # Windows' own numbers for these buttons, in any language (Ja and Nej on our PC)
BM_CLICK = 0x00F5               # the message that clicks a button
TOOL_WINDOWS = ("Cell View", "Object Window", "Log Window", "Layers", "Warnings")     # always open: no dialogs
COMPACT = "Compact Active File Form IDs"
CRASH = "Crash Report"          # the window of a crashed CK: until somebody closes it, its process runs on
GONE_SECONDS = 10.0     # how long a Creation Kit without any window may take to end
GONE = ("{what}: all work since the last save() is lost. "
        "Release its lock with py mpm.py ck --stop{owner}, open it again with --start, and look what the plugin has.")


class Refused(mo2sync.Refused):
    """Nothing was done. Exit code 2."""


class Failed(Exception):
    """The Creation Kit didn't do what a word asked. Exit code 1."""


def agent_kit(cfg):
    """AgentCreationKit's modules (session, inputs, win32), from its own folder on this PC."""
    folder = cfg.agent_creation_kit
    if not folder or not os.path.isfile(os.path.join(folder, "ack", "ck", "session.py")):
        raise Refused("AgentCreationKit isn't found: clone https://github.com/IronAdamant/AgentCreationKit and set "
                      "\"agent_creation_kit\" in mpm.local.json to its folder.")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    from ack import win32
    from ack.ck import inputs, session
    return session, inputs, win32


def is_ours(cfg, name: str) -> bool:
    return any(fnmatch.fnmatch(name.lower(), p.lower()) for p in cfg.own_plugins)


def wait_for(test, seconds: float, what: str, every: float = 0.5):
    end = time.monotonic() + seconds
    while True:
        found = test()
        if found:
            return found
        if time.monotonic() > end:
            raise Failed(f"{what} (waited {seconds:g} s)")
        time.sleep(every)


def message_boxes(windows) -> list:
    """(handle, title, text, its buttons) of each message box among the CK's windows: only buttons and text on it."""
    found = []
    for w in windows:
        buttons = [c.text for c in w.controls if c.cls == "Button"]
        if w.cls == "#32770" and buttons and all(c.cls in ("Button", "Static") for c in w.controls):
            found.append((w.hwnd, w.title, " ".join(c.text for c in w.controls if c.cls == "Static" and c.text), buttons))
    return found


def _quoted(boxes) -> str:
    return "; ".join(f"{title}: {text}" for _, title, text, _ in boxes)


def _how_to_answer(boxes) -> str:
    return " ".join(f'answer("{title}", "{"OK" if len(buttons) == 1 else "No"}") closes it.' for _, title, _, buttons in boxes)


# --- starting and stopping ------------------------------------------------------------------------------
def start(cfg, plugin: str, owner: str, say=print, as_is: bool = False) -> None:
    """Starts the CK through the open MO2 (Mod Dev), under the lock, and loads one of our plugins as the active file.
    Refuses when the repo has a newer plugin than MO2, whose plugin it opens (as_is: opens it all the same)."""
    if not is_ours(cfg, plugin):
        raise Refused(f"'{plugin}' isn't one of our plugins (own_plugins: {', '.join(cfg.own_plugins)}).")
    note = "" if as_is else mo2sync.before_the_ck(cfg, plugin)
    if note:
        say(note)
    agent_kit(cfg)
    link, _ = game.check_start(cfg)
    entry = next((e for e in link.executables() if str(e.get("binary", "")).replace("\\", "/").rsplit("/", 1)[-1].lower()
                  == xedit.CK_EXES[0].lower()), None)
    if entry is None:
        raise Refused("MO2's list of executables has no entry for CreationKit.exe.")
    ledger = lock.Ledger(lock.folder(cfg))
    try:
        held = ledger.take(owner, "ck", pid=lock.session_process())
    except (lock.Busy, lock.LedgerError) as e:
        raise Refused(str(e)) from None
    say(f"The lock is yours: {lock.describe(held, time.time())}.")
    done = False
    try:
        mo2live.start(link, entry["title"], say=say)
        kit = wait_for(lambda: attach(cfg), START_SECONDS, "the Creation Kit didn't show its window")
        say("The Creation Kit is open. Loading the plugin (about a minute)...")
        time.sleep(3)
        kit.load_plugin(plugin)
        say(f"{plugin} is loaded, as the active file. When you're done: py mpm.py ck --stop --owner \"{owner}\"")
        done = True
    finally:
        if not done:
            if lock.programs_running("ck"):
                say(f"The Creation Kit is running, so the lock stays yours: py mpm.py ck --stop --owner \"{owner}\"")
            else:
                ledger.release(owner)
                say("No Creation Kit is running: the lock is released.")


def _gone(ledger, holder: dict) -> bool:
    """Has the session that took this lock ended?"""
    return bool(holder.get("pid")) and not ledger.alive(holder["pid"], holder.get("pid_started"))


def check_owner(ledger, holder: dict, owner: str, command: str) -> None:
    """Refuses when the lock is another session's, with the command that works. Ours: our name, or this very session took
    it under another name (when Windows tells which session that was), or it has a name the kit made up itself
    ("mpm ck (session 1234)") and that session has ended."""
    if holder.get("owner") == owner or holder.get("pid") and holder["pid"] == lock.session_process():
        return
    if str(holder.get("owner")).startswith("mpm ck") and _gone(ledger, holder):
        return
    raise Refused(f"the lock is another session's: {lock.describe(holder, time.time())}. If that is you: "
                  f"py mpm.py ck {command} --owner \"{holder.get('owner')}\"")


def _for_the_ck(holder: dict) -> None:
    """Refuses when the lock is for another program: the game may be running under it."""
    if holder.get("runs") != "ck":
        raise Refused(f"the lock isn't for the Creation Kit: {lock.describe(holder, time.time())}. For the game: "
                      f"py mpm.py game stop --owner \"{holder.get('owner')}\"")


def stop(cfg, owner: str, discard: bool = False, say=print) -> None:
    """Closes the CK and releases the lock. With work that isn't saved (a * in its title) only when discard says so."""
    ledger = lock.Ledger(lock.folder(cfg))
    holder = ledger.status()["holder"]
    if holder:
        check_owner(ledger, holder, owner, "--stop" + (" --discard" if discard else ""))
        _for_the_ck(holder)
    if not lock.programs_running("ck"):
        say("The Creation Kit isn't running.")
    elif not holder:
        raise Refused("this Creation Kit wasn't opened under a lock of yours, so it may hold somebody's work: close it by hand.")
    else:
        kit = attach(cfg)
        if kit is None:
            raise Failed("the Creation Kit has no window yet: try again in a moment")
        if kit.unsaved() and not discard and not kit.crashed():
            raise Refused("there is work in the Creation Kit that isn't saved: save() it in a script, or --discard to throw it away.")
        kit.close()
        wait_for(lambda: not lock.programs_running("ck"), 60, f"the Creation Kit (process {kit.pid()}) is still running. If it "
                 f"hangs, and you opened it: taskkill /PID {kit.pid()} /F, then --stop again")
        say("The Creation Kit is closed.")
    if holder:
        ledger.release(holder["owner"])
        say("The lock is released.")


def attach(cfg, say=print, out: str = ""):
    """The open Creation Kit as a Ck, or None while it has no main window."""
    session, inputs, win32 = agent_kit(cfg)
    for pid in win32.pids_of(xedit.CK_EXES[0]):
        main = [w for w in win32.process_windows(pid) if w.title.startswith("Creation Kit")]
        if main:
            # AgentCreationKit knows the window class of Fallout 4's CK only: tell it this one's
            session._main_class = lambda _cfg: main[0].cls
            return Ck(session, inputs, win32, cfg, say, out)
    return None


def _our_kit(session, user, rect):
    """AgentCreationKit's CreationKit, with what is different in Skyrim's CK."""
    class Kit(session.CreationKit):
        strict = True       # look after OK that the window closed

        region = property(lambda self: (0, 40, 1800, 1400))

        def _cell_view_lists(self):
            """The list of references is the one on the right, whatever its number."""
            view = self.window("Cell View")
            return tuple(sorted((user.GetDlgItem(view, n) for n in (1155, 1156)), key=lambda h: rect(h).left, reverse=True))

        def focus(self):
            """The CK in front, and its Cell View on top of the Render Window."""
            super().focus()
            user.SetWindowPos(self.window("Cell View"), 0, 0, 0, 0, 0, 0x13)
            time.sleep(0.2)

        def _ref_row(self, ref):
            for _ in range(12):     # the list fills slowly after a change
                try:
                    return super()._ref_row(ref)
                except session.CKError:
                    time.sleep(0.5)
            return super()._ref_row(ref)

        def press(self, dialog, text, post=False):
            """OK may ask "Rename Confirmation" first; a sent click would wait for that answer forever, so it is posted.
            Then it looks: a window that is still open, or a message box that came up, is a failure (an editor ID that is
            taken, say). The CK kept nothing then, and the script went on as if it had.
            Yes and No: the CK on our PC asks in Swedish (Ja, Nej). Windows numbers those buttons 6 and 7 in every
            language, so a question with no "Yes" on it is answered by the number."""
            if text in YES_NO:
                try:
                    return super().press(dialog, text, post)
                except session.CKError:
                    button = user.GetDlgItem(dialog, YES_NO[text])
                    kind = ctypes.create_unicode_buffer(32)
                    if not button or not user.GetClassNameW(button, kind, 32) or kind.value != "Button":
                        raise       # no such button: say so, never click whatever else has that number
                    (user.PostMessageW if post else user.SendMessageW)(button, BM_CLICK, 0, 0)
                    return None
            if text != "OK":
                return super().press(dialog, text, post)
            title, before = self.before_ok(dialog)
            super().press(dialog, text, True)
            return self.looks_closed(dialog, title, before) if self.strict else None

        def before_ok(self, dialog):
            """What looks_closed() needs: the window's title, and the message boxes that are open already."""
            return next((w.title for w in self.windows(False) if w.hwnd == dialog), ""), {b[0] for b in message_boxes(self.windows())}

        def looks_closed(self, dialog, title, before):
            """Waits until the window closed after OK; raises Failed when it stays, or when a message box came up."""
            seen, boxes = 0, []
            for _ in range(OK_LOOKS):
                time.sleep(0.25)
                asks = self.window("Rename Confirmation")
                if asks:
                    user.PostMessageW(user.GetDlgItem(asks, YES_NO["Yes"]), BM_CLICK, 0, 0)
                    continue
                boxes = [b for b in message_boxes(self.windows()) if b[0] not in before]
                if not boxes and (not user.IsWindow(dialog) or not user.IsWindowVisible(dialog)):
                    return None
                seen = seen + 1 if boxes else 0
                if seen > 2:        # it stays: not one that was just closing
                    break
            closed = not user.IsWindow(dialog) or not user.IsWindowVisible(dialog)
            raise Failed(f"'{title}' " + ("closed" if closed else "is still open") + " after OK"
                         + (f", and the CK says: {_quoted(boxes)} ({_how_to_answer(boxes)})" if boxes
                            else ": the CK didn't take it, or it is still busy"))
    return Kit


# --- the words ------------------------------------------------------------------------------------------
NOT_WORDS = ("words", "load_plugin", "close", "pid", "alive", "crashed", "gone")


class Ck:
    """Its public methods are the script's words (words())."""

    def __init__(self, session, inputs, win32, cfg, say=print, out: str = ""):
        self._session, self._in, self._win, self._cfg, self._say, self._out = session, inputs, win32, cfg, say, out
        self._user = session.user32
        self._made, self._start = [], time.monotonic()
        self._kit = _our_kit(session, self._user, self._rect)()

    last_word, _beat = "", staticmethod(lambda: None)     # for a time limit: what the script does now, and that it does

    def words(self) -> dict:
        return {n: self._told(n, getattr(self, n)) for n in dir(self)
                if n not in NOT_WORDS and not n.startswith("_") and callable(getattr(self, n))}

    def _told(self, name, word):
        """The word, but it says that it runs: last_word and _beat()."""
        @functools.wraps(word)
        def told(*args, **more):
            given = [repr(a) for a in args] + [f"{k}={v!r}" for k, v in more.items()]
            self.last_word = f"{name}({', '.join(given)})"[:300]
            self._beat()
            try:
                return word(*args, **more)
            finally:
                self._beat()
        told.__self__ = self        # show.__self__ is how a script reaches a window there's no word for
        return told

    def pid(self) -> int:
        return self._kit.pid

    def alive(self) -> bool:
        """Is the Creation Kit still running?"""
        return self._win.process_alive(self._kit.pid)

    def crashed(self) -> int:
        """The Creation Kit's Crash Report window, or 0."""
        return next((w.hwnd for w in self._kit.windows() if w.title == CRASH), 0)

    def gone(self) -> str:
        """What happened to a Creation Kit that can't go on: it ended, or shows its Crash Report. "" when it's fine.
        One that ends loses its windows a moment before its process, so without any it gets that moment."""
        end = time.monotonic() + GONE_SECONDS
        while self.alive() and not self._kit.windows():
            if time.monotonic() > end:
                return "the Creation Kit has no window left (it crashed, or is still closing)"
            time.sleep(0.25)
        if not self.alive():
            return "the Creation Kit isn't running any more (it crashed, or was closed)"
        return f"the Creation Kit crashed (its window '{CRASH}' is open)" if self.crashed() else ""

    # --- small things ---
    def _rect(self, handle):
        r = self._session.W.RECT()
        self._user.GetWindowRect(handle, ctypes.byref(r))
        return r

    def _click_at(self, handle, x, y, name="left", double=False):
        """Clicks a point of a box or list, after looking what lies there: the Render Window likes to cover the
        others, and a click meant for a list would then land on something in the cell."""
        W = self._session.W
        under = self._user.WindowFromPoint
        under.argtypes, under.restype = [W.POINT], W.HWND
        top = self._user.GetAncestor(handle, 2)         # the window it is in
        for _ in range(2):
            found = under(W.POINT(int(x), int(y)))
            if found and self._user.GetAncestor(found, 2) == top:
                self._in.click(x, y, name=name, double=double)
                return
            self._user.SetWindowPos(top, 0, 0, 0, 0, 0, 0x13)       # to the top, where and as big as it is
            self._user.SetForegroundWindow(top)
            time.sleep(0.4)
        over = self._win.control_text(self._user.GetAncestor(found, 2)) if found else ""
        raise Failed(f"the window '{over}' covers the place to click, so nothing was clicked")

    def _click(self, handle):
        r = self._rect(handle)
        self._click_at(handle, (r.left + r.right) // 2, (r.top + r.bottom) // 2)
        time.sleep(0.5)

    def _control(self, window, number, nth=0, cls=""):
        """A box or list by its number; with cls only of that kind (in Topic Info, 5401 is a list of scripts and
        also the button "Spends Favor Points")."""
        found = [c.hwnd for c in self._win.child_controls(window)
                 if c.visible and self._user.GetDlgCtrlID(c.hwnd) == number and (not cls or c.cls == cls)]
        if len(found) <= nth:
            raise Failed(f"this tab of the window has no box or list number {number}")
        return found[nth]

    def _button(self, window, text, nth=0):
        found = [c.hwnd for c in self._win.child_controls(window) if c.visible and c.text.replace("&", "") == text]
        if len(found) <= nth:
            raise Failed(f"no button '{text}' there")
        self._click(found[nth])

    def _key(self, char):
        """One letter as the letter itself, not as a key of the keyboard: on a Swedish keyboard '$' is AltGr+4,
        and typing it as a key gave '4'. Windows hands the letter to the box as if typed (so the CK sees the
        change, unlike text set by message). A new line is the Enter key."""
        if char == "\n":
            self._in.tap(self._in.VK["enter"])
            return
        if char == "\r":
            return
        unicode, up = 0x0004, 0x0002
        for flags in (unicode, unicode | up):
            self._in._send(self._in.INPUT(1, self._in._Union(ki=self._in.KEYBDINPUT(0, ord(char), flags, 0, 0))))

    def _holds(self, box):
        return self._win.control_text(box).replace("\r\n", "\n")

    def _type(self, box, text):
        """Types into a box and reads it back. The filter of Add Script looks up its list after each letter: the
        letters typed meanwhile wait in line and show up seconds later (G1 and G2 read 'MP' too early). So it waits
        until the box holds the text, or stops changing; if a letter is still missing then, it types again, one
        letter at a time, each one waited for."""
        want = text.replace("\r\n", "\n")
        multiline = self._user.GetWindowLongW(box, -16) & 0x4      # ES_MULTILINE: Tab would go into the text
        for slow in (False, True):
            self._click(box)
            self._in.tap(ord("A"), ("ctrl",))
            self._in.tap(self._in.VK["delete"])
            for i, char in enumerate(want):
                self._key(char)
                time.sleep(0.01)
                if slow and self._settled(box, want[:i + 1]) == want[:i]:
                    self._key(char)         # lost: once more
                    self._settled(box, want[:i + 1])
            if self._same(self._settled(box, want), want):
                break
        else:
            raise Failed(f"typed '{text[:60]}', but the box holds '{self._holds(box)[:60]}'")
        if not multiline:
            self._in.tap(self._in.VK["tab"])
            time.sleep(0.1)

    @staticmethod
    def _same(held, want):
        """Does the box hold what was typed? A number box may show it its own way: 800 as 800.0000, or fewer decimals."""
        if held == want:
            return True
        decimals = len(held.partition(".")[2])
        try:        # the CK keeps 32-bit numbers: 16000.1 is 16000.0996 there
            return (math.isclose(float(held), float(want), rel_tol=1e-6)
                    or decimals >= 4 and float(held) == round(float(want), decimals))
        except ValueError:
            return False

    def _settled(self, box, want, quiet=1.5, seconds=30.0):
        """What the box holds once it holds `want`, or once it hasn't changed for `quiet` seconds."""
        end, last, since = time.monotonic() + seconds, None, time.monotonic()
        while True:
            held = self._holds(box)
            if held == want:
                return held
            now = time.monotonic()
            if held != last:
                last, since = held, now
            elif now - since >= quiet or now > end:
                return held
            time.sleep(0.1)

    def _column(self, lst, column=0):
        return self._kit.remote.lv_column(lst, column)

    def _rows(self, lst, columns):
        return [tuple(self._kit.remote.lv_text(lst, i, c) for c in columns) for i in range(self._kit.remote.lv_count(lst))]

    def _row_at(self, lst, row):
        self._kit.remote.lv_ensure_visible(lst, row)
        r = self._kit.remote.lv_rect(lst, row)
        p = self._session.W.POINT(r.left + 40, (r.top + r.bottom) // 2)
        self._user.ClientToScreen(lst, ctypes.byref(p))
        return p.x, p.y

    def _pick_row(self, lst, row, double=False):
        self._click_at(lst, *self._row_at(lst, row), double=double)
        time.sleep(0.5)

    def _wait_window(self, title, seconds=10):
        """A window with these words in its title, shown and in front (the CK opens some of them hidden)."""
        def there():
            for w in self._kit.windows(False):
                if title in w.title and w.hwnd != self._kit.main and w.cls != "MonitorClass":
                    self._user.ShowWindow(w.hwnd, 5)
                    self._user.SetForegroundWindow(w.hwnd)
                    time.sleep(0.4)
                    return w.hwnd
            return None
        return wait_for(there, seconds, f"no window '{title}'", 0.25)

    def _pick(self, item):
        """Clicks an item of the open right-click menu."""
        W = self._session.W
        menu = self._user.SendMessageW(self._user.FindWindowW("#32768", None), 0x1E1, 0, 0)
        names = []
        for i in range(max(0, self._user.GetMenuItemCount(menu))):
            text = ctypes.create_unicode_buffer(200)
            self._user.GetMenuStringW(menu, i, text, 200, 0x400)
            names.append(text.value.split("\t")[0].replace("&", ""))
        if item not in names:
            self._in.tap(self._in.VK["esc"])
            raise Failed(f"the right-click menu has no '{item}' (it has: {', '.join(n for n in names if n) or 'nothing'})")
        r = W.RECT()
        self._user.GetMenuItemRect.argtypes = [W.HWND, W.HMENU, W.UINT, ctypes.POINTER(W.RECT)]
        self._user.GetMenuItemRect(None, menu, names.index(item), ctypes.byref(r))
        self._in.click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        time.sleep(0.8)

    def _menu_below(self, lst, item, at=0.85):
        """Right-click on the empty end of a list: New and Add Link are only there."""
        r = self._rect(lst)
        self._click_at(lst, (r.left + r.right) // 2, int(r.top + (r.bottom - r.top) * at), name="right")
        time.sleep(0.9)
        self._pick(item)

    def _choose(self, box, starts):
        """Picks the first entry of a drop-down list that starts with these words, and tells the window so."""
        def text(i):
            held = ctypes.create_unicode_buffer(max(self._user.SendMessageW(box, 0x149, i, 0), 0) + 2)
            self._user.SendMessageW(box, 0x148, i, ctypes.addressof(held))
            return held.value
        words = ctypes.create_unicode_buffer(starts)
        row = ctypes.c_int(self._user.SendMessageW(box, 0x14C, 0xFFFFFFFFFFFFFFFF, ctypes.addressof(words))).value
        if row < 0:     # some entries begin with spaces
            row = next((i for i in range(self._user.SendMessageW(box, 0x146, 0, 0)) if text(i).strip().startswith(starts)), -1)
        if row < 0:
            raise Failed(f"that list has nothing that starts with '{starts}'")
        self._user.SendMessageW(box, 0x14E, row, 0)
        self._user.SendMessageW(self._user.GetParent(box), 0x111, (1 << 16) | self._user.GetDlgCtrlID(box), box)
        time.sleep(0.4)

    def _ok(self, window):
        """OK in a window with a real click, and it looks that the window closed."""
        title, before = self._kit.before_ok(window)
        self._button(window, "OK")
        self._kit.looks_closed(window, title, before)

    def _tick(self, box, on=True):
        for _ in range(2):
            if bool(self._user.SendMessageW(box, 0xF0, 0, 0)) == on:
                return
            self._click(box)
        raise Failed("a tick box didn't change")

    def _tab(self, window, name):
        bar = self._user.GetDlgItem(window, TABS) or next(
            (c.hwnd for c in self._win.child_controls(window) if c.cls == "SysTabControl32"), None)
        if not bar:
            raise Failed("that window has no tabs")
        W, remote = self._session.W, self._kit.remote
        module = sys.modules[type(remote).__module__]       # ack.ck.remote

        class Item(ctypes.Structure):
            _fields_ = [("mask", W.UINT), ("state", W.DWORD), ("state_mask", W.DWORD), ("text", ctypes.c_void_p),
                        ("size", ctypes.c_int), ("image", ctypes.c_int), ("param", ctypes.c_void_p)]
        names = []
        for i in range(module.send(bar, 0x1304, 0, 0)):
            remote.write(0, Item(mask=1, text=remote.mem + module.TEXT_AT, size=200))
            module.send(bar, 0x133C, i, remote.mem)
            names.append(remote._text(200))
        if name not in names:
            raise Failed(f"no tab '{name}' (there are: {', '.join(names)})")
        remote.write(0, W.RECT())
        module.send(bar, 0x130A, names.index(name), remote.mem)
        r = remote.read(0, W.RECT())
        p = W.POINT((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        self._user.ClientToScreen(bar, ctypes.byref(p))
        self._click_at(bar, p.x, p.y)
        time.sleep(0.8)

    # --- looking ---
    def show(self, *what):
        """print, with the seconds since the script began."""
        self._say(f"{time.monotonic() - self._start:6.1f}", *what)

    def windows(self) -> list:
        """The titles of the CK's open windows."""
        return [w.title for w in self._kit.windows() if w.title]

    def boxes(self) -> list:
        """The CK's open message boxes, each as "title: what it says"."""
        return [_quoted([b]) for b in message_boxes(self._kit.windows())]

    def answer(self, title: str, button: str = "OK"):
        """Presses a button of the message box with this title, or else of the window with these words in its title. "Yes"
        and "No" are found in any language."""
        box = next((b[0] for b in message_boxes(self._kit.windows()) if b[1] == title), None)
        self._kit.press(box or self._wait_window(title, 3), button, True)
        time.sleep(0.5)

    def _dialogs(self) -> list:
        """The titles of the open windows that aren't there always: the CK neither saves nor compacts while one is open."""
        return [w.title for w in self._kit.windows() if w.cls == "#32770" and w.title and not w.title.startswith(TOOL_WINDOWS)]

    def controls(self, title: str) -> str:
        """Every box, list and button of a window with its number and text: for a window there's no word for yet."""
        window = self._wait_window(title, 3)
        return "".join(f"\n  {self._user.GetDlgCtrlID(c.hwnd):<6} {c.cls:<16} {c.text[:70]!r}"
                       for c in self._win.child_controls(window) if c.visible)

    def picture(self, name: str, title: str = "", scale: float = 0.6) -> str:
        """A picture of one window, or of the whole screen (needs Pillow). For checking, not for clicking."""
        try:
            from PIL import ImageGrab
        except ImportError:
            raise Refused("a picture needs Pillow (py -m pip install pillow)") from None
        box = None
        if title:
            r = self._rect(self._wait_window(title, 3))
            box = (r.left, r.top, r.right, r.bottom)
        image = ImageGrab.grab(box).convert("RGB")
        os.makedirs(self._out, exist_ok=True)
        path = os.path.join(self._out, name + ".jpg")
        image.resize((int(image.width * scale), int(image.height * scale))).save(path, quality=85)
        self._made.append(path)
        return path

    # --- files ---
    def title(self) -> str:
        """The Creation Kit's window title: it names the active file."""
        return self._kit.title

    def unsaved(self) -> bool:
        """Is there work that isn't saved yet (the * in the title)?"""
        return "*" in self._kit.title

    def load_plugin(self, plugin: str):
        self._kit.strict = False        # its window may stay in sight while the plugin loads
        try:
            self._kit.load([plugin], active=plugin, timeout=LOAD_SECONDS)
        finally:
            self._kit.strict = True

    def close(self):
        report = self.crashed()
        if report:
            self._win.close(report)
        else:
            self._kit.close(force=True)     # answers No to the question about saving

    def _places(self) -> list:
        """The folders a save may land in: Mod Dev's mods, and MO2's overwrite."""
        m = mo2sync.instance_mo2(self._cfg)
        mods = os.path.join(m.instance_dir, "mods")
        return [os.path.join(mods, n) for n in os.listdir(mods)] + [os.path.join(m.instance_dir, "overwrite")]

    def _check_alive(self):
        why = self.gone()
        if why:
            raise Failed(why)

    def _active(self, what) -> tuple:
        """(our plugin that is the active file, the places it may be in). Refuses when it isn't ours."""
        title, places = self._kit.title.lower(), self._places()
        ours = {n for p in places for n in mo2sync.plugins_of(p) if is_ours(self._cfg, n) and n.lower() in title}
        if not ours:
            raise Refused(f"the active file isn't one of our plugins (the CK's title: {self._kit.title}), so nothing is {what}")
        name = max(ours, key=len)
        return name, [os.path.join(p, name) for p in places]

    def save(self):
        """File > Save, and waits until the plugin is on disk. Only ever one of our plugins. A message box that comes up
        instead (a window is still open, say) is quoted and closed, and the script stops there."""
        self._save()

    def _save(self) -> str:
        self._check_alive()
        name, paths = self._active("saved")

        def times():
            return {p: os.stat(p).st_mtime_ns for p in paths if os.path.isfile(p)}

        def written():
            return not self.unsaved() and times() != before

        def written_or_asked():
            self._check_alive()
            return self._new_boxes(there) or written()
        before, there = times(), {b[0] for b in message_boxes(self._kit.windows())}
        self._kit.menu("FILE/Save")
        boxes = wait_for(written_or_asked, 90, f"{name} wasn't written", 1)
        if boxes is not True:
            if any(len(buttons) > 1 for *_, buttons in boxes):
                raise Failed(f"{name} isn't saved: the CK asks: {_quoted(boxes)} ({_how_to_answer(boxes)})")
            for handle, *_ in boxes:
                self._kit.press(handle, "OK")
            try:
                wait_for(written, 10, "", 1)
            except Failed:
                raise Failed(f"{name} wasn't written. The CK said: {_quoted(boxes)}"
                             + (f" Open: {', '.join(self._dialogs())}." if self._dialogs() else "")) from None
            self.show(f"the CK said: {_quoted(boxes)}")
        time.sleep(3)
        path = next(p for p, t in times().items() if before.get(p) != t)
        self.show(f"saved {name}: {os.path.getsize(path)} bytes")
        return path

    def _new_boxes(self, there) -> list:
        return [b for b in message_boxes(self._kit.windows()) if b[0] not in there]

    def compact(self):
        """File > Compact Active File Form IDs: the new records of a light plugin get numbers inside its range. The CK writes
        the file itself. Do it last, before ck-done, and before exporting FaceGen. It changes the numbers of new records and the
        names of their fragment scripts (ck-done brings those along). NOT TRIED in the real Creation Kit yet: written from
        what its boxes said when sessions did these steps themselves. Refuses while work isn't saved or a window is open."""
        self._check_alive()
        name, paths = self._active("compacted")
        if self._dialogs():
            raise Refused(f"close these windows first: {', '.join(self._dialogs())}")
        if self.unsaved():
            raise Refused("save() first, and ck-done if you can: git then has the plugin as it was, should this go wrong")
        path = next((p for p in self._kit.menu_items() if p.endswith("/" + COMPACT)), None)
        if path is None:
            raise Failed(f"the CK's menus have no '{COMPACT}'")
        self._kit.menu(path)
        before = {p: os.stat(p).st_mtime_ns for p in paths if os.path.isfile(p)}
        [asked] = wait_for(lambda: self._new_boxes(()), 15, f"the CK didn't ask about '{COMPACT}'")[:1]
        if "compact" not in asked[2].lower():       # Convert Active File to Light Master is right beneath it
            self._kit.press(asked[0], "No", True)
            raise Failed(f"the CK asked something else, so the answer was No and nothing was compacted: {_quoted([asked])}")
        self._kit.press(asked[0], "Yes", True)

        def finished():
            self._check_alive()
            return self._new_boxes({asked[0]})
        after = (f"{name} may already be renumbered on disk, because the CK writes it itself. The plugin as it was is in the "
                 "repo: ck --stop --discard, then mpm deploy puts it back")
        [done] = wait_for(finished, 300, f"the CK didn't say that compacting is done. {after}")[:1]
        if not done[2].startswith("Done"):
            raise Failed(f"compacting didn't end as it should: {_quoted([done])}. {after}")
        self._kit.press(done[0], "OK")      # a save does nothing while this box is open
        self.show(done[2])
        time.sleep(1)
        path = next((p for p in paths if os.path.isfile(p) and before.get(p) != os.stat(p).st_mtime_ns), None)
        with open(path if path and not self.unsaved() else self._save(), "rb") as f:
            info = plugin_file.read(f.read())
        first, last = plugin_file.light_range(info)
        outside = [f"0x{i:X}" for i in sorted(info.own_ids) if not first <= i <= last]
        if info.light and outside:
            raise Failed(f"{name} still has {len(outside)} new record(s) outside the light range: {', '.join(outside[:5])}")
        self.show(f"compacted {name}: every new record is inside the light range" if info.light
                  else f"compacted {name} (it isn't a light plugin)")

    # --- quests ---
    def _quest(self):
        window = self._kit.window("Quest", "#32770")
        if not window:
            raise Failed("no quest is open: quest(\"MPM_...\") first")
        self._user.SetForegroundWindow(window)
        return window

    def quest(self, name: str):
        """Opens a quest from the Object Window."""
        self._kit.focus()
        window, remote = self._kit.window("Object Window"), self._kit.remote
        tree, item = self._user.GetDlgItem(window, OBJECT_TREE), None
        for part in ("Character", "Quest"):
            item = next((h for h, t in remote.tv_items(tree, item) if t == part), None)
            if item is None:
                raise Failed("the Object Window has no Character > Quest")
        remote.tv_select(tree, item)
        time.sleep(1)
        self._type(self._user.GetDlgItem(window, OBJECT_FILTER), name)
        time.sleep(1.5)
        lst = self._user.GetDlgItem(window, OBJECT_LIST)
        names = [self._kit._name(t) for t in self._column(lst)]
        if name not in names:
            raise Failed(f"no quest {name} (the list has: {', '.join(names[:5]) or 'nothing'})")
        at = self._row_at(lst, names.index(name))
        self._click_at(lst, *at)
        time.sleep(0.4)
        self._click_at(lst, *at, name="right")
        time.sleep(0.8)
        self._pick("Edit")
        wait_for(lambda: self._kit.window("Quest", "#32770"), 20, f"{name} didn't open")
        time.sleep(1)

    def tab(self, name: str):
        """A tab of the open quest: "Quest Stages", "Quest Aliases", "Player Dialogue"..."""
        self._tab(self._quest(), name)

    def ok(self):
        """OK in the open quest: its changes are kept, and the next save() writes them."""
        self._kit.press(self._quest(), "OK")
        time.sleep(1.5)

    def cancel(self):
        """Closes the open quest with its X (it has no Cancel button). The CK KEEPS what was changed in it, and the next
        save() writes that. To drop changes, close the CK without saving: ck --stop --discard."""
        window = self._quest()
        self._win.close(window)
        wait_for(lambda: not self._user.IsWindow(window) or not self._user.IsWindowVisible(window), 10,
                 f"the quest didn't close (windows: {', '.join(self.windows())})", 0.25)
        self.show("the quest is closed. Changes made in it are kept; to drop them: ck --stop --discard")

    def stages(self) -> list:
        """The stages of the open quest (tab "Quest Stages")."""
        return self._column(self._control(self._quest(), STAGES))

    def stage(self, number: int, journal: str = ""):
        """A new stage, with its first journal text (tab "Quest Stages")."""
        window = self._quest()
        lst = self._control(window, STAGES)
        if str(number) in self._column(lst):
            raise Failed(f"stage {number} is already there")
        self._menu_below(lst, "New")
        self._in.tap(ord("A"), ("ctrl",))
        self._in.type_text(str(number))
        self._in.tap(self._in.VK["enter"])
        time.sleep(1)
        names = self._column(lst)
        if str(number) not in names:
            raise Failed(f"stage {number} didn't appear (there are: {', '.join(names)})")
        self._pick_row(lst, names.index(str(number)))
        if not journal:
            return
        entries = self._control(window, LOG_ENTRIES)
        self._menu_below(entries, "New", 0.7)
        time.sleep(0.5)
        self._type(self._control(window, JOURNAL), journal)
        other = next((n for n in names if n != str(number)), None)
        if other:       # the text is only kept once another stage is chosen: go away and back, and look
            self._pick_row(lst, names.index(other))
            self._pick_row(lst, names.index(str(number)))
            self._pick_row(entries, 0)
            if self._win.control_text(self._control(window, JOURNAL)) != journal:
                raise Failed(f"stage {number}'s journal text wasn't kept")

    def aliases(self) -> list:
        """The aliases of the open quest (tab "Quest Aliases"), each with its columns as the CK shows them."""
        return self._rows(self._control(self._quest(), ALIASES), range(4))

    # --- dialogue ---
    def branches(self) -> list:
        """The branches on the tab "Player Dialogue"."""
        return [n for n in self._branch_rows() if n]

    def _branch_rows(self):     # the list's first row is empty: the topics without a branch
        return [t.split(" ")[0] for t in self._column(self._control(self._quest(), BRANCHES))]

    def branch(self, name: str):
        """Chooses a branch: topics() and info() then work on its topics."""
        names = self._branch_rows()
        if name not in names:
            raise Failed(f"no branch {name} (there are: {', '.join(names) or 'none'})")
        self._pick_row(self._control(self._quest(), BRANCHES), names.index(name))

    def topics(self) -> list:
        """The topics on the open tab of the quest (on "Player Dialogue": of the chosen branch)."""
        return [t.split(" ")[0] for t in self._column(self._control(self._quest(), TOPICS))]

    def _topic(self, topic):
        window, names = self._quest(), self.topics()
        if topic not in names:
            raise Failed(f"no topic {topic} on this tab (there are: {', '.join(names) or 'none'})")
        self._pick_row(self._control(window, TOPICS), names.index(topic))
        return self._control(window, INFOS)

    def _info(self):
        def there():
            return next((w.hwnd for w in self._kit.windows(False) if "Info" in w.title and len(w.controls) > 60), None)
        window = wait_for(there, 8, "no Topic Info window opened", 0.25)
        self._user.ShowWindow(window, 5)
        self._user.SetForegroundWindow(window)
        time.sleep(0.5)
        return window

    def _line(self, text):
        window = self._wait_window("New Response")
        self._type(self._control(window, RESPONSE_TEXT), text)
        self._ok(window)
        time.sleep(1.5)

    def info(self, topic: str, lines: list, conditions: list = (), links: list = (), goodbye: bool = False,
             begin: str = "", end: str = "", in_head: bool = False):
        """A new answer in a topic, read back when it's made. conditions: (function, parameter[, second parameter[,
        value]]); links: the topics it offers; begin and end: script lines; in_head: a voice without a place."""
        too_long = [t for t in lines if len(t) > LONGEST_LINE]
        if too_long:
            raise Refused(f"a line of {len(too_long[0])} characters (at most {LONGEST_LINE}): '{too_long[0][:60]}...'")
        self._menu_below(self._topic(topic), "New")
        self._line(lines[0])
        window = self._info()
        for text in lines[1:]:
            self._menu_below(self._control(window, RESPONSES), "New", 0.92)
            self._line(text)
        if in_head:
            self._button(window, "Audio Output Override")
            chooser = self._wait_window("Select Form")
            lst = self._control(chooser, 1018)
            self._pick_row(lst, self._column(lst).index("SOMDialogue2D"))
            self._ok(chooser)
            time.sleep(0.8)
        for condition in conditions:
            self._condition(window, *condition)
        for target in links:
            self._menu_below(self._control(window, LINKS), "Add Link")
            chooser = self._wait_window("Select topic")
            lst = next(c.hwnd for c in self._win.child_controls(chooser) if c.cls == "SysListView32")
            names = [t.split(" ")[0] for t in self._column(lst, 2)]
            if target not in names:
                raise Failed(f"no topic {target} to link to")
            self._pick_row(lst, names.index(target))
            self._ok(chooser)
            time.sleep(0.8)
        if goodbye:
            self._tick(self._control(window, GOODBYE))
        for which, code in enumerate((begin, end)):
            if code:
                self._fragment(window, which, code)
        found = self._read_info(window)
        self._ok(window)
        time.sleep(1.5)
        self.show(topic, found)

    def _condition(self, window, function, parameter, second=None, value=None):
        self._button(window, "New")
        item = self._wait_window("Condition Item")
        self._choose(self._control(item, FUNCTION), function)
        self._click(self._control(item, FUNCTION_PARAM))
        chooser = self._wait_window("Select Function Param")
        self._choose(self._control(chooser, PARAM_1), str(parameter))
        if second is not None:
            self._choose(self._control(chooser, PARAM_2), str(second))
        self._ok(chooser)
        time.sleep(0.8)
        self._user.SetForegroundWindow(item)
        if value is not None:
            self._type(self._control(item, COMPARE_VALUE), str(value))
        self._ok(item)
        time.sleep(0.8)

    def _fragment(self, window, which, code):
        """0 = begin, 1 = end. Compile makes the TIF_ script, and the CK lists it when it's done."""
        self._type(self._control(window, FRAGMENT, which), code)
        self._button(window, "Compile", which)
        wait_for(lambda: any(s.startswith("TIF_") for s in self._column(self._control(window, SCRIPTS, cls=LIST))), 25,
                 f"'{code}' didn't compile")

    def _read_info(self, window):
        return {"lines": self._column(self._control(window, RESPONSES)),
                "conditions": self._rows(self._control(window, CONDITIONS), range(1, 5)),
                "links": [t.split(" ")[0] for t in self._column(self._control(window, LINKS), 1)],
                "goodbye": bool(self._user.SendMessageW(self._control(window, GOODBYE), 0xF0, 0, 0))}

    def read_info(self, topic: str, row: int = 0) -> dict:
        """What an answer in a topic holds: lines, conditions, links, goodbye. Changes nothing."""
        lst = self._topic(topic)
        self._pick_row(lst, row)
        self._pick_row(lst, row, double=True)
        time.sleep(1.5)
        window = self._info()
        found = self._read_info(window)
        self._button(window, "Cancel")
        time.sleep(1)
        return found

    # --- cells and references ---
    def cell(self, name: str):
        """Opens an interior cell (the Cell View's world must be Interiors)."""
        self._kit.focus()
        self._type(self._user.GetDlgItem(self._kit.window("Cell View"), CELL_FILTER), name)
        time.sleep(2)
        self._kit.open_cell(name)

    def refs(self, part: str = "") -> list:
        """(name, form ID, type) of the references in the open cell with this in their name."""
        return [r for r in self._kit.references() if part.lower() in r[0].lower()]

    def read_ref(self, ref: str):
        """Where a reference stands, read from its window."""
        return self._kit.read_reference(ref)

    def place(self, base: str, name: str, at=None, turned=None, scale=None):
        """A new reference in the open cell: its base object, its editor ID, position, rotation in degrees."""
        return self._kit.place(base, name, at, turned, scale)

    def move(self, ref: str, at=None, turned=None, scale=None):
        """Types a reference's position, rotation (degrees) and scale into its window; None leaves one as it is."""
        return self._kit.edit_reference(ref, at, turned, scale)

    def select(self, ref: str) -> str:
        """Chooses a reference in the open cell and moves the view to it; returns what the CK's bottom line says."""
        self._kit.focus()
        lst, row = self._kit._ref_row(ref)
        self._kit._dblclick_row(lst, row, xoff=40)
        time.sleep(2)
        return self._kit.status().selection

    def copy(self, ref: str, name: str, at=None, turned=None, scale=None):
        """A copy of a reference (Edit > Duplicate) with its own editor ID and place."""
        chosen = self.select(ref)
        if chosen.split(" ")[0] != ref:
            raise Failed(f"the CK chose '{chosen}' instead of {ref}")
        before = {r[1] for r in self._kit.references()}
        self._kit.menu("EDIT/Duplicate")
        time.sleep(2.5)
        new = [r for r in self._kit.references() if r[1] not in before]
        if len(new) != 1:
            raise Failed(f"Duplicate made {len(new)} references")
        return self._kit.set_up_reference(new[0][1], name, at, turned, scale)

    def _reference(self, ref, change, tab=""):
        """Opens a reference's window, makes one change, and leaves it on its first tab with OK."""
        window = self._kit._open_reference(ref)
        self._user.SetForegroundWindow(window)
        if tab:
            self._tab(window, tab)
        change(window)
        if tab:
            self._tab(window, "3D Data")
        self._kit.press(window, "OK")
        time.sleep(0.6)

    def box(self, ref: str, size: tuple, activation: bool = None):
        """A trigger box's size, and whether it can be activated (the Primitive tab)."""
        def change(window):
            for number, value in zip(BOX_SIZE, size):
                self._kit._type_into(self._user.GetDlgItem(window, number), f"{value:.4f}")
            if activation is not None:
                self._tick(self._user.GetDlgItem(window, BOX_ACTIVATION), activation)
        self._reference(ref, change, "Primitive")

    def disabled(self, ref: str, on: bool = True):
        """Initially Disabled, on or off."""
        self._reference(ref, lambda window: self._tick(self._user.GetDlgItem(window, INITIALLY_DISABLED), on))

    def add_script(self, ref: str, script: str):
        """Attaches a compiled script to a reference. Its properties still have to be filled."""
        def change(window):
            self._button(window, "Add")
            chooser = wait_for(lambda: self._kit.window("Add script") or self._kit.window("Add Script"), 10,
                               "the Add Script window didn't open")
            lst = self._control(chooser, SCRIPTS, cls=LIST)
            self._type(self._control(chooser, SCRIPT_FILTER), script)

            def names():
                return [n.lower() for n in self._column(lst)]
            wait_for(lambda: script.lower() in names() and len(names()) < 9, 10,
                     f"the CK doesn't know the script {script}: is its .pex in MO2?")
            self._pick_row(lst, names().index(script.lower()))
            self._ok(chooser)
            time.sleep(2)
        self._reference(ref, change, "Scripts")
