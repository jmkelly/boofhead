# Cairn Roadmap

Status today: **M1 done, M2 in progress.** `compiler/` is the M1 host compiler for the
Cairn-0 subset. The eight examples and the whole corpus pass, and `gates/G2.txt` is
the recorded gate. M0 was signed off by the request that started M1.

Each milestone ends in a gate with a number. A gate is a script or a recorded run, not
an opinion. A milestone is not done until its gate output is checked in under `gates/`.

The order is chosen for one outcome, a compiler in Cairn that can rebuild itself in a
few seconds. `BOOTSTRAP.md` owns the stage plan, the subset, and the budgets. This
document owns the sequence and the gates.

The authoring evaluation sits at M8 rather than earlier because it needs the full
language, but its harness is written at M1 and run informally from M5 onward. It is the
only gate that can still kill the design.

---

## M0. Spec freeze

Status: done. `gates/G1.txt` records the lint and its selftest.

Deliverables. This milestone.

- `SPEC.md`, normative.
- `DESIGN.md`, the rejected designs and the soundness sketch.
- `BOOTSTRAP.md`, the self-hosting stage plan and the Cairn-0 subset.
- `ROADMAP.md`, this file.
- `grammar/cairn.ebnf`, machine readable.
- `examples/`, one program per language feature.
- `tools/speclint.py`, the consistency check that no document contradicts another.

Gate G1. `python3 tools/speclint.py` exits 0 and `python3 tools/speclint.py --selftest`
catches every mutation it is given. The lint enforces: the keyword table matches the
grammar both ways; every diagnostic code cited anywhere exists in a code table; every
example uses only declared keywords, modules, and forms; every example is in canonical
form; the bootstrap subset names only modules that exist and defines every `B0xxx` code
it cites; no document contains an em dash.

Also part of G1, and not automatable. A human reads Section 5 and either accepts the
memory model or replaces it. Everything after this point is expensive to change.

---

## M1. Host compiler

Status: done. `compiler/` is the throwaway host compiler, written in Python. Its choices
are recorded in `compiler/CONTRACT.md` and `compiler/README.md`.

One throwaway compiler, in the host language, for the Cairn-0 subset. Written to be
deleted.

- Lexer, parser, checker, C emitter, and a driver that invokes the system C compiler.
- The subset's `B0xxx` rejections.
- `cairn fmt`, because canonical form is a reading tool for the compiler's own work.
- No incremental cache, no optimisation, and no native backend. JSON diagnostics are
  implemented for the corpus despite the `B0004` subset entry.

Gate G2. The corpus's syntax and semantic cases pass in both directions, and the eight
example programs build and produce their recorded stdout and exit code. Recorded in
`gates/G2.txt`.

---

## M2. Corpus parity

Status: in progress. Every case has a recorded expectation and passes. Coverage per
construct is reported in `gates/coverage.txt`.

- Recorded expectations for every case. stdout, stderr, exit code, and diagnostics as
  `.jsonl`.
- Corpus coverage of every construct in Cairn-0, including every trap code the subset
  can reach.

Gate G3. Zero differences across the corpus, and coverage is reported as a number per
construct rather than as a claim.

---

## M3. The Cairn compiler

`cairn-c`, written in Cairn for Cairn-0, built by the M1 compiler.

- Same corpus, same output, same diagnostics.
- The port is mechanical because M1 settled the semantics.

Gate G4. `cairn-c` passes every corpus case the host compiler passes, and both compilers
produce byte identical output for the example set. This is the first time the language
is asked to carry a large program, and it is where the ergonomic cost of no generics,
no closures, and no globals shows up as a number.

---

## M4. Fixpoint

- Stage 1 is the M1 compiler building `cairn-c`. Stage 2 is stage 1 building itself.
  Stage 3 is stage 2 building itself.
- The host compiler is deleted in the same commit as the gate.

Gate G5. Stage 2 and stage 3 are byte identical. From here, every language change is a
change to a program the language compiled, and the fixpoint runs on every change.

---

## M5. Loop budget

The measurement that justifies the language.

- Self-compile, edit-rebuild-test, and full corpus timings on the compiler's own
  source, recorded with run count and spread.
- Peak resident memory for a self-compile.

Gate G6. The targets in `BOOTSTRAP.md` Section 3 are met or missed with a named
limiter. A miss is a compiler or emitter problem until proven otherwise.

---

## M6. Native backend

- Cranelift behind `--emit=native`, one function at a time.
- Bounds check elision when the index is provably in range within a block.
- Stack depth check at function entry, so exhaustion is T0005 rather than a signal.

Gate G7. Corpus parity between the native backend and the C emitter, and the benchmark
table against the same programs compiled by `clang -O2`. Median within 20 percent is
the target, measured per benchmark with the limiter named.

---

## M7. Full language

- Floats, `math`, `time`, `rand`, the remaining library surface, JSON diagnostics,
  `cairn check --format`, and the incremental cache.
- The `B0xxx` codes are deleted from `BOOTSTRAP.md` when their features land.

Gate G8. Every section of the spec implemented, every diagnostic and trap code reachable
by a corpus case, and two builds of the same source byte identical.

---

## M8. Authoring evaluation

- Forty tasks with hidden test suites, drawn from work an agent actually does.
- Every task in Cairn and in Rust, same model, same prompt and repair budget, at least
  three trials.
- Metrics. First attempt pass rate, pass rate after five repairs, repairs to green,
  tokens per solved task, seconds per solved task, and failure classification.

Gate G9. Recorded results with trials, spread, and a named limiter. The design is
accepted if Cairn's solved-task cost does not exceed Rust's, and rejected otherwise.
Rejection means revisiting `DESIGN.md` Section 7 with data rather than defending the
spec.

---

## M9. Version 2 candidates

Not started, not scheduled, and each requires a gate that measures the cost it adds.

- Generics with explicit instantiation, if M3 and G9 show duplication is the dominant
  cost.
- Networking, synchronous only, with connection scoped regions.
- `par` with deterministic reduction over immutable inputs.
- `--emit=wasm`, which suits a language with no undefined behaviour.

Each is rejected today in `DESIGN.md` and stays rejected until its gate passes.

---

## Stop line

The M0 stop line is passed. The M1 host compiler and the Cairn-0 corpus are the
deliverable here. The next irreversible step is M3, porting the compiler to Cairn, and
that starts only with M2 green.
