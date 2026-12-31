# Benchmarking

This study fixes the benchmark suite for performance work on Boofhead. The consumer
is an author iterating on compiler codegen, runtime helpers, or library-backed tools;
the maintainer inherits the row map, the measured cost model, and the rule that the
fast suite is an iteration tool, not a recorded gate.

`tools/quickbench.py` runs the fast suite. `tools/bench.py`, `tools/toolbench.py`,
`tools/rgbench.py`, `tools/g6.py`, and `tools/g12.py` remain the record owners, and
`HANDOFF.md` lists their gate commands. The harness reads `/proc` and pins CPUs, so
these records are Linux measurements; the compiler and corpus run on the hosts in
`PLATFORMS.md`.

## Rules the suite follows

1. Every timed pair or tool row has a same-work reference twin and matching output
   before timing. Tools whose output order is not fixed compare sorted line sets. A
   program that computes the wrong answer cannot look fast; the compiler check row
   stands alone against the recorded budget.
2. One row owns one lever. A benchmark that moves only with runtime calls answers a
   different question from one that moves with the optimiser; both belong, duplicates
   do not. The opt-level table below separates the rows.
3. Cost is wall clock from the edit, including rebuilds. A codegen or runtime change
   gives the generated text a new hash, so the artifact cache misses: a cold C build
   of one pair took 2.78s and a cold native build took 1.47s on the reference host.
   Parallel building turns seven sequential C builds (16.82s) into 2.76s.
4. Ratios cancel host drift better than raw milliseconds. Sides alternate order in
   each round and the report includes the ratio spread. Pair rows and the compiler
   check row pin to one CPU; tool rows stay unpinned because Boofhead's `fd` uses
   worker tasks, and a one-CPU pin cut its speedup from 4.4x to 1.8x in measurement.
5. Three timed runs are the default. A median of three rounds gave roughly a 2 to 3
   percent 95 percent interval on the pair ratios in a bootstrap over 15 rounds, and
   five runs narrowed that to 1 to 2 percent. `--runs` changes the sample count, and
   `quickbench.py` warns when a row's ratio spread exceeds 10 percent.

The measurement rules follow existing practice: pair each system with a baseline and
report uncertainty [Hoefler and Belli 2015](https://htor.inf.ethz.ch/publications/img/hoefler-scientific-benchmarking.pdf),
take multiple invocations rather than one [Georges et al. 2007](https://dl.acm.org/doi/10.1145/1297027.1297033),
bound the sampling effort [Bulej et al. 2014](https://dl.acm.org/doi/10.1145/2555670.2464160),
and shrink a suite by keeping one representative per workload cluster
[Phansalkar et al. 2005](https://lca.ece.utexas.edu/pubs/ispass05.pdf).

## What the current scripts cost

| Script | Rows | Measured wall clock | Role |
| --- | --- | --- | --- |
| `tools/bench.py --runs 5` | 7 pairs and 2 compiler rows | 29.5s warm; 81.7s first run | C release table, native table, `gates/bench.txt` and `bench-native.txt` |
| `tools/toolbench.py --runs 5` | 8 tool pairs | 50.1s measured, including 13.2s of cold tool builds | real tool workloads, `gates/toolbench.txt` |
| `tools/rgbench.py` | 2 corpora and up to 10 strategies | not timed here; `--quick` cuts it to one pass | search-tool attribution, `gates/rg.txt` |
| `tools/g6.py` | loop budget and self-compile | gate record | `gates/G6.txt` |
| `tools/g12.py` | 8 parallel kernels | gate record | `gates/G12.txt` |
| `tools/quickbench.py` | 6 pairs, 3 tool rows, compiler check | 5.08s warm; 9.42s first run | iteration only |

The warm `bench.py` run broke down as 17.1s in timed pairs, 8.6s in the two compiler
workloads, 1.1s building and verifying, and 0.3s setup. The first run added the stage
0 compiler build and cold pair builds. Toolbench's eight row medians sum to about
3.8s per round, so most of its wall clock is the verify, warmup, and repeated rounds;
the quick suite's three tool rows total 0.44s per round.

## The fast suite

`python3 tools/quickbench.py` defaults to the C release path. Each pair is derived at
build time from its full source under `bench/`, so the benchmark programs keep one
owner. Each tool row uses the existing tool program and the shared corpus generator
from `tools/toolbench.py` at a smaller size.

| Row | Quick change | Lever | Quick C ratio | Full C ratio | Cost per round |
| --- | --- | --- | ---: | ---: | ---: |
| `arith` | outer 10M, inner 500k | checked integer ops, trap branches, div/mod strength reduction, register carry | 1.235 | 1.19 | 68 ms |
| `array_access` | passes 16, n 3M | bounds checks, struct field walk, memory bound loop | 1.458 | 1.07 | 160 ms |
| `map_ops` | n 25k, sweeps 12 | ordered map inserts and lookups, runtime calls in generated code | 1.518 | 1.27 | 84 ms |
| `map_random` | n 25k, sweeps 12 | block split and bounded move property of the map runtime | 1.252 | 0.98 | 95 ms |
| `small_regions` | iterations 500k | region enter and exit, first allocation in a region | 1.240 | 0.41 | 69 ms |
| `string_scan` | 4 MiB | byte loop, `Buf` growth, `str.find`, constant modulo strength reduction | 1.097 | 1.03 | 58 ms |
| `fd` | `/usr/include`, pattern `struct` | directory walk, dirent kinds, lstat fallback, worker tasks | 4.44x | 4.21x | 73 ms |
| `jq-array` | 20k records | file read and copy, JSON array parse, filter, output | 5.67x | 6.99x | 151 ms |
| `awk` | 100k lines | file read, CSV fields, ordered map aggregate, output | 4.96x | 5.00x | 220 ms |
| `check` | `selfhost/main.bh` | lexer, parser, checker, compiler tables | 224 ms | 220 ms budget | 224 ms |

Pair ratios are Boofhead divided by the C twin, so lower is better. Tool ratios are
original tool divided by Boofhead, so higher is better. The quick tool and pair costs
are example medians; full ratios come from `gates/bench.txt` and the historical
`gates/toolbench.txt` at `94ae244`. Quick and historical `fd` pit `fd -j1` against
default Boofhead workers. Current toolbench pairs `-j1` with `BOOFHEAD_WORKERS=1`
for both `fd` and ripgrep, leaves mmap at ripgrep's default in both rows, and also
reports both tools at default parallelism. Compare quick runs with quick runs.

At `--emit=asm --opt=2 --cc clang`, the six pair ratios in the same row order were
2.74, 2.12, 1.63, 1.47, 2.06, and 4.13; a pairs-only run took 3.21s warm. Pairs-only
at `--runs 2` on the C path took 1.87s warm. Tool binaries always build with the C
emitter: a native-built `fd` hit T0005 during the research run, and toolbench is a
release-path record.

Rows left out of the fast suite and their owner:

- `region_churn` is already far ahead on the C path (0.35x), costs 0.21s per round
  even scaled, and stays in the full `bench.py` record for large growth and free.
- `du` costs 0.24s per round for 1.17x headroom and overlaps the file walk and map
  rows; it stays in `toolbench.py`.
- `jq-ndjson` overlaps the JSON parser path of `jq-array`; both stay in `toolbench.py`.
- Ripgrep (`rg`) and the `rgbench.py` strategies stay for search changes because the `rg`
  baseline dominates wall time; run `rgbench.py --quick` while iterating.
- The G6 loop budgets and G12 parallel kernels are milestone records, not per-change
  measurements. PAR cost probes run when the runtime task or pool changes.

## Why these rows

Native opt levels perturb compiler work without touching the runtime. The research
scale variants near the quick sizes, against `clang -O2`, measured:

| Row | opt 0 | opt 1 | opt 2 |
| --- | ---: | ---: | ---: |
| `arith` | 8.30x | 3.36x | 2.68x |
| `array_access` | 2.34x | 2.30x | 2.17x |
| `map_ops` | 1.62x | 1.60x | 1.52x |
| `map_random` | 1.36x | 1.37x | 1.38x |
| `region_churn` | 1.98x | 1.79x | 1.76x |
| `small_regions` | 1.88x | 1.87x | 1.88x |
| `string_scan` | 5.56x | 3.57x | 3.56x |

Opt 1's constant-divide rewrite moves `arith` and `string_scan`; opt 2's register
carry and bound proof move `arith`, `array_access`, and `map_ops` modestly.
These variants are close to, not identical with, the quick constants, so the table
shows which tier moves each row rather than a quick-suite target. `map_random` and
`small_regions` are flat across optimiser levels, so they own runtime library and
allocator levers instead of codegen levers. `arith` and `string_scan` share the opt 1
response but differ on opt 2 and on checked traps. `map_ops` and `map_random`
share the map runtime but test different contracts, one ordered insertion and one block
split property; the quick suite keeps both because each costs under 100ms per round.

Scaling was checked against the full ratios: `arith`, `small_regions`, and
`string_scan` stayed within a few percent, `array_access` shifted by 8 percent with the
smaller pass count, and `map_random` shifted by 6 percent with the smaller key set.
Those shifts are acceptable for a self-normalising iteration table and are why the
quick suite does not feed gate records. If a row's scale constants change, rerun the
comparison against the full pair before trusting the quick ratio.

## Iteration workflow

- While changing compiler codegen or runtime text, run
  `python3 tools/quickbench.py --no-tools` (add `--emit=asm --opt=2 --cc clang` for
  the native backend). Focus one lever with `--filter arith` or `--filter map`.
- While changing library-backed tools, run `python3 tools/quickbench.py --no-check`.
  Raise `--runs` when a row warns on spread or when a change is smaller than about
  five percent.
- For a performance claim, use `--runs 5` or the owning gate, and report the median,
  spread, and limiter. Before claiming a milestone or updating a recorded table, run
  the owning gate on a quiet machine with its documented flags. `quickbench.py` never
  writes `gates/`.
- Add a row only when it owns a lever no current row moves, its cost stays near 100ms
  per side, and its scale keeps the same phase mix and ratio as the full workload.
  Remove a row when another row's perturbation response subsumes it.
