# Boofhead implementation decisions

`SPEC.md` is normative and wins over this file. `compiler/CONTRACT.md` holds the
interfaces. This file holds the live interpretation choices; the corpus is the evidence.

## Rules with a soundness reason

- **Equal depth for allocating builtins.** `vec.push`, `vec.insert`, `vec.copy`, `vec.reserve`, `vec.shrink`, `map.set`, `map.shrink`, and allocating `buf.push*` and `buf.shrink` need the container at the caller's depth (`ALLOCATING_MUT`), because a pointer from the current depth must not enter a shallower container; one integer keeps that local. `clear` is safe: `map.clear` and `map.del` only spend preallocated free-list capacity.
- **Container storage is owned heap memory, released explicitly.** `Vec`, `Buf`, and `Map` own a backing run outside the region arena; grow and shrink release the old run, and `vec.release`, `buf.release`, `map.release` consume the value under the affine move rule. No implicit destructor runs at scope exit; region exit also releases any linked run, and `buf.take_str` copies to the region then releases. `buf.view` lends a zero-copy `str` over a live `Buf` for one statement; `buf.truncate` shortens its length. `os.listdir` and `os.listdir_stat` return one heap block per call, tagged aligned so `vec.release` frees it directly; `Stat`/`DirStat` carry `nlink`, and `os.cpus` reports the affinity count.
- **A `mut` argument is at the caller's depth**, scalars too, so a `mut` scalar inside a
  region is `E0302`; `mem.swap` is exempt. One symbolic depth, no per-parameter symbols.
- **`File` counts as pointer carrying.** An empty nominal type mapped to `int32_t`, and
  its region closes it, so a `File` or any type containing one cannot escape.
- **`str.sub` keeps the depth of its source**, because the result points into it.
- **A view is statement scoped.** It cannot be stored, returned, copied when affine, or
  used as a `mut` place.
- **Float text is the C library's.** `boofhead_f64_text` keeps the first `%.{p}e` text that
  `strtod` reads back as the same value; printf and strtod bound the round trip.
- **`Frozen[T]` is a two word handle.** It is `{ const void *data; uint64_t len; }`; the
  element type lives only in the Boofhead type and an index casts `data`. `mem.freeze`
  consumes the `Vec`, so the storage outlives the handle with no copy; the handle is
  copy-shaped because it only points at memory no one may write again.
- **A `Frozen` index is a read, not a place.** `f[i]` bounds checks and copies one
  element out. The index never becomes a mutable place, so `set f[i]`, a `mut` argument
  on it, `mem.fill`, and `mem.copy` are rejected by the read-only place rule or by
  resolving to no run at all; a `str` view is rejected because a `Frozen` is not
  `[]u8`, `Buf`, or `str`.

## Choices the spec leaves open

| Choice | Decision |
| --- | --- |
| `unit` in C | a one byte struct, not zero; no size operator observes it |
| `os.args` | excludes `argv[0]` |
| `vec.take` past the end | returns `None`; `vec.remove` traps |
| layout | struct fields sort by nonincreasing alignment with declaration-order ties; variant payload fields keep declaration order; only `Opt[bool]` (byte 2 `None`) and `Opt[str]` (null `data` `None`) use niches |
| `io.read_chunk` | clears the `Buf`, reads at most `cap` bytes once into it, returns the count, and keeps capacity for the next call; `0` means EOF |
| `--deny=nondet` | `E0209` with a zero span on the root file; the message names the import or call |
| provider rules | always checked, local per declaration: `E0210` at a direct `io`/`os`/`time`/`rand`/`par`/`task` call outside `main` or `provider`; `E0211` at a `provider` name outside `main` or `provider`; `E0212` at any root `main` call or function value; `provider` on root `main` is accepted as redundant |
| `--target` | a label on the C path, never a backend selector; the header must match before `-o`, else `B0003` |
| warnings | `W0001` and `W0002` are diagnostics; check exits 0 and an accepting case stays clean |
| emitted C | `(void)vN;` after an unused binding, and declared temps are zeroed, so `-Werror` stays clean |
| stack guard | 4000 live Boofhead calls on the process and 64 on a task's fixed 16 KiB stack, whose bound is also checked; exhaustion is T0005 |
| float text | shortest round-trip digits, positional while the leading exponent is `-6..20`, else `1e300`; `nan`, `inf`, and `-0` |
| float literals | typed by the expected type, `f64` as a non-float cast operand; out of range is `inf` or `0` |
| float compares | the C operator, so `NaN` is unequal to everything and `-0.0 == 0.0` |
| `math.min` and `max` | `fmin` and `fmax`, so a lone `NaN` loses; `math.abs` traps `T0002` on an integer minimum |
| `math` of an untyped literal | resolves to `f64`, since the argument type picks the overload |
| transcendentals | the target C library's libm through `-lm`, one implementation per target rather than one shipped with the compiler; X2 measures agreement on the supported targets only |
| `str.parse_f64` | a decimal float literal only: `inf`, `nan`, hex, and a leading `+` are kind 1 |
| generated C and `-Woverflow` | disabled by one pragma, because an out of range float literal is `inf` or `0` |
| `time`, `rand`, `sort` | `clock_gettime` nanoseconds; PCG32 XSH RR 64/32 with `inc` as `seq` and a zero extended 32-bit output; one stable merge sort with a per-call comparator context so parallel sorts share no callback state, and `sort.str` compares bytes |
| baseline ISA | SSE2 with no build flag; a runtime helper may use it only under `__SSE2__`, with the C11 loop as the fallback |
| `par` context argument | `ctx` is the first argument of all three calls. `CONCURRENCY.md` section 5 lists `par.chunks(ctx, lo, hi, grain, k)` and its worked example calls `par.chunks(table, 0, table.len, 65536, chunk_sum)`; the example is stale and the study is not edited. `par.map` and `par.update` are `(ctx, ...)` in both |
| a `par` kernel's purity | there is no `pure` marker in a function-pointer type, so the rule is local at the call site: the kernel argument must be a direct reference to a function whose `pure` bit is set, and its parameters must be copies. Anything else is `E0604`, and an affine kernel result is `E0412`. A `sort.by` callback inside a `pure` body follows the same direct-pure-function rule |
| the kernel crossing to the runtime | codegen emits one C thunk per call site and the thunk calls the kernel by name. The purity rule makes the name known at compile time, so no function pointer is passed and none can be forged |
| a `par` kernel's result | the result is the one value a worker produces that outlives its chunk, so it must carry no pointer: `par.map` and `par.chunks` require the kernel's return type, and `par.update` the element type, to be pointer-free under the checker's `contains_pointer`, else `E0607`. A kernel may still read through a `Frozen` in its context or a pointer-carrying element; only what it produces is restricted |
| a `par` trap's report | a trap inside a chunk records `(chunk index, formatted line)` in the trapping participant's own slot and the loop continues, so the lowest index is found after the join. The line has no frame chain: the calling thread's chain does not describe a worker's, and printing one would make the output depend on the count |
| `par` worker scratch | a worker enters a region from the one arena per chunk and exits it at the chunk boundary, so scratch is bounded and freed per chunk. Kernel scratch cannot escape, because the result must carry no pointer (`E0607`), so only a prim, an array of prims, or a struct of prims comes back |
| `par` work distribution | one atomic chunk counter and a mutex and condition around the job handoff, not a work-stealing deque. The output does not depend on it either way, and `hcf.9`'s overhead gate decides whether stealing earns its place |
| the worker count | `--workers=N` is a launcher flag: `boofhead` translates it to `BOOFHEAD_WORKERS` for the driver and the program and drops it; it never changes program stdout, stderr, or traps, nor program C text. The `--emit=asm` driver also reads `BOOFHEAD_WORKERS` for the split part count, which changes emitted part text and the native cache key. The runtime reads `BOOFHEAD_WORKERS`, else the affinity count, and clamps to 1 to 256 |
| `par` in the native backend | covered: one assembly thunk per call site with the C signature the runtime expects, which copies the context and the element into its own frame and calls the kernel with the backend's convention. Copying by size is what removes the SysV aggregate classes from the boundary, so a kernel may take and return any type the checker allows, including a struct of prims over sixteen bytes and an `f64` |
| `Task[T]` and `task` calls | An affine, pointer-carrying, pointer-sized handle. `task.spawn` takes a one-argument function value and copies a copy-shaped argument (else `E0412`); the result may be any type. `task.join` consumes the handle and adopts the task region into its spawn region so pointer-carrying results stay valid; `task.join_all` consumes `Vec[Task[U]]` and joins in index order. A depth-0 handle or container of handles left abandoned rather than joined or moved is `E0412`; inside a region, region exit joins any handle still live. |
| task execution | Stackful coroutines with a fixed guard-limited 16 KiB stack and the hand-written `boofhead_switch` (the measured six-register rsp swap, inlined per target; no state machine or function colour). At `BOOFHEAD_WORKERS` 1 a thread-local scheduler runs root and tasks on the calling thread; at more workers one native thread per spawn runs its own scheduler. A blocking `io.open` on a FIFO, `io.read_all`, `io.read_deadline`, `io.write_all`, or `io.stdin_bytes` tries the descriptor nonblocking, retries a FIFO writer via the scheduler, and on `EAGAIN` parks only the calling frame with its region, call depth, frame chain, task stack limit, and optional monotonic deadline saved, then resumes it when `poll` reports the descriptor ready or the deadline expires with `Err(IoErr { kind: 110 })` returned as a value, so another task stays runnable at every count. A second join is `E0410` through the ordinary move rule. Each task is listed in its spawn region, whose exit joins every remaining task before closing resources and freeing the arena. A task's implicit region joins its nested tasks before the parent joins it, so no task outlives its region. Spawn and join are the only ordering handoffs: plain on x86-64 TSO at one worker via the switch and pthread_create/join above one, with release/acquire fences needed on a weaker target. |

## Known limitations

- `File` is copyable, so two copies can close or use one fd; region exit does not double
  close but a stale copy can still be used. A version 2 candidate is an affine handle.
- A `mut` scalar argument inside a region is rejected; the rule ignores the type.
- A shallow container copied from inside a region is rejected even when its element
  type has no pointers. The checker uses the container depth.
- Nesting beyond 96 constructs or 128 operators is `E0001`.

## The Boofhead compiler

- **Region free.** `boofhead-c` allocates at depth 0 for its whole run. A region in the
  compiler would reject its own tables under the equal-depth rule.
- **The AST, id, and token arenas are chunks.** 4096 nodes, 4096 ids, and 1024 tokens
  per chunk, found by shifting the index and masking it; a grow allocates one chunk and
  copies nothing. Doubling left the compiler holding 94 MiB to keep 63 MiB into a check
  of its own source; the chunked arenas hold 9 MiB of nodes and 15 MiB of tokens for
  24 MiB live. A read does not re-check the arena length, because the id comes from the
  compiler's own graph. Field writes go through `ast.set_<field>`: a chunk element is
  not a place the language lets you assign through.
- **Types intern by display text.** Type id equality and mangling read the interned `display` text.
- **Emitter order is contract.** Interning, declaration order, binding uids, and temp
  numbering follow one traversal, so two builds of one source emit the same bytes.
- **Staging is private; published artifacts persist.** Each build claims a unique staging
  directory with an exclusive `mkdir` and removes it on success or failure; content addressed C, assembly, and runtime artifacts stay under the host temp root (`BOOFHEAD_TMPDIR`, then `TMPDIR`, then `/tmp` on POSIX or `%TEMP%` on Windows) keyed by text hash.
- **Artifacts are content addressed.** The key is the text hash mixed with the driver; a
  hit copies the binary instead of running `cc`, so a repeated `run` costs 0.003s and the
  warm corpus 0.2s. The runtime object uses runtime text and driver as its key. The entry is
  renamed into place, so a racing build sees no partial file, and nothing is evicted;
  `BOOFHEAD_KEEP_C` on `build` bypasses the cache and asks for the emitted text; `run`
  always uses the cache.
- **Map is 64-entry sorted blocks.** A single sorted array moved the whole tail per
  insert, 36.25 GB of nodes and 93 percent of the front end's time; blocks cap the move
  at one block, keep key order, and reuse a cleared node from a per-map free list. The
  front end went 2.42s to 0.193s. Deletes do not merge underfull nodes, so a long
  delete-heavy phase pays more comparisons.
- **The small runtime helpers are `static inline`.** An out-of-line call per byte cost
  the string benchmark 93ms of its 231ms; the inner helpers recover it (231ms to 138ms).
  Public `boofhead_*` entry points stay non-static so the native backend can link them.
- **Invalid UTF-8 prints the raw byte.** A caret echoes the source bytes and JSON diagnostics and spans agree; the corpus compares those.
- **The parser keeps one unreachable node** because comparison recovery discards an operand the arena still holds.
- **The native loop is the development path.** G6 measured the native self-compile at
  1.31s against 35.10s for the C release build (one run); `gates/G6.txt` holds the budgets.
- **The native backend emits assembly text.** `--emit=asm` writes x86-64 System V
  assembly, assembles it to a hash-named object, links the runtime object, and keeps both
  texts. `--emit=native` names the same path, because the assembler does produce the
  machine code. `--emit=c` stays the release path. `--opt=0|1|2` is the native
  optimiser level, and it selects the native backend when `--emit` is absent.
- **The optimiser tiers are gated, and its proof is local.** Level 1 rewrites `/` and
  `%` by a constant below 2^31 to a magic multiply and a shift; at or over it the
  hardware divide stays. Level 2 also drops a bound a block proved, proves integer
  intervals from a comparison, an exact `as`, `/`, `%`, and `+ - *` by a constant, and
  drops an overflow branch that cannot take and a constant divide's sign fixup where
  the magic multiply is exact. It carries scalar locals and free loop residues in `%rbx`
  and `%r12` to `%r15`. A branch in a pinned loop clears unprotected entries and keeps
  its pins live; outside one it writes every dirty entry back and empties the map. A
  `mut` argument or an address taken writes the place back and drops it. A pinned loop
  keeps its scalars across statements, branches and iterations and flushes them at exit.
  A fact dies when its binding is written, and a loop head hides what an enclosing block
  proved. `tools/optdiff.py` proves the levels agree, and G7's self-host is byte
  identical at every level, which caught the writeback bug.
- **Both backends share one bound and interval analysis.** `analysis.bh` owns index facts,
  loop ranges, versions, and the call epoch; the C emitter proofs and native level 2
  bounds and overflow proofs read the same facts. `--opt` cannot gate the C path:
  `--opt` with `--emit=c` is `B0003`.
- **The asm backend covers what it claims.** `tools/g7.py --require-all` agrees with the
  C backend on every program it covers, and its three native stages are byte identical.
  A construct outside the subset sets a reason and exits 3 with `the asm backend does not
  cover <what>`, so a future gap cannot pass.
- **Every Boofhead function takes a hidden result pointer and one pointer per parameter.**
  Value arguments point at a caller copy, `mut` at the caller place, and `view` at the
  value. That keeps structs, arrays, and enums out of the SysV aggregate rules. Every
  expression owns a frame slot sized by the shared `layout.bh`, so a slot holds a struct
  exactly as the C printer declares it.
- **One layout and builtin plan serve both backends.** `layout.bh` owns type sizes and
  offsets; `plan.bh` owns builtin helpers, argument and result shapes. Printers keep their own sequences.
- **A slot holds the canonical value.** Every scalar in a frame slot or in `%rax` is
  sign extended for a signed type and zero extended for an unsigned one, and re-normalised
  after a runtime helper call, since the C ABI only guarantees the low half of an
  `int32_t` return.
- **The native binary is reproducible, the C one is not.** The asm path assembles to its
  own hash-named object before linking, so native stages 1 to 3 are byte identical. The C
  compiler embeds the compiled file's path, so G5 compares stage 0 by emitted C.
- **Stage 0 is committed C.** `bootstrap/boofhead-c.c` is the C the compiler emits for
  itself, so a checkout builds with a C compiler alone. `tools/bootstrap.py --check`
  fails on a stale copy, and G5 runs the corpus through stage 0.
- **`fmt --check` shows one hunk.** The first line that differs, under a two-line
  header. G5 compares the verdicts.
- **The compiler injects its host I/O capability.** `host.bh` defines `Io` with
  function-pointer fields and `provider` wrappers for the effectful `io` builtins, plus
  `io_default()` for the composition root. `main` constructs `Io` once and passes it
  through `checker` (`Chk.io` and `load_module`), `codegen` (`Gen.io`), `asm` (`Asm.io`),
  and `grammar.print_grammar`. Those reusable modules call fields and never name an
  effectful builtin directly. `main.bh` process-driver helpers that wrap `os`, `time`,
  `task`, or direct CLI output are `provider`; probes inject `Io` where they reuse
  file helpers and use `provider` for diagnostic output adapters.

## Evidence

`python3 tools/corpus.py` compares diagnostics by `(code, file, start, end)` and stdout,
stderr, and exit exactly. `tools/strict.py` holds the emitted C to `-Werror` and the
sanitizers; `tools/g5.py` runs the stages, corpus, `fmt`, and `grammar`; `tools/g6.py`
measures the loop. `gates/G5.txt` and `G6.txt` are recorded; `G2.txt`, `G4.txt`, and
`coverage.txt` came from the host before it was deleted and cannot be reproduced.
