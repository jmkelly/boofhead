# Boofhead concurrency and async study

Status: study, not normative. `SPEC.md` wins where the two disagree. `pure`, `Frozen`,
`Task`, `par`, and `task` landed in M10 to M12 (Section 14 lists the edits). Channels,
`select`, and cancellation were refused by G20 and stay unscheduled.

Reworked after v1 landed. The costs in Section 9 are the ones in `gates/par.txt`, the
compile-time baseline in Section 10 is a dated v1 snapshot (`gates/G6.txt` is current), and the design now assumes what
v1 delivered: floats in every value position, `E0209` for `--deny=nondet`, a build cache
keyed by generated text, and a native backend that must cover every construct or refuse
it by name. Section 14 lists the exact edits this design makes to documents that are
already normative.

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
| Swift isolation regions | transfer safety for non-`Sendable` values | a control-flow sensitive diagnostic, conservative elsewhere, plus actor isolation ([se-0414](https://github.com/swiftlang/swift-evolution/blob/main/proposals/0414-region-based-isolation.md)) |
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

Boofhead already owns the pieces that make this easy, and it should spend them.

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

So Boofhead keeps determinism as the default and makes the other thing visible.

| Level | Source of variation | Construct | Rule |
| --- | --- | --- | --- |
| L0 | none | `par`, task trees, joined results | the only form `boofhead check` accepts without a marker |
| L1 | schedule, through I/O or a timeout | a task that imports `io`, `os`, `time`, or `rand` | allowed, named by the module the program already imports |
| L2 | the world | clock, arguments, environment | already fenced by `--deny=nondet` |

A program that stays at L0 produces the same bytes on one worker and on twenty four.
A program that reaches L1 is still race free, and its variation is confined to calls a
reader can grep for. The check is `--deny=nondet`, which rejects `io`, `os`, `time`, and
`rand` with `E0209` and a zero span on the root, naming the module or the call. The grep
is a compiler diagnostic.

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
already produce. Those three behaviours were checked against `boofhead-c` on the v1 tree, so
the claim is that a boundary needs no new kind of check, not that it needs no new code.
The native backend must cover all four constructs before M10 closes, because G7's rule
is that an uncovered construct exits 3 with a named reason: a backend that half
implements tasks refuses the rest and cannot pass the gate.

Chunk `j` covers `[lo + j*grain, min(lo + (j+1)*grain, hi))`. That partition is a
function of the source text alone, so the result vector has the same length and the same
contents for any worker count. The reduction is the caller's own sequential loop, which
is why no associativity claim is needed and no reduction order is invented. A float
reduction is therefore reproducible in the specified order, and a parallel one that needs
bitwise reproducibility has the same shape plus a fixed summation
([ReproBLAS](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2015/EECS-2015-229.html)). `f64` and `f32` are copy-shaped,
so `Frozen[Vec[f64]]` is expressible and the kernel reads the same bits the sequential
loop would.

```boofhead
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

- Output written by more than one task, in arrival order. M11 landed the requirement
  that the runtime formats one `io.print` or `io.eprint` call into one `boofhead_out`
  buffer and flushes it once; before that change each argument was its own `fwrite` and
  two tasks would interleave mid line. The corpus case for it is one line of expected
  stdout.
- Which task finishes first, when the program depends on it. `join_all` removes that
  dependency by construction.
- A deadline that fires or does not.

A trap does not vary. The lowest index rule picks one, so a failing task tree reports
the same code at the same span on every core count.

`--deny=nondet` rejects a program that imports `io`, `os`, `time`, or `rand` with
`E0209`, naming the module or the call at a zero span on the root. That list turns the L0
subset into a compiler check rather than a convention.

## 8. The runtime

One pool for the process, started lazily on the first `par` call with more than one
worker, sized from the CPU affinity mask. Work is distributed by one atomic chunk counter
and a mutex and condition around the job handoff, not a work-stealing deque; stealing
remains an unimplemented proposal for the overhead gate. `W=1` runs every task on the
calling thread, which is the debugging mode and the gate's reference. The size comes from
`--workers=N`, or from `BOOFHEAD_WORKERS` for a binary that is already built, so a gate can
vary it and a program cannot.

Region memory comes from one arena with a per-worker slab of 64 KiB. A task therefore
allocates at roughly the same cost as a call, and the arena is freed once, at region
exit. A `Frozen` value and every task stack point into that arena, and the join happens
before the free.

Both handoffs are the only ordering edges in the language, so the runtime makes each a
release and an acquire. On x86-64 that is a plain store and a plain load, because the
target already orders them; a weaker target would need the fence. A value handed to a
task carries every write made before the handoff, and a joined result carries every write
the task made. No weaker ordering is expressible, so the language needs no memory model
section beyond that paragraph.

The stack guard is the one code generation change, in both backends. It compares against
the current task limit rather than one process limit, which is a load from a thread-local
slot updated on every switch. The measured switch cost is in the table below.

Worker count is a runtime setting for program results: it never changes results or traps,
so one built binary runs at any count and a gate re-runs the same cached binary at one
worker and at eight. That is what makes G10 and G14 cheap enough to run on every change.
It is not entirely neutral for builds, though: the `--emit=asm` driver reads
`BOOFHEAD_WORKERS` for its assembly part count, which changes the emitted part text and
the native cache key. `SPEC.md` Section 12 therefore restricts the invariant to program
results and traps, and its environment row distinguishes program determinism from the
compiler-driver variables `BOOFHEAD_TMPDIR`, `TMPDIR`, `TEMP`, `TMP`, `OS`,
`BOOFHEAD_CACHE`, `CC`, `BOOFHEAD_KEEP_C`, `BOOFHEAD_ASM_PARTS`, and `BOOFHEAD_WORKERS`.

## 9. Measured costs

Measured on 2026-12-13 on Linux, a shared 24-thread Xeon E5-2697 v2, pinned to eight CPUs,
at load average 2.5 rising to 2.9, by `python3 tools/parcost.py --record`, whose output is
`gates/par.txt`. Median of nine runs, or best of nine for the throughput rows. A busy box
inflates every row that involves a wake, so read them as upper bounds.

| Measure | Value | Limiter |
| --- | --- | --- |
| `pthread_create` and join | 37 us | kernel thread setup |
| parallel region, workers asleep | 8.9 us | futex wake and scheduling latency |
| dispatch, per chunk, awake | 39 ns | one atomic claim |
| Rayon `join`, for comparison | 15 ns | literature |
| task switch, hand written | 21 ns | six registers and `rsp` |
| `swapcontext`, one switch | 0.86 us | two signal mask syscalls |
| region allocation, shared bump | 10.6 ns alone, 24 ns at eight threads | one contended atomic add |
| region allocation, 64 KiB slab | 2.7 ns per thread | no atomic |
| compute kernel, 8 chunks | 6.9x | 86 percent of eight cores |
| memory bound sum, 8 chunks | 4.9x | 13 GiB/s on one core |
| eight writers on one cache line | 2.0x slower | false sharing |

Two rows were re-measured for this revision. The earlier 11 ns and 0.43 us for the two
switch costs did not appear in any recorded run, and the table now quotes
`gates/par.txt`, which a reader can re-derive with `python3 tools/parcost.py --record`.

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
size. The v1 baseline, measured before M10 and kept as that era's record, is 0.95s for
the native self-compile, 0.15s for the front end, 1.20s for the loop, and 19,741 lines
against a 25k budget, all four budgets met. `gates/G6.txt` is the current record. G13
re-records G6 after each milestone and fails on a regression rather than asserting there
is none.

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

Each gate is a script or a recorded run that lands with the milestone it judges, never after it. G10 to G13 are the design's own; G14 to G19 close the gaps
that v1's two backends, its artifact cache, and its trap contract opened, because a design written before v1 does not get to assume them. G20 decides whether the design earns its place.

| Gate | Claim | Method |
| --- | --- | --- |
| G10 | `par` is deterministic | every parallel corpus case at 1, 2, 3, 5, and 8 workers, comparing stdout, exit, and trap bytes |
| G11 | isolation is total | a rejected-program corpus with one case per `E06xx` code, and no case that compiles and shares a mutable location |
| G12 | the overhead is payable | eight Boofhead kernels in `bench/par`, each beside a `clang -O2` OpenMP twin of the same algorithm, median within 20 percent, limiter named |
| G13 | the loop budget holds | re-record G6 after each milestone; a regression fails rather than being reported |
| G14 | the sequential path is untouched | the whole v1 corpus, the nine examples, and G6 at one worker, compared byte for byte against the v1 records |
| G15 | the native backend covers it | `tools/g7.py --require-all` over the parallel corpus, and every uncovered construct exits 3 with a named reason |
| G16 | the stack guard is per task | one case per worker count where a task recurses past its limit: T0005, the same span and stderr bytes, exit 101, no torn output |
| G17 | `Frozen` has no write path | a rejected-program corpus for index, field, `mut` argument, view, `mem.fill`, `mem.copy`, and a `Vec` inside; none compiles |
| G18 | chunk bounds are a source function | unaligned ranges, a grain larger than the range, an empty range, an odd grain, and a zero grain rejected; each result equals a sequential reference at every worker count |
| G19 | the handoff orders memory | 10,000 joined handoffs where a task writes moved storage and the parent reads it after the join, at every worker count; `x86-64` TSO is recorded as the reason plain stores suffice, and a weaker target needs the fence |
| G20 | authoring cost does not regress | twelve L0 `par` tasks under the M8 protocol, three trials, race freedom as a pass condition, accepted if the first-attempt rate is within ten points of the sequential rate |

Results at M12. G10 and G18 are recorded in `gates/G10.txt` and `gates/G18.txt`; G13 and G14
in `gates/G13.txt` and `gates/G14.txt`; G15 in `gates/G15.txt`, a hand run over 4 corpus cases
and 7 hand programs before the morning batch re-recorded it with
`tools/g7.py --require-all --self-host`; G16 and G19 in `gates/G16.txt` and
`gates/G19.txt`; G17 stays rejected by every write path case. The G12 record in `gates/G12.txt` shows all eight
kernels within 20 percent of their OpenMP twins, ratios 1.017 to 1.107. The G20 record in `gates/G20.txt` refuses the design: zero race violations across
36 built and final runs, but only 31 of 36 first attempts (86.1%) passed, 13.9 points under sequential A1's 30 of 30 (100%) and past the ten-point allowance; M12 closes on that refusal.

G14 is the one that reads as a formality and is not. The runtime, the per-task stack guard, and the two-backend emitter all touch code every program already runs, so
the v1 corpus at one worker is the only evidence a sequential program pays nothing for a feature it does not use. G19 carries the same spirit: the handoff is a plain store and
the join a plain load, correct because `x86-64` orders stores before loads, and a gate that pins that reasoning is worth more than a fence added to feel safe.

Sequence. M10 is `pure`, `Frozen`, and `par`, which is multicore with no task machinery; G10, G11, G13, G14, G15, G17, and G18 are its gates. M11 is `task.spawn` and `join_all`,
which adds async without a keyword; G16 and G19 join it. M12 landed suspending `io`, `io.read_deadline`, and `--deny=nondet` rejecting `io`; G12 passed and G20 refused the design.
Channels, `select`, and cancellation stay unscheduled until a gate shows a need.

## 13. Rejected and deferred

| Option | Why not |
| --- | --- |
| Capabilities on every reference | the annotation and alias analysis a model cannot afford, for sharing this design does not need |
| Region effect clauses and disjointness proofs | the DPJ annotation language, and a noninterference check per pair of tasks |
| `Send` and `Sync` bounds | trait resolution Boofhead does not have, plus inference over captured state |
| `async` and `await` | a second dialect, colouring, and a borrow across a suspension that this language has no way to express |
| A shared concurrent map behind a mutex | an atomic and lock surface, and a mutable location two tasks can reach |
| Detached tasks | a leak the region rule removes for free |
| Cancellation by dropping a task | a half written operation, and a result that depends on timing |
| `select` | arrival order becomes observable, which is L1 without a marker |
| Session-typed channels | a protocol type per endpoint and a deadlock prover, for an order the task tree already fixes |
| Parallel floating point reduction | reassociation changes the bits, and the specified order is the sequential loop |
| A dynamic race detector | a race that runs is a race that shipped |

G20 closed M12 with a refusal: its twelve L0 tasks saw zero race violations across all 36 built and final runs, but 31 of 36
first attempts passed (86.1%), a 13.9-point gap below sequential A1's 30 of 30 (100%) against the ten-point allowance; channels, `select`, and cancellation remain unscheduled.

## 14. What this changes in the normative documents

Every row below landed with M10 to M12, in the same change as the code. G20 then
refused channels, `select`, and cancellation, which stay unscheduled.

| Document | Edit |
| --- | --- |
| `SPEC.md` 2.4 | `pure` joins the keyword set, twenty six to twenty seven; `tools/speclint.py` and the grammar table move with it |
| `SPEC.md` 4 | `Frozen[T]` and `Task[T]` join the builtin type names, and `Task` counts as pointer carrying for depth |
| `SPEC.md` 10.2 | the library table gains `par.map`, `par.update`, `par.chunks`, `task.spawn`, `task.join`, `task.join_all`, and `mem.freeze` |
| `SPEC.md` 11 | the T0005 row names the task's stack limit rather than the process's |
| `SPEC.md` 12 | the threads-absent row becomes the L0 and L1 rule, and the environment row gains `BOOFHEAD_WORKERS` with the note that the count cannot change output |
| `SPEC.md` 15 | `E0604`, `E0605`, and `E0606` join the code table |
| `ROADMAP.md` | M10 to M12 and G10 to G20 join the milestone list when M9 closes |

Two of those rows deserve the reader's suspicion. The keyword count is a number the
compiler's own table, `boofhead grammar`, `SPEC.md`, `README.md`, and `tools/speclint.py`
all quote, so `pure` is not a free keyword however small it looks.
And a gate that varies the worker count is honest only if the environment row says the
count cannot change output, which is the same claim G10 tests from the other side.
