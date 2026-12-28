# The knowledge loop

How the workbench learns. Agents forget everything between sessions; this loop is how a lesson
learned on Tuesday is waiting for the agent that starts on Friday.

```text
capture -> classify -> absorb -> read back
(a lesson)  (curator)  (writer)   (recall, index, digest)
```

Everything is plain Python (standard library) under `system/`, and every step is deterministic:
no model call decides what enters the knowledge base. The rules do, and the owner holds the rules.

## 1. Capture

Three ways to capture a lesson. All three produce the same JSON envelope in
`system/proposed/pending/`.

### `Lesson:` commit trailers (the default)

Put the lesson in the commit that taught it, in the final trailer block of the message:

```text
Fix the onboarding checklist order

The kickoff call was booked before the order form was signed.

Lesson: Book the onboarding kickoff only after the order form is signed; provisioning waits on it.
Scope: project:customer-onboarding
LessonType: failure

Agent: Claude
Session: 2026-06-09
Scope: onboarding checklist
```

- `Lesson:` (required, repeatable): one envelope per `Lesson:` line. A long lesson may wrap onto
  the following lines.
- `Scope:` (optional): `program:<name>`, `project:<name>` or `domain:<name>`.
- `LessonType:` (optional): `failure`, `api-reference`, `pattern` (default) or `meta`.

Trailers resolve per lesson: a `Scope:` or `LessonType:` attaches to the `Lesson:` above it in the
same block, and a block of several lessons followed by one `Scope:` and `LessonType:` shares them.
That keeps squash-merge messages, which concatenate several commits, routing correctly. The
attribution trailer's free-form `Scope:` (like `Scope: onboarding checklist` above) is not a valid
lesson scope and is ignored for routing. A lesson whose scope cannot be resolved is skipped, never
guessed; pass `--default-scope` to give such lessons a home. A `Lesson:` line that directly
follows a line of prose is treated as a sentence mentioning the convention, and skipped.

### `[[lesson: ...]]` markers (mid-session)

An agent writes a marker in its own reply the moment it learns something:

```text
[[lesson: The CRM export silently stops at 10,000 rows; filter by quarter first | scope: program:crm | type: failure]]
```

`from_agent_session.py` harvests markers from the assistant's own text in a transcript, never from
the user's messages or tool output. Run it by hand
(`python system/reflect/from_agent_session.py --file <transcript.jsonl>`) or through the session
hook below.

### `from_manual.py` (explicit)

```text
python system/reflect/from_manual.py \
  --claim "The CRM export silently stops at 10,000 rows; filter by quarter first." \
  --evidence "Export of all 2025 deals stopped at row 10,000 on 2026-03-04." \
  --scope program:crm --type failure --confidence medium \
  --destination knowledge/programs/crm/failures.md \
  --content-file lesson.md
```

The only collector that may propose any confidence or a `modify`/`supersede` operation. Use
`--dry-run` to see the envelope first, and `-` with `--content-file` or `--evidence-file` to read
from stdin.

## Where harvested lessons land

| Type | Program scope | Project scope | Domain scope |
|---|---|---|---|
| `failure` | `knowledge/programs/<n>/failures.md` | `knowledge/projects/<n>/failures.md` | `knowledge/domains/<n>.md` |
| `api-reference` | `.../api-reference.md` | `.../api-reference.md` | `knowledge/domains/<n>.md` |
| `pattern`, `meta` | `.../patterns/lessons-from-commits.md` | `.../lessons-from-commits.md` | `knowledge/domains/<n>.md` |

Harvested lessons are always low-confidence appends, marked `unverified`, with a durable citation
(the commit subject, and the PR number when known: pass `--pr <N>` when harvesting a branch whose
PR is open, because a branch commit's SHA disappears after a squash merge).

## 2. Classify (the curator)

`system/curator/classifier.py` sorts each pending envelope into `accepted/`, `needs-review/` or
`rejected/`, logging every decision. The owner's `system/curator/rubric.md` picks the policy:

- `bootstrap`: safe appends flow; every `modify` and `supersede` waits for the owner.
- `delegated-v1`: corrections flow too when the absorber's dry run proves they apply cleanly; the
  owner audits afterwards.

Under both: duplicates are rejected (including the same lesson text re-harvested under a new
commit), `knowledge/meta/` is refused, failure lessons must land in a `failures.md` as a dated
`### ` entry, and failure logs stay append-only. Details: `system/curator/README.md`.

**Reviewing escalations.** `python system/digest/weekly.py` lists what waits in
`system/proposed/needs-review/` and why. For each: apply it as is with
`python system/absorb/writer.py --file <path>`, fix the JSON and move it back to `pending/`, or
delete it.

## 3. Absorb (the writer)

`system/absorb/writer.py` applies accepted envelopes and logs each write in
`system/absorb/log.jsonl`:

- **append**: adds the content block (creating the file if needed); idempotent.
- **modify**: updates rows in an `api-reference.md`-style table, found by the first column. The
  envelope content is a table:

  ```markdown
  | Interface | New Source | New Confidence |
  |---|---|---|
  | `export_deals` | docs + test run 2026-03-04 | validated-once |
  ```

  A four-column form, `| Interface | New Interface | New Source | New Confidence |`, also renames
  the key.
- **supersede**: exact-text replacement. Prose around the blocks explains why; each old block must
  match exactly once:

  ```markdown
  Replace:

      <exact old text, each line indented 4 spaces>

  with:

      <exact new text, each line indented 4 spaces>
  ```

`modify` and `supersede` never touch a `failures.md`. Nothing is written when a check fails.

## 4. Read back and search

- `python system/ask.py lessons find "<10-25 words describing your job>"` searches all curated
  lessons with SQLite FTS5 BM25 (camelCase-aware, stemmed) and prints the 15 best matches along
  with each lesson's short ID and trust standing (`docs/project-brain.md`).
- `python system/ask.py lessons show <id>` prints one lesson in full.
- `python system/ask.py work now <area>` and `python system/ask.py work find "<question>"`
  summarize and search work documents outside `knowledge/`.
- `python system/recall.py <scope> --cat` prints one area's complete knowledge files.
- `knowledge/index.md` carries a generated table of every area and how many lessons each has
  absorbed (`python system/scaffold.py index` refreshes it; `writer.py` refuses edits targeting
  the generated `INDEX_BEGIN..INDEX_END` block).
- `python system/digest/weekly.py --since <date>` is the audit: what flowed, what changed, what was
  escalated, what waits.

## How a lesson earns trust

New lessons arrive `unverified`. Following a lesson does not prove it — real results outside the
model do:

```text
python system/ask.py lessons mark <id> held --pr 42 --note "Export stayed exact on Q2 run"
python system/ask.py lessons mark <id> held --commit a1b2c3d --note "Confirmed in build"
python system/ask.py lessons mark <id> failed --owner "that flag was removed" --note "Confirmed by owner"
```

Marks are logged locally in `scratch/project-brain/log/` (gitignored). During the next harvest,
`system/reflect/from_marks.py` checks each mark's proof against git (`--pr` merged on `main`,
`--commit` reachable from `main`, or `--owner` verified in the owner's own words from a session
transcript) and emits curator envelopes to update the lesson's standing:

- One external hold promotes `unverified` → `validated-once`.
- Two independent external holds promote `validated-once` → `validated-repeatedly`.
- One confirmed failure outranks holds and marks the lesson `failed` (in append-only `failures.md`
  files, promotions and failures land as dated `**About:** <id>` notes rather than editing history).

## One call, one harvest at a time: `system/loop.py`

```text
python system/loop.py                                   # classify + absorb what is queued
python system/loop.py --since-ref origin/main --pr 12   # harvest this branch's trailers first
python system/loop.py --since-ref main                  # the same, for a workbench with no remote
python system/loop.py --transcript <session.jsonl>      # harvest a transcript's markers first
python system/loop.py --mine                            # allow harvesting over your own uncommitted harvest edits
python system/loop.py --offline                         # skip origin/main freshness check when offline
python system/loop.py --dry-run                         # report only
```

`system/turn.py` prevents concurrent or stale harvests from colliding:

1. It holds an OS file lock (`system/proposed/.loop.lock`) so two sessions never harvest at once.
2. It stops if `knowledge/` or `system/absorb/log.jsonl` already has uncommitted changes (unless
   `--mine` is passed).
3. When running on `main` with an `origin` remote, it checks that local `main` is not behind
   `origin/main` (skip with `--offline` when disconnected).

When a guard stops the harvest, `loop.py` prints why and exits `3` (nothing written). Otherwise it
runs `from_marks.harvest()`, collects trailers/markers, classifies, absorbs, refreshes
`knowledge/index.md`, audits merged-and-unfiled `Lesson:` trailers on `main`
(`system/reflect/unfiled.py`), and prints a digest. It exits `0` even when envelopes escalate to
`needs-review/` and non-zero only on a hard error or guard refusal.

### Merged and never filed

If a branch with `Lesson:` trailers was merged without running the harvest, those trailers sit in
git history without reaching `knowledge/`. On `main`, `system/reflect/unfiled.py` walks merged
commits against the collector cursor and existing knowledge files, and `loop.py` (as well as the
workbench Knowledge & Harvest Graph banner) reports any unfiled lessons so none fall through the
cracks.

## Optional: harvest at the end of every session

`system/reflect/run_collectors.py` harvests the session's markers and the branch's trailers when an
agent session stops. It only fills `pending/`; run `system/loop.py` to land the lessons. It always
exits 0, so it can never block a session. To turn it on in Claude Code, add this to
`.claude/settings.json` (merge it into an existing `hooks` object rather than replacing it):

```json
{
  "hooks": {
    "SessionEnd": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python \"$CLAUDE_PROJECT_DIR/system/reflect/run_collectors.py\"",
            "timeout": 60
          }
        ]
      }
    ]
  }
}
```

- Use your machine's Python command in place of `python` (see `AGENTS.md`).
- Keep the `timeout`: Claude Code stops a `SessionEnd` hook after 1.5 seconds by default, too
  short for a harvest. The value is in seconds.
- `CLAUDE_PROJECT_DIR` is the folder the session started in, so the command works from any
  subfolder. How a shell reads an environment variable differs; in PowerShell it is
  `$env:CLAUDE_PROJECT_DIR`.
- `SessionEnd` harvests once per session. `Stop` harvests after every turn, catching lessons
  sooner; its transcript can lag the last reply by a moment.
- Set `WORKBENCH_DEFAULT_SCOPE` (for example `project:customer-onboarding`) to give unscoped
  lessons a home.
- To turn it off, delete the key.

## Optional: lessons from your other repositories

If you keep other git repositories, list them in `system/reflect/sibling_repos.json` and
`python system/loop.py --siblings` files their `Lesson:` trailers here, citing each by repo name:

```json
{
  "repos": [
    { "name": "website", "path": "../website", "default_scope": "project:website" }
  ]
}
```

Paths are relative to this repo's root (or absolute). A missing sibling is skipped with a warning;
the same lesson arriving from two repos is filed once.

## Writing your own collector

Any structured source can feed the loop: an error log, a test report, a meeting-notes format. A
collector parses it deterministically and writes envelopes with `system/envelope.py`
(`validate_envelope`, `write_envelope_file`), always as low-confidence appends, using
`system/reflect/cursor.py` to skip what it already emitted. Copy `from_agent_session.py` as a
starting point.
