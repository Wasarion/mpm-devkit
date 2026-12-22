"""What could stop a run nobody is watching: shown first among the "things to look at" in the Moth window,
and at the top of the studio.

    a program that doesn't answer   Windows calls the game, the Creation Kit or xEdit "Not responding",
                                    for longer than loading a plugin takes
    a lock nobody uses              a session has the lock for a program (mpm/lock.py) that isn't open,
                                    for longer than starting it takes
    little disk space               on a drive the kit, the mods or Windows' own files are on
It only looks: nothing is closed, released or removed.
"""
import os
import shutil

HUNG_MINUTES = 3
LOCK_MINUTES = 10
GAP_SECONDS = 150           # nobody looked for this long (the page was closed, the PC slept): count from the
                            # start. More than two minutes, since a page in a hidden tab asks once a minute
LOW_GB, OUT_GB = 10, 2      # worth a look; about to go wrong
NAMES = {"game": "The game", "ck": "The Creation Kit", "xedit": "xEdit"}


class Watch:
    """Remembers since when something has been so. usage (as shutil.disk_usage) is replaced by tests."""

    def __init__(self, folders: list, usage=shutil.disk_usage):
        self.drives = sorted({os.path.splitdrive(os.path.abspath(f))[0] + os.sep for f in folders if f})
        self.usage = usage
        self._since, self._looked = {}, 0

    def _minutes(self, what, so: bool, now: float) -> float:
        """How long this has been so without a break, 0 when it isn't."""
        if not so:
            self._since.pop(what, None)
            return 0
        return (now - self._since.setdefault(what, now)) / 60

    def alerts(self, now: float, pc: dict, lock) -> list:
        """[{"level": "warn" or "bad", "text": ...}]. pc: as Studio.pc() gives it; lock: as lock_state()."""
        if now - self._looked > GAP_SECONDS:
            self._since.clear()
        self._looked = now
        found = []
        for kind, name in NAMES.items():
            minutes = self._minutes(("hung", kind), kind in pc.get("hung", ()), now)
            if minutes >= HUNG_MINUTES:
                found.append({"level": "warn", "text": f"{name} hasn't answered for {minutes:.0f} min"})
        # a stale lock isn't warned about: the next `lock take` releases it by itself, so it stops nobody
        held = lock if lock and lock.get("state") == "held" else {}
        kind = held.get("runs")
        unused = ("unused", held.get("owner"), kind)
        for old in [key for key in self._since if key[0] == "unused" and key != unused]:
            del self._since[old]
        minutes = self._minutes(unused, kind in NAMES and pc.get(kind) is False, now)
        if minutes >= LOCK_MINUTES:
            found.append({"level": "warn", "text": f"{held.get('owner')} has had the lock for the {held.get('for')} for "
                                                   f"{minutes:.0f} min with {_the(kind)} closed"})
        for drive in self.drives:
            try:
                free = self.usage(drive).free / 1024 ** 3
            except OSError:
                continue
            if free < LOW_GB:
                found.append({"level": "bad" if free < OUT_GB else "warn",
                              "text": f"Little disk space: {free:.1f} GB left on {drive}"})
        return found


def _the(kind: str) -> str:
    return NAMES[kind][0].lower() + NAMES[kind][1:]
