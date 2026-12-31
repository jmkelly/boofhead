#!/usr/bin/env python3
"""Differential fuzzer: C backend vs asm backend.

Generates random well-formed Boofhead programs, runs each with --emit=c and
--emit=asm (at the requested opt level), and reports any mismatch in stdout,
exit status, or trap code. The C backend is the reference oracle.

Cases the asm backend does not cover are skipped (counted as unsupported), not
reported as mismatches. Invalid generated candidates are classified separately
as compile errors, never as `ok`, and saved for inspection. The run asserts minimum
valid-program and actual-comparison rates so an all-invalid sample cannot pass.

Run from the repository root:

  python3 tools/fuzz_asm.py --iterations 200 --seed 1
  python3 tools/fuzz_asm.py --iterations 1000 --seed 42 --opt 2
  python3 tools/fuzz_asm.py --iterations 200 --seed 1 --keep
  python3 tools/fuzz_asm.py --iterations 400 --seed 22 --opt 2 --jobs 8
  python3 tools/fuzz_asm.py --selftest

Exit codes: 0 no mismatches, 1 a mismatch or runtime crash, 3 a tooling failure
(including a failed validity/comparison coverage assertion).
"""

from __future__ import annotations

import argparse
import os
import random
import re
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPILER = ROOT / "boofhead"
TIMEOUT = 120
TRAP = re.compile(rb"(?m)^trap: (T[0-9]{4})")
DIAGNOSTIC = re.compile(rb"(?m)^error\[E[0-9]{4}\]")
UNSUPPORTED = b"the asm backend does not cover"
MIN_VALID_PERCENT = 95
MIN_COMPARE_PERCENT = 80


class Failure(Exception):
    """A tooling failure. Reported, then exit 3."""


def kill_process_tree(proc: subprocess.Popen) -> None:
    """Kill a child and anything it spawned (e.g. the compiled program)."""
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass


def run(argv: list, cwd: Path, stdin: bytes = b"",
        timeout: float = TIMEOUT) -> subprocess.CompletedProcess:
    cmd = [str(arg) for arg in argv]
    kwargs = {
        "cwd": str(cwd),
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": {**os.environ},
    }
    if os.name == "posix":
        kwargs["start_new_session"] = True
    else:
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = None
    try:
        proc = subprocess.Popen(cmd, **kwargs)
        out, err = proc.communicate(input=stdin, timeout=timeout)
        return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    except (OSError, subprocess.TimeoutExpired) as exc:
        if proc is not None:
            kill_process_tree(proc)
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                kill_process_tree(proc)
        raise Failure(f"cannot run {cmd[0]}: {exc}") from exc


def classify_done(done: subprocess.CompletedProcess) -> dict:
    """Classify one compiler invocation's result.

    Diagnostics, unsupported constructs, internal failures, traps, and signal
    crashes are distinct outcomes. Only a normal program exit is `ok`, even
    when the program returns a nonzero exit code.
    """
    stderr = done.stderr
    result = {
        "exit": done.returncode,
        "stdout": done.stdout,
        "stderr": stderr,
        "trap": b"",
    }
    if done.returncode == 3 and UNSUPPORTED in stderr:
        return {**result, "status": "unsupported",
                "why": stderr.decode("utf-8", "replace").strip()}
    if done.returncode < 0 or b"internal error:" in stderr:
        why = stderr.decode("utf-8", "replace").strip()
        if not why and done.returncode < 0:
            why = f"compiler killed by signal {-done.returncode}"
        if not why:
            why = f"compiler exited {done.returncode}"
        return {**result, "status": "broken", "why": why}
    if DIAGNOSTIC.search(stderr):
        return {**result, "status": "compile_error",
                "why": stderr.decode("utf-8", "replace").strip()}
    trap = TRAP.search(stderr)
    if trap:
        return {**result, "status": "trap", "trap": trap.group(1),
                "why": stderr.decode("utf-8", "replace").splitlines()[0]}
    # boofhead run maps a child killed by signal N to exit status 128+N.
    if done.returncode >= 128:
        return {**result, "status": "crash",
                "why": f"process died with signal {done.returncode - 128}"}
    return {**result, "status": "ok"}


def observe(path: Path, backend: str, opt: str) -> dict:
    """Run one program through one backend and return observable behavior."""
    argv = [COMPILER, "run", str(path), "--emit=" + backend]
    if backend == "asm" and opt:
        argv.append(f"--opt={opt}")
    argv.append("--")
    return classify_done(run(argv, ROOT))


def compare(path: Path, opt: str) -> dict:
    c = observe(path, "c", opt)
    if c["status"] == "compile_error":
        return {"status": "invalid", "why": c.get("why", "compile failed"),
                "c": c, "asm": {}}
    if c["status"] == "unsupported":
        return {"status": "unsupported", "why": c.get("why", ""),
                "c": c, "asm": {}}
    if c["status"] in ("broken", "crash"):
        return {"status": "c_broken", "why": c.get("why", "c backend failed"),
                "c": c, "asm": {}}
    native = observe(path, "asm", opt)
    if native["status"] == "unsupported":
        why = native["why"]
        if "cover " in why:
            why = why.split("cover ", 1)[-1]
        return {"status": "unsupported", "why": why, "c": c, "asm": native}
    if native["status"] == "compile_error":
        return {"status": "asm_broken",
                "why": "asm check failed: " + native.get("why", ""),
                "c": c, "asm": native}
    if native["status"] == "broken":
        return {"status": "asm_broken", "why": native["why"], "c": c, "asm": native}
    if native["status"] == "crash":
        return {"status": "asm_crash", "why": native["why"], "c": c, "asm": native}
    problems = []
    if native["stdout"] != c["stdout"]:
        problems.append(f"stdout differs: asm={native['stdout']!r} c={c['stdout']!r}")
    if native["exit"] != c["exit"]:
        problems.append(f"exit differs: asm={native['exit']} c={c['exit']}")
    if native["trap"] != c["trap"]:
        problems.append(f"trap differs: asm={native['trap']!r} c={c['trap']!r}")
    if native["status"] != c["status"]:
        problems.append(f"outcome differs: asm={native['status']} c={c['status']}")
    if problems:
        return {"status": "mismatch", "why": "; ".join(problems), "c": c, "asm": native}
    status = "trap" if c["status"] == "trap" else "ok"
    return {"status": status, "why": "", "c": c, "asm": native}


def int_literal(value: int, ty: str) -> str:
    """Format an integer literal without a leading unary minus before `as`.

    A leading `-` is unary minus, so `-5 as i64` has no expected type for the
    literal. Spell negative values as a typed subtraction instead.
    """
    if ty == "bool":
        return "true" if value else "false"
    if value < 0:
        return f"(0 as {ty} - {-value} as {ty})"
    return f"{value} as {ty}"


class Gen:
    INT_TYPES = ["i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64"]
    FLOAT_TYPES = ["f32", "f64"]
    TRAP_KINDS = (
        "overflow", "divzero", "shift", "bounds", "float_cast",
        "explicit", "test_fail", "str_scan",
    )

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.lines: list[str] = []
        self.funcs: list[str] = []
        self.name_n = 0
        self.consts: list[str] = []
        self.helpers: list[dict] = []
        self.used_modules = {"io", "time"}
        self.features: set[str] = set()
        self.protected: set[str] = set()
        # pools of available variables by type in current scope
        self.scope: list[dict[str, str]] = []

    def feature(self, *names: str) -> None:
        for name in names:
            self.features.add(name)

    def fresh(self, prefix: str = "v") -> str:
        self.name_n += 1
        return f"{prefix}{self.name_n}"

    def push_scope(self) -> None:
        self.scope.append({})

    def pop_scope(self) -> None:
        self.scope.pop()

    def define(self, name: str, ty: str) -> None:
        self.scope[-1][name] = ty

    def vars_of(self, *tys: str) -> list[str]:
        out: list[str] = []
        for frame in self.scope:
            for name, ty in frame.items():
                if ty in tys and name not in self.protected:
                    out.append(name)
        return out

    def all_vars(self) -> list[tuple[str, str]]:
        out = []
        for frame in self.scope:
            for name, ty in frame.items():
                if name not in self.protected:
                    out.append((name, ty))
        return out

    def pick_var(self, *tys: str) -> str | None:
        vs = self.vars_of(*tys)
        if not vs:
            return None
        return self.rng.choice(vs)

    def rint(self, lo: int, hi: int) -> int:
        return self.rng.randint(lo, hi)

    def choice(self, seq):
        return self.rng.choice(seq)

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    # --- type helpers ---
    def int_tys(self) -> list[str]:
        return self.INT_TYPES + ["bool"]

    def all_tys(self) -> list[str]:
        return self.INT_TYPES + ["bool", "f32", "f64"]

    def _signed(self, ty: str) -> bool:
        return ty.startswith("i")

    def _bits(self, ty: str) -> int:
        digits = "".join(ch for ch in ty if ch.isdigit())
        return int(digits) if digits else 64

    def _range(self, ty: str, small: bool = False) -> tuple[int, int]:
        bits = self._bits(ty)
        if ty.startswith("u"):
            hi = (1 << bits) - 1
            return 0, min(hi, 100 if small else 240)
        hi = (1 << (bits - 1)) - 1
        limit = min(hi, 100 if small else 200)
        return -limit, limit

    def int_lit(self, ty: str) -> str:
        if ty == "bool":
            return self.choice(["true", "false"])
        lo, hi = self._range(ty)
        return int_literal(self.rint(lo, hi), ty)

    def small_int_lit(self, ty: str) -> str:
        if ty == "bool":
            return self.choice(["true", "false"])
        lo, hi = self._range(ty, small=True)
        return int_literal(self.rint(lo, hi), ty)

    def float_lit(self, ty: str) -> str:
        val = self.choice(["0.5", "1.25", "2.0", "3.5", "4.75", "0.125"])
        return f"({val} as {ty})"

    def gen_int_expr(self, ty: str, depth: int = 0) -> str:
        if ty == "bool":
            return self.gen_bool_expr(depth)
        if depth > 2 or self.chance(0.35):
            v = self.pick_var(ty)
            if v is not None and self.chance(0.65):
                return v
            if self.chance(0.10):
                self.feature("casts")
                src = self.choice([t for t in self.INT_TYPES if t != ty])
                return f"({self.gen_int_expr(src, depth + 1)} as {ty})"
            if self.chance(0.08):
                self.feature("casts", "floats")
                return f"((3.5 as f64) as {ty})"
            return self.small_int_lit(ty)
        r = self.rng.random()
        if r < 0.12:
            self.feature("casts")
            src = self.choice([t for t in self.INT_TYPES if t != ty])
            return f"({self.gen_int_expr(src, depth + 1)} as {ty})"
        if r < 0.30:
            op = self.choice(["+%", "-%", "*%"])
            self.feature("wrapping_ops")
            return f"({self.gen_int_expr(ty, depth + 1)} {op} {self.gen_int_expr(ty, depth + 1)})"
        if r < 0.42:
            op = self.choice(["&", "|", "^"])
            return f"({self.gen_int_expr(ty, depth + 1)} {op} {self.gen_int_expr(ty, depth + 1)})"
        if r < 0.52:
            bits = max(2, self._bits(ty) - 1)
            amount = self.rint(1, bits)
            op = self.choice(["<<", ">>"])
            return f"({self.gen_int_expr(ty, depth + 1)} {op} {amount} as {ty})"
        if r < 0.58:
            return f"(~({self.gen_int_expr(ty, depth + 1)}))"
        if r < 0.68:
            op = self.choice(["/", "%"])
            d = self.rint(1, 5)
            return f"({self.gen_int_expr(ty, depth + 1)} {op} {d} as {ty})"
        op = self.choice(["+%", "-%", "*%"])
        self.feature("wrapping_ops")
        return f"({self.gen_int_expr(ty, depth + 1)} {op} {self.gen_int_expr(ty, depth + 1)})"

    def gen_float_expr(self, ty: str, depth: int = 0) -> str:
        self.feature("floats")
        if depth > 2 or self.chance(0.38):
            v = self.pick_var(ty)
            if v is not None and self.chance(0.6):
                return v
            if self.chance(0.15):
                self.feature("casts")
                src = "f32" if ty == "f64" else "f64"
                return f"({self.gen_float_expr(src, depth + 1)} as {ty})"
            if self.chance(0.12):
                self.feature("casts")
                ity = self.choice(self.INT_TYPES)
                return f"({self.gen_int_expr(ity, depth + 1)} as {ty})"
            return self.float_lit(ty)
        op = self.choice(["+", "-", "*", "/"])
        if op == "/":
            rhs = self.choice(["2.0", "3.0", "0.5", "4.0"])
            return f"({self.gen_float_expr(ty, depth + 1)} / ({rhs} as {ty}))"
        return f"({self.gen_float_expr(ty, depth + 1)} {op} {self.gen_float_expr(ty, depth + 1)})"

    def gen_bool_expr(self, depth: int = 0) -> str:
        self.feature("bool_ops")
        if depth > 2 or self.chance(0.40):
            v = self.pick_var("bool")
            if v is not None and self.chance(0.5):
                return v
            if self.chance(0.15):
                self.feature("casts")
                return f"({self.gen_int_expr('u8', depth + 1)} as bool)"
            if self.chance(0.35):
                if self.chance(0.5):
                    ity = self.choice(self.INT_TYPES)
                    a = self.gen_int_expr(ity, depth + 1)
                    b = self.gen_int_expr(ity, depth + 1)
                else:
                    ity = self.choice(self.FLOAT_TYPES)
                    a = self.gen_float_expr(ity, depth + 1)
                    b = self.gen_float_expr(ity, depth + 1)
                op = self.choice(["==", "!=", "<", "<=", ">", ">="])
                return f"({a} {op} {b})"
            return self.choice(["true", "false"])
        r = self.rng.random()
        if r < 0.15:
            return f"(not {self.gen_bool_expr(depth + 1)})"
        op = self.choice(["and", "or"])
        return f"({self.gen_bool_expr(depth + 1)} {op} {self.gen_bool_expr(depth + 1)})"

    def gen_expr(self, ty: str, depth: int = 0) -> str:
        if ty == "bool":
            return self.gen_bool_expr(depth)
        if ty in self.FLOAT_TYPES:
            return self.gen_float_expr(ty, depth)
        return self.gen_int_expr(ty, depth)

    def emit(self, line: str) -> None:
        self.lines.append(line)

    # --- statement generation ---
    def gen_let(self) -> None:
        ty = self.choice(self.INT_TYPES + ["bool", "f32", "f64", "str"])
        name = self.fresh("x")
        if ty == "str":
            text = self.choice(["a", "abc", "hello", ""])
            self.emit(f'  let {name}: str = "{text}";')
        else:
            expr = self.gen_expr(ty)
            self.emit(f"  let {name}: {ty} = {expr};")
        self.define(name, ty)

    def gen_set(self) -> None:
        choices = [t for t in self.INT_TYPES + ["bool", "f32", "f64"]
                   if self.vars_of(t)]
        if not choices:
            self.gen_let()
            return
        ty = self.choice(choices)
        v = self.pick_var(ty)
        if v is None:
            self.gen_let()
            return
        if ty == "bool":
            expr = self.gen_bool_expr(0)
            self.emit(f"  set {v} = {expr};")
            return
        if ty in self.FLOAT_TYPES:
            op = self.choice(["=", "+", "-", "*"])
            if op == "=":
                expr = self.gen_float_expr(ty)
            else:
                expr = f"{v} {op} {self.gen_float_expr(ty)}"
            self.emit(f"  set {v} = {expr};")
            return
        op = self.choice(["=", "+%", "-%", "*%"])
        if op == "=":
            expr = self.gen_int_expr(ty)
        else:
            expr = f"{v} {op} {self.gen_int_expr(ty)}"
        self.emit(f"  set {v} = {expr};")

    def gen_if(self, depth: int) -> None:
        cond = self.gen_bool_expr(0)
        self.emit(f"  if {cond} {{")
        self.push_scope()
        self.gen_block_body(depth + 1, max_stmts=3)
        self.pop_scope()
        if self.chance(0.5):
            self.emit("  } else {")
            self.push_scope()
            self.gen_block_body(depth + 1, max_stmts=3)
            self.pop_scope()
        self.emit("  }")

    def gen_while(self, depth: int) -> None:
        self.feature("bounded_loops")
        ty = self.choice(["i64", "i32", "u64"])
        idx = self.fresh("i")
        limit = self.rint(1, 6)
        self.emit(f"  let {idx}: {ty} = 0 as {ty};")
        if ty == "u64":
            self.emit(f"  while {idx} < {limit} as u64 {{")
        else:
            self.emit(f"  while {idx} < {limit} as {ty} {{")
        self.push_scope()
        self.define(idx, ty)
        self.protected.add(idx)
        self.gen_block_body(depth + 1, max_stmts=3)
        self.emit(f"    set {idx} = {idx} + 1 as {ty};")
        self.protected.discard(idx)
        self.pop_scope()
        self.emit("  }")

    def gen_print(self) -> None:
        parts = []
        n = self.rint(1, 3)
        for _ in range(n):
            ty = self.choice(self.INT_TYPES + ["bool", "f32", "f64", "str"])
            if ty == "str":
                parts.append('"' + self.choice(["a", "b", "x", "hello", ""]) + '"')
            else:
                v = self.pick_var(ty)
                if v is not None and self.chance(0.7):
                    parts.append(v)
                else:
                    parts.append(self.gen_expr(ty, 1))
        args = []
        for i, p in enumerate(parts):
            if i > 0:
                args.append('" "')
            args.append(p)
        args.append('"\\n"')
        self.emit(f"  call io.print({', '.join(args)});")

    def gen_vec_block(self) -> None:
        self.used_modules.add("vec")
        self.feature("vec", "bounded_loops")
        elem_ty = self.choice(self.INT_TYPES + ["f32", "f64"])
        vname = self.fresh("v")
        self.emit(f"  let {vname}: Vec[{elem_ty}] = vec.with_cap(2 as u64);")
        self.define(vname, f"Vec[{elem_ty}]")
        count = self.rint(1, 4)
        for _ in range(count):
            self.emit(f"  call vec.push(mut {vname}, {self.gen_expr(elem_ty, 1)});")
        if self.chance(0.6):
            self.emit(f"  call io.print({vname}.len, \" \", {vname}.cap >= {vname}.len, \"\\n\");")
        idx_name = self.fresh("vi")
        self.emit(f"  let {idx_name}: u64 = 0 as u64;")
        self.emit(f"  while {idx_name} < {vname}.len {{")
        self.push_scope()
        self.define(idx_name, "u64")
        self.protected.add(idx_name)
        acc = self.fresh("acc")
        self.emit(f"    let {acc}: {elem_ty} = {vname}[{idx_name}];")
        self.define(acc, elem_ty)
        self.emit(f"    call io.print({acc}, \"\\n\");")
        self.emit(f"    set {idx_name} = {idx_name} + 1 as u64;")
        self.protected.discard(idx_name)
        self.pop_scope()
        self.emit("  }")
        if self.chance(0.5):
            self.emit(f"  match vec.pop(mut {vname}) {{")
            self.emit(f"    Some(vv) => {{ call io.print(vv, \"\\n\"); }},")
            self.emit("    None => { call io.print(\"none\\n\"); }")
            self.emit("  }")
        if self.chance(0.4):
            dst = self.fresh("vd")
            self.emit(f"  let {dst}: Vec[{elem_ty}] = vec.init();")
            self.define(dst, f"Vec[{elem_ty}]")
            self.emit(f"  call vec.copy(mut {dst}, {vname});")
            self.emit(f"  call io.print({dst}.len, \"\\n\");")

    def gen_region_block(self) -> None:
        self.used_modules.add("vec")
        self.feature("regions", "vec")
        self.emit("  region {")
        self.push_scope()
        vname = self.fresh("rv")
        elem_ty = self.choice(self.INT_TYPES)
        self.emit(f"    let {vname}: Vec[{elem_ty}] = vec.with_cap(2 as u64);")
        self.define(vname, f"Vec[{elem_ty}]")
        self.emit(f"    call vec.push(mut {vname}, {self.gen_expr(elem_ty, 1)});")
        self.emit(f"    call vec.push(mut {vname}, {self.gen_expr(elem_ty, 1)});")
        self.emit(f"    call io.print({vname}.len, \" \", {vname}[0], \"\\n\");")
        self.pop_scope()
        self.emit("  }")

    def gen_array_block(self) -> None:
        self.feature("arrays")
        ty = self.choice(self.INT_TYPES + ["f32", "f64"])
        n = self.rint(2, 4)
        name = self.fresh("arr")
        vals = [self.gen_expr(ty, 1) for _ in range(n)]
        self.emit(f"  let {name}: [{ty}; {n}] = [{', '.join(vals)}];")
        self.define(name, f"[{ty}; {n}]")
        i = self.rint(0, n - 1)
        self.emit(f"  set {name}[{i}] = {self.gen_expr(ty, 1)};")
        self.emit(f"  call io.print({name}[0], \" \", {name}[{n - 1}], \"\\n\");")
        if self.chance(0.4):
            j = self.fresh("ai")
            self.emit(f"  let {j}: u64 = 0 as u64;")
            self.define(j, "u64")
            self.protected.add(j)
            self.emit(f"  while {j} < {n} as u64 {{")
            self.emit(f"    call io.print({name}[{j}], \" \");")
            self.emit(f"    set {j} = {j} + 1 as u64;")
            self.emit("  }")
            self.emit("  call io.print(\"\\n\");")
            self.protected.discard(j)

    def gen_struct_block(self) -> None:
        self.feature("structs", "fnptr_modes", "callable_fields", "views",
                     "capability_injection")
        p = self.fresh("p")
        self.emit(f"  let {p}: Pair = Pair {{ x: {self.gen_int_expr('i64', 1)}, "
                  f"y: {self.gen_int_expr('i64', 1)} }};")
        self.define(p, "Pair")
        by = self.fresh("by")
        self.emit(f"  let {by}: i64 = {self.gen_int_expr('i64', 1)};")
        self.define(by, "i64")
        self.emit(f"  call io.print(read_pair({p}), \" \", bump_pair(mut {p}, {by}), \"\\n\");")
        rf = self.fresh("rf")
        self.emit(f"  let {rf}: fn(view Pair) -> i64 = read_pair;")
        self.define(rf, "fn(view Pair) -> i64")
        mf = self.fresh("mf")
        self.emit(f"  let {mf}: fn(mut Pair, i64) -> i64 = bump_pair;")
        self.define(mf, "fn(mut Pair, i64) -> i64")
        self.emit(f"  call io.print(apply_view({rf}, {p}), \" \", "
                  f"apply_mut({mf}, mut {p}, {by}), \"\\n\");")
        c = self.fresh("c")
        self.emit(f"  let {c}: Calls = Calls {{ p: {p}, read: read_pair, bump: bump_pair }};")
        self.define(c, "Calls")
        self.emit(f"  call io.print(call_read({c}), \" \", call_value({c}), \"\\n\");")
        self.emit(f"  call io.print(call_bump(mut {c}, {by}), \" \", {c}.p.x, \"\\n\");")
        if self.chance(0.6):
            self.used_modules.add("vec")
            vp = self.fresh("vp")
            self.emit(f"  let {vp}: Vec[Pair] = vec.with_cap(2 as u64);")
            self.emit(f"  call vec.push(mut {vp}, {p});")
            self.emit(f"  call vec.push(mut {vp}, Pair {{ x: 1 as i64, y: 2 as i64 }});")
            self.emit(f'  call io.print({vp}.len, " ", read_pair({vp}[0]), "\\n");')
            self.emit(f"  match vec.pop(mut {vp}) {{")
            self.emit('    Some(vv) => { call io.print(read_pair(vv), "\\n"); },')
            self.emit('    None => { call io.print("pop none\\n"); }')
            self.emit("  }")

    def gen_provider_block(self) -> None:
        self.feature("provider_fn", "capability_injection", "callable_fields",
                     "fnptr_modes", "effect_in_provider")
        p = self.fresh("pp")
        self.emit(f"  let {p}: Pair = Pair {{ x: {self.gen_int_expr('i64', 1)}, "
                  f"y: {self.gen_int_expr('i64', 1)} }};")
        self.define(p, "Pair")
        by = self.fresh("pby")
        self.emit(f"  let {by}: i64 = {self.gen_int_expr('i64', 1)};")
        self.define(by, "i64")
        c = self.fresh("pc")
        self.emit(f"  let {c}: Calls = Calls {{ p: {p}, read: prov_val, bump: prov_tick }};")
        self.define(c, "Calls")
        self.emit(f"  call io.print(call_read({c}), \" \", call_value({c}), \"\\n\");")
        self.emit(f"  call io.print(call_bump(mut {c}, {by}), \" \", {c}.p.x, \"\\n\");")
        pf = self.fresh("pf")
        self.emit(f"  let {pf}: fn(view Pair) -> i64 = prov_val;")
        self.define(pf, "fn(view Pair) -> i64")
        self.emit(f"  call io.print(apply_view({pf}, {p}), \" \", "
                  f"prov_val({p}), \" \", prov_clock({p}), \"\\n\");")

    def gen_float_block(self) -> None:
        self.feature("floats", "casts", "bool_ops")
        a = self.fresh("fa")
        b = self.fresh("fb")
        self.emit(f"  let {a}: f64 = {self.gen_float_expr('f64', 1)};")
        self.define(a, "f64")
        self.emit(f"  let {b}: f64 = {self.gen_float_expr('f64', 1)};")
        self.define(b, "f64")
        c = self.fresh("fc")
        self.emit(f"  let {c}: f32 = ({a} as f32);")
        self.define(c, "f32")
        d = self.fresh("fd")
        self.emit(f"  let {d}: f64 = ({c} as f64) + ({a} * {b});")
        self.define(d, "f64")
        ni = self.fresh("fni")
        self.emit(f"  let {ni}: i32 = (3.75 as f64) as i32;")
        self.define(ni, "i32")
        self.emit(f"  call io.print({a}, \" \", {b}, \" \", {c}, \" \", {d}, \" \", {ni}, \"\\n\");")

    def gen_casts_block(self) -> None:
        self.feature("casts", "floats", "bool_ops")
        ty1 = self.choice(self.INT_TYPES)
        ty2 = self.choice(self.INT_TYPES)
        ty3 = self.choice(self.INT_TYPES)
        a = self.fresh("ca")
        self.emit(f"  let {a}: {ty1} = {self.gen_int_expr(ty1, 1)};")
        self.define(a, ty1)
        b = self.fresh("cb")
        self.emit(f"  let {b}: {ty2} = ({a} as {ty2});")
        self.define(b, ty2)
        c = self.fresh("cc")
        self.emit(f"  let {c}: f64 = ({b} as f64);")
        self.define(c, "f64")
        d = self.fresh("cd")
        self.emit(f"  let {d}: {ty3} = (3.5 as f64) as {ty3};")
        self.define(d, ty3)
        e = self.fresh("ce")
        self.emit(f"  let {e}: u8 = (true as u8) + (false as u8);")
        self.define(e, "u8")
        f = self.fresh("cf")
        self.emit(f"  let {f}: bool = ({e} as bool);")
        self.define(f, "bool")
        self.emit(f"  call io.print({a}, \" \", {b}, \" \", {c}, \" \", {d}, \" \", {e}, \" \", {f}, \"\\n\");")

    def gen_trap_block(self) -> None:
        kind = self.choice(self.TRAP_KINDS)
        self.feature("traps", f"trap_{kind}")
        self.emit(f'  call io.print("trap {kind}\\n");')
        if kind == "overflow":
            a = self.fresh("to")
            b = self.fresh("to")
            self.emit(f"  let {a}: u8 = 255 as u8;")
            self.emit(f"  let {b}: u8 = {a} + 1 as u8;")
            self.emit(f"  call io.print({b}, \"\\n\");")
        elif kind == "divzero":
            a = self.fresh("td")
            z = self.fresh("tz")
            q = self.fresh("tq")
            self.emit(f"  let {a}: i64 = 7 as i64;")
            self.emit(f"  let {z}: i64 = 0 as i64;")
            self.emit(f"  let {q}: i64 = {a} / {z};")
            self.emit(f"  call io.print({q}, \"\\n\");")
        elif kind == "shift":
            a = self.fresh("ts")
            n = self.fresh("tn")
            q = self.fresh("tq")
            self.emit(f"  let {a}: u8 = 1 as u8;")
            self.emit(f"  let {n}: u8 = 8 as u8;")
            self.emit(f"  let {q}: u8 = {a} << {n};")
            self.emit(f"  call io.print({q}, \"\\n\");")
        elif kind == "bounds":
            self.used_modules.add("vec")
            v = self.fresh("tv")
            i = self.fresh("ti")
            self.emit(f"  let {v}: Vec[i64] = vec.with_cap(1 as u64);")
            self.emit(f"  call vec.push(mut {v}, 1 as i64);")
            self.emit(f"  let {i}: u64 = 2 as u64;")
            self.emit(f"  call io.print({v}[{i}], \"\\n\");")
        elif kind == "float_cast":
            f = self.fresh("tf")
            n = self.fresh("tn")
            self.emit(f"  let {f}: f64 = 1e300 as f64;")
            self.emit(f"  let {n}: i64 = {f} as i64;")
            self.emit(f"  call io.print({n}, \"\\n\");")
        elif kind == "explicit":
            self.used_modules.add("os")
            self.emit('  call os.trap("fuzz trap\\n");')
        elif kind == "test_fail":
            self.used_modules.add("test")
            self.emit('  call test.fail("fuzz check\\n");')
        elif kind == "str_scan":
            self.used_modules.add("str")
            s = self.fresh("ss")
            f = self.fresh("sf")
            e = self.fresh("se")
            r = self.fresh("sr")
            self.emit(f'  let {s}: str = "abc";')
            self.emit(f"  let {f}: u64 = 5 as u64;")
            self.emit(f"  let {e}: u64 = 6 as u64;")
            self.emit(f"  let {r}: u64 = str.scan({s}, {f}, {e}, b'a');")
            self.emit(f"  call io.print({r}, \"\\n\");")

    def gen_map_block(self) -> None:
        self.used_modules.add("map")
        self.feature("map")
        kt = self.choice(["str", "u64", "i64", "bool"])
        if kt == "str":
            kvals = ['"a"', '"b"', '"c"', '"d"']
        elif kt == "u64":
            kvals = ["1 as u64", "2 as u64", "3 as u64", "4 as u64"]
        elif kt == "i64":
            kvals = ["(0 as i64 - 2 as i64)", "0 as i64", "5 as i64", "7 as i64"]
        else:
            kvals = ["false", "true"]
        mname = self.fresh("m")
        self.emit(f"  let {mname}: Map[{kt}, i64] = map.init();")
        self.define(mname, f"Map[{kt}, i64]")
        n = self.rint(0, len(kvals))
        for k in kvals[:n]:
            val = int_literal(self.rint(-10, 10), "i64")
            self.emit(f"  call map.set(mut {mname}, {k}, {val});")
        for k in kvals[: min(n + 1, len(kvals))]:
            self.emit(f"  match map.get({mname}, {k}) {{")
            self.emit('    Some(vv) => { call io.print(vv, "\\n"); },')
            self.emit('    None => { call io.print("none\\n"); }')
            self.emit("  }")
        if n > 0 and self.chance(0.5):
            k = kvals[0]
            self.emit(f'  if map.has({mname}, {k}) {{ call io.print("has\\n"); }}')
            dname = self.fresh("d")
            self.emit(f"  let {dname}: Opt[i64] = map.del(mut {mname}, {k});")
            self.emit(f'  if map.has({mname}, {k}) {{ call io.print("has2\\n"); }} else {{ call io.print("gone\\n"); }}')
        if self.chance(0.5):
            ks = self.fresh("mk")
            self.emit(f"  let {ks}: Vec[{kt}] = map.keys({mname});")
            self.define(ks, f"Vec[{kt}]")
            self.emit(f'  call io.print({ks}.len, "\\n");')

    def gen_buf_block(self) -> None:
        self.used_modules.add("buf")
        self.feature("str_buf")
        bname = self.fresh("b")
        self.emit(f"  let {bname}: Buf = buf.init();")
        self.define(bname, "Buf")
        for _ in range(self.rint(1, 4)):
            kind = self.choice(["str", "u64", "i64", "f64"])
            if kind == "str":
                s = self.choice(["hi", "x", "yo", "123"])
                self.emit(f"  call buf.push_str(mut {bname}, \"{s}\");")
            elif kind == "u64":
                self.emit(f"  call buf.push_u64(mut {bname}, {self.rint(0, 100)} as u64);")
            elif kind == "i64":
                self.emit(f"  call buf.push_i64(mut {bname}, {int_literal(self.rint(-50, 50), 'i64')});")
            else:
                self.emit(f"  call buf.push_f64(mut {bname}, (1.5 as f64));")
        self.emit(f"  call io.print(buf.str({bname}), \" \", {bname}.len, \"\\n\");")
        if self.chance(0.4):
            self.emit(f"  call io.print(buf.view({bname}), \"\\n\");")
        if self.chance(0.3):
            self.emit(f"  call buf.truncate(mut {bname}, 2 as u64);")
            self.emit(f"  call io.print(buf.str({bname}), \"\\n\");")
        if self.chance(0.25):
            self.emit(f"  call buf.clear(mut {bname});")
            self.emit(f"  call buf.shrink(mut {bname});")
            ts = self.fresh("bts")
            self.emit(f"  let {ts}: str = buf.take_str({bname});")
            self.define(ts, "str")
            self.emit(f"  call io.print({ts}, \"\\n\");")

    def gen_str_block(self) -> None:
        self.used_modules.add("str")
        self.feature("str_buf")
        sname = self.fresh("s")
        val = self.choice(["hello world", "abc", "a b c", "test", ""])
        self.emit(f'  let {sname}: str = "{val}";')
        self.define(sname, "str")
        other = self.choice(["hello world", "abc", "nope", ""])
        self.emit(f"  if str.eq({sname}, \"{other}\") {{ call io.print(\"eq\\n\"); }} else {{ call io.print(\"ne\\n\"); }}")
        needle = self.choice(["l", "a", "z", " "])
        self.emit(f"  match str.find({sname}, \"{needle}\") {{")
        self.emit("    Some(i) => { call io.print(i, \"\\n\"); },")
        self.emit("    None => { call io.print(\"none\\n\"); }")
        self.emit("  }")
        if val:
            a = self.rint(0, len(val))
            b = self.rint(a, len(val))
            subname = self.fresh("sub")
            self.emit(f"  let {subname}: str = str.sub({sname}, {a} as u64, {b} as u64);")
            self.emit(f"  call io.print({subname}, \"\\n\");")
        tname = self.fresh("trim")
        self.emit(f"  let {tname}: str = str.trim(\"  hi  \");")
        self.emit(f"  call io.print({tname}, \"\\n\");")
        if self.chance(0.4):
            hname = self.fresh("hash")
            self.emit(f"  let {hname}: u64 = str.hash({sname});")
            self.emit(f"  call io.print({hname}, \"\\n\");")
        if self.chance(0.4):
            self.emit(f"  match str.parse_i64({sname}) {{")
            self.emit("    Ok(n) => { call io.print(n, \"\\n\"); },")
            self.emit("    Err(e) => { call io.print(e.kind, \"\\n\"); }")
            self.emit("  }")
        if self.chance(0.5):
            lv = self.fresh("lines")
            self.emit(f'  let {lv}: Vec[str] = str.lines("a\\nb\\n");')
            self.define(lv, "Vec[str]")
            self.emit(f"  call io.print({lv}.len, \"\\n\");")
            self.emit(f"  for {self.fresh('ln')} in {lv} {{")
            self.emit('    call io.print("L\\n");')
            self.emit("  }")
        if self.chance(0.4):
            sp = self.fresh("split")
            self.emit(f'  let {sp}: Vec[str] = str.split("a,b,c", ",");')
            self.define(sp, "Vec[str]")
            self.emit(f"  call io.print({sp}.len, \"\\n\");")
        if self.chance(0.4):
            # Use a known non-empty literal for scan bounds.
            sc = self.fresh("scan")
            self.emit(f"  let {sc}: u64 = str.scan(\"hello\", 0 as u64, 5 as u64, b'o');")
            self.define(sc, "u64")
            self.emit(f"  call io.print({sc}, \"\\n\");")
        if self.chance(0.3):
            self.emit('  match str.parse_f64("1.5") {')
            self.emit('    Ok(x) => { call io.print(x, \"\\n\"); },')
            self.emit('    Err(e) => { call io.print(e.kind, \"\\n\"); }')
            self.emit("  }")
        if self.chance(0.3):
            self.emit(f'  call io.print(str.utf8_valid(\"abc\"), \"\\n\");')

    def gen_match_enum_block(self) -> None:
        self.feature("enums_match")
        xname = self.fresh("ev")
        val = int_literal(self.rint(-10, 10), "i64")
        self.emit(f"  let {xname}: i64 = {val};")
        self.define(xname, "i64")
        which = self.choice(["Add", "Sub", "Neg"])
        opname = self.fresh("op")
        if which == "Neg":
            self.emit(f"  let {opname}: Op = Neg;")
        else:
            n = int_literal(self.rint(-5, 5), "i64")
            self.emit(f"  let {opname}: Op = {which}({n});")
        rname = self.fresh("res")
        self.emit(f"  let {rname}: i64 = apply_op({xname}, {opname});")
        self.emit(f"  call io.print({rname}, \"\\n\");")
        flag = self.fresh("mf")
        self.emit(f"  let {flag}: bool = {self.gen_bool_expr(1)};")
        self.emit(f"  match {flag} {{")
        self.emit(f"    true => {{ call io.print(\"yes\\n\"); }},")
        self.emit(f"    false => {{ call io.print(\"no\\n\"); }}")
        self.emit("  }")

    def gen_byte_block(self) -> None:
        self.used_modules.add("byte")
        self.feature("byte")
        b = self.choice(["48", "65", "97", "32", "255", "0"])
        self.emit(f'  call io.print(byte.is_digit({b} as u8), " ", byte.is_alpha({b} as u8), " ", byte.to_lower({b} as u8), "\\n");')
        self.emit(f'  call io.print(byte.is_space(32 as u8), " ", byte.to_upper(97 as u8), "\\n");')
        self.emit(f'  match byte.hex_value(65 as u8) {{')
        self.emit('    Some(v) => { call io.print(v, "\\n"); },')
        self.emit('    None => { call io.print("none\\n"); }')
        self.emit("  }")

    def gen_math_block(self) -> None:
        self.used_modules.add("math")
        self.feature("math")
        a = self.fresh("ma")
        self.emit(f"  let {a}: f64 = 2.5 as f64;")
        self.define(a, "f64")
        self.emit(f'  call io.print(math.sqrt({a}), " ", math.abs(-{a}), " ", math.floor({a}), " ", math.ceil({a}), "\\n");')
        self.emit(f'  call io.print(math.trunc(-{a}), " ", math.min({a}, 4.0 as f64), " ", math.max({a}, 1.0 as f64), "\\n");')
        self.emit(f'  call io.print(math.fmod(7.5 as f64, 2.0 as f64), " ", math.sin(0.5 as f64), "\\n");')

    def gen_break_cont_block(self) -> None:
        self.feature("break_cont", "bounded_loops")
        acc = self.fresh("bc")
        self.emit(f"  let {acc}: i64 = 0 as i64;")
        self.define(acc, "i64")
        i = self.fresh("bi")
        self.emit(f"  let {i}: u64 = 0 as u64;")
        self.define(i, "u64")
        self.protected.add(i)
        self.emit(f"  while {i} < 6 as u64 {{")
        self.emit(f"    set {i} = {i} + 1 as u64;")
        self.emit(f"    if {i} == 2 as u64 {{ cont; }}")
        self.emit(f"    if {i} == 5 as u64 {{ break; }}")
        self.emit(f"    set {acc} = {acc} +% ({i} as i64);")
        self.emit("  }")
        self.protected.discard(i)
        k = self.fresh("bk")
        self.emit(f"  for {k} in 0..4 {{")
        self.emit(f"    if {k} == 1 as u64 {{ cont; }}")
        self.emit(f"    if {k} == 3 as u64 {{ break; }}")
        self.emit(f"    set {acc} = {acc} +% ({k} as i64);")
        self.emit("  }")
        vals = self.fresh("bv")
        self.emit(f"  let {vals}: [i64; 3] = [1 as i64, 2 as i64, 3 as i64];")
        self.define(vals, "[i64; 3]")
        e = self.fresh("be")
        self.emit(f"  for {e} in {vals} {{")
        self.emit(f"    if {e} == 2 as i64 {{ cont; }}")
        self.emit(f"    if {e} == 3 as i64 {{ break; }}")
        self.emit(f"    set {acc} = {acc} +% {e};")
        self.emit("  }")
        self.emit(f"  call io.print({acc}, \"\\n\");")

    def gen_frozen_mem_block(self) -> None:
        self.used_modules.update({"mem", "vec"})
        self.feature("frozen_mem", "vec")
        v = self.fresh("fmv")
        self.emit(f"  let {v}: Vec[i64] = vec.with_cap(4 as u64);")
        self.define(v, "Vec[i64]")
        for _ in range(self.rint(2, 4)):
            self.emit(f"  call vec.push(mut {v}, {self.gen_int_expr('i64', 1)});")
        f = self.fresh("fmf")
        self.emit(f"  let {f}: Frozen[Vec[i64]] = mem.freeze({v});")
        self.define(f, "Frozen[Vec[i64]]")
        self.emit(f"  call io.print({f}.len, \" \", {f}[0], \" \", frozen_sum({f}), \"\\n\");")
        a = self.fresh("ma")
        b = self.fresh("mb")
        self.emit(f"  let {a}: Vec[u8] = vec.with_cap(3 as u64);")
        self.emit(f"  let {b}: Vec[u8] = vec.with_cap(3 as u64);")
        self.define(a, "Vec[u8]")
        self.define(b, "Vec[u8]")
        for _ in range(3):
            self.emit(f"  call vec.push(mut {a}, {self.rint(0, 90)} as u8);")
            self.emit(f"  call vec.push(mut {b}, {self.rint(0, 90)} as u8);")
        self.emit(f"  call mem.fill(mut {a}, {self.rint(1, 9)} as u8);")
        self.emit(f"  call mem.copy(mut {b}, {a});")
        self.emit(f"  call io.print(mem.eq_bytes({a}, {b}), \"\\n\");")
        x = self.fresh("mx")
        y = self.fresh("my")
        self.emit(f"  let {x}: i64 = {self.gen_int_expr('i64', 1)};")
        self.emit(f"  let {y}: i64 = {self.gen_int_expr('i64', 1)};")
        self.define(x, "i64")
        self.define(y, "i64")
        self.emit(f"  call mem.swap(mut {x}, mut {y});")
        self.emit(f"  call io.print({x}, \" \", {y}, \"\\n\");")

    def gen_sort_block(self) -> None:
        self.used_modules.update({"sort", "vec"})
        self.feature("sort_builtin", "vec")
        v = self.fresh("sv")
        self.emit(f"  let {v}: Vec[i64] = vec.with_cap(4 as u64);")
        self.define(v, "Vec[i64]")
        for _ in range(self.rint(2, 5)):
            self.emit(f"  call vec.push(mut {v}, {self.gen_int_expr('i64', 1)});")
        if self.chance(0.5):
            self.emit(f"  call sort.i64(mut {v});")
        else:
            self.emit(f"  call sort.by(mut {v}, cmp_i64);")
        i = self.fresh("si")
        self.emit(f"  let {i}: u64 = 0 as u64;")
        self.define(i, "u64")
        self.protected.add(i)
        self.emit(f"  while {i} < {v}.len {{")
        self.emit(f"    call io.print({v}[{i}], \" \");")
        self.emit(f"    set {i} = {i} + 1 as u64;")
        self.emit("  }")
        self.protected.discard(i)
        self.emit('  call io.print("\\n");')

    def gen_call_helper(self) -> None:
        if not self.helpers:
            return
        self.feature("helpers")
        h = self.choice(self.helpers)
        name = h["name"]
        args = []
        for ty in h["params"]:
            args.append(self.gen_expr(ty, 1))
        if h["ret"] == "unit":
            self.emit(f"  call {name}({', '.join(args)});")
        else:
            v = self.fresh("r")
            self.emit(f"  let {v}: {h['ret']} = {name}({', '.join(args)});")
            self.define(v, h["ret"])
            self.emit(f"  call io.print({v}, \"\\n\");")

    def gen_block_body(self, depth: int, max_stmts: int = 5) -> None:
        n = self.rint(1, max_stmts)
        for _ in range(n):
            if depth > 2:
                choices = ["let", "set", "print"]
            else:
                choices = ["let", "set", "print", "if", "while", "let", "set"]
            if depth <= 1 and self.chance(0.2):
                choices.append("vec")
            if depth <= 1 and self.chance(0.15):
                choices.append("map")
            if depth <= 1 and self.chance(0.15):
                choices.append("buf")
            if depth <= 1 and self.chance(0.15):
                choices.append("str")
            if depth <= 1 and self.chance(0.18):
                choices.append("enum")
            if depth <= 1 and self.chance(0.15):
                choices.append("array")
            if depth <= 1 and self.chance(0.12):
                choices.append("region")
            if depth <= 1 and self.chance(0.12):
                choices.append("struct")
            if depth <= 1 and self.chance(0.12):
                choices.append("provider")
            if depth <= 1 and self.chance(0.12):
                choices.append("floats")
            if depth <= 1 and self.chance(0.12):
                choices.append("casts")
            if depth <= 1 and self.chance(0.12):
                choices.append("break_cont")
            if depth <= 1 and self.chance(0.12):
                choices.append("frozen_mem")
            if depth <= 1 and self.chance(0.10):
                choices.append("sort")
            if depth <= 1 and self.helpers and self.chance(0.15):
                choices.append("call")
            kind = self.choice(choices)
            if kind == "let":
                self.gen_let()
            elif kind == "set":
                self.gen_set()
            elif kind == "print":
                self.gen_print()
            elif kind == "if":
                self.gen_if(depth)
            elif kind == "while":
                self.gen_while(depth)
            elif kind == "vec":
                self.gen_vec_block()
            elif kind == "map":
                self.gen_map_block()
            elif kind == "buf":
                self.gen_buf_block()
            elif kind == "str":
                self.gen_str_block()
            elif kind == "enum":
                self.gen_match_enum_block()
            elif kind == "array":
                self.gen_array_block()
            elif kind == "region":
                self.gen_region_block()
            elif kind == "struct":
                self.gen_struct_block()
            elif kind == "provider":
                self.gen_provider_block()
            elif kind == "floats":
                self.gen_float_block()
            elif kind == "casts":
                self.gen_casts_block()
            elif kind == "break_cont":
                self.gen_break_cont_block()
            elif kind == "frozen_mem":
                self.gen_frozen_mem_block()
            elif kind == "sort":
                self.gen_sort_block()
            elif kind == "byte":
                self.gen_byte_block()
            elif kind == "math":
                self.gen_math_block()
            elif kind == "call":
                self.gen_call_helper()

    def gen_helper(self) -> dict:
        self.feature("helpers")
        name = self.fresh("f")
        ty = self.choice(self.INT_TYPES + ["bool", "f32", "f64"])
        nparams = self.rint(1, 3)
        params = []
        ptys = []
        for i in range(nparams):
            pname = f"p{i}"
            params.append(f"{pname}: {ty}")
            ptys.append(ty)
        ret_ty = self.choice([ty, "unit"])
        lines = [f"fn {name}({', '.join(params)}) -> {ret_ty} {{"]
        pnames = [f"p{i}" for i in range(nparams)]
        if ret_ty == "unit":
            compare = f"{pnames[0]} == {pnames[0]}"
            for p in pnames[1:]:
                compare = f"({compare}) and ({p} == {p})"
            lines.append(f"  let _r: bool = {compare};")
            lines.append("  ret ();")
        else:
            if ty == "bool":
                expr = pnames[0]
                for p in pnames[1:]:
                    expr = f"({expr} and {p})"
            elif ty in self.FLOAT_TYPES:
                expr = pnames[0]
                for p in pnames[1:]:
                    op = self.choice(["+", "-", "*"])
                    expr = f"({expr} {op} {p})"
            else:
                expr = pnames[0]
                for p in pnames[1:]:
                    op = self.choice(["+%", "-%", "*%"])
                    expr = f"({expr} {op} {p})"
            lines.append(f"  ret {expr};")
        lines.append("}")
        self.funcs.append("\n".join(lines))
        h = {"name": name, "params": ptys, "ret": ty if ret_ty != "unit" else "unit"}
        return h

    def generate(self) -> str:
        self.lines = []
        self.funcs = []
        self.name_n = 0
        self.helpers = []
        self.features = set()
        self.protected = set()
        self.used_modules = {"io", "time"}
        self.scope = []

        prelude = (
            "struct Pair {\n"
            "  x: i64,\n"
            "  y: i64\n"
            "}\n\n"
            "struct Calls {\n"
            "  p: Pair,\n"
            "  read: fn(view Pair) -> i64,\n"
            "  bump: fn(mut Pair, i64) -> i64\n"
            "}\n\n"
            "enum Op {\n"
            "  Add(i64),\n"
            "  Sub(i64),\n"
            "  Neg\n"
            "}\n\n"
            "fn read_pair(p: view Pair) -> i64 {\n"
            "  ret p.x +% p.y;\n"
            "}\n\n"
            "fn bump_pair(p: mut Pair, by: i64) -> i64 {\n"
            "  set p.x = p.x +% by;\n"
            "  ret p.x;\n"
            "}\n\n"
            "fn apply_view(f: fn(view Pair) -> i64, p: Pair) -> i64 {\n"
            "  ret f(p);\n"
            "}\n\n"
            "fn apply_mut(f: fn(mut Pair, i64) -> i64, p: mut Pair, by: i64) -> i64 {\n"
            "  ret f(mut p, by);\n"
            "}\n\n"
            "fn call_read(c: view Calls) -> i64 {\n"
            "  ret c.read(c.p);\n"
            "}\n\n"
            "fn call_value(c: view Calls) -> i64 {\n"
            "  let f: fn(view Pair) -> i64 = c.read;\n"
            "  ret f(c.p);\n"
            "}\n\n"
            "fn call_bump(c: mut Calls, by: i64) -> i64 {\n"
            "  ret c.bump(mut c.p, by);\n"
            "}\n\n"
            "fn prov_val(s: view Pair) -> i64 provider {\n"
            "  ret s.x +% 1;\n"
            "}\n\n"
            "fn prov_tick(s: mut Pair, by: i64) -> i64 provider {\n"
            "  set s.x = s.x +% by;\n"
            "  ret s.x;\n"
            "}\n\n"
            "fn prov_clock(s: view Pair) -> i64 provider {\n"
            "  let _t: u64 = time.mono();\n"
            "  ret s.y;\n"
            "}\n\n"
            "fn cmp_i64(a: i64, b: i64) -> i32 {\n"
            "  if a < b { ret -1; }\n"
            "  if a > b { ret 1; }\n"
            "  ret 0;\n"
            "}\n\n"
            "fn frozen_sum(f: Frozen[Vec[i64]]) -> i64 {\n"
            "  let t: i64 = 0 as i64;\n"
            "  let i: u64 = 0 as u64;\n"
            "  while i < f.len {\n"
            "    set t = t +% f[i];\n"
            "    set i = i + 1 as u64;\n"
            "  }\n"
            "  ret t;\n"
            "}\n\n"
            "fn apply_op(x: i64, op: Op) -> i64 {\n"
            "  match op {\n"
            "    Add(n) => { ret x +% n; },\n"
            "    Sub(n) => { ret x -% n; },\n"
            "    Neg => { ret (0 as i64 -% x); }\n"
            "  }\n"
            "}\n\n"
        )

        nhelpers = self.rint(0, 3)
        for _ in range(nhelpers):
            self.helpers.append(self.gen_helper())

        self.push_scope()
        self.emit("fn main() -> i32 {")
        # seed a few vars across widths/floats/bool
        for ty, name in [
            ("i64", "seed"), ("i32", "si"), ("u64", "su"), ("u8", "bu"),
            ("i8", "bi"), ("u16", "sh"), ("bool", "flag"), ("f64", "fd"),
            ("f32", "ff"),
        ]:
            self.emit(f"  let {name}: {ty} = {self.gen_expr(ty, 0)};")
            self.define(name, ty)

        # Always exercise floats, casts and a small fixed capability shape.
        self.gen_float_block()
        self.gen_casts_block()
        if self.chance(0.65):
            self.gen_struct_block()
        if self.chance(0.65):
            self.gen_provider_block()

        nstmts = self.rint(4, 12)
        for _ in range(nstmts):
            choices = ["let", "set", "print", "if", "while", "let"]
            if self.chance(0.15):
                choices.append("vec")
            if self.chance(0.12):
                choices.append("map")
            if self.chance(0.12):
                choices.append("buf")
            if self.chance(0.12):
                choices.append("str")
            if self.chance(0.15):
                choices.append("enum")
            if self.chance(0.12):
                choices.append("array")
            if self.chance(0.10):
                choices.append("region")
            if self.chance(0.10):
                choices.append("struct")
            if self.chance(0.10):
                choices.append("provider")
            if self.chance(0.10):
                choices.append("floats")
            if self.chance(0.10):
                choices.append("casts")
            if self.chance(0.10):
                choices.append("break_cont")
            if self.chance(0.10):
                choices.append("frozen_mem")
            if self.chance(0.08):
                choices.append("sort")
            if self.chance(0.08):
                choices.append("byte")
            if self.chance(0.08):
                choices.append("math")
            if self.helpers and self.chance(0.15):
                choices.append("call")
            kind = self.choice(choices)
            if kind == "let":
                self.gen_let()
            elif kind == "set":
                self.gen_set()
            elif kind == "print":
                self.gen_print()
            elif kind == "if":
                self.gen_if(0)
            elif kind == "while":
                self.gen_while(0)
            elif kind == "vec":
                self.gen_vec_block()
            elif kind == "map":
                self.gen_map_block()
            elif kind == "buf":
                self.gen_buf_block()
            elif kind == "str":
                self.gen_str_block()
            elif kind == "enum":
                self.gen_match_enum_block()
            elif kind == "array":
                self.gen_array_block()
            elif kind == "region":
                self.gen_region_block()
            elif kind == "struct":
                self.gen_struct_block()
            elif kind == "provider":
                self.gen_provider_block()
            elif kind == "floats":
                self.gen_float_block()
            elif kind == "casts":
                self.gen_casts_block()
            elif kind == "break_cont":
                self.gen_break_cont_block()
            elif kind == "frozen_mem":
                self.gen_frozen_mem_block()
            elif kind == "sort":
                self.gen_sort_block()
            elif kind == "byte":
                self.gen_byte_block()
            elif kind == "math":
                self.gen_math_block()
            elif kind == "call":
                self.gen_call_helper()

        self.emit('  call io.print("done\\n");')
        if self.chance(0.15):
            self.gen_trap_block()
        self.emit("  let _rc: i64 = seed;")
        self.emit("  if flag { set _rc = _rc +% 1 as i64; }")
        self.emit("  if _rc < 0 as i64 { set _rc = 0 as i64 -% _rc; }")
        self.emit("  ret ((_rc % 100 as i64) as i32);")
        self.emit("}")
        self.pop_scope()

        header = "\n".join(f"use {m};" for m in sorted(self.used_modules)) + "\n\n"
        parts = [header, prelude]
        if self.funcs:
            parts.append("\n\n".join(self.funcs) + "\n\n")
        parts.append("\n".join(self.lines) + "\n")
        return "".join(parts)


def save_failure(outdir: Path, index: int, src: str, result: dict, opt: str, seed: int) -> Path:
    outdir.mkdir(parents=True, exist_ok=True)
    base = outdir / f"case_{seed}_{index:05d}"
    src_path = base.with_suffix(".bh")
    src_path.write_text(src, encoding="utf-8")
    meta = []
    meta.append(f"seed={seed} index={index} opt={opt}")
    meta.append(f"status={result['status']}")
    meta.append(f"why={result.get('why','')}")
    c = result.get("c", {})
    a = result.get("asm", {})
    meta.append(f"c_exit={c.get('exit')}")
    meta.append(f"asm_exit={a.get('exit')}")
    meta.append(f"c_trap={c.get('trap')!r}")
    meta.append(f"asm_trap={a.get('trap')!r}")
    meta.append("=== c_stdout ===")
    meta.append(repr(c.get("stdout", b"")))
    meta.append("=== asm_stdout ===")
    meta.append(repr(a.get("stdout", b"")))
    meta.append("=== c_stderr ===")
    meta.append(c.get("stderr", b"").decode("utf-8", "replace"))
    meta.append("=== asm_stderr ===")
    meta.append(a.get("stderr", b"").decode("utf-8", "replace"))
    (base.with_suffix(".txt")).write_text("\n".join(meta), encoding="utf-8")
    return src_path


def minimum_count(iterations: int, percent: int) -> int:
    if iterations <= 0:
        return 0
    return max(1, (iterations * percent + 99) // 100)


def selftest() -> int:
    """Prove the generator is valid and classification cannot report false ok."""
    ok = True
    checks = 0

    def check(cond, label: str, detail: str = "") -> None:
        nonlocal ok, checks
        checks += 1
        if not cond:
            ok = False
            print(f"FAIL {label}" + (f": {detail}" if detail else ""))

    check(int_literal(-5, "i64") == "(0 as i64 - 5 as i64)",
          "negative literal spelling", int_literal(-5, "i64"))
    check(not re.search(r"-\d+\s+as\s+i64", int_literal(-5, "i64")),
          "no unary minus before cast", int_literal(-5, "i64"))
    check(minimum_count(0, MIN_VALID_PERCENT) == 0, "coverage min for zero")
    check(minimum_count(5, MIN_VALID_PERCENT) == 5, "coverage min valid rate")
    check(minimum_count(10, MIN_COMPARE_PERCENT) == 8, "coverage min compare rate")

    def done(rc: int, stdout: bytes = b"", stderr: bytes = b""):
        return subprocess.CompletedProcess([], rc, stdout, stderr)

    cases = [
        ("diagnostic", done(1, b"", b"error[E0001] x.bh:1:1: expected `=`\n"),
         "compile_error", b""),
        ("nonzero program exit", done(1, b"hi\n", b""), "ok", b""),
        ("program exit code 3", done(3, b"hi\n", b""), "ok", b""),
        ("normal exit", done(0, b"hi\n", b""), "ok", b""),
        ("unsupported", done(3, b"", b"error: " + UNSUPPORTED + b"\n"),
         "unsupported", b""),
        ("internal error", done(3, b"", b"boofhead: internal error: cannot run\n"),
         "broken", b""),
        ("signal", done(139, b"", b""), "crash", b""),
        ("compiler killed", done(-11, b"", b""), "broken", b""),
        ("trap", done(101, b"", b"trap: T0001 bounds at x.bh:1:1\n"),
         "trap", b"T0001"),
        ("constant trap diagnostic",
         done(1, b"", b"error[E0108] x.bh:1:1: constant expression traps T0002 overflow\n"),
         "compile_error", b""),
    ]
    for label, result, status, trap in cases:
        got = classify_done(result)
        check(got["status"] == status, f"classify {label}",
              f"got {got['status']} want {status}")
        check(got.get("trap", b"") == trap, f"classify trap {label}",
              f"got {got.get('trap', b'')!r} want {trap!r}")

    if not COMPILER.exists():
        print("FAIL compiler missing: ./boofhead not found")
        return 3

    bad_assign = re.compile(r"\bset\s+[A-Za-z_]\w*\s*(?:\+=|-=|\*=|/=)")
    bad_neg_cast = re.compile(r"-\d+\s+as\s+(?:i64|i32|u64|u8)\b")
    rng = random.Random(24)
    with tempfile.TemporaryDirectory() as td:
        case_path = Path(td) / "case.bh"
        for i in range(30):
            gen = Gen(random.Random(rng.randint(0, 2**63 - 1)))
            src = gen.generate()
            check(not bad_assign.search(src), f"generator assign syntax #{i}")
            check(not bad_neg_cast.search(src), f"generator negative cast #{i}")
            case_path.write_text(src, encoding="utf-8")
            r = run([COMPILER, "check", str(case_path)], ROOT)
            detail = r.stderr.decode("utf-8", "replace").splitlines()
            check(r.returncode == 0, f"generator check #{i}",
                  detail[0] if detail else f"exit {r.returncode}")

        # Feature-class coverage over a larger pure-generation sample.
        feature_counts = {}
        for seed in range(120):
            gen = Gen(random.Random(1000 + seed))
            src = gen.generate()
            for f in gen.features:
                feature_counts[f] = feature_counts.get(f, 0) + 1
            if "provider_fn" in gen.features:
                check("provider" in src, f"provider feature source #{seed}")
            if "callable_fields" in gen.features:
                check("Calls {" in src or ".read(" in src or "call_read" in src,
                      f"callable feature source #{seed}")
        required = {
            "floats", "casts", "bool_ops", "wrapping_ops", "bounded_loops",
            "arrays", "structs", "enums_match", "vec", "map", "str_buf",
            "regions", "views", "fnptr_modes", "callable_fields", "provider_fn",
            "capability_injection", "helpers", "traps", "break_cont",
            "frozen_mem", "sort_builtin",
        }
        missing = sorted(f for f in required if feature_counts.get(f, 0) == 0)
        check(not missing, "generator feature coverage",
              f"missing {missing}; have {sorted(feature_counts)}")
        check(feature_counts.get("traps", 0) > 0,
              "generator emits trap programs",
              f"traps={feature_counts.get('traps', 0)}")

        invalid = Path(td) / "invalid.bh"
        invalid.write_text("fn main() -> i32 { set x += 1; ret 0; }\n",
                           encoding="utf-8")
        got = observe(invalid, "c", "0")
        check(got["status"] == "compile_error", "observe compile error",
              got["status"])
        cmp_bad = compare(invalid, "0")
        check(cmp_bad["status"] == "invalid" and not cmp_bad.get("asm"),
              "compare rejects invalid candidate", cmp_bad["status"])

        exit1 = Path(td) / "exit1.bh"
        exit1.write_text(
            'use io;\nfn main() -> i32 { call io.print("hi\\n"); ret 1; }\n',
            encoding="utf-8")
        got = observe(exit1, "c", "0")
        check(got["status"] == "ok" and got["exit"] == 1,
              "observe program exit 1", f"{got['status']} exit={got['exit']}")
        cmp_ok = compare(exit1, "0")
        check(cmp_ok["status"] == "ok", "compare valid program", cmp_ok["status"])

        trap_src = Path(td) / "trap.bh"
        trap_src.write_text(
            'use io;\nuse vec;\nfn main() -> i32 {\n'
            '  let v: Vec[i64] = vec.init();\n'
            '  call io.print(v[0], "\\n");\n'
            '  ret 0;\n}\n', encoding="utf-8")
        got = observe(trap_src, "c", "0")
        check(got["status"] == "trap" and got["trap"] == b"T0001",
              "observe trap", f"{got['status']} trap={got.get('trap')!r}")

        cache_src = Path(td) / "cache_drop.bh"
        cache_src.write_text(
            "use io;\nuse mem;\nfn main() -> i32 {\n"
            "  let a: i64 = 11 as i64;\n"
            "  let b: i64 = 22 as i64;\n"
            "  let c: i64 = 33 as i64;\n"
            "  let d: i64 = 44 as i64;\n"
            "  let e: i64 = 55 as i64;\n"
            "  call mem.swap(mut a, mut b);\n"
            "  let f: i64 = 66 as i64;\n"
            '  call io.print(a, " ", b, " ", c, " ", d, " ", e, " ", f, "\\n");\n'
            "  ret 0;\n}\n", encoding="utf-8")
        cmp_cache = compare(cache_src, "2")
        check(cmp_cache["status"] == "ok"
              and cmp_cache.get("c", {}).get("stdout") == b"22 11 33 44 55 66\n",
              "asm opt2 cache-drop regression", str(cmp_cache)[:240])

        # A timeout must kill descendants too, not leave a compiled program running.
        if os.name == "posix":
            pidfile = Path(td) / "child.pid"
            script = (
                "import subprocess, sys, time\n"
                "child = subprocess.Popen([sys.executable, '-c', "
                "'import time; time.sleep(60)'])\n"
                "open(sys.argv[1], 'w').write(str(child.pid))\n"
                "time.sleep(60)\n"
            )
            timed_out = False
            try:
                run([sys.executable, "-c", script, str(pidfile)], ROOT,
                    timeout=1.0)
            except Failure:
                timed_out = True
            child_pid = int(pidfile.read_text()) if pidfile.exists() else 0
            gone = child_pid > 0
            if gone:
                deadline = time.monotonic() + 1.0
                while time.monotonic() < deadline:
                    try:
                        os.kill(child_pid, 0)
                    except ProcessLookupError:
                        break
                    except OSError:
                        break
                    time.sleep(0.02)
                else:
                    gone = False
                if gone:
                    try:
                        os.kill(child_pid, 0)
                        gone = False
                    except OSError:
                        pass
            check(timed_out, "timeout raises Failure")
            check(gone, "timeout kills descendant process tree")

    verdict = "PASS" if ok else "FAIL"
    print(f"fuzz_asm selftest: {checks} checks, {verdict}")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="fuzz_asm.py", description=__doc__)
    ap.add_argument("--iterations", type=int, default=200, help="number of programs to generate")
    ap.add_argument("--seed", type=int, default=1, help="random seed")
    ap.add_argument("--opt", default="0", choices=["0", "1", "2"], help="asm opt level")
    ap.add_argument("--keep", action="store_true", help="keep generated programs under build/fuzz_asm/keep/")
    ap.add_argument("--outdir", default=str(ROOT / "build" / "fuzz_asm"), help="output directory for failures/kept cases")
    ap.add_argument("--jobs", type=int, default=1, help="parallel programs (default 1)")
    ap.add_argument("--selftest", action="store_true", help="run generator and classification self-tests")
    try:
        opts = ap.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3

    if opts.selftest:
        return selftest()

    if not COMPILER.exists():
        sys.stderr.write("fuzz_asm: ./boofhead not found; run from repo root\n")
        return 3

    rng = random.Random(opts.seed)
    child_seeds = [rng.randint(0, 2**63 - 1) for _ in range(opts.iterations)]
    outdir = Path(opts.outdir)
    failures_dir = outdir / "failures"
    invalid_dir = outdir / "invalid"
    keep_dir = outdir / "keep"
    case_dir = outdir / "tmp"
    case_dir.mkdir(parents=True, exist_ok=True)

    status_names = (
        "ok", "trap", "mismatch", "unsupported", "invalid",
        "c_broken", "asm_broken", "asm_crash",
    )
    counts = {name: 0 for name in status_names}
    reasons: dict[str, int] = {}
    started = time.monotonic()

    def run_one(i: int):
        gen = Gen(random.Random(child_seeds[i]))
        src = gen.generate()
        case_path = case_dir / f"case_{opts.seed}_{i:05d}.bh"
        case_path.write_text(src, encoding="utf-8")
        try:
            result = compare(case_path, opts.opt)
        except Failure as exc:
            return i, src, None, case_path, str(exc)
        return i, src, result, case_path, None

    def handle(i: int, src: str, result, case_path: Path, error) -> bool:
        nonlocal started
        if error is not None:
            sys.stderr.write(f"fuzz_asm: {error}\n")
            return False
        status = result["status"]
        counts[status] = counts.get(status, 0) + 1

        if status == "unsupported":
            reason = result.get("why", "unknown")
            reason = reason.split("\n")[0][:120]
            reasons[reason] = reasons.get(reason, 0) + 1
        elif status == "invalid":
            p = save_failure(invalid_dir, i, src, result, opts.opt, opts.seed)
            print(f"INVALID #{i}: {result.get('why', 'compile failed').splitlines()[0]}")
            print(f"  saved: {p}")
            reason = result.get("why", "unknown").split("\n")[0][:120]
            reasons[f"invalid: {reason}"] = reasons.get(f"invalid: {reason}", 0) + 1
        elif status in ("mismatch", "asm_broken", "asm_crash"):
            p = save_failure(failures_dir, i, src, result, opts.opt, opts.seed)
            print(f"{status.upper()} #{i}: {result['why']}")
            print(f"  saved: {p}")
        elif status == "c_broken":
            if opts.keep:
                keep_dir.mkdir(parents=True, exist_ok=True)
                (keep_dir / f"c_broken_{opts.seed}_{i:05d}.bh").write_text(src, encoding="utf-8")
            reason = result.get("why", "unknown").split("\n")[0][:120]
            reasons[f"c_broken: {reason}"] = reasons.get(f"c_broken: {reason}", 0) + 1
        else:
            if opts.keep:
                keep_dir.mkdir(parents=True, exist_ok=True)
                (keep_dir / f"{status}_{opts.seed}_{i:05d}.bh").write_text(src, encoding="utf-8")

        if not opts.keep:
            try:
                case_path.unlink()
            except OSError:
                pass
        return True

    done = 0
    jobs = max(1, opts.jobs)
    if jobs == 1:
        for i in range(opts.iterations):
            i, src, result, case_path, error = run_one(i)
            if not handle(i, src, result, case_path, error):
                return 3
            done += 1
            if done % 50 == 0 or done == opts.iterations:
                elapsed = time.monotonic() - started
                print(
                    f"[{done}/{opts.iterations}] ok={counts['ok']} trap={counts['trap']} "
                    f"mismatch={counts['mismatch']} unsupported={counts['unsupported']} "
                    f"invalid={counts['invalid']} c_broken={counts['c_broken']} "
                    f"asm_broken={counts['asm_broken']} asm_crash={counts['asm_crash']} "
                    f"({elapsed:.1f}s)"
                )
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = [pool.submit(run_one, i) for i in range(opts.iterations)]
            for fut in as_completed(futures):
                try:
                    i, src, result, case_path, error = fut.result()
                except Exception as exc:  # pragma: no cover
                    sys.stderr.write(f"fuzz_asm: tooling error: {exc}\n")
                    return 3
                if not handle(i, src, result, case_path, error):
                    return 3
                done += 1
                if done % 50 == 0 or done == opts.iterations:
                    elapsed = time.monotonic() - started
                    print(
                        f"[{done}/{opts.iterations}] ok={counts['ok']} trap={counts['trap']} "
                        f"mismatch={counts['mismatch']} unsupported={counts['unsupported']} "
                        f"invalid={counts['invalid']} c_broken={counts['c_broken']} "
                        f"asm_broken={counts['asm_broken']} asm_crash={counts['asm_crash']} "
                        f"({elapsed:.1f}s)"
                    )

    elapsed = time.monotonic() - started
    valid = opts.iterations - counts["invalid"]
    compared = (counts["ok"] + counts["trap"] + counts["mismatch"]
                + counts["asm_crash"])
    min_valid = minimum_count(opts.iterations, MIN_VALID_PERCENT)
    min_compared = minimum_count(opts.iterations, MIN_COMPARE_PERCENT)
    valid_ok = valid >= min_valid
    compare_ok = compared >= min_compared
    print("---")
    print(f"seed={opts.seed} opt={opts.opt} iterations={opts.iterations} elapsed={elapsed:.1f}s")
    for k in status_names:
        print(f"{k}: {counts.get(k, 0)}")
    print(f"valid: {valid}/{opts.iterations} (min {min_valid}: "
          f"{'PASS' if valid_ok else 'FAIL'})")
    print(f"compared: {compared} (min {min_compared}: "
          f"{'PASS' if compare_ok else 'FAIL'})")
    if reasons:
        print("reasons:")
        for r, n in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))[:15]:
            print(f"  {n:4d}  {r}")

    if counts["mismatch"] or counts["asm_broken"] or counts["asm_crash"]:
        return 1
    if not valid_ok or not compare_ok:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
