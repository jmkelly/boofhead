#!/usr/bin/env python3
"""Seeded compiler robustness fuzzer for Boofhead.

Applies TigerBeetle-style fuzzing: a PRNG seed drives generation of random
programs, every failure is reproducible from the seed plus the index, and
counts of accepted/rejected/crashed/miscompiled programs are reported with
bounds (counting assertions).

Generated programs cover the current language: every integer width, wrapping
and checked operators, arrays, structs, enums and match, bounded loops,
regions and views, vec/map/str/buf builtins, floats and casts, helpers,
function-pointer parameter modes, callable struct fields, `provider` functions
and capability injection, plus each trap class.

Checks performed on each generated program:
  1. `boofhead check` must not crash or report an internal error.
  2. If check accepts, `boofhead build` must not crash or report an internal
     error for C and for the asm backend at --opt=0, --opt=1 and --opt=2.
  3. Running the built programs must produce identical stdout, stderr and
     exit status across C and every asm opt level that supports the program.
     Unsupported asm constructs are counted explicitly, never treated as
     passes.

Run from the repository root:

  python3 tools/fuzz.py                      # 200 programs, seed 42
  python3 tools/fuzz.py --count 1000 --seed 7
  python3 tools/fuzz.py --replay 42 --index 17
  python3 tools/fuzz.py --seeds 1,2,3 --count 1000 --jobs 8
  python3 tools/fuzz.py --self-test          # generator and accounting checks
  python3 tools/fuzz.py --record             # write gates/FUZZ.txt

Exit codes: 0 no crash/miscompile/timeout/internal error, 1 found one, 3 tooling failure.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import random
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOFHEAD = ROOT / "boofhead"
GATES = ROOT / "gates"
GATE_FILE = GATES / "FUZZ.txt"
ARTIFACTS = GATES / "fuzz-artifacts"
TIMEOUT = 60

INT_TYPES = ("i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64")
SIGNED_TYPES = ("i8", "i16", "i32", "i64")
FLOAT_TYPES = ("f32", "f64")
TRAP_KINDS = (
    "overflow", "divzero", "shift", "bounds", "float_cast", "explicit", "test_fail", "str_scan",
)
REQUIRED_FEATURES = (
    "int_widths", "wrapping_ops", "checked_ops", "arrays", "structs",
    "enums_match", "bounded_loops", "regions", "views", "fnptr_modes",
    "callable_fields", "provider_fn", "effect_in_provider", "capability_injection",
    "vec", "map", "str_buf", "floats", "casts", "helpers", "bool_ops", "traps",
    "break_cont", "frozen_mem", "sort_builtin", "moves",
) + tuple(f"width_{t}" for t in INT_TYPES)

MAX_PRINT_ARGS = 12  # keep under the asm backend's 13-argument call limit


def kill_process_tree(proc):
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


def run(cmd, cwd=None, timeout=TIMEOUT):
    """Run a command, returning None on timeout after killing its process group."""
    kwargs = {
        "cwd": cwd,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if os.name == "posix":
        kwargs["start_new_session"] = True
    else:
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen(cmd, **kwargs)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_process_tree(proc)
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            kill_process_tree(proc)
        return None
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def invoke(cmd, cwd=None, timeout=TIMEOUT):
    return run(cmd, cwd=cwd, timeout=timeout)


def is_unsupported(returncode, stderr):
    return (returncode == 3 and b"the asm backend does not cover" in stderr)


def is_internal_error(returncode, stderr):
    return returncode == 3 or b"internal error" in stderr


def gate_passes(crashed, miscompiled, timeouts, internal_errors=0, build_errors=0):
    return (crashed == 0 and miscompiled == 0 and timeouts == 0
            and internal_errors == 0 and build_errors == 0)


# ------------------------------------------------------------------ literals


def _int_bounds(ty):
    bits = int(re.search(r"\d+", ty).group(0))
    if ty.startswith("u"):
        return 0, (1 << bits) - 1
    return -(1 << (bits - 1)), (1 << (bits - 1)) - 1


def int_literal(ty, value):
    """A typed integer expression, never a bare negative literal before `as`."""
    if value >= 0:
        return f"{value} as {ty}"
    return f"(0 as {ty} - {-value} as {ty})"


def max_int_literal(ty):
    _, hi = _int_bounds(ty)
    return f"{hi} as {ty}"


def min_int_expr(ty):
    lo, _ = _int_bounds(ty)
    if lo == 0:
        return "0 as " + ty
    bits = int(re.search(r"\d+", ty).group(0))
    return f"((0 as {ty} - {(1 << (bits - 1)) - 1} as {ty}) - 1 as {ty})"


def small_int_value(ty, rng):
    lo, hi = _int_bounds(ty)
    if lo < 0:
        return rng.randint(-10, 10)
    return rng.randint(0, 10)


# ------------------------------------------------------------- rich generator


class ProgramGen:
    """Well-formed generator for the current language, including capabilities."""

    def __init__(self, rng: random.Random, force_trap: str | None = None):
        self.rng = rng
        self.force_trap = force_trap
        self.n = 0
        self.lines: list[str] = []
        self.scopes: list[dict[str, tuple[str, bool]]] = []
        self.features: set[str] = set()
        self.used: set[str] = {"io", "time", "rand", "math"}
        self.extra_helpers: list[tuple[str, str, str, str]] = []
        self.helper_defs: list[str] = []

    def fresh(self, prefix="v"):
        self.n += 1
        return f"{prefix}{self.n}"

    def push_scope(self):
        self.scopes.append({})

    def pop_scope(self):
        self.scopes.pop()

    def declare(self, name, ty, settable=True):
        self.scopes[-1][name] = (ty, settable)

    def vars_for(self, ty, settable_only=False):
        out = []
        for frame in self.scopes:
            for name, (vt, st) in frame.items():
                if vt == ty and (st or not settable_only):
                    out.append(name)
        return out

    def pick_var(self, ty, settable_only=False):
        vs = self.vars_for(ty, settable_only)
        if not vs:
            return None
        return self.rng.choice(vs)

    def emit(self, line, indent="  "):
        self.lines.append(indent + line)

    def feature(self, *names):
        for name in names:
            self.features.add(name)

    # ---- expressions ----
    def gen_int_expr(self, ty, depth=0):
        rng = self.rng
        if depth >= 2 or rng.random() < 0.38:
            v = self.pick_var(ty)
            if v is not None and rng.random() < 0.62:
                return v
            return int_literal(ty, small_int_value(ty, rng))
        r = rng.random()
        if r < 0.10:
            self.feature("wrapping_ops")
            op = rng.choice(["+%", "-%", "*%"])
            return f"({self.gen_int_expr(ty, depth + 1)} {op} {self.gen_int_expr(ty, depth + 1)})"
        if r < 0.18:
            self.feature("checked_ops")
            # A positive nonzero literal divisor is safe for every width.
            div = rng.randint(1, 5)
            op = rng.choice(["/", "%"])
            return f"({self.gen_int_expr(ty, depth + 1)} {op} {div} as {ty})"
        if r < 0.24:
            bits = int(re.search(r"\d+", ty).group(0))
            amount = rng.randint(1, max(1, bits - 1))
            op = rng.choice(["<<", ">>"])
            return f"({self.gen_int_expr(ty, depth + 1)} {op} {amount} as {ty})"
        if r < 0.30:
            op = rng.choice(["&", "|", "^"])
            return f"({self.gen_int_expr(ty, depth + 1)} {op} {self.gen_int_expr(ty, depth + 1)})"
        if r < 0.34:
            return f"(~({self.gen_int_expr(ty, depth + 1)}))"
        self.feature("wrapping_ops")
        op = rng.choice(["+%", "-%", "*%"])
        return f"({self.gen_int_expr(ty, depth + 1)} {op} {self.gen_int_expr(ty, depth + 1)})"

    def gen_float_expr(self, ty, depth=0):
        rng = self.rng
        if depth >= 2 or rng.random() < 0.42:
            v = self.pick_var(ty)
            if v is not None and rng.random() < 0.6:
                return v
            lit = rng.choice(["0.5", "1.25", "2.0", "3.5", "4.75", "0.125"])
            return f"({lit} as {ty})"
        op = rng.choice(["+", "-", "*", "/"])
        if op == "/":
            rhs = rng.choice(["2.0", "3.0", "0.5", "4.0"])
            return f"({self.gen_float_expr(ty, depth + 1)} / ({rhs} as {ty}))"
        return f"({self.gen_float_expr(ty, depth + 1)} {op} {self.gen_float_expr(ty, depth + 1)})"

    def gen_bool_expr(self, depth=0):
        rng = self.rng
        if depth >= 2 or rng.random() < 0.36:
            v = self.pick_var("bool")
            if v is not None and rng.random() < 0.5:
                return v
            return rng.choice(["true", "false"])
        r = rng.random()
        if r < 0.45:
            ty = rng.choice(INT_TYPES)
            op = rng.choice(["==", "!=", "<", "<=", ">", ">="])
            return f"({self.gen_int_expr(ty, depth + 1)} {op} {self.gen_int_expr(ty, depth + 1)})"
        if r < 0.62:
            ty = rng.choice(FLOAT_TYPES)
            op = rng.choice(["==", "!=", "<", "<=", ">", ">="])
            return f"({self.gen_float_expr(ty, depth + 1)} {op} {self.gen_float_expr(ty, depth + 1)})"
        if r < 0.72:
            return f"(not {self.gen_bool_expr(depth + 1)})"
        op = rng.choice(["and", "or"])
        return f"({self.gen_bool_expr(depth + 1)} {op} {self.gen_bool_expr(depth + 1)})"

    def gen_expr(self, ty, depth=0):
        if ty == "bool":
            return self.gen_bool_expr(depth)
        if ty in FLOAT_TYPES:
            return self.gen_float_expr(ty, depth)
        return self.gen_int_expr(ty, depth)

    def _print_chunk(self, exprs, indent="  "):
        args: list[str] = []
        for item in exprs:
            if isinstance(item, tuple):
                val, label = item
                if label is not None:
                    args.append(f'"{label} "')
            else:
                val = item
            if args:
                args.append('" "')
            args.append(val)
        args.append('"\\n"')
        self.emit(f"call io.print({', '.join(args)});", indent)

    def gen_print(self, exprs, indent="  "):
        # exprs is a list of (value_string, label_or_None) or value strings.
        # Keep every call within the backend's 13-argument limit: 5 values
        # with a label, 6 without.
        has_label = bool(exprs) and isinstance(exprs[0], tuple)
        limit = 5 if has_label else 6
        idx = 0
        while idx < len(exprs):
            chunk = exprs[idx:idx + limit]
            self._print_chunk(chunk, indent)
            idx += limit

    def emit_let(self, name, ty, expr, indent="  ", settable=True):
        self.emit(f"let {name}: {ty} = {expr};", indent)
        self.declare(name, ty, settable)
        return name

    # ---- feature blocks ----
    def gen_widths(self):
        rng = self.rng
        self.feature("int_widths", "wrapping_ops", "checked_ops", "bool_ops")
        picked = rng.sample(INT_TYPES, 3)
        if not any(t in SIGNED_TYPES for t in picked):
            picked[0] = rng.choice(SIGNED_TYPES)
        for ty in picked:
            self.feature(f"width_{ty}")
            a = rng.randint(-9, 9) if ty in SIGNED_TYPES else rng.randint(0, 9)
            b = rng.randint(1, 4)
            an = self.fresh("a")
            bn = self.fresh("b")
            self.emit_let(an, ty, int_literal(ty, a))
            self.emit_let(bn, ty, int_literal(ty, b))
            wrap = self.fresh("wrap")
            self.emit_let(wrap, ty, f"((({an} +% {bn}) -% {bn}) *% {bn})")
            ck = self.fresh("ck")
            self.emit_let(ck, ty,
                          f"((((({an} + {bn}) - {bn}) * {bn}) / {bn}) % {bn})")
            bits = self.fresh("bits")
            self.emit_let(bits, ty,
                          f"(((~({an})) ^ {bn}) & ({bn} << (1 as {ty})))")
            mx = self.fresh("mx")
            self.emit_let(mx, ty, max_int_literal(ty))
            wrapmax = self.fresh("wmax")
            self.emit_let(wrapmax, ty, f"({mx} +% (1 as {ty}))")
            if ty in SIGNED_TYPES:
                mn = self.fresh("mn")
                self.emit_let(mn, ty, min_int_expr(ty))
                wrapmin = self.fresh("wmin")
                self.emit_let(wrapmin, ty, f"({mn} -% (1 as {ty}))")
                self.gen_print([(wrap, ty), ck, bits, wrapmax,
                                f"({an} < {bn})"])
                self.gen_print([(wrapmin, "wmin")])
            else:
                self.gen_print([(wrap, ty), ck, bits, wrapmax,
                                f"({an} < {bn})"])

    def gen_floats(self):
        rng = self.rng
        self.feature("floats", "casts", "bool_ops")
        a64 = self.fresh("f")
        b64 = self.fresh("f")
        self.emit_let(a64, "f64", "1.25 as f64")
        self.emit_let(b64, "f64", "2.5 as f64")
        c64 = self.fresh("f")
        self.emit_let(c64, "f64",
                      f"(({a64} + {b64}) * ({a64} - {b64}) + {self.gen_float_expr('f64')})")
        d64 = self.fresh("f")
        self.emit_let(d64, "f64", f"(({c64} / 3.0 as f64) - (-{a64}))")
        a32 = self.fresh("f")
        b32 = self.fresh("f")
        self.emit_let(a32, "f32", "0.5 as f32")
        self.emit_let(b32, "f32", "3.0 as f32")
        c32 = self.fresh("f")
        self.emit_let(c32, "f32", f"(({a32} / {b32}) + ({a32} * {b32}))")
        f64f32 = self.fresh("f")
        self.emit_let(f64f32, "f32", f"({c64} as f32)")
        f32f64 = self.fresh("f")
        self.emit_let(f32f64, "f64", f"({c32} as f64)")
        ti = self.fresh("ti")
        self.emit_let(ti, "i64", f"({b64} as i64)")
        tu8 = self.fresh("tu")
        self.emit_let(tu8, "u8", f"({a32} as u8)")
        seed_i = self.fresh("fi")
        self.emit_let(seed_i, "i64", int_literal("i64", rng.randint(-5, 5)))
        tf = self.fresh("tf")
        self.emit_let(tf, "f32", f"({seed_i} as f32)")
        nan = self.fresh("nan")
        self.emit(f"let {nan}: f64 = (0.0 as f64) / (0.0 as f64);")
        self.declare(nan, "f64")
        cmp_nan = self.fresh("nanv")
        self.emit_let(cmp_nan, "bool", f"({nan} != {nan})")
        mathv = self.fresh("mv")
        self.emit_let(mathv, "f64", "math.sqrt(4.0 as f64)")
        self.gen_print([(c64, "f64"), d64, c32, f64f32])
        self.gen_print([(f32f64, "f64f"), ti, tu8, tf, cmp_nan, mathv])
        b1 = self.fresh("bb")
        self.emit_let(b1, "bool", self.gen_bool_expr())
        b2 = self.fresh("bb")
        self.emit_let(b2, "bool", f"({b1} and not {b1}) or ({b1} or {b1})")
        bu = self.fresh("bu")
        self.emit_let(bu, "u8", f"({b2} as u8)")
        bb = self.fresh("bb")
        self.emit_let(bb, "bool", f"({bu} as bool)")
        self.gen_print([(b1, "b"), b2, bu, bb])

    def gen_arrays(self):
        rng = self.rng
        self.feature("arrays", "bounded_loops", "views")
        n = rng.randint(2, 4)
        vals = [int_literal("i64", rng.randint(-8, 8)) for _ in range(n)]
        arr = self.fresh("arr")
        self.emit_let(arr, f"[i64; {n}]", "[" + ", ".join(vals) + "]")
        idx0 = rng.randint(0, n - 1)
        self.emit(f"set {arr}[{idx0}] = {self.gen_int_expr('i64')};")
        i = self.fresh("i")
        self.emit(f"let {i}: u64 = 0 as u64;")
        self.declare(i, "u64")
        self.emit(f"while {i} < {n} as u64 {{")
        self.push_scope()
        self.declare(i, "u64", False)
        self.emit(f"  set {arr}[{i}] = {arr}[{i}] +% {self.gen_int_expr('i64')};", "    ")
        self.emit(f"  set {i} = {i} + 1 as u64;", "    ")
        self.pop_scope()
        self.emit("  }")
        # This inner while redeclares i? keep outer i usable by declaring a new var
        # after the loop instead of modifying the loop variable in generated code.
        self.declare(i, "u64", False)
        s = self.fresh("asum")
        self.emit(f"let {s}: i64 = sum_slice({arr});")
        self.declare(s, "i64")
        # for-range loop over the typed array
        j = self.fresh("j")
        self.emit(f"for {j} in 0..{n} {{")
        self.push_scope()
        self.declare(j, "u64", False)
        self.emit(f"  call io.print({arr}[{j}], \" \");", "    ")
        self.pop_scope()
        self.emit("  }")
        self.emit('  call io.print("\\n");')
        # Repeat literal and a second element type.
        ty = rng.choice(["u8", "u16", "f32", "u64"])
        lit = "7" if ty in ("u8", "u16", "u64") else "1.5"
        z = self.fresh("zarr")
        rep = f"{lit} as {ty}" if ty != "f32" else f"{lit} as {ty}"
        self.emit_let(z, f"[{ty}; 3]", f"[{rep}; 3]")
        self.gen_print([(z + "[0]", "z0"), z + "[2]"])
        self.gen_print([(s, "sum")])
        # Nested array shapes.
        g = self.fresh("grid")
        self.emit_let(g, "[[i64; 2]; 2]", "[[1 as i64, 2 as i64], [3 as i64, 4 as i64]]")
        self.gen_print([(g + "[1][0]", "g10"), g + "[0][1]"])

    def gen_structs(self):
        rng = self.rng
        self.feature("structs", "views")
        self.helper_defs.append("struct Inner {\n  p: Pair,\n  tag: u8\n}\n")
        p = self.fresh("p")
        self.emit_let(p, "Pair", "Pair { a: " + self.gen_int_expr("i64") +
                      ", b: " + self.gen_int_expr("i64") + " }")
        q = self.fresh("q")
        self.emit_let(q, "Pair", f"Pair {{ a: {p}.a, b: {p}.b }}")
        by = self.fresh("by")
        self.emit_let(by, "i64", int_literal("i64", rng.randint(1, 5)))
        r0 = self.fresh("r")
        self.emit(f"let {r0}: i64 = bump_pair(mut {q}, {by});")
        self.declare(r0, "i64")
        inr = self.fresh("inr")
        tag = self.fresh("tag")
        self.emit_let(tag, "u8", int_literal("u8", rng.randint(0, 20)))
        self.emit_let(inr, "Inner", f"Inner {{ p: {q}, tag: {tag} }}")
        self.emit(f"set {inr}.p.a = {inr}.p.a +% 2 as i64;")
        self.gen_print([(r0, "r"), f"{q}.a", f"{inr}.p.a", f"{inr}.tag", f"read_pair({p})"])

    def gen_enums(self):
        rng = self.rng
        self.feature("enums_match")
        x = self.fresh("x")
        self.emit_let(x, "i64", int_literal("i64", rng.randint(-6, 6)))
        which = rng.randrange(3)
        op = self.fresh("op")
        if which == 0:
            self.emit_let(op, "Op", f"Add({self.gen_int_expr('i64')})")
        elif which == 1:
            self.emit_let(op, "Op", f"Sub({self.gen_int_expr('i64')})")
        else:
            self.emit_let(op, "Op", "Neg")
        res = self.fresh("res")
        self.emit(f"let {res}: i64 = apply_op({x}, {op});")
        self.declare(res, "i64")
        self.gen_print([(res, "opval")])
        # Match on a bool and an integer with a wildcard.
        flag = self.fresh("fl")
        self.emit_let(flag, "bool", self.gen_bool_expr())
        out = self.fresh("mout")
        self.emit_let(out, "i64", "0 as i64")
        self.emit(f"match {flag} {{")
        self.emit(f"  true => {{ set {out} = 1 as i64; }},")
        self.emit(f"  false => {{ set {out} = 2 as i64; }}")
        self.emit("}")
        self.emit(f"match {x} {{")
        self.emit(f"  0 => {{ set {out} = {out} +% 10 as i64; }},")
        self.emit(f"  _ => {{ set {out} = {out} +% 1 as i64; }}")
        self.emit("}")
        self.gen_print([(out, "mout")])

    def gen_capability(self):
        rng = self.rng
        self.feature("provider_fn", "effect_in_provider", "capability_injection",
                     "callable_fields", "fnptr_modes", "views")
        p = self.fresh("cp")
        self.emit_let(p, "Pair", "Pair { a: " + self.gen_int_expr("i64") +
                      ", b: " + self.gen_int_expr("i64") + " }")
        byi = self.fresh("cby")
        self.emit_let(byi, "i64", int_literal("i64", rng.randint(1, 4)))
        cap = self.fresh("cc")
        self.emit(f"let {cap}: Cap = Cap {{ state: {p}, read: read_pair, bump: bump_pair }};")
        self.declare(cap, "Cap")
        cf = self.fresh("cf")
        self.emit(f"let {cf}: i64 = call_field({cap});")
        self.declare(cf, "i64")
        fv = self.fresh("fv")
        self.emit(f"let {fv}: i64 = field_as_value({cap});")
        self.declare(fv, "i64")
        cm = self.fresh("cm")
        self.emit(f"let {cm}: i64 = call_field_mut(mut {cap}, {byi});")
        self.declare(cm, "i64")
        rf = self.fresh("rf")
        self.emit(f"let {rf}: fn(view Pair) -> i64 = read_pair;")
        self.declare(rf, "fn(view Pair) -> i64")
        mf = self.fresh("mf")
        self.emit(f"let {mf}: fn(mut Pair, i64) -> i64 = bump_pair;")
        self.declare(mf, "fn(mut Pair, i64) -> i64")
        av = self.fresh("av")
        self.emit(f"let {av}: i64 = apply_view({rf}, {p});")
        self.declare(av, "i64")
        am = self.fresh("am")
        self.emit(f"let {am}: i64 = apply_mut({mf}, mut {cap}.state, {byi});")
        self.declare(am, "i64")
        self.gen_print([(cf, "cf"), fv, cm, av, am, f"{cap}.state.a"])
        # Provider functions called from main, injected through a callable
        # field/function pointer, and chained provider-to-provider.
        pp = self.fresh("pp")
        self.emit_let(pp, "Pair", "Pair { a: " + self.gen_int_expr("i64") +
                      ", b: " + self.gen_int_expr("i64") + " }")
        pc = self.fresh("pc")
        self.emit(f"let {pc}: Cap = Cap {{ state: {pp}, read: prov_pair, bump: prov_bump }};")
        self.declare(pc, "Cap")
        pr = self.fresh("pr")
        self.emit(f"let {pr}: i64 = call_field({pc});")
        self.declare(pr, "i64")
        pm = self.fresh("pm")
        self.emit(f"let {pm}: i64 = call_field_mut(mut {pc}, {byi});")
        self.declare(pm, "i64")
        pq = self.fresh("pq")
        self.emit_let(pq, "Pair", "Pair { a: " + self.gen_int_expr("i64") +
                      ", b: " + self.gen_int_expr("i64") + " }")
        pb = self.fresh("pb")
        self.emit(f"let {pb}: i64 = prov_bump(mut {pq}, {byi});")
        self.declare(pb, "i64")
        pf = self.fresh("pf")
        self.emit(f"let {pf}: fn(view Pair) -> i64 = prov_pair;")
        self.declare(pf, "fn(view Pair) -> i64")
        pv = self.fresh("pv")
        self.emit(f"let {pv}: i64 = apply_view({pf}, {pp});")
        self.declare(pv, "i64")
        ch = self.fresh("ch")
        self.emit(f"let {ch}: i64 = prov_chain({pp});")
        self.declare(ch, "i64")
        self.gen_print([(pr, "pr"), pm, pb, f"{pq}.a", pv, ch])
        if rng.random() < 0.7:
            self.feature("pure_fn")
            pv2 = self.fresh("pu")
            self.emit(f"let {pv2}: i64 = pure_sum({self.gen_int_expr('i64')}, {self.gen_int_expr('i64')});")
            self.declare(pv2, "i64")
            self.gen_print([(pv2, "pure")])
        if rng.random() < 0.4:
            self.used.add("os")
            self.feature("effect_in_main")
            al = self.fresh("al")
            self.emit(f"let {al}: u64 = os.args().len;")
            self.declare(al, "u64")
            self.gen_print([(al, "args")])

    def gen_vec(self):
        rng = self.rng
        self.used.add("vec")
        self.feature("vec", "views", "bounded_loops")
        ty = rng.choice(["i64", "u64", "i32", "f64", "u8"])
        v = self.fresh("v")
        self.emit(f"let {v}: Vec[{ty}] = vec.with_cap({rng.randint(1, 4)} as u64);")
        self.declare(v, f"Vec[{ty}]")
        count = rng.randint(1, 4)
        for _ in range(count):
            self.emit(f"call vec.push(mut {v}, {self.gen_expr(ty)});")
        self.emit(f'call io.print({v}.len, " ", {v}[0], "\\n");')
        # Index read bounded by len.
        i = self.fresh("vi")
        self.emit(f"let {i}: u64 = 0 as u64;")
        self.declare(i, "u64")
        self.emit(f"while {i} < {v}.len {{")
        self.push_scope()
        self.declare(i, "u64", False)
        self.emit(f"  call io.print({v}[{i}], \" \");", "    ")
        self.emit(f"  set {i} = {i} + 1 as u64;", "    ")
        self.pop_scope()
        self.emit("  }")
        self.emit('  call io.print("\\n");')
        self.emit(f"match vec.pop(mut {v}) {{")
        self.emit('  Some(x) => { call io.print("pop ", x, "\\n"); },')
        self.emit('  None => { call io.print("pop none\\n"); }')
        self.emit("}")
        self.emit(f"if {v}.len > 0 as u64 {{")
        self.push_scope()
        self.emit(f"  call vec.insert(mut {v}, 0 as u64, {self.gen_expr(ty)});", "    ")
        rem = self.fresh("rem")
        self.emit(f"  let {rem}: {ty} = vec.remove(mut {v}, 0 as u64);", "    ")
        self.declare(rem, ty)
        self.gen_print([(rem, "rem")], "    ")
        self.emit(f"  match vec.take(mut {v}, 0 as u64) {{", "    ")
        self.emit('    Some(x) => { call io.print("take ", x, "\\n"); },', "    ")
        self.emit('    None => { call io.print("take none\\n"); }', "    ")
        self.emit("  }", "    ")
        self.pop_scope()
        self.emit("}")
        if ty == "i64":
            ss = self.fresh("vss")
            self.emit(f"let {ss}: i64 = sum_slice({v});")
            self.declare(ss, "i64")
            self.gen_print([(ss, "vsum")])
        dst = self.fresh("vd")
        self.emit(f"let {dst}: Vec[{ty}] = vec.init();")
        self.declare(dst, f"Vec[{ty}]")
        self.emit(f"call vec.reserve(mut {dst}, 4 as u64);")
        self.emit(f"call vec.copy(mut {dst}, {v});")
        self.emit(f"call vec.shrink(mut {dst});")
        self.gen_print([(f"{dst}.len", "copylen")])
        self.emit(f"call vec.clear(mut {dst});")
        self.emit(f"call vec.release({dst});")

    def gen_map(self):
        rng = self.rng
        self.used.add("map")
        self.feature("map")
        if rng.random() < 0.5:
            kt = "str"
            keys = ["alpha", "beta", "gamma", "delta"]
            kvals = [f'"{k}"' for k in keys]
        else:
            kt = "u64"
            knums = sorted(rng.sample(range(1, 20), 4))
            kvals = [f"{n} as u64" for n in knums]
        m = self.fresh("m")
        self.emit(f"let {m}: Map[{kt}, i64] = map.init();")
        self.declare(m, f"Map[{kt}, i64]")
        nset = rng.randint(1, 4)
        for k in kvals[:nset]:
            self.emit(f"call map.set(mut {m}, {k}, {self.gen_int_expr('i64')});")
        self.emit(f"call io.print({m}.len, \" \", map.has({m}, {kvals[0]}), \"\\n\");")
        for k in kvals[:min(nset + 1, 4)]:
            self.emit(f"match map.get({m}, {k}) {{")
            self.emit('  Some(v) => { call io.print("g ", v, "\\n"); },')
            self.emit('  None => { call io.print("g none\\n"); }')
            self.emit("}")
        ks = self.fresh("ks")
        self.emit(f"let {ks}: Vec[{kt}] = map.keys({m});")
        self.declare(ks, f"Vec[{kt}]")
        ki = self.fresh("ki")
        self.emit(f"for {ki} in 0..{ks}.len {{")
        self.push_scope()
        self.declare(ki, "u64", False)
        self.emit(f"  call io.print({ks}[{ki}], \" \");", "    ")
        self.pop_scope()
        self.emit("  }")
        self.emit('  call io.print("\\n");')
        self.emit(f"match map.del(mut {m}, {kvals[0]}) {{")
        self.emit('  Some(v) => { call io.print("del ", v, "\\n"); },')
        self.emit('  None => { call io.print("del none\\n"); }')
        self.emit("}")
        self.emit(f"call map.clear(mut {m});")
        self.emit(f"call map.shrink(mut {m});")
        self.emit(f"call map.release({m});")

    def gen_str_buf(self):
        rng = self.rng
        self.used.update({"buf", "str", "byte", "vec"})
        self.feature("str_buf", "vec", "bounded_loops")
        b = self.fresh("b")
        self.emit(f"let {b}: Buf = buf.init();")
        self.declare(b, "Buf")
        self.emit(f'call buf.push_str(mut {b}, "n=");')
        self.emit(f"call buf.push_u64(mut {b}, {self.gen_int_expr('u64')});")
        self.emit(f"call buf.push_i64(mut {b}, {self.gen_int_expr('i64')});")
        self.emit(f"call buf.push_f64(mut {b}, {self.gen_float_expr('f64')});")
        self.emit(f"call buf.push(mut {b}, 65 as u8);")
        self.emit(f"call io.print(buf.str({b}), \" \", {b}.len, \"\\n\");")
        if rng.random() < 0.5:
            self.emit(f"call io.print(buf.view({b}), \"\\n\");")
        self.emit(f"call buf.truncate(mut {b}, 3 as u64);")
        self.emit(f"call io.print(buf.str({b}), \"\\n\");")
        s = self.fresh("s")
        self.emit(f"let {s}: str = buf.str({b});")
        self.declare(s, "str")
        # Fixed literal string operations.
        lit = self.fresh("lit")
        self.emit_let(lit, "str", '"hello world,ab"')
        self.emit(f'call io.print({lit}.len, " ", str.eq({lit}, "hello world,ab"), " ", str.cmp({lit}, "abc") < 0, "\\n");')
        sub = self.fresh("sub")
        self.emit(f"let {sub}: str = str.sub({lit}, 0 as u64, 5 as u64);")
        self.declare(sub, "str")
        self.emit(f'call io.print({sub}, " ", str.trim("  pad  "), "\\n");')
        self.emit(f"match str.find({lit}, \"world\") {{")
        self.emit('  Some(i) => { call io.print("find ", i, "\\n"); },')
        self.emit('  None => { call io.print("find none\\n"); }')
        self.emit("}")
        sc = self.fresh("sc")
        self.emit(f"let {sc}: u64 = str.scan({lit}, 0 as u64, {lit}.len, b'o');")
        self.declare(sc, "u64")
        self.emit(f"call io.print({sc}, \" \", str.hash({lit}), \" \", byte.is_digit(b'7'), \" \", byte.to_lower(b'A'), \"\\n\");")
        lines = self.fresh("lines")
        self.emit(f'let {lines}: Vec[str] = str.lines("a\\nb\\n");')
        self.declare(lines, "Vec[str]")
        ln = self.fresh("ln")
        self.emit(f"for {ln} in {lines} {{")
        self.push_scope()
        self.declare(ln, "str", False)
        self.emit(f"  call io.print({ln}, \"|\");", "    ")
        self.pop_scope()
        self.emit("  }")
        self.emit('  call io.print("\\n");')
        parts = self.fresh("parts")
        self.emit(f'let {parts}: Vec[str] = str.split("a,b,c", ",");')
        self.declare(parts, "Vec[str]")
        self.emit(f"call io.print({parts}.len, \"\\n\");")
        for text in ('"123"', '"-77"', '"12x"'):
            self.emit(f"match str.parse_i64({text}) {{")
            self.emit('  Ok(n) => { call io.print("p ", n, "\\n"); },')
            self.emit('  Err(e) => { call io.print("perr ", e.kind, "\\n"); }')
            self.emit("}")
        self.emit('match str.parse_f64("1.5") {')
        self.emit('  Ok(x) => { call io.print("pf ", x, "\\n"); },')
        self.emit('  Err(e) => { call io.print("pferr ", e.kind, "\\n"); }')
        self.emit("}")
        ev = self.fresh("ev")
        self.emit(f"let {ev}: Vec[u8] = vec.with_cap(3);")
        self.declare(ev, "Vec[u8]")
        self.emit(f"call vec.push(mut {ev}, 104 as u8);")
        self.emit(f"call vec.push(mut {ev}, 105 as u8);")
        self.emit(f"call io.print(str.from_bytes({ev}), \" \", str.utf8_valid({ev}), \"\\n\");")
        # Consume the buffer with take_str.
        ts = self.fresh("ts")
        self.emit(f"let {ts}: str = buf.take_str({b});")
        self.declare(ts, "str")
        self.emit(f'call io.print({ts}, "\\n");')

    def gen_region(self):
        rng = self.rng
        self.used.update({"vec", "buf", "io"})
        self.feature("regions", "vec", "str_buf")
        self.emit("region {")
        self.push_scope()
        v = self.fresh("rv")
        self.emit(f"  let {v}: Vec[i64] = vec.with_cap(2);", "    ")
        self.declare(v, "Vec[i64]")
        self.emit(f"  call vec.push(mut {v}, {self.gen_int_expr('i64')});", "    ")
        self.emit(f"  call vec.push(mut {v}, {self.gen_int_expr('i64')});", "    ")
        b = self.fresh("rb")
        self.emit(f"  let {b}: Buf = buf.init();", "    ")
        self.declare(b, "Buf")
        self.emit(f'  call buf.push_str(mut {b}, "reg");', "    ")
        self.emit(f"  call io.print(buf.str({b}), \" \", {v}.len, \" \", {v}[0], \"\\n\");", "    ")
        ss = self.fresh("rss")
        self.emit(f"  let {ss}: i64 = sum_slice({v});", "    ")
        self.declare(ss, "i64")
        self.gen_print([(ss, "rsum")], "    ")
        self.pop_scope()
        self.emit("}")

    def gen_views(self):
        rng = self.rng
        self.feature("views", "arrays", "bounded_loops")
        self.helper_defs.append(
            "fn sum_view(v: view []i64) -> i64 {\n"
            "  let t: i64 = 0 as i64;\n"
            "  for e in v {\n"
            "    set t = t +% e;\n"
            "  }\n"
            "  ret t;\n"
            "}\n")
        a = self.fresh("sa")
        i = self.fresh("si")
        self.emit_let(a, "[i64; 3]", f"[{int_literal('i64', rng.randint(-5, 5))}, 2 as i64, 3 as i64]")
        self.emit_let(i, "i64", "0 as i64")
        # Mutate through a direct mut-parameter helper.
        self.emit(f"set {a}[0] = {self.gen_int_expr('i64')};")
        s = self.fresh("s")
        self.emit(f"let {s}: i64 = sum_slice({a});")
        self.declare(s, "i64")
        sv = self.fresh("sv")
        self.emit(f"let {sv}: i64 = sum_view(view {a});")
        self.declare(sv, "i64")
        self.gen_print([(s, "slice"), sv])
        # A local view-typed variable is illegal; keep views in calls only.
        # Call read_pair through a view parameter with a field place.
        p = self.fresh("vp")
        self.emit_let(p, "Pair", f"Pair {{ a: {self.gen_int_expr('i64')}, b: {self.gen_int_expr('i64')} }}")
        self.emit(f"call bump_pair(mut {p}, {self.gen_int_expr('i64')});")
        self.gen_print([(f"read_pair({p})", "vp")])

    def gen_break_cont(self):
        rng = self.rng
        self.feature("break_cont", "bounded_loops")
        acc = self.fresh("bc")
        self.emit_let(acc, "i64", "0 as i64")
        i = self.fresh("bi")
        self.emit_let(i, "u64", "0 as u64")
        self.emit(f"while {i} < 6 as u64 {{")
        self.emit(f"  set {i} = {i} + 1 as u64;", "    ")
        self.emit(f"  if {i} == 2 as u64 {{ cont; }}", "    ")
        self.emit(f"  if {i} == 5 as u64 {{ break; }}", "    ")
        self.emit(f"  set {acc} = {acc} +% ({i} as i64);", "    ")
        self.emit("}")
        k = self.fresh("bk")
        self.emit(f"for {k} in 0..4 {{")
        self.emit(f"  if {k} == 1 as u64 {{ cont; }}", "    ")
        self.emit(f"  if {k} == 3 as u64 {{ break; }}", "    ")
        self.emit(f"  set {acc} = {acc} +% ({k} as i64);", "    ")
        self.emit("}")
        vals = self.fresh("bvals")
        self.emit(f"let {vals}: [i64; 3] = [1 as i64, 2 as i64, 3 as i64];")
        self.declare(vals, "[i64; 3]")
        e = self.fresh("be")
        self.emit(f"for {e} in {vals} {{")
        self.emit(f"  if {e} == 2 as i64 {{ cont; }}", "    ")
        self.emit(f"  if {e} == 3 as i64 {{ break; }}", "    ")
        self.emit(f"  set {acc} = {acc} +% {e};", "    ")
        self.emit("}")
        self.gen_print([(acc, "bc")])

    def gen_frozen_mem(self):
        rng = self.rng
        self.used.update({"mem", "vec"})
        self.feature("frozen_mem", "vec")
        self.helper_defs.append(
            "fn frozen_sum(f: Frozen[Vec[i64]]) -> i64 {\n"
            "  let t: i64 = 0 as i64;\n"
            "  let i: u64 = 0 as u64;\n"
            "  while i < f.len {\n"
            "    set t = t +% f[i];\n"
            "    set i = i + 1 as u64;\n"
            "  }\n"
            "  ret t;\n"
            "}\n")
        v = self.fresh("fmv")
        self.emit(f"let {v}: Vec[i64] = vec.with_cap(4 as u64);")
        self.declare(v, "Vec[i64]")
        for _ in range(rng.randint(2, 4)):
            self.emit(f"call vec.push(mut {v}, {self.gen_int_expr('i64')});")
        f = self.fresh("fmf")
        self.emit(f"let {f}: Frozen[Vec[i64]] = mem.freeze({v});")
        self.declare(f, "Frozen[Vec[i64]]")
        self.emit(f'call io.print({f}.len, " ", {f}[0], " ", frozen_sum({f}), "\\n");')
        # mem.swap/fill/copy/eq_bytes on small vectors.
        a = self.fresh("ma")
        b = self.fresh("mb")
        self.emit(f"let {a}: Vec[u8] = vec.with_cap(3 as u64);")
        self.emit(f"let {b}: Vec[u8] = vec.with_cap(3 as u64);")
        self.declare(a, "Vec[u8]")
        self.declare(b, "Vec[u8]")
        for _ in range(3):
            self.emit(f"call vec.push(mut {a}, {rng.randint(0, 90)} as u8);")
            self.emit(f"call vec.push(mut {b}, {rng.randint(0, 90)} as u8);")
        self.emit(f"call mem.fill(mut {a}, {rng.randint(1, 9)} as u8);")
        self.emit(f"call mem.copy(mut {b}, {a});")
        self.emit(f'call io.print(mem.eq_bytes({a}, {b}), "\\n");')
        x = self.fresh("mx")
        y = self.fresh("my")
        self.emit_let(x, "i64", self.gen_int_expr("i64"))
        self.emit_let(y, "i64", self.gen_int_expr("i64"))
        self.emit(f"call mem.swap(mut {x}, mut {y});")
        self.gen_print([(x, "mx"), y])

    def gen_sort(self):
        rng = self.rng
        self.used.update({"sort", "vec"})
        self.feature("sort_builtin", "vec")
        self.helper_defs.append(
            "fn cmp_i64(a: i64, b: i64) -> i32 {\n"
            "  if a < b {\n    ret -1;\n  }\n"
            "  if a > b {\n    ret 1;\n  }\n"
            "  ret 0;\n"
            "}\n")
        v = self.fresh("sv")
        self.emit(f"let {v}: Vec[i64] = vec.with_cap(4 as u64);")
        self.declare(v, "Vec[i64]")
        for _ in range(rng.randint(2, 5)):
            self.emit(f"call vec.push(mut {v}, {self.gen_int_expr('i64')});")
        if rng.random() < 0.5:
            self.emit(f"call sort.i64(mut {v});")
        else:
            self.emit(f"call sort.by(mut {v}, cmp_i64);")
        si = self.fresh("si")
        self.emit(f"for {si} in 0..{v}.len {{")
        self.push_scope()
        self.declare(si, "u64", False)
        self.emit(f'  call io.print({v}[{si}], " ");', "    ")
        self.pop_scope()
        self.emit("}")
        self.emit('call io.print("\\n");')
        sv = self.fresh("ss")
        self.emit(f"let {sv}: Vec[str] = vec.with_cap(3 as u64);")
        self.declare(sv, "Vec[str]")
        for word in ("pear", "apple", "fig"):
            self.emit(f'call vec.push(mut {sv}, "{word}");')
        self.emit(f"call sort.str(mut {sv});")
        self.emit(f'call io.print({sv}[0], " ", {sv}[2], "\\n");')

    def gen_moves(self):
        rng = self.rng
        self.used.update({"vec", "mem"})
        self.feature("moves", "vec")
        self.helper_defs.append("struct Holder {\n  v: Vec[i64]\n}\n")
        make = self.fresh("mk")
        take = self.fresh("tk")
        self.helper_defs.append(
            f"fn {make}(n: u64) -> Vec[i64] {{\n"
            "  let v: Vec[i64] = vec.with_cap(n);\n"
            "  let i: u64 = 0 as u64;\n"
            "  while i < n {\n"
            "    call vec.push(mut v, i as i64);\n"
            "    set i = i + 1 as u64;\n"
            "  }\n"
            "  ret v;\n"
            "}\n")
        self.helper_defs.append(
            f"fn {take}(v: Vec[i64]) -> u64 {{\n"
            "  let n: u64 = v.len;\n"
            "  call vec.release(v);\n"
            "  ret n;\n"
            "}\n")
        v = self.fresh("mv")
        self.emit(f"let {v}: Vec[i64] = {make}(3 as u64);")
        self.declare(v, "Vec[i64]")
        self.emit(f'call io.print({v}.len, " ", {v}[0], "\\n");')
        moved = self.fresh("mm")
        self.emit(f"let {moved}: Vec[i64] = {v};")
        self.declare(moved, "Vec[i64]")
        n = self.fresh("mn")
        self.emit(f"let {n}: u64 = {take}({moved});")
        self.declare(n, "u64")
        self.gen_print([(n, "taken")])
        h = self.fresh("mh")
        self.emit(f"let {h}: Holder = Holder {{ v: vec.with_cap(2 as u64) }};")
        self.declare(h, "Holder")
        self.emit(f"call vec.push(mut {h}.v, {self.gen_int_expr('i64')});")
        empty = self.fresh("me")
        self.emit(f"let {empty}: Vec[i64] = vec.init();")
        self.declare(empty, "Vec[i64]")
        self.emit(f"call mem.swap(mut {h}.v, mut {empty});")
        self.gen_print([(f"{h}.v.len", "hv"), f"{empty}.len"])
        self.emit(f"call vec.release({empty});")
        flag2 = self.fresh("mf")
        self.emit_let(flag2, "bool", self.gen_bool_expr())
        c = self.fresh("mc")
        self.emit(f"let {c}: Vec[i64] = {make}(2 as u64);")
        self.declare(c, "Vec[i64]")
        self.emit(f"if {flag2} {{")
        t1 = self.fresh("mt")
        self.emit(f"  let {t1}: u64 = {take}({c});", "    ")
        self.emit(f'  call io.print({t1}, "\\n");', "    ")
        self.emit("} else {")
        t2 = self.fresh("mt")
        self.emit(f"  let {t2}: u64 = {take}({c});", "    ")
        self.emit(f'  call io.print({t2}, "\\n");', "    ")
        self.emit("}")

    def gen_helper_defs(self, count):
        rng = self.rng
        for _ in range(count):
            ty = rng.choice(INT_TYPES + FLOAT_TYPES + ("bool",))
            name = self.fresh("h")
            p0 = f"p{self.n}a"
            p1 = f"p{self.n}b"
            if ty == "bool":
                body = f"{p0} and ({p1} or {p0})"
            elif ty in FLOAT_TYPES:
                body = f"({p0} * {p1}) + {p0} / ({p1} + 2.0 as {ty}) + 0.0 as {ty}"
            else:
                ops = ["+%", "-%", "*%"]
                body = f"(({p0} {rng.choice(ops)} {p1}) {rng.choice(ops)} {p0})"
            pure = " pure" if rng.random() < 0.35 else ""
            if pure:
                self.feature("pure_fn")
            self.extra_helpers.append((name, ty, f"{p0}: {ty}, {p1}: {ty}", body))
            self.helper_defs.append(
                f"fn {name}({p0}: {ty}, {p1}: {ty}) -> {ty}{pure} {{\n"
                f"  ret {body};\n"
                f"}}\n")
            self.feature("helpers")
        return self.extra_helpers

    def gen_call_helper(self, indent="  "):
        if not self.extra_helpers:
            return
        name, ty, params, _body = self.rng.choice(self.extra_helpers)
        self.feature("helpers")
        a = self.gen_expr(ty)
        b = self.gen_expr(ty)
        if self.rng.random() < 0.5:
            self.emit(f"call {name}({a}, {b});", indent)
        else:
            v = self.fresh("hr")
            self.emit(f"let {v}: {ty} = {name}({a}, {b});", indent)
            self.declare(v, ty)
            self.gen_print([(v, "hr")], indent)

    def gen_random_stmt(self, depth, indent="  "):
        rng = self.rng
        choices = ["let", "set", "print", "if", "while", "call"]
        kind = rng.choice(choices)
        if kind == "let":
            ty = rng.choice(["i64", "i32", "u64", "u8", "bool", "f64", "f32"])
            name = self.fresh("r")
            self.emit_let(name, ty, self.gen_expr(ty), indent)
        elif kind == "set":
            ty = rng.choice(["i64", "i32", "u64", "i8", "u16", "bool", "f64"])
            vs = self.vars_for(ty, settable_only=True)
            if not vs:
                name = self.fresh("r")
                self.emit_let(name, ty, self.gen_expr(ty), indent)
            else:
                self.emit(f"set {rng.choice(vs)} = {self.gen_expr(ty)};", indent)
        elif kind == "print":
            ty = rng.choice(["i64", "i32", "u64", "u8", "bool", "f64", "f32"])
            v = self.pick_var(ty)
            val = v if v is not None else self.gen_expr(ty)
            self.gen_print([(val, None)], indent)
        elif kind == "if" and depth < 2:
            self.emit(f"if {self.gen_bool_expr()} {{", indent)
            self.push_scope()
            for _ in range(rng.randint(1, 2)):
                self.gen_random_stmt(depth + 1, indent + "  ")
            self.pop_scope()
            if rng.random() < 0.5:
                self.emit("} else {", indent)
                self.push_scope()
                for _ in range(rng.randint(1, 2)):
                    self.gen_random_stmt(depth + 1, indent + "  ")
                self.pop_scope()
            self.emit("}", indent)
        elif kind == "while" and depth < 2:
            self.feature("bounded_loops")
            counter = self.fresh("w")
            limit = rng.randint(1, 3)
            self.emit(f"let {counter}: i64 = {int_literal('i64', limit)};", indent)
            self.declare(counter, "i64", False)
            self.emit(f"while {counter} > 0 as i64 {{", indent)
            self.emit(f"  set {counter} = {counter} - 1 as i64;", indent)
            self.push_scope()
            self.declare(counter, "i64", False)
            for _ in range(rng.randint(1, 2)):
                self.gen_random_stmt(depth + 1, indent + "  ")
            self.pop_scope()
            self.emit("}", indent)
        else:
            self.gen_call_helper(indent)

    def gen_trap(self, kind):
        rng = self.rng
        self.feature("traps", f"trap_{kind}")
        self.emit(f'call io.print("trap {kind}\\n");')
        if kind == "overflow":
            ty = rng.choice(SIGNED_TYPES)
            mx = self.fresh("t")
            self.emit_let(mx, ty, max_int_literal(ty))
            y = self.fresh("y")
            self.emit(f"let {y}: {ty} = {mx} + (1 as {ty});")
            self.declare(y, ty)
            self.gen_print([(y, "y")])
        elif kind == "divzero":
            z = self.fresh("z")
            self.emit_let(z, "i64", "0 as i64")
            a = self.fresh("q")
            self.emit_let(a, "i64", int_literal("i64", rng.randint(1, 9)))
            y = self.fresh("y")
            self.emit(f"let {y}: i64 = {a} / {z};")
            self.declare(y, "i64")
            self.gen_print([(y, "y")])
        elif kind == "shift":
            a = self.fresh("t")
            self.emit_let(a, "u8", "1 as u8")
            n = self.fresh("n")
            self.emit_let(n, "u8", "8 as u8")
            y = self.fresh("y")
            self.emit(f"let {y}: u8 = {a} << {n};")
            self.declare(y, "u8")
            self.gen_print([(y, "y")])
        elif kind == "bounds":
            self.used.add("vec")
            v = self.fresh("tv")
            self.emit(f"let {v}: Vec[i64] = vec.with_cap(1);")
            self.declare(v, "Vec[i64]")
            self.emit(f"call vec.push(mut {v}, 3 as i64);")
            idx = self.fresh("bi")
            self.emit_let(idx, "u64", "2 as u64")
            self.emit(f'call io.print({v}[{idx}], "\\n");')
        elif kind == "float_cast":
            f = self.fresh("tf")
            self.emit_let(f, "f64", "1e300 as f64")
            n = self.fresh("tn")
            self.emit(f"let {n}: i64 = {f} as i64;")
            self.declare(n, "i64")
            self.gen_print([(n, "n")])
        elif kind == "explicit":
            self.used.add("os")
            self.emit('call os.trap("fuzz trap\\n");')
        elif kind == "test_fail":
            self.used.add("test")
            self.emit('call test.fail("fuzz check\\n");')
        elif kind == "str_scan":
            self.used.add("str")
            s = self.fresh("ss")
            self.emit_let(s, "str", '"abc"')
            from_i = self.fresh("sf")
            self.emit_let(from_i, "u64", "5 as u64")
            end_i = self.fresh("se")
            self.emit_let(end_i, "u64", "6 as u64")
            r = self.fresh("sr")
            self.emit(f"let {r}: u64 = str.scan({s}, {from_i}, {end_i}, b'a');")
            self.declare(r, "u64")
            self.gen_print([(r, "scan")])
        else:
            raise ValueError(kind)

    def generate(self) -> str:
        rng = self.rng
        self.push_scope()
        # Seed a few cross-block variables so expression generation has choices.
        for ty, name in (("i64", "seed"), ("i32", "si"), ("u64", "su"),
                         ("bool", "flag"), ("f64", "fd")):
            self.emit_let(name, ty, self.gen_expr(ty))
        self.gen_widths()
        self.gen_floats()
        if rng.random() < 0.42:
            self.gen_arrays()
        if rng.random() < 0.38:
            self.gen_structs()
        if rng.random() < 0.38:
            self.gen_enums()
        self.gen_capability()
        if rng.random() < 0.38:
            self.gen_vec()
        if rng.random() < 0.36:
            self.gen_map()
        if rng.random() < 0.38:
            self.gen_str_buf()
        if rng.random() < 0.32:
            self.gen_region()
        if rng.random() < 0.35:
            self.gen_views()
        if rng.random() < 0.32:
            self.gen_break_cont()
        if rng.random() < 0.32:
            self.gen_frozen_mem()
        if rng.random() < 0.30:
            self.gen_sort()
        if rng.random() < 0.30:
            self.gen_moves()
        helpers = self.gen_helper_defs(rng.randint(1, 1))
        for _ in range(rng.randint(1, 3)):
            self.gen_random_stmt(0)
        # Exercise generated helper calls once regardless of random statements.
        if helpers:
            self.gen_call_helper()
        # Loop coverage: a deterministic bounded while if not already present.
        if "bounded_loops" not in self.features:
            self.feature("bounded_loops")
            c = self.fresh("lc")
            self.emit(f"let {c}: i64 = 2 as i64;")
            self.declare(c, "i64", False)
            self.emit(f"while {c} > 0 as i64 {{")
            self.emit(f"  set {c} = {c} - 1 as i64;", "    ")
            self.emit('  call io.print("L\\n");', "    ")
            self.emit("}")
        # Trap programs run the trap at the end so all preceding coverage runs.
        trap_kind = self.force_trap
        if trap_kind is None and rng.random() < 0.12:
            trap_kind = rng.choice(TRAP_KINDS)
        if trap_kind is not None:
            self.gen_trap(trap_kind)
        # Deterministic return code from a small expression.
        rc = self.fresh("rc")
        self.emit_let(rc, "u64", f"({self.gen_int_expr('u64')} % 7 as u64)")
        self.emit(f"ret ({rc} % 90 as u64) as i32;")
        self.pop_scope()
        # Build final source.
        header = "\n".join(f"use {m};" for m in sorted(self.used)) + "\n\n"
        prelude = PRELUDE
        extra = "".join(self.helper_defs)
        main = "fn main() -> i32" + (" provider" if rng.random() < 0.15 else "") + " {\n"
        body = "\n".join(self.lines) + "\n"
        return header + prelude + extra + main + body + "}\n"


PRELUDE = """struct Pair {
  a: i64,
  b: i64
}

struct Cap {
  state: Pair,
  read: fn(view Pair) -> i64,
  bump: fn(mut Pair, i64) -> i64
}

enum Op {
  Add(i64),
  Sub(i64),
  Neg
}

fn read_pair(p: view Pair) -> i64 {
  ret p.a +% p.b;
}

fn bump_pair(p: mut Pair, by: i64) -> i64 {
  set p.a = p.a +% by;
  ret p.a;
}

fn apply_view(f: fn(view Pair) -> i64, p: Pair) -> i64 {
  ret f(p);
}

fn apply_mut(f: fn(mut Pair, i64) -> i64, p: mut Pair, by: i64) -> i64 {
  ret f(mut p, by);
}

fn call_field(c: view Cap) -> i64 {
  ret c.read(c.state);
}

fn call_field_mut(c: mut Cap, by: i64) -> i64 {
  ret c.bump(mut c.state, by);
}

fn field_as_value(c: view Cap) -> i64 {
  let f: fn(view Pair) -> i64 = c.read;
  ret f(c.state);
}

fn prov_pair(s: view Pair) -> i64 provider {
  let _t: u64 = time.mono();
  let r: Rng = rand.pcg32(7 as u64, 3 as u64);
  let _v: u64 = rand.next(mut r);
  ret s.a +% s.b +% 1 as i64;
}

fn prov_bump(s: mut Pair, by: i64) -> i64 provider {
  let _t: u64 = wall_probe();
  set s.a = s.a +% by;
  ret s.a;
}

fn wall_probe() -> u64 provider {
  ret time.wall();
}

fn prov_chain(s: view Pair) -> i64 provider {
  ret prov_pair(s) +% 1 as i64;
}

fn pure_sum(a: i64, b: i64) -> i64 pure {
  ret math.abs(a) +% b;
}

fn apply_op(x: i64, op: Op) -> i64 {
  match op {
    Add(n) => { ret x +% n; },
    Sub(n) => { ret x -% n; },
    Neg => { ret (0 as i64 -% x); }
  }
}

fn sum_slice(v: []i64) -> i64 {
  let t: i64 = 0 as i64;
  for e in v {
    set t = t +% e;
  }
  ret t;
}
"""


def gen_program2(rng):
    return ProgramGen(rng).generate()


def gen_program(rng):
    return gen_program2(rng)


# ---------------------------------------------------------------- validators

_LOOP_RE = re.compile(r"^(\s*)while ([A-Za-z_][A-Za-z0-9_]*) > 0 \{$")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_IGNORED = {
    "call", "else", "false", "fn", "helper", "i32", "i64", "if", "io", "let",
    "main", "print", "ret", "set", "true", "use", "while",
}


def loop_problems(src):
    """Validate the simple bounded while form used by the self-test fixture."""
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


def structural_problems(src):
    """Cheap lexical well-formedness checks independent of the compiler."""
    problems = []
    # Brace/paren/bracket balance, ignoring strings and comments.
    depth = {"{": 0, "(": 0, "[": 0}
    pairs = {"}": "{", ")": "(", "]": "["}
    i = 0
    line = 1
    while i < len(src):
        c = src[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if c == "/" and i + 1 < len(src) and src[i + 1] == "/":
            while i < len(src) and src[i] != "\n":
                i += 1
            continue
        if c == '"':
            i += 1
            while i < len(src):
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == '"':
                    i += 1
                    break
                if src[i] == "\n":
                    line += 1
                i += 1
            continue
        if c in depth:
            depth[c] += 1
        elif c in pairs:
            depth[pairs[c]] -= 1
            if depth[pairs[c]] < 0:
                problems.append(f"line {line}: unmatched {c}")
        i += 1
    for ch, n in depth.items():
        if n:
            problems.append(f"{n} unmatched {ch}")
    if src.count("fn main(") != 1:
        problems.append("expected exactly one fn main(")
    if "boofhead" in src:
        problems.append("generator emitted placeholder text")
    for use in re.findall(r"^\s*use ([a-z_]+);$", src, re.M):
        if use not in src.replace(f"use {use};", ""):
            problems.append(f"unused import {use}")
    # Effectful calls outside main/provider must not be generated.
    current_fn = None
    is_provider = False
    effect_re = re.compile(r"\b(io|os|time|rand|par|task)\.[A-Za-z_]")
    for lineno, raw in enumerate(src.splitlines(), 1):
        stripped = raw.strip()
        m = re.match(r"fn\s+([A-Za-z_][A-Za-z0-9_]*)\(", stripped)
        if m and stripped.endswith("{"):
            current_fn = m.group(1)
            head = stripped.rsplit("->", 1)[-1] if "->" in stripped else ""
            is_provider = "provider" in head
            continue
        if stripped == "}":
            current_fn = None
            is_provider = False
        if current_fn is not None and current_fn != "main" and not is_provider:
            if effect_re.search(stripped):
                problems.append(f"line {lineno}: effectful call in ordinary function {current_fn}")
    return problems


def feature_summary(src, features):
    """Return a feature map from explicit metadata and source markers."""
    return features


# ---------------------------------------------------------------- self-test


def _check_generated_samples():
    """Compile a few generated programs; returns errors if any fail to check."""
    errors = []
    if not BOOFHEAD.exists():
        return errors
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "main.bh"
        for seed in range(8):
            rng = random.Random(f"selftest:{seed}")
            src = ProgramGen(rng).generate()
            p.write_text(src, encoding="utf-8")
            r = run([str(BOOFHEAD), "check", "main.bh"], cwd=td, timeout=120)
            if r is None:
                errors.append(f"selftest check timeout seed {seed}")
                continue
            if r.returncode != 0 or is_internal_error(r.returncode, r.stderr):
                detail = r.stderr.decode("utf-8", "replace").splitlines()
                errors.append(f"selftest check seed {seed}: "
                              f"{detail[0] if detail else 'exit ' + str(r.returncode)}")
    return errors


def self_test():
    failures = []

    def check(ok, label):
        print(f"  {'ok' if ok else 'FAIL'} {label}")
        if not ok:
            failures.append(label)

    gen_errors = []
    programs = loops = branches = calls = 0
    features = Counter()
    for seed in range(120):
        rng = random.Random(seed)
        gen = ProgramGen(rng)
        src = gen.generate()
        programs += 1
        loops += "while " in src
        branches += "if " in src
        calls += "helper(" in src
        features.update(gen.features)
        for problem in structural_problems(src):
            gen_errors.append(f"seed {seed} structure: {problem}")
            break
        # Old simple validators still check the legacy fixture shapes.
        for problem in loop_problems(src):
            gen_errors.append(f"seed {seed} loop: {problem}")
            break
        if ("io.print(" in src) and ("use io;" not in src):
            gen_errors.append(f"seed {seed}: io used without import")
    # Every trap kind is explicitly generated at least once.
    for kind in TRAP_KINDS:
        rng = random.Random("trap:" + kind)
        gen = ProgramGen(rng, force_trap=kind)
        src = gen.generate()
        if f"trap_{kind}" not in gen.features:
            gen_errors.append(f"trap kind {kind} not marked")
        for problem in structural_problems(src):
            gen_errors.append(f"trap {kind} structure: {problem}")
            break

    if gen_errors:
        check(False, f"generated programs: {gen_errors[0]}")
    else:
        check(True, f"generated {programs} programs with valid structure")

    # Compiler validation of generated samples (well-formedness).
    compile_errors = _check_generated_samples()
    if compile_errors:
        check(False, f"generated programs check cleanly: {compile_errors[0]}")
    else:
        check(True, "generated sample programs pass boofhead check")

    missing = [f for f in REQUIRED_FEATURES if features[f] == 0]
    check(not missing,
          f"feature coverage: {len(REQUIRED_FEATURES)} classes"
          + (f" missing {missing}" if missing else " present")
          + f" ({sum(features[f] for f in REQUIRED_FEATURES)} hits)")
    check(features["traps"] > 0,
          f"feature coverage: {features['traps']} trap programs generated")
    # Verify all trap kinds are accepted by check (traps are runtime).
    trap_errors = []
    if BOOFHEAD.exists():
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "main.bh"
            for kind in TRAP_KINDS:
                gen = ProgramGen(random.Random("trapcheck:" + kind), force_trap=kind)
                p.write_text(gen.generate(), encoding="utf-8")
                r = run([str(BOOFHEAD), "check", "main.bh"], cwd=td, timeout=120)
                if r is None or r.returncode != 0:
                    detail = (r.stderr.decode("utf-8", "replace").splitlines()[0]
                              if r is not None and r.stderr else "exit " + str(
                                  r.returncode if r is not None else "timeout"))
                    trap_errors.append(f"{kind}: {detail}")
    check(not trap_errors, f"all {len(TRAP_KINDS)} trap constructions check cleanly")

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
    check(not gate_passes(0, 0, 0, 0, 1), "build errors fail the gate")
    check(gate_passes(0, 0, 0, 0), "clean counts pass the gate")
    check(is_internal_error(3, b""), "exit 3 counts as an internal error")
    check(is_internal_error(0, b"boofhead: internal error: x"),
          "internal error text is detected")
    check(not is_internal_error(1, b"error[E0201]"),
          "ordinary diagnostics are not internal errors")
    check(not is_internal_error(101, b"trap: T0004"),
          "program traps are not internal errors")
    check(is_unsupported(3, b"boofhead: internal error: the asm backend does not cover x"),
          "asm unsupported message is classified")
    check(not is_unsupported(3, b"boofhead: internal error: real bug"),
          "ordinary internal error is not unsupported")
    check(index_rng(42, 17).random() == index_rng(42, 17).random(),
          "seed+index replay RNG is deterministic")
    check(index_rng(42, 17).random() != index_rng(42, 18).random(),
          "replay sees distinct indexes")

    # A timeout must kill descendants too, not leave a compiled program running.
    if os.name == "posix":
        with tempfile.TemporaryDirectory() as td:
            pidfile = Path(td) / "child.pid"
            script = (
                "import subprocess, sys, time\n"
                "child = subprocess.Popen([sys.executable, '-c', "
                "'import time; time.sleep(60)'])\n"
                "open(sys.argv[1], 'w').write(str(child.pid))\n"
                "time.sleep(60)\n"
            )
            got = run([sys.executable, "-c", script, str(pidfile)],
                      timeout=1.0)
            child_pid = int(pidfile.read_text()) if pidfile.exists() else 0
            gone = child_pid > 0
            if gone:
                for _ in range(50):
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
            check(got is None, "timeout returns None")
            check(gone, "timeout kills descendant process tree")

    print("self-test: ok" if not failures else f"self-test: FAILED ({len(failures)})")
    return 0 if not failures else 1


# ------------------------------------------------------------------ campaign


def index_rng(seed, index):
    digest = hashlib.sha256(f"{seed}:{index}".encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def evaluate_program(seed, index, src, timeout):
    """Run one generated program through check, build and every backend lane."""
    out = {
        "seed": seed,
        "index": index,
        "src": src,
        "check_ok": False,
        "accepted": False,
        "rejected": False,
        "crashed": 0,
        "miscompiled": 0,
        "timeouts": 0,
        "internal_errors": 0,
        "build_errors": 0,
        "unsupported": Counter(),
        "unsupported_reasons": Counter(),
        "compared": Counter(),
        "failure": None,
        "lane_outcomes": {},
    }

    def fail(kind, reason, command=None):
        if out["failure"] is None:
            out["failure"] = {"kind": kind, "reason": reason, "command": command}

    with tempfile.TemporaryDirectory(prefix="boofhead-fuzz-") as tdname:
        td = Path(tdname)
        (td / "main.bh").write_text(src, encoding="utf-8")
        check = invoke([str(BOOFHEAD), "check", "main.bh"], cwd=td, timeout=timeout)
        if check is None:
            out["timeouts"] += 1
            fail("timeout", "check timed out", "./boofhead check main.bh")
            return out
        if is_internal_error(check.returncode, check.stderr):
            out["internal_errors"] += 1
            out["crashed"] += 1
            fail("internal-error", f"check exit {check.returncode}: "
                 + check.stderr.decode("utf-8", "replace").splitlines()[0]
                 if check.stderr else f"check exit {check.returncode}",
                 "./boofhead check main.bh")
            return out
        if check.returncode < 0 or b"Sanitizer" in check.stderr or b"runtime error" in check.stderr:
            out["crashed"] += 1
            fail("crash", f"check signal {check.returncode}", "./boofhead check main.bh")
            return out
        if check.returncode not in (0, 1):
            out["crashed"] += 1
            fail("crash", f"check exit {check.returncode}", "./boofhead check main.bh")
            return out
        if check.returncode == 1:
            out["rejected"] = True
            detail = check.stderr.decode("utf-8", "replace").splitlines()
            fail("rejected", detail[0] if detail else "check rejected valid program",
                 "./boofhead check main.bh")
            return out
        out["check_ok"] = True
        out["accepted"] = True
        lanes = [
            ("c", ["--emit=c"]),
            ("asm0", ["--emit=asm", "--opt=0"]),
            ("asm1", ["--emit=asm", "--opt=1"]),
            ("asm2", ["--emit=asm", "--opt=2"]),
        ]
        for lane, flags in lanes:
            exe = td / f"prog-{lane}"
            cmd = [str(BOOFHEAD), "build", "main.bh", *flags, "-o", str(exe)]
            build = invoke(cmd, cwd=td, timeout=timeout)
            if build is None:
                out["timeouts"] += 1
                fail("timeout", f"build {lane} timed out",
                     f"./boofhead build main.bh {' '.join(flags)} -o out")
                continue
            if is_unsupported(build.returncode, build.stderr):
                out["unsupported"][lane] += 1
                line = build.stderr.decode("utf-8", "replace").splitlines()
                reason = line[0] if line else "unsupported"
                reason = reason.split("cover ", 1)[-1][:120]
                out["unsupported_reasons"][f"{lane}: {reason}"] += 1
                continue
            if is_internal_error(build.returncode, build.stderr):
                out["internal_errors"] += 1
                out["crashed"] += 1
                line = build.stderr.decode("utf-8", "replace").splitlines()
                fail("internal-error", f"build {lane} exit {build.returncode}: "
                     + (line[0] if line else ""),
                     f"./boofhead build main.bh {' '.join(flags)} -o out")
                continue
            if build.returncode < 0 or b"Sanitizer" in build.stderr or b"runtime error" in build.stderr:
                out["crashed"] += 1
                fail("crash", f"build {lane} signal {build.returncode}",
                     f"./boofhead build main.bh {' '.join(flags)} -o out")
                continue
            if build.returncode != 0:
                out["build_errors"] += 1
                fail("build-error", f"build {lane} exit {build.returncode}",
                     f"./boofhead build main.bh {' '.join(flags)} -o out")
                continue
            runp = invoke([str(exe)], cwd=td, timeout=timeout)
            if runp is None:
                out["timeouts"] += 1
                fail("timeout", f"run {lane} timed out",
                     f"./boofhead run main.bh {' '.join(flags)}")
                continue
            if runp.returncode < 0:
                out["crashed"] += 1
                fail("crash", f"run {lane} signal {runp.returncode}",
                     f"./boofhead run main.bh {' '.join(flags)}")
                continue
            out["lane_outcomes"][lane] = (runp.stdout, runp.stderr, runp.returncode)
            out["compared"][lane] += 1
        c_out = out["lane_outcomes"].get("c")
        if c_out is not None:
            for lane in ("asm0", "asm1", "asm2"):
                other = out["lane_outcomes"].get(lane)
                if other is not None and other != c_out:
                    out["miscompiled"] += 1
                    diff = {
                        "c": c_out,
                        "lane": lane,
                        "other": other,
                    }
                    fail("miscompile",
                         f"{lane} differs from C: c rc={c_out[2]} "
                         f"{lane} rc={other[2]} out={c_out[0]!r} vs {other[0]!r} "
                         f"err={c_out[1]!r} vs {other[1]!r}",
                         f"./boofhead run main.bh --emit=c  # vs --emit={lane[:3]} "
                         f"--opt={lane[3:]}")
                    out["failure"]["diff"] = diff
    return out


def save_failure_artifacts(result):
    """Write the failing program and exact commands next to the gate."""
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    kind = result["failure"]["kind"] if result["failure"] else "failure"
    base = ARTIFACTS / f"{kind}_{result['seed']}_{result['index']}"
    src_path = base.with_suffix(".bh")
    src_path.write_text(result["src"], encoding="utf-8")
    lines = [
        f"seed={result['seed']} index={result['index']} kind={kind}",
        f"reason={result['failure']['reason'] if result['failure'] else ''}",
        f"replay=python3 tools/fuzz.py --replay {result['seed']} --index {result['index']}",
        f"check=./boofhead check {src_path}",
        f"c=./boofhead run {src_path} --emit=c",
        f"asm0=./boofhead run {src_path} --emit=asm --opt=0",
        f"asm1=./boofhead run {src_path} --emit=asm --opt=1",
        f"asm2=./boofhead run {src_path} --emit=asm --opt=2",
    ]
    if result["failure"] and result["failure"].get("command"):
        lines.append(f"failed_command={result['failure']['command']}")
    if result["failure"] and result["failure"].get("diff"):
        c = result["failure"]["diff"]["c"]
        other = result["failure"]["diff"]["other"]
        lines.append(f"c_out={c!r}")
        lines.append(f"{result['failure']['diff']['lane']}_out={other!r}")
    meta = base.with_suffix(".txt")
    meta.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return src_path, meta, lines


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--seeds", default=None,
                    help="comma-separated seeds for a campaign (overrides --seed)")
    ap.add_argument("--replay", type=int, default=None,
                    help="replay one program from this seed")
    ap.add_argument("--index", type=int, default=None,
                    help="program index within a seed for replay")
    ap.add_argument("--jobs", type=int, default=0,
                    help="parallel programs (default: up to 4)")
    ap.add_argument("--timeout", type=int, default=TIMEOUT,
                    help="per command timeout in seconds")
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--self-test", action="store_true",
                    help="run generator and accounting self-tests")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
    if not BOOFHEAD.exists():
        print("boofhead launcher missing", file=sys.stderr)
        return 3

    replay_mode = args.replay is not None or args.index is not None
    if args.replay is not None:
        seeds = [args.replay]
    elif args.seeds:
        try:
            seeds = [int(x) for x in args.seeds.split(",") if x.strip()]
        except ValueError:
            print("invalid --seeds", file=sys.stderr)
            return 3
        if not seeds:
            print("empty --seeds", file=sys.stderr)
            return 3
    else:
        seeds = [args.seed]

    work = []
    if replay_mode:
        seed = args.replay if args.replay is not None else args.seed
        index = args.index if args.index is not None else 0
        work.append((seed, index))
    else:
        for seed in seeds:
            for index in range(args.count):
                work.append((seed, index))

    jobs = args.jobs if args.jobs > 0 else min(4, os.cpu_count() or 1)
    results = []
    if len(work) <= 1 or jobs == 1:
        for seed, index in work:
            gen = ProgramGen(index_rng(seed, index))
            src = gen.generate()
            r = evaluate_program(seed, index, src, args.timeout)
            r["features"] = gen.features
            r["used"] = gen.used
            if r["failure"]:
                p, _m, lines = save_failure_artifacts(r)
                print(f"FAIL seed={seed} index={index} {r['failure']['kind']}: "
                      f"{r['failure']['reason']} saved={p}")
            results.append(r)
    else:
        def do_one(item):
            seed, index = item
            gen = ProgramGen(index_rng(seed, index))
            src = gen.generate()
            r = evaluate_program(seed, index, src, args.timeout)
            r["features"] = gen.features
            r["used"] = gen.used
            return r

        done = 0
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = {pool.submit(do_one, item): item for item in work}
            for fut in as_completed(futures):
                try:
                    r = fut.result()
                except Exception as exc:  # pragma: no cover
                    print(f"tooling error: {exc}", file=sys.stderr)
                    return 3
                if r["failure"]:
                    p, _m, lines = save_failure_artifacts(r)
                    print(f"FAIL seed={r['seed']} index={r['index']} "
                          f"{r['failure']['kind']}: {r['failure']['reason']} saved={p}")
                results.append(r)
                done += 1
                if done % 50 == 0 or done == len(work):
                    bad = sum(1 for x in results if x["failure"])
                    print(f"[{done}/{len(work)}] accepted={sum(x['accepted'] for x in results)} "
                          f"failures={bad}")
        results.sort(key=lambda x: (x["seed"], x["index"]))

    generated = len(results)
    accepted = sum(1 for r in results if r["accepted"])
    rejected = sum(1 for r in results if r["rejected"])
    crashed = sum(r["crashed"] for r in results)
    miscompiled = sum(r["miscompiled"] for r in results)
    timeouts = sum(r["timeouts"] for r in results)
    internal_errors = sum(r["internal_errors"] for r in results)
    build_errors = sum(r["build_errors"] for r in results)
    unsupported = Counter()
    unsupported_reasons = Counter()
    compared = Counter()
    features = Counter()
    per_seed = {}
    failures = []
    for r in results:
        unsupported.update(r["unsupported"])
        unsupported_reasons.update(r["unsupported_reasons"])
        compared.update(r["compared"])
        features.update(r.get("features", set()))
        if r["failure"]:
            failures.append(r)
        ps = per_seed.setdefault(r["seed"], Counter())
        ps["generated"] += 1
        ps["accepted"] += int(r["accepted"])
        ps["rejected"] += int(r["rejected"])
        ps["crashed"] += r["crashed"]
        ps["miscompiled"] += r["miscompiled"]
        ps["timeouts"] += r["timeouts"]
        ps["internal_errors"] += r["internal_errors"]
        ps["build_errors"] += r["build_errors"]

    # Counting assertions for generator acceptance and feature coverage.
    acceptance_ok = True
    if not replay_mode and generated >= 5:
        acceptance_ok = accepted * 100 >= generated * 95
    coverage_missing = [f for f in REQUIRED_FEATURES if features[f] == 0]
    coverage_ok = True
    if not replay_mode and generated >= 50:
        coverage_ok = not coverage_missing
    compared_total = sum(compared.values())
    compare_ok = True
    if not replay_mode and accepted > 0:
        compare_ok = compared_total >= accepted * 3 * 80 // 100

    print(f"generated: {generated}")
    print(f"accepted: {accepted}")
    print(f"rejected: {rejected}")
    print(f"crashed: {crashed}")
    print(f"miscompiled: {miscompiled}")
    print(f"timeouts: {timeouts}")
    print(f"internal_errors: {internal_errors}")
    print(f"build_errors: {build_errors}")
    for lane in ("c", "asm0", "asm1", "asm2"):
        print(f"compared_{lane}: {compared[lane]}")
        print(f"unsupported_{lane}: {unsupported[lane]}")
    total_unsupported = sum(unsupported.values())
    print(f"unsupported: {total_unsupported}")
    print(f"compare_total: {compared_total}")
    if not replay_mode:
        print(f"acceptance: {'PASS' if acceptance_ok else 'FAIL'} "
              f"({accepted}/{generated})")
        print(f"coverage: {'PASS' if coverage_ok else 'FAIL'} "
              f"({len(features)}/ {len(REQUIRED_FEATURES)} required classes)"
              + (f" missing {coverage_missing}" if coverage_missing else ""))
        print(f"comparison_rate: {'PASS' if compare_ok else 'FAIL'}")
    if unsupported_reasons:
        print("unsupported reasons:")
        for reason, n in sorted(unsupported_reasons.items(),
                                key=lambda kv: (-kv[1], kv[0]))[:12]:
            print(f"  {n:4d}  {reason}")

    # Save and print exact minimal repros for every distinct failing program.
    saved_any = False
    if failures:
        print("failures:")
        for r in failures[:20]:
            saved_any = True
            src_path, meta, lines = save_failure_artifacts(r)
            print(f"  seed={r['seed']} index={r['index']} "
                  f"kind={r['failure']['kind']}: {r['failure']['reason']}")
            print(f"    saved: {src_path}")
            for line in lines:
                if "=" in line and not line.startswith("replay="):
                    print(f"    {line}")
            print(f"    replay: python3 tools/fuzz.py --replay {r['seed']} --index {r['index']}")
    else:
        # Do not leave stale failure artifacts from an earlier run in the tree.
        if ARTIFACTS.exists():
            for path in ARTIFACTS.glob("*"):
                try:
                    if path.is_file():
                        path.unlink()
                except OSError:
                    pass

    all_ok = gate_passes(crashed, miscompiled, timeouts, internal_errors, build_errors)
    tooling_ok = acceptance_ok and coverage_ok and compare_ok

    if args.record:
        GATES.mkdir(parents=True, exist_ok=True)
        lines = [
            "FUZZ seeded compiler robustness fuzzer",
        ]
        seed_text = ",".join(str(s) for s in seeds)
        lines.append(f"seed: {seed_text}")
        if len(seeds) == 1 and not replay_mode:
            lines.append(f"count: {args.count}")
        else:
            lines.append("seeds: " + seed_text)
            lines.append(f"count: {len(work)}")
        lines.extend([
            f"generated: {generated}",
            f"accepted: {accepted}",
            f"rejected: {rejected}",
            f"crashed: {crashed}",
            f"miscompiled: {miscompiled}",
            f"timeouts: {timeouts}",
            f"internal_errors: {internal_errors}",
            f"build_errors: {build_errors}",
            f"compared_c: {compared['c']}",
            f"compared_asm0: {compared['asm0']}",
            f"compared_asm1: {compared['asm1']}",
            f"compared_asm2: {compared['asm2']}",
            f"unsupported: {total_unsupported}",
            f"unsupported_asm0: {unsupported['asm0']}",
            f"unsupported_asm1: {unsupported['asm1']}",
            f"unsupported_asm2: {unsupported['asm2']}",
            f"acceptance: {'PASS' if acceptance_ok else 'FAIL'}",
            f"coverage: {'PASS' if coverage_ok else 'FAIL'}",
            f"comparison_rate: {'PASS' if compare_ok else 'FAIL'}",
        ])
        if len(seeds) > 1 or replay_mode:
            for seed in sorted(per_seed):
                ps = per_seed[seed]
                lines.append(
                    f"seed_stats: seed={seed} generated={ps['generated']} "
                    f"accepted={ps['accepted']} rejected={ps['rejected']} "
                    f"crashed={ps['crashed']} miscompiled={ps['miscompiled']} "
                    f"timeouts={ps['timeouts']} internal_errors={ps['internal_errors']}")
        lines.append("coverage_features:")
        for f in REQUIRED_FEATURES:
            lines.append(f"  {f}: {features[f]}")
        lines.append(f"result: {'PASS' if all_ok and tooling_ok else 'FAIL'}")
        GATE_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"recorded {GATE_FILE}")

    if not all_ok:
        if not replay_mode:
            replay_cmd = f"python3 tools/fuzz.py --replay {seeds[0]} --index " + (
                str(failures[0]["index"]) if failures else "0")
            print("REPLAY: " + replay_cmd, file=sys.stderr)
        return 1
    if not tooling_ok:
        return 3
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
