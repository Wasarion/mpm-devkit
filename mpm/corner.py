"""mpm corner: a small window in a corner of the screen that shows what the kit is doing.

While modding, the screen holds the Claude app, MO2, the Creation Kit, a browser and small
tools; a browser tab gets buried. This window stays on top of them (it can be switched off)
and shows only what matters at a glance:
    - a dot and a headline: ready to mod / things to look at / not ready / running something;
    - a run that's going right now, with its latest line (a long xEdit or voice run);
    - the start-of-session checks that need a look (`mpm ready`), worst first;
    - the last run and what came of it (from the journal);
    - our Papyrus errors and warnings, with the latest one;
    - which of our programs are open;
    - buttons: open the full studio page, check again.
It only reads, the same as `mpm studio`. It's Python's own Tkinter: no installs.

How it's built: view() turns what the kit knows into the texts to show (tested without a
screen). CornerWindow draws them; a background thread asks for news every 2 seconds (the
start-of-session checks every 2 minutes, or at once with "Check again"), so the window
never freezes while git or Windows answer.
"""
import queue
import threading
import time
import webbrowser

from . import papyrus_log, ready, studio

LIVE_SECONDS = 2
READY_SECONDS = 120
WIDTH = 340
MARGIN, TASKBAR = 16, 64            # from the screen's edges; room for the Windows taskbar at the bottom
MOST_PROBLEMS = 6
STUDIO_PORT = 8471
RESULT = {0: "ok", 1: "problems", 2: "refused"}

# Colours: dark, like MO2 and the CK.
BG, FG, MUTED, LINE = "#1f1f1c", "#ecebe6", "#a3a19a", "#34332f"
STATUS = {"ok": "#7fc45a", "warn": "#f0c26b", "bad": "#f19a9a", "busy": "#b9b3f2", "info": "#a3a19a"}


def _seconds(s: int) -> str:
    return f"{s} s" if s < 90 else f"{round(s / 60)} min"


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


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
        v["progress"] = _last_line(run.get("tail", ""))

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
    return v


def place(where: str, screen_w: int, screen_h: int, w: int, h: int):
    """The window's top-left corner for 'bottom-right', 'top-left'..., kept on the screen."""
    x = MARGIN if "left" in where else screen_w - w - MARGIN
    y = MARGIN if "top" in where else screen_h - h - TASKBAR
    return max(0, x), max(0, y)


class CornerSource:
    """Where the window's news comes from: the same as mpm studio, plus mpm ready's checks."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.studio = studio.Studio(cfg)

    def live(self):
        return self.studio.live()

    def ready(self):
        return ready.checks(self.cfg)


class CornerWindow:
    def __init__(self, source, where="bottom-right", start_threads=True):
        import tkinter as tk        # here, so the rest of the kit (and GitHub's tests) never need a screen
        self.tk, self.source, self.where = tk, source, where
        self.root = tk.Tk()
        self.root.title("mpm · Moth Priest dev kit")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.news = queue.Queue()
        self.check_now = threading.Event()
        self.placed = None
        self.studio_server = None
        self._live, self._checks = None, None
        self._build()
        if start_threads:
            threading.Thread(target=self._work, daemon=True).start()
            self.root.after(300, self._poll)

    # --- drawing ---------------------------------------------------------------------------------
    def _label(self, parent, size=9, color=FG, bold=False, mono=False):
        font = ("Consolas" if mono else "Segoe UI", size, "bold" if bold else "normal")
        return self.tk.Label(parent, bg=BG, fg=color, font=font, anchor="w", justify="left", wraplength=WIDTH - 28)

    def _build(self):
        tk = self.tk
        box = tk.Frame(self.root, bg=BG, padx=12, pady=10)
        box.pack(fill="both", expand=True)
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
        self.papyrus = self._label(box)
        self.papyrus.pack(fill="x", pady=(6, 0))
        self.papyrus_last = self._label(box, size=8, color=STATUS["bad"], mono=True)
        self.papyrus_last.pack(fill="x")
        self.programs = self._label(box, size=8, color=MUTED)
        self.programs.pack(fill="x", pady=(6, 0))
        buttons = tk.Frame(box, bg=BG)
        buttons.pack(fill="x", pady=(8, 0))
        style = dict(bg=LINE, fg=FG, activebackground="#46453f", activeforeground=FG, relief="flat",
                     font=("Segoe UI", 8), padx=8, pady=2, cursor="hand2")
        tk.Button(buttons, text="Open studio", command=self.open_studio, **style).pack(side="left")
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
        self.papyrus.configure(text=v["papyrus"])
        self.papyrus_last.configure(text=v["papyrus_last"])
        self.programs.configure(text=v["programs_on"])
        self._place()

    def _place(self):
        """Keep the window in its corner as it grows or shrinks, until you move it yourself."""
        root = self.root
        root.update_idletasks()
        h = root.winfo_reqheight()
        if self.placed and (abs(root.winfo_x() - self.placed[0]) > 40 or abs(root.winfo_y() - self.placed[1]) > 40):
            root.geometry(f"{WIDTH}x{h}")       # moved by hand: only resize
            return
        x, y = place(self.where, root.winfo_screenwidth(), root.winfo_screenheight(), WIDTH, h)
        root.geometry(f"{WIDTH}x{h}+{x}+{y}")
        root.update_idletasks()
        self.placed = (root.winfo_x(), root.winfo_y())

    # --- buttons ---------------------------------------------------------------------------------
    def _toggle_top(self):
        self.root.attributes("-topmost", bool(self.on_top.get()))

    def check_again(self):
        self.headline.configure(text="Checking the tools and mods…")
        self.check_now.set()

    def open_studio(self):
        """The full page: starts mpm studio inside this window's program if it isn't open yet."""
        if self.studio_server is None and self.source is not None:
            try:
                self.studio_server = studio.make_server(self.source.studio, STUDIO_PORT)
                threading.Thread(target=self.studio_server.serve_forever, daemon=True).start()
            except OSError:
                pass        # the port is taken: an mpm studio is already open; use that one
        webbrowser.open(f"http://{studio.HOST}:{STUDIO_PORT}/")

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
            else:
                error = value
        if changed and self._live is not None:
            self.show(view(self._live, self._checks))
        if error:
            self.progress.configure(text=f"The kit said: {error}")
        self.root.after(500, self._poll)
