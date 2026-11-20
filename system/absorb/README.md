# system/absorb/

`writer.py` applies accepted envelopes to their `knowledge/` destination, moves each envelope to
`../proposed/absorbed/`, and records the write in `log.jsonl`. It is the only code that writes
lesson content into `knowledge/`.

| Operation | What it does | Destination |
|---|---|---|
| `append` | Adds the content block if it is not already there. | Created if missing. |
| `modify` | Updates the last two cells (Source, Confidence) of table rows found by their first-column key, and can rename the key. | Must exist; not a `failures.md`. |
| `supersede` | Replaces exact text blocks, each matching exactly once. | Must exist; not a `failures.md`. |

A failed check writes nothing. Content formats for `modify` and `supersede` are in
`../../docs/knowledge-loop.md`.
