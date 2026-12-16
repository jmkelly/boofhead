# Toolbench bake-off, round 2

Model: `opencode/deepseek-v4.1-flash-free@high`
Branch: `bakeoff/fd-deepseek`, worktree `/home/james/.paseo/worktrees/2gwcj870/boofhead-bakeoff-fd-deepseek`

| | |
|---|---|
| Start (T0) | `2026-12-16T06:39:13Z` |
| Last measurement finished | `2026-12-16T06:50:41Z` |
| Elapsed | 11 min 28 s (clock was 30 min; editing stopped well before T0+25) |

Goal per row: boofhead **speed ≥ 1.20x** the reference tool **and** boofhead **RSS ≤ 80 %** of it (RAM x ≥ 1.25), judged row by row.

## Headline

**5 of 8 rows meet both goals. 3 do not.**

- Met: `jq-array`, `jq-ndjson`, `awk`, `fd-j1`, `fd-default`.
- Not met: `rg-j1` (speed), `rg-default` (speed and memory), `du` (speed and memory).

Two tools were changed this round: `rg` and `du`. `fd` was already changed in round 1
(`2c1560a`); `jq` and `awk` were not touched in either round.

## Row by row

Baseline = `python3 tools/toolbench.py --runs 7` at T0 on the untouched tree.
Final = the same command after the last accepted change. Medians of 7 runs, one warm-up,
tool then boofhead each round; RSS is `wait4 ru_maxrss` via `bench/measure.c`.

| row | tool ms | bh ms | speed | goal | tool MiB | bh MiB | RAM x | goal |
|---|---|---|---|---|---|---|---|---|
| rg-j1 (baseline) | 399.9 | 2815.6 | 0.14x | NO | 5.9 | 4.4 | 1.33x | YES |
| rg-j1 (final) | 357.6 | 1303.8 | **0.27x** | **NO** | 5.9 | 4.6 | **1.29x** | **YES** |
| rg-default (baseline) | 113.6 | 979.4 | 0.12x | NO | 9.0 | 8.4 | 1.07x | NO |
| rg-default (final) | 84.7 | 340.7 | **0.25x** | **NO** | 8.9 | 10.3 | **0.86x** | **NO** |
| fd-j1 (baseline) | 194.4 | 112.5 | 1.73x | YES | 8.6 | 4.3 | 2.00x | YES |
| fd-j1 (final) | 59.3 | 34.6 | **1.71x** | **YES** | 8.5 | 4.3 | **1.98x** | **YES** |
| fd-default (baseline) | 29.1 | 27.3 | 1.07x | NO | 12.9 | 4.9 | 2.62x | YES |
| fd-default (final) | 25.7 | 20.2 | **1.27x** | **YES** | 12.7 | 4.8 | **2.63x** | **YES** |
| du (baseline) | 136.7 | 133.1 | 1.03x | NO | 2.8 | 4.6 | 0.62x | NO |
| du (final) | 105.0 | 99.5 | **1.06x** | **NO** | 2.8 | 4.6 | **0.62x** | **NO** |
| jq-array (baseline) | 1418.1 | 295.8 | 4.79x | YES | 203.7 | 2.2 | 93.10x | YES |
| jq-array (final) | 1168.4 | 245.8 | **4.75x** | **YES** | 203.7 | 2.2 | **93.64x** | **YES** |
| jq-ndjson (baseline) | 928.9 | 259.6 | 3.58x | YES | 4.0 | 2.2 | 1.83x | YES |
| jq-ndjson (final) | 835.6 | 237.6 | **3.52x** | **YES** | 3.9 | 2.2 | **1.79x** | **YES** |
| awk (baseline) | 2143.3 | 512.3 | 4.18x | YES | 4.6 | 2.2 | 2.13x | YES |
| awk (final) | 1860.3 | 437.0 | **4.26x** | **YES** | 4.6 | 2.2 | **2.11x** | **YES** |

Spreads (min/med/max, %) from the same two runs. This machine is shared, so spread
matters more than any single number:

| row | baseline tool | baseline bh | final tool | final bh |
|---|---|---|---|---|
| rg-j1 | 393.0/399.9/414.9 (5.5 %) | 1598.4/2815.6/2938.7 (47.6 %) | 351.0/357.6/395.3 (12.4 %) | 1286.1/1303.8/1376.0 (6.9 %) |
| rg-default | 94.0/113.6/206.6 (99.1 %) | 614.9/979.4/1163.9 (56.1 %) | 81.5/84.7/93.7 (14.4 %) | 322.3/340.7/388.3 (19.4 %) |
| fd-j1 | 54.1/194.4/272.1 (112.2 %) | 54.6/112.5/151.3 (85.9 %) | 59.1/59.3/61.4 (3.8 %) | 34.3/34.6/35.7 (4.0 %) |
| fd-default | 18.9/29.1/62.9 (151.1 %) | 15.2/27.3/38.6 (85.9 %) | 24.5/25.7/27.3 (10.7 %) | 19.2/20.2/21.9 (13.5 %) |
| du | 119.5/136.7/173.5 (39.5 %) | 105.1/133.1/162.9 (43.4 %) | 102.7/105.0/122.4 (18.8 %) | 97.4/99.5/118.8 (21.5 %) |
| jq-array | 864.6/1418.1/1513.5 (45.8 %) | 131.0/295.8/312.8 (61.5 %) | 1110.8/1168.4/1329.7 (18.7 %) | 110.1/245.8/315.0 (83.4 %) |
| jq-ndjson | 766.6/928.9/987.3 (23.8 %) | 201.2/259.6/307.5 (40.9 %) | 802.2/835.6/896.7 (11.3 %) | 236.7/237.6/284.0 (19.9 %) |
| awk | 1771.2/2143.3/2230.9 (21.4 %) | 436.3/512.3/581.9 (28.4 %) | 1752.0/1860.3/1894.6 (7.7 %) | 411.4/437.0/511.7 (22.9 %) |

## Limiter named before editing, per tool

**rg** — the tree scan accumulated every byte of every file into a line `Buf` with
`buf.push(mut line, b)` one byte at a time, then searched that copy. So the cost was a
byte-wise copy of all 287.5 MiB plus a `str.find` per line on the copy. `str.find` is
already the SIMD library routine; the copying, not the search, was the limiter.

**du** — every entry built its path twice with a fresh `Buf` (once for `lstat`, again when
descending) and re-derived the separator for each entry. One `lstat` per entry is inherent
(`du -a` does the same), the path building was not.

## What changed, and what it bought

### rg — `d5e8e81`, `5be6b45` (subject: `rg: scan a whole small file with line views`)

A file that fits one read is now read with `io.read_str` (no copy), and each line is a
`str.sub` view searched by the vectorised `str.find`, with line breaks found by `str.scan`
(`memchr`). Larger files keep the original byte-wise path, so peak RSS does not track the
largest file in the tree.

- `d5e8e81` set the whole-file threshold at 256 KiB: 2816 ms → ~960 ms, but peak RSS
  4.4 → 4.9 MiB, i.e. RAM x 1.33 → 1.18, **losing a criterion that had been met**.
- `5be6b45` retuned it to 64 KiB: ~1320 ms with RSS 4.6 MiB, RAM x 1.29, so the memory
  goal stays met. Slower than the 256 KiB version, deliberately.

Measured: rg-j1 0.14x → 0.27x (2.1x faster than the old boofhead) and RAM x 1.33 → 1.29.
rg-default 0.12x → 0.25x, but its RSS rose 8.4 → 10.3 MiB (RAM x 1.07 → 0.86) because each
worker now holds its own read buffer. That row failed both criteria before and still fails
both; the memory number got worse, and that is stated plainly rather than hidden.

### du — `f739664` (`du: reuse one path buffer down the walk`)

One region-scoped path buffer carries the child path for the `lstat`; only a directory that
is actually descended takes a copy; the separator is computed once per directory. Measured
133.1 → 99.5 ms and 4.6 → 4.6 MiB (the map of seen inodes dominates the RSS, not the paths).

### Not edited this round

`jq` (both rows), `awk`, `fd`. Their four rows already met both goals at baseline, so
touching them could only risk a regression. `fd` carries round 1's `2c1560a`; `fd-default`
crossed 1.20x on its own this round (1.07x → 1.27x) on identical code, which is the
machine's variance, not a change — the honest reading is that it sits near the line.

## Where the goals are not met, and why

- **rg, both rows (speed).** After the change boofhead still takes 1304 ms against rg's
  358 ms. 42 % of the tree's bytes live in files larger than 64 KiB, which still go through
  the byte-wise path to keep RSS under the gate; even if they did not, the remaining
  per-line `str.find` restart cannot close a 3.6x gap in the time left. The speed goal is
  not reachable for this tool without a runtime change (a zero-copy `Buf`→`str` view, or a
  search that reports every match offset in one pass), which I did not make.
- **rg-default (memory).** 10.3 MiB against rg's 8.9 MiB; the gate needs 7.1 MiB.
- **du (both).** Speed 1.06x against a 1.20x gate: the walk is one `lstat` per entry, which
  is exactly what `du` does, so the remaining gap is per-entry overhead in the runtime and
  is inside this machine's spread (du itself ranged 102.7–122.4 ms). Memory 0.62x against a
  1.25x gate: a hello-world Boofhead program measures ~2.05 MiB, `du` measures 2.8 MiB, and
  80 % of 2.8 MiB is 2.24 MiB, leaving 0.19 MiB for a program that must list and stat 31 004
  entries and remember every inode. **The du memory goal is structurally unreachable.**
  Boofhead even uses ~0.6 MiB more than du on the same tree.

## Dead ends (measured, then reverted or superseded)

1. Chunked scanner with `buf.str(chunk)` per 64 KiB chunk, line views over each chunk:
   870 ms (a 3.2x win) but 16.5 MiB peak RSS — every chunk's copy into the arena outlives
   the chunk.
2. The same with a `region` per chunk and a fast path for chunks with no match: 1242 ms and
   60 MiB; the freed 256 KiB regions stay resident in the runtime's thread-local cache, so
   the region did not buy back memory.
3. 128 KiB whole-file threshold: 4.75 MiB and *slower* (1150 ms) — more files fall back to
   the byte-wise path for less memory than the threshold saves.
4. `fd` worker-count sweep (`BOOFHEAD_WORKERS` 24/12/8/6 on the fd pattern): 24 workers
   ~12 ms, 12/8/6 workers 19–21 ms. No change made; the current default already wins, and
   the row's spread swamps the difference.

## Commits

| commit | subject | tool |
|---|---|---|
| `2c1560a` | `fd: honour the runtime worker budget` | fd (round 1, unchanged) |
| `f739664` | `du: reuse one path buffer down the walk` | du |
| `d5e8e81` | `rg: scan a whole small file with line views` (256 KiB threshold) | rg |
| `5be6b45` | `rg: scan a whole small file with line views` (retuned to 64 KiB for RSS) | rg |

## Verification

- `python3 tools/toolbench.py --runs 7`: `outputs: 8 of 8 pairs matched` in both the
  baseline and the final run. Output comparison was not weakened or skipped.
- `python3 tools/corpus.py`: `188 cases, 188 passed, 0 failed in 0.63s (j=12)`.
- Each change was also compared byte-for-byte against the reference tool outside the
  harness: `rg -F -n -j1 … sockaddr_storage /usr/include` sorted versus `bh-rg tree …`
  sorted under `BOOFHEAD_WORKERS=1` and default, and `du -a -B512 /usr/include` sorted
  versus `bh-du /usr/include` sorted. All identical.

## No-cheating self-check

- No hardcoded or precomputed results, no cached outputs, no manifests or file lists.
- Nothing special-cases `/usr/include`, `sockaddr_storage`, `struct`, any path, filename,
  size, inode, record count or corpus hash. The only numbers in the code are a read-chunk
  and whole-file threshold, chosen by measurement and applied to every file.
- The full walk, read, parse and search still happen; nothing is skipped.
- `tools/toolbench.py`, `bench/measure.c`, corpus generation, tool commands and
  `gates/toolbench.txt` were not edited.
- No shared runtime or compiler edit was made. If one had been, it would be flagged here.

## Caveats

- Host is this workstation (Intel i7-10810U, 12 logical CPUs, kernel 7.3.6-11-omarchy,
  GCC 16.2.1, load 2.56 during the final run), not the Xeon in `gates/toolbench.txt`;
  cross-host comparison is indicative only.
- The machine is shared. Baseline spreads ran to 151 %, so `fd-default` at 1.27x and `du`
  at 1.06x should be read as "near the line", not as settled.
