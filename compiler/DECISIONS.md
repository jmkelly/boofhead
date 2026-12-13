# Cairn implementation decisions

`SPEC.md` is normative and wins over this file. `compiler/CONTRACT.md` holds the
interfaces. This file holds the interpretation choices that are still live, so a
maintainer does not re-litigate them. Corrections that changed `SPEC.md` or the grammar
live in those documents, and the corpus is the evidence.

## Rules with a soundness reason

- **Equal depth for allocating builtins.** `vec.push`, `vec.insert`, `vec.copy`,
  `vec.reserve`, `map.set`, and the allocating `buf.push*` family need the container at
  the caller's current depth. That set is `ALLOCATING_MUT` in `library.py`. Growth
  allocates in the current region, so a shallower header would outlive its data. A
  container declared outside a region cannot be grown inside it, even with capacity
  reserved. `clear` is safe because it keeps capacity.
- **A `mut` argument to a user function is at the caller's depth.** The rule applies to
  scalars too, so a `mut` scalar argument inside a region is `E0302`. `mem.swap` is
  exempt. This keeps one symbolic depth sound without per-parameter depth symbols.
- **`File` counts as pointer carrying.** It is an empty nominal type mapped to
  `int32_t` in C, and its region closes it. A `File`, or any type containing one,
  cannot escape that region.
- **`str.sub` keeps the depth of its source**, not the caller's, because the result
  points into the source.
- **A view is statement scoped.** It cannot be stored, returned, copied when the inner
  type is affine, or used as a `mut` place.
- **Generated C is one translation unit.** `RUNTIME_C` is a Python string, so there is
  no separate runtime source file to install.

## Choices the spec leaves open

| Choice | Decision |
| --- | --- |
| JSON diagnostics | implemented for the corpus; `B0004` exists and is never emitted |
| `unit` in C | a one byte struct, not zero; no size operator observes it |
| `os.args` | excludes `argv[0]` |
| `vec.take` past the end | returns `None`; `vec.remove` traps |
| `--deny=nondet` | reuses `B0002` with a zero span; the message names the import or call |
| warnings | `W0001` and `W0002` are diagnostics; check exits 0 and an accepting case stays clean |
| emitted C | `(void)vN;` after an unused binding, and declared temps are zeroed, so `-Werror` stays clean |
| stack guard | 4000 live Cairn calls, and exhaustion is T0005 |

## Known limitations

- `File` is copyable. Two copies can close or use one fd. The runtime removes a closed
  descriptor from its region, so region exit does not double close, but a stale copy can
  still be used. A version 2 candidate is an affine handle with `view File` on
  read/write and a by-value `io.close`.
- A `mut` scalar argument to a user function inside a region is rejected, because the
  equal-depth rule does not look at the type.
- A shallow container copied from inside a region is rejected even when its element
  type has no pointers. The checker uses the container depth.
- The parser accepts any keyword after `.`, and the checker rejects all but `set`.
- `Map` is a sorted dynamic array, so insert is O(n).
- The host's `types.is_numeric` is dead and raises on any `Prim`, because `INT_WIDTH`
  is a dict. The Cairn port implements the evident intent; no host caller existed.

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
  uids, and temp numbering reproduce the host's traversal order, because G4 compared
  whole C files while the host existed.
- **`fmt` and `grammar` are in Cairn, not the host.** A fixed-point compiler cannot
  call Python, so both commands moved before the host goes.
- **Temp C files persist.** Cairn-0 has no file removal, so `cairn-c` writes
  `/tmp/cairn-<hash>.c` keyed by the emitted text and leaves it.
- **Invalid UTF-8 prints the raw byte.** A caret excerpt echoes the source bytes, so
  text output carries them unchanged. JSON diagnostics and every code and span agree
  either way, and the corpus compares those, not the excerpt.
- **The parser keeps one unreachable node.** The host's non-associative comparison
  recovery discards a parsed operand; the arena keeps it, unreferenced.
- **The self-build cost is the C compiler.** G6 measured it on 2026-12-13: the front
  end takes 1.13s and emit brings that to 1.21s, while the C compiler at `-O2` takes
  19.23s on the 1.84MB, 46,433-line single translation unit and 3.59s at `-O0`. A
  self-compile is therefore 20.5s, 94 percent of it the C compiler. The G6 targets
  stand as written and two of the four are met; the two misses name the C compiler as
  the limiter, and M6 removes it.
- **The native backend emits assembly text.** `--emit=asm` writes x86-64 System V
  assembly and lets the system assembler and linker finish, which measured 0.61s for
  220,302 lines against 19.44s for `gcc -O2` on the same program as C. `--emit=c` stays
  the release path. `--emit=native` is still a `B0003` rejection, because nothing emits
  machine code yet.
- **The asm backend refuses what it does not cover.** A construct outside the subset
  sets a reason and exits 3 with `the asm backend does not cover <what>`; `tools/g7.py`
  counts those as unsupported, so a gap can never look like a pass. Widths are covered
  for every integer type, and structs, arrays, `match`, `for`, regions, views, and the
  builtin modules are not yet.
- **A slot holds the canonical value.** Every value in a frame slot or in `%rax` is
  sign extended for a signed type and zero extended for an unsigned one, so 64-bit
  registers can carry any Cairn integer and comparisons only choose `setl` or `setb`.
  A value narrower than 64 bits is re-normalised after every runtime helper call, since
  the C ABI only guarantees the low half of an `int32_t` return.
- **The asm frame reserves 512 bytes for temporaries.** Locals grow down from `%rbp`
  and the spill area sits below them, so a function that wants more than 32 locals is
  refused rather than silently overlapping. The compiler's largest functions have to be
  measured against that bound before it can compile itself.
- **The binary is not reproducible, the C is.** The C compiler embeds the path of the
  file it compiles, so the same C at two paths gives two binaries. `cairn-c` names its
  temporary C by the hash of the text, so every stage after the bootstrap compiles the
  same path and the binaries match. Stage 0 compiles `bootstrap/cairn-c.c`, so G5
  compares it by emitted C and stages 1 to 3 by binary.
- **Stage 0 is committed C, not the host.** `bootstrap/cairn-c.c` is the C the compiler
  emits for itself, so a checkout builds with a C compiler alone, and it cannot expire
  the way a frozen Python host would when the language moves past Cairn-0.
  `tools/bootstrap.py --check` fails on a stale copy and G5 runs the corpus through
  stage 0, so a bootstrap that no longer compiles the current source fails loudly.
- **`fmt --check` names one line, not a diff.** The host printed a unified diff from
  difflib, which is Python only. `cairn-c` prints the first line that differs and its
  number. Exit codes agree; the text does not, and G5 compares exit codes.

## Evidence

`python3 tools/corpus.py` compares diagnostics by `(code, file, start, end)` and
compares stdout, stderr, and exit exactly. `python3 tools/strict.py` holds the emitted C
to `-Werror` and the sanitizers. `python3 tools/g5.py` runs the stages, the corpus,
`fmt`, and `grammar`, and `python3 tools/g6.py` measures the loop. `gates/G5.txt` and
`gates/G6.txt` are the recorded runs; `G2.txt`, `G4.txt`, and `coverage.txt` were
recorded against the host before it was deleted and cannot be reproduced.
