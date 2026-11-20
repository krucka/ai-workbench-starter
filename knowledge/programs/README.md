# knowledge/programs/

What agents have learned about driving each piece of software or service: one folder per program
(`python system/scaffold.py add program <name>`).

Each folder holds:

- `SKILL.md`: the entry point, loaded when a session touches the program.
- `api-reference.md`: the interfaces that work, with source and confidence.
- `failures.md`: what does not work, and why. Append-only.
- `patterns/`: proven recipes (created by the first harvested pattern lesson).
- `CHANGELOG.md`: material changes to the folder.

The program's code and settings, if any, live in `programs/<name>/` at the repo root.
