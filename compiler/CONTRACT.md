# Boofhead compiler contract

`SPEC.md` is normative and wins over this file. This file fixes the command line, the library signatures the spec leaves open, the C ABI, and the corpus format. The compiler's own modules and data model are `selfhost/PORT.md`'s.

Scope. The compiler implements the Boofhead-0 subset in `ROADMAP.md` with two backends. `--emit=c` is the release path and the default. `--emit=asm` writes x86-64 Linux assembly and is the development path; `--emit=native` names the same one, and the MSVC shim has no assembly path.
`--opt` names the native optimiser level; an unknown flag or `--emit`/`--opt` value is `B0003`, as is `--opt` with `--emit=c`. Floats, `math`, `time`, `rand`, and the fixed sorts are in.

## Driver and command line

`./boofhead` is a POSIX shell launcher. It compiles `bootstrap/boofhead-c.c`, the committed
stage 0 C, into `build/boofhead-c` when that is missing or older than the C, then execs it.
Windows builds stage 0 through `win32/cc_win`; `PLATFORMS.md` has the commands. Every
command below is that binary's, and `SPEC.md` Section 14 fixes what each one does.

```
boofhead check <root.bh> [--format=json] [--format]
boofhead build <root.bh> [-o PATH] [--emit=c|asm|native] [--opt=0|1|2] [--cc CC]
                [--target=<arch>-<os>]
boofhead run   <root.bh> [--emit=c|asm|native] [--opt=0|1|2] [-- ARGS...]
boofhead test  [<root.bh>] [--deny=nondet] [--emit=c|asm|native] [--opt=0|1|2]
boofhead fmt   <root.bh> [--check]
boofhead new   <dir>
boofhead grammar
boofhead --version
```

Exit codes. 0 success, 1 diagnostics, 2 usage, 3 internal error. `--format=json`
prints one diagnostic object per line to stdout; text diagnostics go to stderr.
`boofhead fmt` writes the canonical source, or with `--check` names the first differing
line and exits 1. `boofhead grammar` prints one JSON object to stdout.

`boofhead build` writes program C keyed by its text, compiles it to its own object, and
links a cached runtime object keyed by runtime text and driver. On `build`, `BOOFHEAD_KEEP_C=1`
instead writes the combined single-TU C, invokes `cc -std=gnu11 -O2 -fno-strict-aliasing -pthread -o <output> <c> -lm`, and prints the C path.
On Windows, `win32/cc_win` translates those flags for MSVC. Content addressed artifacts live under
`$BOOFHEAD_TMPDIR`, then `$TMPDIR` (on both platforms), then on Windows `%TEMP%`, `%TMP%`, then `.`, or `/tmp` on POSIX, with a `boofhead-<hash><suffix>` name; each build claims a private staging directory with an exclusive `mkdir` and removes it after use or failure.
`--emit=asm` writes assembly keyed the same way, assembles it to its own object, and links
the runtime object. A large program is split into up to four parts through the task pool:
`BOOFHEAD_WORKERS` bounds concurrency, and its split part count changes emitted part text
and the native cache key; one worker is serial; `BOOFHEAD_ASM_PARTS` overrides; then parts
link in part order. The default output is `<stem>` beside the root file. `boofhead run`
builds to a temporary directory, runs the binary with the remaining arguments, and returns
the child's exit code. `boofhead test` is `boofhead run` with `--deny=nondet` checking that
the program imports none of `io`, `os`, `time`, `rand`. With no root it discovers
`*_test.bh` below the current directory, skipping hidden directories and `build/`, runs
each in path order, and reports `ok` or `FAIL` per file plus a summary. The `new`
command makes the directory and its `main.bh` and `main_test.bh` starters, refusing an existing path.

`--target` on `build` names the artifact: `x86_64-linux` is EI_CLASS 2, EI_DATA 1,
e_machine 62, `aarch64-linux` is 2, 1, 183, and `riscv64-linux` is 2, 1, 243. The link goes to a temporary path whose first 20 bytes must match that row; only a match is renamed to `-o`, and a mismatch is
`B0003`. `run`, `test`, and `--emit=asm` take no target.

Both build paths cache their artifact: the key is a hash of the generated text
mixed with the driver string and the target, and the entry is `<BOOFHEAD_CACHE>/<key>.bin`;
split part objects are cached there by emitted text hash, part index, and driver.
`BOOFHEAD_CACHE` defaults to `/tmp/boofhead-cache` on POSIX, ignoring `TMPDIR`, and on
Windows to `boofhead-cache` under the temp root above, so `BOOFHEAD_TMPDIR` and `TMPDIR`
win before `%TEMP%`. A hit copies the entry to `-o` (or execs it, for `run`) and never
invokes the toolchain; a miss builds as above and stores the result atomically by writing
beside the entry and renaming, so a concurrent build never reads a partial file. On `build`, `BOOFHEAD_KEEP_C=1` skips the cache because it asks for the emitted text; `run` still uses the cache. The key covers the generated program, not the toolchain's version, so a different `cc` at the same path is not detected; point `BOOFHEAD_CACHE` at a fresh directory to force a rebuild.

Module display paths. Are the path as opened, normalized relative to the current working directory when possible; `Span.file` is that string. Sort diagnostics by `(file, start, code)`.

## Front end phases

Four phases, one entry point each: lex, parse, format, check. `selfhost/PORT.md` names the modules and signatures, and `compiler/DECISIONS.md` records the soundness choices. The parser recovers at `;`, `}`, or the next item keyword, so the checker sees no syntax error.

## Library surface and signatures

This table is the implementation's choice where `SPEC.md` Section 10.2 gives only
names. It is normative for this compiler. `T` is any copy-shaped or affine type as noted. Builtin calls resolve from argument types and the expected type; there is no inference across statements.

Call argument modes. `SPEC.md` Section 5.5 owns the rule. The parser stores `mut` or
`view` on an argument expression as the dynamic attribute `arg_mode`, and the checker enforces it.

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
vec.shrink(mut v: Vec[T]) -> unit
vec.release(v: Vec[T]) -> unit

map.init() -> Map[K, V]
map.get(m: view Map[K, V], k: K) -> Opt[V]        # V copy-shaped
map.set(mut m: Map[K, V], k: K, v: V) -> unit
map.del(mut m: Map[K, V], k: K) -> Opt[V]
map.has(m: view Map[K, V], k: K) -> bool
map.clear(mut m: Map[K, V]) -> unit
map.keys(m: view Map[K, V]) -> Vec[K]
map.shrink(mut m: Map[K, V]) -> unit
map.release(m: Map[K, V]) -> unit

buf.init() -> Buf
buf.push(mut b: Buf, byte: u8) -> unit
buf.push_str(mut b: Buf, s: str) -> unit
buf.push_u64(mut b: Buf, v: u64) -> unit
buf.push_i64(mut b: Buf, v: i64) -> unit
buf.push_f64(mut b: Buf, v: f64) -> unit
buf.clear(mut b: Buf) -> unit
buf.str(b: view Buf) -> str; buf.view(b: view Buf) -> str; buf.truncate(mut b: Buf, n: u64) -> unit
buf.shrink(mut b: Buf) -> unit
buf.release(b: Buf) -> unit
buf.take_str(b: Buf) -> str

str.eq(a: str, b: str) -> bool
str.cmp(a: str, b: str) -> i32
str.sub(s: str, a: u64, b: u64) -> str
str.from_bytes(view []u8) -> str
str.find(hay: str, needle: str) -> Opt[u64]
str.scan(s: str, from: u64, end: u64, stop: u8) -> u64
str.trim(s: str) -> str
str.lines(s: str) -> Vec[str]
str.split(s: str, sep: str) -> Vec[str]
str.parse_i64(s: str) -> Res[i64, ParseErr]
str.parse_u64(s: str) -> Res[u64, ParseErr]
str.parse_f64(s: str) -> Res[f64, ParseErr]
str.hash(s: str) -> u64
str.utf8_valid(view []u8) -> bool
byte.is_digit(b: u8), is_alpha(b: u8), is_alnum(b: u8), is_space(b: u8), is_upper(b: u8), is_lower(b: u8) -> bool
byte.to_lower(b: u8), to_upper(b: u8) -> u8; byte.hex_value(b: u8) -> Opt[u8]

byte.is_digit(b: u8) -> bool
byte.is_alpha(b: u8) -> bool
byte.is_alnum(b: u8) -> bool
byte.is_space(b: u8) -> bool
byte.is_upper(b: u8) -> bool
byte.is_lower(b: u8) -> bool
byte.to_lower(b: u8) -> u8
byte.to_upper(b: u8) -> u8
byte.hex_value(b: u8) -> Opt[u8]

io.print(...) -> unit          # any number of str, integer, bool, float
io.eprint(...) -> unit
io.open(path: str, mode: OpenMode) -> Res[File, IoErr]
io.close(f: File) -> Res[unit, IoErr]
io.read_all(f: File) -> Res[Buf, IoErr]
io.read_str(f: File) -> Res[str, IoErr]
io.read_deadline(f: File, deadline: u64) -> Res[Buf, IoErr]
io.read_chunk(f: File, mut b: Buf, cap: u64) -> Res[u64, IoErr]
io.write_all(f: File, view []u8) -> Res[unit, IoErr]
io.stdin_bytes() -> Buf
io.tcp_listen(port: u64) -> Res[File, IoErr]
io.tcp_accept(listener: File) -> Res[File, IoErr]
io.gzip(in: Buf) -> Res[Buf, IoErr]
os.args() -> Vec[str]
os.env(name: str) -> Opt[str]; os.cpus() -> u64
os.exit(code: i32) -> unit
os.trap(msg: str) -> unit
os.spawn(view []str) -> Res[i32, OsErr]
os.listdir(path: str) -> Res[Vec[DirEnt], OsErr]; os.listdir_stat(path: str) -> Res[Vec[DirStat], OsErr]; os.listdir_stat_range(path: str, start: u64, limit: u64) -> Res[Vec[DirStat], OsErr]
os.lstat(path: str) -> Res[Stat, OsErr]; os.mkdir(path: str) -> Res[unit, OsErr]; os.makedirs(path: str) -> Res[unit, OsErr]; os.remove(path: str) -> Res[unit, OsErr]; os.rename(from: str, to: str) -> Res[unit, OsErr]; os.rmdir(path: str) -> Res[unit, OsErr]

mem.swap(mut a: T, mut b: T) -> unit
mem.copy(mut dst: []T, src: []T) -> unit
mem.fill(mut dst: []T, value: T) -> unit
mem.eq_bytes(a: []u8, b: []u8) -> bool
mem.freeze(v: Vec[T]) -> Frozen[T]             # T copy-shaped

par.map(ctx: C, src: []T, grain: u64, k: fn(C, u64, T) -> U) -> Vec[U]
par.update(ctx: C, mut v: Vec[T], grain: u64, k: fn(C, u64, T) -> T) -> unit
par.chunks(ctx: C, lo: u64, hi: u64, grain: u64, k: fn(C, u64, u64) -> U) -> Vec[U]
                        # C, T, and U come from k's own type; U, or T for update, carries no pointer
task.spawn(f: fn(A) -> U, arg: A) -> Task[U]     # A copy-shaped
task.join(t: Task[U]) -> U                       # consumes the handle
task.join_all(ts: Vec[Task[U]]) -> Vec[U]        # joins in index order

math.abs(v: T) -> T            # T is any integer width, f32, or f64
math.min(a: T, b: T) -> T
math.max(a: T, b: T) -> T
math.sqrt(v: T) -> T           # T is f32 or f64
math.floor, ceil, trunc, sin, cos, tan, ln, exp: (v: T) -> T
math.fmod(a: T, b: T) -> T

sort.by(v: mut Vec[T], cmp: fn(T, T) -> i32) -> unit
sort.u64(mut v: Vec[u64]) -> unit
sort.i64(mut v: Vec[i64]) -> unit
sort.str(mut v: Vec[str]) -> unit

time.mono() -> u64
time.wall() -> u64
rand.pcg32(seed: u64, inc: u64) -> Rng
rand.next(mut r: Rng) -> u64

test.assert(cond: bool, msg: str) -> unit
test.eq_i64(a: i64, b: i64) -> unit
test.eq_u64(a: u64, b: u64) -> unit
test.eq_str(a: str, b: str) -> unit
test.eq_bytes(a: []u8, b: []u8) -> unit
test.fail(msg: str) -> unit

Reserved builtin types: File = i32, OpenMode = enum { Read, Write }, IoErr and OsErr = struct { kind: i32 }, ParseErr = struct { kind: i32 }, Rng = struct { state, inc: u64 }, DirEnt = struct { name: str, kind: u8 }, DirStat = struct { name: str, blocks, dev, ino, nlink: u64, is_file, is_dir: bool }, Stat = struct { is_file, is_dir: bool, blocks, size, dev, ino, nlink: u64 }.
```

`io.print` accepts `str`, every integer width, `bool`, and the two float types. It
writes the value with no padding and no separator. `bool` prints `true` or `false`, and a float prints its shortest round-trip text.

Depth rules. `SPEC.md` Sections 5.3 and 5.4 state the model. The implementation
choices that keep it sound, including the allocating set and the equal-depth rule, are in `DECISIONS.md`.

## C ABI between codegen and runtime

`selfhost/runtime_text.bh` holds the runtime as text, and codegen pastes it into the
one translation unit. It is a C11 source fragment with no `main` symbol conflict. A
vector path in a helper sits behind `__SSE2__` with the scalar C11 loop as the fallback,
and the helper's answers are the same on both. It defines `int32_t boofhead_main(void)` as an external declaration and a
`int main(int argc, char **argv)` that calls `boofhead_init(argc, argv)` then `boofhead_main()`, returning its result.

Types.

```c
typedef int8_t i8;   typedef uint8_t u8;
typedef int16_t i16; typedef uint16_t u16;
typedef int32_t i32; typedef uint32_t u32;
typedef int64_t i64; typedef uint64_t u64;
typedef float f32;   typedef double f64;

typedef struct { const uint8_t *data; uint64_t len; } boofhead_str;
typedef struct { uint8_t *data; uint64_t len; uint64_t cap; } boofhead_buf;
typedef struct { uint8_t *data; uint64_t len; uint64_t cap; } boofhead_out;
typedef struct { uint8_t *data; uint64_t len; uint64_t cap; } boofhead_vec;
typedef struct { const void *data; uint64_t len; } boofhead_slice;
typedef struct { const void *data; uint64_t len; } boofhead_frozen;
typedef struct { void *root; uint64_t len; } boofhead_map;
typedef struct { uint64_t state; uint64_t inc; } boofhead_rng;
typedef struct { void *state; } boofhead_task;
```

A user `str` value is `boofhead_str`. A user `Buf` value is `boofhead_buf`. Any `Vec[T]`
value is `boofhead_vec`; element access casts `data` to `T *`. A `[]T` value is
`boofhead_slice`; element access casts `data`. A `Map[K, V]` value is `boofhead_map`.

Region and traps.

```c
void boofhead_init(int argc, char **argv);
void *boofhead_alloc(uint64_t size, uint64_t align);
void boofhead_region_enter(void);
void boofhead_region_exit(void);
void boofhead_enter(const char *fn, const char *file, int line, int col);
void boofhead_leave(void);
void boofhead_bounds(uint64_t index, uint64_t len, const char *file, int line, int col);
void boofhead_overflow(const char *op, const char *file, int line, int col);
void boofhead_divzero(const char *op, const char *file, int line, int col);
void boofhead_shift(uint64_t amount, uint64_t width, const char *file, int line, int col);
void boofhead_trap(const char *code, const char *cause, const char *file, int line, int col, const char *fmt, ...);
```

Par. One pool per process, started lazily on the first call with more than one worker
and never torn down. The calling thread is participant 0, so `W=1` starts nothing and
runs every chunk inline, which is the reference. The count is `BOOFHEAD_WORKERS`, else
the CPU affinity count, clamped to 1 to 256; it is read on the calling thread before any
worker starts and never changes program results or traps. Chunk `j`'s range and the chunk count are the ones
`SPEC.md` 10.2 defines. A worker enters a region from the one arena
for its scratch and exits it at the chunk boundary, so kernel scratch is one 64 KiB slab
at a time. The result vector is allocated on the calling thread before workers start, so
the returned value outlives the pool; its base is 64-byte aligned and its byte count
rounds up to 64. Trap slots are one row of 512 bytes per participant, aligned to 64
bytes, holding an index and a line, so the trap path allocates nothing and two
participants never share a row.

```c
typedef void (*boofhead_par_elem)(const void *ctx, uint64_t i, const void *elem, void *out);
typedef void (*boofhead_par_chunk)(const void *ctx, uint64_t lo, uint64_t hi, void *out);

boofhead_vec boofhead_par_map(const void *ctx, boofhead_slice src, uint64_t grain,
    boofhead_par_elem fn, uint64_t esize, uint64_t rsize,
    const char *file, int line, int col);
void boofhead_par_update(const void *ctx, boofhead_vec *v, uint64_t grain,
    boofhead_par_elem fn, uint64_t esize, const char *file, int line, int col);
boofhead_vec boofhead_par_chunks(const void *ctx, uint64_t lo, uint64_t hi, uint64_t grain,
    boofhead_par_chunk fn, uint64_t rsize, const char *file, int line, int col);
```

Codegen emits one thunk per call site, above the function bodies and below the
prototypes, and calls the kernel by name from it. The checker has already required a
direct reference to a `pure` function, so no function pointer crosses the boundary, and the thunk is the only pointer the runtime holds.

```c
static void boofhead_par_thunk_<call id>(const void *c, uint64_t i, const void *e, void *o) {
    *(U *)o = F_mod_kernel(*(const C *)c, i, *(const T *)e);
}
```

Task. `Task[T]` is one pointer word, affine and pointer carrying. `spawn` copies the function
value, argument bytes, and result slot; `join` waits, adopts the task region into its spawn
region so pointer-carrying results stay valid, and copies the result out; `join_all` joins
handles in index order. A region exit joins remaining tasks before closing resources or freeing memory; tasks run on fixed guard-limited stacks with the hand-written `boofhead_switch`, one worker sharing a thread-local scheduler that parks a blocking `io` call on its descriptor until `poll` reports readiness or the task deadline expires, and more workers running one thread per spawn; codegen emits one thunk per spawn call site on each backend.

```c
typedef void (*boofhead_task_fn)(const void *fn, const void *arg, void *out);
boofhead_task boofhead_task_spawn(boofhead_task_fn fn, const void *fval, uint64_t fsize,
    const void *arg, uint64_t asize, uint64_t rsize);
void boofhead_task_join(boofhead_task t, void *out, uint64_t rsize);
boofhead_vec boofhead_task_join_all(const void *tasks, uint64_t len, uint64_t rsize);
```

Thread rule. Emitted C uses the pthread API; `win32/win32_compat.h` supplies the subset on
MSVC. `boofhead_call_depth`, `boofhead_stack_limit`, `boofhead_task_stack_limit`, the frame
chain, and `boofhead_region_current` are
`_Thread_local`, so a worker's trap chain, stack guard, and arena are its own; the program
region stays process wide and a worker never allocates in it. The pool and task spawn are the only thread creation in the runtime, a program cannot reach them, and the driver passes `-pthread` at compile and link. The asm backend emits the
same kernel thunk as assembly: it copies the context and the element into its own frame
and calls the kernel with its own convention, so the runtime sees the C signature on
both paths and `boofhead-c` itself uses no `par` or `task`.

Checked arithmetic. One function per signed and unsigned width. Codegen emits these for `+ - * / %` and unary `-`.

```c
int8_t boofhead_add_i8(int8_t a, int8_t b, const char *f, int l, int c);
... i16, i32, i64, u8, u16, u32, u64: boofhead_add_u8(a,b,f,l,c) ...
boofhead_sub_*, boofhead_mul_*, boofhead_div_*, boofhead_rem_*, boofhead_neg_<signed widths>
```

Wrapping operators are emitted by codegen with unsigned casts, not runtime helpers.
Shift is `(T)((UT)a << b)` after a `boofhead_shift` check.

Floats. Codegen emits the C operator for float `+ - * /` and for the six
comparisons, and a C cast for integer to float and float to float. Nothing else is
inlined: text, the integer cast, and `math` are runtime calls, so a second backend emits the same names.

```c
void boofhead_f64_text(double v, char *out, size_t cap);
void boofhead_f32_text(float v, char *out, size_t cap);
void boofhead_out_f64(boofhead_out *o, double v);
void boofhead_out_f32(boofhead_out *o, float v);
void boofhead_buf_push_f64(boofhead_buf *b, double v);
int  boofhead_str_parse_f64(boofhead_str s, double *out);

int8_t boofhead_f64_to_i8(double v, const char *f, int l, int c);
int8_t boofhead_f32_to_i8(float v, const char *f, int l, int c);
... one pair per width: i8 i16 i32 i64 u8 u16 u32 u64, as boofhead_f64_to_u64 ...

float  boofhead_math_abs_f32(float v);      double boofhead_math_abs_f64(double v);
... min, max, sqrt, floor, ceil, trunc, sin, cos, tan, ln, exp, then
boofhead_math_fmod_f32(float a, float b) and its f64 twin ...
int8_t boofhead_math_abs_i8(int8_t v, const char *f, int l, int c);
... min and max per integer width take two values and no location ...
```

Text. `boofhead_f64_text` and `boofhead_f32_text` write the text Section 10.5 of the spec
fixes and NUL terminate it, so `cap` MUST be at least 48. `str.parse_f64` returns 0 on
success, 1 malformed, 2 out of range, and takes the language's decimal literal, so
trailing junk, a hex float, `inf`, `nan`, whitespace, and `_` are malformed.

Float to integer truncates toward zero and raises T0007 outside the target range or on
NaN, with the value written by the text function. Float division follows IEEE-754 and
takes no helper. `math.min` and `math.max` on floats are `fmin` and `fmax`. Integer
`math.abs` raises T0002 on the minimum value and takes the location; the float one does not.

Vec.

```c
boofhead_vec boofhead_vec_with_cap(uint64_t cap, uint64_t esize);
void boofhead_vec_reserve(boofhead_vec *v, uint64_t cap, uint64_t esize);
void boofhead_vec_push(boofhead_vec *v, const void *elem, uint64_t esize);
int  boofhead_vec_pop(boofhead_vec *v, void *out, uint64_t esize);
void boofhead_vec_insert(boofhead_vec *v, uint64_t idx, const void *elem,
                      uint64_t esize, const char *f, int l, int c);
void boofhead_vec_remove(boofhead_vec *v, uint64_t idx, void *out,
                      uint64_t esize, const char *f, int l, int c);
int  boofhead_vec_take(boofhead_vec *v, uint64_t idx, void *out,
                    uint64_t esize, const char *f, int l, int c);
void boofhead_vec_clear(boofhead_vec *v);
void boofhead_vec_shrink(boofhead_vec *v, uint64_t esize);
void boofhead_vec_release(boofhead_vec *v);
void boofhead_vec_copy(boofhead_vec *dst, const boofhead_vec *src, uint64_t esize);
```

`vec.init()` is `(boofhead_vec){0}`. `pop` returns 1 when an element was copied to `out`.
`take` swap-removes and returns 1 when found. `remove` shifts later elements down. `copy` replaces `dst` with copies of `src` elements.

Map. Values are copied in and out. Keys are compared by the given function and stored inline in owned nodes. Iteration order is ascending key order.

```c
void boofhead_map_set(boofhead_map *m, const void *key, const void *value,
                   uint64_t ksize, uint64_t vsize,
                   int (*cmp)(const void *, const void *));
int  boofhead_map_get(const boofhead_map *m, const void *key, void *out,
                   uint64_t ksize, uint64_t vsize,
                   int (*cmp)(const void *, const void *));
int  boofhead_map_del(boofhead_map *m, const void *key, void *out,
                   uint64_t ksize, uint64_t vsize,
                   int (*cmp)(const void *, const void *));
int  boofhead_map_has(const boofhead_map *m, const void *key, uint64_t ksize,
                   int (*cmp)(const void *, const void *));
void boofhead_map_clear(boofhead_map *m);
void boofhead_map_shrink(boofhead_map *m);
void boofhead_map_release(boofhead_map *m);
void boofhead_map_keys(const boofhead_map *m, boofhead_vec *out, uint64_t ksize);

int boofhead_cmp_u8(const void *a, const void *b);
... u16 u32 u64 i8 i16 i32 i64 bool ...
int boofhead_cmp_str(const void *a, const void *b);
```

Buf and str.

```c
void boofhead_buf_push(boofhead_buf *b, uint8_t byte);
void boofhead_buf_push_str(boofhead_buf *b, boofhead_str s);
void boofhead_buf_push_u64(boofhead_buf *b, uint64_t v);
void boofhead_buf_push_i64(boofhead_buf *b, int64_t v);
void boofhead_buf_clear(boofhead_buf *b);
void boofhead_buf_shrink(boofhead_buf *b);
void boofhead_buf_release(boofhead_buf *b);
boofhead_str boofhead_buf_str(boofhead_buf *b); boofhead_str boofhead_buf_view(boofhead_buf *b); void boofhead_buf_truncate(boofhead_buf *b, uint64_t len);
boofhead_str boofhead_buf_take_str(boofhead_buf *b);

int boofhead_str_eq(boofhead_str a, boofhead_str b);
int32_t boofhead_str_cmp(boofhead_str a, boofhead_str b);
boofhead_str boofhead_str_sub(boofhead_str s, uint64_t start, uint64_t end,
                        const char *f, int l, int c);
int boofhead_str_find(boofhead_str hay, boofhead_str needle, uint64_t *at);
boofhead_str boofhead_str_from_bytes(boofhead_slice s);
uint64_t boofhead_str_hash(boofhead_str s);
int boofhead_str_parse_i64(boofhead_str s, int64_t *out);
int boofhead_str_parse_u64(boofhead_str s, uint64_t *out);
int boofhead_str_utf8_valid(boofhead_slice s);
uint64_t boofhead_str_scan(boofhead_str s, uint64_t from, uint64_t end, uint8_t stop, const char *f, int l, int c); boofhead_str boofhead_str_trim(boofhead_str s);
void boofhead_str_lines(boofhead_str s, boofhead_vec *out); void boofhead_str_split(boofhead_str s, boofhead_str sep, boofhead_vec *out);
int boofhead_byte_is_digit(uint8_t b); int boofhead_byte_is_alpha(uint8_t b); int boofhead_byte_is_alnum(uint8_t b); int boofhead_byte_is_space(uint8_t b); int boofhead_byte_is_upper(uint8_t b); int boofhead_byte_is_lower(uint8_t b);
uint8_t boofhead_byte_to_lower(uint8_t b); uint8_t boofhead_byte_to_upper(uint8_t b); int boofhead_byte_hex_value(uint8_t b, uint8_t *out);
```

Parse functions return 0 on success, 1 malformed, 2 out of range. `str.find` returns 1 and writes `at` on success, else 0. `str.sub` traps T0001 when `start > end` or `end > s.len`.

Printing. `io.print` and `io.eprint` format all arguments into one `boofhead_out`
buffer and flush it once. `boofhead_out_i64` and `boofhead_out_u64` print canonical
decimal, bool prints `true` or `false`, and the float helpers print the Section 10.5 text.

```c
void boofhead_out_begin(boofhead_out *o);
void boofhead_out_str(boofhead_out *o, boofhead_str s);
void boofhead_out_i64(boofhead_out *o, int64_t v);
void boofhead_out_u64(boofhead_out *o, uint64_t v);
void boofhead_out_bool(boofhead_out *o, int v);
void boofhead_out_end(boofhead_out *o, int to_err);
```

IO, OS, mem, test.

```c
int boofhead_io_open(boofhead_str path, uint32_t mode, int32_t *fd);
int boofhead_io_close(int32_t fd);
int boofhead_io_read_all(int32_t fd, boofhead_buf *out);
int boofhead_io_read_str(int32_t fd, boofhead_str *out);
int boofhead_io_read_deadline(int32_t fd, uint64_t deadline, boofhead_buf *out);
int boofhead_io_read_chunk(int32_t fd, boofhead_buf *out, uint64_t cap, uint64_t *got);
int boofhead_io_write_all(int32_t fd, boofhead_slice data);
void boofhead_io_stdin_bytes(boofhead_buf *out);
int boofhead_io_tcp_listen(uint64_t port, int32_t *fd);
int boofhead_io_tcp_accept(int32_t listener, int32_t *fd);
int boofhead_io_gzip(const boofhead_buf *in, boofhead_buf *out);

void boofhead_os_args(boofhead_vec *out);
int boofhead_os_env(boofhead_str name, boofhead_str *out);
_Noreturn void boofhead_os_exit(int32_t code);
void boofhead_os_trap_at(boofhead_str msg, const char *f, int l, int c);
_Noreturn void boofhead_os_trap(boofhead_str msg);
int boofhead_os_spawn(boofhead_slice argv, int32_t *status);
typedef struct { uint8_t is_file, is_dir; uint64_t blocks, size, dev, ino, nlink; } boofhead_stat; typedef struct { boofhead_str name; uint8_t kind; } boofhead_dirent; typedef struct { boofhead_str name; uint64_t blocks, dev, ino, nlink; uint8_t is_file, is_dir; } boofhead_dirstat; int boofhead_os_listdir(boofhead_str path, boofhead_vec *out); int boofhead_os_listdir_stat(boofhead_str path, boofhead_vec *out); int boofhead_os_listdir_stat_range(boofhead_str path, uint64_t start, uint64_t limit, boofhead_vec *out); int boofhead_os_lstat(boofhead_str path, boofhead_stat *out); int boofhead_os_mkdir(boofhead_str path); int boofhead_os_makedirs(boofhead_str path); int boofhead_os_remove(boofhead_str path); int boofhead_os_rename(boofhead_str from, boofhead_str to); int boofhead_os_rmdir(boofhead_str path); uint64_t boofhead_os_cpus(void);

void boofhead_mem_swap(void *a, void *b, uint64_t size);
void boofhead_mem_copy(boofhead_slice dst, boofhead_slice src, uint64_t esize, const char *f, int l, int c);
void boofhead_mem_fill(boofhead_slice dst, const void *value, uint64_t esize);
int boofhead_mem_eq_bytes(boofhead_slice a, boofhead_slice b);
boofhead_frozen boofhead_mem_freeze(boofhead_vec v);

uint64_t boofhead_time_mono(void);
uint64_t boofhead_time_wall(void);
void boofhead_rand_seed(void *state, uint64_t seed, uint64_t inc);
uint64_t boofhead_rand_next(void *state);
void boofhead_sort_u64(boofhead_vec *v);
void boofhead_sort_i64(boofhead_vec *v);
void boofhead_sort_str(boofhead_vec *v);

void boofhead_test_assert(int cond, boofhead_str msg, const char *f, int l, int c);
void boofhead_test_eq_i64(int64_t a, int64_t b, const char *f, int l, int c);
void boofhead_test_eq_u64(uint64_t a, uint64_t b, const char *f, int l, int c);
void boofhead_test_eq_str(boofhead_str a, boofhead_str b, const char *f, int l, int c);
void boofhead_test_eq_bytes(boofhead_slice a, boofhead_slice b,
                         const char *f, int l, int c);
_Noreturn void boofhead_test_fail(boofhead_str msg, const char *f, int l, int c);

void boofhead_sort_by(boofhead_vec *v, uint64_t esize,
                   int (*cmp)(const void *, const void *, void *), void *ctx);
```

`boofhead_sort_by` is a stable merge sort over a scratch run with the callback receiving its
context, and the fixed sorts adapt `boofhead_cmp_u64`, `boofhead_cmp_i64`, and `boofhead_cmp_str`. `time` reads
`CLOCK_MONOTONIC` and `CLOCK_REALTIME` in nanoseconds. `Rng` is `boofhead_rng` bit for bit,
and the runtime takes `void *` so a user value needs no cast: `boofhead_rand_seed` writes
the caller's two words and `boofhead_rand_next` advances them.

Opened `File` values are `int32_t`. `OpenMode` tags are 0 `Read`, 1 `Write`.
`IoErr.kind` and `OsErr.kind` are the errno value, or 1 for an unsupported operation; `io.read_deadline` takes an absolute `CLOCK_MONOTONIC` nanosecond instant matching `time.mono()` and returns the `Timeout` kind, `110` (`ETIMEDOUT`), when it passes before EOF. `io.tcp_listen` checks the full 64-bit port before casting and rejects values above `65535` with `EINVAL`; zero asks the kernel for an ephemeral port, and the listener binds `INADDR_LOOPBACK`, both in the POSIX runtime and the Windows stub.
`ParseErr.kind` uses the parse return values. `os.spawn` builds a NUL terminated argv, waits for the child, writes its exit status, and returns 0 or an errno. The two directory readers skip dot entries, take kinds from the directory entry type, and report errno; `os.listdir_stat` additionally performs a relative `fstatat` per child into `DirStat` (`Stat` fields except size), and `os.listdir_stat_range` returns a bounded slice of at most `limit` entries after skipping `start` so a walker can keep its memory bounded. `os.lstat` reports `st_blocks` and `st_nlink`. `buf.view(b)` exposes the buffer bytes as a `str` without copying until the next mutation or release; `io.open` opens nonblocking and `os.cpus` reports the affinity count.

`boofhead_io_read_all` appends to `out` in 8 KiB reads and reserves geometrically from 64 KiB, the same way `boofhead_buf_append` does, and each grow releases the old run; a known regular file reserves `st_size + 1` once and grows geometrically if it grows. A whole file read is linear, and the runs it grows through leave less than twice the file size in the region. `io.read_str` adopts that `Buf` buffer as a `str` without a second allocation or copy; it is admitted under the caller rule for `bench/awk`, `bench/jq`, and `bench/rg`. A short read is a partial `Buf`, not an error.
`io.open` on a FIFO, `read_all`, `read_str`, `read_deadline`, and `write_all` try the descriptor nonblocking and park the calling task with `poll` until ready or, for `read_deadline`, until the deadline expires with `Timeout`; a FIFO writer open retries. Any other runtime that reads a whole file must keep this property:
reserving the exact length per read instead holds `N*N/16384` bytes in the region, which is 6 GiB for a 10 MiB file.

`boofhead_trap` prints exactly:

```
trap: <CODE> <cause> at <file>:<line>:<col> <details>
```

and exits 101. The specialized helpers produce the T0001, T0002, T0003, T0006
messages from `SPEC.md` Section 11. `boofhead_enter` traps T0005 on the current task's
stack limit: 4000 calls on the process, 64 plus a stack bound on a task.

## Corpus format

One directory per case under `corpus/`, either directly or grouped one level under
`corpus/syntax/`, `corpus/semantic/`, `corpus/traps/`, `corpus/runtime/`.

```
<case>/main.bh         required root module
<case>/lib/**/*.bh     optional imported modules, kept relative to main.bh
<case>/expect.jsonl     optional expected diagnostics, one JSON object per line
<case>/stdout           optional exact expected stdout
<case>/stderr           optional exact expected stderr, compared when present
<case>/stdin            optional bytes fed to the program, end of file by default
<case>/env.json         optional object of variables added to the run environment
<case>/exit             optional expected exit code, default 0
<case>/args.json        optional array of program arguments
<case>/cflags           optional extra C flags for `tools/strict.py`
<case>/deny_nondet      optional marker for `boofhead test --deny=nondet`
<case>/build_flags      optional whitespace-separated flags for a `B0003` build rejection
<case>/build_diagnostics optional C and asm build diagnostics check
<case>/run_flags        optional whitespace-separated flags for a `B0003` run rejection
<case>/test_flags       optional whitespace-separated flags for a `B0003` test rejection
```

The runner compares diagnostics by `(code, file, start, end)` only; messages may change. It requires the exact stdout and exit code on a run, and the exact
stderr when a `stderr` file exists. Program stdin is the `stdin` file or empty, never the terminal, so a case that reads it cannot hang. `env.json` exists so a case
that reads the environment does not depend on the host; the run still inherits the host environment, because `boofhead run` builds with `cc` and needs `PATH`. `cflags` exists
for cases whose behaviour is a warning the strict build must otherwise reject, `-Wno-infinite-recursion` on the stack exhaustion cases `corpus/traps/stack` and
`corpus/traps/task_stack`. `tools/strict.py` builds every example and every accepting case without a `deny_nondet` marker with `-Wall -Wextra -Werror` and
`-fsanitize=address,undefined`, runs the binary, and compares the same recorded stdout, stderr, and exit code the corpus uses.

`build_flags` holds whitespace-separated flags that make `boofhead build main.bh <flags>` exit 1 with `B0003` naming `main.bh`; `run_flags` and `test_flags` do the
same for `boofhead run main.bh <flags>` and `boofhead test main.bh <flags>`. All three are exclusive with `expect.jsonl`. A rejection case carrying `build_diagnostics` requires both C and asm
builds to exit 1 with diagnostics matching check, comparing code, file, line, col, and message, stricter than the `(code, file, start, end)` check comparison.

A case with an `expect.jsonl` must match it exactly, in both directions, and the expected codes decide what the case asks of `boofhead check`. Any `E` or `B` code makes
the case a rejection, so check must exit 1 and the program is not run. A case whose codes are all warnings accepts, so check must exit 0, the warnings must match exactly,
and the program then runs like an acceptance case, with `stdout`, `stderr`, and `exit` compared the same way. That is how the corpus asserts a warning, and the absence
of a warning for a `_` prefixed name, without a second expectation file. A case without `expect.jsonl` must check with no diagnostics at all and then run. The runner
resolves `file` in `expect.jsonl` relative to the case directory, accepting the same display path the compiler prints.
