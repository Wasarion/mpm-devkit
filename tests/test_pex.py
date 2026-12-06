import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import pex  # noqa: E402
from helpers import pex as make_pex  # noqa: E402


class PexHeader(unittest.TestCase):
    def test_reads_the_three_names(self):
        info = pex.read(make_pex("MyScript.psc", "someone", "SOME-PC"))
        self.assertEqual((info.source, info.user, info.machine), ("MyScript.psc", "someone", "SOME-PC"))

    def test_clean_script_has_no_problems(self):
        self.assertEqual(pex.problems(pex.read(make_pex("MyScript.psc"))), [])

    def test_anonymous_placeholder_is_clean(self):
        # Moth Priest's compile_papyrus writes "anonymous" in place of the names
        self.assertEqual(pex.problems(pex.read(make_pex("MyScript.psc", "anonymous", "anonymous"))), [])

    def test_user_and_machine_are_reported(self):
        found = pex.problems(pex.read(make_pex("MyScript.psc", "someone", "SOME-PC")))
        self.assertEqual(len(found), 2)

    def test_absolute_source_path_is_reported(self):
        found = pex.problems(pex.read(make_pex(r"X:\Mods\Source\MyScript.psc")))
        self.assertEqual(len(found), 1)
        self.assertIn("full path", found[0])

    def test_not_a_script(self):
        with self.assertRaises(ValueError):
            pex.read(b"\0" * 40)


if __name__ == "__main__":
    unittest.main()
