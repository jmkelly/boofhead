# Capability injection spike report

Branch `spike/capability-injection`. This is a prototype on top of Boofhead 0.1.0,
not a stdlib or compiler migration. Default mode stays as it was; the enforcement
rule is opt-in through `--deny=ambient`.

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

### Provider marker and ambient denial

`provider` is a keyword in the same suffix position as `pure`:

```boofhead
fn system_now(s: view ClockState) -> u64 provider {
  ret s.base + time.mono();
}
```

`provider` and `pure` are alternative suffixes; the parser accepts one suffix bit on
the function node and `FuncRec` carries `provider_fn`. Provider functions emit and run
exactly like ordinary functions. The suffix has no ABI effect.

With `--deny=ambient` on `check`, `build`, `run`, or `test`, the checker applies three
local rules per declaration:

- An ordinary body, including `main`, may not call `io`, `os`, `time`, `rand`, `par`,
  or `task` functions directly. A `provider` body may. This is `E0210` at the call.
- An ordinary body may not directly call or take the function value of a `provider`
  function. `main` and other `provider` bodies may. This is `E0211` at the call or at
  the function-name expression.
- Root `main` is neither callable nor nameable as a function value from any body, its
  own included. This is `E0212` at the call or at the name expression.

Ordinary functions still call pure builtins and ordinary helpers. A capability value
reaches them as a typed parameter or struct field, and an indirect call through its
function pointer is unrestricted because the value was injected. Provider checks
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
| E0210 | effectful builtin outside `provider` | `` `time.mono` is effectful, and `--deny=ambient` allows it only inside a `provider` function `` |
| E0211 | provider call outside `main`/`provider` | `` `clock_value` is a `provider` function, and `--deny=ambient` allows it only from `main` or another `provider` function `` |
| E0211 | provider function value outside `main`/`provider` | same message at the referenced name |
| E0212 | root `main` call or function value | `` root `main` cannot be called or used as a function value under `--deny=ambient` `` |

Mode misuse reuses existing codes: `E0101` for a marker mismatch or non-place
argument, `E0402` for a mut/view alias conflict in one indirect call, `E0313` for a
buffer view escaping, and `E0605` for an indirect call inside `pure`. These checks
apply equally to local function-value calls and callable-field calls. Default mode
emits none of E0210, E0211, or E0212.

## Files changed

Compiler source (about 311 insertions and 66 deletions across `selfhost/` from the
branch base):

| File | Work |
| --- | --- |
| `selfhost/ast.bh` | `flag_provider` bit and node comment |
| `selfhost/tokens.bh` | `provider` keyword table and lexer branch |
| `selfhost/parser.bh` | provider suffix; optional modes in fn-pointer parameter types |
| `selfhost/program.bh` | `FuncRec.provider_fn`; indirect `Target.callee` node id |
| `selfhost/checker.bh` | type-mode wrapping, indirect-call mode checks, ambient rules, E0210/E0211/E0212, callable-field resolution and probe |
| `selfhost/codegen.bh` | pointer spelling for `ty_view` fn-pointer parameters; indirect argument modes; field-callee emission; `view_`/`mut_` type mangling |
| `selfhost/asm.bh` | indirect-call argument modes; field-callee address load |
| `selfhost/fmt.bh` | print type modes and provider suffix |
| `selfhost/main.bh` | `--deny=ambient` flag on check/build/run/test; checker plumbing; asm stream reports diagnostics before backend refusal |
| `selfhost/grammar.bh`, `selfhost/grammar_text.bh` | new code rows and regenerated EBNF |

Support and documentation: `SPEC.md` (keyword, grammar, Sections 5.5, 6.8, 9.1, 14,
Appendix C), `grammar/boofhead.ebnf`, `README.md`, `compiler/DECISIONS.md`,
`selfhost/PORT.md`, `tools/speclint.py`, `tools/corpus.py`, `tools/g8.py`,
`tools/examples.py`, `tools/dibench.py`, `examples/di_clock.bh`, `examples/di_app.bh`,
and twenty-two corpus cases (six ambient, one positive fn-pointer mode case, four
fn-pointer negative cases, two callable-field positive cases, five callable-field
negative cases, one fn-pointer mangling case, one cross-module ambient positive, one
cross-module ambient negative, and one callable-field shadow-missing case). The speclint example check now accepts a method-style call only when
the receiver is an imported module or a name declared in the example.

## Build and run commands

The committed stage 0 predates this change. Build a stage-1 compiler from the changed
`selfhost/` with the existing launcher first, then invoke that binary directly:

```sh
export BOOFHEAD_CACHE=/tmp/opencode/bhc-capspike
./boofhead build selfhost/main.bh -o build/boofhead-selfhost
build/boofhead-selfhost check examples/di_clock.bh
build/boofhead-selfhost check --deny=ambient examples/di_clock.bh
build/boofhead-selfhost run --deny=ambient examples/di_clock.bh
build/boofhead-selfhost run --emit=asm --deny=ambient examples/di_clock.bh
build/boofhead-selfhost run corpus/semantic/callable_field/main.bh
build/boofhead-selfhost run corpus/semantic/callable_field_shadow/main.bh
build/boofhead-selfhost check corpus/semantic/err_callable_field_alias/main.bh
build/boofhead-selfhost check corpus/semantic/err_callable_field_mut_marker/main.bh
build/boofhead-selfhost check corpus/semantic/err_callable_field_pure/main.bh
build/boofhead-selfhost check corpus/semantic/err_callable_field_view_escape/main.bh
build/boofhead-selfhost check corpus/semantic/err_callable_field_view_marker/main.bh
```

Positive and negative checks with that stage-1 binary:

```sh
build/boofhead-selfhost check --deny=ambient corpus/semantic/ambient_builtin/main.bh
build/boofhead-selfhost check --deny=ambient corpus/semantic/ambient_provider_call/main.bh
build/boofhead-selfhost check --deny=ambient corpus/semantic/ambient_provider_value/main.bh
build/boofhead-selfhost check --deny=ambient corpus/semantic/ambient_main_call/main.bh
build/boofhead-selfhost check --deny=ambient corpus/semantic/ambient_main_value/main.bh
build/boofhead-selfhost check --deny=ambient corpus/semantic/ambient_valid/main.bh
build/boofhead-selfhost build --deny=ambient corpus/semantic/ambient_builtin/main.bh -o build/rejected
build/boofhead-selfhost run --deny=ambient corpus/semantic/ambient_builtin/main.bh
build/boofhead-selfhost test --deny=ambient corpus/semantic/ambient_builtin/main.bh
build/boofhead-selfhost check corpus/semantic/ambient_builtin/main.bh
build/boofhead-selfhost run corpus/semantic/ambient_valid/main.bh
python3 tools/corpus.py --boofhead build/boofhead-selfhost
```

At the end of the spike the bootstrap was regenerated from the stage-1 compiler and
the launcher rebuilt, so `./boofhead` in this branch contains the change. The commands
above remain the minimal loop from a checkout whose stage 0 is older.

## Results

All measurements used the stage-1 compiler and `BOOFHEAD_CACHE=/tmp/opencode/bhc-capspike`.

- Stage-1 build from the committed stage 0 succeeded.
- `examples/di_clock.bh`: check clean in default and ambient mode; run exits 0 in
  ambient mode under both C and assembly backends. The example registers production
  and fake clocks, checks the fake result is 107, checks `advance_clock` mutates it to
  108, and asserts the production clock returns at least its base value.
- Negative ambient cases: default check clean, `--deny=ambient` rejects with E0210 for
  a direct `time.mono` call in an ordinary function, E0211 for an ordinary call to a
  provider, E0211 for an ordinary provider function-value reference, and E0212 for an
  ordinary call to root `main` and an ordinary `main` function-value reference. The
  main-call and main-value cases both check clean in default mode and run normally.
  The negative files exit 1 through `build`, `run`, and `test` with `--deny=ambient`.
- Positive injected capability `ambient_valid` passes check and run in both default
  and ambient mode.
- Callable-field cases: `callable_field` checks view and mut direct field calls,
  keeps a local function-value path, and prints `fields ok`. `callable_field_shadow`
  shadows the imported `time` module with a local `Timer` binding and still prints
  `9` while another function calls `time.mono`. The negative cases reject a missing
  `mut` marker, a `mut` marker on a view parameter, a mut/view alias conflict, a pure
  call through a field, and a buffer view escaping through a field call.
- Corpus run: 218 of 218 cases passed through the stage-1 compiler, including the new
  ambient, fn-pointer mode, and callable-field cases. The 218 count is the existing
  196 plus twenty-two new cases. No existing case changed its diagnostics or stdout.
- Filtered native G7 for `fnptr_modes`, `fnptr_mode_mangle`, the callable-field
  positives, the eight ambient cases, and `di_clock`: all agreed with the C backend and
  none was unsupported.
- Filtered strict C (`-Werror`, sanitizers) with `--cc cc` passed for `fnptr_modes`,
  the callable-field positives, the six ambient cases, and `di_clock`. The first
  strict attempt caught three negative cases whose unused helper functions tripped
  `-Werror=unused-function`; the cases now call their helpers from `main`.
- `fmt` is idempotent on the new sources; `examples/di_clock.bh` and
  `corpus/semantic/ambient_valid/main.bh` are canonical after formatting.
- Bootstrap: `tools/bootstrap.py --check` passes after two regeneration passes; the
  stage-2 and stage-3 native binaries are byte identical. The committed bootstrap grew
  from 103,903 to 104,741 C lines, with string and binding renumbering across the
  emitted text.
- `tools/g8.py` reports 54 of 54 spec codes reached, including E0210, E0211, and
  E0212, and the grammar check is stable. It stays at 6 of 8 checks because of pre-existing
  repository drift: `examples/webserver.bh` is absent from the examples table and
  seven malformed `examples/comparison/failscompilation` sources cannot be formatted.
  Neither gap is introduced by this spike.
- Gate evidence below records the final full corpus, strict, G7, optdiff, G5, and
  bootstrap checks. Not run: G6 timing, cross-target X2, and Lean mutation/model gates.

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
./boofhead check --deny=ambient examples/di_app.bh
./boofhead run --deny=ambient examples/di_app.bh
./boofhead run --emit=asm --deny=ambient examples/di_app.bh
```

All four succeed, and the ambient check enforces that only `real_now`, `real_args`,
and `real_write` touch effectful builtins while the consumer functions and fakes stay
ordinary.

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

`git diff --numstat 1f98c36 -- selfhost` totals 311 insertions and 66 deletions across
the branch. The `selfhost/*.bh` line count grew from 31,583 to 31,828 (+245 total: +241
handwritten source, +4 generated `grammar_text.bh`), excluding `runtime_text.bh` from
the handwritten figure. The committed C bootstrap grew from 103,903 to 104,741 lines
over the branch.

Checking `selfhost/main.bh` seven times with `./boofhead check selfhost/main.bh` gave
a median of 323.9 ms on the base tree (`1f98c36` built in a temporary copy) and 323.0
ms on this branch. The difference is not visible above run-to-run noise.

### Regression results

All commands below ran with `BOOFHEAD_CACHE=/tmp/opencode/bhc-capspike` unless noted.

- `python3 tools/corpus.py`: 218 of 218 cases passed, 0 failed.
- `python3 tools/g8.py`: 54 of 54 spec codes reached, grammar stable across two runs;
  stays at 6 of 8 checks because of the pre-existing webserver registration and seven
  malformed comparison-formatter sources noted above.
- `python3 tools/optdiff.py`: passed; the division matrix, bounds, facts, and 48 range
  cases agreed across opt 0/1/2 and the C backend.
- `python3 tools/strict.py --cc cc -j 8`: 133 targets, 133 clean, 0 failed.
- `python3 tools/g5.py`: passed; stages 2 and 3 are byte identical, stages 0/1/2 emit
  the same 104,741 C lines, corpus 218/218 through stages 0/2/3, all 11 registered
  examples match, and fmt and grammar parity agree with stage 0.
- `python3 tools/g7.py --require-all --self-host --opt 2 --jobs 8 --filter corpus/`:
  122 of 122 corpus programs agreed with the C backend under native `--opt=2`, three
  native self-host stages built, and stages 1, 2, and 3 were byte identical and ran the
  hello smoke test. The 11 registered examples each passed `--require-all --opt 2`
  individually. `examples/webserver.bh` was skipped in the example sweep because it is
  an HTTP server that does not terminate under the default no-argument invocation; an
  unfiltered full G7 run timed out on it at 300 seconds. This is a pre-existing example
  issue, not a branch difference.
- `python3 tools/bootstrap.py --check`: passed; `python3 tools/embed_grammar.py --check`:
  passed; `python3 tools/speclint.py` and `python3 tools/priming.py`: passed.

## Independent audit

A fresh verification pass built stage 0 from the committed bootstrap and stage 1 from
`selfhost/`, then reran corpus (218 of 218), strict C (133 of 133), G7, optdiff, G5,
bootstrap and embed grammar checks, speclint, priming, and a short dibench run. It added
cross-module provider coverage and fixed two emitter issues:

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
27 keywords; there is no sealed cross-module root or Lean model.

## Recommendation

Promote the language enablers to the stable language surface: `view`/`mut` in
function-pointer parameter types and callable `IDENT.IDENT(args)` struct fields with
the lexical local-binding rule. They are local to the parser/checker/emitters, pay for
themselves in authoring cost (the example call sites shrink to direct-call length), and
the measured indirect-call overhead is small in the native path and dominated by
inlining choices in C -O2.

Keep `provider` and `--deny=ambient` opt-in for now, with the note that they are an
experimental checking mode rather than a sealed authority boundary. The spike shows
that the rule is enforceable locally, that a three-capability application can be
written and tested with fakes deterministically, and that regression cost is low. It
does not yet show a full Host-root migration: the boundary is a source-level suffix,
the standard library and self-host compiler still call effectful builtins directly in
default mode, and there is no module-level sealed root or ABI enforcement. Before
making ambient denial a default policy or claiming full capability safety, require a
migration gate over the Host root effectful call sites, a sealed composition-root design,
and a Lean model of the `view`/`mut` indirect-call and ambient rules.

## Mocked or partial, and remaining work

- Callable fields cover `IDENT.IDENT(args)` where the first name is a local binding or
  parameter. A chained base such as `holder.clock.now()`, an indexed base such as
  `clocks[i].now()`, and implicit receiver shorthand are not supported. A local
  binding always shadows an imported module name in call position.
- No generics, traits, automatic injection, containers of capabilities, or reflection.
  Capabilities are ordinary nominal structs with function-pointer fields.
- The ambient check is per call expression, per provider name, and per root `main`
  name. It does not reject importing `io`/`os`/`time`/`rand`/`par`/`task`; only direct
  calls outside a provider are rejected. Provider functions remain callable from
  `main` and other providers in any module, and the compiler does not enforce a sealed
  composition-root module.
- `main` is specially exempt only for provider names, never for effectful builtins.
  A program that needs output must route it through a provider or use pure `test`
  assertions, as `di_clock.bh` does.
- Self-host and stdlib are not migrated to capability parameters. All 196 pre-existing
  corpus cases still use direct builtins in default mode and were not rewritten.
- Native backend support covers ordinary indirect calls with `view`/`mut` modes and
  provider functions through the shared front end, verified by filtered G7 cases;
  the full native self-host and cross-architecture gates were not rerun in this spike.
- No Lean model or mutation tests were added for the new `ty_view` fn-pointer argument
  mode or the ambient rules.
- `tools/corpus.py` gained a `deny_ambient` marker for the ambient cases. Full gate
  scripts registered the new example; stale recorded gate files were not re-recorded.
  The callable-field, mangling, shadow and cross-module provider cases are acceptance
  and diagnostic cases in the corpus.
