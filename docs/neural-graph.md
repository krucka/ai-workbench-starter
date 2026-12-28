# Neural knowledge graphs, maps, and 3D network views

A plain markdown knowledge base works well for rules and lessons. When a project accumulates
hundreds of structured records, cross-file references, photos, documents, or open questions, it
outgrows manual reading: agents waste time grepping across files, and links between records stay
invisible.

This workbench includes a reusable **neural knowledge-graph structure** — complete with a
standard-library Python compiler core, a phased execution plan, an interactive **2D Atlas**, and
an interactive **3D Network** viewer — that works out of the box for the workbench itself and can
be applied to any project.

## Quick start

Explore your workbench's own **Knowledge & Harvest Graph** (areas, doctrine, individual lessons
with 4-bucket trust standing and PR provenance, decisions, failure logs, harvest queue counts,
unfiled-lesson audit, and adopted neural projects) right now with zero extra installs:

```text
python system/neural_map.py check
python system/neural_map.py serve --port 8765
```

Open the printed `http://127.0.0.1:8765/` address in a browser. Switch between **Atlas** (2D
architecture flow, live harvest & trust banner, optional read-only Open PRs strip, domain
drill-downs, and dependency-gated build plan; auto-refreshes every 60 s and on tab return) and
**3D Network** (3-level semantic zoom: Sources → Kinds → Items, Detailed view, Auto-zoom,
Force/Galaxy/Layers/Spatial layouts, volumetric glowing ribbons, direct curved-wire picking and
relationship filtering, collapsible click-to-solo mini domain legend, "What changed?" Diff mode,
Glass-Box Ask drawer, shortest-path tracing, and `? Help`).

To export a self-contained offline copy (opens directly from disk with no running server):

```text
python system/neural_map.py build --out scratch/neural-map
```

To apply the same phased plan, brief workflow, lossless compiler pattern, and 2D/3D map to any
existing project in `projects/<name>/`:

```text
python system/scaffold.py neural <project>
python system/neural_map.py check --target <project>
```

### Privacy-restricted areas in the workbench graph

If a project holds sensitive personal or confidential notes that should never appear as titles or
citations on the workbench map or in Glass-Box Ask, mark it restricted either by adding
`**Privacy:** restricted` to `projects/<name>/README.md` or listing its slug under
`"restricted_areas"` in `knowledge/privacy.json`. Total lesson counts remain accurate while that
area's lesson text, decisions, and failure entries stay hidden from the map and Ask queries.

## The six layers

| Layer | What it is | What the owner gets |
|---|---|---|
| **Authoritative files** (today) | Structured data files, specs, configs, and records committed in git | Unchanged source of truth (rule N1) |
| **Knowledge graph** (Phase 1) | Every item, exact typed claim, cited source, explicit link, and unresolved waiting link compiled from git | Inspect any item, trace links across files, and see what still waits |
| **Meaning index** (Phase 2) | Local metadata catalog by content hash, objective local model benchmark, and local embeddings/captions | Search documents, notes, or media by what they show or say without uploading private files |
| **Ask box / Hybrid Graph RAG** | Combines meaning search, exact keyword search, and graph traversal, answered locally from retrieved evidence | Cited answers with explicit refusal ("not in the graph") when evidence is absent |
| **Domain overlays** (Later) | Project-specific views (spatial placement, timelines, captured comparisons) built on top of the graph | Visual comparison between authoritative specs and observed evidence |
| **Candidate proposals** (Later) | Links or findings proposed by models, each carrying its evidence | An owner-gated yes/no queue; approved items enter git through the normal workflow |

### Knowledge graph vs. search vs. graph neural network

A **knowledge graph** links structured facts so exact questions, counts, and traversals are
deterministic. **Full-text search (`system/ask.py`) and Hybrid Graph RAG** combine keyword
matching, graph hops, and optional local embeddings to retrieve grounded evidence with citations.
A **graph neural network (GNN)** is a learned model trained to predict unknown values over a
large measured graph; never label a knowledge graph a GNN, and adopt a GNN only when you have a
clear prediction target and enough measured examples to beat simpler baselines. See
`docs/project-brain.md` for the full seven-part template and "which tool does which job" decision
guide.

## Interactive 3D Network features and auto-hidden overlays

The viewer (`system/neural/viewer/`) keeps the default canvas calm and reveals optional overlay
chips only when their backing data exists (following `docs/human-centered-design.md`):

- **Volumetric ribbons & direct wire interaction:** focused pathways, shortest paths, diff
  additions, and Ask graph hops render as glowing camera-facing WebGL ribbons (with Canvas2D
  fallback and static glow under `prefers-reduced-motion`). Hover or click any curved wire to open
  the Edge Inspector and filter by relationship type, or click the collapsible mini domain legend
  to solo a domain (`Shift+click` to multi-toggle).
- **Real-time progress & open-PR roadmap:** the 2D Atlas polls `/api/status` every 60 seconds and
  refreshes on tab return (`visibilitychange`), showing a stale warning if a refresh fails. When
  the workbench sits on GitHub and `gh` is available, read-only open PR numbers, draft flags, and
  matched graph inputs appear in a separate strip (never PR titles, bodies, or authors, and never
  marking a roadmap step built). Manifest steps can declare `"depends_on": ["<step-id>"]` so
  downstream work stays gated until prerequisites are built.
- **"What changed?" 3D Diff Mode (`C`):** `system/neural/diff.py` compares verified local `HEAD`
  against its most recent input-changing ancestor in temporary directories using `git archive` —
  never touching the working tree or executing historical compiler code. Additions glow emerald
  and changes glow amber across Levels 1–3; allowlisted open PRs support a safe `input-only` diff.
- **Spatial layout (`version: 2` `pos`):** compilers can attach local `[x, y, z]` coordinates via
  `Rows.item(..., props={"pos": [x, y, z]})` (rounded to 0.5 units). The **Spatial** layout places
  located items on a compass-ringed ground plane (`N/E/S/W`) and floats abstract layers above
  their connected anchors; graphs without `pos` (`version: 1`) degrade cleanly to schematic strata.
  Caution-flagged items (`context_kinds`) carry a dashed amber halo and verbatim notice.
- **Safe deep-link hook:** project manifests may set `"detail_url_template"` (relative or loopback
  URL containing `{key}`) and `"scene_kinds"` (`FLAG_SCENE = 4`) to show an `Open in app` button
  in the node inspector.
- **Glass-Box Ask (`G`):** active out of the box for `workbench` (`system/neural/ask_bridge.py`
  combining FTS5 exact-word search + 2-hop graph traversal + grounded citations + explicit
  `"Not in the graph"` refusals). Graph hops highlight in gold, exact-word seeds in sky blue, and
  semantic vector hits (when configured) as floating violet evidence orbs. State is strictly
  transient (never persisted to `localStorage`).
- **Opt-in Live Pulse (`L`, hidden by default):** appears only when
  `scratch/neural-live/<target>.json` provides sanitized 16-hex active-node telemetry; strictly
  off until toggled on, and stops polling when toggled off or hidden.
- **Candidate Synapses (`K`, hidden by default):** appears only when
  `projects/<slug>/neural/candidates.json` or `scratch/neural-candidates/<target>.json` holds
  proposed links. Renders dashed candidate arcs; owner accept/reject clicks write only to
  gitignored `scratch/neural-decisions/<target>.jsonl`, and caution-flagged proposals are locked
  read-only (HTTP 403).

## The ten rules (N1–N10)

Every project that adopts the neural knowledge-graph structure holds to these ten checkable rules:

- **N1. Git stays the truth.** Authoritative files live in git. Any compiled graph or local
  database is a reproducible cache that can be dropped and rebuilt from a checkout. Human
  decisions enter git through tracked files before being compiled in.
- **N2. Intent first.** No learned model silently rewrites authoritative designs, specifications,
  dimensions, or decisions. Models retrieve, link, explain, and propose.
- **N3. Claims keep their own words.** Preserve each source's exact value types (`1`, `1.0`, and
  `true` remain distinct) and copy provenance or confidence wording verbatim rather than inventing
  unapproved ratings.
- **N4. Local when it runs.** Local indexes, databases, and inference servers bind to loopback
  (`127.0.0.1` / `::1`) and never upload private files, photos, or records to external services.
  When using hosted coding agents, work from IDs, counts, hashes, and synthetic fixtures; open
  real private files only where the owner explicitly allows it.
- **N5. One door.** All graph reads, queries, and database connections go through one dedicated
  package with named read-only lookups — never ad-hoc SQL scattered across scripts or UI code.
- **N6. No raw index rows or secrets in git or on the map.** Tests use synthetic fixtures. Map and
  3D projections emit opaque 16-hex node hashes, allowlisted display labels, counts, and link
  structure — never raw note bodies, contacts, secrets, or local file paths.
- **N7. Map and help first.** Every new graph source or viewer feature ships with its map update
  and built-in `? Help` explanation in the same change.
- **N8. One chunk, one brief, one pull request (or branch).** Each structural chunk has a written
  brief stating allowed files, targeted verification commands, and lossless round-trip export
  proofs (`same_json`).
- **N9. Owner's release gates stand.** Installing software, starting persistent background
  services, deleting data, indexing private folders, or changing safety-critical wording always
  waits for the owner's explicit yes.
- **N10. Local compute etiquette.** Check that local CPU/GPU resources are free before starting
  heavy indexing or embedding runs, and stop temporary local model servers when finished.

## Keeping the map current

This rule applies to **every agent** (Claude Code, Codex, Antigravity, Cursor, and any other) on
every change to a neural knowledge graph — including plans, briefs, compilers, registered data,
fixes, and reversions:

1. **Before work:** identify what the 2D Atlas and 3D Network should reflect, and include any
   needed `manifest.json` or compiler updates in the brief.
2. **In the same branch or PR:** update the compiler registry, `manifest.json` metadata, and
   `plan.md` completion entries (`Chunk <id> as built, YYYY-MM-DD.`) where applicable. Never mark a
   step built from a brief or unmerged branch alone; counts stay derived automatically from the
   compiled inputs.
3. **Verify before finishing:** run `python system/neural_map.py check` (must exit 0 with zero
   failures) and inspect changed map/3D views at both desktop and narrow phone widths.
4. **In the PR or handoff:** state what changed on the map, which check proves it, and what
   remains unverified.
5. **Data changes carry their graph update:** whoever changes a project's registered structured
   data is responsible for updating its graph compiler and map check in the same arc.

## Growing to local PostgreSQL and pgvector

The built-in engine in `system/neural/` runs purely in standard-library Python with zero installs
and handles thousands of items cleanly in memory. When a project needs persistent SQL joins,
concurrent readers, spatial queries, full-text search, or `pgvector` similarity search over a
large Phase 2 meaning index:

1. **Install locally on the owner's explicit yes** and record exact versions and checksums.
2. **Loopback only, no passwords in files:** bind to `127.0.0.1` and `::1` only, use OS
   authentication rather than `trust` or plaintext passwords, and split roles into read-only
   (agents, Ask box, viewer), build (compiles and atomic schema swaps), and admin (one-time init).
3. **One schema per checkout:** isolate each git worktree into its own schema so parallel agent
   branches never collide, and swap newly compiled schemas atomically only after round-trip
   `same_json` proofs pass.
4. **Throwaway test cluster with a guard:** database tests create and delete a marked temporary
   cluster on a free port and refuse to touch the real cluster.
5. **Backups:** the compiled database cluster is a disposable cache (rebuilt from git); expensive
   computed embeddings or captions belong in your local backup outside git.

## Reference: built-in commands

| Command | Purpose |
|---|---|
| `python system/scaffold.py neural <project>` | Add `projects/<project>/neural/` plan, briefs, manifest, and starter lossless compiler |
| `python system/neural_map.py targets` | List the workbench target and all projects with `projects/<name>/neural/` |
| `python system/neural_map.py check` | Compile, prove lossless round-trip export, and validate privacy/schema for all targets |
| `python system/neural_map.py check --target <id>` | Verify one target (`workbench` or a project slug) |
| `python system/neural_map.py build --out <dir>` | Export a static offline 2D Atlas + 3D Network bundle (e.g. `scratch/neural-map`) |
| `python system/neural_map.py serve --port 8765` | Run the read-only loopback 2D/3D viewer on `http://127.0.0.1:8765/` |
