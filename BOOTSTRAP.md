# Cairn Bootstrap Plan

The goal is a Cairn compiler written in Cairn, as early as the language can carry it.
Everything after that point is iteration in the target language, which is the fastest
way to find out whether the language is good.

Status. S0 is implemented in `compiler/`, written in Python rather than Rust. S1 corpus
parity is in progress with 78 cases. S2 through S7 are not started. This document fixes
the order of work, the subset, the budgets, and the gates. It is subordinate to
`SPEC.md` and does not change the language.

---

## 1. Why self-host early

Self-hosting is usually a milestone near the end, treated as a badge. It is placed
early here for three reasons.

1. **The compiler is the largest Cairn program that will ever exist.** Writing it is
   the only honest acceptance test of the language. A language that cannot carry its
   own compiler is not finished, and no benchmark will tell you that as cheaply.
2. **The compiler exercises nearly the whole language on every build.** That makes the
   self-compiled build the cheapest broad regression test available, and it runs in the
   same loop the developer already uses.
3. **Iteration speed is the product.** Compile time is the reason this language exists.
   A self-hosted compiler that takes four seconds to rebuild itself is a failure of the
   thesis, and the failure is visible immediately rather than at the end.

The risk is the obvious one. A language that is immature will make the compiler
painful to write, and the pain will push features into the language before the design
has been tested. Section 6 is the answer to that.

---

## 2. Strategy

- **One throwaway compiler, in one host language, for one subset.** Written to be
  deleted. No incremental cache, no clever diagnostics, no optimisation, no second
  backend, no test framework beyond the corpus.
- **The C emitter is the first backend.** Emitting C is much less work than emitting
  machine code, and it puts register allocation, instruction selection, and the linker
  in someone else's mature tool. That single choice is what makes a small bootstrap
  compiler possible.
- **Then port it to Cairn and delete the host.** The port is mechanical because the
  host compiler has already settled the semantics, the diagnostics, and the layout.
- **Then grow the language from inside.** Floats, the rest of the library, the native
  backend, and the authoring eval all happen after the fixpoint.

The host language is Rust by working assumption. Any language with a comfortable
byte buffer and a decent linker story would do. The host here is Python, which has no
build step and keeps the whole compiler readable as a diff. The constraint is that the
bootstrap is throwaway, so its idioms do not leak into Cairn.

---

## 3. Stages

**S0. Host compiler.** Lex, parse, check, emit C, invoke the system C compiler to
link. Implements the subset in Section 4. Assumed size under 15k lines, target not
measurement. Implemented in `compiler/` at 8.8k lines of Python. Gate G2 is recorded in
`gates/G2.txt`.

Gate G2. The corpus's syntax and semantic cases pass, and the eight example programs
build and produce their recorded output.

**S1. Corpus parity.** Every case has a recorded expectation for stdout, stderr, exit
code, and diagnostic JSON. The host compiler matches all of them.

Gate G3. Zero differences across the corpus, and the corpus covers every construct in
the subset.

**S2. The Cairn compiler.** `cairn-c`, written in Cairn, for the subset, built with
S0. Same corpus, same output.

Gate G4. `cairn-c` passes every corpus case the host compiler passes, and the two
compilers produce byte identical output for the example set.

**S3. Fixpoint.** The host compiler builds `cairn-c` as stage 1. Stage 1 builds itself
as stage 2. Stage 2 builds itself as stage 3. Stage 2 and stage 3 are byte identical.

Gate G5. Byte identical stage 2 and stage 3, then S0 is deleted from the repository.
From this point, every language change is a change to a program the language compiled.

**S4. Loop budget.** The measurement that justifies the whole exercise. On the
compiler's own source, the loop from edit to corpus result.

Gate G6. Targets, all measured on one machine and recorded with spread.

| Measure | Target |
| --- | --- |
| `cairn-c` compiles `cairn-c` | under 2 seconds |
| edit one function, rebuild, run the corpus | under 3 seconds |
| full corpus | under 10 seconds |
| compiler source, excluding the library | under 25k lines |

**S5. Native backend.** Cranelift, one function at a time, behind `--emit=native`, with
the C emitter retained as the ceiling and the portability path.

Gate G7. Corpus parity between the two backends, and the benchmark table against the
same programs compiled by `clang -O2` from the emitted C.

**S6. Full language.** Floats, the complete library surface, JSON diagnostics, the
incremental cache, and reproducible binaries.

Gate G8. Every section of `SPEC.md` implemented, every diagnostic code reachable, two
builds byte identical.

**S7. Authoring evaluation.** The gate that can still kill the design. See
`ROADMAP.md` G9.

---

## 4. The subset, Cairn-0

Cairn-0 is the part of the language the first two compilers implement. It is a strict
subset, so a program that builds under Cairn-0 keeps building under the full language.
Anything outside it is rejected by the host compiler with a `B0xxx` code, listed here
and never in `SPEC.md`.

Included. Everything in Sections 4 through 11 of the spec except the exclusions below:
all integer widths, `bool`, `unit`, arrays, structs, enums, `Opt`, `Res`, `Vec`, `Buf`,
`Map`, `str`, function pointers, regions, moves, views, `match`, `region`, the eleven
statement forms.

Excluded, with the code the host compiler reports.

| Code | Excluded |
| --- | --- |
| B0001 | `f32` and `f64`, all float literals, arithmetic, casts, and printing |
| B0002 | `math`, `time`, and `rand` |
| B0003 | `--emit=native`, `--opt`, and the incremental cache |
| B0004 | `--format=json` diagnostics and `cairn check --format` |
| B0005 | `sort.u64`, `sort.i64`, and `sort.str`, which need a shared element order |

Included in the library for Cairn-0: `vec`, `map`, `buf`, `str`, `io`, `os`, `mem`, `sort`
(through `sort.by`), and `test`. That is what the compiler itself uses. `B0004` is not
emitted: JSON diagnostics are implemented for the corpus, as recorded in
`compiler/CONTRACT.md`.

Excluding floats is the biggest single reduction. A compiler does no floating point
arithmetic, so the first two compilers carry none, and float support arrives at S6 as a
version bump rather than as a bootstrap burden.

---

## 5. What self-hosting forces on the language

Two library functions were added to `SPEC.md` because a compiler cannot work without
them. Neither adds a type system feature.

- `str.from_bytes(view []u8) -> str` copies bytes into the current region as an
  immutable `str`. The compiler does this constantly while lexing.
- `os.spawn(argv: []str) -> Res[i32, OsErr>` runs a child process. The compiler uses it
  exactly once, to invoke the C compiler and linker. It is the only source of
  nondeterminism that can change program output, so it lives in `os` and is denied by
  `cairn test --deny=nondet`.

Four consequences follow from the design and are worth stating because they shape how
the compiler is written.

**No globals, no closures, no generics.** The compiler carries its state in one `Ctx`
struct passed by `mut`, and it writes concrete code per container type. This is the
largest ergonomic cost in the whole design. If duplicated concrete code becomes the
dominant source of bugs, generics become the first version 2 candidate, measured rather
than assumed.

**No tail call guarantee.** Recursive descent must carry an explicit depth budget and
trap at the limit, because stack exhaustion is a defined trap (T0005) and a compiler
should never die on deeply nested input.

**Diagnostics outlive the file region.** A `str` from a per-file region cannot be stored
in a program-region `Vec[Diag]`, and the checker rejects the attempt (E0302). The
pattern is to push bytes into a program-region `Buf` and never store the inner `str`.
The type system catching this is the design working, not friction.

**Sorted maps cost string comparisons.** A symbol table of ten thousand names is
O(log n) compares per lookup. That is acceptable at G6, and if it stops being
acceptable the response is an interner inside the compiler, not a change to the
language.

---

## 6. Failure modes and responses

**The self-compile is slow.** Measure first (G6), then fix the compiler or the C
emitter. A language change made to chase a compiler bug is almost always the wrong
trade, and the wrong trade is what this document exists to prevent.

**A language change breaks the compiler.** The same commit updates both, and G5 runs on
every change. This is the discipline that makes early self-hosting worthwhile. If a
change cannot be made together with its compiler update, the change is too large.

**Subset creep.** A `B0xxx` code firing during compiler work is the alarm. The answer is
to write around it, or to add the feature to Section 4 with a date and a gate. Adding a
feature silently is prohibited, because it makes the subset undefined and the fixpoint
meaningless.

**The port is harder than expected.** Then the host compiler is still correct, still
usable, and still the oracle. Nothing is lost except time, which is the reason the host
is written to be throwaway from the first line.

---

## 7. What the fixpoint proves, and what it does not

Byte identical stage 2 and stage 3 prove that the compiler is deterministic, that its
output does not depend on which compiler built it, and that the language it uses is
expressive enough to write itself. Those are the three properties this plan needs.

It does not prove the compiler is correct, that the language is pleasant, or that the
compiler is free of hostile defects. Determinism is a reproducibility property, not a
security property. The corpus is the correctness evidence, and G9 is the quality
evidence.
