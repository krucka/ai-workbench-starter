# AI Workbench Starter

Set up your own private **AI workbench**: a git repository where AI agents (Claude Code, Codex,
Cursor and others) do real work for you, follow rules you set, and remember what they learn.

Your agent builds it with you in a short setup conversation, shaped around the work you care
about. Nothing in it is about anyone else's projects.

## Why a workbench

An AI agent starts every session from zero. It does not know what it learned yesterday, which
mistakes it already made, or which actions you never want it to take without asking. A workbench
fixes that with three things:

- **Memory that compounds.** A curated knowledge base in plain markdown. A small, deterministic
  learning loop files each lesson an agent learns (a gotcha, a method that works, a mistake not to
  repeat) under the right project, program or topic, and every new session reads it before
  starting.
- **Rules you control.** One protocol file that every agent follows; risk classes and release
  gates that make agents stop and ask before anything risky; agents never merge their own work.
- **An audit trail.** Every lesson, decision and failure is a file in git, with who wrote it and
  why.

## What you get

After a setup conversation of about ten minutes, a private repository with:

- `AGENTS.md` and `CLAUDE.md`: your agents' working protocol, personalized to you.
- `projects/`: one folder per body of work you named, each with a living README, a decision log
  and an incident log.
- `knowledge/`: the knowledge base, with a map, an entry point per area, and a confidence ladder
  (`unverified`, `validated-once`, `validated-repeatedly`).
- `system/`: the knowledge loop (capture, curate, absorb, recall), in standard-library Python
  with an offline test suite. No API keys, no paid services.
- `docs/`: an operating doctrine with your own risk classes and release gates, templates for
  evidence manifests and decision records, and guides for attribution, handing work between
  sessions, security and an optional AI review loop.

## Quick start

You need **git**, **Python 3.10 or newer**, and an AI coding agent (Claude Code works best with
this kit). GitHub is optional: the workbench can live in a private GitHub repository, on another
git server, or only on your computer (for example when your company's rules keep work data off
personal accounts).

**Option 1: GitHub template (recommended).** On this repository's GitHub page, click **Use this
template**, then **Create a new repository**; name it (for example `ai-workbench`) and choose
**Private**. Clone it, open Claude Code in the folder, and say:

> Set up my workbench.

**Option 2: terminal.** Use this repository's `owner/name` from the top of its GitHub page:

```text
gh repo create ai-workbench --private --template <owner>/<this-repository> --clone
cd ai-workbench
claude "Set up my workbench."
```

**Option 3: just ask.** Open Claude Code in the empty folder that should become your workbench and
say "Set up my AI workbench from <link to this repository>." The agent copies the kit there, starts
a fresh history, and runs the setup.

**Option 4: no GitHub at all.** On this repository's GitHub page, choose **Code**, then **Download
ZIP**. Unzip it where your workbench should live, open Claude Code in that folder, and say "Set up
my workbench."

## What the setup asks

Plain-language questions, a few at a time: your name, the work you want help with, the software
you use, which actions must always wait for your OK, any sensitive data involved, where the
workbench should live, and which agents you use. The agent shows you the plan before it writes
anything, and asks before anything leaves your computer.

## For agents

If you are an AI agent asked to set up a workbench from this kit, read [BOOTSTRAP.md](BOOTSTRAP.md)
in full and follow it.

## License

The kit is MIT-licensed (see `LICENSE`). The workbench it creates is yours.
