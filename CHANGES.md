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

## 0.5.0 (December 2026)

Another model reviews finished work before its pull request opens, and an AI reviewer on pull requests
looks once.

### 0.5.0-1: Another model reviews first, the reviewer on the pull request once

- **Why:** on the workbench this kit comes from, a model of another maker was told to prove a finished
  change wrong. It found ten real problems, then three more in the fixes, all before the pull request
  opened. The reviewer on the pull request was left with one. The owner says yes to the model and its
  cost first, and the number of rounds is limited, so it stays affordable.
- **Who needs it:** everyone whose agents make more than notes. Skip it if you have only one model.
- **Files:** `AGENTS.md`, `docs/review-loop.md`
- **Files in the kit only:** `README.md`, `bootstrap/personalize.py`, `bootstrap/tests/test_personalize.py`
- **In your workbench:** the last paragraph under "Finishing work" in `AGENTS.md` was written from your
  answers, so the update leaves it alone. Put the new one in its place when it begins like this:
  - "An AI reviewer (<name>) reviews every pull request.": "An AI reviewer (<name>) looks at every pull
    request once, after the review by another model. Follow `docs/review-loop.md`: fix what is real,
    answer the rest with evidence, and push. It looks again only when the owner asks for it."
  - "There is no AI reviewer: reviews happen in the conversation": "There is no AI reviewer service
    here, for it needs a remote. Another model reviews the work (`docs/review-loop.md`) before you ask
    the owner to merge it."

### 0.5.0-2: Kit metadata for 0.5.0

- **Why:** raises the kit version to `0.5.0` and records the change in `CHANGES.md`.
- **Who needs it:** nobody with an existing workbench.
- **Files in the kit only:** `CHANGES.md`, `VERSION`
- **In your workbench:** nothing.

## 0.4.1 (December 2026)

Bug-fix release for Python 3.10 compatibility in owner-word mark timestamps.

### 0.4.1-1: Python 3.10 compatibility for owner-word mark timestamps

- **Why:** `system/reflect/from_marks.py` passed UTC timestamps ending in `Z` directly to
  `datetime.fromisoformat()`, which raises `ValueError` on Python 3.10 (trailing `Z` support was
  added in Python 3.11).
- **Who needs it:** anyone running the workbench on Python 3.10 (safe on newer Python too).
- **Files:** `system/reflect/from_marks.py`, `system/tests/test_from_marks.py`
- **In your workbench:** nothing beyond the files; run `python -m unittest discover -s system/tests`.

### 0.4.1-2: Kit metadata for 0.4.1

- **Why:** raises the kit version to `0.4.1` and records the fix in `CHANGES.md`.
- **Who needs it:** nobody with an existing workbench.
- **Files in the kit only:** `CHANGES.md`, `VERSION`
- **In your workbench:** nothing.

## 0.4.0 (December 2026)

Project Brain search and real-use lesson trust (`system/ask.py`), conflict-free harvesting, a live
Knowledge & Harvest Graph with real-time progress and Open-PR awareness, upgraded 3D Network
visuals and interactive overlays (volumetric ribbons, curved-wire picking, Spatial coordinates,
read-only 3D Diff, Glass-Box Ask, and opt-in Live Pulse / Candidate Synapses), Don Norman
human-centered design doctrine, and reproduced Windows/rule-file lessons.

### 0.4.0-1: Project Brain unified search (`system/ask.py`) and graphs-vs-networks decision guide

- **Why:** reading whole knowledge files or grepping hundreds of Markdown work documents wastes
  context and misses relevant past lessons and decisions. At the same time, it is easy to reach
  for a graph neural network when exact-fact graphs or full-text search are the right tool.
- **Who needs it:** everyone who wants fast offline SQLite FTS5 search over curated lessons and
  project Markdown documents, local query logging, scorecards, and a clear seven-part template for
  when to use graphs, search, forecasters, or neural networks.
- **Files:** `system/ask.py`, `system/brain/__init__.py`, `system/brain/search.py`,
  `system/brain/lessons.py`, `system/brain/records.py`, `system/brain/work.py`,
  `system/brain/log.py`, `system/brain/said.py`, `system/brain/scorecard.py`,
  `system/tests/test_brain.py`, `docs/project-brain.md`, `docs/agent-handoff.md`,
  `docs/getting-started.md`, `AGENTS.md`, `README.md`, `system/README.md`
- **In your workbench:** start using `python system/ask.py lessons find "<10-25 words>"` and
  `python system/ask.py work now <project>` at the start of sessions.

### 0.4.0-2: Lessons earn trust from real use (external proof marks)

- **Why:** unchecked lessons pile up as `unverified` and can mislead future sessions. Following a
  lesson does not prove it; external outcomes (merged PRs, commits on `main`, tests, or the
  owner's own words) do.
- **Who needs it:** everyone running the knowledge loop who wants lessons promoted to
  `validated-once` / `validated-repeatedly` — or flagged `failed` — strictly from verifiable proof.
- **Files:** `system/reflect/from_marks.py`, `system/tests/test_from_marks.py`,
  `docs/knowledge-loop.md`, `AGENTS.md`
- **In your workbench:** record real outcomes with
  `python system/ask.py lessons mark <id> held|failed --pr <N> --note "<what showed it>"`; the
  next `system/loop.py` run verifies the proof and promotes or flags the lesson.

### 0.4.0-3: Conflict-free harvesting, unfiled merged-lesson audit, and index guard

- **Why:** parallel agent sessions harvesting at the same time can collide on `knowledge/`,
  harvesting from a stale `main` creates avoidable merge conflicts, direct edits can corrupt the
  generated table in `knowledge/index.md`, and merged branches whose harvest was skipped silently
  leave `Lesson:` trailers unfiled.
- **Who needs it:** everyone running `system/loop.py`, especially with multiple agents or branches.
- **Files:** `system/turn.py`, `system/reflect/unfiled.py`, `system/reflect/from_git_commit.py`,
  `system/loop.py`, `system/absorb/writer.py`, `system/tests/test_turn_and_unfiled.py`,
  `docs/knowledge-loop.md`, `system/README.md`
- **In your workbench:** nothing extra required. `loop.py` now takes a lock, refuses stale or
  dirty harvests with exit code 3 (`--mine` and `--offline` override when intended), and reports
  any unfiled merged `Lesson:` trailers on `main`.

### 0.4.0-4: Knowledge & Harvest Graph, real-time progress, Open PRs, and dependency-gated roadmap

- **Why:** the built-in `workbench` map only showed knowledge files as coarse buckets, did not
  refresh automatically while work progressed, and had no view of trust standing, harvest queues,
  privacy-restricted areas, open pull requests, or step prerequisites.
- **Who needs it:** anyone using the 2D Atlas and 3D Network viewer to monitor workbench learning
  or project neural-graph progress live.
- **Files:** `system/neural/workbench.py`, `system/neural/viewer/atlas.js`,
  `system/neural/viewer/map.css`, `docs/neural-graph.md`, `system/tests/test_neural.py`
- **In your workbench:** run `python system/neural_map.py serve` to inspect individual lessons,
  4-bucket trust bars, PR provenance, harvest queues, optional read-only Open PR numbers, and
  60-second auto-refresh. Mark sensitive projects with `**Privacy:** restricted` (or list them in
  `knowledge/privacy.json`) to keep their prose off the map and out of Ask.

### 0.4.0-5: 3D Network visuals (volumetric ribbons, wire picking, rel filter, legend) and Spatial layout

- **Why:** thin 1-pixel WebGL lines make focused pathways hard to see, users could not click a
  wire directly to inspect or filter relationships, and spatial projects needed a coordinate-based
  3D layout alongside Force, Galaxy, and Layers.
- **Who needs it:** anyone using the 3D Network viewer, especially for dense or spatially located
  project graphs.
- **Files:** `system/neural/__init__.py`, `system/neural/engine.py`,
  `system/neural/viewer/network_3d_core.js`, `system/neural/viewer/network_3d.js`,
  `system/neural/viewer/map.css`, `docs/neural-graph.md`, `system/tests/test_neural.py`
- **In your workbench:** click any curved wire in 3D to inspect and filter its relationship types,
  click domains in the collapsible mini legend to solo them, or attach `props={"pos": [x, y, z]}`
  in project compilers to activate the Spatial layout (`version: 2`, backwards-compatible with `v1`).

### 0.4.0-6: Read-only 3D Diff, Glass-Box Ask bridge, and auto-hidden Live Pulse & Candidate Synapses

- **Why:** reviewers needed a visual way to see what changed in a graph across commits without
  touching the working tree, an interactive way to watch exact-word and graph retrieval light up
  live, and clean opt-in hooks for telemetry pulses and proposed candidate links that stay hidden
  until backing data exists.
- **Who needs it:** anyone running the live loopback viewer (`python system/neural_map.py serve`).
- **Files:** `system/neural/diff.py`, `system/neural/ask_bridge.py`, `system/neural/server.py`,
  `system/neural/__init__.py`, `system/neural/viewer/atlas.js`,
  `system/neural/viewer/network_3d_core.js`, `system/neural/viewer/network_3d.js`,
  `system/neural/viewer/map.css`, `docs/neural-graph.md`, `system/README.md`,
  `system/tests/test_neural.py`
- **In your workbench:** press `C` in 3D for Diff mode and `G` (or click **Ask**) on the
  `workbench` graph for live Glass-Box Hybrid RAG. Drop sanitized JSON files into
  `scratch/neural-live/<target>.json` or `scratch/neural-candidates/<target>.json` only when you
  want the opt-in Live Pulse (`L`) or Candidate Synapses (`K`) chips to appear.

### 0.4.0-7: Don Norman human-centered design doctrine and Antigravity rule pointer

- **Why:** empirical engineering proves whether a tool is accurate and safe, not whether a person
  can understand and operate it without fighting clutter, hidden state, or wrapper makeovers.
- **Who needs it:** everyone building interfaces, dashboards, alerts, runbooks, CLIs, reports, or
  physical/3D-printed parts with agents.
- **Files:** `docs/human-centered-design.md`, `.agents/rules/human-centered-design.md`,
  `AGENTS.md`, `docs/operating-doctrine.md`
- **In your workbench:** nothing extra required; every agent now follows
  `docs/human-centered-design.md` alongside `docs/operating-doctrine.md`.

### 0.4.0-8: Windows local-server/path notes and rule-file clause audit

- **Why:** three more real Windows traps (TCP resets when an HTTP server refuses a POST before
  draining its body, ephemeral port `TIME_WAIT` exhaustion in loopback test suites, and Git Bash
  rewriting `git sparse-checkout set /dir/`) and silent clause loss when condensing rule files
  under the 20 KB cap bit real sessions.
- **Who needs it:** anyone working on Windows or maintaining agent rule files.
- **Files:** `docs/windows-notes.md`, `docs/rule-files.md`
- **In your workbench:** nothing beyond the docs.

### 0.4.0-9: Kit documentation and metadata for 0.4.0

- **Why:** updates the starter kit's version number, README, setup guide, and changelog for 0.4.0.
- **Who needs it:** nobody with an existing workbench.
- **Files in the kit only:** `BOOTSTRAP.md`, `CHANGES.md`, `README.md`, `VERSION`
- **In your workbench:** nothing.

## 0.3.0 (December 2026)

A reusable neural knowledge-graph structure — phased plan, ten checkable rules, lossless
standard-library compiler core, and a zero-dependency interactive 2D Atlas and 3D Network viewer
that maps the workbench itself out of the box and can be applied to any project.

### 0.3.0-1: Neural knowledge-graph plan, rules, and chunked hand-off templates

- **Why:** when a project grows into hundreds of structured records, cross-file references, and
  local evidence files, flat markdown stops scaling. A phased knowledge-graph plan with ten
  checkable rules (git stays the truth, intent first, verbatim claims, local privacy boundary,
  one door, lossless round-trip proofs, and keeping the map current) keeps multi-agent work
  grounded and auditable.
- **Who needs it:** anyone who wants a repeatable neural knowledge-graph and Hybrid Graph RAG
  blueprint for a data-rich project, or wants every agent to keep maps current when graphs change.
- **Files:** `docs/neural-graph.md`, `docs/templates/neural/plan.md`,
  `docs/templates/neural/briefs-README.md`, `docs/templates/neural/brief.md`,
  `docs/templates/neural/manifest.json`, `docs/templates/neural/compilers-init.py`,
  `docs/templates/neural/compilers-sample.py`, `docs/templates/neural/sample-data.json`,
  `AGENTS.md`, `docs/getting-started.md`
- **In your workbench:** nothing required right away. When a project is ready for a neural
  knowledge graph, follow `docs/neural-graph.md`.

### 0.3.0-2: Standard-library neural graph engine and workbench/project map CLI

- **Why:** projects should be able to compile records, prove lossless `same_json` round-trip
  exports, track unresolved cross-file waiting links, and inspect the workbench's own areas,
  doctrine, decisions, failure logs, and knowledge base immediately without installing a database
  first.
- **Who needs it:** everyone who wants to inspect or verify their workbench or project knowledge
  graphs offline with standard-library Python alone.
- **Files:** `system/neural/__init__.py`, `system/neural/same.py`, `system/neural/paths.py`,
  `system/neural/rows.py`, `system/neural/engine.py`, `system/neural/workbench.py`,
  `system/neural/server.py`, `system/neural_map.py`, `system/README.md`,
  `system/tests/test_neural.py`, `README.md`
- **In your workbench:** run `python system/neural_map.py check` to verify the workbench graph
  and any neural projects, or `python system/neural_map.py serve` to open the local viewer.

### 0.3.0-3: Interactive 2D Atlas and 3D Network viewer (zero dependencies)

- **Why:** inspecting a knowledge graph by reading JSON counts is slow and hides structure. A
  zero-dependency local HTML/CSS/JS viewer gives every workbench and neural project a 2D
  architecture atlas (flow, domain drill-downs, waiting links, build plan) and an interactive 3D
  WebGL/Canvas2D network explorer (3-level zoom: Sources, Kinds, Items; Detailed view; Auto-zoom;
  Force/Galaxy/Layers layouts; search; filters; shortest-path tracing; and built-in `? Help`).
- **Who needs it:** anyone who took `0.3.0-2` and wants the interactive 2D map and 3D network
  viewer locally or exported as a self-contained offline bundle.
- **Files:** `system/neural/viewer/index.html`, `system/neural/viewer/map.css`,
  `system/neural/viewer/art.js`, `system/neural/viewer/atlas.js`,
  `system/neural/viewer/network_3d_core.js`, `system/neural/viewer/network_3d.js`
- **In your workbench:** open the viewer with `python system/neural_map.py serve`, or export a
  static offline copy to `scratch/neural-map` with `python system/neural_map.py build --out scratch/neural-map`.

### 0.3.0-4: Scaffold a neural knowledge graph and map on any project

- **Why:** setting up a project's neural plan, briefs folder, manifest, and first lossless
  compiler by hand is repetitive and easy to wire inconsistently. One scaffold command creates a
  working starter frame wired straight into `neural_map.py`.
- **Who needs it:** anyone applying the neural knowledge-graph structure to an existing or future
  project.
- **Files:** `system/scaffold.py`, `system/tests/test_scaffold.py`
- **In your workbench:** run `python system/scaffold.py neural <project>` whenever you want to
  give a project its own neural plan, briefs, compiler registry, and 2D/3D map.

### 0.3.0-5: Setup extras and kit metadata for 0.3.0

- **Why:** new workbenches created from this version offer the 2D/3D map and neural scaffold in
  Step 8 of `BOOTSTRAP.md` without slowing down the initial setup interview.
- **Who needs it:** nobody with an existing workbench.
- **Files in the kit only:** `BOOTSTRAP.md`, `CHANGES.md`, `README.md`, `VERSION`
- **In your workbench:** nothing.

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
