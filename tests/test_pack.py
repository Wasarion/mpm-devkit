"""mpm pack: a mod's loose files into one Skyrim SE archive (BSA, version 105), read back to check.
The name hash is the one the game finds files by: it's checked against hashes stored in the game's
own archives (two below; the whole of seven vanilla archives, ~130,000 names, matched on 5 Dec)."""
import argparse
import io
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import bsa, config  # noqa: E402
from mpm.commands import pack as pack_command  # noqa: E402
from helpers import write, plugin  # noqa: E402


class Hash(unittest.TestCase):
    def test_as_stored_in_the_game_archives(self):
        # from Skyrim - Meshes0.bsa: a folder record and a file record
        self.assertEqual(bsa.name_hash("meshes\\dungeons\\nordic\\levers\\pullchainanim", folder=True),
                         0x281E966D2B696D)
        self.assertEqual(bsa.name_hash("norpullchainanim01.nif"), 0x507ECAE76E12B031)

    def test_case_and_slashes_dont_matter(self):
        self.assertEqual(bsa.name_hash("Meshes/Dungeons/Nordic/Levers/PullChainAnim", folder=True),
                         bsa.name_hash("meshes\\dungeons\\nordic\\levers\\pullchainanim", folder=True))


def a_mod():
    mod = os.path.join(tempfile.mkdtemp(prefix="mpm-packmod-"), "mod")
    write(os.path.join(mod, "Test Moth.esp"), plugin())
    write(os.path.join(mod, "meshes", "MothPriest", "Moth.nif"), b"nif data" * 50)
    write(os.path.join(mod, "textures", "MothPriest", "moth.dds"), b"DDS " + b"\x01" * 300)
    write(os.path.join(mod, "textures", "MothPriest", "moth_n.dds"), b"DDS " + b"\x02" * 200)
    write(os.path.join(mod, "Scripts", "MPM_Moth.pex"), b"\xfa\x57\xc0\xde" + b"\x00" * 40)
    write(os.path.join(mod, "SKSE", "Plugins", "x.dll"), b"MZ")      # can't be in an archive
    write(os.path.join(mod, "readme.txt"), b"read me")                # at the top: stays loose
    write(os.path.join(mod, "meta.ini"), b"[General]")                 # MO2's own
    return mod


def raw_index(path):
    """(archive flags, file flags, [(folder hash, folder offset, [file hashes])], names block length)."""
    with open(path, "rb") as f:
        data = f.read()
    version, offset, flags, nfold, nfile, ldir, lfile, fileflags = struct.unpack_from("<8I", data, 4)
    folders, pos = [], offset + nfold * 24
    for i in range(nfold):
        fh, count, _unk, foff = struct.unpack_from("<QIIQ", data, offset + i * 24)
        self_off = pos
        pos += 1 + data[pos]
        hashes = [struct.unpack_from("<Q", data, pos + 16 * k)[0] for k in range(count)]
        pos += 16 * count
        folders.append((fh, foff, hashes, self_off))
    return version, flags, fileflags, folders, lfile


class Pack(unittest.TestCase):
    def test_pack_and_read_back(self):
        mod = a_mod()
        out = os.path.join(tempfile.mkdtemp(prefix="mpm-packout-"), "Test Moth.bsa")
        packed, loose = bsa.pack(mod, out)
        self.assertEqual(sorted(packed), ["meshes\\mothpriest\\moth.nif", "scripts\\mpm_moth.pex",
                                          "textures\\mothpriest\\moth.dds", "textures\\mothpriest\\moth_n.dds"])
        self.assertEqual(sorted(loose), ["SKSE/Plugins/x.dll", "Test Moth.esp", "readme.txt"])
        entries = {e.path: e for e in bsa.read_index(out)}
        self.assertEqual(sorted(entries), sorted(packed))
        with open(os.path.join(mod, "textures", "MothPriest", "moth.dds"), "rb") as f:
            self.assertEqual(bsa.read_file(out, entries["textures\\mothpriest\\moth.dds"]), f.read())

    def test_the_index_is_what_the_game_expects(self):
        out = os.path.join(tempfile.mkdtemp(prefix="mpm-packout-"), "Test Moth.bsa")
        bsa.pack(a_mod(), out)
        version, flags, fileflags, folders, lfile = raw_index(out)
        self.assertEqual(version, 105)
        self.assertEqual(flags, 0x3)                     # folder and file names, not compressed
        self.assertEqual(fileflags, 0x1 | 0x2 | 0x100)   # meshes, textures, misc (scripts)
        fhashes = [f[0] for f in folders]
        self.assertEqual(fhashes, sorted(fhashes))
        self.assertIn(bsa.name_hash("textures\\mothpriest", folder=True), fhashes)
        for fh, foff, hashes, self_off in folders:
            self.assertEqual(hashes, sorted(hashes))
            self.assertEqual(foff, self_off + lfile)     # each folder points at its block, plus the names length

    def test_refuses_to_overwrite(self):
        out = os.path.join(tempfile.mkdtemp(prefix="mpm-packout-"), "Test Moth.bsa")
        write(out, b"old")
        with self.assertRaises(FileExistsError):
            bsa.pack(a_mod(), out)
        bsa.pack(a_mod(), out, force=True)
        self.assertTrue(bsa.read_index(out))

    def test_a_name_the_game_cant_hold(self):
        mod = a_mod()
        write(os.path.join(mod, "textures", "MothPriest", "мотылёк.dds"), b"DDS ")
        with self.assertRaises(ValueError):
            bsa.pack(mod, os.path.join(tempfile.mkdtemp(), "x.bsa"))


class Command(unittest.TestCase):
    def run_pack(self, folder, **kw):
        args = argparse.Namespace(mod=folder, out=kw.get("out"), force=kw.get("force", False))
        cfg = config.Config(builds=tempfile.mkdtemp(prefix="mpm-builds-"))
        with redirect_stdout(io.StringIO()) as buf:
            code = pack_command.run(args, cfg)
        return code, buf.getvalue(), cfg

    def test_named_after_the_plugin(self):
        mod = a_mod()
        code, out, cfg = self.run_pack(os.path.dirname(mod))
        self.assertEqual(code, 0, out)
        made = os.path.join(cfg.builds, os.path.basename(os.path.dirname(mod)), "pack", "Test Moth.bsa")
        self.assertTrue(os.path.isfile(made), out)
        self.assertIn("4 file(s)", out)
        self.assertIn("Test Moth.esp", out)            # says what stays loose
        self.assertIn("read back", out.lower())

    def test_no_plugin_no_archive(self):
        folder = tempfile.mkdtemp(prefix="mpm-packmod-")
        write(os.path.join(folder, "mod", "textures", "a.dds"), b"DDS ")
        code, out, _ = self.run_pack(folder)
        self.assertEqual(code, 2)
        self.assertIn("plugin", out)


if __name__ == "__main__":
    unittest.main()
