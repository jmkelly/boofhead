# Cairn

A systems language for language models. Static safety, no garbage collector, fast
compiles, near C performance, few semantics, and the same answer every time.

Status. M1 host compiler. The Cairn-0 subset compiles through the C backend in
`compiler/`. The eight example programs and the conformance corpus pass, and
`gates/G2.txt` is the recorded gate. The compiler is written in Python and is
throwaway by design. The Cairn-written compiler is M3. `HANDOFF.md` is the state, the
open work, and the first hour for the next maintainer.

Build strategy. The compiler is written in Cairn as early as the language can carry it,
so that every later iteration happens in Cairn. `BOOTSTRAP.md` owns the stage plan, the
four-milestone path to a self-compiled compiler, and the budgets that make the loop
fast enough to be worth having.

## The trade

Rust already offers compile time safety without a collector. It is slow to compile
because four features cost the compiler its most expensive passes, and because a human
writer needs the expressiveness those features buy. A generated program does not need
most of it.

Cairn keeps the safety and pays for speed by removing the features that make checking
expensive. The five largest trades:

| Rust feature | What Cairn does instead | What it costs |
| --- | --- | --- |
| Lifetimes and borrows across blocks | Views are parameter modes that last one statement | No iterator that yields borrowed elements |
| Region inference and ownership graphs | One integer depth per binding, one comparison per store | A value cannot outlive its allocating region |
| Type inference | Every binding is annotated | More tokens, fewer repair loops |
| Traits and monomorphisation | Function pointers and six builtin containers | No generic abstraction |
| LLVM by default | Cranelift, plus a C emitter for the ceiling | Some peak performance |

## The language

Twenty six keywords. Eleven statement forms. No null, no exceptions, no `unsafe`, no
macros, no closures, no threads, no generics, no package manager, and no undefined
behaviour.

```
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

```
while running {
  region {
    let request: Vec[u8] = read_request();
    call handle(request);
  }
}
```

## The repository

- `SPEC.md` is normative. Sections 4 through 11 are the whole language.
- `DESIGN.md` is the reasoning, the rejected designs, and the soundness sketch.
- `BOOTSTRAP.md` is the self-hosting plan, the Cairn-0 subset, and the loop budgets.
- `ROADMAP.md` is the milestone and gate plan. M1 is implemented; M2 is next.
- `grammar/cairn.ebnf` is the machine readable grammar, copied from Section 3.
- `examples/` is one program per feature. All eight build and run through M1.
- `compiler/` is the host compiler, C runtime, tests, and its implementation notes.
- `corpus/` is the conformance cases with recorded diagnostics, stdout, and exit codes.
- `gates/` holds the recorded runs for G1, G2, and coverage.
- `tools/speclint.py` checks the documents against each other.
- `tools/corpus.py` runs the conformance corpus; `tools/gate2.py` records G2.

## Verification

```
python3 -m unittest discover -s compiler/tests -v
python3 tools/corpus.py
python3 tools/gate2.py
python3 tools/speclint.py
```

The unit suite covers the lexer, parser, formatter, checker, C runtime, codegen, and
the corpus runner. The corpus compares diagnostics by code, file, start, and end, and
compares stdout and exit code exactly. `tools/gate2.py` builds the eight examples
through the C backend, checks their recorded output, runs the corpus, and writes
`gates/G2.txt`. `tools/speclint.py` output is recorded in `gates/G1.txt`.

## Next

M2 turns the corpus into a coverage number per construct and closes the remaining
Cairn-0 gaps. M3 ports the host compiler to Cairn and is the first real test of the
language. The path to a self-compiled compiler is three milestones from here.
