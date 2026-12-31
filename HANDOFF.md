# Boofhead handoff

`README.md` is the overview, `SPEC.md` is normative, `compiler/CONTRACT.md` holds the
compiler interfaces, and `compiler/DECISIONS.md` holds the live interpretation choices.
`selfhost/PORT.md` holds the compiler's own. `PLATFORMS.md` holds the host setup. This file is the brief: the measured
state, the commands, the loop traps, and the rules that break silently. The backlog
lives in the issue tracker.

## Commands

```
./boofhead build selfhost/main.bh --emit=asm -o build/boofhead-selfhost    # 1.31s, the dev loop
python3 tools/corpus.py
python3 tools/strict.py                                    # emitted C, -Werror, sanitizers; Linux
python3 tools/g8.py --record                                # v1 surface
python3 tools/g6.py --record                                # loop budget
python3 tools/g7.py --require-all --self-host --opt 2 --jobs 8 --record
python3 tools/g5.py --record                                # fixpoint
python3 tools/optdiff.py                                    # opt 0/1/2 agree with C
python3 tools/bench.py --record                             # Boofhead against C, time and RSS
python3 tools/bench.py --emit=asm --opt=2 --cc clang --runs 7 \
  --record --record-file bench-native.txt                   # native table
python3 tools/g9.py --dry-run                               # eval corpus integrity
python3 eval/check_manual.py                              # the manual's snippets build
python3 docs/check_guide.py                               # the guide's snippets check
python3 tools/bootstrap.py --check
python3 tools/speclint.py && python3 tools/priming.py
python3 tools/comparison.py --check                          # comparison ports, negatives, docs, Lean
python3 tools/lean_check.py --check                          # Lean models + emitted-C reflection
```

`./boofhead` is a POSIX shell launcher that builds the stage 0 compiler and runs it; the block above is the POSIX path, with the strict line Linux only. Windows agents use `python` and `build\boofhead-c.exe` as in `PLATFORMS.md`.
`compiler/CONTRACT.md` owns the launcher, the commands, and the exit codes.

Loop facts that cost time to rediscover. `build` and `run` cache by the hash of the
generated text, so a repeat build costs the front end; on `build`, `BOOFHEAD_KEEP_C=1`
bypasses the cache and prints the text's path, while `run` still uses the cache. A
compiler carries the runtime text of the compiler that built it, so a runtime change
shows up in stage 2: re-record the bootstrap before believing it.
G6 reuses `build/boofhead-c.s3` when it exists, so remove the stage binaries after a bootstrap
from another tree or it measures the wrong compiler. A bootstrap pass lies twice when the
emitter changed: `tools/bootstrap.py` runs the compiler with `CC=true`, so the launcher cannot
rebuild a missing stage 0, and one pass emits the compiler with the previous compiler. Keep
`build/boofhead-c` present and run bootstrap, a serial build, then bootstrap again before
`--check`. After a bootstrap, run one build serially before any `-j` sweep so parallel
invocations do not each rebuild stage 0. `BOOFHEAD_TMPDIR`, then `TMPDIR`, names the temp
root (fallback `/tmp`, or `%TEMP%` on Windows). `BOOFHEAD_CACHE` names the artifact cache
(`/tmp/boofhead-cache` on POSIX; on Windows under the temp root). Give each worktree its own on a shared host.

## Layout

| Path | Role |
| --- | --- |
| `selfhost/`, `bootstrap/` | `boofhead-c` in Boofhead with runtime and probes; stage 0 C |
| `corpus/`, `examples/` | conformance cases with exact traps, and the feature programs |
| `eval/` | 40 G9 tasks, hidden cases, and both reference solutions per task |
| `tools/`, `gates/` | corpus, strict, g5 to g9, bench, rgbench, prof; recorded runs |
| `bench/` | seven program pairs, each a Boofhead source and a C twin |
| `grammar/`, `compiler/` | machine readable grammar, interfaces and decisions |
| `SPEC.md`, `DESIGN.md`, `ROADMAP.md`, `CONCURRENCY.md` | language, rationale, plan, study |

## Rules

The depth, view, and move rules in `compiler/DECISIONS.md` break silently when weakened;
the failing pattern is `let v: Vec = ...; region { call vec.push(mut v, x); }`.

Emitted C slices the runtime into a program object plus a cached runtime object, so public
`boofhead_*` symbols must stay non-static: the native backend links the runtime object and calls them.

`Map` is 64-entry sorted blocks; ascending order is contract through `map.keys`, and an
insert must not move more than one block. The AST, id, and token arenas are chunks found
by shift and mask: a read derives its address with two loads, a grow allocates one chunk,
and a chunk element is not a place. A gate is recorded on a quiet machine, and `g6.py`
clears the artifact cache before every cold sample, so a warm number is not a self-compile.

## Current focus

- M12 is closed: suspending I/O landed, G12 passed 8 of 8, and G20 refused the design on first-attempt cost; channels, `select`, and cancellation stay unscheduled.
- Target and SIMD follow-ups stay behind `TARGETS.md` and `SIMD.md`; S1, S2, S3, and S4
  are recorded. CI builds Linux x86_64/arm64, macOS, and Windows (MSVC via `win32/cc_win`).

The issue tracker owns the backlog, the order, and the acceptance criteria.
`ROADMAP.md` owns milestone intent. This file does not list tasks.

## State

M0 through M12 are in; M8 misses acceptance, while M12 ended with G20's refusal.
The host is gone, so `boofhead-c` is the only compiler. `pure`, `Frozen`, `par`, and `task`
exist in both backends, the worker count never changes program results or traps; `--emit=asm` part splitting also reads it.
- M12: blocking `io` calls park and resume task stacks; `io.read_deadline` returns `Timeout`; `--deny=nondet` rejects `io`. G12 matched all 8 OpenMP twins within 20 percent;
  G20 turned down the design on first-attempt cost (31/36, 86.1%, against sequential 30/30, 100%, -13.9 points), though race freedom passed 36/36 built and final runs with 0 violations.

- The corpus holds 233 cases, all green through stages 0, 2 and 3. Trap cases pin
  the exact trap line and frames, not just the code.
- G5: the fixpoint holds; stages 2 and 3 are identical and stages 0 to 2 emit one 105,139 line C text.
- G7: every one of the 129 programs matches the C backend at opt 2, with no unsupported construct, and the native stages are byte identical.
- G8: eight checks green; `B0003` is reached by the corpus flag check.
- G6: self-compile 1.30s against 2s, loop 1.99s against 3s, corpus 10.07s cold
  against 21s, 29,697 source lines against 31k. Four of four met.
- The compiler checks its own source in about 0.4s and holds 17.6 MiB; G6's peak child RSS was
  383.2 MiB over every process in the run, cc at -O2 on the generated C included.
- X2: the cross run at `gates/X2.txt` agrees on 187 corpus cases and 9 examples under qemu, diagnostics included.
- `strict.py` builds 129 targets at `-Werror` with `-fsanitize=address,undefined`.
- Native is 0.61x to 1.50x `clang -O2` on the seven pairs (median 1.13x); the C path is 0.35x to 1.27x.
- Recorded runs: `G5.txt`, `G6.txt`, `G7.txt`, `G8.txt`, `G9.txt`, `G10.txt`, `G11.txt`,
  `G12.txt`, `G13.txt`, `G14.txt`, `G15.txt`, `G16.txt`, `G17.txt`, `G18.txt`, `G19.txt`,
  `G20.txt`, `DDC.txt`, `TARGETS.txt`, `X2.txt`, `X3.txt`, `X4.txt`, `SIMD-AVX2.txt`,
  `SIMD-S1.txt`, `SIMD-S3.txt`, `SIMD-S4.txt`, `bench.txt`, `bench-native.txt`, `rg.txt`,
  `toolbench.txt`, `FUZZ.txt`, `GSIM.txt`, plus `G1.txt`, `DWARF.txt`, `par.txt`, `G9-A1.txt`, `G9-PILOT.txt`,
  `G9-PRIMED.txt`, and the `g9-results*.json` and `g20-results.json` data files.
  G2, G4, and coverage needed the host. A1 ran on 2026-12-15; see `STDLIB.md`.
- Comparison: 61 example ports, 62 negative cases, and the Lean gate (14 modules, 494 theorems, 56 rejected mutants) record `gates/COMPARISON.txt` and `gates/LEAN.txt`.
