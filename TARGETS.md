# Boofhead target study

Status: study, not normative. `SPEC.md` wins where the two disagree. The flag, the
artifact check, and the three targets landed (gates X1 to X4 are recorded). Sections 1
and 2 keep the pre-X1 measured state they start from.

The consumer is a Boofhead author who wants the command they know from Go, one
`boofhead build` that produces an executable for another machine. The maintainer inherits
one flag, one ELF check, a three row target table, and a rule for what "supported" means.

## 1. The question

What of Go's single command per architecture earns a place in Boofhead.

Go's property is four mechanisms, not one. A build command with no build file. Code
generators for every target inside the one compiler. Its own assembler, linker, and
runtime. No C library on the other side. Boofhead has the first, half of the second, and
neither of the last two. Its assembler and linker are the system's, and its runtime is
C that calls a C library.

The measured state of this tree. The emitted C cross-builds unchanged; an aarch64 gcc
built the same text and the programs ran. `--cc` already names the toolchain, so a cross
compiler on `PATH` is the only missing piece. Nothing names or checks the target.
`--target=aarch64-linux-gnu` was accepted, ignored, exited 0, and wrote an x86-64
artifact. That was the failure this study existed to close.

## 2. What is already true (pre-X1 snapshot)

- One command. `boofhead build prog.bh` reads one root and its imports, writes `prog`
  beside it, and needs no build file. `SPEC.md` Section 14 fixes the command line.
- The C emitter is the portability path by spec. `SPEC.md` Section 13.3 says so, and
  the contract builds it with `-std=gnu11 -O2 -fno-strict-aliasing -lm`.
- The native backend is one machine. It writes x86-64 System V assembly, and it exists
  to keep the loop near one second, not to be ported.
- The runtime is C text, not per-target assembly. 3,117 lines of Boofhead-held string data
  become the same C11 fragment on any target.
- The cache key already mixes the `cc` string, so two toolchain names do not share an
  entry.

Measured on this tree, this machine, with the aarch64 toolchain in an Alpine container
under `qemu-aarch64` 11.1.3 (aarch64 gcc 15.2.0, musl 1.2.6, host gcc 16.2.1):

| Probe | Result |
| --- | --- |
| `hello.bh`, x86_64 glibc and aarch64 musl | both run, stdout byte identical |
| the nine `examples/` programs | 9 of 9 stdout byte identical |
| 30 transcendental results, six inputs of sin, cos, tan, exp, ln | byte identical |
| `boofhead-c` C text, 66,422 lines | 26.66s x86_64, 414s aarch64, a ratio of 15.5x |
| `boofhead-c check` of its own source | 2s aarch64 against the recorded 0.15s |
| `boofhead build --target=aarch64-linux-gnu` | exit 0, x86-64 ELF, flag ignored (pre-X1; now rejected) |
| `boofhead build --emit=asm` with the aarch64 cc | exit 3, ``unknown mnemonic `leave'`` |

The load average was 15.2, so the two timings are not gate records. They are the size
of the cross cost. The aarch64 numbers are qemu emulation, not the target's speed.

## 3. Decision: the target is a label, not a backend

`--target=<arch>-<os>` on `build` only. It names the artifact the user asked for, and
the paired `--cc` must produce it. The compiler reads the first 20 bytes of the output
and compares three fields with this table:

| Target | EI_CLASS | EI_DATA | e_machine |
| --- | --- | --- | --- |
| `x86_64-linux` | 2 | 1 | 62 |
| `aarch64-linux` | 2 | 1 | 183 |
| `riscv64-linux` | 2 | 1 | 243 |

A mismatch is `B0003`, the flag error code, with a message naming the target and the
artifact's machine. The link goes to a temporary path and moves to `-o` only after the
check, so a refused target leaves no executable at the requested path.

Five rules.

- `--emit=asm` takes no target. The backend emits one ISA, so any `--target` with it is
  `B0003` rather than an assembler error.
- `run` and `test` take no target. A foreign binary cannot run here; this is a build
  flag.
- `--target` joins the cache key, which becomes text, `cc`, and target, so a wrapper
  that changes targets cannot serve another one's entry.
- No `--target` means today's behavior. No probe, no new subprocess, no change to the
  1.04s loop or the warm cache.
- An unknown `--name` is `B0003`, because the typo that drops `--target` is the same
  hole. The allowlist is per command, and `--format=json` and the value flags stay.

The OS token is not checked. The ELF header proves width, endianness, and machine. The
OS is the toolchain the user named, and only Linux is gated.

The label earns its place on four measured grounds. It turns the silent success above
into a diagnosis. It gives the supported set a definition a gate can test. It turns the
assembler failure into a message. It separates cache entries that a wrapper or a
renamed `cc` would otherwise share. The alternative, no flag and `--cc` alone, works
today and is what X1 measures, but it gives the user no place to say what they want and
no answer when it fails.

## 4. The gates

| Gate | Claim | Method |
| --- | --- | --- |
| X1 | the label is honest | `tools/targets.py` builds `hello.bh` for every table target and asserts EI_CLASS, EI_DATA, and e_machine; a mismatched pair exits 1 with `B0003`; `--emit=asm --target=...` is `B0003`; targets in one cache directory keep separate entries |
| X2 | the program is the same | `tools/x2.py` builds and runs all corpus cases and the nine examples (187 corpus cases and nine examples at the `gates/X2.txt` record; the current tree holds 220 cases and 12 example files) on aarch64 under qemu, diagnostics by `(code, file, start, end)`, and stdout, stderr, and exit byte exact against x86_64 |
| X3 | the compiler is the same | the committed stage 0 C cross-builds `boofhead-c`; that binary checks its own source and emits C for it byte identical to the x86_64 stage 0 emit |
| X4 | a third target is a table row | `riscv64-linux` lands as a table row plus two target-name messages, 0 emitter/runtime lines, Alpine riscv64 gcc/musl under qemu-riscv64, and all corpus and example programs agree in `tools/x2.py --target=riscv64-linux` (187 corpus cases and nine examples at the `gates/X4.txt` record; the current tree holds 220 cases and 12 example files); `armv7-linux` stays unclaimed |

Sequence. X1 is one flag, one check, one corpus case, and the documents, so it lands
alone and first. X2 follows because it needs a cross runner and it holds a promise the
spec already makes about output. X3 is the real target test and its cost is the 414s
build, so it is a recorded run, not a per-push gate. X4 measured the marginal cost the
study is really about, and riscv64-linux earned the third row without touching the
emitter or runtime.

What X1 must not break. `optdiff.py`, G5, G7, and G8 build without a target, so their
paths stay byte for byte as they are. The flag is additive.

## 5. What it costs

- One compiler change re-records `bootstrap/boofhead-c.c`, G5, and the G8 pairs, because
  the compiler is its own first program. That is the usual price, not a target one.
- Cross acceptance is the C release path. The float example built and ran in 24s under
  qemu, and `tools/x3.py` records the compiler C cross build (623s on this host) in
  `gates/X3.txt`. A real aarch64 machine should land near the host number (a guess), so
  the gate is recorded where the hardware is, never in the loop.
- A third toolchain and qemu (aarch64 and riscv64 Alpine images) enter the recording
  environment. `strict.py` stays a host gate. The cross gcc 15.2 false
  `-Wstringop-overflow` in `boofhead_u64_decimal` is fixed by filling the output from the
  tail, and the X3 build compiles with `-Werror`.
- `SPEC.md` Section 12 names the target C library's libm through `-lm`: one
  implementation per target, with X2 as the cross-target check. Thirty sampled values
  and X2's recorded corpus cases and nine examples agree under qemu, which is evidence and
  not a promise. The runtime ships no transcendental code of its own.

## 6. Rejected and deferred

| Option | Why not |
| --- | --- |
| a second native backend for aarch64 | the 7,148 line asm backend forked and maintained per arch, and its only product is the dev loop, which runs on the host anyway; G7 grows by a target for no loop gain |
| own assembler, linker, runtime, and syscalls per target | that is Go's actual mechanism, and it is a linker, an object format, a syscall layer, and a runtime per target; Boofhead's contract names `cc` as the boundary |
| the runtime rewritten per target | the C runtime is the portability layer, and it builds on every target with a C11 compiler |
| `GOOS` and `GOARCH` environment pairs | a build would depend on state the author did not write, which `DESIGN.md` rejects, and the cache key would gain an invisible input |
| a bundled cross toolchain | a cross toolchain per target, and the user's package manager already owns toolchains |
| one invocation for several targets | Go does not do it; it needs one `-o` and one compiler run per target |
| fat or universal binaries | a Mach-O shape, and Boofhead has one artifact per target |
| Windows and macOS as `--target` rows | they build in CI on their own hosts through the C emitter (MSVC via `win32/cc_win`, clang on macOS), which needs no target row; `--target` stays the three Linux ELF rows the artifact check can prove |
| `-march` or a target-specific ISA flag | the artifact stops running on other machines of the same arch, and the flags would enter the cache key |
| `--emit=wasm` | already unscheduled in `ROADMAP.md`, and it is a runtime and ABI project, not a label |

This target study claims little-endian 64-bit Linux ELF and two libcs. It does not claim 32-bit,
big-endian, no-libc, or a self-contained binary. X4 measured riscv64-linux as the third
row; `armv7-linux` stays unmeasured because a 32-bit target would test `size_t` and C
emitter assumptions and has not earned a row. A static artifact is the C toolchain's business, not this flag's.

## 7. What this changes in the normative documents

| Document | Edit |
| --- | --- |
| `SPEC.md` | Section 14 adds `--target=<arch>-<os>` to `build`; 13.3 says the C emitter's portability path is a paired toolchain with a checked artifact; 12's transcendental row names the target libm from Section 5 |
| `compiler/CONTRACT.md` | the command line, the target table, the ELF check, the cache key with the target, and the asm backend's host-only rule |
| `compiler/DECISIONS.md` | the target is a label on the C path, never a backend selector; `B0003` covers a target the artifact does not match; transcendentals are the target libm |
| `ROADMAP.md` | the X gates, the three gated targets, and the remainder left ungated |

## 8. The decisions

A second target earns a permanent gate only where it is cheap and measurable. X1 and X2
close a silent wrong answer and cost no compiler complexity, so they stay. X3 is the
real compiler test and costs one slow recorded run. X4 grew the table to three rows
with riscv64-linux, leaving armv7-linux unclaimed; its compiler diff was the table row
plus two target-name messages, and the emitter and runtime needed zero lines. The
transcendental rule is the target libm from Section 5. The part that does not earn a
place is Go's toolchain project. Boofhead should match the command shape and the
checked artifact, and let the C compiler own the machine.
