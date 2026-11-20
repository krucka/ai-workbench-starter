# system/proposed/

Staging area for envelopes between the collectors and the absorber. The subfolders are gitignored
because their contents are transient; the tools create them as needed.

- `pending/`: new envelopes from the collectors. The curator reads from here.
- `accepted/`: envelopes the curator passed. The absorber reads from here.
- `needs-review/`: escalated to the owner. Review each one: move it back to `pending/` (edited if
  needed) to retry it, or delete it.
- `rejected/`: malformed or duplicate envelopes, kept briefly for inspection.
- `absorbed/`: envelopes already written into `knowledge/`.
- `.harvested.json`: the collectors' dedup cursor.

This README is committed so the staging area is visible in the repo even while the loop is idle.
