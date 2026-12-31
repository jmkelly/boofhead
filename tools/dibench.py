#!/usr/bin/env python3
"""Indirect capability call overhead against a direct call.

Builds one small benchmark with the C emitter under gcc -O2 and clang -O2, and
with the native backend at --opt=2. Each binary runs one loop per process and
prints its own monotonic nanoseconds; the script runs each mode several times
and reports medians. The function pointer is chosen at runtime through
os.args, so the C compiler cannot fold the indirect call to a constant target.
The direct side may be inlined at -O2; the caveat belongs in the report.

    python3 tools/dibench.py [--runs 7] [--compiler ./boofhead]
"""

from __future__ import annotations

import argparse
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "dibench"
SOURCE = """\
use io;
use os;
use str;
use time;

const n: u64 = 50000000;

fn step_a(x: u64) -> u64 {
  ret x +% 1;
}

fn step_b(x: u64) -> u64 {
  ret x *% 3 +% 1;
}

struct Op {
  f: fn(u64) -> u64
}

fn pick(use_a: bool) -> fn(u64) -> u64 {
  if use_a {
    ret step_a;
  }
  ret step_b;
}

fn run_direct(n: u64) -> u64 {
  let acc: u64 = 1;
  let i: u64 = 0;
  while i < n {
    set acc = step_a(acc);
    set i = i + 1;
  }
  ret acc;
}

fn run_indirect(op: view Op, n: u64) -> u64 {
  let acc: u64 = 1;
  let i: u64 = 0;
  while i < n {
    set acc = op.f(acc);
    set i = i + 1;
  }
  ret acc;
}

fn main() -> i32 {
  let args: Vec[str] = os.args();
  let mode: str = "indirect";
  if args.len > 0 {
    set mode = args[0];
  }
  let op: Op = Op { f: pick(args.len % 2 == 1) };
  let t0: u64 = time.mono();
  let acc: u64 = 0;
  if str.eq(mode, "direct") {
    set acc = run_direct(n);
  } else {
    set acc = run_indirect(op, n);
  }
  let t1: u64 = time.mono();
  call io.print(mode, " ", t1 - t0, " ", acc, "\\n");
  ret 0;
}
"""


def build(compiler: Path, name: str, cc: str, emit: str, opt: str | None) -> Path:
    out = BUILD / f"{name}.bin"
    argv = [str(compiler), "build", str(BUILD / "bench.bh"), "-o", str(out),
            f"--emit={emit}", "--cc", cc]
    if opt is not None:
        argv.append(f"--opt={opt}")
    done = subprocess.run(argv, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"build {name} failed:\n{done.stderr}")
    return out


def measure(binary: Path, mode: str, runs: int) -> tuple[list[int], str]:
    values: list[int] = []
    checksum = ""
    for _ in range(runs):
        done = subprocess.run([str(binary), mode], capture_output=True, text=True)
        if done.returncode != 0:
            raise SystemExit(f"run {binary.name} {mode} failed: {done.stderr}")
        fields = done.stdout.strip().split()
        if len(fields) != 3 or fields[0] != mode:
            raise SystemExit(f"bad output from {binary.name} {mode}: {done.stdout!r}")
        if not checksum:
            checksum = fields[2]
        elif fields[2] != checksum:
            raise SystemExit(f"unstable checksum from {binary.name} {mode}")
        values.append(int(fields[1]))
    return values, checksum


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default=str(ROOT / "boofhead"))
    parser.add_argument("--runs", type=int, default=7)
    opts = parser.parse_args(argv)
    compiler = Path(opts.compiler)
    BUILD.mkdir(parents=True, exist_ok=True)
    (BUILD / "bench.bh").write_text(SOURCE, encoding="utf-8")

    configs = [
        ("c-gcc-O2", "gcc", "c", None),
        ("c-clang-O2", "clang", "c", None),
        ("native-opt2-gcc", "gcc", "asm", "2"),
    ]
    print(f"runs: {opts.runs}, N: 50000000")
    print(f"{'config':18} {'direct_ms':>10} {'indirect_ms':>12} {'ratio':>8}")
    for name, cc, emit, opt in configs:
        binary = build(compiler, name, cc, emit, opt)
        direct, dsum = measure(binary, "direct", opts.runs)
        indirect, isum = measure(binary, "indirect", opts.runs)
        if dsum != isum:
            raise SystemExit(f"checksums differ in {name}: {dsum} vs {isum}")
        dm = statistics.median(direct) / 1_000_000
        im = statistics.median(indirect) / 1_000_000
        print(f"{name:18} {dm:10.3f} {im:12.3f} {im / dm:8.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
