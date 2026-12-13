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

## Delegation models

The `opencode-go` API workspace denies most models with a `403 permission_error`. Choose
from these three, in order.

| Model | `create_agent` provider | `thinkingOptionId` |
| --- | --- | --- |
| DeepSeek V4.1 Flash | `pi/opencode-go/deepseek-v4.1-flash` | `low`, `high`, `max` |
| Hy4 flash | `pi/opencode-go/hy4-flash` | `off`, `high` |
| SubQ Savant 1.4 Free | `pi/opencode-go/subq-savant-1.4-free` | `low`, `high`, `max` |

`hy4-flash` accepts `off` and `high` only. The full allow list, the denied list, and the
re-probe script live in `MODEL-ACCESS.md`.

## Handoff

Follow the `paseo-handoff` skill. Keep the receiving agent in this workspace and brief
it from `HANDOFF.md`.
