#!/usr/bin/env python3
"""Gate G16: the stack guard is per task.

Builds `corpus/traps/task_stack/main.bh`, where a task recurses past the task
stack limit, and runs the same binary once at every worker count in the G10/G18
matrix: 1, 2, 3, 5, and 8. Each run must exit 101 and match the case's pinned
stdout, stderr, and trap span byte for byte, leaving no torn output. The case
is judged on the C backend and on the native backend at opt 0, 1, and 2.

The task guard is a 64-call budget plus a 16 KiB stack-bound check held in
thread-local slots, installed on task entry and restored on exit. At one worker
the task runs inline on the calling thread; at two and above it runs on its own
pthread. The gate checks both paths produce the pinned T0005 record.

The compiler that judges the case is a native build of `selfhost/main.bh`
built with the launcher; pass `--compiler PATH` to judge an existing binary.

Run from the repository root:

  python3 tools/g16.py            # check and print
  python3 tools/g16.py --record   # also write gates/G16.txt

Exit codes: 0 every count agrees, 1 a difference, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from pargates import (  # noqa: E402
    COUNTS,
    Failure,
    compiler_identity,
    run,
    today,
)

GATES = ROOT / "gates"
G16_FILE = GATES / "G16.txt"
CASE = ROOT / "corpus" / "traps" / "task_stack"
SRC = "corpus/traps/task_stack/main.bh"
VARIANTS = (
    ("c", ("--emit=c",)),
    ("native opt 0", ("--emit=asm", "--opt=0")),
    ("native opt 1", ("--emit=asm", "--opt=1")),
    ("native opt 2", ("--emit=asm", "--opt=2")),
)
TRAP_CODE = "T0005"
TRAP = re.compile(
    r"^trap: (T\d+) .*? at (\S+):(\d+):(\d+)(?:\s|$)", re.MULTILINE
)


def load_pinned(case: Path) -> tuple[bytes, bytes, int]:
    try:
        out = (case / "stdout").read_bytes()
        err = (case / "stderr").read_bytes()
        code = int((case / "exit").read_text(encoding="utf-8").strip())
    except (OSError, ValueError) as exc:
        raise Failure(f"cannot read the pinned record in {case}: {exc}")
    return out, err, code


def trap_span(stderr: bytes) -> tuple[str, str] | None:
    match = TRAP.search(stderr.decode("utf-8", "replace"))
    if not match:
        return None
    code, file, line, col = match.groups()
    return code, f"{file}:{line}:{col}"


def build_variant(compiler: Path, flags: tuple[str, ...], out: Path) -> None:
    done = run([compiler, "build", "main.bh", *flags, "-o", out], CASE)
    if done.returncode != 0:
        raise Failure(
            f"build main.bh {' '.join(flags)} exited {done.returncode}: "
            f"{done.stderr.decode('utf-8', 'replace').strip()}"
        )


def run_matrix(binary: Path) -> list[tuple[int, bytes, bytes, int, float]]:
    rows = []
    for count in COUNTS:
        started = time.monotonic()
        done = run([binary], CASE, {"BOOFHEAD_WORKERS": str(count)}, b"")
        rows.append((count, done.stdout, done.stderr, done.returncode,
                     time.monotonic() - started))
    return rows


def row_report(count: int, out: bytes, err: bytes, code: int,
               seconds: float, pinned: tuple[bytes, bytes, int],
               expected_span: tuple[str, str]) -> tuple[str, int]:
    want_out, want_err, want_code = pinned
    got_span = trap_span(err)
    problems = []
    if code != want_code:
        problems.append(f"exit {code}, pinned {want_code}")
    if out != want_out:
        kind = "torn or differing stdout"
        problems.append(
            f"{kind}: got {len(out)} bytes {out!r}, pinned "
            f"{len(want_out)} bytes {want_out!r}"
        )
    if err != want_err:
        problems.append(
            f"stderr differs: got {len(err)} bytes {err!r}, pinned "
            f"{len(want_err)} bytes {want_err!r}"
        )
    if got_span != expected_span:
        problems.append(f"span {got_span!r}, pinned {expected_span!r}")
    if problems:
        return (f"  w{count}: " + "; ".join(problems) +
                f" [{seconds:.2f}s]", len(problems))
    span_code, span = expected_span
    return (
        f"  w{count}: exit {code} equal; stdout {len(out)}/{len(want_out)} "
        f"bytes equal (no torn output); stderr {len(err)}/{len(want_err)} "
        f"bytes equal; span {span} {span_code} equal [{seconds:.2f}s]",
        0,
    )


def report(seen: list[tuple[str, list[tuple[int, bytes, bytes, int, float]]]],
           compiler: str, pinned: tuple[bytes, bytes, int],
           expected_span: tuple[str, str], started: float) -> tuple[list[str],
                                                                     int]:
    want_out, want_err, want_code = pinned
    span_code, span = expected_span
    lines = [
        "G16 the stack guard is per task",
        f"date: {today()}",
        f"compiler: {compiler}",
        f"source: {SRC}",
        "pin: corpus/traps/task_stack/{stdout,stderr,exit}",
        f"worker counts: {' '.join(str(c) for c in COUNTS)}",
        "backends: " + ", ".join(
            f"{label} ({' '.join(flags)})" for label, flags in VARIANTS
        ),
        f"runs: {sum(len(rows) for _, rows in seen)} "
        f"({len(VARIANTS)} backends x {len(COUNTS)} counts)",
        f"pinned: exit {want_code}, stdout {len(want_out)} bytes, "
        f"stderr {len(want_err)} bytes, {span_code} at {span}",
        "guard: task limit is 64 calls plus a 16 KiB stack-bound check in "
        "thread-local slots, installed on task entry and restored on exit; "
        "the process limit is 4000 calls",
        "method: build the recursive-task trap once per backend, then run the "
        "same binary once per worker count with BOOFHEAD_WORKERS; at 1 the "
        "task runs inline, at 2, 3, 5, and 8 it runs on a pthread",
    ]
    differences = 0
    for label, rows in seen:
        lines.append(f"{label}:")
        for count, out, err, code, seconds in rows:
            row, count_diff = row_report(
                count, out, err, code, seconds, pinned, expected_span
            )
            lines.append(row)
            differences += count_diff
    lines += [
        f"differences: {differences}",
        f"elapsed {time.monotonic() - started:.2f}s",
        "verdict: " + ("difference" if differences else "per-task"),
    ]
    return lines, differences


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="g16.py", description=__doc__)
    parser.add_argument("--record", action="store_true",
                        help="write gates/G16.txt")
    parser.add_argument("--compiler", default="", metavar="PATH",
                        help="judge this compiler binary instead of building "
                             "selfhost/main.bh")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3
    started = time.monotonic()
    try:
        pinned = load_pinned(CASE)
        expected_span = trap_span(pinned[1])
        if expected_span is None or expected_span[0] != TRAP_CODE:
            raise Failure(
                f"the pinned stderr in {CASE} has no {TRAP_CODE} trap line"
            )
        with tempfile.TemporaryDirectory(prefix="g16-") as tmp:
            work = Path(tmp)
            if opts.compiler:
                compiler = Path(opts.compiler).resolve()
                self_built = False
            else:
                compiler = work / "bf-g16"
                done = run([ROOT / "boofhead", "build", "selfhost/main.bh",
                            "--emit=asm", "-o", compiler], ROOT)
                if done.returncode != 0:
                    raise Failure(
                        "building the selfhost compiler exited "
                        f"{done.returncode}: "
                        f"{done.stderr.decode('utf-8', 'replace').strip()}"
                    )
                self_built = True
            identity = compiler_identity(compiler, self_built)
            seen = []
            for index, (label, flags) in enumerate(VARIANTS):
                binary = work / f"task_stack_{index}.bin"
                build_variant(compiler, flags, binary)
                seen.append((label, run_matrix(binary)))
    except Failure as exc:
        sys.stderr.write(f"g16: {exc}\n")
        return 3
    lines, differences = report(seen, identity, pinned, expected_span, started)
    text = "\n".join(lines) + "\n"
    if opts.record:
        G16_FILE.write_text(text, encoding="utf-8")
        print(f"recorded {G16_FILE.relative_to(ROOT)}")
    print(text, end="")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
