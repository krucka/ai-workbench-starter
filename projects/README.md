# projects/

One folder per body of work, created with `python system/scaffold.py add project <name>`. Each
carries:

- `README.md`: the project's living source of truth (goal, risk class, gates, current state).
- `decisions/`: one dated record per decision (`docs/templates/decision-record.md`).
- `failures.md`: the append-only incident log of broken assumptions.
- `evidence-manifest.md`: when a loop or decision needs one (`docs/templates/evidence-manifest.md`).
- `AGENTS.md` + `CLAUDE.md`: only when the project needs rules of its own
  (`--local-rules`); they add to the root rules and win inside the folder.

Everything else (documents, data, scripts, drafts) is organized however the work needs.
