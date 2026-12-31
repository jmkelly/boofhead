# Boofhead 0.2.0

> **Experimental.** Boofhead is a research language and compiler, not a supported
> product. Syntax, semantics, libraries, and tooling change without notice, and some
> features remain incomplete.

![Boofhead: a systems language for language models](brand/art/hero.svg)

A systems language for language models. Static safety, no garbage collector,
deterministic parallel tasks, fast compiles, near C performance, few semantics, and
the same answer every time.

`SPEC.md` is normative. `docs/GUIDE.md` teaches a writer. `eval/manual.md` is the budgeted eval subset of the guide. `PLATFORMS.md` is the host setup for Linux, macOS, Windows, and cross builds.
`HANDOFF.md` is the measured state and the commands. `ROADMAP.md` is the milestone plan; the issue tracker holds the backlog. `CHANGELOG.md` holds the release history. The software is MIT-licensed (`LICENSE`); the bundled fonts are under the SIL Open Font License 1.1 (`brand/fonts/`).

## Get started

Run these commands in a terminal:

```sh
curl -fsSL https://raw.githubusercontent.com/jmkelly/boofhead/c07958a88e485a54f8bbced5971de2048ce5c576/tools/install.sh -o install.sh &&
  python3 -c 'import hashlib; assert hashlib.sha256(open("install.sh","rb").read()).hexdigest() == "20f7cafb721fc05bf568149f1a23bc2bfb624f40b2bb3efed1654aa626662fad"' &&
  sh install.sh
export PATH="$HOME/.local/bin:$PATH"
boofhead --version
```

| Platform | Needs |
| --- | --- |
| Linux x86-64 / arm64 | `cc` (GCC or Clang), Python 3.10+, git |
| macOS (Apple Silicon) | Xcode Command Line Tools, Python 3.10+ |
| Windows x86-64 | Visual Studio 2022 Build Tools, Python 3.10+, git (`PLATFORMS.md`) |

From a checkout, the first run builds stage 0:

```sh
./boofhead run examples/hello.bh
```

Node 20+ is needed only for `brand/`. See `PLATFORMS.md` for cross builds and the Windows copy steps.

## For agents

1. Read `AGENTS.md` for session rules and the document map. Then read `HANDOFF.md` for
   measured state, commands, and loop traps, and `compiler/DECISIONS.md` for checker
   choices that fail silently.
2. Install the host toolchain from `PLATFORMS.md` for Linux, macOS, or Windows; it
   also covers cross builds. The first build compiles stage 0 and can take a minute.
3. Run `./boofhead run examples/hello.bh` on Linux or macOS, or `build\boofhead-c.exe
   run examples\hello.bh` on Windows, then build the self-hosted compiler with
   `./boofhead build selfhost/main.bh -o build/boofhead-selfhost` (Windows: `PLATFORMS.md`).
4. Run `python3 tools/corpus.py` for conformance (Windows: `PLATFORMS.md`) and
   `python3 tools/speclint.py && python3 tools/priming.py` (Windows: `python`) before changing documents.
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
| LLVM by default | An x86-64 Linux backend for development, a C emitter for release and cross targets | Some peak performance |

## The language

28 keywords. 11 statement forms. No null, no exceptions, no `unsafe`, no macros, no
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
once, which is the only automatic deallocation primitive; `vec.release`, `buf.release`, and `map.release` consume a container to reclaim its storage early. The sketch below is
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
enclosing region consumes. Effectful builtins (`io`, `os`, `time`, `rand`, `par`, and
`task`) may be called directly only from `main` or a `provider` function; other functions
receive capabilities as parameters or struct fields, and `provider` names are only
visible to `main` and other providers. There is no `async`, lock, atomic, or cancellation; blocking
I/O parks the task stack, `io.read_deadline` returns a timeout value, and `--deny=nondet`
rejects `io`. The library adds `str.scan`, `str.trim`, `str.lines`, `str.split`, and
`byte`, and a trap prints up to 15 call frames. `--target` checks the C emitter's
ELF artifact for `x86_64-linux`, `aarch64-linux`, or `riscv64-linux`; `--emit=asm` is
the x86-64 Linux development backend. G20 refused the parallel authoring gate on first-attempt cost, so channels,
`select`, and cancellation stay unscheduled.

## Tool benchmarks

Run `python3 tools/toolbench.py --runs 11` from the repo root on Linux to build, generate inputs and measure.
Replay commands in `build/toolbench/` with `BOOFHEAD_WORKERS` initially unset (120,000 JSON records, 600,000 CSV lines).
`rg` is **ripgrep**, not GNU `grep`. Both sides use one worker for `-j1` and their own defaults otherwise.
`bh-jq` and `bh-awk` implement only the programs shown. All outputs matched (sorted lines for tree walks, exact bytes otherwise).
Speedup and RAM are original / Boofhead medians (wall time and peak RSS), recorded on Intel Core i7-10810U, 12 logical CPUs; see [gates/toolbench.txt](gates/toolbench.txt) for host, versions, inputs and ranges.

| Original command | Boofhead command | Original ms | Boofhead ms | Speedup | Original RSS (MiB) | Boofhead RSS (MiB) | RAM |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `rg -F -n --no-heading --with-filename --text --hidden --no-ignore -j1 sockaddr_storage /usr/include` | `BOOFHEAD_WORKERS=1 ./bh-rg tree sockaddr_storage /usr/include` | 366.4 | 284.3 | 1.29x | 5.9 | 2.4 | 2.43x |
| `rg -F -n --no-heading --with-filename --text --hidden --no-ignore sockaddr_storage /usr/include` | `./bh-rg tree sockaddr_storage /usr/include` | 98.6 | 77.5 | 1.27x | 8.9 | 6.4 | 1.39x |
| `fd -t f -H -I -F -s --color=never -j1 struct /usr/include` | `BOOFHEAD_WORKERS=1 ./bh-fd struct /usr/include` | 65.3 | 36.4 | 1.79x | 8.5 | 6.0 | 1.40x |
| `fd -t f -H -I -F -s --color=never struct /usr/include` | `./bh-fd struct /usr/include` | 27.6 | 21.1 | 1.31x | 12.6 | 6.3 | 2.00x |
| `du -a -B512 /usr/include` | `./bh-du /usr/include` | 111.8 | 87.3 | 1.28x | 2.8 | 2.2 | 1.29x |
| `jq -r '.[] \| select(.active and .score >= 50) \| "\(.name) \(.score)"' corpus_array.json` | `./bh-jq array corpus_array.json` | 1256.0 | 249.4 | 5.04x | 203.7 | 2.2 | 93.77x |
| `jq -r 'select(.active and .score >= 50) \| "\(.name) \(.score)"' corpus_ndjson.jsonl` | `./bh-jq ndjson corpus_ndjson.jsonl` | 833.2 | 242.4 | 3.44x | 3.9 | 2.2 | 1.82x |
| `gawk -F, '{ n[$2] += 1; total[$2] += $6; if ($5 >= 500) errors++ } END { PROCINFO["sorted_in"] = "@ind_str_asc"; for (h in n) printf "%s %d %d\n", h, n[h], total[h]; printf "errors %d\n", errors }' corpus_awk.log` | `./bh-awk corpus_awk.log` | 1876.0 | 448.2 | 4.19x | 4.7 | 2.2 | 2.13x |

## The repository

- `SPEC.md`, `DESIGN.md`, and `ROADMAP.md` are the language, rationale, and plan; `CONCURRENCY.md`, `SIMD.md`, `TARGETS.md`, and `STDLIB.md` are the studies; `HANDOFF.md` is the brief for the next agent.
- `selfhost/` is `boofhead-c`, the compiler written in Boofhead. The repo launcher builds it from `bootstrap/boofhead-c.c`; `--emit=asm` selects its x86-64 Linux backend and C is the release path on every host.
- `compiler/` is the interface and decision documents that outlive the deleted Python host.
- `corpus/`, `eval/`, `examples/`, `grammar/`, `gates/`, and `tools/` are the conformance cases, 40-task evaluation, sample programs, grammar, gates, and scripts.
- `brand/` holds the mark, palette, type, specimen plates, and brand sheet; `cd brand && npm run build` rebuilds every asset from one seed.
- Install: `sh tools/install.sh` builds and installs one `boofhead` binary to `$HOME/.local/bin` (override with `--prefix=DIR` and add `DIR/bin` to PATH); `--binary` downloads a published release archive instead of building stage 0, with `--version=<v>` to pin one and `BOOFHEAD_RELEASE_URL` to override the download base. It runs from a checkout, or as a lone download from any directory, where it fetches `bootstrap/boofhead-c.c` from a pinned commit and verifies its SHA-256; `BOOFHEAD_BOOTSTRAP_URL` overrides that with a URL or local file (a URL also needs `BOOFHEAD_BOOTSTRAP_SHA256`). A C compiler stays necessary on a cache miss. The installed binary reads `BOOFHEAD_WORKERS` instead of the launcher's `--workers=N`. Windows uses the copy steps in `PLATFORMS.md`.

## Numbers

The compiler checks its own 29,697 lines in about 0.4s and builds itself natively in
1.30s; a warm artifact cache makes a repeat build free. The 233-case corpus runs through
stages 0, 2, and 3; `strict.py` builds 129 targets under sanitizers, and the Lean gate
proves 494 theorems across 14 modules with 56 rejected mutants.
`gates/G6.txt` holds the loop budget, `gates/bench.txt` seven benchmark pairs against C
(0.35x to 1.27x), `gates/bench-native.txt` those pairs against clang -O2 (0.61x to
1.50x), `gates/rg.txt` a search tool against ripgrep, `gates/G9.txt` the authoring
evaluation, and `gates/G8.txt` the v1 surface check.
