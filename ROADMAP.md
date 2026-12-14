# Cairn roadmap

Each milestone ends in a gate with a number. A gate is a script or a recorded run, not
an opinion, and its output is checked in under `gates/`. The order serves one outcome,
a compiler in Cairn that rebuilds itself in a few seconds.

`SPEC.md` is normative, `DESIGN.md` is the rationale, and this file owns the sequence,
the gates, the Cairn-0 subset, and the loop budgets.

## Milestones

### M0. Spec freeze

Done. `SPEC.md`, `DESIGN.md`, `ROADMAP.md`, the grammar, the examples, and the linters.
Gate G1. `tools/speclint.py` checks keyword tables, cited codes, example modules,
canonical form, and the em dash rule; `tools/priming.py` checks line budgets, the
start path, duplication, and document reachability.

### M1. Host compiler

Done. `compiler/` is the throwaway Python host for Cairn-0: lexer, parser, checker, C
emitter, driver, `cairn fmt`, and the `B0xxx` rejections. Gate G2. The corpus passes in
both directions and the examples print their recorded output. `gates/G2.txt`.

### M2. Corpus parity

Done. Every case has a recorded expectation and coverage is counted per construct in
`gates/coverage.txt`. Gate G3. Zero differences, and the recorder reported no gap; it
parsed the corpus with the host front end, so it went with the host at M4 and the
recorded run stands. The corpus still runs on every stage.

### M3. The Cairn compiler

Done. `cairn-c` is written in Cairn for Cairn-0 and built by the host. It passes all 96
corpus cases, and both compilers emit byte identical C on the 63 examples and accepting
cases. Gate G4, `gates/G4.txt`. No generics, closures, or globals cost 13,128 lines
against 8,242 host lines, a ratio of 1.6. The differential runner went with the host at
M4; G5 holds the later stages.

### M4. Fixpoint

Done, and the host is deleted. Stage 0 is `bootstrap/cairn-c.c`, the C the compiler
emits for its own source, kept as text so the baseline outlives the host.
`python3 tools/bootstrap.py --check` fails when it differs from a fresh emit. Stage 1 is
stage 0 building `cairn-c`, stage 2 is stage 1 building itself, and stage 3 is stage 2
building itself. Gate G5, `python3 tools/g5.py --record`, `gates/G5.txt`. Stages 1 to 3
are byte identical, stages 0 to 2 emit the same 66,422 C lines, and the corpus passes
through stages 0, 2 and 3. `fmt` and `grammar` matched the host on 127 sources in the
run recorded before the deletion. Every language change after this lands with a
compiler change that compiles itself.

### M5. Loop budget

Done. Gate G6, `python3 tools/g6.py --record`, `gates/G6.txt`, five runs with spread
and peak RSS; it split the compiler's time from cc's, which named the limiter. Two of
four budgets were met: the corpus at 7.93s
against 10 and the source at 14,548 lines against 25k. The self-compile at 20.6s and the
loop at 28.4s missed, 94 percent of both `cc -O2`; M6 re-records it on the native path.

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
stdout, exit status, and trap code agree with the C backend on all 74 programs, and the
three native stages are byte identical with every stage running the examples. G6 records
the loop. Register carrying and the benchmark table are M9, because one milestone cannot
own both correctness and speed.

### M7. Full language

Floats, `math`, `time`, `rand`, the remaining library, JSON diagnostics and
`cairn check --format`, and the incremental cache. The `B0xxx` codes are deleted as
their features land. Gate G8. Every spec section implemented, every code reachable by a
case, and two builds of the same source byte identical.

Done. Floats in both widths, `math`, `time`, `rand`, `sort.u64`, `sort.i64`, `sort.str`,
JSON diagnostics, and the incremental cache; one `B0` code remains, for a bad `--opt` or
`--emit` value. Gate G8,
`python3 tools/g8.py --record`: every builtin in the library table is called by a case,
every code `SPEC.md` cites is produced by a case, the `B0` list equals the table below,
and two builds of one program are byte identical under both backends.

### M8. Authoring evaluation

Forty tasks with hidden tests, drawn from work an agent does. Every task in Cairn and
Rust, same model, prompt, and repair budget, at least three trials. Metrics are first
attempt pass rate, pass rate after five repairs, repairs to green, tokens and seconds
per solved task, and failure classification. Gate G9. Recorded results with trials,
spread, and a named limiter. The design is accepted if Cairn's solved-task cost does not
exceed Rust's.

### M9. Optimiser and version 2 candidates

Done, but not on its own acceptance test. The three levels are described in
`compiler/DECISIONS.md`; level 2 carries scalar locals in registers across statements
and loop iterations and drops a bound a block proved. `tools/optdiff.py` proves the
levels agree with the C backend, and G7's self-host is byte identical at 0, 1 and 2.

`gates/bench-native.txt` is the table: seven pairs at `--emit=asm --opt=2 --cc clang`,
median 1.36x to 4.41x against `clang -O2`. The 20 percent target is not met, and the
limiter is named per row: the C twin drops overflow checks (`arith` 2.70x), vectorises
and walks a pointer (`array_access` 1.88x), keeps `i % c` as an induction variable
(`string_scan` 4.41x), and Cairn pays a mandatory trap or bounds check where the loop
bound is not the container length. Closing it needs value-range and induction analysis,
not more register work. The stack depth check stays T0005 at entry. Beyond M9, not
scheduled: generics, synchronous networking, `--emit=wasm`, the concurrency sequence,
and SIMD's S1 to S4, each behind its own gate.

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
| `cairn-c` compiles `cairn-c` | under 2 seconds | 1.04s |
| edit one function, rebuild, run the corpus | under 3 seconds | 1.29s |
| full corpus | under 10 seconds | 9.23s cold, 0.28s warm |
| compiler source, excluding the library | under 25k lines | 20,835 |

## Stop line

M0 through M9 are passed, M9 short of its 20 percent table; M8's evaluation is open.
