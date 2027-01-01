import math
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import bsa, config, mo2sync, nif, standing  # noqa: E402
from mpm.commands import measure  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

FLAT = (1, 0, 0, 0, 1, 0, 0, 0, 1)
QUARTER = (0, -1, 0, 1, 0, 0, 0, 0, 1)      # a quarter turn about Z


def box(x0, y0, z0, x1, y1, z1) -> list:
    """The triangles of a box."""
    p = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    return [tuple(p[i] for i in side) for side in nif.BOX_SIDES]


# --- small meshes, made here ------------------------------------------------------------------------------
def mesh_file(blocks: list, stream=100) -> bytes:
    types = list(dict.fromkeys(kind for kind, _ in blocks))
    out = b"Gamebryo File Format, Version 20.2.0.7\n" + struct.pack("<IBIII", 0x14020007, 1, 12, len(blocks), stream)
    out += b"\x01\x00" * 3 + struct.pack("<H", len(types))
    for kind in types:
        out += struct.pack("<I", len(kind)) + kind.encode()
    out += struct.pack(f"<{len(blocks)}H", *(types.index(kind) for kind, _ in blocks))
    out += struct.pack(f"<{len(blocks)}I", *(len(data) for _, data in blocks))
    return out + struct.pack("<III", 0, 0, 0) + b"".join(data for _, data in blocks)


def thing_block(move=(0, 0, 0), turn=FLAT, scale=1.0, flags=14) -> bytes:
    return struct.pack("<iIi", -1, 0, -1) + struct.pack("<I13f", flags, *move, *turn, scale) + struct.pack("<i", -1)


def node(children, **place) -> tuple:
    return "BSFadeNode", thing_block(**place) + struct.pack(f"<I{len(children)}iI", len(children), *children, 0)


def shape(triangles, shader=-1, **place) -> tuple:
    points = sorted({p for t in triangles for p in t})
    data = thing_block(**place) + struct.pack("<4f3i", 0, 0, 0, 1, -1, shader, -1)
    data += struct.pack("<QHHI", 4, len(triangles), len(points), 16 * len(points) + 6 * len(triangles))
    data += b"".join(struct.pack("<4f", *p, 0) for p in points)
    return "BSTriShape", data + b"".join(struct.pack("<3H", *(points.index(p) for p in t)) for t in triangles)


def ends(triangles) -> tuple:
    return tuple((round(min(p[i] for t in triangles for p in t), 2), round(max(p[i] for t in triangles for p in t), 2)) for i in range(3))


class ReadingAMesh(unittest.TestCase):
    def test_a_shape_stands_where_its_nodes_put_it(self):
        data = mesh_file([node([1]), node([2], move=(100, 0, 0), turn=QUARTER),
                          shape(box(0, 0, 0, 10, 2, 5), move=(0, 0, 7), scale=2.0)])
        self.assertEqual(ends(nif.triangles(data)), ((96, 100), (0, 20), (7, 17)))

    def test_the_outermost_node_gives_way_to_the_placed_thing(self):
        data = mesh_file([node([1], move=(100, 0, 0), turn=QUARTER, scale=3.0), shape(box(0, 0, 0, 10, 2, 5))])
        self.assertEqual(ends(nif.triangles(data)), ((0, 10), (0, 2), (0, 5)))

    def test_hidden_shapes_and_glows_are_left_out(self):
        data = mesh_file([node([1, 2, 3]), shape(box(0, 0, 0, 1, 1, 1)), shape(box(0, 0, -50, 1, 1, 1), flags=15),
                          shape(box(0, 0, -90, 1, 1, 1), shader=4), ("BSEffectShaderProperty", b"")])
        self.assertEqual(ends(nif.triangles(data)), ((0, 1),) * 3)

    def test_the_marker_of_a_seat_is_not_a_node(self):
        data = mesh_file([node([2]), ("BSFurnitureMarkerNode", b"\x00" * 20), shape(box(0, 0, 0, 1, 1, 1))])
        self.assertEqual(len(nif.triangles(data)), 12)

    def test_a_book_that_opens_is_its_collision_box(self):
        bent = shape(box(0, 0, 0, 1, 1, 1))
        empty = bent[0], bent[1][:len(thing_block()) + 28] + struct.pack("<QHHI", 4, 0, 0, 0)
        half = [c / nif.HAVOK for c in (9, 12, 2)]
        body = struct.pack("<i", 4) + b"\x00" * 48 + struct.pack("<8f", 0, 0, 1 / nif.HAVOK, 0, 0, 0, 0, 1)
        data = mesh_file([node([1]), empty, ("bhkCollisionObject", struct.pack("<iHi", 0, 0, 3)),
                          ("bhkRigidBodyT", body), ("bhkBoxShape", b"\x00" * 16 + struct.pack("<3f", *half))])
        self.assertEqual(ends(nif.triangles(data)), ((-9, 9), (-12, 12), (-1, 3)))

    def test_a_node_inside_itself_ends(self):
        self.assertEqual(len(nif.triangles(mesh_file([node([1]), node([1, 2]), shape(box(0, 0, 0, 1, 1, 1))]))), 12)

    def test_what_is_not_such_a_mesh_is_refused(self):
        good = mesh_file([node([1]), shape(box(0, 0, 0, 1, 1, 1))])
        for bad in (mesh_file([node([])], stream=83), good[:-20], b"no mesh at all", b""):
            with self.subTest(bad=bad[:12]), self.assertRaises(ValueError):
                nif.triangles(bad)


# --- things in a room -------------------------------------------------------------------------------------
FLOOR = standing.Mesh(box(-300, -300, -2, 300, 300, 0))
PILLAR = standing.Mesh(box(-30, -30, 0, 30, 30, 400))
TABLE = standing.Mesh(box(-30, -20, 0, 30, 20, 60))
LANTERN = standing.Mesh(box(-6, -6, 0, 6, 6, 30))
LAMP = standing.Mesh(box(-20, -20, -60, 20, 20, 300))


def thing(base, mesh, at, turns=(0, 0, 0), scale=1.0):
    return standing.Thing(f"{base}:x", "", base, at, turns, scale, mesh)


def said(*things) -> list:
    return [(f.kind, f.thing.base) for f in standing.check([thing("SLgFFloor", FLOOR, (0, 0, 0)), *things])]


class StandingInARoom(unittest.TestCase):
    def test_what_stands_right_is_not_named(self):
        self.assertEqual(said(thing("Table", TABLE, (0, 0, 0)), thing("Lantern", LANTERN, (5, 5, 60))), [])

    def test_a_lantern_above_the_real_top_floats_and_the_right_height_is_said(self):
        found = standing.check([thing("SLgFFloor", FLOOR, (0, 0, 0)), thing("Table", TABLE, (0, 0, 0)),
                                thing("Candle", LANTERN, (5, 5, 74.3))])
        self.assertEqual([(f.kind, round(f.amount, 1)) for f in found], [("floats", 14.3)])
        self.assertIn("above Table: it would stand at z 60.00", found[0].text)

    def test_two_floating_books_do_not_hold_each_other_up(self):
        self.assertEqual(said(thing("BookA", LANTERN, (0, 0, 9)), thing("BookB", LANTERN, (4, 0, 9))),
                         [("floats", "BookA"), ("floats", "BookB")])

    def test_a_turned_and_smaller_thing_is_measured_as_it_stands(self):
        lying = thing("Broom", LANTERN, (0, 0, 6), turns=(90, 0, 0))        # its side is 6 from its middle
        self.assertEqual(said(lying, thing("Small", LANTERN, (100, 0, 0), scale=0.5)), [])
        self.assertEqual(said(lying._replace(at=(0, 0, 16))), [("floats", "Broom")])

    def test_a_table_turned_by_a_quarter_holds_what_lies_over_it(self):
        table = thing("Table", TABLE, (0, 0, 0), turns=(0, 0, 90))
        self.assertEqual(said(table, thing("Cup", LANTERN, (0, 22, 60))), [])
        self.assertEqual(said(table, thing("Cup", LANTERN, (28, 0, 60))), [("floats", "Cup")])

    def test_a_broom_half_in_the_floor(self):
        self.assertEqual(said(thing("Broom", standing.Mesh(box(-3, -3, -60, 3, 3, 60)), (0, 0, 2))), [("sunk", "Broom")])
        self.assertEqual(said(thing("Stones", LANTERN, (0, 0, -5))), [])       # a little in is how things lie

    def test_what_reaches_out_over_its_support_stands(self):
        plinth = thing("Plinth", standing.Mesh(box(-10, -10, 0, 10, 10, 60)), (0, 0, 0))
        board = standing.Mesh(box(-30, -20, 0, 30, 20, 5))
        self.assertEqual(said(plinth, thing("Board", board, (0, 0, 60))), [])
        self.assertEqual(said(plinth, thing("Board", board, (0, 0, 70))), [("floats", "Board")])

    def test_a_candle_down_in_a_table_is_sunk_and_not_floating_over_the_floor(self):
        table = thing("Table", TABLE, (0, 0, 0))
        for z in (45, 40, 35):
            with self.subTest(z=z):
                self.assertEqual(said(table, thing("Candle", LANTERN, (0, 0, z))), [("sunk", "Candle")])
        below = thing("SLgFFloor2", FLOOR, (0, 0, -400))
        self.assertEqual(said(below, thing("Broom", standing.Mesh(box(-3, -3, -60, 3, 3, 60)), (0, 0, 2))), [("sunk", "Broom")])

    def test_nothing_under_it(self):
        self.assertEqual(said(thing("Broom", LANTERN, (900, 0, 0))), [("nothing under", "Broom")])

    def test_a_hanging_lamp_is_named_only_when_people_walk_into_it(self):
        self.assertEqual(said(thing("DweChandelier02On", LAMP, (0, 0, 102))), [("low", "DweChandelier02On")])
        self.assertEqual(said(thing("DweChandelier02On", LAMP, (0, 0, 260))), [])
        self.assertEqual(said(thing("DweChandelier02On", LAMP, (0, 0, 180)), thing("Table", TABLE, (0, 0, 0))), [])

    def test_a_table_half_in_a_pillar(self):
        pillar = thing("SLgFColumn", PILLAR, (0, 0, 0))
        self.assertEqual(said(pillar, thing("Table", TABLE, (45, 0, 0))), [("in the wall", "Table")])
        self.assertEqual(said(pillar, thing("Table", TABLE, (61, 0, 0))), [])

    def test_a_pillar_that_leans_is_looked_for_where_it_stands(self):
        pillar = thing("SLgFColumn", PILLAR, (200, 0, 0), turns=(5, 0, 0))
        self.assertEqual(said(pillar, thing("Table", TABLE, (245, 0, 0)), thing("Candle", LANTERN, (200, 3, 0))),
                         [("in the wall", "Candle"), ("in the wall", "Table")])
        self.assertEqual(said(pillar, thing("Table", TABLE, (0, 0, 0))), [])

    def test_a_candle_quite_inside_a_pillar(self):
        self.assertEqual(said(thing("SLgFColumn", PILLAR, (0, 0, 0)), thing("Candle", LANTERN, (5, 5, 0))), [("in the wall", "Candle")])


CELL = """FormKey: 000100:Ours.esp
EditorID: MyRoom
Temporary:
- MutagenObjectType: PlacedObject
  FormKey: 000101:Ours.esp
  EditorID: Lamp
  Base: 0000AA:Skyrim.esm
  Scale: 0.5
  Placement:
    Position: 10, 20, 30
    Rotation: 0, 0, 1.5707964
- MutagenObjectType: PlacedObject
  FormKey: 000102:Ours.esp
  MajorRecordFlagsRaw: 2048
  Base: 0000AA:Skyrim.esm
  Placement:
    Position: 1, 2, 3
"""


class TheCommand(unittest.TestCase):
    def test_reads_place_turn_and_size_and_leaves_out_what_starts_disabled(self):
        (form, name, base, at, turns, scale), = measure.references(CELL)
        self.assertEqual((form, name, base, at, scale), ("000101:Ours.esp", "Lamp", "0000AA:Skyrim.esm", (10, 20, 30), 0.5))
        self.assertTrue(math.isclose(turns[2], 90, abs_tol=0.001))

    def test_a_whole_run(self):
        with tempfile.TemporaryDirectory() as top:
            text = os.path.join(top, "repo", "my-mod", "source", "spriggit", "Ours.esp")
            write(os.path.join(text, "Cells", "0", "1", "MyRoom - 000100_Ours.esp", "RecordData.yaml"), f"""FormKey: 000100:Ours.esp
EditorID: MyRoom
Temporary:
- MutagenObjectType: PlacedObject
  FormKey: 000101:Ours.esp
  Base: 000001:Ours.esp
  Placement:
    Position: 0, 0, 0
- MutagenObjectType: PlacedObject
  FormKey: 000102:Ours.esp
  Base: 000002:Ours.esp
  Placement:
    Position: 0, 0, 14
- MutagenObjectType: PlacedObject
  FormKey: 000103:Ours.esp
  Base: 000003:Ours.esp
  Placement:
    Position: 0, 0, 14
- MutagenObjectType: PlacedObject
  FormKey: 000104:Ours.esp
  Base: 000004:Other.esp
  Placement:
    Position: 0, 0, 0
- MutagenObjectType: PlacedObject
  FormKey: 000105:Ours.esp
  Base: 000002:Ours.esp
""")
            write(os.path.join(text, "Cells", "0", "2", "GameRoom - 000200_Skyrim.esm", "RecordData.yaml"),
                  "FormKey: 000200:Skyrim.esm\nEditorID: GameRoom\n")
            vanilla = os.path.join(top, "builds", "vanilla-reference", "spriggit", "Skyrim.esm")
            for i, (name, file) in enumerate((("SLgFFloor", "floor"), ("Cup", "cup"), ("Lost", "lost")), 1):
                write(os.path.join(text, "Statics", f"{name} - 00000{i}_Ours.esp.yaml"),
                      f"FormKey: 00000{i}:Ours.esp\nEditorID: {name}\nModel:\n  File: Our\\{file}.nif\n")
            # one mesh loose in the mod, one in the game's archive, one nowhere
            own = os.path.join(top, "repo", "my-mod", "mod", "meshes", "our")
            os.makedirs(own)
            with open(os.path.join(own, "floor.nif"), "wb") as f:
                f.write(mesh_file([node([1]), shape(box(-300, -300, -20, 300, 300, 0))]))
            packed, data = os.path.join(top, "packed", "meshes", "our"), os.path.join(top, "game", "Data")
            os.makedirs(packed)
            os.makedirs(data)
            with open(os.path.join(packed, "cup.nif"), "wb") as f:
                f.write(mesh_file([node([1]), shape(box(-6, -6, 0, 6, 6, 30))]))
            bsa.pack(os.path.join(top, "packed"), os.path.join(data, "Skyrim - Meshes0.bsa"))
            settings = config.Config(mods_repo=os.path.join(top, "repo"), game_dir=os.path.join(top, "game"), builds=os.path.join(top, "builds"),
                                     mo2_instance=os.path.join(top, "MO2"))
            code, out = run_mpm(["measure", "my-mod"], settings)
            self.assertEqual((code, "the game's text isn't" in out), (2, True), out)
            write(os.path.join(vanilla, "RecordData.yaml"), "ModKey: Skyrim.esm\n")
            write(os.path.join(vanilla, "Statics", "Rock - 000300_Skyrim.esm.yaml"), "FormKey: 000300:Skyrim.esm\nEditorID: Rock\n")
            code, out = run_mpm(["measure", "my-mod"], settings)
            self.assertEqual(code, 1, out)
            self.assertIn("MyRoom: 2 things measured, 1 to look at", out)
            self.assertIn("14.0 above SLgFFloor: it would stand at z 0.00", out)
            self.assertIn("not measured: meshes\\our\\lost.nif", out)
            self.assertIn("things made from 000004:Other.esp", out)
            self.assertNotIn("GameRoom", out)
            # another mod in Mod Dev has a cup of its own: the game would show that one
            write(os.path.join(top, "MO2", "profiles", "Mod Dev", "modlist.txt"), "+Cups\n")
            write(os.path.join(top, "MO2", "profiles", "Mod Dev", "plugins.txt"), "")
            theirs = os.path.join(top, "MO2", "mods", "Cups", "meshes", "our")
            os.makedirs(theirs)
            with open(os.path.join(theirs, "cup.nif"), "wb") as f:
                f.write(mesh_file([node([1]), shape(box(-6, -6, -14, 6, 6, 30))]))
            code, out = run_mpm(["measure", "my-mod"], settings)
            self.assertEqual(code, 0, out)
            self.assertIn("1 of the meshes are another mod's in Mod Dev: Cups (1)", out)
            self.assertEqual(run_mpm(["measure", "my-mod", "--game-only"], settings)[0], 1)
            self.assertEqual(run_mpm(["measure", "my-mod", "--only", "chair"], settings)[0], 0)
            self.assertEqual(run_mpm(["measure", "my-mod", "--cell", "Elsewhere"], settings)[0], 2)
            self.assertEqual(run_mpm(["measure", "no-mod"], settings)[0], 2)


class TheMeshTheGameLoads(unittest.TestCase):
    """As MO2 and the game decide: a loose file beats an archive, a mod higher in MO2's list beats a lower one (modlist.txt has the
    strongest at the top), and of two archives the later plugin's wins."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = folder.name
        self.mo2 = mo2sync.Mo2(os.path.join(self.top, "MO2"))
        self.data = os.path.join(self.top, "Data")
        os.makedirs(self.data)

    def mesh(self, folder, name, high):
        os.makedirs(os.path.join(folder, "meshes"), exist_ok=True)
        with open(os.path.join(folder, "meshes", name + ".nif"), "wb") as f:
            f.write(mesh_file([node([1]), shape(box(0, 0, 0, 5, 5, high))]))

    def archive(self, path, name, high):
        packed = tempfile.mkdtemp(dir=self.top)
        self.mesh(packed, name, high)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        bsa.pack(packed, path, force=True)

    def high(self, name, own="", mods=None):
        meshes = measure.Meshes(self.data, own, mods if mods is not None else measure.mods_in_use(self.mo2))
        return meshes.get(name + ".nif").high[2], meshes.others

    def test_who_wins(self):
        self.archive(os.path.join(self.data, "Skyrim - Meshes0.bsa"), "cup", 1)
        profile = os.path.join(self.mo2.instance_dir, "profiles", "Mod Dev")
        write(os.path.join(profile, "modlist.txt"), "# written by MO2\n+Strong\n-Off\n+Weak\n+Gone\n")
        write(os.path.join(profile, "plugins.txt"), "*Early.esp\n*Late.esp\nNot on.esp\n")
        self.assertEqual(self.high("cup"), (1, {}))
        self.archive(os.path.join(self.mo2.mod_dir("Strong"), "Early.bsa"), "cup", 2)
        self.archive(os.path.join(self.mo2.mod_dir("Weak"), "Not on.bsa"), "cup", 9)
        self.assertEqual(self.high("cup"), (2, {"meshes\\cup.nif": "Strong"}))
        self.archive(os.path.join(self.mo2.mod_dir("Weak"), "Late.bsa"), "cup", 3)
        self.assertEqual(self.high("cup")[0], 3)
        self.mesh(self.mo2.mod_dir("Off"), "cup", 9)
        self.mesh(self.mo2.mod_dir("Weak"), "cup", 4)
        self.assertEqual(self.high("cup"), (4, {"meshes\\cup.nif": "Weak"}))
        self.mesh(self.mo2.mod_dir("Strong"), "cup", 5)
        self.assertEqual(self.high("cup")[0], 5)
        self.mesh(self.mo2.overwrite, "cup", 6)
        self.assertEqual(self.high("cup")[0], 6)
        self.mesh(os.path.join(self.top, "ours"), "cup", 7)
        self.assertEqual(self.high("cup", os.path.join(self.top, "ours")), (7, {}))
        self.assertEqual(self.high("cup", mods=((), ())), (1, {}))

    def test_the_mods_own_copy_in_mo2_isnt_looked_at(self):
        profile, own = os.path.join(self.mo2.instance_dir, "profiles", "Mod Dev"), os.path.join(self.top, "ours")
        write(os.path.join(profile, "modlist.txt"), "+[WIP] Ours\n")
        write(os.path.join(profile, "plugins.txt"), "*Ours.esp\n")
        for folder in (own, self.mo2.mod_dir("[WIP] Ours")):
            write(os.path.join(folder, "Ours.esp"), "")
        self.assertEqual(measure.mods_in_use(self.mo2, own), ([], []))

    def test_without_mo2(self):
        self.assertEqual(measure.mods_in_use(self.mo2), ([], []))


if __name__ == "__main__":
    unittest.main()
