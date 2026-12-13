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
./cairn build selfhost/main.crn -o /tmp/cairn-c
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

**M5. Loop budget.** Gate G6 is recorded and two of its four budgets are met. The
self-compile and the edit, rebuild, corpus loop miss, and 94 percent of their time is
the C compiler at `-O2`, measured in `gates/G6.txt`. The loop is 20 to 28 seconds
until M6 removes that step.

**M6. Native backend.** In progress. `--emit=asm` covers integer widths, arithmetic,
calls, `if`, `while`, `break`, `cont`, casts, and `io.print`. It agrees with the C
backend on 9 of the 57 corpus and example programs with zero differences, and refuses
the rest by name: structs, arrays, `match`, `for`, regions, views, `str` parameters, and
every container builtin. `gates/G7.txt` is the current count, and `tools/g7.py
--require-all` is the gate that has to go green. `ROADMAP.md` owns the order.

## State

M1 to M5 are done and M6 is part way. The Python host is deleted, so `cairn-c` is the
only compiler.

- The corpus has 96 cases and passes through stages 0, 2 and 3.
- G5: stages 1, 2 and 3 are byte identical binaries, and stages 0, 1 and 2 emit the
  same 46,433 lines of C for the compiler's own source.
- `cairn-c fmt` and `cairn-c grammar` matched the host byte for byte on 127 sources.
  That parity is in `gates/G5.txt`, recorded before the host was deleted.
- The eight example programs build and print their recorded stdout.
- `tools/strict.py` builds 57 of 57 cases clean under `clang -Wall -Wextra -Werror`
  with `-fsanitize=address,undefined`, on cairn-c's own C.
- The compiler is 15,608 lines in Cairn, excluding the generated text and the probes,
  against the 25k budget. `selfhost/asm.crn` is 920 of them.
- Recorded runs are `gates/G1.txt`, `G2.txt`, `G4.txt`, `coverage.txt`, `G5.txt`, and
  `G6.txt`. G2, G4, and coverage needed the host, so they are history now; `ROADMAP.md`
  says what replaced each one.
