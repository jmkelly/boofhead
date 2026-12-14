# Boofhead agent instructions

This file governs agents working in `/home/james/Work/cairn`, the old checkout name, and
nowhere else. Global agent config stays as it is.

Work in **Kelso mode** for the whole session. Read
`/home/james/.agents/skills/kelso-mode/SKILL.md`

`tools/priming.py` holds the line budgets and the no-duplication check for this set.
Add a new document there and to this list.

## Documents

- `HANDOFF.md` is the brief and the current state.
- `README.md` is the overview for a newcomer.
- `DESIGN.md` is why the language is shaped this way.
- `ROADMAP.md` is the milestones, the Boofhead-0 subset, and the gates.
- `SPEC.md` is normative for the language.
- `CONCURRENCY.md` is the multicore and async study, and the gates that would pay for it.
- `SIMD.md` is the vector study, the baseline ISA rule, and the gates that would pay for it.
- `TARGETS.md` is the target axis, the artifact check, and its gates.
- `STDLIB.md` is the library scope, the measured demand, and gates A1 to A4.
- `compiler/CONTRACT.md` is the compiler interfaces, library, and C ABI.
- `compiler/DECISIONS.md` is the live interpretation choices.
- `selfhost/PORT.md` is the Boofhead-written compiler contract.
- `MODEL-ACCESS.md` is the delegation models, the three preferred in order, and the
  re-probe script.
