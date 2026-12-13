# Cairn handoff

`README.md` is the overview, `SPEC.md` is normative, `compiler/CONTRACT.md` holds the
compiler interfaces, and `compiler/DECISIONS.md` holds the live interpretation choices.
`selfhost/PORT.md` holds the compiler's own. This file is the brief for the next agent.

## Commands

```
./cairn build selfhost/main.crn --emit=asm -o /tmp/cairn-c    # 0.94s, the dev loop
./cairn build selfhost/main.crn -o /tmp/cairn-release          # 25.7s, release path
python3 tools/corpus.py                                    # 109 cases, 0.2s warm
python3 tools/strict.py                                    # emitted C, -Werror, sanitizers
python3 tools/g8.py --record                                # v1 surface
python3 tools/g6.py --record                                # loop budget
python3 tools/g7.py --require-all --self-host --jobs 8 --record   # native backend
python3 tools/g5.py --record                                # fixpoint
python3 tools/bench.py --record                             # Cairn against C, time and RSS
python3 tools/rgbench.py --record                            # ripgrep against a Cairn tool
python3 tools/prof.py BIN SAMPLES                            # symbolise a profile sample
python3 tools/bootstrap.py --check
python3 tools/speclint.py && python3 tools/priming.py
python3 tools/g6.py --runs 7
```

`./cairn` is a shell launcher that builds the stage 0 compiler and runs it.
`compiler/CONTRACT.md` owns the launcher, the commands, and the exit codes.

Loop facts that cost time to rediscover. `build` and `run` cache the artifact by the hash
of the generated text, so a repeat build costs the front end and no more; `CAIRN_KEEP_C=1`
bypasses the cache and prints the emitted text's path. A compiler built from source carries
the runtime text of the compiler that built it, so a runtime change shows up in stage 2:
re-record the bootstrap before believing a runtime measurement or a native fixpoint.
`g7.py`, `bench.py`, and `rgbench.py` take `--compiler PATH` to judge a candidate.

## Layout

| Path | Role |
| --- | --- |
| `selfhost/` | `cairn-c` in Cairn, the embedded runtime and grammar text, probes |
| `bootstrap/` | stage 0, the C the compiler emits for itself |
| `corpus/` | conformance cases with recorded expectations and exact trap text |
| `tools/` | corpus, strict, g5, g6, g7, g8, bootstrap, bench, rgbench, prof, linters |
| `gates/` | recorded G1, G5, G6, G7, G8, bench, and rg runs |
| `bench/` | seven program pairs, each a Cairn source and a C twin |
| `examples/` | nine programs, one per feature |
| `grammar/` | machine readable grammar |
| `compiler/` | the interface and decision documents |
| `SPEC.md`, `DESIGN.md`, `ROADMAP.md`, `CONCURRENCY.md` | language, rationale, plan, study |

## Rules

The depth, view, and move rules in `compiler/DECISIONS.md` break silently when
weakened. The failing pattern is
`let v: Vec = ...; region { call vec.push(mut v, x); }`.

Emitted C is one translation unit pasted from `runtime_text.crn`, so the public `cairn_*`
symbols must stay non-static: the native backend links the runtime object and calls them.
The inner helpers are `static inline`, and that is where the byte-at-a-time wins are.

`Map` is 64-entry sorted blocks; ascending order is contract through `map.keys`, and an
insert must not move more than one block. A contiguous sorted array puts the checker back
to 2.4s. A gate is recorded on a quiet machine: `tools/g6.py` clears the artifact cache
before every cold sample on purpose, so a warm number there is not a self-compile.

## Open work

**M8. Authoring evaluation.** `ROADMAP.md` owns the design and Gate G9; nothing exists.
`rustc` is absent, so the Rust arm needs `mise use -g rust@stable` or the Cairn arm first.

**M9. Optimiser.** `--opt` is the last `B0003` rejection. The native backend keeps values
in registers within one expression; carrying them across statements is the next step, and
`tools/bench.py --emit=asm` puts a number on a candidate in seconds.

**The compiler's own memory.** 100 MiB allocated to keep 87 MiB for 20k lines, because
the AST and token arenas double. Chunked arenas modeled on `CAIRN_MAP_NODE` are the fix.

**M10 to M12.** `CONCURRENCY.md` has gates G10 to G20 and no code, and nothing starts
before its gate. Map deletes leave underfull nodes and `File` is copyable; both have
their version 2 shape in `compiler/DECISIONS.md`.

## State

M0 to M7 are passed. The language is complete but for `--opt`, and the Python host is
gone, so `cairn-c` is the only compiler.

- The corpus has 109 cases and passes through stages 0, 2 and 3. Trap cases pin the exact
  trap line, not just the code.
- G5: the fixpoint holds, stages 1 to 3 are identical, and stages 0 to 2 emit one C text.
- G7: every program the native backend covers matches the C backend's output and exit
  status.{{G7_COVERAGE}}
- G8: eight checks, all green: builtins reached, spec codes reached, one `B0` code left,
  the formatter is idempotent, examples registered, the cache is consulted, and both
  backends are reproducible.
- G6: self-compile 0.95s against 2s, loop 1.20s against 3s, corpus 8.98s cold against
  10s, 19,741 source lines against 25k. All four met.
- `strict.py` builds 74 targets at `-Werror` with `-fsanitize=address,undefined`.
- The compiler checks its own source in 0.163s and holds 87 MiB.
- Recorded runs: `gates/G1.txt`, `G5.txt`, `G6.txt`, `G7.txt`, `G8.txt`, `bench.txt`,
  `rg.txt`. G2, G4, and coverage needed the host and cannot be reproduced.
