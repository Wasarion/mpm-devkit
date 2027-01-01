# Working on the MPM dev kit (repository mpm-devkit)

The MPM dev kit is Wasarion's (Mercury71, SilentSilo45 on Nexus) set of command-line tools for making his Moth Priest family of Skyrim SE mods. The mods live in Wasarion/moth-priest-mods; the MO2 plugin Moth Priest lives in Wasarion/moth-priest and stays focused on mod lists. The goal: the best tool for Claude to make Skyrim mods with. He is learning GitHub and Python through these repos, so changes must be easy for him to follow.

## Rules for Claude sessions

- **Never push to `main` and never merge a pull request.** Work on a branch, open a PR, and stop. Wasarion reviews and merges every PR himself.
- One topic per PR. The PR body explains in plain words what changed, why, and how it was tested, and says what was *not* tested live on the PC.
- Run the tests before pushing and report the result in the PR:
  ```
  python tests/all.py
  ```
  (`--changed` runs only the test files for what you changed, for while you work.)
  With `MPM_MODS_REPO` pointing at a clone of moth-priest-mods, the checks against the real mods run too (GitHub's test run always does this).
- **Every PR gets one independent review before it is opened**, because a session that checks its own work tends to find what it expects. In this order:
  1. Run the tests (the command above) and commit.
  2. Start a subagent (the Agent tool) as the reviewer. It has not seen your session, which is the point. Its prompt gives only the branch to compare (`git diff origin/main...HEAD`), the list of changed files, and the task: "Read `CLAUDE.md` at the repository root, then look for bugs in this change and for anything that breaks its rules (personal paths, usernames, `mpm.local.json`, credits for borrowed code, tests for new commands)." Never put your reasons or your own opinion of the change in the prompt.
  3. When the PR changes only text (Markdown files, docstrings, comments), the reviewer also reads it as a newcomer who must follow it and points out every place they can't, since Wasarion is learning from these texts.
  4. Fix each finding that is a wrong result, a broken rule or a text he can't follow. Then run the tests again. Don't start a second review: one per PR is enough and keeps the cost in tokens down.
  5. Push and open the PR. In its body, under a heading `## Review`, write one line per finding: what it was, and either "fixed" or "left, because …".
- New commands need tests in `tests/`. Write the failing test first.
- Use the language that's best for the task. Python with only its standard library is the default (the PC runs Python 3.14; GitHub's tests run 3.12): it needs no installs and Wasarion can read it. When another language is clearly better (C++ or Rust for speed or for reading binary game files, say), use it, and say in the PR why, what it needs installed to build and run, and how GitHub's tests build and test it. Keep each such part a separate program in its own folder that `mpm` runs, with tests like the rest. Python packages from outside the standard library follow the same rule: only when clearly better, and said in the PR. External programs (xEdit, the Creation Kit's tools, Spriggit) are run as separate programs, never bundled.
- Programs that change files run in a scratch folder, refuse to overwrite without `--force`, and change nothing unless asked (read-only by default).
- Take the lock before starting the game, the CK or xEdit yourself (`py mpm.py lock take --owner NAME --for game|ck|xedit`), release it once the program has closed; if another session has it, wait (`--wait`) instead of starting anyway. For the game, `py mpm.py game start` and `py mpm.py game stop` take and release it for you.
- Mod work happens in the MO2 profile **Mod Dev** only. Never the Step Guide 3.0 profile, never another author's plugin as a target.
- Never commit `mpm.local.json` (paths, private words), and never put personal paths, usernames or email addresses in the repo.
- Bethesda's files (vanilla meshes, textures, sounds) are for reference on the PC only: never committed, never released.
- Code borrowed from other projects is credited in the module docstring, the README and the PR. The kit is MIT: only borrow MIT/BSD-style code (AgentCreationKit is MIT). Never copy GPL code into the kit; GPL programs (Spriggit) may only be run as separate programs.

## Plans

The plan for this kit is the project doc "t36 - MPM dev kit" in Wasarion's Step Guide project (a copy is in `H:\Modding\Documents\Moth Priest\Plans\` on his PC). What comes next is in its "Roadmap" section (and the ideas added under it); what's done is noted there with each PR. Read it before picking the next task, and add each merged PR to it.

## CK knowledge

Before any Creation Kit work (quests, dialogue, packages, navmesh, Papyrus), read Wasarion's CK knowledge base: `0 Start here.md` in `H:\Modding\Documents\Moth Priest\CK Knowledge\` on his PC. It has our rules, the traps that cost us time, a checklist for after each CK session, and one file per topic. It is written in our own words from the saved CK wiki pages and stays on the PC, not in this repo. Add each new CK lesson to it.
