# Boofhead roadmap

Each milestone ends in a gate with a number. A gate is a script or a recorded run, not
an opinion, and its output is checked in under `gates/`. The order serves one outcome,
a compiler in Boofhead that rebuilds itself in a few seconds.

`SPEC.md` is normative, `DESIGN.md` is the rationale, and this file owns the sequence,
the gates, the Boofhead-0 subset, and the loop budgets.

## Milestones

### M0. Spec freeze

Done. `SPEC.md`, `DESIGN.md`, `ROADMAP.md`, the grammar, the examples, and the linters.
Gate G1. `tools/speclint.py` checks keyword tables, cited codes, example modules,
canonical form, and the em dash rule; `tools/priming.py` checks line budgets, the
start path, duplication, and document reachability.

### M1. Host compiler

Done. `compiler/` is the throwaway Python host for Boofhead-0: lexer, parser, checker, C
emitter, driver, `boofhead fmt`, and the `B0xxx` rejections. Gate G2. The corpus passes in
both directions and the examples print their recorded output. `gates/G2.txt`.

### M2. Corpus parity

Done. Every case has a recorded expectation and coverage is counted per construct in
`gates/coverage.txt`. Gate G3. Zero differences, and the recorder reported no gap; it
parsed the corpus with the host front end, so it went with the host at M4 and the
recorded run stands. The corpus still runs on every stage.

### M3. The Boofhead compiler

Done. At M3, `boofhead-c` was written in Boofhead for Boofhead-0 and built by the host. It passed all 96
corpus cases, and both compilers emitted byte identical C on the 63 examples and accepting
cases. Gate G4, `gates/G4.txt`. No generics, closures, or globals cost 13,128 lines
against 8,242 host lines, a ratio of 1.6. The differential runner went with the host at
M4; G5 holds the later stages.

### M4. Fixpoint

Done, and the host is deleted. Stage 0 is `bootstrap/boofhead-c.c`, the C the compiler
emits for its own source, kept as text so the baseline outlives the host.
`python3 tools/bootstrap.py --check` fails when it differs from a fresh emit. Stage 1 is
stage 0 building `boofhead-c`, stage 2 is stage 1 building itself, and stage 3 is stage 2
building itself. Gate G5, `python3 tools/g5.py --record`, `gates/G5.txt`. Stages 1 to 3
are byte identical, stages 0 to 2 emitted the same 67,519 C lines at that record, and the corpus passes
through stages 0, 2 and 3. `fmt` and `grammar` matched the host on 127 sources in the
run recorded before the deletion. Every language change after this lands with a
compiler change that compiles itself.

### M5. Loop budget

Done. Gate G6, `python3 tools/g6.py --record`, `gates/G6.txt`, five runs with spread
and peak RSS. Two of four budgets were met: corpus 7.93s against 10 and 14,548 lines
against 25k; the self-compile at 20.6s and the loop at 28.4s missed, 94 percent `cc -O2`,
so M6 re-records it on the native path.

### M6. Native backend

Done. `--emit=asm`: x86-64 System V assembly text, assembled and linked by the system
toolchain, with the C runtime compiled once per program text into an object. The C backend
stays the release path, as Zig keeps LLVM for release and its own backend for development,
because `gcc -O2` is the performance ceiling.

Measured first. Assembling and linking 220,302 lines took 0.61s, where `gcc -O2` took
19.44s and `gcc -O0` 3.58s on the same program as one C translation unit, against a 1.13s
front end. Only a native backend reaches 2 seconds.

A stack slot per value, following the C backend through the runtime's helpers. Anything
outside the subset is refused and counted, never silently miscompiled. Gate G7,
`tools/g7.py --require-all --self-host`, `gates/G7.txt`: stdout, exit status, and trap
code agreed on all 74 programs then, and the three native stages are byte identical with every
stage running the examples. Register carrying and the table are M9.

### M7. Full language

Floats, `math`, `time`, `rand`, the remaining library, JSON diagnostics and
`boofhead check --format`, and the incremental cache. The `B0xxx` codes are deleted as
their features land. Gate G8. Every spec section implemented, every code reachable by a
case, and two builds of the same source byte identical.

Done. Floats in both widths, `math`, `time`, `rand`, `sort.u64`, `sort.i64`, `sort.str`,
JSON diagnostics, and the incremental cache; one `B0` code remains, for a bad `--opt` or
`--emit` value. Gate G8,
`python3 tools/g8.py --record`: every builtin in the library table is called by a case,
every code `SPEC.md` cites is produced by a case, the `B0` list equals the table below,
and two builds of one program are byte identical under both backends.

### M8. Authoring evaluation

Forty tasks with hidden tests, in Boofhead and Rust, same model, prompt, and five-repair
budget, three trials. Gate G9.

Done. `eval/` holds the 40 tasks with 120 public and 316 hidden cases, and `tools/g9.py`
runs both arms in a sandbox that mounts no repository. `eval/manual.md` is the input the
first record was missing, that record having measured the harness's 180s cap, and the cap
is 600s.

`gates/G9.txt` is the acceptance record. Nothing reached the 600s cap, the slowest at
177s. The arms solved 118 and 119 of 120 first attempts with no timeout, and a solved task
costs 3.74x the tokens and 3.65x the wall of Rust's; the 10-task pilot was 3.46x.

### M9. Optimiser and version 2 candidates

Done, but not on its own acceptance test. The three levels are described in
`compiler/DECISIONS.md`; level 2 carries scalar locals in registers across statements and
loop iterations, drops a bound a block proved, and proves integer intervals that make an
overflow trap dead and take the sign fixup off a constant divide. `tools/optdiff.py`
proves the levels agree with the C backend, and G7's self-host is byte identical at 0, 1
and 2.

`gates/bench-native.txt` is the table: seven pairs at `--emit=asm --opt=2 --cc clang`,
median 1.53x to 5.62x against `clang -O2`, so the 20 percent target is not met. The range
tier removed 22 of `arith`'s 77 hot-loop instructions and 0.2% of its wall in an
alternating A/B, so the checks were never its limiter; clang's 2.78x comes from turning
the running residues into induction variables, the named next lever. The other rows:
`array_access` 1.97x vectorises and walks a pointer, `string_scan` 5.62x already keeps
`i % c` as an induction variable, and a trap or bounds check stays where the loop bound
is not the container length. The stack depth check stays T0005 at entry. SIMD's S1 has
landed beside this table: `boofhead_str_find` runs `memchr` for a one byte needle and a
two byte SSE2 filter under `__SSE2__`, 13.4 GiB/s on the direct 16 MiB timing (265 MiB/s
for the scalar loop in the probe table), with rgbench output unchanged. S3's reports are in
`gates/SIMD-S3.txt`, and S4 is closed as refused in `gates/SIMD-S4.txt`. Beyond M9:
generics, synchronous networking, and `--emit=wasm` are not scheduled.

### M10. Concurrency

Done. `pure`, `Frozen[T]`, `mem.freeze`, and the three `par` calls run in both backends
over a pthread pool; output, traps, and chunk bounds are deterministic at every worker count. Gates G10, G11, G13, G14, G15, G17, and G18 are recorded.

### M11. Tasks

Done. `Task[T]`, `task.spawn`, `task.join`, `task.join_all`, region exit joins, a per-task
stack guard, and buffered `io.print` and `io.eprint` run in both backends. G16 and G19 are recorded in `gates/G16.txt` and `gates/G19.txt`.

### M12. Suspending I/O

Done. Blocking `io` calls park and resume task stacks with no function colour; `io.read_deadline` returns `Timeout`, and `--deny=nondet` rejects `io`. G12 is recorded in `gates/G12.txt`:
8 of 8 kernels are within 20 percent of their `clang -O2` OpenMP twins (ratios 1.017 to 1.107), limiter named. G20 is recorded in `gates/G20.txt` and refuses the design:
the twelve L0 `par` tasks were race free (36/36 built and final runs, zero violations), but Boofhead's 31/36 first attempts (86.1%) fall 13.9 points below sequential A1's
30/30 (100%), past the ten-point threshold. M12 closes with the refusal; channels, `select`, and cancellation stay unscheduled.

### Concurrency gates

| Gate | Claim and method |
| --- | --- |
| G10 | `par` determinism: parallel corpus at worker counts 1, 2, 3, 5, and 8, comparing stdout, stderr, and exit |
| G11 | Total isolation: one rejected case for each `E06xx` code and no accepted program sharing a mutable location |
| G12 | Payable parallel overhead: eight kernels measured against `clang -O2` OpenMP twins, median within 20 percent, limiter named |
| G13 | Loop budget: G6 re-recorded after each milestone, failing on regression |
| G14 | Sequential path: v1 corpus, nine examples, and one-worker G6 match the v1 records |
| G15 | Native coverage: `tools/g7.py --require-all` over the parallel corpus, uncovered constructs exiting 3 by name |
| G16 | Per-task stack guard: recursive task reaches T0005 at each worker count with identical span, bytes, and exit 101, no torn output |
| G17 | `Frozen` has no write path: index, field, `mut` argument, view, `mem.fill`, `mem.copy`, and nested cases all rejected |
| G18 | Source-derived chunks: range matrix equals sequential reference at each worker count; zero grain traps T0003 |
| G19 | Ordered handoff: 10,000 joined handoffs at each worker count; x86-64 TSO reason and weaker-target fence recorded |
| G20 | Authoring cost: twelve L0 `par` tasks under the M8 protocol over three trials, race freedom required, first-attempt rate within ten points of sequential |

## Boofhead-0 subset

Boofhead-0 is what the first two compilers implement. It is a strict subset, so a program
that builds under Boofhead-0 keeps building under the full language. Anything outside it
gets a `B0xxx` code, listed here and never in `SPEC.md`.

Included. Everything in Sections 4 through 11 except the exclusions below, with all
integer widths, `bool`, `unit`, arrays, structs, enums, `Opt`, `Res`, `Vec`, `Buf`,
`Map`, `str`, function pointers, regions, moves, views, `match`, and the eleven
statements.

| Code | Excluded |
| --- | --- |
| B0003 | an unknown flag or `--emit`/`--opt` value, `--opt` with `--emit=c`, and a target the artifact does not match |

Included in the library for Boofhead-0: `vec`, `map`, `buf`, `str`, `io`, `os`, `time`,
`rand`, `mem`, `math`, `sort`, and `test`, with `f32` and `f64` in every type position.
The subset froze before `byte`, `par`, and `task` landed, so those three are outside it.

## Loop budgets

These are the G6 targets on the compiler's own source.

| Measure | Target | Measured |
| --- | --- | --- |
| `boofhead-c` compiles `boofhead-c` | under 2 seconds | 1.31s |
| edit one function, rebuild, run the corpus | under 3 seconds | 1.64s |
| full corpus | under 21 seconds | 18.30s cold, 0.32s warm |
| compiler source, excluding the library | under 25k lines | 24,810 |

## Stop line

M0 through M12 are implemented; M8 and M9 miss acceptance and M12 closes with the G20 refusal, as the record says; channels, `select`, and cancellation stay unscheduled.
