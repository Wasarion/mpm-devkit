"""mpm lint: Bethesda's known bug patterns (found through USSEP's fixes, 8 Dec), looked for in a mod's
plugin text (Spriggit) and its script sources. A made-up quest with one example of each pattern."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
from mpm import config, lint  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

P = "Moth Priest - Test.esp"


def fk(n):
    return f"{n:06X}:{P}"


QUEST = f"""FormKey: {fk(0xD65)}
EditorID: MPM_T_Quest
VirtualMachineAdapter:
  Scripts:
  - Name: QF_MPM_T_Quest_00000D65
    Properties:
    - MutagenObjectType: ScriptObjectProperty
      Name: Alias_Luna
      Object: {fk(0xD65)}
      Alias: 0
    - MutagenObjectType: ScriptObjectProperty
      Name: Alias_Letter
      Object: {fk(0xD65)}
      Alias: 5
  FileName: QF_MPM_T_Quest_00000D65
  Fragments:
  - Stage: 10
    Unknown2: 1
    ScriptName: QF_MPM_T_Quest_00000D65
    FragmentName: Fragment_0
  - Stage: 20
    Unknown2: 1
    ScriptName: QF_MPM_T_Quest_00000D65
    FragmentName: Fragment_9
  Aliases:
  - Property:
      Name: ''
      Object: {fk(0xD65)}
      Alias: 0
    Scripts:
    - Name: MPM_T_LunaAliasScript
      Properties:
      - MutagenObjectType: ScriptObjectProperty
        Name: GameHour
        Object: 000038:Skyrim.esm
  - Property:
      Name: ''
      Object: {fk(0xD65)}
      Alias: 5
    Scripts:
    - Name: defaultsetstageonplayeracquire
      Properties:
      - MutagenObjectType: ScriptIntProperty
        Name: preReqStage
        Data: 10
      - MutagenObjectType: ScriptIntProperty
        Name: StageToSet
        Data: 27
Flags:
- RunOnce
Stages:
- LogEntries:
  - Flags: []
- Index: 10
  LogEntries:
  - Flags: []
- Index: 20
Objectives:
- Index: 10
  Flags: []
Aliases:
- Name: Luna
  Flags:
  - Essential
  ForcedReference: {fk(0xD64)}
  PackageData:
  - {fk(0xAA)}
- ID: 5
  Name: Letter
  Flags: []
"""

QF = """;BEGIN FRAGMENT CODE - Do not edit anything between this and the end comment
Scriptname QF_MPM_T_Quest_00000D65 Extends Quest Hidden

;BEGIN ALIAS PROPERTY Luna
ReferenceAlias Property Alias_Luna Auto
;END ALIAS PROPERTY
ReferenceAlias Property Alias_Letter Auto

Function Fragment_0()
SetObjectiveDisplayed(10)
SetObjectiveDisplayed(30)       ; no objective 30
Alias_Luna.GetRef().Enable()    ; may be empty: TryToEnable
Alias_Letter.Clear()            ; not Optional
SetStage(20)
SetStage(25)                    ; no stage 25
EndFunction
"""

LUNA = """Scriptname MPM_T_LunaAliasScript extends ReferenceAlias

GlobalVariable Property GameHour Auto
Scene Property MPM_T_DuskScene Auto      ; never filled
Int Property Count = 0 Auto              ; a number: 0 is a fine start
Quest Property Hidden_One Auto Hidden

Bool Done

Event OnUpdate()
    Done == True                         ; a comparison, meant as an assignment
    (self as Form) as MPM_T_Other        ; a script can't be cast to another
    GetRef().Delete()
EndEvent

Function Start()
    GetRef().RegisterForUpdate(5)        ; registers the reference, not this alias
    if Done == True
        Done = False
    endif
    Bool b = Done == True
EndFunction
"""


def topic(text_dir, edid, quest, info):
    folder = os.path.join(text_dir, "DialogTopics", f"{edid} - 000D66_{P}")
    write(os.path.join(folder, "RecordData.yaml"), f"FormKey: {fk(0xD66)}\nEditorID: {edid}\nQuest: {quest}\n")
    write(os.path.join(folder, "Responses", f"0000B4_{P}.yaml"), info)


INFO = f"""FormKey: {fk(0xB4)}
VirtualMachineAdapter:
  Scripts:
  - Name: TIF__050000B4
  ScriptFragments:
    MutagenObjectType: ScriptFragments
    FileName: TIF__050000B4
    OnEnd:
      ExtraBindDataVersion: 1
      ScriptName: TIF__050000B4
      FragmentName: Fragment_0
Responses:
- ResponseNumber: 1
Conditions:
- MutagenObjectType: ConditionFloat
  Data:
    MutagenObjectType: GetStageDoneConditionData
    Quest: {fk(0xD65)}
    Stage: 37
  ComparisonValue: 1
- MutagenObjectType: ConditionFloat
  Data:
    MutagenObjectType: GetStageConditionData
    Quest: {fk(0xD65)}
  ComparisonValue: 15
- MutagenObjectType: ConditionFloat
  CompareOperator: GreaterThanOrEqualTo
  Data:
    MutagenObjectType: GetStageConditionData
    Quest: {fk(0xD65)}
  ComparisonValue: 15
- MutagenObjectType: ConditionFloat
  Flags:
  - OR
  Data:
    MutagenObjectType: GetIsIDConditionData
    Object: {fk(0xD64)}
  ComparisonValue: 1
"""

TIF = """Scriptname TIF__050000B4 Extends TopicInfo Hidden
Function Fragment_0(ObjectReference akSpeakerRef)
GetOwningQuest().SetStage(10)
GetOwningQuest().SetStage(40)
EndFunction
"""


class Fixture:
    def __init__(self):
        root = tempfile.mkdtemp(prefix="mpm-lint-")
        self.text = os.path.join(root, "text", P)
        self.scripts = os.path.join(root, "scripts")
        self.vanilla = os.path.join(root, "vanilla")
        write(os.path.join(self.text, "Quests", f"MPM_T_Quest - 000D65_{P}.yaml"), QUEST)
        topic(self.text, "MPM_T_LunaHellos", fk(0xD65), INFO)
        write(os.path.join(self.scripts, "QF_MPM_T_Quest_00000D65.psc"), QF)
        write(os.path.join(self.scripts, "MPM_T_LunaAliasScript.psc"), LUNA)
        write(os.path.join(self.scripts, "TIF__050000B4.psc"), TIF)
        write(os.path.join(self.vanilla, "defaultsetstageonplayeracquire.psc"),
              "Scriptname defaultSetStageOnPlayerAcquire extends ReferenceAlias\n"
              "int Property preReqStage = -1 Auto\nint Property StageToSet Auto\nQuest Property myQuest Auto\n"
              "Quest Property myQST Auto\nFunction Go()\nQuest qst = myQST\nif (qst == None)\nendif\nEndFunction\n")


class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = Fixture()
        cls.found = lint.run(cls.f.text, [cls.f.scripts], [cls.f.vanilla])

    def has(self, level, *words):
        for x in self.found:
            if x.level == level and all(w in (x.where + " " + x.what) for w in words):
                return x
        self.fail(f"no {level} with {words} in:\n" + "\n".join(f"{x.level}: {x.where}: {x.what}" for x in self.found))

    def hasnt(self, *words):
        for x in self.found:
            self.assertFalse(all(w in (x.where + " " + x.what) for w in words), f"{x.level}: {x.where}: {x.what}")

    def test_an_object_property_never_filled(self):
        self.has("problem", "MPM_T_LunaAliasScript", "MPM_T_DuskScene")
        self.hasnt("GameHour")                   # filled
        self.hasnt("Count")                      # a number with a start value
        self.hasnt("Hidden_One")                 # hidden: not filled in the CK

    def test_a_vanilla_scripts_empty_property_is_a_warning(self):
        self.has("warning", "defaultsetstageonplayeracquire", "myQuest")

    def test_a_property_the_script_checks_against_none_may_be_empty(self):
        # vanilla's defaultSetStageOnPlayerAcquire: an empty myQST means the alias's own quest
        self.hasnt("myQST")

    def test_a_fragment_the_script_doesnt_have(self):
        self.has("problem", "QF_MPM_T_Quest_00000D65", "Fragment_9")
        self.hasnt("Fragment_0")

    def test_stages_and_objectives_that_dont_exist(self):
        self.has("problem", "QF_MPM_T_Quest_00000D65", "SetStage(25)")
        self.hasnt("SetStage(20)")
        self.has("warning", "QF_MPM_T_Quest_00000D65", "SetObjectiveDisplayed(30)")    # does nothing
        self.has("problem", "TIF__050000B4", "SetStage(40)")
        self.hasnt("SetStage(10)")
        self.has("problem", "defaultsetstageonplayeracquire", "StageToSet", "27")
        self.has("problem", "MPM_T_LunaHellos", "GetStageDone", "37")
        self.has("problem", "MPM_T_LunaHellos", "GetStage", "15")       # == a stage that doesn't exist

    def test_get_stage_at_least_a_missing_stage_is_fine(self):
        self.assertEqual(1, sum(1 for x in self.found if "MPM_T_LunaHellos" in x.where and " 15" in x.what))

    def test_a_dangling_or(self):
        self.has("hint", "MPM_T_LunaHellos", "OR")

    def test_a_comparison_alone_on_a_line(self):
        self.has("problem", "MPM_T_LunaAliasScript", "Done == True", "line 11")
        self.assertEqual(1, sum(1 for x in self.found if "==" in x.what and "LunaAlias" in x.where))   # not the if, not the assignment

    def test_a_script_cast_to_another(self):
        self.has("problem", "MPM_T_LunaAliasScript", "(self as Form) as MPM_T_Other")

    def test_registering_the_reference_instead_of_the_alias(self):
        self.has("warning", "MPM_T_LunaAliasScript", "GetRef().RegisterForUpdate")

    def test_on_update_with_nothing_registering_this_script(self):
        self.has("warning", "MPM_T_LunaAliasScript", "OnUpdate")

    def test_a_repeating_update_never_stopped(self):
        self.has("warning", "MPM_T_LunaAliasScript", "UnregisterForUpdate")

    def test_delete_without_disable(self):
        self.has("warning", "MPM_T_LunaAliasScript", "Delete")

    def test_clear_on_an_alias_that_isnt_optional(self):
        self.has("warning", "QF_MPM_T_Quest_00000D65", "Alias_Letter.Clear()")

    def test_try_to_hints(self):
        self.has("hint", "QF_MPM_T_Quest_00000D65", "TryToEnable")


class OneScriptOrRecord(unittest.TestCase):
    """A script or record of its own for each test, next to nothing else."""

    def script(self, *lines):
        folder = tempfile.mkdtemp(prefix="mpm-lint-")
        write(os.path.join(folder, "MPM_T_Moths.psc"), "Scriptname MPM_T_Moths extends Quest\n" + "\n".join(lines) + "\n")
        return [(x.level, x.where, x.what) for x in lint.run(tempfile.mkdtemp(prefix="mpm-lint-"), [folder])]

    def test_a_list_emptied_with_none(self):
        # 23 Dec, in the Papyrus log: "Cannot cast from None to ObjectReference[]", each time Luna's moths flew off
        found = self.script("ObjectReference[] moths", "Function Clean()", "\tInt[] numbers = New Int[3]",
                            "\tmoths = None", "\tself.Moths = none", "\tnumbers = None", "EndFunction")
        self.assertEqual([(level, where) for level, where, _ in found],
                         [("warning", f"MPM_T_Moths line {n}") for n in (5, 6, 7)])
        self.assertIn("Cannot cast from None", found[0][2])

    def test_what_may_be_none(self):
        self.assertEqual(self.script("ObjectReference[] moths", "ObjectReference moth", "Actor[] Property Foes = None Auto Hidden",
                                     "Bool Function Clean(ObjectReference[] some = None)", "\tmoth = None", "\tmoths[0] = None",
                                     "\tIf moths == None || some != None", "\t\tReturn True", "\tEndIf", "\tString s = \"moths = None\"",
                                     "\tReturn False", "EndFunction"), [])

    def test_a_name_belongs_to_its_function(self):
        for lines in (["Function A()", "\tForm[] item = New Form[2]", "EndFunction", "Function B()", "\tForm item", "\titem = None", "EndFunction"],
                      ["Function A(Form[] item)", "EndFunction", "Function B(Int n, Form item = None)", "\titem = None", "EndFunction"],
                      ["Form[] item", "Event OnInit()", "\tForm item = GetIt()", "\titem = None", "EndEvent"],
                      ["Function A(Form[] item) native", "Form item", "Function B()", "\titem = None", "EndFunction"]):
            with self.subTest(lines=lines):
                self.assertEqual(self.script(*lines), [])
        self.assertEqual(len(self.script("Function A(Form item)", "EndFunction", "Function B(Form[] item)", "\titem = None", "EndFunction")), 1)

    def test_a_group_of_conditions_isnt_one_condition(self):
        # a perk's tab holds a list of its own: the OR on its first line isn't the last condition's
        text = tempfile.mkdtemp(prefix="mpm-lint-")
        one = "    - MutagenObjectType: ConditionFloat\n{}      Data:\n        MutagenObjectType: GetIsIDConditionData\n"
        def perk(last, tab):
            write(os.path.join(text, "Perks", f"MPM_T_Perk - 000800_{P}.yaml"),
                  f"FormKey: {fk(0x800)}\nEditorID: MPM_T_Perk\nEffects:\n- EntryPoint: ModBuyPrices\n  Conditions:\n"
                  + tab + one.format("      Flags:\n      - OR\n") + one.format(last)
                  + "  - RunOnTabIndex: 2\n    Conditions:\n" + one.format(""))
            return [x.level for x in lint.run(text, [])]
        for tab in ("  - RunOnTabIndex: 1\n    Conditions:\n", "  - Conditions:\n"):      # tab 0 is left out
            with self.subTest(tab=tab):
                self.assertEqual(perk("", tab), [])
                self.assertEqual(perk("      Flags:\n      - OR\n", tab), ["hint"])       # the group's own last condition


class OnlyTheScriptsAskedFor(unittest.TestCase):
    """The game has some 14,000 script sources and a mod attaches a handful of them: lint lists the game's
    folders and reads a vanilla script only when a record of the plugin leads to it."""

    def setUp(self):
        self.f = Fixture()
        self.read = []              # every script file lint reads, in order
        real = lint.read_script

        def counting(path, ours):
            self.read.append(path)
            return real(path, ours)

        patch = mock.patch.object(lint, "read_script", counting)
        patch.start()
        self.addCleanup(patch.stop)

    def attach(self, script):
        """One more record in the plugin (a lever) with this script on it."""
        write(os.path.join(self.f.text, "Activators", f"MPM_T_Lever - 000D70_{P}.yaml"),
              f"FormKey: {fk(0xD70)}\nEditorID: MPM_T_Lever\nVirtualMachineAdapter:\n  Scripts:\n  - Name: {script}\n")

    def vanilla(self, file, text, folder=None):
        path = os.path.join(folder or self.f.vanilla, file)
        write(path, text)
        return path

    def run_lint(self, *vanilla_folders):
        return lint.run(self.f.text, [self.f.scripts], list(vanilla_folders) or [self.f.vanilla])

    def lines(self, found):
        return [f"{x.level}: {x.where}: {x.what}" for x in found]

    def test_a_vanilla_script_nothing_attaches_is_never_read(self):
        before = self.run_lint()
        unused = self.vanilla("NobodyUsesThis.psc", "Scriptname NobodyUsesThis extends Quest\nQuest Property Q Auto\n")
        self.read.clear()
        after = self.run_lint()
        self.assertIn(os.path.join(self.f.vanilla, "defaultsetstageonplayeracquire.psc"), self.read)   # the Letter alias has it
        self.assertNotIn(unused, self.read)
        self.assertEqual(self.lines(before), self.lines(after))

    def test_a_vanilla_file_that_cant_be_read_is_left_alone(self):
        before = self.run_lint()
        os.makedirs(os.path.join(self.f.vanilla, "NotAFile.psc"))           # a folder: opening it fails
        self.assertEqual(self.lines(before), self.lines(self.run_lint()))

    def test_every_script_is_read_once(self):
        self.attach("defaultSetStageOnPlayerAcquire")       # a second record with the Letter alias's script
        self.run_lint()
        self.assertEqual(sorted(self.read), sorted(set(self.read)))

    def test_ours_comes_before_vanilla(self):
        # a vanilla script of the same name as one of ours: ours is the one checked, the other isn't read
        theirs = self.vanilla("MPM_T_LunaAliasScript.psc", "Scriptname MPM_T_LunaAliasScript extends ReferenceAlias\n"
                              "Quest Property OnlyInVanilla Auto\n")
        found = self.lines(self.run_lint())
        self.assertTrue(any("MPM_T_DuskScene" in x for x in found), found)
        self.assertFalse(any("OnlyInVanilla" in x for x in found), found)
        self.assertNotIn(theirs, self.read)

    def test_the_earlier_vanilla_folder_comes_first(self):
        later = tempfile.mkdtemp(prefix="mpm-lint-later-")
        self.attach("Lever")
        self.vanilla("Lever.psc", "Scriptname Lever extends ObjectReference\nQuest Property FromTheFirst Auto\n")
        second = self.vanilla("Lever.psc", "Scriptname Lever extends ObjectReference\nQuest Property FromTheLater Auto\n", later)
        found = self.lines(self.run_lint(self.f.vanilla, later))
        self.assertTrue(any("FromTheFirst" in x for x in found), found)
        self.assertFalse(any("FromTheLater" in x for x in found), found)
        self.assertNotIn(second, self.read)

    def test_a_script_only_in_the_later_vanilla_folder_is_found(self):
        later = tempfile.mkdtemp(prefix="mpm-lint-later-")
        self.attach("Lever")
        self.vanilla("Lever.psc", "Scriptname Lever extends ObjectReference\nQuest Property FromTheLater Auto\n", later)
        found = self.lines(self.run_lint(self.f.vanilla, later))
        self.assertTrue(any("FromTheLater" in x for x in found), found)

    def test_the_name_is_found_whatever_its_capitals(self):
        # the plugin says lever, the file is LEVER.psc, the script calls itself Lever
        self.attach("lever")
        self.vanilla("LEVER.psc", "Scriptname Lever extends ObjectReference\nQuest Property MyQuest Auto\n")
        found = self.lines(self.run_lint())
        self.assertTrue(any("MyQuest" in x for x in found), found)

    def test_a_file_that_names_another_script_isnt_that_files_script(self):
        # Lever.psc that says "Scriptname Handle" is not the script Lever (as before): the next folder's is
        later = tempfile.mkdtemp(prefix="mpm-lint-later-")
        self.attach("Lever")
        self.vanilla("Lever.psc", "Scriptname Handle extends ObjectReference\nQuest Property FromHandle Auto\n")
        self.vanilla("Lever.psc", "Scriptname Lever extends ObjectReference\nQuest Property FromTheLater Auto\n", later)
        found = self.lines(self.run_lint(self.f.vanilla, later))
        self.assertTrue(any("FromTheLater" in x for x in found), found)
        self.assertFalse(any("FromHandle" in x for x in found), found)

    def test_a_script_with_no_source_anywhere_reads_nothing_more(self):
        before = self.run_lint()
        read = list(self.read)
        self.attach("SomeSKSEModsScript")
        self.read.clear()
        self.assertEqual(self.lines(before), self.lines(self.run_lint()))
        self.assertEqual(sorted(read), sorted(self.read))


class Command(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        self.mod = os.path.join(self.repo, "main-quest")
        os.makedirs(os.path.join(self.mod, "mod"))
        self.f = Fixture()
        self.cfg = config.Config(mods_repo=self.repo, game_dir="")

    def place(self):
        import shutil
        shutil.copytree(self.f.text, os.path.join(self.mod, "source", "spriggit", P))
        shutil.copytree(self.f.scripts, os.path.join(self.mod, "mod", "Source", "Scripts"))

    def test_a_mod_with_problems(self):
        self.place()
        code, out = run_mpm(["lint", "main-quest"], self.cfg)
        self.assertEqual(code, 1, out)
        self.assertIn("MPM_T_DuskScene", out)
        self.assertIn("problem", out)
        self.assertNotIn("TryToEnable", out)            # hints only with --hints
        self.assertIn("--hints", out)
        code, out = run_mpm(["lint", "main-quest", "--hints"], self.cfg)
        self.assertIn("TryToEnable", out)

    def test_needs_the_plugin_text(self):
        code, out = run_mpm(["lint", "main-quest"], self.cfg)
        self.assertEqual(code, 2, out)
        self.assertIn("spriggit save", out)

    def test_any_text_and_scripts_folder(self):
        # e.g. a vanilla quest: Skyrim.esm's text and the game's script sources
        code, out = run_mpm(["lint", "--text", self.f.text, "--scripts", self.f.scripts], self.cfg)
        self.assertEqual(code, 1, out)
        self.assertIn("Fragment_9", out)


if __name__ == "__main__":
    unittest.main()
