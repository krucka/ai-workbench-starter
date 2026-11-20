# Knowledge index

The map agents load at the start of every session (see `AGENTS.md`). Each row points at the file
to read first for that area. Load an area's knowledge before working in it:

```text
python system/recall.py project:<name> --cat
```

The tables below are generated: `python system/scaffold.py add ...` adds an area, and
`python system/loop.py` updates the lesson counts. Text outside the generated block is yours to
edit through the knowledge loop.

<!-- BEGIN GENERATED: areas (python system/scaffold.py index) -->

## Programs

_None yet. Add one with `python system/scaffold.py add program <name>`._

## Projects

_None yet. Add one with `python system/scaffold.py add project <name>`._

## Domains

_None yet. Add one with `python system/scaffold.py add domain <name>`._

<!-- END GENERATED: areas -->

## Meta

Lessons about the knowledge system itself belong in `meta/`. Only the owner edits it.
