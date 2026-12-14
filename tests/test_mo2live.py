"""mpm talking to the Moth Priest MO2 plugin while MO2 runs: hello (is it there, is it really MO2),
get_status (the profile open now), refresh (after mpm deploy), and starting a program from MO2's
own list (list_executables, run_executable, list_runs, wait_for_run). A fake plugin stands in for
MO2: it checks the token and makes the proof the same way the real one does. It starts nothing."""
import hashlib
import hmac
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, ingame, mo2live, ready  # noqa: E402
from helpers import serve  # noqa: E402  (helpers also gives the test run one scratch folder, removed at the end)

TOKEN = "t0k3n-for-tests"
XEDIT = "X:/Modding/Tools/xEdit/SSEEdit.exe"
# MO2's list of executables, as the plugin gave it on the PC (14 Dec 2026), with made-up paths.
EXECUTABLES = [
    {"title": "LOOT", "binary": "X:/Modding/Tools/Loot/LOOT.exe", "arguments": "--game=\"Skyrim Special Edition\"",
     "working_dir": ""},
    {"title": "xEdit", "binary": XEDIT, "arguments": "-SSE -IKnowWhatImDoing -AllowMasterFilesEdit",
     "working_dir": ""},
    {"title": "SKSE", "binary": "X:/Steam/Skyrim Special Edition/skse64_loader.exe", "arguments": "",
     "working_dir": "X:\\Steam\\Skyrim Special Edition"},
]


class FakePlugin:
    """Serves /hello and /mcp on 127.0.0.1 like the plugin; writes connection.json and the token file."""

    def __init__(self, profile="Mod Dev", read_only=False, wrong_proof=False, tool_error=None,
                 executables=EXECUTABLES, run_pid=4242, run_error=None, run_takes=0.0, on_run=None,
                 instance_dir=""):
        """executables: MO2's list. instance_dir: the instance folder get_status names (""; not said). A run_executable is answered as the plugin does (run_id, pid:
        run_pid, "running"), after run_takes seconds (MO2 asking the user first), or refused with
        run_error. on_run(title, args): what the test wants to happen when a program "starts".
        calls: the tools asked, in order; asked: (tool, its arguments) for each. Nothing is started."""
        self.calls, self.asked, self.runs = [], [], []
        fake = self

        def run(arguments):
            """(the answer to a run_executable, None) or (None, why it is refused)."""
            time.sleep(run_takes)
            title = arguments.get("executable")
            if run_error:
                return None, run_error
            if title not in [e["title"] for e in executables]:
                return None, f"No executable titled '{title}' in MO2's list. Use list_executables."
            started = {"run_id": len(fake.runs) + 1, "executable": title, "args": arguments.get("args", []),
                       "pid": run_pid, "status": "running", "seconds": 0.0}
            fake.runs.append(started)
            if on_run:
                on_run(title, arguments.get("args", []))
            return started, None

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
                name, arguments = msg["params"]["name"], msg["params"].get("arguments") or {}
                fake.calls.append(name)
                fake.asked.append((name, arguments))
                said, error = "MO2 refreshed.", tool_error
                if error:
                    pass
                elif name == "get_status":
                    said = {"profile": profile, "mo2_version": "2.5.2", "runs_in_progress": [],
                            "safety": {"read_only": read_only}}
                    if instance_dir:
                        said["instance_dir"] = instance_dir
                elif name == "list_executables":
                    said = executables
                elif name == "run_executable":
                    said, error = run(arguments)
                elif name == "list_runs":
                    said = fake.runs
                elif name == "wait_for_run":
                    found = [r for r in fake.runs if r["run_id"] == arguments.get("run_id")]
                    if found:
                        said = dict(found[0], status="finished", exit_code=0)
                    else:
                        error = "Unknown run_id. Use list_runs."
                text = error or (said if isinstance(said, str) else json.dumps(said))
                result = {"content": [{"type": "text", "text": text}], "isError": bool(error)}
                try:
                    self._send(200, json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}).encode(), proof)
                except OSError:
                    pass            # the asker stopped waiting (the test of an answer that takes too long)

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


class Programs(Base):
    """Starting a program from MO2's own list of executables (the plugin's run_executable)."""

    def test_the_list_of_executables(self):
        f = self.plugin()
        self.assertEqual([e["title"] for e in mo2live.find(f.mo2_exe).executables()], ["LOOT", "xEdit", "SKSE"])
        self.assertEqual(f.calls, ["list_executables"])

    def test_run_gives_the_title_and_our_own_arguments(self):
        f = self.plugin()
        started = mo2live.find(f.mo2_exe).run("xEdit", ["-IKnowWhatImDoing", "-script:x.pas"])
        self.assertEqual((started["run_id"], started["pid"], started["status"]), (1, 4242, "running"))
        self.assertEqual(f.asked, [("run_executable", {"executable": "xEdit",
                                                      "args": ["-IKnowWhatImDoing", "-script:x.pas"]})])

    def test_run_without_arguments_keeps_the_ones_set_in_mo2(self):
        f = self.plugin()
        mo2live.find(f.mo2_exe).run("SKSE")
        self.assertEqual(f.asked, [("run_executable", {"executable": "SKSE"})])     # no "args": MO2's own

    def test_a_title_that_is_not_in_the_list_is_refused(self):
        f = self.plugin()
        with self.assertRaises(mo2live.Failed) as e:
            mo2live.find(f.mo2_exe).run("Notepad")
        self.assertIn("Notepad", str(e.exception))

    def test_looking_at_a_run(self):
        f = self.plugin()
        link = mo2live.find(f.mo2_exe)
        self.assertEqual(link.runs(), [])
        self.assertIsNone(link.run_info(1))
        link.run("SKSE")
        self.assertEqual(link.run_info(1)["executable"], "SKSE")
        self.assertIsNone(link.run_info(2))

    def test_waiting_for_a_run_never_asks_mo2_to_refresh(self):
        f = self.plugin()
        link = mo2live.find(f.mo2_exe)
        link.run("SKSE")
        self.assertEqual(link.wait_for_run(1, 5)["status"], "finished")
        self.assertEqual(f.asked[-1], ("wait_for_run", {"run_id": 1, "timeout_seconds": 5, "refresh": False}))
        with self.assertRaises(mo2live.Failed):
            link.wait_for_run(9, 1)

    def test_an_answer_that_takes_too_long(self):
        f = self.plugin(run_takes=0.6)
        with self.assertRaises(mo2live.TimedOut):
            mo2live.find(f.mo2_exe).run("xEdit", [], timeout=0.2)

    def test_timed_out_still_counts_as_not_running_for_those_who_only_ask_that(self):
        self.assertTrue(issubclass(mo2live.TimedOut, mo2live.NotRunning))

    def test_the_entry_for_a_program_is_found_by_its_file_whatever_the_slashes_and_capitals(self):
        self.assertEqual(mo2live.title_for(EXECUTABLES, "x:\\modding\\tools\\XEDIT\\sseedit.exe"), "xEdit")
        self.assertEqual(mo2live.title_for(EXECUTABLES, XEDIT), "xEdit")
        self.assertEqual(mo2live.title_for(EXECUTABLES, "X:/Other/SSEEdit.exe"), "")
        self.assertEqual(mo2live.title_for([], XEDIT), "")
        self.assertEqual(mo2live.title_for(EXECUTABLES, ""), "")
        self.assertTrue(mo2live.same_file("C:/Users/x/ModOrganizer/SSE/", "c:\\users\\X\\modorganizer\\sse"))
        self.assertFalse(mo2live.same_file("", ""))

    def test_start_says_one_line_while_mo2_takes_long_to_answer(self):
        f = self.plugin(run_takes=0.4)
        said = []
        started = mo2live.start(mo2live.find(f.mo2_exe), "xEdit", ["-x"], say=said.append, say_after=0.05)
        self.assertEqual(started["pid"], 4242)
        self.assertEqual(len(said), 1)
        self.assertIn("MO2 may be asking you to allow it", said[0])

    def test_start_says_nothing_when_mo2_answers_at_once(self):
        f = self.plugin()
        said = []
        mo2live.start(mo2live.find(f.mo2_exe), "xEdit", ["-x"], say=said.append, say_after=5)
        self.assertEqual(said, [])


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
