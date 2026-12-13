# Cairn M1 and M2 Handoff

Status. The M1 host compiler for the Cairn-0 subset is implemented in `compiler/` and
passes its gate. M2 is closing the construct coverage gaps in the corpus and is not
green yet. Six required constructs, all of them `test.*` builtins, are owned by a
parallel branch. The compiler is written in Python and emits C. It is throwaway by
design. The Cairn-written compiler (M3) does not exist yet.

Read `compiler/DECISIONS.md` first. It records every place the spec was corrected or
interpreted. Read `compiler/CONTRACT.md` for the interfaces and the library signatures.

## What passes now

- Eight example programs build through the C backend and print their recorded stdout.
- The conformance corpus has 90 cases, all pass.
- The unit suite has 227 tests, all pass.
- `tools/speclint.py` and its selftest pass.
- Every example and every accepting corpus case is in canonical form where it is run,
  and builds clean under `clang -Wall -Wextra -Werror` plus
  `-fsanitize=address,undefined` (`python3 tools/strict.py`, 51 targets, 51 clean).
- `tools/coverage.py` reports 166 of 172 required Cairn-0 constructs covered. The six
  gaps are `test.assert`, `test.eq_i64`, `test.eq_u64`, `test.eq_str`, `test.eq_bytes`,
  and `test.fail`.

The recorded runs are `gates/G1.txt`, `gates/G2.txt`, and `gates/coverage.txt`.

## Commands

```
python3 -m unittest discover -s compiler/tests -q
python3 tools/corpus.py
python3 tools/strict.py
python3 tools/gate2.py
python3 tools/coverage.py
python3 tools/speclint.py
./cairn run examples/parse.crn
./cairn check examples/parse.crn --format=json
./cairn build examples/hello.crn -o /tmp/hello
./cairn fmt --check examples/sum.crn
./cairn grammar
CAIRN_KEEP_C=1 ./cairn build examples/sum.crn -o /tmp/sum
```

`cairn run` builds to a temporary directory. `CAIRN_KEEP_C=1` keeps the generated C
and prints its path. `CC` selects the C compiler. The build flags are
`-std=gnu11 -O2 -fno-strict-aliasing -lm`.

## Layout

| Path | Role |
| --- | --- |
| `compiler/cairn/tokens.py`, `lexer.py` | Tokens and the SPEC Section 2 lexer |
| `compiler/cairn/ast.py`, `parser.py` | Syntax tree and recursive descent |
| `compiler/cairn/fmt.py` | One canonical form, comments preserved |
| `compiler/cairn/types.py` | Semantic types and layout |
| `compiler/cairn/library.py` | Builtin signatures and resolution |
| `compiler/cairn/checker.py` | Modules, types, moves, depth, views, match, diagnostics |
| `compiler/cairn/codegen.py` | One C file per program |
| `compiler/cairn/runtime.py` | `RUNTIME_C`, the C runtime |
| `compiler/cairn/driver.py` | CLI and C compilation |
| `corpus/` | 90 cases with diagnostics, stdout, stderr, and exit codes |
| `tools/corpus.py` | Corpus runner |
| `tools/coverage.py` | M2 construct coverage report |
| `tools/strict.py` | Builds every case with `-Werror` and the sanitizers |
| `tools/gate2.py` | Builds the examples, runs the corpus, writes `gates/G2.txt` |

## Rules that must not be casually changed

- Every binding is annotated. There is no inference. Do not add an inference pass to
  fix a diagnostic.
- The depth model is one integer per value. Allocating builtins require the container
  at the caller's current depth. This is the sound rule. Weakening it makes an outer
  Vec header point into a region that exits. The failing pattern is
  `let v: Vec = ...; region { call vec.push(mut v, x); }`.
- A `mut` argument to a user function must live at the caller's current depth. This is
  how one symbolic depth stays sound without per-parameter depth symbols.
- A view cannot be stored, returned, copied when the inner type is affine, or used as
  a `mut` place. `view` and `[]T` are statement scoped.
- `File` is resource-bound for depth. It is closed when its region exits, so it cannot
  escape a region. File handles are copyable in M1, which is a known limitation.
- Generated C is one file. The spec now says so.

## Open work

**M2, corpus coverage.** `python3 tools/coverage.py --check` names six gaps, all
`test.*` builtins. A parallel branch, `m2/test-builtins`, implements them and adds
their cases. Everything else is closed: `else if`, byte literals, the reserved
library types, `view []T`, `str.hash`, the `io`, `os`, and `test` surface it can
reach, and the `W000x` family. A case that closes a gap must fail for the right reason
before it passes, and it must not merely repeat a construct that is already covered. A
negative case may repeat a construct on purpose, to pin a boundary such as the byte
literal range (`corpus/syntax/err_byte_lit_range`) or a clean bill of health
(`corpus/semantic/warn_clean`).

Two things about the corpus are new in M2 and worth reading before adding a case.
`expect.jsonl` now also carries a warning case, meaning check must exit 0 and match
the multiset, after which the program runs. A case directory may hold `stdin`,
`stderr`, `env.json`, and `cflags`. `compiler/CONTRACT.md` describes all five.

**M3, the Cairn compiler.** Port `compiler/cairn/` to Cairn for Cairn-0. The port is
mechanical because M1 settled semantics, diagnostics, and the corpus. Expect the
equal-depth rule and the missing generics to be the largest ergonomic costs. The
compiler will need `str.from_bytes` and `os.spawn`, both implemented.

**M6 and M7.** The native backend, `--opt`, the cache, floats, `math`, `time`, `rand`,
and `sort.u64`, `sort.i64`, `sort.str` are not implemented. They are rejected with
`B0003`, `B0001`, `B0002`, and `B0005` as appropriate. `--format=json` is implemented
despite `B0004` because the corpus needs stable spans.

**Known limitations.**

- `File` is copyable. Two copies can close or use one fd. The runtime removes the
  resource from every region on close, so it will not double close through the
  resource list, but a stale copy can still be used. A version 2 candidate is an
  affine handle with `view File` on read/write and by-value `io.close`.
- `unit` is a one-byte C struct, while Appendix B says zero. No size operator observes
  it.
- The retained-container pattern is narrow. A container declared outside a region
  cannot be grown inside it. `clear` is safe. `push` and `reserve` need the container
  at the current depth. This is stricter than the original Section 5.3 sentence and
  the sentence is corrected.
- A shallow container copied from inside a region is rejected even when the element
  type has no pointers. The checker uses the container depth, not the element type.
- The `--deny=nondet` code for `io.stdin_bytes` reuses `B0002`. There is no dedicated
  code for a denied import.
- The parser accepts any keyword after `.`. The checker rejects all but `set` as a
  module member.

## Workstreams

M1 was built by parallel agents. The front end owns `lexer.py`, `parser.py`, and
`fmt.py`. The C runtime workstream owns `runtime.py` and the runtime tests. The core
workstream owns `library.py`, `checker.py`, `codegen.py`, and the driver. The corpus
workstream owns `corpus/` and `tools/corpus.py`. The coverage, decisions, and runtime
stress workstreams own `tools/coverage.py`, `compiler/DECISIONS.md`, and the added
runtime tests. The orchestrator owns the frozen scaffold, `SPEC.md` corrections, the
gate scripts, and this handoff.

M2 was split by construct family. One agent owns the `io` and `os` builtins, the `W000x`
family, and the corpus harness (`tools/corpus.py`, `tools/strict.py`, and their tests).
A parallel branch owns the six `test.*` builtins. Read `tools/strict.py` before adding
a case whose behaviour is a warning or a trap, because that tool is where the emitted C
is held to `-Werror`.

## First hour for the next maintainer

1. Run the commands above and read `gates/G2.txt`.
2. Read `compiler/DECISIONS.md` and `compiler/README.md`.
3. Run `python3 tools/coverage.py --check` and pick three uncovered constructs.
4. Add corpus cases that fail for the right reason, then rerun the gate.
5. Run `python3 tools/strict.py` after any case that traps or warns, because that is
   where the emitted C has to stay clean.
6. Do not change depth or view rules to make a case pass. Add the case to the
   decisions record and fix the rule only with a sound argument.

The M1 stop line is passed. M2's stop line is `tools/coverage.py --check` reporting
no gap, which waits on the six `test.*` builtins. The next irreversible step is M3.
Start it only after M2 is green.
