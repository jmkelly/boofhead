# Toolbench optimization contract

This file is the shared contract for agents optimizing Boofhead tool implementations in
`bench/<tool>/`. Keep it outside the delegates' write scope.

## Goal

Make the Boofhead implementation faster than the original tool on its `gates/toolbench.txt`
row. The six summary rows are the target: `grep-j1`, `find-j1`, `du`, `jq-array`,
`jq-ndjson`, `awk`. The `grep-par` and `find-par` rows are informational because the
Boofhead tools are single-threaded; treat them as a stretch goal only after the target is
met.

## Measure

Run `python3 tools/toolbench.py --runs 7` from the worktree. Never pass `--skip-build`.
Use medians with run count and spread. Name the limiter before changing code. Do not trust
one run.

## Cheating is out of scope

Do not hardcode, cache, or precompute outputs. Do not special-case `/usr/include`, the
patterns `sockaddr_storage` or `struct`, specific paths, filenames, sizes, inode numbers,
record counts, or corpus hashes. Do not feed a manifest or file list to the program. Do not
skip the real directory walk, file reads, parsing, or search. Do not weaken output comparison.
The gate note claiming both fd and Boofhead lstat every entry is false. fd uses `d_type` from
`getdents64`. Equivalence means the same observable work and output, so a general dirent-type
facility with an `lstat` fallback is legitimate. Do not edit `tools/toolbench.py`,
`bench/measure.c`, corpus generation, the tool commands, or `gates/toolbench.txt` except with an
honest `--record` after the final change.

## Verify

Output must match the original tool under the harness comparison. Run `python3 tools/corpus.py`
after the final change. Commit each accepted round with a clear message. Report exact files,
limiter, before and after medians, and whether the target is met. Say so plainly when a
target is not met.

## Stacking

One tool per worktree. Do not touch another tool's bench. Do not merge other branches.
Report shared runtime or compiler edits explicitly so the integrator can resolve them.
