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
reported as a number per construct. `tools/coverage.py --check` reported no gap; the
recorder parsed the corpus with the host front end, so it went with the host at M4 and
the recorded run is what stands. The corpus itself still runs on every stage.

### M3. The Cairn compiler

Done. `cairn-c` is written in Cairn for Cairn-0 and built by the host. It passes all
96 corpus cases, and both compilers emit byte identical C on the 63 examples and
accepting cases. Gate G4, `gates/G4.txt`. The ergonomic cost of no generics,
closures, or globals was 13,128 lines against 8,242 host lines for the same phases, a
ratio of 1.6. The differential runner compared two live compilers, so it went with the
host at M4, and the later stages are held by G5 instead.

### M4. Fixpoint

Done, and the host is deleted. Stage 0 is `bootstrap/cairn-c.c`, the C the compiler
emits for its own source, kept as text so the baseline outlives the host.
`python3 tools/bootstrap.py --check` fails when it differs from a fresh emit. Stage 1 is
stage 0 building `cairn-c`, stage 2 is stage 1 building itself, and stage 3 is stage 2
building itself. Gate G5, `python3 tools/g5.py --record`, `gates/G5.txt`. Stages 1 to 3
are byte identical, stages 0 to 2 emit the same 46,433 C lines, and the corpus passes
through stages 0, 2 and 3. `fmt` and `grammar` matched the host on 127 sources in the
run recorded before the deletion. Every language change after this lands with a
compiler change that compiles itself.

### M5. Loop budget

Done. Gate G6, `python3 tools/g6.py --record`, `gates/G6.txt`, with five runs, spread,
and peak resident memory. It separated the compiler's own time from the C compiler's
share, which named the limiter. Two of four budgets were met: the corpus at 7.93s
against 10 and the source at 14,548 lines against 25k. The self-compile at 20.6s and the
loop at 28.4s missed, and 94 percent of both was `cc -O2`. M6 re-records the loop on the
native path.

### M6. Native backend

Done. `--emit=asm`: x86-64 System V assembly text, assembled and linked by the system
toolchain, with the C runtime compiled once per program text into an object file. The C
backend stays the release path, as Zig keeps LLVM for release and its own backend for
development, because `gcc -O2` is the performance ceiling.

Measured before choosing it. Assembling and linking 220,302 lines of assembly took
0.61s, where `gcc -O2` took 19.44s and `gcc -O0` 3.58s on the same program as one C
translation unit, against a 1.13s front end. Only a native backend reaches 2 seconds.

A stack slot per value, and semantics that follow the C backend through the runtime's
helpers. Anything outside the subset is refused and counted, never silently miscompiled.
Gate G7, `python3 tools/g7.py --require-all --self-host`, recorded in `gates/G7.txt`:
stdout, exit status, and trap code agree with the C backend on all 58 programs, and the
three native stages are byte identical with every stage running the examples. G6 records
the loop. The native self-compile is 0.94s, the loop 1.14s, and the front end 0.163s
after the work recorded under M7. Register allocation, bounds check elision, and the
benchmark table are M9, because one milestone cannot own both correctness and speed.

### M7. Full language

Floats, `math`, `time`, `rand`, the remaining library, JSON diagnostics and
`cairn check --format`, and the incremental cache. The `B0xxx` codes are deleted as
their features land. Gate G8. Every spec section implemented, every code reachable by a
case, and two builds of the same source byte identical.

Done. Floats in both widths, `math`, `time`, `rand`, `sort.u64`, `sort.i64`, `sort.str`,
JSON diagnostics, and the incremental cache; the only exclusion left is `--opt`. Gate G8,
`python3 tools/g8.py --record`: every builtin in the library table is called by a case,
every code `SPEC.md` cites is produced by a case, the `B0` list in `cairn grammar` equals
the table below, the formatter is idempotent on every source, and two builds of one
program are byte identical under both backends.

### M8. Authoring evaluation

Forty tasks with hidden tests, drawn from work an agent does. Every task in Cairn and
Rust, same model, prompt, and repair budget, at least three trials. Metrics are first
attempt pass rate, pass rate after five repairs, repairs to green, tokens and seconds
per solved task, and failure classification. Gate G9. Recorded results with trials,
spread, and a named limiter. The design is accepted if Cairn's solved-task cost does not
exceed Rust's.

### M9. Optimiser and version 2 candidates

The optimiser first: register allocation, bounds check elision where the index is
provably in range in a block, and a benchmark table against `clang -O2` whose median is
within 20 percent per benchmark with the limiter named. The stack depth check stays
T0005 at function entry. Beyond that, not scheduled, and each candidate needs a gate that
measures its cost. Generics with explicit instantiation if M3 and G9 show duplication
dominates. Networking, synchronous only. `--emit=wasm`. `CONCURRENCY.md` owns the
concurrency sequence, and nothing it proposes is scheduled until its gate exists.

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
| B0003 | an unknown `--emit` or `--opt` value, and `--opt` with `--emit=c` |

Included in the library for Cairn-0: `vec`, `map`, `buf`, `str`, `io`, `os`, `time`,
`rand`, `mem`, `math`, `sort`, and `test`, with `f32` and `f64` in every type position.

## Loop budgets

These are the G6 targets on the compiler's own source.

| Measure | Target | Measured |
| --- | --- | --- |
| `cairn-c` compiles `cairn-c` | under 2 seconds | 0.94s |
| edit one function, rebuild, run the corpus | under 3 seconds | 1.14s |
| full corpus | under 10 seconds | 4.9s cold, 0.2s warm |
| compiler source, excluding the library | under 25k lines | 19,195 |

## Stop line

M0 through M7 are passed, the host is gone, and the language is complete but for `--opt`.
M8 is next: the authoring evaluation.
