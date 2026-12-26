#!/usr/bin/env python3
"""Differential fuzzer: C backend vs asm backend.

Generates random well-formed Boofhead programs, runs each with --emit=c and
--emit=asm (at the requested opt level), and reports any mismatch in stdout,
exit status, or trap code. The C backend is the reference oracle.

Cases the asm backend does not cover are skipped (counted as unsupported), not
reported as mismatches.

Run from the repository root:

  python3 tools/fuzz_asm.py --iterations 200 --seed 1
  python3 tools/fuzz_asm.py --iterations 1000 --seed 42 --opt 2
  python3 tools/fuzz_asm.py --iterations 200 --seed 1 --keep

Exit codes: 0 no mismatches, 1 a mismatch, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPILER = ROOT / "boofhead"
TIMEOUT = 120
TRAP = re.compile(rb"T[0-9]{4}")
UNSUPPORTED = b"the asm backend does not cover"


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


def observe(path: Path, backend: str, opt: str) -> dict:
    """Run one program through one backend and return observable behavior."""
    argv = [COMPILER, "run", str(path), "--emit=" + backend]
    if backend == "asm" and opt:
        argv.append(f"--opt={opt}")
    argv.append("--")
    done = run(argv, ROOT)
    stderr = done.stderr
    if done.returncode == 3 and UNSUPPORTED in stderr:
        return {
            "status": "unsupported",
            "why": stderr.decode("utf-8", "replace").strip(),
            "exit": done.returncode,
            "stdout": done.stdout,
            "stderr": stderr,
        }
    if b"internal error: cannot " in stderr or b"internal error: cc failed" in stderr:
        return {
            "status": "broken",
            "why": stderr.decode("utf-8", "replace").strip(),
            "exit": done.returncode,
            "stdout": done.stdout,
            "stderr": stderr,
        }
    trap = TRAP.search(stderr)
    return {
        "status": "ok",
        "stdout": done.stdout,
        "exit": done.returncode,
        "trap": trap.group(0) if trap else b"",
        "stderr": stderr,
    }


def compare(path: Path, opt: str) -> dict:
    c = observe(path, "c", opt)
    native = observe(path, "asm", opt)
    if c["status"] != "ok":
        return {"status": "c_broken", "why": c.get("why", "c backend failed"), "c": c, "asm": native}
    if native["status"] == "unsupported":
        why = native["why"]
        if "cover " in why:
            why = why.split("cover ", 1)[-1]
        return {"status": "unsupported", "why": why, "c": c, "asm": native}
    if native["status"] == "broken":
        return {"status": "asm_broken", "why": native["why"], "c": c, "asm": native}
    problems = []
    if native["stdout"] != c["stdout"]:
        problems.append(f"stdout differs: asm={native['stdout']!r} c={c['stdout']!r}")
    if native["exit"] != c["exit"]:
        problems.append(f"exit differs: asm={native['exit']} c={c['exit']}")
    if native["trap"] != c["trap"]:
        problems.append(f"trap differs: asm={native['trap']!r} c={c['trap']!r}")
    if problems:
        return {"status": "mismatch", "why": "; ".join(problems), "c": c, "asm": native}
    return {"status": "ok", "why": "", "c": c, "asm": native}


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
            return str(self.rint(0, 255)) + " as u8"
        if ty == "u64":
            return str(self.rint(0, 200)) + " as u64"
        if ty == "i32":
            return str(self.rint(-100, 100)) + " as i32"
        # i64
        return str(self.rint(-200, 200)) + " as i64"

    def small_int_lit(self, ty: str) -> str:
        # keep small to avoid div0/overflow in generated ops; used as operands
        if ty == "bool":
            return self.choice(["true", "false"])
        if ty == "u8":
            return str(self.rint(0, 20)) + " as u8"
        if ty == "u64":
            return str(self.rint(0, 20)) + " as u64"
        if ty == "i32":
            return str(self.rint(-20, 20)) + " as i32"
        return str(self.rint(-20, 20)) + " as i64"

    def gen_int_expr(self, ty: str, depth: int = 0) -> str:
        if ty == "bool":
            return self.gen_bool_expr(depth)
        if depth > 2 or self.chance(0.35):
            v = self.pick_var(ty)
            if v is not None and self.chance(0.7):
                return v
            return self.small_int_lit(ty)
        op = self.choice(["+", "-", "*", "+", "-"])
        a = self.gen_int_expr(ty, depth + 1)
        b = self.gen_int_expr(ty, depth + 1)
        # avoid division/mod to prevent trap mismatches? traps should match though.
        # but we want mostly non-trapping programs to exercise stdout; include some.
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
        else:
            op = self.choice(["=", "+=", "-=", "*="])
            if op == "=":
                expr = f"{v} = {self.gen_int_expr(ty)}"
            else:
                expr = f"{v} {op} {self.gen_int_expr(ty)}"
            self.emit(f"  set {expr};")
            return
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
                    parts.append(f"({self.rint(0, 50)} as u8)")
                elif ty == "u64":
                    parts.append(f"({self.rint(0, 100)} as u64)")
                elif ty == "i32":
                    parts.append(f"({self.rint(-50, 50)} as i32)")
                else:
                    parts.append(str(self.rint(-100, 100)) + " as i64")
        # separate with spaces
        args = []
        for i, p in enumerate(parts):
            if i > 0:
                args.append('" "')
            args.append(p)
        args.append('"\\n"')
        self.emit(f"  call io.print({', '.join(args)});")

    def gen_vec_block(self) -> None:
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
        # Use str keys, i64 values for simplicity
        mname = self.fresh("m")
        self.emit(f"  let {mname}: Map[str, i64] = map.init();")
        self.define(mname, "Map[str,i64]")
        keys = ["a", "b", "c", "d"]
        n = self.rint(0, 4)
        for k in keys[:n]:
            val = self.rint(-10, 10)
            self.emit(f"  call map.set(mut {mname}, \"{k}\", {val} as i64);")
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
            self.emit(f"  let _d: Opt[i64] = map.del(mut {mname}, \"{k}\");")
            self.emit(f"  if map.has({mname}, \"{k}\") {{ call io.print(\"has2\\n\"); }} else {{ call io.print(\"gone\\n\"); }}")

    def gen_buf_block(self) -> None:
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
                self.emit(f"  call buf.push_i64(mut {bname}, {self.rint(-50, 50)} as i64);")
        self.emit(f"  call io.print(buf.str({bname}), \"\\n\");")

    def gen_str_block(self) -> None:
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
            self.emit(f"  let _sub: str = str.sub({sname}, {a} as u64, {b} as u64);")
            self.emit(f"  call io.print(_sub, \"\\n\");")
        self.emit(f"  let _t: str = str.trim(\"  hi  \");")
        self.emit(f"  call io.print(_t, \"\\n\");")

    def gen_struct_block(self) -> None:
        # define a local struct? can't define inside main in boofhead; structs are top-level.
        # Instead use tuple-like via existing helper funcs or just skip - handled at top level.
        pass

    def gen_match_enum_block(self) -> None:
        # uses top-level enum Op defined in program prelude
        xname = self.fresh("ev")
        val = self.rint(-10, 10)
        self.emit(f"  let {xname}: i64 = {val} as i64;")
        self.define(xname, "i64")
        which = self.choice(["Add", "Sub", "Neg"])
        if which == "Neg":
            self.emit(f"  let _op: Op = Neg;")
        else:
            n = self.rint(-5, 5)
            self.emit(f"  let _op: Op = {which}({n} as i64);")
        self.emit(f"  let _r: i64 = apply_op({xname}, _op);")
        self.emit(f"  call io.print(_r, \"\\n\");")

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
                        op = self.choice(["+", "-"])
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

        # prelude
        # decide features
        want_vec = self.chance(0.6)
        want_map = self.chance(0.4)
        want_buf = self.chance(0.4)
        want_str = self.chance(0.4)
        # Always import every module the generator can emit, so a generated
        # program never fails to compile for a missing `use`.
        uses = ["use io;", "use vec;", "use map;", "use buf;", "use str;"]

        header = "\n".join(uses) + "\n\n"

        # enum + apply helper to exercise match/codegen
        enum_def = (
            "enum Op {\n"
            "  Add(i64),\n"
            "  Sub(i64),\n"
            "  Neg\n"
            "}\n\n"
            "fn apply_op(x: i64, op: Op) -> i64 {\n"
            "  match op {\n"
            "    Add(n) => { ret x + n; },\n"
            "    Sub(n) => { ret x - n; },\n"
            "    Neg => { ret 0 as i64 - x; }\n"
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
            ("i64", "seed", str(self.rint(-20, 20)) + " as i64"),
            ("i32", "si", str(self.rint(-10, 10)) + " as i32"),
            ("u64", "su", str(self.rint(0, 20)) + " as u64"),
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
        self.emit("  ret ((_rc % 100 as i64) as i32);")
        self.emit("}")
        self.pop_scope()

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


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="fuzz_asm.py", description=__doc__)
    ap.add_argument("--iterations", type=int, default=200, help="number of programs to generate")
    ap.add_argument("--seed", type=int, default=1, help="random seed")
    ap.add_argument("--opt", default="0", choices=["0", "1", "2"], help="asm opt level")
    ap.add_argument("--keep", action="store_true", help="keep generated programs under build/fuzz_asm/keep/")
    ap.add_argument("--outdir", default=str(ROOT / "build" / "fuzz_asm"), help="output directory for failures/kept cases")
    try:
        opts = ap.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3

    if not COMPILER.exists():
        sys.stderr.write("fuzz_asm: ./boofhead not found; run from repo root\n")
        return 3

    rng = random.Random(opts.seed)
    outdir = Path(opts.outdir)
    failures_dir = outdir / "failures"
    keep_dir = outdir / "keep"

    counts = {"ok": 0, "mismatch": 0, "unsupported": 0, "c_broken": 0, "asm_broken": 0}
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
        elif status in ("mismatch", "asm_broken"):
            p = save_failure(failures_dir, i, src, result, opts.opt, opts.seed)
            print(f"{status.upper()} #{i}: {result['why']}")
            print(f"  saved: {p}")
        elif status == "c_broken":
            # Generated program is invalid / triggers compiler issue on C side; keep for inspection but don't count as asm bug.
            if opts.keep:
                keep_dir.mkdir(parents=True, exist_ok=True)
                (keep_dir / f"c_broken_{opts.seed}_{i:05d}.bh").write_text(src, encoding="utf-8")
            reason = result.get("why", "unknown").split("\n")[0][:120]
            reasons[f"c_broken: {reason}"] = reasons.get(f"c_broken: {reason}", 0) + 1
        else:
            # ok
            if opts.keep:
                keep_dir.mkdir(parents=True, exist_ok=True)
                (keep_dir / f"ok_{opts.seed}_{i:05d}.bh").write_text(src, encoding="utf-8")

        # cleanup tmp case unless kept
        if not opts.keep:
            try:
                case_path.unlink()
            except OSError:
                pass

        if (i + 1) % 50 == 0 or (i + 1) == opts.iterations:
            elapsed = time.monotonic() - started
            print(
                f"[{i+1}/{opts.iterations}] ok={counts['ok']} mismatch={counts['mismatch']} "
                f"unsupported={counts['unsupported']} c_broken={counts['c_broken']} "
                f"asm_broken={counts['asm_broken']} ({elapsed:.1f}s)"
            )

    elapsed = time.monotonic() - started
    print("---")
    print(f"seed={opts.seed} opt={opts.opt} iterations={opts.iterations} elapsed={elapsed:.1f}s")
    for k in ("ok", "mismatch", "unsupported", "c_broken", "asm_broken"):
        print(f"{k}: {counts.get(k, 0)}")
    if reasons:
        print("reasons:")
        for r, n in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))[:15]:
            print(f"  {n:4d}  {r}")

    if counts["mismatch"] or counts["asm_broken"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
