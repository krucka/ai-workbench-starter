# {{title}}

> {{purpose}}

This is the program's SKILL file: the entry point for any agent session that drives or reads
{{title}}. Load it, then `api-reference.md` and `failures.md`, before acting.

## Confidence labels used in this folder

- `unverified`: from documentation, memory, or a single unconfirmed report.
- `validated-once`: confirmed by one real run or observation (cite it).
- `validated-repeatedly`: confirmed across several independent runs.

Every claim carries one label. A promotion adds its evidence to the `Source` column; never raise a
claim's confidence without it. Envelope confidence maps as `low` = unverified, `medium` =
validated-once, `high` = validated-repeatedly.

## When to load this folder

- TBD: the tasks that touch {{title}}.

## Known constraints

- TBD: limits, quotas and gotchas, added as they are learned.

## Where to look next

- `api-reference.md`: the interfaces that work, how to use them, and their confidence.
- `failures.md`: what does not work, and why (append-only).
- `patterns/`: proven recipes; harvested lessons land in `patterns/lessons-from-commits.md`.
- `CHANGELOG.md`: material changes to this folder.
