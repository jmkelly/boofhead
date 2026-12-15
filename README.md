# Boofhead 0.1.0

![Boofhead: a systems language for language models](brand/art/hero.svg)

A systems language for language models. Static safety, no garbage collector,
deterministic parallel tasks, fast compiles, near C performance, few semantics, and
the same answer every time.

`SPEC.md` is normative. `docs/GUIDE.md` teaches a writer. `eval/manual.md` is the budgeted eval subset of the guide.
`HANDOFF.md` is the measured state and the commands. `ROADMAP.md` is the milestone plan; beads holds the backlog. `CHANGELOG.md` holds the release history.

## The trade

Rust already offers compile time safety without a collector. It is slow to compile
because four features cost the compiler its most expensive passes, and because a human
writer needs the expressiveness those features buy. A generated program does not need
most of it.

Boofhead keeps the safety and pays for speed by removing the features that make checking
expensive. Deterministic tasks and `pure` parallel kernels give the same result at every
worker count.

| Rust feature | What Boofhead does instead | What it costs |
| --- | --- | --- |
| Lifetimes and borrows across blocks | Views are parameter modes that last one statement | No iterator that yields borrowed elements |
| Region inference and ownership graphs | One integer depth per binding, one comparison per store | A value cannot outlive its allocating region |
| Type inference | Every binding is annotated | More tokens, fewer repair loops |
| Traits and monomorphisation | Function pointers and eight builtin containers | No generic abstraction |
| Threads, async, and shared mutable state | `pure` kernels over frozen or moved data, tasks joined at region exit | No shared mutable state, locks, or detached tasks |
| LLVM by default | An x86-64 backend for development, a C emitter for release and cross targets | Some peak performance |

## The language

27 keywords. 11 statement forms. No null, no exceptions, no `unsafe`, no macros, no
closures, no detached tasks, no generics, no package manager, and no undefined behaviour.
The scalars are `i8` to `i64`, `u8` to `u64`, `f32`, `f64`, `bool`, and `unit`.

```boofhead
use io;
use vec;

fn sum(v: []i64) -> i64 {
  let total: i64 = 0;
  let i: u64 = 0;
  while i < v.len {
    set total = total + v[i];
    set i = i + 1;
  }
  ret total;
}

fn main() -> i32 {
  let v: Vec[i64] = vec.with_cap(8);
  call vec.push(mut v, 10);
  call vec.push(mut v, 20);
  call io.print("total = ", sum(v), "\n");
  ret 0;
}
```

Memory is freed by scope. A `region` block frees everything allocated inside it at
once, which is the only deallocation primitive in the language.

```boofhead
while running {
  region {
    let request: Vec[u8] = read_request();
    call handle(request);
  }
}
```

Concurrency is deterministic. `par.map`, `par.update`, and `par.chunks` spread a `pure`
kernel over a fixed source partition, with `Frozen[T]` and `mem.freeze` for read-only
sharing. `task.spawn` returns a `Task[T]` that `task.join`, `task.join_all`, or the
enclosing region consumes. There is no `async`, lock, atomic, or cancellation; blocking
I/O parks the task stack, `io.read_deadline` returns a timeout value, and `--deny=nondet`
rejects `io`. The library adds `str.scan`, `str.trim`, `str.lines`, `str.split`, and
`byte`, and a trap prints up to sixteen call frames. `--target` checks the C emitter's
ELF artifact for `x86_64-linux`, `aarch64-linux`, or `riscv64-linux`; `--emit=asm` stays
on the host. G20 refused the parallel authoring gate on first-attempt cost, so channels,
`select`, and cancellation stay unscheduled.

## The repository

- `SPEC.md`, `DESIGN.md`, and `ROADMAP.md` are the language, rationale, and plan; `CONCURRENCY.md`, `SIMD.md`, `TARGETS.md`, and `STDLIB.md` are the studies; `HANDOFF.md` is the brief for the next agent.
- `selfhost/` is `boofhead-c`, the compiler written in Boofhead. `./boofhead` builds it from `bootstrap/boofhead-c.c`; `--emit=asm` selects its x86-64 backend and C is the release path.
- `compiler/` is the interface and decision documents that outlive the deleted Python host.
- `corpus/`, `eval/`, `examples/`, `grammar/`, `gates/`, and `tools/` are the conformance cases, 40-task evaluation, sample programs, grammar, gates, and scripts.
- `brand/` holds the mark, palette, type, specimen plates, and brand sheet; `cd brand && npm run build` rebuilds every asset from one seed.
- Install: `sh tools/install.sh --prefix=...` builds and installs one `boofhead` binary; the installed binary needs `cc` on PATH at build time.

## Numbers

The compiler checks its own 24,602 lines in 0.22s and builds itself natively in 1.23s; a
warm artifact cache makes a repeat build free. The corpus holds 165 cases through stages
0, 2, and 3, and `strict.py` builds 101 targets under sanitizers. `gates/G6.txt` holds the
loop budget, `gates/bench.txt` seven benchmark pairs against C (1.04x to 1.46x),
`gates/bench-native.txt` those pairs against clang -O2 (1.37x to 3.89x), `gates/rg.txt`
a search tool against ripgrep, `gates/toolbench.txt` the five tools against their originals,
`gates/G9.txt` the authoring evaluation, and `gates/G8.txt` the v1 surface check.
