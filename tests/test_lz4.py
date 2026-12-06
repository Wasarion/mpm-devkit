"""mpm/lz4.py: unpacking LZ4 frames, as compressed files in Skyrim SE archives (BSA) are stored.

The compressed samples are made by helpers.lz4_block / lz4_frame, a small compressor written for these
tests from the format description; one sample is written out by hand, byte by byte.
"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import lz4  # noqa: E402
from helpers import lz4_block, lz4_frame  # noqa: E402

TEXT = b"The moth priest walks the dark road, and the lamp book shows the way. " * 40
NOISE = random.Random(71).randbytes(3000)     # bytes that don't repeat: nearly all literals


class HandWritten(unittest.TestCase):
    def test_a_block_written_out_by_hand(self):
        block = bytes([0x14]) + b"a" + bytes([1, 0])     # 1 literal "a", then 4 + 4 bytes from 1 back
        block += bytes([0x50]) + b"hello"                # the last sequence: 5 literals
        frame = lz4_frame(b"", stored=True)[:7] + len(block).to_bytes(4, "little") + block + bytes(4)
        self.assertEqual(lz4.frame_decompress(frame), b"a" * 9 + b"hello")

    def test_a_match_from_before_the_start_is_refused(self):
        block = bytes([0x10]) + b"a" + bytes([5, 0])     # 5 back, but only 1 byte is out
        frame = lz4_frame(b"", stored=True)[:7] + len(block).to_bytes(4, "little") + block + bytes(4)
        with self.assertRaisesRegex(ValueError, "bad match offset"):
            lz4.frame_decompress(frame)

    def test_not_a_frame(self):
        with self.assertRaisesRegex(ValueError, "not an LZ4 frame"):
            lz4.frame_decompress(b"BSA\0 something else")


class RoundTrip(unittest.TestCase):
    def check(self, data, **frame):
        packed = lz4_frame(data, **frame)
        self.assertEqual(lz4.frame_decompress(packed), data)
        return packed

    def test_text_comes_back_and_was_really_smaller(self):
        packed = self.check(TEXT)
        self.assertLess(len(packed), len(TEXT) // 5)

    def test_a_match_that_overlaps_itself(self):
        # "ab" then one match 2 bytes back, ~2000 long: it copies what it is writing, and its length
        # needs many extra bytes of 255
        data = b"ab" * 1000
        self.assertLess(len(lz4_block(data)), 20)
        self.check(data)

    def test_long_literals(self):
        # 15 or more literals need extra length bytes; 3000 need several bytes of 255
        self.check(NOISE)
        self.check(NOISE[:15])
        self.check(NOISE[:15 + 255])

    def test_literals_and_matches_mixed(self):
        self.check(NOISE[:100] + TEXT + NOISE[100:400] + TEXT[:500])

    def test_several_blocks(self):
        data = (TEXT + NOISE) * 20                       # about 120 KB: two 64 KB blocks
        self.assertGreater(len(data), 0x10000)
        self.check(data)
        self.check(data, block_size=1000)                # 120 small blocks

    def test_stored_blocks(self):
        self.check(NOISE, stored=True)

    def test_short_and_empty(self):
        for data in (b"", b"x", b"abcd", b"aaaaaaaaaaaaaaaa"):
            self.check(data)


class Limits(unittest.TestCase):
    def test_limit_gives_just_the_start(self):
        packed = lz4_frame(TEXT)
        self.assertEqual(lz4.frame_decompress(packed, limit=10), TEXT[:10])
        self.assertEqual(lz4.frame_decompress(packed, limit=1000), TEXT[:1000])

    def test_limit_with_only_the_start_of_the_frame(self):
        # a reader that wants a file's first bytes reads only the first part of it
        data = NOISE + TEXT
        packed = lz4_frame(data)
        self.assertEqual(lz4.frame_decompress(packed[:500], limit=100), data[:100])

    def test_too_little_of_the_frame_for_the_limit(self):
        packed = lz4_frame(NOISE)
        with self.assertRaisesRegex(ValueError, "truncated"):
            lz4.frame_decompress(packed[:50], limit=1000)

    def test_expect_stops_a_file_that_unpacks_to_more(self):
        packed = lz4_frame(TEXT)
        self.assertEqual(lz4.frame_decompress(packed, expect=len(TEXT)), TEXT)
        with self.assertRaisesRegex(ValueError, "more than the expected"):
            lz4.frame_decompress(packed, expect=len(TEXT) - 1)

    def test_expect_with_stored_blocks(self):
        packed = lz4_frame(NOISE, stored=True)
        with self.assertRaisesRegex(ValueError, "more than the expected"):
            lz4.frame_decompress(packed, expect=100)

    def test_a_cut_frame_is_refused(self):
        packed = lz4_frame(TEXT)
        for cut in (len(packed) - 3, len(packed) // 2, 9):
            with self.subTest(cut=cut), self.assertRaises(ValueError):
                lz4.frame_decompress(packed[:cut])


if __name__ == "__main__":
    unittest.main()
