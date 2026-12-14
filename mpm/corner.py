"""mpm corner: a small window in a corner of the screen that shows what the kit is doing.

While modding, the screen holds the Claude app, MO2, the Creation Kit, a browser and small
tools; a browser tab gets buried. This window stays on top of them (it can be switched off)
and shows only what matters at a glance:
    - a dot and a headline: ready to mod / things to look at / not ready / running something;
    - a run that's going right now, with its latest line (a long xEdit or voice run);
    - the start-of-session checks that need a look (`mpm ready`), worst first;
    - the last run and what came of it (from the journal);
    - the newest `mpm test` run: how many passed, the first that failed and why; while tests
      run, the test and step they're on (from its results.json, see mpm/testrun.py);
    - our Papyrus errors and warnings, with the latest one;
    - which of our programs are open;
    - who has the lock for the game, the Creation Kit or xEdit (`mpm lock`), or that it's free;
    - a line "Quest doctor, snapshots ›" (with how many snapshots were taken, and the newest): click
      it for the studio page at that part, where the quest doctor can be asked about a mod;
    - buttons: open the full studio page, open it at the journal (every run, and all it printed),
      check again.
It only reads, the same as `mpm studio`: the lock is never taken or released from here.
It's Python's own Tkinter: no installs.

It opens in the top-left corner (or the corner you choose), with the Moth Priest moth in its
title bar. Only one is open at a time: starting it again brings the open one to the front.
Drag it anywhere and it stays there, and opens there next time (unless that place is off the
screen now, e.g. on a monitor that isn't plugged in). It's never taller than the screen; drag its
bottom edge to make it shorter and it keeps that height. When what it shows doesn't fit, a
scrollbar shows on the right (the mouse wheel scrolls too); the buttons always stay in sight.

The moth icons (mpm/icons/) are the Moth Priest MO2 plugin's icon, by the same author.

How it's built: view() turns what the kit knows into the texts to show (tested without a
screen). CornerWindow draws them; a background thread asks for news every 2 seconds (the
start-of-session checks every 2 minutes, or at once with "Check again"), so the window
never freezes while git or Windows answer.
"""
import json
import os
import queue
import re
import socket
import threading
import time
import webbrowser

from . import papyrus_log, ready, studio, testrun
from .journal import last_line

LIVE_SECONDS = 2
READY_SECONDS = 120
WIDTH = 340
MARGIN, TASKBAR = 16, 64            # from the screen's edges; room for the Windows taskbar at the bottom
MIN_HEIGHT = 160                    # the shortest you can make it by hand
MOST_PROBLEMS = 6
JOURNAL_PART = "journal-box"        # the studio page's journal (its id in studio_page.html)
TOOLS_PART = "tools-box"            # the studio page's quest doctor and snapshots
LOCK_STATUS = {"free": "info", "held": "busy"}      # any other state (stale, unknown) is worth a look: "warn"
PORT = 8472                         # the open window listens here, so a second start can bring it forward
CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")
DEFAULT_WHERE = "top-left"
ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
ICONS = [os.path.join(ICON_DIR, f"moth-{size}.png") for size in (48, 32, 16)]   # biggest first
RESULT = {0: "ok", 1: "problems", 2: "refused", 3: "game busy"}

# Colours: dark, like MO2 and the CK.
BG, FG, MUTED, LINE = "#1f1f1c", "#ecebe6", "#a3a19a", "#34332f"
STATUS = {"ok": "#7fc45a", "warn": "#f0c26b", "bad": "#f19a9a", "busy": "#b9b3f2", "info": "#a3a19a"}


def _seconds(s: int) -> str:
    return f"{s} s" if s < 90 else f"{round(s / 60)} min"


def view(live: dict, checks) -> dict:
    """What the window shows, as texts. checks is None until the first `ready` check is done."""
    problems = [] if checks is None else sorted(
        ((c.level, c.group, c.text) for c in checks if c.level in ("bad", "warn")), key=lambda p: ready.ORDER[p[0]])
    papyrus = live.get("papyrus") or {}
    our_errors = papyrus.get("errors", 0)
    bad = sum(1 for p in problems if p[0] == "bad")
    look = len(problems) - bad + (1 if our_errors else 0)

    v = {"progress": "", "problems": problems}
    if checks is None:
        v["status"], v["headline"] = ("warn" if our_errors else "info"), "Checking the tools and mods…"
        v["ready"] = "Checking the tools and mods…"
    else:
        ok = sum(1 for c in checks if c.level == "ok")
        v["ready"] = f"{ok} checks ok" + (f" · {len(problems)} to look at" if problems else "")
        if bad:
            v["status"], v["headline"] = "bad", f"Not ready: {bad} problem(s)"
        elif look:
            v["status"], v["headline"] = "warn", f"Ready, with {look} thing(s) to look at"
        else:
            v["status"], v["headline"] = "ok", "Ready to mod"

    if live.get("running"):
        run = live["running"][0]
        v["status"] = "busy"
        v["headline"] = f"Running: {run['what']} · {_seconds(run.get('seconds', 0))}"
        v["progress"] = last_line(run.get("tail", ""))

    tests = live.get("tests") or []
    v["tests"], v["tests_status"], v["tests_failed"] = "", "info", ""
    if tests:
        t = tests[0]
        if t.get("state") == "running":
            v["tests"], v["tests_status"] = f"Tests: {t.get('mod')} running…", "busy"
            if live.get("running"):
                v["progress"] = testrun.progress(t) or v["progress"]
        else:
            total = t.get("passed", 0) + t.get("failed", 0)
            when = (t.get("started") or "")[11:16]
            if t.get("state") == "stopped":
                v["tests"] = f"Tests: {t.get('mod')} stopped ({when})"
            else:
                v["tests"] = f"Tests: {t.get('mod')} {t.get('passed', 0)}/{total} passed ({when})"
            failed = [x for x in t.get("tests", []) if x.get("state") == "failed"]
            if failed:
                v["tests_status"] = "bad"
                v["tests_failed"] = f"✗ {failed[0].get('name')}: {failed[0].get('failure', '')}"
            elif t.get("state") == "stopped" or t.get("papyrus_errors"):
                v["tests_status"] = "warn"
                if t.get("state") == "stopped":
                    v["tests_failed"] = "stopped before the end"
                else:
                    v["tests_failed"] = f"{len(t['papyrus_errors'])} Papyrus error(s) during the tests"
            else:
                v["tests_status"] = "ok"

    journal = live.get("journal") or []
    if journal:
        e = journal[0]
        word = RESULT.get(e.get("exit"), str(e.get("exit")))
        v["last"] = f"Last: {e.get('what', '?')} → {word} ({(e.get('started') or '')[11:16]})"
        v["last_summary"] = e.get("summary", "")
    else:
        v["last"], v["last_summary"] = "No runs in the journal yet", ""

    if not papyrus.get("written"):
        v["papyrus"], v["papyrus_last"] = "Papyrus log: none yet", ""
    else:
        v["papyrus"] = f"Our Papyrus lines: {our_errors} error(s), {papyrus.get('warnings', 0)} warning(s)"
        entries = papyrus.get("entries") or []
        errors = [e for e in entries if e.get("kind") == "error"] or entries
        v["papyrus_last"] = papyrus_log.STAMP.sub("", errors[-1]["lines"][0]) if errors else ""

    pc = live.get("pc") or {}
    on = [name for key, name in (("game", "Game"), ("mo2", "MO2"), ("ck", "CK"), ("xedit", "xEdit")) if pc.get(key)]
    if pc.get("papyrus_logging") == "on":
        on.append("Papyrus log on")
    v["programs_on"] = "Open: " + (", ".join(on) if on else "none of our programs")

    lock = live.get("lock") or {}       # who has the game/CK/xEdit lock, as the studio words it
    v["lock"] = f"Lock: {lock.get('text', '?')}" if lock else ""
    v["lock_status"] = LOCK_STATUS.get(lock.get("state"), "warn") if lock else "info"

    taken = live.get("snapshots") or []     # newest first
    newest = f" ({len(taken)}, newest '{taken[0].get('name')}' {(taken[0].get('taken') or '')[11:16]})" if taken else ""
    v["tools"] = f"Quest doctor, snapshots{newest} ›"
    return v


def place(where: str, screen_w: int, screen_h: int, w: int, h: int):
    """The window's top-left corner for 'bottom-right', 'top-left'..., kept on the screen."""
    x = MARGIN if "left" in where else screen_w - w - MARGIN
    y = MARGIN if "top" in where else screen_h - h - TASKBAR
    return max(0, x), max(0, y)


def start_position(where: str, kept, screen_w: int, screen_h: int, w: int, h: int):
    """Where the window opens: where you left it last time, if that's on the screen; else its corner."""
    if kept and 0 <= kept[0] <= screen_w - w and 0 <= kept[1] <= screen_h - h:
        return tuple(kept)
    return place(where, screen_w, screen_h, w, h)


def fit_height(content: int, screen_h: int, chosen=None) -> int:
    """How tall the window is: as tall as what it shows, but never taller than the screen
    (or than the height you gave it by hand), and never shorter than MIN_HEIGHT."""
    h = min(content, screen_h - MARGIN - TASKBAR)
    if chosen:
        h = min(h, max(chosen, MIN_HEIGHT))
    return h


def studio_url(part: str = "") -> str:
    """The studio page, or a part of it (e.g. JOURNAL_PART)."""
    return f"http://{studio.HOST}:{studio.PORT}/" + (f"#{part}" if part else "")


def _load_kept(path) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_kept(path, **values):
    """Write values into the keep file, keeping what else it holds."""
    data = _load_kept(path)
    data.update(values)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


def load_position(path):
    """The place you left the window, (x, y), or None."""
    data = _load_kept(path)
    try:
        return int(data["x"]), int(data["y"])
    except (KeyError, TypeError, ValueError):
        return None


def save_position(path, x: int, y: int):
    _save_kept(path, x=x, y=y)


def load_height(path):
    """The height you gave the window by hand, or None."""
    try:
        return int(_load_kept(path)["height"])
    except (KeyError, TypeError, ValueError):
        return None


def save_height(path, height: int):
    _save_kept(path, height=height)


# --- one window at a time --------------------------------------------------------------------------
# The open window holds a port on this PC only (127.0.0.1). A second start finds it taken, knocks
# on it ("poke"), and the open window comes to the front.
def claim(port: int = PORT):
    """The listening socket if no window is open yet, else None."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):      # Windows: nobody else may share the port
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind(("127.0.0.1", port))
        sock.listen(5)
    except OSError:
        sock.close()
        return None
    return sock


def release(sock):
    """Give the port back. shutdown() first: on Linux, close() alone doesn't wake a listen() waiting in accept()."""
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass            # Windows: a listening socket can't be shut down; close() is enough there
    sock.close()


def listen(sock, wake):
    """Calls wake() each time a second start knocks. Ends when the socket is closed."""
    while True:
        try:
            conn, _ = sock.accept()
        except OSError:
            return
        with conn:
            conn.settimeout(1)
            try:
                conn.recv(16)
            except OSError:
                pass
        wake()


def poke(port: int = PORT) -> bool:
    """Knock on the open window; False if none is open."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1) as conn:
            conn.sendall(b"show")
        return True
    except OSError:
        return False


class CornerSource:
    """Where the window's news comes from: the same as mpm studio, plus mpm ready's checks."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.studio = studio.Studio(cfg)

    def live(self):
        return self.studio.live()

    def ready(self):
        return ready.checks(self.cfg, full=False)      # only hello to MO2: nothing in its activity list


class CornerWindow:
    def __init__(self, source, where=DEFAULT_WHERE, start_threads=True, keep_file=None):
        import tkinter as tk        # here, so the rest of the kit (and GitHub's tests) never need a screen
        self.tk, self.source, self.where = tk, source, where
        self.keep_file = keep_file
        self.kept = load_position(keep_file) if keep_file else None
        self.chosen_h = load_height(keep_file) if keep_file else None     # a height you gave it by hand
        self.set_h = None                   # the height the window last gave itself
        self.by_hand = False
        self.root = tk.Tk()
        self.root.title("mpm · Moth Priest dev kit")
        self.icons = []
        try:
            self.icons = [tk.PhotoImage(file=path) for path in ICONS]
            self.root.iconphoto(True, *self.icons)
        except (tk.TclError, OSError):
            self.icons = []             # no moth then; the window works the same
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.configure(bg=BG)
        self.root.resizable(False, True)        # its height only: drag the bottom edge
        self.root.minsize(WIDTH, MIN_HEIGHT)
        self.root.maxsize(WIDTH, self.root.winfo_screenheight())     # maximize: only as tall as the screen
        self.root.attributes("-topmost", True)
        self.news = queue.Queue()
        self.check_now = threading.Event()
        self.placed = None
        self.studio_server = None
        self._live, self._checks = None, None
        self._build()
        # Let Windows give the empty window its first size now. Left for later, that size would come in
        # after the first show() and look like a height you chose by hand (see _resized).
        self.root.update()
        if start_threads:
            threading.Thread(target=self._work, daemon=True).start()
            self.root.after(300, self._poll)

    # --- drawing ---------------------------------------------------------------------------------
    def _label(self, parent, size=9, color=FG, bold=False, mono=False):
        font = ("Consolas" if mono else "Segoe UI", size, "bold" if bold else "normal")
        return self.tk.Label(parent, bg=BG, fg=color, font=font, anchor="w", justify="left", wraplength=WIDTH - 40)

    def _build(self):
        tk = self.tk
        from tkinter import ttk
        # The buttons at the bottom, always in sight; above them what the window shows, on a canvas
        # that scrolls when it doesn't fit (a canvas is how Tk scrolls a group of labels).
        buttons = self.buttons = tk.Frame(self.root, bg=BG, padx=12, pady=8)
        buttons.pack(side="bottom", fill="x")
        style = ttk.Style(self.root)
        style.theme_use("clam")             # Windows' own scrollbar can't be dark; this one can
        style.configure("Moth.Vertical.TScrollbar", background=LINE, troughcolor=BG, bordercolor=BG,
                        lightcolor=LINE, darkcolor=LINE, arrowcolor=MUTED, gripcount=0)
        style.map("Moth.Vertical.TScrollbar", background=[("active", "#46453f")])
        self.canvas = tk.Canvas(self.root, bg=BG, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self.root, orient="vertical", command=self.canvas.yview,
                                       style="Moth.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        box = self.box = tk.Frame(self.canvas, bg=BG, padx=12, pady=10)
        self.box_item = self.canvas.create_window(0, 0, window=box, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.box_item, width=e.width))
        self.root.bind_all("<MouseWheel>", self._wheel)
        self.root.bind("<Configure>", self._resized)

        top = tk.Frame(box, bg=BG)
        top.pack(fill="x")
        self.dot = tk.Label(top, text="●", bg=BG, fg=STATUS["info"], font=("Segoe UI", 13))
        self.dot.pack(side="left")
        self.headline = self._label(top, size=10, bold=True)
        self.headline.configure(wraplength=WIDTH - 52, text="Starting…")
        self.headline.pack(side="left", fill="x", padx=(6, 0))
        self.progress = self._label(box, size=8, color=MUTED, mono=True)
        self.progress.pack(fill="x", pady=(2, 0))
        tk.Frame(box, bg=LINE, height=1).pack(fill="x", pady=6)
        self.problems = tk.Frame(box, bg=BG)
        self.problems.pack(fill="x")
        self.ready_line = self._label(box, size=8, color=MUTED)
        self.ready_line.pack(fill="x")
        self.last = self._label(box)
        self.last.pack(fill="x", pady=(6, 0))
        self.last_summary = self._label(box, size=8, color=MUTED)
        self.last_summary.pack(fill="x")
        self.tests = self._label(box)
        self.tests.pack(fill="x", pady=(6, 0))
        self.tests_failed = self._label(box, size=8, color=STATUS["bad"], mono=True)
        self.tests_failed.pack(fill="x")
        self.papyrus = self._label(box)
        self.papyrus.pack(fill="x", pady=(6, 0))
        self.papyrus_last = self._label(box, size=8, color=STATUS["bad"], mono=True)
        self.papyrus_last.pack(fill="x")
        self.programs = self._label(box, size=8, color=MUTED)
        self.programs.pack(fill="x", pady=(6, 0))
        self.lock = self._label(box, size=8, color=MUTED)
        self.lock.pack(fill="x")
        self.tools = self._label(box, size=8, color=STATUS["busy"])     # a line you can click, like a link
        self.tools.configure(cursor="hand2")
        self.tools.bind("<Button-1>", lambda event: self.open_tools())
        self.tools.pack(fill="x", pady=(6, 0))
        style = dict(bg=LINE, fg=FG, activebackground="#46453f", activeforeground=FG, relief="flat",
                     font=("Segoe UI", 8), padx=8, pady=2, cursor="hand2")
        tk.Button(buttons, text="Open studio", command=self.open_studio, **style).pack(side="left")
        tk.Button(buttons, text="Journal", command=self.open_journal, **style).pack(side="left", padx=(6, 0))
        tk.Button(buttons, text="Check again", command=self.check_again, **style).pack(side="left", padx=6)
        self.on_top = tk.BooleanVar(value=True)
        tk.Checkbutton(buttons, text="On top", variable=self.on_top, command=self._toggle_top, bg=BG, fg=MUTED,
                       selectcolor=BG, activebackground=BG, activeforeground=FG, font=("Segoe UI", 8)).pack(side="right")

    def show(self, v: dict):
        self.dot.configure(fg=STATUS.get(v["status"], MUTED))
        self.headline.configure(text=v["headline"])
        self.progress.configure(text=v["progress"])
        for child in self.problems.winfo_children():
            child.destroy()
        for level, group, text in v["problems"][:MOST_PROBLEMS]:
            line = self._label(self.problems, size=8, color=STATUS[level])
            line.configure(text=("■ " if level == "bad" else "▲ ") + text)
            line.pack(fill="x")
        if len(v["problems"]) > MOST_PROBLEMS:
            more = self._label(self.problems, size=8, color=MUTED)
            more.configure(text=f"+ {len(v['problems']) - MOST_PROBLEMS} more: py mpm.py ready")
            more.pack(fill="x")
        self.ready_line.configure(text=v["ready"])
        self.last.configure(text=v["last"])
        self.last_summary.configure(text=v["last_summary"])
        self.tests.configure(text=v["tests"], fg=FG if v["tests_status"] == "info" else STATUS[v["tests_status"]])
        self.tests_failed.configure(text=v["tests_failed"], fg=STATUS["bad"] if v["tests_status"] == "bad" else STATUS["warn"])
        self.papyrus.configure(text=v["papyrus"])
        self.papyrus_last.configure(text=v["papyrus_last"])
        self.programs.configure(text=v["programs_on"])
        self.lock.configure(text=v["lock"], fg=MUTED if v["lock_status"] == "info" else STATUS[v["lock_status"]])
        self.tools.configure(text=v["tools"])
        self._place()

    def _place(self):
        """Keep the window in its corner as it grows or shrinks, until you move it yourself."""
        root = self.root
        root.update_idletasks()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        content = self.box.winfo_reqheight() + self.buttons.winfo_reqheight()
        h = fit_height(content, sh, self.chosen_h)
        self._show_scrollbar(content > h)
        self.canvas.configure(scrollregion=(0, 0, 0, self.box.winfo_reqheight()))
        self.set_h = h
        if self.keep_file and self.chosen_h and self.chosen_h != load_height(self.keep_file):
            try:
                save_height(self.keep_file, self.chosen_h)
            except OSError:
                pass
        if self.placed is None:             # opening: where you left it last time, or its corner
            x, y = start_position(self.where, self.kept, sw, sh, WIDTH, h)
            self.by_hand = (x, y) == self.kept
        elif self.by_hand or abs(root.winfo_x() - self.placed[0]) > 40 or abs(root.winfo_y() - self.placed[1]) > 40:
            self.by_hand = True
            root.geometry(f"{WIDTH}x{h}")       # moved by hand: only resize, and remember the place
            self._keep()
            return
        else:
            x, y = place(self.where, sw, sh, WIDTH, h)
        root.geometry(f"{WIDTH}x{h}+{x}+{y}")
        root.update_idletasks()
        self.placed = (root.winfo_x(), root.winfo_y())

    def _show_scrollbar(self, needed: bool):
        if needed and not self.scrollbar.winfo_ismapped():
            self.scrollbar.pack(side="right", fill="y", before=self.canvas)
        elif not needed and self.scrollbar.winfo_ismapped():
            self.scrollbar.pack_forget()
            self.canvas.yview_moveto(0)

    def _wheel(self, event):
        if self.scrollbar.winfo_ismapped():
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _resized(self, event):
        """Its bottom edge dragged by hand: keep that height (the window's own resizes are skipped)."""
        if event.widget is self.root and self.set_h is not None and abs(event.height - self.set_h) > 4:
            self.chosen_h = max(event.height, MIN_HEIGHT)
            self.set_h = event.height
            self._place()

    def _position(self):
        m = re.search(r"\+(-?\d+)\+(-?\d+)$", self.root.geometry())
        return (int(m.group(1)), int(m.group(2))) if m else None

    def _keep(self):
        """Remember where you put the window, for next time."""
        where = self._position()
        if not self.by_hand or not self.keep_file or not where or where == self.kept:
            return
        try:
            save_position(self.keep_file, *where)
            self.kept = where
        except OSError:
            pass

    def wake(self):
        """A second start knocked (from another thread): come to the front at the next poll."""
        self.news.put(("wake", None))

    def _to_front(self):
        root = self.root
        root.deiconify()
        root.lift()
        root.attributes("-topmost", True)
        if not self.on_top.get():
            root.after(200, lambda: root.attributes("-topmost", False))
        root.focus_force()

    def close(self):
        if self.placed is not None:
            if abs(self.root.winfo_x() - self.placed[0]) > 40 or abs(self.root.winfo_y() - self.placed[1]) > 40:
                self.by_hand = True
            self._keep()
        self.root.destroy()

    # --- buttons ---------------------------------------------------------------------------------
    def _toggle_top(self):
        self.root.attributes("-topmost", bool(self.on_top.get()))

    def check_again(self):
        self.headline.configure(text="Checking the tools and mods…")
        self.check_now.set()

    def open_studio(self, part=""):
        """The full page (or a part of it): starts mpm studio inside this window's program if it isn't open yet."""
        if self.studio_server is None and self.source is not None:
            try:
                self.studio_server = studio.make_server(self.source.studio, studio.PORT)
                threading.Thread(target=self.studio_server.serve_forever, daemon=True).start()
            except OSError:
                pass        # the port is taken: an mpm studio is already open; use that one
        webbrowser.open(studio_url(part))

    def open_journal(self):
        """The studio page at its journal: the latest runs; click one to see all it printed."""
        self.open_studio(JOURNAL_PART)

    def open_tools(self):
        """The studio page at its quest doctor and snapshots."""
        self.open_studio(TOOLS_PART)

    # --- news, in the background ----------------------------------------------------------------
    def _work(self):
        next_ready = 0.0
        while True:
            try:
                self.news.put(("live", self.source.live()))
                if time.time() >= next_ready or self.check_now.is_set():
                    self.check_now.clear()
                    self.news.put(("ready", self.source.ready()))
                    next_ready = time.time() + READY_SECONDS
            except Exception as e:      # show it, keep going
                self.news.put(("error", f"{type(e).__name__}: {e}"))
            self.check_now.wait(LIVE_SECONDS)

    def _poll(self):
        changed, error = False, None
        while not self.news.empty():
            kind, value = self.news.get()
            if kind == "live":
                self._live, changed = value, True
            elif kind == "ready":
                self._checks, changed = value, True
            elif kind == "wake":
                self._to_front()
            else:
                error = value
        if changed and self._live is not None:
            self.show(view(self._live, self._checks))
        if error:
            self.progress.configure(text=f"The kit said: {error}")
        self.root.after(500, self._poll)
