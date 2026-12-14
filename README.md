# Boofhead 0.1.0

A systems language for language models. Static safety, no garbage collector, fast
compiles, near C performance, few semantics, and the same answer every time.

`SPEC.md` is normative. `docs/GUIDE.md` teaches a writer. `eval/manual.md` is the budgeted eval subset of the guide.
`HANDOFF.md` is the measured state and the commands. `ROADMAP.md` is the milestone plan; beads holds the backlog. `CHANGELOG.md` holds the release history.

## The trade

Rust already offers compile time safety without a collector. It is slow to compile
because four features cost the compiler its most expensive passes, and because a human
writer needs the expressiveness those features buy. A generated program does not need
most of it.

Boofhead keeps the safety and pays for speed by removing the features that make checking
expensive.

| Rust feature | What Boofhead does instead | What it costs |
| --- | --- | --- |
| Lifetimes and borrows across blocks | Views are parameter modes that last one statement | No iterator that yields borrowed elements |
| Region inference and ownership graphs | One integer depth per binding, one comparison per store | A value cannot outlive its allocating region |
| Type inference | Every binding is annotated | More tokens, fewer repair loops |
| Traits and monomorphisation | Function pointers and eight builtin containers | No generic abstraction |
| LLVM by default | An x86-64 backend for development, a C emitter for the ceiling | Some peak performance |

## The language

Twenty seven keywords. Eleven statement forms. No null, no exceptions, no `unsafe`, no
macros, no closures, no detached tasks, no generics, no package manager, and no undefined
behaviour. The scalars are `i8` to `i64`, `u8` to `u64`, `f32`, `f64`, `bool`, and
`unit`.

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

## The repository

- `SPEC.md`, `DESIGN.md`, and `ROADMAP.md` are the language, the rationale, and the plan.
- `selfhost/` is `boofhead-c`, the compiler written in Boofhead. `./boofhead` builds it from
  `bootstrap/boofhead-c.c`; `--emit=asm` selects its x86-64 backend.
- `compiler/` is the interface and decision documents that outlive the deleted Python
  host.
- `corpus/`, `eval/`, `examples/`, `grammar/`, `gates/`, and `tools/` are the conformance
  cases, 40-task evaluation, sample programs, grammar, gates, and scripts.
- `HANDOFF.md` is the brief for the next agent.
- Install: `sh tools/install.sh --prefix=...` builds and installs one `boofhead` binary; the installed binary needs `cc` on PATH at build time.
## Numbers

The compiler checks its own 21,206 lines in 0.15s and builds itself natively in 0.98s; a
warm artifact cache makes a repeat build free. `gates/G6.txt` holds the loop budget,
`gates/bench.txt` seven benchmark pairs against C, `gates/bench-native.txt` those pairs
against clang, `gates/rg.txt` a search tool against ripgrep, `gates/G9.txt` the authoring
evaluation, and `gates/G8.txt` the v1 surface check.
