# Cairn agent instructions

This file governs agents working in `/home/james/Work/cairn` and nowhere else. Global
agent config stays as it is.

Work in **Kelso mode** for the whole session. Read
`/home/james/.agents/skills/kelso-mode/SKILL.md`

`tools/priming.py` holds the line budgets and the no-duplication check for this set.
Add a new document there and to this list.

## Documents

- `HANDOFF.md` is the brief and the current state.
- `README.md` is the overview for a newcomer.
- `DESIGN.md` is why the language is shaped this way.
- `ROADMAP.md` is the milestones, the Cairn-0 subset, and the gates.
- `SPEC.md` is normative for the language.
- `CONCURRENCY.md` is the multicore and async study, and the gates that would pay for it.
- `SIMD.md` is the vector study, the baseline ISA rule, and the gates that would pay for it.
- `TARGETS.md` is the target axis, the artifact check, and its gates.
- `compiler/CONTRACT.md` is the compiler interfaces, library, and C ABI.
- `compiler/DECISIONS.md` is the live interpretation choices.
- `selfhost/PORT.md` is the Cairn-written compiler contract.
- `MODEL-ACCESS.md` is the delegation models and the re-probe script.

## Delegation models

Choose from the three preferred models in `MODEL-ACCESS.md`, in the order it lists.
