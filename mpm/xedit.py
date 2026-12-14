"""Run an xEdit (SSEEdit) script without anyone clicking, and report what happened.

What a run does:
1. Checks it may run at all: the target is one of our own plugins (own_plugins in mpm.local.json),
   it and its masters are in MO2's Mod Dev profile, and for a saving run the game and the Creation Kit
   are closed (the game holds plugins open; a CK save would overwrite xEdit's).
2. Writes, in a run folder of its own: the script (from a template), and a plugin list with only the
   target and its masters, so xEdit never loads the profile's whole load order.
3. Starts SSEEdit through MO2, so it sees the profile's mods:
   - MO2 is open, with its Moth Priest plugin, on the Mod Dev profile: that MO2 is asked to start the
     xEdit in its list of executables, with our arguments (open_mo2_entry; mpm/mo2live.py). MO2 stays open.
   - MO2 is closed: `ModOrganizer.exe -p "Mod Dev" run` starts MO2 for it (mo2_command).
   - MO2 is open on another profile, or can't be asked: refused. The kit never switches MO2's profile.
4. Watches xEdit's windows. Only the dialogs in xedit_rules.json are answered. Any other window is
   captured (a .json with its texts and buttons, a .bmp picture) and the run stops: it is never clicked.
5. Reads xEdit's Messages pane: "Aborted: Applying script" (script error) or "Error saving" stops the run.
6. When the script writes DONE.txt:
   - a read-only run **kills** xEdit. In script mode xEdit saves every changed plugin on a normal close,
     without asking (seen on 4.1.5f), so closing the window is never safe. A killed xEdit writes nothing.
   - a `--save` run closes xEdit's window, which makes it save.
7. A `--save` run on a light plugin (ESL flag, TES4 flag 0x200) clears the flag before xEdit starts
   and sets it back afterwards, always, also when the run fails (light_flag_off). xEdit's scripts
   didn't work on our light plugin in Main Quest B2 until the flag was cleared by hand.

What SSEEdit 4.1.5f does was found on a throwaway plugin (4 Dec 2026): in script mode `-autoload` and
`-autoexit` are ignored, the Module Selection dialog always shows, and a missing master makes it hang with
no dialog (only SSEEditException.log next to SSEEdit.exe says why), so masters are checked first.

The design follows AgentCreationKit's xedit/runner.py and xedit/dialogs.py (IronAdamant, MIT License,
https://github.com/IronAdamant/AgentCreationKit): the plugin list, DONE.txt, reading the Messages pane,
killing read-only runs, the dialog allowlist and its rule format. Written again here for Skyrim SE and
MO2's Mod Dev profile, with a run that stops at the first unknown dialog instead of waiting.
"""
import fnmatch
import json
import os
import re
import shutil
import struct
import subprocess
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime

from . import mo2live, plugin

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_FILE = os.path.join(HERE, "xedit_rules.json")
SCRIPTS_DIR = os.path.join(HERE, "xedit_scripts")
PROFILE = "Mod Dev"     # the only MO2 profile mod work happens in
XEDIT_EXE = "SSEEdit.exe"
GAME_EXES = ("SkyrimSE.exe",)
CK_EXES = ("CreationKit.exe",)
# Loaded by the game without being listed in plugins.txt.
OFFICIAL = ("skyrim.esm", "update.esm", "dawnguard.esm", "hearthfires.esm", "dragonborn.esm")


class Refused(Exception):
    """The run was not started, because it couldn't be done safely. Exit code 2."""


# ---------------------------------------------------------------- dialogs

def _caption(text: str) -> str:
    """A button's caption without its '&' shortcut marker: '&Load' -> 'load'."""
    return text.replace("&", "").strip().lower()


@dataclass
class Rule:
    """One window we know, and what to do with it.

    title:   a pattern (regular expression) the whole window title must match
    cls:     a pattern the window's class must match (optional)
    buttons: captions that must all be there (optional; '&' and case don't matter)
    action:  'main' (xEdit's main window), 'ignore', or 'click:<caption>'
    when:    'always', 'save' (only in --save runs) or 'read-only'
    """
    name: str
    title: str
    action: str
    cls: str = ""
    buttons: list = field(default_factory=list)
    when: str = "always"

    def matches(self, window) -> bool:
        if not re.fullmatch(self.title, window.title):
            return False
        if self.cls and not re.fullmatch(self.cls, window.cls):
            return False
        have = {_caption(b.text) for b in window.buttons}
        return all(_caption(b) in have for b in self.buttons)

    def applies(self, save: bool) -> bool:
        return self.when == "always" or self.when == ("save" if save else "read-only")


def load_rules(path: str = RULES_FILE) -> list:
    with open(path, encoding="utf-8") as f:
        return [Rule(**r) for r in json.load(f)["rules"]]


@dataclass
class Event:
    kind: str       # 'main', 'clicked', 'unknown'
    title: str
    cls: str
    detail: str = ""


class Watcher:
    """Looks at xEdit's windows each moment of the run and acts only where a rule says so."""

    def __init__(self, rules: list, save: bool):
        self.rules = [r for r in rules if r.applies(save)]
        self.main = None            # the main window's handle, once seen
        self.events = []
        self._clicked = set()

    def look(self, windows: list, click) -> list:
        """Act on the windows; return the ones no rule knows (the run must stop for them)."""
        unknown = []
        for w in windows:
            rule = next((r for r in self.rules if r.matches(w)), None)
            if rule is None:
                unknown.append(w)
                self.events.append(Event("unknown", w.title, w.cls, "buttons: " + ", ".join(b.text for b in w.buttons)))
            elif rule.action == "main":
                if self.main != w.hwnd:
                    self.main = w.hwnd
                    self.events.append(Event("main", w.title, w.cls, rule.name))
            elif rule.action.startswith("click:") and w.hwnd not in self._clicked:
                want = _caption(rule.action[len("click:"):])
                button = next((b for b in w.buttons if _caption(b.text) == want), None)
                if button is not None and button.enabled:
                    click(button)
                    self._clicked.add(w.hwnd)
                    self.events.append(Event("clicked", w.title, w.cls, f"{button.text} ({rule.name})"))
        return unknown


# ---------------------------------------------------------------- what a run needs

def messages_outcome(text: str):
    """What xEdit's Messages pane says went wrong, or None."""
    if "Aborted: Applying script" in text:
        return "script_error"
    if "Error saving" in text:
        return "save_error"
    return None


def exception_message(path: str, since: float):
    """The 'Message:' line of xEdit's SSEEditException.log, if xEdit wrote it during this run.
    (Only that line: the file also holds the PC's and the user's name.)"""
    try:
        if os.path.getmtime(path) < since - 1:     # (a second's slack: file times are rounded)
            return None
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "replace")
    found = re.findall(r"^\s*Message:\s*(.+?)\s*$", text, re.MULTILINE)
    return found[-1] if found else "xEdit wrote an exception log"


def render_script(template: str, target: str, out_dir: str, params: dict) -> str:
    """Fill a script template: {{TARGET}} (the plugin's name), {{OUT}} (the run folder, ending in a backslash),
    and {{NAME}} for each --param NAME=value. Pascal strings can't hold a quote, so none is allowed."""
    values = {"TARGET": target, "OUT": out_dir.rstrip("\\/") + "\\", **params}
    for key, value in values.items():
        if "'" in value:
            raise ValueError(f"{key} has a quote ('), which the script can't hold: {value}")
        template = template.replace("{{" + key + "}}", value)
    missing = sorted(set(re.findall(r"\{\{(\w+)\}\}", template)))
    if missing:
        raise ValueError("the script needs --param for: " + ", ".join(missing))
    return template


def plugin_list(masters: list, target: str) -> str:
    """The plugins.txt for one run: the target's masters, then the target. Nothing else is loaded."""
    return "# Written by mpm xedit for one run\n" + "".join(f"*{p}\n" for p in [*masters, target])


def xedit_args(plugins_txt: str, script: str, run_dir: str) -> list:
    """SSEEdit's command line. -script: with a full path runs our copy of the script (nothing is written
    into xEdit's own Edit Scripts folder). Backups and cache go to the run folder, not into Data
    (under MO2 that would be the overwrite folder). No -autoload/-autoexit: script mode ignores them."""
    return ["-IKnowWhatImDoing", f"-P:{plugins_txt}",
            f"-B:{os.path.join(run_dir, 'backups')}\\", f"-C:{os.path.join(run_dir, 'cache')}\\",
            f"-script:{script}"]


def mo2_command(mo2_exe: str, instance: str, xedit_exe: str, args: list) -> list:
    """Start xEdit inside MO2's virtual Data folder, in the Mod Dev profile. MO2 starts if it isn't open,
    or hands the command to the MO2 that is open."""
    cmd = [mo2_exe]
    if instance:
        cmd += ["-i", instance]
    return cmd + ["-p", PROFILE, "run", "-a", subprocess.list2cmdline(args), xedit_exe]


# ---------------------------------------------------------------- MO2's Mod Dev profile

@dataclass
class Profile:
    """Where MO2 keeps the Mod Dev profile's files."""
    instance_dir: str
    game_dir: str

    @property
    def dir(self):
        return os.path.join(self.instance_dir, "profiles", PROFILE)

    def _lines(self, name: str) -> list:
        path = os.path.join(self.dir, name)
        if not os.path.isfile(path):
            return []
        with open(path, encoding="utf-8", errors="replace") as f:
            return [line.strip() for line in f if line.strip() and not line.startswith("#")]

    def enabled_mods(self) -> list:
        """The profile's enabled mods, highest priority first (modlist.txt lists them that way)."""
        return [line[1:] for line in self._lines("modlist.txt") if line.startswith("+")]

    def find(self, rel: str):
        """Where a Data file really is, as MO2 shows it to xEdit: the overwrite folder, then the enabled mods
        from the highest priority down, then the game's own Data folder. None if it's nowhere."""
        places = [os.path.join(self.instance_dir, "overwrite")]
        places += [os.path.join(self.instance_dir, "mods", m) for m in self.enabled_mods()]
        places.append(os.path.join(self.game_dir, "Data"))
        for place in places:
            path = os.path.join(place, rel)
            if os.path.isfile(path):
                return path
        return None


def instance_dir(instance: str) -> str:
    """A global MO2 instance's folder: %LOCALAPPDATA%\\ModOrganizer\\<name>."""
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "ModOrganizer", instance)


def check_target(target: str, own_patterns: list, profile: Profile) -> str:
    """The target's path in the Mod Dev profile. Refused if it's not one of ours or can't be loaded."""
    if os.path.basename(target) != target:
        raise Refused(f"give the plugin's name, not a path: {target}")
    if target.lower() in OFFICIAL or not any(fnmatch.fnmatch(target.lower(), p.lower()) for p in own_patterns):
        raise Refused(f"'{target}' isn't one of our plugins (own_plugins: {', '.join(own_patterns)}). "
                      "mpm xedit never runs on Bethesda's or another author's plugin.")
    if not os.path.isdir(profile.dir):
        raise Refused(f"MO2 has no '{PROFILE}' profile in {profile.instance_dir}")
    path = profile.find(target)
    if not path:
        raise Refused(f"'{target}' isn't in the {PROFILE} profile's mods (is its mod enabled?)")
    return path


def check_save(path: str, profile: Profile) -> None:
    """A --save run changes the plugin at `path`. Refused unless it sits in a mod that is on in the
    Mod Dev profile and in no other profile (as deploy and pull ask): a mod a played profile also
    uses, a released one say, is never saved over. A copy in MO2's overwrite folder or in the
    game's own Data folder isn't a working copy either."""
    mods = os.path.normcase(os.path.join(profile.instance_dir, "mods"))
    if os.path.dirname(os.path.dirname(os.path.normcase(path))) != mods:
        raise Refused(f"the copy xEdit would save is {path}, not in one of MO2's mods: --save changes only "
                      f"a [WIP] mod's plugin (move it out of overwrite into its mod first)")
    mod = os.path.basename(os.path.dirname(path))
    others = []
    profiles = os.path.join(profile.instance_dir, "profiles")
    for name in sorted(os.listdir(profiles)):
        if name == PROFILE:
            continue
        listed = os.path.join(profiles, name, "modlist.txt")
        if os.path.isfile(listed):
            with open(listed, encoding="utf-8", errors="replace") as f:
                if any(line.strip() == "+" + mod for line in f):
                    others.append(name)
    if others:
        raise Refused(f"'{mod}' is also on in {', '.join(others)}: --save changes only a working copy that "
                      f"is on in {PROFILE} alone (turn it off there, or use the [WIP] mod)")


def missing_masters(masters: list, profile: Profile) -> list:
    return [m for m in masters if not profile.find(m)]


def mo2_blocker(running) -> str:
    """Why xEdit can't be started with MO2's command line now, or ''. An MO2 that is already open
    takes over the command (MO2's 'secondary process'), and then it may run in whatever profile that
    MO2 has open, not Mod Dev. Seen 4 Dec 2026: the hand-over can also just fail. (An open MO2 that
    has its Moth Priest plugin is asked through the plugin instead: see open_mo2_entry.)"""
    if running("ModOrganizer.exe"):
        return ("MO2 is open: close it first. An open MO2 takes over the start and could run xEdit in the "
                "profile it has open instead of Mod Dev.")
    return ""


AS_BEFORE = "close MO2 and run this again: mpm xedit then starts MO2 itself, on Mod Dev"


def open_mo2_entry(link, xedit_exe: str, running, instance: str = "") -> str:
    """How xEdit is going to be started. Returns
    - the title of xEdit's entry in the open MO2's list of executables: that MO2 is asked to start it;
    - "" when MO2 is closed: MO2 is started for it, as before (mo2_command).
    Refused when MO2 is open but can't do it: its Moth Priest plugin doesn't answer, it has another
    profile open (the kit never switches it) or another instance than the kit checked the plugin in,
    the plugin is set to look-only, or its list has no entry for our xEdit. Nothing is started here.
    link: mo2live.find(the "mo2" setting); xedit_exe: the "xedit" setting; running(exe name) -> is it
    open (programs.running); instance: the folder of the kit's MO2 instance (instance_dir())."""
    try:
        status = link.status() if link else None
        if not isinstance(status, dict):
            raise mo2live.NotRunning("no status")
    except mo2live.NotRunning:
        blocker = mo2_blocker(running)
        if blocker:
            raise Refused(blocker + " (Its Moth Priest plugin didn't answer, so it can't be asked to "
                          "start xEdit itself.)") from None
        return ""
    except mo2live.Failed as e:
        raise Refused(f"MO2 is open, but its Moth Priest plugin won't say which profile it has open ({e}). "
                      f"To run anyway, {AS_BEFORE}.") from None
    profile = status.get("profile")
    if profile != PROFILE:
        raise Refused(f"MO2 has the '{profile}' profile open: mpm xedit runs in {PROFILE} only, and never "
                      f"switches MO2's profile. Switch MO2 to {PROFILE} yourself, or {AS_BEFORE}.")
    theirs = status.get("instance_dir")
    if theirs and instance and not mo2live.same_file(theirs, instance):
        raise Refused(f"the open MO2 works in another instance ({theirs}) than the kit's ({instance}, the "
                      f"\"mo2_instance\" setting), so its {PROFILE} profile isn't the one that was checked. "
                      "Open the kit's instance in MO2, or close MO2 and run this again.")
    if (status.get("safety") or {}).get("read_only"):
        raise Refused("MO2's Moth Priest plugin is set to look-only, so it may not start xEdit. Turn "
                      f"look-only off in MO2 (the Moth Priest tab), or {AS_BEFORE}.")
    try:
        title = mo2live.title_for(link.executables(), xedit_exe)
    except (mo2live.NotRunning, mo2live.Failed) as e:
        raise Refused(f"MO2's Moth Priest plugin didn't give MO2's list of executables ({e}). "
                      f"To run anyway, {AS_BEFORE}.") from None
    if not title:
        raise Refused(f"MO2's list of executables has no entry for {xedit_exe} (the \"xedit\" setting). Add it "
                      "in MO2: the list next to the Run button > <Edit...> > + > \"Add from file...\" > that "
                      f"SSEEdit.exe. Or {AS_BEFORE}.")
    return title


def save_blocker(running) -> str:
    """Why a saving run must not start now, or ''. running(exe_name) -> is it open (programs.running)."""
    for exe in GAME_EXES:
        if running(exe):
            return f"the game is running ({exe}): it holds the plugins open, so xEdit can't replace them. Close it."
    for exe in CK_EXES:
        if running(exe):
            return (f"the Creation Kit is running ({exe}): a save from it would overwrite xEdit's. "
                    "Close it (without saving, if it isn't your work).")
    return ""


# ---------------------------------------------------------------- the run

# How watch() paces itself, in seconds. The tests make them short: their pretend xEdit answers at once.
LOOK_PAUSE = 0.3        # between two looks at xEdit's windows
READ_PAUSE = 2.0        # between two reads of the Messages pane and the exception log
CLOSE_PAUSE = 1.0       # after the script is done, before closing a --save run's window


@dataclass
class Report:
    script: str
    target: str
    save: bool
    run_dir: str
    # done | script_error | save_error | xedit_error | unknown_dialog | timeout | exited | not_started |
    # refused (the open MO2 said no to starting xEdit)
    outcome: str = "pending"
    seconds: float = 0.0
    detail: str = ""
    events: list = field(default_factory=list)
    outputs: list = field(default_factory=list)


# Files in the run folder that aren't the script's output: ours, and the window sizes xEdit keeps
# next to the plugin list when it closes.
BEFORE_DIR = "plugin before the run"     # light_flag_off keeps the plugin as it was in here
OUR_FILES = {"plugins.txt", "DONE.txt", "report.json", "messages.txt", "command.txt", "plugins.sseviewsettings",
             BEFORE_DIR}


def watch(system, report: Report, rules: list, timeout: float, exception_log: str = "") -> Report:
    """Follow one started xEdit until it's finished, and fill in the report.

    system is what the run needs from Windows: pid, alive(), windows(), click(button), close(hwnd),
    kill(), messages(main hwnd), screenshot(hwnd) -> bytes or None. The real one is mpm.xedit_windows;
    the tests use a pretend xEdit."""
    run_dir = report.run_dir
    done_file = os.path.join(run_dir, "DONE.txt")
    watcher = Watcher(rules, report.save)
    start = time.time()
    closing = None              # when a --save run closed xEdit's window
    next_read = 0.0
    try:
        while system.alive():
            unknown = watcher.look(system.windows(), system.click)
            if unknown:
                for n, w in enumerate(unknown):
                    stem = os.path.join(run_dir, f"unknown_{n + 1}")
                    with open(stem + ".json", "w", encoding="utf-8") as f:
                        json.dump({"title": w.title, "class": w.cls, "buttons": [b.text for b in w.buttons],
                                   "texts": w.texts}, f, indent=1)
                    picture = system.screenshot(w.hwnd)
                    if picture:
                        with open(stem + ".bmp", "wb") as f:
                            f.write(picture)
                report.outcome = "unknown_dialog"
                report.detail = (f"{len(unknown)} window(s) no rule knows, never clicked: "
                                 + "; ".join(repr(w.title) for w in unknown) + " (see unknown_*.bmp)")
                break
            if time.time() >= next_read:
                next_read = time.time() + READ_PAUSE
                if watcher.main:
                    text = system.messages(watcher.main)
                    failed = messages_outcome(text)
                    if failed:
                        report.outcome = failed
                        report.detail = "\n".join(text.splitlines()[-6:])
                        break
                said = exception_message(exception_log, start) if exception_log else None
                if said:
                    report.outcome, report.detail = "xedit_error", said
                    break
            if os.path.exists(done_file) and closing is None:
                if not report.save:
                    report.outcome = "done"     # read-only: kill, never close (a close would save)
                    break
                if watcher.main:
                    time.sleep(CLOSE_PAUSE)     # let xEdit come back from the script
                    system.close(watcher.main)  # a normal close: xEdit saves the changed plugins
                    closing = time.time()
            if time.time() - start > timeout:
                report.outcome = "timeout"
                report.detail = f"nothing finished in {timeout:.0f} s"
                if watcher.main:
                    picture = system.screenshot(watcher.main)
                    if picture:
                        with open(os.path.join(run_dir, "timeout_main_window.bmp"), "wb") as f:
                            f.write(picture)
                break
            time.sleep(LOOK_PAUSE)
        else:
            # xEdit ended by itself: after our close in a --save run that's how it should be
            if report.outcome == "pending":
                report.outcome = "done" if closing is not None else "exited"
                if closing is None:
                    report.detail = "xEdit closed before the script said it was done"
        if watcher.main and system.alive():
            with open(os.path.join(run_dir, "messages.txt"), "w", encoding="utf-8") as f:
                f.write(system.messages(watcher.main))
    finally:
        if system.alive():
            system.kill()               # never left running; a killed xEdit saves nothing
    report.seconds = round(time.time() - start, 1)
    report.events = [asdict(e) for e in watcher.events]
    report.outputs = sorted(n for n in os.listdir(run_dir) if n not in OUR_FILES and not n.endswith(".pas")
                            and os.path.isfile(os.path.join(run_dir, n)))
    with open(os.path.join(run_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(asdict(report), f, indent=1)
    return report


def script_template(script: str) -> tuple:
    """(name, template text) for a bundled script name (e.g. check_errors) or a path to a .pas file."""
    path = script if script.lower().endswith(".pas") else os.path.join(SCRIPTS_DIR, script + ".pas")
    if not os.path.isfile(path):
        bundled = sorted(n[:-4] for n in os.listdir(SCRIPTS_DIR) if n.endswith(".pas"))
        raise Refused(f"no script '{script}' (bundled: {', '.join(bundled)}; or give a path to a .pas file)")
    with open(path, encoding="utf-8") as f:
        return os.path.splitext(os.path.basename(path))[0], f.read()


def prepare(script: str, target: str, masters: list, params: dict, save: bool, out_root: str) -> tuple:
    """Make the run folder with the script and the plugin list. Returns (report, xEdit's arguments)."""
    name, template = script_template(script)
    run_dir = os.path.join(out_root, datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + name)
    os.makedirs(run_dir)
    pas = os.path.join(run_dir, f"mpm_{name}.pas")
    with open(pas, "w", encoding="utf-8") as f:
        f.write(render_script(template, target, run_dir, params))
    plugins = os.path.join(run_dir, "plugins.txt")
    with open(plugins, "w", encoding="utf-8") as f:
        f.write(plugin_list(masters, target))
    return Report(name, target, save, run_dir), xedit_args(plugins, pas, run_dir)


# ---------------------------------------------------------------- light plugins

def _flags(data: bytes) -> int:
    return struct.unpack_from("<I", data, 8)[0]       # TES4 record: type, size, then the flags


def _with_flags(data: bytes, flags: int) -> bytes:
    return data[:8] + struct.pack("<I", flags) + data[12:]


def _write(path: str, data: bytes, tries: int = 20) -> None:
    """Write the file; xEdit may hold it a moment after it's stopped, so try again for a few seconds."""
    for attempt in range(tries):
        try:
            with open(path, "wb") as f:
                f.write(data)
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(0.5)


@contextmanager
def light_flag_off(path: str, run_dir: str):
    """For a --save run: if the plugin at path is light (ESL flag), clear the flag while the run is on,
    and set it back afterwards, whatever happens (the run fails, mpm is stopped with Ctrl+C...).
    Yields True when the flag was cleared, False for a full plugin (then nothing is touched).

    The plugin as it was is copied to <run_dir>/plugin before the run/ first. Afterwards, the flag is set
    in what xEdit saved, so its changes stay. If what's there then isn't a plugin (a save cut short),
    the plugin as it was is put back."""
    with open(path, "rb") as f:
        before = f.read()
    if not plugin.read(before).light:
        yield False
        return
    keep = os.path.join(run_dir, BEFORE_DIR)
    os.makedirs(keep, exist_ok=True)
    shutil.copy2(path, os.path.join(keep, os.path.basename(path)))
    _write(path, _with_flags(before, _flags(before) & ~plugin.FLAG_LIGHT))
    try:
        yield True
    finally:
        try:
            with open(path, "rb") as f:
                after = f.read()
            plugin.read(after)
        except Exception:               # gone, or not a whole plugin
            after = None
        _write(path, _with_flags(after, _flags(after) | plugin.FLAG_LIGHT) if after else before)


def set_light_flag(path: str) -> bool:
    """Set the ESL flag in the plugin at path. True if it was set; False if it was there already, or
    the file isn't a plugin (then it's left alone)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
        if plugin.read(data).light:
            return False
    except Exception:
        return False
    _write(path, _with_flags(data, _flags(data) | plugin.FLAG_LIGHT))
    return True
