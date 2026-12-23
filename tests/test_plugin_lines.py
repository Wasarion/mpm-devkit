"""mpm stand-in: stand-in voices for every line in a mod's plugin as the Creation Kit built it, read
from its Spriggit text (plan t44; on 8 Dec B5's and B6's stand-ins were made by a one-off script).
The voice type of each line comes from its speaker: the line's Speaker, its one GetIsID condition, or
the scene actor that says it; a vanilla speaker's or voice type's record is read from the masters.
Made-up records only (a tiny Skyrim.esm with three voice types and one NPC)."""
import argparse
import io
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, plugin_lines, stand_in, voice  # noqa: E402
from mpm.commands import stand_in as stand_in_command  # noqa: E402
from helpers import group, record, subrecord, write  # noqa: E402
from test_stand_in import FakeFfmpeg, FakeSpeech  # noqa: E402

P = "Moth Priest - Main Quest.esp"


def fk(obj, plugin=P):
    return f"{obj:06X}:{plugin}"


def esm(masters=(), vtyp=None, npcs=None) -> bytes:
    """A tiny master: voice types {object ID: editor ID} and NPCs {object ID: (editor ID, voice FormID)}."""
    body = b"".join(subrecord(b"MAST", m.encode() + b"\0") + subrecord(b"DATA", b"\0" * 8) for m in masters)
    head = record(b"TES4", 0, subrecord(b"HEDR", struct.pack("<fiI", 1.7, 0, 0x800)) + body, 1)
    me = len(masters) << 24
    vt = b"".join(record(b"VTYP", me | o, subrecord(b"EDID", e.encode() + b"\0")) for o, e in (vtyp or {}).items())
    npc = b"".join(record(b"NPC_", me | o, subrecord(b"EDID", e.encode() + b"\0") + subrecord(b"VTCK", struct.pack("<I", v)))
                   for o, (e, v) in (npcs or {}).items())
    return head + group(b"NPC_", npc) + group(b"VTYP", vt)


def response(n, text):
    return (f"- EmotionValue: 50\n  ResponseNumber: {n}\n  Flags:\n  - UseEmotionAnimation\n  Text:\n"
            f"    TargetLanguage: English\n    Value: {text}\n  ScriptNotes: ''\n  Edits: ''\n")


def getisid(obj, value=1):
    """A GetIsID condition as Spriggit writes it: a ComparisonValue of 0 is left out (the town's line)."""
    return (f"- MutagenObjectType: ConditionFloat\n  Data:\n    MutagenObjectType: GetIsIDConditionData\n"
            f"    Object: {obj}\n" + (f"  ComparisonValue: {value}\n" if value else ""))


class Fixture:
    """A plugin's Spriggit text: Luna (FemaleYoungEager, vanilla), Velenne (our voice type), a scene in
    which Luna (alias 0, forced to her placed reference) speaks, a vanilla scholar, and a town line."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="mpm-spriggit-")
        self.text = os.path.join(self.root, P)
        self.data = os.path.join(tempfile.mkdtemp(prefix="mpm-game-"), "Data")
        write(os.path.join(self.data, "Skyrim.esm"),
              esm(vtyp={0x013ADC: "FemaleYoungEager", 0x013ADE: "FemaleCommoner", 0x013AE0: "MaleOrc"},
                  npcs={0x013BBB: ("UragGroShub", 0x013AE0)}))
        self.put("Quests/MPM_MQ_Quest - 000D65_x.yaml",
                 f"FormKey: {fk(0xD65)}\nEditorID: MPM_MQ_Quest\nAliases:\n- Name: Luna\n  Flags:\n  - Essential\n"
                 f"  ForcedReference: {fk(0xD64)}\n  VoiceTypes: Null\n- ID: 1\n  Type: Location\n  Name: MorthalLoc\n")
        self.put("Npcs/MPM_MQ_Luna - 000D63_x.yaml", f"FormKey: {fk(0xD63)}\nEditorID: MPM_MQ_Luna\nVoice: 013ADC:Skyrim.esm\n")
        self.put("Npcs/MPM_MQ_Velenne - 000005_x.yaml", f"FormKey: {fk(0x5)}\nEditorID: MPM_MQ_Velenne\nVoice: {fk(0x4)}\n")
        self.put("VoiceTypes/MPM_VelenneVoice - 000004_x.yaml", f"FormKey: {fk(0x4)}\nEditorID: MPM_VelenneVoice\nFlags:\n- Female\n")
        self.put("Cells/5/2/MPM_MQ_SolvigHouse - 000019_x/RecordData.yaml",
                 f"FormKey: {fk(0x19)}\nTemporary:\n- MutagenObjectType: PlacedNpc\n  FormKey: {fk(0xD64)}\n"
                 f"  EditorID: MPM_MQ_LunaRef\n  Base: {fk(0xD63)}\n")
        # Velenne's scene line: a Speaker of its own, no topic editor ID (B5's 0x0AC)
        self.topic(0xAD, None, f"FormKey: {fk(0xAC)}\nResponses:\n" + response(1, "Reader.") + response(2, "There is a scroll.")
                   + f"Speaker: {fk(0x5)}\n", info=0xAC)
        # Luna's scene line: no speaker, said by the scene's actor 0 (B5's 0x0AE)
        self.topic(0xAF, None, f"FormKey: {fk(0xAE)}\nResponses:\n" + response(1, "She's gone.") + "Speaker: Null\n", info=0xAE)
        self.put("Scenes/MPM_MQ_DuskScene - 0000AB_x.yaml",
                 f"FormKey: {fk(0xAB)}\nEditorID: MPM_MQ_DuskScene\nActors:\n- ID: 4\n  Flags: []\n- Flags: []\n"
                 f"Actions:\n- Name: ''\n  ActorID: 4\n  Topic: {fk(0xAD)}\n- Name: ''\n  ActorID: 0\n  Index: 2\n"
                 f"  Topic: {fk(0xAF)}\n- Type: Package\n  ActorID: 0\n  Packages:\n  - {fk(0xB7)}\nQuest: {fk(0xD65)}\n")
        # Luna's motto: GetIsID Luna, and a stage condition
        self.topic(0x98, "MPM_MQ_LunaMillMotto",
                   f"FormKey: {fk(0x99)}\nConditions:\n" + getisid(fk(0xD63)) +
                   "- MutagenObjectType: ConditionFloat\n  CompareOperator: LessThan\n  Data:\n    MutagenObjectType: GetStageConditionData\n"
                   f"    Quest: {fk(0xD65)}\n  ComparisonValue: 32\nResponses:\n"
                   + response(1, "'Moths fly at night: lay whispers in our dreams.'"), info=0x99)
        # a scholar: vanilla Urag
        self.topic(0x0D, "MPM_MQ_ScholarsBranchTopic", f"FormKey: {fk(0x0E)}\nConditions:\n" + getisid("013BBB:Skyrim.esm")
                   + "Responses:\n" + response(1, "Velenne's lot?"), info=0x0E)
        # the town's line: anyone in a faction, but not Luna (GetIsID 0)
        self.topic(0x14, "MPM_MQ_TownLunaBranchTopic", f"FormKey: {fk(0x15)}\nConditions:\n" + getisid(fk(0xD63), 0)
                   + getisid(fk(0x91), 0) + "Responses:\n" + response(1, "Solvig's Luna?"), info=0x15)

    def put(self, rel, text):
        write(os.path.join(self.text, rel), text)

    def topic(self, obj, edid, info_text, info):
        name = f"{edid} - {obj:06X}_{P}" if edid else f"{obj:06X}_{P}"
        head = f"FormKey: {fk(obj)}\n" + (f"EditorID: {edid}\n" if edid else "") + f"Quest: {fk(0xD65)}\n"
        self.put(f"DialogTopics/{name}/RecordData.yaml", head)
        self.put(f"DialogTopics/{name}/Responses/{info:06X}_{P}.yaml", info_text)


class Lines(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.lines, self.skipped = plugin_lines.lines(self.f.text, self.f.data)
        self.by_text = {x.text: x for x in self.lines}

    def test_a_scene_line_with_its_own_speaker_gets_our_voice_type(self):
        x = self.by_text["Reader."]
        self.assertEqual(x.voice_type, "MPM_VelenneVoice")
        self.assertEqual(x.speaker, "MPM_MQ_Velenne")
        self.assertEqual(x.file, "MPM_MQ_Quest__000000AC_1")          # as the game names it (B5, 8 Dec)
        self.assertEqual(self.by_text["There is a scroll."].file, "MPM_MQ_Quest__000000AC_2")

    def test_a_scene_line_said_by_the_scenes_actor(self):
        x = self.by_text["She's gone."]
        self.assertEqual(x.voice_type, "FemaleYoungEager")             # alias 0 -> MPM_MQ_LunaRef -> Luna
        self.assertEqual(x.speaker, "MPM_MQ_Luna")
        self.assertEqual(x.file, "MPM_MQ_Quest__000000AE_1")

    def test_a_scene_line_said_by_an_actor_the_quest_creates(self):
        # Ulpius (C6): his alias is filled by "Create Reference to Object", which names his NPC, not a placed one
        self.f.put("Quests/MPM_MQ_Ambush - 0000E0_x.yaml",
                   f"FormKey: {fk(0xE0)}\nEditorID: MPM_MQ_Ambush\nAliases:\n- ID: 13\n  Name: Ulpius\n"
                   f"  CreateReferenceToObject:\n    Object: {fk(0xD7)}\n    AliasID: 14\n    Create: In\n  VoiceTypes: Null\n")
        self.f.put("Npcs/MPM_MQ_Ulpius - 0000D7_x.yaml",
                   f"FormKey: {fk(0xD7)}\nEditorID: MPM_MQ_Ulpius\nVoice: 013AE0:Skyrim.esm\n")
        self.f.put("Scenes/MPM_MQ_AmbushScene - 0000E3_x.yaml",
                   f"FormKey: {fk(0xE3)}\nEditorID: MPM_MQ_AmbushScene\nActions:\n- Name: ''\n  ActorID: 13\n"
                   f"  Topic: {fk(0xE4)}\nQuest: {fk(0xE0)}\n")
        self.f.topic(0xE4, None, f"FormKey: {fk(0xE5)}\nResponses:\n" + response(1, "Stand aside.") + "Speaker: Null\n", info=0xE5)
        lines, _ = plugin_lines.lines(self.f.text, self.f.data)
        said = [(x.speaker, x.voice_type) for x in lines if x.text == "Stand aside."]
        self.assertEqual(said, [("MPM_MQ_Ulpius", "MaleOrc")])         # 013AE0 in the made-up Skyrim.esm

    def test_a_talking_activator_speaks_with_its_voice_type(self):
        # Mora (F5) has no body: his lines are said by a talking activator, MPM_MQ_MoraVoice, by a GetIsID
        # condition on it, or in a scene whose alias is forced to its placed reference in the Hall
        self.f.put("TalkingActivators/MPM_MQ_MoraVoice - 0001F7_x.yaml",
                   f"FormKey: {fk(0x1F7)}\nEditorID: MPM_MQ_MoraVoice\nName:\n  TargetLanguage: English\n"
                   f"  Value: Hermaeus Mora\nVoice: 013AE0:Skyrim.esm\n")
        self.f.put("Cells/8/0/MPM_MQ_PinnedHallCell - 0001FC_x/RecordData.yaml",
                   f"FormKey: {fk(0x1FC)}\nTemporary:\n- MutagenObjectType: PlacedObject\n  FormKey: {fk(0x1F8)}\n"
                   f"  EditorID: MPM_MQ_MoraRef\n  Base: {fk(0x1F7)}\n")
        self.f.put("Quests/MPM_MQ_Mora - 000285_x.yaml",
                   f"FormKey: {fk(0x285)}\nEditorID: MPM_MQ_Mora\nAliases:\n- Name: Mora\n  ForcedReference: {fk(0x1F8)}\n")
        self.f.put("Scenes/MPM_MQ_MoraScene - 000299_x.yaml",
                   f"FormKey: {fk(0x299)}\nEditorID: MPM_MQ_MoraScene\nActions:\n- Name: ''\n  ActorID: 0\n"
                   f"  Topic: {fk(0x298)}\nQuest: {fk(0x285)}\n")
        self.f.topic(0x298, None, f"FormKey: {fk(0x297)}\nResponses:\n" + response(1, "A reader. Do come in.")
                     + "Speaker: Null\n", info=0x297)
        self.f.topic(0x296, "MPM_MQ_MoraTopicAgreed", f"FormKey: {fk(0x295)}\nConditions:\n" + getisid(fk(0x1F7))
                     + "Responses:\n" + response(1, "Of course."), info=0x295)
        lines, skipped = plugin_lines.lines(self.f.text, self.f.data)
        said = {x.text: (x.speaker, x.voice_type) for x in lines}
        self.assertEqual(said["A reader. Do come in."], ("MPM_MQ_MoraVoice", "MaleOrc"))     # 013AE0 here
        self.assertEqual(said["Of course."], ("MPM_MQ_MoraVoice", "MaleOrc"))
        self.assertFalse([s for s in skipped if "Of course." in s.text or "A reader." in s.text])

    def test_a_line_with_a_getisid_condition(self):
        x = self.by_text["Moths fly at night: lay whispers in our dreams."]     # the quotes come off
        self.assertEqual(x.voice_type, "FemaleYoungEager")
        self.assertEqual(x.file, plugin_lines.dialogue_voice.file_name("MPM_MQ_Quest", "MPM_MQ_LunaMillMotto", 0x99, 1))

    def test_a_vanilla_speaker_is_read_from_the_master(self):
        x = self.by_text["Velenne's lot?"]
        self.assertEqual(x.voice_type, "MaleOrc")
        self.assertEqual(x.speaker, "UragGroShub")

    def test_a_line_for_many_speakers_is_skipped_and_says_why(self):
        self.assertNotIn("Solvig's Luna?", self.by_text)
        why = [s for s in self.skipped if "Solvig's Luna?" in s.text]
        self.assertEqual(len(why), 1)
        self.assertIn("no single speaker", why[0].reason)

    def test_a_line_several_people_say_gets_a_file_per_voice_type(self):
        # G2: GetIsID Scouts OR Neetrenaza OR Stands, all MaleArgonian: one file. Shahvee too: one more, FemaleArgonian
        self.f = Fixture()
        write(os.path.join(self.f.data, "Skyrim.esm"),
              esm(vtyp={0x013ADC: "FemaleYoungEager", 0x13AD8: "MaleArgonian", 0x13AD9: "FemaleArgonian"},
                  npcs={0x1412E: ("ScoutsManyMarshes", 0x13AD8), 0x1412F: ("Neetrenaza", 0x13AD8),
                        0x14130: ("StandsInShallows", 0x13AD8), 0x1411A: ("Shahvee", 0x13AD9)}))
        self.f.topic(0x2D4, "MPM_MQ_ScoutsSong", f"FormKey: {fk(0x2D5)}\nConditions:\n" + getisid("01412E:Skyrim.esm")
                     + getisid("01412F:Skyrim.esm") + getisid("014130:Skyrim.esm") + "Responses:\n" + response(1, "The song?"), info=0x2D5)
        lines, skipped = plugin_lines.lines(self.f.text, self.f.data)
        said = [(x.voice_type, x.speaker) for x in lines if x.text == "The song?"]
        self.assertEqual(said, [("MaleArgonian", "Neetrenaza / ScoutsManyMarshes / StandsInShallows")])
        self.f.topic(0x2D4, "MPM_MQ_ScoutsSong", f"FormKey: {fk(0x2D5)}\nConditions:\n" + getisid("01412E:Skyrim.esm")
                     + getisid("01411A:Skyrim.esm") + "Responses:\n" + response(1, "The song?"), info=0x2D5)
        lines, skipped = plugin_lines.lines(self.f.text, self.f.data)
        said = sorted((x.voice_type, x.file) for x in lines if x.text == "The song?")
        self.assertEqual([v for v, _ in said], ["FemaleArgonian", "MaleArgonian"])
        self.assertEqual(said[0][1], said[1][1])        # the same file name, in two voice type folders
        self.assertFalse([s for s in skipped if s.text == "The song?"])

    def test_a_scene_actor_a_script_fills_is_any_of_the_quests_actors(self):
        # G1, the dock song: Leader (alias 5) is filled by a script from the dockworkers (aliases 1 and 2)
        self.f.put("Quests/MPM_MQ_DockSong - 0002CE_x.yaml",
                   f"FormKey: {fk(0x2CE)}\nEditorID: MPM_MQ_DockSong\nAliases:\n- ID: 1\n  Name: Urag\n"
                   f"  UniqueActor: 013BBB:Skyrim.esm\n  VoiceTypes: Null\n- ID: 2\n  Name: Luna\n  ForcedReference: {fk(0xD64)}\n"
                   "  VoiceTypes: Null\n- ID: 5\n  Name: Leader\n  Flags:\n  - Optional\n  VoiceTypes: Null\n")
        self.f.put("Scenes/MPM_MQ_DockSongScene - 0002D0_x.yaml",
                   f"FormKey: {fk(0x2D0)}\nEditorID: MPM_MQ_DockSongScene\nActions:\n- Name: ''\n  ActorID: 5\n"
                   f"  Topic: {fk(0x2B0)}\nQuest: {fk(0x2CE)}\n")
        self.f.topic(0x2B0, None, f"FormKey: {fk(0x2B1)}\nResponses:\n" + response(1, "Haul the line!") + "Speaker: Null\n", info=0x2B1)
        lines, skipped = plugin_lines.lines(self.f.text, self.f.data)
        said = sorted((x.voice_type, x.speaker) for x in lines if x.text == "Haul the line!")
        self.assertEqual(said, [("FemaleYoungEager", "MPM_MQ_Luna"), ("MaleOrc", "UragGroShub")])

    def ending(self, external):
        """A quest like MPM_MQ_EndingC (I2), whose alias 1 is another quest's, and a scene that he speaks in."""
        self.f.put("Quests/MPM_MQ_DockSong - 0002CE_x.yaml",
                   f"FormKey: {fk(0x2CE)}\nEditorID: MPM_MQ_DockSong\nAliases:\n- Name: Urag\n"
                   f"  UniqueActor: 013BBB:Skyrim.esm\n  VoiceTypes: Null\n- ID: 3\n  Name: Again\n  External:\n"
                   f"    Quest: {fk(0x873)}\n    AliasID: 1\n  VoiceTypes: Null\n"
                   "- ID: 5\n  Name: Leader\n  Flags:\n  - Optional\n  VoiceTypes: Null\n")
        self.f.put("Quests/MPM_MQ_EndingC - 000873_x.yaml",
                   f"FormKey: {fk(0x873)}\nEditorID: MPM_MQ_EndingC\nAliases:\n- Name: Luna\n  ForcedReference: {fk(0xD64)}\n"
                   f"  VoiceTypes: Null\n- ID: 1\n  Name: Keeper\n  External:\n{external}  VoiceTypes: Null\n")
        self.f.put("Scenes/MPM_MQ_EndingCScene - 000879_x.yaml",
                   f"FormKey: {fk(0x879)}\nEditorID: MPM_MQ_EndingCScene\nActions:\n- Name: ''\n  ActorID: 1\n"
                   f"  Topic: {fk(0x87D)}\nQuest: {fk(0x873)}\n")
        self.f.topic(0x87D, None, f"FormKey: {fk(0x87E)}\nResponses:\n" + response(1, "A locked box.") + "Speaker: Null\n", info=0x87E)
        lines, skipped = plugin_lines.lines(self.f.text, self.f.data)
        self.why = [s.reason for s in skipped if s.text == "A locked box."]
        return [(x.voice_type, x.speaker) for x in lines if x.text == "A locked box."]

    def test_a_scene_actor_from_another_quest(self):
        # 23 Dec: Jodanya's lines in ending C were skipped, so she had no voice file and the scene stood still
        for quest_line in (f"    Quest: {fk(0x2CE)}\n    AliasID: 0\n", f"    Quest: {fk(0x2CE)}\n"):   # 0 may be left out
            with self.subTest(quest_line=quest_line):
                self.assertEqual(self.ending(quest_line), [("MaleOrc", "UragGroShub")])

    def test_a_scene_actor_the_other_quests_script_fills_is_any_of_its_actors(self):
        self.assertEqual(self.ending(f"    Quest: {fk(0x2CE)}\n    AliasID: 5\n"), [("MaleOrc", "UragGroShub")])

    def test_a_scene_actor_nobody_can_name_is_skipped_never_given_to_someone_else(self):
        for quest, alias in (("0D0D0D:Skyrim.esm", 2),      # a quest of the game: its aliases aren't read
                             (fk(0x2CE), 9),                # no such alias
                             (fk(0x2CE), 3)):               # points back at us
            with self.subTest(quest=quest, alias=alias):
                self.assertEqual(self.ending(f"    Quest: {quest}\n    AliasID: {alias}\n"), [])
                self.assertIn("another quest's", self.why[0])
                self.assertIn(quest, self.why[0])

    def test_a_line_without_words_gets_no_voice_file(self):
        self.f.topic(0xF0, "MPM_MQ_UlpiusGo", f"FormKey: {fk(0xF1)}\nConditions:\n" + getisid("013BBB:Skyrim.esm")
                     + "Responses:\n" + response(1, "''"), info=0xF1)
        lines, skipped = plugin_lines.lines(self.f.text, self.f.data)
        self.assertFalse([x for x in lines if x.topic == "MPM_MQ_UlpiusGo"])
        self.assertIn("no words", [s for s in skipped if s.topic == "MPM_MQ_UlpiusGo"][0].reason)

    def test_an_unknown_master_is_said(self):
        self.f.topic(0x30, "MPM_MQ_DexionTalk", f"FormKey: {fk(0x31)}\nConditions:\n" + getisid("0123AB:Dawnguard.esm")
                     + "Responses:\n" + response(1, "An honest hand."), info=0x31)
        lines, skipped = plugin_lines.lines(self.f.text, self.f.data)
        why = [s for s in skipped if s.text == "An honest hand."]
        self.assertEqual(len(why), 1)
        self.assertIn("Dawnguard.esm", why[0].reason)


class Command(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        self.mod = os.path.join(self.repo, "main-quest")
        write(os.path.join(self.mod, "mod", P), b"TES4")
        import shutil
        shutil.copytree(self.f.text, os.path.join(self.mod, "source", "spriggit", P))
        self.cfg = config.Config(builds=tempfile.mkdtemp(prefix="mpm-builds-"),
                                 game_dir=os.path.dirname(self.f.data), mods_repo=self.repo)

    def run_cmd(self, *more):
        p = argparse.ArgumentParser()
        stand_in_command.add_arguments(p)
        args = p.parse_args(["main-quest", *more])
        with redirect_stdout(io.StringIO()) as buf, \
                mock.patch.object(stand_in, "speak", FakeSpeech()), \
                mock.patch.object(stand_in, "run_program", FakeFfmpeg()),                 mock.patch.object(stand_in_command.mo2sync, "instance_mo2", return_value=None):   # not the PC's MO2
            code = stand_in_command.run(args, self.cfg)
        return code, buf.getvalue()

    def test_list_shows_each_line_and_what_is_skipped(self):
        code, out = self.run_cmd("--list")
        self.assertEqual(code, 0, out)
        self.assertIn("MPM_VelenneVoice", out)
        self.assertIn("no single speaker", out)
        self.assertFalse(os.path.isdir(os.path.join(self.cfg.builds, "main-quest", "voice-plugin")))

    def test_speaks_every_line_and_writes_the_list_for_mpm_voice(self):
        code, out = self.run_cmd()
        self.assertEqual(code, 0, out)
        rec = os.path.join(self.cfg.builds, "main-quest", "voice-plugin")
        lines = voice.read_lines(os.path.join(rec, "lines.csv"))
        self.assertEqual(len(lines), 5)
        for x in lines:
            self.assertTrue(os.path.isfile(os.path.join(rec, x.voicetype, x.file + ".wav")), x.file)
        self.assertIn("5 stand-in(s) made", out)
        self.assertIn("py mpm.py voice", out)
        self.assertIn("<the [WIP] mod's folder>", out)
        self.assertIn("restart the game", out)

    def test_again_makes_nothing_new(self):
        self.run_cmd()
        code, out = self.run_cmd()
        self.assertEqual(code, 0, out)
        self.assertIn("0 stand-in(s) made", out)

    def test_a_mod_without_spriggit_text(self):
        import shutil
        shutil.rmtree(os.path.join(self.mod, "source"))
        code, out = self.run_cmd()
        self.assertEqual(code, 2, out)
        self.assertIn("spriggit save", out)


if __name__ == "__main__":
    unittest.main()
