# knowledge/

The workbench's long-term memory: what agents have learned, in plain markdown, so the next session
starts from it instead of from zero.

## Layout

- `index.md`: the map. Agents read it at the start of every session.
- `programs/<name>/`: how to drive a piece of software or a service (`SKILL.md` first, then
  `api-reference.md` and `failures.md`).
- `projects/<name>/`: lessons tied to one project.
- `domains/<name>.md`: cross-cutting lessons that hold beyond one program or project. This is
  where knowledge compounds.
- `meta/`: lessons about the knowledge system itself. Only the owner edits it.

## Rules

- Markdown only. No database: git history is the audit trail.
- Lessons arrive through the knowledge loop (`system/`), never by hand: capture with
  `system/reflect/from_manual.py`, a `Lesson:` commit trailer or a `[[lesson: ...]]` marker,
  then run `python system/loop.py`. See `docs/knowledge-loop.md`.
- New areas come from `python system/scaffold.py add <program|project|domain> <name>`, which
  writes the skeleton files and updates `index.md`.
- Every `failures.md` is append-only. Correct an entry with a new dated entry; old entries stay.
- Every claim carries a confidence label (`unverified`, `validated-once`,
  `validated-repeatedly`). A promotion cites its evidence.
