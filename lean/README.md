# Boofhead Lean 4 proof gate

This directory is a self-contained Lean 4 Lake project pinned to
`leanprover/lean4:v4.25.0` with no Mathlib, no external packages and no network access at check time.
It formalizes core Boofhead safety/reasoning invariants and reflects a clearly specified subset of the C emitted by the checked-in `./boofhead` compiler into Lean, so the bridge proves properties of compiler output rather than hand-written copies alone.

The gate entry point is `tools/lean_check.py`:

```sh
export PATH="$HOME/.elan/bin:$PATH"
python3 tools/lean_check.py --check
python3 tools/lean_check.py --record    # also writes gates/LEAN.txt
```

`--check` builds the Lean library, checks every core module with
`-DwarningAsError=true`, compiles the selected Boofhead programs, generates the
reflected Lean module, checks it, and runs all negative mutation tests. It exits 0 only if every check passes and every mutant is rejected.
`--record` does the same and records the exact compiler/Lean hashes, reflected
values and results in `gates/LEAN.txt`.

Generated and mutation artifacts live under `build/lean/` (already ignored by the repository) and `lean/.lake/` is ignored by `lean/.gitignore`.
No compiler source, bootstrap C, or central documentation is changed by this gate.

## Proof pattern

The gate uses a two-layer proof pattern. The core models are small decidable
transition systems: each keeps an invariant (`Valid` or `WellFormed`), a
reference step function that rejects failed guards with `none`, preservation
theorems, path lifting, and concrete bad-trace theorems. The mutation discipline copies the Lean model, weakens one guard textually, requires Lean to fail, and requires the error to land in the named theorem the mutation violates.

The emitted-code bridge reflects actual compiler output into Lean definitions,
keeps the static statements in a committed proof template, and requires the
reflected definitions to satisfy them. In this project `lean/EmittedProofs.lean.in`
is that template; `tools/lean_check.py` writes
`build/lean/generated/GeneratedEmitted.lean` from the actual emitted C, inserts
the template, and runs Lean. Emitted-code mutations are applied to the emitted C text, re-reflected through the same translator, and must fail at the named theorem.
The split between proving a model of a rule and proving statements about emitted code keeps honest limits rather than claiming compiler-wide coverage.

## What is checked

### `BoofheadLean/Affine.lean` — affine moves and consuming release

Model: binding slots with `empty`, `owned token`, `moved token` and `released token` states, an issued-token list for freshness, and a reference `step` for `bind`, `move`, `use`, `release`.
`WellFormed` = every recorded token was issued and at most one slot owns a token.

Proved:

- `step_preserves_wellFormed`: every accepted action preserves token
  freshness/issuance and unique ownership.
- `moved_slot_rejects` and `released_slot_rejects`: a moved or released slot
  rejects `use`, `release` and `move`.
- `use_requires_owned`, `release_requires_owned`,
  `move_requires_owned_empty`, `move_transfers_owner`,
  `moved_owner_usable`, `accepted_use_owned`: consuming a value or releasing it
  requires ownership, and a move transfers the token leaving the source moved.
- Concrete traces: `use_after_move_rejected`, `double_release_rejected`,
  `use_after_release_rejected`, `move_after_release_rejected`,
  `moved_twice_rejected`, `move_into_occupied_rejected`,
  `duplicate_token_bind_rejected` (traces are accepted only when the guard
  holds).

### `BoofheadLean/Regions.lean` — allocation depth and escape (`k <= j`)

Model: current region depth, bindings carrying a declared capacity depth and
optional `(allocation id, value depth)`, and live allocations with their
allocation depths. Actions are `enter`, `exit`, `declare`, `alloc`, `store`,
`escape`. The `store` guard is exactly `value depth <= destination capacity`
and `escape` is `value depth <= destination depth`; `exit` frees allocations
deeper than the enclosing depth and drops bindings declared inside the region.
`WellFormed` includes scope, capacity and liveness invariants.

Proved:

- `initial_wellFormed`, `step_preserves_wellFormed`: every accepted action
  preserves scope/capacity/liveness.
- `store_enforces_cap`, `escape_rule`: accepted store/escape implies `k <= j`.
- `no_dangling_after_exit`: after a region exit every surviving binding's
  value refers to a live allocation at depth at most the enclosing depth.
- Concrete/negative traces: `deep_escape_rejected` (depth 1 to 0),
  `deep_store_rejected`, `equal_depth_escape_accepted`,
  `same_depth_store_accepted`, `exit_drops_deep_binding`,
  `exit_keeps_shallow_binding`.

### `BoofheadLean/Views.lean` — statement-scoped views and exclusivity

Model: per-root `Summary` of access kinds in the current statement
(`copyArg`, `viewArg`, `mutArg`), updated by `Summary.add`; sessions clear all
summaries at `beginStmt`/`endStmt`. `AllExclusive` says no summary has both a
mut and a view. Storing or returning a view is rejected.

Proved:

- `empty_exclusive`, `step_preserves_exclusive`: accepted transitions preserve
  exclusivity for every root.
- `two_mut_same_root_rejected` (E0401), `mut_after_view_rejected` and
  `view_after_mut_rejected` (E0402).
- `store_view_rejected`, `return_view_rejected`,
  `end_statement_drops_views`: views cannot be stored/returned and the next
  statement starts with no active view.
- Two views of one root and disjoint mut/view roots are accepted:
  `two_views_same_root_accepted`, `disjoint_mut_and_view_accepted`.
- Concrete rejection traces: `alias_mut_trace_rejected`,
  `alias_mut_view_trace_rejected`, `stored_view_trace_rejected`.

### `BoofheadLean/Concurrency.lean` — Frozen sharing and task/region join

Two independent models from SPEC sections 5.7, 9.1 and 10.2:

1. **Frozen sharing / pure kernels.** Locations have `frozen`, an optional
   exclusive `writer` and frozen `readers`; `freeze` consumes a mutable value,
   shared reads and pure `kernelRead` require `frozen = true`, and mutable
   writes require not frozen, no writer and no readers. Proved:
   `initial_raceFree`, `step_preserves_raceFree`, `frozen_never_written`,
   `kernel_read_requires_frozen`, `write_requires_mutable`,
   `second_write_rejected`, plus concrete traces
   `write_after_freeze_rejected`, `frozen_shared_reads_accepted`,
   `kernel_read_mutable_rejected`, `read_while_writing_rejected`,
   `write_end_then_freeze_accepted`.
2. **Task join and region join.** A region stack and task table; `spawn` adds
   a pending task in the current region, `join` consumes a pending handle,
   `enterRegion` pushes a region, `exitRegion` pops the innermost non-root
   region and marks every pending task owned by it joined. Proved:
   `initial_taskWellFormed`, `taskStep_preserves_wellFormed` (every pending
   task belongs to a live region), `join_consumes_once`, `joined_task_rejected`,
   `exit_joins_region_tasks` (exiting a region joins every task owned by it),
   plus concrete traces `exit_joins_child_then_second_join_rejected`,
   `root_task_survives_child_exit_accepted`, `double_join_trace_rejected`,
   `exit_root_region_rejected`.

### `BoofheadLean/Emitted.lean` + generated module — reflected emitted C

`tools/lean_check.py` runs `BOOFHEAD_KEEP_C=1 ./boofhead build <program>` for
nine checked-in programs, reads the emitted C after the generated-code marker
`typedef struct { uint8_t _pad; } boofhead_unit;`, and reflects a clearly
specified subset into `BoofheadEmitted.*` definitions in
`build/lean/generated/GeneratedEmitted.lean`:

1. **Checked arithmetic trap — `corpus/traps/overflow/main.bh`.**
   The scalar statements of emitted `boofhead_main` are translated into
   `emittedOverflowFunc : Func` (`decl`/`assign` of scalar literals, copies,
   length reads, checked `arith` calls and `ret`). Runtime/output calls and
   stack instrumentation are omitted as opaque no-ops in this scalar slice.
   `runFunc emptySlices emittedOverflowFunc` is executed by Lean's kernel;
   `emitted_overflow_traps` proves it reaches `.trapped .overflow`
   (`runFunc emptySlices emittedOverflowFunc = .trapped .overflow`).
2. **Explicit bounds checks — `corpus/traps/bounds/main.bh`.**
   Every emitted `if (idx >= len) { boofhead_bounds(idx, len, ...); }` guard
   followed by an access is reflected into `emittedBoundsSites`. Each site
   records the comparator and whether the guard/index/length match the access.
   `bounds_site_sound` proves the general semantic fact: a safe `>=` site that
   continues execution has `index < len`. Generated theorems
   `emitted_bounds_sites_nonempty`, `emitted_bounds_sites_safe` and
   `emitted_bounds_sites_sound` prove the actual emitted sites are safe.
3. **Elided bounds and checked loop — `examples/sum.bh` (`F_sum_sum`).**
   The full scalar loop is reflected into `emittedSumFunc : Func`, including
   the slice length, loop condition, bounds-elided slice load, checked i64
   accumulator add, checked u64 index increment and return, and into
   `emittedSumMachine : SumMachine`. `validateSumTranslation` proves exact
   AST equality between the reflected function and the machine's extracted
   variable ids, expressions, types and operators
   (`emitted_sum_translation_valid`). `emitted_sum_valid` checks
   `cond = lt`, `acc = add/i64`, `idx = add/u64`, `idxStep = 1`, initial
   values zero. `sumMachine_sound` (from `BoofheadLean.Emitted`) proves: for
   every list `xs` with length below `2^64` whose every prefix sum fits in
   `i64`, `runSumMachine emittedSumMachine xs` returns exactly
   `sumInt xs`; the bounds-elided load is checked and no bounds or overflow
   trap occurs. `emitted_sum_sound` instantiates that theorem for the actual
   emitted machine.
4. **Straight-line trap programs.** `corpus/traps/divzero`, `shift`,
   `math_abs`, `explicit` and `bounds_str` reflect checked division, shift
   guards, `math.abs`, `boofhead_os_trap_at` and a string load; the first
   four reach `.divzero`, `.shift`, `.overflow`, `.explicit` and the last
   (`emittedBoundsStrFunc`) traps `.bounds` for any length-3 string contents.
5. **Container shape and vec bounds — `corpus/traps/container_after_release/main.bh`.**
   The vec calls feed a small abstract shape machine beside the scalar
   environment: `VecEntry` carries length, capacity and a released flag, and
   `vecDecl`/`vecPush`/`vecRelease` model `with_cap`, `push` and `release`.
   The program releases one vector, creates a fresh one, pushes once (length
   1), then indexes 2 through the emitted `>=` guard; `emitted_container_traps`
   proves `.trapped .bounds`.

The generated module's static statements are in `lean/EmittedProofs.lean.in`.
A change in compiler-emitted C changes the reflected definitions and the
template statements are rechecked by Lean, not by textual comparison.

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
| `container-index-zero` | `emitted_container_traps` |
| `bounds-comparator-gt` | `emitted_bounds_sites_safe` |
| `bounds-missing-guard` | `emitted_bounds_sites_safe` |
| `bounds-wrong-index` | `emitted_bounds_sites_safe` |
| `sum-condition-le` | `emitted_sum_valid` |
| `sum-acc-add-to-sub` | `emitted_sum_valid` |
| `sum-idx-type-u32` | `emitted_sum_valid` |
| `sum-step-two` | `emitted_sum_valid` |
| `sum-load-wrong-index` | `emitted_sum_translation_valid` |

## Assumptions and honest limits

- The Lean files prove theorems about their reference models and about the
  reflected emitted-C subset. They do **not** prove that the Boofhead compiler
  implementation (`selfhost/*.bh`) equals those models. The bridge is a
  translation-validation slice of emitted C, not a C compiler correctness
  proof.
- The emitted-C translator deliberately handles only a specified subset:
  scalar locals, copies, `(slice).len`, slice loads, checked `add/sub/mul/div/rem`
  calls, shift guards, `math.abs`, explicit `boofhead_bounds` guards,
  `boofhead_os_trap_at` and the simple `F_sum_sum` loop shape. Opaque runtime
  calls and stack instrumentation are omitted from the scalar model; they are
  assumed not to change reflected scalar bindings or trap. Unsupported
  constructs raise a translation error rather than being silently accepted.
  Traps raised inside runtime helpers (float casts, recursion/stack, tasks)
  are not yet reflected.
- The vec bridge is an abstract shape machine: `with_cap`, `push` and
  `release` update length/capacity/liveness, not element values. The container
  theorem proves the emitted `index >= len` guard against that model; it does
  not prove the C runtime's `boofhead_vec_push`, `_with_cap` or `_release`
  implementations, allocation, or the data they store.
- Bounds-site reflection checks the syntactic guard/access pairing and
  comparator in the selected printed pattern; it is not a general dataflow
  analysis of arbitrary emitted C. The general soundness theorem covers the
  reflected `>=` guard semantics; the concrete corpus case is simple.
- The sum model interprets u64 indices as `Nat`, requires slice length below
  `2^64`, and assumes every prefix sum fits `i64` for the exact-sum theorem.
  Checked-arithmetic failure is represented by the `evalArith` overflow trap
  in the semantics; a proof that every overflowing input reports the trap is a
  direct unfolding away but not stated as a separate theorem.
- The affine model is a single per-edge slot ledger: it does not model struct
  fields, `mem.swap`, control-flow joins, drop ordering or branch-sensitive
  move states at full compiler scale. The region model uses symbolic depths
  and does not model resource close order or container heap runs. The view
  model tracks roots and statement summaries, not nested place evaluation
  order beyond root exclusivity. The concurrency models abstract the actual
  thread/coroutine scheduler, memory ordering, par chunk result writes and
  nested task implicit-region details.
- Only Lean core is used. `decide`/`rfl` discharge the finite generated facts
  in the kernel; the gate rejects any `sorry`, `admit` or `axiom` in the
  project sources and checks every module with warnings as errors.
- This gate complements, and does not replace, `tools/corpus.py`,
  `tools/strict.py`, the compiler gates or CI. The orchestrator owns central
  documentation and CI wiring; this change intentionally keeps all docs in
  `lean/README.md`.
