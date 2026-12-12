# Cairn Roadmap

Status today: **M0, spec only.** No compiler source exists in this repository and none
has been written. Implementation begins only after a human signs off on `SPEC.md`.

Each milestone ends in a gate with a number. A gate is a script or a recorded run, not
an opinion. A milestone is not done until its gate output is checked in under
`gates/`.

Gates are ordered so that the cheap, falsifying ones come first. If G7 says a model
cannot author Cairn, most of M4 through M6 was wasted, so G7's harness is built early
and run against the interpreter rather than waiting for the native backend.

---

## M0. Spec freeze

Deliverables. This milestone.

- `SPEC.md`, normative.
- `DESIGN.md`, the rejected designs and the soundness sketch.
- `grammar/cairn.ebnf`, machine readable.
- `examples/`, one program per language feature.
- `tools/speclint.py`, the consistency check that no code contradicts the spec.

Gate G1. `python3 tools/speclint.py` exits 0. The check enforces: every keyword in the
spec's keyword table appears in the grammar and vice versa; every diagnostic code cited
anywhere in the repository exists in Appendix C; every example uses only declared
keywords, builtin modules, and statement forms; every example is in canonical form;
no example uses a reserved rejection word.

Also part of G1, and not automatable: a human reads Section 5 and either accepts the
memory model or replaces it. Everything after this point is expensive to change.

---

## M1. Lexer and parser

One crate, no dependencies outside the standard library of the implementation language.

- Lexer, parser for the full grammar, and the canonical formatter.
- Every rejection in Section 3.1 and Appendix C's syntax codes implemented with spans.
- `cairn grammar` emitting the spec tables as JSON.
- `cairn fmt` idempotent on its own output.

Gate G2. The corpus's syntax cases pass in both directions. Every example in
`examples/` parses. Format is idempotent on every example and on every corpus case.
A mutation fuzz run of one million token-level edits produces no panic and no
non-deterministic diagnostic.

---

## M2. Checker

Types, names, moves, depth, exclusivity, matches. No code generation.

- Every diagnostic code in Appendix C implemented except the runtime trap table.
- Signature extraction and per-function checking with the import DAG.
- Deterministic ordering and spans, checked against the corpus's `.jsonl` files.

Gate G3. The corpus's semantic cases pass in both directions. A 100k line generated
program checks without the checker's environment crossing a designed bound, and
`cairn check` time is measured and reported as a number with its spread, not as a
claim. That measurement is G4's input.

---

## M3. Reference interpreter

The oracle. No optimisation, no backend, straight from the AST.

- Region allocation, traps, resource closing, and every library function.
- Deterministic output, including the trap message format and exit code.

Gate G4. For every corpus program, the interpreter's stdout, stderr, and exit code
match the recorded expectation, and two runs produce byte identical output. The
interpreter is then frozen except for bug fixes, because it defines the meaning that
every backend is tested against.

---

## M4. Native backend

- Lower to a simple IR and emit through Cranelift, one function at a time.
- Bounds checks elided when the index is provably in range within the same block.
- Stack depth check at function entry so exhaustion is T0005.
- Content hashed per-function cache.

Gate G5. Every corpus program's native run matches the interpreter byte for byte.
A 100k line program cold builds in the target time, and an incremental rebuild after a
one-function edit is measured. Peak resident memory for the corpus is recorded.

---

## M5. C emitter

- `--emit=c` lowering, one C file per module, system C compiler for the last step.
- The emitter is a second implementation of the same lowering, so any disagreement
  with M4 is a bug in one of them.

Gate G6. Corpus parity across all three implementations. Two builds of the same source
produce byte identical binaries. The eight benchmark programs run within the target
of the C baseline, with the per-benchmark table checked in. This is the gate that
decides whether the performance claim survives.

---

## M6. Library and harness

- The twelve builtin modules to the signatures in Section 10.2, including the
  specified float printing, the specified PRNG, and the specified hash.
- `cairn test` with `--deny=nondet`.
- The conformance corpus grown to cover every library function and every trap.

Gate G7. Library coverage is 100 percent of the declared surface. Every trap code is
triggered by at least one corpus case with its exact message.

---

## M7. Authoring evaluation

This is the gate the language actually exists for, and the only one that can kill the
design.

- A benchmark of 40 programming tasks, each with a hidden test suite, each drawn from
  work an agent actually does: parsers, text transforms, byte protocols, small
  simulations, data reshaping, CLI tools.
- Every task attempted in Cairn and in Rust, same model, same prompt budget, same
  repair budget, at least three trials.
- Metrics: first-attempt pass rate, pass rate after five repairs, repairs to green,
  tokens per solved task, compile seconds per solved task, and failure classification
  (compile error, test failure, trap, timeout).

Gate G8. Recorded results with trials, spread, and a named limiter. The design is
accepted if Cairn's solved-task cost does not exceed Rust's, and rejected otherwise.
Rejection means revisiting Section 7 of `DESIGN.md` with data, not defending the spec.

---

## M8. Version 2 candidates

Not started, not scheduled, and each requires a gate that measures the cost it adds.

- Networking, synchronous only, with connection-scoped regions.
- `par` with deterministic reduction over immutable inputs. No shared mutable state.
- Explicitly instantiated generics, only if G8 shows duplication is a real cost.
- A `--emit=wasm` backend, which suits the language's absence of undefined behaviour.

Each candidate is rejected today in `DESIGN.md` and stays rejected until its gate
passes.

---

## Stop line

M0 is the deliverable for this request. There is no lexer, no parser, no checker, no
backend, and no test corpus in this repository. Adding one before a human has read
`SPEC.md` Section 5 would be building on an unaccepted foundation, and the whole point
of the spec is to be cheap to reject.
