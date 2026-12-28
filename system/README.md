# system/

The knowledge loop: the code that turns what agents learn into curated markdown in
`../knowledge/`. Every source (a person, an agent session, a commit trailer) produces lessons in
one **envelope** format; the curator decides what may flow on its own; the absorber writes it.
Python 3.10+ standard library only.

## Pipeline

```text
source -> reflect/ collector (+ from_marks.py) -> proposed/pending/*.json
       -> curator/classifier.py
            |- proposed/accepted/*.json
            |- proposed/needs-review/*.json   (waits for the owner)
            `- proposed/rejected/*.json
       -> absorb/writer.py -> edits ../knowledge/ files, logs to absorb/log.jsonl
                            `- proposed/absorbed/*.json
       -> scaffold.py refreshes ../knowledge/index.md
       -> unfiled.py audits merged-and-unfiled Lesson: trailers on main
       -> ask.py / recall.py / digest/weekly.py / neural_map.py read it back
```

`loop.py` runs the whole chain in one call, guarded by `turn.py` so only one harvest runs at a time.

## The envelope

```json
{
  "id": "uuid",
  "source": "agent_session | chat | git_commit | iteration_log | manual",
  "source_context": { "collector": "...", "captured_at": "..." },
  "proposed_lesson": {
    "claim": "...",
    "evidence": "...",
    "scope": "program:<name> | project:<name> | domain:<name>",
    "type": "api-reference | pattern | failure | meta",
    "confidence": "low | medium | high"
  },
  "proposed_destination": "knowledge/programs/<name>/api-reference.md",
  "proposed_edit": { "operation": "append | modify | supersede", "content": "..." }
}
```

`envelope.py` enforces the schema: the destination must sit under `knowledge/`, match the scope,
and never be `knowledge/meta/`.

## Commands

```text
python system/ask.py lessons find "<job>"          # FTS5 search over curated lessons
python system/ask.py lessons mark <id> held --pr 12 --note "..."  # record real-use trust proof
python system/ask.py work now <project>            # live status, open points, decisions, failures
python system/ask.py work find "<question>"        # search Markdown work documents
python system/loop.py                              # classify + absorb what is queued (locked by turn.py)
python system/loop.py --since-ref origin/main      # harvest Lesson: trailers + marks + unfiled audit
python system/reflect/from_manual.py --help        # capture one lesson by hand
python system/recall.py project:<name> --cat       # read an area's knowledge
python system/digest/weekly.py --since 2026-01-01  # audit what flowed and what waits
python system/scaffold.py add project <name>       # create a new area
python system/scaffold.py neural <project>         # add a neural graph plan and 2D/3D map to a project
python system/neural_map.py check                  # compile, prove, and validate all neural graphs
python system/neural_map.py serve --port 8765      # open the interactive 2D atlas and 3D network view
```

## Layout

- `ask.py` and `brain/`: SQLite FTS5 full-text search over lessons (`lessons.py`) and work
  Markdown documents (`records.py`, `work.py`), local query/mark log (`log.py`), owner transcript
  verifier (`said.py`), and generic scorecard runner (`scorecard.py`).
- `turn.py`: OS harvest lock, uncommitted-harvest guard, and `origin/main` freshness check.
- `reflect/`: collectors (`from_manual.py`, `from_git_commit.py`, `from_agent_session.py`,
  `from_marks.py`), the unfiled merged-trailer auditor (`unfiled.py`), the shared dedup
  `cursor.py`, the opt-in session hook `run_collectors.py`, and `sibling_repos.json` for
  harvesting other repos into this one.
- `curator/`: `classifier.py` and the owner's `rubric.md`, which sets the policy.
- `absorb/`: `writer.py`, the only code that writes lessons into `knowledge/` (and guards the
  generated block in `knowledge/index.md`).
- `digest/`: `weekly.py`, the audit summary.
- `neural/`: the standard-library neural knowledge-graph engine (`same.py`, `paths.py`, `rows.py`,
  `engine.py`, `workbench.py`, `diff.py`, `ask_bridge.py`, `server.py`) and zero-dependency 2D
  Atlas + 3D Network `viewer/`.
- `neural_map.py`: CLI for listing, checking, exporting, and serving neural maps.
- `proposed/`: the gitignored staging queues.
- `scaffold.py`, `recall.py`, `loop.py`, `envelope.py`: see their docstrings.
- `tests/`: `python -m unittest discover -s system/tests` (offline, no installs).

## Principles

- One envelope format, whatever the source.
- Machine-harvested lessons are always low-confidence appends.
- The curator cannot change its own rules: `curator/rubric.md` and `knowledge/meta/` belong to
  the owner.
- Nothing in the loop destroys history. A bad lesson is corrected forward (a supersede or a dated
  note) or reverted with git.

The full guide is `../docs/knowledge-loop.md`.
