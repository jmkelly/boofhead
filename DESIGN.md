# Cairn Design Notes

This is the reasoning behind `SPEC.md`. The spec says what is true. This says why, and
what was rejected to get there. Nothing here is normative.

Labels. "measured" means a number this repository produced with a script. "inferred"
means a prediction from a mechanism that has not been demonstrated. "guess" means it is
a bet.

---

## 1. The requirement to mechanism map

The request was a narrow one. Compile time safety, fast compiles, memory safety, no
garbage collection, near C performance, few semantics, deterministic enough for a
model to be the only author. Those five constraints fight each other. This table says
which mechanism pays which bill.

| Requirement | Mechanism | What it costs |
| --- | --- | --- |
| Memory safety, no GC | Ownership plus region allocation | No per-object free, so long lived loops need explicit reuse |
| No borrow checker complexity | Views live for one statement only | No iterator that borrows across a block |
| Fast compile | Mandatory annotations, no inference, no traits, no macros | Verbose code, which is free for a generator |
| Near C performance | Monomorphic code, no hidden allocation, data oriented idioms | No closures, no virtual dispatch, no generic abstraction |
| Few semantics | 26 keywords, 11 statement forms, no block values | Branchy code needs a helper function |
| Determinism | Specified layout, order, trap set, no UB, no threads | Fewer optimisations are available |
| LLM authoring | One canonical form, case carrying meaning, stable codes | Unfamiliar to humans, and slightly ugly |

Two rows are worth spelling out, because they are the ones a reader will doubt.

**Fast compile.** The design does not make the compiler fast by optimising it. It makes
the *job* small. Every expensive pass in a modern systems compiler is triggered by a
feature that Cairn does not have. Remove the feature and the pass does not exist.

- Type inference: unification and constraint solving over the whole function.
- Traits and impls: candidate search, coherence, and a monomorphisation explosion.
- Macros: an expansion phase, and a program whose real text you cannot read.
- Build scripts and proc macros: arbitrary code between you and the source.
- Borrow checking over lexical scopes: a dataflow fixpoint over the whole body.
- LLVM: the dominant cost of a Rust build at any optimisation level.

Cairn keeps one of each: one annotation policy, one dispatch form (function pointers),
one preprocessor (none), one borrow scope (a statement), and one backend that is not
LLVM by default.

**Near C performance.** The dangerous pattern for an LLM is clever abstraction, and the
dangerous pattern for performance is a hidden allocation. Cairn removes the first by
removing the vocabulary for it, and the second by making allocation a visible keyword.
Data oriented design is not a style guide here; it is what the type system leaves you
able to write comfortably.

---

## 2. The five decisions everything else follows from

### 2.1 Views last one statement

Rust needs lifetimes because a borrow can be stored, returned, and held across a loop.
Cairn's `view` and `mut` exist only as parameter modes, and a `let` of a view type is
rejected. A borrow therefore cannot outlive the statement that creates it, and the
checker never asks "how long does this live". It asks whether one call names the same
root twice.

This is the single largest compile time and error quality win in the design. It also
deletes the most common Rust error classes outright: no lifetime annotations to get
wrong, no `cannot borrow as mutable` cascade, no `does not live long enough`.

The cost is real. You cannot write an iterator that yields borrowed elements. You
cannot hold a slice of a buffer while growing it. You cannot return a view. Every one
of those is written instead as an index loop, a copy, or a callback that receives the
element. Those are one line each and a model produces them without complaint.

### 2.2 Escape checking is an integer comparison

Instead of lifetimes or region inference, every binding carries one integer, its
allocation depth. Entering `region` bumps the depth. Storing a value of depth `k` into
a place of depth `j` requires `k <= j`.

This is the whole region discipline. It is checked in one pass, joins with `max`, and
needs no annotations because a function is checked once at a symbolic depth and calls
return values at the caller's depth. It is also how the language gives a model a
generative story for memory: "wrap the iteration in `region`" is a rule that holds
everywhere, and the error message names both depths.

What it cannot do is express a value that outlives its allocating region but not the
program. There is no `'a`. If you need that, you allocate one level up or you copy.

### 2.3 No block values

No expression can contain control flow. `if`, `while`, `for`, `match`, and `region`
are statements. Blocks have no value. There is no ternary, no match expression, and no
tail expression.

This deletes three hard things at once. No block typing. No never-type coercion for
`ret` in an expression position. No statement versus expression ambiguity, so the
parser decides on the first token. It also makes the code uniformly vertical, which is
easier to generate and easier to diff.

The cost is that a computed value needs a binding, a `set` per branch, and a helper
function when the branch needs its own loops. A model pays that in tokens, not in
thought.

### 2.4 No inference, no traits, no generics

Every binding is annotated. There is no unification. There are no impls, so no search
and no coherence. There are no user generics, so the only instantiation is the six
builtin containers, memoised by element type.

The alternative was Zig's compile time generics or Rust's trait system, and both make
compile time a function of program structure in a way that a build server cannot
budget. A model does not need either. It needs containers that work and a comparator
it can pass.

### 2.5 Determinism is a type of correctness

The language treats "same input, same output" as a correctness property, not a build
feature. That is why layout is declaration ordered rather than chosen, why overflow
traps instead of wrapping, why `Map` iterates in key order, why the PRNG and hash are
specified bit for bit, why transcendentals ship with the compiler, and why there is no
`unsafe`.

The cost is measurable. Sorted map iteration is slower than a hash table for large
maps. Trapping addition is slower than wrapping in a hot loop. Declaration order layout
can waste padding. These are accepted, and each one is a line item in the performance
gate rather than a surprise later.

---

## 3. Rejected designs

Each entry names what it would have bought and what it cost.

**1. Rust's borrow checker with lifetimes.** Buys zero-copy abstractions everywhere.
Costs a whole-body dataflow analysis, an annotation dialect nobody gets right first
time, and error cascades that are hostile to a repair loop. Replaced by 2.1.

**2. Garbage collection, tracing or reference counted.** Removed by requirement. Worth
recording why it is not just a performance loss. A collector makes memory use a
function of scheduling and heap history, so peak memory and pause behaviour are not
reproducible. That breaks the determinism story and it breaks cost prediction for a
caller running a thousand generated programs.

**3. Reference counting without cycles.** Deterministic in the small, but destruction
order becomes observable and a leak becomes a silent correctness bug rather than a
detected one. Also adds a per-value header and a branch on every copy.

**4. Region inference (Tofte-Talpin style).** Removes annotations, which sounds ideal
for a generator. In practice the inference is a constraint solve over the whole
program, error messages name constraints rather than source, and the smallest
annotation change can move an allocation. Cairn inverts it: no inference, one integer,
and the annotation is a `region` block that a model places deliberately.

**5. Linear types with must-consume.** Would give deterministic resource destruction
without a region resource list. Costs session-type discipline everywhere a value exists,
which is a large annotation surface and a large error surface. Cairn keeps affine moves
(use at most once) and drops linearity (use exactly once). Resources are closed by the
region instead.

**6. Pony or Hylo reference capabilities.** Very safe, very expressive for concurrency.
Costs a capability lattice, a subtyping relation, and an error space a model cannot
hold in context.

**7. Zig compile time evaluation.** Buys generics without a trait system. Costs a
compile whose duration depends on user code execution, no incremental cache validity,
and diagnostics that surface inside evaluated code. This is the exact failure mode the
project exists to avoid.

**8. Go style escape analysis plus a collector.** Buys ergonomics and simple rules.
Removed by requirement.

**9. Dataflow and single assignment (SISAL, Val, Hylo).** Attractive because
determinism and parallelism fall out of the model. Rejected for version 1 because an
imperative region-and-index style is closer to the code a model has seen most, and the
compiler is simpler. Reconsider only with a measured authoring gain.

**10. Threads, or async.** Rejected. Nondeterministic interleaving is the one thing
that makes a failing test unreproducible, and reproducibility is the product. Version 2
may add `par` with a fixed set of deterministic combinators and no shared mutable
state.

**11. LLVM as the only backend.** Buys the last 15 percent of peak performance. Costs
the dominant share of a cold build. Kept as `--emit=c` instead, which reaches the same
code through a C compiler and gives a second lowering to test against.

**12. A package manager, dependency graph, or build system.** Rejected. Every one of
these makes the compiler read something other than the source, which makes the output a
function of state a model did not write. Version 1 has no dependencies and no manifest.
A program is a directory and a root file.

**13. Macros, in any form.** Rejected. A macro means the text a model reads is not the
text that compiles, and it means the parser runs twice. String interpolation is the one
macro-shaped feature everybody wants. It is replaced by type driven printing in
`io.print`, which parses no format string at all.

**14. String interpolation and format strings.** Rejected separately from macros
because the failure is different. A format string is a second language, parsed at
runtime, with its own error class and its own non-determinism when it disagrees with
the arguments. Type driven printing deletes the parser and the disagreement.

**15. Hindley-Milner inference.** Rejected. Global, slow to report, and produces the
worst error messages in the field. Annotations are free for a generator.

**16. Traits, interfaces, typeclasses, or operator overloading.** Rejected. Resolution
is the largest single compile time cost in Rust and the largest source of confusing
errors. Dispatch is by function pointer, and the closed operator set is on scalars
only.

**17. User generics with inference.** Rejected for version 1. Explicit instantiation
would be tolerable, but the builtin containers cover the shapes a model actually
writes, and each user generic function is another instantiation to check and codegen.
The marginal code a model writes without them is concrete and short.

**18. A `char` type and Unicode in the core language.** Rejected. Bytes plus `str` and
a small set of library functions cover text work without a normalisation invariant the
compiler has to defend. A single quote is a byte literal.

**19. Structured concurrency with effects.** Rejected. An effect row is a second type
system, and the only effect distinction that matters here (pure versus environment
reading) is enforced by a test flag and a module naming rule.

**20. Manual `free`, arenas with explicit destroy, or `defer`.** Rejected. All three
put deallocation in the source where it can be forgotten or double applied. Scope is
the only release mechanism, and a scope is visible.

**21. A `Box[T]` for single object allocation.** Drafted and cut. It bought recursive
structs in the familiar pointer shape, but the read and write operations were clumsy
for exactly the reason Section 2.1 exists (no view can be returned or held), so every
traversal became a take and re-box. Indices into a `Vec` are faster, cache friendly,
serialisable, and have no ownership question at all. Cutting a type from the core is
cheaper than living with an awkward one everywhere.

**22. A full native backend before self-hosting.** Rejected by ordering, not by merit.
Emitting C is a small fraction of the work of emitting machine code, and it puts
instruction selection, register allocation, and the linker in a mature tool. The
compiler therefore exists earlier, and the language is under test earlier. The native
backend arrives at M6, after the fixpoint, when codegen quality starts to matter and
when there is a working compiler to regress against.

---

## 3a. Self-hosting, and why it comes early

The plan is to write the compiler in Cairn within four milestones of a working
compiler, which is unusual. The usual order is language, library, compiler, self-host,
because self-hosting is treated as a badge. Here it is a measurement.

The argument for early self-hosting is that the compiler is the only program that
exercises the whole language on every build, and iteration speed in the target language
is the actual product. A language that cannot carry its own compiler has an undetected
defect. A language that carries its compiler in four seconds has a defect that shows up
on every edit.

The cost is real and is stated in `BOOTSTRAP.md` Section 6. A young language makes the
compiler uncomfortable to write, and the discomfort creates pressure to add features
before the design is tested. The mitigations are structural. The host compiler is
written to be deleted, the subset is fenced with `B0xxx` codes, and any feature that
enters the subset has to be added to a table with a date and a gate.

The throwaway compiler deserves its own defence, because it looks like waste. It is not.
Writing the checker and the C emitter once for a subset, then porting, splits the
hardest problem in two. Stage 0 settles the semantics, the layout, the diagnostics, and
the corpus. Stage 1 is then a mechanical port, and the port itself is the test of the
language. The alternative, writing the compiler in Cairn and iterating through an
interpreter, produces a slow loop for the entire duration of the most active
development, which is the opposite of the goal.

---

## 4. The compiler cost model

Inferred from the feature list, not measured. The gate G6 must replace this table with
measured numbers.

| Phase | Cost driver in Cairn | What is not there |
| --- | --- | --- |
| Lex and parse | linear in bytes, one token lookahead, mandatory delimiters | no macro expansion, no conditional compilation |
| Signature extraction | linear in declarations | no inference, no type aliases, no impls |
| Check | linear per function, small environments | no unification, no coherence, no fixpoint |
| Borrow and move | one statement of scope, one integer of depth | no lexical borrow region, no region inference |
| Codegen | one function at a time | no monomorphisation beyond builtin containers, no LTO, no LLVM by default |
| Incremental | content hash per function | no whole-crate unit, no metadata bloat |

The claim this model supports is that Cairn's compile time is roughly linear in source
size with a small constant, and that parallelism over modules and functions is
embarrassingly available. That is a structural claim. The numbers come later.

---

## 5. Soundness sketch

Not a formal proof. The argument for each claim, and where it is checked.

**Claim 1. No dangling reference.** Every reference is either program memory (depth 0,
never freed), region memory, or a temporary view.

- Program memory: literals and `const`. Never freed.
- Region memory: freed only when its region exits (5.3). Any value reachable from a
  binding with depth `j` points only at memory of depth `k <= j` (5.4, checked at
  every store, constructor, push, and return). A region at depth `k` is destroyed only
  when the innermost scope of depth `k` exits, at which point no binding of depth `>= k`
  is in scope.
- Views: cannot be bound, stored, or returned (5.5). Their lifetime is the call whose
  argument list created them, which is inside the statement that owns every place they
  refer to.

**Claim 2. No use after move.** A binding is moved exactly when an affine value is
bound from it, or passed by value, or consumed by `match`. State is per binding, joined
with "moved" at control flow merges. No place is ever partially moved (5.2), so there
is no state to track beyond the binding.

**Claim 3. No aliasing.** A `mut` argument is the unique access to its root for the
duration of a call, because one statement holds at most one `mut` per root (E0401) and
no view of that root may appear in the same call (E0402). All arguments are evaluated
before the call, so a read that produced a copy cannot be affected by the call.

**Claim 4. No undefined behaviour.** The language has no pointer arithmetic, no
uninitialised value, no `unsafe`, no FFI, no uninitialised padding read, no
out-of-range float to int conversion, and no wrapping arithmetic unless requested.
Every remaining runtime fault is a spec'd trap (Section 11) with a fixed exit code.

**Claim 5. No data races.** There is one thread.

The one place the sketch leans on an implementation detail is stack exhaustion. If the
implementation cannot detect it, the program can die from a signal, which is
observable non-determinism. `ROADMAP.md` makes detection a gate item rather than an
assumption.

---

## 6. What a model needs that humans do not

The design assumes the author is a generator with a repair loop. That changes what
"good" means in ways a language designed for humans would not.

- **One canonical form beats a convenient form.** Two spellings of one construct mean
  two token distributions to model and two parser paths to test. Cairn has one spelling
  per construct and a formatter with no options.
- **Annotations are cheaper than inference.** An annotation is tokens a model can
  produce. An inference failure is a diagnostic a model must interpret. Token
  production is the cheap side.
- **A closed world is a feature.** No macros, no build scripts, no plugins, no
  environment switches. The source is the program.
- **Errors need addresses, not prose.** Stable code, byte span, and one suggested fix.
  A code is greppable and citable. Prose is not.
- **Local reasoning must be enforced, not encouraged.** Every rule here is checkable
  inside one statement or one function. A model that has read the current function has
  read everything it needs.
- **Predictable failure is worth a fallback.** A trap with a fixed message at a fixed
  exit code lets a harness classify a failure without parsing output that the model
  might also have written.

The corresponding risk is that a language with one form and few constructs may simply
be *unpleasant enough* that a model produces worse code than it would in Rust, because
its training distribution is Rust. That is the central open question, and it is an
experiment, not an argument.

---

## 7. Open risks

Each risk has a gate in `ROADMAP.md` that can falsify it. The M1 host compiler exists
in `compiler/`, so the risks can now be measured. None has been tested yet.

1. **Authoring quality.** A model may write worse Cairn than Rust for lack of training
   data. Falsified by G9, an authoring benchmark across models, measuring first-attempt
   and after-repair success.
2. **Statement-scoped views are too restrictive.** Some real programs may need borrows
   across a block often enough that the workarounds dominate. Falsified by G9's
   corpus pass rate on programs that are natural in Rust.
3. **Checked arithmetic and bounds cost more than expected.** The 20 percent target in
   G7 may be optimistic for tight loops. Falsified or confirmed by G7, and mitigated by
   `wrapping` arithmetic and proven-in-range elision.
4. **Region memory growth in long loops.** Bulk free trades memory for speed. The
   per-iteration `region` pattern is the answer, but a model may not reach for it.
   Measured by G7's peak resident memory column, and by G9's frequency of the pattern.
5. **Sorted map iteration is a real cost.** Determinism is worth something, but a
   large map on a hot path may not be. Measured by G6 and G7.
6. **Cranelift cannot reach the target.** Mitigated structurally by the C emitter, which
   makes the worst case a compile time problem rather than an impossible one.
7. **No generics forces duplication.** Repeated concrete container code may inflate
   source size and compile time. Measured by G9's line count and G6's build time on
   generated programs.
8. **The self-hosted compiler is too slow to iterate with.** This is the risk that
   matters most, because it defeats the reason for self-hosting early. Measured at G6,
   and the response is a compiler or emitter change, never a language change made to
   chase a timing.
9. **Self-hosting pressure corrupts the design.** A young language plus a large program
   produces pressure to add features before the design is tested. The `B0xxx` fence and
   the rule that subset changes carry a date and a gate are the structural answer. The
   behavioural answer is that a missing feature is an argument for a workaround first
   and a language change second.

The design is falsifiable in a specific way, which is the most useful property a
language spec can have before an implementation exists. If G9 shows a model writes
Rust better than Cairn by a wide margin, this design loses, and the honest response is
to add a borrow region or closures and re-measure rather than to defend the thesis.
