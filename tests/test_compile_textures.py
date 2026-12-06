"""mpm compile (Papyrus .psc -> .pex with the CK's compiler) and mpm textures (PNG -> DDS with texconv).
The programs themselves are stood in for: these tests check what the kit asks them to do and what
it does with what they make."""
import io
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import cli, config, papyrus, pex, texconv  # noqa: E402
from helpers import write  # noqa: E402


def wstr(text):
    raw = text.encode("cp1252")
    return struct.pack(">H", len(raw)) + raw


def a_pex(source, user="SomeUser", machine="SOME-PC"):
    """A compiled script's start, as the CK's compiler writes it, then the rest of the script."""
    return (struct.pack(">IBBHQ", pex.MAGIC, 3, 2, 1, 1700000000) + wstr(source) + wstr(user) + wstr(machine)
            + b"REST-OF-THE-SCRIPT")


def a_game():
    """A game folder with the compiler, the game's script sources and the flags file."""
    game = tempfile.mkdtemp(prefix="mpm-game-")
    write(os.path.join(game, "Papyrus Compiler", "PapyrusCompiler.exe"), b"")
    write(os.path.join(game, "Data", "Source", "Scripts", "Quest.psc"), "Scriptname Quest\n")
    write(os.path.join(game, "Data", "Source", "Scripts", papyrus.FLAGS), "flags\n")
    return game


class Clean(unittest.TestCase):
    def test_names_and_paths_go_and_the_rest_stays(self):
        data = a_pex(r"C:\Users\someone\Mods\source\scripts\MPM_Test.psc")
        cleaned = papyrus.clean(data)
        info = pex.read(cleaned)
        self.assertEqual(info.source, "MPM_Test.psc")
        self.assertEqual((info.user, info.machine), ("anonymous", "anonymous"))
        self.assertEqual(pex.problems(info), [])
        self.assertTrue(cleaned.endswith(b"REST-OF-THE-SCRIPT"))
        self.assertEqual(cleaned[:16], data[:16])

    def test_not_a_script(self):
        with self.assertRaises(ValueError):
            papyrus.clean(b"nope")


class Compile(unittest.TestCase):
    def setUp(self):
        self.game = a_game()
        self.src = tempfile.mkdtemp(prefix="mpm-src-")
        write(os.path.join(self.src, "MPM_A.psc"), "Scriptname MPM_A\n")
        write(os.path.join(self.src, "MPM_B.psc"), "Scriptname MPM_B\n")
        self.out = os.path.join(tempfile.mkdtemp(prefix="mpm-out-"), "Scripts")
        self.cfg = config.Config(game_dir=self.game)
        self.calls = []

    def fake_compiler(self, cmd):
        """Writes a .pex with the full path inside for each script it's given, as the real one does."""
        self.calls.append(cmd)
        out = next(a for a in cmd if a.startswith("-o=")).split("=", 1)[1].strip('"')
        names = [os.path.join(self.src, n) for n in sorted(os.listdir(self.src))] if "-all" in cmd else [cmd[1]]
        for path in names:
            name = os.path.splitext(os.path.basename(path))[0]
            write(os.path.join(out, name + ".pex"), a_pex(os.path.join(self.src, name + ".psc")))
        return 0, "Compilation succeeded."

    def test_a_folder(self):
        made = papyrus.compile_scripts(self.cfg, [self.src], self.out, run=self.fake_compiler)
        self.assertEqual(sorted(os.path.basename(p) for p in made), ["MPM_A.pex", "MPM_B.pex"])
        [cmd] = self.calls
        self.assertTrue(cmd[0].endswith("PapyrusCompiler.exe"))
        self.assertIn("-all", cmd)
        flags = next(a for a in cmd if a.startswith("-f="))
        self.assertTrue(flags.endswith(papyrus.FLAGS))
        imports = next(a for a in cmd if a.startswith("-i=")).split("=", 1)[1].split(";")
        self.assertEqual(imports[0], self.src)                           # our scripts first
        self.assertIn(os.path.join(self.game, "Data", "Source", "Scripts"), imports)
        for path in made:                                                # cleaned
            with open(path, "rb") as f:
                self.assertEqual(pex.problems(pex.read(f.read())), [])

    def test_one_file(self):
        made = papyrus.compile_scripts(self.cfg, [os.path.join(self.src, "MPM_A.psc")], self.out, run=self.fake_compiler)
        self.assertEqual([os.path.basename(p) for p in made], ["MPM_A.pex"])
        self.assertNotIn("-all", self.calls[0])

    def test_more_import_folders_from_the_settings(self):
        extra = tempfile.mkdtemp(prefix="skse-src-")
        self.cfg.papyrus_imports = [extra]
        papyrus.compile_scripts(self.cfg, [self.src], self.out, run=self.fake_compiler)
        imports = next(a for a in self.calls[0] if a.startswith("-i=")).split("=", 1)[1].split(";")
        self.assertIn(extra, imports)

    def test_a_failed_compile(self):
        def failing(cmd):
            return 1, "MPM_A.psc(3,1): variable Foo is undefined"
        with self.assertRaises(papyrus.Failed) as e:
            papyrus.compile_scripts(self.cfg, [self.src], self.out, run=failing)
        self.assertIn("Foo is undefined", str(e.exception))

    def test_refuses_to_replace_without_force(self):
        write(os.path.join(self.out, "MPM_A.pex"), b"old")
        with self.assertRaises(papyrus.Refused) as e:
            papyrus.compile_scripts(self.cfg, [self.src], self.out, run=self.fake_compiler)
        self.assertIn("--force", str(e.exception))
        self.assertEqual(self.calls, [])
        papyrus.compile_scripts(self.cfg, [self.src], self.out, force=True, run=self.fake_compiler)

    def test_no_compiler(self):
        with self.assertRaises(papyrus.Refused) as e:
            papyrus.compile_scripts(config.Config(game_dir=""), [self.src], self.out, run=self.fake_compiler)
        self.assertIn("papyrus_compiler", str(e.exception))

    def test_the_compiler_from_the_settings(self):
        own = os.path.join(tempfile.mkdtemp(), "PapyrusCompiler.exe")
        write(own, b"")
        self.cfg.papyrus_compiler = own
        papyrus.compile_scripts(self.cfg, [self.src], self.out, run=self.fake_compiler)
        self.assertEqual(self.calls[0][0], own)

    def test_no_scripts(self):
        empty = tempfile.mkdtemp()
        with self.assertRaises(papyrus.Refused):
            papyrus.compile_scripts(self.cfg, [empty], self.out, run=self.fake_compiler)


class Textures(unittest.TestCase):
    def setUp(self):
        self.tools = tempfile.mkdtemp(prefix="xedit-")
        self.xedit = os.path.join(self.tools, "SSEEdit.exe")
        write(self.xedit, b"")
        write(os.path.join(self.tools, "Edit Scripts", "Texconvx64.exe"), b"")
        self.src = tempfile.mkdtemp(prefix="mpm-png-")
        self.pngs = [os.path.join(self.src, n) for n in ("tablet_d.png", "tablet_n.png")]
        for p in self.pngs:
            write(p, b"\x89PNG")
        self.out = tempfile.mkdtemp(prefix="mpm-dds-")
        self.cfg = config.Config(xedit=self.xedit)
        self.calls = []

    def fake_texconv(self, cmd):
        self.calls.append(cmd)
        out = cmd[cmd.index("-o") + 1]
        for path in cmd[cmd.index("-y") + 1:]:
            write(os.path.join(out, os.path.splitext(os.path.basename(path))[0] + ".dds"), b"DDS ")
        return 0, "writing done"

    def test_found_next_to_xedit_and_run_with_mipmaps(self):
        made = texconv.convert(self.cfg, self.pngs, self.out, "BC7_UNORM", run=self.fake_texconv)
        self.assertEqual([os.path.basename(p) for p in made], ["tablet_d.dds", "tablet_n.dds"])
        [cmd] = self.calls
        self.assertTrue(cmd[0].endswith("Texconvx64.exe"))
        self.assertEqual(cmd[cmd.index("-f") + 1], "BC7_UNORM")
        self.assertEqual(cmd[cmd.index("-m") + 1], "0")             # all mipmaps

    def test_the_setting_wins(self):
        own = os.path.join(tempfile.mkdtemp(), "texconv.exe")
        write(own, b"")
        self.cfg.texconv = own
        texconv.convert(self.cfg, self.pngs, self.out, "BC1_UNORM", run=self.fake_texconv)
        self.assertEqual(self.calls[0][0], own)

    def test_a_format_it_doesnt_know(self):
        with self.assertRaises(texconv.Refused):
            texconv.convert(self.cfg, self.pngs, self.out, "BC7_UNORM_SRGB", run=self.fake_texconv)

    def test_refuses_to_replace_without_force(self):
        write(os.path.join(self.out, "tablet_d.dds"), b"old")
        with self.assertRaises(texconv.Refused):
            texconv.convert(self.cfg, self.pngs, self.out, "BC7_UNORM", run=self.fake_texconv)
        self.assertEqual(self.calls, [])

    def test_a_picture_it_didnt_make(self):
        def lazy(cmd):
            return 0, "done"
        with self.assertRaises(texconv.Failed) as e:
            texconv.convert(self.cfg, self.pngs, self.out, "BC7_UNORM", run=lazy)
        self.assertIn("tablet_d.dds", str(e.exception))

    def test_no_texconv(self):
        with self.assertRaises(texconv.Refused) as e:
            texconv.convert(config.Config(), self.pngs, self.out, "BC7_UNORM", run=self.fake_texconv)
        self.assertIn("texconv", str(e.exception))


class Settings(unittest.TestCase):
    def test_read_from_the_local_file(self):
        path = os.path.join(tempfile.mkdtemp(), "mpm.local.json")
        write(path, '{"papyrus_compiler": "X:\\\\CK\\\\PapyrusCompiler.exe", "papyrus_imports": ["X:\\\\SKSE", ""],'
                    ' "texconv": "X:\\\\Tools\\\\texconv.exe"}')
        cfg = config.load(path, env={})
        self.assertEqual(cfg.papyrus_compiler, "X:\\CK\\PapyrusCompiler.exe")
        self.assertEqual(cfg.papyrus_imports, ["X:\\SKSE"])
        self.assertEqual(cfg.texconv, "X:\\Tools\\texconv.exe")


class Commands(unittest.TestCase):
    def run_cli(self, *argv, cfg):
        buf = io.StringIO()
        with mock.patch.object(config, "load", return_value=cfg), redirect_stdout(buf):
            code = cli.main(list(argv))
        return code, buf.getvalue()

    def test_compile_command(self):
        game, src, out = a_game(), tempfile.mkdtemp(), tempfile.mkdtemp()
        write(os.path.join(src, "MPM_A.psc"), "Scriptname MPM_A\n")

        def fake(cmd):
            write(os.path.join(out, "MPM_A.pex"), a_pex(os.path.join(src, "MPM_A.psc")))
            return 0, "ok"
        with mock.patch.object(papyrus, "run_program", side_effect=fake):
            code, text = self.run_cli("compile", src, "--out", out, cfg=config.Config(game_dir=game))
        self.assertEqual(code, 0, text)
        self.assertIn("MPM_A.pex", text)

    def test_compile_refused(self):
        code, text = self.run_cli("compile", tempfile.mkdtemp(), "--out", tempfile.mkdtemp(), cfg=config.Config())
        self.assertEqual(code, 2, text)
        self.assertIn("Refused", text)

    def test_textures_command(self):
        tools = tempfile.mkdtemp()
        write(os.path.join(tools, "texconv.exe"), b"")
        png = os.path.join(tempfile.mkdtemp(), "glow_g.png")
        write(png, b"\x89PNG")
        out = tempfile.mkdtemp()

        def fake(cmd):
            write(os.path.join(out, "glow_g.dds"), b"DDS ")
            return 0, "ok"
        with mock.patch.object(texconv, "run_program", side_effect=fake):
            code, text = self.run_cli("textures", png, "--out", out, "--format", "BC1_UNORM",
                                      cfg=config.Config(texconv=os.path.join(tools, "texconv.exe")))
        self.assertEqual(code, 0, text)
        self.assertIn("glow_g.dds", text)

    def test_doctor_finds_them(self):
        game = a_game()
        write(os.path.join(game, "SkyrimSE.exe"), b"x")     # doctor checks it's the game's folder first
        code, text = self.run_cli("doctor", cfg=config.Config(game_dir=game))
        self.assertIn("ok       Papyrus compiler:", text)
        self.assertIn("ok       The game's script sources:", text)
        self.assertIn("MISSING  texconv:", text)


if __name__ == "__main__":
    unittest.main()
