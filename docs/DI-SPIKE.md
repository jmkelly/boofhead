# Capability injection spike report

Branch `spike/capability-injection`. This report covers the capability injection
language features, their promotion to the default language rule, and the self-host
compiler migration. The capability rules are always checked; there is no opt-in flag.

## Syntax and semantics implemented

### Parameter modes in function-pointer types

Function-pointer types now accept `view` and `mut` before each parameter type:

```boofhead
struct ClockState { base: u64, ticks: u64 }
fn read_now(s: view ClockState) -> u64 { ret s.base; }
fn bump(s: mut ClockState) -> u64 { set s.ticks = s.ticks + 1; ret s.base + s.ticks; }

let now: fn(view ClockState) -> u64 = read_now;
let tick: fn(mut ClockState) -> u64 = bump;
```

The parser stores the mode in the low bits of the fn-pointer parameter type node.
The checker wraps the resolved parameter type in the existing `ty_view` record, so
`fn(view T) -> U` and `fn(mut T) -> U` intern to the same type ids that `fnptr_of`
already produced for functions declared with `view` or `mut` parameters.

An indirect call now derives the argument mode from the parameter type instead of
passing `mode_none`. It therefore uses the existing statement-scoped borrow checks:
`mut` requires a mutable place and the `mut` marker, `view` requires a place and no
`mut` marker, mut/view alias conflicts are rejected, and the borrow ends with the
call. Function-pointer parameter views remain non-storable and non-returnable. The C
emitter gives a `ty_view` parameter a `const T *` or `T *` spelling so a function
pointer typedef matches the actual C prototype. The native backend applies the same
derived modes when it prepares indirect-call arguments.

### Callable struct fields

A struct field whose type is `fn(...) -> R` can be called directly:

```boofhead
fn read_clock(clock: view Clock) -> u64 {
  ret clock.now(clock.state);
}

fn advance_clock(clock: mut Clock) -> u64 {
  ret clock.tick(mut clock.state);
}
```

The parser keeps the existing `IDENT "." IDENT "(" args ")"` shape, so the grammar
does not change. The resolution rule is deterministic and lexical: if the first
identifier resolves to a local binding or parameter in the current scope, the call is
a callable field access; otherwise it is a module-qualified call as before. A variable
in scope therefore wins over an imported module with the same prefix; if the field
lookup fails, the checker reports a field error and does not retry as a module call.
The checker synthesises a field-expression node for the callee and records it on the
indirect target, so it reuses the ordinary field checker, the same mode-checked
indirect-call path, and the ordinary C and native callee loads. Arguments are
explicit; there is no implicit receiver injection.

### Provider marker and capability rules

`provider` is a keyword in the same suffix position as `pure`:

```boofhead
fn system_now(s: view ClockState) -> u64 provider {
  ret s.base + time.mono();
}
```

`provider` and `pure` are alternative suffixes; the parser accepts one suffix bit on
the function node and `FuncRec` carries `provider_fn`. Provider functions emit and run
exactly like ordinary functions. The suffix has no ABI effect.

The checker enforces three local rules for every declaration, with no flag:

1. Code outside `main` and `provider` bodies may not call the effectful library
   modules `io`, `os`, `time`, `rand`, `par`, and `task` directly. `main` is the entry
   and composition point, so it gets direct host effects; a `provider` declaration
   marks a trusted adapter. The violation is `E0210` at the call.
2. Outside `main` and other `provider` bodies, a `provider` function may not be named
   at a call site or used as a function value. The violation is `E0211` at that call
   or name expression.
3. No function body, `main` included, may call the root `main` or take it as a
   function value. The violation is `E0212` at the call or name expression.
4. Marking root `main` with `provider` is legal and redundant, since `main` already
   carries provider rights.

Ordinary functions still call pure builtins and ordinary helpers. A capability value
reaches them as a typed parameter or struct field, and an indirect call through its
function pointer is unrestricted because the value was injected. The capability checks
compose with the existing `pure` checks: a `pure` function calling through a function
pointer is still `E0605` regardless of whether its parameters use `view` or `mut`.

Provider reachability has no other ordinary entry path. Local and module-qualified
direct calls both reach `check_direct`, and provider function values reach `check_name`;
an ordinary helper that mentions a provider is rejected where the helper is defined,
so wrapping the call in another ordinary function does not hide it. An indirect call
through an already injected function-pointer parameter or struct field is allowed on
purpose: that value must have been named and wired in `main` or a provider body first.
The root `main` rule closes the analogous entry-point route, so an ordinary function
cannot re-enter `main` to reach providers transitively, and `main` cannot name itself
either.

Exact diagnostics:

| Code | Situation | Message shape |
| --- | --- | --- |
| E0210 | effectful builtin outside `main`/`provider` | `` `time.mono` is effectful, and only `main` or a `provider` function may call it directly `` |
| E0211 | provider call outside `main`/`provider` | `` `clock_value` is a `provider` function, and only `main` or another `provider` function may call or use it `` |
| E0211 | provider function value outside `main`/`provider` | same message at the referenced name |
| E0212 | root `main` call or function value | `` root `main` cannot be called or used as a function value `` |

Mode misuse reuses existing codes: `E0101` for a marker mismatch or non-place
argument, `E0402` for a mut/view alias conflict in one indirect call, `E0313` for a
buffer view escaping, and `E0605` for an indirect call inside `pure`. These checks
apply equally to local function-value calls and callable-field calls. The rules have
no flag and apply to every check, build, run, and test.

## Files changed

Compiler source and support (from the branch base):

| File | Work |
| --- | --- |
| `selfhost/ast.bh` | `flag_provider` bit and node comment |
| `selfhost/tokens.bh` | `provider` keyword table and lexer branch |
| `selfhost/parser.bh` | provider suffix; optional modes in fn-pointer parameter types |
| `selfhost/program.bh` | `FuncRec.provider_fn`; indirect `Target.callee` node id |
| `selfhost/checker.bh` | type-mode wrapping, indirect-call mode checks, unconditional capability rules, E0210/E0211/E0212, callable-field resolution and probe, `Chk.io` injection |
| `selfhost/codegen.bh` | pointer spelling for `ty_view` fn-pointer parameters; indirect argument modes; field-callee emission; `view_`/`mut_` type mangling; `Gen.io` injection |
| `selfhost/asm.bh` | indirect-call argument modes; field-callee address load; `Asm.io` injection |
| `selfhost/fmt.bh` | print type modes and provider suffix |
| `selfhost/host.bh` | `Io` capability struct, `provider` wrappers, and `io_default` |
| `selfhost/grammar.bh`, `selfhost/grammar_text.bh` | code rows, unconditional rule text, and regenerated EBNF |
| `selfhost/main.bh` | default checker plumbing; composition-root `Io` wiring; provider driver functions; asm stream reports diagnostics before backend refusal |
| `selfhost/probe_*.bh` | `Io` injection for file helpers and provider diagnostic adapters |

Support and documentation: `SPEC.md` (keyword, grammar, Sections 9.1, 14,
Appendix C), `grammar/boofhead.ebnf`, `README.md`, `compiler/DECISIONS.md`,
`selfhost/PORT.md`, `tools/speclint.py`, `tools/corpus.py`, `tools/g8.py`,
`tools/examples.py`, `tools/dibench.py`, `examples/di_clock.bh`, `examples/di_app.bh`,
and corpus cases for ambient rules, fn-pointer modes, callable fields, mangling, and
cross-module providers. The old corpus marker and command-line flag were
removed; negative ambient cases are ordinary expected-error cases with
`expect.jsonl`, and `ambient_main_direct` is a positive case that calls an effectful
builtin from `main`. The speclint example check accepts a method-style call only when
the receiver is an imported module or a name declared in the example.

## Build and run commands

The committed stage 0 builds with the launcher. A local stage-1 build uses the same
commands as the dev loop:

```sh
export BOOFHEAD_CACHE=/tmp/opencode/bhc-capspike
./boofhead build selfhost/main.bh -o build/boofhead-selfhost
build/boofhead-selfhost check examples/di_clock.bh
build/boofhead-selfhost run examples/di_clock.bh
build/boofhead-selfhost run --emit=asm examples/di_clock.bh
build/boofhead-selfhost run corpus/semantic/callable_field/main.bh
build/boofhead-selfhost run corpus/semantic/callable_field_shadow/main.bh
build/boofhead-selfhost check corpus/semantic/err_callable_field_alias/main.bh
build/boofhead-selfhost check corpus/semantic/err_callable_field_mut_marker/main.bh
build/boofhead-selfhost check corpus/semantic/err_callable_field_pure/main.bh
build/boofhead-selfhost check corpus/semantic/err_callable_field_view_escape/main.bh
build/boofhead-selfhost check corpus/semantic/err_callable_field_view_marker/main.bh
```

Capability checks are part of ordinary `check`:

```sh
build/boofhead-selfhost check corpus/semantic/ambient_builtin/main.bh
build/boofhead-selfhost check corpus/semantic/ambient_provider_call/main.bh
build/boofhead-selfhost check corpus/semantic/ambient_provider_value/main.bh
build/boofhead-selfhost check corpus/semantic/ambient_main_call/main.bh
build/boofhead-selfhost check corpus/semantic/ambient_main_value/main.bh
build/boofhead-selfhost check corpus/semantic/ambient_main_direct/main.bh
build/boofhead-selfhost run corpus/semantic/ambient_main_direct/main.bh
build/boofhead-selfhost check corpus/semantic/ambient_valid/main.bh
build/boofhead-selfhost check corpus/semantic/ambient_cross_valid/main.bh
build/boofhead-selfhost build corpus/semantic/ambient_builtin/main.bh -o build/rejected
build/boofhead-selfhost run corpus/semantic/ambient_builtin/main.bh
build/boofhead-selfhost test corpus/semantic/ambient_builtin/main.bh
python3 tools/corpus.py --boofhead build/boofhead-selfhost
```

The bootstrap is regenerated from changed `selfhost/` before committing, so `./boofhead`
in this branch contains the default rule and the migrated self-host compiler.

## Results

The capability rules run on every check without a flag. With the migrated stage
compiler:

- `examples/di_clock.bh` checks clean and runs with exit 0 under both the C and
  assembly backends. It registers production and fake clocks, checks the fake result
  is 107, checks `advance_clock` mutates it to 108, and asserts the production clock
  returns at least its base value.
- Negative ambient cases fail ordinary `check` with `E0210` for a direct `time.mono`
  call in an ordinary function, `E0211` for an ordinary call to a provider, `E0211`
  for an ordinary provider function-value reference, and `E0212` for an ordinary call
  to root `main` and an ordinary `main` function-value reference. They also exit 1
  through `build`, `run`, and `test`; the negative files no longer need a flag.
- `ambient_main_direct` checks clean and runs, proving `main` may call effectful
  builtins directly. `ambient_valid` and `ambient_cross_valid` check clean and run.
- Callable-field cases: `callable_field` checks view and mut direct field calls, keeps
  a local function-value path, and prints `fields ok`. `callable_field_shadow` shadows
  the imported `time` module with a local `Timer` binding and still prints `9` while a
  provider function calls `time.mono`. The negative cases reject a missing `mut`
  marker, a `mut` marker on a view parameter, a mut/view alias conflict, a pure call
  through a field, a buffer view escaping through a field call, and a missing field on
  a shadowing local.
- The self-host compiler checks its own source under the default rules, rebuilds the
  bootstrap, and passes the bootstrap byte check, the C stage fixpoint, native
  self-host, and the filtered strict and G7 slices. The full corpus runs 203 of 219
  cases; the 16 failures are unrelated data-migration fixtures in `runtime/` and
  `semantic/` that call effectful builtins from ordinary functions and are owned by a
  separate migration pass.
- `fmt` is idempotent on the new sources; `examples/di_clock.bh` and
  `corpus/semantic/ambient_valid/main.bh` are canonical after formatting.
- `tools/g8.py` reports 54 of 54 spec codes reached, including E0210, E0211, and
  E0212, and the grammar check is stable. It stays at 6 of 8 checks because of pre-existing
  repository drift: `examples/webserver.bh` is absent from the examples table and
  seven malformed `examples/comparison/failscompilation` sources cannot be formatted.
  Neither gap is introduced by this branch.

## Authoring cost and observations

`examples/di_clock.bh` is now 50 lines and about 342 tokens by the speclint
tokenizer, down from 52 lines and 367 tokens with the local binding form. A direct-call
control with the same fake/production assertions but no injected struct is 22 lines
and about 117 tokens; deleting the provider adds little, so the capability plumbing
still adds roughly 28 lines and 225 tokens. The remaining cost is the state and
capability structs plus the production/fake function pairs; the call sites are now as
short as direct calls.

The representative slice `examples/di_app.bh` compares as follows against a direct
control with the same report behavior that calls `os.args`, `time.mono`, and `io.print`
directly and uses no capability structs or provider/fake functions:

| Source | Lines | Tokens | Structs | Fn declarations | Providers | Fakes | Consumer call sites |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `di_app.bh` | 138 | 900 | 7 | 10 | 3 | 3 | 3 |
| direct control | 63 | 362 | 2 | 4 | 0 | 0 | 3 |
| delta | +75 | +538 | +5 | +6 | +3 | +3 | 0 |

The three consumer call sites are `args.get()`, `clock.now(clock.state)`, and
`out.write(mut out.state, str)`; the application logic is unchanged by the form. The
overhead is concentrated in the capability/state structs and the three production plus
three fake implementations, and `main` wires both sets explicitly.

Parser and checker friction was moderate. The AST already had a mode field on
parameter nodes, but type nodes had no mode slot, so the mode lives in `Node.flags`
for fn-pointer parameter types and `resolve_type` wraps after resolving the inner
type. The subtle part was indirect calls: both backends had assumed `mode_none` for
all function-pointer arguments, and the C `ty_view` spelling was a value type, so the
C typedef did not match a function with a mode parameter. Fixing those paths was
about 35 lines across checker, codegen, and asm. Callable fields needed no parser
change: the checker resolves the first name lexically, synthesises a field expression
for the callee, stores it on the indirect target, and the two emitters load the
function pointer from that field before the existing indirect-call sequence.

Compile time for the new example is dominated by the compiler start-up and is not
distinguishable from noise. A 20 million iteration micro-check comparing a direct
helper call with an indirect call through a `fn(i64) -> i64` parameter measured both
loops at roughly 0.08 to 0.12 seconds in C at `-O2`; the indirect version was not
slower outside run-to-run noise. That is a sanity check only, not a benchmark gate,
and a small whole-program C buffer could let the C compiler devirtualize the pointer.

## Gate evidence

### Representative multi-capability slice

`examples/di_app.bh` is a small report application wired from three injected
capabilities:

- `Args { get: fn() -> Vec[str] }`: production `real_args` wraps `os.args`.
- `Clock { state, now: fn(view ClockState) -> u64 }`: production `real_now` wraps
  `time.mono`.
- `Output { state, write: fn(mut OutputState, str) -> unit }`: production `real_write`
  wraps `io.print` and counts lines.

The fake implementations `fake_args`, `fake_now`, and `fake_write` use only pure
language code: a literal two-element `Vec`, a fixed tick value, and a `Buf` sink. The
shared application functions `read_request` and `run_report` call the capability fields
directly, with no provider names in their bodies. `main` is the composition root: it
runs the fake path and checks the exact captured report text, timestamp, readiness, and
line count, then runs the production path with the real providers. The production path
prints `report tenant=demo items=5 ready=yes\n` when run with no CLI arguments, which
is the example's recorded stdout. The fake path executes before the production path
and its functions contain no `io`, `os`, or `time` calls, so it touches neither the real
clock nor real output.

Commands:

```sh
./boofhead check examples/di_app.bh
./boofhead run examples/di_app.bh
./boofhead run --emit=asm examples/di_app.bh
```

All three succeed under the default rule, which enforces that only `real_now`,
`real_args`, and `real_write` touch effectful builtins while `main` wires them and the
consumer functions and fakes stay ordinary.

### Authoring cost

The table in Authoring cost above is the gate measurement: 138 lines and 900 tokens
for three capabilities versus 63 lines and 362 tokens for the direct control, with five
extra structs, six provider/fake function declarations, and the same three consumer
call sites. `examples/di_clock.bh` remains 50 lines and 342 tokens versus the 22-line,
117-token direct control. Call sites are as short as direct calls; the boilerplate is
the declaration and wiring layer, which is the cost a full Host-root migration would
have to pay once per capability.

### Performance

`python3 tools/dibench.py --runs 9` builds one small loop both ways: a direct call to
`step_a` and an indirect call through an `Op { f: fn(u64) -> u64 }` field whose target
is chosen from a runtime condition based on `os.args`, so the C compiler cannot fold
the target to a constant. Each process runs 50,000,000 iterations and prints its own
monotonic nanoseconds; both paths produce the same checksum. Median milliseconds:

| Build | Direct | Indirect | Ratio |
| --- | --- | --- | --- |
| C emitter, gcc -O2 | 207.394 | 199.743 | 0.963 |
| C emitter, clang -O2 | 184.793 | 253.178 | 1.370 |
| Native `--opt=2`, gcc assemble/link | 541.760 | 542.975 | 1.002 |

The C -O2 direct side can be inlined, especially under clang, so the clang ratio
includes losing inlining plus the call; gcc's near-parity is within loop noise and
code-shape effects. The native backend emits a direct call on the direct side, and its
median difference is about 0.2 percent, so the checked call itself is cheap in that
path. These are single-host loop measurements with run-to-run noise, not a recorded
gate; they support keeping the syntax but argue against claiming an overhead guarantee
from this sample.

### Compile time and source growth

`git diff --numstat 1f98c36 -- selfhost` plus the new `host.bh` totals 537 lines added
and 206 removed across the branch. The `selfhost/*.bh` line count grew from 31,583 to
31,905 (+322 total), including the 49-line `host.bh` capability module. The committed C
bootstrap grew from 103,903 to 104,732 lines over the branch.

### Regression results

All commands below ran with `BOOFHEAD_CACHE=/tmp/opencode/bhc-capspike` unless noted.

- `python3 tools/corpus.py --boofhead build/boofhead-selfhost`: 219 cases, 203 passed,
  16 failed. Every capability-owned case (ambient, fnptr, callable field) passed. The
  16 failures are the data-migration set: `runtime/gzip`, `runtime/os_fs`,
  `runtime/par_trap_long`, `runtime/sort`, `runtime/str_lines`, `runtime/str_split`,
  `runtime/str_trim`, `runtime/task_block_pipe`, `runtime/task_deadline_fire`,
  `runtime/task_deadline_ok`, `runtime/task_print_atomic`,
  `runtime/task_region_exit_join`, `runtime/task_region_freeze`,
  `runtime/tcp_listen_port`, `semantic/bool_unit`, and
  `semantic/err_task_escape_return`. Each new failure is an `E0210` or an extra `E0210`
  on an effectful builtin in a fixture not yet migrated to the default rule.
- `python3 tools/g7.py --require-all --opt 2 --filter ambient` and `--filter
  callable_field`: all programs agreed with the C backend; `--filter di_` covered
  `examples/di_clock.bh` and `examples/di_app.bh`. With `--self-host --opt 2`, three
  native compiler stages were built, stages 1, 2, and 3 were byte identical, and every
  stage ran the hello smoke test.
- `python3 tools/strict.py --compiler <abs>/build/boofhead-selfhost --cc cc -j 8` on
  the `ambient`, `fnptr`, `callable_field`, and `di_` slices: 10 targets, 10 clean, 0
  failed under `-Werror` and sanitizers.
- `python3 tools/bootstrap.py --check`: passed after a two-pass regeneration; stages 1,
  2, and 3 C-path binaries are byte identical (same SHA-256), and
  `python3 tools/embed_grammar.py --check`: passed.
- `python3 tools/speclint.py`: 9553 checks, 0 failures; `python3 tools/priming.py`:
  209 checks, 0 failures.
- `python3 tools/g8.py`: 54 of 54 spec codes reached, grammar stable across two runs,
  builtins 110 of 110; stays at 6 of 8 checks from the pre-existing webserver
  registration and seven malformed comparison-formatter sources.
- `./boofhead new` starter checks and runs under the default rule. A `main` marked
  `provider` checks and runs, confirming the documented redundant suffix.
- Not rerun: full G5 (blocked by the unrelated corpus failures), optdiff, G6 timing,
  cross-target X2, and Lean mutation/model gates.

## Independent audit

A fresh verification pass before the default promotion built stage 0 from the committed
bootstrap and stage 1 from `selfhost/`, then reran corpus (218 of 218), strict C (133 of
133), G7, optdiff, G5, bootstrap and embed grammar checks, speclint, priming, and a
short dibench run. It added cross-module provider coverage and fixed two emitter
issues:

- `codegen.bh` mangled `view T` and `mut T` with suffixes, so `fn(view Point)` collided
  with `fn(Point_view)` in C typedef names; C failed while native ran. Mangling now uses
  `view_` and `mut_` prefixes, covered by `fnptr_mode_mangle`.
- `main.bh` streamed assembly past bodies with checker errors, letting an
  error-recovered call set `why` and surface as internal exit 3. It now skips emission
  once diagnostics exist and reports diagnostics before backend refusal, covered by
  `err_callable_field_shadow_missing`.

Residual limits: E0210 is reported only for otherwise valid effectful builtin calls (a
malformed call is already rejected, as with E0604); recursive struct types through a
function-pointer field keep a pre-existing C declaration-order failure; `provider` is a
new reserved keyword, breaking identifiers that used it; generated brand/site assets say
27 keywords; there is no sealed cross-module root or Lean model. `provider` on root
`main` is accepted as redundant rather than rejected, which keeps the rule surface small.

## Recommendation

Promote the language enablers to the stable language surface: `view`/`mut` in
function-pointer parameter types and callable `IDENT.IDENT(args)` struct fields with
the lexical local-binding rule. They are local to the parser/checker/emitters, pay for
themselves in authoring cost (the example call sites shrink to direct-call length), and
the measured indirect-call overhead is small in the native path and dominated by
inlining choices in C -O2.

The `provider` and capability rules are now the default language rule, with no flag.
The entry point is the composition point, with direct access to host effects;
reusable functions accept capability parameters or fields, and `provider` marks the
trusted adapter and driver boundary. The self-host compiler demonstrates the
migration: `host.bh` provides an `Io` capability struct and provider wrappers, and the
checker, codegen, assembler, grammar, and probes use injected capability values. The
capability-owned corpus cases now are ordinary positive and expected-error cases. The
remaining integration work is migrating the unrelated corpus, examples, eval, and
bench data files to the default rule; that data migration is tracked separately.

## Mocked or partial, and remaining work

- Callable fields cover `IDENT.IDENT(args)` where the first name is a local binding or
  parameter. A chained base such as `holder.clock.now()`, an indexed base such as
  `clocks[i].now()`, and implicit receiver shorthand are not supported. A local
  binding always shadows an imported module name in call position.
- No generics, traits, automatic injection, containers of capabilities, or reflection.
  Capabilities are ordinary nominal structs with function-pointer fields.
- The capability check is per call expression, per provider name, and per root `main`
  name. It does not reject importing `io`/`os`/`time`/`rand`/`par`/`task`; only direct
  calls outside `main` or a provider are rejected. Provider functions remain callable
  from `main` and other providers in any module, and the compiler does not enforce a
  sealed composition-root module.
- `main` is exempt for effectful builtins and provider names because it is the
  composition root. Ordinary reusable functions can be tested with fake capability
  values, as in `di_clock.bh`.
- The self-host compiler injects `Io` from `host.bh` into checker, codegen, assembler,
  grammar, and probe file helpers, and marks its process-boundary driver helpers
  `provider`. The unrelated corpus, examples, eval, and bench data migration is a
  separate integration task.
- Native backend support covers ordinary indirect calls with `view`/`mut` modes and
  provider functions through the shared front end, verified by filtered G7 cases and
  the native self-host stages.
- No Lean model or mutation tests were added for the new `ty_view` fn-pointer argument
  mode or the capability rules.
- The old ambient corpus marker was removed. The callable-field, mangling, shadow,
  cross-module provider, and ambient cases are ordinary acceptance and diagnostic cases
  in the corpus.
