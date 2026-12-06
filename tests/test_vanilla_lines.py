"""mpm dialogue vanilla: find a line of the game's own by its words, to use as 'voice: vanilla <form key>'.
The lines' text is read from the master (its INFO records) and, for a localized master like Skyrim.esm, its
strings file (strings\\skyrim_english.ilstrings in Skyrim - Interface.bsa)."""
import argparse
import io
import os
import struct
import sys
import tempfile
import unittest
import zlib
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, vanilla_lines  # noqa: E402
from mpm.commands import dialogue as dialogue_command  # noqa: E402
from helpers import bsa, record, subrecord, write  # noqa: E402

LOCALIZED = 0x80


def z(text: str) -> bytes:
    return text.encode("cp1252") + b"\0"


def topic_group(dial_id: int, body: bytes) -> bytes:
    """A topic's children group (group type 7), which holds its lines (INFO)."""
    return b"GRUP" + struct.pack("<IIiHHI", 24 + len(body), dial_id, 7, 0, 0, 0) + body


def top_group(label: bytes, body: bytes) -> bytes:
    return b"GRUP" + struct.pack("<I", 24 + len(body)) + label + struct.pack("<iHHI", 0, 0, 0, 0) + body


def info(formid: int, *texts, flags=0, compress=False) -> bytes:
    """A line (INFO) with one response per text. A text is a str (inline) or an int (a string ID)."""
    body = b""
    for t in texts:
        body += subrecord(b"TRDT", b"\0" * 24)
        body += subrecord(b"NAM1", struct.pack("<I", t) if isinstance(t, int) else z(t))
        body += subrecord(b"NAM2", b"\0")
    if compress:
        body = struct.pack("<I", len(body)) + zlib.compress(body)
        flags |= 0x40000
    return record(b"INFO", formid, body, flags)


def master(lines, localized=False, masters=()) -> bytes:
    """A master with one topic (MPM_TestTopic, 0x100) holding the given INFO records."""
    head = subrecord(b"HEDR", struct.pack("<fiI", 1.7, 1, 0x800))
    for m in masters:
        head += subrecord(b"MAST", z(m)) + subrecord(b"DATA", b"\0" * 8)
    top = record(b"TES4", 0, head, 0x1 | (LOCALIZED if localized else 0))
    me = len(masters) << 24
    dial = record(b"DIAL", me | 0x100, subrecord(b"EDID", z("MPM_TestTopic")))
    other = top_group(b"MISC", record(b"MISC", me | 0x200))
    # voice types (VTYP): their editor IDs are how the voice folders are named, in proper case
    vtyp = top_group(b"VTYP", b"".join(record(b"VTYP", me | (0x300 + n), subrecord(b"EDID", z(name)))
                                       for n, name in enumerate(["FemaleYoungEager", "MaleGuard"])))
    return top + other + vtyp + top_group(b"DIAL", dial + topic_group(me | 0x100, b"".join(lines)))


def ilstrings(strings: dict) -> bytes:
    """An .ilstrings file: count, data size, (id, offset) pairs, then each string as length + text + NUL."""
    directory, data = b"", b""
    for sid, text in strings.items():
        directory += struct.pack("<II", sid, len(data))
        raw = z(text)
        data += struct.pack("<I", len(raw)) + raw
    return struct.pack("<II", len(strings), len(data)) + directory + data


class Read(unittest.TestCase):
    def test_lines_with_their_text(self):
        data = master([info(0x0E0CBA, "Okay. Just this once."),
                       info(0x0E0CBB, "Fine.", "But don't ask again.", compress=True),
                       info(0x0E0CBC, "Gone.", flags=0x20)])          # deleted: not offered
        lines = vanilla_lines.read_lines(data, "Skyrim.esm")
        self.assertEqual([(x.form_key, x.topic, x.texts) for x in lines],
                         [("0E0CBA:Skyrim.esm", "MPM_TestTopic", ["Okay. Just this once."]),
                          ("0E0CBB:Skyrim.esm", "MPM_TestTopic", ["Fine.", "But don't ask again."])])

    def test_a_localized_master_reads_its_strings(self):
        data = master([info(0x0E0CBA, 7), info(0x0E0CBB, 9)], localized=True)
        lines = vanilla_lines.read_lines(data, "Skyrim.esm", strings={7: "Okay. Just this once.", 9: "Never."})
        self.assertEqual([x.texts for x in lines], [["Okay. Just this once."], ["Never."]])

    def test_a_dlcs_own_lines_and_not_its_overrides(self):
        # Dawnguard.esm has Skyrim.esm as its master: its own records start 01, 00 is a change to Skyrim.esm's
        data = master([info(0x01004321, "A Dawnguard line."), info(0x00012345, "Changed vanilla line.")],
                      masters=["Skyrim.esm", "Update.esm"][:1])
        lines = vanilla_lines.read_lines(data, "Dawnguard.esm")
        self.assertEqual([x.form_key for x in lines], ["004321:Dawnguard.esm"])

    def test_voice_type_names(self):
        self.assertEqual(vanilla_lines.voice_type_names(master([])),
                         {"femaleyoungeager": "FemaleYoungEager", "maleguard": "MaleGuard"})

    def test_ilstrings(self):
        self.assertEqual(vanilla_lines.read_strings(ilstrings({7: "Okay.", 9: "Never."})), {7: "Okay.", 9: "Never."})

    def test_strings_found_in_the_games_archives_or_loose(self):
        game = tempfile.mkdtemp(prefix="mpm-game-")
        data_dir = os.path.join(game, "Data")
        write(os.path.join(data_dir, "Skyrim - Interface.bsa"),
              bsa({"strings\\skyrim_english.ilstrings": ilstrings({7: "From the archive."})}))
        self.assertEqual(vanilla_lines.strings_for(data_dir, "Skyrim.esm"), {7: "From the archive."})
        write(os.path.join(data_dir, "Strings", "Skyrim_English.ILSTRINGS"), ilstrings({7: "Loose wins."}))
        self.assertEqual(vanilla_lines.strings_for(data_dir, "Skyrim.esm"), {7: "Loose wins."})
        self.assertIsNone(vanilla_lines.strings_for(data_dir, "Dawnguard.esm"))


class Search(unittest.TestCase):
    LINES = [vanilla_lines.VanillaLine("0E0CBA:Skyrim.esm", "T", ["Okay. Just this once."]),
             vanilla_lines.VanillaLine("0E0CBB:Skyrim.esm", "T", ["Fine.", "Just once more, then."]),
             vanilla_lines.VanillaLine("0E0CBC:Skyrim.esm", "T", ["Never."])]

    def test_every_word_in_any_order_any_case(self):
        self.assertEqual([x.form_key for x in vanilla_lines.search(self.LINES, "just ONCE")],
                         ["0E0CBA:Skyrim.esm", "0E0CBB:Skyrim.esm"])
        self.assertEqual([x.form_key for x in vanilla_lines.search(self.LINES, "this once, just!")],
                         ["0E0CBA:Skyrim.esm"])
        self.assertEqual(vanilla_lines.search(self.LINES, "dragon"), [])


class Command(unittest.TestCase):
    def a_game(self):
        game = tempfile.mkdtemp(prefix="mpm-game-")
        data_dir = os.path.join(game, "Data")
        write(os.path.join(data_dir, "Skyrim.esm"),
              master([info(0x0E0CBA, 7), info(0x0E0CBB, 9), info(0x0E0CBD, 11)], localized=True))
        write(os.path.join(data_dir, "Skyrim - Interface.bsa"), bsa({"strings\\skyrim_english.ilstrings": ilstrings(
            {7: "Okay. Just this once.", 9: "Just once more.", 11: "Just this once, for you."})}))
        voices = "sound\\voice\\skyrim.esm\\"
        write(os.path.join(data_dir, "Skyrim - Voices_en0.bsa"), bsa({
            voices + "femaleyoungeager\\dialoguege_x_000e0cba_1.fuz": b"FUZE",
            voices + "maleguard\\dialoguege_x_000e0cba_1.fuz": b"FUZE",
            voices + "maleguard\\dialoguege_x_000e0cbb_1.fuz": b"FUZE"}))
        return game

    def run_cmd(self, game, words, **kw):
        args = argparse.Namespace(action="vanilla", words=words, voice_type=kw.get("voice_type"),
                                  master=kw.get("master", "Skyrim.esm"), limit=kw.get("limit", 20))
        cfg = config.Config(game_dir=game, builds=tempfile.mkdtemp(prefix="mpm-builds-"))
        with redirect_stdout(io.StringIO()) as buf:
            code = dialogue_command.run(args, cfg)
        return code, buf.getvalue()

    def test_finds_lines_with_the_voice_types_that_say_them(self):
        code, out = self.run_cmd(self.a_game(), "just this once")
        self.assertEqual(code, 0, out)
        self.assertIn("0E0CBA:Skyrim.esm", out)
        self.assertIn("Okay. Just this once.", out)
        self.assertIn("FemaleYoungEager", out)        # the voice type, as the folder names it (lower case there)
        self.assertIn("MaleGuard", out)
        self.assertIn("voice: vanilla 0E0CBA:Skyrim.esm", out)
        self.assertNotIn("0E0CBB", out)              # "Just once more." hasn't "this"
        self.assertIn("0E0CBD:Skyrim.esm", out)      # found, but no voice file at all: said so
        self.assertIn("no voice file", out)

    def test_only_lines_a_voice_type_says(self):
        code, out = self.run_cmd(self.a_game(), "just", voice_type="MaleGuard")
        self.assertEqual(code, 0, out)
        self.assertIn("0E0CBA", out)
        self.assertIn("0E0CBB", out)
        self.assertNotIn("0E0CBD", out)

    def test_nothing_found(self):
        code, out = self.run_cmd(self.a_game(), "dragon")
        self.assertEqual(code, 1, out)
        self.assertIn("No line", out)

    def test_needs_the_game(self):
        code, out = self.run_cmd("", "just")
        self.assertEqual(code, 2, out)
        self.assertIn("game_dir", out)

    def test_a_long_list_is_cut(self):
        code, out = self.run_cmd(self.a_game(), "just", limit=1)
        self.assertEqual(code, 0, out)
        self.assertIn("more", out)                   # "... and 2 more: add words, or --voice-type"


if __name__ == "__main__":
    unittest.main()
