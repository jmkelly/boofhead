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
  python3 tools/fuzz.py --self-test          # generator and accounting checks
  python3 tools/fuzz.py --record             # write gates/FUZZ.txt

Exit codes: 0 no crash/miscompile/timeout/internal error, 1 found one, 3 tooling failure.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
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


def gen_expr2(rng, vars_, depth=0, allow_helper=True):
    if depth >= 3 or rng.random() < 0.4:
        kind = rng.choice(["lit", "lit", "var", "call"])
        if kind == "lit":
            return str(rng.randint(-5, 5))
        if kind == "var" and vars_ and rng.random() < 0.7:
            return rng.choice(vars_)
        if allow_helper and kind == "call" and vars_ and rng.random() < 0.3:
            a = rng.choice(vars_)
            b = rng.choice(vars_ + ["1"])
            return f"helper({a}, {b})"
        return str(rng.randint(-5, 5))
    op = rng.choice(OPS)
    left = gen_expr2(rng, vars_, depth + 1, allow_helper)
    right = gen_expr2(rng, vars_, depth + 1, allow_helper)
    return f"({left} {op} {right})"


def fresh_name(state, prefix):
    name = f"{prefix}{state['next']}"
    state["next"] += 1
    return name


def gen_stmt(rng, vars_, lines, indent="  ", depth=0, state=None, allow_helper=True):
    if state is None:
        state = {"next": 0}
    choice = rng.choice(["let", "set", "if", "while", "print", "expr"])
    if choice == "let" or (not vars_):
        v = f"v{rng.randint(0,9)}{len(vars_)}"
        e = gen_expr2(rng, vars_ + ["0"], 0, allow_helper)
        lines.append(f"{indent}let {v}: i64 = {e};")
        vars_.append(v)
    elif choice == "set" and vars_:
        v = rng.choice(vars_)
        e = gen_expr2(rng, vars_, 0, allow_helper)
        lines.append(f"{indent}set {v} = {e};")
    elif choice == "if" and vars_ and depth < 2:
        v = rng.choice(vars_)
        lines.append(f"{indent}if {v} > 0 {{")
        gen_stmt(rng, list(vars_), lines, indent + "  ", depth + 1, state, allow_helper)
        if rng.random() < 0.5:
            lines.append(f"{indent}}} else {{")
            gen_stmt(rng, list(vars_), lines, indent + "  ", depth + 1, state, allow_helper)
        lines.append(f"{indent}}}")
    elif choice == "while" and depth < 2:
        counter = fresh_name(state, "_loop")
        limit = rng.randint(1, 4)
        lines.append(f"{indent}let {counter}: i64 = {limit};")
        lines.append(f"{indent}while {counter} > 0 {{")
        lines.append(f"{indent}  set {counter} = {counter} - 1;")
        gen_stmt(rng, list(vars_), lines, indent + "  ", depth + 1, state, allow_helper)
        lines.append(f"{indent}}}")
    elif choice == "print" and vars_:
        v = rng.choice(vars_)
        lines.append(f'{indent}call io.print({v}, "\\n");')
    else:
        t = fresh_name(state, "_t")
        e = gen_expr2(rng, vars_, 0, allow_helper)
        lines.append(f"{indent}let {t}: i64 = {e};")


def gen_program2(rng):
    state = {"next": 0}
    allow_helper = rng.random() < 0.3
    vars_ = []
    body = []
    nstmts = rng.randint(1, 6)
    for _ in range(nstmts):
        gen_stmt(rng, vars_, body, "  ", 0, state, allow_helper)
    lines = []
    if any("io." in line for line in body):
        lines.extend(["use io;", ""])
    lines.append("fn main() -> i32 {")
    lines.extend(body)
    lines.append("  ret 0;")
    lines.append("}")
    if any("helper(" in line for line in body):
        lines.append("")
        lines.append("fn helper(a: i64, b: i64) -> i64 {")
        lines.append("  ret a + b;")
        lines.append("}")
    return "\n".join(lines) + "\n"


def is_internal_error(returncode, stderr):
    return returncode == 3 or b"internal error" in stderr


def gate_passes(crashed, miscompiled, timeouts, internal_errors=0):
    return (crashed == 0 and miscompiled == 0 and timeouts == 0
            and internal_errors == 0)


_LOOP_RE = re.compile(r"^(\s*)while ([A-Za-z_][A-Za-z0-9_]*) > 0 \{$")
_SET_RE = re.compile(r"^\s*set ([A-Za-z_][A-Za-z0-9_]*) = ")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_IGNORED = {
    "call", "else", "false", "fn", "helper", "i32", "i64", "if", "io", "let",
    "main", "print", "ret", "set", "true", "use", "while",
}


def loop_problems(src):
    problems = []
    lines = src.splitlines()
    for idx, line in enumerate(lines):
        m = _LOOP_RE.match(line)
        if not m:
            continue
        indent, counter = m.group(1), m.group(2)
        decl = re.compile(rf"\blet {re.escape(counter)}: i64 = ([1-9][0-9]*);")
        if not any(decl.search(prev) for prev in lines[:idx]):
            problems.append(f"line {idx + 1}: loop counter {counter} has no positive bound")
        expected = f"{indent}  set {counter} = {counter} - 1;"
        if idx + 1 >= len(lines) or lines[idx + 1] != expected:
            problems.append(f"line {idx + 1}: loop counter {counter} is not decremented first")
        depth = 1
        for body in lines[idx + 2:]:
            if re.match(rf"^\s*set {re.escape(counter)} = ", body):
                problems.append(f"line {idx + 1}: loop counter {counter} is reassigned in the body")
            depth += body.count("{") - body.count("}")
            if depth <= 0:
                break
    return problems


def _ref_problem(text, scope):
    text = re.sub(r'"(?:\\.|[^"\\])*"', "", text)
    for name in _IDENT_RE.findall(text):
        if name not in _IGNORED and name not in scope:
            return name
    return None


def scope_problems(src):
    problems = []
    scopes = []
    for lineno, raw in enumerate(src.splitlines(), 1):
        line = raw.strip()
        if not line or line == "use io;":
            continue
        if line == "} else {":
            if not scopes:
                problems.append(f"line {lineno}: else outside a scope")
                continue
            scopes.pop()
            if not scopes:
                problems.append(f"line {lineno}: else without an enclosing scope")
                continue
            scopes.append(set(scopes[-1]))
            continue
        if line.startswith("fn "):
            scope = set()
            params = re.search(r"\(([^)]*)\)", line)
            if params:
                for param in params.group(1).split(","):
                    if ":" in param:
                        scope.add(param.split(":", 1)[0].strip())
            scopes.append(scope)
            continue
        if line == "}":
            if scopes:
                scopes.pop()
            else:
                problems.append(f"line {lineno}: unmatched closing brace")
            continue
        if not scopes:
            problems.append(f"line {lineno}: statement outside a scope")
            continue
        scope = scopes[-1]
        if line.startswith("let "):
            m = re.match(r"let ([A-Za-z_][A-Za-z0-9_]*): [^=]+ = (.*);$", line)
            if not m:
                problems.append(f"line {lineno}: malformed let")
                continue
            name, rhs = m.group(1), m.group(2)
            bad = _ref_problem(rhs, scope)
            if bad:
                problems.append(f"line {lineno}: unresolved name {bad}")
            scope.add(name)
        elif line.startswith("set "):
            m = re.match(r"set ([A-Za-z_][A-Za-z0-9_]*) = (.*);$", line)
            if not m:
                problems.append(f"line {lineno}: malformed set")
                continue
            name, rhs = m.group(1), m.group(2)
            if name not in scope:
                problems.append(f"line {lineno}: set of out-of-scope name {name}")
            bad = _ref_problem(rhs, scope)
            if bad:
                problems.append(f"line {lineno}: unresolved name {bad}")
        elif line.startswith(("if ", "while ")):
            head = line[3:] if line.startswith("if ") else line[6:]
            cond = head[:head.rfind("{")].strip()
            bad = _ref_problem(cond, scope)
            if bad:
                problems.append(f"line {lineno}: unresolved name {bad}")
            scopes.append(set(scope))
        elif line.startswith("call "):
            bad = _ref_problem(line[5:], scope)
            if bad:
                problems.append(f"line {lineno}: unresolved name {bad}")
        elif line.startswith("ret "):
            bad = _ref_problem(line[4:].rstrip(";"), scope)
            if bad:
                problems.append(f"line {lineno}: unresolved name {bad}")
        else:
            problems.append(f"line {lineno}: unknown statement {line!r}")
    if scopes:
        problems.append("unclosed scope")
    return problems


def self_test():
    failures = []
    gen_errors = []
    programs = loops = branches = calls = 0
    for seed in range(100):
        rng = random.Random(seed)
        for _ in range(3):
            src = gen_program2(rng)
            programs += 1
            loops += "while " in src
            branches += "if " in src
            calls += "helper(" in src
            for problem in loop_problems(src):
                gen_errors.append(f"seed {seed} loop: {problem}")
                break
            for problem in scope_problems(src):
                gen_errors.append(f"seed {seed} scope: {problem}")
                break
            if ("io.print(" in src) != ("use io;" in src):
                gen_errors.append(f"seed {seed}: io import does not match its use")
            if "helper(" in src and "fn helper(" not in src:
                gen_errors.append(f"seed {seed}: helper called without a definition")

    def check(ok, label):
        print(f"  {'ok' if ok else 'FAIL'} {label}")
        if not ok:
            failures.append(label)

    if gen_errors:
        check(False, f"generated programs: {gen_errors[0]}")
    else:
        check(True, f"generated {programs} programs with valid loops and scopes")
    check(loops > 0 and branches > 0 and calls > 0,
          f"coverage: {loops} loops, {branches} branches, {calls} helper calls")

    bad_loop = (
        "fn main() -> i32 {\n"
        "  let v0: i64 = 2;\n"
        "  while v0 > 0 {\n"
        "    set v1 = v1 - 1;\n"
        "  }\n"
        "  ret 0;\n"
        "}\n"
    )
    check(bool(loop_problems(bad_loop)), "loop checker rejects a mismatched decrement")
    bad_scope = (
        "fn main() -> i32 {\n"
        "  if 1 > 0 {\n"
        "    let v0: i64 = 1;\n"
        "  }\n"
        "  set v0 = 2;\n"
        "  ret 0;\n"
        "}\n"
    )
    check(bool(scope_problems(bad_scope)), "scope checker rejects a leaked branch binding")

    check(not gate_passes(0, 0, 1), "timeouts fail the gate")
    check(not gate_passes(0, 0, 0, 1), "internal errors fail the gate")
    check(gate_passes(0, 0, 0, 0), "clean counts pass the gate")
    check(is_internal_error(3, b""), "exit 3 counts as an internal error")
    check(is_internal_error(0, b"boofhead: internal error: x"),
          "internal error text is detected")
    check(not is_internal_error(1, b"error[E0201]"),
          "ordinary diagnostics are not internal errors")
    check(not is_internal_error(101, b"trap: T0004"),
          "program traps are not internal errors")

    print("self-test: ok" if not failures else f"self-test: FAILED ({len(failures)})")
    return 0 if not failures else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--self-test", action="store_true",
                    help="run generator and accounting self-tests")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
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
    internal_errors = 0
    crash_examples = []
    miscompile_examples = []
    timeout_examples = []

    for i in range(args.count):
        generated += 1
        src = gen_program2(rng)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "main.bh").write_text(src, encoding="utf-8")
            # check
            r = run([str(BOOFHEAD), "check", "main.bh"], cwd=td)
            if r is None:
                timeouts += 1
                timeout_examples.append((args.seed, i, "timeout-check", src))
                continue
            if is_internal_error(r.returncode, r.stderr):
                internal_errors += 1
                crashed += 1
                crash_examples.append(
                    (args.seed, i, f"internal-error check exit {r.returncode}", src))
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
                if r0 is None:
                    timeouts += 1
                    timeout_examples.append((args.seed, i, "timeout-run-opt0", src))
                    continue
                r2 = run([str(BOOFHEAD), "run", "main.bh", "--opt=2"], cwd=td)
                if r2 is None:
                    timeouts += 1
                    timeout_examples.append((args.seed, i, "timeout-run-opt2", src))
                    continue
                bad_reason = None
                for label, rr in (("opt0", r0), ("opt2", r2)):
                    if is_internal_error(rr.returncode, rr.stderr):
                        internal_errors += 1
                        bad_reason = f"internal-error run-{label} exit {rr.returncode}"
                        break
                    if rr.returncode < 0:
                        bad_reason = f"run-{label} signal {rr.returncode}"
                        break
                if bad_reason is not None:
                    crashed += 1
                    crash_examples.append((args.seed, i, bad_reason, src))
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
    print(f"internal_errors: {internal_errors}")
    print(f"crash examples: {len(crash_examples)}")
    print(f"miscompile examples: {len(miscompile_examples)}")
    print(f"timeout examples: {len(timeout_examples)}")

    # Save examples to temp files for issue creation
    out_dir = ROOT / "gates" / "fuzz-artifacts"
    if crash_examples or miscompile_examples or timeout_examples:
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
        for idx, (seed, i, reason, src) in enumerate(timeout_examples[:10]):
            (out_dir / f"timeout_{seed}_{i}.bh").write_text(src, encoding="utf-8")
            (out_dir / f"timeout_{seed}_{i}.reason.txt").write_text(reason, encoding="utf-8")

    all_ok = gate_passes(crashed, miscompiled, timeouts, internal_errors)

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
            f"internal_errors: {internal_errors}",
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
