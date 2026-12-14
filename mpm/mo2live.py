"""Talking to MO2 while it runs, through its Moth Priest plugin (the same plugin that serves
MO2's tools to Claude). Optional: when MO2 is closed, mpm works from MO2's files as before.

What mpm asks:
    hello       is MO2 running with the plugin, and is it really MO2 on that port?
    get_status  the profile MO2 has open right now (its ini only says which one it opens at start),
                and whether the plugin is set to look-only
    refresh     after `mpm deploy` put files into a mod: MO2 sees new files only after a refresh
    list_executables, run_executable
                start a program from MO2's own list of executables (xEdit for `mpm xedit`), inside
                MO2's virtual folders, without a second MO2. Only a title that is in that list.
    list_runs, wait_for_run
                what became of a program started that way

How it connects, the way the plugin's own bridge does:
    - MO2's folder (the "mo2" setting) has plugins/mo2_mcp/connection.json while MO2 runs. It
      names the port and the token file (in your own LOCALAPPDATA); the token file holds the
      port and a token, new at every MO2 start.
    - POST /hello with a random number: the plugin answers with a proof made from the token. A
      program that only holds the port can't make it, so the token goes only to MO2.
    - POST /mcp with the token and one JSON-RPC "tools/call".
Only on 127.0.0.1. The token is never printed or kept. A tool call shows in MO2's activity list
(the Moth Priest tab), so the corner window only says hello.
"""
import hashlib
import hmac
import json
import os
import secrets
import threading
import urllib.error
import urllib.request

PLUGIN_FOLDER = os.path.join("plugins", "mo2_mcp")
# Starting a program (run_executable): MO2 may first ask you to allow it, and answers only after that.
RUN_ANSWER_SECONDS = 300    # how long MO2 gets to answer
SAY_WAITING_AFTER = 5       # seconds without an answer before start() says that MO2 may be asking


class NotRunning(Exception):
    """MO2 isn't running with the plugin (or something else answers on its port)."""


class TimedOut(NotRunning):
    """MO2's plugin is there, but didn't answer this call in time. A kind of NotRunning, so code
    that only asks "is MO2 there?" goes on as before; code that started something asks for this first."""


class Failed(Exception):
    """The plugin answered, but the tool said no (e.g. look-only)."""


class Link:
    def __init__(self, plugin_dir: str, timeout: float = 5, tool_timeout: float = 120):
        self.plugin_dir = plugin_dir
        self.timeout, self.tool_timeout = timeout, tool_timeout
        self._next_id = 0

    def _connection(self):
        try:
            with open(os.path.join(self.plugin_dir, "connection.json"), encoding="utf-8") as f:
                found = json.load(f)
            with open(found["token_file"], encoding="utf-8") as f:
                secret = json.load(f)
            return int(secret["port"]), str(secret["token"]), str(found.get("version", "?"))
        except (OSError, ValueError, KeyError, TypeError):
            raise NotRunning("MO2 isn't running with its Moth Priest plugin") from None

    def _post(self, port, path, body=b"", headers=None, timeout=None):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, method="POST",
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, {}, b""
        except (OSError, ValueError) as e:
            # Waited too long: Python says TimeoutError, on its own or as the reason inside a URLError.
            if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
                raise TimedOut(f"MO2 didn't answer within {timeout or self.timeout:g} s") from None
            raise NotRunning("MO2 isn't running with its Moth Priest plugin") from None

    def _checked(self):
        """(port, token, version), once the plugin has proved it knows the token."""
        port, token, version = self._connection()
        nonce = secrets.token_hex(16)
        code, headers, _ = self._post(port, "/hello", headers={"X-MO2-Nonce": nonce})
        want = hmac.new(token.encode("ascii"), nonce.encode("ascii"), hashlib.sha256).hexdigest()
        if code != 204 or not hmac.compare_digest(headers.get("X-MO2-Proof", ""), want):
            raise NotRunning(f"something on port {port} answers, but it isn't MO2's Moth Priest plugin")
        return port, token, version

    def hello(self) -> str:
        """The plugin's version, if MO2 runs with it. Not a tool call: nothing shows in MO2."""
        return self._checked()[2]

    def call(self, tool: str, arguments=None, timeout=None):
        """One tool call. timeout: seconds to wait for the answer (default: tool_timeout)."""
        port, token, _ = self._checked()
        self._next_id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._next_id, "method": "tools/call",
                           "params": {"name": tool, "arguments": arguments or {}}}).encode("utf-8")
        code, _, data = self._post(port, "/mcp", body, {"X-MO2-Token": token}, timeout=timeout or self.tool_timeout)
        if code != 200:
            raise NotRunning(f"MO2's plugin answered {code}")
        reply = json.loads(data.decode("utf-8"))
        if "error" in reply:
            raise Failed(reply["error"].get("message", "error"))
        result = reply.get("result") or {}
        text = "\n".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
        if result.get("isError"):
            raise Failed(text)
        try:
            return json.loads(text)
        except ValueError:
            return text

    def status(self) -> dict:
        return self.call("get_status")

    def refresh(self) -> str:
        return self.call("refresh")

    def executables(self) -> list:
        """MO2's list of executables: [{"title", "binary", "arguments", "working_dir"}, ...]."""
        return self.call("list_executables")

    def run(self, title: str, args=None, cwd: str = "", timeout=None) -> dict:
        """Ask MO2 to start the program with this title in its list of executables. args (a list)
        replace the arguments set in MO2; None keeps MO2's own. MO2 answers at once, without
        waiting for the program to end: {"run_id": 3, "executable": title, "pid": 1234,
        "status": "running", ...}. Failed if MO2 says no; TimedOut if it doesn't answer in time
        (default RUN_ANSWER_SECONDS: MO2 may ask you first)."""
        arguments = {"executable": title}
        if args is not None:
            arguments["args"] = list(args)
        if cwd:
            arguments["cwd"] = cwd
        return self.call("run_executable", arguments, timeout=timeout or RUN_ANSWER_SECONDS)

    def runs(self) -> list:
        """The programs started with run() since MO2 started, each as run() answered it, with its
        "status" now ("running" or "finished", then with "exit_code")."""
        return self.call("list_runs")

    def run_info(self, run_id: int):
        """One program started with run(), as runs() lists it now. None if MO2 doesn't know it."""
        return next((r for r in self.runs() if r.get("run_id") == run_id), None)

    def wait_for_run(self, run_id: int, seconds: int) -> dict:
        """Wait up to this many seconds for a started program to end; returns it as runs() lists
        it. MO2 isn't asked to refresh afterwards (the plugin would, unless told not to)."""
        return self.call("wait_for_run", {"run_id": run_id, "timeout_seconds": int(seconds), "refresh": False},
                         timeout=seconds + self.tool_timeout)


def find(mo2_exe: str):
    """A Link to the MO2 at this ModOrganizer.exe (the "mo2" setting), or None without the setting."""
    if not mo2_exe:
        return None
    return Link(os.path.join(os.path.dirname(mo2_exe), PLUGIN_FOLDER))


def same_file(one: str, other: str) -> bool:
    """Two paths to the same file or folder, however they are written: capitals, / or \\."""
    def plain(path):
        return path.replace("\\", "/").rstrip("/").lower()
    return bool(one) and plain(one) == plain(other)


def title_for(executables: list, exe: str) -> str:
    """The title of the entry in MO2's list of executables whose program is this file, or ""."""
    for entry in executables:
        if same_file(exe, str(entry.get("binary", ""))):
            return str(entry.get("title", ""))
    return ""


def start(link: Link, title: str, args=None, say=print, say_after=None) -> dict:
    """link.run(title, args), and one line (through say) if MO2 takes long to answer: it may be
    showing you a question first. Returns what run() returns, and raises what it raises."""
    waiting = threading.Timer(SAY_WAITING_AFTER if say_after is None else say_after, say,
                              ["  waiting for MO2 to answer: MO2 may be asking you to allow it (look at MO2's window)"])
    waiting.daemon = True       # never keeps mpm from ending
    waiting.start()
    try:
        return link.run(title, args)
    finally:
        waiting.cancel()


def refresh_after_change(cfg) -> None:
    """After files went into MO2's mods: have MO2 refresh, if it's running. Says what happened."""
    link = find(cfg.mo2)
    if link is None:
        print("MO2 wasn't asked to refresh (\"mo2\" isn't set): press F5 in MO2 if it's open.")
        return
    try:
        print(str(link.refresh()).strip() or "MO2 refreshed.")
    except NotRunning:
        print("MO2 isn't running: it sees the new files next time it starts.")
    except Failed as e:
        print(f"MO2 didn't refresh ({e}): press F5 in MO2 before starting the game.")
