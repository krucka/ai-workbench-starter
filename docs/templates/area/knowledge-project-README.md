# {{title}}

> {{purpose}}

Curated lessons for `{{scope}}`. Agents load this folder before working in `projects/{{name}}/`:

```text
python system/recall.py {{scope}} --cat
```

Lessons arrive through the knowledge loop, never by hand. The files appear as the first lesson of
each kind is absorbed:

- `failures.md`: failure lessons (what did not work, and why)
- `api-reference.md`: facts about the interfaces this project depends on
- `lessons-from-commits.md`: patterns harvested from `Lesson:` commit trailers

Confidence ladder: `unverified`, then `validated-once`, then `validated-repeatedly`. Promote a
lesson only with cited evidence.
