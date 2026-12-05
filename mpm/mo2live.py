"""Talking to MO2 while it runs, through its Moth Priest plugin (the same plugin that serves
MO2's tools to Claude). Optional: when MO2 is closed, mpm works from MO2's files as before.

What mpm asks:
    hello       is MO2 running with the plugin, and is it really MO2 on that port?
    get_status  the profile MO2 has open right now (its ini only says which one it opens at start),
                and whether the plugin is set to look-only
    refresh     after `mpm deploy` put files into a mod: MO2 sees new files only after a refresh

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
import urllib.error
import urllib.request

PLUGIN_FOLDER = os.path.join("plugins", "mo2_mcp")


class NotRunning(Exception):
    """MO2 isn't running with the plugin (or something else answers on its port)."""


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
        except (OSError, ValueError):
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

    def call(self, tool: str, arguments=None):
        port, token, _ = self._checked()
        self._next_id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._next_id, "method": "tools/call",
                           "params": {"name": tool, "arguments": arguments or {}}}).encode("utf-8")
        code, _, data = self._post(port, "/mcp", body, {"X-MO2-Token": token}, timeout=self.tool_timeout)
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


def find(mo2_exe: str):
    """A Link to the MO2 at this ModOrganizer.exe (the "mo2" setting), or None without the setting."""
    if not mo2_exe:
        return None
    return Link(os.path.join(os.path.dirname(mo2_exe), PLUGIN_FOLDER))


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
