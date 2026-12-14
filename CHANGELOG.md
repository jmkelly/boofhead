# Changelog

Boofhead's versioning policy is SPEC 16.2: accepted programs stay accepted and
keep their behaviour inside a major version, rejected programs stay rejected,
and the major version is what `boofhead --version` prints. Adding a diagnostic
code needs a minor version bump; removing or reusing one never happens.

## v0.1.0 - 2026-12-14

### Added

- M0 spec freeze: SPEC, DESIGN, ROADMAP, grammar, examples, speclint, priming.
- M1 host compiler: lexer, parser, checker, C emitter, driver, fmt, B0xxx.
- M2 corpus parity: 117 recorded cases with exact diagnostics.
- M3 boofhead-c: compiler in Boofhead, passes all 96 corpus cases.
- M4 fixpoint: stage 0 bootstrap C, stages 1 to 3 byte identical.
- M5 loop budget: corpus 9.02s cold, 1.28s edit rebuild.
- M6 native backend: `--emit=asm`, x86-64 System V, C runtime.
- M7 full language: floats, math, time, rand, sort, JSON diagnostics, cache.
- M8 authoring eval: 40 tasks, 120 public and 316 hidden cases.
- M9 optimiser: three levels, optdiff agreement, native self-host identical.

### Changed

- Compiler source grew from 8,242 host lines to 21,846 Boofhead lines.

### Fixed

- Host compiler deleted after the fixpoint; stage 0 is the committed C.

### Measured

- G9 authoring record: model opencode-go/deepseek-v4.1-flash, 2026-12-14, 118 of 120 first attempts (98.3%), 17034 tokens per solved task, 62 seconds per solved task.
- Native table, `--emit=asm --opt=2 --cc clang`, seven pairs on this host, 2026-12-14: arith 2.61x (RSS 0.95), array_access 1.96x (1.00), map_ops 1.59x (0.91), map_random 1.35x (0.98), region_churn 1.84x (1.00), small_regions 2.35x (0.97), string_scan 4.37x (1.00).
- G6 loop budget: self-compile 1.01s / 2.0s, edit rebuild 1.28s / 3.0s, corpus 9.02s / 10.0s, source 21846 / 25000 lines. Four of four met.
- G5 fixpoint: stages 1 to 3 byte identical, 69218 C lines identical from stages 0, 1 and 2.
- G7 native parity: all 75 programs match C backend output at opt 0, 1 and 2.
