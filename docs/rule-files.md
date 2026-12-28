# Rule files: what each agent reads of them

An agent that finds a rule file too long cuts it and says nothing. The rules past the cut are not
broken; the agent has never seen them. So `AGENTS.md`, and every project's own, stay short enough for
the strictest agent.

**The rule:** every `AGENTS.md` stays under 20,000 bytes. `system/tests/test_rule_files.py` checks
that and the limits below. Run it after changing a rule file:

```text
python -m unittest system.tests.test_rule_files
```

## The limits

Read from each maker's documentation in December 2026. They change, so follow the link before you rely
on a number.

| Agent | What it reads | Limit |
|---|---|---|
| Antigravity (Google's Gemini) | `AGENTS.md` in the folder it was opened in and the folders above it, never in the folders below; `.agents/rules/*.md` | The first 24,000 bytes of each file, and 20,000 tokens for all always-on rules together ([source](https://antigravity.google/docs/rules)) |
| Codex | `AGENTS.md` from the repository root down to the folder it was started in | 32 KiB for all of them together, then it stops adding files ([source](https://learn.chatgpt.com/docs/agent-configuration/agents-md)) |
| Claude Code | `CLAUDE.md`, which here imports `AGENTS.md`; a project's own when it works there | Advice, not a cut: under 200 lines, since longer files are followed less well ([source](https://code.claude.com/docs/en/memory)) |
| Cursor, Grok Build | `AGENTS.md`, in subfolders too; `.cursor/rules/` | Advice: under 500 lines for a rule ([source](https://cursor.com/docs/rules)) |

Antigravity counts bytes as the file sits on disk. With Windows line endings a file is one byte longer
per line than git shows, so the check counts them that way.

This was learned the hard way: in December 2026 a 39,157-byte `AGENTS.md` reached Gemini cut at byte
23,959. Everything after that, including how to sign its work, had never been in front of it.

## When a file gets too long

- Move reference text (tables, long explanations, command lists) word for word into a doc, and leave
  the rule itself in `AGENTS.md` with the doc's name: "Read `docs/<name>.md` before you <do that>".
- Put the rules that matter most near the top. A cut always takes the end.
- Check that nothing was lost: every rule in the old text is still in `AGENTS.md` or in a doc it names.
- **Audit every shortened clause word by word.** Condensing prose to get under the 20,000-byte cap
  often drops qualifiers silently (a release gate exception, an explicit stop condition, an exit
  code, or a safety caveat). Compare the before and after clause by clause before opening a review,
  and treat any rule-file restructure as a real code change that gets full review rather than a
  doc-only pass.

## Checking what an agent really has

Open a new chat in this folder and ask: "Without opening any file, quote the last heading of the
`AGENTS.md` you were given." If it quotes another heading, or mentions truncation, the file was cut.

## Projects with their own rules, in Antigravity

Antigravity never loads `projects/<name>/AGENTS.md`, because it is below the folder it was opened in.
For each such project a pointer, `.agents/rules/project-<name>.md`, puts one line in front of the
model: what the project is, and to read its rules first. `python system/scaffold.py add project <name>
--local-rules` writes it, and `python system/scaffold.py pointers` writes any that are missing.

- A pointer uses `trigger: model_decision` and needs a `description` written in the words someone would
  use to ask about the project. A rule without a valid trigger is dropped silently.
- Do not use `trigger: glob` for this. In December 2026 such a rule never reached the model in the
  Antigravity app, even while it edited a matching file.
