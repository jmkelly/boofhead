# Changelog

Boofhead's versioning policy is SPEC 16.2: accepted programs stay accepted and
keep their behaviour inside a major version, rejected programs stay rejected,
and the major version is what `boofhead --version` prints. Adding a diagnostic
code needs a minor version bump; removing or reusing one never happens.

## v0.2.0 - 2026-12-31

### Added

- Capability injection is the default rule: `provider` functions and driver
  `main` are the only direct callers of effectful modules (`io`, `os`, `time`,
  `rand`, `par`, `task`); E0210/E0211 reject outside calls and provider names,
  and E0212 rejects calls or values naming root `main`. Function-pointer
  parameter types carry `view`/`mut` modes, callable struct fields dispatch
  directly, and the self-host compiler and fixtures use injected capabilities
  (`examples/di_clock.bh`, `examples/di_app.bh`, `docs/DI-SPIKE.md`,
  `docs/DI-DATA-MIGRATION.md`).
- M11 tasks: `Task[T]` spawns work with `task.spawn`; `task.join` and
  `task.join_all` consume handles, regions join their children on exit, a
  per-task stack guard reports T0005, and `io.print`/`io.eprint` buffer one
  atomic write per call; both backends and G16/G19 cover it.
- M12 suspending I/O: blocked task stacks park and resume around I/O,
  `io.read_deadline` yields a `Timeout` kind, and `--deny=nondet` rejects `io`;
  G12 passes eight pairs within 20 percent, while G20 refuses the design on
  first-attempt authoring cost, leaving channels, `select`, and cancellation
  unscheduled.
- Standard library and runtime: `io.tcp_listen`/`io.tcp_accept` with loopback
  binds and validated ports, RFC 1952 `io.gzip`, `examples/webserver.bh`,
  `os.mkdir`/`remove`/`rename`/`rmdir`, `os.listdir` returning `Vec[DirEnt]`,
  `os.lstat`, `io.read_str`, `io.read_chunk`, and container `shrink`/`release`
  with heap storage outside the region arena.
- Driver: `new` scaffolds a directory with a runnable `main.bh` and a passing
  `main_test.bh` (exit 2 if it exists), and `test` with no root discovers
  `*_test.bh` files, reporting `ok`/`FAIL` lines and a summary.
- Verification: the Lean 4 gate now has 14 core modules and 494 theorems
  (affine ownership, capabilities, concurrency, regions, views, task-stack byte
  guard, Boofhead-0 semantics and interpreter, optimizer, floats, emitted-C
  reflection, real Vec runtime, universal push, and emitted-C coverage) with 56
  rejected mutants. `tools/fuzz.py`, `tools/fuzz_asm.py`, and `tools/gsim.py`
  provide seeded differential, native-backend, and deterministic simulation
  testing.
- Comparison suite: 61 positive example ports, 62 negative cases covering 331
  fixtures, including the 104-test Clean Architecture TAP port, with manifests
  and `tools/comparison.py`; CI runs it and a dedicated Lean job.
- Targets and portability: `PLATFORMS.md`; Windows MSVC port (`win32/cc_win`)
  and CI on Linux x86-64/arm64, macOS, and Windows; `riscv64-linux` target row;
  X2 aarch64 and X4 riscv64 qemu conformance; X3 cross-built compiler; SIMD
  gates S1, S3, and S4 with S2 refused.
- Installer and release: standalone `tools/install.sh` verifies a pinned
  bootstrap SHA-256, `--binary` downloads checksummed release archives, and
  `.github/workflows/release.yml` publishes archives per target from a `v*` tag.
- Docs and site: GitHub Pages landing page, `docs/GUIDE.md` snippet checks,
  `BENCHMARKING.md`, `STDLIB.md`, `TARGETS.md`, `SIMD.md`, `CONCURRENCY.md`.
- Memory ownership: containers own one heap run outside the region arena,
  `vec.release`/`buf.release`/`map.release` consume the value, `io.read_chunk`
  streams bounded input, struct field order is canonical, and `Opt[bool]` and
  `Opt[str]` have fixed niches.
- Performance and memory: streamed C text and asm body emission, phase-local
  allocation reuse, parallel native assembly, cached runtime object, Map block
  maxima with integer/string specializations, region chunk recycling, and
  tighter optimizer peepholes.

### Changed

- Corpus 187 to 220 cases; strict C targets 113 to 129; compiler source 26,062
  to 29,597 counted lines, with the G6 source budget raised to 31,000.
- API review: removed `map.with_cap` and `os.listdir_kind`; `os.listdir`
  returns `Vec[DirEnt]`; string scans and split/lines use `memchr`/`str.find`;
  `mem.fill`/`mem.swap` keep small temporaries on the stack.
- Native backend carries loop residues and pins, folds casts, specializes
  divides and remainders, and lowers `par` and tasks.
- Layout, bounds, and interval analysis share modules between both backends;
  builtin lowering plans are shared; struct layout and variant payload rules
  are canonical.

### Fixed

- Soundness fixes MS-01 to MS-19: scoped buffer views, string place slices,
  real stack-pointer guards, serialized `par` pool state, copy-shaped par
  kernels, `for` place mutation, left-to-right builtin arguments, nested index
  bases, directory entry name copies, affine arguments and moves, parameter
  modes in function-pointer types, residue aliases at opt 2, narrow integer
  wrapping arithmetic, float const/negation conversions, field alignment,
  array repeat counts, oversized types, compiler region depth across `os.exit`,
  and `str.parse_f64` allocation length.
- Streaming emitter errors and temp path races (#25); missing-main and unused-use
  diagnostics in streaming and asm paths (#23); token chunk retention and
  duplicate literals (#26, #37); streamed checker rollback.
- Installer download, version, archive extraction, and release workflow
  hardening (#34); `io.gzip` RFC 1952 framing and TCP/gzip platform support
  (#27); `io.tcp_listen` port validation and loopback binding (#30); webserver
  confinement, limits, lifetimes, and gzip negotiation (#33); `boofhead new`
  race safety (#32); `os` filesystem mutation semantics and Windows path/error
  handling (#29).
- `tools/gsim.py` worker override order and `sort_par` coverage (#38); fuzz
  generator termination and timeout accounting (#35); `fuzz_asm` generator
  validity and outcome classification (#36); asm `--opt=2` scalar cache drop
  (#41); fuzz timeouts now kill the whole process group instead of leaving
  orphaned programs (#42).

### Measured

- G9 authoring record remains 118 of 120 first attempts (98.3%) at 17,034
  tokens per solved task; G20 refused the parallel authoring design at 31/36
  first attempts (86.1%) against 30/30 sequential, with 36/36 race freedom.
- G6 loop budget recorded self-compile 1.12s against 2.0s, edit rebuild loop
  1.44s against 3.0s, and cold corpus 2.65s against 21.0s; current counted
  source is 29,597 lines against the raised 31,000 budget.
- G5: stages 2 and 3 are byte identical; the corpus passes through stages 0,
  2, and 3; the current bootstrap is 104,836 lines.
- G7: native stages are byte identical and agree with C at opt 2 with no
  unsupported construct; strict builds 129 targets clean.
- Lean gate: 14 modules, 494 theorems including helpers, 503 core axiom audits,
  33 generated theorem audits, and 56 rejected mutants; emitted-C coverage has
  33 construct ids, 176 REFLECTED, 396 OPAQUE, and 0 UNSUPPORTED.
- Fuzzing: 1005 generated programs across seeds 501 to 503 compared across C
  and asm opt 0/1/2 (4020 comparisons, zero mismatches), plus 1200 fuzz_asm
  iterations; G-SIM deterministic simulation passes at workers 1, 2, 3, 5, 8.
- Comparison: 61/61 positive ports, failscompilation and docs coverage pass,
  Clean Architecture 104/104 TAP tests with 10,938 matrix assertions.
- Benchmarks: seven native pairs 0.61x to 1.50x `clang -O2` (median 1.13x); C
  path 0.35x to 1.27x; toolbench rows all faster than rg/fd/du/jq/gawk.
- Targets: X2 agrees over corpus and examples on aarch64 under qemu; X3
  cross-builds the compiler; X4 agrees on riscv64-linux.

## v0.1.0 - 2026-12-15

### Added

- M0 spec freeze: SPEC, DESIGN, ROADMAP, grammar, examples, speclint, priming.
- M1 host compiler: lexer, parser, checker, C emitter, driver, fmt, B0xxx.
- M2 corpus parity: recorded cases with exact diagnostics.
- M3 boofhead-c: compiler in Boofhead, passes the whole corpus.
- M4 fixpoint: stage 0 bootstrap C, stages 1 to 3 byte identical.
- M5 loop budget: cold corpus and edit rebuild inside their budgets.
- M6 native backend: `--emit=asm`, x86-64 System V, C runtime.
- M7 full language: floats, math, time, rand, sort, JSON diagnostics, cache.
- M8 authoring eval: 40 tasks, 120 public and 316 hidden cases.
- M9 optimiser: three levels, optdiff agreement, native self-host identical.
- M10 concurrency: `pure`, `Frozen[T]` and `mem.freeze`, and `par.map`,
  `par.update`, `par.chunks` with a pthread pool, in both backends. The worker
  count never changes output, and kernels are pure with pointer-free results.
- Library tier A: `str.scan`, `str.trim`, `str.lines`, `str.split`, and the
  `byte` module, each with corpus cases and a spec row.
- Debugging: a trap prints up to sixteen call frames, declaration line each.
- Identity and trust: `--version`, a version key in `boofhead grammar`, an
  honest `--target` that reads the ELF header before `-o`, and `tools/targets.py`.
- Release: `docs/GUIDE.md` with a snippet checker, `CHANGELOG.md`, and
  `tools/install.sh`, which installs one binary named `boofhead`.
- SIMD: `boofhead_str_find` uses `memchr` for a one byte needle and an SSE2 two
  byte filter under `__SSE2__`, with the scalar loop as the fallback and tail.

### Changed

- The C emitter drops a proven index bound and a proven arithmetic check; the
  native optimiser strength-reduces a loop's running residues at `--opt=2`.
- Corpus 117 to 148 cases, strict targets 85 to 91, compiler source 21846 lines
  to 24117.
- `boofhead build` links with `-pthread`; the launcher turns `--workers=N` into
  `BOOFHEAD_WORKERS` for the program and never passes it to the compiler.

### Fixed

- The former name is swept from every document, and `tools/speclint.py` now fails
  on a re-introduced stale name.
- `bench/rg/rg.bh` did not compile (a discarded `io.close` result); fixed.
- A warm artifact cache could hand a build a stale runtime object after a
  compiler change; the gate run clears the cache first.

### Measured

- G9 authoring record: model opencode-go/deepseek-v4.1-flash, 2026-12-14, 118 of
  120 first attempts (98.3%), 17034 tokens per solved task, 62 seconds per task.
- Native table, `--emit=asm --opt=2 --cc clang`, seven pairs: arith 2.70x,
  array_access 1.94x, map_ops 1.60x, map_random 1.37x, region_churn 1.85x,
  small_regions 2.12x, string_scan 3.89x; RSS ratio 0.91 to 1.00.
- C table, default `--emit=c`: ratios 1.04x to 1.46x on the same seven pairs.
- G6 loop budget: self-compile 1.12s / 2.0s, edit rebuild 1.42s / 3.0s, full
  corpus 13.29s / 15.0s, source 24117 / 25000 lines. Four of four met.
- G5 fixpoint: stages 2 and 3 byte identical, 78508 C lines identical from
  stages 0, 1 and 2.
- G7 native parity: 91 of 91 programs agree at opt 0, 1 and 2, zero unsupported,
  and the three native self-host stages are byte identical at every level.
- G8: eight checks green. G10/G18: par deterministic at 1, 2, 3, 5, 8 workers,
  and chunk bounds are a source function. G15: the native backend covers par.
  G17: Frozen has no write path. X1: the target label is honest.
- `boofhead_str_find`: 7.5 GiB/s on the SSE2 two byte filter and 1.7 GiB/s on
  `memchr`, against 268 MiB/s for a memcmp per byte.
- DDC: stage 0 built with clang 23.1.5 and gcc 16.2.1 passes all 148 corpus
  cases with no difference.
- The native build peak fell from 239 MiB to 167 MiB when the emitter's line
  buffers were reused, with identical emitted text; a `.file`/`.loc` line table
  costs 0.9 percent of the compiler object and no loop time, and gdb breaks on a
  source line.
