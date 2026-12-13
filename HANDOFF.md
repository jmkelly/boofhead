# Cairn handoff

`README.md` is the overview, `SPEC.md` is normative, `compiler/CONTRACT.md` holds
the host interfaces, and `selfhost/PORT.md` holds the Cairn compiler's. This file is
the brief for the next agent.

## Commands

```
python3 -m unittest discover -s compiler/tests -q
python3 tools/corpus.py
python3 tools/strict.py
python3 tools/gate2.py
python3 tools/coverage.py
python3 tools/speclint.py
python3 tools/priming.py
python3 tools/g4.py --self-test
python3 tools/g4.py --c
python3 tools/g4.py --corpus
python3 tools/g4.py --record
python3 tools/embed_runtime.py --check
./cairn build selfhost/main.crn -o /tmp/cairn-c
./cairn run examples/parse.crn
./cairn check examples/parse.crn --format=json
./cairn build examples/hello.crn -o /tmp/hello
./cairn fmt --check examples/sum.crn
./cairn grammar
CAIRN_KEEP_C=1 ./cairn build examples/sum.crn -o /tmp/sum
```

`cairn` is the host, written in Python. `cairn-c` is the Cairn-written compiler,
built by the host or by itself. `cairn run` builds to a temporary directory.
`CAIRN_KEEP_C=1` keeps the generated C and prints its path. `CC` selects the C
compiler. The build flags are `-std=gnu11 -O2 -fno-strict-aliasing -lm`.

## Layout

| Path | Role |
| --- | --- |
| `compiler/cairn/` | Python host compiler, C backend, and runtime |
| `selfhost/` | Cairn-written `cairn-c`, generated runtime text, and probes |
| `corpus/` | conformance cases with recorded expectations |
| `tools/` | corpus, coverage, strict, gate2, g4, speclint, priming |
| `gates/` | recorded G1, G2, G4, and coverage runs |
| `examples/` | eight programs, one per feature |
| `grammar/` | machine readable grammar |
| `SPEC.md`, `DESIGN.md`, `ROADMAP.md` | language, rationale, plan |

## Rules

The depth, view, and move rules in `compiler/DECISIONS.md` break silently when
weakened. The failing pattern is
`let v: Vec = ...; region { call vec.push(mut v, x); }`.

## Open work

**M4. Fixpoint.** `ROADMAP.md` owns the stages and gate G5. A smoke run on
2026-12-13 self-built stage 2 in 20.5 seconds and stage 3 was byte identical; both
passed the corpus and the C comparison. The host deletion is the irreversible step,
and `fmt` and `grammar` are still host only, so M4 needs them in Cairn or a recorded
scope cut before the host goes.

**M6 and M7.** Not started. `ROADMAP.md` owns the gates. `compiler/DECISIONS.md`
lists the known limitations that come before them.

## State

M1, M2, and M3 are done. The host compiler is Python and emits C. It is throwaway by
design; `cairn-c` is the Cairn port.

- The corpus has 96 cases and passes through both compilers.
- `cairn-c` and the host emit byte identical C for the 63 examples and accepting
  cases `tools/g4.py --c` selects.
- The eight example programs build and print their recorded stdout under both.
- The unit suite has 227 tests and all pass.
- `tools/speclint.py` and `tools/priming.py` pass.
- `tools/strict.py` builds 57 of 57 cases clean under `clang -Wall -Wextra -Werror`
  with `-fsanitize=address,undefined`, on host output.
- `tools/coverage.py` reports 172 of 172 required constructs.
- The compiler is 13,128 lines in Cairn, excluding the generated runtime text and the
  probes, against the 25k budget.
- Recorded runs are `gates/G1.txt`, `G2.txt`, `coverage.txt`, and `G4.txt`.
