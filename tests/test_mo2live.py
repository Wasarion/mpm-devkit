"""mpm talking to the Moth Priest MO2 plugin while MO2 runs: hello (is it there, is it really MO2),
get_status (the profile open now), refresh (after mpm deploy). A fake plugin stands in for MO2:
it checks the token and makes the proof the same way the real one does."""
import hashlib
import hmac
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, ingame, mo2live, ready  # noqa: E402
from helpers import serve  # noqa: E402  (helpers also gives the test run one scratch folder, removed at the end)

TOKEN = "t0k3n-for-tests"


class FakePlugin:
    """Serves /hello and /mcp on 127.0.0.1 like the plugin; writes connection.json and the token file."""

    def __init__(self, profile="Mod Dev", read_only=False, wrong_proof=False, tool_error=None):
        self.calls = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body=b"", proof=""):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                if proof:
                    self.send_header("X-MO2-Proof", proof)
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                nonce = self.headers.get("X-MO2-Nonce", "").encode()
                key = b"not the token" if wrong_proof else TOKEN.encode()
                proof = hmac.new(key, nonce, hashlib.sha256).hexdigest() if nonce else ""
                if self.path == "/hello":
                    return self._send(204, proof=proof)
                if self.headers.get("X-MO2-Token") != TOKEN:
                    return self._send(401)
                msg = json.loads(body)
                name = msg["params"]["name"]
                fake.calls.append(name)
                if tool_error:
                    result = {"content": [{"type": "text", "text": tool_error}], "isError": True}
                elif name == "get_status":
                    status = {"profile": profile, "mo2_version": "2.5.2", "safety": {"read_only": read_only}}
                    result = {"content": [{"type": "text", "text": json.dumps(status)}], "isError": False}
                else:
                    result = {"content": [{"type": "text", "text": "MO2 refreshed."}], "isError": False}
                self._send(200, json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}).encode(), proof)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        serve(self.httpd)
        port = self.httpd.server_address[1]
        self.mo2_dir = tempfile.mkdtemp(prefix="mpm-mo2exe-")
        self.mo2_exe = os.path.join(self.mo2_dir, "ModOrganizer.exe")
        plugin = os.path.join(self.mo2_dir, "plugins", "mo2_mcp")
        os.makedirs(plugin)
        secret = os.path.join(tempfile.mkdtemp(prefix="mpm-secret-"), "connection-x.json")
        with open(secret, "w", encoding="utf-8") as f:
            json.dump({"port": port, "token": TOKEN}, f)
        with open(os.path.join(plugin, "connection.json"), "w", encoding="utf-8") as f:
            json.dump({"port": port, "version": "1.1.0", "token_file": secret}, f)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Base(unittest.TestCase):
    def setUp(self):
        self.fakes = []

    def tearDown(self):
        for f in self.fakes:
            f.close()

    def plugin(self, **kw):
        f = FakePlugin(**kw)
        self.fakes.append(f)
        return f


class Link(Base):
    def test_hello_and_status(self):
        f = self.plugin()
        link = mo2live.find(f.mo2_exe)
        self.assertEqual(link.hello(), "1.1.0")
        self.assertEqual(link.status()["profile"], "Mod Dev")
        self.assertEqual(f.calls, ["get_status"])          # hello isn't a tool call: nothing in MO2's activity list

    def test_refresh(self):
        f = self.plugin()
        self.assertEqual(mo2live.find(f.mo2_exe).refresh(), "MO2 refreshed.")
        self.assertEqual(f.calls, ["refresh"])

    def test_mo2_not_running(self):
        folder = tempfile.mkdtemp()
        with self.assertRaises(mo2live.NotRunning):
            mo2live.find(os.path.join(folder, "ModOrganizer.exe")).hello()

    def test_no_mo2_setting(self):
        self.assertIsNone(mo2live.find(""))

    def test_a_stale_connection_file(self):
        f = self.plugin()
        link = mo2live.find(f.mo2_exe)
        f.close()
        self.fakes.remove(f)
        link.timeout = 0.3      # Windows takes 2 s to say nothing listens on a port (Linux says it at once)
        with self.assertRaises(mo2live.NotRunning):
            link.hello()

    def test_something_else_on_the_port_gets_no_token(self):
        f = self.plugin(wrong_proof=True)
        with self.assertRaises(mo2live.NotRunning):
            mo2live.find(f.mo2_exe).status()
        self.assertEqual(f.calls, [])        # the token and the call were never sent

    def test_a_tool_error(self):
        f = self.plugin(tool_error="Refused: read only")
        with self.assertRaises(mo2live.Failed) as e:
            mo2live.find(f.mo2_exe).refresh()
        self.assertIn("read only", str(e.exception))


class InReady(Base):
    def test_running_and_mod_dev_open(self):
        f = self.plugin()
        found = ready.mo2_live(f.mo2_exe, full=True)
        self.assertEqual([c.level for c in found], ["ok", "ok"], found)
        self.assertIn("1.1.0", found[0].text)
        self.assertIn("Mod Dev", found[1].text)

    def test_another_profile_open(self):
        f = self.plugin(profile="Step Guide 3.0")
        found = ready.mo2_live(f.mo2_exe, full=True)
        self.assertIn("Step Guide 3.0", "\n".join(c.text for c in found if c.level == "warn"))

    def test_look_only(self):
        f = self.plugin(read_only=True)
        self.assertIn("look", "\n".join(c.text for c in ready.mo2_live(f.mo2_exe, full=True)).lower())

    def test_light_check_only_says_hello(self):
        f = self.plugin()
        found = ready.mo2_live(f.mo2_exe, full=False)       # the corner window, every 2 minutes
        self.assertEqual([c.level for c in found], ["ok"])
        self.assertEqual(f.calls, [])

    def test_mo2_closed(self):
        found = ready.mo2_live(os.path.join(tempfile.mkdtemp(), "ModOrganizer.exe"), full=True)
        self.assertEqual([c.level for c in found], ["info"])
        self.assertIn("isn't running", found[0].text)


class InTest(Base):
    def test_mpm_test_refuses_when_mo2_has_another_profile_open(self):
        f = self.plugin(profile="Step Guide 3.0")
        with self.assertRaises(ingame.Refused) as e:
            ingame.check_live_profile(mo2live.find(f.mo2_exe))
        self.assertIn("Step Guide 3.0", str(e.exception))

    def test_mpm_test_goes_on_with_mod_dev_or_without_the_plugin(self):
        ingame.check_live_profile(mo2live.find(self.plugin().mo2_exe))
        ingame.check_live_profile(mo2live.find(os.path.join(tempfile.mkdtemp(), "ModOrganizer.exe")))
        ingame.check_live_profile(None)


class AfterDeploy(Base):
    def test_mo2_is_refreshed(self):
        f = self.plugin()
        with redirect_stdout(io.StringIO()) as out:
            mo2live.refresh_after_change(config.Config(mo2=f.mo2_exe))
        self.assertEqual(f.calls, ["refresh"])
        self.assertIn("MO2 refreshed", out.getvalue())

    def test_mo2_closed_needs_no_refresh(self):
        with redirect_stdout(io.StringIO()) as out:
            mo2live.refresh_after_change(config.Config(mo2=os.path.join(tempfile.mkdtemp(), "ModOrganizer.exe")))
        self.assertIn("next time it starts", out.getvalue())


if __name__ == "__main__":
    unittest.main()
