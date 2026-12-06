import io
import json
import os
import socket
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import cli, config, doctor, journal, studio, testrun  # noqa: E402
from mpm.commands import studio as studio_command  # noqa: E402
from helpers import fake_repo, plugin, write  # noqa: E402

OURS = ("[12/05/2026 - 10:24:01AM] error: Cannot call Cast() on a None object, aborting function call\r\n"
        "stack:\r\n\t[Active effect 1].MPM_DuskDreamsEffect.OnEffectStart() - \"MPM_DuskDreamsEffect.psc\" Line 12\r\n")
NOISE = "[12/05/2026 - 10:22:51AM] error: Unable to bind script JaxonzConsolePlugIn to JaxonzEnhGrabUpdateQuest\r\n"


def mods_repo():
    """A fake moth-priest-mods: one mod 'book' (light plugin) and one of our scripts."""
    repo = fake_repo()
    write(os.path.join(repo, "book", "source", "scripts", "MPM_DuskDreamsEffect.psc"), "Scriptname MPM_DuskDreamsEffect\n")
    write(os.path.join(repo, "docs", "README.md"), "not a mod: no CHANGELOG.md\n")
    return repo


def a_run(folder, mod="book", code=0):
    """One finished run in the journal at `folder`."""
    args = types.SimpleNamespace(command="release", mod=mod, check=True)

    def run():
        print(f"{mod} 1.2.0")
        print("0 error(s), 0 warning(s).")
        return code
    with redirect_stdout(io.StringIO()):
        journal.recorded(folder, "release", args, run)


def make_studio(log_text=None, running=(), builds=None):
    folder = tempfile.mkdtemp(prefix="mpm-journal-")
    log = os.path.join(tempfile.mkdtemp(prefix="mpm-log-"), "Papyrus.0.log")
    if log_text is not None:
        write(log, log_text.encode("cp1252"))
    cfg = config.Config(journal=folder, mods_repo=mods_repo(), builds=builds or tempfile.mkdtemp(prefix="mpm-builds-"))
    return studio.Studio(cfg, log_path=lambda: log, running=lambda exe: exe in running), folder


def a_test_run(builds, mod="book", stamp="20261205-213000"):
    """One finished `mpm test` run with a screenshot, as testrun writes it."""
    r = testrun.Record(os.path.join(builds, mod, "tests", stamp), mod, ["opens"])
    r.start_test("opens", steps=1)
    r.step("screenshot 'the page'")
    picture = os.path.join(r.folder, "opens", "the page.png")
    write(picture, b"PNG picture")
    r.shot(picture)
    r.ok("screenshot 'the page'")
    r.passed()
    r.finish(1, 0, [])
    return r


class Mods(unittest.TestCase):
    def test_each_mod_with_its_version_checks_and_plugins(self):
        [mod] = studio.mods_state(mods_repo(), [])
        self.assertEqual(mod["name"], "book")
        self.assertEqual(mod["version"], "1.2.0")
        self.assertEqual(mod["errors"], 0)
        [p] = mod["plugins"]
        self.assertEqual(p["name"], "Test Book.esp")
        self.assertTrue(p["light"])
        self.assertEqual(p["new"], 1)
        self.assertEqual(p["light_max"], 2048)

    def test_a_plugin_that_cant_be_read_is_shown_not_fatal(self):
        repo = mods_repo()
        write(os.path.join(repo, "book", "mod", "Broken.esp"), b"not a plugin")
        [mod] = studio.mods_state(repo, [])
        broken = [p for p in mod["plugins"] if p["name"] == "Broken.esp"][0]
        self.assertIn("error", broken)

    def test_no_repo(self):
        self.assertEqual(studio.mods_state("", []), [])


class Live(unittest.TestCase):
    def test_journal_running_and_papyrus(self):
        s, folder = make_studio(NOISE + OURS)
        a_run(folder, "book", code=1)
        write(os.path.join(folder, "runs", "20261205-110000-xedit.txt"), "Module Selection answered\nChecking...\n")
        write(os.path.join(folder, "runs", "20261205-110000-xedit.running"),
              json.dumps({"id": "20261205-110000-xedit", "command": "xedit",
                          "args": {"script": "check_errors"}, "started_at": 1000.0}))
        live = s.live(now=1030.0)
        [entry] = live["journal"]
        self.assertEqual(entry["what"], "release book --check")
        self.assertEqual(entry["exit"], 1)
        [run] = live["running"]
        self.assertEqual(run["what"], "xedit check_errors")
        self.assertEqual(run["seconds"], 30)
        self.assertIn("Checking...", run["tail"])
        papyrus = live["papyrus"]
        self.assertEqual(papyrus["errors"], 1)
        self.assertEqual(len(papyrus["entries"]), 1)          # Jaxonz is left out
        self.assertIn("MPM_DuskDreamsEffect.psc", "\n".join(papyrus["entries"][0]["lines"]))

    def test_no_log_yet(self):
        s, _ = make_studio(None)
        self.assertIsNone(s.live()["papyrus"]["written"])

    def test_programs_running(self):
        s, _ = make_studio(None, running=("SkyrimSE.exe", "SSEEdit.exe"))
        pc = s.live()["pc"]
        self.assertTrue(pc["game"])
        self.assertTrue(pc["xedit"])
        self.assertFalse(pc["mo2"])
        self.assertFalse(pc["ck"])

    def test_the_newest_test_run_of_each_mod(self):
        builds = tempfile.mkdtemp(prefix="mpm-builds-")
        a_test_run(builds, "book", "20261205-100000")
        a_test_run(builds, "book", "20261205-120000")
        s, _ = make_studio(builds=builds)
        [run] = s.live()["tests"]
        self.assertEqual((run["mod"], run["run"], run["passed"]), ("book", "20261205-120000", 1))

    def test_a_runs_output_only_by_a_known_id(self):
        s, folder = make_studio()
        a_run(folder)
        run_id = journal.read(folder)[0]["id"]
        self.assertIn("0 error(s)", s.run_output(run_id))
        self.assertIsNone(s.run_output("../../mpm.local"))
        self.assertIsNone(s.run_output("nope"))


class Setup(unittest.TestCase):
    """The page's Setup part: what mpm doctor finds, and which commands can run."""

    def test_what_doctor_finds(self):
        st, _ = make_studio()
        found = [doctor.Finding("Tools", "Spriggit", "missing", "not set", "download it", ("spriggit",)),
                 doctor.Finding("The kit", "git", "ok", "X:/Git/git.exe", needed_by=("release",))]
        with mock.patch.object(doctor, "findings", return_value=found) as looked:
            setup = st.setup()
            st.setup()                                     # kept a while: doctor runs programs
        self.assertEqual(looked.call_count, 1)
        self.assertEqual(setup["missing"], 1)
        self.assertEqual(setup["findings"][0]["name"], "Spriggit")
        self.assertEqual(setup["findings"][0]["fix"], "download it")
        self.assertEqual(setup["not_yet"], {"spriggit": ["Spriggit"]})
        self.assertIn("release", setup["works"])


class Server(unittest.TestCase):
    def setUp(self):
        self.studio, self.folder = make_studio(OURS)
        a_run(self.folder)
        self.server = studio.make_server(self.studio, 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8")

    def status_of(self, path, method="GET"):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, method=method, data=b"" if method == "POST" else None), timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as e:
            e.close()
            return e.code

    def test_only_on_this_pc(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_the_page(self):
        status, kind, text = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", kind)
        self.assertIn("mpm studio", text)

    def test_setup_as_json(self):
        found = [doctor.Finding("The kit", "git", "ok", "X:/Git/git.exe")]
        with mock.patch.object(doctor, "findings", return_value=found):
            _, kind, text = self.get("/api/setup")
        self.assertIn("application/json", kind)
        self.assertEqual(json.loads(text)["missing"], 0)

    def test_live_and_mods_as_json(self):
        _, kind, text = self.get("/api/live")
        self.assertIn("application/json", kind)
        self.assertEqual(len(json.loads(text)["journal"]), 1)
        _, _, text = self.get("/api/mods")
        self.assertEqual(json.loads(text)["mods"][0]["name"], "book")

    def test_dialogue_as_json(self):
        repo = self.studio.cfg.mods_repo
        write(os.path.join(repo, "book", "dialogue", "q.md"),
              "# Quest: MPM_Q\n\n| Speaker | Editor ID | Voice type |\n|---|---|---|\n| Luna | MPM_Luna | FemaleYoungEager |\n\n"
              "## MPM_Q_Hello\n> Player: Hello?\n\nLuna: Hello.\n")
        _, kind, text = self.get("/api/dialogue")
        self.assertIn("application/json", kind)
        [mod] = json.loads(text)["dialogue"]
        self.assertEqual(mod["mod"], "book")
        self.assertEqual(mod["topics"][0]["editor_id"], "MPM_Q_Hello")

    def test_a_runs_output(self):
        run_id = journal.read(self.folder)[0]["id"]
        _, kind, text = self.get(f"/api/run?id={run_id}")
        self.assertIn("text/plain", kind)
        self.assertIn("0 error(s)", text)
        self.assertEqual(self.status_of("/api/run?id=nope"), 404)

    def test_a_test_runs_picture(self):
        run = a_test_run(self.studio.cfg.builds)
        with urllib.request.urlopen(f"{self.base}/api/shot?mod=book&run={run.run}&name=opens/the%20page.png", timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers.get("Content-Type"), "image/png")
            self.assertEqual(r.read(), b"PNG picture")
        self.assertEqual(self.status_of(f"/api/shot?mod=book&run={run.run}&name=results.json"), 404)
        self.assertEqual(self.status_of("/api/shot?mod=..&run=..&name=mpm.local.json"), 404)

    def test_unknown_paths_and_changes_are_refused(self):
        self.assertEqual(self.status_of("/mpm.local.json"), 404)
        self.assertEqual(self.status_of("/api/live", method="POST"), 405)


class Command(unittest.TestCase):
    def run_cli(self, *argv):
        cfg = config.Config(journal=tempfile.mkdtemp(prefix="mpm-journal-"))
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=cfg), \
                mock.patch.object(studio_command.webbrowser, "open") as browser, \
                mock.patch.object(studio_command, "serve", side_effect=KeyboardInterrupt), \
                redirect_stdout(buf):
            code = cli.main(["studio", *argv])
        return code, buf.getvalue(), browser

    def test_starts_opens_the_browser_and_stops_with_ctrl_c(self):
        code, text, browser = self.run_cli("--port", "0")
        self.assertEqual(code, 0)
        self.assertIn("http://127.0.0.1:", text)
        browser.assert_called_once()

    def test_no_browser(self):
        code, text, browser = self.run_cli("--port", "0", "--no-browser")
        browser.assert_not_called()

    def test_a_port_in_use_is_refused(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            code, text, _ = self.run_cli("--port", str(taken.getsockname()[1]), "--no-browser")
        self.assertEqual(code, 2)
        self.assertIn("in use", text)

    def test_isnt_written_in_the_journal(self):
        self.assertFalse(studio_command.RECORDED)


if __name__ == "__main__":
    unittest.main()
