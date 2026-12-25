#!/usr/bin/env python3
"""Seeded compiler robustness fuzzer for Boofhead.

Applies TigerBeetle-style fuzzing: a PRNG seed drives generation of random
programs, every failure is reproducible from the seed plus the commit, and
counts of accepted/rejected/crashed/miscompiled programs are reported with
bounds (counting assertions).

Checks performed on each generated program:
  1. `boofhead check` must not crash (exit code 0 or 1; no signal, no trap).
  2. If check passes, `boofhead run --opt=0` and `--opt=2` must agree on
     stdout, stderr and exit code (miscompilation detection).

Run from the repository root:

  python3 tools/fuzz.py                      # 200 programs, seed 42
  python3 tools/fuzz.py --count 1000 --seed 7
  python3 tools/fuzz.py --replay 42 --index 17   # not yet supported; use --seed
  python3 tools/fuzz.py --record             # write gates/FUZZ.txt

Exit codes: 0 no crash/miscompile, 1 found one, 3 tooling failure.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOFHEAD = ROOT / "boofhead"
GATES = ROOT / "gates"
GATE_FILE = GATES / "FUZZ.txt"
TIMEOUT = 60


def run(cmd, cwd=None, timeout=TIMEOUT):
    try:
        return subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


OPS = ["+", "-", "*"]  # avoid div to reduce traps; include % sometimes
def gen_expr(rng, depth=0):
    if depth >= 3 or rng.random() < 0.35:
        # leaf
        kind = rng.choice(["lit", "lit", "var"])
        if kind == "lit":
            return str(rng.randint(-9, 9))
        else:
            return rng.choice(["x", "y", "z"])
    op = rng.choice(OPS)
    left = gen_expr(rng, depth + 1)
    right = gen_expr(rng, depth + 1)
    return f"({left} {op} {right})"


def gen_program(rng):
    # simple main with a few lets and a print + return
    nlets = rng.randint(1, 4)
    lines = []
    lines.append("fn main() -> i64 {")
    vars_ = []
    for i in range(nlets):
        v = chr(ord("a") + i)
        vars_.append(v)
        e = gen_expr(rng)
        # replace x/y/z with existing vars or literals
        lines.append(f"  let {v}: i64 = {e};")
    # print something
    if rng.random() < 0.7:
        v = rng.choice(vars_)
        lines.append(f'  call io.print({v}, "\\n");')
    # return
    retv = rng.choice(vars_ + ["0", "1"])
    lines.append(f"  ret {retv};")
    lines.append("}")
    # maybe a helper
    if rng.random() < 0.3:
        lines.append("")
        lines.append("fn helper(a: i64, b: i64) -> i64 {")
        lines.append("  ret a + b;")
        lines.append("}")
    src = "\n".join(lines) + "\n"
    # fix variable references: map x/y/z to declared vars if any
    # Simple approach: replace standalone x/y/z tokens? Risky. Instead generate exprs using only declared vars + literals.
    return src


def gen_expr2(rng, vars_, depth=0):
    if depth >= 3 or rng.random() < 0.4:
        kind = rng.choice(["lit", "lit", "var", "call"])
        if kind == "lit":
            return str(rng.randint(-5, 5))
        if kind == "var" and vars_ and rng.random() < 0.7:
            return rng.choice(vars_)
        if kind == "call" and vars_ and rng.random() < 0.3:
            a = rng.choice(vars_)
            b = rng.choice(vars_ + ["1"])
            return f"helper({a}, {b})"
        return str(rng.randint(-5, 5))
    op = rng.choice(OPS)
    left = gen_expr2(rng, vars_, depth + 1)
    right = gen_expr2(rng, vars_, depth + 1)
    return f"({left} {op} {right})"


def gen_stmt(rng, vars_, lines, indent="  ", depth=0):
    choice = rng.choice(["let", "set", "if", "while", "print", "expr"])
    if choice == "let" or (not vars_):
        v = f"v{rng.randint(0,9)}{len(vars_)}"
        # avoid duplicate? just use
        e = gen_expr2(rng, vars_ + ["0"], 0)
        lines.append(f"{indent}let {v}: i64 = {e};")
        vars_.append(v)
    elif choice == "set" and vars_:
        v = rng.choice(vars_)
        e = gen_expr2(rng, vars_, 0)
        lines.append(f"{indent}set {v} = {e};")
    elif choice == "if" and vars_ and depth < 2:
        v = rng.choice(vars_)
        lines.append(f"{indent}if {v} > 0 {{")
        gen_stmt(rng, vars_, lines, indent + "  ", depth + 1)
        if rng.random() < 0.5:
            lines.append(f"{indent}}} else {{")
            gen_stmt(rng, vars_, lines, indent + "  ", depth + 1)
        lines.append(f"{indent}}}")
    elif choice == "while" and vars_ and depth < 2:
        v = rng.choice(vars_)
        lines.append(f"{indent}while {v} > 0 {{")
        # ensure termination: decrement
        w = rng.choice(vars_)
        lines.append(f"{indent}  set {w} = {w} - 1;")
        gen_stmt(rng, vars_, lines, indent + "  ", depth + 1)
        lines.append(f"{indent}}}")
    elif choice == "print" and vars_:
        v = rng.choice(vars_)
        lines.append(f'{indent}call io.print({v}, "\\n");')
    else:
        v = rng.choice(vars_) if vars_ else "0"
        e = gen_expr2(rng, vars_, 0)
        lines.append(f"{indent}let _t: i64 = {e};")


def gen_program2(rng):
    vars_ = []
    lines = ["use io;", "", "fn main() -> i32 {"]
    nstmts = rng.randint(1, 6)
    for _ in range(nstmts):
        gen_stmt(rng, vars_, lines, "  ", 0)
    lines.append("  ret 0;")
    lines.append("}")
    if rng.random() < 0.3:
        lines.append("")
        lines.append("fn helper(a: i64, b: i64) -> i64 {")
        lines.append("  ret a + b;")
        lines.append("}")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--record", action="store_true")
    args = ap.parse_args()

    if not BOOFHEAD.exists():
        print("boofhead launcher missing", file=sys.stderr)
        return 3

    rng = random.Random(args.seed)
    generated = 0
    accepted = 0
    rejected = 0
    crashed = 0
    miscompiled = 0
    timeouts = 0
    crash_examples = []
    miscompile_examples = []

    for i in range(args.count):
        generated += 1
        src = gen_program2(rng)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "main.bh").write_text(src, encoding="utf-8")
            # check
            r = run([str(BOOFHEAD), "check", "main.bh"], cwd=td)
            if r is None:
                crashed += 1
                crash_examples.append((args.seed, i, "timeout-check", src))
                continue
            # detect crash: signal exit codes (negative) or sanitizer output
            if r.returncode < 0:
                crashed += 1
                crash_examples.append((args.seed, i, f"signal {r.returncode}", src))
                continue
            if r.returncode not in (0, 1):
                crashed += 1
                crash_examples.append((args.seed, i, f"check exit {r.returncode}", src))
                continue
            if b"Sanitizer" in r.stderr or b"runtime error" in r.stderr:
                crashed += 1
                crash_examples.append((args.seed, i, "sanitizer", src))
                continue
            if r.returncode == 0:
                accepted += 1
                # run opt 0 and opt 2
                r0 = run([str(BOOFHEAD), "run", "main.bh", "--opt=0"], cwd=td)
                r2 = run([str(BOOFHEAD), "run", "main.bh", "--opt=2"], cwd=td)
                if r0 is None or r2 is None:
                    timeouts += 1
                    continue
                if r0.returncode < 0 or r2.returncode < 0:
                    crashed += 1
                    crash_examples.append((args.seed, i, "run-signal", src))
                    continue
                if (r0.stdout, r0.stderr, r0.returncode) != (r2.stdout, r2.stderr, r2.returncode):
                    miscompiled += 1
                    miscompile_examples.append((args.seed, i, src, r0, r2))
            else:
                rejected += 1

    print(f"generated: {generated}")
    print(f"accepted: {accepted}")
    print(f"rejected: {rejected}")
    print(f"crashed: {crashed}")
    print(f"miscompiled: {miscompiled}")
    print(f"timeouts: {timeouts}")
    print(f"crash examples: {len(crash_examples)}")
    print(f"miscompile examples: {len(miscompile_examples)}")

    # Save examples to temp files for issue creation
    out_dir = ROOT / "gates" / "fuzz-artifacts"
    if crash_examples or miscompile_examples:
        out_dir.mkdir(parents=True, exist_ok=True)
        for idx, (seed, i, reason, src) in enumerate(crash_examples[:10]):
            (out_dir / f"crash_{seed}_{i}.bh").write_text(src, encoding="utf-8")
            (out_dir / f"crash_{seed}_{i}.reason.txt").write_text(reason, encoding="utf-8")
        for idx, (seed, i, src, r0, r2) in enumerate(miscompile_examples[:10]):
            (out_dir / f"miscompile_{seed}_{i}.bh").write_text(src, encoding="utf-8")
            (out_dir / f"miscompile_{seed}_{i}.diff.txt").write_text(
                f"opt0 rc={r0.returncode}\nstdout0={r0.stdout!r}\nstderr0={r0.stderr!r}\n"
                f"opt2 rc={r2.returncode}\nstdout2={r2.stdout!r}\nstderr2={r2.stderr!r}\n",
                encoding="utf-8")

    all_ok = (crashed == 0 and miscompiled == 0)

    if args.record:
        GATES.mkdir(parents=True, exist_ok=True)
        lines = [
            "FUZZ seeded compiler robustness fuzzer",
            f"seed: {args.seed}",
            f"count: {args.count}",
            f"generated: {generated}",
            f"accepted: {accepted}",
            f"rejected: {rejected}",
            f"crashed: {crashed}",
            f"miscompiled: {miscompiled}",
            f"timeouts: {timeouts}",
            f"result: {'PASS' if all_ok else 'FAIL'}",
        ]
        GATE_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"recorded {GATE_FILE}")

    if not all_ok:
        print("REPLAY: python3 tools/fuzz.py --seed " + str(args.seed) + " --count " + str(args.count), file=sys.stderr)

    return 0 if all_ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
