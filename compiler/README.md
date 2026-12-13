# Cairn Host Compiler

This is the M1 host compiler from `ROADMAP.md`. It compiles the Cairn-0 subset in
`BOOTSTRAP.md` Section 4 through a C backend. It is written in Python 3.14 with no
third party packages and it is meant to be deleted at M4, when the compiler written in
Cairn reaches its fixpoint.

`SPEC.md` is normative. This directory implements it and records the few choices the
spec leaves open. Where an example and the spec disagreed, the example and the
grammar were corrected together. Those corrections are listed below.

## Use

```
./cairn check examples/sum.crn
./cairn check examples/sum.crn --format=json
./cairn check examples/sum.crn --format
./cairn run examples/sum.crn
./cairn build examples/sum.crn -o /tmp/sum
./cairn test examples/hello.crn --deny=nondet
./cairn fmt examples/sum.crn
./cairn fmt --check examples/sum.crn
./cairn grammar
```

`check` exits 0 on success and 1 on diagnostics. `build` writes C to a temporary file
and invokes `cc` with `-std=gnu11 -O2 -fno-strict-aliasing -lm`. `run` builds to a
temporary directory and returns the program's exit code. `CAIRN_KEEP_C=1` keeps the
generated C and prints its path. `CC` selects the C compiler.

## Pipeline

| Module | Role |
| --- | --- |
| `cairn/tokens.py`, `lexer.py` | Tokens, keywords, reserved words, UTF-8 validation |
| `cairn/ast.py`, `parser.py` | Recursive descent for the grammar in SPEC Section 3 |
| `cairn/fmt.py` | One canonical form, comments preserved |
| `cairn/types.py` | Semantic types, layout, copy shape, pointer reach |
| `cairn/library.py` | Builtin module signatures and resolution |
| `cairn/checker.py` | Modules, names, types, moves, depth, views, match, diagnostics |
| `cairn/codegen.py` | One C file per program |
| `cairn/runtime.py` | `RUNTIME_C`, the C runtime fragment |
| `cairn/driver.py` | CLI, diagnostics output, C compilation |
| `cairn/grammar.py` | `cairn grammar` JSON tables |

The host compiler is 8.8k lines of Python. A check of one example takes about 130 ms,
dominated by Python startup. That number is not the G6 budget, which measures the
self-hosted compiler in Cairn.

## Implemented

- Lexer and parser for the full grammar, including trailing commas, call argument
  modes, comments, all escapes, and error recovery.
- Canonical formatter with no options. It formats all eight examples byte for byte.
- Full Cairn-0 checking. Types, mandatory annotations, case rules, modules and
  imports, constants, moves, copy shape, one-integer regions, statement scoped views,
  mut/view exclusivity, match coverage, and every diagnostic code in Appendix C that
  the subset can reach.
- C backend for all eleven statement forms, all expressions, arrays, structs, enums,
  `Opt`, `Res`, `Vec`, `Buf`, `Map`, `str`, slices, function pointers, regions, and
  checked integer arithmetic. Generated C is warning clean under `-Wall -Wextra`.
- C runtime for region allocation, traps, Vec, Buf, str, ordered Map, stable merge
  sort, memory helpers, printing, IO, OS, and test assertions.
- The Cairn-0 library in `CONTRACT.md`, including `os.spawn` and file IO.
- Text and JSON diagnostics, sorted by file, offset, and code.
- `cairn fmt`, `cairn grammar`, and `cairn test --deny=nondet`.

Verified on 8 examples and a 78 case corpus. `tools/gate2.py` records the gate.

## Deliberate choices

**Python host.** `BOOTSTRAP.md` names Rust as a working assumption for the throwaway
host, not a requirement. Python has no build step, so the whole compiler is the diff a
reviewer reads. The artifact to keep is the C backend and the corpus, not the host.

**Call argument modes.** The examples write `call vec.push(mut v, x);` but the original
grammar omitted argument modes and could not parse them. `SPEC.md` Section 3 and 5.5
and `grammar/cairn.ebnf` now include `arg = mode? expr`, require `mut` on arguments
bound to `mut` parameters, and allow the implicit conversion for `view` and `[]T`.
A `mut` or `view` marker on the wrong parameter is `E0101`.

**Slice spelling.** The examples write `[]T`, while the original grammar wrote `[T]`.
`[]T` is now the only spelling in `SPEC.md` and the grammar.

**`map.set`.** `set` is a keyword, so the original call grammar could not derive
`map.set(...)`. The grammar now allows a module-qualified call to name `set`.

**Depth at a `mut` call.** A function body is checked at relative depth 0. At a call,
a pointer carrying value passed to a `mut` parameter must have the caller's current
depth, otherwise `E0302`. A `view`, `[]T`, or copy-shaped argument may be shallower.
This keeps the one-integer model sound without per-parameter depth symbols. It can
reject a program that passes an outer container mutably inside a region block.

**Allocating builtins and regions.** `vec.push`, `vec.insert`, `vec.copy`,
`vec.reserve`, `map.set`, and the allocating `buf.push*` family require the container
to be at the current depth. A container declared outside a region cannot be grown
inside it, because growth allocates in the region and leaves the outer header pointing
into memory the region frees. `vec.clear`, `vec.pop`, `vec.remove`, `vec.take`,
`map.clear`, `map.del`, `buf.clear`, `mem.copy`, `mem.fill`, and `sort.by` do not
allocate and use precise depth checks. Reuse with `clear` is safe. Reuse with `push`
needs the container at the current depth, or the growth done before entering the
region. This is stricter than the retained-container sentence in `SPEC.md` 5.3. The
stricter rule is the sound reading of the one-integer model.

**File is a resource.** `File` is a distinct type with C representation `int32_t`, and
it counts as pointer carrying for depth. The region that opened a `File` closes it on
exit, so a `File`, an `Opt[File]`, a `Res[File, ...]`, or a struct holding one cannot
escape a region: that is `E0301`. `IoErr`, `OsErr`, and `ParseErr` stay pointer free
structs. A consequence is that `-1` is no longer a valid `File` sentinel; return
`Opt[File]` or trap instead.

**Byte views.** A `[]u8` argument accepts `str` and `Buf` values in addition to arrays,
`Vec[u8]`, and slices. The slice is read-only, so the conversion is sound. This is what
makes `io.write_all(f, buf)` and `str.from_bytes(buf)` usable.

**JSON diagnostics.** `BOOTSTRAP.md` lists `--format=json` as excluded by `B0004`. The
corpus needs stable spans, so JSON output is implemented and `B0004` is never emitted.
The flag is a host tool, not a language feature.

**Unit representation.** `unit` is a one byte C struct in generated code, not zero
bytes. The language has no size operator and no interop, so the difference is not
observable. Appendix B remains the specification.

**Mutable byte destinations.** `mem.copy` and `mem.fill` take `mut dst`. A read-only
`[]T` parameter or a `view` root cannot be a destination. The source of `mem.copy`
stays read-only and may be a `str`, `Buf`, array, or `Vec`.

**Header sizes.** `SPEC.md` listed `Vec` and `Buf` headers as 32 bytes but the field
list sums to 24 on a 64-bit target. The spec is corrected to 24 and the C runtime uses
24. `str`, `Map`, and `[]T` are 16.

**Reserved names.** `Vec`, `Buf`, `Map`, `Opt`, and `Res` are reserved for the builtin
types, so a user struct or enum with one of those names is `E0204`.

**Small library choices.** `vec.take` past the end returns `None` instead of trapping.
`os.args()` excludes `argv[0]`. `os.trap` reports the call site. Float printing and
`T0007` do not exist because floats are excluded.

## Not implemented

Floats and float printing, `math`, `time`, `rand`, `sort.u64`, `sort.i64`, `sort.str`,
the native backend, `--opt`, the incremental cache, and the Cairn-written compiler.
They are M6, M7, and M3 work in `ROADMAP.md`.

## Verification

```
python3 -m unittest discover -s compiler/tests -v
python3 tools/corpus.py
python3 tools/strict.py
python3 tools/speclint.py
python3 tools/gate2.py
```

The unit suite covers the lexer, parser, formatter, checker, C runtime, codegen, and
the corpus runner. `tools/strict.py` rebuilds every example and every accepting corpus
case with `-Wall -Wextra -Werror` and `-fsanitize=address,undefined` and replays the
recorded output, which is what keeps the emitted C warning clean. The corpus runner
compares diagnostics by code, file, start, and
end, and compares stdout and exit code exactly. `tools/gate2.py` writes
`gates/G2.txt`.
