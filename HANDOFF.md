# Cairn handoff

`README.md` is the overview, `SPEC.md` is normative, `compiler/CONTRACT.md` holds the
compiler interfaces, and `selfhost/PORT.md` holds the Cairn compiler's own. This file
is the brief for the next agent.

## Commands

```
python3 tools/corpus.py
python3 tools/strict.py
python3 tools/speclint.py
python3 tools/priming.py
python3 tools/embed_grammar.py --check
python3 tools/bootstrap.py --check
python3 tools/g5.py --record
python3 tools/g6.py --record
python3 tools/rgbench.py --record                          # ripgrep against a Cairn search tool
./cairn build selfhost/main.crn -o /tmp/cairn-c
./cairn build selfhost/main.crn --emit=asm -o /tmp/cairn-native
./cairn run examples/parse.crn
./cairn check examples/parse.crn --format=json
./cairn build examples/hello.crn -o /tmp/hello
./cairn fmt --check examples/sum.crn
./cairn grammar
./cairn build examples/sum.crn --emit=asm -o /tmp/sum   # native backend
python3 tools/g7.py                                     # native against C
CAIRN_KEEP_C=1 ./cairn build examples/sum.crn -o /tmp/sum
```

`./cairn` is a shell launcher that builds the stage 0 compiler and runs it.
`compiler/CONTRACT.md` owns the launcher, the commands, and the exit codes.
`cairn run` builds to a temporary directory.
`CAIRN_KEEP_C=1` keeps the generated C and prints its path. `CC` selects the C
compiler. The build flags are `-std=gnu11 -O2 -fno-strict-aliasing -lm`.

## Layout

| Path | Role |
| --- | --- |
| `selfhost/` | `cairn-c` in Cairn, generated runtime and grammar text, probes |
| `bootstrap/` | stage 0, the C the compiler emits for itself |
| `corpus/` | conformance cases with recorded expectations |
| `tools/` | corpus, strict, g5, g6, bootstrap, embed_grammar, speclint, priming |
| `gates/` | recorded G1, G2, G4, G5, G6, and coverage runs |
| `examples/` | eight programs, one per feature |
| `grammar/` | machine readable grammar |
| `compiler/` | the interface and decision documents |
| `SPEC.md`, `DESIGN.md`, `ROADMAP.md` | language, rationale, plan |

## Rules

The depth, view, and move rules in `compiler/DECISIONS.md` break silently when
weakened. The failing pattern is
`let v: Vec = ...; region { call vec.push(mut v, x); }`.

## Open work

**M7. Full language.** `ROADMAP.md` owns the order. Floats, `math`, `time`, `rand`, the
remaining library, `--format=json` for `cairn check`, and the incremental cache. The
`B0xxx` codes are deleted as their features land.

**The loop budget.** G6 is recorded and two of four budgets are met. The native
self-compile is 2.92s against 2, the edit, rebuild, corpus loop 11.03s against 3, the
corpus 8.07s against 10, and the source 18,092 lines against 25k. The self-compile
limiter is the front end at 2.14s and the assembler at 0.55s; the loop limiter is the
corpus runner at 8.07s. The backend is 0.24s of the self-compile.

**Runtime against ripgrep.** `python3 tools/rgbench.py --record` writes `gates/rg.txt`.
`bench/rg/rg.crn` is a literal search tool, checked byte for byte against `rg -F -n`
on 38,574 files and 353.6 MiB. Single core over that tree it takes 0.76s against
ripgrep's 0.84s with a hand written first byte filter, and 1.77s on `str.find`. On one
file of the same bytes it is 16x ripgrep, which scans at 3.3 GiB/s to Cairn's 0.41
GiB/s. ripgrep pays 18.9us per file, which is what the tree number hides. The native
backend takes 23.0s where the C backend takes 2.8s on that one file.

## State

M1 to M6 are done. The Python host is deleted, so `cairn-c` is the only compiler, and
it now has its own x86-64 backend.

- The corpus has 97 cases and passes through stages 0, 2 and 3.
- G5: stages 1, 2 and 3 are byte identical binaries, and stages 0, 1 and 2 emit the
  same 57,275 lines of C for the compiler's own source.
- G7: all 58 programs agree with the C backend, and `--self-host` builds three native
  stages that are byte identical.
- `cairn-c fmt` and `cairn-c grammar` matched the host byte for byte on the 128 sources then in tree.
  That parity is in `gates/G5.txt`, recorded before the host was deleted.
- The eight example programs build and print their recorded stdout under both backends.
- `tools/strict.py` builds 58 of 58 cases clean under `clang -Wall -Wextra -Werror`
  with `-fsanitize=address,undefined`, on cairn-c's own C.
- The compiler is 18,092 lines in Cairn, excluding the generated text and the probes,
  against the 25k budget. `selfhost/asm.crn` is 3,344 of them.
- Recorded runs are `gates/G1.txt`, `G2.txt`, `G4.txt`, `coverage.txt`, `G5.txt`,
  `G6.txt`, `G7.txt`, and `rg.txt`. G2, G4, and coverage needed the host, so they are
  history now; `ROADMAP.md` says what replaced each one.
