# Getting started: working in your workbench

A short guide for the owner. The agents read `AGENTS.md`; this page is for you.

## A session, start to finish

1. Open your agent in this folder: Claude Code (`claude` in a terminal here, or the desktop app
   pointed at this folder), or Codex, Cursor, and so on.
2. Say what you want in plain words, with the goal and what done looks like: "Draft the Q3 pricing
   proposal for the onboarding project. Done means a two-page doc with three options and their
   costs."
3. The agent reads the map, loads what the workbench knows about that project, and works on its
   own branch.
4. It stops and asks before anything on your release-gate list (`docs/operating-doctrine.md`).
5. It finishes by showing you what changed, what it checked, and what it could not: a pull request
   if your workbench lives on GitHub or another git server, or a summary of its branch if it lives
   only on this computer. You approve it, or ask for changes. Nothing reaches `main` without your
   yes.

## Starting something new

Ask: "Make a project for <the work>." The agent runs `python system/scaffold.py add project ...`,
fills in the README from what you tell it, and the new project shows up in `knowledge/index.md`.
Do the same for a piece of software you want agents to learn ("add a program for our CRM") or a
topic that cuts across projects ("add a domain for negotiation").

When a project grows rich in structured files, records, or evidence, add a neural knowledge graph
and interactive 2D/3D map to it with `python system/scaffold.py neural <project>`
(`docs/neural-graph.md`, `docs/project-brain.md`). You can also explore the workbench's own
Knowledge & Harvest Graph — areas, individual lessons, trust standing, harvest queues, 3D Diff,
and Glass-Box Ask — at any time with `python system/neural_map.py serve`.

## How it gets smarter

Every time an agent learns something (a gotcha, a working method, a mistake not to repeat) it
records the lesson: usually as a `Lesson:` line in a commit, sometimes in its reply. The knowledge
loop files the lesson under the right project, program or topic, and the next session searches it
before starting. You can:

- search lessons or project status with `python system/ask.py lessons find "<job>"` and
  `python system/ask.py work now <project>` (or dump one area with `python system/recall.py`);
- promote or invalidate lessons from real outcomes (`python system/ask.py lessons mark <id> held|failed --pr <N> --note "..."`);
- ask for the digest ("what did the workbench learn this week?"), which is
  `python system/digest/weekly.py --since <date>`;
- correct a lesson by telling the agent what is wrong; the fix goes through the loop.

New lessons start as `unverified`. They earn `validated-once` and `validated-repeatedly` only when
backed by external proof (merged PRs, commits, tests, or your own words).

## Your controls

- **Release gates**: the actions agents never take without your explicit yes, listed in
  `docs/operating-doctrine.md`. Change them by asking an agent to update the list; you approve the
  change like any other.
- **Merging**: nothing reaches `main` without you.
- **The curator rubric**: `system/curator/rubric.md` decides whether agents may correct existing
  knowledge on their own (`delegated-v1`) or only add to it (`bootstrap`). Only you edit it.

## Habits that pay off

- Give the goal and the definition of done, not only the task.
- Ask "how do you know?" A claim needs evidence or an `unverified` label.
- One piece of work per session and branch; start a fresh session for unrelated work.
- Keep the folder where it is, on a local drive. Never move it into OneDrive, iCloud, Dropbox or
  another synced folder, and not into Documents or Desktop, which often are one: syncing breaks it
  (`docs/where-it-lives.md`).
- Keep a second copy. If your workbench has a remote (GitHub or another git server), the agents
  push their branches as they go. If it lives only on this computer, nothing in the workbench makes
  a copy for you: `docs/where-it-lives.md` has the ways that work.
- Ask for an update now and then: "Update my workbench from
  <https://github.com/krucka/ai-workbench-starter>." Your agent lists what changed since your
  version, you pick what you want, and your own changes stay.
- Keep data that must never enter git history (anything you may need to delete for good) in a
  private folder: its files are never committed. The setup can make one; ask an agent for more.
- When something goes wrong, ask the agent to log it in the project's `failures.md`. Tomorrow's
  session will know.
