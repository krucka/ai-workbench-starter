# system/reflect/

Collectors. Each turns one kind of source into envelopes in `../proposed/pending/`. None calls a
model: each parses a structured source deterministically. None writes `knowledge/`.

| Collector | Source | What it harvests |
|---|---|---|
| `from_manual.py` | a person or agent, on the command line | one explicit lesson, any confidence or operation |
| `from_git_commit.py` | `git log` | `Lesson:` commit trailers |
| `from_agent_session.py` | a transcript JSONL | inline `[[lesson: ...]]` markers in the agent's own text |

Machine-harvested envelopes are always `operation: append` with `confidence: low`. All collectors
share the gitignored dedup cursor in `cursor.py`, so re-running over the same source only emits
what is new.

Also here:

- `run_collectors.py`: the opt-in session hook that runs the two automatic collectors when an
  agent session stops. It always exits 0.
- `sibling_repos.json`: other git checkouts whose `Lesson:` trailers this repo collects
  (`python system/loop.py --siblings`). Empty by default.

Formats, examples and the hook setup: `../../docs/knowledge-loop.md`.
