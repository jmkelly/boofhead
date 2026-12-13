# Cairn roadmap

Each milestone ends in a gate with a number. A gate is a script or a recorded run, not
an opinion, and its output is checked in under `gates/`. The order serves one outcome,
a compiler in Cairn that rebuilds itself in a few seconds.

`SPEC.md` is normative, `DESIGN.md` is the rationale, and this file owns the sequence,
the gates, the Cairn-0 subset, and the loop budgets.

## Milestones

### M0. Spec freeze

Done. `SPEC.md`, `DESIGN.md`, `ROADMAP.md`, the grammar, the examples, and the document
linters. Gate G1. `python3 tools/speclint.py`, its selftest, and
`python3 tools/priming.py`. The lint checks keyword tables, cited codes, example
modules, canonical form, and the em dash rule. Priming checks the line budgets, the
start path, duplication, and that every document is registered and reachable.

### M1. Host compiler

Done. `compiler/` is the throwaway Python host for Cairn-0. Lexer, parser, checker, C
emitter, driver, `cairn fmt`, and the `B0xxx` rejections. No cache, optimisation, or
native backend. Gate G2. The corpus passes in both directions and the eight examples
build and print their recorded output. `gates/G2.txt`.

### M2. Corpus parity

Done. Every case has a recorded expectation, and coverage is counted per construct in
`gates/coverage.txt`. Gate G3. Zero differences across the corpus, and coverage
reported as a number per construct. `tools/coverage.py --check` reports no gap.

### M3. The Cairn compiler

Done. `cairn-c` is written in Cairn for Cairn-0 and built by the host. It passes all
96 corpus cases, and both compilers emit byte identical C on the 63 examples and
accepting cases. Gate G4, `gates/G4.txt`. The ergonomic cost of no generics,
closures, or globals is 13,128 lines against 8,242 host lines for the same phases, a
ratio of 1.6, inside the 25k budget.

### M4. Fixpoint

Stage 1 is M1 building `cairn-c`, stage 2 is stage 1 building itself, and stage 3 is
stage 2 building itself. The host is deleted in the same commit as the gate. Gate G5.
Stages 2 and 3 are byte identical. Every language change after this lands with a
compiler change that compiles itself.

### M5. Loop budget

Self-compile, edit-rebuild-test, and full corpus timings on the compiler's own source,
with run count, spread, and peak resident memory. Gate G6. The budgets below are met or
missed with a named limiter. A miss is a compiler or emitter problem until proven
otherwise.

### M6. Native backend

Cranelift behind `--emit=native`, one function at a time. Bounds check elision when the
index is provably in range in a block. A stack depth check at function entry, so
exhaustion is T0005. Gate G7. Corpus parity between the native backend and the C
emitter, and the benchmark table against `clang -O2`, median within 20 percent per
benchmark with the limiter named.

### M7. Full language

Floats, `math`, `time`, `rand`, the remaining library, JSON diagnostics and
`cairn check --format`, and the incremental cache. The `B0xxx` codes are deleted as
their features land. Gate G8. Every spec section implemented, every code reachable by a
case, and two builds of the same source byte identical.

### M8. Authoring evaluation

Forty tasks with hidden tests, drawn from work an agent does. Every task in Cairn and
Rust, same model, prompt, and repair budget, at least three trials. Metrics are first
attempt pass rate, pass rate after five repairs, repairs to green, tokens and seconds
per solved task, and failure classification. Gate G9. Recorded results with trials,
spread, and a named limiter. The design is accepted if Cairn's solved-task cost does not
exceed Rust's.

### M9. Version 2 candidates

Not scheduled. Each candidate needs a gate that measures its cost. Generics with
explicit instantiation if M3 and G9 show duplication dominates. Networking, synchronous
only. `par` with deterministic reduction over immutable inputs. `--emit=wasm`.

## Cairn-0 subset

Cairn-0 is what the first two compilers implement. It is a strict subset, so a program
that builds under Cairn-0 keeps building under the full language. Anything outside it
gets a `B0xxx` code, listed here and never in `SPEC.md`.

Included. Everything in Sections 4 through 11 except the exclusions below, with all
integer widths, `bool`, `unit`, arrays, structs, enums, `Opt`, `Res`, `Vec`, `Buf`,
`Map`, `str`, function pointers, regions, moves, views, `match`, and the eleven
statements.

| Code | Excluded |
| --- | --- |
| B0001 | `f32`, `f64`, float literals, arithmetic, casts, and printing |
| B0002 | `math`, `time`, and `rand` |
| B0003 | `--emit=native`, `--opt`, and the incremental cache |
| B0004 | `--format=json` and `cairn check --format`, implemented and never emitted |
| B0005 | `sort.u64`, `sort.i64`, and `sort.str` |

Included in the library for Cairn-0: `vec`, `map`, `buf`, `str`, `io`, `os`, `mem`,
`sort` through `sort.by`, and `test`. Excluding floats is the biggest reduction,
because a compiler does no floating point arithmetic. Float support arrives at M7 as a
version bump.

## Loop budgets

These are the G6 targets on the compiler's own source.

| Measure | Target |
| --- | --- |
| `cairn-c` compiles `cairn-c` | under 2 seconds |
| edit one function, rebuild, run the corpus | under 3 seconds |
| full corpus | under 10 seconds |
| compiler source, excluding the library | under 25k lines |

## Stop line

M0 through M3 are passed. The next irreversible step is M4, which deletes the host.
