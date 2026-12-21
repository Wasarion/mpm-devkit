"""mpm dialogue script: each dialogue line's voice file name, the way the CK names it, and the recording list
(lines.csv for mpm voice, plus a page per speaker). Plan step 6d.

The name rule was found on 5 Dec from the game itself: Skyrim.esm's lines (INFO -> topic -> quest editor IDs)
against the names in Skyrim - Voices_en0.bsa. It gave 34,334 of the 34,818 names; the rest belong to lines
Bethesda deleted or renamed after recording. The examples below are taken from there."""
import argparse
import csv
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, dialogue, dialogue_voice, voice  # noqa: E402
from mpm.commands import dialogue as dialogue_command  # noqa: E402
from helpers import bsa, write  # noqa: E402
from test_dialogue import GOOD  # noqa: E402

PLUGIN = "Moth Priest - Main Quest.esp"
IDS = {
    "MPM_MQ_Quest": "000804",
    "MPM_MQ_LunaAskScroll": "000806",
    "MPM_MQ_LunaAskScroll|Luna|It was my grandmother's.": "000807",
    "MPM_MQ_LunaAskScroll|Luna|I told you already.": "000808",
    "MPM_MQ_ShelurHello": "00080A",
    "MPM_MQ_ShelurHello|Shelur|An old priest. Leave me be.": "00080B",
}


class Names(unittest.TestCase):
    def test_short_names_whole(self):
        # stables / StablesAcceptTopic, Skyrim.esm 00068CF4: quest + topic are 25 letters, nothing cut
        self.assertEqual(dialogue_voice.file_name("stables", "StablesAcceptTopic", 0x68CF4, 1).lower(),
                         "stables_stablesaccepttopic_00068cf4_1")

    def test_long_names_cut_to_25(self):
        # BardsCollegeFlute / BardsCollegeFluteIntroTopic, 000D93DA response 2: quest cut to 10, topic to 15
        self.assertEqual(dialogue_voice.file_name("BardsCollegeFlute", "BardsCollegeFluteIntroTopic", 0xD93DA, 2)
                         .lower(), "bardscolle_bardscollegeflu_000d93da_2")
        # DA03Start / DA03StartLodBranchTopic2: a short quest keeps its 9 letters, the topic gets the other 16
        self.assertEqual(dialogue_voice.file_name("DA03Start", "DA03StartLodBranchTopic2", 0xE0D45, 1).lower(),
                         "da03start_da03startlodbran_000e0d45_1")

    def test_a_line_without_a_topic_name(self):
        self.assertEqual(dialogue_voice.file_name("DialogueMorthalInitialScene", "", 0x4146C, 1).lower(),
                         "dialoguemo__0004146c_1")
        self.assertEqual(dialogue_voice.file_name("DialogueRiverwoodSceneA", "", 0x1970A, 1).lower(),
                         "dialogueriverwoodscenea__0001970a_1")

    def test_our_names_keep_their_case(self):
        self.assertEqual(dialogue_voice.file_name("MPM_MQ_Quest", "MPM_MQ_LunaAskScroll", 0x807, 1),
                         "MPM_MQ_Que_MPM_MQ_LunaAskS_00000807_1")


def parsed(text=GOOD):
    return [dialogue.parse(text, "luna.md")[0]]


class Lines(unittest.TestCase):
    def test_one_file_per_response(self):
        lines, errors = dialogue_voice.voice_lines(parsed(), IDS)
        self.assertEqual(errors, [])
        self.assertEqual(len(lines), 4)   # 2 + 1 + 1 responses
        first = lines[0]
        self.assertEqual(first.voice_type, "FemaleYoungEager")
        self.assertEqual(first.file, "MPM_MQ_Que_MPM_MQ_LunaAskS_00000807_1")
        self.assertEqual(first.text, "It was my grandmother's.")
        self.assertEqual(first.note, "whispered")
        self.assertEqual(lines[1].file, "MPM_MQ_Que_MPM_MQ_LunaAskS_00000807_2")
        self.assertEqual(lines[3].voice_type, "FemaleOrc")

    def test_a_line_not_built_yet(self):
        ids = {k: v for k, v in IDS.items() if "I told you" not in k}
        lines, errors = dialogue_voice.voice_lines(parsed(), ids)
        self.assertEqual(len(errors), 1)
        self.assertIn("dialogue build", errors[0])
        self.assertIn("luna.md:", errors[0])

    def test_each_line_says_where_its_voice_comes_from(self):
        text = GOOD.replace("then: stage 40\n", "then: stage 40\nvoice: ai\n").replace(
            "when: stage done 10", "voice: vanilla 0E0D45:Skyrim.esm\nwhen: stage done 10")
        lines, errors = dialogue_voice.voice_lines(parsed(text), IDS)
        self.assertEqual(errors, [])
        # the vanilla line plays Bethesda's own file: nothing to record, nothing in the mod
        self.assertEqual([(x.text, x.voice) for x in lines],
                         [("It was my grandmother's.", "ai"), ("She kept it under the lamp.", "ai"),
                          ("I told you already.", "actor")])

    def test_where_the_game_looks(self):
        lines, _ = dialogue_voice.voice_lines(parsed(), IDS)
        self.assertEqual(dialogue_voice.game_path(PLUGIN, lines[0]),
                         os.path.join("Sound", "Voice", PLUGIN, "FemaleYoungEager",
                                      "MPM_MQ_Que_MPM_MQ_LunaAskS_00000807_1.fuz"))


class Script(unittest.TestCase):
    def test_lines_csv_that_mpm_voice_reads(self):
        lines, _ = dialogue_voice.voice_lines(parsed(), IDS)
        out = tempfile.mkdtemp(prefix="mpm-script-")
        dialogue_voice.write_script(out, lines)
        read = voice.read_lines(os.path.join(out, "lines.csv"))
        self.assertEqual([(x.voicetype, x.file, x.text) for x in read],
                         [(x.voice_type, x.file, x.text) for x in lines])
        with open(os.path.join(out, "lines.csv"), encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[0]["note"], "whispered")
        self.assertEqual(rows[0]["speaker"], "Luna")

    def test_a_page_per_speaker(self):
        lines, _ = dialogue_voice.voice_lines(parsed(), IDS)
        out = tempfile.mkdtemp(prefix="mpm-script-")
        dialogue_voice.write_script(out, lines)
        with open(os.path.join(out, "Luna.md"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("What is the Scroll of the Last Dusk?", page)          # what the player asked
        self.assertIn("It was my grandmother's.", page)
        self.assertIn("(whispered)", page)
        self.assertIn("FemaleYoungEager\\MPM_MQ_Que_MPM_MQ_LunaAskS_00000807_1.wav", page)
        self.assertNotIn("Leave me be", page)                               # Shelur's line is on her page
        self.assertTrue(os.path.isfile(os.path.join(out, "Shelur.md")))

    def test_a_page_for_several_speakers_has_a_name_windows_takes(self):
        # G6: a line several people can say has the speaker "A / B / C". Its page was written as
        # "A / B / C.md", which Windows reads as folders, so the whole stand-in run stopped.
        lines, _ = dialogue_voice.voice_lines(parsed(), IDS)
        for x in lines:
            if x.speaker == "Luna":
                x.speaker = "Neetrenaza / ScoutsManyMarshes / StandsInShallows"
            elif x.speaker == "Shelur":
                x.speaker = 'Odd: "name"?'
        out = tempfile.mkdtemp(prefix="mpm-script-")
        written = dialogue_voice.write_script(out, lines)
        self.assertEqual(sorted(os.listdir(out)),
                         ["Neetrenaza, ScoutsManyMarshes, StandsInShallows.md", "Odd- -name--.md", "lines.csv"])
        self.assertEqual(sorted(os.path.basename(w) for w in written), sorted(os.listdir(out)))
        with open(os.path.join(out, "Neetrenaza, ScoutsManyMarshes, StandsInShallows.md"), encoding="utf-8") as f:
            self.assertIn("# Neetrenaza / ScoutsManyMarshes / StandsInShallows: lines to record", f.read())

    def test_names_that_come_out_the_same_get_pages_of_their_own(self):
        self.assertEqual(dialogue_voice._pages(["A / B", "A, B", "a, b"]),
                         {"A / B": "A, B.md", "A, B": "A, B (2).md", "a, b": "a, b (3).md"})

    def test_a_line_many_can_say_has_a_short_page_name(self):
        many = " / ".join(f"MPM_Speaker{n:02}" for n in range(40))
        self.assertEqual(dialogue_voice.page_name(many),
                         "MPM_Speaker00, MPM_Speaker01, MPM_Speaker02 and 37 more.md")
        self.assertLessEqual(len(dialogue_voice.page_name("X" * 400)), dialogue_voice.LONGEST_PAGE_NAME + 3)
        self.assertEqual(dialogue_voice.page_name("Odd. "), "Odd.md")      # Windows drops a dot or space at the end

    def test_the_page_says_how_to_record(self):
        lines, _ = dialogue_voice.voice_lines(parsed(), IDS)
        out = tempfile.mkdtemp(prefix="mpm-script-")
        dialogue_voice.write_script(out, lines)
        with open(os.path.join(out, "Luna.md"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("## How to record", page)
        self.assertIn("mono, 44.1 kHz, 16-bit", page)
        self.assertIn("no reverb", page)
        self.assertIn("3 lines", page)                   # Luna's responses, so the actor knows how many
        self.assertLess(page.index("## How to record"), page.index("## MPM_MQ_LunaAskScroll"))

    def test_lines_are_numbered_for_the_actor(self):
        lines, _ = dialogue_voice.voice_lines(parsed(), IDS)
        out = tempfile.mkdtemp(prefix="mpm-script-")
        dialogue_voice.write_script(out, lines)
        with open(os.path.join(out, "Luna.md"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("**1.** It was my grandmother's. (whispered)", page)
        self.assertIn("**3.** I told you already.", page)
        with open(os.path.join(out, "Shelur.md"), encoding="utf-8") as f:
            self.assertIn("**1.** An old priest. Leave me be.", f.read())   # each speaker counts from 1

    def test_a_greeting_on_the_page(self):
        text = GOOD + "\n## MPM_MQ_Hellos (greeting)\n\nLuna: You came back.\n"
        lines, errors = dialogue_voice.voice_lines(parsed(text), dict(IDS, **{
            "MPM_MQ_Hellos|Luna|You came back.": "000820", "MPM_MQ_Hellos": "00081F"}))
        self.assertEqual(errors, [])
        out = tempfile.mkdtemp(prefix="mpm-script-")
        dialogue_voice.write_script(out, lines)
        with open(os.path.join(out, "Luna.md"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("## MPM_MQ_Hellos\n\n(greeting: said when the player starts talking to Luna)", page)
        self.assertNotIn("> Player: \n", page)

    def test_a_whisper_and_a_dream_on_the_page(self):
        text = GOOD + ("\n## MPM_MQ_NightWhisper (whisper)\n\nLuna: Who reads the Lamp?\nwhen: stage 20\n"
                       "\n## MPM_MQ_MarshDream (dream)\n\nLuna: The water is still.\nwhen: stage 30\n")
        lines, errors = dialogue_voice.voice_lines(parsed(text), dict(IDS, **{
            "MPM_MQ_NightWhisper|Luna|Who reads the Lamp?": "000821",
            "MPM_MQ_MarshDream|Luna|The water is still.": "000822"}))
        self.assertEqual(errors, [])
        out = tempfile.mkdtemp(prefix="mpm-script-")
        dialogue_voice.write_script(out, lines)
        with open(os.path.join(out, "Luna.md"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("## MPM_MQ_NightWhisper\n\n(a whisper: said in the player's head at stage 20)", page)
        self.assertIn("## MPM_MQ_MarshDream\n\n(a dream: said on a black screen at stage 30)", page)

    def test_a_dreams_later_lines_have_topics_of_their_own(self):
        # each line of a dream is its own scene topic (MPM_MQ_MarshDream_2 ...), so its voice file is named so
        text = GOOD + ("\n## MPM_MQ_MarshDream (dream)\n\nLuna: The water is still.\nwhen: stage 30\n"
                       "\nLuna: Wake up.\n")
        lines, errors = dialogue_voice.voice_lines(parsed(text), dict(IDS, **{
            "MPM_MQ_MarshDream|Luna|The water is still.": "000822",
            "MPM_MQ_MarshDream|Luna|Wake up.": "000823"}))
        self.assertEqual(errors, [])
        wake = next(x for x in lines if x.text == "Wake up.")
        self.assertEqual(wake.topic, "MPM_MQ_MarshDream_2")
        self.assertEqual(wake.file, dialogue_voice.file_name("MPM_MQ_Quest", "MPM_MQ_MarshDream_2", 0x823, 1))

    def test_only_actor_lines_on_the_actors_page(self):
        text = GOOD.replace("then: stage 40\n", "then: stage 40\nvoice: ai\n").replace(
            "when: stage done 10", "voice: ai\nwhen: stage done 10")
        lines, _ = dialogue_voice.voice_lines(parsed(text), IDS)
        out = tempfile.mkdtemp(prefix="mpm-script-")
        made = dialogue_voice.write_script(out, lines)
        with open(os.path.join(out, "Luna.md"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("**1.** I told you already.", page)
        self.assertNotIn("grandmother", page)
        self.assertIn("1 line,", page)
        self.assertFalse(os.path.exists(os.path.join(out, "Shelur.md")))     # all her lines are AI: no page
        self.assertNotIn(os.path.join(out, "Shelur.md"), made)
        with open(os.path.join(out, "lines.csv"), encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["voice"] for r in rows], ["ai", "ai", "actor", "ai"])   # mpm voice makes them all

    def test_refuses_to_overwrite(self):
        lines, _ = dialogue_voice.voice_lines(parsed(), IDS)
        out = tempfile.mkdtemp(prefix="mpm-script-")
        dialogue_voice.write_script(out, lines)
        with self.assertRaises(FileExistsError):
            dialogue_voice.write_script(out, lines)
        dialogue_voice.write_script(out, lines, force=True)


class Compare(unittest.TestCase):
    def test_lines_without_voice_and_voice_without_line(self):
        mod = tempfile.mkdtemp(prefix="mpm-voicemod-")
        lines, _ = dialogue_voice.voice_lines(parsed(), IDS)
        for line in lines[:3]:
            write(os.path.join(mod, dialogue_voice.game_path(PLUGIN, line)), b"FUZE")
        write(os.path.join(mod, "Sound", "Voice", PLUGIN, "FemaleOrc", "MPM_MQ_Old_00000999_1.fuz"), b"FUZE")
        missing, unused = dialogue_voice.compare(mod, PLUGIN, lines)
        self.assertEqual([x.file for x in missing], [lines[3].file])
        self.assertEqual(unused, [os.path.join("FemaleOrc", "MPM_MQ_Old_00000999_1.fuz")])

    def test_case_doesnt_matter(self):
        mod = tempfile.mkdtemp(prefix="mpm-voicemod-")
        lines, _ = dialogue_voice.voice_lines(parsed(), IDS)
        for line in lines:
            write(os.path.join(mod, dialogue_voice.game_path(PLUGIN, line).lower()), b"FUZE")
        self.assertEqual(dialogue_voice.compare(mod, PLUGIN, lines), ([], []))


def a_game(loose=False):
    """A game folder whose voice archive has two of Skyrim.esm's lines for FemaleOrc (and one for
    another voice type), like Skyrim - Voices_en0.bsa; a DLC's voices are in its own archive."""
    game = tempfile.mkdtemp(prefix="mpm-game-")
    voices = "sound\\voice\\skyrim.esm\\"
    write(os.path.join(game, "Data", "Skyrim - Voices_en0.bsa"), bsa({
        voices + "femaleorc\\dialoguege_dialoguegeneric_000e0cba_1.fuz": b"FUZE",
        voices + "femaleorc\\dialoguegeneric__0006d93a_1.fuz": b"FUZE",
        voices + "maleeventoned\\dialoguegeneric__0006d93b_1.fuz": b"FUZE"}))
    write(os.path.join(game, "Data", "Dawnguard.bsa"), bsa({
        "sound\\voice\\dawnguard.esm\\femaleorc\\dlc1hello__00001234_1.fuz": b"FUZE"}))
    if loose:
        write(os.path.join(game, "Data", "Sound", "Voice", "Skyrim.esm", "FemaleOrc", "x__0006d93b_1.fuz"), b"FUZE")
    return game


class VanillaVoices(unittest.TestCase):
    def test_which_voice_types_have_a_vanilla_line(self):
        game = a_game()
        have = dialogue_voice.vanilla_voices(os.path.join(game, "Data"), "Skyrim.esm")
        self.assertIn(("femaleorc", 0xE0CBA), have)
        self.assertIn(("femaleorc", 0x6D93A), have)
        self.assertNotIn(("femaleorc", 0x6D93B), have)
        self.assertIn(("femaleorc", 0x1234), dialogue_voice.vanilla_voices(os.path.join(game, "Data"), "Dawnguard.esm"))

    def test_a_dlcs_voices_in_the_games_voice_archive(self):
        # Skyrim SE keeps Dawnguard's voices in Skyrim - Voices_en0.bsa, under sound\voice\dawnguard.esm\ (seen 6 Dec)
        game = tempfile.mkdtemp(prefix="mpm-game-")
        write(os.path.join(game, "Data", "Skyrim - Voices_en0.bsa"), bsa({
            "sound\\voice\\dawnguard.esm\\femalekhajiit\\voicepowers_shout03_0000c6fc_1.fuz": b"FUZE",
            "sound\\voice\\skyrim.esm\\femaleorc\\x__000e0cba_1.fuz": b"FUZE"}))
        have = dialogue_voice.vanilla_voices(os.path.join(game, "Data"), "Dawnguard.esm")
        self.assertEqual(have, {("femalekhajiit", 0xC6FC)})

    def test_loose_files_count_too(self):
        game = a_game(loose=True)
        self.assertIn(("femaleorc", 0x6D93B), dialogue_voice.vanilla_voices(os.path.join(game, "Data"), "Skyrim.esm"))

    def test_lines_whose_speaker_has_no_such_voice(self):
        game = a_game()
        good = GOOD.replace("when: stage done 10", "voice: vanilla 0E0CBA:Skyrim.esm\nwhen: stage done 10")
        self.assertEqual(dialogue_voice.check_vanilla(parsed(good), os.path.join(game, "Data")), [])
        bad = GOOD.replace("when: stage done 10", "voice: vanilla 06D93B:Skyrim.esm\nwhen: stage done 10")
        problems = dialogue_voice.check_vanilla(parsed(bad), os.path.join(game, "Data"))
        self.assertEqual(len(problems), 1)
        self.assertIn("luna.md:", problems[0])
        self.assertIn("06D93B:Skyrim.esm", problems[0])
        self.assertIn("FemaleOrc", problems[0])          # Shelur's voice type


class Command(unittest.TestCase):
    def a_mod(self, ids=True, text=GOOD):
        folder = tempfile.mkdtemp(prefix="mpm-dlgmod-")
        write(os.path.join(folder, "mod", PLUGIN), b"TES4")
        write(os.path.join(folder, "dialogue", "luna.md"), text.encode())
        if ids:
            import json
            write(os.path.join(folder, "dialogue", "ids.json"), json.dumps(IDS).encode())
        return folder

    def run_cmd(self, action, folder, **kw):
        args = argparse.Namespace(action=action, mod=folder, out=kw.get("out"), force=kw.get("force", False))
        cfg = config.Config(builds=tempfile.mkdtemp(prefix="mpm-builds-"), game_dir=kw.get("game_dir", ""))
        with redirect_stdout(io.StringIO()) as buf:
            code = dialogue_command.run(args, cfg)
        return code, buf.getvalue(), cfg

    def test_script_writes_the_recording_list(self):
        folder = self.a_mod()
        code, out, cfg = self.run_cmd("script", folder)
        self.assertEqual(code, 0, out)
        made = os.path.join(cfg.builds, os.path.basename(folder), "voice")
        self.assertTrue(os.path.isfile(os.path.join(made, "lines.csv")), out)
        self.assertIn("4 response(s) to record", out)
        self.assertIn("mpm voice", out)

    def test_script_says_whose_voice(self):
        text = GOOD.replace("then: stage 40\n", "then: stage 40\nvoice: ai\n").replace(
            "when: stage done 10", "voice: vanilla 0E0D45:Skyrim.esm\nwhen: stage done 10")
        code, out, _ = self.run_cmd("script", self.a_mod(text=text))
        self.assertEqual(code, 0, out)
        self.assertIn("1 response(s) for an actor to record, 2 for an AI voice", out)
        self.assertIn("1 line(s) play the game's own voice", out)

    def test_check_counts_the_voices(self):
        text = GOOD.replace("then: stage 40\n", "then: stage 40\nvoice: ai\n").replace(
            "when: stage done 10", "voice: vanilla 0E0D45:Skyrim.esm\nwhen: stage done 10")
        code, out, _ = self.run_cmd("check", self.a_mod(text=text))
        self.assertEqual(code, 0, out)
        self.assertIn("voices: 1 actor, 1 ai, 1 vanilla", out)
        self.assertIn("3 response(s) have no voice file yet", out)    # the vanilla line needs none

    def test_check_names_a_vanilla_line_the_speaker_cant_say(self):
        game = a_game()
        bad = GOOD.replace("when: stage done 10", "voice: vanilla 06D93B:Skyrim.esm\nwhen: stage done 10")
        code, out, _ = self.run_cmd("check", self.a_mod(text=bad), game_dir=game)
        self.assertEqual(code, 0, out)                     # a note: the game may be another language
        self.assertIn("note: luna.md:", out)
        self.assertIn("would be silent", out)
        good = GOOD.replace("when: stage done 10", "voice: vanilla 0E0CBA:Skyrim.esm\nwhen: stage done 10")
        code, out, _ = self.run_cmd("check", self.a_mod(text=good), game_dir=game)
        self.assertNotIn("silent", out)
        code, out, _ = self.run_cmd("check", self.a_mod(text=bad))      # no game_dir: nothing to look in
        self.assertNotIn("silent", out)

    def test_script_needs_the_ids(self):
        code, out, _ = self.run_cmd("script", self.a_mod(ids=False))
        self.assertEqual(code, 1, out)
        self.assertIn("dialogue build", out)

    def test_check_names_lines_without_voice(self):
        code, out, _ = self.run_cmd("check", self.a_mod())
        self.assertEqual(code, 0, out)
        self.assertIn("4 response(s) have no voice file yet", out)


if __name__ == "__main__":
    unittest.main()
