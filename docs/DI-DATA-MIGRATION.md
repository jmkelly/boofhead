# Capability injection data migration

Branch `spike/capability-migrate-data` (based on `spike/capability-injection` at
`d8cfc18`). This change migrates Boofhead source fixtures, examples, evaluation
references, and benchmarks to the new default capability rule:

- Effectful builtin modules (`io`, `os`, `time`, `rand`, `par`, `task`) are called
  only inside `main` or a `provider` function.
- `provider` function names are called or used as values only inside `main` or
  another `provider` function.
- Root `main` is never called or used as a value.
- Ordinary functions receive capabilities as parameters or struct fields.

No files under `selfhost/`, `tools/`, or `SPEC.md` were changed. `docs/DI-SPIKE.md`
was not changed.

## Scope and counts

- 43 Boofhead source files migrated under `corpus/`, `examples/`, `eval/`, and
  `bench/`.
- 226 existing or new functions carry the `provider` suffix after migration:
  223 existing functions annotated and 3 new `os_trap` helpers.
- 15 ordinary functions were refactored to take an injected capability parameter:
  14 in the three bounded-discipline examples and 1 (`process_record`) in
  `bench/jq/jq.bh`.
- 4 capability structs introduced: `Trap` in three bounded-discipline examples and
  `Emitter` in `bench/jq/jq.bh`.
- 1 expectation file updated: `corpus/semantic/err_task_escape_return/expect.jsonl`.
- No expected stdout or exit behavior changed.

## Files changed by area

### Corpus runtime (14 files)

`corpus/runtime/gzip/main.bh`, `corpus/runtime/os_fs/main.bh`,
`corpus/runtime/par_trap_long/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.bh`,
`corpus/runtime/sort/main.bh`, `corpus/runtime/str_lines/main.bh`,
`corpus/runtime/str_split/main.bh`, `corpus/runtime/str_trim/main.bh`,
`corpus/runtime/task_block_pipe/main.bh`,
`corpus/runtime/task_deadline_fire/main.bh`,
`corpus/runtime/task_deadline_ok/main.bh`,
`corpus/runtime/task_print_atomic/main.bh`,
`corpus/runtime/task_region_exit_join/main.bh`,
`corpus/runtime/task_region_freeze/main.bh`,
`corpus/runtime/tcp_listen_port/main.bh`.

Pattern: effectful helpers and their constant-only caller chains were marked
`provider`. This covers output/format helpers (`show`, `show_u`, `dump`, `report`),
file and process helpers (`save`, `decompress_ok`, `file_exists`, `is_windows`,
`write_text_file`, `rejects`), and task worker functions passed to `task.spawn`
from `main` or a provider. The module helper in `par_trap_long` was marked
`provider` and continues to be called by its `main` module.

### Corpus semantic (2 files plus expectation)

`corpus/semantic/bool_unit/main.bh`: marked short-circuit print helper `bomb`
`provider`.

`corpus/semantic/err_task_escape_return/main.bh`: marked `leak` `provider` so the
task spawn error case keeps its original `E0301` behavior. The new suffix on line 9
shifts byte offsets of the error on line 10, so
`corpus/semantic/err_task_escape_return/expect.jsonl` now records `start: 149` and
`end: 150` instead of `140` and `141`. Code, file, line, column, and message are
unchanged.

### Eval references (3 files)

`eval/par-tasks/08-task-tree/ref/main.bh`, `eval/tasks/24-inventory/ref/main.bh`,
`eval/tasks/35-bank/ref/main.bh`.

Pattern: marked recursive task worker `tree` and output helpers `report`
`provider`. Public case outputs remain identical.

### Benchmarks (5 files)

`bench/du/du.bh`, `bench/fd/fd.bh`, `bench/jq/jq.bh`,
`bench/par/chunk_ranges.bh`, `bench/rg/rg.bh`.

Patterns:

- `bench/du/du.bh`: marked recursive directory walker `walk` `provider`.
- `bench/fd/fd.bh`: marked `visit_entry`, `walk`, `walk_slice`, and
  `worker_budget` `provider`; `main` still starts `walk_slice` with `task.spawn`.
- `bench/par/chunk_ranges.bh`: marked `row` `provider`; pure kernels stay ordinary
  and are passed to `par.chunks` from the provider body.
- `bench/jq/jq.bh`: marked `emit` and `run_stream` `provider`; introduced
  `struct Emitter { emit: fn(Rec) -> unit }`. `process_record` stays ordinary and
  receives `out: Emitter`, calls `out.emit(r)` indirectly, and `main` builds
  `Emitter { emit: emit }` and threads it through `run_stream`.
- `bench/rg/rg.bh`: marked 19 effectful or effect-calling functions `provider`
  (`scan_lines`, `scan_file`, `scan_bytes`, `read_file`, `read_text`,
  `collect_paths`, `scan_stride`, `scan_roots`, `tree_workers`, `tree_has_match`,
  `tree_print_lines`, `tree_scan_file`, `tree_scan_dir`, `tree_scan_job`,
  `expand_dir_children`, `expand_top_job`, `flatten_into`, `flatten_leaves_job`,
  `tree_scan_lists_job`).

Incidental validation fixes in these two benchmark files, needed because both
already failed `./boofhead check` on this checkout before capability migration:

- `bench/jq/jq.bh`: renamed the local `Buf` variable `buf` in `parse_string` to
  `bld` so it no longer shadows module `buf` under the callable-field lexical
  shadow rule.
- `bench/rg/rg.bh`: changed `tree_has_match`, `tree_print_lines`, and
  `tree_scan_file` to take `path: view Buf`, added the `buf_find` view helper, used
  statement-scoped `buf.view` expressions instead of storing a buffer view in a
  `let`, and reused a `Buf` in `tree_scan_lists_job`. These preserve the tree scan
  output and avoid copying chunk data.

### Examples (1 file) and comparison examples (18 files)

`examples/webserver.bh`: marked `root_ok`, `safe_rel`, `send_error`, `respond`,
and `handle` `provider`; `main` still spawns `handle` with `task.spawn`.

Comparison examples:

- `examples/comparison/cleanarch_todo/main.bh`: marked the failing-diagnostic helper
  `fail_with`, the expectation helpers, and the 144 test-harness functions that
  reach them `provider`. This preserves stderr diagnostics and `test.fail` exit
  behavior without threading a reporter parameter through 144 test entry points.
  Domain functions not on an effect path remain ordinary.
- `examples/comparison/disciplines/bounded/rate.bh`,
  `examples/comparison/disciplines/bounded_roundtrip/main.bh`, and
  `examples/comparison/disciplines/bounded_effects_roundtrip/main.bh`: introduced
  `struct Trap { fail: fn(str) -> unit }` and a provider `os_trap` helper wrapping
  `os.trap`. `requireIn` and the numeric helpers that call it stay ordinary and
  receive `trap: Trap`; `main` constructs `Trap { fail: os_trap }` and passes it
  through `scale`, `half`, `quarter`, `all`, `share`, `tithe`, and `tenth` as
  applicable.
- `examples/comparison/docs/error_checkout.bh`,
  `error_result_badge.bh`, `error_try_sheets.bh`, `flavor_pricing.bh`,
  `flavor_shape_area.bh`, `guarantees_bounded_percent.bh`, `keyword_fn.bh`,
  `memory_ownership_lists.bh`, `operator_divide.bh`, `testing_checkout.bh`: marked
  the single output helper in each file `provider` (`describe`, `badge`, `show`,
  `print_f64_point`, `greet`, `print_list`, `tap`).
- `examples/comparison/handlers/handlers.bh`, `open_rows.bh`, `staged_rows.bh`:
  marked output helpers `greet`, `live_work`, `test_work`, `describe` `provider`.
- `examples/comparison/wasm/hello.bh`: marked `real_world` and `dry_run`
  `provider`.

## Validation

All commands were run from the worktree root.

- `python3 tools/corpus.py -j 8`: 214 cases, 214 passed, 0 failed.
  This includes every migrated corpus case and the updated
  `err_task_escape_return` expectation.
- `python3 tools/comparison.py --check --skip-lean`: PASS; positive ports 61/61
  matched expected outputs; failscompilation OK; docs coverage OK; Lean skipped.
- `./boofhead check` on all 41 directly checkable changed `.bh` files: all passed.
  The remaining changed files are the module-only `par_trap_long` helper, checked
  through its `main` corpus case, and the expected-error
  `err_task_escape_return` case, checked through the corpus harness.
- Eval public cases run with `./boofhead run <ref> < public/case-*.in`: all
  matched for `24-inventory`, `35-bank`, and `08-task-tree`.
- Benchmark smoke runs passed: `bench/par/chunk_ranges.bh`; `bench/jq/jq.bh -- ndjson`
  on a sample JSON file; `bench/du/du.bh`, `bench/fd/fd.bh`, and `bench/rg/rg.bh`
  (`scan` and `tree`) on a sample directory/list; `examples/webserver.bh` with an
  invalid root printed `invalid document root` and exited 1.
- Static scan: custom lexer-based scanner (comments, strings, byte literals, module
  imports, function bodies, provider and main markers, local shadowing, imported
  provider tables) over all `.bh` files under `corpus/`, `examples/`, `eval/`, and
  `bench/`. Final result: 6 findings, all in excluded fixtures owned by the other
  agent; 0 findings in migrated files.
- `git diff --check`: clean.

## Residual files intentionally left

- `corpus/semantic/ambient_builtin/main.bh`,
  `corpus/semantic/ambient_main_call/main.bh`,
  `corpus/semantic/ambient_main_value/main.bh`,
  `corpus/semantic/ambient_provider_call/main.bh`,
  `corpus/semantic/ambient_provider_value/main.bh`: owned by the other agent as
  ambient/capability fixtures; intentionally retain their old-mode negative or
  provider examples.
- `corpus/semantic/callable_field_shadow/main.bh`: owned by the other agent and
  excluded from this migration. Static scan notes its `module_now` helper still
  calls `time.mono()` outside `main` or a provider body; left untouched.
- `corpus/semantic/fnptr*`, `corpus/semantic/err_fnptr*`,
  `corpus/semantic/callable_field*`, `corpus/semantic/err_callable_field*`:
  owned by the other agent; no changes made.
- `examples/di_clock.bh` and `examples/di_app.bh`: already comply; untouched.
- All other files under `corpus/`, `examples/`, `eval/`, and `bench/`: their
  effectful calls already occur only in `main`, so no migration was needed.
- `python3 tools/speclint.py`: 9553 checks, 0 failures.
- `python3 tools/priming.py`: all document and duplication checks pass except the
  registration check for the new `docs/DI-DATA-MIGRATION.md`. Adding that
  registration belongs to `tools/priming.py`, which this task excludes from edits.
