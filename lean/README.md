# Boofhead Lean 4 proof gate

This directory is a self-contained Lean 4 Lake project pinned to
`leanprover/lean4:v4.25.0` with no Mathlib, no external packages and no network access at check time.
It formalizes core Boofhead safety/reasoning invariants, a small-step operational semantics of Boofhead-0, and reflects a clearly specified subset of the C emitted by the checked-in `./boofhead` compiler into Lean, so the bridge proves properties of compiler output rather than hand-written copies alone.

The gate entry point is `tools/lean_check.py`:

```sh
export PATH="$HOME/.elan/bin:$PATH"
python3 tools/lean_check.py --check
python3 tools/lean_check.py --record    # also writes gates/LEAN.txt
```

`--check` builds the Lean library with warnings as errors, checks the core modules,
compiles the selected programs, checks the reflected module, and runs every negative
mutation (exit 0 only if all pass and every mutant is rejected). `--record` also writes
hashes and results to `gates/LEAN.txt`. `--coverage` classifies the selected programs'
emitted C against `lean/coverage.txt` (audit and update rule there), failing on an
unclassified, `UNSUPPORTED`, or stale row; `--record-coverage` rewrites it deliberately.

Generated and mutation artifacts live under `build/lean/` (already ignored by the repository) and `lean/.lake/` is ignored by `lean/.gitignore`.
No compiler source, bootstrap C, or central documentation is changed by this gate.

## Proof pattern

The gate uses a two-layer proof pattern. Core models are small decidable
transition systems: an invariant (`Valid`/`WellFormed`), a reference step that
rejects failed guards with `none`, preservation theorems, path lifting, and
concrete bad-trace theorems. A mutation copies a model, weakens one guard
textually, and must fail Lean at the named theorem it violates.
The operational semantics is the same shape at language scale: an executable
step function, a store invariant, and a progress theorem for a typed subset.

The emitted-code bridge reflects actual compiler output into Lean definitions,
keeps the static statements in a committed proof template, and requires the
reflected definitions to satisfy them. `lean/EmittedProofs.lean.in` is that
template; `tools/lean_check.py` writes `build/lean/generated/GeneratedEmitted.lean`
from the actual emitted C, inserts the template, and runs Lean. Emitted-code
mutations are applied to the emitted C text, re-reflected through the same
translator, and must fail at the named theorem.

## What is checked

### `BoofheadLean/Affine.lean` — affine moves and consuming release

Model: binding slots (`empty`, owned, moved or released token), issued tokens, and `step` for `bind`, `move`, `use`, `release`; `WellFormed` = issued tokens and unique ownership.
Proved: `step_preserves_wellFormed`; `moved_slot_rejects`/`released_slot_rejects`; `use_requires_owned`, `release_requires_owned`, `move_requires_owned_empty`, `move_transfers_owner`, `moved_owner_usable`, `accepted_use_owned`; concrete traces `use_after_move_rejected`, `double_release_rejected`, `use_after_release_rejected`, `move_after_release_rejected`, `moved_twice_rejected`, `move_into_occupied_rejected`, `duplicate_token_bind_rejected`.

### `BoofheadLean/Regions.lean` — allocation depth and escape (`k <= j`)

Model: current depth, bindings with declared capacity and optional `(allocation id, value depth)`, and live allocations. `store` guards `value depth <= destination capacity`; `escape` guards `value depth <= destination depth`; `exit` frees deeper allocations and drops inner bindings; `WellFormed` covers scope, capacity and liveness.
Proved: `initial_wellFormed`, `step_preserves_wellFormed`, `store_enforces_cap`, `escape_rule`, `no_dangling_after_exit`; traces `deep_escape_rejected`, `deep_store_rejected`, `equal_depth_escape_accepted`, `same_depth_store_accepted`, `exit_drops_deep_binding`, `exit_keeps_shallow_binding`.

### `BoofheadLean/Views.lean` — statement-scoped views and exclusivity

Model: per-root `Summary` (`copyArg`, `viewArg`, `mutArg`), updated by `Summary.add` and cleared at statement boundaries; `AllExclusive` forbids a mut and a view on one root.
Proved: `empty_exclusive`, `step_preserves_exclusive`, `two_mut_same_root_rejected` (E0401), `mut_after_view_rejected` and `view_after_mut_rejected` (E0402), `store_view_rejected`, `return_view_rejected`, `end_statement_drops_views`, `two_views_same_root_accepted`, `disjoint_mut_and_view_accepted`; traces `alias_mut_trace_rejected`, `alias_mut_view_trace_rejected`, `stored_view_trace_rejected`.

### `BoofheadLean/Capability.lean` — unconditional capability rules

Model: `DeclKind` (`ordinary`, `provider`, `main`), `Reference` targets (effectful builtin, provider call/value, root-main call/value, injected fn-pointer/callable field, ordinary call/value), `diagnostic?` for E0210/E0211/E0212, and a session transition system `step`/`run` with `Session.Safe`.
Proved: `step_preserves_safe`, `run_preserves_safe`, `run_append`, `diagnostic_none_iff_permitted`, provider/main rights and redundant `provider` on `main` (`classify_root_main_provider`, `provider_main_rights`); concrete E0210/E0211/E0212 bad traces from ordinary/provider/main contexts; positive provider/main and injected fn-pointer/field traces; `begin_decl_clears_references`; exact diagnostic lemmas. Limits: a local reference ledger, not cross-module reachability or a proof of `selfhost/checker.bh`.

### `BoofheadLean/Concurrency.lean` — Frozen sharing, task/region join, par geometry

Independent models from SPEC 5.7, 9.1, 10.2 and 12:
1. **Frozen sharing / pure kernels.** Locations have `frozen`, optional writer and readers; `freeze` consumes mutability; shared reads and pure `kernelRead` require frozen; writes require mutable, no writer and no readers. Proved: `initial_raceFree`, `step_preserves_raceFree`, `frozen_never_written`, `kernel_read_requires_frozen`, `write_requires_mutable`, `second_write_rejected`; traces `write_after_freeze_rejected`, `frozen_shared_reads_accepted`, `kernel_read_mutable_rejected`, `read_while_writing_rejected`, `write_end_then_freeze_accepted`.
2. **Task join and region join.** Region stack and task table; `spawn` adds a pending task, `join` consumes it once, `exitRegion` pops and joins pending tasks. Proved: `initial_taskWellFormed`, `taskStep_preserves_wellFormed`, `join_consumes_once`, `joined_task_rejected`, `exit_joins_region_tasks`; traces `exit_joins_child_then_second_join_rejected`, `root_task_survives_child_exit_accepted`, `double_join_trace_rejected`, `exit_root_region_rejected`.
3. **Par chunk geometry.** Mirrors `boofhead_par_shape`/`boofhead_par_body` with `uint64_t` wrap: `span = hi > lo ? hi - lo : 0`, `grain = 0` rejected (T0003), wrapped start/end arithmetic and the `hi < lo || hi > job->hi` clamp. Partition/coverage/disjointness/membership take uint64 domain hypotheses; concrete traces cover the grid, near-`UINT64_MAX` clamp and wrapped arguments.

### `BoofheadLean/TaskStack.lean` — fixed 16 KiB task-stack byte guard

Model: stack window `limit = top - 16384 <= sp <= top`, runtime `frameFits` (`need <= sp ∧ limit <= sp - need`, matching `boofhead_check_frame`), `pushFrame`, and recursive `descend` with fixed frame bytes. Proved: `frame_fits_iff_check_frame`, `pushFrame_preserves_safe`, `descend_trapped_safe`, `task_stack_bytes_value`; concrete `stack_256_traps_64`, `stack_512_traps_32` and `stack_512_trap_at_limit`. The model proves the byte-budget guard, not the scheduler, guard page or compiler frame sizes.

### `BoofheadLean/Semantics.lean` + `Interpreter.lean` - Boofhead-0 operational semantics

A CEK-style small-step machine for a core of Boofhead-0: integers at their
declared widths, `bool`, `unit`, arrays; checked arithmetic with the fixed trap
results; `let`/`set`/`if`/`while`/`ret`/`call`/`region`/`match`; call frames with
region depth and block-scoped binding drops.
Proved: `step_deterministic`, `step_preserves_storeWellFormed`, `progress` for
the call-free typed subset (limits in the module header), the named trap lemmas
(`div_zero_traps`, `min_div_neg_one_traps`, `shift_width_traps`,
`index_out_of_bounds_traps`, `call_depth_traps`) and region-exit lifetime
lemmas. `Interpreter.lean` runs encoded Boofhead-0 programs by `rfl` to their
values or T0001/T0002/T0003/T0005/T0006 traps.

### `BoofheadLean/Emitted.lean` + generated module — reflected emitted C

`tools/lean_check.py` runs `BOOFHEAD_KEEP_C=1 ./boofhead build <program>` for
the checked-in programs, reads the emitted C after the generated-code marker
`typedef struct { uint8_t _pad; } boofhead_unit;`, and reflects a clearly
specified subset into `BoofheadEmitted.*` definitions in
`build/lean/generated/GeneratedEmitted.lean`:

1. **Checked arithmetic trap - `corpus/traps/overflow/main.bh`.**
   Emitted `boofhead_main` scalar statements become `emittedOverflowFunc :
   Func` (`decl`/`assign` of literals, copies, length reads, checked `arith`
   and `ret`), with runtime/output calls and stack instrumentation as opaque
   no-ops. `emitted_overflow_traps` proves its kernel run reaches
   `.trapped .overflow`.
2. **Explicit bounds checks - `corpus/traps/bounds/main.bh`.**
   Every emitted `if (idx >= len) { boofhead_bounds(idx, len, ...); }` guard
   followed by an access is reflected into `emittedBoundsSites`. Each site
   records the comparator and whether the guard/index/length match the access.
   `bounds_site_sound` proves the general semantic fact: a safe `>=` site that
   continues execution has `index < len`. Generated theorems
   `emitted_bounds_sites_nonempty`, `emitted_bounds_sites_safe` and
   `emitted_bounds_sites_sound` prove the actual emitted sites are safe.
3. **Elided bounds and checked loop - `examples/sum.bh` (`F_sum_sum`).**
   The full scalar loop reflects into `emittedSumFunc : Func` and
   `emittedSumMachine : SumMachine`; `validateSumTranslation` proves exact AST
   equality (`emitted_sum_translation_valid`), `emitted_sum_valid` checks
   `cond = lt`, `acc = add/i64`, `idx = add/u64`, `idxStep = 1` and zero
   initial values, and `sumMachine_sound` proves that for every list below
   `2^64` length whose prefix sums fit `i64`, `runSumMachine` returns exactly
   `sumInt` with no bounds or overflow trap; `emitted_sum_sound` instantiates it.
4. **Trap programs.** `divzero`, `shift`, `math_abs`, `explicit`, `bounds_str`,
   `str_scan_bounds`, `container_after_release`, `nested`, `deep` and `stack`
   reflect checked arithmetic, shift guards, `math.abs`, an explicit trap,
   string loads, the runtime `str_scan` guard, a vec shape machine and direct
   calls with the `boofhead_enter` depth guard; the theorems reach `.divzero`,
   `.shift`, `.overflow`, `.explicit`, `.bounds` and `.stack` (bounded). The
   scan, vec and call semantics are models, not the C runtime implementations.
5. **Task stack overflow - `corpus/traps/task_stack/main.bh`.** The recursive
   entry, spawn/join and runtime limits reflect to `emittedTaskStack*`;
   `recTask_traps` proves the call-depth guard fires after exactly `calls`
   frames before the u64 add overflows, and `emitted_task_stack_traps`
   proves `.trappedStack 64 64` through spawn/join (byte guard and
   scheduler not modelled).
6. **Float casts - `float_nan`, `float_range`.** Reflected `f64` declarations,
   copies, division and `boofhead_f64_to_i64` reach the NaN and out-of-range T0007 traps.

Omitted runtime calls and stack instrumentation are explicit no-op assumptions of the scalar model (see limits below); every generated theorem is about the reflected subset or named guard/loop model, not unreflected C helpers. The generated module's static statements are in `lean/EmittedProofs.lean.in`. A change in compiler-emitted C changes the reflected definitions and the template statements are rechecked by Lean, not by textual comparison.

### `BoofheadLean/VecRuntime.lean` + `PushRuntime.lean` + generated module - the real Vec C runtime

`tools/lean_check.py` extracts the actual C bodies of `boofhead_grow_cap`, `boofhead_bytes_for`, `boofhead_vec_reserve_inline`, `boofhead_vec_with_cap_inline`, `boofhead_vec_push_inline` and `boofhead_vec_release` from the runtime text pasted into the emitted program and parses them into `VecProgram` in `BoofheadLean/VecRuntime.lean`; codegen's `_inline` macros must name the reflected bodies, the runtime text must be byte-identical in every emitted program, and unsupported constructs are translation errors. `VecRuntime.lean` defines the C-subset semantics (`uint64_t` arithmetic wraps via `wrapU64`, nested calls copy-in/copy-out vector pointers, alloc/free, `boofhead_oom` as `.oom`, `memcpy` opaque) and the canonical `verifiedVecProgram`.
Proved in the generated module: `emitted_grow_cap_at_no_wrap`/`_oom`/`_zero`, `emitted_bytes_for_at_no_overflow`/`_oom`/`_mul`, `emitted_release_clears`, concrete `emitted_push_one` and `emitted_with_cap_four`. `BoofheadLean/PushRuntime.lean` proves the complete call-graph specs (`verified_grow_cap_run`, `verified_bytes_for_run`, `verified_reserve_run_spec`, `verified_push_run_no_grow`, `verified_push_run_grow`) and the universal `verified_push_preserves_shape`: from a well-formed heap and valid handle with `len <= cap`, a returning push has `len' = len + 1`, `len' <= cap' <= U64Max`, live data and a well-formed heap; no-growth keeps heap/data, growth strictly grows capacity, allocates fresh data and frees the old id. The generated module proves `emittedVecProgram = verifiedVecProgram` by `rfl` inside `emitted_push_preserves_shape` and instantiates it, so mutations in push/reserve/bytes/grow bodies fail at that theorem.
Limits of the real-runtime bridge: element data and pointer contents are not modelled; `memcpy`/`boofhead_copy_elem` are opaque; allocation is assumed successful (OOM exits as `.oom`); the heap is a set of live ids without sizes or aliasing; `Vec.data` stays an abstract id; universal domain hypotheses constrain uint64 inputs; the verified AST equality rechecks changed runtime text against the canonical shapes.

## Negative mutation tests

Every mutation must make Lean exit non-zero, and the gate also checks that the
Lean error line falls inside the named theorem's block:

Core model mutations (weakened guards / changed traces):

| mutation | expected failing theorem |
| --- | --- |
| `affine-use-after-move-allowed` | `moved_slot_rejects` |
| `affine-release-released-allowed` | `released_slot_rejects` |
| `regions-store-ignores-cap` | `store_enforces_cap` |
| `regions-escape-allows-deep` | `deep_escape_rejected` |
| `views-mut-view-alias-allowed` | `mut_after_view_rejected` |
| `views-end-statement-keeps-active` | `end_statement_drops_views` |
| `concurrency-frozen-allows-write` | `step_preserves_raceFree` |
| `concurrency-join-accepts-joined` | `join_consumes_once` |
| `concurrency-exit-skips-join` | `taskStep_preserves_wellFormed` |
| `semantics-div-skips-min-guard` | `min_div_neg_one_traps` |
| `capability-e0210-ordinary-effectful-allowed` | `step_preserves_safe` |
| `capability-e0211-ordinary-provider-call-allowed` | `step_preserves_safe` |
| `capability-e0211-ordinary-provider-value-allowed` | `step_preserves_safe` |
| `capability-e0212-root-main-call-allowed` | `step_preserves_safe` |
| `capability-e0212-root-main-value-allowed` | `step_preserves_safe` |
| `capability-provider-classified-ordinary` | `classify_provider` |
| `capability-injected-field-rejected` | `ordinary_injected_callable_field_accepted` |
| `task-stack-byte-guard-drops-lower` | `pushFrame_preserves_safe` |
| `task-stack-byte-guard-drops-upper` | `frame_fits_iff_check_frame` |

Emitted-C artifact mutations (mutated emitted C is re-reflected, then checked):

| mutation | expected failing theorem |
| --- | --- |
| `overflow-constant-254` | `emitted_overflow_traps` |
| `overflow-add-to-sub` | `emitted_overflow_traps` |
| `divzero-divisor-one` | `emitted_divzero_traps` |
| `shift-amount-seven` | `emitted_shift_traps` |
| `math-abs-constant-127` | `emitted_math_abs_traps` |
| `explicit-no-trap` | `emitted_explicit_traps` |
| `bounds-str-index-two` | `emitted_bounds_str_traps` |
| `str-scan-end-nine` | `emitted_str_scan_bounds_traps` |
| `container-index-zero` | `emitted_container_traps` |
| `bounds-comparator-gt` | `emitted_bounds_sites_safe` |
| `bounds-missing-guard` | `emitted_bounds_sites_safe` |
| `bounds-wrong-index` | `emitted_bounds_sites_safe` |
| `sum-condition-le` | `emitted_sum_valid` |
| `sum-acc-add-to-sub` | `emitted_sum_valid` |
| `sum-idx-type-u32` | `emitted_sum_valid` |
| `sum-step-two` | `emitted_sum_valid` |
| `sum-load-wrong-index` | `emitted_sum_translation_valid` |
| `task-stack-step-zero` | `emitted_task_stack_traps` |
| `task-stack-not-recursive` | `emitted_task_stack_traps` |
| `float-nan-divisor-one` | `emitted_float_nan_traps` |
| `float-range-constant-one` | `emitted_float_range_traps` |
| `vec-grow-cap-weak-overflow-guard` | `emitted_grow_cap_at_no_wrap` |
| `vec-grow-cap-no-double` | `emitted_grow_cap_at_no_wrap` |
| `vec-grow-cap-zero-seven` | `emitted_grow_cap_zero` |
| `vec-bytes-for-weak-overflow-guard` | `emitted_bytes_for_at_no_overflow` |
| `vec-bytes-for-mul-to-add` | `emitted_bytes_for_mul` |
| `vec-release-keeps-data` | `emitted_release_clears` |
| `vec-release-keeps-len` | `emitted_release_clears` |
| `vec-push-no-grow` | `emitted_push_one` |
| `vec-push-len-increment-two` | `emitted_push_one` |
| `vec-with-cap-keeps-len` | `emitted_with_cap_four` |
| `vec-reserve-keeps-cap` | `emitted_with_cap_four` |
| `vec-push-universal-no-grow` | `emitted_push_preserves_shape` |
| `vec-reserve-forgets-free` | `emitted_push_preserves_shape` |

The `vec-*` mutations edit the emitted Vec runtime text itself (inside the
named C function), so the mutated runtime is re-parsed and re-reflected before
Lean checks it.

## Assumptions and honest limits

- The Lean files prove theorems about their reference models and about the
  reflected emitted-C subset. They do **not** prove that the Boofhead compiler
  implementation (`selfhost/*.bh`) equals those models. The bridge is a
  translation-validation slice of emitted C, not a C compiler correctness
  proof.
- The emitted-C translator handles only its specified subset (scalar locals, copies, `(slice).len`, loads, checked `add/sub/mul/div/rem`, shift guards, `math.abs`, `boofhead_bounds`, `boofhead_os_trap_at`, simple `F_sum_sum` loop); unsupported shapes raise a translation error. Opaque runtime calls, `memset`, `boofhead_enter`/`boofhead_leave` and other ignored lines are no-ops in the scalar model: assumed neither to change reflected scalar bindings nor to trap before reflected statements finish. Traps inside runtime helpers (recursion/stack, tasks, vec operations, OOM) are not reflected by this scalar model; call depth is modelled by `enterFunc`, float casts by `EmittedFloat`, and the abstract vec shape machine is not the C runtime (real Vec bodies are the `VecRuntime` bridge below).
- Two separate vec bridges exist. The `Emitted.lean` one is still an abstract
  shape machine: `with_cap`, `push` and `release` update length/capacity/
  liveness, not element values; the container theorem proves the emitted
  `index >= len` guard against that model. The `VecRuntime.lean` one is the
  real C runtime: its six function bodies are parsed from the emitted C and
  the theorems are about runs of those bodies. Scalar C `uint64_t` values are `Nat` reduced modulo `2^64` at literals, arithmetic, binding and vector `len`/`cap` fields; `Vec.data` is an abstract allocation id. Limits of the real-runtime bridge: element data/pointer contents are not modelled, `memcpy`/`boofhead_copy_elem` are opaque and assumed not to change the vector shape, allocation is assumed to succeed (a failing `malloc` exits through `boofhead_oom`, modelled as `.oom`, so "if the run returns then P" is unaffected), vector pointer parameters are copy-in/copy-out (valid because these functions never retain the pointer), and the heap is a set of live allocation ids without sizes or aliasing. Universal postconditions are proved for `grow_cap`, `bytes_for`, `release` and `push` (`verified_push_preserves_shape` through `emitted_push_preserves_shape`), with domain hypotheses that original `cap`/`count`/`esize` arguments are uint64 values; `reserve`/`with_cap` concrete theorems and the full push call graph are proved in `PushRuntime.lean`.
- The `Emitted.lean` task-stack proof models the runtime's 64-call depth guard and checked u64 argument add; `TaskStack.lean` separately models the fixed 16 KiB byte-budget guard and recursive frame descent, not the scheduler, guard page or actual compiler frame sizes.
- Call-depth proofs are bounded: `stack` is checked at limit 3, not the
  runtime's 4000.
- The float bridge reads a literal as its exact decimal value and accepts only
  values representable as `mant * 2^exp` (C rounds to the nearest double), and
  models division exactly only for a NaN, zero or infinity operand or an
  integral mantissa quotient; other quotients are `stuck`, never guessed.
- Bounds-site reflection checks the syntactic guard/access pairing and
  comparator in the selected pattern, not general dataflow; the general
  soundness theorem covers the reflected `>=` guard semantics.
- The sum model interprets u64 indices as `Nat`, requires slice length below
  `2^64`, and assumes every prefix sum fits `i64` for the exact-sum theorem.
  Checked-arithmetic failure is the `evalArith` overflow trap; a proof that
  every overflowing input reports it is a direct unfolding away, not stated.
- The string-scan case models the runtime helper's bounds guard with reflected
  call arguments; it does not prove the C `boofhead_str_scan` implementation.
- The affine model is a single per-edge slot ledger: it does not model struct
  fields, `mem.swap`, control-flow joins, drop ordering or branch-sensitive
  move states at full compiler scale. The capability model is a local reference ledger, not a proof of cross-module reachability or `selfhost/checker.bh`. The region model uses symbolic depths
  and does not model resource close order or container heap runs. The view
  model tracks roots and statement summaries, not nested place evaluation order beyond root exclusivity. The concurrency models abstract the actual thread/coroutine scheduler, memory ordering, par chunk result writes and nested task implicit-region details. The par chunk geometry matches the runtime's uint64 wrap/clamp guards for uint64 inputs, but not the worker pool's atomic counter, trap capture, allocation or region barriers.
- The Boofhead-0 semantics is an executable model of a core, not a proved
  refinement of `selfhost/*.bh`: it covers scalars, arrays and the statements
  listed in its module header; calls and `match` are in the machine but outside
  the typed-progress subset; affine moves, views, containers, floats and
  concurrency are other modules or later milestones.
- Only Lean core is used. `decide`/`rfl` discharge the finite generated facts
  in the kernel; the gate rejects any `sorry`, `admit` or `axiom` in the
  project sources and checks every module with warnings as errors.
- This gate complements `tools/corpus.py`, `tools/strict.py`, the compiler
  gates and CI; it does not replace them. Central documentation and CI wiring
  stay with the orchestrator.
