"""mpm xedit <script> <plugin> [--save] [--param NAME=value] [--timeout s] [--out folder]

Runs an xEdit script on one of our plugins without anyone clicking, through MO2's Mod Dev
profile, and prints what happened. Read-only unless --save. A --save run on a light plugin clears its
ESL flag for the run and always sets it back. See mpm/xedit.py for how a run works.
MO2 may stay open: when it runs with its Moth Priest plugin on the Mod Dev profile, it is asked to
start xEdit itself. With MO2 closed, the kit starts MO2 for the run, as before.
Exit codes: 0 done, 1 the run found or hit a problem, 2 refused (nothing was started).
"""
import os
import platform
import tempfile
from contextlib import nullcontext

from .. import lock, mo2live, plugin, programs, xedit

NAME = "xedit"
HELP = "run an xEdit script on one of our plugins, unattended, through MO2's Mod Dev profile"


def add_arguments(p):
    p.add_argument("script", help="a bundled script (check_errors) or the path to a .pas script template")
    p.add_argument("plugin", help="the plugin's name, e.g. \"Moth Priest - Duskwing Moth.esp\"")
    p.add_argument("--save", action="store_true",
                   help="let xEdit save what the script changed (without it, xEdit is stopped and saves nothing)")
    p.add_argument("--param", action="append", default=[], metavar="NAME=value",
                   help="fills {{NAME}} in the script template (can be given more than once)")
    p.add_argument("--timeout", type=float, default=600, help="seconds before the run is stopped (default 600)")
    p.add_argument("--out", help="where the run folders go (default: a folder in your temp folder)")
    p.add_argument("--owner", help="your name for the PC's lock (see mpm lock; default: MPM_LOCK_OWNER, "
                                   "else \"mpm xedit (N)\" with this run's process id)")


def _params(pairs: list) -> dict:
    out = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep or not name.isidentifier():
            raise xedit.Refused(f"--param needs NAME=value, got: {pair}")
        out[name.upper()] = value
    return out


def _refusal(cfg, args):
    """Everything checked before xEdit starts. Returns (profile, the plugin's path, its masters) or raises Refused."""
    if platform.system() != "Windows":
        raise xedit.Refused("xEdit runs on Windows only")
    if not (cfg.xedit and os.path.isfile(cfg.xedit)):
        raise xedit.Refused('xEdit isn\'t found: set "xedit" in mpm.local.json to the path of SSEEdit.exe')
    if not (cfg.mo2 and os.path.isfile(cfg.mo2)):
        raise xedit.Refused('MO2 isn\'t found: set "mo2" in mpm.local.json to the path of ModOrganizer.exe')
    if not cfg.game_dir:
        raise xedit.Refused('the game folder isn\'t found: set "game_dir" in mpm.local.json')
    profile = xedit.Profile(xedit.instance_dir(cfg.mo2_instance), cfg.game_dir)
    path = xedit.check_target(args.plugin, cfg.own_plugins, profile)
    if args.save:
        xedit.check_save(path, profile)
    with open(path, "rb") as f:
        masters = plugin.read(f.read()).masters
    missing = xedit.missing_masters(masters, profile)
    if missing:
        raise xedit.Refused("masters not in the Mod Dev profile (xEdit would hang without saying why): "
                            + ", ".join(missing))
    return profile, path, masters


def run(args, cfg) -> int:
    try:
        profile, path, masters = _refusal(cfg, args)
        params = _params(args.param)
        from .. import xedit_windows   # Windows only
        if args.save:
            blocker = xedit.save_blocker(programs.running)
            if blocker:
                raise xedit.Refused(blocker)
        if programs.running(xedit.XEDIT_EXE):
            raise xedit.Refused("xEdit is already open: close it first, so this run can't be mixed up with it")
        # "" when MO2 is closed (it is started for the run); else the open MO2 is asked for this title
        link = mo2live.find(cfg.mo2)
        title = xedit.open_mo2_entry(link, cfg.xedit, programs.running, profile.instance_dir)
        out_root = os.path.abspath(args.out) if args.out else os.path.join(tempfile.gettempdir(), "mpm-xedit")
        report, xedit_args = xedit.prepare(args.script, args.plugin, masters, params, args.save, out_root)
    except (xedit.Refused, ValueError) as e:
        print(f"Refused: {e}")
        return 2
    # One game, CK or xEdit at a time on this PC (mpm lock): taken here, released when the run ends.
    try:
        with lock.hold(cfg, args.owner or lock.default_owner("mpm xedit"), "xedit"):
            return _run(args, cfg, profile, path, report, xedit_args, xedit_windows, link, title)
    except (lock.Busy, lock.LedgerError) as e:
        print(f"Refused: {e}")
        return 2


def _run(args, cfg, profile, path, report, xedit_args, xedit_windows, link, title) -> int:
    """title: xEdit's entry in the open MO2's list of executables (link asks that MO2 to start it),
    or "" when MO2 is closed: then MO2's own command line starts it."""
    print(f"{report.script} on {args.plugin} ({'may save' if args.save else 'read-only'}), from {path}")
    print(f"  run folder: {report.run_dir}")
    if title:
        print(f"  through the open MO2 ({xedit.PROFILE} profile): its \"{title}\" entry, with this run's arguments")
        command = [f"(the open MO2 is asked to run its \"{title}\" entry with:)", *xedit_args]
    else:
        command = xedit.mo2_command(cfg.mo2, cfg.mo2_instance, cfg.xedit, xedit_args)
    with open(os.path.join(report.run_dir, "command.txt"), "w", encoding="utf-8") as f:
        f.write(" ".join(f'"{c}"' if " " in c else c for c in command))
    # xEdit's scripts didn't work on a light plugin: a --save run clears its ESL flag, and sets it back
    # when the block ends, also when the run fails.
    with xedit.light_flag_off(path, report.run_dir) if args.save else nullcontext(False) as cleared:
        if cleared:
            print("  light plugin: its ESL flag is cleared for the run, and set back afterwards")
        if title:
            report = _start_and_watch(xedit_windows, _OpenMo2(link, title, xedit_args), report, cfg, args)
        else:
            report = _start_and_watch(xedit_windows, command, report, cfg, args)
    if cleared:
        print("  ESL flag set back" + ("" if report.outcome == "done" else " (the run didn't finish)"))
        saved = profile.find(args.plugin)       # if xEdit's save landed elsewhere (overwrite), flag that too
        if saved and os.path.normcase(saved) != os.path.normcase(path) and xedit.set_light_flag(saved):
            print(f"  ESL flag set back in {saved} too")
    if report.outcome == "refused":
        print(f"Refused: {report.detail}")
        return 2
    if report.outcome == "not_started":
        print("  " + (report.detail or "xEdit didn't start within 2 minutes: look for a message from MO2 "
                                       "on the screen."))
        return 1
    print(f"  {report.outcome} in {report.seconds:.0f} s")
    for e in report.events:
        print(f"  [{e['kind']}] {e['title']!r} {e['detail']}")
    if report.detail:
        print("  " + report.detail.replace("\n", "\n  "))
    for name in report.outputs:
        print(f"  output: {os.path.join(report.run_dir, name)}")
    if report.save and report.outcome == "done":
        print(f"  saved: {profile.find(args.plugin)}")
    return 0 if report.outcome == "done" else 1


class _OpenMo2:
    """Asks the MO2 that is open to start xEdit (see mpm/mo2live.py), and remembers what MO2 answered."""

    def __init__(self, link, title: str, xedit_args: list):
        self.link, self.title, self.xedit_args = link, title, xedit_args
        self.started = {}       # MO2's answer: {"run_id": 3, "pid": 1234, "status": "running", ...}

    def launch(self):
        """Have MO2 start it. Returns the process id MO2 gave (xedit_windows checks it is an SSEEdit)."""
        self.started = mo2live.start(self.link, self.title, self.xedit_args)
        return self.started.get("pid")

    def says(self) -> str:
        """What MO2 knows of the program it started, for when no xEdit showed up."""
        try:
            run = self.link.run_info(self.started.get("run_id")) or {}
        except (mo2live.NotRunning, mo2live.Failed):
            return ""
        if run.get("status") == "finished":
            return (f" MO2 says the program it started ended after {run.get('seconds', 0):g} s "
                    f"(exit code {run.get('exit_code')}).")
        return f" MO2 says the program it started is {run.get('status')} (pid {run.get('pid')})." if run else ""


def _start_and_watch(xedit_windows, how, report, cfg, args):
    """how: MO2's command line (MO2 is closed), or an _OpenMo2 (the open MO2 is asked)."""
    if isinstance(how, _OpenMo2):
        try:
            process = xedit_windows.start_through(how.launch)
        except mo2live.TimedOut as e:
            report.outcome = "not_started"
            report.detail = (f"{e}, so this run has stopped and gives the lock back. If MO2 still shows a "
                             "question about starting xEdit, answer No: nobody is watching that xEdit any "
                             f"more. Then run this again, or {xedit.AS_BEFORE}.")
            return report
        except mo2live.Failed as e:
            report.outcome = "refused"
            report.detail = f"MO2 didn't start xEdit ({e}). To run anyway, {xedit.AS_BEFORE}."
            return report
        except mo2live.NotRunning:
            report.outcome = "not_started"
            report.detail = ("MO2 stopped answering before it started xEdit (was it closed?). Run this again: "
                             "with MO2 closed, mpm xedit starts MO2 itself.")
            return report
    else:
        process = xedit_windows.start(how)
    if process is None:
        report.outcome = "not_started"
        if isinstance(how, _OpenMo2):
            report.detail = ("xEdit didn't start within 2 minutes: look for a message from MO2 on the screen."
                             + how.says())
        return report
    exception_log = os.path.join(os.path.dirname(cfg.xedit), "SSEEditException.log")
    return xedit.watch(process, report, xedit.load_rules(), args.timeout, exception_log)
