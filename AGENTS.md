# Boofhead agent instructions

This file governs agents working in this checkout, and nowhere else.

`tools/priming.py` holds the line budgets and the duplication check; register new documents there.

## Documents

- `HANDOFF.md` is the brief: measured state, commands, loop traps, and rules. The backlog is the issue tracker: open an issue for new work.
- `README.md` is the overview for a newcomer.
- `CHANGELOG.md` is the version history and release record.
- `CONTRIBUTING.md` is the contributor path: prerequisites, checks, and pull requests.
- `SECURITY.md` is the vulnerability reporting path.
- `docs/GUIDE.md` teaches a writer. `eval/manual.md` is the eval subset.
- `DESIGN.md` is why the language is shaped this way.
- `ROADMAP.md` is the milestones, the Boofhead-0 subset, and the gates.
- `SPEC.md` is normative for the language.
- `CONCURRENCY.md` is the multicore and async study, and the gates that would pay for it.
- `SIMD.md` is the vector study, the baseline ISA rule, and the gates that would pay for it.
- `TARGETS.md` is the target axis, the artifact check, and its gates.
- `PLATFORMS.md` is the host setup: Linux, macOS, Windows MSVC, and cross architectures.
- `STDLIB.md` is the library scope, the measured demand, and gates A1 to A4.
- `compiler/CONTRACT.md` is the compiler interfaces, library, and C ABI.
- `compiler/DECISIONS.md` is the live interpretation choices.
- `selfhost/PORT.md` is the Boofhead-written compiler contract.
- `docs/OPTIMIZATION-RULES.md` is the shared contract for toolbench optimization runs.
- `BENCHMARKING.md` owns benchmark methods, the fast suite, and when a result needs a recorded gate.
- `docs/COMPARISON.md` is the comparison suite: ports, manifests, commands, and limits.
- `docs/DI-SPIKE.md` is the capability-injection spike report: syntax, checks, results, and limits.
- `docs/DI-DATA-MIGRATION.md` is the source-fixture migration report for the default capability rule.
- `lean/README.md` is the Lean 4 proof gate: core models, emitted-C reflection, and mutation tests.

`HANDOFF.md` does not list tasks; `ROADMAP.md` owns milestone intent and gate definitions.

## Checks

Run `./boofhead run examples/hello.bh` once per checkout (Windows builds stage 0 as in `PLATFORMS.md`, then runs `build\boofhead-c.exe run examples\hello.bh`). The first run builds stage 0 with the host C compiler and can take a minute.

Before changing documents, run the document checks (`python3 tools/speclint.py`, `python3 tools/priming.py`; on Windows use `python`, with setup in `PLATFORMS.md`). Before declaring compiler work done, run `python3 tools/corpus.py`, and the relevant gate from `HANDOFF.md` for gate work. A change to the emitted C needs `python3 tools/bootstrap.py` to regenerate `bootstrap/boofhead-c.c`.

## Brand

`brand/sheet.html` holds the mark, palette, type, and plates, and is the only place the brand is decided. `cd brand && npm run build` regenerates every asset from one seed, after `npm ci` and `sh scripts/fetch-fonts.sh`.
