# Cairn concurrency and async study

Status: study, not normative. `SPEC.md` wins where the two disagree. This file proposes
one keyword, two builtin type names, two library modules, and a gate for each
load-bearing claim. Nothing here is scheduled until its gate exists.

## 1. The question

Two requirements, one constraint.

1. Use every core, and stay fast enough that the parallelism pays for itself.
2. Do asynchronous work without a second dialect of the language.
3. Prove the absence of races and leaks at compile time, and keep the proof cheap.

The third is binding. A language model authors the program and pays a tool call per
compile, so an analysis that is quadratic, whole-program, or inference-shaped is out.
`DESIGN.md` already rejects borrow checking, region inference, and traits on that
ground. A concurrency analysis earns its place only if it is local, annotatable, and
O(source). A benchmark of model-written OpenMP and MPI scores race freedom as an axis
of its own, beside correctness and speedup, because a race is a common failure of
generated parallel code that compiles and passes small tests
([PCEBench](https://swapp.cs.iastate.edu/files/inline-files/Cehn%20et%20al-IPDPS-2025-PCEBench_A_Multi-Dimensional_Benchmark_for_Evaluating_Large_Language_Models_in_Parallel_Code_Generation.pdf)).

## 2. What the prior art costs

Seven mechanisms, each with what it proves and what it makes the author pay for.

| Mechanism | Proves | Author and compiler cost |
| --- | --- | --- |
| Pony reference capabilities | data race freedom, no runtime check | six capabilities on every reference, an alias and consume analysis, viewpoint adaptation ([Pony](https://www.ponylang.io/media/papers/codesigning.pdf)) |
| DPJ region effects | determinism for fork-join | region path lists, region parameters on classes and methods, an effect summary per method, disjointness constraints, pairwise noninterference ([DPJ](https://dpj.cs.illinois.edu/DPJ/Download_files/DPJTutorial.html)) |
| Rust `Send` and `Sync` | a structural property of a type | inference over captured state, bounds written by the author, cascade errors, an approximation across `await` ([async book](https://rust-lang.github.io/async-book/07_workarounds/03_send_approximation.html)) |
| Swift isolation regions | transfer safety for non-`Sendable` values | a control-flow sensitive diagnostic, conservative elsewhere, plus actor isolation ([se-0414](https://github.com/swiftlang/swift-evolution/tree/main/proposals)) |
| Actors | heap isolation | no deadlock proof, and per-pair causal order still leaves the order between different pairs free, so a result can depend on the schedule ([Pony](https://www.ponylang.io/faq/runtime/)) |
| Go goroutines | nothing | one primitive, no colouring, races are the documented cost |
| OpenMP, Rayon, Cilk | throughput | a closure captures what it likes, so nothing is proved; Cilk reducers recover determinism when the operator is associative ([reducers](http://www.fftw.org/~athena/papers/hyper.pdf)) |

The stackless-`async` column is worth naming separately because it is the mainstream
answer. A function either suspends or it does not, the property infects every caller,
and the two dialects duplicate the library ([function colouring](https://journal.stuffwithstuff.com/2015/02/01/what-color-is-your-function/)).
Rust then has to approximate whether a value is held across a suspension, which is the
`Send` bound on a future, and cancellation becomes a drop that can abandon a half
written operation ([cancel safety](https://rfd.shared.oxide.computer/rfd/0400)). A
synchronous mutex guard held across a suspension is a lint, not an error.

Cairn already owns the pieces that make this easy, and it should spend them.

- A binding has an integer depth, so lifetime is one comparison.
- A view lasts one statement, so no reference survives a call.
- Containers are affine, so a move is exclusive.
- There is no interior mutability, no `unsafe`, and no reference type in any value, so
  a value graph is a tree.
- There are no closures, so a function value captures nothing.

## 3. The premise to attack

`DESIGN.md` rejects threads because interleaving makes a failure unreproducible. Half
of that is true.

Nondeterminism has two sources. Shared mutable memory with no order between the
accesses makes both the failure and the correct result depend on the schedule.
Unordered communication does the same for the result. A fixed partition of immutable
input does neither. Give a fork-join program a partition written in the source and a
deterministic join order, and the answer is a function of the input alone, which is what
DPJ proved and what a Cilk reducer relies on ([deterministic by default](https://www.usenix.org/legacy/event/hotpar09/tech/full_papers/bocchino/bocchino_html/)). The cores are not the problem. Unmarked
sharing is.

So Cairn keeps determinism as the default and makes the other thing visible.

| Level | Source of variation | Construct | Rule |
| --- | --- | --- | --- |
| L0 | none | `par`, task trees, joined results | the only form `cairn check` accepts without a marker |
| L1 | schedule, through I/O or a timeout | a task that imports `io`, `os`, `time`, or `rand` | allowed, named by the module the program already imports |
| L2 | the world | clock, arguments, environment | already fenced by `--deny=nondet` |

A program that stays at L0 produces the same bytes on one worker and on twenty four.
A program that reaches L1 is still race free, and its variation is confined to calls a
reader can grep for.

## 4. Isolation, by construction

A task is a call that runs somewhere else. Four things can cross into one.

| Crossing | Type shape | Why it is safe |
| --- | --- | --- |
| move | any affine `T` | the source binding is moved, so exactly one task owns it (E0410) |
| copy | any copy-shaped `T` | no two copies name one mutable location, because no value contains a reference |
| freeze | `Frozen[T]` | the data is immutable by type, so any number of tasks may read it |
| return | `T` at the caller's depth | the join is a call, so the existing escape rule applies unchanged |

The theorem follows in one line. No location reachable from two live tasks is mutable,
because a mutable location is reachable only through an owned value and an owned value
has one owner. Therefore no data race, no lost update, and no torn read is expressible,
not merely undetected. Three of the rules already exist (move, copy, escape), one is
new (`Frozen` is immutable), and each is checked inside one statement.

Three consequences are worth stating because they remove whole features.

- No lock, mutex, atomic, or concurrent container appears in source, and none is added.
- No `Send`, `Sync`, `'static`, or lifetime bound is needed, because no reference type
  exists to carry one.
- No task can outlive its region, because a region exit joins the tasks started in it
  ([structured concurrency](https://vorpus.org/blog/notes-on-structured-concurrency-or-go-statement-considered-harmful/)).
  A `Task[T]` counts as pointer carrying for depth, exactly as `File` does, so the handle
  cannot escape the region either.

## 5. Multicore

The whole surface is one keyword, two builtin type names, one call in `mem`, three in
`par`, and three in `task`. There is no new statement, no new expression form, and no
closure.

```
pure                          a function modifier
Frozen[T]                     a copy-shaped, immutable, indexable handle
k: fn(C, u64, T) -> U pure    what `par.map` and `par.update` call
k: fn(C, u64, u64) -> U pure  what `par.chunks` calls
par.map(ctx, src, grain, k)   -> Vec[U]   map a view to values
par.update(ctx, mut v, grain, k) -> unit  map a vector in place
par.chunks(ctx, lo, hi, grain, k) -> Vec[U]  one result per chunk
mem.freeze(v)                 -> Frozen[T] consume a container into a readable handle
```

`k` is a function value whose parameters are copy-shaped values, so it captures nothing.
`ctx` is the per-call context, itself copy-shaped. `mem.freeze` admits a container whose
element type is copy-shaped, because an affine element could not be read out of an
immutable handle without a copy. `pure` is checked locally. Each call in a `pure` body
must name another `pure` function or a builtin on the pure list, and a `pure` body may
not call through a function value (E0605). Recursion needs no fixpoint because the
declaration is the answer.

Three diagnostics are all the boundary needs, and none of them is about sharing.
E0604 is a kernel that is not `pure`, E0605 is an indirect call in a `pure` body, and
E0606 is `mem.freeze` on an affine element. A `mut` argument at a task boundary is
E0101, an escape is E0301 or E0302, and a second join is E0410, which the existing rules
already produce. Those three behaviours were checked against `cairn-c` on 2026-12-13, so
the claim is that a boundary needs no new kind of check, not that it needs no new code.

Chunk `j` covers `[lo + j*grain, min(lo + (j+1)*grain, hi))`. That partition is a
function of the source text alone, so the result vector has the same length and the same
contents for any worker count. The reduction is the caller's own sequential loop, which
is why no associativity claim is needed and no reduction order is invented. A float
reduction is therefore reproducible in the specified order, and a parallel one that needs
bitwise reproducibility has the same shape plus a fixed summation ([ReproBLAS](http://bebop.cs.berkeley.edu/reproblas/)).

```cairn
use par;
use vec;

fn chunk_sum(t: Frozen[Vec[i64]], lo: u64, hi: u64) -> i64 pure {
  let s: i64 = 0;
  let i: u64 = lo;
  while i < hi {
    set s = s + t[i];
    set i = i + 1;
  }
  ret s;
}

fn main() -> i32 {
  let n: u64 = 1048576;
  let v: Vec[i64] = vec.with_cap(n);
  let i: u64 = 0;
  while i < n {
    call vec.push(mut v, i as i64);
    set i = i + 1;
  }
  let table: Frozen[Vec[i64]] = mem.freeze(v);
  let parts: Vec[i64] = par.chunks(table, 0, table.len, 65536, chunk_sum);
  let total: i64 = 0;
  let j: u64 = 0;
  while j < parts.len {
    set total = total + parts[j];
    set j = j + 1;
  }
  ret total as i32;
}
```

`mem.freeze` consumes its argument, so the type of a value is fixed at its binding and
there is no thaw. It takes a whole binding, because a field cannot be moved out (E0411).
A kernel that needs the elements around it, and not just its own element, reads them
through a `Frozen` in `ctx`. A kernel that needs to write other positions is
not a `par` kernel and belongs in a task.

A trap inside a chunk is recorded with its chunk index, the group finishes, and the
lowest recorded index is reported. A failing parallel program therefore fails the same
way on every core count, with the same code and the same span. That rule costs one
comparison in the runtime and is the difference between a deterministic language and a
deterministic language except when it fails.

A kernel is `pure`, so it cannot start a task or call `par`. Divide and conquer is a
recursive task that spawns its two halves and joins them, which is the next section's
tier and keeps one meaning for each construct.

## 6. Async

`task.spawn(f, arg) -> Task[U]` starts `f(arg)` on another task. `task.join(t) -> U`
waits for one and gives its result, consuming the handle so a second join is E0410.
`task.join_all(ts) -> Vec[U]` consumes a vector of handles, joins it in index order, and
returns the results in the same order, which is the deterministic gather. There is no
`async`, no `await`, no `Future`, and no function colour.

Suspension is a property of a call that does I/O, not of the function that contains it.
The runtime parks the whole task stack when `io.read` would block and resumes it when
the descriptor is ready, so no function above the call needs a marker, no state machine
is generated, and the synchronous and asynchronous library are the same library.

The borrow problem that dominates stackless `async` is vacuous here, and the reason is
already in the specification. A view lasts one statement and cannot be stored or
returned, so the only pointers a suspended frame holds are into its own stack, its own
region, or immutable memory. Nothing can be mutated by another task while it is parked.
There is no guard type to hold across a suspension because there is no guard type.

The trade is memory, and it is the honest cost of the choice. A fixed 16 KiB stack per
live task is 16 MiB for a thousand suspended tasks, and a stack that overruns traps
T0005 rather than growing, because a `view` into a frame makes a moving stack unsafe.
A state machine pays instead in code per function, a colour on every caller, and a bound
at every call.

Three features are absent on purpose.

- Deadlock. It cannot be written. A handle exists only after its task starts, so every
  wait edge points forward in spawn order, and a cycle would need a handle to a task
  that had not been started when its holder began.
- Cancellation. A group joins, so an abandoned task cannot exist and a half written
  operation cannot be dropped mid flight. `ret`, `break`, and `cont` leave through the
  region, which joins first.
- `select`. One task per descriptor, and a region batch bounds the concurrency. Racing
  several channels is the only thing `select` buys, and it is the construct that makes
  arrival order observable.

A deadline is the one place the schedule changes which branch a program takes.
`io.read_deadline` returns `Res[Buf, IoErr]` with a `Timeout` kind, so the nondeterminism
is a value the caller must handle, not an interleaving the checker cannot see.

## 7. Nondeterminism, explicitly

Three things vary at L1, and each is reachable only through a module a program must
import.

- Output written by more than one task, in arrival order. The runtime must format one
  `io.print` call into one buffer and write it once, because today each argument is its
  own `fwrite` and two tasks would interleave mid line. That is one runtime change this
  design needs, and the corpus case for it is one line of expected stdout.
- Which task finishes first, when the program depends on it. `join_all` removes that
  dependency by construction.
- A deadline that fires or does not.

A trap does not vary. The lowest index rule picks one, so a failing task tree reports
the same code at the same span on every core count.

`--deny=nondet` already rejects a program that imports `os`, `time`, or `rand`. Adding
`io` to that list is the one flag change this design needs, and it turns the L0 subset
into a compiler check rather than a convention.

## 8. The runtime

One pool for the process, sized from the CPU affinity mask, with a work-stealing deque per
worker. `W=1` runs every task on the calling thread, which is the debugging mode and the
gate's reference. The size comes from `--workers=N`, or from `CAIRN_WORKERS` for a
binary that is already built, so a gate can vary it and a program cannot.

Region memory comes from one arena with a per-worker slab of 64 KiB. A task therefore
allocates at roughly the same cost as a call, and the arena is freed once, at region
exit. A `Frozen` value and every task stack point into that arena, and the join happens
before the free.

Both handoffs are the only ordering edges in the language, so the runtime makes each a
release and an acquire. A value handed to a task carries every write made before the
handoff, and a joined result carries every write the task made. No weaker ordering is
expressible, so the language needs no memory model section beyond that sentence.

The stack guard is the one code generation change. It compares against the current task
limit rather than one process limit, which is a load from a thread-local slot updated on
every switch. The measured switch cost is in the table below.

## 9. Measured costs

Measured on 2026-12-13 on a shared 24-thread Xeon E5-2697 v2 at load average 2.9,
pinned to eight distinct physical cores, by `python3 tools/parcost.py --record`, whose
output is `gates/par.txt`. Median of nine runs, or best of nine for the throughput
rows. A busy box inflates every row that involves a wake, so read them as upper bounds.

| Measure | Value | Limiter |
| --- | --- | --- |
| `pthread_create` and join | 37 us | kernel thread setup |
| parallel region, workers asleep | 8.9 us | futex wake and scheduling latency |
| dispatch, per chunk, awake | 39 ns | one atomic claim |
| Rayon `join`, for comparison | 15 ns | literature |
| task switch, hand written | 11 ns | six registers and `rsp` |
| `swapcontext`, one switch | 0.43 us | two signal mask syscalls |
| region allocation, shared bump | 10.6 ns alone, 24 ns at eight threads | one contended atomic add |
| region allocation, 64 KiB slab | 2.7 ns per thread | no atomic |
| compute kernel, 8 chunks | 6.9x | 86 percent of eight cores |
| memory bound sum, 8 chunks | 4.9x | 13 GiB/s on one core |
| eight writers on one cache line | 2.0x slower | false sharing |

Three of these set rules. The region cost says a `par` call needs about a millisecond
of work to keep the wake under one percent. The dispatch cost says a chunk below about
four microseconds buys less than it costs. The line row says chunk and result
boundaries are padded to 64 bytes, because two chunks that share a line serialize
whatever the partition says.

## 10. Compile time

Nothing here adds a pass. `pure` is one bit per function, read at each call in a body
that is already being checked. `Frozen` and `Task` add one line each to the type table,
and `par` and `task` add builtin signatures resolved the way `vec.push` is. The phases
in `SPEC.md` Section 13.1 are unchanged, so the self-compile stays a function of source
size. G13 re-records G6 to prove it rather than assert it.

## 11. What this costs

- No shared mutable state at all. A work queue written in source, a shared counter, and
  a concurrent map are all inexpressible. The replacements are a partition, a moved
  value, or a task that owns the state and returns it.
- Coarse lifetime. Task memory lives until the region exits, so a long loop must batch
  its tasks into a `region`.
- No cancellation and no `select` in this version.
- `pure` excludes printing, so a kernel reports through its return value.
- A kernel cannot capture, so its context is an explicit parameter, which matches the
  existing rule for function values.

## 12. Gates and sequence

| Gate | Claim | Method |
| --- | --- | --- |
| G10 | `par` is deterministic | run every parallel corpus case at 1, 2, 3, 5, and 8 workers and compare stdout, exit, and trap bytes |
| G11 | isolation is total | a rejected-program corpus with one case per `E06xx` code, and no case that compiles and shares a mutable location |
| G12 | the overhead is payable | `bench/par` against `clang -O2` OpenMP on eight kernels, median within 20 percent, limiter named |
| G13 | the loop budget holds | re-record G6 after `pure`, `Frozen`, and the indexable type land |

Sequence. M10 is `pure`, `Frozen`, and `par`, which is multicore with no task machinery.
M11 is `task.spawn` and `join_all`, which adds async without a keyword. M12 is the
runtime's suspending `io`. Channels, `select`, and cancellation stay unscheduled until a
gate shows a program the current surface cannot express.

## 13. Rejected and deferred

| Option | Why not |
| --- | --- |
| Capabilities on every reference | the annotation and alias analysis a model cannot afford, for sharing this design does not need |
| Region effect clauses and disjointness proofs | the DPJ annotation language, and a noninterference check per pair of tasks |
| `Send` and `Sync` bounds | trait resolution Cairn does not have, plus inference over captured state |
| `async` and `await` | a second dialect, colouring, and a borrow across a suspension that this language has no way to express |
| A shared concurrent map behind a mutex | an atomic and lock surface, and a mutable location two tasks can reach |
| Detached tasks | a leak the region rule removes for free |
| Cancellation by dropping a task | a half written operation, and a result that depends on timing |
| `select` | arrival order becomes observable, which is L1 without a marker |
| Session-typed channels | a protocol type per endpoint and a deadlock prover, for an order the task tree already fixes |
| Parallel floating point reduction | reassociation changes the bits, and the specified order is the sequential loop |
| A dynamic race detector | a race that runs is a race that shipped |
