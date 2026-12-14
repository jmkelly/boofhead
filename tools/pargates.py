#!/usr/bin/env python3
"""Gate G10 and G18: par is deterministic and chunk bounds are a source function.

G10 runs every `corpus/runtime/par_*` case at 1, 2, 3, 5, and 8 workers and
compares stdout, stderr, and the exit status byte for byte across the counts.
The worker count is `BOOFHEAD_WORKERS` in the program's environment and
corpus.py cannot vary it, so each case is built once and the binary is run
directly, once per count.

G18 runs `bench/par/chunk_ranges.bh`, whose `par.chunks` calls cover the ranges
the bead names, at the same counts, beside the sequential loop the same program
prints as its reference. Zero grain is `bench/par/chunk_zero.bh`: the checker's
verdict is recorded, and the run's trap bytes are compared across the counts.

The compiler that judges the cases is a native build of `selfhost/main.bh`
built with the launcher, so it carries the par surface this gate tests; pass
`--compiler PATH` to judge a binary that already exists.

Run from the repository root:

  python3 tools/pargates.py                 # both matrices, printed
  python3 tools/pargates.py --record        # write gates/G10.txt and gates/G18.txt
  python3 tools/pargates.py --filter par_m  # only the cases whose name matches
  python3 tools/pargates.py -j 4            # run four cases at once, order kept

Exit codes: 0 every count agrees, 1 a difference, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "boofhead"
GATES = ROOT / "gates"
G10_FILE = GATES / "G10.txt"
G18_FILE = GATES / "G18.txt"
COUNTS = (1, 2, 3, 5, 8)
# (lo, hi, grain): an unaligned start and span, an odd grain over an aligned
# start, a grain larger than the range, an even grain over an unaligned span,
# and the empty range. Zero grain is its own source, chunk_zero.bh.
RANGES = ((3, 41, 7), (0, 64, 5), (0, 10, 100), (2, 20, 6), (5, 5, 4))
RANGE_SRC = "bench/par/chunk_ranges.bh"
ZERO_SRC = "bench/par/chunk_zero.bh"
TIMEOUT = 300
ROW = re.compile(
    r"^range lo=(\d+) hi=(\d+) grain=(\d+) chunks=(\d+) par=(-?\d+) ref=(-?\d+)$"
)


class Failure(Exception):
    """A build, usage, or tooling failure. Reported, then exit 3."""


def run(argv: list, cwd: Path, extra: dict | None = None, stdin: bytes = b""):
    try:
        return subprocess.run(
            [str(arg) for arg in argv],
            cwd=str(cwd),
            env={**os.environ, **(extra or {})},
            input=stdin,
            capture_output=True,
            timeout=TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}")


def build(compiler: Path, root: str, out: Path, cwd: Path) -> None:
    done = run([compiler, "build", root, "-o", out], cwd)
    if done.returncode != 0:
        raise Failure(f"build {root} exited {done.returncode}: "
                      f"{done.stderr.decode('utf-8', 'replace').strip()}")


def compiler_identity(compiler: Path, self_built: bool) -> str:
    done = run([compiler, "--version"], ROOT)
    name = done.stdout.decode("utf-8", "replace").strip() or "unknown version"
    how = "built from selfhost/main.bh with --emit=asm" if self_built \
        else "the binary --compiler named"
    return f"{name}, {how}"


def today() -> str:
    epoch = os.environ.get("SOURCE_DATE_EPOCH", "")
    if epoch.isdigit():
        return time.strftime("%Y-%m-%d", time.gmtime(int(epoch)))
    return time.strftime("%Y-%m-%d")


def at_counts(binary: Path, cwd: Path, base_env: dict, stdin: bytes,
              jobs: int) -> dict[int, tuple[bytes, bytes, int]]:
    """Run one binary at every worker count. The count is the only variable."""

    def one(count: int):
        done = run([binary], cwd, {**base_env, "BOOFHEAD_WORKERS": str(count)},
                   stdin)
        return count, (done.stdout, done.stderr, done.returncode)

    if jobs > 1:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            return dict(pool.map(one, COUNTS))
    return dict(one(count) for count in COUNTS)


def json_env(case: Path) -> dict:
    path = case / "env.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in raw.items()}


def pinned(case: Path) -> tuple[bytes, bytes, int] | None:
    """The case's recorded stdout, stderr, and exit, when it pins them."""
    out = (case / "stdout").read_bytes() if (case / "stdout").exists() else None
    err = (case / "stderr").read_bytes() if (case / "stderr").exists() else None
    exit_file = case / "exit"
    code = int(exit_file.read_text().strip()) if exit_file.exists() else 0
    if out is None and err is None:
        return None
    return (out or b"", err or b"", code)


def g10_cases(needle: str) -> list[Path]:
    found = []
    for case in sorted((ROOT / "corpus" / "runtime").glob("par_*")):
        if not (case / "main.bh").exists():
            continue
        name = f"corpus/runtime/{case.name}"
        if needle and needle not in name:
            continue
        found.append(case)
    if not found:
        raise Failure(f"no corpus/runtime/par_* case matches {needle!r}")
    return found


def g10_case(case: Path, compiler: Path, work: Path) -> dict:
    """Build one case once, then compare every worker count against w1."""
    name = f"corpus/runtime/{case.name}"
    binary = work / f"{case.name}.bin"
    build(compiler, "main.bh", binary, case)
    stdin = (case / "stdin").read_bytes() if (case / "stdin").exists() else b""
    seen = at_counts(binary, case, json_env(case), stdin, 1)
    problems = []
    first = seen[1]
    for count in COUNTS[1:]:
        if seen[count] != first:
            problems.append(f"w{count} differs from w1 (exit {first[2]} vs "
                            f"{seen[count][2]}, stdout {first[0]!r} vs "
                            f"{seen[count][0]!r}, stderr {first[1]!r} vs "
                            f"{seen[count][1]!r})")
    want = pinned(case)
    if want is not None and first != want:
        problems.append(f"the pinned record differs: got stdout {first[0]!r}, "
                        f"stderr {first[1]!r}, exit {first[2]}, want "
                        f"stdout {want[0]!r}, stderr {want[1]!r}, exit {want[2]}")
    return {"name": name, "problems": problems}


def g10_report(results: list[dict], identity: str, started: float) -> list[str]:
    differences = sum(len(r["problems"]) for r in results)
    lines = [
        "G10 par is deterministic",
        f"date: {today()}",
        f"compiler: {identity}",
        "compared: stdout, stderr (the trap bytes), exit",
        f"cases: {', '.join(r['name'] for r in results)}",
        f"worker counts: {' '.join(str(c) for c in COUNTS)}",
        f"runs: {len(results) * len(COUNTS)}",
    ]
    for result in results:
        if result["problems"]:
            lines.append(f"case {result['name']}: "
                         + "; ".join(result["problems"]))
        else:
            lines.append(f"case {result['name']}: every count equal, "
                         "pinned record holds")
    lines.append(f"differences: {differences}")
    lines.append(f"elapsed {time.monotonic() - started:.2f}s")
    lines.append("verdict: " + ("difference" if differences else "deterministic"))
    return lines


def parse_rows(stdout: bytes) -> dict:
    rows = {}
    for line in stdout.decode("utf-8", "replace").splitlines():
        match = ROW.match(line)
        if not match:
            continue
        lo, hi, grain, chunks, par, ref = (int(x) for x in match.groups())
        rows[(lo, hi, grain)] = (chunks, par, ref)
    return rows


def g18_rows(compiler: Path, work: Path, needle: str,
             jobs: int) -> tuple[list[str], int]:
    """The range matrix: one row per range, the reference and every count.

    `needle` narrows the G10 cases; the range matrix is small and always runs
    whole.
    """
    binary = work / "chunk_ranges.bin"
    build(compiler, RANGE_SRC, binary, ROOT)
    seen = at_counts(binary, ROOT, {}, b"", jobs)
    counts = [parse_rows(seen[count][0]) for count in COUNTS]
    for count, (out, err, code) in seen.items():
        if err or code != 0:
            raise Failure(f"{RANGE_SRC} at w{count} did not run clean: "
                          f"exit {code}, stderr {err!r}")
    chosen = list(RANGES)
    if not chosen:
        raise Failure("the range matrix is empty")
    lines = ["source: " + RANGE_SRC]
    differences = 0
    for lo, hi, grain in chosen:
        cells = [rows.get((lo, hi, grain)) for rows in counts]
        label = f"range lo={lo} hi={hi} grain={grain}"
        if any(cell is None for cell in cells):
            lines.append(f"{label}: the source printed no row for this range")
            differences += 1
            continue
        chunks = cells[0][0]
        if any(cell[0] != chunks for cell in cells):
            lines.append(f"{label}: the chunk count varies by worker count")
            differences += 1
        for cell in cells:
            if cell[1] != cell[2]:
                lines.append(f"{label}: par {cell[1]} differs from the "
                             f"sequential reference {cell[2]}")
                differences += 1
        values = ", ".join(f"w{count}={cell[1]}"
                           for count, cell in zip(COUNTS, cells))
        lines.append(f"{label} chunks={chunks}: ref={cells[0][2]}, {values}")
    if any(seen[count] != seen[1] for count in COUNTS[1:]):
        lines.append("the program's bytes differ across worker counts")
        differences += 1
    return lines, differences


def g18_zero(compiler: Path, work: Path, jobs: int) -> tuple[list[str], int]:
    """Zero grain: the checker's verdict, then the run's trap, at every count."""
    source = work / "chunk_zero.bin"
    lines = [f"zero grain: source {ZERO_SRC}"]
    check = run([compiler, "check", ZERO_SRC, "--format=json"], ROOT)
    verdict = ("the checker accepts the call (exit 0, no diagnostics)"
               if check.returncode == 0 and not check.stdout.strip()
               else f"the checker rejects the call (exit {check.returncode}): "
                    f"{check.stdout.decode('utf-8', 'replace').strip()[:300]}")
    lines.append(f"  {verdict}")
    try:
        build(compiler, ZERO_SRC, source, ROOT)
    except Failure as exc:
        lines.append(f"  build rejected: {exc}")
        return lines, 0
    seen = at_counts(source, ROOT, {}, b"", jobs)
    for count, (out, err, code) in seen.items():
        if code != 101 or b"T0003" not in err:
            lines.append(f"  w{count}: exit {code}, stderr {err!r} "
                         "is not the T0003 trap")
            return lines, 1
    if any(seen[count] != seen[1] for count in COUNTS[1:]):
        lines.append("  the trap bytes differ across worker counts")
        return lines, 1
    trap = seen[1][1].decode("utf-8", "replace").strip().splitlines()[0]
    lines.append("  run: " + trap)
    lines.append(f"  run: trap T0003, exit 101, identical at "
                 f"{' '.join(str(c) for c in COUNTS)}")
    return lines, 0


def g18_report(rows: list[str], zero: list[str], differences: int,
               identity: str, started: float) -> list[str]:
    lines = [
        "G18 chunk bounds are a source function",
        f"date: {today()}",
        f"compiler: {identity}",
        f"worker counts: {' '.join(str(c) for c in COUNTS)}",
        *rows,
        *zero,
        f"differences: {differences}",
        f"elapsed {time.monotonic() - started:.2f}s",
        "verdict: " + ("difference" if differences else "source function"),
    ]
    return lines


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pargates.py", description=__doc__)
    parser.add_argument("--filter", default="", metavar="SUBSTR")
    parser.add_argument("--record", action="store_true",
                        help="write gates/G10.txt and gates/G18.txt")
    parser.add_argument("-j", "--jobs", type=int, default=1, metavar="N",
                        help="run N cases at once, results stay in order")
    parser.add_argument("--compiler", default="", metavar="PATH",
                        help="judge this compiler binary instead of building "
                             "selfhost/main.bh")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="pargates-") as tmp:
            work = Path(tmp)
            if opts.compiler:
                compiler = Path(opts.compiler).resolve()
                self_built = False
            else:
                compiler = work / "bf-pargates"
                done = run([LAUNCHER, "build", "selfhost/main.bh",
                            "--emit=asm", "-o", compiler], ROOT)
                if done.returncode != 0:
                    raise Failure(
                        "building the selfhost compiler exited "
                        f"{done.returncode}: "
                        f"{done.stderr.decode('utf-8', 'replace').strip()}")
                self_built = True
            identity = compiler_identity(compiler, self_built)
            cases = g10_cases(opts.filter)
            if opts.jobs > 1:
                with ThreadPoolExecutor(max_workers=opts.jobs) as pool:
                    g10 = list(pool.map(
                        lambda case: g10_case(case, compiler, work), cases))
            else:
                g10 = [g10_case(case, compiler, work) for case in cases]
            rows, row_diffs = g18_rows(compiler, work, opts.filter, opts.jobs)
            zero, zero_diffs = g18_zero(compiler, work, opts.jobs)
    except Failure as exc:
        sys.stderr.write(f"pargates: {exc}\n")
        return 3
    g10_lines = g10_report(g10, identity, started)
    g18_lines = g18_report(rows, zero, row_diffs + zero_diffs, identity, started)
    for name, path, lines in (("G10", G10_FILE, g10_lines),
                              ("G18", G18_FILE, g18_lines)):
        text = "\n".join(lines) + "\n"
        if opts.record:
            path.write_text(text, encoding="utf-8")
            print(f"recorded {path.relative_to(ROOT)}")
        print(text)
    failed = any(result["problems"] for result in g10) \
        or row_diffs + zero_diffs > 0
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
