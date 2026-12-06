"""Lines said outside a conversation (plan feature 18): whispers and dreams, built the way vanilla does it.

A whisper ("## <topic> (whisper)" in a dialogue file) is one line the player hears when the quest
reaches a stage; a dream ("## <topic> (dream)") is several, one after the other, on a black screen.
mpm/dialogue.py reads them; mpm/dialogue_build.py builds their records; this module names them and
writes the quest's script (<quest>_Whispers) that says them, which the stage's fragment calls.

How vanilla says a voice with no body (found 6 Dec in Dragonborn.esm through Spriggit, and in the game's
script sources): Miraak at the standing stones (DLC2PillarMiraakVoice, an action named "Miraak speaks in
player's head"), Meridia's beacon (DA09GemScript), Vaermina (DA16's InHeadScene). Each is a scene:
- its actor is an alias on an invisible XMarker, with a name (the alias's display name, a message), and
  the script moves it to the player before starting the scene;
- each line is a Scene topic whose response names the NPC as Speaker, so the game says it in their
  voice, and uses the vanilla audio override that is heard the same anywhere (0B5183:Skyrim.esm);
- the game shows its own subtitle, and moves on to the next phase when a line has been said.
Here each speaker has a marker alias of its own, which the quest creates at a player alias when it
starts. Miraak's vision plays its scene inside the FadeToBlack fades; a dream does the same.
Tried in the game on 6 Dec: a hand-written scene of two of Luna's lines showed both as the game's own
subtitles, one after the other, each for its spoken length.

SKSE is used for one thing only, by choice (6 Dec): to wait until no conversation is open
(UI.IsMenuOpen). Vanilla can't see one: the player's GetDialogueTarget() is None while they talk,
IsInDialogueWithPlayer() needs to know who to ask, no condition function asks it, and a scene
started during a conversation plays over it (all tried in the game). Waiting out a fight or a menu
is plain Papyrus.
"""
from __future__ import annotations

# The game's own fades, from Skyrim.esm (as DLC2StandingStoneScript names them)
FADES = (("FadeToBlackBackImod", "0F756F:Skyrim.esm"), ("FadeToBlackHoldImod", "0F756E:Skyrim.esm"),
         ("FadeToBlackImod", "0F756D:Skyrim.esm"))
FADE_IN = 1.5               # seconds the screen takes to go black before a dream's first line
XMARKER = "00003B:Skyrim.esm"
AUDIO_OVERRIDE = "0B5183:Skyrim.esm"    # what Miraak's in-head lines use: heard the same anywhere
PLAYER_ALIAS = "WhisperPlayer"          # made only when the quest has no alias for the player
VOICE_SUFFIX = "WhisperVoice"           # <Speaker>WhisperVoice: the markers this module owns


def script_name(quest: str) -> str:
    return f"{quest}_Whispers"


def scene_name(topic: str) -> str:
    return f"{topic}Scene"


def line_topic(topic: str, index: int) -> str:
    """The editor ID of the scene topic of a whisper's or dream's line (0 is the first): a scene's
    actions each say a topic of their own, so a dream's later lines get <topic>_2, <topic>_3..."""
    return topic if index == 0 else f"{topic}_{index + 1}"


def voice_alias(speaker: str) -> str:
    return f"{speaker}{VOICE_SUFFIX}"


def name_message(quest: str, speaker: str) -> str:
    """The message whose name is the subtitle's name for the speaker's voice marker."""
    return f"{quest}_{speaker}Name"


def speakers(topics: list) -> list:
    """The speakers of these whispers and dreams, in the order they first speak."""
    return list(dict.fromkeys(line.speaker for t in topics for line in t.lines))


def properties(quest: str, topics: list) -> list:
    """The script's properties as (name, what), in the order Spriggit writes them (by name, any case).
    what: ("scene", editor ID), ("alias", speaker) or ("form", form key)."""
    props = [(scene_name(t.editor_id), ("scene", scene_name(t.editor_id))) for t in topics]
    props += [(voice_alias(s), ("alias", s)) for s in speakers(topics)]
    if any(t.outside == "dream" for t in topics):
        props += [(name, ("form", form_key)) for name, form_key in FADES]
    return sorted(props, key=lambda p: p[0].lower())


def script(quest: str, topics: list) -> tuple:
    """(name, Papyrus source) of the script that says the quest's whispers and dreams (the topics with
    'outside' set)."""
    name = script_name(quest)
    dream = any(t.outside == "dream" for t in topics)
    out = [f"Scriptname {name} extends Quest",
           "{Says the quest's whispers and dreams: scenes whose speakers are invisible markers brought to the",
           " player, as vanilla does for Miraak and Meridia (a dream's on a black screen). Made by mpm dialogue",
           " build from the quest's dialogue files ('(whisper)' and '(dream)' topics); a change here is lost at",
           " the next build. Needs SKSE (UI) to see a conversation.}", ""]
    out += [f"Scene Property {scene_name(t.editor_id)} Auto" for t in topics]
    out.append("; each speaker's voice: an invisible marker that says their lines in their voice, with their name")
    out += [f"ReferenceAlias Property {voice_alias(s)} Auto" for s in speakers(topics)]
    if dream:
        out += [f"ImageSpaceModifier Property {fade} Auto" for fade, _ in reversed(FADES)]
    out.append("")
    for t in topics:
        what = "whisper" if t.outside == "whisper" else "dream, on a black screen,"
        out += [f"Function Play_{t.editor_id}()", f"\t{{The {what} said at stage {t.stage}.}}", "\tWaitForQuiet()"]
        if t.outside == "dream":
            out += ["\tGame.DisablePlayerControls()", "\tFadeToBlackImod.Apply()", f"\tUtility.Wait({FADE_IN})",
                    "\tFadeToBlackImod.PopTo(FadeToBlackHoldImod)"]
        out += [f"\tBring({voice_alias(s)})" for s in speakers([t])]
        out.append(f"\tSayScene({scene_name(t.editor_id)})")
        if t.outside == "dream":
            out += ["\tFadeToBlackHoldImod.PopTo(FadeToBlackBackImod)", "\tGame.EnablePlayerControls()"]
        then = t.lines[-1].then_stage
        if then is not None:
            out += [f"\tIf GetStage() < {then}", f"\t\tSetStage({then})", "\tEndIf"]
        out += ["EndFunction", ""]
    out += ["Function Bring(ReferenceAlias akVoice)",
            "\t{Moves a speaker's voice marker to the player, so the line is heard and its subtitle shown.}",
            "\takVoice.GetReference().MoveTo(Game.GetPlayer())", "EndFunction", "",
            "Function SayScene(Scene akScene)",
            "\t{Plays the scene and waits until it has ended (a scene may take a moment to begin).}",
            "\takScene.Start()", "\tInt tries = 0", "\tWhile !akScene.IsPlaying() && tries < 20",
            "\t\tUtility.Wait(0.1)", "\t\ttries += 1", "\tEndWhile",
            "\tWhile akScene.IsPlaying()", "\t\tUtility.Wait(0.5)", "\tEndWhile", "EndFunction", "",
            "Function WaitForQuiet()", "\t{Waits for a moment with no fight, no menu and no conversation.}",
            "\tWhile !Quiet()", "\t\tUtility.Wait(1.0)", "\tEndWhile", "EndFunction", "",
            "Bool Function Quiet()",
            "\t{No fight, no menu and no conversation (SKSE's UI.IsMenuOpen: IsInMenuMode() is False in one).}",
            '\tReturn !Game.GetPlayer().IsInCombat() && !Utility.IsInMenuMode() && !UI.IsMenuOpen("Dialogue Menu")',
            "EndFunction", ""]
    return name, "\n".join(out)
