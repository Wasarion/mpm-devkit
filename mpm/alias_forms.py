"""A test's "forms" that name whoever fills a quest alias, looked up in the running game.

Most forms of a test have a fixed ID: [plugin, object ID] (mpm/ingame.py). Some people are only made while
the game runs: the Main Quest's hired swords are created into quest aliases, so their form IDs (FFxxxxxx)
differ on every run, and no test could go to them, talk to them or check them. The game knows who fills an
alias, so a form can ask it:

    "forms": {"sword": {"alias": "HiredSword1", "quest": "MPM_MQ_Quest"}}

"quest" is the quest's editor ID, its form ID, or another form of the test in braces ("{quest}", one given
as [plugin, object ID]). "{sword}" is then used in steps like any other name.

When the tests load (check; no game needed): the shape, and, when the mod's Spriggit text
(<mod>/source/spriggit/<plugin>/Quests/) has that quest, that the quest has an alias of that name. A quest
the text doesn't have (a vanilla quest, or one given by its form ID) is accepted unchecked.

In the game (look_up): right before each step that uses the name, never at the start of the test, because
the alias may only fill in the middle of it; and again before each later step that uses it, because it may
be filled again with someone else. The kit asks the console `sqv <quest>` through DevBench and reads the
answer with mpm/sqv.py, the same reader as the snapshots' and quest-doctor's: Papyrus through DevBench
can't do it (its "self" can only be a form, and an alias is not a form). sqv only prints, so the safety gate
(mpm/gate.py) lets it through at once. Several names of one step that ask the same quest ask it once.

The kit has NOT seen sqv's real layout in the game yet (see mpm/sqv.py): this rests on that reader's guess
until the first run in the game. So what the console answered is kept each time, with the test's results,
as "step <number> sqv <quest>.txt", and when the alias is empty, has no line in the answer, or the reader
can't tell who fills it, the step fails (a failed test like any other) and says the alias, the quest, what
sqv wrote for it and where that file is. Never a guess: going to the wrong person would test nothing.
"""
import difflib
import os
import re
from dataclasses import dataclass

from . import plugin_lines as text_of
from . import snapshot, sqv

KEYS = {"alias", "quest"}
EXAMPLE = '{"alias": "HiredSword1", "quest": "MPM_MQ_Quest"}'
OTHER_FORM = re.compile(r"^\{(\w+)\}$")     # "quest": "{quest}": another form of the test


class Problem(Exception):
    """Nobody could be found for a name: the step that uses it fails with this."""


def asked(forms: dict) -> dict:
    """The forms of a test that are looked up in the running game: {name: {"alias": ..., "quest": ...}}.
    The others, [plugin, object ID], are found once when the test starts (ingame.run_test)."""
    return {name: form for name, form in forms.items() if isinstance(form, dict)}


# --- when the tests load -----------------------------------------------------------------------------------
@dataclass
class TextQuest:
    """A quest as the mod's Spriggit text has it: only what check needs."""
    editor_id: str
    plugin: str         # from its form key, "000D65:Moth Priest - Main Quest.esp"
    object_id: int
    aliases: list       # their names, in the quest's order


def quests_in_text(mod_folder: str) -> list:
    """Every quest in the mod's Spriggit text (<mod>/source/spriggit/<plugin>/Quests/), as TextQuest;
    [] when the mod has none. Read the way mpm/quest_doctor.py reads a quest's aliases."""
    base = os.path.join(mod_folder, "source", "spriggit")
    found = []
    for plugin in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        for path in text_of._yaml_files(os.path.join(base, plugin), "Quests"):
            text = text_of._read(path)
            top = text_of._top(text)
            key = text_of.form_key(top.get("FormKey", ""))
            names = [text_of.scalar(text_of._field(item, "Name") or "") for item in text_of._items(text, "Aliases")]
            if key and top.get("EditorID", "").strip():
                found.append(TextQuest(top["EditorID"].strip(), key[1], key[0], [n for n in names if n]))
    return found


def _quest_in_text(quest: str, forms: dict, quests: list):
    """The TextQuest a form's "quest" means, or None when the mod's text doesn't have it."""
    other = OTHER_FORM.match(quest)
    for q in quests:
        if other:
            plugin, object_id = forms[other.group(1)]
            if q.plugin.lower() == plugin.lower() and q.object_id == int(object_id, 16):
                return q
        elif q.editor_id.lower() == quest.lower():      # the console doesn't mind an editor ID's case
            return q
    return None


def _plain(text) -> bool:
    """One word of text: an alias's name, an editor ID or a form ID (no spaces, no braces)."""
    return isinstance(text, str) and bool(text.strip()) and not re.search(r"[\s{}]", text)


def check(test: str, forms: dict, quests: list, bad) -> None:
    """Checks the forms of one test that ask who fills an alias; bad(why) refuses. forms: all of the test's
    forms (the [plugin, object ID] ones checked already). quests: the mod's quests, from quests_in_text."""
    for name, form in asked(forms).items():
        quest, alias = form.get("quest"), form.get("alias")
        other = OTHER_FORM.match(quest) if isinstance(quest, str) else None
        if set(form) != KEYS or not _plain(alias) or not (other or _plain(quest)):
            bad(f"test '{test}': the form \"{name}\" asks who fills a quest alias, and that is written like "
                f"{EXAMPLE}: the alias's name, and the quest's editor ID, its form ID or another form in braces "
                "(\"{quest}\")")
        if other and not isinstance(forms.get(other.group(1)), list):
            bad(f"test '{test}': the form \"{name}\" names its quest as {quest}, so {quest} must be one of the "
                f"test's forms given as [plugin, object ID]; or write the quest's editor ID, as in {EXAMPLE}")
        known = _quest_in_text(quest, forms, quests)
        if known is None or any(a.lower() == alias.lower() for a in known.aliases):
            continue        # a quest the mod's text doesn't have (a vanilla quest) is not checked
        near = difflib.get_close_matches(alias.lower(), [a.lower() for a in known.aliases], n=1)
        meant = next((a for a in known.aliases if near and a.lower() == near[0]), "")
        bad(f"test '{test}': the form \"{name}\" asks for the alias '{alias}', but the quest {known.editor_id} has "
            f"no alias of that name in the mod's Spriggit text" + (f' (did you mean "{meant}"?)' if meant else "") +
            "; its aliases: " + (", ".join(known.aliases) or "none") +
            ". If the alias is new in the plugin, run `py mpm.py spriggit save <mod>` first.")


# --- in the running game -----------------------------------------------------------------------------------
def quest_now(form: dict, forms: dict) -> str:
    """The quest a form asks, as this game knows it: its editor ID or form ID as written, or the form ID
    found for "{quest}" when the test started."""
    other = OTHER_FORM.match(form["quest"])
    return forms[other.group(1)] if other else form["quest"]


def look_up(db, wanted: dict, forms: dict, keep_as: str) -> dict:
    """Asks the running game who fills each alias in wanted ({name: {"alias": ..., "quest": ...}}, the names
    one step uses). Returns {name: the sqv.Alias that is filled}: its form_id is like "0xFF000123", its who
    their name when sqv wrote one. Raises Problem when it can't say who fills one of them.
    db: a DevBench. forms: the test's forms found so far, {name: form ID} (for "quest": "{quest}").
    keep_as: where the console's raw answers are kept, as the start of a path: "<results>\\step 3 " gives
    "step 3 sqv MPM_MQ_Quest.txt". Each quest is asked once."""
    answers, found = {}, {}
    for name, form in wanted.items():
        alias, quest = form["alias"], quest_now(form, forms)
        command = f"sqv {snapshot._for_console(quest)}"         # the console wants FE000D62, not 0xFE000D62
        if quest not in answers:
            answer = db.tool("console", {"command": command, "capture": True})
            answers[quest] = (answer, sqv.keep(answer, keep_as + sqv.file_name(quest)))
        answer, path = answers[quest]
        whose = f"{{{name}}} is whoever fills alias {alias} of {quest}"
        whole = f"The console's whole answer is in {path}"
        read = sqv.read_aliases(answer)
        if read is None:        # not a quest the game knows, a layout the reader doesn't know, or no lines
            raise Problem(f"{whose}, but {sqv.note(command[4:], answer, path)}")
        line = sqv.find(read, alias)
        if line is None:
            raise Problem(f"{whose}, but {command} wrote no line for that alias (it wrote these: "
                          + (", ".join(a.name for a in read) or "none") + f"). {whole}")
        wrote = f"{command} wrote for it: {line.text or 'nothing the kit can read'}"
        if line.state == sqv.EMPTY:
            raise Problem(f"{whose}, and that alias is empty now ({wrote}). {whole}")
        if line.state != sqv.FILLED:
            raise Problem(f"{whose}, but the kit can't tell who fills it now ({wrote}). {whole}")
        found[name] = line
    return found


def says(name: str, form: dict, quest: str, line) -> str:
    """One line for the output: "sword = 0xFF000123 'Hired Sword' (fills alias HiredSword1 of MPM_MQ_Quest now)"."""
    return f"{name} = {line.form_id}" + (f" '{line.who}'" if line.who else "") + \
        f" (fills alias {form['alias']} of {quest} now)"
