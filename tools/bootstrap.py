#!/usr/bin/env python3
"""Generate `bootstrap/boofhead-c.c`, the stage 0 compiler.

The host was the stage 0 compiler until M4. It is deleted there, so the repository
needs a stage 0 that outlives it: the C that `boofhead-c` emits for its own source,
committed as text. `./boofhead` compiles that file with the system C compiler the first
time it runs, and `tools/g5.py` starts every fixpoint check from it, so a stale
bootstrap fails the corpus instead of compiling an old compiler in silence.

Run from the repository root:

  python3 tools/bootstrap.py           # regenerate from the current compiler
  python3 tools/bootstrap.py --check   # verify the committed text

`--check` emits the C with the compiler that `--compiler` names (default `./boofhead`)
and fails when the committed file differs by one byte. Regenerate after every change
that alters the C the compiler emits for itself.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "bootstrap" / "boofhead-c.c"
SOURCE = "selfhost/main.bh"
BOOFHEAD = ROOT / "boofhead"


class Failure(Exception):
    """A build or tooling failure. Reported, then exit 3."""


def emit(compiler: Path) -> bytes:
    """The C `compiler` emits for its own source, without invoking a C compiler."""
    try:
        done = subprocess.run(
            [str(compiler), "build", SOURCE, "-o", str(ROOT / "build" / "unused")],
            cwd=str(ROOT),
            env={**os.environ, "BOOFHEAD_KEEP_C": "1", "CC": "true"},
            capture_output=True,
            text=True,
            timeout=1800,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {compiler}: {exc}")
    if done.returncode != 0:
        raise Failure(f"{compiler} build {SOURCE} exited {done.returncode}\n"
                      f"{done.stderr.strip()}")
    printed = done.stdout.split()
    if len(printed) != 1:
        raise Failure(f"{compiler} printed {len(printed)} C paths, expected one")
    path = Path(printed[0])
    try:
        return (path if path.is_absolute() else ROOT / path).read_bytes()
    except OSError as exc:
        raise Failure(f"{compiler} printed {printed[0]}, unreadable: {exc}")


def check(target: Path, compiler: Path) -> int:
    expected = emit(compiler)
    on_disk = target.read_bytes() if target.exists() else b""
    if on_disk != expected:
        print(f"{target} differs from a fresh emit: {len(on_disk)} bytes on disk, "
              f"{len(expected)} emitted", file=sys.stderr)
        return 1
    print(f"{target}: current, {len(expected)} bytes, "
          f"{expected.count(b'\n')} lines")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="verify the committed text against a fresh emit")
    parser.add_argument("--compiler", default=str(BOOFHEAD), metavar="PATH",
                        help="compiler to emit with, default ./boofhead")
    opts = parser.parse_args(argv)
    compiler = Path(opts.compiler)
    if not compiler.exists():
        print(f"bootstrap: no compiler at {compiler}", file=sys.stderr)
        return 3
    try:
        if opts.check:
            return check(TARGET, compiler)
        text = emit(compiler)
    except Failure as exc:
        print(f"bootstrap: {exc}", file=sys.stderr)
        return 3
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_bytes(text)
    print(f"wrote {TARGET}: {len(text)} bytes, {text.count(b'\n')} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
