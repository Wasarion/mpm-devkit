"""The words a script for `mpm live` can use: one short Python script asks the running game everything at once.

A look at the game used to be many small calls (load a save, go there, wait, ask, take a picture), each one a
round trip for a Claude session. Here they are plain functions, so a whole look is one script with one answer:

    load("MPM_G-Docks")
    go("0x1B140")
    show("Scouts", where("0x1B140"), people(1500))
    shot("docks")

Every call that acts on the game passes the safety gate (mpm/gate.py), as in a test. Nothing can save: the
save commands and DevBench's own save are refused, and a script that tries one stops. A call that only asks is
asked again when the game is busy just now (DevBench's 504), as in a test (ingame._call).
"""
import math
import os
import re
import time

from . import ingame

PLAYER = "0x14"
GO_NEAR = 1000          # units: this near a reference counts as having arrived there
DOOR_REACH = 250        # units: from here the player can open a door
DOOR_STAND = 150        # units: how far in front of a door the player is put
DOOR_SECONDS = 8.0      # seconds after a try for the door to open and the loading to begin
DOOR_MOVED = 100        # units: farther than this from where they stood, the player has been moved
KEY_ONLY = 255          # the lock level of a door that can't be picked


def _form(ref: str) -> str:
    """A reference as Papyrus takes it: a form ID written the console's way (1B140) gets its 0x."""
    return f"0x{ref}" if re.fullmatch("(?=.*[0-9])[0-9A-Fa-f]{5,8}", ref) else ref


class Live:
    """Its public methods are the script's words (words())."""

    def __init__(self, db, out: str, shots: str = "", say=print):
        self._db, self._out, self._shots, self._say = db, out, shots, say
        self._flying, self._listener, self._made, self._start = False, None, [], time.monotonic()

    def words(self) -> dict:
        return {n: getattr(self, n) for n in dir(self) if not n.startswith("_") and n != "words"} | {"PLAYER": PLAYER}

    def _finish(self) -> None:
        """What a script must not leave behind: the free camera and the listener."""
        if self._listener:
            self._listener.stop()
        if self._flying:
            try:
                self.ground()
            except (ingame.Failed, ingame.Refused):
                pass

    # --- asking and telling the game ---
    def show(self, *what):
        """print, with the seconds since the script began."""
        self._say(f"{time.monotonic() - self._start:6.1f}", *what)

    def tool(self, name: str, /, **options) -> dict:
        """Any DevBench tool."""
        if (name, options.get("action")) in ingame.NEVER:
            raise ingame.Refused(f"{name} {options['action']} isn't allowed: mpm live never saves or deletes")
        for part in str(options.get("command") or "").split(";") if name == "console" else ():
            if part.split()[:1] and part.split()[0].lower() in ingame.SAVE_COMMANDS:
                raise ingame.Refused(f"the console command '{options['command']}' isn't allowed: mpm live never saves")
        if name == "papyrus" and str(options.get("function")).lower() in ("requestsave", "requestautosave"):
            raise ingame.Refused(f"{options['function']} isn't allowed: mpm live never saves")
        answer, note = ingame._call(self._db, name, options)
        if note:
            self.show(note)
        return answer

    def con(self, command: str) -> list:
        """A console command; the lines it printed."""
        return self.tool("console", command=command, capture=True).get("lines") or []

    def pap(self, script: str, function: str, *args, on: str = ""):
        """A Papyrus function's answer: pap("Actor", "IsDead", on="0x1B140"). A form is given as {"form": "0x14"}."""
        options = {"action": "call", "script": script, "function": function, "args": list(args), "timeoutMs": 30000}
        if on:
            options["self"] = {"form": _form(on)}
        return self.tool("papyrus", **options).get("returned")

    def wait(self, seconds: float):
        time.sleep(seconds)

    def until(self, test, seconds: float = 30) -> bool:
        """Asks test() again and again until it's true; False when the time is up."""
        end = time.monotonic() + seconds
        while not test():
            if time.monotonic() > end:
                return False
            time.sleep(0.5)
        return True

    # --- getting there ---
    def load(self, save: str):
        """Loads a test save, as mpm test does (the achievements question answered Yes, missing mods No)."""
        self.show(ingame.load_save(self._db, save))
        self.tool("menu", action="autoDismiss", names=["Tutorial Menu"])
        time.sleep(2)

    def go(self, ref: str, wait: float = 60):
        """The player to a reference, through the loading screen when there is one. Fails when they don't get there."""
        try:
            self.con(f"player.moveto {ref}")
        except ingame.Failed as e:
            if e.code != 504:           # 504: a slow loading screen. They may well be on their way: never sent twice
                raise
        time.sleep(2)
        far = None

        def there():
            nonlocal far
            if self._loading():
                return False
            far = self._far(ref)
            return far is None or far <= GO_NEAR
        if not self.until(there, wait):
            raise ingame.Failed(f"the player didn't arrive at {ref} within {wait:g} s" + (
                "" if far is None else " (they are in another place)" if far >= ingame.ELSEWHERE
                else f" (they are {far:.0f} units from it)"))
        time.sleep(3)

    def _loading(self) -> bool:
        """Is there a loading screen, or is the game too busy to say (504), or the player not placed yet?"""
        try:
            return ("Loading Menu" in (self._db.tool("menu", {"action": "list"}).get("openMenus") or [])
                    or self._db.tool("papyrus", {"action": "call", "script": "ObjectReference", "function": "Is3DLoaded",
                                                 "self": {"form": PLAYER}}).get("returned") is not True)
        except ingame.Failed as e:
            if e.code != 504:
                raise
            return True

    def _far(self, ref: str):
        """How far the player is from a reference (ingame.ELSEWHERE or more: in another place), or None when the
        game can't say."""
        try:
            far = self.pap("ObjectReference", "GetDistance", {"form": _form(ref)}, on=PLAYER)
        except ingame.Failed as e:
            if e.code is None or e.code == 504:
                raise
            return None
        return far if isinstance(far, (int, float)) and not isinstance(far, bool) else None

    def door(self, ref: str, wait: float = 60) -> tuple:
        """Through a load door, as the player: goes to it when it's far away, faces it, presses E (then from
        150 units in front of it and behind it, then a plain Activate) and waits out the loading screen.
        Returns the new (cell, position); fails when the player is still where they were, and at once at a door
        with a lock to pick that they have no key for: E would open the Lockpicking Menu there. One that only a
        key opens (level 255) is tried: a script may open it (Kagr-Bthar's does, for who carries the lexicon)."""
        level = self.locked(ref)
        if level and level < KEY_ONLY and not self._has_key(ref):
            raise ingame.Failed(f"{ref} is locked (level {level}), and the player has no key for it")
        far = self._far(ref)
        if far is not None and far > DOOR_REACH:
            self.go(ref, wait)
        turned = math.radians(self.pap("ObjectReference", "GetAngleZ", on=ref) or 0.0)
        for step in (0, DOOR_STAND, -DOOR_STAND, None):
            if step:
                x, y, z = self.at(ref)
                for axis, value in (("x", x + step * math.sin(turned)), ("y", y + step * math.cos(turned)), ("z", z + 10)):
                    self.con(f"player.setpos {axis} {value:.0f}")
                time.sleep(2)
            cell, place = self.cell(), self.at(PLAYER)
            try:
                if step is None:        # a load door has only ever taken the key (19 Dec), so this comes last
                    self.pap("ObjectReference", "Activate", {"form": PLAYER}, False, on=ref)
                else:
                    self.con("player.setangle x 0")
                    self.use(ref)
            except ingame.Failed as e:
                if e.code != 504:       # 504: the loading screen came before the answer
                    raise
            end, loaded = time.monotonic() + DOOR_SECONDS, False
            while time.monotonic() < end:
                time.sleep(0.5)
                if self._loading():
                    if not loaded:
                        end, loaded = time.monotonic() + wait, True
                    continue
                now = self.cell(), self.at(PLAYER)
                if now[0] != cell or math.dist(now[1][:2], place[:2]) > DOOR_MOVED:     # not the height: a fall isn't a door
                    time.sleep(2)
                    return self.cell(), self.at(PLAYER)
                if loaded:          # the loading screen has gone: they should stand somewhere else by now
                    end, loaded = min(end, time.monotonic() + DOOR_SECONDS), False
        raise ingame.Failed(f"{ref} didn't take the player anywhere: the player is still in {cell} "
                            f"({', '.join(f'{v:.0f}' for v in place)}). Lock level: {self.locked(ref)}")

    def _has_key(self, ref: str) -> bool:
        key = self.pap("ObjectReference", "GetKey", on=ref)
        return isinstance(key, dict) and bool(key.get("formId")) and bool(self.has(key["formId"]))

    def hour(self, at: float):
        """The clock by the console, at once. People don't walk to their new place: go away and back, or use a
        "time" step of mpm test (the real Wait menu) when that matters."""
        self.con(f"set gamehour to {at:g}")

    def key(self, name: str, ms: int = 60):
        self.tool("input", action="tap", device="keyboard", key=name, durationMs=ms, owner=ingame.OWNER)

    def walk(self, ms: int, *keys):
        """Holds keys down: walk(2000, "W")."""
        self.tool("input", action="sequence", device="keyboard", owner=ingame.OWNER,
                  events=[{"action": "down", "key": k} for k in keys] + [{"action": "wait", "durationMs": ms}]
                  + [{"action": "up", "key": k} for k in keys])
        time.sleep(ms / 1000 + 0.6)

    def face(self, ref: str):
        """Turns the player to a reference."""
        (x, y, _), (a, b, _) = self.at(PLAYER), self.at(ref)
        self.con(f"player.setangle z {math.degrees(math.atan2(a - x, b - y)) % 360:.1f}")
        time.sleep(1)

    def use(self, ref: str):
        """Faces a reference in first person and presses E. A load door only takes the key, not a script's
        Activate; door() goes through one and says where the player came out."""
        self.tool("camera", action="setPov", pov="first")
        self.face(ref)
        self.key("E")

    # --- looking ---
    def at(self, ref: str) -> tuple:
        return tuple(self.pap("ObjectReference", f"GetPosition{c}", on=ref) or 0.0 for c in "XYZ")

    def cell(self) -> str:
        """The player's cell."""
        cell = self.tool("inspect", kind="scene").get("cell") or {}
        return cell.get("editorId") or cell.get("formId") or ""

    def near(self, kind: str = "Actor", radius: float = 2000, most: int = 60) -> list:
        """(form ID, name, position) of each loaded reference of a type: Actor, Door, Container..."""
        found = self.tool("inspect", kind="refs", formType=kind, radius=radius, limit=most).get("refs") or []
        return [(r.get("formId"), r.get("name"), tuple(round(v) for v in r.get("position") or ())) for r in found]

    def people(self, radius: float = 2000) -> str:
        """Who is near, one line each."""
        return "".join(f"\n         {f}  {n}  {p}" for f, n, p in self.near("Actor", radius) if int(f, 16) != 0x14) or " nobody"

    def where(self, ref: str) -> str:
        """Place, asleep or sitting: one line about a person."""
        x, y, z = self.at(ref)
        state = {3: "asleep", 4: "waking"}.get(self.pap("Actor", "GetSleepState", on=ref), "")
        sits = {3: "sitting"}.get(self.pap("Actor", "GetSitState", on=ref), "")
        loaded = "" if self.pap("ObjectReference", "Is3DLoaded", on=ref) else "not loaded"
        return " ".join(w for w in (f"{x:.0f}, {y:.0f}, {z:.0f}", state, sits, loaded) if w)

    def locked(self, ref: str):
        """The lock level, or 0 when it's open."""
        return self.pap("ObjectReference", "GetLockLevel", on=ref) if self.pap("ObjectReference", "IsLocked", on=ref) else 0

    def stages(self, quest: str, *numbers) -> dict:
        """Which of these stages are done."""
        return {n: self.pap("Quest", "GetStageDone", n, on=quest) for n in numbers}

    def objective(self, quest: str, number: int) -> str:
        shown, done = (self.pap("Quest", f"IsObjective{w}", number, on=quest) for w in ("Displayed", "Completed"))
        return "completed" if done else "shown" if shown else "not shown"

    def running(self, quest: str) -> bool:
        return self.pap("Quest", "IsRunning", on=quest)

    def has(self, item: str, who: str = PLAYER) -> int:
        """How many of an item somebody carries."""
        return self.pap("ObjectReference", "GetItemCount", {"form": item}, on=who)

    def listen(self):
        """From now on every subtitle is written down, for heard(). Again: heard() begins anew."""
        if self._listener:
            self._listener.again()
        else:
            self._listener = ingame.Listener(self._db.url)

    def heard(self) -> list:
        return self._listener.heard() if self._listener else []

    # --- pictures ---
    def fly(self, x: float, y: float, z: float, pitch: float = 0, yaw: float = 0, wait: float = 2):
        """The free camera to a point, in degrees (pitch: below 0 looks up). It's put back at the end."""
        self._flying = True
        self.tool("camera", action="freecam", on=True)
        self.tool("camera", action="drive", x=x, y=y, z=z, pitch=math.radians(pitch), yaw=math.radians(yaw))
        time.sleep(wait)

    def ground(self):
        """The free camera off."""
        self.tool("camera", action="freecam", on=False)
        self._flying = False

    def shot(self, name: str) -> str:
        """A picture, 1280 wide (its own size without Pillow). Says nothing: sheet() or the end of the run names it."""
        os.makedirs(self._out, exist_ok=True)
        made = ingame.screenshot(self._db, self._shots, os.path.join(self._out, name))
        made = smaller(made)
        self._made.append(made)
        return made

    def sheet(self, name: str = "sheet", columns: int = 2) -> str:
        """Every picture so far on one page: one picture to look at instead of many."""
        made = contact_sheet(self._made, os.path.join(self._out, name + ".jpg"), columns)
        self.show("sheet", made)
        return made


# --- pictures, with Pillow when the PC has it ------------------------------------------------------------
def _pillow():
    try:
        from PIL import Image
    except ImportError:
        return None
    return Image


def smaller(path: str, width: int = 1280) -> str:
    """A screenshot as a .jpg no wider than this, in its place: a full-size picture costs more to look at."""
    image = _pillow()
    if image is None or not path:
        return path
    small = os.path.splitext(path)[0] + ".jpg"
    with image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((width, width))
        im.save(small, quality=85)
    if os.path.normcase(small) != os.path.normcase(path):
        os.remove(path)
    return small


def _write_name(page, name: str, x: int, y: int, wide: int) -> None:
    """A picture's name in its corner, on a dark strip, so it can be read on snow too. Cut off where the picture ends."""
    from PIL import ImageDraw, ImageFont
    draw = ImageDraw.Draw(page)
    try:
        font = ImageFont.load_default(size=18)
    except (TypeError, OSError):        # an older Pillow, or one without FreeType: its small letters
        font = ImageFont.load_default()
        name = name.encode("latin-1", "replace").decode("latin-1")
    while len(name) > 1 and draw.textlength(name, font=font) > wide - 16:
        name = name[:-1]
    left, top, right, bottom = draw.textbbox((x + 8, y + 5), name, font=font)
    draw.rectangle((x, y, right + 8, bottom + 5), fill=(0, 0, 0))
    draw.text((x + 8, y + 5), name, fill=(255, 230, 120), font=font)


def contact_sheet(paths: list, out: str, columns: int = 2, width: int = 1280, names: list = None) -> str:
    """names: what to write on each picture (default: its file name)."""
    image = _pillow()
    if image is None:
        raise ingame.Refused("a sheet needs Pillow (py -m pip install pillow); the pictures themselves are there")
    if not paths:
        raise ingame.Refused("no pictures yet: shot(\"name\") first")
    columns = min(columns, len(paths))
    cell = width // columns
    small = []
    for path in paths:
        with image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((cell, cell))
            small.append(im.copy())
    high = max(im.height for im in small)
    page = image.new("RGB", (cell * columns, high * math.ceil(len(small) / columns)))
    for n, im in enumerate(small):
        page.paste(im, (n % columns * cell, n // columns * high))
        name = names[n] if names else os.path.splitext(os.path.basename(paths[n]))[0]
        _write_name(page, name, n % columns * cell, n // columns * high, cell)
    page.save(out, quality=88)
    return out
