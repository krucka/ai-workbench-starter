# Human-Centered Design & Intuitive Function

This is the workbench's top-level design philosophy. The root `AGENTS.md` keeps a short summary of
these rules under `## Human-centered design`, and Antigravity loads this guide through
`.agents/rules/human-centered-design.md`.

Empirical doctrine (`docs/operating-doctrine.md`) answers whether something **works** and is
**safe**. Intent-first modeling (`AGENTS.md` `## Working doctrine`) answers what a thing is
**supposed to be**. Human-centered design answers whether a **person can understand, operate,
assemble, and trust it effortlessly** without needing a manual or fighting the tool.

This applies to **everything built in the workbench** — web and desktop interfaces, dashboards,
3D maps, alerts and runbooks, CLI tools, reports, spreadsheets, CAD assemblies, 3D-printed parts,
and physical enclosures.

## Don Norman's seven principles

Grounded in Don Norman's *The Design of Everyday Things*, applied directly to software, workflows,
and physical work:

### 1. Discoverability

Can a person tell what state the system is in and what actions are possible just by looking at it,
without hunting through hidden menus, cryptic flags, or memorized shortcuts?

- **Interfaces and dashboards:** keep the primary path calm, visible, and self-evident. Group
  secondary controls behind clear disclosures instead of scattering them across nested toolbars.
- **CLIs and scripts:** write subcommands, flags, defaults, and `--help` output in plain English;
  show what a command will do before changing state.
- **Physical parts and assemblies:** make mounting orientation, fastener access, flow direction,
  and assembly order visually obvious on the part itself.

### 2. Signifiers

Do visual, spatial, and physical cues show **where** and **how** to act — and where **not** to act?

- **Interactive vs. informational:** clickable controls look and respond like controls; read-only
  metrics and status pills do not masquerade as buttons.
- **Fact vs. estimate or unlocated data:** distinguish live telemetry from modeled forecasts,
  preview/checkout data from production truth, and unlocated or caution-flagged records (dashed
  amber warnings) from measured geometry.
- **Physical signifiers:** use chamfers, finger recesses, embossed arrows, port labels, or texture
  changes so a hand knows how to grip, push, twist, or route a cable without guessing.

### 3. Affordances

Does the form naturally invite the right interaction without a paragraph of explanation?

- **Direct manipulation over indirect forms:** let the user click a room, wire, card, or node
  directly where it sits rather than looking up abstract IDs in a separate table.
- **One action, one clear effect:** a click, tap, or keypress does the one thing the user aimed
  at — never secretly toggling an unrelated mode, firing a second listener behind a popover, or
  silently mutating background state.
- **Physical affordances:** leave tool, finger, and cable-bend clearances in the geometry itself;
  shape latches, paddles, and mounts to match how a person actually reaches for them.

### 4. Conceptual models

Does the design match how the **person** thinks about the work, or does it leak internal plumbing?

- **Organize around human tasks, not implementation seams:** people think in terms of goals,
  projects, status, risks, and physical assemblies — not internal table names, legacy script names,
  JSON schemas, or folder layouts.
- **Zero-redundancy clarity:** one obvious home for each concept. Do not duplicate the same
  controls, status cards, or navigation links in three places because two old views were merged.
- **No wrapper makeovers:** when unifying or redesigning an interface, dashboard, CLI, or part,
  rethink the flow end to end. Never drop an old cluttered tool inside a new chrome frame and call
  it a redesign.

### 5. Natural mapping

Are controls spatially, temporally, and semantically coupled to what they affect?

- **Spatial coupling:** place overlays directly over the 3D scene or diagram they describe; mirror
  physical room or panel layouts; place labels right beside the lines or ports they name.
- **Temporal and causal coupling:** align timelines, forecasts, and before/after diffs so cause
  and effect read at a glance without mental translation.

### 6. Feedback

Every action — and every non-action — receives immediate, clear, proportionate, honest feedback.

- **Never fail silently, and never fake success:** if an action is blocked, misses its target,
  cannot reach a service, or is still loading, say so plainly in context. Never swallow an error,
  report a normal slow load as a crash, or leave a stale "Saved" notice on a brand-new input.
- **Show actual state, not hoped-for state:** when an input snaps, clamps, or rounds to a stepped
  limit, display the real value the system is actually using.
- **Respect attention (no alert fatigue):** keep routine status calm so genuine warnings — hazards,
  offline monitors, failing checks, missing measurements — stand out unmistakably.

### 7. Constraints and error prevention (poka-yoke)

Make mistakes hard or impossible by design, and make recovery painless when they still happen.

- **Prevent invalid states upfront:** hide optional actions until they apply (no candidates, no
  button; no live feed, no pulse toggle). When a control must keep its place while unavailable,
  disable it and say why; validate inputs at the boundary; prompt before discarding unsaved drafts.
- **Physical poka-yoke:** key asymmetric bolt patterns, index pins, connector orientations, and
  mating tabs so a part cannot be assembled backwards or pinch a cable or seal.
- **Fail safe with clear recovery:** safety-critical paths default to the safe state when sensors
  or data fail, explain why, and keep undo or a documented manual fallback intact.

## How this happens naturally on every job

Make human-centered design part of planning, building, and reviewing — not polish bolted on late:

1. **Start from the person's mental model.** Before designing a screen, command, workflow, or part,
   write down in plain words what the user wants to see, decide, or do in the first five seconds.
2. **Audit for friction and redundancy.** Cut extra clicks, duplicate readouts, implementation-leak
   labels, and conflicting modes before shipping. If a control needs a paragraph to explain how to
   click it, simplify the interaction first.
3. **Verify mechanics empirically before handoff.**
   - **UIs and dashboards:** inspect rendered views at real target viewports (desktop and narrow
     phone), exercise click/tap/keyboard flows end to end, and verify loading, empty, reduced-motion,
     and error states.
   - **CLIs, alerts, and runbooks:** run the real command path, verify error messages and exit
     codes, and confirm defaults and recovery steps are safe and obvious.
   - **CAD and physical parts:** check assembly order, clearances, orientation signifiers, keying,
     and serviceability before fabrication.
4. **Have a real person try it.** Automated checks prove mechanics, not intuition. Before calling a
   human-facing design settled, put the owner (or an intended user) in front of it cold without
   coaching. Watch where they hesitate and simplify the design, not the instructions.

## Relationship to other workbench rules

Human-centered design **reinforces** — and never overrides — `AGENTS.md`,
`docs/operating-doctrine.md`, or `docs/review-rules.md`:

- **Safety and fallbacks never yield to minimalism.** Required caution notices, release gates,
  confirmations before risky actions, and documented fallbacks stay prominent and unbypassable.
- **Honesty never yields to polish.** Unverified outputs, preview/checkout data, skipped checks,
  and missing measurements stay labeled plainly — never smoothed over to look cleaner than reality.
