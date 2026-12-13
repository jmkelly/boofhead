# Cairn M1 Implementation Decisions

This is the maintainer's record of where the M1 host compiler had to interpret,
correct, or choose. `SPEC.md` is normative and wins over this file. `CONTRACT.md`
holds the interfaces. This file holds the reasoning and the evidence.

Line numbers are from the M1 tree and can drift as the compiler is edited. Each
entry quotes a short snippet so the claim stays findable. Every entry names the
file that supports it.

The compiler is `compiler/cairn/`, the runtime is `compiler/cairn/runtime.py`,
and the tests are `compiler/tests/`.

## 1. Corrections to the spec and grammar

These are places where a document was internally inconsistent, or where an example
and the grammar disagreed. The example and the grammar were corrected together.
`compiler/README.md` lists the same corrections in shorter form.

### 1.1 Call argument modes were missing from the grammar

The examples write `call vec.push(mut v, x);` at `examples/scan.crn:31`. The original
`call_expr` production had no place for `mut` or `view`, so the example could not
parse.

- `SPEC.md:139` now says a call argument may carry a mode, and `SPEC.md:439` states
  the rule. `SPEC.md:209` and `grammar/cairn.ebnf:70` now derive
  `arg = mode? expr`.
- A `mut` marker is required when the parameter is `mut`. A marker on any other
  parameter is `E0101`. A `view` marker is allowed only on `view` or `[]T`
  parameters. A missing marker is the implicit conversion for `view` and `[]T`.
- `compiler/CONTRACT.md:169` records the same rule for builtin and user calls.
- The parser stores the marker as the dynamic attribute `arg_mode` at
  `compiler/cairn/parser.py:753`. The checker reads it at
  `compiler/cairn/checker.py:1880`. The formatter reads it at
  `compiler/cairn/fmt.py:164`.

### 1.2 The slice type is spelled `[]T`

The examples and the implementation write `[]i64`. The original grammar wrote
`[T]`.

- `SPEC.md:269` now lists `[]T`, `SPEC.md:791` gives its representation, and
  `grammar/cairn.ebnf:23` derives `"[" "]" type`.
- The parser accepts only `[]T` and reports a hint for the old spelling at
  `compiler/cairn/parser.py:297` (`slice types are written `[]T``).

### 1.3 `map.set` is a keyword member

`set` is a keyword (`SPEC.md` Section 2.4), so the original `call_expr` production
could not derive `map.set(...)`.

- `SPEC.md:139` states the exception and `grammar/cairn.ebnf:70` derives
  `IDENT "." ( IDENT | "set" )`.
- The parser accepts a keyword after `.` at `compiler/cairn/parser.py:104`
  (`expect_member`). It accepts any keyword, not only `set`. The checker then
  rejects an unknown member, for example `E0201` for `x.if`. This is slightly wider
  than the grammar, which admits only `set`, and is listed in Section 5.

### 1.4 Constants are lowercase in examples

`examples/scan.crn:6` used `const MASK: u32 = 0x0f;`. `SPEC.md:85` says a constant
has a lowercase first letter, and the checker enforces the case rule with `E0208`.
The example now reads `const mask: u32 = 0x0f;` and uses `mask` at
`examples/scan.crn:36`.

### 1.5 `Vec` and `Buf` headers are 24 bytes

`SPEC.md:787` listed 32 bytes, but the field list `{ data, len, cap }` is three
8-byte fields on a 64-bit target, which is 24. Appendix B (`SPEC.md:1205`) repeated
32. Both now say 24. The C runtime agrees: `compiler/cairn/runtime.py:32` defines
`cairn_vec` as `{ uint8_t *data; uint64_t len; uint64_t cap; }`, and `cairn_buf` is
the same shape. `str`, `Map`, and `[]T` stay at 16.

### 1.6 A retained container cannot grow inside a deeper region

`SPEC.md:398` described retained containers reused with `clear`, which keeps
capacity, but did not say what happens when the container is grown inside a
`region`.

`SPEC.md:399` now adds that growing it in a deeper `region` is `E0302`, because the
new data would live in that region while the outer header outlives it. The checker
implements this with the equal-depth rule for allocating builtins at
`compiler/cairn/checker.py:1846` and the `ALLOCATING_MUT` set at
`compiler/cairn/library.py:80`. `clear` is not allocating and stays legal.

Verified. A `Vec` declared outside a region and pushed inside it is rejected:

```
error[E0302] /tmp/retain.crn:7:23: a `mut` argument must live at the current depth
  7 |     call vec.push(mut v, 1);
```

Reserving capacity before the region does not help. `vec.push` is rejected whenever
the container is shallower than the current depth, whether or not it would actually
grow. This is narrower than the sentence at `SPEC.md:401` suggests, and is listed in
Section 5.

## 2. Implementation choices

### 2.1 Python host

`BOOTSTRAP.md:50` names Python as the host. `compiler/cairn/` is Python 3.14 with no
third party packages. `compiler/README.md` gives the reason: no build step, so the
whole compiler is the diff a reviewer reads. The host is throwaway. The C backend
and the corpus are the artifacts to keep.

### 2.2 C backend, one translation unit

`BOOTSTRAP.md:60` and `compiler/CONTRACT.md` scope M1 to the C emitter. The
implementation emits one C file for the whole program from `codegen.generate`
in `compiler/cairn/codegen.py`, not one file per module as `SPEC.md:1017`
describes.
The C runtime is the Python string `RUNTIME_C` in `compiler/cairn/runtime.py`, so the
compiler has no separate runtime source file to install.

`cairn build` writes the C to a temporary file and runs
`cc -std=gnu11 -O2 -fno-strict-aliasing -lm` (`compiler/cairn/driver.py:172`).
`CAIRN_KEEP_C=1` keeps the file. Two builds of `examples/sum.crn` produced byte
identical C in this session.

### 2.3 Annotations are mandatory

`SPEC.md` Section 4.5 requires a type on every `let`, parameter, and return. The
parser reports `E0105` for a `let` without one at `compiler/cairn/parser.py:396`.
Parameter and return types are required by the grammar itself.

### 2.4 One integer of depth

A `Binding` carries a single `depth` integer (`compiler/cairn/checker.py:57`), and
every expression records one in `self.depths` (`compiler/cairn/checker.py:351`).
Stores compare the two with `check_store_depth` (`compiler/cairn/checker.py:2425`).
There are no lifetime symbols or per-parameter depth variables.

The equal-depth rule for a `mut` argument is at
`compiler/cairn/checker.py:1913`: the argument's depth must equal the caller's
current depth. The contract at `compiler/CONTRACT.md:262` says this is for pointer
carrying values. The implementation applies it to every `mut` argument, including
scalars. A scalar `mut` argument to a user function inside a `region` is therefore
`E0302`, even though `i64` carries no pointer. `mem.swap` is exempt because it is
not in `ALLOCATING_MUT` and uses the explicit check at
`compiler/cairn/checker.py:2003`.

The comment at `compiler/cairn/checker.py:1846` and `compiler/README.md` give
the same tradeoff. The rule can reject a valid program, but
it keeps the one-integer model sound without per-parameter depth symbols.

### 2.5 A `mut` parameter requires a `mut` marker

At a call, `check_argument` at `compiler/cairn/checker.py:1881` requires the marker
for a `mut` parameter, rejects it elsewhere, and rejects a `view` marker unless the
parameter is `view` or `[]T`. The marker is also what makes the mutation visible in
the caller, as `SPEC.md:439` says.

### 2.6 Builtin type names are reserved

`compiler/cairn/library.py:61` reserves `File`, `OpenMode`, `IoErr`, `OsErr`,
`ParseErr`, and `Rng`. `compiler/cairn/library.py:66` also lists the builtin
containers `Vec`, `Buf`, `str`, `Map`, `Opt`, and `Res`. A user declaration with one
of those names is `E0204` at `compiler/cairn/checker.py:672`. `compiler/README.md`
names only the five containers, but `str` is in the same set. The case rule makes a
user type named `str` impossible anyway.

### 2.7 JSON diagnostics are implemented despite `B0004`

`BOOTSTRAP.md:132` lists `--format=json` and `cairn check --format` under `B0004`.
The corpus needs stable spans, so both are implemented in
`compiler/cairn/driver.py` (`cmd_check`). `B0004` exists in the code table at
`compiler/cairn/grammar.py:52` and is never emitted. `BOOTSTRAP.md:136` and
`compiler/CONTRACT.md` record the override. The flag is a host tool, not a
language feature.

JSON is one object per line on stdout, sorted by `(file, start, code)`
(`compiler/cairn/diag.py:103`). Text diagnostics go to stderr. The keys are
`code`, `severity`, `file`, `line`, `col`, `start`, `end`, `message`, `notes`, and
optional `fix`, matching `SPEC.md:15.2`.

### 2.8 `File` is a resource-bound type

`compiler/CONTRACT.md` says `File = i32`. In the type system it is an empty
nominal struct (`compiler/cairn/library.py:41`), mapped to `int32_t` only in C
(`compiler/cairn/codegen.py:225`). It is copy-shaped
(`compiler/cairn/checker.py:266`) but counts as containing a pointer
(`compiler/cairn/checker.py:298`), so its depth is the depth of the region that
opened it. Assigning a `File` opened in a region to an outer place is `E0302`.

The runtime registers every opened descriptor on the current region at
`compiler/cairn/runtime.py:1018` and closes the list at region exit. `io.close`
removes the descriptor from whichever region owns it
(`compiler/cairn/runtime.py:1030`), so a nested close does not become a double
close at region exit.

`File` is still a copyable value. Two copies of one descriptor can both be closed,
and a `File` can be used after its region closed it. The checker does not prevent
either. This is listed in Section 5.

### 2.9 `unit` is one byte in C

`SPEC.md` Appendix B says `unit` is zero bytes. Codegen emits
`typedef struct { uint8_t _pad; } cairn_unit;` at `compiler/cairn/codegen.py:125`.
The language has no size operator and no FFI, so the difference is not observable
through Cairn. A struct containing `unit` can have a different C layout than
Appendix B describes, but codegen and the runtime use the same C layout
consistently. `compiler/README.md` records the choice.

### 2.10 `os.args` excludes `argv[0]`

`compiler/cairn/runtime.py:1116` starts at `i = 1` and reserves `cairn_argc - 1`
entries. `corpus/runtime/args/main.crn` prints the last two arguments and expects
`alpha beta` from `args.json` `["alpha", "beta"]`.

### 2.11 `vec.take` past the end returns `None`

`cairn_vec_take` returns 0 when `idx >= v->len` (`compiler/cairn/runtime.py:384`)
instead of trapping. The library signature is `Opt[T]`
(`compiler/cairn/library.py:218`). `vec.remove` does trap through
`cairn_bounds`, so the two differ deliberately.

### 2.12 `--deny=nondet`

`compiler/cairn/driver.py:238` rejects a program that imports `os`, `time`, or
`rand`, or that calls `io.stdin_bytes`. The diagnostics use `B0002` with a zero span
at the root file, because there is no source construct to point at. `B0002` is also
the subset code for `math`, `time`, and `rand` (`BOOTSTRAP.md:130`). This is a reuse
of one code for two meanings, and `SPEC.md:15.3` says a code is never reused. The
message names the import or the call, so the diagnostic is still readable.
`corpus/runtime/nondet` exercises it.

### 2.13 Diagnostic spans

- `B0005` covers the whole call. `library._fail` raises without an argument index
  (`compiler/cairn/library.py:129`), so `check_builtin` uses `call.span`
  (`compiler/cairn/checker.py:1822`). `corpus/semantic/b0005_sort/expect.jsonl`
  records `start:142, end:153` for `sort.u64(a)`.
- `B0001` for a float literal is on the literal (`compiler/cairn/checker.py:1530`).
- `E0302` for a mut argument is on the argument, not the call
  (`compiler/cairn/checker.py:1916`).
- `E0301` and `E0302` for a store are on the stored expression
  (`compiler/cairn/checker.py:2427`).
- `E0205` for an unused import is on the `use` item.

### 2.14 Library and runtime shapes

- `Map` is a sorted dynamic array with binary search and `memmove` insert
  (`compiler/cairn/runtime.py:729`). Insert is O(n), iteration is ascending key
  order, as `SPEC.md:10.4` requires.
- `sort.by` is a bottom-up stable merge sort, taking the left run on
  `cmp <= 0` (`compiler/cairn/runtime.py:870`).
- `cairn_io_read_all` reads 8 KiB chunks and grows geometrically from 64 KiB
  (`compiler/cairn/runtime.py:1071`). `compiler/CONTRACT.md:461` explains why:
  reserving the exact length per read would hold `N*N/16384` bytes.
- The stack guard is 4000 live Cairn calls (`compiler/cairn/runtime.py:39`), and
  exhaustion is `T0005`.
- `str.sub` keeps the depth of its source argument, not the caller's depth
  (`compiler/cairn/checker.py:1867`), because the result points into the source.
- `for x in place` captures the data pointer and length before the loop
  (`compiler/cairn/codegen.py:1310`). Mutating the container in the body does not
  change the iteration, and is memory safe because old runs stay in the region
  until it exits.

### 2.15 Warnings are diagnostics

`W0001` and `W0002` are emitted through the same stream as errors
(`compiler/cairn/diag.py:88`). A `cairn check` with only warnings exits 0. An
acceptance corpus case must produce no diagnostics at all, warnings included
(`tools/corpus.py:146`).

A warning is neither an acceptance nor a rejection, so the corpus gained no second
expectation file. `expect.jsonl` keeps its role and its meaning widened. A case whose
expected codes are all warnings must exit 0, match the multiset exactly, and then run
like an acceptance case. A case with any error code stays a rejection and is not run.
The runner decides this from the codes it was already given (`expect_diagnostics` in
`tools/corpus.py`), and `record` writes the diagnostics, then continues to record
`stdout` and `exit` when none of them is an error.

Reusing `expect.jsonl` is what keeps `tools/coverage.py` honest without a second edit.
`recorded_codes` already reads that file, so a `W` code credits `diag.warning` with no
change to the coverage table. A new `expect_warnings.jsonl` would have needed a branch
in `run_case`, a branch in `record`, and a read in `recorded_codes`, and until the last
one landed `diag.warning` would still have been reported as a gap.

One correction came with it. `recorded_codes` used to mark any case with
`expect.jsonl` as a rejection, so a warning case would have been labelled `reject-only`
in the coverage report. It now marks a case as a rejection only when a recorded code is
not a warning, which is the same rule the runner uses (`tools/coverage.py`).

The three cases are `corpus/semantic/warn_unused_binding`, `corpus/semantic/warn_unused_const`,
and `corpus/semantic/warn_clean`. The first two list the warnings they expect and carry
a `_quiet_param`, `_quiet_local`, or `_quiet_const` that must stay silent. The exact
multiset is what asserts that silence, so a regression in the underscore guard fails
the case with an unexpected diagnostic rather than passing quietly. `warn_clean` has no
`expect.jsonl`, so it asserts that seven binding forms that look unused, including a
moved binding, a `mut` argument, an assigned-only binding, and a shadowed name, earn
nothing.

Warnings do not change `cairn check`'s exit code, so an example that gained one would
still pass `tools/gate2.py`. No example warns today. The corpus is where a stray
diagnostic is caught, and that is now true for warnings as well as errors.

### 2.16 A case carries more than its source and its stdout

`stdin`, `stderr`, `env.json`, and `cflags` were added to the case directory in M2.
Each file is optional, so every case recorded before M2 keeps its meaning and no
expectation changed.

- `stdin` is fed to the program and defaults to end of file. The runner used to
  inherit the parent's stdin, so a program that read it could block on a terminal.
- `stderr` is compared byte for byte when the file exists. It is what makes
  `io.eprint` and the trap messages observable.
- `env.json` adds variables to the run environment. `os.env` is otherwise a host
dependency, and a conformance case must not depend on the host.
- `cflags` adds C flags for `tools/strict.py`. It exists for one case, the stack
  exhaustion case, whose behaviour is an infinite recursion that `-Winfinite-recursion`
  rejects by design. A warning suppression is per case and named in the case, not a
  blanket flag on the gate.

The runner still inherits the host environment because `cairn run` invokes `cc` and
needs `PATH`. Only the variables a case names in `env.json` are guaranteed.

### 2.17 Emitted C is warning clean under strict flags

`tools/strict.py` builds every example and every accepting corpus case with
`-Wall -Wextra -Werror` and `-fsanitize=address,undefined`, then runs it and compares
the same recorded stdout, stderr, and exit code the corpus uses. It found two defects in
the emitted C that no example had reached.

- A binding the program never reads left an unused C local. A program with an unused
  `let`, which is only `W0001` and legal, did not build under `-Werror`. Codegen now
  emits `(void)vN;` after each let and each pattern binding
  (`compiler/cairn/codegen.py`, `emit_let` and `emit_pattern`).
- A struct temp filled field by field was read before every byte was written, and an
  empty struct literal has no bytes to write. `temp` now zeroes a temp it declares
  without an initializer (`compiler/cairn/codegen.py`, `temp`). The alternative, a zero
  C initializer, is invalid for an empty struct under `-Wexcess-initializers`.

Both are codegen only. No checker rule, depth rule, or view rule changed. The one flag
suppression is recorded per case in `cflags` (Section 2.16).

Leak detection is off in the strict run. A region is an arena that frees at exit, so a
program that never leaves its outer region leaks by design. Address and undefined
behaviour checking is what the sanitizer build is for.

### 2.18 The `test` family

`SPEC.md:10.2` names the six functions and nothing more, so the signatures are the
narrowest that fit the trap text. `test.assert` takes `(bool, str)` because the trap
must print a message. `test.eq_bytes` takes two `[]u8`, matching `mem.eq_bytes`.
`test.fail` takes the same single `str` as `os.trap`.

`SPEC.md:938` says `test.fail(msg)` is `os.trap(msg)` plus the test prefix. The prefix
is the cause slot, so the runtime prints `trap: T0004 test failed at file:l:c msg`
while `os.trap` prints `trap: T0004 explicit trap at file:l:c msg`
(`compiler/cairn/runtime.py:1227`). The message argument is unchanged. The corpus
pins the exit code and stdout, never the stderr text, because the harness on this
branch has no stderr channel.

The comparison helpers trap with file, line, and both values (`SPEC.md:1071`).
`test.eq_bytes` reports the two lengths rather than the bytes, since the bytes may be
long and are not printable.

The six implementations predate their cases. `library.py`, `codegen.py`, and `runtime.py`
gained them in the M1 baseline, so M2 added the corpus cases and this record, not the
builtins. Coverage counts constructs reached by the corpus, which is why they read as
uncovered with no cases behind them.

## 3. What a consumer can rely on

- The CLI and exit codes in `compiler/CONTRACT.md`: 0 success, 1 diagnostics,
  2 usage, 3 internal error. `cairn run` returns the program's exit code.
- Diagnostics are sorted by `(file, start, code)`. JSON goes to stdout, text to
  stderr. `code`, `file`, `start`, and `end` are stable per `SPEC.md:16.2`. The
  corpus compares exactly those fields and nothing else (`tools/corpus.py:74`).
- The library signatures in `compiler/CONTRACT.md` are normative for this
  compiler. There is no inference across statements.
- `cairn fmt` has one output. All eight examples are byte for byte canonical, and
  `cairn fmt --check` returns 0 on each of them.
- Traps print `trap: <CODE> <cause> at <file>:<line>:<col> <details>` and exit 101.
- Two builds of the same source produce the same C.

## 4. What a maintainer must not casually change

- The `arg_mode` attribute contract. The parser sets it, the formatter prints it,
  and the checker enforces it.
- The equal-depth rule for allocating builtins and the membership of
  `ALLOCATING_MUT` (`compiler/cairn/library.py:80`). Weakening it needs a
  soundness argument for region growth.
- `File` counting as pointer carrying (`compiler/cairn/checker.py:298`). It is what
  ties a descriptor to its region.
- The `str.sub` source-depth special case (`compiler/cairn/checker.py:1867`).
- The C ABI in `compiler/CONTRACT.md`: header layouts, runtime function names, the
  `cairn_unit` one-byte shape, and the trap signatures.
- The diagnostic sort order and the JSON key order.
- `B0xxx` codes and their spans. The corpus expectations pin them.
- The corpus format and its comparison rule. Changing it invalidates every
  recorded expectation.
- The geometric growth in `cairn_io_read_all`.
- `Map` key order and the stability of `sort.by`.

## 5. Known limitations

- Floats, float printing, `math`, `time`, and `rand` are excluded with `B0001` and
  `B0002` (`BOOTSTRAP.md:129`).
- `--emit=native`, `--opt`, and the incremental cache are excluded with `B0003`.
  There is no native backend.
- `sort.u64`, `sort.i64`, and `sort.str` are `B0005`
  (`compiler/cairn/library.py:183`).
- `B0004` is never emitted, even though JSON diagnostics exist.
- The retained-container rule is narrow. A container declared outside a region
  cannot be grown inside it, even when capacity was reserved before the region.
  Operations that do not store into the container, such as `clear`, `pop`,
  `remove`, `take`, `map.del`, and `sort.by`, are allowed at a shallower depth.
  `sort.by` still allocates a merge buffer in the current region, but it copies
  the result back into the Vec's own allocation (`compiler/cairn/runtime.py:927`).
- A `mut` argument to a user function must be at the current depth. Inside a
  region this rejects scalar `mut` arguments too, because a scalar binding has
  depth 0.
- `for x in place` copies one element per iteration. An affine element type is
  `E0412` (`compiler/cairn/checker.py:1249`), so affine containers need an index
  loop. Iterating a container while mutating it is allowed and sees a snapshot.
- `File` is copyable. Double close and use after close are possible. The runtime
  removes the descriptor on close, but it cannot tell two copies apart.
- `--deny=nondet` reuses `B0002` with a zero span.
- The parser accepts any keyword after `.`, not only `set`. The checker rejects
  the rest.
- `Map` insert is O(n) because the map is a sorted array.
- There is no incremental cache and no native backend.
- `unit` is one byte in C, so a struct containing it does not follow Appendix B
  layout.

## 6. Document debt observed

These were stale when this audit was written. They were corrected in the M1
handoff: the SPEC status line, the Section 3 `[]T` production, `vec.init`, one C
file per program, the CLI flags, the DESIGN status, and the 8.8k line count. The
list remains as a record of what the audit found.

- `SPEC.md:4` says `Status: normative draft, no compiler exists`. M1 exists.
- `SPEC.md:162` still derives `| "[" type "]"` in the Section 3 grammar block,
  while `SPEC.md:269` and `grammar/cairn.ebnf:23` say `[]T`.
- `SPEC.md:299` uses `vec.new()`, but the library has `vec.init()`
  (`compiler/CONTRACT.md`).
- `SPEC.md:1017` says the C emitter writes one C file per module. The
  implementation writes one C file per program.
- `SPEC.md:1049` does not list `--format=json`, `check --format`, or
  `fmt --check`, which `compiler/CONTRACT.md` defines.
- `DESIGN.md:362` says there is no implementation.
- `BOOTSTRAP.md:60` and `compiler/README.md:46` say 8.4k lines of Python. `wc -l`
  over `compiler/cairn/*.py` is 8755 lines as of this writing.

## 7. Verification

The gates are the evidence.

- `gates/G1.txt`: `python3 tools/speclint.py` and its selftest. The lint checks
  keyword tables, cited codes, example modules, canonical form, and the em dash
  rule.
- `gates/G2.txt`: the recorded G2 run. It builds the eight examples, runs the
  corpus, and reports `verdict: PASS`.
- `tools/corpus.py`: the corpus runner. It compares diagnostics by
  `(code, file, start, end)` and compares stdout and exit code exactly.
- `compiler/tests/`: the unit suite. `python3 -m unittest discover -s
  compiler/tests` ran 198 tests with `OK` in this session.
- `python3 tools/corpus.py` reported 78 cases, 78 passed, 0 failed in this
  session.
