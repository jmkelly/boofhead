# Cairn M1 Implementation Contract

This file is the shared contract for the host compiler work. It is not the language
spec. `SPEC.md` wins over this file. This file fixes interfaces, file ownership, and
the choices the spec leaves open so parallel work does not guess differently.

Scope. The host compiler implements the Cairn-0 subset from `BOOTSTRAP.md` Section 4
with the C backend. Floats, `math`, `time`, `rand`, `--emit=native`, `--opt`, and the
incremental cache are rejected with their `B0xxx` code. Everything else in `SPEC.md`
Sections 4 through 11 is in scope, including views, regions, moves, all integer
widths, arrays, structs, enums, `Opt`, `Res`, `Vec`, `Buf`, `Map`, `str`, function
pointers, `match`, and all eleven statement forms.

Deliverables.

- `compiler/cairn/` host compiler, Python 3.14, no third party packages.
- `compiler/tests/` unit tests, `python3 -m unittest discover compiler/tests`.
- `corpus/` conformance cases and `tools/corpus.py` runner.
- `./cairn` launcher at the repository root.
- `gates/G2.txt` recorded gate output.

Non-goals. The native backend, optimisation, incremental cache, floats, and modules
outside the Cairn-0 library. `cairn build` always emits C and invokes the system C
compiler.

## File ownership

Do not edit a file owned by another workstream. If a frozen file is wrong, write the
problem and the proposed change in your report; the orchestrator edits it.

| Path | Owner |
| --- | --- |
| `compiler/cairn/tokens.py`, `diag.py`, `ast.py`, `types.py` | orchestrator, frozen |
| `compiler/cairn/lexer.py`, `parser.py`, `fmt.py` | front end |
| `compiler/cairn/runtime.py`, runtime smoke test | runtime |
| `compiler/cairn/library.py`, `checker.py`, `codegen.py`, `driver.py` | core |
| `compiler/cairn/grammar.py`, `compiler/cairn/__init__.py`, `./cairn` | orchestrator |
| `compiler/tests/test_frontend.py` | front end |
| `compiler/tests/test_runtime.py`, `runtime_smoke.c` | runtime |
| `compiler/tests/test_checker.py`, `test_codegen.py` | core |
| `corpus/**`, `tools/corpus.py`, `compiler/tests/test_corpus.py` | corpus |
| `gates/G2.txt` | orchestrator |

## Driver and command line

`./cairn` is a Python launcher. It calls `cairn.driver.main(argv) -> int`.

```
cairn check <root.crn> [--format=json] [--format]
cairn build <root.crn> [-o PATH] [--emit=c] [--cc CC]
cairn run   <root.crn> [-- ARGS...]
cairn test  <root.crn> [--deny=nondet]
cairn fmt   <root.crn> [--check]
cairn grammar
```

Exit codes. 0 success, 1 diagnostics, 2 usage, 3 internal error. `--format=json`
prints one diagnostic object per line to stdout. Text diagnostics go to stderr.
`cairn fmt` writes the canonical source to stdout, or with `--check` prints a diff to
stdout and exits 1 when the file is not canonical. `cairn grammar` prints one JSON
object with keys `keywords`, `grammar`, `codes`, `traps` to stdout.

`cairn build` writes C to a temporary file, invokes `cc` with
`-std=gnu11 -O2 -fno-strict-aliasing -lm -o <output>`, and removes the temporary
file. The default output is `<stem>` beside the root file. `cairn run` builds to a
temporary directory, runs the binary with the remaining arguments, and returns the
child's exit code. `cairn test` is `cairn run` with `--deny=nondet` checking that the
program imports none of `os`, `time`, `rand`.

Module display paths. Are the path as opened, normalized relative to the current
working directory when possible. `Span.file` is that string. Sort diagnostics by
`(file, start, code)`.

## Front end interface

```python
# lexer.py
def lex(source: Source, diags: Diagnostics) -> list[Token]

# parser.py
def parse_module(source: Source, diags: Diagnostics) -> ast.Module | None
def parse_file(path: str, data: bytes, diags: Diagnostics) -> ast.Module | None

# fmt.py
def format_module(module: ast.Module, source: Source) -> str
```

`Source` is constructed by the driver and registered in `Diagnostics.sources` before
parsing. The lexer reports lexical errors and still returns tokens (a `bad` token can
be skipped by the parser). The parser reports syntax errors and recovers at `;`, `}`,
or the next item keyword. It returns a module with whatever parsed; the driver only
checks when the parser produced no error diagnostic.

`parse_file` computes the module name from the file stem and sets `Module.path` from
the source path. Comments are collected in `Module.comments` in source order.

## Semantic types

`types.py` is frozen. Named structs and enums are `Struct(name)` and `Enum(name)`.
`Opt[T]` and `Res[T,E]` are `Opt(t)` and `Res(ok, err)`, not user enums. Views are
`View(inner, mutable)` for `view T` and `mut T`, and `Slice(elem)` for `[]T`. `str`,
`Buf`, `Vec`, `Map` are their own classes. Copy-shape and pointer reachability come
from `copy_shaped(t, ctx)` and `contains_pointer(t, ctx)`.

The checker implements `TypeContext`:

```python
class CheckedProgram(TypeContext):
    structures: dict[str, StructInfo]   # fields in declaration order
    enumerations: dict[str, EnumInfo]   # variants in declaration order
    ...
```

## Checker output

The checker returns `(CheckedProgram, Diagnostics)`. `CheckedProgram` is the only
input to codegen in addition to the modules. It must expose at least:

```python
program.modules: dict[str, ast.Module]            # by leaf/module name
program.module_order: list[str]                   # dependency order
program.structures: dict[str, StructInfo]         # name -> fields, decl
program.enumerations: dict[str, EnumInfo]         # name -> variants, decl
program.functions: dict[tuple[str, str], FuncInfo]  # (module, name)
program.constants: dict[tuple[str, str], ConstInfo]
program.expr_types: dict[int, Type]               # id(expr) -> type
program.call_targets: dict[int, CallTarget]        # id(Call) -> target
program.bindings: dict[int, Binding]              # id(Name expr or Decl) -> binding
program.let_bindings: dict[int, Binding]           # id(Let) -> binding
program.for_info: dict[int, ForInfo]               # id(For) -> info
program.pattern_bindings: dict[int, Binding]       # id(PBind/PVariant payload) -> binding
program.arm_info: dict[int, ArmInfo]               # id(Arm) -> subject/variant data
```

`Binding` has `uid: int`, `name`, `type`, `decl: str` (`local`, `param`, `mut_param`,
`view_param`, `slice_param`, `pattern`), and `mutable: bool`. `uid` is unique in the
program and codegen uses it for the C name `v<uid>`.

`CallTarget` is one of:

```python
Direct(func: FuncInfo)
Indirect(fn_type: FnPtr)
Builtin(module: str, name: str, inst: tuple[Type, ...])
```

`inst` supplies the concrete generic arguments. For `vec.push` it is `(Vec(elem),)`;
for `map.get` it is `(Map(k, v),)`; for `sort.by` it is `(elem,)`. Codegen is allowed
to inspect argument types from `expr_types` for the rest.

`ForInfo` has `uid`, `var_type`, and `kind` (`"range"` or `"iter"`). `ArmInfo` has
`subject_type`, and for enum arms `tag: int`, `payload_types: tuple[Type, ...]`.
Integer and bool arms carry `tag = -1` and codegen compares the pattern value.

The checker must emit every diagnostic code in Appendix C that the subset can reach,
with the exact code and span. It must not stop at the first error. It must reject
floats, the excluded modules, native/opt/cache flags, and the excluded sort functions
with `B0001`, `B0002`, `B0003`, and `B0005` as specified in `BOOTSTRAP.md`. `B0004` is
listed for completeness but is not emitted, because the host implements JSON
diagnostics for the corpus.

## Library surface and signatures

This table is the implementation's choice where `SPEC.md` Section 10.2 gives only
names. It is normative for this compiler. `T` is any copy-shaped or affine type as
noted. Builtin calls resolve from argument types and the expected type. There is no
inference across statements.

Call argument modes. The parser stores `mut` or `view` on an argument expression as
the dynamic attribute `arg_mode`. A `mut` marker is required when the parameter is
`mut` and is an error on any other parameter. A `view` marker is allowed only for a
`view` or `[]T` parameter. A missing marker is the implicit conversion for `view` and
`[]T` parameters. `SPEC.md` Section 5.5 now states this.

```
vec.init() -> Vec[T]
vec.with_cap(n: u64) -> Vec[T]
vec.push(mut v: Vec[T], x: T) -> unit
vec.pop(mut v: Vec[T]) -> Opt[T]
vec.clear(mut v: Vec[T]) -> unit
vec.insert(mut v: Vec[T], i: u64, x: T) -> unit
vec.remove(mut v: Vec[T], i: u64) -> T
vec.take(mut v: Vec[T], i: u64) -> Opt[T]
vec.copy(mut dst: Vec[T], src: Vec[T]) -> unit
vec.reserve(mut v: Vec[T], n: u64) -> unit

map.init() -> Map[K, V]
map.with_cap(n: u64) -> Map[K, V]
map.get(m: view Map[K, V], k: K) -> Opt[V]        # V copy-shaped
map.set(mut m: Map[K, V], k: K, v: V) -> unit
map.del(mut m: Map[K, V], k: K) -> Opt[V]
map.has(m: view Map[K, V], k: K) -> bool
map.clear(mut m: Map[K, V]) -> unit
map.keys(m: view Map[K, V]) -> Vec[K]

buf.init() -> Buf
buf.push(mut b: Buf, byte: u8) -> unit
buf.push_str(mut b: Buf, s: str) -> unit
buf.push_u64(mut b: Buf, v: u64) -> unit
buf.push_i64(mut b: Buf, v: i64) -> unit
buf.clear(mut b: Buf) -> unit
buf.str(b: view Buf) -> str

str.eq(a: str, b: str) -> bool
str.cmp(a: str, b: str) -> i32
str.sub(s: str, a: u64, b: u64) -> str
str.from_bytes(view []u8) -> str
str.find(hay: str, needle: str) -> Opt[u64]
str.parse_i64(s: str) -> Res[i64, ParseErr]
str.parse_u64(s: str) -> Res[u64, ParseErr]
str.hash(s: str) -> u64
str.utf8_valid(view []u8) -> bool

io.print(...) -> unit          # any number of str, integer, bool
io.eprint(...) -> unit
io.open(path: str, mode: OpenMode) -> Res[File, IoErr]
io.close(f: File) -> Res[unit, IoErr]
io.read_all(f: File) -> Res[Buf, IoErr]
io.write_all(f: File, view []u8) -> Res[unit, IoErr]
io.stdin_bytes() -> Buf

os.args() -> Vec[str]
os.env(name: str) -> Opt[str]
os.exit(code: i32) -> unit
os.trap(msg: str) -> unit
os.spawn(view []str) -> Res[i32, OsErr]

mem.swap(mut a: T, mut b: T) -> unit
mem.copy(mut dst: []T, src: []T) -> unit
mem.fill(mut dst: []T, value: T) -> unit
mem.eq_bytes(a: []u8, b: []u8) -> bool

sort.by(v: mut Vec[T], cmp: fn(T, T) -> i32) -> unit
# sort.u64, sort.i64, sort.str are B0005 in Cairn-0.

test.assert(cond: bool, msg: str) -> unit
test.eq_i64(a: i64, b: i64) -> unit
test.eq_u64(a: u64, b: u64) -> unit
test.eq_str(a: str, b: str) -> unit
test.eq_bytes(a: []u8, b: []u8) -> unit
test.fail(msg: str) -> unit

Reserved builtin types: File = i32, OpenMode = enum { Read, Write }, IoErr and OsErr
= struct { kind: i32 }, ParseErr = struct { kind: i32 }, Rng = struct { state: u64,
inc: u64 }.
```

`io.print` accepts `str`, every integer width, `bool`. Floats are `B0001`. It writes
the value with no padding and no separator. `bool` prints `true` or `false`.

Depth rule for builtin stores. Allocating builtins require the container to live at
the caller's current depth: `vec.push`, `vec.insert`, `vec.copy`, `vec.reserve`,
`map.set`, and the allocating `buf.push*` family. Growth allocates in the current
region, so a shallower container would be left pointing into a region that exits.
Non-allocating builtins use precise checks: `vec.clear`, `vec.pop`, `vec.remove`,
`vec.take`, `map.clear`, `map.del`, `buf.clear`, `mem.copy`, `mem.fill`, and `sort.by`.
`mem.swap` requires both places at the same depth. `vec.push` and `vec.insert` also
require `depth(value) <= depth(vec)`; `map.set` requires the key and value at most the
map depth; `buf.push_str` requires the string at most the buffer depth; `vec.copy` and
`mem.copy` require the source at most the destination.

Depth rule for user function calls. A function body is checked at relative depth 0.
Entering `region` adds one. At a call, the callee body is at the caller's current
depth. A pointer carrying value passed as a `mut` parameter requires the argument's
depth to equal the caller's current depth; otherwise it is `E0302`. A `view`, `[]T`,
or copy-shaped argument may be shallower; the call copies or borrows only. A call
result has the caller's current depth when its type can carry a pointer, else depth 0.
This is the implementation choice that keeps the one integer model sound without
per-parameter depth symbols. Document it in `DESIGN`-style notes, not in SPEC.

Builtin depth rules. A builtin that may grow its container keeps the equal depth rule
above, because growth allocates in the current region and would leave a shallower
header pointing into memory the region frees. That set is `vec.push`, `vec.insert`,
`vec.copy`, `vec.reserve`, `map.set`, and `buf.push`, `buf.push_str`, `buf.push_u64`,
`buf.push_i64`. A builtin that does not allocate uses a precise store check instead: for
`mem.copy` and `mem.fill` the source or value depth must be at most the destination
depth, and `mem.swap` requires equal depths. `vec.clear`, `vec.pop`, `vec.remove`,
`vec.take`, `map.clear`, `map.del`, `buf.clear`, and `sort.by` have no depth rule beyond
the mutability of their place. Consequence: a container declared outside a region
cannot be grown inside it. Reuse with `clear` is safe because it keeps capacity.

`File` is a resource handle, not a plain `i32`. Its C representation is `int32_t`, but
the checker treats it as pointer carrying for depth, so a `File`, or any type containing
one, cannot escape the region that opened it. `IoErr`, `OsErr`, and `ParseErr` stay
pointer free structs with one `kind: i32` field.

## C ABI between codegen and runtime

`runtime.py` exposes `RUNTIME_C: str`, a C11 source fragment with no `main` symbol
conflict. It defines `int32_t cairn_main(void)` as an external declaration and a
`int main(int argc, char **argv)` that calls `cairn_init(argc, argv)` then
`cairn_main()`, returning its result.

Types.

```c
typedef int8_t i8;   typedef uint8_t u8;
typedef int16_t i16; typedef uint16_t u16;
typedef int32_t i32; typedef uint32_t u32;
typedef int64_t i64; typedef uint64_t u64;
typedef float f32;   typedef double f64;

typedef struct { const uint8_t *data; uint64_t len; } cairn_str;
typedef struct { uint8_t *data; uint64_t len; uint64_t cap; } cairn_buf;
typedef struct { uint8_t *data; uint64_t len; uint64_t cap; } cairn_vec;
typedef struct { const void *data; uint64_t len; } cairn_slice;
typedef struct { void *root; uint64_t len; } cairn_map;
```

A user `str` value is `cairn_str`. A user `Buf` value is `cairn_buf`. Any `Vec[T]`
value is `cairn_vec`; element access casts `data` to `T *`. A `[]T` value is
`cairn_slice`; element access casts `data`. A `Map[K, V]` value is `cairn_map`.

Region and traps.

```c
void cairn_init(int argc, char **argv);
void *cairn_alloc(uint64_t size, uint64_t align);
void cairn_region_enter(void);
void cairn_region_exit(void);
void cairn_enter(const char *fn, const char *file, int line, int col);
void cairn_leave(void);
void cairn_bounds(uint64_t index, uint64_t len, const char *file, int line, int col);
void cairn_overflow(const char *op, const char *file, int line, int col);
void cairn_divzero(const char *op, const char *file, int line, int col);
void cairn_shift(uint64_t amount, uint64_t width, const char *file, int line, int col);
void cairn_trap(const char *code, const char *cause, const char *file, int line, int col, const char *fmt, ...);
```

Checked arithmetic. One function per signed and unsigned width. Codegen emits these
for `+ - * / %` and unary `-`.

```c
int8_t cairn_add_i8(int8_t a, int8_t b, const char *f, int l, int c);
... i16, i32, i64, u8, u16, u32, u64: cairn_add_u8(a,b,f,l,c) ...
cairn_sub_*, cairn_mul_*, cairn_div_*, cairn_rem_*, cairn_neg_<signed widths>
```

Wrapping operators are emitted by codegen with unsigned casts, not runtime helpers.
Shift is `(T)((UT)a << b)` after a `cairn_shift` check.

Vec.

```c
cairn_vec cairn_vec_with_cap(uint64_t cap, uint64_t esize);
void cairn_vec_reserve(cairn_vec *v, uint64_t cap, uint64_t esize);
void cairn_vec_push(cairn_vec *v, const void *elem, uint64_t esize);
int  cairn_vec_pop(cairn_vec *v, void *out, uint64_t esize);
void cairn_vec_insert(cairn_vec *v, uint64_t idx, const void *elem,
                      uint64_t esize, const char *f, int l, int c);
void cairn_vec_remove(cairn_vec *v, uint64_t idx, void *out,
                      uint64_t esize, const char *f, int l, int c);
int  cairn_vec_take(cairn_vec *v, uint64_t idx, void *out,
                    uint64_t esize, const char *f, int l, int c);
void cairn_vec_clear(cairn_vec *v);
void cairn_vec_copy(cairn_vec *dst, const cairn_vec *src, uint64_t esize);
```

`vec.init()` is `(cairn_vec){0}`. `pop` returns 1 when an element was copied to `out`.
`take` swap-removes and returns 1 when found. `remove` shifts later elements down.
`copy` replaces `dst` with copies of `src` elements.

Map. Values are copied in and out. Keys are compared by the given function and stored
inline in region nodes. Iteration order is ascending key order.

```c
void cairn_map_set(cairn_map *m, const void *key, const void *value,
                   uint64_t ksize, uint64_t vsize,
                   int (*cmp)(const void *, const void *));
int  cairn_map_get(const cairn_map *m, const void *key, void *out,
                   uint64_t ksize, uint64_t vsize,
                   int (*cmp)(const void *, const void *));
int  cairn_map_del(cairn_map *m, const void *key, void *out,
                   uint64_t ksize, uint64_t vsize,
                   int (*cmp)(const void *, const void *));
int  cairn_map_has(const cairn_map *m, const void *key, uint64_t ksize,
                   int (*cmp)(const void *, const void *));
void cairn_map_clear(cairn_map *m);
void cairn_map_keys(const cairn_map *m, cairn_vec *out, uint64_t ksize);

int cairn_cmp_u8(const void *a, const void *b);
... u16 u32 u64 i8 i16 i32 i64 bool ...
int cairn_cmp_str(const void *a, const void *b);
```

Buf and str.

```c
void cairn_buf_push(cairn_buf *b, uint8_t byte);
void cairn_buf_push_str(cairn_buf *b, cairn_str s);
void cairn_buf_push_u64(cairn_buf *b, uint64_t v);
void cairn_buf_push_i64(cairn_buf *b, int64_t v);
void cairn_buf_clear(cairn_buf *b);
cairn_str cairn_buf_str(cairn_buf *b);

int cairn_str_eq(cairn_str a, cairn_str b);
int32_t cairn_str_cmp(cairn_str a, cairn_str b);
cairn_str cairn_str_sub(cairn_str s, uint64_t start, uint64_t end,
                        const char *f, int l, int c);
int cairn_str_find(cairn_str hay, cairn_str needle, uint64_t *at);
cairn_str cairn_str_from_bytes(cairn_slice s);
uint64_t cairn_str_hash(cairn_str s);
int cairn_str_parse_i64(cairn_str s, int64_t *out);
int cairn_str_parse_u64(cairn_str s, uint64_t *out);
int cairn_str_utf8_valid(cairn_slice s);
```

Parse functions return 0 on success, 1 malformed, 2 out of range. `str.find` returns
1 and writes `at` on success, else 0. `str.sub` traps T0001 when `start > end` or
`end > s.len`.

Printing. `cairn_print_i64` and `cairn_print_u64` print canonical decimal. Bool prints
`true` or `false`. `io.print` emits one call per argument, no separators.

```c
void cairn_print_str(cairn_str s);
void cairn_print_i64(int64_t v);
void cairn_print_u64(uint64_t v);
void cairn_print_bool(int v);
```

IO, OS, mem, test.

```c
int cairn_io_open(cairn_str path, uint32_t mode, int32_t *fd);
int cairn_io_close(int32_t fd);
int cairn_io_read_all(int32_t fd, cairn_buf *out);
int cairn_io_write_all(int32_t fd, cairn_slice data);
void cairn_io_stdin_bytes(cairn_buf *out);

void cairn_os_args(cairn_vec *out);
int cairn_os_env(cairn_str name, cairn_str *out);
_Noreturn void cairn_os_exit(int32_t code);
void cairn_os_trap_at(cairn_str msg, const char *f, int l, int c);
_Noreturn void cairn_os_trap(cairn_str msg);
int cairn_os_spawn(cairn_slice argv, int32_t *status);

void cairn_mem_swap(void *a, void *b, uint64_t size);
void cairn_mem_copy(cairn_slice dst, cairn_slice src, uint64_t esize,
                    const char *f, int l, int c);
void cairn_mem_fill(cairn_slice dst, const void *value, uint64_t esize);
int cairn_mem_eq_bytes(cairn_slice a, cairn_slice b);

void cairn_test_assert(int cond, cairn_str msg, const char *f, int l, int c);
void cairn_test_eq_i64(int64_t a, int64_t b, const char *f, int l, int c);
void cairn_test_eq_u64(uint64_t a, uint64_t b, const char *f, int l, int c);
void cairn_test_eq_str(cairn_str a, cairn_str b, const char *f, int l, int c);
void cairn_test_eq_bytes(cairn_slice a, cairn_slice b,
                         const char *f, int l, int c);
_Noreturn void cairn_test_fail(cairn_str msg, const char *f, int l, int c);

void cairn_sort_by(cairn_vec *v, uint64_t esize,
                   int (*cmp)(const void *, const void *));
```

Opened `File` values are `int32_t`. `OpenMode` tags are 0 `Read`, 1 `Write`.
`IoErr.kind` and `OsErr.kind` are the errno value, or 1 for an unsupported operation.
`ParseErr.kind` uses the parse return values. `os.spawn` builds a NUL terminated argv,
waits for the child, writes its exit status, and returns 0 or an errno.

`cairn_io_read_all` appends to `out` in 8 KiB reads and reserves geometrically, from 64
KiB, the same way `cairn_buf_append` does. A whole file read is therefore linear in
time, and the runs it grows through leave less than twice the file size in the region.
A short read is a partial `Buf`, not an error. Any other runtime that reads a whole
file must keep this property: reserving the exact length per read instead holds
`N*N/16384` bytes in the region, which is 6 GiB for a 10 MiB file.

`cairn_trap` prints exactly:

```
trap: <CODE> <cause> at <file>:<line>:<col> <details>
```

and exits 101. The specialized helpers produce the T0001, T0002, T0003, T0006
messages from `SPEC.md` Section 11. `cairn_enter` traps T0005 with the function name
when the C-stack guard limit is exceeded. The limit is 4000 live Cairn calls.

## Corpus format

One directory per case under `corpus/`, either directly or grouped one level under
`corpus/syntax/`, `corpus/semantic/`, `corpus/traps/`, `corpus/runtime/`.

```
<case>/main.crn         required root module
<case>/lib/**/*.crn     optional imported modules, kept relative to main.crn
<case>/expect.jsonl     optional expected diagnostics, one JSON object per line
<case>/stdout           optional exact expected stdout
<case>/stderr           optional exact expected stderr, compared when present
<case>/stdin            optional bytes fed to the program, end of file by default
<case>/env.json         optional object of variables added to the run environment
<case>/exit             optional expected exit code, default 0
<case>/args.json        optional array of program arguments
<case>/cflags           optional extra C flags for `tools/strict.py`
<case>/deny_nondet      optional marker for `cairn test --deny=nondet`
```

The runner compares diagnostics by `(code, file, start, end)` only; messages may
change. It requires the exact stdout and exit code on a run, and the exact stderr when
a `stderr` file exists. Program stdin is the `stdin` file or empty, never the
terminal, so a case that reads it cannot hang. `env.json` exists so a case that reads
the environment does not depend on the host; the run still inherits the host
environment, because `cairn run` builds with `cc` and needs `PATH`. `cflags` exists for
the one case whose behaviour is a warning the strict build must otherwise reject,
which is `-Wno-infinite-recursion` on the stack exhaustion case. `tools/strict.py`
builds every example and every accepting case with `-Wall -Wextra -Werror` and
`-fsanitize=address,undefined`, runs the binary, and compares the same recorded
stdout, stderr, and exit code the corpus uses.

A case with an `expect.jsonl` must match it exactly, in both directions, and the
expected codes decide what the case asks of `cairn check`. Any `E` or `B` code makes the
case a rejection, so check must exit 1 and the program is not run. A case whose codes
are all warnings accepts, so check must exit 0, the warnings must match exactly, and
the program then runs like an acceptance case, with `stdout`, `stderr`, and `exit`
compared the same way. That is how the corpus asserts a warning, and the absence of a
warning for a `_` prefixed name, without a second expectation file. A case without
`expect.jsonl` must check with no diagnostics at all and then run. The runner resolves
`file` in `expect.jsonl` relative to the case directory, accepting the same display
path the compiler prints.

## Verification

Each workstream verifies its own artifact, then the orchestrator runs the full set.

```
python3 -m unittest discover -s compiler/tests -v
python3 tools/corpus.py
python3 tools/speclint.py
for f in examples/*.crn; do ./cairn run "$f"; done
python3 tools/gate2.py > gates/G2.txt
```

`tools/gate2.py` records the example stdout and exit codes, the corpus summary, and
the compiler's own check time. It must be rerunnable.

## Writing rules

Send a report, not a transcript. Report what you changed, the commands you ran, the
real output, and anything the contract left ambiguous. Keep comments to non-obvious
why. No em dash characters in code or prose.
