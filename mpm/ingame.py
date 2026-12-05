"""mpm test: a mod's tests run in the game, through DevBench.

DevBench (Nexus mod 181326, an SKSE plugin, on in the Mod Dev profile) answers on
http://127.0.0.1:8920 while the game runs: POST /api/tool/<name> with the tool's options as
JSON runs one of its tools (console, inspect, papyrus, menu, wait, capture, game, ...) and
answers with JSON. The kit only talks to it; it's DevBench's own program and isn't bundled.

A mod's tests are in its mod.json, next to its build steps:

    {"tests": [
      {"name": "moths at night",
       "forms": {"spawner": ["Moth Priest - Duskwing Moth.esp", "0x804"]},
       "steps": [
         {"tool": "wait", "args": {"hours": 3}},
         {"tool": "inspect", "args": {"kind": "refs", "model": "Duskwing", "radius": 0},
          "expect": {"count": ">=1"}},
         {"screenshot": "moths"}
       ]}
    ]}

- "forms": our records by plugin and object ID, looked up in the game first
  (Game.GetFormFromFile); "{spawner}" in a step's options becomes its form ID in this game.
- A step runs one DevBench tool with "args"; "expect" checks its answer: a path into the answer
  ("count", "refs.0.name") and what it must be (a value, or ">=1", "<3", "==2", "!=0").
- {"screenshot": "name"} takes a screenshot and keeps it with the test's results.
A failed step ends its test; the next test still runs.

Safety: it runs only when MO2 has the Mod Dev profile open and a save is loaded. It never
saves the game or deletes a save (recipes that would are refused), and changes no files except
its own results. Afterwards it reads what the Papyrus log gained during the tests and counts
the errors from our mods.
"""
import json
import ntpath
import os
import re
import shutil
import time
import urllib.error
import urllib.request

from . import config, mo2live, mo2sync, papyrus_log

DEFAULT_URL = config.DEFAULT_DEVBENCH
RECIPE = "mod.json"
SCREENSHOT_WAIT = 8.0       # seconds to wait for the game to write a screenshot
IMAGES = (".png", ".bmp", ".jpg", ".jpeg", ".dds")
COMPARE = re.compile(r"^\s*(>=|<=|==|!=|>|<)\s*(-?\d+(?:\.\d+)?)\s*$")
FORM = re.compile(r"\{(\w+)\}")
NEVER = {("game", "save"), ("game", "delete"), ("recordings", "delete")}
SAVE_COMMANDS = {"save", "savegame", "qs", "quicksave", "autosave"}


class Refused(mo2sync.Refused):
    pass


class Failed(Exception):
    pass


# --- DevBench ----------------------------------------------------------------------------------------
class DevBench:
    def __init__(self, url: str, timeout: float = 120):
        self.url, self.timeout = url.rstrip("/"), timeout

    def _ask(self, method: str, path: str, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                text = e.read().decode("utf-8", "replace")
            finally:
                e.close()
            try:
                answer = json.loads(text)
            except ValueError:
                answer = {"error": text}
            return e.code, answer

    def health(self) -> dict:
        try:
            code, answer = self._ask("GET", "/api/health")
        except OSError:
            code, answer = 0, {}
        if code != 200:
            raise Refused(f"the game isn't running with DevBench ({self.url} doesn't answer). "
                          "Start the game from MO2 (Mod Dev profile) and load a save.")
        return answer

    def tool(self, name: str, options: dict) -> dict:
        try:
            code, answer = self._ask("POST", f"/api/tool/{name}", options)
        except OSError as e:
            raise Failed(f"DevBench stopped answering ({e}): did the game close?")
        if code != 200:
            why = answer.get("error") or answer.get("reason") or json.dumps(answer)[:300]
            raise Failed(f"{name} answered {code}: {why}")
        return answer


# --- the tests in mod.json ---------------------------------------------------------------------------
def _bad(why: str):
    raise Refused(f"{RECIPE}: {why}")


def _strings_in(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings_in(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings_in(v)


def _check_step(test: str, step) -> None:
    if not isinstance(step, dict) or ("tool" in step) == ("screenshot" in step):
        _bad(f"test '{test}': every step needs either \"tool\" (a DevBench tool) or \"screenshot\" (a name)")
    if "screenshot" in step:
        if not isinstance(step["screenshot"], str) or not step["screenshot"].strip() or re.search(r'[\\/:*?"<>|]', step["screenshot"]):
            _bad(f"test '{test}': a screenshot needs a plain name, like \"moths\"")
        return
    tool, args = step["tool"], step.get("args", {})
    if not isinstance(tool, str) or not isinstance(args, dict):
        _bad(f"test '{test}': \"tool\" is a name and \"args\" its options, like {{\"tool\": \"wait\", \"args\": {{\"hours\": 3}}}}")
    if (tool, str(args.get("action", "")).lower()) in NEVER:
        _bad(f"test '{test}': {tool} {args.get('action')} isn't allowed: tests never save or delete")
    if tool == "console":
        words = str(args.get("command", "")).split()
        if words and words[0].lower() in SAVE_COMMANDS:
            _bad(f"test '{test}': the console command '{args['command']}' isn't allowed: tests never save")
    expect = step.get("expect", {})
    if not isinstance(expect, dict):
        _bad(f"test '{test}': \"expect\" is a list of what to check, like {{\"count\": \">=1\"}}")
    for path, want in expect.items():
        if isinstance(want, str) and want.strip()[:1] in "<>=!~" and want.strip() and not COMPARE.match(want):
            _bad(f"test '{test}': can't compare with {want!r}; use >=, <=, ==, !=, > or < and a number")


def load_tests(folder: str) -> list:
    path = os.path.join(folder, RECIPE)
    if not os.path.isfile(path):
        raise Refused(f"{os.path.basename(folder)} has no {RECIPE}, so it has no tests. See mpm/ingame.py for how to write them.")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except ValueError as e:
        _bad(f"isn't valid JSON ({e})")
    tests = data.get("tests") if isinstance(data, dict) else None
    if not isinstance(tests, list) or not tests:
        _bad("has no \"tests\" yet: a list of tests, each with a \"name\" and \"steps\"")
    names = set()
    for test in tests:
        if not isinstance(test, dict) or not isinstance(test.get("name"), str) or not test["name"]:
            _bad("every test needs a \"name\"")
        name = test["name"]
        if name in names:
            _bad(f"two tests are called '{name}'")
        names.add(name)
        if not isinstance(test.get("steps"), list):
            _bad(f"test '{name}' needs \"steps\": a list")
        forms = test.get("forms", {})
        if not isinstance(forms, dict) or not all(isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) for x in v)
                                                  for v in forms.values()):
            _bad(f"test '{name}': each form is [plugin, object ID], like [\"Moth Priest - Duskwing Moth.esp\", \"0x804\"]")
        for plugin, object_id in forms.values():
            try:
                int(object_id, 16)
            except ValueError:
                _bad(f"test '{name}': {object_id!r} isn't an object ID like \"0x804\"")
        for step in test["steps"]:
            _check_step(name, step)
            for text in _strings_in(step.get("args", {})):
                for alias in FORM.findall(text):
                    if alias not in forms:
                        _bad(f"test '{name}': {{{alias}}} isn't one of its \"forms\"")
    return tests


# --- checking answers ----------------------------------------------------------------------------------
def _get(value, path: str):
    for part in path.split("."):
        if isinstance(value, list) and part.lstrip("-").isdigit() and -len(value) <= int(part) < len(value):
            value = value[int(part)]
        elif isinstance(value, dict) and part in value:
            value = value[part]
        else:
            raise KeyError(path)
    return value


def check(answer, path: str, want):
    """(passed, what to show) for one expectation."""
    try:
        got = _get(answer, path)
    except KeyError:
        return False, f"{path} is missing in the answer"
    m = COMPARE.match(want) if isinstance(want, str) else None
    if m:
        op, number = m.group(1), float(m.group(2))
        ok = isinstance(got, (int, float)) and not isinstance(got, bool) and {
            ">=": got >= number, "<=": got <= number, "==": got == number,
            "!=": got != number, ">": got > number, "<": got < number}[op]
        return ok, f"{path} = {got} ({want.strip()})"
    return got == want, f"{path} = {got!r}" + ("" if got == want else f" (wanted {want!r})")


def _fill(value, forms: dict):
    if isinstance(value, str):
        return FORM.sub(lambda m: forms[m.group(1)], value)
    if isinstance(value, dict):
        return {k: _fill(v, forms) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, forms) for v in value]
    return value


# --- screenshots -----------------------------------------------------------------------------------------
def screenshot_dir(cfg, m) -> str:
    """Where the game writes screenshots: "screenshots" in mpm.local.json, else sScreenShotBaseName
    in the Mod Dev profile's Skyrim.ini, else the game folder."""
    if cfg.screenshots:
        return cfg.screenshots
    ini = os.path.join(m.instance_dir, "profiles", mo2sync.PROFILE, "Skyrim.ini") if m else ""
    if ini and os.path.isfile(ini):
        with open(ini, encoding="utf-8", errors="replace") as f:
            for line in f:
                key, _, value = line.partition("=")
                if key.strip().lower() == "sscreenshotbasename" and ntpath.dirname(value.strip()):
                    return ntpath.dirname(value.strip())
    return cfg.game_dir


def _images(folder: str) -> dict:
    found = {}
    if folder and os.path.isdir(folder):
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if name.lower().endswith(IMAGES) and os.path.isfile(path):
                found[path] = os.path.getmtime(path)
    return found


def screenshot(db: DevBench, folder: str, keep_as: str) -> str:
    before = _images(folder)
    try:
        answer = db.tool("capture", {"allowNative": True, "checkpointId": os.path.basename(keep_as),
                                     "timeoutMs": 3000})
    except Failed:
        answer = {}         # DevBench looks only in the game folder and may not see it: look ourselves
    made = answer.get("path") if isinstance(answer, dict) else None
    deadline = time.time() + SCREENSHOT_WAIT
    while not (made and os.path.isfile(made)):
        new = [p for p, t in _images(folder).items() if before.get(p) != t]
        if new:
            made = max(new, key=os.path.getmtime)
            time.sleep(0.3)         # let the game finish writing it
            break
        if time.time() > deadline:
            raise Failed(f"no screenshot appeared in {folder} (\"screenshots\" in mpm.local.json says where the game puts them)")
        time.sleep(0.2)
    target = keep_as + os.path.splitext(made)[1].lower()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copy2(made, target)
    return target


# --- running ---------------------------------------------------------------------------------------------
def check_live_profile(link) -> None:
    """While MO2 runs with its Moth Priest plugin, the profile it has open now must be Mod Dev
    (its ini only says which one it opened at start). Without the plugin: nothing to ask."""
    if link is None:
        return
    try:
        status = link.status()
    except (mo2live.NotRunning, mo2live.Failed):
        return
    profile = status.get("profile") if isinstance(status, dict) else None
    if profile and profile != mo2sync.PROFILE:
        raise Refused(f"MO2 has the '{profile}' profile open now: tests run in {mo2sync.PROFILE} only. "
                      f"Switch MO2 to {mo2sync.PROFILE}, start the game from it and load a save.")


def ready(db: DevBench, m) -> None:
    """Refuses unless MO2 has Mod Dev open and the game, with DevBench, has a save loaded."""
    selected = m.selected_profile() if m else None
    if selected != mo2sync.PROFILE:
        raise Refused(f"MO2 has the '{selected}' profile open: tests run in {mo2sync.PROFILE} only. "
                      f"Switch MO2 to {mo2sync.PROFILE}, start the game from it and load a save.")
    db.health()
    state = db.tool("inspect", {"kind": "state"})
    if not state.get("playerLoaded"):
        raise Refused("the game is running, but no save is loaded: load a save (or a test save) first.")


def _short(options: dict) -> str:
    text = json.dumps(options, ensure_ascii=False)
    return text if len(text) <= 90 else text[:87] + "..."


def run_test(db: DevBench, test: dict, out_dir: str, shots: str) -> bool:
    """Runs one test, printing each step. True when every step and expectation passed."""
    forms = {}
    try:
        for alias, (plugin, object_id) in test.get("forms", {}).items():
            answer = db.tool("papyrus", {"action": "call", "script": "Game", "function": "GetFormFromFile",
                                         "args": [int(object_id, 16), plugin]})
            returned = answer.get("returned")
            if not isinstance(returned, dict) or not returned.get("formId"):
                raise Failed(f"the game has no {object_id} in {plugin} (is the plugin on in {mo2sync.PROFILE}?)")
            forms[alias] = returned["formId"]
            print(f"    {alias} = {forms[alias]} ({plugin} {object_id})")
        for number, step in enumerate(test["steps"], 1):
            if "screenshot" in step:
                kept = screenshot(db, shots, os.path.join(out_dir, step["screenshot"]))
                print(f"  {number}. screenshot -> {kept}")
                continue
            options = _fill(step.get("args", {}), forms)
            print(f"  {number}. {step['tool']} {_short(options)}")
            answer = db.tool(step["tool"], options)
            for path, want in step.get("expect", {}).items():
                ok, shown = check(answer, path, want)
                print(f"       {'ok  ' if ok else 'FAIL'} {shown}")
                if not ok:
                    raise Failed(f"{shown}")
    except Failed as e:
        print(f"  FAILED: {e}")
        return False
    print("  passed")
    return True


def log_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return -1


def new_log_errors(path: str, since: int, scripts, plugins) -> list:
    """Our entries that are errors, among what the Papyrus log gained since `since` bytes."""
    if since < 0 or not os.path.isfile(path):
        return []
    with open(path, "rb") as f:
        f.seek(since if os.path.getsize(path) >= since else 0)    # a smaller log: the game started a new one
        text = f.read().decode("cp1252", errors="replace")
    return [e for e in papyrus_log.ours(text, scripts, plugins) if papyrus_log.kind(e) == "error"]
