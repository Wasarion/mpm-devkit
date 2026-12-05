"""Started with pyw (or the Moth window shortcut) there's no console: what the kit prints goes
nowhere. When a command refuses, fails or crashes then, the kit shows why in a message box."""
import os
import io
import sys
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import no_console  # noqa: E402


class Shown:
    def __init__(self):
        self.boxes = []

    def __call__(self, title, text):
        self.boxes.append((title, text))


def a_command(code=0, text="", error=None):
    def main(argv):
        print(text)
        if error:
            raise error
        return code
    return main


class WithoutConsole(unittest.TestCase):
    def run_it(self, main, argv=("corner",)):
        shown = Shown()
        code = no_console.run(main, list(argv), show=shown, console=False)
        return code, shown.boxes

    def test_all_well_shows_nothing(self):
        code, boxes = self.run_it(a_command(0, "mpm corner is open"))
        self.assertEqual((code, boxes), (0, []))

    def test_a_refusal_is_shown(self):
        code, [(title, text)] = self.run_it(a_command(2, "Refused: port 8472 is taken"))
        self.assertEqual(code, 2)
        self.assertIn("mpm corner", title)
        self.assertIn("Refused: port 8472 is taken", text)

    def test_a_crash_is_shown_with_its_error(self):
        code, [(title, text)] = self.run_it(a_command(text="Starting", error=ValueError("bad corner.json")))
        self.assertEqual(code, 1)
        self.assertIn("ValueError: bad corner.json", text)
        self.assertIn("Starting", text)

    def test_wrong_words_are_shown(self):
        # argparse prints to stderr and stops with SystemExit(2)
        def main(argv):
            print("usage: mpm corner [--where ...]", file=sys.stderr)
            raise SystemExit(2)
        code, [(title, text)] = self.run_it(main, ["corner", "--wher"])
        self.assertEqual(code, 2)
        self.assertIn("usage: mpm corner", text)

    def test_a_long_output_keeps_its_end(self):
        code, [(title, text)] = self.run_it(a_command(1, "\n".join(f"line {n}" for n in range(200)) + "\nRefused: why"))
        self.assertIn("Refused: why", text)
        self.assertLessEqual(len(text.splitlines()), no_console.MOST_LINES + 2)

    def test_with_a_console_it_only_runs(self):
        shown = Shown()
        with redirect_stdout(io.StringIO()):
            code = no_console.run(a_command(2, "Refused"), ["corner"], show=shown, console=True)
        self.assertEqual((code, shown.boxes), (2, []))


if __name__ == "__main__":
    unittest.main()
