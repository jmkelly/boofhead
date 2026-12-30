# Changelog

Boofhead's versioning policy is SPEC 16.2: accepted programs stay accepted and
keep their behaviour inside a major version, rejected programs stay rejected,
and the major version is what `boofhead --version` prints. Adding a diagnostic
code needs a minor version bump; removing or reusing one never happens.

## Unreleased

### Added

- Driver: `new` scaffolds a directory with a runnable `main.bh` and a passing `main_test.bh` (exit 2 if it exists), and `test` with no root discovers `*_test.bh` files, reporting `ok`/`FAIL` lines and a summary.
- `lean/`: Lean 4 gate for ownership, region, view and concurrency models, reflected emitted C for three programs, and 19 rejected mutants.
- Standalone installer: a downloaded `tools/install.sh` fetches the stage 0 C source from a pinned commit and verifies its SHA-256 when no checkout is beside it, with `BOOFHEAD_BOOTSTRAP_URL` for offline or pinned builds.
- `examples/comparison/`: 61 positive example ports, 62 negative cases covering 331 fixtures, manifests, and `tools/comparison.py`; CI runs it and a dedicated Lean job.
- Release binaries: a `v*` tag runs `.github/workflows/release.yml`, which publishes per-target archives and checksums, and `tools/install.sh --binary` downloads them, requiring the published checksum (`BOOFHEAD_RELEASE_URL` overrides the base).

### Fixed

- `io.tcp_listen` rejects ports above 65535 with `EINVAL`, allows 0 as ephemeral, and binds loopback only instead of all interfaces.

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
- M10 concurrency: `pure`, `Frozen[T]`, `mem.freeze`, and `par.map`, `par.update`,
  `par.chunks` over a fixed thread pool in both backends; output is deterministic and kernels are pure.
- M11 tasks: `Task[T]` spawn, join, and join_all with region-exit joins, per-task stack
  guards, and atomic buffered `io.print`/`io.eprint` in both backends.
- M12 suspending I/O: blocking `io` reads suspend the task stack and resume on readiness; `io.read_deadline` yields `Timeout`; `--deny=nondet` bans `io`. G12 passed 8/8;
  G20 refused the design on authoring cost (31/36 first attempts, 86.1%, against sequential 30/30; race freedom 36/36 built and final runs, 0 violations), closing M12 with the refusal and leaving channels, `select`, and cancellation unscheduled.
- Library tier A: `str.scan`, `str.trim`, `str.lines`, `str.split`, `io.read_str`, and the
  `byte` module, each with corpus cases and a spec row.
- Debugging: a trap prints up to sixteen call frames, declaration line each.
- Identity and trust: `--version`, a version key in `boofhead grammar`, an
  honest `--target` that reads the ELF header before `-o`, and `tools/targets.py`.
- Target X2: cross-built corpus and example programs agree with x86_64 under
  qemu; `tools/x2.py` and `tools/x2.Dockerfile` hold the run.
- Release: `docs/GUIDE.md` with a snippet checker, `CHANGELOG.md`, and
  `tools/install.sh` (POSIX), which installs one binary named `boofhead`.
- License: MIT for the software (`LICENSE`), with `NOTICE` for the bundled
  brand fonts, which stay OFL 1.1 (`brand/fonts/OFL-Archivo.txt`,
  `brand/fonts/OFL-IBMPlexMono.txt`).
- SIMD: `boofhead_str_find` uses `memchr` for a one byte needle and an SSE2 two
  byte filter under `__SSE2__`, with the scalar loop as the fallback and tail.
- Memory ownership: container-owned heap runs with shrink/release, bounded `io.read_chunk` streaming in tools, canonical struct field order, and `Opt[bool]`/`Opt[str]` niches.

### Changed

- API review: removed `map.with_cap` and `os.listdir_kind`; `os.listdir` returns `Vec[DirEnt]`; string scans and split/lines use `memchr`/`str.find`, and `mem.fill`/`mem.swap` keep small temporaries on the stack.
- The C emitter drops a proven index bound and a proven arithmetic check; the
  native optimiser strength-reduces a loop's running residues at `--opt=2`.
- Optimiser review: split cached runtime object, inline hot helpers, overflow builtins,
  map maxima, single-copy file reads, region-scoped du paths, and native peepholes.
- Corpus 117 to 187 cases, strict targets 85 to 113, compiler source 21846 lines
  to 26062.
- `boofhead build` links with `-pthread`; the launcher turns `--workers=N` into
  `BOOFHEAD_WORKERS` for the program and never passes it to the compiler.

### Fixed

- The former name is swept from every document (early gate records keep it as
  history), and `tools/speclint.py` now fails on a re-introduced stale name.
- `bench/rg/rg.bh` did not compile (a discarded `io.close` result); fixed.
- A warm artifact cache could hand a build a stale runtime object after a compiler change; the gate run clears the cache first.

### Measured

- G9 authoring record: model opencode-go/deepseek-v4.1-flash, 2026-12-14, 118 of
  120 first attempts (98.3%), 17034 tokens per solved task, 62 seconds per task.
- Native table, `--emit=asm --opt=2 --cc clang`, seven pairs: arith 1.00x, array_access 1.50x, map_ops 1.33x, map_random 1.09x,
  region_churn 0.61x, small_regions 1.13x, string_scan 1.47x; RSS ratio 0.92 to 1.00.
- C table, default `--emit=c`: ratios 0.35x to 1.27x on the same seven pairs.
- G6 loop budget: self-compile 1.12s / 2.0s, edit rebuild 1.44s / 3.0s, full corpus 2.65s / 21.0s,
  source 26062 / 27000 lines. Four of four met.
- G5 fixpoint: stages 2 and 3 byte identical, 89294 C lines identical from
  stages 0, 1 and 2.
- G7 native parity: 113 of 113 programs agree at opt 2, zero unsupported,
  and the three native self-host stages are byte identical.
- G8: eight checks green. G10/G18: par deterministic at 1, 2, 3, 5, 8 workers, and chunk bounds are
  a source function. G12: all eight pairs stayed under the 1.20 ratio bound, measured 1.017 to 1.107.
  G20: the authoring threshold refused the design; race-freedom checks still cleared 36 of 36 built
  and final runs with no violations. G15: the native backend covers par. G16/G19: task guard and
  handoff hold at 1, 2, 3, 5, 8. G17: Frozen has no write path. X1: the target label is honest. X2: all 185 programs agree on aarch64 under qemu.
- `boofhead_str_find`: 7.5 GiB/s on the SSE2 two byte filter and 1.7 GiB/s on
  `memchr`, against 268 MiB/s for a memcmp per byte.
- DDC: stage 0 built with clang 23.1.5 and gcc 16.2.1 passes all 148 corpus
  cases recorded then, with no difference.
- The native build peak fell from 239 MiB to 167 MiB when the emitter's line buffers were reused
  (identical emitted text). It peaks at 220 MiB now that the runtime and asm backend have grown;
  `gates/G6.txt` records a 381.5 MiB all-process peak. A `.file`/`.loc` line table costs 0.9 percent
  of the compiler object and no loop time (a small object grows 40% relatively), and gdb breaks on a
  source line.
