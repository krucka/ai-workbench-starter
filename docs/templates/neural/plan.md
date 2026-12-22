# {{title}}: neural knowledge-graph plan

**Status:** scaffolded {{date}} (update this line as phases complete)
**Project:** `projects/{{name}}/`
**Risk class:** {{risk}}
**Guide:** `docs/neural-graph.md`
**Hand-off protocol & review sheet:** `projects/{{name}}/neural/briefs/README.md`

> {{purpose}}

## 1. Goal and scope

Describe what this project's neural knowledge graph covers, which structured files or folders stay
authoritative in git, and what questions the owner wants answered with citations.

- Authoritative inputs in git: TBD (starts with `neural/data/sample.json` as a working template)
- External/local evidence folders (read-only, outside git): TBD
- Out of scope / untouched by this plan: TBD

## 2. Rules (N1–N10)

This plan follows rules N1–N10 in `docs/neural-graph.md`:

- **N1. Git stays the truth:** the compiled graph (in memory or in a local database) is a cache.
- **N2. Intent first:** no model writes authoritative designs, figures, or decisions directly.
- **N3. Verbatim claims:** keep exact JSON types (`same_json`) and provenance/trust wording intact.
- **N4. Local when it runs:** local indexes and models bind to loopback and never upload private
  files.
- **N5. One door:** all graph queries go through one package and read-only lookups.
- **N6. No private rows in git or on the map:** tests use synthetic fixtures; map projections use
  opaque node hashes and allowlisted labels only.
- **N7. Map and help first:** every graph change keeps the 2D Atlas, 3D Network, and `? Help`
  current.
- **N8. One chunk, one brief, one branch/PR:** every compiler passes round-trip `same_json` proof.
- **N9. Owner's release gates stand:** pause before installs, background services, indexing private
  folders, or changing sensitive/safety wording.
- **N10. Local compute etiquette:** check local GPU/CPU load before heavy indexing runs.

## 3. Phases

Steps backed by registered files in `manifest.json` count as built automatically once those files
compile and pass lossless round-trip export. Non-file milestones count as built once their
implementation merges with a line starting with `Chunk <id> as built, YYYY-MM-DD.` below.

| Phase | Step ID | What | Gate |
|---|---|---|---|
| Phase 0 | `0-frame` | Manifest, starter compiler, and `neural_map.py check` passing | `python system/neural_map.py check --target {{name}}` exits 0 |
| Phase 1 | `1a` | First real project data compiler(s) | Lossless `same_json` round-trip proof; waiting links explicit; map updated |
| Phase 1 | `1b` | Cross-file links and remaining structured inputs | Every registered input compiles, proves, and shows on the 2D/3D map |
| Phase 2 | `2a` | Local read-only evidence catalog (SHA-256 hashes, zero inference) | Complete inventory with explicit unavailable/overlap counts; private folders untouched |
| Phase 2 | `2b` | Local model benchmark on screened sample | Objective retrieval/quality comparison recorded before full indexing |
| Phase 2 | `2c` | Local meaning index (embeddings / captions / full-text) | Owner approves folders and privacy rules first; reloads without re-running models |
| Ask | `ask` | Hybrid Graph RAG (agent read-only tools + Ask UI) | Evaluation question set passes with cited sources and explicit "not in the graph" refusals |
| Later | `later` | Domain overlays and owner-gated candidate proposal queue | Decided separately after Ask passes its gate |

## 4. Completion log

Record each non-file milestone here in the same PR/branch that builds it, using the exact prefix
`Chunk <id> as built, YYYY-MM-DD.`:

<!-- Example:
Chunk 2a as built, 2026-01-15. Local read-only catalog verified in `evidence/2a-summary.json`.
-->

## 5. Open questions for the owner

1. Which real files or folders in `projects/{{name}}/` should become chunk `1a`?
2. Should Phase 1 stay purely in-memory (`system/neural/`) or add a local PostgreSQL + pgvector
   database in Phase 0/2?
3. Are there any project-specific caution notices (set in `manifest.json` under `"notice"`) or
   sensitive fields that must never appear in display labels?
