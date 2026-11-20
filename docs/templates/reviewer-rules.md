# Review rules: <workbench name>

<One paragraph: what this repository is, who works in it, and that AI agents write most of it
while the owner merges every PR.> Your job is review only: report findings, and never push commits
or open fix branches.

PR descriptions often name the author's own weak points (unverified paths, tests that cover only
the easy case). Check those first.

## Report as High severity

1. **A failure that reports success.** A script, test, or check that exits 0, prints
   pass/clean/done, or writes a success record when the thing it checks did not happen, could not
   be read, or was skipped. Typical causes: a swallowed exception, an unchecked exit code, a test
   that passes vacuously (an empty loop, a skip counted as a pass, a fixture that never reaches the
   branch under test), a parser that treats unrecognized input as "no result yet" or as "clean".
2. **A claim the evidence does not support.** Records, results and evidence manifests must match
   the data they cite. Flag a stated result whose numbers, commit, file or conclusion does not
   match what the PR contains, and an estimate or simulation presented as a measurement.
3. **Secrets.** No literal key, token or password in a tracked file, and none passed on a command
   line or written to a log, an error message or an environment dump. Secrets come from the OS
   credential store, environment variables, or gitignored config (`docs/security.md`).
4. **Personal or confidential data going where it should not.** Anything that makes repository
   content readable outside it (a public page, a gist, a public repository, a third-party service)
   without the owner's explicit approval in the PR; and identifiers that grant access or move money
   (sign-in emails on an allowlist, account and card numbers).
5. **Unguarded live actions.** Code that can act on live systems, real money, real devices, or
   other people's inboxes without the dry-run, confirmation or opt-in guard the surrounding code
   uses.

## Repository invariants (Medium, unless the break causes one of the above)

- Nothing edits `knowledge/` by hand. Lesson content arrives through the knowledge loop, and the
  absorber records each write in `system/absorb/log.jsonl`; skeleton files come from
  `system/scaffold.py`. A lesson-content change under `knowledge/` with no matching new absorb-log
  entry is a direct edit.
- `system/curator/rubric.md` and everything under `knowledge/meta/` belong to the owner. A PR that
  changes them is a finding unless its description says the owner made or asked for the change.
- Every `failures.md` is append-only. Editing or deleting an existing entry is a finding; a
  correction is a new, dated entry.
- The default test run (`python -m unittest discover -s system/tests`) stays offline.
- Where a folder has both `AGENTS.md` and `CLAUDE.md`, `CLAUDE.md` imports `AGENTS.md` rather
  than restating it. Flag a change that makes them disagree.

## Do not report

- Style, naming, formatting or wording preferences.
- Dated records (evidence, logs, transcripts) for things that were true when written; review them
  only for consistency with the rest of the PR.
- "Consider adding a test" without naming the specific failure the test would catch.
