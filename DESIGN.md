# Boofhead design notes

`SPEC.md` says what is true. This file says why, and what was rejected. It is not
normative. `README.md` has the requirement to mechanism table.

## Six decisions everything follows from

**Views last one statement.** `view` and `mut` exist only as parameter modes, and a
`let` of a view is rejected. The checker never asks how long a borrow lives, only
whether one call names the same root twice. Lifetimes and the common borrow error
classes disappear. The cost is no iterator that yields borrowed elements, no held slice
across a grow, and no returned view.

**Escape checking is an integer comparison.** Every binding carries its allocation
depth. Entering `region` bumps the depth. Storing a value of depth k into a place of
depth j requires k <= j. It is one pass, joined with max, and it needs no inference. A
value cannot outlive its allocating region.

**No block values.** No expression contains control flow. There is no ternary, no match
expression, and no tail expression. The parser decides on the first token, and code is
uniformly vertical. A computed value needs a binding and a `set` per branch.

**No inference, no traits, no generics.** Every binding is annotated. There are no
impls, so there is no search and no coherence. The only instantiation is a builtin
container, memoised by element type. Compile time stays a function of source size
rather than program structure.

**Containers own their backing run.** `Vec`, `Buf`, and `Map` keep one heap allocation
outside the region arena. Growth and shrink transfer to a new run and release the old
one; `vec.release`, `buf.release`, and `map.release` consume the value, so the move rule
prevents a second free. A run links to its current region, so region exit reclaims what
the program did not release explicitly. There is no destructor or implicit scope drop.

**Determinism is correctness.** Layout is canonical field order with two fixed
niches, overflow traps, `Map` iterates in key order, the PRNG and hash are specified
bit for bit, and there is no `unsafe`. Sorted iteration, trapping arithmetic, and
padding are accepted costs, each a line item in the performance gate.

## Rejected designs

Each was rejected for a compile time or reasoning cost a model cannot afford.

| Rejected | Why |
| --- | --- |
| Rust borrow checking with lifetimes | whole-body dataflow, an annotation dialect, error cascades |
| Garbage collection or reference counting | memory becomes a function of scheduling and heap history |
| Region inference (Tofte-Talpin) | a constraint solve, and errors that name constraints |
| Linear types with must-consume | a large annotation and error surface for resources |
| Zig compile time evaluation | compile time becomes a function of user code |
| Threads and async | the interleaving of shared mutable state makes a failure unreproducible, and `CONCURRENCY.md` proposes only the isolated subset that shares nothing mutable |
| LLVM as the only backend | the dominant share of a cold build for the last 15 percent |
| A package manager or build system | the compiler reads state the author did not write |
| Macros or format strings | the text read is not the text that compiles, plus a second parser |
| Hindley-Milner inference | global, slow to report, poor errors |
| Traits, interfaces, operator overloading | resolution cost and confusing errors |
| User generics | more instantiations to check, and the containers cover the shapes |
| `char` and Unicode in the core | a normalisation invariant to defend, for little gain |
| Raw free, implicit destructors, or `defer` | double free or hidden dataflow across moves, branches, and traps |
| `Box[T]` for single objects | clumsy without returned views, and indices are better |
| A native backend before self-hosting | C is far less work and the language is under test earlier |

## Soundness sketch

Not a proof. Each claim, and where it is checked.

- **No dangling reference.** Program memory is never freed. Region memory and owned
  container runs outlive every value that reaches them, freed only at region exit or by
  consuming release, and every store, constructor, push, and return checks k <= j. A
  view cannot be bound, stored, or returned.
- **No use after move.** A move is a binding from an affine value, a by-value argument,
  a consuming `match`, or a consuming `release`. State is per binding and joined with
  "moved" at merges, so a second free is `E0410`. There are no partial moves.
- **No aliasing.** One statement holds at most one `mut` per root, and no view of that
  root may appear in the same call. All arguments are evaluated before the call.
- **No undefined behaviour.** No pointer arithmetic, no uninitialised value, no
  `unsafe`, no FFI, and no wrapping unless requested. Every runtime fault is a fixed
  trap.
- **No data races.** Version 1 runs a fixed thread pool for `par` kernels. At worker
  counts above one, each `task.spawn` runs on its own thread; at `W=1` a thread-local
  scheduler runs the root and tasks on the calling thread. A task boundary admits only
  moved, copied, and immutable values, so no location reachable from two tasks is mutable.

The one implementation dependency is stack exhaustion. The runtime checks it and traps
T0005 rather than dying from a signal.

## What a model needs that humans do not

- One canonical form beats a convenient form. Two spellings mean two token
  distributions and two parser paths to test.
- Annotations are cheaper than inference. Tokens are cheap to produce, and an inference
  failure is a diagnostic to interpret.
- A closed world is a feature. The source is the program.
- Errors need addresses, not prose. A stable code and a byte span are greppable.
- Local reasoning is enforced. Every rule is checkable inside one statement or function.
- Predictable failure is worth a fallback. A fixed trap and exit code let a harness
  classify a failure without parsing output.

The risk is that a model writes worse Boofhead than Rust because its training
distribution is Rust. That is the open question G9 measures.

## Open risks

| Risk | Gate |
| --- | --- |
| A model writes worse Boofhead than Rust | G9 |
| Statement-scoped views are too restrictive | G9 |
| Checked arithmetic and bounds cost more than 20 percent | M9 |
| Region memory grows in long loops | G7, G9 |
| Sorted map iteration is a real cost | M9 |
| The x86-64 backend cannot reach the target | M9, with the C emitter as fallback |
| No generics forces duplication | G6, G9 |
| The self-hosted compiler is too slow | G6 |
| Self-hosting pressure corrupts the design | the B0 fence and the subset rule |

If G9 shows a model writes Rust better than Boofhead by a wide margin, the design loses.
The response is to add a borrow region or closures and re-measure, not to defend the
thesis.
