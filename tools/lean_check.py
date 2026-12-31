#!/usr/bin/env python3
"""Lean 4 proof gate for Boofhead.

Checks the machine-checked Lean models in `lean/BoofheadLean/` (affine moves
and consuming release, unconditional capability rules, region depth/escape,
statement-scoped views and exclusivity, Frozen sharing/pure kernels and
task/region join, and the fixed 16 KiB task-stack byte guard), then compiles
selected Boofhead programs with the checked-in `./boofhead` compiler, reflects
a clearly specified subset of the emitted C into Lean, and checks the static
theorems about that generated code.

It also runs negative mutation tests: both the Lean models (weakened guards)
and the emitted C artifacts are deliberately broken, and Lean must reject each
mutant at the named theorem. After the kernel checks, every registered core
theorem (and every other public core theorem) and every generated theorem is
audited with `#print axioms`; any dependency beyond Lean's standard axioms
(`propext`, `Classical.choice`, `Quot.sound`) fails the gate.

Run from the repository root:

  python3 tools/lean_check.py --check
  python3 tools/lean_check.py --record    # also writes gates/LEAN.txt
  python3 tools/lean_check.py --coverage  # classify all emitted C against lean/coverage.txt
  python3 tools/lean_check.py --record-coverage  # rewrite that baseline deliberately

Exit codes: 0 every check passed, 1 a check or mutation failed, 3 tooling or
translation error.
"""

from __future__ import annotations

import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEAN_DIR = ROOT / "lean"
BOOFHEAD = ROOT / "boofhead"
GATE = ROOT / "gates" / "LEAN.txt"
TEMPLATE = LEAN_DIR / "EmittedProofs.lean.in"
BUILD = ROOT / "build" / "lean"
GEN_DIR = BUILD / "generated"
MUT_DIR = BUILD / "mutants"
CACHE_DIR = BUILD / "cache"
TMP_DIR = BUILD / "tmp"
OBJ_DIR = BUILD / "obj"
TIMEOUT = 180

PROGRAMS = {
    "overflow": "corpus/traps/overflow/main.bh",
    "bounds": "corpus/traps/bounds/main.bh",
    "sum": "examples/sum.bh",
    "divzero": "corpus/traps/divzero/main.bh",
    "shift": "corpus/traps/shift/main.bh",
    "math_abs": "corpus/traps/math_abs/main.bh",
    "explicit": "corpus/traps/explicit/main.bh",
    "bounds_str": "corpus/traps/bounds_str/main.bh",
    "str_scan_bounds": "corpus/traps/str_scan_bounds/main.bh",
    "container": "corpus/traps/container_after_release/main.bh",
    "task_stack": "corpus/traps/task_stack/main.bh",
    "float_nan": "corpus/traps/float_nan/main.bh",
    "float_range": "corpus/traps/float_range/main.bh",
    "nested": "corpus/traps/nested/main.bh",
    "deep": "corpus/traps/deep/main.bh",
    "stack": "corpus/traps/stack/main.bh",
}

# Programs reflected as a small table of emitted `F_main_*` functions.
CALL_PROGRAMS = {"nested", "deep", "stack"}

# Straight-line reflected functions: program key -> (Lean definition name,
# generated theorem name, expected trap constructor).
STRAIGHT_PROGRAMS = {
    "overflow": ("emittedOverflowFunc", "emitted_overflow_traps", "overflow"),
    "divzero": ("emittedDivzeroFunc", "emitted_divzero_traps", "divzero"),
    "shift": ("emittedShiftFunc", "emitted_shift_traps", "shift"),
    "math_abs": ("emittedMathAbsFunc", "emitted_math_abs_traps", "overflow"),
    "explicit": ("emittedExplicitFunc", "emitted_explicit_traps", "explicit"),
    "bounds_str": ("emittedBoundsStrFunc", "emitted_bounds_str_traps", "bounds"),
    "container": ("emittedContainerFunc", "emitted_container_traps", "bounds"),
}

# Reflected float programs: program key -> (Lean definition name, generated
# theorem name). Their function shape is `FFunc` in BoofheadLean.EmittedFloat.
FLOAT_PROGRAMS = {
    "float_nan": ("emittedFloatNanFunc", "emitted_float_nan_traps"),
    "float_range": ("emittedFloatRangeFunc", "emitted_float_range_traps"),
}

SCALAR_TYPES = {
    "u8": "u8", "u16": "u16", "u32": "u32", "u64": "u64",
    "i8": "i8", "i16": "i16", "i32": "i32", "i64": "i64",
    "uint8_t": "u8", "uint16_t": "u16", "uint32_t": "u32", "uint64_t": "u64",
    "int8_t": "i8", "int16_t": "i16", "int32_t": "i32", "int64_t": "i64",
}

MARKER = "typedef struct { uint8_t _pad; } boofhead_unit;"


class Failure(Exception):
    """A required step failed."""


class TranslationError(Failure):
    """The emitted C did not match the clearly specified reflected subset."""


def lean_env() -> dict[str, str]:
    env = dict(os.environ)
    elan = Path.home() / ".elan" / "bin"
    if elan.is_dir():
        env["PATH"] = f"{elan}:{env.get('PATH', '')}"
    return env


def run(argv: list[str], cwd: Path = ROOT, env: dict[str, str] | None = None,
        timeout: int = TIMEOUT) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [str(a) for a in argv], cwd=str(cwd), env=env or lean_env(),
            capture_output=True, text=True, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {' '.join(map(str, argv))}: {exc}")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tool_version() -> dict[str, str]:
    lean = shutil.which("lean", path=lean_env().get("PATH", ""))
    lake = shutil.which("lake", path=lean_env().get("PATH", ""))
    if not lean or not lake:
        raise Failure("lean/lake not found; install the elan toolchain leanprover/lean4:v4.25.0")
    lv = run([lean, "--version"])
    kv = run([lake, "--version"])
    if lv.returncode != 0 or kv.returncode != 0:
        raise Failure("cannot query lean/lake version")
    return {
        "lean": lv.stdout.strip().splitlines()[0],
        "lake": kv.stdout.strip().splitlines()[0],
        "python": sys.version.split()[0],
        "compiler": sha256_file(ROOT / "bootstrap" / "boofhead-c.c"),
    }


def lean_run(file: Path, warning_error: bool = True) -> subprocess.CompletedProcess:
    argv = ["lake", "env", "lean"]
    if warning_error:
        argv.append("-DwarningAsError=true")
    argv.append(str(file))
    return run(argv, cwd=LEAN_DIR)


def compile_emitted(program: str) -> tuple[str, str, Path]:
    """Build one Boofhead program with BOOFHEAD_KEEP_C=1 and return its emitted C."""
    BUILD.mkdir(parents=True, exist_ok=True)
    for d in (GEN_DIR, MUT_DIR, CACHE_DIR, TMP_DIR, OBJ_DIR):
        d.mkdir(parents=True, exist_ok=True)
    rel = Path(program)
    stem = rel.parent.name + "_" + rel.parent.parent.name + "_" + rel.stem
    out = OBJ_DIR / stem
    env = lean_env()
    env.update({
        "BOOFHEAD_KEEP_C": "1",
        "BOOFHEAD_TMPDIR": str(TMP_DIR),
        "BOOFHEAD_CACHE": str(CACHE_DIR),
    })
    done = run([BOOFHEAD, "build", str(rel), "-o", str(out)], cwd=ROOT, env=env)
    if done.returncode != 0:
        raise Failure(f"compiling {program} failed: {done.stderr.strip() or done.stdout.strip()}")
    lines = [ln.strip() for ln in done.stdout.splitlines() if ln.strip()]
    if not lines:
        raise Failure(f"compiling {program} printed no emitted C path")
    cpath = Path(lines[-1])
    if not cpath.is_file():
        raise Failure(f"emitted C for {program} not found at {cpath}")
    text = cpath.read_text(encoding="utf-8", errors="replace")
    return text, sha256_text(text), cpath


def split_emitted(text: str) -> tuple[str, str]:
    idx = text.find(MARKER)
    if idx < 0:
        raise TranslationError("emitted C has no generated-code marker")
    return text[:idx], text[idx:]


def extract_function(suffix: str, name: str) -> tuple[str, list[str]]:
    lines = suffix.splitlines()
    start = None
    sig = ""
    for i, line in enumerate(lines):
        stripped = line.strip()
        if re.search(rf"\b{re.escape(name)}\s*\([^;]*\)\s*\{{", stripped) and not stripped.startswith("//"):
            start = i
            sig = stripped
            break
    if start is None:
        raise TranslationError(f"function {name} not found in emitted C")
    depth = 0
    body: list[str] = []
    for line in lines[start:]:
        cleaned = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
        for ch in cleaned:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
        body.append(line)
        if depth == 0 and len(body) > 1:
            break
    if depth != 0:
        raise TranslationError(f"unbalanced braces while extracting {name}")
    return sig, body


def split_top_level(text: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    in_str = False
    escaped = False
    for i, ch in enumerate(text):
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    parts.append(text[start:].strip())
    return parts


class Parser:
    def __init__(self, slices: dict[str, int] | None = None,
                 lazy_slices: bool = False):
        self.vars: dict[str, int] = {}
        self.slices: dict[str, int] = slices or {}
        self.vecs: dict[str, int] = {}
        self.lazy_slices = lazy_slices

    def var_id(self, name: str) -> int:
        if name not in self.vars:
            self.vars[name] = len(self.vars)
        return self.vars[name]

    def slice_id(self, name: str) -> int:
        if name not in self.slices:
            if self.lazy_slices:
                self.slices[name] = len(self.slices)
            else:
                raise TranslationError(f"unknown slice parameter {name}")
        return self.slices[name]

    def declare_vec(self, name: str) -> int:
        if name not in self.vecs:
            self.vecs[name] = len(self.vecs)
        return self.vecs[name]

    def vec_id(self, name: str) -> int:
        if name not in self.vecs:
            raise TranslationError(f"vec variable {name} used before its declaration")
        return self.vecs[name]

    def expr(self, text: str):
        s = text.strip().rstrip(";").strip()
        # checked integer call
        m = re.match(r"^boofhead_(add|sub|mul|div|rem)_([iu]\d+)\s*\((.*)\)$", s)
        if m:
            args = split_top_level(m.group(3))
            if len(args) < 2:
                raise TranslationError(f"arithmetic call has too few arguments: {s}")
            return ("arith", m.group(1), m.group(2),
                    self.expr(args[0]), self.expr(args[1]))
        # math.abs call
        m = re.match(r"^boofhead_math_abs_([iu]\d+)\s*\((.*)\)$", s)
        if m:
            args = split_top_level(m.group(2))
            if not args:
                raise TranslationError(f"math.abs call has no argument: {s}")
            return ("abs", m.group(1), self.expr(args[0]))
        # scalar literal, with optional cast wrapper and C suffix
        lit = r"(-?\d+)(?:ULL|ull|UL|ul|LL|ll|U|u|L|l)?"
        m = re.match(rf"^\(\((\w+)\)\s*\(?{lit}\)?\)$", s)
        if m:
            return ("lit", int(m.group(2)))
        m = re.match(rf"^{lit}$", s)
        if m:
            return ("lit", int(m.group(1)))
        # slice/vec length
        m = re.match(r"^(?:\((\w+)\)|(\w+))\.len$", s)
        if m:
            name = m.group(1) or m.group(2)
            if name in self.vecs:
                return ("vecLen", self.vecs[name])
            if name in self.slices or self.lazy_slices:
                return ("len", self.slice_id(name))
        # slice/array/vec load
        m = re.match(r"^\(\((?:const\s+)?(\w+)\s*\*\)\(\((\w+)\)\.data\)\)\[(.+)\]$", s)
        if m:
            ty = SCALAR_TYPES.get(m.group(1), m.group(1))
            root = m.group(2)
            if root in self.vecs:
                return ("vecLoad", self.vecs[root], self.expr(m.group(3)), ty)
            return ("load", self.slice_id(root), self.expr(m.group(3)), ty)
        # direct slice/vec load without a cast: ((s).data)[i]
        m = re.match(r"^\(\((\w+)\)\.data\)\[(.+)\]$", s)
        if m:
            root = m.group(1)
            if root in self.vecs:
                return ("vecLoad", self.vecs[root], self.expr(m.group(2)), "u8")
            return ("load", self.slice_id(root), self.expr(m.group(2)), "u8")
        # shift with optional cast operands: (u8)x << y
        m = re.match(r"^(?:\((\w+)\)\s*)?(\w+)\s*(<<|>>)\s*(?:\((\w+)\)\s*)?(\w+)$", s)
        if m:
            lty, lhs, op, rty, rhs = m.groups()
            ty = lty or rty or "u64"
            return ("arith", "shl" if op == "<<" else "shr", ty,
                    self.expr(lhs), self.expr(rhs))
        # plain variable
        m = re.match(r"^([A-Za-z_]\w*)$", s)
        if m:
            return ("var", self.var_id(m.group(1)))
        # cast around a variable, literal or shift: ((u8)(v1))
        m = re.match(r"^\(\((\w+)\)\s*\((.+)\)\)$", s)
        if m:
            inner = self.expr(m.group(2))
            if inner[0] in ("lit", "var"):
                return inner
            if inner[0] == "arith" and inner[1] in ("shl", "shr"):
                return inner
            raise TranslationError(f"unsupported runtime cast in expression: {s}")
        raise TranslationError(f"unsupported emitted C expression: {s}")

    def stmt(self, line: str):
        s = line.strip()
        if not s:
            return None
        t = s.rstrip(";").strip()
        if t.startswith("(void)") or t.startswith("boofhead_enter(") or \
           t.startswith("boofhead_leave(") or t.startswith("memset("):
            return None
        # Abstract vec shape machine: with_cap, push, release.
        m = re.match(r"^boofhead_vec\s+(\w+)\s*=\s*boofhead_vec_with_cap\s*\((.*)\)$", t)
        if m:
            name, arg_text = m.group(1), m.group(2)
            args = split_top_level(arg_text)
            if not args:
                raise TranslationError(f"vec.with_cap has no argument: {s}")
            cap = self.expr(args[0])
            if cap[0] != "lit" or cap[1] < 0:
                raise TranslationError(f"vec.with_cap capacity is not a nonnegative literal: {s}")
            return ("vecDecl", self.declare_vec(name), cap[1])
        m = re.match(r"^boofhead_vec_push\s*\(&\((\w+)\)\s*,.*\)$", t)
        if m:
            return ("vecPush", self.vec_id(m.group(1)))
        m = re.match(r"^boofhead_vec_release\s*\(&\((\w+)\)\)$", t)
        if m:
            return ("vecRelease", self.vec_id(m.group(1)))
        if t.startswith("return "):
            return ("ret", self.expr(t[len("return "):]))
        # single-line trap guard: if (cond) { boofhead_shift(...); }
        m = re.match(r"^if\s*\((.*)\)\s*\{\s*boofhead_(\w+)\(.*\);\s*\}$", t)
        if m:
            cond_text, helper = m.group(1), m.group(2)
            trap_map = {"shift": "shift", "bounds": "bounds"}
            if helper not in trap_map:
                raise TranslationError(f"unsupported emitted guard helper {helper}: {s}")
            cm = re.match(r"^(\w+)\s*(>=|>|<=|<|==|!=)\s*(.+)$", cond_text.strip())
            if not cm:
                raise TranslationError(f"cannot parse emitted guard condition: {s}")
            cmp_map = {">=": "ge", ">": "gt", "<=": "le", "<": "lt",
                       "==": "eq", "!=": "ne"}
            return ("guardTrap",
                    ("cmp", cmp_map[cm.group(2)],
                     self.expr(cm.group(1)), self.expr(cm.group(3))),
                    trap_map[helper])
        # unconditional explicit trap
        if re.match(r"^boofhead_os_trap_at\s*\(", t):
            return ("guardTrap", ("lit", 1), "explicit")
        if t.startswith("if "):
            raise TranslationError(f"unexpected if in straight-line parser: {s}")
        if t.startswith("for "):
            raise TranslationError(f"unexpected loop in straight-line parser: {s}")
        # scalar declaration
        m = re.match(r"^([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*=\s*(.*);$", s)
        if m:
            ctype, name, rhs = m.group(1), m.group(2), m.group(3)
            if ctype not in SCALAR_TYPES:
                return None  # opaque runtime/struct temporary: output, vec, str, ...
            e = self.expr(rhs)
            self.var_id(name)  # ensure id exists before use in later lines
            return ("decl", self.vars[name], e)
        # assignment to an existing scalar
        m = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.*);$", s)
        if m:
            name, rhs = m.group(1), m.group(2)
            if name not in self.vars:
                raise TranslationError(f"assignment to unknown scalar {name}: {s}")
            return ("assign", self.vars[name], self.expr(rhs))
        # opaque call or ignored runtime line
        if re.match(r"^boofhead_[A-Za-z0-9_]+\s*\(", s) or \
           re.match(r"^\(void\)", s) or s in ("{", "}"):
            return None
        raise TranslationError(f"unsupported emitted C statement: {s}")


def parse_straight_function(sig: str, body: list[str]) -> tuple[list, Parser]:
    parser = Parser({}, lazy_slices=True)
    stmts: list = []
    for raw in body[1:]:
        line = raw.strip()
        if line == "}" or not line:
            continue
        if line.startswith("return "):
            stmt = parser.stmt(line)
            stmts.append(stmt)
            break
        stmt = parser.stmt(line)
        if stmt is not None:
            stmts.append(stmt)
    return stmts, parser


def parse_sum_function(sig: str, body: list[str]) -> tuple[list, Parser]:
    m = re.search(r"boofhead_slice\s+(\w+)", sig)
    if not m:
        raise TranslationError("F_sum_sum signature has no slice parameter")
    slice_name = m.group(1)
    parser = Parser({slice_name: 0})
    top: list = []
    loop_node = None
    after: list = []
    lines = [raw.strip() for raw in body[1:]]
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line or line == "}":
            i += 1
            continue
        if line.startswith("for (;;)"):
            if loop_node is not None:
                raise TranslationError("more than one loop in F_sum_sum")
            depth = 0
            loop_lines: list[str] = []
            j = i
            while j < len(lines):
                cleaned = re.sub(r'"(?:\\.|[^"\\])*"', '""', lines[j])
                depth += cleaned.count("{") - cleaned.count("}")
                loop_lines.append(lines[j])
                if depth == 0 and j > i:
                    break
                j += 1
            if depth != 0:
                raise TranslationError("unbalanced loop braces in F_sum_sum")
            pre: list = []
            cond = None
            loop_body: list = []
            for ll in loop_lines[1:-1]:
                if not ll:
                    continue
                if "break;" in ll:
                    if cond is not None:
                        raise TranslationError("more than one break guard in F_sum_sum")
                    cm = re.search(r"\((\w+)\s*(<=|>=|<|>|==|!=)\s*(\w+)\)", ll)
                    if not cm or not ll.strip().startswith("if"):
                        raise TranslationError(f"cannot parse loop break condition: {ll}")
                    op_map = {"<": "lt", "<=": "le", ">": "gt", ">=": "ge",
                              "==": "eq", "!=": "ne"}
                    cond = ("cmp", op_map[cm.group(2)],
                            ("var", parser.var_id(cm.group(1))),
                            ("var", parser.var_id(cm.group(3))))
                    continue
                stmt = parser.stmt(ll)
                if stmt is None:
                    continue
                if cond is None:
                    pre.append(stmt)
                else:
                    loop_body.append(stmt)
            if cond is None:
                raise TranslationError("F_sum_sum loop has no break guard")
            loop_node = ("whileLoop", pre, cond, loop_body)
            i = j + 1
            continue
        if line.startswith("return "):
            after.append(("ret", parser.expr(line[len("return "):].rstrip(";"))))
            break
        stmt = parser.stmt(line)
        if stmt is not None:
            if loop_node is None:
                top.append(stmt)
            else:
                after.append(stmt)
        i += 1
    if loop_node is None:
        raise TranslationError("F_sum_sum has no loop")
    return top + [loop_node] + after, parser


def call_function_names(suffix: str) -> list[str]:
    """Emitted program functions in definition order: `F_main_*` and the entry."""
    names: list[str] = []
    for line in suffix.splitlines():
        m = re.match(
            r"^\s*(?:static\s+)?[A-Za-z_][\w\s\*]*?\b(F_main_\w+|boofhead_main)\s*"
            r"\([^;{}]*\)\s*\{", line)
        if m and m.group(1) not in names:
            names.append(m.group(1))
    if not names:
        raise TranslationError("no emitted program functions found")
    return names


def parse_call_function(name: str, sig: str, body: list[str],
                        fn_indices: dict[str, int]) -> dict:
    """Reflect one emitted function into a `Func`-shaped dict with calls."""
    m = re.search(r"\b(\w+)\s*\(([^)]*)\)\s*\{", sig)
    if not m:
        raise TranslationError(f"cannot parse signature of {name}: {sig}")
    parser = Parser({}, lazy_slices=True)
    param_id = None
    for raw in split_top_level(m.group(2)):
        prm = raw.strip()
        if prm in ("", "void"):
            continue
        toks = prm.split()
        ptype, pname = toks[0], toks[-1]
        if ptype not in SCALAR_TYPES:
            raise TranslationError(f"unsupported parameter type in {name}: {prm}")
        if param_id is not None:
            raise TranslationError(f"more than one scalar parameter in {name}")
        param_id = parser.var_id(pname)
    stmts: list = []
    for raw in body[1:]:
        line = raw.strip()
        if not line or line == "}":
            continue
        if line.startswith("boofhead_enter(") or line.startswith("boofhead_leave("):
            continue
        # `i64 t0 = F_main_b();` or `i64 t3 = F_main_down(t2);`
        cm = re.match(
            r"^(?:[A-Za-z_]\w*\s+)?([A-Za-z_]\w*)\s*=\s*"
            r"(F_main_\w+|boofhead_main)\s*\((.*)\);$", line)
        if cm:
            result, callee, argtext = cm.group(1), cm.group(2), cm.group(3)
            if callee not in fn_indices:
                raise TranslationError(f"call to unknown function {callee}")
            arg = parser.expr(argtext) if argtext.strip() else ("lit", 0)
            stmts.append(("call", fn_indices[callee], arg, parser.var_id(result)))
            continue
        # `(void)(F_main_a());`
        vm = re.match(
            r"^\(void\)\((F_main_\w+|boofhead_main)\((.*)\)\);$", line)
        if vm:
            callee = vm.group(1)
            if callee not in fn_indices:
                raise TranslationError(f"call to unknown function {callee}")
            arg = parser.expr(vm.group(2)) if vm.group(2).strip() else ("lit", 0)
            discard = parser.var_id(f"__discard_{len(stmts)}")
            stmts.append(("call", fn_indices[callee], arg, discard))
            continue
        stmt = parser.stmt(line)
        if stmt is not None:
            stmts.append(stmt)
            if stmt[0] == "ret":
                break
    return {"param": param_id, "stmts": stmts, "vars": len(parser.vars)}


def translate_calls(c_text: str) -> dict:
    """Reflect a program as a function table with direct calls and a stack limit."""
    prefix, suffix = split_emitted(c_text)
    lm = re.search(r"#define\s+BOOFHEAD_STACK_LIMIT\s+(\d+)", prefix + suffix)
    if not lm:
        raise TranslationError("emitted C has no BOOFHEAD_STACK_LIMIT")
    names = call_function_names(suffix)
    indices = {name: i for i, name in enumerate(names)}
    if "boofhead_main" not in indices:
        raise TranslationError("emitted C has no boofhead_main")
    funcs = []
    for name in names:
        sig, body = extract_function(suffix, name)
        funcs.append(parse_call_function(name, sig, body, indices))
    return {"funcs": funcs, "names": names,
            "main": indices["boofhead_main"], "limit": int(lm.group(1))}


def extract_sum_machine(body: list, parser: Parser) -> dict:
    sentinel = 1000000
    m = {
        "slice": 0, "accVar": sentinel, "idxVar": sentinel,
        "condIdxVar": sentinel, "condLenVar": sentinel, "condCmp": "lt",
        "accLeftVar": sentinel, "loadIdxVar": sentinel, "loadElemVar": sentinel,
        "loadTy": "i64", "accRightVar": sentinel, "accOp": "add", "accTy": "i64",
        "idxLeftVar": sentinel, "idxRightVar": sentinel, "idxOp": "add",
        "idxTy": "u64", "idxStep": sentinel, "retCopyVar": sentinel,
        "accInit": sentinel, "idxInit": sentinel,
    }
    try:
        if len(body) < 5:
            return m
        s0, s1, sw, s3, s4 = body[0], body[1], body[2], body[3], body[4]
        if not (s0[0] == "decl" and s1[0] == "decl" and sw[0] == "whileLoop"
                and s3[0] == "decl" and s4[0] == "ret"):
            return m
        acc_var, acc_expr = s0[1], s0[2]
        idx_var, idx_expr = s1[1], s1[2]
        if acc_expr[0] != "lit" or idx_expr[0] != "lit":
            return m
        ret_copy, ret_expr = s3[1], s3[2]
        if ret_expr[0] != "var" or s4[1][0] != "var":
            return m
        m.update(accVar=acc_var, idxVar=idx_var, accInit=acc_expr[1],
                 idxInit=idx_expr[1], retCopyVar=ret_copy)
        pre, cond, loop_body = sw[1], sw[2], sw[3]
        if len(pre) == 2 and pre[0][0] == "decl" and pre[1][0] == "decl":
            if pre[0][2][0] == "var" and pre[1][2][0] == "len":
                m.update(condIdxVar=pre[0][1], condLenVar=pre[1][1],
                         slice=pre[1][2][1])
        if cond[0] == "cmp":
            m["condCmp"] = cond[1]
        if len(loop_body) == 7:
            (d_acc, d_lidx, d_lel, a_acc, d_il, d_ir, a_idx) = loop_body
            if (d_acc[0] == "decl" and d_acc[2][0] == "var"
                    and d_lidx[0] == "decl" and d_lidx[2][0] == "var"
                    and d_lel[0] == "decl" and d_lel[2][0] == "load"
                    and a_acc[0] == "assign" and a_acc[2][0] == "arith"
                    and d_il[0] == "decl" and d_il[2][0] == "var"
                    and d_ir[0] == "decl" and d_ir[2][0] == "lit"
                    and a_idx[0] == "assign" and a_idx[2][0] == "arith"):
                load = d_lel[2]
                a_ar = a_acc[2]
                i_ar = a_idx[2]
                m.update(
                    accLeftVar=d_acc[1], loadIdxVar=d_lidx[1],
                    loadElemVar=d_lel[1], loadTy=load[3],
                    accRightVar=a_ar[4][1] if a_ar[4][0] == "var" else sentinel,
                    accOp=a_ar[1], accTy=a_ar[2],
                    idxLeftVar=d_il[1], idxRightVar=d_ir[1],
                    idxOp=i_ar[1], idxTy=i_ar[2], idxStep=d_ir[2][1],
                    slice=load[1],
                )
    except Exception:
        return m
    return m


def parse_bounds_sites(suffix: str) -> list[dict]:
    lines = suffix.splitlines()
    sites: list[dict] = []
    pending = None
    cmp_map = {">=": "ge", ">": "gt", "<=": "le", "<": "lt", "==": "eq", "!=": "ne"}
    guard_re = re.compile(
        r"^if\s*\((.*)\)\s*\{\s*boofhead_bounds\((.*)\);\s*\}\s*$")
    access_res = [
        re.compile(r"\(\((?:const\s+)?\w+\s*\*\)\(\((\w+)\)\.data\)\)\[(\w+)\]"),
        re.compile(r"\b\w+\.e\[(\w+)\]"),
    ]
    for raw in lines:
        line = raw.strip()
        gm = guard_re.match(line)
        if gm:
            cond = gm.group(1).strip()
            cm = re.match(r"^(\w+)\s*(>=|>|<=|<|==|!=)\s*(.+)$", cond)
            if not cm:
                raise TranslationError(f"cannot parse emitted bounds guard: {line}")
            pending = {
                "index": cm.group(1).strip(),
                "cmp": cmp_map[cm.group(2)],
                "len": cm.group(3).strip(),
            }
            continue
        if "boofhead_bounds" in line:
            continue
        access = None
        for rx in access_res:
            am = rx.search(line)
            if am:
                access = am
                break
        if not access:
            continue
        # slice access has root in group 1 and index in group 2; array .e has index in group 1
        if access.re is access_res[0]:
            root, index = access.group(1), access.group(2)
        else:
            root, index = None, access.group(1)
        guarded = pending is not None
        same_index = bool(pending and pending["index"] == index)
        same_len = True
        if pending:
            lm = re.match(r"^\((\w+)\)\.len$", pending["len"])
            if lm and root is not None:
                same_len = (lm.group(1) == root)
            elif lm and root is None:
                same_len = False
            else:
                same_len = (pending["len"] == str(4) or pending["len"].isdigit())
        sites.append({
            "cmp": pending["cmp"] if pending else "ge",
            "guarded": guarded,
            "sameIndex": same_index,
            "sameLen": same_len,
        })
        pending = None
    return sites


# ---- Real Vec runtime C reflection ----

# The runtime functions the bridge proves, by the emitted C definition name.
# Codegen reaches reserve/with_cap/push through the `_inline` macros; release
# has a single definition. The macro routing is checked in
# `translate_vec_runtime`.
VEC_RUNTIME_FUNCS = {
    "growCap": "boofhead_grow_cap",
    "bytesFor": "boofhead_bytes_for",
    "reserve": "boofhead_vec_reserve_inline",
    "withCap": "boofhead_vec_with_cap_inline",
    "push": "boofhead_vec_push_inline",
    "release": "boofhead_vec_release",
}

VEC_RUNTIME_MACROS = {
    "boofhead_vec_with_cap": "boofhead_vec_with_cap_inline",
    "boofhead_vec_push": "boofhead_vec_push_inline",
    "boofhead_vec_reserve": "boofhead_vec_reserve_inline",
}

C_TYPE_WORDS = {
    "void", "char", "int", "unsigned", "signed", "long", "short", "const",
    "uint8_t", "uint16_t", "uint32_t", "uint64_t", "int8_t", "int16_t",
    "int32_t", "int64_t", "size_t", "uintptr_t", "boofhead_vec",
    "boofhead_str", "boofhead_owned", "boofhead_unit", "boofhead_buf",
    "boofhead_out",
}

C_CONSTANTS = {
    "UINT64_MAX": 18446744073709551615,
    "SIZE_MAX": 18446744073709551615,
    "NULL": 0,
}

_C_TOKEN_RE = re.compile(r"""
    \s+
  | //[^\n]*
  | /\*.*?\*/
  | "(?:\\.|[^"\\])*"
  | \d+(?:ULL|ull|UL|ul|LL|ll|U|u|L|l)?
  | [A-Za-z_]\w*
  | ->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\|
  | .
""", re.S | re.X)


def c_tokens(text: str) -> list[str]:
    toks: list[str] = []
    for m in _C_TOKEN_RE.finditer(text):
        tok = m.group(0)
        if tok.isspace() or tok.startswith("//") or tok.startswith("/*"):
            continue
        if tok.startswith('"'):
            continue
        toks.append(tok)
    return toks


class VecCParser:
    """Recursive-descent parser for the C subset of the Vec runtime.

    It emits the Lean `VecProgram` AST (see BoofheadLean/VecRuntime.lean).
    Anything outside the subset raises TranslationError instead of being
    approximated.
    """

    LEVELS = [("||",), ("&&",), ("==", "!="), ("<", "<=", ">", ">="),
              ("+", "-"), ("*", "/", "%")]
    BINOPS = {
        "+": "add", "*": "mul", "/": "div", "==": "eq", "!=": "ne",
        "<": "lt", "<=": "le", ">": "gt", ">=": "ge", "&&": "and", "||": "or",
    }

    def __init__(self, toks: list[str], params: list[tuple[str, str]]):
        self.toks = toks
        self.i = 0
        self.ids: dict[str, int] = {}
        self.kinds: dict[str, str] = {}
        self.param_names = [name for name, _ in params]
        for name, kind in params:
            self.fresh(name, "vec" if kind == "vecRef" else "scalar")

    def fresh(self, name: str, kind: str) -> int:
        if name in self.ids:
            raise TranslationError(f"redeclared C variable {name}")
        self.ids[name] = len(self.ids)
        self.kinds[name] = kind
        return self.ids[name]

    def peek(self) -> str | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def next(self) -> str:
        if self.i >= len(self.toks):
            raise TranslationError("unexpected end of C tokens")
        tok = self.toks[self.i]
        self.i += 1
        return tok

    def expect(self, want: str) -> None:
        got = self.next()
        if got != want:
            raise TranslationError(f"expected {want!r} in C, got {got!r}")

    # -- expressions --

    def expr(self):
        return self.ternary()

    def ternary(self):
        cond = self.binary(0)
        if self.peek() == "?":
            self.next()
            a = self.expr()
            self.expect(":")
            b = self.ternary()
            return ("ternary", cond, a, b)
        return cond

    def binary(self, level: int):
        if level == len(self.LEVELS):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek() in self.LEVELS[level]:
            op = self.next()
            right = self.binary(level + 1)
            if op not in self.BINOPS:
                raise TranslationError(f"unsupported C operator {op!r}")
            left = (self.BINOPS[op], left, right)
        return left

    def operand_name(self) -> str:
        if self.peek() == "(":
            self.next()
            name = self.next()
            self.expect(")")
            return name
        return self.next()

    def unary(self):
        tok = self.peek()
        if tok == "!":
            self.next()
            return ("not", self.unary())
        if tok == "-":
            self.next()
            return ("sub", ("lit", 0), self.unary())
        if tok == "&":
            self.next()
            name = self.operand_name()
            if name not in self.kinds or self.kinds[name] != "vec":
                raise TranslationError(f"address-of non-vector {name} is not reflected")
            return ("addr", self.ids[name])
        return self.postfix()

    def postfix(self):
        e = self.primary()
        while True:
            tok = self.peek()
            if tok in ("->", "."):
                self.next()
                field = self.next()
                if e[0] != "vecVar":
                    raise TranslationError(f"field access on non-vector expression {e!r}")
                if field not in ("data", "len", "cap"):
                    raise TranslationError(f"unsupported vector field {field}")
                e = ("field", e[1], field)
            else:
                return e

    def try_cast(self) -> bool:
        save = self.i
        while self.peek() in C_TYPE_WORDS or self.peek() == "*":
            self.next()
        if self.i > save and self.peek() == ")":
            self.next()
            return True
        self.i = save
        return False

    def primary(self):
        tok = self.next()
        if tok and tok[0].isdigit():
            m = re.match(r"\d+", tok)
            return ("lit", int(m.group(0)))
        if tok in C_CONSTANTS:
            return ("lit", C_CONSTANTS[tok])
        if tok == "(":
            if self.try_cast():
                return self.unary()
            e = self.expr()
            self.expect(")")
            return e
        if re.match(r"^[A-Za-z_]\w*$", tok):
            if self.peek() == "(":
                self.next()
                args = []
                if self.peek() != ")":
                    args.append(self.expr())
                    while self.peek() == ",":
                        self.next()
                        args.append(self.expr())
                self.expect(")")
                return self.call(tok, args)
            if tok not in self.kinds:
                raise TranslationError(f"unknown C identifier {tok}")
            if self.kinds[tok] == "vec":
                return ("vecVar", self.ids[tok])
            return ("var", self.ids[tok])
        raise TranslationError(f"unsupported token in C expression: {tok!r}")

    def call(self, name: str, args: list):
        if name == "boofhead_bytes_for":
            return ("call", "bytesFor", args)
        if name == "boofhead_grow_cap":
            return ("call", "growCap", args)
        if name == "boofhead_heap_alloc":
            if len(args) != 1:
                raise TranslationError("boofhead_heap_alloc arity")
            return ("heapAlloc", args[0])
        if name == "boofhead_heap_free":
            if len(args) != 1:
                raise TranslationError("boofhead_heap_free arity")
            return ("heapFree", args[0])
        if name == "boofhead_oom":
            return ("oom",)
        if name in ("memcpy", "memmove"):
            return ("memcpy", args)
        if name == "boofhead_copy_elem":
            return ("copyElem", args)
        if name in ("boofhead_vec_reserve", "boofhead_vec_reserve_inline"):
            return ("callVoid", "reserve", args)
        if name in ("boofhead_vec_push", "boofhead_vec_push_inline"):
            return ("callVoid", "push", args)
        if name == "boofhead_vec_release":
            return ("callVoid", "release", args)
        raise TranslationError(f"unsupported C call {name} in the Vec runtime subset")

    # -- statements --

    def looks_like_decl(self) -> bool:
        tok = self.peek()
        if tok not in C_TYPE_WORDS:
            return False
        # A cast is parenthesised and starts with '('; declarations start with
        # a type word directly.
        j = self.i
        while j < len(self.toks) and (self.toks[j] in C_TYPE_WORDS or self.toks[j] == "*"):
            j += 1
        return j < len(self.toks) and re.match(r"^[A-Za-z_]\w*$", self.toks[j]) is not None

    def decl(self) -> list:
        typ = None
        while self.peek() in C_TYPE_WORDS or self.peek() == "*":
            tok = self.next()
            if tok != "*":
                typ = tok
        name = self.next()
        if self.peek() == "=":
            self.next()
            e = self.expr()
            self.expect(";")
            if typ == "boofhead_vec":
                raise TranslationError("initialised vector declaration is not reflected")
            return [("declScalar", self.fresh(name, "scalar"), e)]
        self.expect(";")
        if typ == "boofhead_vec":
            return [("declVec", self.fresh(name, "vec"))]
        return [("declScalar", self.fresh(name, "scalar"), None)]

    def assign(self, lhs, rhs) -> list:
        if lhs[0] == "field":
            return [("setField", lhs[1], lhs[2], rhs)]
        if lhs[0] == "var":
            if rhs[0] == "heapAlloc":
                return [("alloc", lhs[1], rhs[1])]
            return [("setScalar", lhs[1], rhs)]
        raise TranslationError(f"unsupported C assignment target {lhs!r}")

    def simple(self, e) -> list:
        if e[0] == "callVoid":
            return [("callVoid", e[1], e[2])]
        if e[0] == "heapFree":
            return [("free", e[1])]
        if e[0] == "oom":
            return [("oom",)]
        if e[0] == "memcpy":
            args = e[1]
            if len(args) != 3:
                raise TranslationError("memcpy with a non-three-argument shape")
            return [("memcpy", args[0], args[1], args[2])]
        if e[0] == "copyElem":
            args = e[1]
            if len(args) != 3:
                raise TranslationError("boofhead_copy_elem arity")
            return [("memcpy", args[0], args[1], args[2])]
        raise TranslationError(f"unsupported C expression statement {e!r}")

    def stmt(self) -> list:
        tok = self.peek()
        if tok == "{":
            self.next()
            out: list = []
            while self.peek() != "}":
                if self.peek() is None:
                    raise TranslationError("unbalanced C block")
                out.extend(self.stmt())
            self.expect("}")
            return out
        if tok == "if":
            self.next()
            self.expect("(")
            cond = self.expr()
            self.expect(")")
            then = self.stmt()
            els: list = []
            if self.peek() == "else":
                self.next()
                els = self.stmt()
            return [("ite", cond, then, els)]
        if tok == "return":
            self.next()
            if self.peek() == ";":
                self.next()
                return [("ret", None)]
            e = self.expr()
            self.expect(";")
            return [("ret", e)]
        if self.looks_like_decl():
            return self.decl()
        e = self.expr()
        if self.peek() == "=":
            self.next()
            rhs = self.expr()
            self.expect(";")
            return self.assign(e, rhs)
        if self.peek() == "++":
            self.next()
            self.expect(";")
            return self.assign(e, ("add", e, ("lit", 1)))
        self.expect(";")
        return self.simple(e)

    def parse_all(self) -> list:
        out: list = []
        while self.peek() is not None:
            out.extend(self.stmt())
        return out


def parse_vec_c_function(sig: str, body: list[str]) -> dict:
    m = re.search(r"\b(\w+)\s*\(([^)]*)\)\s*\{", sig)
    if not m:
        raise TranslationError(f"cannot parse Vec runtime signature: {sig}")
    params: list[tuple[str, str]] = []
    for raw in split_top_level(m.group(2)):
        prm = raw.strip()
        if not prm or prm == "void":
            continue
        words = re.findall(r"[A-Za-z_]\w*", prm)
        if not words:
            raise TranslationError(f"cannot parse parameter {prm!r}")
        name = words[-1]
        is_vec = "boofhead_vec" in prm and "*" in prm
        params.append((name, "vecRef" if is_vec else "scalar"))
    toks = c_tokens("\n".join(body))
    try:
        start = toks.index("{")
    except ValueError:
        raise TranslationError(f"no body for Vec runtime function {m.group(1)}")
    depth = 0
    end = None
    for j in range(start, len(toks)):
        if toks[j] == "{":
            depth += 1
        elif toks[j] == "}":
            depth -= 1
            if depth == 0:
                end = j
                break
    if end is None:
        raise TranslationError(f"unbalanced body for Vec runtime function {m.group(1)}")
    parser = VecCParser(toks[start + 1:end], params)
    stmts = parser.parse_all()
    if not stmts:
        raise TranslationError(f"Vec runtime function {m.group(1)} has an empty body")
    return {
        "name": m.group(1),
        "params": [{"id": parser.ids[name], "kind": kind} for name, kind in params],
        "body": stmts,
    }


def translate_vec_runtime(c_text: str) -> dict:
    """Reflect the real emitted C bodies of the Vec runtime functions.

    The runtime text is pasted into every emitted program, before the
    generated-code marker, so the functions are extracted from the whole
    emitted C rather than the post-marker suffix.
    """
    for public, target in VEC_RUNTIME_MACROS.items():
        macro = re.search(
            rf"#define\s+{re.escape(public)}\([^)]*\)\s+{re.escape(target)}\(", c_text)
        if not macro:
            raise TranslationError(
                f"emitted C does not route {public} to {target}")
    program: dict[str, dict] = {}
    for key, cname in VEC_RUNTIME_FUNCS.items():
        sig, body = extract_function(c_text, cname)
        program[key] = parse_vec_c_function(sig, body)
    return {"program": program}


# ---- Lean text emission ----

def lean_int(n: int) -> str:
    return f"({n})" if n < 0 else str(n)


def lean_expr(e) -> str:
    k = e[0]
    if k == "lit":
        return f"(.lit {lean_int(e[1])})"
    if k == "var":
        return f"(.var {e[1]})"
    if k == "len":
        return f"(.len {e[1]})"
    if k == "load":
        return f"(.load {e[1]} {lean_expr(e[2])} .{e[3]})"
    if k == "arith":
        return f"(.arith .{e[1]} .{e[2]} {lean_expr(e[3])} {lean_expr(e[4])})"
    if k == "abs":
        return f"(.abs .{e[1]} {lean_expr(e[2])})"
    if k == "cmp":
        return f"(.cmp .{e[1]} {lean_expr(e[2])} {lean_expr(e[3])})"
    if k == "vecLen":
        return f"(.vecLen {e[1]})"
    if k == "vecLoad":
        return f"(.vecLoad {e[1]} {lean_expr(e[2])} .{e[3]})"
    raise TranslationError(f"unknown AST expr {e!r}")


def lean_stmt(s, indent: int) -> str:
    pad = " " * indent
    k = s[0]
    if k in ("decl", "assign"):
        return f"{pad}(.{k} {s[1]} {lean_expr(s[2])})"
    if k == "ret":
        return f"{pad}(.ret {lean_expr(s[1])})"
    if k == "call":
        return f"{pad}(.call {s[1]} {lean_expr(s[2])} {s[3]})"
    if k == "guardTrap":
        return f"{pad}(.guardTrap {lean_expr(s[1])} .{s[2]})"
    if k == "vecDecl":
        return f"{pad}(.vecDecl {s[1]} {s[2]})"
    if k == "vecPush":
        return f"{pad}(.vecPush {s[1]})"
    if k == "vecRelease":
        return f"{pad}(.vecRelease {s[1]})"
    if k == "whileLoop":
        pre, cond, body = s[1], s[2], s[3]
        if not pre:
            pre_lean = "[]"
        else:
            pre_lean = "[" + ", ".join(_lean_stmt_inline(x) for x in pre) + "]"
        if not body:
            body_lean = "[]"
        else:
            body_lean = "[\n" + ",\n".join(lean_stmt(x, indent + 2) for x in body) + f"\n{pad}]"
        return f"{pad}(.whileLoop {pre_lean} {lean_expr(cond)} {body_lean})"
    raise TranslationError(f"unknown AST stmt {s!r}")


def _lean_stmt_inline(s) -> str:
    return lean_stmt(s, 0).strip()


def lean_func(body: list, indent: int = 0) -> str:
    pad = " " * indent
    if not body:
        return f"{pad}{{ param := none, body := [] }}"
    inner = ",\n".join(lean_stmt(s, indent + 2) for s in body)
    return f"{pad}{{ param := none, body := [\n{inner}\n{pad}] }}"


def lean_call_func(param, body: list, indent: int = 0) -> str:
    pad = " " * indent
    param_text = "none" if param is None else f"some {param}"
    if not body:
        return f"{pad}{{ param := {param_text}, body := [] }}"
    inner = ",\n".join(lean_stmt(s, indent + 2) for s in body)
    return f"{pad}{{ param := {param_text}, body := [\n{inner}\n{pad}] }}"


def lean_call_func_name(key: str, cname: str) -> str:
    prefix = key[0].upper() + key[1:]
    if cname == "boofhead_main":
        return f"emitted{prefix}Main"
    if cname.startswith("F_main_"):
        rest = cname[len("F_main_"):]
        return f"emitted{prefix}{rest[0].upper()}{rest[1:]}"
    raise TranslationError(f"unexpected emitted function {cname}")


def lean_float_expr(e) -> str:
    k = e[0]
    if k == "flit":
        neg, mant, exp = e[1]
        return f"(.flit (.finite {str(neg).lower()} {mant} ({exp})))"
    if k == "ilit":
        return f"(.ilit {lean_int(e[1])})"
    if k == "var":
        return f"(.var {e[1]})"
    if k == "fdiv":
        return f"(.fdiv {lean_float_expr(e[1])} {lean_float_expr(e[2])})"
    if k == "cast":
        return f"(.cast .{e[1]} {lean_float_expr(e[2])})"
    raise TranslationError(f"unknown float AST expr {e!r}")


def lean_float_stmt(s, indent: int) -> str:
    pad = " " * indent
    k = s[0]
    if k in ("decl", "assign"):
        return f"{pad}(.{k} {s[1]} {lean_float_expr(s[2])})"
    if k == "ret":
        return f"{pad}(.ret {lean_float_expr(s[1])})"
    raise TranslationError(f"unknown float AST stmt {s!r}")


def lean_float_func(body: list, indent: int = 0) -> str:
    pad = " " * indent
    if not body:
        return f"{pad}{{ body := [] }}"
    inner = ",\n".join(lean_float_stmt(s, indent + 2) for s in body)
    return f"{pad}{{ body := [\n{inner}\n{pad}] }}"


def lean_sum_machine(m: dict, indent: int = 0) -> str:
    pad = " " * indent
    fields = [
        ("slice", str(m["slice"])),
        ("accVar", str(m["accVar"])),
        ("idxVar", str(m["idxVar"])),
        ("condIdxVar", str(m["condIdxVar"])),
        ("condLenVar", str(m["condLenVar"])),
        ("condCmp", f".{m['condCmp']}"),
        ("accLeftVar", str(m["accLeftVar"])),
        ("loadIdxVar", str(m["loadIdxVar"])),
        ("loadElemVar", str(m["loadElemVar"])),
        ("loadTy", f".{m['loadTy']}"),
        ("accRightVar", str(m["accRightVar"])),
        ("accOp", f".{m['accOp']}"),
        ("accTy", f".{m['accTy']}"),
        ("idxLeftVar", str(m["idxLeftVar"])),
        ("idxRightVar", str(m["idxRightVar"])),
        ("idxOp", f".{m['idxOp']}"),
        ("idxTy", f".{m['idxTy']}"),
        ("idxStep", lean_int(m["idxStep"])),
        ("retCopyVar", str(m["retCopyVar"])),
        ("accInit", lean_int(m["accInit"])),
        ("idxInit", lean_int(m["idxInit"])),
    ]
    body = "\n".join(f"{pad}  {k} := {v}" for k, v in fields)
    return f"{pad}{{\n{body}\n{pad}}}"


def lean_task_stack(a: dict, indent: int = 0) -> str:
    pad = " " * indent
    lim, down, spawn = a["limit"], a["down"], a["spawn"]
    b = lambda v: "true" if v else "false"
    return (
        f"{pad}def emittedTaskStackLimit : TaskStackLimit :=\n"
        f"{pad}  {{ calls := {lim['calls']}, bytes := {lim['bytes']} }}\n\n"
        f"{pad}def emittedTaskStackDown : RecTask :=\n"
        f"{pad}  {{ argInit := {lean_int(down['argInit'])}, "
        f"step := {lean_int(down['step'])}, enters := {b(down['enters'])}, "
        f"recurses := {b(down['recurses'])} }}\n\n"
        f"{pad}def emittedTaskStackMain : TaskSpawn :=\n"
        f"{pad}  {{ spawnsEntry := {b(spawn['spawnsEntry'])}, "
        f"joinAfter := {b(spawn['joinAfter'])} }}"
    )


def lean_bounds_sites(sites: list[dict], indent: int = 0) -> str:
    pad = " " * indent
    if not sites:
        return "[]"
    items = []
    for s in sites:
        items.append(
            f"{pad}  {{ cmp := .{s['cmp']}, guarded := {str(s['guarded']).lower()}, "
            f"sameIndex := {str(s['sameIndex']).lower()}, "
            f"sameLen := {str(s['sameLen']).lower()} }}"
        )
    return "[\n" + ",\n".join(items) + f"\n{pad}]"


def lean_str_scan_calls(calls: list[dict], indent: int = 0) -> str:
    pad = " " * indent
    items = [
        f"{pad}  {{ len := {c['len']}, start := {c['start']}, "
        f"stopAt := {c['stopAt']}, stop := {c['stop']} }}"
        for c in calls
    ]
    return "[\n" + ",\n".join(items) + f"\n{pad}]"


def lean_vexpr(e) -> str:
    k = e[0]
    if k == "lit":
        return f"(.lit {e[1]})"
    if k == "var":
        return f"(.var {e[1]})"
    if k == "vecVar":
        return f"(.vecVar {e[1]})"
    if k == "addr":
        return f"(.addr {e[1]})"
    if k == "field":
        return f"(.field {e[1]} .{e[2]})"
    if k in ("add", "mul", "div", "eq", "ne", "lt", "le", "gt", "ge", "and", "or"):
        return f"(.{k} {lean_vexpr(e[1])} {lean_vexpr(e[2])})"
    if k == "not":
        return f"(.not {lean_vexpr(e[1])})"
    if k == "ternary":
        return f"(.ternary {lean_vexpr(e[1])} {lean_vexpr(e[2])} {lean_vexpr(e[3])})"
    if k == "call":
        args = e[2]
        if len(args) == 1:
            return f"(.call1 .{e[1]} {lean_vexpr(args[0])})"
        if len(args) == 2:
            return f"(.call2 .{e[1]} {lean_vexpr(args[0])} {lean_vexpr(args[1])})"
        raise TranslationError(f"reflected call to {e[1]} with {len(args)} arguments")
    raise TranslationError(f"unknown Vec AST expr {e!r}")


def lean_vstmts(stmts: list, indent: int) -> str:
    pad = " " * indent
    if not stmts:
        return "[]"
    inner = ",\n".join(lean_vstmt(s, indent + 2) for s in stmts)
    return f"[\n{inner}\n{pad}]"


def lean_vstmt(s, indent: int) -> str:
    pad = " " * indent
    k = s[0]
    if k == "declScalar":
        e = "none" if s[2] is None else f"(some {lean_vexpr(s[2])})"
        return f"{pad}(.declScalar {s[1]} {e})"
    if k == "declVec":
        return f"{pad}(.declVec {s[1]})"
    if k == "setScalar":
        return f"{pad}(.setScalar {s[1]} {lean_vexpr(s[2])})"
    if k == "setField":
        return f"{pad}(.setField {s[1]} .{s[2]} {lean_vexpr(s[3])})"
    if k == "ite":
        return (f"{pad}(.ite {lean_vexpr(s[1])}\n"
                f"{pad}  {lean_vstmts(s[2], indent + 2)}\n"
                f"{pad}  {lean_vstmts(s[3], indent + 2)})")
    if k == "callScalar":
        args = ", ".join(lean_vexpr(a) for a in s[3])
        return f"{pad}(.callScalar {s[1]} .{s[2]} [{args}])"
    if k == "callVoid":
        args = ", ".join(lean_vexpr(a) for a in s[2])
        return f"{pad}(.callVoid .{s[1]} [{args}])"
    if k == "alloc":
        return f"{pad}(.alloc {s[1]} {lean_vexpr(s[2])})"
    if k == "free":
        return f"{pad}(.free {lean_vexpr(s[1])})"
    if k == "memcpy":
        return (f"{pad}(.memcpy {lean_vexpr(s[1])} {lean_vexpr(s[2])} "
                f"{lean_vexpr(s[3])})")
    if k == "oom":
        return f"{pad}.oom"
    if k == "ret":
        e = "none" if s[1] is None else f"(some {lean_vexpr(s[1])})"
        return f"{pad}(.ret {e})"
    raise TranslationError(f"unknown Vec AST stmt {s!r}")


def lean_vfunc(f: dict, indent: int) -> str:
    pad = " " * indent
    params = ", ".join(
        f"{{ id := {p['id']}, kind := .{p['kind']} }}" for p in f["params"])
    return (f"{pad}{{ params := [{params}],\n"
            f"{pad}  body := {lean_vstmts(f['body'], indent + 2)} }}")


def lean_vec_program(prog: dict, indent: int) -> str:
    pad = " " * indent
    order = ["growCap", "bytesFor", "reserve", "withCap", "push", "release"]
    fields = []
    for key in order:
        fields.append(f"{pad}  {key} :=\n{lean_vfunc(prog[key], indent + 4)}")
    return "{\n" + ",\n".join(fields) + f"\n{pad}}}"


def translate_straight(c_text: str) -> dict:
    """Reflect the scalar subset of `boofhead_main` as a straight-line Func."""
    _, suffix = split_emitted(c_text)
    sig, body = extract_function(suffix, "boofhead_main")
    stmts, parser = parse_straight_function(sig, body)
    if not stmts:
        raise TranslationError("straight-line function translated to no statements")
    return {"func": stmts, "vars": len(parser.vars)}


def find_top_level(text: str, ch: str) -> int | None:
    depth = 0
    for i, c in enumerate(text):
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == ch and depth == 0:
            return i
    return None


def parse_float_literal(text: str) -> tuple[bool, int, int]:
    """Parse a C float literal as the exact `(negative, mantissa, exponent)`
    of `mant * 2^exp`, rejecting values that are not exactly binary."""
    s = text.strip()
    s = re.sub(r"[fFlL]$", "", s)
    neg = s.startswith("-")
    if s.startswith(("-", "+")):
        s = s[1:]
    if "e" in s.lower():
        mant_s, exp_s = re.split(r"[eE]", s)
        exp10 = int(exp_s)
    else:
        mant_s, exp10 = s, 0
    if "." in mant_s:
        whole, frac = mant_s.split(".")
        digits = whole + frac
        exp10 -= len(frac)
    else:
        digits = mant_s
    d = int(digits)
    if d == 0:
        return (neg, 0, 0)
    if exp10 >= 0:
        return (neg, d * 5 ** exp10, exp10)
    k = -exp10
    denom = 5 ** k
    if d % denom != 0:
        raise TranslationError(
            f"float literal {text!r} is not exactly representable as mant * 2^exp")
    return (neg, d // denom, -k)


class FloatParser:
    """Parser for the reflected float subset of an emitted `boofhead_main`."""

    def __init__(self) -> None:
        self.vars: dict[str, int] = {}

    def var_id(self, name: str) -> int:
        if name not in self.vars:
            self.vars[name] = len(self.vars)
        return self.vars[name]

    def expr(self, text: str):
        s = text.strip().rstrip(";").strip()
        # float-to-int helper: boofhead_f64_to_i64(v, "file", line, col)
        m = re.match(r"^boofhead_f(\d+)_to_([iu]\d+)\s*\((.*)\)$", s)
        if m:
            args = split_top_level(m.group(3))
            if not args:
                raise TranslationError(f"float cast call has no argument: {s}")
            return ("cast", m.group(2), self.expr(args[0]))
        # parenthesised float division
        if s.startswith("(") and s.endswith(")"):
            inner = s[1:-1].strip()
            slash = find_top_level(inner, "/")
            if slash is not None:
                return ("fdiv", self.expr(inner[:slash]), self.expr(inner[slash + 1:]))
        # float literal with a C cast wrapper: ((f64)0.0)
        m = re.match(r"^\(\(f64\)\s*([-+0-9.eE]+)\)$", s)
        if m:
            return ("flit", parse_float_literal(m.group(1)))
        # integer literal, optionally cast-wrapped and with a C suffix
        lit = r"(-?\d+)(?:ULL|ull|UL|ul|LL|ll|U|u|L|l)?"
        m = re.match(rf"^\(\((\w+)\)\s*\(?{lit}\)?\)$", s)
        if m:
            return ("ilit", int(m.group(2)))
        m = re.match(rf"^{lit}$", s)
        if m:
            return ("ilit", int(m.group(1)))
        # plain variable
        m = re.match(r"^([A-Za-z_]\w*)$", s)
        if m:
            return ("var", self.var_id(m.group(1)))
        raise TranslationError(f"unsupported emitted C float expression: {s}")

    def stmt(self, line: str):
        s = line.strip()
        if not s:
            return None
        t = s.rstrip(";").strip()
        if t.startswith("(void)") or t.startswith("boofhead_enter(") or \
           t.startswith("boofhead_leave(") or t.startswith("memset("):
            return None
        if t.startswith("return "):
            return ("ret", self.expr(t[len("return "):]))
        # f64 declaration
        m = re.match(r"^f64\s+([A-Za-z_]\w*)\s*=\s*(.*);$", s)
        if m:
            name, rhs = m.group(1), m.group(2)
            e = self.expr(rhs)
            self.var_id(name)
            return ("decl", self.vars[name], e)
        # scalar integer declaration
        m = re.match(r"^([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*=\s*(.*);$", s)
        if m:
            ctype, name, rhs = m.group(1), m.group(2), m.group(3)
            if ctype not in SCALAR_TYPES:
                return None  # opaque runtime/struct temporary
            e = self.expr(rhs)
            self.var_id(name)
            return ("decl", self.vars[name], e)
        # assignment to an existing register
        m = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.*);$", s)
        if m:
            name, rhs = m.group(1), m.group(2)
            if name not in self.vars:
                raise TranslationError(f"assignment to unknown scalar {name}: {s}")
            return ("assign", self.vars[name], self.expr(rhs))
        # opaque call or ignored runtime line
        if re.match(r"^boofhead_[A-Za-z0-9_]+\s*\(", s) or \
           re.match(r"^\(void\)", s) or s in ("{", "}"):
            return None
        raise TranslationError(f"unsupported emitted C float statement: {s}")


def parse_float_function(sig: str, body: list[str]) -> tuple[list, FloatParser]:
    parser = FloatParser()
    stmts: list = []
    for raw in body[1:]:
        line = raw.strip()
        if line == "}" or not line:
            continue
        if line.startswith("return "):
            stmts.append(parser.stmt(line))
            break
        stmt = parser.stmt(line)
        if stmt is not None:
            stmts.append(stmt)
    return stmts, parser


def translate_float(c_text: str) -> dict:
    """Reflect the float/int subset of `boofhead_main` as an FFunc."""
    _, suffix = split_emitted(c_text)
    sig, body = extract_function(suffix, "boofhead_main")
    stmts, parser = parse_float_function(sig, body)
    if not stmts:
        raise TranslationError("float function translated to no statements")
    return {"func": stmts, "vars": len(parser.vars)}


def translate_program(key: str, c_text: str) -> dict:
    if key in STRAIGHT_PROGRAMS:
        art = translate_straight(c_text)
        if key == "container":
            art["vecRuntime"] = translate_vec_runtime(c_text)["program"]
        return art
    if key in FLOAT_PROGRAMS:
        return translate_float(c_text)
    if key == "bounds":
        return translate_bounds(c_text)
    if key == "sum":
        return translate_sum(c_text)
    if key == "str_scan_bounds":
        return translate_str_scan(c_text)
    if key == "task_stack":
        return translate_task_stack(c_text)
    if key in CALL_PROGRAMS:
        return translate_calls(c_text)
    raise TranslationError(f"no translator for program {key}")


def runtime_define(text: str, name: str) -> int:
    """The integer value of a runtime `#define NAME value` in emitted C."""
    m = re.search(rf"#define\s+{re.escape(name)}\s+(\d+)", text)
    if not m:
        raise TranslationError(f"runtime define {name} not found in emitted C")
    return int(m.group(1))


def translate_task_stack(c_text: str) -> dict:
    """Reflect the spawn/join in `boofhead_main`, the recursive entry
    `F_main_down`, and the runtime's per-task stack limits."""
    _, suffix = split_emitted(c_text)
    calls = runtime_define(c_text, "BOOFHEAD_TASK_STACK_LIMIT")
    stack_bytes = runtime_define(c_text, "BOOFHEAD_TASK_STACK_BYTES")
    _, down = extract_function(suffix, "F_main_down")
    down_text = "\n".join(down)
    body = down_text.split("{", 1)[-1]
    enters = "boofhead_enter(" in body
    recurses = bool(re.search(r"\bF_main_down\s*\(", body))
    steps = re.findall(r"u64\s+\w+\s*=\s*\(\(u64\)(\d+)ULL\);", body)
    if len(steps) != 1:
        raise TranslationError(
            f"F_main_down must declare exactly one u64 step literal, found {steps}")
    step = int(steps[0])
    _, main = extract_function(suffix, "boofhead_main")
    main_text = "\n".join(main)
    spawn = re.search(
        r"boofhead_task_spawn\(\s*(\w+),\s*&\((\w+)\),\s*sizeof\([^)]*\),\s*"
        r"&\((\w+)\),", main_text)
    if not spawn:
        raise TranslationError("boofhead_main has no recognizable task spawn")
    _, fn_var, arg_var = spawn.groups()
    spawns_entry = bool(re.search(
        rf"\bT_fn_\w+\s+{re.escape(fn_var)}\s*=\s*F_main_down\s*;", main_text))
    arg = re.search(rf"u64\s+{re.escape(arg_var)}\s*=\s*\(\(u64\)(\d+)ULL\);",
                    main_text)
    if not arg:
        raise TranslationError(f"spawn argument {arg_var} has no u64 literal")
    return {
        "limit": {"calls": calls, "bytes": stack_bytes},
        "down": {"argInit": int(arg.group(1)), "step": step,
                 "enters": enters, "recurses": recurses},
        "spawn": {"spawnsEntry": spawns_entry,
                  "joinAfter": "boofhead_task_join(" in main_text},
    }


def translate_bounds(c_text: str) -> dict:
    _, suffix = split_emitted(c_text)
    # Ensure the program function actually exists in the emitted code.
    extract_function(suffix, "boofhead_main")
    sites = parse_bounds_sites(suffix)
    return {"sites": sites}


def translate_sum(c_text: str) -> dict:
    _, suffix = split_emitted(c_text)
    sig, body = extract_function(suffix, "F_sum_sum")
    stmts, parser = parse_sum_function(sig, body)
    machine = extract_sum_machine(stmts, parser)
    return {"func": stmts, "machine": machine, "vars": len(parser.vars)}


def translate_str_scan(c_text: str) -> dict:
    """Reflect every emitted `boofhead_str_scan` call with its resolved args.

    String lengths come from the emitted string literal initializers, `from`/
    `end`/`stop` from the scalar temporaries passed at the call (following
    string aliases and `.len` reads), so the generated theorem is about the
    emitted call rather than hand-written constants.
    """
    _, suffix = split_emitted(c_text)
    _, body = extract_function(suffix, "boofhead_main")
    str_lens: dict[str, int] = {}
    str_alias: dict[str, str] = {}
    scalar_lit: dict[str, int] = {}
    scalar_len: dict[str, str] = {}

    def resolve_str(name: str) -> int:
        seen: set[str] = set()
        while name in str_alias:
            if name in seen:
                raise TranslationError(f"string alias cycle at {name}")
            seen.add(name)
            name = str_alias[name]
        if name in str_lens:
            return str_lens[name]
        raise TranslationError(f"cannot resolve string length of {name}")

    def resolve_int(name: str) -> int:
        name = name.strip()
        if name in scalar_lit:
            return scalar_lit[name]
        if name in scalar_len:
            return resolve_str(scalar_len[name])
        if name.isdigit():
            return int(name)
        raise TranslationError(f"cannot resolve integer argument {name}")

    calls: list[dict] = []
    for raw in body[1:]:
        line = raw.strip()
        m = re.match(
            r"boofhead_str\s+(\w+)\s*=\s*\(\(boofhead_str\)\{\s*"
            r"\(const uint8_t \*\)\w+,\s*(\d+)\s*\}\);", line)
        if m:
            str_lens[m.group(1)] = int(m.group(2))
            continue
        m = re.match(r"boofhead_str\s+(\w+)\s*=\s*(\w+);", line)
        if m:
            str_alias[m.group(1)] = m.group(2)
            continue
        m = re.match(r"uint64_t\s+(\w+)\s*=\s*\(\(u64\)(\d+)ULL\);", line)
        if m:
            scalar_lit[m.group(1)] = int(m.group(2))
            continue
        m = re.match(r"uint64_t\s+(\w+)\s*=\s*(\w+)\.len;", line)
        if m:
            scalar_len[m.group(1)] = m.group(2)
            continue
        m = re.match(r"u8\s+(\w+)\s*=\s*\(\(u8\)(\d+)ULL\);", line)
        if m:
            scalar_lit[m.group(1)] = int(m.group(2))
            continue
        m = re.search(r"boofhead_str_scan\(([^;]*)\);", line)
        if m:
            args = split_top_level(m.group(1))
            if len(args) < 4:
                raise TranslationError(f"str_scan call has too few arguments: {line}")
            calls.append({
                "len": resolve_str(args[0]),
                "start": resolve_int(args[1]),
                "stopAt": resolve_int(args[2]),
                "stop": resolve_int(args[3]),
            })
    if not calls:
        raise TranslationError("no reflected boofhead_str_scan call")
    return {"calls": calls}


def generate_lean(artifacts: dict[str, dict], sources: dict[str, tuple[str, str]],
                  template: str) -> str:
    parts = [
        "/- GENERATED by tools/lean_check.py from emitted Boofhead C. Do not edit. -/",
        "import BoofheadLean.EmittedFloat",
        "import BoofheadLean.VecRuntime",
        "import BoofheadLean.PushRuntime",
        "",
        "namespace BoofheadEmitted",
        "open BoofheadLean.Emitted",
        "open BoofheadLean.EmittedFloat",
        "open BoofheadLean.VecRuntime",
        "",
    ]
    for key in PROGRAMS:
        if key not in artifacts:
            continue
        program, digest = sources[key]
        parts.append(f"-- source: {program}")
        parts.append(f"-- emitted_c_sha256: {digest}")
        if key in STRAIGHT_PROGRAMS:
            a = artifacts[key]
            name, _, _ = STRAIGHT_PROGRAMS[key]
            parts.append(f"def {name} : Func :=")
            parts.append(lean_func(a["func"], 2))
            parts.append(f"-- reflected scalar variables: {a['vars']}")
            if "vecRuntime" in a:
                parts.append("")
                parts.append("/-- The real C bodies of the Vec runtime functions, parsed")
                parts.append("    from the runtime text pasted into the emitted C. -/")
                parts.append("def emittedVecProgram : VecProgram :=")
                parts.append(lean_vec_program(a["vecRuntime"], 2))
        elif key == "bounds":
            a = artifacts[key]
            parts.append("def emittedBoundsSites : List BoundsSite :=")
            parts.append(lean_bounds_sites(a["sites"], 2))
            parts.append(f"-- reflected bounds sites: {len(a['sites'])}")
        elif key == "sum":
            a = artifacts[key]
            parts.append("def emittedSumFunc : Func :=")
            parts.append(lean_func(a["func"], 2))
            parts.append("")
            parts.append("def emittedSumMachine : SumMachine :=")
            parts.append(lean_sum_machine(a["machine"], 2))
            parts.append(f"-- reflected scalar variables: {a['vars']}")
        elif key == "str_scan_bounds":
            a = artifacts[key]
            parts.append("def emittedStrScanCalls : List StrScanCall :=")
            parts.append(lean_str_scan_calls(a["calls"], 2))
            parts.append(f"-- reflected str.scan calls: {len(a['calls'])}")
        elif key == "task_stack":
            a = artifacts[key]
            parts.append(lean_task_stack(a, 2))
            parts.append(f"-- reflected task stack: calls {a['limit']['calls']}, "
                         f"step {a['down']['step']}, enters {a['down']['enters']}, "
                         f"recurses {a['down']['recurses']}")
        elif key in FLOAT_PROGRAMS:
            a = artifacts[key]
            name, _ = FLOAT_PROGRAMS[key]
            parts.append(f"def {name} : FFunc :=")
            parts.append(lean_float_func(a["func"], 2))
            parts.append(f"-- reflected float/int variables: {a['vars']}")
        elif key in CALL_PROGRAMS:
            a = artifacts[key]
            prefix = key[0].upper() + key[1:]
            parts.append(f"/-- `BOOFHEAD_STACK_LIMIT` read from the emitted runtime. -/")
            parts.append(f"def emitted{prefix}Limit : Nat := {a['limit']}")
            parts.append("")
            for i, fn in enumerate(a["funcs"]):
                fname = lean_call_func_name(key, a["names"][i])
                parts.append(f"def {fname} : Func :=")
                parts.append(lean_call_func(fn["param"], fn["stmts"], 2))
                parts.append(f"-- reflected scalar variables: {fn['vars']}")
                parts.append("")
            table = ", ".join(
                lean_call_func_name(key, n) for n in a["names"])
            parts.append(f"def emitted{prefix}Program : Program :=")
            parts.append(f"  {{ funcs := [{table}], main := {a['main']} }}")
        parts.append("")
    parts.append(template.rstrip())
    parts.append("")
    parts.append("end BoofheadEmitted")
    parts.append("")
    return "\n".join(parts)


def parse_lean_errors(text: str) -> list[tuple[int, str]]:
    errors: list[tuple[int, str]] = []
    for line in text.splitlines():
        m = re.search(r":(\d+):(\d+): error:", line)
        if m:
            errors.append((int(m.group(1)), line.strip()))
    return errors


def theorem_span(lines: list[str], name: str) -> tuple[int, int]:
    start = None
    pat = re.compile(rf"^(?:public\s+|private\s+)?theorem\s+{re.escape(name)}\b")
    for i, line in enumerate(lines, 1):
        if pat.search(line):
            start = i
            break
    if start is None:
        raise Failure(f"theorem {name} not found in source")
    for i in range(start + 1, len(lines) + 1):
        if re.match(r"^(public\s+|private\s+)?(theorem|def|inductive|structure|namespace|end|abbrev)\b",
                    lines[i - 1]):
            return start, i - 1
    return start, len(lines)


# Core model mutations: (name, file, old, new, expected theorem)
CORE_MUTATIONS = [
    (
        "affine-use-after-move-allowed",
        "BoofheadLean/Affine.lean",
        "    | .owned _ => some h\n    | _ => none",
        "    | .empty => none\n    | _ => some h",
        "moved_slot_rejects",
    ),
    (
        "affine-release-released-allowed",
        "BoofheadLean/Affine.lean",
        "    | .owned tok => some (h.setCell slot (.released tok))\n    | _ => none",
        "    | .owned tok | .released tok => some (h.setCell slot (.released tok))\n    | _ => none",
        "released_slot_rejects",
    ),
    (
        "capability-e0210-ordinary-effectful-allowed",
        "BoofheadLean/Capability.lean",
        "  | .ordinary, .effectfulBuiltin => some .e0210",
        "  | .ordinary, .effectfulBuiltin => none",
        "step_preserves_safe",
    ),
    (
        "capability-e0211-ordinary-provider-call-allowed",
        "BoofheadLean/Capability.lean",
        "  | .ordinary, .providerCall => some .e0211",
        "  | .ordinary, .providerCall => none",
        "step_preserves_safe",
    ),
    (
        "capability-e0211-ordinary-provider-value-allowed",
        "BoofheadLean/Capability.lean",
        "  | .ordinary, .providerValue => some .e0211",
        "  | .ordinary, .providerValue => none",
        "step_preserves_safe",
    ),
    (
        "capability-e0212-root-main-call-allowed",
        "BoofheadLean/Capability.lean",
        "  | _, .rootMainCall => some .e0212",
        "  | _, .rootMainCall => none",
        "step_preserves_safe",
    ),
    (
        "capability-e0212-root-main-value-allowed",
        "BoofheadLean/Capability.lean",
        "  | _, .rootMainValue => some .e0212",
        "  | _, .rootMainValue => none",
        "step_preserves_safe",
    ),
    (
        "capability-provider-classified-ordinary",
        "BoofheadLean/Capability.lean",
        "  else if providerSuffix then .provider",
        "  else if providerSuffix then .ordinary",
        "classify_provider",
    ),
    (
        "capability-injected-field-rejected",
        "BoofheadLean/Capability.lean",
        "  | _, _ => none",
        "  | _, .injectedCallableField => some .e0211\n  | _, _ => none",
        "ordinary_injected_callable_field_accepted",
    ),
    (
        "task-stack-byte-guard-drops-lower",
        "BoofheadLean/TaskStack.lean",
        "  decide (need ≤ s.sp ∧ s.limit ≤ s.sp - need)",
        "  decide (need ≤ s.sp)",
        "pushFrame_preserves_safe",
    ),
    (
        "task-stack-byte-guard-drops-upper",
        "BoofheadLean/TaskStack.lean",
        "  decide (need ≤ s.sp ∧ s.limit ≤ s.sp - need)",
        "  decide (s.limit ≤ s.sp - need)",
        "frame_fits_iff_check_frame",
    ),
    (
        "regions-store-ignores-cap",
        "BoofheadLean/Regions.lean",
        "      if k ≤ b.cap then",
        "      if k ≤ b.cap + 1 then",
        "store_enforces_cap",
    ),
    (
        "regions-escape-allows-deep",
        "BoofheadLean/Regions.lean",
        "    | some k => if k ≤ j then some s else none",
        "    | some k => if k ≤ j + 1 then some s else none",
        "deep_escape_rejected",
    ),
    (
        "views-mut-view-alias-allowed",
        "BoofheadLean/Views.lean",
        "    if s.hasMut || s.hasView then none",
        "    if s.hasMut then none",
        "mut_after_view_rejected",
    ),
    (
        "views-end-statement-keeps-active",
        "BoofheadLean/Views.lean",
        "  | .endStmt => some (clearActive s (s.stmtId + 1))",
        "  | .endStmt => some { s with stmtId := s.stmtId + 1 }",
        "end_statement_drops_views",
    ),
    (
        "concurrency-frozen-allows-write",
        "BoofheadLean/Concurrency.lean",
        "    if l.frozen = false ∧ l.writer = none ∧ l.readers = [] then\n      some (s.setLoc root { l with writer := some worker })",
        "    if l.writer = none ∧ l.readers = [] then\n      some (s.setLoc root { l with writer := some worker })",
        "step_preserves_raceFree",
    ),
    (
        "concurrency-join-accepts-joined",
        "BoofheadLean/Concurrency.lean",
        "      if task.status = .pending ∧ task.region ∈ s.regionStack then",
        "      if task.region ∈ s.regionStack then",
        "join_consumes_once",
    ),
    (
        "concurrency-exit-skips-join",
        "BoofheadLean/Concurrency.lean",
        "    | r :: rest => some (s.closeRegion r rest)",
        "    | r :: rest => some { s with regionStack := rest }",
        "taskStep_preserves_wellFormed",
    ),
    (
        "semantics-div-skips-min-guard",
        "BoofheadLean/Semantics.lean",
        "  | .div =>\n    if b = 0 ∨ (ty.signed = true ∧ a = ty.lo ∧ b = -1) then .trapped .divzero",
        "  | .div =>\n    if b = 0 then .trapped .divzero",
        "min_div_neg_one_traps",
    ),
]


CORE_THEOREMS = [
    "step_preserves_wellFormed", "moved_slot_rejects", "released_slot_rejects",
    "use_after_move_rejected", "double_release_rejected",
    "use_after_release_rejected", "move_after_release_rejected",
    "moved_twice_rejected", "move_into_occupied_rejected",
    "duplicate_token_bind_rejected", "accepted_use_owned",
    "step_preserves_safe", "run_preserves_safe", "run_append",
    "diagnostic_none_iff_permitted",
    "ordinary_effectful_trace_rejected", "ordinary_provider_call_trace_rejected",
    "ordinary_provider_value_trace_rejected",
    "ordinary_main_call_trace_rejected", "ordinary_main_value_trace_rejected",
    "provider_main_call_trace_rejected", "provider_main_value_trace_rejected",
    "main_self_call_trace_rejected", "main_self_value_trace_rejected",
    "provider_capability_trace_accepted", "main_capability_trace_accepted",
    "ordinary_injected_fn_pointer_accepted",
    "ordinary_injected_callable_field_accepted",
    "ordinary_call_accepted_in_ordinary", "begin_decl_clears_references",
    "classify_root_main_provider", "classify_provider",
    "provider_main_rights", "ordinary_no_host_rights", "provider_has_host_rights",
    "ordinary_effectful_diagnostic_e0210",
    "ordinary_provider_call_diagnostic_e0211",
    "ordinary_provider_value_diagnostic_e0211",
    "root_main_call_diagnostic_e0212",
    "root_main_value_diagnostic_e0212",
    "provider_effectful_no_diagnostic", "main_provider_no_diagnostic",
    "ordinary_injected_no_diagnostic",
    "task_stack_bytes_value", "frame_fits_iff_check_frame",
    "pushFrame_preserves_safe", "pushFrame_reduces_sp", "pushFrame_top",
    "descend_trapped_safe", "stack_256_traps_64", "stack_512_traps_32",
    "stack_512_trap_at_limit",
    "verified_push_preserves_shape", "verified_push_run_no_grow",
    "verified_push_run_grow", "verified_reserve_run_spec",
    "verified_grow_cap_run", "verified_bytes_for_run", "growCapSpec_some",
    "verified_grow_call", "verified_reserve_call",
    "step_preserves_wellFormed", "store_enforces_cap", "escape_rule",
    "no_dangling_after_exit", "deep_escape_rejected",
    "equal_depth_escape_accepted", "deep_store_rejected",
    "same_depth_store_accepted", "exit_drops_deep_binding",
    "exit_keeps_shallow_binding",
    "step_preserves_exclusive", "two_mut_same_root_rejected",
    "mut_after_view_rejected", "view_after_mut_rejected",
    "store_view_rejected", "return_view_rejected",
    "end_statement_drops_views", "two_views_same_root_accepted",
    "disjoint_mut_and_view_accepted", "alias_mut_trace_rejected",
    "alias_mut_view_trace_rejected", "stored_view_trace_rejected",
    "step_preserves_raceFree", "frozen_never_written",
    "kernel_read_requires_frozen", "write_requires_mutable",
    "second_write_rejected", "write_after_freeze_rejected",
    "frozen_shared_reads_accepted", "kernel_read_mutable_rejected",
    "read_while_writing_rejected", "write_end_then_freeze_accepted",
    "taskStep_preserves_wellFormed", "join_consumes_once",
    "joined_task_rejected", "exit_joins_region_tasks",
    "exit_joins_child_then_second_join_rejected",
    "root_task_survives_child_exit_accepted",
    "double_join_trace_rejected", "exit_root_region_rejected",
    "bounds_site_sound", "all_bounds_sites_sound", "sumMachine_sound",
    "recTask_traps", "taskSpawn_traps",
    "floatDiv_zero_zero", "cast_nan_traps",
]

# The only axioms a theorem in this gate may depend on. Anything else
# (sorryAx, a project axiom, ...) fails the compiled axiom audit below.
STANDARD_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}

# Theorems stated by lean/EmittedProofs.lean.in, in record order. Keep in
# sync with that template; the audit fails if a name here is absent from
# the generated module.
GENERATED_THEOREMS = [
    "emitted_overflow_traps", "emitted_divzero_traps", "emitted_shift_traps",
    "emitted_math_abs_traps", "emitted_explicit_traps",
    "emitted_bounds_str_traps",
    "emitted_str_scan_bounds_traps", "emitted_container_traps",
    "emitted_bounds_sites_nonempty",
    "emitted_bounds_sites_safe", "emitted_bounds_sites_sound",
    "emitted_sum_translation_valid", "emitted_sum_valid", "emitted_sum_sound",
    "emitted_task_stack_spawn_join", "emitted_task_stack_traps",
    "emitted_float_nan_traps", "emitted_float_range_traps",
    "emitted_nested_traps", "emitted_deep_traps", "emitted_stack_bounded_guard",
    "emitted_grow_cap_at_no_wrap", "emitted_grow_cap_no_wrap",
    "emitted_grow_cap_oom", "emitted_grow_cap_zero",
    "emitted_bytes_for_at_no_overflow", "emitted_bytes_for_no_overflow",
    "emitted_bytes_for_oom", "emitted_bytes_for_mul",
    "emitted_release_clears", "emitted_push_one", "emitted_with_cap_four",
    "emitted_push_preserves_shape",
]


def emitted_mutation_specs(emitted: dict[str, tuple[str, str]]) -> list[tuple[str, str, str, object]]:
    """(name, program key, expected theorem, mutator(c_text)->c_text)."""

    def suffix_replace(old: str, new: str):
        def f(text: str) -> str:
            prefix, suffix = split_emitted(text)
            if suffix.count(old) != 1:
                raise Failure(f"mutation pattern appears {suffix.count(old)}x in emitted suffix: {old!r}")
            return prefix + suffix.replace(old, new, 1)
        return f

    def runtime_replace(cname: str, old: str, new: str):
        """Replace once inside the real emitted C body of one runtime function."""
        def f(text: str) -> str:
            _, body = extract_function(text, cname)
            fn_text = "\n".join(body)
            if fn_text.count(old) != 1:
                raise Failure(f"mutation pattern appears {fn_text.count(old)}x in {cname}: {old!r}")
            if text.count(fn_text) != 1:
                raise Failure(f"body of {cname} is not unique in the emitted C")
            return text.replace(fn_text, fn_text.replace(old, new, 1), 1)
        return f

    return [
        ("overflow-constant-254", "overflow", "emitted_overflow_traps",
         suffix_replace("u8 v1 = ((u8)255ULL);", "u8 v1 = ((u8)254ULL);")),
        ("overflow-add-to-sub", "overflow", "emitted_overflow_traps",
         suffix_replace("boofhead_add_u8(t3, t4,", "boofhead_sub_u8(t3, t4,")),
        ("divzero-divisor-one", "divzero", "emitted_divzero_traps",
         suffix_replace("i64 v1 = ((i64)0ULL);", "i64 v1 = ((i64)1ULL);")),
        ("shift-amount-seven", "shift", "emitted_shift_traps",
         suffix_replace("u8 v2 = ((u8)8ULL);", "u8 v2 = ((u8)7ULL);")),
        ("math-abs-constant-127", "math_abs", "emitted_math_abs_traps",
         suffix_replace("i8 v1 = ((i8)(-128ULL));", "i8 v1 = ((i8)(-127ULL));")),
        ("explicit-no-trap", "explicit", "emitted_explicit_traps",
         lambda text: _remove_unique_line(text, "boofhead_os_trap_at")),
        ("bounds-str-index-two", "bounds_str", "emitted_bounds_str_traps",
         suffix_replace("uint64_t t4 = ((u64)3ULL);", "uint64_t t4 = ((u64)2ULL);")),
        ("str-scan-end-nine", "str_scan_bounds", "emitted_str_scan_bounds_traps",
         suffix_replace("((u64)11ULL)", "((u64)9ULL)")),
        # index 2 -> 0 is inside the one-element vector, so the guard no longer
        # fires and the theorem that requires the bounds trap must fail.
        ("container-index-zero", "container", "emitted_container_traps",
         suffix_replace("uint64_t t1 = ((u64)2ULL);", "uint64_t t1 = ((u64)0ULL);")),
        ("bounds-comparator-gt", "bounds", "emitted_bounds_sites_safe",
         suffix_replace("if (t6 >= (v1).len)", "if (t6 > (v1).len)")),
        ("bounds-missing-guard", "bounds", "emitted_bounds_sites_safe",
         lambda text: _remove_bounds_guard(text)),
        ("bounds-wrong-index", "bounds", "emitted_bounds_sites_safe",
         suffix_replace("((i64 *)((v1).data))[t6]", "((i64 *)((v1).data))[t5]")),
        ("sum-condition-le", "sum", "emitted_sum_valid",
         suffix_replace("(t0 < t1)", "(t0 <= t1)")),
        ("sum-acc-add-to-sub", "sum", "emitted_sum_valid",
         suffix_replace("boofhead_add_i64(t2, t4,", "boofhead_sub_i64(t2, t4,")),
        ("sum-idx-type-u32", "sum", "emitted_sum_valid",
         suffix_replace("boofhead_add_u64(t5, t6,", "boofhead_add_u32(t5, t6,")),
        ("sum-step-two", "sum", "emitted_sum_valid",
         suffix_replace("u64 t6 = ((u64)1ULL);", "u64 t6 = ((u64)2ULL);")),
        ("sum-load-wrong-index", "sum", "emitted_sum_translation_valid",
         suffix_replace("((i64 *)((v1).data))[t3]", "((i64 *)((v1).data))[t2]")),
        ("task-stack-step-zero", "task_stack", "emitted_task_stack_traps",
         suffix_replace("u64 t1 = ((u64)1ULL);", "u64 t1 = ((u64)0ULL);")),
        ("task-stack-not-recursive", "task_stack", "emitted_task_stack_traps",
         suffix_replace("i64 t3 = F_main_down(t2);", "i64 t3 = ((i64)0);")),
        ("float-nan-divisor-one", "float_nan", "emitted_float_nan_traps",
         suffix_replace("f64 t1 = v1;", "f64 t1 = ((f64)1.0);")),
        ("float-range-constant-one", "float_range", "emitted_float_range_traps",
         suffix_replace("f64 v1 = ((f64)1e300);", "f64 v1 = ((f64)1.0);")),
        ("nested-index-zero", "nested", "emitted_nested_traps",
         suffix_replace("uint64_t t1 = ((u64)1ULL);", "uint64_t t1 = ((u64)0ULL);")),
        ("deep-call-constant", "deep", "emitted_deep_traps",
         suffix_replace("i64 t0 = F_main_f1();", "i64 t0 = ((i64)5ULL);")),
        ("stack-call-constant", "stack", "emitted_stack_bounded_guard",
         suffix_replace("i64 t3 = F_main_down(t2);", "i64 t3 = ((i64)0ULL);")),
        # Real Vec runtime C bodies (see VEC_RUNTIME_FUNCS). Each mutation edits
        # the emitted runtime text of the `container` program.
        ("vec-grow-cap-weak-overflow-guard", "container",
         "emitted_grow_cap_at_no_wrap",
         runtime_replace("boofhead_grow_cap",
                         "if (cap > UINT64_MAX / 2) boofhead_oom();",
                         "if (cap > UINT64_MAX) boofhead_oom();")),
        ("vec-grow-cap-no-double", "container", "emitted_grow_cap_at_no_wrap",
         runtime_replace("boofhead_grow_cap", "return cap * 2;", "return cap;")),
        ("vec-grow-cap-zero-seven", "container", "emitted_grow_cap_zero",
         runtime_replace("boofhead_grow_cap",
                         "if (cap == 0) return 8;", "if (cap == 0) return 7;")),
        ("vec-bytes-for-weak-overflow-guard", "container",
         "emitted_bytes_for_at_no_overflow",
         runtime_replace("boofhead_bytes_for",
                         "if (count > UINT64_MAX / esize) boofhead_oom();",
                         "if (count > UINT64_MAX) boofhead_oom();")),
        ("vec-bytes-for-mul-to-add", "container", "emitted_bytes_for_mul",
         runtime_replace("boofhead_bytes_for",
                         "return count * esize;", "return count + esize;")),
        ("vec-release-keeps-data", "container", "emitted_release_clears",
         runtime_replace("boofhead_vec_release",
                         "v->data = NULL;", "v->data = v->data;")),
        ("vec-release-keeps-len", "container", "emitted_release_clears",
         runtime_replace("boofhead_vec_release", "v->len = 0;", "v->len = 1;")),
        ("vec-push-no-grow", "container", "emitted_push_one",
         runtime_replace("boofhead_vec_push_inline",
                         "if (v->len == v->cap)", "if (v->len < v->cap)")),
        ("vec-push-len-increment-two", "container", "emitted_push_one",
         runtime_replace("boofhead_vec_push_inline",
                         "v->len++;", "v->len = v->len + 2;")),
        ("vec-with-cap-keeps-len", "container", "emitted_with_cap_four",
         runtime_replace("boofhead_vec_with_cap_inline",
                         "v.len = 0;", "v.len = 1;")),
        ("vec-reserve-keeps-cap", "container", "emitted_with_cap_four",
         runtime_replace("boofhead_vec_reserve_inline",
                         "v->cap = cap;", "v->cap = v->cap;")),
        # Universal push invariant: the first mutation keeps the empty-vector
        # concrete test passing but breaks full-vector growth; the second
        # forgets to free the old run on growth.
        ("vec-push-universal-no-grow", "container", "emitted_push_preserves_shape",
         runtime_replace("boofhead_vec_push_inline",
                         "if (v->len == v->cap)",
                         "if (v->len == v->cap && v->len == 0)")),
        ("vec-reserve-forgets-free", "container", "emitted_push_preserves_shape",
         runtime_replace("boofhead_vec_reserve_inline",
                         "boofhead_heap_free(v->data);",
                         "boofhead_heap_free(NULL);")),
    ]


def _remove_unique_line(text: str, needle: str) -> str:
    prefix, suffix = split_emitted(text)
    lines = suffix.splitlines(keepends=True)
    out = [line for line in lines if needle not in line]
    changed = len(lines) - len(out)
    if changed != 1:
        raise Failure(f"expected one line containing {needle!r}, found {changed}")
    return prefix + "".join(out)


def _remove_bounds_guard(text: str) -> str:
    return _remove_unique_line(text, "boofhead_bounds")


def check_failure_at(log: subprocess.CompletedProcess, file: Path, theorem: str) -> tuple[bool, str]:
    if log.returncode == 0:
        return False, f"Lean accepted mutant (expected failure at {theorem})"
    lines = file.read_text(encoding="utf-8").splitlines()
    start, end = theorem_span(lines, theorem)
    errors = parse_lean_errors(log.stdout + "\n" + log.stderr)
    hit = [e for e in errors if start <= e[0] <= end]
    if not hit:
        first = errors[0][1] if errors else (log.stderr.strip() or log.stdout.strip())[:300]
        return False, (f"Lean rejected mutant, but not at theorem {theorem} "
                       f"(lines {start}-{end}): {first}")
    return True, f"error at line {hit[0][0]} in theorem {theorem}"


def parse_print_axioms(output: str) -> dict[str, list[str]]:
    """Parse `#print axioms` reports into {theorem: [axiom, ...]}.

    Lean prints either `'NAME' depends on axioms: [a, b]` or
    `'NAME' does not depend on any axioms`.
    """
    found: dict[str, list[str]] = {}
    # Names can contain a prime (`join_cell'`), so a report is matched line by
    # line: the name is everything up to the last quote before the fixed
    # suffix, and the axiom list may wrap onto following lines.
    lines = output.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^'(.*)' does not depend on any axioms\s*$", line)
        if m:
            found[m.group(1)] = []
            i += 1
            continue
        m = re.match(r"^'(.*)' depends on axioms:\s*\[(.*)$", line)
        if m:
            name, rest = m.group(1), m.group(2)
            while "]" not in rest and i + 1 < len(lines):
                i += 1
                rest += " " + lines[i]
            axioms = [a.strip() for a in rest.split("]", 1)[0].split(",") if a.strip()]
            found[name] = axioms
        i += 1
    return found


def axiom_audit_failures(output: str, expected: list[str], context: str) -> list[str]:
    """Failure lines for a `#print axioms` audit of `expected` theorems."""
    parsed = parse_print_axioms(output)
    failures: list[str] = []
    for name in expected:
        if name not in parsed:
            failures.append(f"axiom audit {context}: no #print axioms output for {name}")
            continue
        bad = [a for a in parsed[name] if a not in STANDARD_AXIOMS]
        if bad:
            failures.append(
                f"axiom audit {context}: {name} depends on non-standard axioms: "
                f"{', '.join(bad)}")
    return failures


def run_axiom_audit(file: Path, expected: list[str], context: str,
                    lines: list[str]) -> bool:
    """Run Lean on a file carrying `#print axioms` commands and check its output."""
    res = lean_run(file)
    output = res.stdout + "\n" + res.stderr
    failures = axiom_audit_failures(output, expected, context)
    if res.returncode != 0 and not failures:
        failures.append(
            f"axiom audit {context}: Lean exited {res.returncode} without an axiom report")
    if failures:
        lines.append(f"axiom audit {context}: FAILED")
        lines.extend(failures)
        if res.returncode != 0:
            lines.append(output.strip())
        return False
    lines.append(f"axiom audit {context}: ok ({len(expected)} theorems, standard axioms only)")
    return True


def core_qualified_theorems(sources: list[Path]) -> list[str]:
    """Fully-qualified names of every non-private theorem in the core sources."""
    names: list[str] = []
    for path in sources:
        namespaces: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            ns = re.match(r"^namespace\s+([\w.]+)", line)
            if ns:
                namespaces.append(ns.group(1))
                continue
            end = re.match(r"^end\s+([\w.]+)\b", line)
            if end:
                # A bare `end` closes a section, not a namespace; only a
                # named end pops the namespace stack.
                wanted = end.group(1)
                while namespaces:
                    top = namespaces.pop()
                    if top == wanted or ".".join(namespaces + [top]) == wanted:
                        break
                continue
            m = re.match(
                r"^(?:@\[[^\]]*\]\s+)?(public\s+|private\s+)?theorem\s+([A-Za-z0-9_'.]+)",
                line)
            if m and not (m.group(1) and m.group(1).startswith("private")):
                prefix = ".".join(namespaces)
                name = f"{prefix}.{m.group(2)}" if prefix else m.group(2)
                if name not in names:
                    names.append(name)
    return names


def registered_core_theorems(qualified: list[str]) -> tuple[list[str], list[str]]:
    """Map bare CORE_THEOREMS entries to qualified names.

    Returns (matched qualified names, registered names with no match).
    """
    registered: list[str] = []
    missing: list[str] = []
    for bare in CORE_THEOREMS:
        matches = [name for name in qualified
                   if name == bare or name.endswith(f".{bare}")]
        if not matches and bare not in missing:
            missing.append(bare)
        for name in matches:
            if name not in registered:
                registered.append(name)
    return registered, missing


def check_core(tool: dict[str, str], lines: list[str]) -> tuple[bool, list[str]]:
    lines.append(f"toolchain: {tool['lean']}; {tool['lake']}; python {tool['python']}")
    lines.append(f"compiler stage0 sha256: {tool['compiler']}")
    done = run(["lake", "build", "BoofheadLean"], cwd=LEAN_DIR, env=lean_env())
    if done.returncode != 0:
        lines.append("core build: FAILED")
        lines.append(done.stdout.strip())
        lines.append(done.stderr.strip())
        return False, []
    sources = sorted((LEAN_DIR / "BoofheadLean").glob("*.lean"))
    for path in sources:
        text = path.read_text(encoding="utf-8")
        if re.search(r"\b(sorry|admit|axiom)\b", text):
            lines.append(f"core source {path.name}: contains sorry/admit/axiom")
            return False, []
    count = 0
    public_names: list[tuple[str, list[str]]] = []
    for path in sources:
        mod_names: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^(public\s+|private\s+)?theorem\s+([A-Za-z0-9_']+)", line)
            if m:
                count += 1
                if not m.group(1) or not m.group(1).startswith("private"):
                    if m.group(1):
                        mod_names.append(m.group(2))
                    else:
                        mod_names.append(m.group(2))
        public_names.append((path.stem, mod_names))
    lines.append(f"core build: ok ({len(sources)} modules, {count} theorems incl. helpers)")
    lines.append("core modules: " + ", ".join(p.stem for p in sources))
    # Run each core module through Lean's kernel with warning-as-error.
    with ThreadPoolExecutor(max_workers=min(6, os.cpu_count() or 1)) as pool:
        results = list(pool.map(lambda p: (p, lean_run(p)), sources))
    for path, res in results:
        if res.returncode != 0:
            lines.append(f"core lean check {path.name}: FAILED")
            lines.append((res.stdout + res.stderr).strip())
            return False, []
    lines.append("core kernel check: ok (warningAsError)")
    # Compiled axiom audit: the textual sorry/admit/axiom scan above is only
    # a cheap precheck. Audit every registered core theorem, plus any other
    # public theorem found in the sources, via #print axioms on the built
    # library. A public theorem reports the axioms of the private helpers
    # it transitively proves through, so private theorems need no entry.
    qualified = core_qualified_theorems(sources)
    registered, missing = registered_core_theorems(qualified)
    if missing:
        lines.append("axiom audit core: FAILED")
        for bare in missing:
            lines.append(
                f"axiom audit core: registered theorem {bare} not found in core sources")
        return False, []
    audit_names = list(qualified)
    for name in registered:
        if name not in audit_names:
            audit_names.append(name)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    audit_file = TMP_DIR / "CoreAxiomAudit.lean"
    audit_file.write_text(
        "import BoofheadLean\n"
        + "".join(f"#print axioms {name}\n" for name in audit_names),
        encoding="utf-8")
    if not run_axiom_audit(audit_file, audit_names, "core", lines):
        return False, []
    for mod, names in public_names:
        lines.append(f"core theorems {mod}: " + ", ".join(names))
    return True, [n for _, names in public_names for n in names]


def check_generated(tool: dict[str, str], lines: list[str]) -> tuple[bool, dict, dict[str, tuple[str, str]], str]:
    emitted: dict[str, tuple[str, str]] = {}
    artifacts: dict[str, dict] = {}
    for key, program in PROGRAMS.items():
        c_text, digest, _ = compile_emitted(program)
        emitted[key] = (c_text, digest)
        artifacts[key] = translate_program(key, c_text)
    # The Vec runtime is pasted into every emitted program; every copy must
    # agree, and the reflected program comes from the `container` artifact.
    runtime_texts = {
        key: "\n".join("\n".join(extract_function(text, cname)[1])
                       for cname in VEC_RUNTIME_FUNCS.values())
        for key, (text, _) in emitted.items()
    }
    first_key = next(iter(runtime_texts))
    for key, text in runtime_texts.items():
        if text != runtime_texts[first_key]:
            raise Failure(f"Vec runtime text differs between {first_key} and {key}")
    lines.append(f"runtime: Vec function text identical in {len(runtime_texts)} "
                 f"emitted programs")
    template = TEMPLATE.read_text(encoding="utf-8")
    sources = {key: (PROGRAMS[key], emitted[key][1]) for key in PROGRAMS}
    gen_text = generate_lean(artifacts, sources, template)
    gen_file = GEN_DIR / "GeneratedEmitted.lean"
    gen_file.write_text(gen_text, encoding="utf-8")
    res = lean_run(gen_file)
    if res.returncode != 0:
        lines.append("generated Lean check: FAILED")
        lines.append((res.stdout + res.stderr).strip())
        return False, artifacts, {}, gen_text
    for key in PROGRAMS:
        digest = emitted[key][1]
        if key in STRAIGHT_PROGRAMS:
            _, theorem, trap = STRAIGHT_PROGRAMS[key]
            lines.append(f"emitted {key}: {PROGRAMS[key]} sha256 {digest[:16]} "
                         f"stmts {len(artifacts[key]['func'])} trap {trap} ({theorem})")
        elif key == "bounds":
            lines.append(f"emitted bounds: {PROGRAMS['bounds']} sha256 {emitted['bounds'][1][:16]} "
                         f"sites {len(artifacts['bounds']['sites'])}")
        elif key == "sum":
            lines.append(f"emitted sum: {PROGRAMS['sum']} sha256 {emitted['sum'][1][:16]} "
                         f"stmts {len(artifacts['sum']['func'])} machine "
                         f"cond={artifacts['sum']['machine']['condCmp']} "
                         f"acc={artifacts['sum']['machine']['accOp']}/{artifacts['sum']['machine']['accTy']} "
                         f"idx={artifacts['sum']['machine']['idxOp']}/{artifacts['sum']['machine']['idxTy']}")
        elif key == "str_scan_bounds":
            calls = artifacts[key]["calls"]
            rendered = ", ".join(
                f"(len {c['len']}, start {c['start']}, end {c['stopAt']})"
                for c in calls)
            lines.append(f"emitted str_scan: {PROGRAMS[key]} "
                         f"sha256 {emitted[key][1][:16]} calls {len(calls)}: {rendered}")
        elif key == "task_stack":
            a = artifacts["task_stack"]
            lines.append(f"emitted task_stack: {PROGRAMS['task_stack']} "
                         f"sha256 {emitted['task_stack'][1][:16]} "
                         f"calls {a['limit']['calls']} bytes {a['limit']['bytes']} "
                         f"step {a['down']['step']} enters {a['down']['enters']} "
                         f"recurses {a['down']['recurses']} "
                         f"spawn {a['spawn']['spawnsEntry']} join {a['spawn']['joinAfter']}")
        elif key in FLOAT_PROGRAMS:
            _, theorem = FLOAT_PROGRAMS[key]
            lines.append(f"emitted {key}: {PROGRAMS[key]} sha256 {digest[:16]} "
                         f"stmts {len(artifacts[key]['func'])} ({theorem})")
        elif key in CALL_PROGRAMS:
            a = artifacts[key]
            lines.append(f"emitted {key}: {PROGRAMS[key]} sha256 {digest[:16]} "
                         f"funcs {len(a['funcs'])} main {a['main']} "
                         f"stack limit {a['limit']}")
    lines.append("generated Lean check: ok")
    # Compiled axiom audit of the generated theorems, in a copy of the
    # generated module with #print axioms appended after its final `end`.
    qualified_gen = [f"BoofheadEmitted.{name}" for name in GENERATED_THEOREMS]
    audit_file = GEN_DIR / "GeneratedEmittedAxiomAudit.lean"
    audit_file.write_text(
        gen_text.rstrip() + "\n"
        + "".join(f"#print axioms {name}\n" for name in qualified_gen),
        encoding="utf-8")
    if not run_axiom_audit(audit_file, qualified_gen, "generated", lines):
        return False, artifacts, {}, gen_text
    return True, artifacts, {k: (text, digest) for k, (text, digest) in emitted.items()}, gen_text


def run_core_mutations(lines: list[str]) -> bool:
    muts_dir = MUT_DIR / "core"
    muts_dir.mkdir(parents=True, exist_ok=True)

    def one(spec):
        name, rel, old, new, theorem = spec
        src = LEAN_DIR / rel
        text = src.read_text(encoding="utf-8")
        if text.count(old) != 1:
            return name, False, f"FAILED (pattern count {text.count(old)})"
        mutated = text.replace(old, new, 1)
        out = muts_dir / f"{name}.lean"
        out.write_text(mutated, encoding="utf-8")
        log = lean_run(out)
        passed, detail = check_failure_at(log, out, theorem)
        return name, passed, detail

    with ThreadPoolExecutor(max_workers=min(6, os.cpu_count() or 1)) as pool:
        results = list(pool.map(one, CORE_MUTATIONS))
    ok = True
    for name, passed, detail in results:
        lines.append(f"{'REJECT' if passed else 'ACCEPT'} core {name}: {detail}")
        ok = ok and passed
    return ok


def run_emitted_mutations(lines: list[str], emitted: dict[str, tuple[str, str]]) -> tuple[bool, int]:
    muts_dir = MUT_DIR / "emitted"
    muts_dir.mkdir(parents=True, exist_ok=True)
    template = TEMPLATE.read_text(encoding="utf-8")
    specs = emitted_mutation_specs(emitted)

    def one(spec):
        name, key, theorem, mutator = spec
        try:
            c_text, _ = emitted[key]
            mutated_c = mutator(c_text)
            (muts_dir / f"{name}.c").write_text(mutated_c, encoding="utf-8")
            artifacts = {key: translate_program(key, mutated_c)}
            sources = {key: (PROGRAMS[key], sha256_text(mutated_c))}
            gen = generate_lean(artifacts, sources, template)
            out = muts_dir / f"{name}.lean"
            out.write_text(gen, encoding="utf-8")
            log = lean_run(out)
            passed, detail = check_failure_at(log, out, theorem)
        except Failure as exc:
            passed = False
            detail = f"translation error: {exc}"
        return name, passed, detail

    with ThreadPoolExecutor(max_workers=min(6, os.cpu_count() or 1)) as pool:
        results = list(pool.map(one, specs))
    ok = True
    for name, passed, detail in results:
        lines.append(f"{'REJECT' if passed else 'ACCEPT'} emitted {name}: {detail}")
        ok = ok and passed
    return ok, len(specs)


# ---- emitted-C coverage -------------------------------------------------

COVERAGE = LEAN_DIR / "coverage.txt"
CLASSIFICATIONS = ("REFLECTED", "OPAQUE", "UNSUPPORTED")
COVERAGE_ROWS_MARKER = "# ---- baseline rows (regenerated by --record-coverage) ----"


def brace_delta(line: str) -> int:
    """Net `{` minus `}` in C code, ignoring braces inside literals."""
    cleaned = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
    cleaned = re.sub(r"'(?:\\.|[^'\\])*'", "''", cleaned)
    return cleaned.count("{") - cleaned.count("}")


FN_START = re.compile(r"^(?:static\s+)?(?:[\w]+[\s\*]+)+?(\w+)\s*\([^;{}]*\)\s*\{")


class CoverageScanner:
    """Classify one emitted function's lines into construct ids.

    The scanner mirrors the statement shapes the C backend emits
    (`selfhost/codegen.bh`) against the reflected subset of this file. It
    never guesses: a line whose shape is not recognised is `unclassified`.
    """

    def __init__(self, key: str, name: str, entries: list[tuple[str, str]]):
        self.key = key
        self.name = name
        self.entries = entries
        self.parser = Parser({}, lazy_slices=True)
        self.float_parser = FloatParser()
        self.aggregates: set[str] = set()
        self.depth = 1
        self.terminated = False
        self.sum_loop_depth: int | None = None

    def add(self, ident: str, line: str) -> None:
        self.entries.append((ident, line.strip()))

    def line(self, raw: str) -> None:
        s = raw.strip()
        if not s:
            return
        delta = brace_delta(s)
        try:
            self._line(s)
        finally:
            self.depth += delta
            if self.sum_loop_depth is not None and self.depth < self.sum_loop_depth:
                self.sum_loop_depth = None

    def _line(self, s: str) -> None:
        if s in ("{", "}") or s in ("} else {", "else {") or s.startswith("} else if"):
            return
        if self.terminated:
            self.add("unreachable-epilogue", s)
            return
        if s.startswith("boofhead_enter("):
            self.add("enter", s)
            return
        if re.match(r"^boofhead_leave\(\);\s*$", s):
            self.add("leave", s)
            return
        if s.startswith("memset("):
            self.add("memset", s)
            return
        if re.match(r"^\(void\)\(\(\(boofhead_unit\)\{0\}\)\);$", s):
            self.add("unit-sentinel", s)
            return
        if re.match(r"^\(void\)\((F_\w+|boofhead_main)\(.*\)\);$", s):
            self.add("call-discarded", s)
            return
        if re.match(r"^\(void\)[A-Za-z_]\w*;$", s):
            self.add("discard", s)
            return
        if re.match(r"^\(void\)\(.*\);$", s):
            self.add("discard-expr", s)
            return
        m = re.match(r"^boofhead_vec\s+(\w+)\s*=\s*boofhead_vec_with_cap\(", s)
        if m:
            self.aggregates.add(m.group(1))
            self.add("vec-with-cap", s)
            return
        if s.startswith("boofhead_vec_push("):
            self.add("vec-push", s)
            return
        if s.startswith("boofhead_vec_release("):
            self.add("vec-release", s)
            return
        m = re.match(r"^boofhead_task\s+(\w+)\s*=\s*boofhead_task_spawn\(", s)
        if m:
            self.aggregates.add(m.group(1))
            self.add("task-spawn", s)
            return
        if s.startswith("boofhead_task_join("):
            self.add("task-join", s)
            return
        if s == "boofhead_region_enter();":
            self.add("region-enter", s)
            return
        if s == "boofhead_region_exit();":
            self.add("region-exit", s)
            return
        if s.startswith("boofhead_os_trap_at("):
            self.add("explicit-trap", s)
            return
        if re.match(r"^if\s*\(.*\)\s*\{\s*boofhead_bounds\(.*\);\s*\}$", s):
            self.add("bounds-guard", s)
            return
        if re.match(r"^if\s*\(.*\)\s*\{\s*boofhead_shift\(.*\);\s*\}$", s):
            self.add("shift-guard", s)
            return
        if re.match(r"^if\s*\(!.*\)\s*\{\s*break;\s*\}$", s):
            self.add("loop-break" if self.sum_loop_depth is not None
                     else "conditional-break", s)
            return
        if s.startswith("for (;;)"):
            if self.key == "sum" and self.name == "F_sum_sum":
                self.add("while-loop", s)
            else:
                self.add("for-loop-forever", s)
            self.sum_loop_depth = self.depth + 1
            return
        if s.startswith("for ("):
            self.add("for-loop", s)
            return
        if s.startswith("if ("):
            self.add("if-stmt", s)
            return
        if s == "break;":
            self.add("break-stmt" if self.sum_loop_depth is not None
                     else "break-outside-loop", s)
            return
        if s == "continue;":
            self.add("continue-stmt", s)
            return
        if s.startswith("return "):
            rhs = s[len("return "):].rstrip(";").strip()
            try:
                self.parser.expr(rhs)
            except TranslationError:
                try:
                    self.float_parser.expr(rhs)
                except TranslationError:
                    self.add("ret-raw", s)
                else:
                    self.add("ret", s)
            else:
                self.add("ret", s)
            if self.depth == 1:
                self.terminated = True
            return
        m = re.match(r"^([A-Za-z_]\w*)\s+([A-Za-z_]\w*);$", s)
        if m and (m.group(1) in SCALAR_TYPES or m.group(1) == "f64"
                  or m.group(1).startswith(("boofhead_", "T_fn_"))):
            self.parser.var_id(m.group(2))
            self.add("temp-decl", s)
            return
        m = re.match(r"^([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*=\s*(.*);$", s)
        if m:
            self._decl(m.group(1), m.group(2), m.group(3), s)
            return
        m = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.*);$", s)
        if m:
            name, rhs = m.group(1), m.group(2)
            if name in self.parser.vars:
                self._scalar_rhs(rhs)
            elif name in self.aggregates:
                self.add("aggregate-assign", s)
            else:
                self.add("unknown-assign", s)
            return
        m = re.match(r"^boofhead_([A-Za-z0-9_]+)\s*\(", s)
        if m:
            self.add(f"runtime-{m.group(1).split('_')[0]}", s)
            return
        self.add("unclassified", s)

    def _decl(self, ctype: str, name: str, rhs: str, line: str) -> None:
        if ctype == "f64" or rhs.startswith("boofhead_f") or rhs.startswith("((f64)"):
            try:
                self.float_parser.expr(rhs)
            except TranslationError:
                self.add("float-raw-expr", line)
            else:
                self.add("float-expr", line)
            self.float_parser.var_id(name)
            return
        if ctype in SCALAR_TYPES:
            if re.match(r"^(F_\w+|boofhead_main)\s*\(", rhs):
                covered = (self.key in CALL_PROGRAMS
                           or (self.key == "task_stack"
                               and self.name == "F_main_down"))
                self.add("direct-call" if covered else "direct-call-unmodelled",
                         line)
            elif rhs.startswith("boofhead_str_scan("):
                self.add("str-scan-call", line)
            else:
                self._scalar_rhs(rhs)
            self.parser.var_id(name)
            return
        self.aggregates.add(name)
        if ctype == "boofhead_task":
            self.add("task-handle", line)
        elif ctype == "boofhead_str":
            self.add("str-temp", line)
        elif ctype == "boofhead_out":
            self.add("out-temp", line)
        elif ctype.startswith("T_fn_"):
            self.add("fn-pointer-temp", line)
        else:
            self.add("aggregate-temp", line)

    def _scalar_rhs(self, rhs: str) -> None:
        try:
            self.parser.expr(rhs)
        except TranslationError:
            self.add("scalar-raw-expr", rhs)
        else:
            self.add("scalar-expr", rhs)


def classify_function(key: str, name: str, block: list[str],
                      entries: list[tuple[str, str]]) -> None:
    if name.startswith("boofhead_task_thunk_"):
        entries.append(("task-thunk", block[0].strip()))
        return
    scanner = CoverageScanner(key, name, entries)
    for raw in block[1:]:
        scanner.line(raw)


def classify_emitted(c_text: str, key: str) -> list[tuple[str, str]]:
    """Classify every line of the generated-code portion of one emitted C file."""
    _, suffix = split_emitted(c_text)
    lines = suffix.splitlines()
    entries: list[tuple[str, str]] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        m = FN_START.match(s)
        if m:
            depth = 0
            block: list[str] = []
            j = i
            while j < len(lines):
                block.append(lines[j])
                depth += brace_delta(lines[j])
                if depth <= 0:
                    break
                j += 1
            classify_function(key, m.group(1), block, entries)
            i = j + 1
            continue
        if s == MARKER:
            pass
        elif s.startswith("static const uint8_t "):
            entries.append(("string-table", s))
        elif s.startswith("typedef "):
            entries.append(("type-declaration", s))
        elif s.endswith(";"):
            entries.append(("function-prototype", s))
        else:
            entries.append(("top-level-unclassified", s))
        i += 1
    return entries


def load_coverage(path: Path = COVERAGE) -> dict[str, tuple[str, str]]:
    entries: dict[str, tuple[str, str]] = {}
    if not path.exists():
        raise Failure(f"coverage baseline {path} is missing; run --record-coverage")
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 2)
        if len(parts) < 2 or parts[1] not in CLASSIFICATIONS:
            raise Failure(f"{path.name}:{lineno}: not a coverage row: {raw!r}")
        ident, cls = parts[0], parts[1]
        why = parts[2].strip() if len(parts) > 2 else ""
        if ident in entries:
            raise Failure(f"{path.name}:{lineno}: duplicate coverage row {ident}")
        if cls == "OPAQUE" and not why:
            raise Failure(
                f"{path.name}:{lineno}: OPAQUE {ident} needs a one-line justification")
        entries[ident] = (cls, why)
    return entries


def collect_coverage(emitted: dict[str, str]) -> dict[str, list[tuple[str, str]]]:
    observed: dict[str, list[tuple[str, str]]] = {}
    for key in PROGRAMS:
        for ident, line in classify_emitted(emitted[key], key):
            observed.setdefault(ident, []).append((key, line))
    return observed


def write_coverage(observed: dict[str, list[tuple[str, str]]],
                   lines: list[str]) -> None:
    old = load_coverage() if COVERAGE.exists() else {}
    text = COVERAGE.read_text(encoding="utf-8") if COVERAGE.exists() else ""
    idx = text.find(COVERAGE_ROWS_MARKER)
    if idx < 0:
        raise Failure(f"{COVERAGE.name} has no {COVERAGE_ROWS_MARKER!r} marker")
    prefix = text[:idx + len(COVERAGE_ROWS_MARKER)]
    rows: list[str] = []
    added: list[str] = []
    for ident in sorted(observed):
        if ident == "unclassified":
            lines.append("coverage: cannot record an unclassified construct")
            continue
        if ident in old:
            cls, why = old[ident]
        else:
            cls, why = "UNSUPPORTED", "unreviewed: classify deliberately"
            added.append(ident)
        rows.append(f"{ident} {cls} {why}".rstrip())
    dropped = sorted(set(old) - set(observed))
    COVERAGE.write_text(prefix + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    lines.append(f"coverage baseline written: {len(rows)} rows")
    for ident in added:
        lines.append(f"coverage: new row {ident} recorded UNSUPPORTED; classify it")
    for ident in dropped:
        lines.append(f"coverage: dropped stale row {ident}")


def check_coverage(emitted: dict[str, str], lines: list[str]) -> bool:
    baseline = load_coverage()
    observed = collect_coverage(emitted)
    ok = True
    for ident in sorted(observed):
        key, sample = observed[ident][0]
        if ident == "unclassified":
            ok = False
            lines.append(f"coverage: UNCLASSIFIED construct in {key}: {sample}")
            continue
        if ident not in baseline:
            ok = False
            lines.append(
                f"coverage: construct {ident} is not in {COVERAGE.name} "
                f"({len(observed[ident])} lines, first in {key}: {sample})")
            continue
        cls, why = baseline[ident]
        if cls == "UNSUPPORTED":
            ok = False
            lines.append(
                f"coverage: UNSUPPORTED {ident}: {why} "
                f"({len(observed[ident])} lines, first in {key}: {sample})")
    for ident in sorted(set(baseline) - set(observed)):
        ok = False
        lines.append(
            f"coverage: baseline row {ident} is no longer emitted; "
            f"run --record-coverage to drop it deliberately")
    counts = {c: 0 for c in CLASSIFICATIONS}
    for ident, occurrences in observed.items():
        cls = baseline[ident][0] if ident in baseline else "UNSUPPORTED"
        counts[cls] += len(occurrences)
    lines.append(f"coverage: {len(observed)} construct ids, "
                 f"{counts['REFLECTED']} REFLECTED lines, "
                 f"{counts['OPAQUE']} OPAQUE lines, "
                 f"{counts['UNSUPPORTED']} UNSUPPORTED lines")
    return ok


def inject_after_enter(c_text: str, name: str, injected: str) -> str:
    prefix, suffix = split_emitted(c_text)
    out: list[str] = []
    inside = False
    done = False
    for line in suffix.splitlines(keepends=True):
        out.append(line)
        if not inside and re.search(rf"\b{re.escape(name)}\s*\([^;]*\)\s*\{{", line):
            inside = True
            continue
        if inside and not done and "boofhead_enter(" in line:
            indent = line[:len(line) - len(line.lstrip())]
            out.append(f"{indent}{injected}\n")
            done = True
    if not done:
        raise Failure(f"cannot inject a line into {name}")
    return prefix + "".join(out)


def coverage_negative_tests(emitted: dict[str, str], lines: list[str]) -> bool:
    """A mutated emitted-C snippet with an unclassified construct must fail."""
    ok = True
    cases = [
        ("unclassified-goto", "goto boofhead_bail;", "unclassified"),
        ("raw-c-arithmetic", "u64 t99 = t0 + t1;", "scalar-raw-expr"),
    ]
    for name, injected, expected in cases:
        mutated = inject_after_enter(emitted["overflow"], "boofhead_main", injected)
        idents = [ident for ident, _ in classify_emitted(mutated, "overflow")]
        if expected in idents:
            lines.append(f"coverage negative {name}: REJECT ({expected})")
        else:
            ok = False
            lines.append(f"coverage negative {name}: ACCEPTED (coverage did not fail)")
    return ok


def run_coverage(record: bool) -> int:
    lines: list[str] = ["emitted-C coverage"]
    try:
        emitted: dict[str, str] = {}
        for key, program in PROGRAMS.items():
            c_text, digest, _ = compile_emitted(program)
            translate_program(key, c_text)
            emitted[key] = c_text
            lines.append(f"translated {key}: {program} sha256 {digest[:16]}")
        if record:
            write_coverage(collect_coverage(emitted), lines)
            print("\n".join(lines))
            return 0
        ok = check_coverage(emitted, lines)
        ok = coverage_negative_tests(emitted, lines) and ok
        lines.append(f"result: {'PASS' if ok else 'FAIL'}")
        print("\n".join(lines))
        return 0 if ok else 1
    except Failure as exc:
        lines.append(f"FAILED: {exc}")
        print("\n".join(lines))
        return 3 if isinstance(exc, TranslationError) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="run full gate")
    mode.add_argument("--record", action="store_true", help="run and write gates/LEAN.txt")
    mode.add_argument("--coverage", action="store_true",
                      help="classify emitted C against lean/coverage.txt")
    mode.add_argument("--record-coverage", action="store_true",
                      help="rewrite lean/coverage.txt from the current corpus")
    args = ap.parse_args()
    if args.coverage or args.record_coverage:
        return run_coverage(args.record_coverage)
    do_record = args.record
    lines: list[str] = ["Lean verification gate"]
    try:
        tool = tool_version()
        core_ok, _ = check_core(tool, lines)
        if not core_ok:
            print("\n".join(lines))
            return 1
        gen_ok, artifacts, emitted, _ = check_generated(tool, lines)
        if not gen_ok:
            print("\n".join(lines))
            return 1
        lines.append("generated theorems: " + ", ".join(GENERATED_THEOREMS))
        core_mut_ok = run_core_mutations(lines)
        emitted_mut_ok, emitted_count = run_emitted_mutations(lines, emitted)
        total_mut = len(CORE_MUTATIONS) + emitted_count
        ok = core_mut_ok and emitted_mut_ok
        lines.append(f"negative mutations: {total_mut} cases, "
                     f"{'all rejected' if ok else 'some accepted'}")
        lines.append(f"result: {'PASS' if ok else 'FAIL'}")
        text = "\n".join(lines) + "\n"
        print(text, end="")
        if do_record and ok:
            GATE.write_text(text, encoding="utf-8")
            print(f"recorded: {GATE.relative_to(ROOT)}")
        return 0 if ok else 1
    except Failure as exc:
        lines.append(f"FAILED: {exc}")
        print("\n".join(lines))
        return 3 if isinstance(exc, TranslationError) or "cannot run" in str(exc) else 1


if __name__ == "__main__":
    sys.exit(main())
