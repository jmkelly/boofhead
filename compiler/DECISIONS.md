# Cairn implementation decisions

`SPEC.md` is normative and wins over this file. `compiler/CONTRACT.md` holds the
interfaces. This file holds the interpretation choices that are still live, so a
maintainer does not re-litigate them; the corpus is the evidence.

## Rules with a soundness reason

- **Equal depth for allocating builtins.** `vec.push`, `vec.insert`, `vec.copy`,
  `vec.reserve`, `map.set`, and the allocating `buf.push*` family need the container at
  the caller's depth (`ALLOCATING_MUT` in `library.crn`), because growth allocates in the
  current region and a shallower header would outlive its data. A container declared
  outside a region cannot be grown inside it even with capacity reserved; `clear` is safe
  because it keeps capacity.
- **A `mut` argument to a user function is at the caller's depth**, scalars too, so a
  `mut` scalar argument inside a region is `E0302`. `mem.swap` is exempt. That keeps one
  symbolic depth sound without per-parameter depth symbols.
- **`File` counts as pointer carrying.** An empty nominal type mapped to `int32_t`, and
  its region closes it, so a `File` or any type containing one cannot escape.
- **`str.sub` keeps the depth of its source**, because the result points into it.
- **A view is statement scoped.** It cannot be stored, returned, copied when affine, or
  used as a `mut` place.
- **Float text is the C library's.** `cairn_f64_text` tries `%.{p}e` from one digit up
  and keeps the first text `strtod` reads back as the same value, so printf and strtod
  bound both the digits and the round trip.

## Choices the spec leaves open

| Choice | Decision |
| --- | --- |
| `unit` in C | a one byte struct, not zero; no size operator observes it |
| `os.args` | excludes `argv[0]` |
| `vec.take` past the end | returns `None`; `vec.remove` traps |
| `--deny=nondet` | `E0209` with a zero span on the root file; the message names the import or call |
| warnings | `W0001` and `W0002` are diagnostics; check exits 0 and an accepting case stays clean |
| emitted C | `(void)vN;` after an unused binding, and declared temps are zeroed, so `-Werror` stays clean |
| stack guard | 4000 live Cairn calls, and exhaustion is T0005 |
| float text | shortest round-trip digits, positional while the leading exponent is `-6..20`, else `1e300`; `nan`, `inf`, and `-0` |
| float literals | typed by the expected type, `f64` as a non-float cast operand; out of range is `inf` or `0` |
| float compares | the C operator, so `NaN` is unequal to everything and `-0.0 == 0.0` |
| `math.min` and `max` | `fmin` and `fmax`, so a lone `NaN` loses; `math.abs` traps `T0002` on an integer minimum |
| `math` of an untyped literal | resolves to `f64`, since the argument type picks the overload |
| `str.parse_f64` | a decimal float literal only: `inf`, `nan`, hex, and a leading `+` are kind 1 |
| generated C and `-Woverflow` | disabled by one pragma, because an out of range float literal is `inf` or `0` |
| `time`, `rand`, `sort` | `clock_gettime` nanoseconds; PCG32 XSH RR 64/32 with `inc` as `seq` and a zero extended 32-bit output; one stable merge sort, and `sort.str` compares bytes |

## Known limitations

- `File` is copyable, so two copies can close or use one fd. Region exit does not double
  close, but a stale copy can still be used. A version 2 candidate is an affine handle.
- A `mut` scalar argument inside a region is rejected; the rule ignores the type.
- A shallow container copied from inside a region is rejected even when its element
  type has no pointers. The checker uses the container depth.
- The parser accepts any keyword after `.`, and the checker rejects all but `set`.
- The asm backend refuses a call with more than thirteen arguments (eight stack slots).

## The Cairn compiler

- **Region free.** `cairn-c` allocates at depth 0 for its whole run. A region in the
  compiler would reject its own tables under the equal-depth rule.
- **Arenas of copy-shaped records.** AST nodes and type records are flat arenas.
  Nested lists are `(start, len)` pairs into flat id arenas. Node id 0 is absent and
  type id 0 is `unit`.
- **Types intern by display text.** Two type ids are equal exactly when their
  `display` strings match. The checker's container rules and codegen's mangling read
  the interned id.
- **Emitter order is contract.** String interning, type declaration order, binding
  uids, and temp numbering follow one traversal, so two builds of one source emit the
  same bytes.
- **Temp files persist.** Cairn-0 has no file removal, so `cairn-c` leaves the C or
  assembly, the assembly object, and the runtime object under `/tmp`, keyed by a hash of
  their texts. Two builds at once never share a partial object.
- **Artifacts are content addressed.** The key is the hash of the text the build would
  hand the toolchain, mixed with the driver, and a hit copies the finished binary instead
  of running `cc`: a repeated `run` costs 0.003s instead of 0.99s, and a warm corpus of
  109 cases costs 0.2s. The entry is written beside its name and renamed, so a racing
  build never sees a partial file. Nothing is evicted, like every other /tmp artifact,
  and `CAIRN_KEEP_C` bypasses the cache because it asks for the text.
- **Map is 64-entry sorted blocks.** A single sorted array moved the whole tail per
  insert: the compiler's check of its own source moved 36.25 GB of nodes, 93 percent of
  its time. Blocks cap the move at one block, keep key order, and reuse a cleared node
  from a per-map free list. Measured: 100k random inserts 4.373s to 0.031s, 100k lookups
  0.020s to 0.025s, the front end 2.42s to 0.193s. Deletes do not merge underfull nodes;
  the cost is more comparisons after a long delete-heavy phase.
- **The small runtime helpers are `static inline`.** An out-of-line call per byte cost
  the string benchmark 93ms of its 231ms; the inner helpers alone recover all of it
  (231ms to 138ms). The public `cairn_*` entry points stay non-static because the native
  backend links the runtime object.
- **Invalid UTF-8 prints the raw byte.** A caret excerpt echoes the source bytes; the
  JSON diagnostics and every span agree either way, and the corpus compares those.
- **The parser keeps one unreachable node.** The host's non-associative comparison
  recovery discards a parsed operand; the arena keeps it, unreferenced.
- **The native loop is the development path.** G6 measured the native self-compile at
  0.94s median against 25.7s for the C release build, and the loop at 1.14s with 0.20s
  of it the corpus runner. `gates/G6.txt` holds the numbers and the budgets.
- **The native backend emits assembly text.** `--emit=asm` writes x86-64 System V
  assembly, assembles it to a hash-named object, links the runtime object, and keeps both
  texts. `--emit=native` names the same path, because the assembler does produce the
  machine code. `--emit=c` stays the release path. `--opt=0|1|2` is the native
  optimiser level, and it selects the native backend when `--emit` is absent.
- **The optimiser tiers are gated, and its proof is local.** Level 1 rewrites `/` and
  `%` by a constant below 2^31 to a magic multiply and a shift; at or over it, the
  hardware divide stays. Level 2 drops a bound only when a block wrote `i < place.len`
  and no call or assignment moved the epoch since. `tools/optdiff.py` proves both.
- **The asm backend covers what it claims.** `tools/g7.py --require-all` agrees with the
  C backend on every program it covers, and its three native stages are byte identical.
  A construct outside the subset sets a reason and exits 3 with `the asm backend does not
  cover <what>`, so a future gap cannot pass.
- **Every Cairn function takes a hidden result pointer and one pointer per parameter.**
  Value arguments point at a caller copy, `mut` at the caller place, and `view` at the
  value. That keeps structs, arrays, and enums out of the SysV aggregate rules. Every
  expression owns a frame slot sized by the C layout, so a slot holds a struct exactly
  as `codegen.crn` would.
- **A slot holds the canonical value.** Every scalar in a frame slot or in `%rax` is
  sign extended for a signed type and zero extended for an unsigned one, and re-normalised
  after a runtime helper call, since the C ABI only guarantees the low half of an
  `int32_t` return.
- **The native binary is reproducible, the C one is not.** The asm path assembles to its
  own hash-named object before linking, so native stages 1 to 3 are byte identical. The C
  compiler embeds the compiled file's path, so G5 compares stage 0 by emitted C.
- **Stage 0 is committed C.** `bootstrap/cairn-c.c` is the C the compiler emits for
  itself, so a checkout builds with a C compiler alone, and it cannot expire the way a
  frozen host would. `tools/bootstrap.py --check` fails on a stale copy and G5 runs the
  corpus through stage 0, so a bootstrap that no longer compiles the source fails loudly.
- **`fmt --check` shows one hunk.** The first line that differs, under a two-line
  header. G5 compares the verdicts.

## Evidence

`python3 tools/corpus.py` compares diagnostics by `(code, file, start, end)` and
compares stdout, stderr, and exit exactly. `python3 tools/strict.py` holds the emitted C
to `-Werror` and the sanitizers. `python3 tools/g5.py` runs the stages, the corpus,
`fmt`, and `grammar`, and `python3 tools/g6.py` measures the loop. `gates/G5.txt` and
`gates/G6.txt` are the recorded runs; `G2.txt`, `G4.txt`, and `coverage.txt` were
recorded against the host before it was deleted and cannot be reproduced.
