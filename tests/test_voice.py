import io
import json
import os
import stat
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import cli, config, voice  # noqa: E402
from helpers import write, fake_tools_run_on_windows  # noqa: E402


def setUpModule():
    fake_tools_run_on_windows()


# Stand-ins for the Creation Kit's tools. Each one logs its arguments and the folder it ran in.
FAKE = {
    "ffmpeg.exe": r'''
import shutil, sys
args = sys.argv[1:]
shutil.copyfile(args[args.index("-i") + 1], args[-1])
''',
    "LipGenerator.exe": r'''
import os, sys
wav, text = sys.argv[1], sys.argv[2]
open(os.path.splitext(wav)[0] + ".lip", "wb").write(b"LIP:" + text.encode())
open("tmp16khz.wav", "wb").write(b"scratch")   # the real tool leaves this in its working folder
''',
    "xWMAEncode.exe": r'''
import sys
args = [a for a in sys.argv[1:]]
if args[0] == "-b": args = args[2:]
open(args[1], "wb").write(b"RIFF" + open(args[0], "rb").read())
''',
}


def fake_game():
    game = tempfile.mkdtemp(prefix="mpm-game-")
    folder = os.path.join(game, "Tools", "LipGen", "LipGenerator")
    log = os.path.join(game, "calls.jsonl")
    for name, body in FAKE.items():
        path = os.path.join(folder, name)
        write(path, "#!" + sys.executable + "\nimport json, os, sys\n"
                    f"open({log!r}, 'a').write(json.dumps([os.path.basename(sys.argv[0]), os.getcwd(), sys.argv[1:]]) + '\\n')\n"
                    + body)
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return game


def calls(game):
    with open(os.path.join(game, "calls.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def recordings(lines=None):
    """A folder with lines.csv and the recorded wavs."""
    src = tempfile.mkdtemp(prefix="mpm-voice-")
    lines = lines or [("FemaleNord", "MPFollower_Greet_00000801_1", "The lamps still burn.")]
    rows = ["voicetype,file,text"] + [f'{v},{f},"{t}"' for v, f, t in lines]
    write(os.path.join(src, "lines.csv"), "\n".join(rows) + "\n")
    for v, f, _ in lines:
        write(os.path.join(src, v, f + ".wav"), b"WAVEDATA-" + f.encode())
    return src


class Fuz(unittest.TestCase):
    def test_pack_matches_the_game_layout(self):
        data = voice.fuz_pack(b"LIPDATA", b"RIFFxwm")
        self.assertEqual(data[:4], b"FUZE")
        self.assertEqual(struct.unpack_from("<II", data, 4), (1, 7))
        self.assertEqual(data[12:], b"LIPDATARIFFxwm")

    def test_unpack_is_the_reverse(self):
        self.assertEqual(voice.fuz_unpack(voice.fuz_pack(b"L" * 5, b"X" * 9)), (b"L" * 5, b"X" * 9))

    def test_unpack_rejects_other_files(self):
        with self.assertRaises(ValueError):
            voice.fuz_unpack(b"RIFF" + b"\0" * 20)


class Lines(unittest.TestCase):
    def test_reads_the_csv(self):
        lines = voice.read_lines(os.path.join(recordings(), "lines.csv"))
        self.assertEqual(lines, [voice.Line("FemaleNord", "MPFollower_Greet_00000801_1", "The lamps still burn.")])

    def test_excel_style_csv_with_bom(self):
        src = tempfile.mkdtemp()
        write(os.path.join(src, "lines.csv"), "\ufeffvoicetype,file,text\nMaleNord,A_1,Hello.\n")
        self.assertEqual(voice.read_lines(os.path.join(src, "lines.csv"))[0].voicetype, "MaleNord")

    def test_rejects_paths_in_names(self):
        src = tempfile.mkdtemp()
        write(os.path.join(src, "lines.csv"), "voicetype,file,text\nMaleNord,..\\evil,Hi.\n")
        with self.assertRaises(ValueError):
            voice.read_lines(os.path.join(src, "lines.csv"))

    def test_a_line_without_words_is_left_out_and_the_rest_read(self):
        src, wordless = tempfile.mkdtemp(), []
        write(os.path.join(src, "lines.csv"), "voicetype,file,text\nMaleOrc,MPM_MQ_UlpiusGo_000000F1_1,\nMaleNord,B_1,After.\n")
        lines = voice.read_lines(os.path.join(src, "lines.csv"), wordless)
        self.assertEqual([x.file for x in lines], ["B_1"])
        self.assertEqual(wordless, ["MPM_MQ_UlpiusGo_000000F1_1"])

    def test_rejects_duplicates(self):
        src = tempfile.mkdtemp()
        write(os.path.join(src, "lines.csv"), "voicetype,file,text\nMaleNord,A_1,Hi.\nMaleNord,A_1,Again.\n")
        with self.assertRaises(ValueError):
            voice.read_lines(os.path.join(src, "lines.csv"))

    def test_rejects_missing_columns(self):
        src = tempfile.mkdtemp()
        write(os.path.join(src, "lines.csv"), "file,text\nA_1,Hi.\n")
        with self.assertRaises(ValueError):
            voice.read_lines(os.path.join(src, "lines.csv"))


class Make(unittest.TestCase):
    def setUp(self):
        self.game, self.src, self.mod = fake_game(), recordings(), tempfile.mkdtemp(prefix="mpm-mod-")

    def make(self, **kw):
        lines = voice.read_lines(os.path.join(self.src, "lines.csv"))
        return voice.make(lines, self.src, self.mod, "Moth Priest - Follower.esp", self.game, **kw)

    def test_builds_the_fuz_where_the_game_looks(self):
        made = self.make()
        target = os.path.join(self.mod, "Sound", "Voice", "Moth Priest - Follower.esp", "FemaleNord",
                              "MPFollower_Greet_00000801_1.fuz")
        self.assertEqual(made, [target])
        with open(target, "rb") as f:
            lip, xwm = voice.fuz_unpack(f.read())
        self.assertEqual(lip, b"LIP:The lamps still burn.")
        self.assertTrue(xwm.startswith(b"RIFFWAVEDATA-"))

    def test_tools_run_in_a_scratch_folder_never_the_mod(self):
        self.make()
        folders = {cwd for _, cwd, _ in calls(self.game)}
        self.assertEqual(len(folders), 1)
        scratch = folders.pop()
        self.assertNotIn(os.path.realpath(self.mod), os.path.realpath(scratch))
        self.assertNotIn(os.path.realpath(self.src), os.path.realpath(scratch))
        self.assertFalse(os.path.exists(scratch))      # cleaned up afterwards

    def test_audio_is_made_mono_44khz_16bit_first(self):
        self.make()
        ffmpeg = [args for name, _, args in calls(self.game) if name == "ffmpeg.exe"][0]
        for flag, value in (("-ac", "1"), ("-ar", "44100"), ("-sample_fmt", "s16")):
            self.assertEqual(ffmpeg[ffmpeg.index(flag) + 1], value)

    def test_bitrate_and_language_are_passed(self):
        self.make(bitrate=32000, language="German")
        xwma = [args for name, _, args in calls(self.game) if name == "xWMAEncode.exe"][0]
        self.assertEqual(xwma[:2], ["-b", "32000"])
        lipgen = [args for name, _, args in calls(self.game) if name == "LipGenerator.exe"][0]
        self.assertIn("-Language:German", lipgen)

    def test_wav_and_lip_can_be_kept_for_the_creation_kit(self):
        self.make(keep_wav_lip=True)
        folder = os.path.join(self.mod, "Sound", "Voice", "Moth Priest - Follower.esp", "FemaleNord")
        self.assertEqual(sorted(os.listdir(folder)),
                         ["MPFollower_Greet_00000801_1.fuz", "MPFollower_Greet_00000801_1.lip", "MPFollower_Greet_00000801_1.wav"])

    def test_never_overwrites_without_force(self):
        self.make()
        with self.assertRaises(FileExistsError):
            self.make()
        self.make(force=True)

    def test_missing_recording_is_reported_before_anything_runs(self):
        os.remove(os.path.join(self.src, "FemaleNord", "MPFollower_Greet_00000801_1.wav"))
        with self.assertRaises(FileNotFoundError):
            self.make()
        self.assertFalse(os.path.exists(os.path.join(self.game, "calls.jsonl")))

    def test_missing_tool(self):
        os.remove(os.path.join(self.game, "Tools", "LipGen", "LipGenerator", "LipGenerator.exe"))
        with self.assertRaises(FileNotFoundError):
            self.make()

    def test_plugin_name_must_be_a_plugin(self):
        lines = voice.read_lines(os.path.join(self.src, "lines.csv"))
        with self.assertRaises(ValueError):
            voice.make(lines, self.src, self.mod, "Follower", self.game)


class Command(unittest.TestCase):
    def test_cli(self):
        game, src, mod = fake_game(), recordings(), tempfile.mkdtemp()
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=config.Config(game_dir=game)), redirect_stdout(buf):
            code = cli.main(["voice", src, "--plugin", "Moth Priest - Follower.esp", "--out", mod])
        self.assertEqual(code, 0, buf.getvalue())
        self.assertIn("1 voice file", buf.getvalue())

    def test_cli_goes_past_a_line_without_words(self):
        """G2: `mpm voice` stopped at MPM_MQ_UlpiusGo_000000F1_1, so nothing after it was made."""
        game, mod = fake_game(), tempfile.mkdtemp()
        src = recordings([("MaleOrc", "MPM_MQ_UlpiusGo_000000F1_1", ""), ("MaleArgonian", "MPM_MQ_Que_MPM_MQ_ScoutsSong_000002D5_1", "The song?")])
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=config.Config(game_dir=game)), redirect_stdout(buf):
            code = cli.main(["voice", src, "--plugin", "Moth Priest - Main Quest.esp", "--out", mod])
        self.assertEqual(code, 0, buf.getvalue())
        self.assertIn("left out MPM_MQ_UlpiusGo_000000F1_1: no words", buf.getvalue())
        self.assertIn("1 voice file", buf.getvalue())

    def missing(self, src, mod, game, *more, backups=""):
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=config.Config(game_dir=game, backups=backups or tempfile.mkdtemp())), \
                redirect_stdout(buf):
            code = cli.main(["voice", src, "--plugin", "A.esp", "--out", mod, "--missing", *more])
        self.assertEqual(code, 0, buf.getvalue())
        return buf.getvalue()

    def test_missing_makes_only_what_isnt_there_and_needs_no_force(self):
        game, mod = fake_game(), tempfile.mkdtemp()
        src = recordings([("MaleNord", "A_1", "One."), ("MaleNord", "B_1", "Two.")])
        folder = os.path.join(mod, "Sound", "Voice", "A.esp", "MaleNord")
        write(os.path.join(folder, "A_1.fuz"), b"there already")
        os.remove(os.path.join(src, "MaleNord", "A_1.wav"))         # not needed any more
        said = self.missing(src, mod, game)
        self.assertIn("1 voice file(s)", said)
        self.assertIn("1 already there", said)
        with open(os.path.join(folder, "A_1.fuz"), "rb") as f:
            self.assertEqual(f.read(), b"there already")
        self.assertTrue(os.path.isfile(os.path.join(folder, "B_1.fuz")))
        self.assertIn("0 voice file(s)", self.missing(src, mod, game))

    def test_missing_makes_a_file_again_when_its_recording_is_another_one(self):
        """A stand-in spoken again because its words changed, or a real recording in its place."""
        game, mod = fake_game(), tempfile.mkdtemp()
        src = recordings([("MaleNord", "A_1", "One.")])
        self.missing(src, mod, game)
        fuz = os.path.join(mod, "Sound", "Voice", "A.esp", "MaleNord", "A_1.fuz")
        wav = os.path.join(src, "MaleNord", "A_1.wav")
        for date in (1, 4 * 10 ** 9):               # Explorer keeps a file's date: a real recording may be the older one
            write(wav, b"real %d" % date)
            os.utime(wav, (date, date))
            self.assertIn("1 voice file(s)", self.missing(src, mod, game))
            with open(fuz, "rb") as f:
                self.assertIn(b"real %d" % date, f.read())
            self.assertIn("0 voice file(s)", self.missing(src, mod, game))

    def test_what_missing_replaces_is_kept(self):
        game, mod, kept = fake_game(), tempfile.mkdtemp(), tempfile.mkdtemp()
        src = recordings([("MaleNord", "A_1", "One.")])
        fuz = os.path.join(mod, "Sound", "Voice", "A.esp", "MaleNord", "A_1.fuz")
        write(fuz, b"made by hand")
        os.utime(fuz, (1, 1))
        self.assertIn(kept, self.missing(src, mod, game, backups=kept))
        found = [os.path.join(p, n) for p, _, names in os.walk(kept) for n in names]
        self.assertEqual(len(found), 1)
        with open(found[0], "rb") as f:
            self.assertEqual(f.read(), b"made by hand")

    def test_cli_without_game(self):
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=config.Config()), redirect_stdout(buf):
            code = cli.main(["voice", recordings(), "--plugin", "A.esp", "--out", tempfile.mkdtemp()])
        self.assertEqual(code, 2)      # a missing setting is a refusal: nothing was done
        self.assertIn("Refused:", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
