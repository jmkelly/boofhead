# Boofhead compiler contract

`SPEC.md` is normative. `compiler/CONTRACT.md` owns the command line, the library, the C
ABI, and the corpus format. This file owns the compiler's modules, its data model, and
the interfaces between them.

M3's gate was G4, corpus parity plus identical emitted C against the host, recorded in
`gates/G4.txt`. `ROADMAP.md` owns the gates.

## Scope

`boofhead-c` implements `check`, `build`, `run`, `test`, `fmt`, and `grammar`, and it is the
only compiler after M4 deleted the host. `--emit=c` is the release backend, and
`--emit=asm` and `--emit=native` are the x86-64 development backend. `--opt` selects
the native optimiser level: 1 strength reduces division by a constant, 2 also drops a
proven index bound.

## Build shape

One Boofhead program, one binary, modules from `selfhost/`.

```
./boofhead build selfhost/main.bh -o build/boofhead-selfhost
./boofhead build examples/sum.bh --emit=asm -o build/sum   # native backend, Linux x86-64
python3 tools/g7.py              # native against C, on every program
python3 tools/g5.py              # four stages, corpus, fmt and grammar
python3 tools/bootstrap.py --check   # stage 0 C matches a fresh emit
python3 tools/embed_grammar.py --check
```

The POSIX launcher compiles `bootstrap/boofhead-c.c` into `build/boofhead-c` when it is missing or older, then runs it, so a checkout needs a C compiler and nothing else.
Windows uses `build\boofhead-c.exe`; `PLATFORMS.md` has the setup.

Two texts are embedded as Boofhead string chunks. `selfhost/runtime_text.bh` is the
runtime C, and `selfhost/grammar_text.bh` is `grammar/boofhead.ebnf`. Generation was
`tools/embed_runtime.py`'s until the host went; after that the runtime text is the
source, and `selfhost/probe_grammar.bh` with `tools/embed_grammar.py --check` proves the
grammar copy still matches the file.

## Modules

| File | Owns |
| --- | --- |
| `main.bh` | CLI, module loading, build and run, exit codes |
| `diag.bh` | sources, spans, diagnostics, text and JSON output |
| `tokens.bh` | token kinds, keyword and reserved tables, `Tok` |
| `lexer.bh` | source bytes to tokens |
| `ast.bh` | node arena, node kinds, builders, accessors |
| `parser.bh` | tokens to nodes |
| `types.bh` | type arena, interning, display, and kind predicates |
| `library.bh` | builtin signatures and builtin module tables |
| `program.bh` | the checked `Program` record and accessors |
| `checker.bh` | module graph, signature tables, and body checking |
| `analysis.bh` | shared facts, bounds, intervals, versions, and call epoch |
| `layout.bh` | shared type sizes, field offsets, and payload selection |
| `plan.bh` | shared builtin helpers, argument coercions, and result shapes |
| `codegen.bh` | C text, byte identical to the host emitter |
| `asm.bh` | x86-64 assembly, the native backend |
| `fmt.bh` | canonical formatting, byte identical to the host |
| `grammar.bh` | the `grammar` JSON, from the tables and the embedded EBNF |
| `runtime_text.bh` | generated runtime C chunks |
| `grammar_text.bh` | generated EBNF chunks |
| `host.bh` | `Io` capability struct, provider wrappers, and `io_default` |

Dependencies point down this list only. `program.bh` defines `Program`; the shared
`analysis.bh`, `layout.bh`, and `plan.bh` modules feed both printers. `main.bh` owns process boundaries and nothing else.

`host.bh` holds the compiler's injection boundary. Its `Io` struct carries function
pointers for open, close, read, write, and one-string print, and its `provider` wrappers
are the only Boofhead code that calls `io` effectful builtins for library modules.
`main.bh` builds `Io` with `host.io_default()` in `main` and passes it into the checker,
codegen, assembler, and grammar printer, so those modules never call effectful builtins
or `provider` names directly. `main.bh` driver helpers and probe output adapters that
wrap `os`, `time`, `task`, or CLI streams carry `provider`; no global state is used.

## Data model

A record stored in a `Vec` MUST be copy-shaped, so every field is an integer, `bool`,
`str`, or a nested copy-shaped struct. A `Vec` or `Map` field is allowed on a struct
held directly as a local or in a single-slot context (`Ast`, `Types`, `Program`,
`Gen`), or as a chunk a `mut` place names. A container is never copied out of one.

Nested data is an index or a `(start, len)` pair into a flat arena.

- `Node.a`, `b`, `c`, `d` are node, type, or arena ids. `0` means absent for a node id.
- `Node.n` is a literal value or an array length.
- `Node.text` is a name or literal text. `Node.text2` is a second name or the raw
  source text of a literal.
- `Node.flags` carries the argument and parameter mode, `0`, `1` for `view`, `2` for
  `mut`, bit 2 for an array repeat literal, bit 3 for `pure`, bit 4 for `provider`.
- `Node.start` and `Node.end` are byte offsets; `Node.file` indexes `Diags.sources`.
- Node ids are program wide and start at 1. `0` is "no node".
- Type ids are program wide. `0` is `unit`. Type equality is id equality.
- Type ids are interned by their canonical `display` text in `Types.intern`.

`Map` values are `u32` or `u64` indices. `Map` is never iterated where output order
matters. Ordered things are `Vec`s. Name keys are `"module.name"`, which is
unambiguous because identifiers cannot contain a dot.

### The AST arena

`ast.bh` owns the exact node kind constants and field meanings. Read it before
writing the parser, checker, or emitter. It provides `node()`, `kid()`, `kid_count()`,
`span()`, builders, and the place helpers that mirror `ast.as_place` and
`ast.place_root`. The node and id arenas are 4096 element chunks found by shift and
mask, so a grow allocates one chunk and copies nothing.

### The type arena

`types.bh` provides interned ids for `Prim`, `Array`, `Slice`, `FnPtr`, `Struct`,
`Enum`, `Vec`, `Buf`, `str`, `Map`, `Opt`, `Res`, and `View`, plus `display` and the
kind predicates. `layout.bh` owns the shared backend layout and payload offsets;
`checker.bh` provides `size_align`, `copy_shaped`, and `contains_pointer` for checks
and arena rules. The fixed ids are `UNIT` 0, then the prims interned in this order:
`i8 i16 i32 i64 u8 u16 u32 u64 f32 f64 bool unit`.

### `Program`

`checker.bh` defines and fills `Program`. `codegen.bh` reads it and must not need
anything else. The fields, in contract terms:

- `ast`, `types`.
- `module_order`: module node ids in load order, deduplicated.
- `structs`, `enums`: `Vec` of declaration-order records. `struct_names` and
  `enum_names` map a type name to that index. Field and variant payload type ids live
  in flat `Vec[u32]` arenas with `(start, len)` on the record.
- `funcs`: `Vec` in collection order. A `Func` carries module, name, param start and
  count into `params: Vec[Bind]`, return type id, the `pure` bit, and declaration node id.
- `consts`: `Vec` in collection order. A `Const` carries module, name, type id,
  value kind, `has_value`, integer value, string value, and declaration node id.
- `expr_type_set: Map[u32, bool]`, the expression types; a node's resolved type is its `d` field (id + 1).
- `bindings`, `let_bindings`, `pattern_bindings`: `Map[u64, Bind]`, for names, `let`
  statements, and patterns.
- `call_targets: Map[u64, Target]`. A target is `Direct` with a func index,
  `Indirect` with a type id and optional field-callee node id, or `Builtin` with module, name, and instantiation ids.
- `for_info: Map[u64, ForRec]`, `arm_info: Map[u64, ArmRec]`, and `arm_payloads`, the
  flat arena of payload type ids for match arms.
- `fn_refs`, `const_refs`: `Map[u64, u32]`, and `bare_variants: Map[u64, u32]` for a
  synthesized variant node. `variant_refs: Map[u64, Ref]`.
- `sig_builtin: Map[u64, Sig]`: the resolved library signature per call node. `plan.bh`
  reads it to derive builtin argument, coercion, and result shapes.

## Emitter ordering

Byte equality is an ordering property, not a formatting one. The port keeps the host's
traversal order exactly:

- `module_order` is load order, root first, post-order children, deduplicated.
- Functions are collected and emitted in `module_order`, then declaration order.
- Constants likewise.
- String interning walks `module_order`, then each module's functions in declaration
  order, then its constants, then `Program.consts`, in that order, descending the
  arena fields in the order `ast.bh` documents.
- Type declarations are emitted in first-`need` order over `expr_types` values sorted
  by `display`, then function parameters and returns in `funcs` order.
- Diagnostics sort by `(file, start, code)` with a stable sort.
- Binding uids are assigned in the host's order: function parameters during item
collection, then `let`, `for`, and pattern bindings during body checking in source
order. The C names are `v1..vN`, so this order is output.
- Template counters reset per function and increase in emission order. `tN` and
`sN` numbering is output.
- The header line says the host compiler. boofhead-c emits it unchanged, because the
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

## Boofhead rules for this tree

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
start from a red earlier one. All eight landed. The commands below were the host-era
runners: `tools/g4.py`, `tools/gate2.py`, and the runtime round trip all went with the
host, and `tools/g5.py` holds the same ground now.

| Beat | Work | Evidence |
| --- | --- | --- |
| 1 | harness, runtime text | `tools/g4.py --self-test`, runtime round trip diff |
| 2 | tokens, diag, lexer | 108 sources, zero token or span differences from the host |
| 3 | ast, parser | 6,485-node differential, zero tree differences; syntax codes and spans match |
| 4 | types, library | 163-line byte comparison of types and builtin resolution |
| 5 | checker | 96 of 96 corpus cases on code, file, start, and end |
| 6 | codegen | `tools/g4.py --c`, 63 of 63 byte identical |
| 7 | driver | `tools/corpus.py --boofhead build/boofhead-selfhost`, 96 of 96 |
| 8 | gate | `gates/G4.txt`, docs and decisions updated |

## Result

Recorded 2026-12-13. The gate is green. `gates/G5.txt` and `gates/G6.txt` supersede every number below.

- Corpus through `boofhead-c`: 109 of 109, through stages 0, 2 and 3.
- Byte identical C: stages 0, 1 and 2 emit the same 63,701 lines.
- The nine examples print their recorded stdout under both backends.
- `boofhead-c` builds itself in 0.94 seconds natively, and native stages 1 to 3 are byte
  identical. G5 records the C path from the committed bootstrap.
- The compiler is 19,195 lines, excluding the generated text and the probes.

## Known limitations to record
- Content addressed artifacts persist under the host temp directory, keyed by an FNV hash of
  their text; private staging directories are removed after use. The `BOOFHEAD_KEEP_C` choice prints the kept text path; `compiler/DECISIONS.md` owns it.
- Module paths are built from the root's directory string. Absolute roots stay
  absolute; relative roots stay relative. There is no canonicalising filesystem call.
- Text output for an invalid UTF-8 source prints the raw byte in the caret excerpt,
  where the host printed U+FFFD; JSON, codes, and spans agree.
