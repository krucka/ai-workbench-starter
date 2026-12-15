# What changed in each version of the kit

For anyone whose workbench came from an older version. Find your version in your workbench's
`docs/setup-record.md`; everything above it here is new to you. Your agent can do the whole update:
say "Update my workbench from <link to this repository>" and it follows [UPDATE.md](UPDATE.md).

Each change stands alone, so you can take some and leave others. This list is complete: a file that no
entry names did not change. (Only `bootstrap/files.json`, the kit's list of its own files, is written
anew for every version.)

- **Why** is what happened that led to the change.
- **Who needs it** says when you can skip it.
- **Files** are the ones `bootstrap/update.py` compares and brings over.
- **In your workbench** is what is left to do after the files are in.

## 0.2.0 (December 2026)

The first update: what a month of daily use, and the first setup on a work computer, taught.

### 0.2.0-1: The workbench stays out of OneDrive and every other synced folder

- **Why:** a workbench set up inside OneDrive on a work computer failed. Git's own documentation says
  that syncing a repository this way can corrupt it. Version 0.1.0 made this easy to run into: its
  setup guide suggested the Documents folder, which on many computers is inside OneDrive.
- **Who needs it:** everyone. Check now, even if nothing has gone wrong yet.
- **Files:** `docs/where-it-lives.md`, `system/location.py`, `system/tests/test_location.py`,
  `AGENTS.md`, `README.md`, `docs/getting-started.md`, `docs/templates/user-global-CLAUDE.md`
- **In your workbench:**
  1. Run `python system/location.py`. If it names a synced folder or a network drive, move the
     workbench with the owner, following `docs/where-it-lives.md`, and agree on a second copy: the
     synced folder may have been the only one.
  2. Check other git repositories and worktrees on this computer the same way:
     `python system/location.py <folder>`.
  3. If the owner has a personal `~/.claude/CLAUDE.md`, offer them the new line from
     `docs/templates/user-global-CLAUDE.md`.

### 0.2.0-2: Rule files short enough for every agent to read whole

- **Why:** agents cut a rule file that is too long and do not say so. Google's Gemini, in Antigravity,
  reads the first 24,000 bytes of each; Codex stops at 32 KiB for all of them together. One workbench's
  `AGENTS.md` had grown to 39,157 bytes, and Gemini had never seen more than a third of it.
- **Who needs it:** everyone who uses an agent other than Claude Code, or might. For Claude Code alone
  it is still good advice: longer rule files are followed less well.
- **Files:** `docs/rule-files.md`, `system/tests/test_rule_files.py`, `AGENTS.md`
- **In your workbench:** run the tests. If one says a rule file is too long, shorten it the way
  `docs/rule-files.md` describes, and show the owner what moved where.

### 0.2.0-3: Antigravity finds each project's own rules

- **Why:** Antigravity never reads an `AGENTS.md` in a folder below the one it was opened in, so a
  project's own rules went unread. A small pointer file in `.agents/rules/` puts them in front of it.
  Google has also folded Gemini CLI into Antigravity, so the setup now knows it by that name.
- **Who needs it:** workbenches with a project that has its own `AGENTS.md`. The pointers do nothing
  for other agents and do no harm.
- **Files:** `docs/templates/area/project-rule-pointer.md`, `system/scaffold.py`,
  `system/tests/test_scaffold.py`
- **In your workbench:** run `python system/scaffold.py pointers`, which writes one for each such
  project. If the owner uses Antigravity and "Agent attribution" in `AGENTS.md` has no line for it, add
  one: branches `gemini/<task-name>`, commit trailer `Agent: Gemini`. Where a line exists, its names
  stay as they are; only add that it reads the first 24,000 bytes of the file.

### 0.2.0-4: Updates from the kit

- **Why:** a workbench shares no history with the kit, so there was no way to see what had changed
  except to compare everything.
- **Who needs it:** everyone.
- **Files:** `AGENTS.md`, `README.md`, `docs/getting-started.md`
- **In your workbench:** nothing beyond the files and the line in `docs/setup-record.md` (step 7 of
  `UPDATE.md`).

### 0.2.0-5: Three more working rules

- **Why:** each of these went wrong before it was written down. Agents worked out the shape of a thing
  from its data when its design already said what it was meant to be. A fact that had changed stayed
  wrong in about 40 places for 18 days, and agents went on warning about a gap that had closed. And
  "finished" was reported for runs that had failed.
- **Who needs it:** everyone.
- **Files:** `AGENTS.md`
- **In your workbench:** nothing beyond the file. The three are under "Working doctrine".

### 0.2.0-6: Two more things agents ask about first

- **Why:** an agent installed a daily task that its owner had never knowingly agreed to. And terms and
  licenses are the owner's to accept, whoever is at the keyboard.
- **Who needs it:** everyone; the owner decides.
- **Files in the kit only:** `bootstrap/catalog.json`, where a new setup takes its suggestions from.
- **In your workbench:** read the owner the last two suggestions in the kit's `bootstrap/catalog.json`
  (`release_gate_suggestions`). Add the ones they want to the release gates in both `AGENTS.md` and
  `docs/operating-doctrine.md`.

### 0.2.0-7: Notes for agents on Windows

- **Why:** the same few traps hang agents on Windows or hand them wrong answers, in every project anew.
  Each note was reproduced before it was written.
- **Who needs it:** anyone whose agents work on a Windows computer. Elsewhere they do no harm.
- **Files:** `docs/windows-notes.md`, `AGENTS.md`
- **In your workbench:** nothing beyond the files.

### 0.2.0-8: How agents report to the owner

- **Why:** answers were buried in status reports, and questions in the middle of them went unseen.
- **Who needs it:** everyone; the owner decides what it says. A new setup asks about it.
- **Files:** `AGENTS.md`
- **In your workbench:** read the owner the new section "Reporting to the owner" in `AGENTS.md`, and make
  it say how they want it.

### 0.2.0-9: Current versions of the optional GitHub and secret-scan tools

- **Why:** GitHub has retired the version of Node that the old test workflow's actions were built for
  and warned about it on every run, and the secret scanner dated from mid-2024.
- **Who needs it:** workbenches on GitHub that kept the test workflow, and anyone who turned on the
  secret scan. On a company's own GitHub server, first check that its runners support Node 24.
- **Files:** `.github/workflows/tests.yml`, `.pre-commit-config.yaml`
- **In your workbench:** nothing more.

### 0.2.0-10: The tests never write into your own repository

- **Why:** a git hook runs with settings that name the repository it belongs to. One of the workbench's
  tests makes a throwaway repository, and run from a hook it made its commits in the real one instead.
- **Who needs it:** anyone who runs the tests from a git hook, or might.
- **Files:** `system/tests/test_run_collectors.py`
- **In your workbench:** nothing beyond the file. If the tests ever ran from a hook, look in the history
  for commits named "crm: first notes" and "crm: fix the export", which are not yours.

### 0.2.0-11: The setup and the kit itself

- **Why:** the setup now checks the folder first, and knows how to update. An existing workbench has
  been through setup, so nothing here reaches it.
- **Who needs it:** nobody with a workbench.
- **Files in the kit only:** `BOOTSTRAP.md`, `UPDATE.md`, `CHANGES.md`, `VERSION`, `README.md`,
  `AGENTS.md`, `CLAUDE.md`, `bootstrap/personalize.py`, `bootstrap/update.py`,
  `bootstrap/tests/test_personalize.py`, `bootstrap/tests/test_update.py`,
  `.github/workflows/kit.yml`
- **In your workbench:** nothing.

## 0.1.0 (November 2026)

The first version.
