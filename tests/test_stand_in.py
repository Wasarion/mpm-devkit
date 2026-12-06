"""mpm dialogue stand-in: every line not recorded yet, spoken by Windows' own voice, so a quest is heard
and tested before anyone records it. Plan step 13.

Windows' speech (System.Speech, through PowerShell) and ffmpeg are fakes here, except in RealSpeech,
which runs on Windows when a voice is installed.
"""
import argparse
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import wave
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, dialogue_state, dialogue_voice, programs, stand_in, voice  # noqa: E402
from mpm.commands import dialogue as dialogue_command  # noqa: E402
from helpers import write  # noqa: E402
from test_dialogue import GOOD  # noqa: E402
from test_dialogue_voice import IDS, PLUGIN  # noqa: E402

ZIRA = ("Microsoft Zira Desktop", "Female")
DAVID = ("Microsoft David Desktop", "Male")


def line(voice_type="FemaleNord", file="MPM_Q_Topic_00000801_1", text="Hello there."):
    return dialogue_voice.VoiceLine("Luna", voice_type, file, text, "", "MPM_Q_Topic", "", "q.md:3")


class FakeSpeech:
    """Stands in for Windows' speech: writes a small .wav per job, with the voices it 'has'."""

    def __init__(self, voices=(ZIRA,)):
        self.voices = voices
        self.jobs = []

    def __call__(self, jobs):
        out = []
        for job in jobs:
            self.jobs.append(job)
            name, gender = next((v for v in self.voices if v[1] == job["gender"]), self.voices[0])
            write(job["wav"], b"RIFF" + job["text"].encode())
            out.append({"voice": name, "gender": gender})
        return out


class FakeFfmpeg:
    def __init__(self):
        self.commands = []

    def __call__(self, cmd):
        self.commands.append(cmd)
        with open(cmd[cmd.index("-i") + 1], "rb") as f:
            data = f.read()
        write(cmd[-1], data + b" (lower)")
        return 0, ""


def read(path):
    with open(path, "rb") as f:
        return f.read()


class Gender(unittest.TestCase):
    def test_from_the_voice_type(self):
        self.assertEqual(stand_in.gender("MaleNord"), "Male")
        self.assertEqual(stand_in.gender("MaleYoungEager"), "Male")
        self.assertEqual(stand_in.gender("FemaleOrc"), "Female")
        self.assertEqual(stand_in.gender("CrDragonVoice"), "NotSet")     # Windows picks its own voice


class Make(unittest.TestCase):
    def setUp(self):
        self.rec = tempfile.mkdtemp(prefix="mpm-recordings-")
        self.speech, self.ffmpeg = FakeSpeech(), FakeFfmpeg()

    def make(self, lines, ffmpeg="ffmpeg.exe", force=False):
        return stand_in.make(lines, self.rec, ffmpeg=ffmpeg, force=force, speech=self.speech, run=self.ffmpeg)

    def test_a_wav_where_mpm_voice_looks_for_the_recording(self):
        x = line()
        made = self.make([x])
        wav = os.path.join(self.rec, "FemaleNord", x.file + ".wav")
        self.assertEqual([m.path for m in made], [wav])
        self.assertEqual(read(wav), b"RIFFHello there.")
        self.assertEqual(self.speech.jobs[0]["text"], "Hello there.")
        self.assertEqual(self.speech.jobs[0]["gender"], "Female")
        self.assertEqual(self.ffmpeg.commands, [])                 # a woman's voice for a woman: as it is

    def test_the_list_of_stand_ins(self):
        x = line()
        self.make([x])
        with open(os.path.join(self.rec, stand_in.MADE), encoding="utf-8") as f:
            made = json.load(f)
        entry = made["FemaleNord/" + x.file]
        self.assertEqual(entry["text"], "Hello there.")
        self.assertEqual(entry["voice"], ZIRA[0])
        self.assertFalse(entry["lowered"])
        self.assertEqual(entry["sha256"], hashlib.sha256(b"RIFFHello there.").hexdigest())
        self.assertTrue(stand_in.is_stand_in(self.rec, "FemaleNord", x.file))
        self.assertFalse(stand_in.is_stand_in(self.rec, "FemaleNord", "Other_00000802_1"))

    def test_a_man_with_only_a_womans_voice_is_lowered(self):
        x = line("MaleNord")
        [m] = self.make([x])
        self.assertTrue(m.lowered)
        [cmd] = self.ffmpeg.commands
        self.assertEqual(cmd[0], "ffmpeg.exe")
        self.assertIn(stand_in.LOWER_FILTER, cmd)
        self.assertEqual(cmd[-1], os.path.join(self.rec, "MaleNord", x.file + ".wav"))
        self.assertEqual(read(m.path), b"RIFFHello there. (lower)")
        self.assertTrue(stand_in.is_stand_in(self.rec, "MaleNord", x.file))   # the hash is of the lowered file

    def test_a_man_with_a_mans_voice_is_not_lowered(self):
        self.speech = FakeSpeech(voices=(ZIRA, DAVID))
        [m] = self.make([line("MaleNord")])
        self.assertFalse(m.lowered)
        self.assertEqual(m.voice, DAVID[0])
        self.assertEqual(self.ffmpeg.commands, [])

    def test_without_ffmpeg_a_man_keeps_the_womans_voice(self):
        [m] = self.make([line("MaleNord")], ffmpeg="")
        self.assertFalse(m.lowered)
        self.assertEqual(self.ffmpeg.commands, [])

    def test_never_a_real_recording(self):
        x = line()
        wav = os.path.join(self.rec, "FemaleNord", x.file + ".wav")
        write(wav, b"RIFF my own voice")
        self.assertEqual(self.make([x], force=True), [])
        self.assertEqual(read(wav), b"RIFF my own voice")
        self.assertEqual(self.speech.jobs, [])

    def test_a_recording_over_a_stand_in_is_a_recording(self):
        x = line()
        self.make([x])
        wav = os.path.join(self.rec, "FemaleNord", x.file + ".wav")
        write(wav, b"RIFF recorded after all")                 # recorded over the stand-in
        self.assertFalse(stand_in.is_stand_in(self.rec, "FemaleNord", x.file))
        self.assertEqual(self.make([x], force=True), [])
        self.assertEqual(read(wav), b"RIFF recorded after all")

    def test_made_once_then_kept(self):
        x = line()
        self.make([x])
        self.assertEqual(self.make([x]), [])
        self.assertEqual(len(self.speech.jobs), 1)

    def test_a_changed_line_is_spoken_again(self):
        self.make([line(text="Hello there.")])
        [m] = self.make([line(text="Hello again.")])
        self.assertEqual(read(m.path), b"RIFFHello again.")

    def test_force_speaks_every_stand_in_again(self):
        x = line()
        self.make([x])
        self.assertEqual(len(self.make([x], force=True)), 1)
        self.assertEqual(len(self.speech.jobs), 2)

    def test_the_state_of_each_line(self):
        a, b, c = line(file="A_00000801_1"), line(file="B_00000802_1"), line(file="C_00000803_1")
        self.make([a])
        write(os.path.join(self.rec, "FemaleNord", b.file + ".wav"), b"RIFF mine")
        self.assertEqual([stand_in.state(self.rec, x) for x in (a, b, c)], ["stand-in", "recorded", "none"])
        self.assertEqual(stand_in.state(self.rec, line(file="A_00000801_1", text="Changed.")), "old stand-in")


class Script(unittest.TestCase):
    def test_the_powershell_lines(self):
        text = stand_in.script("C:\\x\\jobs.json", "C:\\it's\\results.json")
        self.assertIn("System.Speech", text)
        self.assertIn("SelectVoiceByHints", text)
        self.assertIn("SetOutputToWaveFile", text)
        self.assertIn("'C:\\x\\jobs.json'", text)
        self.assertIn("'C:\\it''s\\results.json'", text)     # a quote in a path is doubled
        self.assertNotIn(".Play", text)                     # nothing is played aloud

    def test_speak_runs_powershell_once_for_all_lines(self):
        seen, work = [], tempfile.mkdtemp()

        def fake_run(cmd):
            seen.append(cmd)
            with open(os.path.join(work, "jobs.json"), encoding="utf-8") as f:
                jobs = json.load(f)
            with open(os.path.join(work, "results.json"), "w", encoding="utf-8-sig") as f:   # as PowerShell writes it
                json.dump([{"voice": ZIRA[0], "gender": ZIRA[1]} for _ in jobs], f)
            return 0, ""
        jobs = [{"text": "One.", "gender": "Female", "wav": os.path.join(work, "1.wav")},
                {"text": "Two.", "gender": "Male", "wav": os.path.join(work, "2.wav")}]
        with mock.patch.object(stand_in, "run_program", side_effect=fake_run):
            said = stand_in.speak(jobs, folder=work)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "powershell")
        self.assertIn("-EncodedCommand", seen[0])
        self.assertEqual(said, [{"voice": ZIRA[0], "gender": "Female"}] * 2)

    def test_speak_says_when_windows_speech_fails(self):
        with mock.patch.object(stand_in, "run_program", return_value=(1, "No voice installed")):
            with self.assertRaisesRegex(stand_in.Failed, "No voice installed"):
                stand_in.speak([{"text": "One.", "gender": "Female", "wav": "x.wav"}])


@unittest.skipUnless(os.name == "nt", "Windows only")
class RealSpeech(unittest.TestCase):
    """Windows' own speech, for real: one short line into a .wav (nothing is played)."""

    def test_a_real_wav(self):
        code, said = programs.run_without_window(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer)"
             ".GetInstalledVoices().Count"])
        if code != 0 or not said.strip().isdigit() or int(said.strip()) == 0:
            self.skipTest("no Windows voice installed")
        wav = os.path.join(tempfile.mkdtemp(), "line.wav")
        [result] = stand_in.speak([{"text": "The lamp is lit.", "gender": "Female", "wav": wav}])
        self.assertTrue(result["voice"])
        with wave.open(wav) as w:
            self.assertEqual((w.getnchannels(), w.getframerate(), w.getsampwidth()), (1, 44100, 2))
            self.assertGreater(w.getnframes() / w.getframerate(), 0.5)


class Command(unittest.TestCase):
    def a_mod(self):
        folder = tempfile.mkdtemp(prefix="mpm-dlgmod-")
        write(os.path.join(folder, "mod", PLUGIN), b"TES4")
        write(os.path.join(folder, "dialogue", "luna.md"), GOOD.encode())
        write(os.path.join(folder, "dialogue", "ids.json"), json.dumps(IDS).encode())
        return folder

    def run_cmd(self, folder, cfg, force=False):
        args = argparse.Namespace(action="stand-in", mod=folder, out=None, force=force)
        with redirect_stdout(io.StringIO()) as buf, \
                mock.patch.object(stand_in, "speak", FakeSpeech()), \
                mock.patch.object(stand_in, "run_program", FakeFfmpeg()):
            code = dialogue_command.run(args, cfg)
        return code, buf.getvalue()

    def test_speaks_every_line_and_writes_the_list(self):
        folder = self.a_mod()
        cfg = config.Config(builds=tempfile.mkdtemp(prefix="mpm-builds-"))
        code, out = self.run_cmd(folder, cfg)
        self.assertEqual(code, 0, out)
        rec = os.path.join(cfg.builds, os.path.basename(folder), "voice")
        lines = voice.read_lines(os.path.join(rec, "lines.csv"))           # what mpm voice reads
        self.assertEqual(len(lines), 4)
        for x in lines:
            self.assertTrue(os.path.isfile(os.path.join(rec, x.voicetype, x.file + ".wav")), x.file)
        self.assertIn("4 stand-in(s) made", out)
        self.assertIn("mpm voice", out)

    def test_again_makes_nothing_new(self):
        folder = self.a_mod()
        cfg = config.Config(builds=tempfile.mkdtemp(prefix="mpm-builds-"))
        self.run_cmd(folder, cfg)
        code, out = self.run_cmd(folder, cfg)
        self.assertEqual(code, 0, out)
        self.assertIn("0 stand-in(s) made", out)
        self.assertIn("4 kept", out)

    def test_a_recorded_line_is_kept_and_named(self):
        folder = self.a_mod()
        cfg = config.Config(builds=tempfile.mkdtemp(prefix="mpm-builds-"))
        rec = os.path.join(cfg.builds, os.path.basename(folder), "voice")
        write(os.path.join(rec, "FemaleOrc", "MPM_MQ_Que_MPM_MQ_ShelurHe_0000080B_1.wav"), b"RIFF Shelur")
        code, out = self.run_cmd(folder, cfg)
        self.assertEqual(code, 0, out)
        self.assertIn("3 stand-in(s) made", out)
        self.assertIn("1 recorded", out)

    def test_needs_the_ids(self):
        folder = self.a_mod()
        os.remove(os.path.join(folder, "dialogue", "ids.json"))
        code, out = self.run_cmd(folder, config.Config(builds=tempfile.mkdtemp()))
        self.assertEqual(code, 1, out)
        self.assertIn("dialogue build", out)


class Studio(unittest.TestCase):
    def test_a_voice_file_made_from_a_stand_in(self):
        repo, builds = tempfile.mkdtemp(prefix="mpm-mods-"), tempfile.mkdtemp(prefix="mpm-builds-")
        mod = os.path.join(repo, "main-quest")
        write(os.path.join(mod, "mod", PLUGIN), b"TES4")
        write(os.path.join(mod, "dialogue", "luna.md"), GOOD.encode())
        write(os.path.join(mod, "dialogue", "ids.json"), json.dumps(IDS).encode())
        lines, _ = dialogue_voice.voice_lines([dialogue_command.dialogue.parse(GOOD, "luna.md")[0]], IDS)
        rec = os.path.join(builds, "main-quest", "voice")
        stand_in.make(lines[:2], rec, speech=FakeSpeech())          # two stand-ins
        write(os.path.join(rec, lines[2].voice_type, lines[2].file + ".wav"), b"RIFF recorded")
        for x in lines[:3]:                                         # and mpm voice made their .fuz
            write(os.path.join(mod, "mod", dialogue_voice.game_path(PLUGIN, x)), b"FUZE")
        d = dialogue_state.mod_dialogue(repo, "main-quest", builds)
        states = [r["voice"] for t in d["topics"] for x in t["lines"] for r in x["responses"]]
        self.assertEqual(states, ["stand-in", "stand-in", "have", "missing"])
        self.assertEqual(d["counts"]["voiced"], 3)
        self.assertEqual(d["counts"]["stand_ins"], 2)


if __name__ == "__main__":
    unittest.main()
