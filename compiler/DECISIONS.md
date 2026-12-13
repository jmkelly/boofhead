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

## Evidence

`python3 -m unittest discover -s compiler/tests` covers the front end, checker, codegen,
and runtime. `python3 tools/corpus.py` compares diagnostics by `(code, file, start,
end)` and compares stdout, stderr, and exit exactly. `python3 tools/strict.py` holds the
emitted C to `-Werror` and the sanitizers. `gates/G2.txt` and `gates/coverage.txt` are
the recorded runs.
