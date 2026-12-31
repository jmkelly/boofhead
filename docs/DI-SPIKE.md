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

Callable-field syntax such as `clock.now()` was deferred. `IDENT.IDENT(...)` is
currently the module-qualified call form in the parser and checker, and `nk_call`
stores a module and name rather than a callee expression. Resolving it as a field
first would need name resolution in the parser or a new call target carrying a field
place, plus matching changes in both backends. The spike uses a local function-value
binding (`let now: fn(view ClockState) -> u64 = clock.now; now(clock.state)`) instead.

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
argument, `E0402` for a mut/view alias conflict in one indirect call, and `E0605` for
an indirect call inside `pure`. Default mode emits none of E0210, E0211, or E0212.

## Files changed

Compiler source (about 208 insertions and 49 deletions across `selfhost/`):

| File | Work |
| --- | --- |
| `selfhost/ast.bh` | `flag_provider` bit and node comment |
| `selfhost/tokens.bh` | `provider` keyword table and lexer branch |
| `selfhost/parser.bh` | provider suffix; optional modes in fn-pointer parameter types |
| `selfhost/program.bh` | `FuncRec.provider_fn` |
| `selfhost/checker.bh` | type-mode wrapping, indirect-call mode checks, ambient rules, E0210/E0211/E0212 |
| `selfhost/codegen.bh` | pointer spelling for `ty_view` fn-pointer parameters; indirect argument modes |
| `selfhost/asm.bh` | indirect-call argument modes |
| `selfhost/fmt.bh` | print type modes and provider suffix |
| `selfhost/main.bh` | `--deny=ambient` flag on check/build/run/test and checker plumbing |
| `selfhost/grammar.bh`, `selfhost/grammar_text.bh` | new code rows and regenerated EBNF |

Support and documentation: `SPEC.md` (keyword, grammar, Sections 5.5, 9.1, 14,
Appendix C), `grammar/boofhead.ebnf`, `README.md`, `compiler/DECISIONS.md`,
`selfhost/PORT.md`, `tools/speclint.py`, `tools/corpus.py`, `tools/g8.py`,
`tools/examples.py`, `examples/di_clock.bh`, and eleven corpus cases (six ambient,
one positive fn-pointer mode case, four fn-pointer negative cases).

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
- Corpus run: 207 of 207 cases passed through the stage-1 compiler, including the new
  ambient and fn-pointer mode cases. The 207 count is the existing 196 plus eleven new
  cases. No existing case changed its diagnostics or stdout.
- Filtered native G7 for `fnptr_modes`, the six ambient cases, and `di_clock`: all
  agreed with the C backend and none was unsupported.
- Filtered strict C (`-Werror`, sanitizers) with `--cc cc` passed for `fnptr_modes`,
  the six ambient cases, and `di_clock`. The first strict attempt caught three
  negative cases whose unused helper functions tripped `-Werror=unused-function`; the
  cases now call their helpers from `main`.
- `fmt` is idempotent on the new sources; `examples/di_clock.bh` and
  `corpus/semantic/ambient_valid/main.bh` are canonical after formatting.
- Bootstrap: `tools/bootstrap.py --check` passes after two regeneration passes; the
  stage-2 and stage-3 native binaries are byte identical. The committed bootstrap grew
  from 103,903 to 104,490 C lines, with string and binding renumbering across the
  emitted text.
- `tools/g8.py` reports 54 of 54 spec codes reached, including E0210, E0211, and
  E0212, and the grammar check is stable. It stays at 6 of 8 checks because of pre-existing
  repository drift: `examples/webserver.bh` is absent from the examples table and
  seven malformed `examples/comparison/failscompilation` sources cannot be formatted.
  Neither gap is introduced by this spike.
- Not run or not yet applicable: full G7 sweep and self-host native build after the
  final bootstrap, G5 fixpoint script, G6 timing, strict full suite, cross-target X2,
  and Lean mutation/model gates.

## Authoring cost and observations

`examples/di_clock.bh` is 52 lines and about 367 tokens by the speclint tokenizer.
A direct-call control with the same fake/production assertions but no injected struct
is 22 lines and about 117 tokens; deleting the provider adds little, so the capability
plumbing roughly doubles the small program. The cost is concentrated in declaring the
state struct and capability struct, writing a production/fake pair for each operation,
and binding the function-pointer field to a local variable before the call. There is no
generics, trait, or implicit injection surface, which keeps each step explicit.

Parser and checker friction was moderate. The AST already had a mode field on
parameter nodes, but type nodes had no mode slot, so the mode lives in `Node.flags`
for fn-pointer parameter types and `resolve_type` wraps after resolving the inner
type. The subtle part was indirect calls: both backends had assumed `mode_none` for
all function-pointer arguments, and the C `ty_view` spelling was a value type, so the
C typedef did not match a function with a mode parameter. Fixing those paths was
about 35 lines across checker, codegen, and asm. The callable-field syntax would have
touched name resolution, the call target record, and both backends, so it was left
out.

Compile time for the new example is dominated by the compiler start-up and is not
distinguishable from noise. A 20 million iteration micro-check comparing a direct
helper call with an indirect call through a `fn(i64) -> i64` parameter measured both
loops at roughly 0.08 to 0.12 seconds in C at `-O2`; the indirect version was not
slower outside run-to-run noise. That is a sanity check only, not a benchmark gate,
and a small whole-program C buffer could let the C compiler devirtualize the pointer.

## Promotion recommendation

Promote the syntax and rules in this slice to the specification as opt-in experimental
material only after a migration gate proves the authoring and performance cost on the
compiler and examples. The parameter-mode extension is self-contained and should be
promoted; provider plus `--deny=ambient` is useful as an opt-in lint/checking mode and
reads cleanly, but it is not yet a sealed capability system because the boundary is a
source-level suffix rather than a module/ABI boundary.

## Mocked or partial, and remaining work

- Callable-field syntax (`clock.now()`) is not implemented; examples bind the field
  to a local function value. Supporting it needs a new call form and backend work.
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
- `tools/corpus.py` gained a `deny_ambient` marker for the six ambient cases. Full gate
  scripts registered the new example; stale recorded gate files were not re-recorded.
