# Cairn agent instructions

This file governs agents working in `/home/james/Work/cairn` and nowhere else. Global
agent config stays as it is.

## Kelso mode

Work in **Kelso mode** for the whole session. Read
`/home/james/.agents/skills/kelso-mode/SKILL.md` in full before the first edit, then
follow it. It carries trigger routing, the principles and their leaf skills, subagent
discipline, beads playbooks, and the reply style. The skill sets
`disable-model-invocation`, so this pointer is what turns it on.

Every agent this repo spawns carries the same instruction in its initial prompt,
including a Paseo handoff. A fresh agent starts with zero context and inherits nothing
from its caller.

Two consequences to expect early. Playbook steps open as a `bd` list before any
task-specific ticket. The reply style bans the long dash character and the mid-sentence
colon.

## Documents

Read `HANDOFF.md` first. It is the brief and the current state. Then the document that
owns the work.

- `compiler/DECISIONS.md` is the live interpretation choices. Read it before changing
  depth, views, moves, `File`, or codegen behaviour.
- `compiler/CONTRACT.md` is the compiler interfaces, library signatures, C ABI, and
  corpus format. Read the section you need.
- `SPEC.md` is normative for the language. Read the section you need, not the file.
- `ROADMAP.md` is the milestones, the Cairn-0 subset, and the gates.
- `DESIGN.md` is why the language is shaped this way. Read it before proposing a
  language change.
- `README.md` is the overview for a newcomer.
- `MODEL-ACCESS.md` is the preferred, allowed, and denied models and the re-probe
  script.

`tools/priming.py` holds the line budgets and the no-duplication check for this set.
Add a new document there and to this list.

## Memory and context

Prefix caching is automatic. Keep stable content first and volatile counts last. Edit
`AGENTS.md` between runs, rewrite a brief only at a milestone, and keep a decision only
while it changes what the code does.

## Delegation models

Choose from the three preferred models in `MODEL-ACCESS.md`, in the order it lists.

## Handoff

Follow the `paseo-handoff` skill. Keep the receiving agent in this workspace and brief
it from `HANDOFF.md`.
