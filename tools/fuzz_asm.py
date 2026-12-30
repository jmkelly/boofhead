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
  python3 tools/fuzz_asm.py --selftest

Exit codes: 0 no mismatches, 1 a mismatch or runtime crash, 3 a tooling failure
(including a failed validity/comparison coverage assertion).
"""

from __future__ import annotations

import argparse
import os
import random
import re
import subprocess
import sys
import tempfile
import time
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


def run(argv: list, cwd: Path, stdin: bytes = b"") -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [str(arg) for arg in argv],
            cwd=str(cwd),
            input=stdin,
            capture_output=True,
            timeout=TIMEOUT,
            env={**os.environ},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}") from exc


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
    def __init__(self, rng: random.Random):
        self.rng = rng
        self.lines: list[str] = []
        self.funcs: list[str] = []
        self.name_n = 0
        self.consts: list[str] = []
        # pools of available variables by type in current scope
        self.scope: list[dict[str, str]] = []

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
                if ty in tys:
                    out.append(name)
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
        return ["i64", "i32", "u64", "u8", "bool"]

    def int_lit(self, ty: str) -> str:
        if ty == "bool":
            return self.choice(["true", "false"])
        if ty == "u8":
            return int_literal(self.rint(0, 255), ty)
        if ty == "u64":
            return int_literal(self.rint(0, 200), ty)
        if ty == "i32":
            return int_literal(self.rint(-100, 100), ty)
        # i64
        return int_literal(self.rint(-200, 200), ty)

    def small_int_lit(self, ty: str) -> str:
        # keep small to avoid div0 in generated ops; used as operands
        if ty == "bool":
            return self.choice(["true", "false"])
        if ty == "u8":
            return int_literal(self.rint(0, 20), ty)
        if ty == "u64":
            return int_literal(self.rint(0, 20), ty)
        if ty == "i32":
            return int_literal(self.rint(-20, 20), ty)
        return int_literal(self.rint(-20, 20), ty)

    def gen_int_expr(self, ty: str, depth: int = 0) -> str:
        if ty == "bool":
            return self.gen_bool_expr(depth)
        if depth > 2 or self.chance(0.35):
            v = self.pick_var(ty)
            if v is not None and self.chance(0.7):
                return v
            return self.small_int_lit(ty)
        # Wrapping ops keep generated programs from trapping at runtime or
        # failing the constant-expression trap check (E0108).
        op = self.choice(["+%", "-%", "*%", "+%", "-%"])
        a = self.gen_int_expr(ty, depth + 1)
        b = self.gen_int_expr(ty, depth + 1)
        return f"({a} {op} {b})"

    def gen_bool_expr(self, depth: int = 0) -> str:
        if depth > 2 or self.chance(0.4):
            v = self.pick_var("bool")
            if v is not None and self.chance(0.5):
                return v
            if self.chance(0.3):
                # comparison
                ity = self.choice(["i64", "i32", "u64", "u8"])
                a = self.gen_int_expr(ity, depth + 1)
                b = self.gen_int_expr(ity, depth + 1)
                op = self.choice(["==", "!=", "<", "<=", ">", ">="])
                return f"({a} {op} {b})"
            return self.choice(["true", "false"])
        op = self.choice(["and", "or"])
        a = self.gen_bool_expr(depth + 1)
        b = self.gen_bool_expr(depth + 1)
        return f"({a} {op} {b})"

    def emit(self, line: str) -> None:
        self.lines.append(line)

    # --- statement generation ---
    def gen_let(self) -> None:
        ty = self.choice(["i64", "i32", "u64", "u8", "bool"])
        name = self.fresh("x")
        expr = self.gen_int_expr(ty)
        self.emit(f"  let {name}: {ty} = {expr};")
        self.define(name, ty)

    def gen_set(self) -> None:
        ty = self.choice(["i64", "i32", "u64", "u8", "bool"])
        v = self.pick_var(ty)
        if v is None:
            self.gen_let()
            return
        if ty == "bool":
            expr = self.gen_bool_expr(0)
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
        # bounded loop
        ty = self.choice(["i64", "i32", "u64"])
        idx = self.fresh("i")
        limit = self.rint(1, 6)
        if ty == "u64":
            self.emit(f"  let {idx}: u64 = 0 as u64;")
            self.emit(f"  while {idx} < {limit} as u64 {{")
        elif ty == "i32":
            self.emit(f"  let {idx}: i32 = 0 as i32;")
            self.emit(f"  while {idx} < {limit} as i32 {{")
        else:
            self.emit(f"  let {idx}: i64 = 0 as i64;")
            self.emit(f"  while {idx} < {limit} as i64 {{")
        self.push_scope()
        self.define(idx, ty)
        self.gen_block_body(depth + 1, max_stmts=3)
        if ty == "u64":
            self.emit(f"    set {idx} = {idx} + 1 as u64;")
        elif ty == "i32":
            self.emit(f"    set {idx} = {idx} + 1 as i32;")
        else:
            self.emit(f"    set {idx} = {idx} + 1 as i64;")
        self.pop_scope()
        self.emit("  }")

    def gen_print(self) -> None:
        # print some vars/values
        parts = []
        n = self.rint(1, 3)
        for _ in range(n):
            ty = self.choice(["i64", "i32", "u64", "u8", "bool", "str"])
            if ty == "str":
                parts.append('"' + self.choice(["a", "b", "x", "hello", ""]) + '"')
            else:
                v = self.pick_var(ty)
                if v is not None and self.chance(0.7):
                    parts.append(v)
                elif ty == "bool":
                    parts.append(self.choice(["true", "false"]))
                elif ty == "u8":
                    parts.append(f"({int_literal(self.rint(0, 50), ty)})")
                elif ty == "u64":
                    parts.append(f"({int_literal(self.rint(0, 100), ty)})")
                elif ty == "i32":
                    parts.append(f"({int_literal(self.rint(-50, 50), ty)})")
                else:
                    parts.append(int_literal(self.rint(-100, 100), ty))
        # separate with spaces
        args = []
        for i, p in enumerate(parts):
            if i > 0:
                args.append('" "')
            args.append(p)
        args.append('"\\n"')
        self.emit(f"  call io.print({', '.join(args)});")

    def gen_vec_block(self) -> None:
        self.used_modules.add("vec")
        elem_ty = self.choice(["i64", "i32", "u64"])
        vname = self.fresh("v")
        self.emit(f"  let {vname}: Vec[{elem_ty}] = vec.init();")
        self.define(vname, f"Vec[{elem_ty}]")
        count = self.rint(0, 5)
        for _ in range(count):
            val = self.gen_int_expr(elem_ty, 1)
            self.emit(f"  call vec.push(mut {vname}, {val});")
        # read back
        if count > 0 and self.chance(0.8):
            idx_name = self.fresh("vi")
            if elem_ty == "u64":
                self.emit(f"  let {idx_name}: u64 = 0 as u64;")
                self.emit(f"  while {idx_name} < {vname}.len {{")
                self.push_scope()
                self.define(idx_name, "u64")
                acc = self.fresh("acc")
                self.emit(f"    let {acc}: {elem_ty} = {vname}[{idx_name}];")
                self.define(acc, elem_ty)
                self.emit(f"    call io.print({acc}, \"\\n\");")
                self.emit(f"    set {idx_name} = {idx_name} + 1 as u64;")
                self.pop_scope()
                self.emit("  }")
            else:
                self.emit(f"  let {idx_name}: u64 = 0 as u64;")
                self.emit(f"  while {idx_name} < {vname}.len {{")
                self.push_scope()
                self.define(idx_name, "u64")
                acc = self.fresh("acc")
                self.emit(f"    let {acc}: {elem_ty} = {vname}[{idx_name}];")
                self.define(acc, elem_ty)
                self.emit(f"    call io.print({acc}, \"\\n\");")
                self.emit(f"    set {idx_name} = {idx_name} + 1 as u64;")
                self.pop_scope()
                self.emit("  }")
        # len
        self.emit(f"  call io.print({vname}.len, \"\\n\");")

    def gen_map_block(self) -> None:
        self.used_modules.add("map")
        # Use str keys, i64 values for simplicity
        mname = self.fresh("m")
        self.emit(f"  let {mname}: Map[str, i64] = map.init();")
        self.define(mname, "Map[str,i64]")
        keys = ["a", "b", "c", "d"]
        n = self.rint(0, 4)
        for k in keys[:n]:
            val = int_literal(self.rint(-10, 10), "i64")
            self.emit(f"  call map.set(mut {mname}, \"{k}\", {val});")
        # lookup
        for k in keys[: min(n + 1, 4)]:
            self.emit(f"  match map.get({mname}, \"{k}\") {{")
            self.emit(f"    Some(vv) => {{ call io.print(vv, \"\\n\"); }},")
            self.emit(f"    None => {{ call io.print(\"none\\n\"); }}")
            self.emit("  }")
        # has/del
        if n > 0 and self.chance(0.5):
            k = keys[0]
            self.emit(f"  if map.has({mname}, \"{k}\") {{ call io.print(\"has\\n\"); }}")
            dname = self.fresh("d")
            self.emit(f"  let {dname}: Opt[i64] = map.del(mut {mname}, \"{k}\");")
            self.emit(f"  if map.has({mname}, \"{k}\") {{ call io.print(\"has2\\n\"); }} else {{ call io.print(\"gone\\n\"); }}")

    def gen_buf_block(self) -> None:
        self.used_modules.add("buf")
        bname = self.fresh("b")
        self.emit(f"  let {bname}: Buf = buf.init();")
        self.define(bname, "Buf")
        for _ in range(self.rint(1, 4)):
            kind = self.choice(["str", "u64", "i64"])
            if kind == "str":
                s = self.choice(["hi", "x", "yo", "123"])
                self.emit(f"  call buf.push_str(mut {bname}, \"{s}\");")
            elif kind == "u64":
                self.emit(f"  call buf.push_u64(mut {bname}, {self.rint(0, 100)} as u64);")
            else:
                self.emit(f"  call buf.push_i64(mut {bname}, {int_literal(self.rint(-50, 50), 'i64')});")
        self.emit(f"  call io.print(buf.str({bname}), \"\\n\");")

    def gen_str_block(self) -> None:
        self.used_modules.add("str")
        sname = self.fresh("s")
        val = self.choice(["hello world", "abc", "a b c", "test", ""])
        self.emit(f"  let {sname}: str = \"{val}\";")
        self.define(sname, "str")
        # eq
        other = self.choice(["hello world", "abc", "nope", ""])
        self.emit(f"  if str.eq({sname}, \"{other}\") {{ call io.print(\"eq\\n\"); }} else {{ call io.print(\"ne\\n\"); }}")
        # find
        needle = self.choice(["l", "a", "z", " "])
        self.emit(f"  match str.find({sname}, \"{needle}\") {{")
        self.emit("    Some(i) => { call io.print(i, \"\\n\"); },")
        self.emit("    None => { call io.print(\"none\\n\"); }")
        self.emit("  }")
        # sub / trim when safe
        if val:
            a = self.rint(0, len(val))
            b = self.rint(a, len(val))
            subname = self.fresh("sub")
            self.emit(f"  let {subname}: str = str.sub({sname}, {a} as u64, {b} as u64);")
            self.emit(f"  call io.print({subname}, \"\\n\");")
        tname = self.fresh("trim")
        self.emit(f"  let {tname}: str = str.trim(\"  hi  \");")
        self.emit(f"  call io.print({tname}, \"\\n\");")

    def gen_struct_block(self) -> None:
        # define a local struct? can't define inside main in boofhead; structs are top-level.
        # Instead use tuple-like via existing helper funcs or just skip - handled at top level.
        pass

    def gen_match_enum_block(self) -> None:
        # uses top-level enum Op defined in program prelude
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

    def gen_call_helper(self) -> None:
        # call a generated helper function
        if not hasattr(self, "helpers") or not self.helpers:
            return
        h = self.choice(self.helpers)
        name = h["name"]
        args = []
        for ty in h["params"]:
            args.append(self.gen_int_expr(ty, 1))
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
            # sprinkle feature blocks only at top-ish level
            if depth <= 1 and self.chance(0.2):
                choices.append("vec")
            if depth <= 1 and self.chance(0.15):
                choices.append("map")
            if depth <= 1 and self.chance(0.15):
                choices.append("buf")
            if depth <= 1 and self.chance(0.15):
                choices.append("str")
            if depth <= 1 and self.chance(0.2):
                choices.append("enum")
            if depth <= 1 and self.chance(0.2) and getattr(self, "helpers", None):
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
            elif kind == "call":
                self.gen_call_helper()

    def gen_helper(self) -> dict:
        name = self.fresh("f")
        nparams = self.rint(1, 3)
        params = []
        ptys = []
        for i in range(nparams):
            ty = self.choice(["i64", "i32", "u64", "bool"])
            pname = f"p{i}"
            params.append(f"{pname}: {ty}")
            ptys.append(ty)
        ret_ty = self.choice(["i64", "i32", "u64", "bool", "unit"])
        lines = []
        lines.append(f"fn {name}({', '.join(params)}) -> {ret_ty} {{")
        # simple body
        if ret_ty == "unit":
            # maybe print something derived
            p0 = "p0"
            lines.append(f"  call io.print({p0}, \"\\n\");")
            lines.append("  ret ();")
        else:
            # compute a return
            expr_parts = []
            for i, ty in enumerate(ptys):
                if ty == ret_ty:
                    expr_parts.append(f"p{i}")
            if not expr_parts:
                # cast p0
                if ret_ty == "bool":
                    expr = "true"
                elif ret_ty == "u8":
                    expr = "0 as u8"
                elif ret_ty == "u64":
                    expr = "0 as u64"
                elif ret_ty == "i32":
                    expr = "0 as i32"
                else:
                    expr = "0 as i64"
                lines.append(f"  let _r: {ret_ty} = {expr};")
                lines.append("  ret _r;")
            else:
                if ret_ty == "bool":
                    if len(expr_parts) >= 2:
                        lines.append(f"  ret {expr_parts[0]} and {expr_parts[1]};")
                    else:
                        lines.append(f"  ret {expr_parts[0]};")
                else:
                    e = expr_parts[0]
                    for other in expr_parts[1:2]:
                        op = self.choice(["+%", "-%"])
                        e = f"({e} {op} {other})"
                    lines.append(f"  ret {e};")
        lines.append("}")
        self.funcs.append("\n".join(lines))
        return {"name": name, "params": ptys, "ret": ret_ty}

    def generate(self) -> str:
        self.lines = []
        self.funcs = []
        self.name_n = 0
        self.helpers = []
        self.used_modules = {"io"}

        # prelude
        # decide features
        want_vec = self.chance(0.6)
        want_map = self.chance(0.4)
        want_buf = self.chance(0.4)
        want_str = self.chance(0.4)

        # enum + apply helper to exercise match/codegen
        enum_def = (
            "enum Op {\n"
            "  Add(i64),\n"
            "  Sub(i64),\n"
            "  Neg\n"
            "}\n\n"
            "fn apply_op(x: i64, op: Op) -> i64 {\n"
            "  match op {\n"
            "    Add(n) => { ret x +% n; },\n"
            "    Sub(n) => { ret x -% n; },\n"
            "    Neg => { ret (0 as i64 -% x); }\n"
            "  }\n"
            "}\n\n"
        )

        # some helper funcs
        nhelpers = self.rint(0, 3)
        for _ in range(nhelpers):
            self.helpers.append(self.gen_helper())

        # main
        self.push_scope()
        self.emit("fn main() -> i32 {")
        # seed a few vars
        for ty, name, val in [
            ("i64", "seed", int_literal(self.rint(-20, 20), "i64")),
            ("i32", "si", int_literal(self.rint(-10, 10), "i32")),
            ("u64", "su", int_literal(self.rint(0, 20), "u64")),
            ("bool", "flag", self.choice(["true", "false"])),
        ]:
            self.emit(f"  let {name}: {ty} = {val};")
            self.define(name, ty)

        nstmts = self.rint(4, 12)
        for _ in range(nstmts):
            if self.scope:
                pass
            choices = ["let", "set", "print", "if", "while", "let"]
            if want_vec and self.chance(0.15):
                choices.append("vec")
            if want_map and self.chance(0.12):
                choices.append("map")
            if want_buf and self.chance(0.12):
                choices.append("buf")
            if want_str and self.chance(0.12):
                choices.append("str")
            if self.chance(0.15):
                choices.append("enum")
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
            elif kind == "call":
                self.gen_call_helper()

        # final deterministic output
        self.emit('  call io.print("done\\n");')
        # compute a return code from vars to exercise return
        self.emit("  let _rc: i64 = seed;")
        self.emit("  if flag { set _rc = _rc + 1 as i64; }")
        self.emit("  if _rc < 0 as i64 { set _rc = 0 as i64 - _rc; }")
        self.emit("  ret ((_rc % 100 as i64) as i32);")
        self.emit("}")
        self.pop_scope()

        # Import only the modules the generated body actually uses; unused
        # imports are rejected with E0205.
        header = "\n".join(f"use {m};" for m in sorted(self.used_modules)) + "\n\n"
        parts = [header, enum_def]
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
              f"got {got["status"]} want {status}")
        check(got.get("trap", b"") == trap, f"classify trap {label}",
              f"got {got.get("trap", b"")!r} want {trap!r}")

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
    outdir = Path(opts.outdir)
    failures_dir = outdir / "failures"
    invalid_dir = outdir / "invalid"
    keep_dir = outdir / "keep"

    status_names = (
        "ok", "trap", "mismatch", "unsupported", "invalid",
        "c_broken", "asm_broken", "asm_crash",
    )
    counts = {name: 0 for name in status_names}
    reasons: dict[str, int] = {}
    started = time.monotonic()

    for i in range(opts.iterations):
        gen = Gen(random.Random(rng.randint(0, 2**63 - 1)))
        src = gen.generate()
        case_dir = outdir / "tmp"
        case_dir.mkdir(parents=True, exist_ok=True)
        case_path = case_dir / f"case_{opts.seed}_{i:05d}.bh"
        case_path.write_text(src, encoding="utf-8")

        try:
            result = compare(case_path, opts.opt)
        except Failure as exc:
            sys.stderr.write(f"fuzz_asm: {exc}\n")
            return 3

        status = result["status"]
        counts[status] = counts.get(status, 0) + 1

        if status == "unsupported":
            reason = result.get("why", "unknown")
            # normalize a bit for grouping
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
            # Generated program triggers compiler/runtime issue on the C reference side.
            if opts.keep:
                keep_dir.mkdir(parents=True, exist_ok=True)
                (keep_dir / f"c_broken_{opts.seed}_{i:05d}.bh").write_text(src, encoding="utf-8")
            reason = result.get("why", "unknown").split("\n")[0][:120]
            reasons[f"c_broken: {reason}"] = reasons.get(f"c_broken: {reason}", 0) + 1
        else:
            # ok or matching trap
            if opts.keep:
                keep_dir.mkdir(parents=True, exist_ok=True)
                (keep_dir / f"{status}_{opts.seed}_{i:05d}.bh").write_text(src, encoding="utf-8")

        # cleanup tmp case unless kept
        if not opts.keep:
            try:
                case_path.unlink()
            except OSError:
                pass

        if (i + 1) % 50 == 0 or (i + 1) == opts.iterations:
            elapsed = time.monotonic() - started
            print(
                f"[{i+1}/{opts.iterations}] ok={counts['ok']} trap={counts['trap']} "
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
