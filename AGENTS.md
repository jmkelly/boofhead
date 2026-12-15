# Boofhead agent instructions

This file governs agents working in this checkout, and nowhere else.

Work in **Kelso mode** for the whole session. Read `/home/james/.agents/skills/kelso-mode/SKILL.md`

`tools/priming.py` holds the line budgets and the duplication check; register new documents there.

## Documents

- `HANDOFF.md` is the brief: measured state, commands, loop traps, and rules. The backlog is beads: `bd ready` and `bd graph --all --open`.
- `README.md` is the overview for a newcomer.
- `CHANGELOG.md` is the version history and release record.
- `docs/GUIDE.md` teaches a writer. `eval/manual.md` is the eval subset.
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
- `MODEL-ACCESS.md` is the delegation models, in preferred order, and the re-probe script.
- `docs/OPTIMIZATION-RULES.md` is the shared contract for toolbench optimization runs.
- `BENCHMARKING.md` owns benchmark methods, the fast suite, and when a result needs a recorded gate.

Beads owns the backlog and its execution order. `HANDOFF.md` does not list tasks; `ROADMAP.md` owns milestone intent and gate definitions.

## Beads sync

Run `bd sync` in the repository before `bd ready`, after every bead change, and on a short
timer. A new host runs `bd bootstrap` once. Exit 2 halts the sync; inspect and resolve
with `bd conflicts`. Keep one host claiming at a time because replicas can both claim the
same ready bead between syncs.

## Brand

`brand/sheet.html` holds the mark, palette, type, and plates, and is the only place the brand is decided. `cd brand && npm run build` regenerates every asset from one seed.
