"""mpm quest-doctor: why a quest is stuck, won't start or shows no objective. The plugin's definition is read
from its Spriggit text, the live game through DevBench (here a fake one in memory, never a real game).

The first case is B5's stall (8 Dec): the dusk scene runs, its first line waits, and Luna, who says it,
sits in furniture. Also: the quest never started, an alias that stayed empty, an objective shown with no
marker, and no game running at all. Made-up records only."""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, ingame, quest_doctor  # noqa: E402
from mpm.commands import quest_doctor as command  # noqa: E402
from helpers import run_mpm, write  # noqa: E402

P = "Test Quest.esp"
REPO = os.environ.get("MPM_MODS_REPO", "")


def fk(obj, plugin=P):
    return f"{obj:06X}:{plugin}"


QUEST = f"""FormKey: {fk(0x800)}
EditorID: MPM_TQ_Quest
Name:
  TargetLanguage: English
  Value: The Test Dusk
Flags:
- RunOnce
Priority: 60
Type: MainQuest
Stages:
- LogEntries:
  - Flags: []
- Index: 10
  LogEntries:
  - Flags: []
    Entry:
      TargetLanguage: English
      Value: I read a little book.
- Index: 20
  LogEntries:
  - Flags: []
    Entry:
      TargetLanguage: English
      Value: 'Luna wants me to wait with her until dark.'
- Index: 30
- Index: 200
  LogEntries:
  - Flags:
    - CompleteQuest
Objectives:
- Index: 10
  Flags: []
  DisplayText:
    TargetLanguage: English
    Value: Find the mill
  Targets:
  - AliasID: 1
- Index: 20
  Flags: []
  DisplayText:
    TargetLanguage: English
    Value: Wait with Luna until dark
  Targets:
  - AliasID: -1
- Index: 30
  Flags: []
  DisplayText:
    TargetLanguage: English
    Value: Go home
NextAliasID: 4
Aliases:
- Name: Luna
  Flags:
  - Essential
  ForcedReference: {fk(0x801)}
  PackageData:
  - {fk(0x820)}
  VoiceTypes: Null
- ID: 1
  Name: MillMarker
  Flags: []
  ForcedReference: {fk(0x802)}
  VoiceTypes: Null
- ID: 2
  Name: Letter
  Flags:
  - Optional
  VoiceTypes: Null
- ID: 3
  Name: Solvig
  Flags:
  - Essential
  Conditions:
  - MutagenObjectType: ConditionFloat
    Data:
      MutagenObjectType: GetIsIDConditionData
      Object: {fk(0x803)}
    ComparisonValue: 1
  VoiceTypes: Null
"""

OTHER_QUEST = f"""FormKey: {fk(0x900)}
EditorID: MPM_TQ_TalkCheck
NextAliasID: 1
Aliases:
- Name: Talker
  Flags:
  - Optional
  VoiceTypes: Null
"""

SCENE = f"""FormKey: {fk(0x810)}
EditorID: MPM_TQ_DuskScene
Flags: []
Phases:
- Name: ''
  EditorWidth: 200
- Name: ''
  EditorWidth: 200
Actors:
- Flags: []
  BehaviorFlags:
  - DeathEnd
  - DialoguePause
Actions:
- Name: ''
  ActorID: 0
  Index: 1
  StartPhase: 0
  EndPhase: 0
  Topic: {fk(0x811)}
  LoopingMax: 10
- Name: ''
  ActorID: 0
  Index: 2
  StartPhase: 1
  EndPhase: 1
  Topic: {fk(0x812)}
- Type: Package
  Name: Luna stands still
  ActorID: 0
  Index: 3
  StartPhase: 0
  EndPhase: 1
  Packages:
  - {fk(0x821)}
Quest: {fk(0x800)}
LastActionIndex: 3
"""

TOPIC = f"""FormKey: {fk(0x811)}
Quest: {fk(0x800)}
Category: Scene
"""

INFO = f"""FormKey: {fk(0x813)}
Responses:
- EmotionValue: 50
  ResponseNumber: 1
  Text:
    TargetLanguage: English
    Value: The moths are coming.
"""

BOOK = f"""FormKey: {fk(0x830)}
EditorID: MPM_TQ_Book
VirtualMachineAdapter:
  Scripts:
  - Name: MPM_SetStageOnRead
    Properties:
    - MutagenObjectType: ScriptObjectProperty
      Name: myQuest
      Object: {fk(0x800)}
    - MutagenObjectType: ScriptIntProperty
      Name: myStage
      Data: 10
"""

QF = """ScriptName QF_MPM_TQ_Quest_00000800 Extends Quest Hidden
Function Fragment_1()
SetObjectiveDisplayed(10)
EndFunction
Function Fragment_2()
SetObjectiveDisplayed(20)
EndFunction
"""

TIF = """ScriptName TIF__00000813 Extends TopicInfo Hidden
Function Fragment_0(ObjectReference akSpeakerRef)
GetOwningQuest().SetStage(30)
EndFunction
"""


def make_mod(root: str, two_quests: bool = False) -> str:
    """A mod folder as in moth-priest-mods: mod/, its scripts, and its plugin's Spriggit text."""
    mod = os.path.join(root, "test-quest")
    text = os.path.join(mod, "source", "spriggit", P)
    write(os.path.join(mod, "mod", "README.txt"), "test")
    write(os.path.join(text, "Quests", f"MPM_TQ_Quest - 000800_{P}.yaml"), QUEST)
    if two_quests:
        write(os.path.join(text, "Quests", f"MPM_TQ_TalkCheck - 000900_{P}.yaml"), OTHER_QUEST)
    write(os.path.join(text, "Scenes", f"MPM_TQ_DuskScene - 000810_{P}.yaml"), SCENE)
    write(os.path.join(text, "DialogTopics", f"000811_{P}", "RecordData.yaml"), TOPIC)
    write(os.path.join(text, "DialogTopics", f"000811_{P}", "Responses", f"000813_{P}.yaml"), INFO)
    write(os.path.join(text, "Books", f"MPM_TQ_Book - 000830_{P}.yaml"), BOOK)
    write(os.path.join(mod, "mod", "Source", "Scripts", "QF_MPM_TQ_Quest_00000800.psc"), QF)
    write(os.path.join(mod, "mod", "Source", "Scripts", "TIF__00000813.psc"), TIF)
    return mod


LUNA_REF, MARKER_REF = "0xFE000801", "0xFE000802"
READS = {"IsRunning", "IsCompleted", "GetStage", "GetStageDone", "IsObjectiveDisplayed", "IsObjectiveCompleted",
         "IsPlaying", "IsActionComplete", "GetSitState", "IsInDialogueWithPlayer", "IsInCombat", "IsDisabled",
         "IsDead", "GetCurrentPackage"}


class FakeGame:
    """A pretend DevBench, in memory: the quest's state, the console's sqv lines and each actor's state."""

    def __init__(self, running=True, completed=False, stage=20, done=(0, 10, 20), objectives=None, sqv=None,
                 scenes=None, actors=None, up=True, loaded=True, known="yes"):
        self.running, self.completed, self.stage, self.done = running, completed, stage, set(done)
        # does the game have the quest? "yes"; "error": DevBench refuses each call on it (its plugin is off);
        # "nothing": DevBench answers each call on it with nothing (the kit hasn't seen which of the two it does)
        self.known = known
        self.objectives = objectives if objectives is not None else {10: (True, True), 20: (True, False)}
        self.sqv = sqv if sqv is not None else [
            "MPM_TQ_Quest (FE000800)", "Stage: 20",
            "Luna -> 'Luna' (FE000801)", "MillMarker -> (FE000802)", "Letter -> NONE", "Solvig -> 'Solvig' (FE000803)"]
        self.scenes = scenes if scenes is not None else {"MPM_TQ_DuskScene": (False, set())}
        self.actors = actors if actors is not None else {
            LUNA_REF: {"name": "Luna", "sit": 0, "package": "MPM_TQ_LunaSandbox"},
            "0xFE000803": {"name": "Solvig"}}
        self.up, self.loaded = up, loaded
        self.calls = []

    def health(self):
        if not self.up:
            raise ingame.Refused("the game isn't running with DevBench (http://127.0.0.1:9 doesn't answer).")
        return {"ok": True}

    def tool(self, name, options):
        self.calls.append((name, options))
        if name == "inspect" and options.get("kind") == "state":
            return {"playerLoaded": self.loaded}
        if name == "inspect" and options.get("kind") == "refs":
            ref = options["formId"]
            if ref in self.actors:
                a = self.actors[ref]
                return {"formId": ref, "formType": "Actor", "name": a["name"], "cell": "MPM_TQ_Mill",
                        "actor": {"alive": not a.get("dead", False), "loaded3D": a.get("loaded", True)}}
            return {"formId": ref, "formType": "Reference", "name": "", "cell": "MPM_TQ_Mill"}
        if name == "console":
            assert options["command"].startswith("sqv "), options
            return {"completed": True, "lines": self.sqv}
        if name == "papyrus":
            return {"called": True, "returned": self._papyrus(options)}
        raise ingame.Failed(f"{name} answered 400: not faked")

    def _papyrus(self, o):
        f, me, args = o["function"], o["self"]["form"], o.get("args", [])
        if self.known != "yes" and me.startswith("MPM_TQ_"):       # the quest and its scene, by editor ID
            if self.known == "error":
                raise ingame.Failed(f"papyrus answered 404: no form '{me}'")
            return None
        if f == "IsRunning":
            return self.running
        if f == "IsCompleted":
            return self.completed
        if f == "GetStage":
            return self.stage
        if f == "GetStageDone":
            return args[0] in self.done
        if f == "IsObjectiveDisplayed":
            return self.objectives.get(args[0], (False, False))[0]
        if f == "IsObjectiveCompleted":
            return self.objectives.get(args[0], (False, False))[1]
        if f == "IsPlaying":
            return self.scenes.get(me, (False, set()))[0]
        if f == "IsActionComplete":
            return args[0] in self.scenes.get(me, (False, set()))[1]
        a = self.actors.get(me, {})
        if f == "GetSitState":
            return a.get("sit", 0)
        if f == "IsInDialogueWithPlayer":
            return a.get("dialogue", False)
        if f == "IsInCombat":
            return a.get("combat", False)
        if f == "IsDisabled":
            return a.get("disabled", False)
        if f == "IsDead":
            return a.get("dead", False)
        if f == "GetCurrentPackage":
            p = a.get("package")
            return {"formId": "0xFE000820", "formType": "Package", "editorId": p, "name": ""} if p else None
        raise ingame.Failed(f"papyrus answered 400: {f} not faked")

    def only_read(self) -> bool:
        """Every call the doctor made reads: Papyrus reads, inspect, and the console's sqv."""
        for name, o in self.calls:
            if name == "papyrus" and o.get("function") not in READS:
                return False
            if name == "console" and not o["command"].startswith("sqv "):
                return False
            if name not in ("papyrus", "console", "inspect"):
                return False
        return True


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        self.mod = make_mod(self.repo)
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")
        self.raw = os.path.join(self.builds, "quest-doctor", "sqv MPM_TQ_Quest.txt")

    def run_cli(self, game, *argv):
        cfg = config.Config(mods_repo=self.repo, devbench="http://127.0.0.1:9", journal="", builds=self.builds)
        return run_mpm(["quest-doctor", "test-quest", *argv], cfg,
                       mock.patch.object(ingame, "DevBench", return_value=game))

    def findings(self, text: str) -> list:
        """The numbered findings (what's wrong), in the order printed."""
        part = text.split("What's wrong", 1)[1] if "What's wrong" in text else ""
        return [line.strip() for line in part.splitlines() if line.strip()[:2].rstrip(".").isdigit()]

    def under(self, text: str, heading: str) -> list:
        """The lines printed under a heading, up to the next empty line."""
        lines = text.splitlines()
        if heading not in lines:
            return []
        rest = lines[lines.index(heading) + 1:]
        return [line.strip() for line in (rest[:rest.index("")] if "" in rest else rest)]


class ReadsThePlugin(Base):
    def test_a_marker_on_the_first_alias(self):
        # Spriggit leaves out AliasID when it is 0: "- {}" is a marker on the quest's first alias, as in
        # hundreds of objectives of the game's own quests. The doctor said "no marker" for Luna, the Main Quest's alias 0.
        folder = os.path.join(self.mod, "source", "spriggit", P, "Quests")
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                text = f.read()
            with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                f.write(text.replace("  - AliasID: -1\n", "  - {}\n"))
        q = quest_doctor.read_quests(os.path.dirname(folder))["MPM_TQ_Quest"]
        self.assertEqual({o.index: o.targets for o in q.objectives}, {10: [1], 20: [0], 30: []})
        code, text = self.run_cli(FakeGame())
        self.assertEqual(self.findings(text), [])

    def test_the_quest_as_the_plugin_defines_it(self):
        quests = quest_doctor.read_quests(os.path.join(self.mod, "source", "spriggit", P),
                                          [os.path.join(self.mod, "mod", "Source", "Scripts")])
        q = quests["MPM_TQ_Quest"]
        self.assertEqual(q.name, "The Test Dusk")
        self.assertEqual([s.index for s in q.stages], [0, 10, 20, 30, 200])
        self.assertTrue(q.stages[-1].completes)
        self.assertEqual({o.index: o.targets for o in q.objectives}, {10: [1], 20: [None], 30: []})
        self.assertEqual(sorted(q.aliases), [0, 1, 2, 3])
        self.assertEqual(q.aliases[0].name, "Luna")
        self.assertEqual(q.aliases[0].forced, fk(0x801))
        self.assertIn("Optional", q.aliases[2].flags)
        self.assertEqual(q.aliases[3].fill, "conditions")
        scene = q.scenes[0]
        self.assertEqual((scene.edid, scene.phases), ("MPM_TQ_DuskScene", 2))
        first = scene.actions[0]
        self.assertEqual((first.index, first.actor, first.start, first.kind), (1, 0, 0, "Dialogue"))
        self.assertEqual(first.line, "The moths are coming.")
        self.assertEqual(scene.actions[2].kind, "Package")
        self.assertIn("DialoguePause", scene.actor_flags[0])
        self.assertTrue(any("MPM_TQ_Book" in s and "myQuest" in s for s in q.started_by))
        self.assertIn(30, q.stage_setters)
        self.assertIn("TIF__00000813.psc", q.stage_setters[30][0])
        self.assertIn(10, q.stage_setters)         # the book's myStage property
        self.assertEqual(q.objective_shown_by[20], ["QF_MPM_TQ_Quest_00000800.psc"])

    def test_sqv_lines_say_whether_each_alias_is_filled(self):
        lines = ["Luna -> 'Luna' (FE046D64)", "Player -> 'Prisoner' (00000014)", "Letter -> NONE"]
        self.assertEqual(quest_doctor.alias_fill(lines, "Luna"), ("filled", "0xFE046D64"))
        self.assertEqual(quest_doctor.alias_fill(lines, "Player"), ("filled", "0x00000014"))
        self.assertEqual(quest_doctor.alias_fill(lines, "Letter"), ("empty", None))
        self.assertEqual(quest_doctor.alias_fill(lines, "LunaLetter"), ("unknown", None))
        self.assertEqual(quest_doctor.alias_fill([], "Luna"), ("unknown", None))

    def test_a_script_variable_named_like_the_alias_doesnt_decide(self):
        lines = ["Luna = None", "Letter = Alias Letter on quest MPM_TQ_Quest (FE000800)",
                 "Luna -> 'Luna' (FE046D64)", "Letter -> NONE"]
        self.assertEqual(quest_doctor.alias_fill(lines, "Luna"), ("filled", "0xFE046D64"))
        self.assertEqual(quest_doctor.alias_fill(lines, "Letter"), ("empty", None))

    def test_cant_tell_rather_than_a_wrong_empty(self):
        self.assertEqual(quest_doctor.alias_fill(["Letter -> 'Empty Bottle'"], "Letter"), ("unknown", None))
        self.assertEqual(quest_doctor.alias_fill(["Letter ->"], "Letter"), ("unknown", None))
        self.assertEqual(quest_doctor.alias_fill(["Letter -> '' (00000000)"], "Letter"), ("unknown", None))


class TheB5Stall(Base):
    def test_the_scene_waits_on_a_line_of_someone_sitting(self):
        game = FakeGame(scenes={"MPM_TQ_DuskScene": (True, set())},
                        actors={LUNA_REF: {"name": "Luna", "sit": 3, "package": "MPM_TQ_LunaSandbox"},
                                "0xFE000803": {"name": "Solvig"}})
        code, text = self.run_cli(game)
        self.assertEqual(code, 1, text)
        first = self.findings(text)[0]
        self.assertIn("MPM_TQ_DuskScene is running, phase 1 waits on Luna's line", first)
        self.assertIn("The moths are coming.", first)
        self.assertIn("Luna is sitting (furniture)", first)
        self.assertIn("MPM_TQ_LunaSandbox", first)
        self.assertIn("forbids sitting", first)
        self.assertTrue(game.only_read(), game.calls)

    def test_a_later_phase_waits_once_the_first_line_is_done(self):
        game = FakeGame(scenes={"MPM_TQ_DuskScene": (True, {1})},
                        actors={LUNA_REF: {"name": "Luna", "dialogue": True}, "0xFE000803": {"name": "Solvig"}})
        code, text = self.run_cli(game)
        first = self.findings(text)[0]
        self.assertIn("phase 2 waits on Luna's line (action 2", first)
        self.assertIn("talking with the player", first)


class QuestNotStarted(Base):
    def test_says_it_isnt_running_and_what_starts_it(self):
        game = FakeGame(running=False, stage=0, done=(), objectives={}, sqv=["MPM_TQ_Quest (FE000800)"])
        code, text = self.run_cli(game)
        self.assertEqual(code, 1, text)
        first = self.findings(text)[0]
        self.assertIn("isn't running", first)
        self.assertIn("MPM_TQ_Book", text)
        self.assertIn("myQuest", text)
        self.assertTrue(any("Solvig" in f and "Optional" in f for f in self.findings(text)), text)

    def test_a_run_once_quest_that_stopped(self):
        game = FakeGame(running=False, stage=20, done=(0, 10, 20))
        code, text = self.run_cli(game)
        self.assertIn("Run Once", self.findings(text)[0])

    def test_completed(self):
        game = FakeGame(running=False, completed=True, stage=200, done=(0, 10, 20, 30, 200))
        code, text = self.run_cli(game)
        self.assertIn("completed", self.findings(text)[0])


class TheGameDoesntKnowTheQuest(Base):
    """Its plugin is off in Mod Dev (or the game runs an older build of it): nothing about the quest can be
    read. That isn't "nothing found wrong"."""

    def check(self, game):
        code, text = self.run_cli(game)
        self.assertEqual(code, 1, text)
        self.assertNotIn("Nothing found wrong", text)
        found = self.findings(text)
        self.assertEqual(len(found), 1, text)
        self.assertIn("the game doesn't know this quest", found[0])
        self.assertIn("is its plugin on in Mod Dev?", found[0])
        self.assertIn("Running: can't tell; completed: can't tell; stage: can't tell", text)
        self.assertNotIn("What comes next", text)
        self.assertTrue(game.only_read(), game.calls)

    def test_devbench_refuses_every_call_on_it(self):
        self.check(FakeGame(known="error", sqv=[]))

    def test_devbench_answers_every_call_on_it_with_nothing(self):
        self.check(FakeGame(known="nothing", sqv=["Unknown quest"]))


class AHealthyQuest(Base):
    """A quest that runs as it should has later stages to come: that isn't something wrong."""
    HEALTHY = dict(objectives={10: (True, False)})      # objective 10 shown, its marker on a filled alias

    def test_nothing_wrong_and_the_next_stage_under_its_own_heading(self):
        code, text = self.run_cli(FakeGame(**self.HEALTHY))
        self.assertEqual(code, 0, text)
        self.assertIn("Nothing found wrong.", text)
        self.assertNotIn("What's wrong", text)
        self.assertEqual(self.under(text, "What comes next"),
                         ["the next stage is 30: it is set in: TIF__00000813.psc"])

    def test_the_next_stage_isnt_among_whats_wrong(self):
        code, text = self.run_cli(FakeGame())           # objective 20 is shown and has no marker
        self.assertEqual(code, 1, text)
        self.assertTrue(self.findings(text), text)
        self.assertFalse([f for f in self.findings(text) if "next stage" in f], text)
        self.assertEqual(self.under(text, "What comes next"),
                         ["the next stage is 30: it is set in: TIF__00000813.psc"])

    def test_a_scene_line_that_may_just_be_playing_is_worth_a_look_not_wrong(self):
        """The scene waits on Luna's line and Luna stands free: likely the line is being said right now."""
        code, text = self.run_cli(FakeGame(scenes={"MPM_TQ_DuskScene": (True, set())}, **self.HEALTHY))
        self.assertEqual(code, 0, text)
        self.assertIn("Nothing found wrong.", text)
        self.assertNotIn("What's wrong", text)
        look = self.under(text, "Worth a look (may be nothing)")
        self.assertEqual(len(look), 1, text)
        self.assertIn("phase 1 waits on Luna's line", look[0])
        self.assertIn("Luna is free", look[0])


class AliasEmpty(Base):
    def test_a_required_alias_that_is_empty(self):
        game = FakeGame(sqv=["Luna -> 'Luna' (FE000801)", "MillMarker -> (FE000802)", "Letter -> NONE", "Solvig -> NONE"])
        code, text = self.run_cli(game)
        self.assertEqual(code, 1, text)
        found = [f for f in self.findings(text) if "Solvig" in f]
        self.assertTrue(found, text)
        self.assertIn("empty", found[0])
        self.assertIn("not Optional", found[0])
        # an Optional alias left empty isn't a problem
        self.assertFalse(any("alias 2 Letter" in f for f in self.findings(text)), text)

    def test_an_alias_that_cant_be_read_is_said(self):
        game = FakeGame(sqv=["nothing useful"])
        code, text = self.run_cli(game)
        self.assertIn("can't tell", text)

    def test_an_alias_line_the_kit_cant_read_is_shown_as_sqv_wrote_it(self):
        game = FakeGame(sqv=["Luna -> 'Luna'", "MillMarker -> (FE000802)", "Letter -> NONE", "Solvig -> NONE"])
        code, text = self.run_cli(game)
        self.assertIn("Alias 0 Luna: can't tell (sqv MPM_TQ_Quest says: 'Luna')", text)
        self.assertNotIn("couldn't read the aliases", text)        # the others were read


class TheRawSqvLines(Base):
    """What the console answered to sqv is kept in builds\\quest-doctor, so its real layout can be seen."""

    def test_kept_in_the_builds_folder(self):
        game = FakeGame()
        code, text = self.run_cli(game)
        with open(self.raw, encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines(), game.sqv)
        self.assertNotIn("couldn't read the aliases", text)
        self.assertTrue(game.only_read(), game.calls)

    def test_says_once_when_no_alias_can_be_read(self):
        code, text = self.run_cli(FakeGame(sqv=["nothing useful"]))
        self.assertEqual(text.count("couldn't read the aliases from sqv MPM_TQ_Quest"), 1, text)
        self.assertIn("the raw text is in " + self.raw, text)

    def test_no_lines_at_all_is_said_once_and_the_answer_kept(self):
        code, text = self.run_cli(FakeGame(sqv=[]))
        self.assertNotIn("couldn't read the aliases", text)
        self.assertEqual(text.count("gave no lines back for sqv MPM_TQ_Quest"), 1, text)
        with open(self.raw, encoding="utf-8") as f:
            self.assertIn("no lines in DevBench's answer", f.read())

    def test_a_console_that_doesnt_answer_keeps_nothing(self):
        game = FakeGame()
        answer = game.tool

        def no_console(name, options):
            if name == "console":
                raise ingame.Failed("console answered 500")
            return answer(name, options)
        game.tool = no_console
        code, text = self.run_cli(game)
        self.assertIn("console sqv MPM_TQ_Quest", text)             # among what couldn't be read
        self.assertFalse(os.path.exists(self.raw))
        self.assertNotIn("gave no lines back", text)

    def test_a_quest_without_aliases_has_none_to_read(self):
        q = quest_doctor.Quest("000800:" + P, "MPM_TQ_Plain", "", [], "", "", [], [], {})
        printed = io.StringIO()
        with redirect_stdout(printed):
            quest_doctor.print_live(q, quest_doctor.Live(sqv={"lines": ["MPM_TQ_Plain (FE000800)"]}), self.raw)
        self.assertNotIn("couldn't read the aliases", printed.getvalue())

    def test_nothing_is_kept_without_the_game(self):
        self.run_cli(FakeGame(up=False))
        self.run_cli(FakeGame(loaded=False))
        self.assertFalse(os.path.exists(os.path.dirname(self.raw)))


class ObjectiveWithoutMarker(Base):
    def test_a_shown_objective_with_no_target(self):
        game = FakeGame(objectives={10: (True, True), 20: (True, False)})
        code, text = self.run_cli(game)
        self.assertEqual(code, 1, text)
        self.assertTrue(any("objective 20" in f and "no target" in f for f in self.findings(text)), text)

    def test_a_shown_objective_whose_target_alias_is_empty(self):
        game = FakeGame(objectives={10: (True, False)},
                        sqv=["Luna -> 'Luna' (FE000801)", "MillMarker -> NONE", "Letter -> NONE", "Solvig -> (FE000803)"])
        code, text = self.run_cli(game)
        self.assertTrue(any("objective 10" in f and "MillMarker" in f and "empty" in f for f in self.findings(text)), text)

    def test_no_objective_shown_names_what_should_show_it(self):
        game = FakeGame(stage=20, objectives={10: (True, True)})
        code, text = self.run_cli(game)
        found = [f for f in self.findings(text) if "no objective is shown" in f]
        self.assertTrue(found, text)
        self.assertIn("QF_MPM_TQ_Quest_00000800.psc", found[0])


class NoGame(Base):
    def test_the_plugins_part_without_the_game(self):
        code, text = self.run_cli(FakeGame(up=False))
        self.assertEqual(code, 0, text)
        self.assertIn("isn't running", text)
        for word in ("MPM_TQ_Quest", "The Test Dusk", "Run Once", "200", "Wait with Luna until dark",
                     "Luna", "forced reference", "MPM_TQ_DuskScene", "2 phases", "The moths are coming.", "MPM_TQ_Book"):
            self.assertIn(word, text)
        self.assertNotIn("What's wrong", text)

    def test_no_save_loaded(self):
        game = FakeGame(loaded=False)
        code, text = self.run_cli(game)
        self.assertEqual(code, 0, text)
        self.assertIn("no save is loaded", text)
        self.assertEqual([n for n, _ in game.calls], ["inspect"])


class TheReportAsText(Base):
    """For a caller that keeps the report (mpm test, at a failed test: mpm/doctor_on_failure.py)."""

    def quest(self):
        return quest_doctor.read_quests(os.path.join(self.mod, "source", "spriggit", P))["MPM_TQ_Quest"]

    def test_the_same_text_as_run_prints_and_the_findings(self):
        printed = io.StringIO()
        with redirect_stdout(printed):
            code = quest_doctor.run(self.quest(), FakeGame())
        nothing = io.StringIO()
        with redirect_stdout(nothing):
            text, findings, why_not = quest_doctor.as_text(self.quest(), FakeGame())
        self.assertEqual(text, printed.getvalue())
        self.assertEqual(nothing.getvalue(), "")        # it prints nothing itself
        self.assertEqual(code, 1)
        self.assertEqual([f.rank for f in findings], [2])
        self.assertIn("objective 20", findings[0].text)
        self.assertEqual(why_not, "")

    def test_nothing_wrong_is_an_empty_list(self):
        text, findings, why_not = quest_doctor.as_text(self.quest(), FakeGame(objectives={10: (True, False)}))
        self.assertIn("Nothing found wrong.", text)
        self.assertEqual((findings, why_not), ([], ""))

    def test_no_findings_at_all_when_the_game_couldnt_be_read(self):
        text, findings, why_not = quest_doctor.as_text(self.quest(), FakeGame(loaded=False))
        self.assertIsNone(findings)             # not "nothing wrong": it wasn't looked at
        self.assertIn("no save is loaded", why_not)
        self.assertIn(why_not, text)
        text, findings, why_not = quest_doctor.as_text(self.quest(), FakeGame(up=False))
        self.assertIsNone(findings)
        self.assertIn("isn't running", why_not)

    def test_the_raw_sqv_lines_are_kept_where_asked(self):
        quest_doctor.as_text(self.quest(), FakeGame(), self.builds)
        self.assertTrue(os.path.isfile(os.path.join(self.builds, "sqv MPM_TQ_Quest.txt")))


class Choosing(Base):
    def test_several_quests_need_quest(self):
        make_mod(self.repo, two_quests=True)
        code, text = self.run_cli(FakeGame(up=False))
        self.assertEqual(code, 0, text)            # only one has stages: that one
        self.assertIn("MPM_TQ_Quest", text)

    def test_a_helper_quest_with_stages_but_no_objectives_is_passed_over(self):
        """The main quest since F5: Mora's and the whispers' quests have stages, only The Last Dusk has objectives."""
        def quest(edid, stages, objectives):
            return quest_doctor.Quest(fk(0x900), edid, "", [], "", "", stages, objectives, {})
        main, helper = quest("MPM_TQ_Quest", [1], [1]), quest("MPM_TQ_Mora", [1], [])
        chosen, note = quest_doctor.choose({q.edid: q for q in (helper, main)})
        self.assertIs(chosen, main)
        self.assertIn("MPM_TQ_Mora", note)
        second = quest("MPM_TQ_Second", [1], [1])
        with self.assertRaises(LookupError):
            quest_doctor.choose({q.edid: q for q in (helper, main, second)})

    def test_an_unknown_quest_is_refused(self):
        code, text = self.run_cli(FakeGame(up=False), "--quest", "MPM_Nope")
        self.assertEqual(code, 2, text)
        self.assertIn("Refused", text)
        self.assertIn("MPM_TQ_Quest", text)

    def test_quest_by_name(self):
        make_mod(self.repo, two_quests=True)
        code, text = self.run_cli(FakeGame(up=False), "--quest", "MPM_TQ_TalkCheck")
        self.assertEqual(code, 0, text)
        self.assertIn("Talker", text)

    def test_no_spriggit_text_is_refused(self):
        import shutil
        shutil.rmtree(os.path.join(self.mod, "source"))
        code, text = self.run_cli(FakeGame(up=False))
        self.assertEqual(code, 2, text)
        self.assertIn("spriggit save", text)


@unittest.skipUnless(REPO and os.path.isdir(os.path.join(REPO, "main-quest", "source", "spriggit")),
                     "MPM_MODS_REPO isn't set to a clone of moth-priest-mods")
class RealMainQuest(unittest.TestCase):
    def test_reads_the_main_quest(self):
        texts = os.path.join(REPO, "main-quest", "source", "spriggit")
        plugin = [name for name in os.listdir(texts) if name.endswith(".esp")]
        self.assertEqual(len(plugin), 1)        # by its ending: the plugin got its real name on 1 Jan 2027
        text = os.path.join(texts, plugin[0])
        q = quest_doctor.read_quests(text, [os.path.join(REPO, "main-quest", "mod", "Source", "Scripts")])["MPM_MQ_Quest"]
        self.assertEqual(q.aliases[0].name, "Luna")
        dusk = next(s for s in q.scenes if s.edid == "MPM_MQ_DuskScene")
        self.assertEqual(dusk.phases, 3)
        self.assertTrue(q.stages and q.objectives)
        printed = io.StringIO()
        with redirect_stdout(printed):
            quest_doctor.print_plugin(q)
        self.assertIn("The Last Dusk", printed.getvalue())


if __name__ == "__main__":
    unittest.main()
