# Chunk <id>: <one-line summary>

**Status:** draft (YYYY-MM-DD)
**Project:** `projects/<name>/`
**Depends on:** <merged prerequisite chunk or "none">

## Why

One or two sentences explaining what the owner gains from this chunk.

## Read first

1. Root `AGENTS.md` and `docs/neural-graph.md`
2. `projects/<name>/README.md` (and `projects/<name>/AGENTS.md` if present)
3. `projects/<name>/neural/plan.md` and `projects/<name>/neural/briefs/README.md`
4. This brief

## What to build

- Target input file(s) or folder(s): `<relative paths>`
- Item kinds and deterministic ID rules (never use list position when records can reorder):
  - `<kind>`: `<file>/<collection>/<key>`
- Links to create (explicit `out.link` or cross-file `out.wait` + `out.handle`):
  - `<src kind>` → `<rel>` → `<dst kind or waiting target>`
- Sources, citations, and verbatim `said` trust words (rule N3): `<what applies>`
- Map updates (`manifest.json` domains, labels, seed kinds, or `plan.md` completion line): `<what changes>`

## You may touch

- `projects/<name>/neural/compilers/<module>.py`
- `projects/<name>/neural/compilers/__init__.py`
- `projects/<name>/neural/manifest.json` (if labels/domains/steps change)
- `projects/<name>/neural/plan.md` (if recording `Chunk <id> as built`)
- `<test file path>`

Everything else is out of scope for this chunk.

## Done means

- [ ] New compiler unit tests pass, including a mutation check proving altered claims fail `same_json`.
- [ ] `python system/neural_map.py check --target <name>` exits 0 with expected item/link/waiting counts.
- [ ] `python -m unittest discover -s system/tests` passes with zero failures.
- [ ] Updated 2D Atlas and 3D Network verified (note desktop/phone check or mark unverified if no browser ran).

## Stop and ask

- Any ambiguity in item IDs, link targets, or trust/caution wording.
- Any need to install software, modify authoritative data files, or read private folders.

## Hand back

Include in the PR or branch summary:
1. Exact commands run and their verbatim summary lines.
2. Item, claim, link, and waiting counts from `neural_map.py check`.
3. What changed on the 2D Atlas and 3D Network, and what remains unverified.
4. Any `Lesson:` trailers learned while building this chunk.
