# Cairn handoff

`README.md` is the overview, `SPEC.md` is normative, and `compiler/CONTRACT.md` holds
the compiler interfaces. This file is the brief for the next agent.

## Commands

```
python3 -m unittest discover -s compiler/tests -q
python3 tools/corpus.py
python3 tools/strict.py
python3 tools/gate2.py
python3 tools/coverage.py
python3 tools/speclint.py
python3 tools/priming.py
./cairn run examples/parse.crn
./cairn check examples/parse.crn --format=json
./cairn build examples/hello.crn -o /tmp/hello
./cairn fmt --check examples/sum.crn
./cairn grammar
CAIRN_KEEP_C=1 ./cairn build examples/sum.crn -o /tmp/sum
```

`cairn run` builds to a temporary directory. `CAIRN_KEEP_C=1` keeps the generated C
and prints its path. `CC` selects the C compiler. The build flags are
`-std=gnu11 -O2 -fno-strict-aliasing -lm`.

## Layout

| Path | Role |
| --- | --- |
| `compiler/cairn/` | Python host compiler, C backend, and runtime |
| `corpus/` | conformance cases with recorded expectations |
| `tools/` | corpus, coverage, strict, gate2, speclint, priming |
| `gates/` | recorded G1, G2, and coverage runs |
| `examples/` | eight programs, one per feature |
| `grammar/` | machine readable grammar |
| `SPEC.md`, `DESIGN.md`, `ROADMAP.md` | language, rationale, plan |

## Rules

The depth, view, and move rules in `compiler/DECISIONS.md` break silently when
weakened. The failing pattern is
`let v: Vec = ...; region { call vec.push(mut v, x); }`.

## Open work

**M3.** Port `compiler/cairn/` to Cairn for Cairn-0. The port is mechanical because M1
settled the semantics. Expect the equal-depth rule and the missing generics to be the
largest ergonomic costs. The compiler needs `str.from_bytes` and `os.spawn`, both
implemented.

**M6 and M7.** Not started. `ROADMAP.md` owns the gates. `compiler/DECISIONS.md` lists
the known limitations that come before them.

## State

M1 and M2 are done. The host compiler is written in Python and emits C. It is
throwaway by design. The Cairn-written compiler is M3.

- Eight example programs build through the C backend and print their recorded stdout.
- The conformance corpus has 96 cases and all pass.
- The unit suite has 227 tests and all pass.
- `tools/speclint.py` and `tools/priming.py` pass.
- Every example and accepting case builds clean under `clang -Wall -Wextra -Werror`
  plus `-fsanitize=address,undefined` (`python3 tools/strict.py`, 57 of 57 clean).
- `tools/coverage.py` reports 172 of 172 required constructs covered. The two
  uncovered constructs, `trap.T0007` and `diag.B0004`, are not required.

Recorded runs are `gates/G1.txt`, `gates/G2.txt`, and `gates/coverage.txt`. M3 is next.
