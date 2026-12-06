"""mpm dialogue build: the dialogue text (mpm/dialogue.py) as records in a plugin's Spriggit text.
Plan step 6c. The YAML layout copies what Spriggit 0.41 wrote for an official plugin's dialogue and what it
built and read back from hand-written files on 5 Dec (step 6a). Spriggit itself isn't run here (GitHub
has none); the PC run is in the PR."""
import argparse
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import config, dialogue, dialogue_build  # noqa: E402
from mpm.commands import dialogue as dialogue_command  # noqa: E402
from helpers import write  # noqa: E402
from test_dialogue import GOOD, GREETING  # noqa: E402

PLUGIN = "Moth Priest - Main Quest.esp"


def a_text(small=True, extra=None):
    """A plugin's Spriggit text with Luna, Shelur and the companion global, the way Spriggit writes it."""
    d = tempfile.mkdtemp(prefix="mpm-sprtext-")
    flags = "  Flags:\n  - Small\n" if small else ""
    files = {
        "RecordData.yaml": f"SpriggitSource:\n  PackageName: Spriggit.Yaml.Skyrim\n  Version: 0.41\n"
                           f"ModKey: {PLUGIN}\nGameRelease: SkyrimSE\nModHeader:\n{flags}  Author: SilentSilo45\n",
        f"Npcs/MPM_MQ_Luna - 000801_{PLUGIN}.yaml": f"FormKey: 000801:{PLUGIN}\nEditorID: MPM_MQ_Luna\n",
        f"Npcs/MPM_MQ_Shelur - 000802_{PLUGIN}.yaml": f"FormKey: 000802:{PLUGIN}\nEditorID: MPM_MQ_Shelur\n",
        f"Globals/MPM_MQ_ActiveCompanion - 000803_{PLUGIN}.yaml":
            f"FormKey: 000803:{PLUGIN}\nEditorID: MPM_MQ_ActiveCompanion\n",
    }
    files.update(extra or {})
    for rel, text in files.items():
        write(os.path.join(d, *rel.split("/")), text.encode())
    return d


def dialogues(text=GOOD):
    d, problems = dialogue.parse(text, "luna.md")
    assert not [p for p in problems if p.level == "error"], problems
    return [d]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def topic_dir(text_dir, editor_id):
    found = [n for n in os.listdir(os.path.join(text_dir, "DialogTopics")) if n.startswith(editor_id + " - ")]
    assert len(found) == 1, found
    return os.path.join(text_dir, "DialogTopics", found[0])


class Build(unittest.TestCase):
    def build(self, text_dir, ids=None, text=GOOD):
        result = dialogue_build.plan(text_dir, dialogues(text), ids or {})
        dialogue_build.write(text_dir, result)
        return result

    def test_records_in_spriggits_layout(self):
        t = a_text()
        r = self.build(t)
        self.assertEqual(r.errors, [])
        ask = topic_dir(t, "MPM_MQ_LunaAskScroll")
        data = read(os.path.join(ask, "RecordData.yaml"))
        self.assertIn("EditorID: MPM_MQ_LunaAskScroll", data)
        self.assertIn('Value: "What is the Scroll of the Last Dusk?"', data)
        self.assertIn("SubtypeName: CUST", data)
        self.assertEqual(len(os.listdir(os.path.join(ask, "Responses"))), 2)
        branches = os.listdir(os.path.join(t, "DialogBranches"))
        self.assertEqual(len(branches), 2)
        self.assertTrue(any(b.startswith("MPM_MQ_LunaAskScrollBranch - ") for b in branches))

    def test_new_ids_after_the_plugins_own(self):
        t = a_text()
        r = self.build(t)
        used = sorted(int(v, 16) for v in r.ids.values())
        self.assertEqual(used[0], 0x804)                      # after Luna, Shelur and the global
        self.assertEqual(used, list(range(0x804, 0x804 + len(used))))

    # A placed reference lives inside a vanilla cell's file, under the cell's own (Skyrim.esm) FormKey,
    # the way Spriggit wrote Luna's in MorthalExterior01 (6 Dec): the build gave the quest its ID.
    PLACED = {"Worldspaces/Tamriel - 00003C_Skyrim.esm/-1, 0/-2, 1/MorthalExterior01 - 0093BE_Skyrim.esm/"
              "RecordData.yaml":
              "FormKey: 0093BE:Skyrim.esm\nEditorID: MorthalExterior01\nTemporary:\n"
              f"- MutagenObjectType: PlacedNpc\n  FormKey: 000810:{PLUGIN}\n  EditorID: MPM_MQ_LunaRef\n"
              f"  Base: 000801:{PLUGIN}\n"}

    def test_new_ids_after_a_placed_reference_in_a_vanilla_cell(self):
        r = self.build(a_text(extra=self.PLACED))
        used = sorted(int(v, 16) for v in r.ids.values())
        self.assertEqual(used[0], 0x811)

    def test_an_id_in_ids_json_now_used_by_a_placed_reference(self):
        r = dialogue_build.plan(a_text(extra=self.PLACED), dialogues(), {"MPM_MQ_LunaAskScroll": "000810"})
        self.assertTrue(any("000810" in e and "MPM_MQ_LunaRef" in e for e in r.errors), r.errors)

    def test_ids_kept_between_builds(self):
        first = self.build(a_text()).ids
        again = self.build(a_text(), ids=dict(first)).ids
        self.assertEqual(first, again)

    def test_an_added_line_gets_a_new_id_and_the_others_keep_theirs(self):
        first = self.build(a_text()).ids
        more = GOOD.replace("Luna: I told you already.", "Luna: Ask Shelur.\n\nLuna: I told you already.")
        again = self.build(a_text(), ids=dict(first), text=more).ids
        for key, value in first.items():
            self.assertEqual(again[key], value, key)
        new = set(again) - set(first)
        self.assertEqual(len(new), 1)
        self.assertGreater(int(again[new.pop()], 16), max(int(v, 16) for v in first.values()))

    def test_a_line_with_its_conditions(self):
        t = a_text()
        r = self.build(t)
        ask = topic_dir(t, "MPM_MQ_LunaAskScroll")
        first_id = r.ids["MPM_MQ_LunaAskScroll|Luna|It was my grandmother's."]
        info = read(os.path.join(ask, "Responses", f"{first_id}_{PLUGIN}.yaml"))
        self.assertIn(f"FormKey: {first_id}:{PLUGIN}", info)
        self.assertIn("  - Goodbye", info)
        self.assertIn("  - SayOnce", info)
        self.assertIn("PreviousDialog: Null", info)
        self.assertIn('Value: "She kept it under the lamp."', info)
        self.assertIn("ResponseNumber: 2", info)
        self.assertIn('ScriptNotes: "whispered"', info)
        # the speaker, then the stage range
        self.assertIn(f"MutagenObjectType: GetIsIDConditionData\n    Object: 000801:{PLUGIN}", info)
        quest = r.ids["MPM_MQ_Quest"]
        self.assertIn(f"CompareOperator: GreaterThanOrEqualTo\n  Data:\n    MutagenObjectType: GetStageConditionData\n"
                      f"    Quest: {quest}:{PLUGIN}\n  ComparisonValue: 20", info)
        self.assertIn("CompareOperator: LessThanOrEqualTo", info)

    def test_a_line_without_flags_says_so_as_the_ck_does(self):
        # A CK save writes "Flags: {}" on a line with none (seen 5 Dec): written too, a CK save shows no diff.
        t = a_text()
        r = self.build(t)
        second = r.ids["MPM_MQ_LunaAskScroll|Luna|I told you already."]
        info = read(os.path.join(topic_dir(t, "MPM_MQ_LunaAskScroll"), "Responses", f"{second}_{PLUGIN}.yaml"))
        self.assertIn(f"FormKey: {second}:{PLUGIN}\nFlags: {{}}\nPreviousDialog: ", info)

    def test_a_vanilla_line_is_a_shared_line(self):
        # 'voice: vanilla <form key>': the line points at the game's own line (DNAM, Mutagen's ResponseData)
        # and has no responses of its own: the game says the vanilla line's text with its voice file.
        text = GOOD.replace("when: stage done 10", "voice: vanilla 0e0cba:Skyrim.esm\nwhen: stage done 10")
        t = a_text()
        r = self.build(t, text=text)
        self.assertEqual(r.errors, [])
        line = r.ids["MPM_MQ_ShelurHello|Shelur|An old priest. Leave me be."]
        info = read(os.path.join(topic_dir(t, "MPM_MQ_ShelurHello"), "Responses", f"{line}_{PLUGIN}.yaml"))
        self.assertIn("FavorLevel: None\nResponseData: 0E0CBA:Skyrim.esm\nConditions:\n", info)
        self.assertNotIn("Responses:", info)
        self.assertNotIn("Leave me be", info)
        self.assertIn("GetStageDoneConditionData", info)                # its conditions stay

    def test_the_header_gets_intv_as_the_ck_writes_it(self):
        t = a_text()
        self.build(t)
        head = read(os.path.join(t, "RecordData.yaml"))
        self.assertTrue(head.endswith("  Author: SilentSilo45\n  INTV: 1\n"), head)
        self.build(t)                                       # a second build: still once
        self.assertEqual(read(os.path.join(t, "RecordData.yaml")).count("INTV"), 1)

    def test_intv_goes_before_incc_and_a_plugins_own_is_kept(self):
        head = ("ModKey: X.esp\nModHeader:\n  Author: A\n  MasterReferences:\n  - Master: Skyrim.esm\n"
                "    FileSize: 0\n  INCC: 3\n")
        self.assertEqual(dialogue_build.header_text(head),
                         head.replace("  INCC: 3\n", "  INTV: 1\n  INCC: 3\n"))
        own = "ModKey: X.esp\nModHeader:\n  Author: A\n  INTV: 174\n"
        self.assertEqual(dialogue_build.header_text(own), own)

    def test_the_second_line_follows_the_first(self):
        t = a_text()
        r = self.build(t)
        first = r.ids["MPM_MQ_LunaAskScroll|Luna|It was my grandmother's."]
        second = r.ids["MPM_MQ_LunaAskScroll|Luna|I told you already."]
        info = read(os.path.join(topic_dir(t, "MPM_MQ_LunaAskScroll"), "Responses", f"{second}_{PLUGIN}.yaml"))
        self.assertIn(f"PreviousDialog: {first}:{PLUGIN}", info)
        self.assertIn(f"MutagenObjectType: GetGlobalValueConditionData\n    Global: 000803:{PLUGIN}", info)

    def test_stage_done_and_not_done(self):
        t = a_text()
        r = self.build(t)
        line = r.ids["MPM_MQ_ShelurHello|Shelur|An old priest. Leave me be."]
        info = read(os.path.join(topic_dir(t, "MPM_MQ_ShelurHello"), "Responses", f"{line}_{PLUGIN}.yaml"))
        self.assertIn("GetStageDoneConditionData\n"
                      f"    Quest: {r.ids['MPM_MQ_Quest']}:{PLUGIN}\n    Stage: 10\n  ComparisonValue: 1", info)
        self.assertIn("    Stage: 50\n  ComparisonValue: 0", info)

    def test_then_stage_is_a_fragment_script(self):
        t = a_text()
        r = self.build(t)
        first = r.ids["MPM_MQ_LunaAskScroll|Luna|It was my grandmother's."]
        name = f"MPM_MQ_Quest_TIF_{first}"
        self.assertIn(name, r.scripts)
        source = r.scripts[name]
        self.assertIn(f"Scriptname {name} Extends TopicInfo Hidden", source)
        self.assertIn("GetOwningQuest().SetStage(40)", source)
        info = read(os.path.join(topic_dir(t, "MPM_MQ_LunaAskScroll"), "Responses", f"{first}_{PLUGIN}.yaml"))
        self.assertIn(f"ScriptFragments:\n    MutagenObjectType: ScriptFragments\n    FileName: {name}\n    OnEnd:", info)
        self.assertEqual(len(r.scripts), 1)

    def test_a_missing_quest_is_made_with_its_stages(self):
        t = a_text()
        r = self.build(t)
        quests = os.listdir(os.path.join(t, "Quests"))
        self.assertEqual(quests, [f"MPM_MQ_Quest - {r.ids['MPM_MQ_Quest']}_{PLUGIN}.yaml"])
        q = read(os.path.join(t, "Quests", quests[0]))
        for stage in (10, 20, 30, 40, 50):
            self.assertIn(f"- Index: {stage}\n", q)
        self.assertTrue(any("MPM_MQ_Quest" in n and "new" in n for n in r.notes), r.notes)

    def test_an_existing_quest_is_left_alone(self):
        quest = f"FormKey: 000900:{PLUGIN}\nEditorID: MPM_MQ_Quest\nStages:\n- Index: 10\n"
        t = a_text(extra={f"Quests/MPM_MQ_Quest - 000900_{PLUGIN}.yaml": quest})
        r = self.build(t)
        self.assertEqual(r.ids["MPM_MQ_Quest"], "000900")
        self.assertEqual(read(os.path.join(t, "Quests", f"MPM_MQ_Quest - 000900_{PLUGIN}.yaml")), quest)

    def test_a_topic_made_before_is_replaced_by_the_text(self):
        old = {f"DialogTopics/MPM_MQ_ShelurHello - 000950_{PLUGIN}/RecordData.yaml":
               f"FormKey: 000950:{PLUGIN}\nEditorID: MPM_MQ_ShelurHello\n",
               f"DialogTopics/MPM_MQ_ShelurHello - 000950_{PLUGIN}/Responses/000951_{PLUGIN}.yaml":
               f"FormKey: 000951:{PLUGIN}\n"}
        t = a_text(extra=old)
        r = self.build(t)
        self.assertEqual(r.ids["MPM_MQ_ShelurHello"], "000950")    # the topic keeps its ID
        folder = topic_dir(t, "MPM_MQ_ShelurHello")
        self.assertNotIn(f"000951_{PLUGIN}.yaml", os.listdir(os.path.join(folder, "Responses")))
        self.assertTrue(any("000951" in n for n in r.notes), r.notes)   # says a line made elsewhere went

    def test_a_greeting_is_a_hello_topic_as_the_ck_makes_it(self):
        # as HearthFires.esm's Hello topics (BYOHRelationshipAdoptable_Hellos, 6 Dec): Misc, Hello, no branch
        t = a_text()
        r = self.build(t, text=GOOD + GREETING)
        self.assertEqual(r.errors, [])
        hellos = topic_dir(t, "MPM_MQ_Hellos")
        data = read(os.path.join(hellos, "RecordData.yaml"))
        self.assertEqual(data, f"FormKey: {r.ids['MPM_MQ_Hellos']}:{PLUGIN}\nEditorID: MPM_MQ_Hellos\n"
                               f"Quest: {r.ids['MPM_MQ_Quest']}:{PLUGIN}\nCategory: Misc\nSubtype: Hello\n"
                               "SubtypeName: HELO\n")
        self.assertEqual(len(os.listdir(os.path.join(hellos, "Responses"))), 2)
        branches = os.listdir(os.path.join(t, "DialogBranches"))
        self.assertFalse(any("Hellos" in b for b in branches), branches)
        self.assertNotIn("MPM_MQ_HellosBranch", r.ids)

    def test_a_topic_that_becomes_a_greeting_loses_its_branch(self):
        t = a_text()
        as_player = GOOD + GREETING.replace(" (greeting)", "\n> Player: Hello?")
        first = self.build(t, text=as_player).ids
        self.assertIn("MPM_MQ_HellosBranch", first)
        self.build(t, ids=dict(first), text=GOOD + GREETING)
        branches = os.listdir(os.path.join(t, "DialogBranches"))
        self.assertFalse(any("Hellos" in b for b in branches), branches)

    def test_text_that_yaml_must_quote(self):
        t = a_text()
        tricky = GOOD.replace("Leave me be.", 'Leave: me "be" # now \\ ok')
        r = self.build(t, text=tricky)
        key = [k for k in r.ids if k.startswith("MPM_MQ_ShelurHello|")][0]
        info = read(os.path.join(topic_dir(t, "MPM_MQ_ShelurHello"), "Responses", f"{r.ids[key]}_{PLUGIN}.yaml"))
        self.assertIn('Value: "An old priest. Leave: me \\"be\\" # now \\\\ ok"', info)


class Refusals(unittest.TestCase):
    def errors(self, text_dir, ids=None, text=GOOD):
        return dialogue_build.plan(text_dir, dialogues(text), ids or {}).errors

    def test_a_speaker_not_in_the_plugin(self):
        errs = self.errors(a_text(), text=GOOD.replace("| MPM_MQ_Shelur |", "| MPM_MQ_Sheluur |"))
        self.assertTrue(any("MPM_MQ_Sheluur" in e for e in errs), errs)

    def test_a_speaker_from_a_master_by_form_key(self):
        errs = self.errors(a_text(), text=GOOD.replace("| MPM_MQ_Shelur |", "| 01A6B1:Skyrim.esm |"))
        self.assertEqual(errs, [])

    def test_a_global_not_in_the_plugin(self):
        errs = self.errors(a_text(), text=GOOD.replace("global MPM_MQ_ActiveCompanion", "global MPM_MQ_Nope"))
        self.assertTrue(any("MPM_MQ_Nope" in e for e in errs), errs)

    def test_an_id_now_used_by_another_record(self):
        clash = {f"Books/MPM_MQ_Note - 000804_{PLUGIN}.yaml": f"FormKey: 000804:{PLUGIN}\nEditorID: MPM_MQ_Note\n"}
        errs = self.errors(a_text(extra=clash), ids={"MPM_MQ_LunaAskScroll": "000804"})
        self.assertTrue(any("000804" in e and "MPM_MQ_Note" in e for e in errs), errs)

    def test_a_light_plugin_runs_out_of_ids(self):
        full = {f"Books/MPM_MQ_Last - 000FFE_{PLUGIN}.yaml": f"FormKey: 000FFE:{PLUGIN}\nEditorID: MPM_MQ_Last\n"}
        errs = self.errors(a_text(extra=full))
        self.assertTrue(any("0xFFF" in e for e in errs), errs)

    def test_a_full_plugin_can_go_past_fff(self):
        full = {f"Books/MPM_MQ_Last - 000FFE_{PLUGIN}.yaml": f"FormKey: 000FFE:{PLUGIN}\nEditorID: MPM_MQ_Last\n"}
        self.assertEqual(self.errors(a_text(small=False, extra=full)), [])


class Command(unittest.TestCase):
    def a_mod(self, text=GOOD):
        folder = tempfile.mkdtemp(prefix="mpm-dlgmod-")
        write(os.path.join(folder, "mod", PLUGIN), b"TES4")
        write(os.path.join(folder, "dialogue", "luna.md"), text.encode())
        return folder

    def run_build(self, folder, cfg, **kw):
        args = argparse.Namespace(action="build", mod=folder, apply=kw.get("apply", False),
                                  force=kw.get("force", False))
        with redirect_stdout(io.StringIO()) as buf:
            code = dialogue_command.run(args, cfg)
        return code, buf.getvalue()

    def test_needs_spriggit(self):
        cfg = config.Config(builds=tempfile.mkdtemp())
        code, out = self.run_build(self.a_mod(), cfg)
        self.assertEqual(code, 2, out)
        self.assertIn("Spriggit", out)

    def test_refuses_text_with_errors(self):
        cfg = config.Config(builds=tempfile.mkdtemp(), spriggit=sys.executable)
        code, out = self.run_build(self.a_mod(GOOD.replace("stage 20-30", "stgae 20-30")), cfg)
        self.assertEqual(code, 1, out)
        self.assertIn("luna.md:15", out)

    def built(self, compile_scripts, leftover=None, force=False):
        """dialogue build --apply with Spriggit and the compiler pretended: (code, output, out folder).
        leftover: a file (path inside the out folder) there from an earlier build."""
        folder = self.a_mod()
        builds = tempfile.mkdtemp(prefix="mpm-builds-")
        cfg = config.Config(builds=builds, spriggit=sys.executable)
        made = os.path.join(builds, os.path.basename(folder), "dialogue")
        if leftover:
            write(os.path.join(made, leftover), b"keep me")

        def to_text(_exe, _plugin, out):
            src = a_text()
            os.makedirs(out, exist_ok=True)
            for top, _dirs, files in os.walk(src):
                for name in files:
                    rel = os.path.relpath(os.path.join(top, name), src)
                    write(os.path.join(out, rel), read(os.path.join(top, name)).encode())

        def to_plugin(_exe, _text, target, force=False):
            write(target, b"TES4")

        with mock.patch.object(dialogue_command.spriggit, "to_text", to_text), \
                mock.patch.object(dialogue_command.spriggit, "to_plugin", to_plugin), \
                mock.patch.object(dialogue_command.papyrus, "compile_scripts", compile_scripts):
            code, out = self.run_build(folder, cfg, apply=True, force=force)
        return code, out, made

    def test_apply_compiles_the_fragments_next_to_the_plugin(self):
        # the folder is then a piece of the mod as it is: the plugin, Scripts\*.pex, Source\Scripts\*.psc
        calls = []

        def compile_scripts(cfg, sources, out, force=False):
            calls.append((sources, out, force))
            name = os.path.splitext(os.path.basename(os.listdir(sources[0])[0]))[0]
            write(os.path.join(out, name + ".pex"), b"PEX")
            return [os.path.join(out, name + ".pex")]

        code, out, made = self.built(compile_scripts)
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [([os.path.join(made, "Source", "Scripts")], os.path.join(made, "Scripts"), True)])
        self.assertTrue(os.path.isfile(os.path.join(made, PLUGIN)))
        self.assertTrue(any(n.endswith(".psc") for n in os.listdir(os.path.join(made, "Source", "Scripts"))))
        self.assertIn("compiled 1 fragment script(s)", out)
        self.assertIn("copy everything in", out)

    def test_without_the_compiler_the_build_still_works(self):
        def compile_scripts(cfg, sources, out, force=False):
            raise dialogue_command.papyrus.Refused("The Papyrus compiler isn't found")

        code, out, made = self.built(compile_scripts)
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(os.path.join(made, PLUGIN)))
        self.assertIn("not compiled: The Papyrus compiler isn't found", out)

    def test_apply_never_overwrites_an_earlier_build_without_force(self):
        # not only the plugin: a fragment's .psc or .pex from before is just as much someone's work
        def compile_scripts(cfg, sources, out, force=False):
            return []

        leftover = os.path.join("Source", "Scripts", "MPM_MQ_Quest_TIF_000D6B.psc")
        code, out, made = self.built(compile_scripts, leftover=leftover)
        self.assertEqual(code, 2, out)
        self.assertIn("--force", out)
        self.assertEqual(read(os.path.join(made, leftover)), "keep me")
        self.assertFalse(os.path.exists(os.path.join(made, PLUGIN)))
        code, out, made = self.built(compile_scripts, leftover=leftover, force=True)
        self.assertEqual(code, 0, out)

    def test_a_broken_ids_file_says_which_and_how_to_fix_it(self):
        folder = self.a_mod()
        ids = os.path.join(folder, "dialogue", "ids.json")
        write(ids, b'{"MPM_MQ_Quest": "000804",}')
        with self.assertRaises(ValueError) as caught:
            dialogue_build.load_ids(ids)
        self.assertIn(ids, str(caught.exception))
        self.assertIn("git", str(caught.exception))
        write(ids, b'["000804"]')
        with self.assertRaises(ValueError):
            dialogue_build.load_ids(ids)

    def test_ids_file_is_written_only_with_apply(self):
        folder = self.a_mod()
        ids = os.path.join(folder, "dialogue", "ids.json")
        got = dialogue_build.save_ids(ids, {"MPM_MQ_Quest": "000804"}, apply=False)
        self.assertFalse(got)
        self.assertFalse(os.path.exists(ids))
        self.assertTrue(dialogue_build.save_ids(ids, {"MPM_MQ_Quest": "000804"}, apply=True))
        self.assertEqual(json.loads(read(ids)), {"MPM_MQ_Quest": "000804"})


if __name__ == "__main__":
    unittest.main()
