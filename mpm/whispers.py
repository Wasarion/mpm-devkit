"""Lines said outside a conversation (plan feature 18): whispers and dreams.

A whisper ("## <topic> (whisper)" in a dialogue file) is one line the player hears in their head when
the quest reaches a stage, with a subtitle; a dream ("## <topic> (dream)") is several lines, one after
the other, on a black screen. mpm/dialogue.py reads them, mpm/dialogue_build.py builds their records
and puts this module's script (<quest>_Whispers) on the quest, and the quest's fragment for the stage
calls it.

What the game does, found in the game and the Creation Kit (6 Dec, plan feature 18):
- Say() plays a line only when its topic sits in a player branch. A top-level branch is offered in every
  conversation while its lines' conditions are true, so each line has one condition: the global
  <quest>_Saying, which this script sets to the line's number while saying it and to 0 after.
- A line said in the player's head shows no subtitle, so SKSE's UI functions put one on the HUD (the
  game's own subtitle text, shown only when the player has subtitles on).
- The black screen is the game's own FadeToBlack image space modifiers, the way vanilla quests use them.
- The line is said in the voice of the quest's alias with the speaker's name (Luna's alias for Luna's
  lines); a speaker with no alias is said in the player's own voice.
SKSE is needed (UI): the mod lists it as a requirement.
"""
from __future__ import annotations

from . import dialogue

# The game's own fades, from Skyrim.esm (as DLC1DialogueFerrySystem's script names them)
FADES = (("FadeToBlackBackImod", "0F756F:Skyrim.esm"), ("FadeToBlackHoldImod", "0F756E:Skyrim.esm"),
         ("FadeToBlackImod", "0F756D:Skyrim.esm"))
FADE_IN = 1.5       # seconds the screen takes to go black before a dream's first line
AFTER_LINE = 0.5    # seconds of quiet between two lines
# names the script uses itself: an alias with one of these names can't be a property too
OWN_NAMES = {"begin", "subtitle", "finish", "waitforquiet", "quiet", "speaker", "player"}


def script_name(quest: str) -> str:
    return f"{quest}_Whispers"


def saying_global(quest: str) -> str:
    """The global whose value says which line is being said (0: none). Each line's only condition."""
    return f"{quest}_Saying"


def seconds(text: str) -> float:
    """How long a response's subtitle stays up: about the time it takes to say it, at least 2 s."""
    return max(2.0, round(1.0 + 0.4 * len(text.split()), 1))


def numbered(topics: list) -> list:
    """(topic, line, number) for every line of these whispers and dreams, numbered from 1 in order:
    the number is the value of <quest>_Saying that lets the game pick that line."""
    out = []
    for t in topics:
        for line in t.lines:
            out.append((t, line, len(out) + 1))
    return out


def voiced_by(topics: list, aliases: set) -> list:
    """The speakers whose lines are said in an alias's voice: the quest has an alias of their name."""
    names = {line.speaker for t in topics for line in t.lines}
    return sorted(n for n in names if n in aliases and dialogue.EDITOR_ID.match(n) and n.lower() not in OWN_NAMES)


def properties(quest: str, topics: list, aliases: set) -> list:
    """The script's properties as (name, what), in the order Spriggit writes them (by name, any case).
    what: ("global",), ("topic", editor ID), ("alias", name) or ("form", form key)."""
    props = [(saying_global(quest), ("global",))]
    props += [(t.editor_id, ("topic", t.editor_id)) for t in topics]
    props += [(name, ("alias", name)) for name in voiced_by(topics, aliases)]
    if any(t.outside == "dream" for t in topics):
        props += [(name, ("form", form_key)) for name, form_key in FADES]
    return sorted(props, key=lambda p: p[0].lower())


def _string(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def script(quest: str, topics: list, aliases: set) -> tuple:
    """(name, Papyrus source) of the script that says the quest's whispers and dreams (the topics with
    'outside' set). aliases: the names of the quest's aliases."""
    name = script_name(quest)
    saying = saying_global(quest)
    voices = set(voiced_by(topics, aliases))
    dream = any(t.outside == "dream" for t in topics)
    out = [f"Scriptname {name} extends Quest",
           "{Says the quest's whispers and dreams: lines outside a conversation, said in the player's head with",
           " a subtitle (a dream's on a black screen). Made by mpm dialogue build from the quest's dialogue files",
           " ('(whisper)' and '(dream)' topics); a change here is lost at the next build. Needs SKSE (UI).}", "",
           "; the line being said (each line's only condition), 0 if none",
           f"GlobalVariable Property {saying} Auto"]
    out += [f"Topic Property {t.editor_id} Auto" for t in topics]
    if voices:
        out.append("; the speakers whose lines are said in their alias's voice")
    out += [f"ReferenceAlias Property {v} Auto" for v in sorted(voices)]
    if dream:
        out += [f"ImageSpaceModifier Property {fade} Auto" for fade, _ in reversed(FADES)]
    out.append("")
    numbers = {(id(t), id(line)): n for t, line, n in numbered(topics)}
    for t in topics:
        what = "whisper" if t.outside == "whisper" else "dream, on a black screen,"
        out += [f"Function Play_{t.editor_id}()", f"\t{{The {what} said at stage {t.stage}.}}", "\tWaitForQuiet()"]
        if t.outside == "dream":
            out += ["\tGame.DisablePlayerControls()", "\tFadeToBlackImod.Apply()", f"\tUtility.Wait({FADE_IN})",
                    "\tFadeToBlackImod.PopTo(FadeToBlackHoldImod)"]
        for line in t.lines:
            voice = line.speaker if line.speaker in voices else "None"
            out.append(f"\tBegin({t.editor_id}, {numbers[(id(t), id(line))]}, {voice})")
            out += [f"\tSubtitle({_string(f'{line.speaker}: {r.text}')}, {seconds(r.text)})" for r in line.responses]
            out.append("\tFinish()")
        if t.outside == "dream":
            out += ["\tFadeToBlackHoldImod.PopTo(FadeToBlackBackImod)", "\tGame.EnablePlayerControls()"]
        then = t.lines[-1].then_stage
        if then is not None:
            out += [f"\tIf GetStage() < {then}", f"\t\tSetStage({then})", "\tEndIf"]
        out += ["EndFunction", ""]
    out += ["Function Begin(Topic akTopic, Int aiLine, ReferenceAlias akSpeaker)",
            "\t{Starts one line: the global lets the game pick it, and the player says it in their head, in the",
            "\t speaker's voice (their own when the speaker has no alias).}",
            "\tActor speaker = None", "\tIf akSpeaker", "\t\tspeaker = akSpeaker.GetActorReference()", "\tEndIf",
            f"\t{saying}.SetValue(aiLine)", "\tGame.GetPlayer().Say(akTopic, speaker, True)", "EndFunction", "",
            "Function Subtitle(String asText, Float afSeconds)",
            "\t{Shows one response's words on the HUD for about as long as saying them takes, if the player",
            "\t has subtitles on. The HUD's own subtitle: a line said in the head shows none (seen 6 Dec).}",
            '\tIf Utility.GetINIBool("bGeneralSubtitles:Interface")',
            '\t\tUI.InvokeString("HUD Menu", "_root.HUDMovieBaseInstance.ShowSubtitle", asText)',
            '\t\tUI.SetBool("HUD Menu", "_root.HUDMovieBaseInstance.SubtitleText._visible", True)',
            "\tEndIf", "\tUtility.Wait(afSeconds)",
            '\tUI.Invoke("HUD Menu", "_root.HUDMovieBaseInstance.HideSubtitle")', "EndFunction", "",
            "Function Finish()", "\t{Ends a line: no line is pickable again, and a short pause before the next.}",
            f"\t{saying}.SetValue(0)", f"\tUtility.Wait({AFTER_LINE})", "EndFunction", "",
            "Function WaitForQuiet()", "\t{Waits for a moment with no fight, no menu and no conversation.}",
            "\tWhile !Quiet()", "\t\tUtility.Wait(1.0)", "\tEndWhile", "EndFunction", "",
            "Bool Function Quiet()",
            "\t{No fight, no menu and no conversation (SKSE's UI.IsMenuOpen: IsInMenuMode() is False in one).}",
            '\tReturn !Game.GetPlayer().IsInCombat() && !Utility.IsInMenuMode() && !UI.IsMenuOpen("Dialogue Menu")',
            "EndFunction", ""]
    return name, "\n".join(out)
