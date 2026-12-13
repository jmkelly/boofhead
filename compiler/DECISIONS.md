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
  uids, and temp numbering reproduce the host's traversal order, because G4 compares
  whole C files.
- **`fmt` and `grammar` are host only.** `cairn-c` implements `check`, `build`, `run`,
  and `test`, including `--deny=nondet`. A fixed-point compiler cannot call Python, so
  M4 needs those two commands in Cairn or a recorded scope cut.
- **Temp C files persist.** Cairn-0 has no file removal, so `cairn-c` writes
  `/tmp/cairn-<hash>.c` keyed by the emitted text and leaves it.
- **Invalid UTF-8 text output differs.** The host prints U+FFFD in the caret excerpt;
  `cairn-c` prints the raw byte. JSON diagnostics and every code and span agree.
- **The parser keeps one unreachable node.** The host's non-associative comparison
  recovery discards a parsed operand; the arena keeps it, unreferenced.
- **The self-build cost is the C compiler.** On 2026-12-13, `cairn-c` checked 13,128
  lines in 1.05s, emitted C in 1.13s, and GCC 16.2 at `-O2` took 17.8s on the 1.68MB,
  42,427-line single translation unit. The 19 to 20 second stage build is therefore
  the system C compiler, not the Cairn code. M5 decides whether the G6 self-compile
  target covers the C compiler, and M6 removes it from the development loop.

## Evidence

`python3 -m unittest discover -s compiler/tests` covers the front end, checker, codegen,
and runtime. `python3 tools/corpus.py` compares diagnostics by `(code, file, start,
end)` and compares stdout, stderr, and exit exactly. `python3 tools/strict.py` holds the
emitted C to `-Werror` and the sanitizers. `python3 tools/g4.py --c` compares the host's
C with `cairn-c`'s byte for byte, and `--corpus` runs both compilers. `gates/G2.txt`,
`gates/G4.txt`, and `gates/coverage.txt` are the recorded runs.
