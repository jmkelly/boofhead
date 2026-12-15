# Boofhead 0.1.0

> **Experimental.** Boofhead is a research language and compiler, not a supported
> product. Syntax, semantics, libraries, and tooling change without notice, and some
> features remain incomplete.

![Boofhead: a systems language for language models](brand/art/hero.svg)

A systems language for language models. Static safety, no garbage collector,
deterministic parallel tasks, fast compiles, near C performance, few semantics, and
the same answer every time.

`SPEC.md` is normative. `docs/GUIDE.md` teaches a writer. `eval/manual.md` is the budgeted eval subset of the guide.
`HANDOFF.md` is the measured state and the commands. `ROADMAP.md` is the milestone plan; the issue tracker holds the backlog. `CHANGELOG.md` holds the release history. The software is MIT-licensed (`LICENSE`); the bundled fonts are under the SIL Open Font License 1.1 (`brand/fonts/`).

## For agents

1. Read `AGENTS.md` for session rules and the document map. Then read `HANDOFF.md` for
   measured state, commands, and loop traps, and `compiler/DECISIONS.md` for checker
   choices that fail silently.
2. Install the prerequisites: Linux, a C compiler (`cc`), Python 3, and git.
   The first `./boofhead` run compiles stage 0 with `cc` and can take a minute.
3. Run `./boofhead run examples/hello.bh` to check the toolchain works, then build the
   self-hosted compiler with
   `./boofhead build selfhost/main.bh --emit=asm -o /tmp/boofhead-c`.
4. Run `python3 tools/corpus.py` for conformance and
   `python3 tools/speclint.py && python3 tools/priming.py` before changing documents.
   Run the relevant gate from `HANDOFF.md` before declaring work done.
5. Follow `compiler/CONTRACT.md` for launcher commands and exit codes. Regenerate brand
   assets with `cd brand && npm run build`.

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
once, which is the only deallocation primitive in the language. The sketch below is
illustrative. It leaves `read_request` and `handle` undefined on purpose.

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

## Tool benchmarks

Five standalone Boofhead tools against the programs they replace, using medians of 11
runs on `/usr/include` (41,225 entries), 120,000 JSON records, and 600,000 CSV lines.
All output pairs matched. Speedup is original time divided by Boofhead time; RAM is
original RSS divided by Boofhead RSS (above 1x means Boofhead uses less). Recorded on an
x86-64 Intel Xeon E5-2697 v2 host (24 cores); full details are in `gates/toolbench.txt`.

| Tool | Workload | Original | Boofhead | Speedup | Original RSS | Boofhead RSS | RAM |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `rg` | grep `/usr/include`, 1 thread | 539.6 ms | 60.9 ms | 8.86x | 5.9 MiB | 67.2 MiB | 0.09x |
| `rg` | grep `/usr/include`, all cores | 58.9 ms | 57.4 ms | 1.03x | 9.7 MiB | 67.5 MiB | 0.14x |
| `fd` | find `/usr/include`, 1 thread | 60.7 ms | 13.3 ms | 4.58x | 9.1 MiB | 4.2 MiB | 2.17x |
| `fd` | find `/usr/include`, default threads | 15.0 ms | 13.7 ms | 1.09x | 15.4 MiB | 4.2 MiB | 3.66x |
| `du` | disk usage, `/usr/include` | 128.2 ms | 116.3 ms | 1.10x | 3.2 MiB | 13.8 MiB | 0.23x |
| `jq` | 120,000 JSON records | 813.8 ms | 109.4 ms | 7.44x | 203.7 MiB | 29.4 MiB | 6.94x |
| `jq` | same records as NDJSON | 556.7 ms | 109.5 ms | 5.08x | 3.8 MiB | 29.0 MiB | 0.13x |
| `gawk` | 600,000-line CSV aggregate | 1,110.1 ms | 220.7 ms | 5.03x | 4.5 MiB | 60.8 MiB | 0.07x |

## The repository

- `SPEC.md`, `DESIGN.md`, and `ROADMAP.md` are the language, rationale, and plan; `CONCURRENCY.md`, `SIMD.md`, `TARGETS.md`, and `STDLIB.md` are the studies; `HANDOFF.md` is the brief for the next agent.
- `selfhost/` is `boofhead-c`, the compiler written in Boofhead. `./boofhead` builds it from `bootstrap/boofhead-c.c`; `--emit=asm` selects its x86-64 backend and C is the release path.
- `compiler/` is the interface and decision documents that outlive the deleted Python host.
- `corpus/`, `eval/`, `examples/`, `grammar/`, `gates/`, and `tools/` are the conformance cases, 40-task evaluation, sample programs, grammar, gates, and scripts.
- `brand/` holds the mark, palette, type, specimen plates, and brand sheet; `cd brand && npm run build` rebuilds every asset from one seed.
- Install: `sh tools/install.sh` builds and installs one `boofhead` binary to `$HOME/.local/bin` (override with `--prefix=DIR` and add `DIR/bin` to PATH). A C compiler stays necessary: every build invokes `cc`. The installed binary reads `BOOFHEAD_WORKERS` instead of the launcher's `--workers=N`.

## Numbers

The compiler checks its own 24,810 lines in 0.23s and builds itself natively in 1.31s; a
warm artifact cache makes a repeat build free. The corpus holds 166 cases through stages
0, 2, and 3, and `strict.py` builds 102 targets under sanitizers. `gates/G6.txt` holds the
loop budget, `gates/bench.txt` seven benchmark pairs against C (1.09x to 1.51x),
`gates/bench-native.txt` those pairs against clang -O2 (1.53x to 5.62x), `gates/rg.txt`
a search tool against ripgrep, `gates/G9.txt` the authoring evaluation, and `gates/G8.txt`
the v1 surface check.
