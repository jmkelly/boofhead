# Boofhead SIMD study

Status: study, not normative. `SPEC.md` wins where the two disagree. This file proposes
one helper in the C runtime, one rule for the baseline instruction set, and a gate for
each load-bearing claim. S1 and S3 are accepted, S2 is refused, and S4 waits for a program.

The consumer is a Boofhead program that scans text, which today means `str.find` and the
`bench/rg` tool. The maintainer inherits one rewritten helper, an ISA rule, and a
measured reason to leave the rest of the runtime alone.

## 1. The question

Where can a vector instruction make a Boofhead program faster, and what does it cost to
put one there.

There are only two homes for one. The C runtime text, which is pasted into every
program the compiler emits and is therefore in reach of both backends with no emitter
change. Or the emitted loop itself, which the system C compiler vectorises on its own
when it can prove the trip count and see no trap in the body. The native backend is not
a third home: it is the development loop, and G6 already meets its budget.

Four constraints decide the answer before any measurement.

- The build passes no `-march`, so the target is baseline x86-64, which is SSE2. The
  reference CPU, a Xeon E5-2697 v2, has AVX and SSE4.2 and no AVX2, so an AVX2 build
  would not run here. Anything wider than SSE2 needs runtime dispatch, and dispatch is
  its own gate.
- Output is byte identical across builds and backends (G8), and `Map` iteration order,
  the PRNG, and the hash are specified bit for bit. Integer lanes are exact. A float
  reduction reassociates, so it changes the bits, so it is out.
- The emitted text is "a C11 source fragment" by contract, built with
  `-std=gnu11 -O2 -fno-strict-aliasing`. A vector header is not C11, so a vector path
  needs a CPU guard and a C11 fallback beside it.
- `tools/strict.py` builds every target at `-Werror` with AddressSanitizer and
  UndefinedBehaviorSanitizer, so a 16 byte load that crosses the end of an allocation
  fails a gate rather than corrupting a neighbour.

## 2. The measured headroom

`bench/simd/probe.c` runs the candidates on the buffer `bench/string_scan` generates.
Built at `-O2` with no `-march`, pinned to one core, seven runs, median, on a machine at
load 0.79, and repeated four times with the filter row landing between 7.2 and 7.8 GiB/s
and the naive row between 244 and 265 MiB/s.

| Candidate | MiB/s | Shape |
| --- | --- | --- |
| `memcmp` at every byte, what `boofhead_str_find` does now | 265 | 32 MiB, 8 byte absent needle |
| `memchr` on the first byte, then `memcmp` | 1631 | one line of C, libc does the scan |
| `memmem` | 6106 | GNU and BSD, not C11, quality varies by libc |
| SSE2 two byte filter, 32 bytes a step | 7846 | 30 lines, no libc extension, baseline ISA |
| classify, scalar | 770 | the `bench/string_scan` scan loop |
| classify, SSE2 | 1501 | what a vectorised library call would buy |

The first row is the number to explain. It agrees with the recorded `gates/rg.txt`, which
puts `str.find` search alone at 246 MiB/s, and with the same loop inside a Boofhead binary,
which measured 311 MiB/s over 32 MiB with the needle taken from `argv`. The limiter is one
`memcmp` call per byte, not memory bandwidth: the filter reads the same bytes 30x faster.

Through the real runtime, with that helper rewritten and nothing else changed:

| `bench/rg`, median of 7 alternating runs, pinned | Before | After | |
| --- | --- | --- | --- |
| scan over `/usr/include`, 38k files, 354 MiB | 1853.7 ms (1832 to 1900) | 394.4 ms (385 to 398) | 4.70x |
| scan over the same bytes as one file | 2844.3 ms (2792 to 2878) | 1379.1 ms (1358 to 1432) | 2.06x |
| read only (`io`), tree / one file | unchanged | 314.0 / 682.3 ms | |
| read and copy (`copy`), tree / one file | unchanged | 349.4 / 976.2 ms | |

The gap between the shapes is the read path, not the search. One 353 MiB file is read and
copied into a `str` before anything is compared, so its copy row is 976.2 ms of a 1379.1
ms run, while the tree's many small files leave the scan a larger share of the bar. `io`
and `copy` are not touched by the patch, which is why their before column is the same
number.

That is also why the tool moves 4.70x and 2.06x where the helper moves 30x. The tree run
spent 1504 ms on the scan before, which the ladder at 265 MiB/s predicts, and about 45 ms
on it after, which the ladder at 7846 MiB/s predicts. Everything else is read and copy.

## 3. Where SIMD does not pay

Most of the runtime is already vector code, compiled by somebody else.

| Site | Why not |
| --- | --- |
| `str.eq`, `str.cmp`, `mem.eq_bytes`, `buf`, `vec`, `mem.copy`, `mem.fill` | all `memcpy` and `memcmp`, and glibc dispatches those to AVX2 or AVX-512 at load time; 41 percent of a 1228 sample front end profile lands on symbols `nm` cannot name, which for this program is that libc work |
| `str.hash` | FNV-1a 64 is specified bit for bit, and the multiply chain is serial by definition; a vectorised hash is a different hash, which changes the spec and every recorded artifact |
| `Map` locate | a two level search over sorted blocks, branch bound; the comparator is already `memcmp`, and a vector compare needs keys at a fixed stride that a byte string layout does not have |
| `sort.by`, `sort.u64`, `sort.i64`, `sort.str` | `sort.by` is a stable merge sort by contract and its algorithm is specified; the others could go radix, which is a faster scalar algorithm and not a vector one |
| float `math` and float reductions | reassociation changes the bits, and the spec fixes the order |
| `str.parse_i64`, `str.parse_f64`, number printing | short serial digit chains, and the branch is the work |
| the lexer and checker | pointer chasing: in that profile the map's locate and its two comparators take 14 percent, the lexer 7 percent, and the AST builders 5 percent |
| `io` read and write | syscalls and page faults; `gates/rg.txt` already shows the read path as the floor of every strategy |

The alternative winners this measurement surfaced are worth naming beside the study,
because both are larger than anything SIMD can still reach. The C emitter could reuse
the bound proof the native backend already has, and a `Map` locator that is not a
binary search over a sorted block would touch 14 percent of the compiler front end.

## 4. The blocker on the release path

Every index in emitted C carries a range check that calls `boofhead_bounds`, so the system
compiler cannot vectorise a loop that walks an array, because the trap is a possible call
in the body. `range_ok` in `selfhost/asm.bh` drops a proven check at `--opt=2`, and
`boofhead-lms.3` ported that fact, not a second optimiser, into `selfhost/codegen.bh`, with
a loop condition as the proof and a write, a call, or a loop head as the end of it.

The vectorised blocks this section promised did not appear. A walk carries checked adds
beside the guard, and a wrapping add is a conditional trap in the body, which the
vectoriser refuses first. `bench/string_scan` loses its one proven guard and keeps its
count, 0 under `cc` and 14 under `clang`, all from the runtime; its five checked adds
deleted by hand add one under `clang` and nothing under `cc`. `bench/array_access` keeps
every guard, because a constant bounds its walks and not a length.

So the largest SIMD win is still code generation, but the guard is not what a walk pays
for while the arithmetic trap stays in the body. The next lever is arithmetic, not bounds.

S3b deleted the counter's checked adds in the C emitter, from the same proven interval,
and measured the answer one level deeper. `bench/array_access` gained one vectorised
runtime loop and no `boofhead_main` loop, and `bench/string_scan` kept its 14. The
reduction accumulator (`acc + v[k].x`) is unprovable by construction, because a sum of a
million `i64`s can overflow, so the trap cannot be dropped without lying. The remaining
lever is source level: a writer who knows the sum cannot overflow writes `+%`, and then
the C twin's unchecked add and the Boofhead add are the same instruction and the loop
vectorises. No compiler change can close that gap without weakening T0002.

## 5. The candidate helper

`boofhead_str_find` keeps its signature and its first-occurrence contract. Three paths, in
this order: `memchr` for a one byte needle, a two byte SSE2 filter under
`#if defined(__SSE2__)` for everything else, and the existing scalar loop for the tail
and for targets without SSE2. Both filter bytes are compared per 16 byte block, so a
false candidate costs one `memcmp` per 676 bytes on uniform letters, and the lowest set
mask bit is taken first, so the first occurrence wins as before. Every load stays inside
the haystack, so AddressSanitizer is satisfied at any length, and the scalar tail is
what runs in the last 32 candidate positions.

Landed. 40,069 edge cases, compared against the old scalar answers under
`-Wall -Wextra -Werror` with AddressSanitizer and UndefinedBehaviorSanitizer (one byte
needles, matches at the last possible position and every index around the block
boundaries, needles longer than the haystack, empty needle, overlapping candidates). The
direct 16 MiB timing of the helper read 20.8 GiB/s on one byte and 13.4 GiB/s on two
bytes, and the probe kept its table with the filter at 7.5 GiB/s against 249 MiB/s for
memcmp per byte. The diff is emitted C text in `selfhost/runtime_text.bh`: no checker,
parser, spec, or emitter change.

## 6. Gates and sequence

| Gate | Claim | Method |
| --- | --- | --- |
| S1 | the search is no longer the limiter | record `bench/simd/probe.c` and `tools/rgbench.py`, with search alone at or above 2 GiB/s and no output change against ripgrep; `strict.py` and the corpus stay green |
| S2 | a wider ISA pays, or it does not | SSE2 against dispatched AVX2 clones behind `__builtin_cpu_supports`, on the same buffer; lands only if the gap is a factor of 1.5 or more, because dispatch adds a resolver and a second code path to prove |
| S3 | unguarded loops vectorise | reuse the native `range_ok` in the C emitter, then count `-fopt-info-vec` reports and time `bench/array_access`; this is M9's bounds item and S3 is only its SIMD evidence |
| S4 | a second helper earns its place | a Boofhead program that spends its time in a byte class scan, in `bench/`, with the library-shaped call beside a source loop |

Sequence. `gates/SIMD-S1.txt` and `gates/SIMD-S3.txt` record S1 and S3. `gates/SIMD-AVX2.txt`
refuses S2 because qemu TCG is not hardware timing and the reference CPU has no AVX2.
`gates/SIMD-S4.txt` refuses S4 until a program exists. S3 is M9's SIMD evidence.

## 7. What it costs

A runtime change is part of the fixpoint, so it re-records `bootstrap/boofhead-c.c` and G5,
and every measurement after it needs the new bootstrap. Per change that is the release
build, the corpus at 58s cold, `strict.py` over 91 targets, `g7 --require-all`,
and the G8 pairs. The helper itself adds no pass, no type, and no diagnostic, so compile
time is unchanged: the runtime text grows by 50 lines of C in a file the compiler already
carries as string data.

## 8. Rejected and deferred

| Option | Why not |
| --- | --- |
| `-march=native` or `-O3` for the release path | the artifact stops running on other x86-64 machines, and the build flags enter the cache key that G8 compares |
| AVX2 or AVX-512 in version 1 | the reference machine has neither, so the fast path would never be the measured path |
| `target_clones` and ifunc on every helper | a resolver, a second code path, and a CPU-dependent binary, for a helper already 30 times the scalar loop |
| `pcmpestri` | SSE4.2, so it needs dispatch, and the first measurement of it was wrong; a correct one is S2's job |
| `memmem` | one line and 22 percent slower than the filter here, and its speed is a property of the user's libc, not of this runtime |
| a `simd` module, lane types, or intrinsics in the language | a new type family, a new ABI, a spec section, and a native backend that must refuse or implement every one of them, to serve a library that already has the calls |
| vectorised `str.hash` | a different hash, so a spec change and every recorded artifact |
| float vector paths | reassociation changes the bits, and the specified order is the source order |
| SIMD in the native backend | the emitters would need selection, register classes, and a cost model, and G6 does not ask for it |
| vector code for the compiler's own phases | the profile says libc and the map, not byte loops |

## 9. What this changes in the normative documents

Each row below lands in the same change as the code that needs it, and none of it
lands before S1.

| Document | Edit |
| --- | --- |
| `compiler/CONTRACT.md` | the C11 fragment sentence gains the rule that a vector path sits behind a CPU guard with a C11 fallback, and that the helper's output is the same on both |
| `compiler/DECISIONS.md` | the baseline ISA is SSE2 with no build flag, and a runtime helper may use it only under `__SSE2__` |
| `ROADMAP.md` | M9's item list names the C emitter's bound reuse as the vectorisation route, and S1 is recorded beside the benchmark table |
| `SPEC.md` | nothing; `str.find` is defined by its result, and S1 keeps the result |

## 10. The closed decision

SIMD earned one place past the study, S1's `boofhead_str_find`; `gates/SIMD-S1.txt`
records it. S3 is M9's evidence in `gates/SIMD-S3.txt`, with `bench/simd/s3.bh` showing a
bound-free +% loop vectorises and the checked accumulator as the remaining limiter. S2 is
refused in `gates/SIMD-AVX2.txt` and S4 is refused in `gates/SIMD-S4.txt` until a real
byte class program exists. The larger wins are compiler and data structure changes.
