# Handing work between sessions: two rails

Sometimes two agent sessions work the same piece of work at once: one on a phone while the owner is
away from the desk, one on the computer; or a cloud session and a local one. Each needs the other's
current state quickly, and neither should wait for a review to get it.

The rule: **state** is fast and unreviewed; **knowledge** is slow and reviewed. Keep them on
separate rails.

## Rail 1: live state rides the shared task branch

- One long-lived branch per piece of work (an "arc"), however many rounds it takes. Rounds are
  commits, not new branches and not new PRs.
- **Forward handoff:** the session that did a round commits a short record (for example
  `projects/<name>/notes/<date>-<topic>.md`) ending with an **"Owed to the other session"**
  checklist, and pushes it during the work, not only at the end.
- **Backward handoff:** the other session appends a dated **"Outcome"** section to the same record
  (what it found, what the checklist showed) as a small commit on the same branch. The next round
  starts with `git pull` instead of a retelling.
- Both sides run `git pull --rebase` before pushing, and never rewrite the other session's commits
  (no force-push on a shared branch).
- Records on an unmerged branch are evidence in flight, not curated truth. They become knowledge
  when the arc merges: `failures.md` appends and `Lesson:` trailers ride the same branch.

## Rail 2: curated knowledge, one PR per arc

At the end of the arc, open one PR for the branch, run the review, and the owner merges it. The
knowledge loop harvests its lessons. Never one PR per round: review latency is a feature for
knowledge and a bug for state.

## Messages between sessions are transport, not record

Some agent tools can message another session directly. That is useful for speed, but a message can
be dropped, for instance when a cloud session's container idles. Anything a session must not miss
goes on the branch. A message is never the only copy of an instruction.

## Who carries what

| Payload | Carrier |
|---|---|
| Photos, actions taken by hand, things the owner saw | owner -> session -> committed to the record |
| Results, readings, verdicts | the session that has them -> an "Outcome" append on the record |
| Step lists, checklists, what is owed | the session that wrote them -> the record on the branch |
| Corrections to earlier evidence | whoever finds them -> a dated `failures.md` append on the branch |

## Write it so that the next session finds it

`python system/ask.py work now <area>` and `python system/ask.py work find "<question>"` read
Markdown files outside `knowledge/` (`projects/`, `programs/`, `tools/`, `docs/`). They cannot
find answers that live only in chat history or inside generated HTML.

- **Put current state under clear Markdown headings** (`## Status`, `## Next steps`, `## Open
  questions`, `## Decisions`, `## Failures`) in the project's `README.md` or dated notes, with an
  explicit `YYYY-MM-DD` date near the heading so `work now` can tell how fresh it is.
- **Name concrete terms, not only pronouns or jargon:** include the tool, file, error message, or
  decision subject in the heading or opening sentence so word search lands on the exact passage.
- **When a search misses a real answer**, log it with
  `python system/ask.py work missed "<question>" --answer "<file or note>"` so you can see where
  prose was missing or phrased differently.
