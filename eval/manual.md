# Boofhead

A small statically typed language with owned values and no GC. One file is one module; the root file defines `fn main() -> i32`, whose return is the exit code. Top-level items are only `use`, `const`, `struct`, `enum`, `fn`; there are no globals. No generics, closures, exceptions, tuples, `char`, `i128`, or implicit conversions. Comments are `//`, statements end in `;`, and a trailing comma is always optional.

```boofhead
use io;

fn main() -> i32 {
  call io.print("hi\n");
  ret 0;
}
```
`use vec;` imports the builtin module `vec`, or a file `vec.bh` beside the root. Calls are qualified with the module leaf name (`vec.push(...)`); types are never qualified. An unused `use` is E0205. Case is checked: bindings, params, functions, consts, fields and modules start lowercase; types and variants start uppercase. Write `const size: u64 = 3;`, never `SIZE`.

## Types
| Type | Meaning |
| --- | --- |
| `i8 i16 i32 i64`, `u8 u16 u32 u64` | signed and unsigned integers |
| `f32 f64`, `bool`, `unit` | IEEE-754 float, `true`/`false`, `()` |
| `[T; N]`, `[]T` | array (`N` a literal or lowercase `const`; no `.len`); read-only slice, parameter only |
| `struct S { f: T, }`, `enum E { A, B(T), }` | nominal product; nominal sum, tag is declaration order |
| `fn(T, U) -> R` | function pointer |
| `Vec[T] Buf str Opt[T] Res[T, E] Map[K, V]` | builtin containers |

There is no tuple, no `char` (a byte is `u8`), no `i128`, no user generics, no aliases. A `let`, a parameter and a return type always carry an explicit type. Copy-shaped values duplicate on assignment, passing and return: scalars, `str`, `fn`, `Frozen[T]`, and arrays, structs, enums, `Opt`, `Res` whose components are all copy-shaped. Affine values move instead: `Vec`, `Buf`, `Map`, and any type containing one. Using a moved name is E0410.
Construct a struct with `Point { x: 1, y: 2 }`: every field exactly once, any order, and `Point { x, y }` shorthand.
Construct an enum variant with `Circle(4)` or `Empty`; both need an expected type, and a struct literal at the head of an `if`/`while` condition needs parentheses (E0006).
## Statements
| Form | Notes |
| --- | --- |
| `let name: T = expr;` | annotation mandatory (E0105); no destructuring |
| `set place = expr;` | the only assignment; place is `name`, `name.f`, `name[i]`, or a chain |
| `if c { } else if c { } else { }`, `while c { }` | condition is `bool` |
| `for i in 0..n { }` | `i` and `n` are `u64`; upper bound exclusive; `a..a` runs zero times |
| `for x in v { }` | array, `Vec[T]` or `[]T` place; copies each element, so `T` must be copy-shaped |
| `match e { Pat => { }, ... }` | arms are blocks, separated by commas |
| `ret expr;` | `-> unit` writes `ret ();` |
| `break;` `cont;` | innermost loop; `cont` is continue |
| `call f(args);`, `region { }` | discards the return; opens an allocation scope |

Blocks hold statements only: no `if` expression, no tail expression, no ternary, no expression statement. A discarded call is `call f();`. Every `let` binding is mutable; there is no `mut` on `let`. No rebinding in one block (E0207), but a nested block may shadow. `set` targets a local binding or a `mut` parameter; a value parameter and a `view` parameter are read-only (E0311), as are `.len` and `.cap`.
## Operators and traps
Tightest first: `() [] . call`, unary `- ~`, `as`, `* / % *%`, `+ - +% -%`, `<< >>`, `&`, `^`, `|`, `== != < <= > >=` (non-associative), `not`, `and`, `or`.
| Operation | Behaviour |
| --- | --- |
| integer `+ - *`, `/ %` | overflow T0002; zero divisor or `MIN / -1` T0003; `/` truncates toward zero, `%` keeps the dividend's sign |
| `+% -% *%` | wrapping, never trap |
| `<< >>`, `~ & \| ^` | shift amount at or above the width traps T0006; `>>` on signed is arithmetic; bitwise works on integers only |
| float `/` | IEEE-754, never traps; `%` is not defined on floats |
| `e as T` | numeric and `bool`/`u8`: integers truncate, int to float rounds, float to int truncates and traps T0007 if NaN or out of range |
| comparisons | scalars only; structs, arrays, enums, `Vec`, `Map` and `str` have no `==` |

A trap writes one `trap: CODE ...` line to stderr and exits 101; it cannot be caught. `and`, `or`, `not` are boolean words and short-circuit; `&`, `|`, `^`, `~` are bitwise. No implicit numeric conversion: `i32 + i64` is E0102. A literal takes its type from context, so `let n: i64 = 5;` is fine while `call io.print(5);` has no expected type and is E0101. A cast's target type reaches its operand, so write `x as i64 + 1`, not `(x + 1) as i64` when `x` is `u64`.

## Functions
`fn name(a: T, b: mut U, c: []V, d: view W) -> R { ... }`. The return type is mandatory and every path must `ret` (E0101). A value parameter copies or moves its argument and is read-only. `mut U` is exclusive access; the caller writes the marker, `call f(mut x)`. `view W` and `[]T` are read-only; callers pass no marker, and a view cannot be stored or returned (E0312, E0313). `mut Vec[T]` is how a function changes the caller's vector; `[]T` reads one. Recursion is allowed; there are no nested functions and no closures. A function name without a call is a function pointer.

```boofhead
fn desc(a: i64, b: i64) -> i32 {
  if a > b { ret -1; }
  if a < b { ret 1; }
  ret 0;
}

fn main() -> i32 {
  let f: fn(i64, i64) -> i32 = desc;
  ret f(1, 2);
}
```

## Opt and Res
`Opt[T]` is `None | Some(T)`; `Res[T, E]` is `Ok(T) | Err(E)`. Both are ordinary enums. A constructor needs an expected type, supplied by the `let` annotation, the return type, or the parameter being pushed or passed: `let o: Opt[i64] = Some(1);` compiles, `let o = Some(1);` is E0105, `call io.print(Some(1));` is E0101. Match to read a payload, covering every variant or adding `_` (E0501). There is no `?`, no unwrap, no null, and no `if let`. There is no must-use rule: `call f();` discards any return, including `Opt` and `Res`, so ignoring an error is legal but loses it.

`vec.pop(mut v)` and `vec.take(mut v, i)` return `Opt[T]`; so do `map.get(m, k)`, `str.find(h, n)` and `os.env(name)`. `str.parse_i64`, `parse_u64` and `parse_f64` return `Res[T, ParseErr]`, whose `e.kind` is 1 for malformed and 2 for out of range.

## Vec, Buf, Map
| Call | Result |
| --- | --- |
| `vec.init()` `vec.with_cap(n)` | `Vec[T]` |
| `vec.push(mut v, x)` `vec.insert(mut v, i, x)` `vec.reserve(mut v, n)` `vec.clear(mut v)` `vec.copy(mut dst, src)` | `unit`; `clear` keeps capacity, `copy` replaces `dst` |
| `vec.pop(mut v)`, `vec.take(mut v, i)`, `vec.remove(mut v, i)` | pop/take give `Opt[T]` (`take` past the end is `None`); remove gives `T` and traps T0001 past the end |
| `v.len` `v.cap` `b.len` `b.cap` `m.len` | `u64`, read-only |
| `buf.init()` `buf.str(b)` | `Buf` / `str`; `str` copies the bytes out |
| `buf.push(mut b, u8)` `buf.push_str(mut b, s)` `buf.push_i64/u64/f64(mut b, x)` `buf.clear(mut b)` | `unit` |
| `map.init()` `map.with_cap(n)` | `Map[K, V]` |
| `map.set(mut m, k, v)` `map.clear(mut m)` | `unit` |
| `map.get(m, k)`, `map.del(mut m, k)` | `Opt[V]`; `get` needs copy-shaped `V` (E0412) |
| `map.has(m, k)`, `map.keys(m)` | `bool`; `Vec[K]` in ascending key order |

Keys are integers, `str`, or `bool`. Iteration is exactly `map.keys(m)` plus `map.get`; there is no pair iteration and no `for (k, v)`. Order is by key, always.

```boofhead
use buf;
use io;
use map;
use vec;

fn main() -> i32 {
  let v: Vec[i64] = vec.init();
  call vec.push(mut v, 2);
  call vec.push(mut v, 1);
  let m: Map[str, i64] = map.init();
  call map.set(mut m, "b", v[0]);
  call map.set(mut m, "a", v[1]);
  let b: Buf = buf.init();
  let keys: Vec[str] = map.keys(m);
  for k in keys {
    match map.get(m, k) {
      Some(x) => { call buf.push_str(mut b, k); call buf.push(mut b, 61); call buf.push_i64(mut b, x); call buf.push(mut b, 10); },
      None => { }
    }
  }
  call io.print(buf.str(b));
  ret 0;
}
```

## str
`str` is immutable bytes plus a length. `s.len` is `u64`; `s[i]` is a `u8` and the index must be `u64`. There is no `+`, no interpolation, and no `==`. Use `str.eq`, `str.cmp`, `str.sub`, `str.find`, `str.scan`.

| Call | Result |
| --- | --- |
| `str.eq(a, b)`, `str.cmp(a, b)` | `bool`; `i32` negative, zero or positive |
| `str.sub(s, a, b)` | `str` over the same bytes; traps T0001 unless `a <= b <= s.len` |
| `str.scan(s, from, end, stop)` | `u64`, the first index in `[from, end)` whose byte is `stop`, else `end`; traps T0001 unless `from <= end <= s.len` |
| `str.trim(s)`, `str.lines(s)`, `str.split(s, sep)` | `str` without surrounding space, tab, CR or LF; `Vec[str]` on `\n` with one trailing `\r` dropped and a last empty piece dropped; `Vec[str]` between `sep`, empty pieces kept; each piece is a view |
| `str.find(hay, needle)` | `Opt[u64]`, first byte offset; empty needle gives 0 |
| `str.from_bytes([]u8)`, `str.hash(s)`, `str.utf8_valid([]u8)` | `str` (array or `Vec[u8]` place converts); `u64`; `bool` |
| `str.parse_i64/u64/f64(s)` | `Res[T, ParseErr]`; rejects `+`, spaces, `_` |

## Printing and formatting
`io.print(a, b, ...)` writes each argument with no separator and no padding; `io.eprint` does the same on stderr. Arguments may be `str`, every integer width, `bool`, and floats; `Vec`, `Map`, `Opt`, `Res` and `unit` are rejected (E0101). There is no format string and no width control. Every argument needs a type from context, floats included: `call io.print(42);` and `call io.print(0.1);` are E0101, while `call io.print(42 as i64, 0.1 as f64);` works. `bool` prints `true`/`false`. Floats print shortest round-trip text: `0.1`, `1`, `1e300`, `nan`, `inf`, `-inf`, `-0`. To format a line, build a `Buf` and print it once with `buf.str(b)`.

```boofhead
use io;

fn main() -> i32 {
  let n: i64 = 42;
  call io.print(n, " ", 0.1 as f64, " ", true, "\n");
  ret 0;
}
```

## stdin to EOF
`io.stdin_bytes()` returns one `Buf` holding all of stdin, empty at EOF. `buf.str(data)` gives a `str` over it; index it to split lines or tokens.

```boofhead
use buf;
use io;
use str;
use vec;

fn main() -> i32 {
  let data: Buf = io.stdin_bytes();
  let s: str = buf.str(data);
  let nums: Vec[i64] = vec.init();
  let i: u64 = 0;
  let start: u64 = 0;
  while i <= s.len {
    if i == s.len or s[i] == 10 or s[i] == 32 {
      if i > start {
        let tok: str = str.sub(s, start, i);
        match str.parse_i64(tok) {
          Ok(n) => { call vec.push(mut nums, n); },
          Err(_) => { }
        }
      }
      set start = i + 1;
    }
    set i = i + 1;
  }
  let sum: i64 = 0;
  for n in nums { set sum = sum + n; }
  call io.print(sum, "\n");
  ret 0;
}
```

The `i == s.len` test comes first because `or` short-circuits, so `s[i]` is never evaluated at the end. `str.sub` traps on an inverted range, so check `i > start` before slicing an empty token.

## Regions, moves and views
Allocation goes to the innermost region: a `region { }` block, otherwise the current call's region, which lives until the caller's region ends. Leaving a `region` block frees everything in it, even through `ret` or `break`. Region memory cannot escape (E0301/E0302). A `mut` argument must live at the caller's depth, so a `Vec` declared outside a `region` cannot be pushed inside it (E0302). Declare and fill the vector inside the region if it dies there, or move the push outside the block. A scalar `set` from inside is fine, and `mem.swap` is exempt.

```boofhead
use vec;

fn main() -> i32 {
  let total: i64 = 0;
  let i: u64 = 0;
  while i < 3 {
    region {
      let tmp: Vec[i64] = vec.init();
      call vec.push(mut tmp, i as i64);
      set total = total + tmp[0];
    }
    set i = i + 1;
  }
  ret 0;
}
```

A `str` from `buf.str` inside a region has that region's depth and cannot be stored outside; a literal has depth 0 and always escapes. Binding, passing or returning an affine value moves it; using the old name is E0410. A field or element cannot be moved out (E0411); use `mem.swap` or `vec.take`. `set v[i] = x` is fine, but `let w: Vec[i64] = v[i]` is E0412. A view is statement-scoped.

## Concurrency (L0)
A function marked `pure` after its return type calls only other `pure` functions and the pure modules `buf`, `byte`, `map`, `math`, `mem`, `sort`, `str`, `test`, and `vec`, never through a function value. `use mem;` gives `mem.freeze(v)`, which consumes a `Vec` of copy-shaped elements into a copy-shaped `Frozen[T]` read as `t[i]`. Import `par` or `task` for concurrency; worker count comes from `BOOFHEAD_WORKERS` or `--workers=N` and never changes output.
- `par.map(ctx, src, grain, k) -> Vec[U]` calls `k(ctx, i, src[i])` for a `Vec`; `par.update(ctx, mut v, grain, k)` replaces each element with `k(ctx, i, v[i])`; `par.chunks(ctx, lo, hi, grain, k) -> Vec[U]` calls `k(ctx, lo_j, hi_j)` over `[lo + j*grain, min(lo + (j+1)*grain, hi))`. Each kernel `k` is a direct function name marked `pure`, with copy-shaped parameters and a copy-shaped result (no `str`, `Vec`, or `Map`), and result order is chunk order at every worker count. `grain` zero traps T0003.
- `task.spawn(f, arg) -> Task[U]` starts `f(arg)`; `task.join(t) -> U` consumes the handle; `task.join_all(ts) -> Vec[U]` joins in index order. The argument at `spawn` is copy-shaped (else E0412); the result moves out at `join`, and a region joins its tasks at exit.
L0 programs share no mutable state and keep `io`, `os`, `time`, and `rand` out of kernels and tasks, so output and traps are identical at every worker count.

## Library
| Module | Functions |
| --- | --- |
| `io` | `print(...)` `eprint(...)` `stdin_bytes() -> Buf` `open(path, Read or Write) -> Res[File, IoErr]` `close(f)` `read_all(f) -> Res[Buf, IoErr]` `read_deadline(f, deadline) -> Res[Buf, IoErr]` `write_all(f, []u8) -> Res[unit, IoErr]` |
| `os` | `args() -> Vec[str]` (no program name) `env(name) -> Opt[str]` `exit(code: i32)` `trap(msg: str)` `spawn(argv) -> Res[i32, OsErr]` `listdir(path) -> Res[Vec[str], OsErr]` `listdir_kind(path) -> Res[Vec[DirEnt], OsErr]` `lstat(path) -> Res[Stat, OsErr]` |
| `math` | `abs min max` on any integer, `f32`, `f64`; `sqrt floor ceil trunc sin cos tan ln exp` on floats; `fmod(a, b)` |
| `sort` | `by(mut v, fn(T, T) -> i32)` stable; `u64(mut v)` `i64(mut v)` `str(mut v)` |
| `mem` | `swap(mut a, mut b)` `copy(mut dst, src)` (equal lengths) `fill(mut dst, value)` `eq_bytes(a, b) -> bool` `freeze(v) -> Frozen[T]` |
| `byte` | `is_digit is_alpha is_alnum is_space is_upper is_lower(b: u8) -> bool`; `to_lower to_upper(b: u8) -> u8`; `hex_value(b: u8) -> Opt[u8]`; ASCII only |
| `time`, `rand` | `mono() -> u64`, `wall() -> u64` in nanoseconds; `pcg32(seed: u64, inc: u64) -> Rng`, `next(mut r) -> u64` |
| `test` | `assert(cond, msg)` `eq_i64(a, b)` `eq_u64(a, b)` `eq_str(a, b)` `eq_bytes(a, b)` `fail(msg)` |

`math.abs/min/max` are overloaded on the argument type; an untyped literal argument resolves to `f64`, so bind or cast first. `sort.by` takes a comparator returning negative, zero, or positive; do not return `a - b` for `i64` values that can be far apart, because `-` traps on overflow. `test` functions trap with file, line and values.

## Ten compile errors
| Symptom | Fix |
| --- | --- |
| `E0105 let requires a type annotation` | write `let x: i64 = 1;` |
| `E0101 this literal has no expected type` | write `call io.print(42 as i64);` or bind it first |
| `E0102 '+' needs one type, found i32 and i64` | cast one side; indexing needs `u64`, so `a[i as u64]` |
| `E0105` / `E0101` on `Some(x)` or `Ok(x)` | give the binding, parameter or return an `Opt[T]` / `Res[T, E]` type |
| `E0501 this match does not cover every variant` | add the missing arm or a final `_` |
| `E0205 imported but never used` | delete the `use`; types such as `Vec` need no import |
| `E0101 a 'mut' parameter needs a 'mut' argument marker` | write `call vec.push(mut v, x);` |
| `E0208 ... must start with a lowercase letter` | lowercase the name: `const size`, `let count`, `fn main` |
| `E0302 a 'mut' argument must live at the current depth` | move the push outside `region`, or declare the `Vec` inside it |
| `E0410 was moved already` / `E0412 cannot copy ... out of an element` | use before the move, pass `mut`/`view`, or `vec.take` |

Also: `E0101 function returning T can reach the end without a return` means a missing `ret`; `E0311 assignment to a read-only place` means you assigned a value parameter, a view, or `.len`; `E0101 '==' is not defined on str` means use `str.eq`.

Build and run with `./boofhead build main.bh -o prog && ./prog < in > out`, `./boofhead run main.bh -- arg1 arg2`, or `./boofhead check main.bh --format=json`. Name the file with an identifier-only stem (`main.bh`, not `my-task.bh`); the stem is the module name.
