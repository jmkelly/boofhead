# fd bake-off report — 2026-12-16

Model: `opencode/deepseek-v4.1-flash-free@high`

- Start (T0): `2026-12-16T06:10:15Z`
- End (report written): `2026-12-16T06:20Z`
- Elapsed: ~10 min of a 30 min box (stopped editing at T0+9 because every
  remaining lever needs shared-runtime changes; the two goals are not reachable
  from `bench/fd/fd.bh`, see "Limiter").

Host for both runs below: `Intel(R) Core(TM) i7-10810U, 12 logical CPUs,
kernel 7.3.6-11-omarchy, load 3.87`, cc GCC 16.2.1, fd 10.5.2.
That is **not** the host in `gates/toolbench.txt` (Xeon E5-2697 v2, 24 CPUs).
A second agent was measuring on this machine at the same time, so spreads are
wide and the tool's own median moved 72.8 -> 59.3 ms between my two runs with no
change to fd.

## fd-j1 (BOOFHEAD_WORKERS=1, pattern `struct`, tree `/usr/include`)

| | tool ms | bh ms | speedup | tool MiB | bh MiB | RAM x |
|---|---|---|---|---|---|---|
| baseline (before change) | 72.8 | 39.3 | 1.85x | 8.4 | 4.7 | 1.80x |
| final (after change) | 59.3 | 35.0 | 1.70x | 8.5 | 4.3 | 1.96x |

Spreads, `runs: 7`, median, 1 warm-up, tool then boofhead alternating:

- baseline tool 32.8/72.8/84.9 ms (spread 71.5%), RSS 8.4/8.4/8.6 MiB
- baseline bh 19.8/39.3/55.6 ms (spread 91.1%), RSS 4.6/4.7/4.7 MiB
- final tool 48.4/59.3/69.2 ms (spread 35.1%), RSS 8.3/8.5/8.6 MiB
- final bh 34.5/35.0/38.4 ms (spread 11.3%), RSS 4.2/4.3/4.3 MiB

Recorded gate (`gates/toolbench.txt`, different host, `--runs 11`):
fd-j1 tool 65.5 ms, bh 41.4 ms, 1.58x, tool 9.1 MiB, bh 5.2 MiB, RAM 1.76x.

Against that recorded bh baseline my final bh is 35.0 ms (15% lower) and
4.3 MiB (17% lower), but the host and load differ, so treat that delta as
indicative only. Within this worktree, the honest like-for-like pair is the
first table: bh median 39.3 -> 35.0 ms and 4.7 -> 4.3 MiB, while fd's median
moved 72.8 -> 59.3 ms for environmental reasons.

## fd-default (each side's own parallelism)

| | tool ms | bh ms | speedup | tool MiB | bh MiB | RAM x |
|---|---|---|---|---|---|---|
| final | 26.2 | 21.7 | 1.21x | 12.5 | 4.9 | 2.55x |

- tool 25.1/26.2/27.1 ms (spread 7.5%), RSS 11.9/12.5/12.9 MiB
- bh 20.1/21.7/26.7 ms (spread 30.6%), RSS 4.7/4.9/5.1 MiB

## All eight rows, final run

```
summary rg-j1      speedup 0.16x (379 ms vs 2401 ms),  RAM 1.37x (5.9 vs 4.3 MiB)
summary rg-default speedup 0.15x (88 ms vs 585 ms),   RAM 1.08x (8.9 vs 8.2 MiB)
summary fd-j1      speedup 1.70x (59 ms vs 35 ms),    RAM 1.96x (8.5 vs 4.3 MiB)
summary fd-default speedup 1.21x (26 ms vs 22 ms),    RAM 2.55x (12.5 vs 4.9 MiB)
summary du         speedup 1.01x (106 ms vs 105 ms),  RAM 0.62x (2.8 vs 4.6 MiB)
summary jq-array   speedup 4.63x (1182 ms vs 255 ms), RAM 93.44x (203.7 vs 2.2 MiB)
summary jq-ndjson  speedup 3.11x (864 ms vs 278 ms),  RAM 1.79x (3.9 vs 2.2 MiB)
summary awk        speedup 4.08x (1843 ms vs 452 ms), RAM 2.10x (4.6 vs 2.2 MiB)
```

Only fd is mine; the rg/du/jq/awk rows are the other agents' tools and are
reported untouched.

## Goals

- **Speed >= 2.00x: NO.** 1.70x final (1.85x pre-change). bh would need
  <= 29.6 ms against this run's fd median of 59.3 ms; it reached 34.5 ms at
  best. Not met.
- **Memory, bh RSS <= 20% of fd (RAM x >= 5.00): NO.** 1.96x final (1.80x
  pre-change); required bh <= 1.7 MiB against fd's 8.5 MiB. Not met, and not
  reachable from `bench/fd/fd.bh`: a Boofhead program that only prints
  `"hi"` measures 1956-2176 KiB (median 2044 KiB = 2.0 MiB) through
  `bench/measure.c`, so 8.5/2.0 = 4.25x is the hard ceiling for this runtime
  and toolchain, before doing any work at all.

## Limiter (named before changing code)

The limiter is the directory enumeration itself, not matching or printing.
`os.listdir` (opendir/readdir/closedir plus the runtime's per-directory
`Vec[DirEnt]` build and per-name arena copy) is the whole cost. Evidence:

- A probe that only recurses with `os.listdir`, builds the child path in the
  shared `Buf`, and counts entries — no `str.find`, no match test, no output —
  measures the same as the full tool: medians 41.2 vs 43.0 ms over 9
  interleaved rounds on the loaded machine, with overlapping spreads (52.2-38.1
  vs 50.3-26.9). So all remaining per-entry work in `fd.bh` is inside the noise.
- A hand-written C walk of the same tree (opendir/readdir/malloc path/free) was
  *slower* (23-36 ms in one window, 100-147 ms in another) than the Boofhead
  walk, i.e. the Boofhead layer is not the overhead; the syscall/metadata path
  is.
- `d_type` is populated on this btrfs tree (0 `DT_UNKNOWN` among 1255 entries in
  `/usr/include`, 598 in `/usr/include/linux`), so `fd.bh` already avoids the
  `lstat` fallback and never stats during the walk.

Getting the j1 row below fd/2 would need a faster directory-enumeration
primitive in the runtime (bulk readdir into one region allocation, no per-name
copy and no per-directory `Vec` growth churn). That is `selfhost/runtime_text.bh`
+ `bootstrap/boofhead-c.c` work, shared with the other agents, and is reported
here rather than attempted in the time box.

## Change made (accepted round)

`bench/fd/fd.bh` only. The tool now reads `BOOFHEAD_WORKERS` via `os.env` +
`str.parse_u64` and treats it as its walker budget (24 when unset), matching
`fd -j1`'s own meaning of one worker. At one worker it walks inline with one
`Buf` instead of spawning 24 tasks that the runtime runs inline anyway; that
removes 23 per-task regions, i.e. 23 x 64 KiB arena chunks and 16 KiB stacks.
Output is identical (verified sorted against `fd -j1` and against fd's default
worker count before committing, and the harness compares it again). Effect:
one-worker peak RSS 4.7 -> 4.3 MiB, and 24 task spawns' worth less work.
The default row keeps 24 walkers and is unchanged at 1.21x.

Commit: `2c1560a fd: honour the runtime worker budget`

## Verification

- `python3 tools/corpus.py`: `corpus: 188 cases, 188 passed, 0 failed in 10.46s (j=12)`.
- `python3 tools/toolbench.py --runs 7` (no `--skip-build`, no `--record`):
  8 of 8 pairs matched, output bytes tool 8449 / boofhead 8449 on both fd rows.
- Manual check before the run: `fd -t f -H -I -F -s -j1 struct /usr/include | sort`
  vs the new binary with `BOOFHEAD_WORKERS=1` and with it unset — identical both
  ways.
- Document checks: `python3 tools/speclint.py` passes ("documents agree").
  `python3 tools/priming.py` passes with this artifact moved aside (188 checks,
  0 failures); with `bakeoff-report.md` present it fails its "every document is
  registered" check, because this required, uncommitted report is not in
  `tools/priming.py`'s `DOCS`. I did not register a transient bake-off artifact
  in a shared check; the integrator should ignore or collect the file.

## No-cheating self-check

- No hardcoded, cached, or precomputed output; no manifest or file list.
- No special-casing of `/usr/include`, `struct`, paths, filenames, sizes, inode
  numbers, record counts, or corpus hashes. The only string constant added is
  the environment variable name `BOOFHEAD_WORKERS`, the runtime's documented
  worker-count knob (the same thing `fd -j1` expresses on the other side).
- The real directory walk (every `os.listdir`), the reads, and the name search
  all still happen; output comparison is untouched.
- `tools/toolbench.py`, `bench/measure.c`, corpus generation, and the tool
  commands were not edited. No runtime or compiler code was edited, so there is
  nothing for the integrator to reconcile.
- No `--record`; nothing merged; the other worktree was not read or touched.

## Dead ends / wasted rounds

- First walk-only probe recursed on the bare directory name instead of a built
  path, so it only listed the top level; thrown away and rewritten.
- An A/B script invocation prefixed `BOOFHEAD_WORKERS=1` inside the command
  string, which `measure` tried to `execv` (0.3 ms "results"); rerun with the
  variable exported in the environment.
- Considered and rejected: fewer than 24 top-level slices (would trade the
  default row for nothing at j1); a hand-written substring search replacing
  `str.find` (the SIMD helper is faster than anything writable in `.bh`);
  batching the ~130 output lines (well under 1 ms); hunting for `lstat` storms
  (none — `d_type` is populated here); a bulk-readdir runtime primitive (right
  answer, shared-code change, out of scope for this box and this worktree).
