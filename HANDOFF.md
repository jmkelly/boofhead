# Boofhead handoff

`README.md` is the overview, `SPEC.md` is normative, `compiler/CONTRACT.md` holds the
compiler interfaces, and `compiler/DECISIONS.md` holds the live interpretation choices.
`selfhost/PORT.md` holds the compiler's own. This file is the brief for the next agent.

## Commands

```
./boofhead build selfhost/main.bh --emit=asm -o /tmp/boofhead-c    # 1.04s, the dev loop
python3 tools/corpus.py                                    # 117 cases, 0.2s warm
python3 tools/strict.py                                    # emitted C, -Werror, sanitizers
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
python3 tools/bootstrap.py --check
python3 tools/speclint.py && python3 tools/priming.py
```

`./boofhead` is a shell launcher that builds the stage 0 compiler and runs it.
`compiler/CONTRACT.md` owns the launcher, the commands, and the exit codes.

Loop facts that cost time to rediscover. `build` and `run` cache by the hash of the
generated text, so a repeat build costs the front end; `BOOFHEAD_KEEP_C=1` bypasses the cache
and prints the text's path. A compiler carries the runtime text of the compiler that built
it, so a runtime change shows up in stage 2: re-record the bootstrap before believing it.
G6 reuses `build/boofhead-c.s3` when it exists, so remove the stage binaries after a bootstrap
from another tree or it measures the wrong compiler.

## Layout

| Path | Role |
| --- | --- |
| `selfhost/`, `bootstrap/` | `boofhead-c` in Boofhead with runtime and probes; stage 0 C |
| `corpus/`, `examples/` | conformance cases with exact traps, and nine feature programs |
| `eval/` | 40 G9 tasks, hidden cases, and both reference solutions per task |
| `tools/`, `gates/` | corpus, strict, g5 to g9, bench, rgbench, prof; recorded runs |
| `bench/` | seven program pairs, each a Boofhead source and a C twin |
| `grammar/`, `compiler/` | machine readable grammar, interfaces and decisions |
| `SPEC.md`, `DESIGN.md`, `ROADMAP.md`, `CONCURRENCY.md` | language, rationale, plan, study |

## Rules

The depth, view, and move rules in `compiler/DECISIONS.md` break silently when weakened;
the failing pattern is `let v: Vec = ...; region { call vec.push(mut v, x); }`.

Emitted C is one translation unit pasted from `runtime_text.bh`, so public `boofhead_*`
symbols must stay non-static: the native backend links the runtime object and calls them.

`Map` is 64-entry sorted blocks; ascending order is contract through `map.keys`, and an
insert must not move more than one block. The AST, id, and token arenas are chunks found
by shift and mask: a read derives its address with two loads, a grow allocates one chunk,
and a chunk element is not a place. A gate is recorded on a quiet machine, and `g6.py`
clears the artifact cache before every cold sample, so a warm number is not a self-compile.

## Open work

**M8. Authoring evaluation.** The first record measures the wall, not the language: 170
of 289 Boofhead attempts were killed at 180s and scored zero, which is 106 of the 120 first
attempts and 67 percent of the arm's tokens. Excluding killed attempts the cost is 43,116
tokens per solved task, 9.5x Rust. Every attempt that finished inside the wall built and
solved.

The absent input was the manual. `eval/manual.md` now ships to the Boofhead arm, and
`gates/G9-PRIMED.txt` is the pilot on the ten most timed-out tasks: 10 of 10 solved on the
first attempt, no timeouts, 17,384 tokens and 49s against Rust's 5,020 and 15s, or 3.46x.
Rust reproducing its recorded 4,533 and 14s rules out drift. 25-anagram finished at 179.8s
of the 180s cap, so the margin on the hardest task is thin. Acceptance needs 40 tasks at
three trials with the cap out of reach.

**M9. The 20 percent table.** `gates/bench-native.txt` is 1.36x to 4.41x against clang
-O2, and ROADMAP M9 names the limiter per row. The next lever is a range and induction
analysis, not more register work. The build path's remaining memory is 83 MiB of `Buf`
doubling in the asm text buffers; a chunked `Buf` changes `buf.str`.

**SIMD.** `SIMD.md` scopes it: one `str.find` helper is 30x the scalar search and 4.7x on
rg; a language surface is rejected. S1 is unscheduled and re-records the bootstrap.

**Constant folding and the discarded result.** SPEC 6.2 rejects a constant integer
expression that would trap (`E0108`) and 7.4 rejects a discarded `Res` or `Opt` (`E0109`).
Both are errors. Code generation is unchanged, so a value that stops being constant still
traps at run time, and the fold never feeds the backend. Eight corpus cases cover it, and
the compiler binds the closes it used to drop.

**M10 to M12.** `CONCURRENCY.md` has gates G10 to G20 and no code, and nothing starts
before its gate.

## State

M0 to M9 are implemented, with M8 and M9 short of their acceptance tests. The host is gone, so
`boofhead-c` is the only compiler.

- The corpus has 117 cases and passes through stages 0, 2 and 3. Trap cases pin the exact
  trap line, not just the code.
- G5: the fixpoint holds; stages 1 to 3 are identical and stages 0 to 2 emit one 67,519
  line C text.
- G7: 75 of 75 programs agree with the C backend at opt 0, 1 and 2, and the native stages
  are byte identical at every level.
- G8: eight checks green; `B0003` is reached by the corpus flag check.
- G6: self-compile 0.98s against 2s, loop 1.23s against 3s, corpus 9.05s cold against
  10s, 21,206 source lines against 25k. Four of four met, peak child RSS 370 MiB.
- The compiler checks its own source in 0.15s and holds 63.0 MiB, down from 90.1.
- `strict.py` builds 75 targets at `-Werror` with `-fsanitize=address,undefined`.
- Native is 1.36x to 4.41x `clang -O2` on the seven pairs; the C path is 1.09x to 1.45x.
- Recorded runs: `gates/G1.txt`, `G5.txt`, `G6.txt`, `G7.txt`, `G8.txt`, `G9.txt`,
  `bench.txt`, `bench-native.txt`, `rg.txt`, all recorded under the old name. G2, G4, and coverage needed the host.
