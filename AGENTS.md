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

## Reading order

`HANDOFF.md` first. Then `compiler/DECISIONS.md` before changing anything. `SPEC.md` is
normative for the language.

## Memory and context

Context caching on DeepSeek V4.1 Flash is automatic and prefix based. A hit costs 2
percent of a miss. Three agents on this repo measured 95 to 98 percent hit rates, so
resending the conversation each turn is nearly free and re-reading a file costs one
cold turn rather than a recurring charge.

What breaks it. Any edit earlier in the prompt turns every later token into a miss, and
so does changing the thinking level mid-session.

What follows for the documents in this repo.

- Stable content goes first and stops changing. `AGENTS.md` is the shared prefix every
  agent loads, so keep it byte identical across agents and edit it between runs.
- Ledgers append. `compiler/DECISIONS.md` gains entries at the end and loses nothing.
- Briefs get rewritten only at milestone boundaries. `HANDOFF.md` is a brief, never
  rewritten mid-run.
- Volatile state goes last. Counts and current status sit at the end of a section,
  never at the top of a file.
- A handoff prompt points at the brief and does not restate it. `HANDOFF.md` is already
  in the tree and already cached.

## Delegation models

Choose from the three preferred models in `MODEL-ACCESS.md`, in the order it lists. It
also names the allow list, the denied list, and the re-probe script.

## Handoff

Follow the `paseo-handoff` skill. Keep the receiving agent in this workspace and brief
it from `HANDOFF.md`.
