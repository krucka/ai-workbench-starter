# system/curator/

The judgment layer. `classifier.py` reads envelopes from `../proposed/pending/` and moves each to
`accepted/`, `needs-review/` (waits for the owner) or `rejected/`, recording every decision in
`log.jsonl`.

The owner's `rubric.md` sets the policy. Agents never edit it.

## Bootstrap policy (no rubric, or a rubric without `policy: delegated-v1`)

- **Accept:** a well-formed `append` to a non-meta knowledge file, new or existing, whose
  destination matches its scope and whose content is not already there.
- **Reject:** malformed envelopes; exact duplicate content; an append whose lesson text (30
  characters or more) already appears in the destination, which is a re-harvest of a known lesson.
- **Escalate:** every `modify` and `supersede`; anything aimed at `knowledge/meta/`; a failure
  lesson not aimed at a `failures.md`; a `failures.md` append that does not start with a dated
  `### ` entry.

## Delegated policy (`policy: delegated-v1`)

Everything above, plus: `modify` and `supersede` are accepted when the absorber's dry run
(`writer.preflight_envelope`) proves the edit applies cleanly, meaning the destination exists, the
content parses, and every target matches exactly once. A failed preflight escalates with the
reason; an edit that is already applied is rejected as a no-op. `failures.md` stays append-only
under every policy.

Under delegation the owner's review moves from approving each envelope beforehand to auditing the
digest afterwards (`python system/digest/weekly.py --since <date>`). Deleting the rubric, or its
`policy:` line, returns to bootstrap at once.
