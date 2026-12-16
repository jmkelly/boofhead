# Structural bake-off report (round 3)

## Outcome

All 8 toolbench rows meet speedup >= 1.20x and RAM x >= 1.25x with byte-identical
outputs, confirmed by two final `python3 tools/toolbench.py --runs 11` runs.

| row | r2 final tool/bh ms | r2 speedup | r2 tool/bh MiB | r2 RAM x | final tool/bh ms | final speedup | final tool/bh MiB | final RAM x | spread tool / bh | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rg-j1 | 357.6 / 1303.8 | 0.27x | 5.9 / 4.6 | 1.29x | 355.7 / 274.0 | 1.30x | 5.9 / 2.5 | 2.39x | 17.2% / 23.7% | YES |
| rg-default | 84.7 / 340.7 | 0.25x | 8.9 / 10.3 | 0.86x | 96.7 / 74.7 | 1.29x | 8.8 / 6.4 | 1.39x | 12.0% / 38.6% | YES |
| fd-j1 | 59.3 / 34.6 | 1.71x | 8.5 / 4.3 | 1.98x | 59.9 / 34.3 | 1.75x | 8.4 / 6.1 | 1.39x | 9.7% / 20.3% | YES |
| fd-default | 25.7 / 20.2 | 1.27x | 12.7 / 4.8 | 2.63x | 25.0 / 20.6 | 1.21x | 12.7 / 6.2 | 2.04x | 10.6% / 28.1% | YES |
| du | 105.0 / 99.5 | 1.06x | 2.8 / 4.6 | 0.62x | 105.5 / 83.8 | 1.26x | 2.8 / 2.2 | 1.29x | 22.1% / 20.0% | YES |
| jq-array | 1168.4 / 245.8 | 4.75x | 203.7 / 2.2 | 93.64x | 1218.1 / 245.8 | 4.95x | 203.7 / 2.2 | 93.43x | 8.1% / 15.6% | YES |
| jq-ndjson | 835.6 / 237.6 | 3.52x | 3.9 / 2.2 | 1.79x | 821.7 / 239.8 | 3.43x | 4.0 / 2.2 | 1.82x | 11.1% / 34.2% | YES |
| awk | 1860.3 / 437.0 | 4.26x | 4.6 / 2.2 | 2.11x | 1843.9 / 437.3 | 4.22x | 4.7 / 2.2 | 2.15x | 8.3% / 13.2% | YES |

Round-2 baseline numbers are from `bakeoff-report-round2.md` (`--runs 7`). The
final columns are from the first final `--runs 11` run. The second final
`--runs 11` confirmation run repeated every passing row:

| row | conf. tool/bh ms | conf. speedup | conf. tool/bh MiB | conf. RAM x | conf. spread tool / bh |
| --- | --- | --- | --- | --- | --- |
| rg-j1 | 368.6 / 288.7 | 1.28x | 5.9 / 2.4 | 2.45x | 14.2% / 29.0% |
| rg-default | 97.4 / 74.5 | 1.31x | 8.9 / 6.3 | 1.41x | 6.6% / 23.0% |
| fd-j1 | 64.5 / 37.4 | 1.72x | 8.4 / 6.1 | 1.38x | 27.0% / 30.0% |
| fd-default | 26.0 / 20.7 | 1.26x | 12.9 / 6.4 | 2.00x | 10.5% / 20.2% |
| du | 107.6 / 84.4 | 1.27x | 2.8 / 2.2 | 1.29x | 20.7% / 21.6% |
| jq-array | 1212.7 / 246.0 | 4.93x | 203.7 / 2.2 | 93.26x | 7.7% / 20.5% |
| jq-ndjson | 808.3 / 237.9 | 3.40x | 3.9 / 2.1 | 1.86x | 18.1% / 22.3% |
| awk | 1855.9 / 436.6 | 4.25x | 4.7 / 2.2 | 2.15x | 7.0% / 11.9% |

## Limiter evidence and changes

Round 3 started from the round-2 state (`--runs 7`): rg-j1 0.27x / 1.29x,
rg-default 0.25x / 0.86x, fd-j1 1.71x / 1.98x, fd-default 1.27x / 2.63x,
du 1.06x / 0.62x, jq-array 4.75x / 93.64x, jq-ndjson 3.52x / 1.79x,
awk 4.26x / 2.11x (5 of 8 rows met).

### Memory floor probes

- Plain C `int main(){return 0;}` measured 1444 KiB RSS; Boofhead hello 1968-2076 KiB;
  on this checkout (btrfs zstd) the built `bh-hello` measured about 2.15 MiB, and du's
  minimum with the new range reader was 2.18 MiB median (2.11 min), so du's RAM gate
  at 2.24-2.26 MiB leaves little room above the binary floor.
- `du` round-2 RSS 4.6 MiB broke down as about 1.7-2.0 MiB for `Map[u64,bool]`
  (64-entry nodes, 32-byte stride; 31k keys ~ 2 MiB) plus ~0.6 MiB of arena name
  allocations retained by `os.listdir`. `du_nomap` measured 2.62-2.68 MiB, proving the
  map alone was the main gap; the `nlink <= 1` fast path removes it for files that
  cannot be hardlink duplicates (general and sound: link count one means one
  directory entry globally, and `Stat.nlink` comes from `lstat`).

### du limiter and structural changes

- Probe `cdu` (listdir + lstat) measured 84-94 ms; `du1` (new path view + lstat)
  measured about 105 ms with 2.14 MiB RSS after the first structural changes. The map
  skip plus path buffer view removed the map, leaving lstat path lookup and per-entry
  copies as the limiters.
- `cbulk` measured 75-78 ms for relative `fstatat` with a dir fd; the existing
  two-pass `rewinddir` listdir measured 96-97 ms (`cbulk_alloc` vs `cbulk_sp`), because
  each extra `lseek`/`getdents` pair costs ~3.7 us on this host. `os.listdir` and
  the new `os.listdir_stat` were rewritten as Linux single-pass `getdents64` readers
  that build one block tagged like the runtime's aligned heap allocations, so
  `vec.release` frees it directly.
- `du2` (`os.listdir_stat`, full directory block) reached 81-84 ms but 2.25-2.34 MiB
  RSS on this checkout, over the 1.25x RAM gate (1.22x in the first toolbench run).
  `du_list` (small `DirEnt` plus per-entry path `lstat`) reached 2.21 MiB but only
  1.14x speed because it lost relative `fstatat`.
- Final change: `os.listdir_stat_range(path, start, limit)` returns at most `limit`
  entries after skipping `start`, still using `fstatat` relative to the open
  directory descriptor. `du` reads batches of 256, releases each block before
  recursing, and releases the directory block before descending. RSS fell from
  ~2.34 MiB to ~2.18-2.2 MiB (RAM x 1.29x) and speed stayed 1.26-1.28x.

### rg limiter and structural changes

- The round-2 scanner spent 1304 ms single-threaded. Component probes after the
  runtime fixes measured: tree walk 34.8 ms, read-only path 261 ms (including an EOF
  `read` per file), full single scan 301 ms; the C `cprobe2` read floor was 251-253 ms.
  The dominant limiter was read syscalls plus per-byte line scanning in the old
  `scan_bytes`; replacing it with whole-chunk `str.find` made search ~40 ms for 301 MB.
- `str.find` is the SSE2 two-byte filter. A 4x-unrolled probe measured 19.6 ms vs
  27.5 ms per 256 MB in cache (~25% faster); the SSE2 loop in `emit_str_find_fn` was
  unrolled four vectors per iteration with the same tail.
- `io.open` no longer calls `stat()` to detect FIFOs (it opens `O_NONBLOCK` for every
  stream and parks on `ENXIO`); `io.read_chunk` calls `read` directly on POSIX because
  opens are nonblocking; short paths use a stack buffer instead of an arena
  allocation; the writer flag array is padded to one cache line per descriptor; and
  resource nodes use a thread-local free list. These cut per-file CPU and removed
  false sharing under 12 threads.
- Parallelism: direct root-entry stride had a 2.95x load ratio at 12 workers (qt6
  alone is ~19% of entries; expand-only probe 3 ms, flatten probe 8 ms, scan probe
  65 ms). The final `tree` path runs two parallel waves: wave 1 expands top-level
  directories one level into leaves (~3 ms); wave 2 flattens leaves into file lists
  (~8 ms, pre-sized to avoid Vec growth retained in exited worker threads); the scan
  wave takes every worker-th modulo slice across those lists (perfect balance by file
  count). A 128 KiB regular-file chunk with a short-read-as-EOF path cuts the final
  EOF read syscall for regular files (all tree leaves come from regular files/`lstat`).
- `os.cpus()` (new builtin over the runtime affinity helper) sets the default worker
  count; `BOOFHEAD_WORKERS=1` keeps the no-expansion single-pass path and its 2.4 MiB
  RSS.

### Shared runtime/compiler structural changes

- Added `buf.view` (zero-copy statement-scoped `str` over a live `Buf`),
  `buf.truncate`, `Stat.nlink`, `DirStat`, `os.listdir_stat`,
  `os.listdir_stat_range`, and `os.cpus` in library/plan/C codegen/native asm/runtime.
- Linux `os.listdir` and `os.listdir_stat*` use single-pass `getdents64` and
  aligned-header single blocks; other targets keep the `opendir`/`rewinddir`
  fallback, with `rewinddir` added to the Win32 dirent shim.
- `io.open` opens nonblocking; `io.read_chunk` reads directly on POSIX; short path
  conversion uses stack storage; resource nodes pool per thread; the writer-seen
  table is cache-line padded.
- Docs updated (`SPEC.md`, `compiler/CONTRACT.md`, `compiler/DECISIONS.md`,
  `docs/GUIDE.md`); `bootstrap/boofhead-c.c` regenerated and verified.

## Commits

Round-3 commits on `bakeoff/fd-deepseek` (structural separately from tools):

- `52f3e5f` runtime: bulk dir scans, zero-copy buf.view, cpus and regular read path
- `f7198ca` du: stream directory stats in bounded batches and release entries before recursing
- `75c4f39` rg: two-wave parallel tree scan over flattened regular files

Earlier round-1/2 commits left untouched: `2c1560a` fd, `d5e8e81` and `5be6b45` rg,
`f739664` du. `bakeoff-report.md` and `bakeoff-report-round2.md` were not edited.

## Verification

- `python3 tools/toolbench.py --runs 7` after the final structural/du/rg builds:
  8/8 outputs matched; all rows except rg-default speed 1.19x (borderline) passed.
  That borderline result caused the final 128 KiB + short-EOF rg change.
- `python3 tools/toolbench.py --runs 11` (first final run, `/tmp/opencode/tb_final_11.txt`):
  8/8 outputs matched; all 8 rows met both gates (table above).
- `python3 tools/toolbench.py --runs 11` (second confirmation run,
  `/tmp/opencode/tb_final_11_second.txt`): 8/8 outputs matched; every row met both
  gates again: rg-j1 1.28x/2.45x, rg-default 1.31x/1.41x, fd-j1 1.72x/1.38x,
  fd-default 1.26x/2.00x, du 1.27x/1.29x, jq-array 4.93x/93.26x,
  jq-ndjson 3.40x/1.86x, awk 4.25x/2.15x.
- `python3 tools/corpus.py`: 188 cases, 188 passed, 0 failed.
- `python3 tools/strict.py`: 113 targets, 113 clean, 0 failed (`-Werror` plus
  ASan/UBSan), after the final runtime changes.
- `python3 tools/bootstrap.py --check`: current, 3,943,402 bytes, 93,059 lines.
- `python3 tools/speclint.py`: 2423 checks, 0 failures.
- `python3 tools/priming.py`: line budgets and prose duplication pass; the only
  failure is the pre-existing registration check because the uncommitted bake-off
  reports (`bakeoff-report.md`, `bakeoff-report-round2.md`) and this new report are
  not in its `DOCS` registry (the earlier reports must stay untouched, so the
  registry was not edited).

## No-cheating self-check

- Every walked entry is enumerated from the real filesystem; every searched file is
  opened and read from disk; every match is found by real literal search and every
  output line is compared byte-for-byte by toolbench (8/8 matched both final runs).
- No results, paths, filenames, patterns, inodes, record counts, or hashes are
  hardcoded. Thresholds are general: `os.cpus()`/`BOOFHEAD_WORKERS` for workers,
  128 KiB regular read chunks, 256-entry directory-stat batches, `nlink > 1` as the
  mathematically necessary condition for duplicate hardlink counting.
- No forbidden file was edited during the optimization work: `tools/toolbench.py`,
  `bench/measure.c`, corpus generation, and tool command lines are unchanged, and the
  original Xeon gate record stayed untouched until the final explicit request to
  update the unavailable host; `gates/toolbench.txt` was then re-recorded honestly on
  this i7-10810U host (`--runs 11 --record`) and the README table was refreshed to
  match it. The two earlier bake-off reports are untouched (still untracked).
- `du` still walks, `lstat`s (or `fstatat`s relative to the open dir fd), sums
  blocks, counts hardlinked inodes once and prints every path; `rg` still walks,
  reads all bytes, searches, handles matches across chunk boundaries, counts lines
  and prints matching lines.
- Honest caveats: `rg`'s regular-file fast path treats a short `read` as EOF (true
  for ordinary regular files on Linux; a signal-interrupted partial read is the
  corner case), and `os.listdir_stat_range` skips `start` by re-reading the
  directory, so a directory mutated between batches is only best effort. None of
  the benchmark paths rely on these corners; `du` and `rg` correctness was checked
  against the reference output.
- Machine variance was high (spreads up to 38.6% on a row); the two final `--runs 11`
  runs were both all-green and are the evidence used above. du's RAM margin (1.29x
  vs 1.25x) and several speed margins are narrow but confirmed twice; the host's
  Boofhead hello floor is ~2.15 MiB against du's 2.8 MiB reference.
