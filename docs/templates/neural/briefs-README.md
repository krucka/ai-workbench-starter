# Handing off chunks of {{title}}'s neural graph

The plan is `../plan.md`. Each structural chunk is built from one written brief in this folder,
on its own branch, and verified against that brief before merging.

## How a hand-off works

1. **Write the brief first** (copy `docs/templates/neural/brief.md`), naming exact files allowed,
   expected counts, and targeted verification commands. Merge or approve the brief before coding
   major structural chunks.
2. **Give the builder one line:**
   `Read projects/{{name}}/neural/briefs/<brief>.md and do what it says.`
3. **Build on an isolated branch** (or worktree under `.worktrees/<agent>/`), run the brief's
   targeted checks plus `python system/neural_map.py check --target {{name}}`, and record exact
   outputs in the PR or handoff summary.
4. **Review independently** against the review sheet below for structural chunks (ideally by a
   different agent or human reviewer than the builder).
5. **Owner merges.** After merge, confirm the updated 2D Atlas and 3D Network show the expected
   counts and next step.

## Keeping the map current

Applies to **every agent** on every change (briefs, compilers, data updates, fixes, or reversions):

1. Before editing, check what should change in `../manifest.json`, `../compilers/`, or `../plan.md`.
2. Update the map metadata and tests in the **same branch or PR**. Keep counts derived from the
   compiled inputs — never copy counts by hand into prose or UI code.
3. A brief alone marks a step as planned/briefed (`part`), never built. File-backed steps turn
   `built` automatically when their compilers are registered and pass `neural_map.py check`;
   non-file steps turn `built` when a `Chunk <id> as built, YYYY-MM-DD.` line lands in `../plan.md`.
4. Whoever changes a registered structured data file in `projects/{{name}}/` updates its compiler
   and map check in the same arc.
5. Inspect changed 2D and 3D views at both desktop and narrow phone widths, and report the exact
   checks run in the PR or handoff.

## Choosing targeted checks for a brief

- Run what the change can break — not slow unrelated suites. For a new compiler, run:
  - the project's compiler unit tests,
  - `python system/neural_map.py check --target {{name}}`,
  - `python -m unittest discover -s system/tests`.
- Any test run that exits without its test-runner summary line did not finish, regardless of exit
  code: rerun once and report it verbatim.

## Independent review sheet (for structural chunks)

| # | Question | How to check |
|---|---|---|
| 1 | Do every brief check and `neural_map.py check` pass? | Re-run each command cleanly on the branch |
| 2 | Were any required tests skipped? | Read the runner summary and skip list |
| 3 | Can every new test actually fail? | Deliberately break the tested invariant and watch the test fail |
| 4 | Is compilation lossless? | `export(rows)` matches the input by `same_json`; mutating a claim fails the proof |
| 5 | Are rules N1–N10 held? | Check each rule against the diff |
| 6 | Did the change stay inside the brief's allowed files? | Inspect `git diff --stat` |
| 7 | Does every claim match recorded command output? | Trace numbers and summaries to real output |
| 8 | Where the brief was unclear, did the builder ask rather than guess? | Check open questions vs. diff |
| 9 | Are privacy boundaries respected? | No secrets, contacts, raw private bodies, or local paths in git or map outputs |
| 10 | Does the 2D Atlas and 3D Network reflect the change? | Verify counts, labels, domains, and next step; briefs never mark steps complete |
| 11 | Is the code readable and maintainable? | Review lines added and helper clarity |
