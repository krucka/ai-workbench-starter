# {{title}}: incident log

Append-only log of broken assumptions in this project: what we believed, what actually happened,
and the evidence. Never rewrite or delete an entry. Correct one with a new dated entry that
supersedes it.

The reusable lesson from an entry also goes through the knowledge loop (a `Lesson:` commit
trailer with `Scope: {{scope}}` and `LessonType: failure`), which files it in
`knowledge/projects/{{name}}/failures.md`, where agents load it at the start of a task.

## Entry format

```markdown
### YYYY-MM-DD - <short symptom>

**Context:** what was being done, and where.
**Symptom:** what was observed.
**Assumption broken:** what we believed that turned out to be wrong.
**Evidence:** test output, screenshot, measurement, message, or commit.
**Outcome:** resolved / worked around / still open.
**Supersedes:** optional pointer to an older entry.
```

## Entries
