#!/usr/bin/env python3
"""Gate G5. The Cairn compiler rebuilds itself.

Stage 1 is the host building `selfhost/main.crn`. Stage 2 is stage 1 building it.
Stage 3 is stage 2 building it. Stages 2 and 3 must be byte identical, and every
surface the compiler owns must agree across the stages: emitted C, the corpus, the
eight examples, `fmt`, and `grammar`.

Stage 1 is not compared as a binary. The C compiler embeds the path of the file it
compiles, the host names that temporary C file differently from `cairn-c`, so the
same C at two paths produces two binaries. The gate compares stages 1 and 2 on the C
they emit, which is the property the fixpoint needs. `compiler/DECISIONS.md` records
that.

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
HOST = ROOT / "cairn"
ROOT_SOURCE = "selfhost/main.crn"
TIMEOUT = 1800

sys.path.insert(0, str(TOOLS))
import gate2  # noqa: E402  the eight examples and their recorded output

CORPUS_GLOB = "corpus/*/*/main.crn"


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
            text=True,
            timeout=TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}")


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


# ------------------------------------------------------------------ the stages


def build(compiler: Path, out: Path) -> float:
    """Build the compiler and return the wall seconds it took."""
    out.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    done = run([compiler, "build", ROOT_SOURCE, "-o", out])
    seconds = time.monotonic() - started
    if done.returncode != 0:
        raise Failure(
            f"{compiler} build {ROOT_SOURCE} exited {done.returncode}\n"
            f"{done.stderr.strip()}"
        )
    if not out.exists():
        raise Failure(f"{compiler} build {ROOT_SOURCE} wrote no {out}")
    return seconds


def emit_c(compiler: Path) -> bytes:
    """The C `compiler` emits for its own source, without invoking a C compiler."""
    done = run(
        [compiler, "build", ROOT_SOURCE, "-o", BUILD / "unused"],
        extra={"CAIRN_KEEP_C": "1", "CC": "true"},
    )
    if done.returncode != 0:
        raise Failure(f"{compiler} build {ROOT_SOURCE} exited {done.returncode}")
    printed = done.stdout.split()
    if len(printed) != 1:
        raise Failure(f"{compiler} printed {len(printed)} C paths, expected one")
    path = Path(printed[0])
    try:
        return (path if path.is_absolute() else ROOT / path).read_bytes()
    except OSError as exc:
        raise Failure(f"{compiler} printed {printed[0]}, unreadable: {exc}")


def corpus(compiler: Path) -> str:
    """The corpus summary line, or a Failure when a case fails."""
    done = run([sys.executable, TOOLS / "corpus.py", "--cairn", compiler])
    line = next(
        (text for text in done.stdout.splitlines() if text.startswith("corpus: ")),
        "",
    )
    if done.returncode != 0 or not line:
        raise Difference(
            f"corpus through {compiler.name} exited {done.returncode}\n"
            f"{done.stdout.strip()}\n{done.stderr.strip()}"
        )
    return line


def corpus_counts(line: str) -> tuple[int, int]:
    """(passed, failed) from a corpus summary line."""
    found = re.search(r"(\d+) passed, (\d+) failed", line)
    if found is None:
        raise Difference(f"no pass and fail counts in {line!r}")
    return int(found.group(1)), int(found.group(2))


def examples(compiler: Path) -> str:
    """Build and run the eight examples, comparing recorded stdout and exit."""
    good = 0
    for name, (want_out, want_code) in gate2.EXAMPLES.items():
        path = f"examples/{name}"
        ran = run([compiler, "run", path])
        if ran.returncode != want_code or ran.stdout != want_out:
            raise Difference(
                f"{path} through {compiler.name}: exit {ran.returncode}, "
                f"stdout {ran.stdout!r}, want exit {want_code}, {want_out!r}"
            )
        good += 1
    return f"examples: {good} of {len(gate2.EXAMPLES)} match their recorded output"


# ------------------------------------------------------------------ parity


def sources() -> list[str]:
    found = sorted(str(path.relative_to(ROOT)) for path in ROOT.glob("examples/*.crn"))
    found += sorted(str(path.relative_to(ROOT)) for path in ROOT.glob(CORPUS_GLOB))
    found += sorted(str(path.relative_to(ROOT)) for path in ROOT.glob("selfhost/*.crn"))
    if not found:
        raise Failure("no Cairn sources found to compare")
    return found


def fmt_parity(host: Path, other: Path) -> str:
    """The canonical text for every source, byte for byte, and the --check verdicts."""
    every = sources()
    for path in every:
        left = run([host, "fmt", path])
        right = run([other, "fmt", path])
        if left.returncode != right.returncode:
            raise Difference(
                f"fmt {path}: host exit {left.returncode}, "
                f"{other.name} exit {right.returncode}"
            )
        same(f"fmt {path}", left.stdout, right.stdout)
        left = run([host, "fmt", "--check", path])
        right = run([other, "fmt", "--check", path])
        if left.returncode != right.returncode:
            raise Difference(
                f"fmt --check {path}: host exit {left.returncode}, "
                f"{other.name} exit {right.returncode}"
            )
    return f"fmt parity: {len(every)} files, canonical text and --check verdicts agree"


def grammar_parity(host: Path, other: Path) -> str:
    left = run([host, "grammar"])
    right = run([other, "grammar"])
    if left.returncode != right.returncode:
        raise Difference(f"grammar: host exit {left.returncode}, {other.name} exit {right.returncode}")
    same("grammar", left.stdout, right.stdout)
    return f"grammar parity: {len(left.stdout)} bytes agree"


# ------------------------------------------------------------------ gate


def checks(host: Path, lines: list[str]) -> list[str]:
    """Run every G5 check, appending report lines as it goes, or raise."""
    stage1 = BUILD / "cairn-c.s1"
    stage2 = BUILD / "cairn-c.s2"
    stage3 = BUILD / "cairn-c.s3"

    for label, compiler, out in (
        ("1 host builds", host, stage1),
        ("2 stage 1 builds", stage1, stage2),
        ("3 stage 2 builds", stage2, stage3),
    ):
        seconds = build(compiler, out)
        lines.append(
            f"stage {label}: {seconds:.2f}s {sha256(out)[:16]} {out.name}"
        )

    first, second, third = sha256(stage1), sha256(stage2), sha256(stage3)
    same("stage 2 and stage 3 binaries", second, third)
    lines.append("fixpoint: stage 2 and stage 3 are byte identical")
    if first == second:
        lines.append("stage 1: matches stage 2")
    else:
        lines.append(
            "stage 1: differs from stage 2 in the binary only; the C compiler "
            "embeds its input path and the host names that path differently"
        )

    emitted = emit_c(stage1)
    same("emitted C, stage 1 and stage 2", emitted, emit_c(stage2))
    c_lines = emitted.count(b"\n")
    lines.append(f"emit: {c_lines} C lines identical from stages 1 and 2")

    for stage, compiler in (("1", stage1), ("2", stage2), ("3", stage3)):
        line = corpus(compiler)
        _passed, failed = corpus_counts(line)
        if failed:
            raise Difference(f"corpus through stage {stage}: {line}")
        lines.append(f"corpus stage {stage}: {line}")
    lines.append(examples(stage3))

    if host.exists():
        lines.append(fmt_parity(host, stage3))
        lines.append(grammar_parity(host, stage3))
        lines.append("host: present, parity checks ran")
    else:
        lines.append("host: absent, fmt and grammar parity checks skipped")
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
    if not HOST.exists():
        sys.stderr.write("g5: no ./cairn to start from; M4 deletes it after G5\n")
        return 3
    lines: list[str] = []
    try:
        lines = checks(HOST, lines)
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
