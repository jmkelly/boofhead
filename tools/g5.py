#!/usr/bin/env python3
"""Gate G5. The Boofhead compiler rebuilds itself.

Stage 0 is the committed C at `bootstrap/boofhead-c.c` built by the system C compiler.
Stage 1 is stage 0 building `selfhost/main.bh`. Stage 2 is stage 1 building it, and
stage 3 is stage 2 building it. Stages 2 and 3 must be byte identical, and every
stage must emit the same C for the compiler's own source. The corpus runs through
stage 0, 2 and 3, and the examples, `fmt` and `grammar` through stage 3.

A binary is only compared where the input path is the same, because the C compiler
embeds the path of the file it compiles. Stage 0 compiles `bootstrap/boofhead-c.c` while
stages 1 to 3 compile a content-hashed `/tmp` file, so stage 0's binary can never
match stage 1's. The same rule is why stage 1's binary matches stage 2's: both inputs
carry the same hash. `compiler/DECISIONS.md` records it.

While the Python host is still in the tree, every parity check also runs against it,
which is what proves `fmt` and `grammar` match the host byte for byte.

Run from the repository root:

  python3 tools/g5.py --record      # run every check and write gates/G5.txt
  python3 tools/g5.py               # same checks, no record
  python3 tools/g5.py --self-test   # prove each comparator can report a difference

Exit codes: 0 fixpoint, 1 a difference, 3 a build or tooling failure.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
BUILD = ROOT / "build"
GATE = ROOT / "gates" / "G5.txt"
LAUNCHER = ROOT / "boofhead"
BOOTSTRAP = ROOT / "bootstrap" / "boofhead-c.c"
HOST_PACKAGE = ROOT / "compiler" / "boofhead"
ROOT_SOURCE = "selfhost/main.bh"
TIMEOUT = 1800

sys.path.insert(0, str(TOOLS))

CC_FLAGS = ["-std=gnu11", "-O2", "-fno-strict-aliasing", "-lm"]
CORPUS_GLOB = "corpus/*/*/main.bh"


class Failure(Exception):
    """A build, usage, or tooling failure. Reported, then exit 3."""


class Difference(Exception):
    """A check that ran and disagreed. Reported, then exit 1."""


def run(argv: list[str], cwd: Path = ROOT, extra: dict | None = None):
    try:
        return subprocess.run(
            [str(arg) for arg in argv],
            cwd=str(cwd),
            env={**os.environ, **(extra or {})},
            capture_output=True,
            timeout=TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}")


def text_of(data: bytes) -> str:
    """Decode a child's output. A diagnostic excerpt can carry a raw source byte."""
    return data.decode("utf-8", "replace")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def same(label: str, left: bytes | str, right: bytes | str) -> None:
    if left != right:
        raise Difference(
            f"{label}: {len(left)} bytes on the left, {len(right)} on the right"
        )


def examples_table() -> dict[str, tuple[str, int]]:
    """The examples with their recorded output, owned by tools/examples.py."""
    from examples import EXAMPLES

    return EXAMPLES


# ------------------------------------------------------------------ the stages


def stage_zero(lines: list[str]) -> Path:
    """Compile the committed bootstrap C with the system C compiler."""
    if not BOOTSTRAP.exists():
        raise Failure(f"no {BOOTSTRAP.relative_to(ROOT)}; run tools/bootstrap.py")
    out = BUILD / "boofhead-c.s0"
    out.parent.mkdir(parents=True, exist_ok=True)
    cc = os.environ.get("CC", "cc").split()
    started = time.monotonic()
    done = run([*cc, *CC_FLAGS, "-o", str(out), str(BOOTSTRAP)])
    seconds = time.monotonic() - started
    if done.returncode != 0:
        raise Failure(
            f"{' '.join(cc)} rejected the bootstrap C\n{text_of(done.stderr).strip()}"
        )
    lines.append(f"stage 0 bootstrap: {seconds:.2f}s {sha256(out)[:16]} {out.name}")
    return out


def build(compiler: Path, out: Path, stage: str, lines: list[str]) -> Path:
    """Build the compiler with `compiler` and record the time and hash."""
    out.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    done = run([compiler, "build", ROOT_SOURCE, "-o", out])
    seconds = time.monotonic() - started
    if done.returncode != 0:
        raise Failure(
            f"{compiler} build {ROOT_SOURCE} exited {done.returncode}\n"
            f"{text_of(done.stderr).strip()}"
        )
    if not out.exists():
        raise Failure(f"{compiler} build {ROOT_SOURCE} wrote no {out}")
    lines.append(f"stage {stage}: {seconds:.2f}s {sha256(out)[:16]} {out.name}")
    return out


def emit_c(compiler: Path) -> bytes:
    """The C `compiler` emits for its own source, without invoking a C compiler."""
    done = run(
        [compiler, "build", ROOT_SOURCE, "-o", BUILD / "unused"],
        extra={"BOOFHEAD_KEEP_C": "1", "CC": "true"},
    )
    if done.returncode != 0:
        raise Failure(f"{compiler} build {ROOT_SOURCE} exited {done.returncode}")
    printed = text_of(done.stdout).split()
    if len(printed) != 1:
        raise Failure(f"{compiler} printed {len(printed)} C paths, expected one")
    path = Path(printed[0])
    try:
        return (path if path.is_absolute() else ROOT / path).read_bytes()
    except OSError as exc:
        raise Failure(f"{compiler} printed {printed[0]}, unreadable: {exc}")


def corpus(compiler: Path) -> str:
    """The corpus summary line. A failure raises with the runner's output."""
    done = run([sys.executable, TOOLS / "corpus.py", "--boofhead", compiler])
    stdout = text_of(done.stdout)
    line = next((text for text in stdout.splitlines() if text.startswith("corpus: ")), "")
    if done.returncode != 0 or not line:
        raise Difference(
            f"corpus through {compiler.name} exited {done.returncode}\n"
            f"{stdout.strip()}\n{text_of(done.stderr).strip()}"
        )
    return line


def corpus_counts(line: str) -> tuple[int, int]:
    """(passed, failed) from a corpus summary line."""
    found = re.search(r"(\d+) passed, (\d+) failed", line)
    if found is None:
        raise Difference(f"no pass and fail counts in {line!r}")
    return int(found.group(1)), int(found.group(2))


def examples(compiler: Path) -> str:
    """Build and run every example, comparing recorded stdout and exit."""
    table = examples_table()
    for name, (want_out, want_code) in table.items():
        path = f"examples/{name}"
        ran = run([compiler, "run", path])
        got = text_of(ran.stdout)
        if ran.returncode != want_code or got != want_out:
            raise Difference(
                f"{path} through {compiler.name}: exit {ran.returncode}, "
                f"stdout {got!r}, want exit {want_code}, {want_out!r}"
            )
    return f"examples: {len(table)} of {len(table)} match their recorded output"


# ------------------------------------------------------------------ parity


def sources() -> list[str]:
    found = sorted(str(path.relative_to(ROOT)) for path in ROOT.glob("examples/*.bh"))
    found += sorted(str(path.relative_to(ROOT)) for path in ROOT.glob(CORPUS_GLOB))
    found += sorted(str(path.relative_to(ROOT)) for path in ROOT.glob("selfhost/*.bh"))
    if not found:
        raise Failure("no Boofhead sources found to compare")
    return found


def fmt_parity(left_compiler: Path, right_compiler: Path, label: str) -> str:
    """Canonical text and --check verdicts for every source, both compilers."""
    every = sources()
    for path in every:
        left = run([left_compiler, "fmt", path])
        right = run([right_compiler, "fmt", path])
        if left.returncode != right.returncode:
            raise Difference(
                f"fmt {path}: {label} exit {left.returncode}, "
                f"{right_compiler.name} exit {right.returncode}"
            )
        same(f"fmt {path}", left.stdout, right.stdout)
        left = run([left_compiler, "fmt", "--check", path])
        right = run([right_compiler, "fmt", "--check", path])
        if left.returncode != right.returncode:
            raise Difference(
                f"fmt --check {path}: {label} exit {left.returncode}, "
                f"{right_compiler.name} exit {right.returncode}"
            )
    return (f"fmt parity against {label}: {len(every)} files, canonical text and "
            "--check verdicts agree")


def grammar_parity(left_compiler: Path, right_compiler: Path, label: str) -> str:
    left = run([left_compiler, "grammar"])
    right = run([right_compiler, "grammar"])
    if left.returncode != right.returncode:
        raise Difference(
            f"grammar: {label} exit {left.returncode}, "
            f"{right_compiler.name} exit {right.returncode}"
        )
    same("grammar", left.stdout, right.stdout)
    return f"grammar parity against {label}: {len(left.stdout)} bytes agree"


# ------------------------------------------------------------------ gate


def checks(lines: list[str]) -> list[str]:
    """Run every G5 check, appending report lines as it goes, or raise."""
    host = LAUNCHER if HOST_PACKAGE.exists() else None
    lines.append(f"host: {'present at ' + str(LAUNCHER.relative_to(ROOT)) if host else 'absent'}")

    s0 = stage_zero(lines)
    s1 = build(s0, BUILD / "boofhead-c.s1", "1", lines)
    s2 = build(s1, BUILD / "boofhead-c.s2", "2", lines)
    s3 = build(s2, BUILD / "boofhead-c.s3", "3", lines)

    first, second, third = sha256(s1), sha256(s2), sha256(s3)
    same("stage 2 and stage 3 binaries", second, third)
    lines.append("fixpoint: stage 2 and stage 3 are byte identical")

    emitted = emit_c(s0)
    same("emitted C, stage 0 and stage 1", emitted, emit_c(s1))
    same("emitted C, stage 1 and stage 2", emitted, emit_c(s2))
    c_lines = emitted.count(b"\n")
    lines.append(f"emit: {c_lines} C lines identical from stages 0, 1 and 2")

    for stage, compiler in (("0", s0), ("2", s2), ("3", s3)):
        line = corpus(compiler)
        _passed, failed = corpus_counts(line)
        if failed:
            raise Difference(f"corpus through stage {stage}: {line}")
        lines.append(f"corpus stage {stage}: {line}")
    lines.append(examples(s3))

    if host is not None:
        lines.append(fmt_parity(host, s3, "the host"))
        lines.append(grammar_parity(host, s3, "the host"))
    lines.append(fmt_parity(s0, s3, "stage 0"))
    lines.append(grammar_parity(s0, s3, "stage 0"))

    launcher = run([LAUNCHER, "check", "examples/hello.bh"])
    if launcher.returncode != 0:
        raise Difference(f"./boofhead check examples/hello.bh exited {launcher.returncode}")
    lines.append("launcher: ./boofhead checks examples/hello.bh")
    return lines


def report(lines: list[str], verdict: str) -> str:
    return "\n".join(["G5 fixpoint", *lines, f"verdict: {verdict}"]) + "\n"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="g5.py", description=__doc__)
    parser.add_argument("--record", action="store_true", help="write gates/G5.txt")
    parser.add_argument("--self-test", action="store_true", help="prove the checks can fail")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3

    if opts.self_test:
        return self_test()
    lines: list[str] = []
    try:
        checks(lines)
    except Difference as exc:
        text = report([*lines, f"failed: {exc}"], "difference")
        print(text)
        if opts.record:
            GATE.write_text(text, encoding="utf-8")
        return 1
    except Failure as exc:
        sys.stderr.write(f"g5: {exc}\n")
        return 3
    text = report(lines, "fixpoint")
    if opts.record:
        GATE.write_text(text, encoding="utf-8")
        print(f"recorded {GATE.relative_to(ROOT)}")
    print(text)
    return 0


def self_test() -> int:
    """Each check reports a difference when given one, then the run is clean."""
    failures = 0

    def expect(label: str, fn, wanted: type) -> None:
        nonlocal failures
        try:
            fn()
        except wanted:
            return
        except Exception as exc:  # noqa: BLE001  a wrong exception is a failure
            failures += 1
            print(f"self-test: {label} raised {type(exc).__name__}, not {wanted.__name__}")
            return
        failures += 1
        print(f"self-test: {label} did not raise {wanted.__name__}")

    expect("binary compare", lambda: same("x", b"a", b"b"), Difference)
    expect("emit compare", lambda: same("x", b"a\nb\n", b"a\nc\n"), Difference)
    same("binary equal", b"a", b"a")
    same("emit equal", b"a\nb\n", b"a\nb\n")

    clean = corpus_counts("corpus: 96 cases, 96 passed, 0 failed in 9.1s (j=8)")
    if clean != (96, 0):
        failures += 1
        print(f"self-test: corpus counts {clean}, want (96, 0)")
    dirty = corpus_counts("corpus: 96 cases, 95 passed, 1 failed in 9.1s (j=8)")
    if dirty != (95, 1):
        failures += 1
        print(f"self-test: corpus counts {dirty}, want (95, 1)")
    expect("corpus failure",
           lambda: corpus_counts("corpus: 96 cases in 9.1s (j=8)"), Difference)
    print("self-test: ok" if failures == 0 else f"self-test: FAILED ({failures})")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
