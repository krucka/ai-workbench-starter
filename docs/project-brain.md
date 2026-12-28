# One template for what AI models know about a project

When you want AI models to understand your work accurately and get smarter across sessions, it is
tempting to ask whether everything should be a graph neural network (GNN) or a single vector store.
In practice, **graphs, search indexes, and neural networks do different jobs**, and a single
reusable template lets every project pick only the parts that actually win on real questions.

## Which tool does which job

| The job | The right tool | Trained? | Typical workbench example |
|---|---|---|---|
| Know exact facts and how things connect | **Knowledge graph** (`system/neural/`) | No | Which component links to which spec, risk class, or decision |
| Find the right lesson, note, or work document by words | **Full-text search (FTS5)** (`system/ask.py`) | No | Finding relevant lessons or past decisions across Markdown files |
| Find notes or media phrased in different words | **Meaning search + Hybrid Graph RAG** | Uses a ready-made embedding model | Matching photos, transcripts, or synonym-heavy specs |
| Reason, plan, explain, and write code | **AI models themselves** | By their makers | Claude, Codex, Gemini, or a local model |
| Predict how a measurable quantity will behave | **Physics / domain formula or ready-made forecaster**, scored against a simple baseline | Fitted on your own history | Demand, revenue, output, or energy forecasting |
| Stand in for a slow simulation | **Surrogate sampling (Gaussian process)**; a neural net only with thousands of runs | On your own simulation runs | Parameter sweeps or thermal/flow optimization |
| Predict unknown properties across thousands of linked, measured entities | **Graph neural network (GNN)** | On large measured datasets | Road traffic networks, large sensor meshes — rarely a single project |

### Why a knowledge graph is not a GNN

A **knowledge graph** holds exact, cited facts so lookups, counts, and link traversals are
deterministic and auditable. A **GNN** learns statistical patterns across thousands of linked,
measured nodes to predict unknown values.

Do not turn an exact-fact graph (such as a workbench's lessons, project inventory, or architecture
map) into a GNN: a learned network can only guess at facts that should be looked up verbatim, and
a small graph with few measured targets gives a GNN almost nothing to learn. Keep exact facts in
the knowledge graph, use **exact-word and meaning search** to locate prose and media, and adopt a
trained predictive model only beside the graph when there is a real prediction target, enough
measured history, and a measurable win over a simple baseline.

## The seven-part reusable template

Every project — including the workbench's own lessons and work documents — follows the same seven
parts, taking only the parts it needs and in this order:

| Part | What it is | Workbench lessons | Work documents | A data-rich project |
|---|---|---|---|---|
| **1. Facts a model can follow** | Tracked files in git where each thing has an ID, kind, links, source, dates, and checked standing | Curated Markdown sections with ID, scope, PR provenance, and trust standing | Project READMEs, `decisions/`, `failures.md`, dated notes | Structured JSON/files compiled by lossless compilers (`docs/neural-graph.md`) |
| **2. Way in for AI** | One uniform command surface (`system/ask.py`) so every model asks alike and usage can be logged | `ask.py lessons find / show / mark` | `ask.py work now / find / missed` | Project-specific read-only queries (`docs/neural-graph.md`, rule N5) |
| **3. Search** | Exact-word FTS5 first; add meaning search (embeddings) only when it beats the baseline on your scorecard | Built-in SQLite FTS5 (`system/brain/search.py`) | Built-in SQLite FTS5 over Markdown passages | FTS5 + Phase 2 local meaning index |
| **4. Graph and map** | Compiled facts checked for broken links and projected into the 2D Atlas and 3D Network viewer | Built-in `workbench` Knowledge & Harvest Graph (`system/neural_map.py`) | Included in `workbench` target | `python system/scaffold.py neural <project>` |
| **5. Scorecard** | Real past questions with known answers, run offline to measure whether a change actually helps | `ask.py lessons score` (`system/brain/scorecard.py`) | `ask.py work score` | Project questions run before adopting embeddings or models |
| **6. Learning loop** | Log what was shown, used, right, or wrong; promote trust only from external proof; propose links for human yes/no | Local log + `lessons mark` + `from_marks.py` | Local log + `work missed` | Candidate synapses (`scratch/neural-candidates/`) gated by the owner |
| **7. A trained model** | Only with a clear prediction target, sufficient measurements, and an empirical win over a simple baseline | Rarely (optional re-ranking later) | None | Optional separate phase alongside the graph |

## One entry point: `system/ask.py`

Every agent (Claude Code, Codex, Antigravity, Cursor, or a local model) uses the same standard-library
CLI so retrieval works identically across tools and leaves a local usage log in
`scratch/project-brain/log/` (gitignored):

```text
python system/ask.py lessons find "<10-25 words describing what you are about to do>"
python system/ask.py lessons show <id>
python system/ask.py lessons mark <id> held|failed --pr <N> --note "<what showed it>"
python system/ask.py work now <project-or-area>
python system/ask.py work find "<question>" [--in <area>]
python system/ask.py work missed "<question>" --answer "<where it really stood>"
```

- **Describe the job in your own words (10–25 words)** when calling `lessons find`: include the
  tools, file types, folders, and likely pitfalls. Short two-word prompts find very little.
- **`work now <area>`** gathers status, open points, recent decisions, and failure entries straight
  from the area's Markdown documents — each line carrying its file path, line number, and date —
  and reports how many commits landed since each status section was last updated.
- **`work find "<question>"`** searches Markdown passages outside `knowledge/` using FTS5 BM25
  with camelCase splitting and Porter stemming.
- **`work missed`** logs questions that search failed to answer so they can become scorecard items.

## How the workbench actually gets smarter

- **Check lessons by real use, with proof outside the model.** Unchecked memory bloats and
  misleads. Marking a lesson `held` or `failed` only changes `knowledge/` when backed by external
  proof (`--pr` merged on `main`, `--commit` on `main`, `--test`, or `--owner` verified against the
  owner's own words in a session transcript). One external hold promotes `unverified` to
  `validated-once`; two independent external holds promote to `validated-repeatedly`; one confirmed
  failure outranks holds (`docs/knowledge-loop.md`).
- **Keep original words and append forward.** Repeatedly rewriting notes degrades them over time.
  Keep lessons as written, link provenance (PR/commit), and append dated notes in `failures.md`.
- **Measure before adding complexity.** Write a small JSON scorecard of real questions (`ask.py
  lessons score --file ...` or `ask.py work score --file ...`) before introducing embeddings,
  re-rankers, or neural models. Keep an upgrade only when the score improves.
- **Do not fine-tune facts into weights.** Fine-tuning on changing project facts is slow, goes
  stale immediately, and raises hallucination rates. Keep facts in git, search, and graphs; let
  models reason over retrieved evidence.
