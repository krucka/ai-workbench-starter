# programs/

Code and settings that let agents drive or read the software and services you use: API clients,
scripts, MCP server configuration, exported settings. One folder per program, created with
`python system/scaffold.py add program <name>`.

What agents learn about each program is knowledge, so it lives in `knowledge/programs/<name>/`, not
here. Secrets never go in this folder (`docs/security.md`).
