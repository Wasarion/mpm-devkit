"""mpm studio: a page in your browser that shows what's going on while we make a mod.

It's served by Python itself (http.server, no installs), only on this PC (127.0.0.1), and it
only reads: it never changes a file and never starts a program. It shows
    - which of our programs are open (the game, MO2, the Creation Kit, xEdit) and whether
      Papyrus logging is on;
    - a run that's going right now, with its output as it's printed (from the journal);
    - the journal: the latest runs and what came of them (click one for all it printed);
    - each mod in the moth-priest-mods clone: its version, the release checks, its plugins
      (how much of the light range they use, the header's next object ID);
    - the Papyrus log's entries about our mods (as `mpm papyrus-log show`);
    - each mod's newest `mpm test` run: its tests, their steps, where one failed, its
      screenshots (from the run's results.json, see mpm/testrun.py), also while it runs;
    - each mod's dialogue written as text: its topics and lines, which have a voice file,
      and each line's test and its last result (mpm/dialogue_state.py).
The page (studio_page.html) asks for these as JSON every few seconds:
    /api/live   programs, running runs, journal, Papyrus (cheap: every 2 s)
    /api/mods   the mods and their checks (slower: every 30 s)
    /api/dialogue   each mod's dialogue text: topics, lines, voice files, tests (every 10 s)
    /api/setup  what mpm doctor finds on this PC, and which commands can run (every 5 minutes)
    /api/run?id=<id>   everything one run printed (only ids the journal knows)
    /api/shot?mod=<mod>&run=<run>&name=<name>   a test run's screenshot (only ones its results list)
"""
import dataclasses
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import VERSION, build, dialogue_state, doctor, journal, papyrus_log, plugin, programs, release, testrun, xedit

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "studio_page.html")
HOST = "127.0.0.1"          # this PC only: nothing on the network can see the page
PORT = 8471                 # the page is http://127.0.0.1:8471/ (mpm studio --port picks another)
TAIL_LINES = 40             # of a running run's output
JOURNAL_ENTRIES = 50
PAPYRUS_ENTRIES = 100
PC_SECONDS = 5              # how long the list of open programs is kept before asking Windows again
MODS_SECONDS = 20
DIALOGUE_SECONDS = 8
SCRIPTS_SECONDS = 60
SETUP_SECONDS = 300         # doctor runs programs (dotnet, Spriggit, PowerShell): not too often
MO2_EXE = "ModOrganizer.exe"
PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".bmp": "image/bmp"}


def mods_state(repo: str, private_words: list, builds: str = "") -> list:
    """Each mod folder in the repo (a folder with CHANGELOG.md): version, release checks, plugins.
    With builds, the checks include the dialogue's voices (release._check_voices)."""
    if not repo or not os.path.isdir(repo):
        return []
    mods = []
    for name in sorted(os.listdir(repo)):
        if name.startswith(".") or not os.path.isfile(os.path.join(repo, name, "CHANGELOG.md")):
            continue
        version = release.latest_version(repo, name)
        if version:
            findings = release.check(repo, name, version, private_words, builds)
        else:
            findings = [("error", "CHANGELOG.md has no '## X.Y.Z' heading")]
        mods.append({
            "name": name,
            "version": version,
            "errors": sum(1 for level, _ in findings if level == "error"),
            "warnings": sum(1 for level, _ in findings if level == "warning"),
            "findings": [[level, text] for level, text in findings],
            "plugins": _plugins(os.path.join(repo, name, "mod")),
        })
    return mods


def _plugins(folder: str) -> list:
    found = []
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    for name in names:
        if not name.lower().endswith(plugin.ENDINGS):
            continue
        try:
            with open(os.path.join(folder, name), "rb") as f:
                info = plugin.read(f.read())
        except Exception as e:      # a broken plugin is shown on the page, not a crash
            found.append({"name": name, "error": f"can't read it: {e}"})
            continue
        found.append({"name": name, "light": info.light, "master": info.master, "masters": info.masters,
                      "new": len(info.own_ids), "overrides": info.overrides,
                      "next_id": f"0x{info.next_id:X}", "light_max": plugin.light_max(info)})
    return found


def _tail(path: str, lines: int) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-lines:])
    except OSError:
        return ""


class Studio:
    """What the page shows, read fresh (or from a short cache) on each request.
    log_path and running can be swapped in the tests."""

    def __init__(self, cfg, log_path=papyrus_log.log_path, running=None):
        self.cfg = cfg
        self.log_path = log_path
        self.running = running or programs.running
        self._lock = threading.Lock()
        self._cache = {}

    def _cached(self, key, seconds, make):
        with self._lock:
            at, value = self._cache.get(key, (0, None))
            if time.time() - at > seconds:
                value = make()
                self._cache[key] = (time.time(), value)
            return value

    def _is_open(self, exe: str):
        try:
            return self.running(exe)
        except Exception:       # not on Windows, or tasklist failed: unknown
            return None

    def pc(self) -> dict:
        def look():
            try:
                logging = papyrus_log.state(papyrus_log.profile_dir(self.cfg))
            except Exception:
                logging = "unknown"
            return {"game": any(self._is_open(e) for e in xedit.GAME_EXES),
                    "mo2": self._is_open(MO2_EXE),
                    "ck": any(self._is_open(e) for e in xedit.CK_EXES),
                    "xedit": self._is_open(xedit.XEDIT_EXE),
                    "papyrus_logging": logging}
        return self._cached("pc", PC_SECONDS, look)

    def papyrus(self) -> dict:
        log = self.log_path()
        if not os.path.isfile(log):
            return {"log": log, "written": None, "entries": [], "errors": 0, "warnings": 0}
        repo = self.cfg.mods_repo
        scripts = self._cached("scripts", SCRIPTS_SECONDS,
                               lambda: papyrus_log.script_names(repo) if repo and os.path.isdir(repo) else set())
        ours = papyrus_log.ours(papyrus_log.read_log(log), scripts, self.cfg.own_plugins)
        kinds = [papyrus_log.kind(e) for e in ours]
        return {"log": log,
                "written": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(log))),
                "scripts_known": bool(scripts),
                "entries": [{"kind": k, "lines": e} for k, e in zip(kinds, ours)][-PAPYRUS_ENTRIES:],
                "errors": kinds.count("error"), "warnings": kinds.count("warning")}

    def live(self, now=None) -> dict:
        now = time.time() if now is None else now
        folder = self.cfg.journal
        running = []
        for mark in journal.running(folder, now) if folder else []:
            running.append({"id": mark["id"], "what": journal.what_ran(mark), "started": mark.get("started"),
                            "seconds": int(now - mark.get("started_at", now)),
                            "tail": _tail(os.path.join(folder, journal.RUNS, mark["id"] + ".txt"), TAIL_LINES)})
        entries = [dict(e, what=journal.what_ran(e)) for e in journal.read(folder, JOURNAL_ENTRIES)] if folder else []
        return {"kit": VERSION, "journal_dir": folder, "mods_repo": self.cfg.mods_repo,
                "pc": self.pc(), "running": running, "journal": entries, "papyrus": self.papyrus(),
                "tests": testrun.latest(build.builds_dir(self.cfg))}

    def picture(self, mod: str, run: str, name: str):
        """(bytes, content type) of a screenshot a test run lists; else None."""
        path = testrun.picture(build.builds_dir(self.cfg), mod, run, name)
        kind = PICTURES.get(os.path.splitext(path or "")[1].lower())
        if not kind:
            return None
        with open(path, "rb") as f:
            return f.read(), kind

    def mods(self) -> list:
        return self._cached("mods", MODS_SECONDS, lambda: mods_state(self.cfg.mods_repo, self.cfg.private_words,
                                                                build.builds_dir(self.cfg)))

    def dialogue(self) -> list:
        return self._cached("dialogue", DIALOGUE_SECONDS,
                            lambda: dialogue_state.all_mods(self.cfg.mods_repo, build.builds_dir(self.cfg)))

    def setup(self) -> dict:
        """What mpm doctor finds: every finding, and which commands can run on this PC."""
        def look():
            found = doctor.findings(self.cfg)
            from . import cli
            works, not_yet = doctor.commands(found, cli.load_commands())
            return {"findings": [dataclasses.asdict(f) for f in found], "works": works, "not_yet": not_yet,
                    "missing": len(doctor.problems(found)), "checked": time.strftime("%H:%M")}
        return self._cached("setup", SETUP_SECONDS, look)

    def run_output(self, run_id: str):
        """Everything a run printed, for an id the journal knows (never any other file); else None."""
        folder = self.cfg.journal
        if not folder or not run_id:
            return None
        known = {e.get("id") for e in journal.read(folder)} | {m.get("id") for m in journal.running(folder)}
        if run_id not in known:
            return None
        try:
            with open(os.path.join(folder, journal.RUNS, run_id + ".txt"), encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            return None


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False     # on Windows, reuse would let two servers share a port
    daemon_threads = True


def make_server(studio: Studio, port: int, host: str = HOST):
    """The web server for the page. Raises OSError when the port is in use."""

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, body: bytes, kind: str):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, value):
            self._send(200, json.dumps(value).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            url = urlparse(self.path)
            try:
                if url.path in ("/", "/index.html"):
                    with open(PAGE, "rb") as f:
                        self._send(200, f.read(), "text/html; charset=utf-8")
                elif url.path == "/api/live":
                    self._json(studio.live())
                elif url.path == "/api/dialogue":
                    self._json({"dialogue": studio.dialogue()})
                elif url.path == "/api/mods":
                    self._json({"mods": studio.mods()})
                elif url.path == "/api/setup":
                    self._json(studio.setup())
                elif url.path == "/api/shot":
                    q = parse_qs(url.query)
                    found = studio.picture(*(q.get(k, [""])[0] for k in ("mod", "run", "name")))
                    if found is None:
                        self._send(404, b"No such picture.", "text/plain; charset=utf-8")
                    else:
                        self._send(200, *found)
                elif url.path == "/api/run":
                    text = studio.run_output(parse_qs(url.query).get("id", [""])[0])
                    if text is None:
                        self._send(404, b"No such run.", "text/plain; charset=utf-8")
                    else:
                        self._send(200, text.encode("utf-8"), "text/plain; charset=utf-8")
                else:
                    self._send(404, b"Not here.", "text/plain; charset=utf-8")
            except Exception as e:     # show the problem on the page; keep serving
                self._send(500, f"{type(e).__name__}: {e}".encode("utf-8"), "text/plain; charset=utf-8")

        def _refuse(self):
            self._send(405, b"mpm studio only reads.", "text/plain; charset=utf-8")

        do_POST = do_PUT = do_DELETE = do_PATCH = _refuse

        def log_message(self, *args):   # no line per request in the console
            pass

    return _Server((host, port), Handler)
