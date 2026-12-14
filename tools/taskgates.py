#!/usr/bin/env python3
"""Gate G19: the handoff orders memory.

Runs `bench/par/task_handoff.bh`, which performs 10,000 joined handoffs. Each
task writes an affine `Vec[i64]` in its own region and returns it; `task.join`
adopts the task region and copies the result out before the parent reads the
moved storage. The binary is run once at every worker count in the G10/G18
matrix, 1, 2, 3, 5, and 8, and stdout, stderr, and the exit status must agree
byte for byte across all counts and match the pinned record.

The gate records the ordering argument, not just the pass. Spawn publishes the
task function value and argument through `pthread_create`, and join observes
completion through `pthread_join` before adopting `st->region` and copying
`st->result` out. On x86-64 TSO plain stores and loads already order both
handoffs. A weaker target (aarch64) needs the release fence where the task's
writes are published (`boofhead_task_exec` completion / `boofhead_task_spawn`
handoff) and the acquire fence in `boofhead_task_join_one` before it reads
`st->result` and adopts `st->region`.

The compiler that judges the case is a native build of `selfhost/main.bh`
built with the launcher; pass `--compiler PATH` to judge an existing binary.

Run from the repository root:

  python3 tools/taskgates.py            # check and print
  python3 tools/taskgates.py --record   # also write gates/G19.txt

Exit codes: 0 every count agrees, 1 a difference, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from pargates import (  # noqa: E402
    COUNTS,
    Failure,
    build,
    compiler_identity,
    run,
    today,
)

GATES = ROOT / "gates"
G19_FILE = GATES / "G19.txt"
HANDOFFS = 10000
WIDTH = 8
SRC = "bench/par/task_handoff.bh"
EXPECTED_CHECKSUM = sum(
    seed * WIDTH + j for seed in range(HANDOFFS) for j in range(WIDTH)
)
EXPECTED_STDOUT = (
    f"handoffs={HANDOFFS} checksum={EXPECTED_CHECKSUM} mismatches=0\n"
).encode()


def at_counts(binary: Path) -> dict[int, tuple[bytes, bytes, int, float]]:
    seen = {}
    for count in COUNTS:
        started = time.monotonic()
        done = run([binary], ROOT, {"BOOFHEAD_WORKERS": str(count)}, b"")
        seen[count] = (done.stdout, done.stderr, done.returncode,
                       time.monotonic() - started)
    return seen


def report(seen: dict[int, tuple[bytes, bytes, int, float]], identity: str,
           started: float) -> tuple[list[str], int]:
    first = seen[COUNTS[0]]
    differences = 0
    rows = []
    for count in COUNTS:
        out, err, code, seconds = seen[count]
        problems = []
        if (out, err, code) != first[:3]:
            problems.append("differs from w1")
        if (out, err, code) != (EXPECTED_STDOUT, b"", 0):
            problems.append(f"differs from the pinned record (want stdout "
                            f"{EXPECTED_STDOUT!r}, stderr b'', exit 0)")
        if problems:
            differences += len(problems)
            rows.append(f"w{count}: exit {code}, stderr {err!r}, stdout {out!r}"
                        f" -- {'; '.join(problems)} [{seconds:.2f}s]")
        else:
            text = out.decode("utf-8", "replace").strip()
            rows.append(f"w{count}: exit 0, stderr empty, stdout {text}"
                        f" (pinned, equal to every count) [{seconds:.2f}s]")
    lines = [
        "G19 the handoff orders memory",
        f"date: {today()}",
        f"compiler: {identity}",
        f"source: {SRC}",
        f"handoffs per run: {HANDOFFS}",
        f"worker counts: {' '.join(str(c) for c in COUNTS)}",
        f"joined handoffs across the matrix: {HANDOFFS * len(COUNTS)}",
        "handoff: the task writes an affine Vec[i64] in its own region and "
        "returns it; the join adopts that region and copies the result out "
        "before the parent reads the moved storage",
        "compared: stdout, stderr, exit at every worker count, pinned to the "
        f"sequential reference {EXPECTED_STDOUT.decode().strip()!r}",
        *rows,
        f"differences: {differences}",
        "ordering: spawn copies the function value and argument before "
        "pthread_create, and join waits at pthread_join before adopting the "
        "task region and copying st->result out; those are the only two "
        "handoffs in the language",
        "tso: on x86-64 TSO stores are not reordered with earlier stores and "
        "loads are not reordered with earlier loads (only a store followed by "
        "a load may pass), so a plain store publishing the handoff and a plain "
        "load observing it order the task's writes before the parent's reads; "
        "no fence is emitted on this target and pthread_create/pthread_join "
        "already supply the release/acquire edges here",
        "weaker target: aarch64 permits store-store and load-load reordering "
        "without release/acquire; the release fence goes where the task's "
        "writes are published (boofhead_task_exec completion / "
        "boofhead_task_spawn handoff) and the acquire fence goes in "
        "boofhead_task_join_one before it reads st->result and adopts "
        "st->region, as the comment in the gate source names",
        f"elapsed {time.monotonic() - started:.2f}s",
        "verdict: " + ("difference" if differences else "ordered"),
    ]
    return lines, differences


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="taskgates.py", description=__doc__)
    parser.add_argument("--record", action="store_true",
                        help="write gates/G19.txt")
    parser.add_argument("--compiler", default="", metavar="PATH",
                        help="judge this compiler binary instead of building "
                             "selfhost/main.bh")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="taskgates-") as tmp:
            work = Path(tmp)
            if opts.compiler:
                compiler = Path(opts.compiler).resolve()
                self_built = False
            else:
                compiler = work / "bf-taskgates"
                done = run([ROOT / "boofhead", "build", "selfhost/main.bh",
                            "--emit=asm", "-o", compiler], ROOT)
                if done.returncode != 0:
                    raise Failure(
                        "building the selfhost compiler exited "
                        f"{done.returncode}: "
                        f"{done.stderr.decode('utf-8', 'replace').strip()}")
                self_built = True
            identity = compiler_identity(compiler, self_built)
            binary = work / "task_handoff.bin"
            build(compiler, SRC, binary, ROOT)
            seen = at_counts(binary)
    except Failure as exc:
        sys.stderr.write(f"taskgates: {exc}\n")
        return 3
    lines, differences = report(seen, identity, started)
    text = "\n".join(lines) + "\n"
    if opts.record:
        G19_FILE.write_text(text, encoding="utf-8")
        print(f"recorded {G19_FILE.relative_to(ROOT)}")
    print(text, end="")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
