# BOOTSTRAP: set up a workbench from this kit

You are an AI agent. The person you are working with (the **owner**) wants their own private AI
workbench. This file is your complete procedure. Read all of it before you do anything.

The result is a private git repository, personalized to the owner's work, containing: an agent
protocol (`AGENTS.md`, imported by `CLAUDE.md`), a knowledge base (`knowledge/`), the knowledge
loop that fills it (`system/`), project folders, and an operating doctrine with the owner's own
risk classes and release gates. It can live on GitHub, on another git server, or only on the
owner's computer.

## Ground rules while you bootstrap

- **Plain language.** The owner may be new to agents and to git. Say what each step does in one
  sentence. No jargon without a short explanation.
- **Ask before anything that leaves this computer or is hard to undo**: creating a remote
  repository, pushing, installing software, writing outside the workbench folder, changing global
  settings. Their yes covers that one action.
- **Never ask for, type, or store a password, API key or token.** When something needs a
  credential (signing in to GitHub, for example), the owner enters it themselves.
- **Do not invent the owner's work.** Every project, program, gate and rule comes from their
  words. What you do not know stays `TBD`.
- **Keep the interview short**: a few questions at a time, four short rounds, each with a
  suggested answer they can accept.
- **Work for an employer?** Company rules may govern which AI tools may see work data and where
  work files may live (a personal GitHub account may not be allowed). Ask; do not decide for them.
- **Not Claude Code?** Everything here works with any agent that can run shell commands. Where
  this file says `CLAUDE.md`, read `AGENTS.md`.

## Step 0: find out where you are

List the current folder.

- You see `BOOTSTRAP.md`, `bootstrap/` and `system/`: you are in a copy of the kit. Continue here.
- You are in an empty folder and the owner gave you a link to the kit: this folder becomes the
  workbench. Run `git clone --depth 1 <link> .` here.
- You are somewhere else with a link: ask where the workbench should live, clone into it, and work
  there. Suggest a new folder named `ai-workbench` directly in their own user folder
  (`%USERPROFILE%\ai-workbench` on Windows, `~/ai-workbench` elsewhere).
- The folder already holds a workbench (there is a `docs/setup-record.md`): this file is not for it.
  To bring it up to a newer version of the kit, follow the kit's `UPDATE.md`.

**It must be a folder on a local drive that nothing syncs.** Not OneDrive, iCloud Drive, Dropbox or
Google Drive, and not Desktop, Documents or Pictures, which those services often take over without
asking, above all on a work computer. Syncing breaks git (`docs/where-it-lives.md`). Step 1 checks the
folder you are in.

Then check the git state. If there is no `.git` folder (a ZIP download, for example), that is
fine: Step 7 creates one. If there is one, run `git remote -v`:

- `origin` is a repository the owner created from this template (under their own account or
  organization): keep it. It is their repository.
- `origin` is the kit itself (the repository the owner's link points to, which they do not own):
  the history belongs to the kit, not the owner. Delete the `.git` folder (PowerShell:
  `Remove-Item -Recurse -Force .git`; macOS, Linux or Git Bash: `rm -rf .git`). You will start a
  fresh history in Step 7.

## Step 1: check the tools

- **git**: `git --version`.
- **Python 3.10 or newer**: try `python3 --version`, then `python --version`, then (Windows)
  `py -3 --version`. Use the first that prints 3.10 or newer, and use that command everywhere
  this file says `<python>`. On Windows, a `python` or `python3` that opens the Microsoft Store
  or prints nothing is a placeholder, not Python.

If git or Python is missing, stop and ask the owner to install it from the official site
(git-scm.com, python.org). Install nothing without their yes.

Then check the folder you are in:

```text
<python> system/location.py
```

- Exit 0: it found no synced folder. Go on.
- Exit 3: the folder is synced, or on a network drive. Tell the owner why in one sentence, copy this
  folder to the place it suggests or to another that passes (`<python> system/location.py <folder>`),
  and ask them to open you there. The setup refuses to run here.
- Exit 2: it could not tell. Ask the owner whether OneDrive or another service syncs this folder. If
  they are sure nothing does, add `--owner-says-not-synced` to every `personalize.py` command below;
  it refuses to run without it. If they are not sure, use another folder.
- Any other exit: the check broke. Show the owner the output and stop.

Then run the kit's own tests; both must pass before you go on:

```text
<python> -m unittest discover -s system/tests
<python> -m unittest discover -s bootstrap/tests
```

If either fails, stop and show the owner the output. Do not edit the kit to make tests pass.

## Step 2: interview the owner

Open with two or three sentences: you will ask a few questions so the workbench fits their work;
it takes about ten minutes; nothing leaves their computer without their OK. Do not ask what you
can detect yourself (the operating system, the Python command, the git remote).

**Round 1: who and what**

1. Their name, and what agents should call them.
2. The work they want AI help with: one to five bodies of work. These become **projects**. For
   each: one sentence on the goal; what done (or good) looks like; who it is for; and its deadline
   or rhythm (for example "every Friday by 3 pm").
3. A one-sentence purpose for the workbench as a whole, and a name for it (default: the folder's
   name). Offer drafts built from their answers.

**Round 2: tools and topics**

4. The software and services agents would use or read for this work (spreadsheets, a CRM, email,
   a cloud console, a code repository, exported reports...). These become **programs**. Include
   only what agents will actually touch, and note how: read-only, exported files, drafts only.
5. Topics where knowledge should build up across projects (pricing, negotiation, statistics,
   Python...). These become **domains**. Suggest `tooling` (how their computer and tools behave)
   as one, since Step 6 files the first lesson there.
6. The AI agents they will use here: Claude Code, Codex, Cursor, Antigravity (Google's Gemini),
   others.

**Round 3: safety**

7. What agents must never do without asking first. Read them the suggestions in
   `bootstrap/catalog.json` (`release_gate_suggestions`) in plain words, and let them keep, edit,
   drop or add. If they drop a suggestion, confirm they meant to. Always keep the merge gate. These
   become the **release gates**.
8. Whether any of the work involves other people's personal data, confidential business
   information, money or figures people act on, legal documents, live systems, physical equipment,
   or children's data. From the answers, pick **risk classes** from `bootstrap/catalog.json`
   (always include `read-only`; add a custom class only when none fits), and list each project's
   classes. Ask how sensitive data must be handled ("customer data never goes into git"); those
   answers become **data rules**. When data must stay out of git, or must be deletable for good
   later (git keeps every committed file in its history, even after deletion), propose a
   **private folder** for it: its files are never committed. Ask whether a project with sensitive
   data needs rules of its own (`local_rules`).
9. If the work is for an employer: are there company rules on AI tools and on where work files may
   live? Is this AI agent itself approved to see the sensitive data from question 8? Record the
   answers as data rules or extra non-negotiables. If they are unsure, suggest they check before
   putting company data in the workbench.

**Round 4: where it lives, and how much agents decide**

10. Where the workbench should live: a private GitHub repository (`github`), another git server
    such as their company's (`remote`), or only this computer (`local`). With `local`, ask what
    backs up this computer: nothing in the workbench makes a second copy. OneDrive and other sync
    services are not an answer, because the folder must stay outside them; `docs/where-it-lives.md`
    has what works instead.
11. Only with `github` or `remote`: do they want an AI reviewer on pull requests (GitHub Copilot
    code review, Cursor Bugbot, CodeRabbit...)? Default: none for now. With `github`, also ask
    their GitHub username; it marks the files only they may change.
12. When agents learn that an existing lesson is wrong, may they correct it on their own while the
    owner checks afterwards (`delegated-v1`), or should every correction wait for the owner
    (`bootstrap`)? Recommend `bootstrap` to start; it is one line to change later.
13. How agents should report to them. Read them "Reporting to the owner" in `AGENTS.md.tmpl` (the answer
    first, questions together at the end, one step at a time for anything done by hand) and ask what
    they would change. You write their changes in after the setup has run (Step 5).

## Step 3: write the answers file

Write `workbench-answers.json` in the repository root (it is gitignored), following
`bootstrap/answers.example.json`:

- `owner.github`: their GitHub username, or `""` if they have none.
- `workbench.name`: from question 3 (letters, digits, `.`, `_`, `-`); defaults to `ai-workbench`.
- `hosting`: `github`, `remote` or `local`, from question 10.
- `agents`: any of `claude`, `codex`, `cursor`, `copilot`, `gemini` (Antigravity), or another tool's
  name. "Claude Code", "GitHub Copilot", "Antigravity" and the like are understood.
- Area `name`s are lowercase letters, digits and hyphens, unique within their kind. Give each a
  `title` and a one-sentence `purpose` in the owner's words. Include the `tooling` domain unless
  the owner declined it.
- Each project: `risk` lists its classes, comma-separated, each one from `risk_classes` or
  `custom_risk_classes` (the doctrine applies the strictest). Optional: `done`, `who`, `cadence`
  (question 2), and `local_rules: true` for its own `AGENTS.md`.
- `risk_classes` lists catalog ids; `custom_risk_classes` entries need `id`, `meaning` and `gate`.
- `release_gates`, `data_rules` and `non_negotiables_extra` are full sentences written for the
  agents who will read them. For a `local` workbench, write the merge gate as "Merging anything
  into main"; otherwise "Merging a pull request or pushing to main".
- `private_folders`: relative paths of new folders, usually inside a project, such as
  `projects/hiring/candidates`, or `[]`. Never a project or program folder itself, such as
  `projects/hiring`: git would stop tracking that area's own files, so the setup refuses it.
- `curator_policy` is `bootstrap` or `delegated-v1`; `review_loop` names the reviewer if there is
  one (never with `local`).
- `python` is the command from Step 1. `signature` is optional (the line agents add to what they
  post); leave it out for the default.

Then read the answers back to the owner in plain words, not JSON, and fix what they correct.

## Step 4: preview, then apply

```text
<python> bootstrap/personalize.py --dry-run
<python> bootstrap/personalize.py --dry-run --show AGENTS.md
```

The first prints the plan (the files it writes, the areas it creates); the second prints the rules
exactly as agents will read them. Summarize both for the owner in a few lines, and offer to show
them the full rules. With their OK:

```text
<python> bootstrap/personalize.py
```

- Exit 0: done. The kit's scripts are gone; `BOOTSTRAP.md` (this file) and the answers file were
  moved to `scratch/`, which is never committed, so you can keep reading this guide there.
- Exit 2: an answer was rejected, or the folder is synced; nothing was written. Fix what it names and
  run again.
- Exit 1: the final check failed after writing. Show the owner the listed problems, then see
  Troubleshooting.

## Step 5: fill in the details

- Each `projects/<name>/README.md`: replace the `TBD`s you can fill from the interview (the gates
  specific to the project, how its data is handled, its current state). Leave `TBD` where you do
  not know.
- Each `programs/<name>/README.md`: how agents reach it, where its credentials are kept (never the
  values), and whether agents may change things in it or only read. If reading its files needs a
  library that is not installed (Excel workbooks, for example), write that down as an install the
  owner decides on.
- A project with local rules: fill in its `projects/<name>/AGENTS.md`, and keep it under 20,000 bytes
  (`docs/rule-files.md`).
- "Reporting to the owner" in `AGENTS.md`: make it say what they answered to question 13.
- Read the new `AGENTS.md`, `README.md` and `docs/getting-started.md` end to end with the owner's
  answers in mind, and fix anything that reads wrong for them. They are theirs now.

## Step 6: verify

1. The tests pass in the personalized repository:

   ```text
   <python> -m unittest discover -s system/tests
   ```

2. One real lesson goes through the whole loop. File the fact you established in Step 1, the
   machine's Python command, in the `tooling` domain. If the owner declined that domain, use
   another of their domains, and change the scope and destination below to match. Write the
   lesson's markdown to `scratch/lesson.md` (the `scratch/` folder is never committed):

   ```markdown
   ## Python runs as `<python>` on this machine (validated-once)

   - **Lesson:** run Python as `<python>`. <Name any other command that failed in Step 1, and
     how, or delete this sentence.>
   - **Evidence:** `<python> --version` printed <version> during setup on <date>.
   - **Confidence:** validated-once.
   ```

   Then capture it, run the loop, and read it back. (`medium` is the loop's word for
   `validated-once`.)

   ```text
   <python> system/reflect/from_manual.py --claim "Python runs as <python> on this machine." --evidence "<python> --version printed <version> during setup on <date>." --scope domain:tooling --type api-reference --confidence medium --destination knowledge/domains/tooling.md --content-file scratch/lesson.md
   <python> system/loop.py
   <python> system/ask.py lessons find "running python on this machine"
   ```

   The loop's summary should show one envelope accepted and one knowledge file changed. Show the
   owner the lesson in `knowledge/domains/tooling.md`.
3. The repository root no longer has `bootstrap/` or `workbench-answers.json`, and `BOOTSTRAP.md`
   is in `scratch/`.

## Step 7: commit, and publish if the owner agreed

1. No `.git` folder: `git init -b main`.
2. Show the owner the identity git would use (`git config user.name` and `git config user.email`;
   this computer may have someone else's set globally) and ask whether that is how they want to
   appear in the history. Set their choice for this repository only (`git config user.name "..."`
   and `git config user.email "..."`, without `--global`). To keep an email address private on
   GitHub, suggest its private no-reply address (GitHub, Settings, Emails).
3. Commit everything (`git add -A`, then `git commit`) with this message. If your shell makes a
   multi-line message awkward, write it to `scratch/commit-message.txt` and use
   `git commit -F scratch/commit-message.txt`:

   ```text
   Set up the workbench

   Agent: <your agent name>
   Session: <YYYY-MM-DD>
   Scope: workbench setup
   ```

4. Only with the owner's explicit yes:
   - `hosting: github`, and `origin` is already their repository (the template routes):
     `git push origin main`.
   - `hosting: github`, no remote yet: check `gh --version` and `gh auth status` (if `gh` is not
     signed in, the owner runs `gh auth login` themselves), then
     `gh repo create <account>/<name> --private --source . --push`, and confirm with
     `gh repo view --json visibility` that it is private.
   - `hosting: remote`: the owner creates an empty private repository on their git server and
     gives you its address; then `git remote add origin <address>` and `git push -u origin main`.
   - `hosting: local`: nothing to push. Remind the owner that this folder's only other copy is
     whatever backs up their computer, and show them "Keep a second copy" in
     `docs/where-it-lives.md`.

## Step 8: offer the extras

Offer each that applies in one line, and do only what the owner picks:

- **Automatic lesson harvest** at the end of each agent session (`docs/knowledge-loop.md`, the
  session hook section).
- **Interactive 2D map and 3D neural network view** of the workbench's Knowledge & Harvest Graph
  right away (`<python> system/neural_map.py serve` — includes live harvest trust standing, 3D
  Diff, and Glass-Box Ask), or scaffold a phased neural knowledge graph on any data-rich project
  (`<python> system/scaffold.py neural <project>`; `docs/neural-graph.md`, `docs/project-brain.md`).
- **A personal `~/.claude/CLAUDE.md`** with facts about their computer and rules for all their
  repositories (`docs/templates/user-global-CLAUDE.md`). It lives outside the repository: show
  them the text before writing it.
- **A secret scan before every commit** (`docs/security.md`). It installs the `pre-commit` tool,
  which their company may need to approve.
- With a remote only: **an AI reviewer on pull requests** (`docs/review-loop.md`; a separate
  service, possibly paid).
- With GitHub only: **branch protection on `main`** in the repository settings, so nothing reaches
  `main` without a pull request; and **the test workflow** (`.github/workflows/tests.yml`), which
  runs the tests on every push using GitHub Actions minutes (keep it or delete it). Without
  GitHub, the workflow file does nothing; delete it if they prefer.

## Step 9: hand over

Tell the owner, briefly:

- what was built: their areas, their gates, where the workbench lives and how it is backed up;
- how to work: open the agent in this folder and say the goal and what done looks like;
- how it learns: agents record lessons in their commit messages (and in their replies, once the
  session hook is on); the loop files them; the next session reads them. `knowledge/index.md` is
  the map, and `docs/getting-started.md` is their short guide;
- what agents will always ask first: their release gates;
- how it stays current: the kit gets new versions, and "Update my workbench from <link to the kit>"
  brings over what they want of one, at any time. Nothing updates by itself.

Then suggest a small first task in one of their projects. The setup files in `scratch/` can stay;
they are never committed.

## Troubleshooting

- **"already set up"**: `docs/setup-record.md` exists, so personalize ran before. Do not run it
  again; edit the workbench directly instead, or follow `UPDATE.md` to bring it up to a newer kit.
- **"Not a safe place for the workbench"**: the folder is synced or on a network drive. Copy the whole
  folder to a local one that passes `system/location.py`, and open the agent there.
- **Exit 1 (the final check failed), or a run that was interrupted**: personalize may have written
  some files. The problems list names each leftover placeholder or missing file. The clean fix is
  to start again from a fresh copy of the kit with the same answers file.
- **Tests fail on a fresh copy of the kit**: show the owner the output and stop. Do not change
  the kit to make them pass.
- **`git remote -v` says "not a git repository"**: there is no `.git` folder yet, which is fine.
- **Windows**: `python` opens the Microsoft Store: use `py -3`.
- **macOS**: `python` is not found: use `python3`.
- **GitHub**: `gh` is not signed in: the owner runs `gh auth login` themselves; it opens a browser.
