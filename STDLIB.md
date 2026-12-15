# Boofhead library study

Status: study, not normative. `SPEC.md` wins where the two disagree. The Tier A batch
(`str.trim`, `str.lines`, `str.split`, `str.scan`, and `byte`) is in the language, A1
is measured, and A2's corpus cases exist. A3 and A4 have no gate records.

The consumer is a Boofhead author, human or model, who has to recall the library inside
one attempt. The maintainer inherits a scope rule and the evidence under it, not a longer
function table.

## 1. The question

What earns a place in a library that is compiler surface.

A library function and a language feature are close to the same purchase here. There are
no generics, so a reusable container is a builtin type with a checker rule, an ABI
struct, two backends, a layout, and a spec section. There is no package manager, so
nothing ships as a file. Every addition is permanent by Section 16.2, and the question is
which one earns that.

Time and money are not in the answer. Each function below is small. What it costs after
it lands is the part that does not expire: a spec row, a corpus case, a coverage row, and
a line in the manual a solver must read inside its attempt.

## 2. What exists

Fifteen builtin modules and 103 functions (`SPEC.md` Section 10.2), all of them C text
in `selfhost/runtime_text.bh` pasted into the one translation unit.
`compiler/CONTRACT.md` holds the signatures and `selfhost/library.bh` resolves a call
from a name table. That text holds 242 unique `boofhead_*` names, counted in
`runtime_text.bh` itself. Beyond the library functions the rest is core, which is
allocation, traps, checked arithmetic, and number text.

Adding a function is a row in that table and a function in that text. `SIMD.md` measured
such a change at 50 lines with no checker, parser, spec, or emitter change. That is the
cheapest tier here, and Section 4 prices the others by the step above it.

## 3. The measured demand

Two consumers were counted. The forty reference solutions in `eval/tasks/`, which are
3,967 lines, and the compiler's 24,810 source lines by the `tools/g6.py` count
(excluding the runtime and grammar texts and the probes), the figure `ROADMAP.md`
budgets.

Every reference solution reads all of stdin, splits text, and prints. What they call:

| Call | Uses | Call | Uses | Call | Uses |
| --- | --- | --- | --- | --- | --- |
| `io.print` | 143 | `buf.push_str` | 30 | `str.parse_i64` | 11 |
| `str.sub` | 103 | `vec.with_cap` | 29 | `map.init` | 11 |
| `buf.str` | 67 | `str.eq` | 28 | `map.keys` | 8 |
| `str.parse_u64` | 44 | `map.set` | 28 | `str.cmp` | 7 |
| `buf.push` | 41 | `buf.init` | 27 | `sort.by` | 7 |
| `io.stdin_bytes` | 40 | `map.get` | 22 | `sort.str` | 5 |
| `vec.push` | 37 | `buf.push_u64` | 14 | `buf.clear` | 4 |

Zero uses in forty programs: `str.find`, `str.hash`, `str.from_bytes`, `str.utf8_valid`,
all of `os`, `math`, `time`, `rand`, and `test`, and every `io` call except `print`,
`eprint`, and `stdin_bytes`. The tasks are stdin shaped, so the corpus and the compiler
carry the file and process paths.

The other half is what the authors wrote by hand.

| Helper | Programs | Bodies | Shape |
| --- | --- | --- | --- |
| `line_end` | 32 | 1 | scan from an index to a newline or the end |
| `field_end` | 11 | 2 | scan from an index to a space or a bound |
| `cmp` | 7 | 5 | task specific ordering |
| `parse_ints` | 5 | 2 | digits into a `Vec` |
| `is_digit` | 4 | 1 | byte class |
| `field_u64` | 4 | 1 | digits into a `u64` |
| `is_letter` | 3 | 3 | byte class |
| `trim_start`, `trim_end` | 2 each | 1 each | ASCII space trim |

`line_end` is the finding. Thirty two of forty reference solutions contain the same six
lines, and those six lines hash to one value across all thirty two. The eleven
`field_end` files are a subset of them, so the two shapes are 43 loops in 32 of 40
programs.

```boofhead
fn line_end(s: str, from: u64) -> u64 {
  let i: u64 = from;
  while i < s.len and s[i] != 10 {
    set i = i + 1;
  }
  ret i;
}
```

The library has a function for this job and forty programs call it zero times.
`str.find` returns `Opt[u64]`, so using it inside a `while i < s.len` loop needs a match
and a default, while the hand written loop returns the sentinel directly. The shape is
wrong, not the function.

The compiler is the second consumer and the largest program, and its calls are the same
small set (counted over `selfhost/` excluding `runtime_text.bh`, `grammar_text.bh`,
and the probes): `buf.push_str` 1,052, `str.eq` 976, `vec.push` 259, `vec.with_cap`
174, `buf.str` 155, `buf.init` 149, `map.get` 60, `map.set` 49, `os.spawn` 10. It also
writes small byte helpers of its own, the lexer's `is_digit` among them.

The third number is the delivery surface. `eval/manual.md` is 240 lines with a hard
budget, and its library table is 9 rows and 14 lines. The primed pilot solved 10 of 10 on
the first attempt at 17,384 tokens per task, against 43,116 on the unprimed attempts that
finished. The library's real budget is 14 lines of a 240 line document that has to be
read inside the attempt.

The A1 re-run on 2026-12-15 put the same ten tasks at three trials: 30 of 30 first
attempts, zero repairs, and 20,472 median tokens per solved task against 17,384. The new
calls replaced the line-splitting and trimming loops, no solver used `str.scan` or
`byte`, and the cost claim did not hold. `gates/G9-A1.txt` holds the record.

## 4. The scope

Four tiers, priced by what they cost after they land.

| Tier | What it is | Cost after it lands | Verdict |
| --- | --- | --- | --- |
| A | a function in an existing module | a spec row, a corpus case, a coverage row, a manual line | the ones with callers |
| B | a new builtin type | checker, codegen, ABI, both backends, layout, spec, ten corpus cases | no type today |
| C | a module written in Boofhead | a search path rule, a reserved namespace, whole program compile | no |
| D | package manager, registry, versions | the program stops being the author's source | no |

Tier A, in the order the evidence puts them.

| Function | Evidence | Note |
| --- | --- | --- |
| `str.scan(s: str, from: u64, end: u64, stop: u8) -> u64` | 43 loops in 32 of 40 programs | the first `stop` in `[from, end)`, else `end`; `line_end` passes `s.len`, `field_end` passes the field bound, and an `end` past `s.len` traps as any index does |
| `byte` module, `is_digit is_alpha is_alnum is_space is_upper is_lower to_lower to_upper hex_value` | 7 programs, 13 helpers; 12 in the compiler | a new module name and no new type |
| `str.trim(s: str) -> str` | 4 programs | space, tab, CR, LF, at both ends |
| `str.lines(s: str) -> Vec[str]` | 32 programs | the `str`s point into the input, so they keep its depth and nothing is copied |
| `str.split(s: str, sep: str) -> Vec[str]` | 11 programs | needs one spec sentence for an empty or overlapping separator |
| `str.parse_u64_radix(s: str, radix: u64) -> Res[u64, ParseErr]` | 2 programs | the most error prone hand written loop in the set |
| `os.listdir(path: str) -> Res[Vec[str], OsErr]` | landed | with `os.lstat` and `Stat`, `bench/rg`, `bench/fd`, and `bench/du` walk real trees |
| `os.listdir_kind(path: str) -> Res[Vec[DirEnt], OsErr]` | landed | exposes dirent kind from `readdir`; `bench/fd` falls back to `os.lstat` when kind is 0 unknown |
| `io.open` gains `Append` | no caller yet | the mode is a builtin enum, so this is a type change, not a table row |

Deferred with a rule. Each lands with a caller, and a caller is a program in `eval/`,
`examples/`, `selfhost/`, or `bench/`.

- `hash.u64`, `hash.bytes`, and `hash.mix` are what a program needs to key a `Map` by
  anything but an integer, a `str`, or a `bool`. It is the one addition whose output must
  be specified bit for bit, and no program has needed it.
- `math.round`, `math.pow`, `math.is_nan`, and `math.is_inf` are gaps in a module no task
  calls. `rand.range` and `rand.shuffle` need a specified unbiased draw, and no task
  calls `rand`.
- `Deque`, `Heap`, and `Bitset` are Tier B with no caller. A `Set` needs no type at all,
  because `Map[K, unit]` works and its keys iterate in order.

Rejected.

- Any hash ordered container. `Map` iteration order is contract, and hash order would
  make one program print differently across builds.
- `Reader` and `Writer` objects. Views last one statement, so a stream cannot hold a
  borrow, and forty of forty programs read to EOF.
- A Boofhead written standard library with a stdlib root. It needs a resolution rule and a
  namespace the user cannot use, because `E0204` makes leaf names unique across a program,
  and it puts source the author did not write into the program, which is the rejection
  already recorded for a package manager.
- Generics, closures, iterators, `?`, and format strings. They are the library's largest
  wishes and they are language changes, each rejected in `DESIGN.md` for a reasoning
  cost, which is not a cost that time buys down.

## 5. The case for

The demand is measured and the gap has a shape. Thirty two identical six line loops and a
`str.find` with zero calls is not a taste argument.

Tier A adds no language. No pass, no type, no diagnostic, no emitter change, and no ABI
change for `str.scan` and `str.trim`.

It attacks the number the project says it has to move. A helper four in five programs
write by hand is six lines of solver output in 32 of 40 tasks, plus the tokens spent
getting the bound right. A specified function replaces thirty two untested copies with
one tested one, and the hand written loop is where an off by one lives.

The compiler is the largest test in the language, and it writes both of these by hand. A
function it uses is exercised on every build of itself. The library is also the vehicle
the tasks already use, since `buf`, `str`, and `Map` carry every one of them, so one more
`str` call is a smaller change than any alternative shape.

## 6. The case against

With time removed, the surviving arguments are about what a function costs once it is
normative.

Permanence. Section 16.2 keeps an accepted program accepted. Every function has to work
forever, on every target, in both backends, and under `strict.py`. Time buys the first
version and nothing unbuilds it.

Attention is the budget that does not grow. The manual is 240 lines and the library table
is 14 of them, and the pilot's 10 of 10 came from a document a solver could finish
reading inside one attempt. Each new function is a line competing with the ten compile
errors that pilot needed.

Meeting the Rust names strengthens the wrong prior. A solver that sees `str.split`
predicts `iter()`, `chars()`, `to_owned`, and `&str`, and the manual already spends lines
on errors from that prior. A library that mirrors Rust raises the rate at which the model
writes Rust that does not compile.

The hand written loop is evidence. `while`, indexing, `str.sub`, and region depth are the
semantics the authoring gate measures. A library that removes every loop removes the
language from the evaluation, and the evaluation then measures the library.

Determinism is spec text. Any function that produces text or order needs a normative
definition, and the empty separator, the trailing newline, and the overlap rule are each
a paragraph. The stability of `sort.by` already cost one.

The fixpoint. Editing the runtime re-records the bootstrap and G5, and every measurement
after it. `SIMD.md` priced one such change at the release build, the cold corpus,
`strict.py` over every target, G7, and G8. That is a reason to land eight functions in one
change, not a reason to skip the ones with callers.

Tier B is where a budget argument goes wrong. A container is checker, codegen, ABI, the
native backend, layout, and spec, and the corpus grows by about ten cases. `Set` is the
proof that the test is whether the language can already express the shape.

Breadth fails in a way that looks like success. Every function passes its own corpus case
while the program that needed a different shape still writes the loop. `str.find` is
exactly that function today.

## 7. Gates

| Gate | Claim | Method |
| --- | --- | --- |
| A1 | the repeated loop leaves authoring | `str.scan` and the `byte` module landed, then the ten primed tasks re-ran at three trials. Measured 2026-12-15: 30/30 first attempt, 20,472 median tokens against the recorded 17,384, so the attempt half passed and the cost half did not hold |
| A2 | the surface stays tested | each new function has a `corpus/runtime/` case with exact stdout, G8's coverage stays complete, `strict.py` is clean, and the two backends agree byte for byte |
| A3 | the fixpoint and the loop budget hold | re-record `bootstrap/boofhead-c.c` and G5, and keep G6's source lines and self compile inside their budgets |
| A4 | a builtin type needs evidence | three or more programs in `eval/`, `examples/`, `selfhost/`, or `bench/` write the same container by hand, and the proposal names the checker, codegen, ABI, and asm sections it touches |

Sequence. A1 and A2 are one change, because a function without its case is untested. A3
is the same commit, since a runtime edit is part of the fixpoint. A4 has no schedule and
does not start without its three programs.

## 8. What it costs and changes

The landed batch added roughly 80 lines of C to the text the compiler already carries
as string data, two lines to the manual inside its budget, and one corpus directory
per function. The bootstrap was re-recorded once for the batch, not once per function. Compile time is
unchanged, because a library function is a table row and a runtime symbol the emitter
already links, and the front end never reads its body.

| Document | Edit |
| --- | --- |
| `SPEC.md` | 10.2 gains the rows and the `byte` module, 10.3 gains the scan and separator rules, and 10.6 loses whatever the tier rule now admits |
| `compiler/CONTRACT.md` | the signature table gains the rows and the runtime section gains the symbols |
| `eval/manual.md` | the library table gains the calls inside its 240 line budget, and the ten errors keep their lines |
| `ROADMAP.md` | M9's unscheduled list names the tier rule, and A1 is recorded beside the authoring record |
| `HANDOFF.md` | the open work names the batch as one item |
| `DESIGN.md` | the rejected table gains the Boofhead written standard library and its reason |

## 9. The open decision

Whether the library should meet Rust's names or keep Boofhead's. `str.scan` is a Boofhead
name with no Rust twin, and it is the one the data asks for. `str.lines` and `str.split`
are Rust names with Rust shapes, and the split rule they need is a spec paragraph Rust
does not pay because its split is lazy and Boofhead's cannot be. The question is whether
the second kind buys recall or buys drift. A1 is the instrument, because a task solved in
fewer tokens is a name that helped, and a compile error on a predicted method is a name
that did not.
