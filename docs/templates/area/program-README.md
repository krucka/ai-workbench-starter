# {{title}}

> {{purpose}}

Code and configuration that let agents drive or read {{title}}: scripts, API clients, MCP server
settings, exported configuration. Secrets never go in this folder (see `docs/security.md`).

What agents have learned about {{title}} lives in `knowledge/programs/{{name}}/`; start with its
`SKILL.md`.

## How agents reach it

- Interface (API, command line, MCP server, export files, or the user interface only): TBD
- Credentials: TBD (where they are kept, never the values)
- Read-only, or able to change things: TBD (changes follow the release gates in
  `docs/operating-doctrine.md`)
