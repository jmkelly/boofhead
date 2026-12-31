# Boofhead guide

This guide teaches a writer who has never written Boofhead. It builds small programs and shows their output.
SPEC.md wins where this guide and SPEC.md disagree. eval/manual.md is a smaller text for eval work. It stays inside 240 lines.

## What Boofhead is and is not

- Boofhead is statically typed. Every binding declares a type.
- A checked program is memory safe. It has no undefined behaviour.
- Memory is owned by values and freed by scope. Regions replace a garbage collector.
- No null exists. `Opt[T]` carries a value or `None`.
- No exceptions exist. `Res[T, E]` carries a value or an error.
- There is no `unsafe` escape hatch.
- There are no closures and no detached tasks. `par.*` joins before returning, and
  `task.spawn` returns a handle joined by `task.join` or at region exit.
- Every trap is specified. A trap writes its line plus up to 15 frame lines to stderr and exits 101.
- The same source and flags give the same output.
- `fn main() -> i32` defines the program. Its return value is the exit code.

## The tool loop

- Give the root file an identifier stem. `main.bh` works. The stem names the module.
- The first `./boofhead` run compiles the committed stage 0 compiler and can sit silent
  for a minute. Later runs reuse `build/boofhead-c`. A C compiler is required, Python 3
  and git only for the checks in this repo, and `PLATFORMS.md` gives the Linux, macOS,
  and Windows setup; the commands below use the POSIX launcher.
- `./boofhead check main.bh` reports diagnostics and builds nothing. Text diagnostics go to stderr. `--format=json` prints one JSON object per diagnostic on stdout.
- `./boofhead build main.bh -o prog` builds a program. The default backend emits C. `--emit=asm` and `--emit=native` select the native x86-64 Linux backend. `--target=<arch>-<os>` is build-only and names a cross artifact to check.
- Add `--opt=0`, `--opt=1`, or `--opt=2` to build or run. Opt levels change code generation only. A level with no `--emit` selects the native x86-64 Linux backend. `--opt` with `--emit=c` is `B0003`.
- `./boofhead run main.bh -- arg1 arg2` builds and runs a program. Arguments for the program follow `--`.
- `./boofhead test main.bh` runs `main` once as a check. Exit code 0 passes. With no root file it runs every `*_test.bh` found below the working directory, skipping hidden directories and `build/`, and prints `ok`/`FAIL` lines plus a summary (exit 1 on a failure, 2 when none is found). `--deny=nondet` rejects programs that import `io`, `os`, `time`, or `rand`. `--emit` and `--opt` select the backend as in `run`.
- `./boofhead fmt main.bh` prints the canonical form. `--check` exits 1 at the first differing line.
- `./boofhead new hello` writes a starter `hello/main.bh` plus a passing `hello/main_test.bh`, and refuses a path that already exists.
- `./boofhead grammar` prints version, keywords, grammar, codes, and traps as JSON. `./boofhead --version` prints one line.
- Exit codes are 0 for success, 1 for diagnostics, 2 for usage, and 3 for an internal error. A trap exits 101.

## Types and the two shapes

Every `let`, parameter, and return type carries an explicit type. There is no inference across statements.
A literal gets its type from the place that expects it.

Copy-shaped values copy on binding, passing, and return. Scalars and `str` are copy-shaped.
Arrays, structs, enums, `Opt`, and `Res` values are copy-shaped when every component is, as are function types and `Frozen[T]`.
`Vec`, `Buf`, and `Map` values are affine. A type that contains an affine value is affine. Binding an affine value moves it.

`Opt[T]` is `None` or `Some(T)`. `Res[T, E]` is `Err(E)` or `Ok(T)`. Match either value to read its payload.

| Type | Meaning |
| --- | --- |
| `str` | Immutable bytes with a length. Indexing gives one `u8` byte. |
| `Vec[T]` | A growable owned run of `T` in heap storage outside the region arena, linked to a region. |
| `Map[K, V]` | An owned ordered map from `K` to `V`. Iteration uses ascending keys. |
| `Buf` | Growable owned bytes. `buf.str` copies the bytes out as a `str`; `buf.view` lends a non-copying `str` for one statement and `buf.truncate` shortens it. |
| `Frozen[T]` | A read-only handle over a frozen container. `mem.freeze` consumes the container and returns it. |

**Functions and pure.** A function declares a return type. Add `pure` after that return type to restrict the body.
A pure body calls pure functions and pure builtin modules only. It calls no function value.
The modules listed as pure in SPEC.md section 10.2 are safe inside such a body.

```boofhead
use io;

fn label(n: i64) -> str pure {
  if n == 0 {
    ret "zero";
  }
  if n < 0 {
    ret "negative";
  }
  ret "positive";
}

fn main() -> i32 {
  call io.print(label(0), " ", label(-2), " ", label(5), "\n");
  ret 0;
}
```

```
zero negative positive
```

## Control flow

- `while cond { ... }` repeats while cond holds. `break` exits the innermost loop. `cont` starts the next iteration.
- `for i in 0..n { ... }` gives a `u64` index. The upper bound is excluded. A range with equal bounds runs zero times.
- `for x in v { ... }` copies each element from an array, a `Vec`, or a slice. The element type must be copy-shaped. Write an index loop for affine elements.
- `if cond { ... } else { ... }` is a statement. Blocks have no value. There is no if expression and no ternary. Declare a variable, then use `set` in each branch. A helper function can return the value instead.
- `match e { ... }` runs one arm block. An enum match covers every variant or ends with `_`. An integer match ends with `_`. Arms are separated by commas.
- `region { ... }` frees its allocations when the block exits. Exit through `ret` or `break` still frees them. A value allocated inside cannot escape the block.
- There is no `defer`. Put cleanup at region exit or in an explicit call.

```boofhead
use io;
use str;

fn main() -> i32 {
  let found: bool = false;
  match str.find("hello", "e") {
    Some(i) => { set found = true; call io.print("at ", i, "\n"); },
    None => { }
  }
  if found {
    call io.print("found\n");
  } else {
    call io.print("missing\n");
  }
  ret 0;
}
```

Output is two lines.

```
at 1
found
```

## A worked program in three steps

The same input grows in three steps.
Each step is a complete `main.bh` program.

### Step 1. Count words in a string

A space ends a word.
The next non-space byte starts a new word.

```boofhead
use io;

fn main() -> i32 {
  let s: str = "one two three";
  let words: u64 = 0;
  let in_word: bool = false;
  for i in 0..s.len {
    if s[i] == 32 {
      set in_word = false;
    } else if not in_word {
      set in_word = true;
      set words = words + 1;
    }
  }
  call io.print("words ", words, "\n");
  ret 0;
}
```

```
words 3
```

### Step 2. Split lines with str.lines

`str.lines` splits the input at newline bytes.
It removes one trailing carriage return from each line.
It drops the final empty piece after a trailing newline.

```boofhead
use io;
use str;

fn main() -> i32 {
  let s: str = "one two\nthree four\nfive";
  let lines: Vec[str] = str.lines(s);
  let n: u64 = 0;
  for line in lines {
    set n = n + 1;
    call io.print("line ", n, ": ", line, " ", line.len, "\n");
  }
  call io.print("lines ", lines.len, "\n");
  ret 0;
}
```

```
line 1: one two 7
line 2: three four 10
line 3: five 4
lines 3
```

### Step 3. Classify bytes with the byte module

The `byte` module classifies one ASCII byte at a time.
`is_space` covers space, tab, newline, and carriage return.
Bytes from `0x80` upward count as neither letters, digits, nor spaces.

```boofhead
use byte;
use io;

fn main() -> i32 {
  let s: str = "one two\nthree four\nfive";
  let letters: u64 = 0;
  let digits: u64 = 0;
  let whitespace: u64 = 0;
  let newlines: u64 = 0;
  let i: u64 = 0;
  while i < s.len {
    let b: u8 = s[i];
    if byte.is_alpha(b) { set letters = letters + 1; }
    if byte.is_digit(b) { set digits = digits + 1; }
    if byte.is_space(b) { set whitespace = whitespace + 1; }
    if b == 10 { set newlines = newlines + 1; }
    set i = i + 1;
  }
  call io.print("letters ", letters, " digits ", digits, "\n");
  call io.print("whitespace ", whitespace, " newlines ", newlines, "\n");
  ret 0;
}
```

```
letters 19 digits 0
whitespace 4 newlines 2
```

Whitespace is 4 here. It counts 2 spaces and 2 newlines.

## Errors and traps

The table below draws each case from a corpus reject case.
Each row gives a code, a wrong line, and a fix.

| Code | Wrong | Fix |
| --- | --- | --- |
| E0105 missing annotation | `let x = 1;` | `let x: i64 = 1;` |
| E0101 no expected type | `call io.print(42);` | `call io.print(42 as i64);` |
| E0102 implicit conversion | `let a: i32 = 1; let b: i64 = a;` | `let b: i64 = a as i64;` |
| E0501 non-exhaustive match | `match e { A => { } }` | `match e { A => { }, _ => { } }` |
| E0205 unused use | `use vec;` with no `vec` call | Delete the use line. |
| E0208 case rule | `let Count: u64 = 0;` | `let count: u64 = 0;` |
| E0302 deeper into shallower | `region { call vec.push(mut v, x); }` with `v` outside | Declare `v` inside the region or move the push outside. |
| E0410 use after move | `let b: Vec[i64] = a; call io.print(a.len);` | Use `b` after the move. Print `b.len` instead. |
| E0311 read-only place | `set p = 1;` in `fn bump(p: i64) -> unit` | Make `p` a `mut` parameter. |
| E0604 impure call in pure body | `fn kernel(x: i64) -> i64 pure { ret bump(x); }` with plain `bump` | Mark `bump` as `pure` or drop `pure` from `kernel`. |

**A trap.** The program below compiles.
It traps when it runs.

```boofhead
use io;
use str;

fn main() -> i32 {
  let s: str = "alpha beta";
  call io.print(str.scan(s, 0, s.len, 32), "\n");
  call io.print(str.scan(s, 0, 11, 32), "\n");
  ret 0;
}
```

Output is two lines on separate streams. Stdout gets the first line. Stderr gets the second line. The exit code is 101.

```
5
trap: T0001 bounds at main.bh:7:17 (index 11, len 10)
```

`main` calls `str.scan` on line 7 of that file. The end argument is 11. The string length is 10.
Evaluation stops at that call. No later statement runs.

## The library

The table matches SPEC.md section 10.2. The trap column names a trap raised by the module itself.
None means the module raises no trap of its own in this table.

| Module | Functions | Trap |
| --- | --- | --- |
| `vec` | `init`, `with_cap`, `push`, `pop`, `clear`, `insert`, `remove`, `take`, `copy`, `reserve`, `shrink`, `release` | T0001 from `insert` or `remove` past the end |
| `map` | `init`, `get`, `set`, `del`, `has`, `clear`, `keys`, `shrink`, `release` | none |
| `buf` | `init`, `push`, `push_str`, `push_u64`, `push_i64`, `push_f64`, `clear`, `str`, `shrink`, `release`, `take_str` | none |
| `str` | `eq`, `cmp`, `sub`, `from_bytes`, `find`, `scan`, `trim`, `lines`, `split`, `parse_i64`, `parse_u64`, `parse_f64`, `hash`, `utf8_valid` | T0001 from `sub` or `scan` past the end |
| `byte` | `is_digit`, `is_alpha`, `is_alnum`, `is_space`, `is_upper`, `is_lower`, `to_lower`, `to_upper`, `hex_value` | none |
| `io` | `print`, `eprint`, `open`, `close`, `read_all`, `read_str`, `read_deadline`, `read_chunk`, `write_all`, `stdin_bytes`, `tcp_listen`, `tcp_accept`, `gzip` | none |
| `os` | `args`, `env`, `exit`, `trap`, `spawn`, `listdir`, `lstat`, `mkdir`, `makedirs`, `remove`, `rename`, `rmdir` | T0004 from `trap` |
| `time` | `mono`, `wall` | none |
| `rand` | `pcg32`, `next` | none |
| `sort` | `by`, `u64`, `i64`, `str` | none itself |
| `math` | `abs`, `min`, `max`, `sqrt`, `floor`, `ceil`, `trunc`, `fmod`, `sin`, `cos`, `tan`, `ln`, `exp` | T0002 from `abs` at an integer minimum |
| `mem` | `swap`, `copy`, `fill`, `eq_bytes`, `freeze` | T0001 from `copy` with unequal lengths |
| `par` | `map`, `update`, `chunks` | T0003 from a zero grain |
| `task` | `spawn`, `join`, `join_all` | T0005 from a spawned task's stack limit |
| `test` | `assert`, `eq_i64`, `eq_u64`, `eq_str`, `eq_bytes`, `fail` | T0004 from `assert`, an `eq_` call, or `fail` |

`os.listdir(path)` returns `Vec[DirEnt]` entries without `.` or `..` in directory order; `name` is the entry name and `kind` is 0 unknown, 1 regular, 2 directory, 3 symlink, or 4 other.
`os.lstat(path)` returns a `Stat` (`is_file`, `is_dir`, `blocks`, `size`, `dev`, `ino`, `nlink`); `blocks` is in 512-byte units. `os.listdir_stat(path)` returns entries with the same stat fields, `os.listdir_stat_range(path, start, limit)` returns a bounded slice of them, and `os.cpus()` reports the online affinity count. `os.mkdir`, `os.makedirs`, `os.remove`, `os.rename`, and `os.rmdir` mutate the filesystem and return `Res[unit, OsErr]`.
Both return `Res[T, OsErr]` with the errno in `e.kind` on failure.
`io.tcp_listen(port)` rejects ports above 65535 with kind 22, accepts 0 for an ephemeral port, and binds loopback only.

A `sort.by` comparator is your code. It can trap in its own body. The sort calls add no trap code of their own.

## Where to go next

- Read SPEC.md sections 4, 7, 10, and 11 for types, statements, the library, and traps.
- Run the programs in examples/. Start with `hello.bh` and `sum.bh`. Read `parse.bh` for a larger program.
- Read eval/manual.md for the compact eval text.
- Look in corpus/traps/ for programs that trap on purpose.
- Run `python3 docs/check_guide.py` on Linux or macOS (it needs the POSIX launcher) after editing this guide.
