# Cairn port contract (M3)

`SPEC.md` is normative. `compiler/CONTRACT.md` owns the host interfaces. This file owns
the Cairn-written compiler, `cairn-c`, its data model, and the order the port lands.

M3 gate is G4, recorded in `gates/G4.txt`. The two measures are corpus parity and
identical emitted C. `ROADMAP.md` owns the gate.

## Scope

`cairn-c` implements `check`, `build`, and `run`. `fmt`, `grammar`, and
`test --deny=nondet` stay in the host until M4. A ported `cairn test` runs the program
and ignores the deny flag. Deferred features are recorded in `compiler/DECISIONS.md`.

The C emitter is the only backend. Floats, `math`, `time`, and `rand` remain `B0xxx`
rejections, unchanged from the host.

## Build shape

One Cairn program, one binary, modules from `selfhost/`.

```
./cairn build selfhost/main.crn -o /tmp/cairn-c
python3 tools/g4.py --c          # byte diff of emitted C, examples and accepting cases
python3 tools/g4.py --corpus     # corpus through cairn-c
python3 tools/g4.py --record     # gates/G4.txt
```

The runtime C text is embedded. `selfhost/runtime_text.crn` is generated from
`compiler/cairn/runtime.py` by `tools/embed_runtime.py`, so the embedded bytes are the
host's bytes by construction.

## Modules

| File | Owns |
| --- | --- |
| `main.crn` | CLI, module loading, build and run, exit codes |
| `diag.crn` | sources, spans, diagnostics, text and JSON output |
| `tokens.crn` | token kinds, keyword and reserved tables, `Tok` |
| `lexer.crn` | source bytes to tokens |
| `ast.crn` | node arena, node kinds, builders, accessors |
| `parser.crn` | tokens to nodes |
| `types.crn` | type arena, interning, display, layout, copy and pointer shape |
| `library.crn` | builtin signatures and builtin module tables |
| `checker.crn` | module graph, signature tables, body checking, `Program` |
| `codegen.crn` | C text, byte identical to the host emitter |
| `runtime_text.crn` | generated runtime C chunks |

Dependencies point down this list only. `checker.crn` defines `Program`, the record
`codegen.crn` reads. `main.crn` owns process boundaries and nothing else.

## Data model

A record stored in a `Vec` MUST be copy-shaped, so every field is an integer, `bool`,
`str`, or a nested copy-shaped struct. A `Vec` or `Map` field is allowed only on a
struct held directly as a local or in a single-slot context (`Ast`, `Types`,
`Program`, `Gen`), never inside a `Vec` element.

Nested data is an index or a `(start, len)` pair into a flat arena.

- `Node.a`, `b`, `c`, `d` are node, type, or arena ids. `0` means absent for a node id.
- `Node.n` is a literal value or an array length.
- `Node.text` is a name or literal text. `Node.text2` is a second name or the raw
  source text of a literal.
- `Node.flags` carries the argument and parameter mode, `0`, `1` for `view`, `2` for
  `mut`, and bit 2 for an array repeat literal.
- `Node.start` and `Node.end` are byte offsets; `Node.file` indexes `Diags.sources`.
- Node ids are program wide and start at 1. `0` is "no node".
- Type ids are program wide. `0` is `unit`. Type equality is id equality.
- Type ids are interned by their canonical `display` text in `Types.intern`.

`Map` values are `u32` or `u64` indices. `Map` is never iterated where output order
matters. Ordered things are `Vec`s. Name keys are `"module.name"`, which is
unambiguous because identifiers cannot contain a dot.

### The AST arena

`ast.crn` owns the exact node kind constants and field meanings. Read it before
writing the parser, checker, or emitter. It provides `node()`, `kid()`, `kid_count()`,
`span()`, builders, and the place helpers that mirror `ast.as_place` and
`ast.place_root`.

### The type arena

`types.crn` provides interned ids for `Prim`, `Array`, `Slice`, `FnPtr`, `Struct`,
`Enum`, `Vec`, `Buf`, `str`, `Map`, `Opt`, `Res`, and `View`, plus `display` and the
kind predicates. Layout, copy shape, and pointer reachability need the program's
struct and enum tables, so `checker.crn` provides `size_align`, `copy_shaped`, and
`contains_pointer`. The fixed ids are `UNIT` 0, then the prims interned in this order:
`i8 i16 i32 i64 u8 u16 u32 u64 f32 f64 bool unit`.

### `Program`

`checker.crn` defines and fills `Program`. `codegen.crn` reads it and must not need
anything else. The fields, in contract terms:

- `ast`, `types`.
- `module_order`: module node ids in load order, deduplicated.
- `structures`, `enumerations`: `Vec` of records indexed by the `a` field of the
  corresponding `Struct` and `Enum` type record. Field and variant payload type ids
  live in flat `Vec[u32]` arenas with `(start, len)` on the record.
- `funcs`: `Vec` in collection order. A `Func` carries module, name, param start and
  count into `params: Vec[Bind]`, return type id, and declaration node id.
- `consts`: `Vec` in collection order. A `Const` carries module, name, type id,
  value kind, integer value, string value, and declaration node id.
- `expr_types: Map[u64, u32]` keyed by node id.
- `let_bindings`, `pattern_bindings`, `bindings: Map[u64, u32]` into `bind_recs:
  Vec[Bind]`, for `let` statements, patterns, and names.
- `call_targets: Map[u64, u32]` into `targets: Vec[Target]`. A target is `Direct` with
  a func index, `Indirect` with a type id, or `Builtin` with module, name, and
  instantiation type ids.
- `for_info`, `arm_info`: `Map[u64, u32]` into copy-shaped records.
- `fn_refs`, `const_refs`, `bare_variants`, `variant_refs`: `Map[u64, u32]`.
- `builtin_signatures`: per call node, the resolved signature codegen needs.

## Emitter ordering

Byte equality is an ordering property, not a formatting one. The port keeps the host's
traversal order exactly:

- `module_order` is load order, root first, post-order children, deduplicated.
- Functions are collected and emitted in `module_order`, then declaration order.
- Constants likewise.
- String interning walks `module_order`, then each module's functions in declaration
  order, then its constants, then `Program.consts`, in that order, descending the
  arena fields in the order `ast.crn` documents.
- Type declarations are emitted in first-`need` order over `expr_types` values sorted
  by `display`, then function parameters and returns in `funcs` order.
- Diagnostics sort by `(file, start, code)` with a stable sort.
- Binding uids are assigned in the host's order: function parameters during item
collection, then `let`, `for`, and pattern bindings during body checking in source
order. The C names are `v1..vN`, so this order is output.
- Template counters reset per function and increase in emission order. `tN` and
`sN` numbering is output.
- Type declarations are emitted in first-`need` order, which follows the sorted
`expr_types` values by display text and then function parameters and returns.
- The header line says the host compiler. cairn-c emits it unchanged, because the
gate compares whole files.

Any table whose order reaches the output is a `Vec`. Any dedup that must not reorder
is a scan, not a `Map` iteration.

## Names

- A name that starts with an uppercase letter is a type or a variant in
expression position, so a constant is lowercase. `nk_int`, `tk_keyword`,
`mode_mut`, `flag_repeat`.
- Constants are not module qualified. A module sees its own constants and the
constants of its imports, and a local one wins. A name that two imports share
resolves to the lexicographically first import, so no two modules declare the
same constant.
- An import used only for a constant is `E0205` unused. Every module that other
modules import exports at least one function or type those modules use, and
the constants ride along.

## Cairn rules for this tree

- No globals. Context structs are threaded as `mut`.
- Every function that mutates a context takes it as the first parameter, `mut`.
- `ret` returns a value; `ret ()` for `unit`. `str` results are built with `Buf` and
  copied with `buf.str`.
- Region-free: the compiler allocates at depth 0 for its whole run. Depth rules are
  still enforced by the checker it implements.
- Views last one statement. A `let` cannot bind a `view`, `mut`, or `[]T`.
- `Map` values must be copy-shaped. `map.get` needs copy-shape. A miss is `Opt`, and
  `match` is the only way to read it.
- Size every integer for the arena it addresses. Node and type ids are `u32`; offsets
  and lengths are `u64`.
- A module's leaf name is unique across the program. Never name two files the same.

## Beats

Each beat ends with a command, a recorded result, and a commit. A later beat may not
start from a red earlier one.

| Beat | Work | Evidence |
| --- | --- | --- |
| 1 | harness, runtime text | `tools/g4.py --self-test`, runtime round trip diff |
| 2 | tokens, diag, lexer | lexer probe over the syntax corpus, no panic, spans match |
| 3 | ast, parser | all 100 corpus files parse, syntax case codes and spans match |
| 4 | types, library | type unit probe, builtin arity and mode tables |
| 5 | checker | corpus `check --format=json` parity, all 96 cases |
| 6 | codegen | `tools/g4.py --c`, zero byte differences |
| 7 | driver | `tools/corpus.py --cairn /tmp/cairn-c`, 96 of 96 |
| 8 | gate | `gates/G4.txt`, docs and decisions updated |

## Known limitations to record

- `fmt`, `grammar`, and `--deny=nondet` are host only until M4.
- Temp files are keyed by the FNV hash of the emitted C under `/tmp`. There is no
  file removal in Cairn-0, so they persist. `CAIRN_KEEP_C` behaviour is unchanged.
- Module paths are built from the root's directory string. Absolute roots stay
  absolute; relative roots stay relative. There is no canonicalising filesystem call.
