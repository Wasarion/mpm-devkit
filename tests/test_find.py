import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, mo2sync, records  # noqa: E402
from helpers import git, run_mpm, write  # noqa: E402

NPC = """FormKey: 01412E:Skyrim.esm
VersionControl: 79128
EditorID: DockMan
Version2: 1
SkyrimMajorRecordFlags:
- Compressed
Factions:
- Faction: 0267E3:Skyrim.esm
  Fluff: 0x000000
Voice: 013AEE:Skyrim.esm
Name:
  TargetLanguage: English
  Values:
  - Language: German
    String: Hafenmann
  - Language: English
    String: Man of the Docks
FaceMorph:
  NoseLongVsShort: 0.5
Height: 1
"""
VOICE = "FormKey: 013AEE:Skyrim.esm\nEditorID: MaleDocks\n"
LINE = """FormKey: 000E3D:Skyrim.esm
Responses:
- ResponseNumber: 1
  Text:
    TargetLanguage: English
    Values:
    - Language: English
      String: 'It''s cold by the water.'
    - Language: French
      String: Froid
Conditions:
- MutagenObjectType: ConditionFloat
  Data:
    Object: 01412E:Skyrim.esm
"""
WORLD = """FormKey: 00003C:Skyrim.esm
EditorID: Tamriel
TopCell:
  FormKey: 000D74:Skyrim.esm
  Persistent:
  - MutagenObjectType: PlacedNpc
    FormKey: 01B140:Skyrim.esm
    EditorID: DockManRef
    Base: 01412E:Skyrim.esm
    Placement:
      Position: 100, 200, -10
  - MutagenObjectType: PlacedObject
    FormKey: 01B141:Skyrim.esm
    Base: 0AAAAA:Skyrim.esm
    LinkedReferences:
    - Reference: 01B140:Skyrim.esm
    Placement:
      Position: 900, 200, -10
SubCells: []
"""
CELL = """FormKey: 016776:Skyrim.esm
EditorID: DockHouse
Temporary:
- MutagenObjectType: PlacedObject
  FormKey: 0168EF:Skyrim.esm
  Base: 0AAAAA:Skyrim.esm
  Placement:
    Position: -5.5, 1, 64
"""
OURS = """FormKey: 000801:Moth Priest - Test.esp
EditorID: MPM_Book
Name:
  TargetLanguage: English
  Value: Index of Lost Things
BookText:
  TargetLanguage: English
  Value: >-
    <p>INDEX

    of things
Keyword: 01412E:Skyrim.esm
"""


class Find(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp()
        sky = os.path.join(self.top, "builds", "vanilla-reference", "spriggit", "Skyrim.esm")
        self.ours = os.path.join(self.top, "mods", "quest", "source", "spriggit", "Moth Priest - Test.esp", "Books", "MPM_Book.yaml")
        for path, text in {
                os.path.join(sky, "spriggit-meta.json"): "{}",
                os.path.join(sky, "Npcs", "DockMan - 01412E_Skyrim.esm.yaml"): NPC,
                os.path.join(sky, "VoiceTypes", "MaleDocks - 013AEE_Skyrim.esm.yaml"): VOICE,
                os.path.join(sky, "DialogTopics", "000E3C_Skyrim.esm", "Responses", "000E3D_Skyrim.esm.yaml"): LINE,
                os.path.join(sky, "Worldspaces", "Tamriel - 00003C_Skyrim.esm", "RecordData.yaml"): WORLD,
                os.path.join(sky, "Cells", "2", "2", "DockHouse - 016776_Skyrim.esm", "RecordData.yaml"): CELL,
                self.ours: OURS}.items():
            write(path, text.encode())
        self.cfg = config.Config(builds=os.path.join(self.top, "builds"), mods_repo=os.path.join(self.top, "mods"))

    def find(self, *argv):
        return run_mpm(["find", *argv], self.cfg)

    def test_a_record_is_short_and_its_form_ids_have_names(self):
        code, said = self.find("DockMan")
        self.assertEqual(code, 0, said)
        self.assertIn("Voice: 013AEE:Skyrim.esm (MaleDocks)", said)
        self.assertIn("Name: Man of the Docks", said)
        self.assertIn("- Faction: 0267E3:Skyrim.esm", said)
        self.assertIn("Height: 1", said)
        for noise in ("Hafenmann", "VersionControl", "Compressed", "Fluff", "NoseLongVsShort"):
            self.assertNotIn(noise, said)

    def test_all_shows_every_line(self):
        self.assertIn("Hafenmann", self.find("DockMan", "--all")[1])

    def test_by_form_id_game_name_and_spoken_words(self):
        for text in ("01412E", "0x0001412E", "01412E:Skyrim.esm", "man of the docks"):
            self.assertIn("EditorID: DockMan", self.find(text)[1], text)
        self.assertIn("000E3D:Skyrim.esm", self.find("it's cold by")[1])

    def test_a_part_of_a_name_lists_what_matches_and_type_narrows_it(self):
        code, said = self.find("Docks")
        self.assertEqual(code, 0)
        self.assertIn("2 match", said)
        self.assertIn("EditorID: MaleDocks", self.find("Docks", "--type", "VoiceTypes")[1])
        self.assertIn("... and 1 more", self.find("Docks", "--limit", "1")[1])

    def test_uses_and_placed(self):
        said = self.find("DockMan", "--uses")[1]
        self.assertIn("2 record(s) name it", said)
        self.assertIn("MPM_Book", said)
        self.assertIn("It's cold by the water.", said)
        said = self.find("DockMan", "--placed")[1]
        self.assertIn("DockManRef = DockMan in Tamriel at 100, 200, -10", said)

    def test_a_placed_reference_shows_only_its_own_lines(self):
        said = self.find("01B141")[1]
        self.assertIn("Reference: 01B140:Skyrim.esm (DockManRef)", said)
        self.assertNotIn("EditorID: DockManRef", said)

    def test_near_a_point(self):
        code, said = self.find("--near", "100,210")
        self.assertIn("1 within 500 of 100,210 in Tamriel", said)
        self.assertIn("DockManRef", said)
        self.assertIn("0168EF", self.find("--near", "0,0,60", "--in", "dockhouse", "--within", "50")[1])
        self.assertEqual(self.find("--near", "100,210", "nobody")[0], 1)
        self.assertEqual(self.find("--near", "100")[0], 2)

    def test_a_changed_mod_is_read_again_and_the_game_is_not(self):
        said = self.find("MPM_Book")[1]
        self.assertIn("reading Skyrim.esm", said)
        self.assertIn("BookText: <p>INDEX of things", said)
        self.assertNotIn("reading", self.find("MPM_Book")[1])
        write(self.ours, OURS.replace("Lost", "Found").encode())
        said = self.find("MPM_Book")[1]
        self.assertIn("reading Moth Priest - Test.esp", said)
        self.assertNotIn("reading Skyrim.esm", said)
        self.assertIn("Index of Found Things", said)

    def test_many_files_are_read_side_by_side_with_the_same_result(self):
        folder = os.path.join(self.top, "many", "Big.esm")
        for n in range(60):
            write(os.path.join(folder, "Npcs", f"N{n}.yaml"), f"FormKey: {n:06X}:Big.esm\nEditorID: N{n}\n".encode())
        from unittest import mock
        with mock.patch.object(records, "CHUNK", 5):
            index = records.Index(os.path.join(self.top, "many.sqlite"), workers=2)
            self.addCleanup(index.close)
            index.refresh(records.sources_in(os.path.dirname(folder)))
        self.assertEqual(len(index.find("N")), 60)

    def test_nothing_found_and_nothing_asked(self):
        self.assertEqual(self.find("Nobody")[0], 1)
        self.assertEqual(self.find()[0], 2)


class WorktreeHere(unittest.TestCase):
    def test_a_mods_name_means_the_worktree_we_stand_in(self):
        top = os.path.realpath(tempfile.mkdtemp())
        main, tree = os.path.join(top, "main"), os.path.join(top, "tree")
        write(os.path.join(main, "quest", "mod", "a.txt"), b"a")
        git(main, "init", "-q")
        git(main, "add", "-A")
        git(main, "commit", "-qm", "one")
        git(main, "worktree", "add", "-q", tree)
        other = os.path.join(top, "other")
        write(os.path.join(other, "a.txt"), b"a")
        git(other, "init", "-q")
        was = os.getcwd()
        self.addCleanup(os.chdir, was)
        for here, want in ((os.path.join(tree, "quest"), tree), (tree, tree), (os.path.join(main, "quest"), main),
                           (other, main), (top, main)):
            os.chdir(here)
            repo, mod = mo2sync.split_mod("quest", main)
            self.assertEqual((os.path.normcase(repo), mod), (os.path.normcase(want), "quest"), here)



TURNED = """FormKey: 016777:Skyrim.esm
EditorID: TurnHall
Temporary:
- MutagenObjectType: PlacedObject
  FormKey: 016780:Skyrim.esm
  Base: 0AAAAA:Skyrim.esm
  Placement:
    Position: 10, 20, 30
    Rotation: 0, -0, 1.5707964
- MutagenObjectType: PlacedObject
  FormKey: 016781:Skyrim.esm
  Base: 0AAAAA:Skyrim.esm
  TeleportDestination:
    Door: 015D5A:Skyrim.esm
    Position: 9999, 9999, 9999
    Rotation: 0, -0, 3.14159
  Placement:
    Position: -5, 6, 7
- MutagenObjectType: PlacedObject
  FormKey: 016782:Skyrim.esm
  Base: 0AAAAA:Skyrim.esm
"""


class TurnsAndEditorIDs(unittest.TestCase):
    """For mpm layout: where each piece in a cell stands and how it is turned, and a record by its editor ID."""

    def setUp(self):
        self.top = tempfile.mkdtemp()
        sky = os.path.join(self.top, "Skyrim.esm")
        for path, text in {os.path.join(sky, "spriggit-meta.json"): "{}",
                           os.path.join(sky, "VoiceTypes", "MaleDocks - 013AEE_Skyrim.esm.yaml"): VOICE,
                           os.path.join(sky, "Cells", "2", "2", "TurnHall - 016777_Skyrim.esm", "RecordData.yaml"): TURNED
                           }.items():
            write(path, text.encode())
        self.index = records.Index(os.path.join(self.top, "records.sqlite"), workers=1)
        self.addCleanup(self.index.close)
        self.index.refresh(records.sources_in(self.top))

    def test_a_reference_keeps_its_turn(self):
        found = {p.form: p for p in self.index.placed_in("turnhall")}
        self.assertEqual(len(found), 3)
        turned = found["016780:Skyrim.esm"]
        self.assertEqual((turned.x, turned.y, turned.z, turned.base), (10, 20, 30, "0AAAAA:Skyrim.esm"))
        self.assertAlmostEqual(turned.turn, 90, places=2)
        self.assertEqual(found["016782:Skyrim.esm"].turn, 0)

    def test_a_door_stands_where_it_is_placed_not_where_it_leads(self):
        door = {p.form: p for p in self.index.placed_in("TurnHall")}["016781:Skyrim.esm"]
        self.assertEqual((door.x, door.y, door.z, door.turn), (-5, 6, 7, 0))

    def test_a_piece_at_the_cells_middle_stands_at_zero(self):
        """Spriggit leaves out a position of 0, 0, 0; with no turn either it writes "Placement: {}" (the first
        piece of a layout stood there on 22 Dec 2026, and layout place stopped on it)."""
        head = ["MutagenObjectType: PlacedObject", "  FormKey: 00030A:Ours.esp", "  Base: 04C568:Skyrim.esm"]
        self.assertEqual(records._placement(head + ["  Placement: {}"]), ([0, 0, 0], 0))
        xyz, turn = records._placement(head + ["  Placement:", "    Rotation: 0, 0, 1.5707964"])
        self.assertEqual((xyz, round(turn)), ([0, 0, 0], 90))
        self.assertEqual(records._placement(head)[0], [None] * 3)      # no Placement: it stands nowhere

    def test_by_edid_is_exact(self):
        self.assertEqual([r.form for r in self.index.by_edid("maledocks")], ["013AEE:Skyrim.esm"])
        self.assertEqual(self.index.by_edid("Male"), [])

    def test_an_old_index_is_made_again(self):
        path = os.path.join(self.top, "old.sqlite")
        old = records.sqlite3.connect(path)
        old.execute("CREATE TABLE refs(src INT, form TEXT)")
        old.execute(f"PRAGMA user_version = {records.VERSION - 1}")
        old.commit()
        old.close()
        index = records.Index(path, workers=1)
        self.addCleanup(index.close)
        index.refresh(records.sources_in(self.top))
        self.assertEqual(len(index.placed_in("TurnHall")), 3)

    def test_a_kit_piece_moved_by_a_later_plugin_counts_once_where_it_moved(self):
        update = os.path.join(self.top, "Update.esm")
        moved = TURNED.replace("Position: 10, 20, 30", "Position: 15, 20, 30").replace("EditorID: TurnHall\n", "EditorID: TurnHall\n")
        hall = "FormKey: 0AAAAA:Skyrim.esm\nEditorID: DweHall\n"
        for path, text in {os.path.join(update, "spriggit-meta.json"): "{}",
                           os.path.join(update, "Cells", "2", "2", "TurnHall - 016777_Skyrim.esm", "RecordData.yaml"): moved,
                           os.path.join(update, "Statics", "DweHall - 0AAAAA_Skyrim.esm.yaml"): hall,
                           os.path.join(self.top, "Skyrim.esm", "Statics", "DweHall - 0AAAAA_Skyrim.esm.yaml"): hall}.items():
            write(path, text.encode())
        self.touch_meta()
        self.index.refresh(records.sources_in(self.top))
        pieces = self.index.kit_pieces("Dwe")["TurnHall"]
        # 016782 has no Placement: it stands nowhere, so it joins nothing
        self.assertEqual(sorted(p.form for p in pieces), ["016780:Skyrim.esm", "016781:Skyrim.esm"])
        self.assertEqual({p.form: p.x for p in pieces}["016780:Skyrim.esm"], 15)
        self.assertEqual({p.edid for p in pieces}, {"DweHall"})

    def test_a_kit_prefix_is_letters_not_a_pattern(self):
        write(os.path.join(self.top, "Skyrim.esm", "Statics", "DweHall - 0AAAAA_Skyrim.esm.yaml"),
              b"FormKey: 0AAAAA:Skyrim.esm\nEditorID: DweHall\n")
        self.touch_meta()
        self.index.refresh(records.sources_in(self.top))
        self.assertEqual(self.index.kit_pieces("D_e"), {})
        self.assertEqual(len(self.index.kit_pieces("dwe")["TurnHall"]), 2)

    def touch_meta(self):
        """The game's text is read again only when Spriggit's meta file changes (as when Spriggit writes it)."""
        meta = os.path.join(self.top, "Skyrim.esm", "spriggit-meta.json")
        os.utime(meta, ns=(os.stat(meta).st_mtime_ns + 10**9,) * 2)


if __name__ == "__main__":
    unittest.main()
