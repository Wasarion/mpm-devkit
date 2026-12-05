import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mpm import dialogue_state, dialogue_voice, testrun  # noqa: E402
from helpers import write  # noqa: E402

PLUGIN = "Moth Priest - Probe.esp"
TEXT = """# Quest: MPM_DP_Quest

| Speaker | Editor ID | Voice type |
|---|---|---|
| Jonna | 0135ED:Skyrim.esm | FemaleCommoner |
| Luna | MPM_MQ_Luna | FemaleYoungEager |

## MPM_DP_JonnaMoths
> Player: Have you seen any moths tonight?

Jonna: Only the big grey ones. (tired)
Jonna: They sleep by the lamp.
when: stage 20-30
then: stage 40
flags: once

## MPM_DP_LunaScroll
> Player: What is the scroll?

Luna: My grandmother's.
when: stage done 10
"""


def a_mod(repo, text=TEXT, speakers=None, ids=None, voiced=()):
    """A mod 'probe' with dialogue text, mod.json, a plugin, ids.json and some voice files."""
    folder = os.path.join(repo, "probe")
    write(os.path.join(folder, "dialogue", "probe.md"), text)
    write(os.path.join(folder, "mod", PLUGIN), b"TES4")
    if speakers is not None:
        write(os.path.join(folder, "mod.json"), json.dumps({"dialogue": {"speakers": speakers}}))
    if ids is not None:
        write(os.path.join(folder, "dialogue", "ids.json"), json.dumps(ids))
    for voice_type, name in voiced:
        write(os.path.join(folder, "mod", "Sound", "Voice", PLUGIN, voice_type, name + ".fuz"), b"FUZE")
    return folder


IDS = {"MPM_DP_JonnaMoths|Jonna|Only the big grey ones.": "000803",
       "MPM_DP_LunaScroll|Luna|My grandmother's.": "000805"}


class State(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="mpm-mods-")
        self.builds = tempfile.mkdtemp(prefix="mpm-builds-")

    def test_no_dialogue_folder(self):
        os.makedirs(os.path.join(self.repo, "book"))
        self.assertIsNone(dialogue_state.mod_dialogue(self.repo, "book", self.builds))

    def test_topics_lines_and_what_they_say(self):
        a_mod(self.repo)
        d = dialogue_state.mod_dialogue(self.repo, "probe", self.builds)
        self.assertEqual(d["mod"], "probe")
        self.assertEqual(d["errors"], [])
        self.assertEqual([q["quest"] for q in d["files"]], ["MPM_DP_Quest"])
        moths, scroll = d["topics"]
        self.assertEqual(moths["editor_id"], "MPM_DP_JonnaMoths")
        self.assertEqual(moths["prompt"], "Have you seen any moths tonight?")
        [line] = moths["lines"]
        self.assertEqual(line["speaker"], "Jonna")
        self.assertEqual(line["where"], "probe.md:11")
        self.assertEqual([r["text"] for r in line["responses"]], ["Only the big grey ones.", "They sleep by the lamp."])
        self.assertEqual(line["responses"][0]["note"], "tired")
        self.assertEqual(line["when"], "stage 20-30")
        self.assertEqual(line["then"], 40)
        self.assertEqual(line["flags"], ["once"])
        self.assertEqual(scroll["lines"][0]["when"], "stage done 10")

    def test_voice_files(self):
        jonna_1 = dialogue_voice.file_name("MPM_DP_Quest", "MPM_DP_JonnaMoths", 0x803, 1)
        a_mod(self.repo, ids=IDS, voiced=[("FemaleCommoner", jonna_1)])
        d = dialogue_state.mod_dialogue(self.repo, "probe", self.builds)
        jonna = d["topics"][0]["lines"][0]["responses"]
        self.assertEqual([r["voice"] for r in jonna], ["have", "missing"])
        self.assertEqual(jonna[0]["file"], "FemaleCommoner\\" + jonna_1 + ".fuz")
        self.assertEqual(d["topics"][1]["lines"][0]["responses"][0]["voice"], "missing")
        self.assertEqual(d["counts"]["responses"], 3)
        self.assertEqual(d["counts"]["voiced"], 1)

    def test_no_form_id_yet_means_no_voice_name(self):
        a_mod(self.repo)
        d = dialogue_state.mod_dialogue(self.repo, "probe", self.builds)
        self.assertEqual({r["voice"] for t in d["topics"] for x in t["lines"] for r in x["responses"]}, {"no id"})

    def test_tests_and_their_last_result(self):
        a_mod(self.repo, speakers={"Jonna": "01AA62:Skyrim.esm", "Luna": "MPM_MQ_LunaRef"})
        run = testrun.Record(os.path.join(self.builds, "probe", "tests", "20261205-220000"), "probe",
                             ["dialogue MPM_DP_JonnaMoths: Jonna (probe.md:11)"])
        run.start_test("dialogue MPM_DP_JonnaMoths: Jonna (probe.md:11)", steps=1)
        run.step("talk to {speaker}")
        run.fail("'Have you seen any moths tonight?' isn't offered")
        run.finish(0, 1, [])
        d = dialogue_state.mod_dialogue(self.repo, "probe", self.builds)
        jonna = d["topics"][0]["lines"][0]["test"]
        self.assertEqual(jonna["state"], "failed")
        self.assertIn("isn't offered", jonna["why"])
        luna = d["topics"][1]["lines"][0]["test"]
        self.assertEqual(luna["state"], "none")
        self.assertIn("stage done", luna["why"])         # why no test was made
        self.assertEqual(d["counts"]["tests"], 1)
        self.assertEqual(d["counts"]["failed"], 1)

    def test_a_test_not_run_yet(self):
        a_mod(self.repo, speakers={"Jonna": "01AA62:Skyrim.esm"})
        d = dialogue_state.mod_dialogue(self.repo, "probe", self.builds)
        self.assertEqual(d["topics"][0]["lines"][0]["test"]["state"], "not run")

    def test_no_speakers_in_mod_json(self):
        a_mod(self.repo)
        d = dialogue_state.mod_dialogue(self.repo, "probe", self.builds)
        test = d["topics"][0]["lines"][0]["test"]
        self.assertEqual(test["state"], "none")
        self.assertIn("mod.json", test["why"])

    def test_problems_in_the_text(self):
        a_mod(self.repo, text=TEXT + "\nwhen: stage maybe\n")
        d = dialogue_state.mod_dialogue(self.repo, "probe", self.builds)
        self.assertEqual(len(d["errors"]), 1)
        self.assertIn("probe.md:", d["errors"][0])

    def test_every_mod_with_dialogue(self):
        a_mod(self.repo)
        os.makedirs(os.path.join(self.repo, "book"))
        self.assertEqual([d["mod"] for d in dialogue_state.all_mods(self.repo, self.builds)], ["probe"])
        self.assertEqual(dialogue_state.all_mods("", self.builds), [])


if __name__ == "__main__":
    unittest.main()
