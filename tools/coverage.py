#!/usr/bin/env python3
"""Cairn-0 construct coverage for the conformance corpus.

Every case is parsed with the stable front end (`compiler/cairn/parser.py`) and the
syntax tree is walked. Nothing here reads source text with patterns. Recorded
artefacts are read as data: `expect.jsonl` supplies diagnostic codes, `build_flags`
supplies the host-flag rejection, and `exit` supplies the recorded exit code.

The checker and codegen are not imported, so the report does not depend on compiler
core work. Traps are the one derived fact: a trap code counts only when a case's
recorded exit is 101, and the code is the first matching trigger in `TRAP_TRIGGERS`.

A construct is covered when at least one case contains it. `--check` exits 1 when a
required construct has no case. The default exits 0 so the report can be recorded
before the gaps are filled. `gates/coverage.txt` is that record.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CORPUS = ROOT / "corpus"
DEFAULT_OUT = ROOT / "gates" / "coverage.txt"

sys.path.insert(0, str(ROOT / "compiler"))

from cairn import ast  # noqa: E402
from cairn.diag import Diagnostics  # noqa: E402
from cairn.parser import parse_file  # noqa: E402


# ------------------------------------------------------------------ constructs


@dataclass(frozen=True)
class Construct:
    group: str
    key: str
    label: str
    required: bool = True
    note: str = ""


STATEMENTS = (
    ("stmt.let", "let binding"),
    ("stmt.set", "set assignment"),
    ("stmt.if", "if"),
    ("stmt.if_else", "if with an else block"),
    ("stmt.else_if", "else if chain"),
    ("stmt.while", "while"),
    ("stmt.for_range", "for over a range"),
    ("stmt.for_place", "for over a place"),
    ("stmt.match", "match"),
    ("stmt.match_enum", "match on an enum, Opt, or Res"),
    ("stmt.match_scalar", "match on a bool or integer"),
    ("stmt.region", "region block"),
    ("stmt.ret", "ret"),
    ("stmt.ret_unit", "ret of unit"),
    ("stmt.break", "break"),
    ("stmt.cont", "cont"),
    ("stmt.call", "call statement"),
)

EXPRESSIONS = (
    ("expr.int_lit", "integer literal"),
    ("expr.str_lit", "string literal"),
    ("expr.byte_lit", "byte literal"),
    ("expr.bool_lit", "bool literal"),
    ("expr.unit_lit", "unit literal"),
    ("expr.name", "name"),
    ("expr.paren", "parenthesised expression"),
    ("expr.field", "field access"),
    ("expr.len_field", "intrinsic len field"),
    ("expr.cap_field", "intrinsic cap field"),
    ("expr.index", "index"),
    ("expr.call", "call"),
    ("expr.call_qualified", "module qualified call"),
    ("expr.call_indirect", "call through a function value"),
    ("expr.fn_value", "function name used as a value"),
    ("expr.struct_lit", "struct literal"),
    ("expr.struct_lit_named", "struct literal with named fields"),
    ("expr.struct_lit_shorthand", "struct literal shorthand"),
    ("expr.struct_lit_empty", "empty struct literal"),
    ("expr.variant_lit", "variant constructor"),
    ("expr.opt_ctor", "Opt constructor"),
    ("expr.res_ctor", "Res constructor"),
    ("expr.array_lit", "array literal"),
    ("expr.array_repeat", "array repeat literal"),
    ("expr.add_wrap", "wrapping add +%"),
    ("expr.sub_wrap", "wrapping subtract -%"),
    ("expr.mul_wrap", "wrapping multiply *%"),
)

PRECEDENCE = (
    ("prec.postfix", "level 1, call, field, and index"),
    ("prec.unary", "level 2, unary - and ~"),
    ("prec.cast", "level 3, as"),
    ("prec.mul", "level 4, * / % *%"),
    ("prec.add", "level 5, + - +% -%"),
    ("prec.shift", "level 6, << >>"),
    ("prec.bitand", "level 7, &"),
    ("prec.bitxor", "level 8, ^"),
    ("prec.bitor", "level 9, |"),
    ("prec.cmp", "level 10, comparisons"),
    ("prec.not", "level 11, not"),
    ("prec.and", "level 12, and"),
    ("prec.or", "level 13, or"),
)

TYPES = (
    ("type.i8", "i8"),
    ("type.i16", "i16"),
    ("type.i32", "i32"),
    ("type.i64", "i64"),
    ("type.u8", "u8"),
    ("type.u16", "u16"),
    ("type.u32", "u32"),
    ("type.u64", "u64"),
    ("type.bool", "bool"),
    ("type.unit", "unit"),
    ("type.str", "str"),
    ("type.vec", "Vec"),
    ("type.buf", "Buf"),
    ("type.map", "Map"),
    ("type.opt", "Opt"),
    ("type.res", "Res"),
    ("type.array", "array [T; N]"),
    ("type.slice", "slice []T"),
    ("type.fn_ptr", "function pointer type"),
    ("type.struct", "named struct type"),
    ("type.enum", "named enum type"),
    ("type.file", "File"),
    ("type.openmode", "OpenMode"),
    ("type.ioerr", "IoErr"),
    ("type.oserr", "OsErr"),
    ("type.parseerr", "ParseErr"),
)

DECLARATIONS = (
    ("decl.use", "use item"),
    ("decl.use_nested", "use item with a nested path"),
    ("decl.const", "const item"),
    ("decl.struct", "struct item"),
    ("decl.struct_empty", "struct with no fields"),
    ("decl.enum", "enum item"),
    ("decl.enum_variant_unit", "enum variant with no payload"),
    ("decl.enum_variant_payload", "enum variant with a payload"),
    ("decl.fn", "function item"),
    ("param.plain", "plain parameter"),
    ("param.mut", "mut parameter"),
    ("param.view", "view parameter"),
    ("param.slice", "slice parameter []T"),
    ("param.view_slice", "view slice parameter view []T"),
)

BUILTINS: dict[str, tuple[str, ...]] = {
    "vec": (
        "init", "with_cap", "push", "pop", "clear", "insert", "remove", "take",
        "copy", "reserve",
    ),
    "map": ("init", "with_cap", "get", "set", "del", "has", "clear", "keys"),
    "buf": ("init", "push", "push_str", "push_u64", "push_i64", "clear", "str"),
    "str": (
        "eq", "cmp", "sub", "from_bytes", "find", "parse_i64", "parse_u64",
        "hash", "utf8_valid",
    ),
    "io": ("print", "eprint", "open", "close", "read_all", "write_all",
           "stdin_bytes"),
    "os": ("args", "env", "exit", "trap", "spawn"),
    "mem": ("swap", "copy", "fill", "eq_bytes"),
    "sort": ("by",),
    "test": ("assert", "eq_i64", "eq_u64", "eq_str", "eq_bytes", "fail"),
}

TRAPS = (
    ("trap.T0001", "index out of range"),
    ("trap.T0002", "integer overflow"),
    ("trap.T0003", "division by zero or overflow"),
    ("trap.T0004", "explicit trap"),
    ("trap.T0005", "stack exhausted"),
    ("trap.T0006", "shift amount too large"),
    ("trap.T0007", "float to integer out of range", False,
     "not reachable in Cairn-0, floats are B0001"),
)

DIAGNOSTICS = (
    ("diag.syntax", "E00xx syntax family"),
    ("diag.types", "E01xx types family"),
    ("diag.names", "E02xx names family"),
    ("diag.memory", "E03xx memory family"),
    ("diag.ownership", "E04xx ownership family"),
    ("diag.control", "E05xx control flow family"),
    ("diag.warning", "W000x warning family"),
    ("diag.bootstrap", "B0xxx Cairn-0 rejection family"),
    ("diag.B0001", "B0001 floats"),
    ("diag.B0002", "B0002 math, time, rand"),
    ("diag.B0003", "B0003 native, opt, and cache flags"),
    ("diag.B0004", "B0004 JSON diagnostics", False,
     "not emitted, the host implements JSON diagnostics"),
    ("diag.B0005", "B0005 sort.u64, sort.i64, sort.str"),
)

GROUPS = (
    ("statements", STATEMENTS),
    ("expressions", EXPRESSIONS),
    ("precedence", PRECEDENCE),
    ("types", TYPES),
    ("declarations", DECLARATIONS),
    ("builtins", tuple((f"builtin.{module}.{name}", f"{module}.{name}")
                       for module, names in BUILTINS.items() for name in names)),
    ("traps", TRAPS),
    ("diagnostics", DIAGNOSTICS),
)


def construct_table() -> list[Construct]:
    table: list[Construct] = []
    for group, rows in GROUPS:
        for row in rows:
            key, label = row[0], row[1]
            required = row[2] if len(row) > 2 else True
            note = row[3] if len(row) > 3 else ""
            table.append(Construct(group, key, label, required, note))
    return table


CONSTRUCTS = construct_table()


# --------------------------------------------------------------------- walking

INT_TYPES = frozenset({"i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64"})
PLAIN_TYPES = {"bool": "type.bool", "unit": "type.unit", "str": "type.str",
               "Buf": "type.buf", "Vec": "type.vec", "Map": "type.map",
               "Opt": "type.opt", "Res": "type.res"}
GENERIC_TYPES = {"Vec": "type.vec", "Map": "type.map", "Opt": "type.opt",
                 "Res": "type.res"}
RESERVED_TYPES = {"File": "type.file", "OpenMode": "type.openmode",
                  "IoErr": "type.ioerr", "OsErr": "type.oserr",
                  "ParseErr": "type.parseerr"}

PREC_BY_OP = {
    "*": "prec.mul", "/": "prec.mul", "%": "prec.mul", "*%": "prec.mul",
    "+": "prec.add", "-": "prec.add", "+%": "prec.add", "-%": "prec.add",
    "<<": "prec.shift", ">>": "prec.shift",
    "&": "prec.bitand", "^": "prec.bitxor", "|": "prec.bitor",
    "==": "prec.cmp", "!=": "prec.cmp", "<": "prec.cmp", "<=": "prec.cmp",
    ">": "prec.cmp", ">=": "prec.cmp",
    "and": "prec.and", "or": "prec.or",
}
WRAP_OPS = {"+%": "expr.add_wrap", "-%": "expr.sub_wrap", "*%": "expr.mul_wrap"}
OPT_CONSTRUCTORS = frozenset({"Some", "None"})
RES_CONSTRUCTORS = frozenset({"Ok", "Err"})

DIAG_FAMILIES = {"00": "diag.syntax", "01": "diag.types", "02": "diag.names",
                 "03": "diag.memory", "04": "diag.ownership",
                 "05": "diag.control"}
BOOTSTRAP_CODES = frozenset({"B0001", "B0002", "B0003", "B0004", "B0005"})

# First matching trigger names the trap a trapping case reached. Exit 101 is the
# evidence; the trigger order is what makes the attribution deterministic.
TRAP_TRIGGERS = (
    ("T0004", "explicit"),
    ("T0001", "index"),
    ("T0001", "str_sub"),
    ("T0003", "divrem"),
    ("T0006", "shift"),
    ("T0005", "recursion"),
    ("T0002", "checked"),
)


class Scan:
    """Collects construct features from one case, across its modules."""

    def __init__(self) -> None:
        self.features: set[str] = set()
        self.calls: list[tuple[str | None, str, str]] = []
        self.fn_values: set[str] = set()
        self.declared_fns: set[str] = set()
        self.struct_names: set[str] = set()
        self.enum_names: set[str] = set()
        self.type_names: set[str] = set()
        self.name_refs: set[str] = set()
        self.triggers: set[str] = set()
        self.current_fn = ""

    # Names first, so a type or call reference resolves regardless of file order.
    def collect_names(self, module: ast.Module) -> None:
        self.declared_fns.update(fn.name for fn in module.fns)
        self.struct_names.update(item.name for item in module.structs)
        self.enum_names.update(item.name for item in module.enums)

    def finish(self) -> None:
        for module, name, enclosing in self.calls:
            if module is None and name in self.fn_values:
                self.features.add("expr.call_indirect")
            if module is None and enclosing and name == enclosing:
                self.triggers.add("recursion")
            if module is not None:
                names = BUILTINS.get(module)
                if names is not None and name in names:
                    self.features.add(f"builtin.{module}.{name}")
        for name in self.name_refs & self.declared_fns:
            self.features.add("expr.fn_value")
        for name in self.type_names:
            if name in self.struct_names:
                self.features.add("type.struct")
            if name in self.enum_names:
                self.features.add("type.enum")

    # ------------------------------------------------------------- declarations

    def visit_module(self, module: ast.Module) -> None:
        for use in module.uses:
            self.features.add("decl.use")
            if len(use.path) > 1:
                self.features.add("decl.use_nested")
        for const in module.consts:
            self.features.add("decl.const")
            self.visit_type(const.type)
            self.visit_expr(const.value)
        for struct in module.structs:
            self.features.add("decl.struct")
            if not struct.fields:
                self.features.add("decl.struct_empty")
            for item in struct.fields:
                self.visit_type(item.type)
        for enum in module.enums:
            self.features.add("decl.enum")
            for variant in enum.variants:
                if variant.params:
                    self.features.add("decl.enum_variant_payload")
                else:
                    self.features.add("decl.enum_variant_unit")
                for param in variant.params:
                    self.visit_type(param)
        for fn in module.fns:
            self.visit_fn(fn)

    def visit_fn(self, fn: ast.Fn) -> None:
        self.features.add("decl.fn")
        for param in fn.params:
            self.visit_param(param)
        self.visit_type(fn.ret)
        self.current_fn = fn.name
        self.visit_block(fn.body)
        self.current_fn = ""

    def visit_param(self, param: ast.Param) -> None:
        is_slice = isinstance(param.type, ast.SliceType)
        if param.mode == "mut":
            self.features.add("param.mut")
        elif param.mode == "view":
            self.features.add("param.view")
            if is_slice:
                self.features.add("param.view_slice")
        else:
            self.features.add("param.plain")
            if is_slice:
                self.features.add("param.slice")
        if isinstance(param.type, ast.FnTypeNode):
            self.fn_values.add(param.name)
        self.visit_type(param.type)

    def visit_type(self, node: ast.TypeNode) -> None:
        if isinstance(node, ast.TypeName):
            name = node.name
            if name in INT_TYPES:
                self.features.add(f"type.{name}")
            elif name in PLAIN_TYPES:
                self.features.add(PLAIN_TYPES[name])
            elif name in RESERVED_TYPES:
                self.features.add(RESERVED_TYPES[name])
            else:
                self.type_names.add(name)
        elif isinstance(node, ast.GenericType):
            key = GENERIC_TYPES.get(node.name)
            if key is not None:
                self.features.add(key)
            for arg in node.args:
                self.visit_type(arg)
        elif isinstance(node, ast.SliceType):
            self.features.add("type.slice")
            self.visit_type(node.elem)
        elif isinstance(node, ast.ArrayType):
            self.features.add("type.array")
            self.visit_type(node.elem)
        elif isinstance(node, ast.FnTypeNode):
            self.features.add("type.fn_ptr")
            for param in node.params:
                self.visit_type(param)
            self.visit_type(node.ret)

    # --------------------------------------------------------------- statements

    def visit_block(self, block: ast.Block) -> None:
        for stmt in block.stmts:
            self.visit_stmt(stmt)

    def visit_stmt(self, stmt: ast.Stmt) -> None:
        if isinstance(stmt, ast.Block):
            self.visit_block(stmt)
        elif isinstance(stmt, ast.Let):
            self.features.add("stmt.let")
            self.visit_type(stmt.type)
            if isinstance(stmt.type, ast.FnTypeNode):
                self.fn_values.add(stmt.name)
            self.visit_expr(stmt.init)
        elif isinstance(stmt, ast.Set):
            self.features.add("stmt.set")
            self.visit_expr(stmt.place)
            self.visit_expr(stmt.value)
        elif isinstance(stmt, ast.If):
            self.features.add("stmt.if")
            self.visit_expr(stmt.cond)
            self.visit_block(stmt.then)
            if isinstance(stmt.els, ast.If):
                self.features.add("stmt.else_if")
                self.visit_stmt(stmt.els)
            elif isinstance(stmt.els, ast.Block):
                self.features.add("stmt.if_else")
                self.visit_block(stmt.els)
        elif isinstance(stmt, ast.While):
            self.features.add("stmt.while")
            self.visit_expr(stmt.cond)
            self.visit_block(stmt.body)
        elif isinstance(stmt, ast.For):
            src = stmt.src
            if isinstance(src, ast.ForRange):
                self.features.add("stmt.for_range")
                self.visit_expr(src.start)
                self.visit_expr(src.end)
            else:
                self.features.add("stmt.for_place")
                self.visit_expr(src.place)
            self.visit_block(stmt.body)
        elif isinstance(stmt, ast.Match):
            self.features.add("stmt.match")
            self.visit_expr(stmt.subject)
            for arm in stmt.arms:
                self.visit_pattern(arm.pattern)
                self.visit_block(arm.body)
        elif isinstance(stmt, ast.Ret):
            self.features.add("stmt.ret")
            if isinstance(stmt.value, ast.UnitLit):
                self.features.add("stmt.ret_unit")
            self.visit_expr(stmt.value)
        elif isinstance(stmt, ast.Break):
            self.features.add("stmt.break")
        elif isinstance(stmt, ast.Cont):
            self.features.add("stmt.cont")
        elif isinstance(stmt, ast.CallStmt):
            self.features.add("stmt.call")
            self.visit_expr(stmt.call)
        elif isinstance(stmt, ast.Region):
            self.features.add("stmt.region")
            self.visit_block(stmt.body)

    def visit_pattern(self, pattern: ast.Pattern) -> None:
        if isinstance(pattern, ast.PVariant):
            self.features.add("stmt.match_enum")
            for arg in pattern.args:
                self.visit_pattern(arg)
        elif isinstance(pattern, (ast.PBool, ast.PInt)):
            self.features.add("stmt.match_scalar")

    # -------------------------------------------------------------- expressions

    def visit_expr(self, expr: ast.Expr) -> None:
        if isinstance(expr, ast.IntLit):
            self.features.add("expr.int_lit")
        elif isinstance(expr, ast.StrLit):
            self.features.add("expr.str_lit")
        elif isinstance(expr, ast.ByteLit):
            self.features.add("expr.byte_lit")
        elif isinstance(expr, ast.BoolLit):
            self.features.add("expr.bool_lit")
        elif isinstance(expr, ast.UnitLit):
            self.features.add("expr.unit_lit")
        elif isinstance(expr, ast.Name):
            self.features.add("expr.name")
            self.name_refs.add(expr.name)
        elif isinstance(expr, ast.Field):
            self.features.add("expr.field")
            self.features.add("prec.postfix")
            if expr.name == "len":
                self.features.add("expr.len_field")
            elif expr.name == "cap":
                self.features.add("expr.cap_field")
            self.visit_expr(expr.base)
        elif isinstance(expr, ast.Index):
            self.features.add("expr.index")
            self.features.add("prec.postfix")
            self.triggers.add("index")
            self.visit_expr(expr.base)
            self.visit_expr(expr.index)
        elif isinstance(expr, ast.Call):
            self.features.add("expr.call")
            self.features.add("prec.postfix")
            if expr.module is not None:
                self.features.add("expr.call_qualified")
            self.calls.append((expr.module, expr.name, self.current_fn))
            if expr.module == "os" and expr.name == "trap":
                self.triggers.add("explicit")
            elif expr.module == "test" and expr.name == "fail":
                self.triggers.add("explicit")
            elif expr.module == "str" and expr.name == "sub":
                self.triggers.add("str_sub")
            for arg in expr.args:
                self.visit_expr(arg)
        elif isinstance(expr, ast.StructLit):
            self.features.add("expr.struct_lit")
            if not expr.fields:
                self.features.add("expr.struct_lit_empty")
            for init in expr.fields:
                if init.name is None:
                    self.features.add("expr.struct_lit_shorthand")
                else:
                    self.features.add("expr.struct_lit_named")
                self.visit_expr(init.value)
        elif isinstance(expr, ast.VariantLit):
            self.features.add("expr.variant_lit")
            if expr.name in OPT_CONSTRUCTORS:
                self.features.add("expr.opt_ctor")
            elif expr.name in RES_CONSTRUCTORS:
                self.features.add("expr.res_ctor")
            for arg in expr.args:
                self.visit_expr(arg)
        elif isinstance(expr, ast.ArrayLit):
            self.features.add("expr.array_lit")
            if expr.repeat is not None:
                self.features.add("expr.array_repeat")
                self.visit_expr(expr.repeat[0])
                self.visit_expr(expr.repeat[1])
            for elem in expr.elems:
                self.visit_expr(elem)
        elif isinstance(expr, ast.Unary):
            if expr.op == "not":
                self.features.add("prec.not")
            else:
                self.features.add("prec.unary")
            if expr.op == "-":
                self.triggers.add("checked")
            self.visit_expr(expr.operand)
        elif isinstance(expr, ast.Binary):
            self.visit_binary(expr.op)
            self.visit_expr(expr.left)
            self.visit_expr(expr.right)
        elif isinstance(expr, ast.Cast):
            self.features.add("prec.cast")
            self.visit_expr(expr.value)
            self.visit_type(expr.type)
        elif isinstance(expr, ast.Paren):
            self.features.add("expr.paren")
            self.visit_expr(expr.inner)

    def visit_binary(self, op: str) -> None:
        level = PREC_BY_OP.get(op)
        if level is not None:
            self.features.add(level)
        wrap = WRAP_OPS.get(op)
        if wrap is not None:
            self.features.add(wrap)
        if op in ("/", "%"):
            self.triggers.add("divrem")
        elif op in ("<<", ">>"):
            self.triggers.add("shift")
        elif op in ("+", "-", "*"):
            self.triggers.add("checked")


# ------------------------------------------------------------------- case data


@dataclass
class Case:
    name: str
    features: set[str]
    files: int
    syntax_errors: int
    rejection: bool
    exit_code: int
    problems: list[str] = field(default_factory=list)


def discover(corpus: Path) -> list[Path]:
    cases: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(corpus):
        dirnames.sort()
        if "main.crn" in filenames:
            dirnames[:] = []
            cases.append(Path(dirpath))
    return sorted(cases, key=lambda path: display_name(corpus, path))


def display_name(corpus: Path, case_dir: Path) -> str:
    return case_dir.relative_to(corpus).as_posix()


def source_files(case_dir: Path) -> list[Path]:
    files = [case_dir / "main.crn"]
    files.extend(sorted((case_dir / "lib").rglob("*.crn")))
    return files


def recorded_codes(case_dir: Path) -> tuple[set[str], bool, list[str]]:
    codes: set[str] = set()
    rejection = False
    problems: list[str] = []
    expect = case_dir / "expect.jsonl"
    if expect.exists():
        rejection = True
        for number, line in enumerate(expect.read_text(encoding="utf-8",
                                                       errors="replace").splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                problems.append(f"expect.jsonl line {number}: {exc}")
                continue
            code = obj.get("code") if isinstance(obj, dict) else None
            if isinstance(code, str) and code:
                codes.add(code)
            else:
                problems.append(f"expect.jsonl line {number}: no code")
        # A case whose recorded codes are all warnings still accepts, so it is not a
        # rejection. Only an error code makes the case one.
        if codes and all(code.startswith("W") for code in codes):
            rejection = False
    if (case_dir / "build_flags").exists():
        rejection = True
        codes.add("B0003")
    return codes, rejection, problems


def recorded_exit(case_dir: Path) -> int:
    exit_file = case_dir / "exit"
    if not exit_file.exists():
        return 0
    try:
        return int(exit_file.read_text(encoding="utf-8").strip())
    except ValueError:
        return 0


def diagnostic_features(code: str) -> set[str]:
    features: set[str] = set()
    if code.startswith("E") and len(code) >= 3:
        family = DIAG_FAMILIES.get(code[1:3])
        if family is not None:
            features.add(family)
    elif code.startswith("W"):
        features.add("diag.warning")
    elif code.startswith("B"):
        features.add("diag.bootstrap")
    if code in BOOTSTRAP_CODES:
        features.add(f"diag.{code}")
    return features


def analyse_case(corpus: Path, case_dir: Path) -> Case:
    name = display_name(corpus, case_dir)
    diags = Diagnostics()
    scan = Scan()
    modules: list[ast.Module] = []
    problem_lines: list[str] = []
    parse_errors = 0
    files = source_files(case_dir)
    for path in files:
        relative = path.relative_to(case_dir).as_posix()
        before = len(diags.items)
        try:
            module = parse_file(str(path), path.read_bytes(), diags)
        except Exception as exc:  # a hostile case must not kill the report
            problem_lines.append(f"{relative}: parser raised {type(exc).__name__}: {exc}")
            parse_errors += 1
            continue
        if any(item.is_error for item in diags.items[before:]):
            parse_errors += 1
        if module is None:
            problem_lines.append(f"{relative}: no module returned")
            continue
        scan.collect_names(module)
        modules.append(module)
    for module in modules:
        scan.visit_module(module)
    scan.finish()

    codes, rejection, code_problems = recorded_codes(case_dir)
    problem_lines.extend(code_problems)
    exit_code = recorded_exit(case_dir)
    for code in codes:
        scan.features.update(diagnostic_features(code))
    if exit_code == 101:
        for code, trigger in TRAP_TRIGGERS:
            if trigger in scan.triggers:
                scan.features.add(f"trap.{code}")
                break
    return Case(name, scan.features, len(files), parse_errors, rejection,
                exit_code, problem_lines)


# --------------------------------------------------------------------- report


@dataclass
class Entry:
    construct: Construct
    cases: list[str]
    accepting: int

    @property
    def count(self) -> int:
        return len(self.cases)


@dataclass
class Group:
    name: str
    entries: list[Entry]

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def covered(self) -> int:
        return sum(1 for entry in self.entries if entry.cases)

    @property
    def uncovered(self) -> int:
        return self.total - self.covered


@dataclass
class Report:
    corpus: str
    cases: list[Case]
    groups: list[Group]

    @property
    def entries(self) -> list[Entry]:
        return [entry for group in self.groups for entry in group.entries]

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def covered(self) -> int:
        return sum(1 for entry in self.entries if entry.cases)

    @property
    def uncovered(self) -> int:
        return self.total - self.covered

    @property
    def required(self) -> list[Entry]:
        return [entry for entry in self.entries if entry.construct.required]

    @property
    def gaps(self) -> list[Entry]:
        return [entry for entry in self.required if not entry.cases]

    @property
    def accepting(self) -> int:
        return sum(1 for case in self.cases if not case.rejection)

    @property
    def parse_errors(self) -> int:
        return sum(case.syntax_errors for case in self.cases)

    @property
    def problems(self) -> list[str]:
        return [f"{case.name}: {line}" for case in self.cases
                for line in case.problems]


def build_report(corpus: Path, cases: list[Path]) -> Report:
    scans = [analyse_case(corpus, case_dir) for case_dir in cases]
    members: dict[str, list[str]] = {}
    accepting: dict[str, int] = {}
    for scan in scans:
        for feature in scan.features:
            names = members.setdefault(feature, [])
            if not names or names[-1] != scan.name:
                names.append(scan.name)
            if not scan.rejection:
                accepting[feature] = accepting.get(feature, 0) + 1
    groups: list[Group] = []
    for name, _rows in GROUPS:
        entries: list[Entry] = []
        for construct in (item for item in CONSTRUCTS if item.group == name):
            names = sorted(members.get(construct.key, []))
            entries.append(Entry(construct, names, accepting.get(construct.key, 0)))
        groups.append(Group(name, entries))
    return Report(corpus_display(corpus), scans, groups)


def corpus_display(corpus: Path) -> str:
    try:
        return corpus.relative_to(ROOT).as_posix()
    except ValueError:
        return corpus.as_posix()


def chunk(prefix: str, names: list[str], suffix: str, width: int = 100) -> list[str]:
    if not names:
        return [prefix + "-" + suffix]
    indent = " " * len(prefix)
    lines: list[str] = []
    line = prefix + names[0]
    for name in names[1:]:
        piece = ", " + name
        if len(line) + len(piece) > width:
            lines.append(line + ",")
            line = indent + name
        else:
            line += piece
    lines.append(line + suffix)
    return lines


def render_text(report: Report) -> str:
    width = max(len(entry.construct.key) for entry in report.entries)
    count_width = 3
    lines: list[str] = []
    lines.append("Cairn-0 construct coverage")
    lines.append(f"corpus: {report.corpus}")
    lines.append(
        f"cases: {len(report.cases)} ({report.accepting} accepting, "
        f"{len(report.cases) - report.accepting} rejection), "
        f"files parsed: {sum(case.files for case in report.cases)}, "
        f"files with front end errors: {report.parse_errors}"
    )
    problems = report.problems
    lines.append(f"parser and metadata problems: {len(problems)}")
    for problem in problems:
        lines.append(f"  {problem}")
    lines.append("")
    for group in report.groups:
        lines.append(
            f"group: {group.name}  {group.total} constructs, "
            f"{group.covered} covered, {group.uncovered} uncovered"
        )
        for entry in group.entries:
            count = f"{entry.count:>{count_width}}"
            prefix = f"  [{'x' if entry.cases else ' '}] {entry.construct.key:<{width}} {count}  "
            suffix = ""
            if entry.cases and entry.accepting == 0:
                suffix = "  reject-only"
            if not entry.construct.required:
                suffix += "  (not required)"
            lines.extend(chunk(prefix, entry.cases, suffix))
        lines.append("")
    lines.append(
        f"total: {report.total} constructs, {report.covered} covered, "
        f"{report.uncovered} uncovered"
    )
    lines.append(
        f"required: {len(report.required)} constructs, "
        f"{len(report.gaps)} uncovered"
    )
    gaps = report.gaps
    if gaps:
        lines.append("")
        lines.append(f"gaps: {len(gaps)} required constructs with no case")
        for entry in gaps:
            lines.append(
                f"  {entry.construct.key:<{width}}  {entry.construct.group}  "
                f"{entry.construct.label}"
            )
    else:
        lines.append("gaps: none")
    return "\n".join(lines) + "\n"


def render_json(report: Report) -> str:
    obj = {
        "corpus": report.corpus,
        "cases": {
            "total": len(report.cases),
            "accepting": report.accepting,
            "rejection": len(report.cases) - report.accepting,
            "files": sum(case.files for case in report.cases),
            "syntax_errors": report.parse_errors,
            "problems": report.problems,
        },
        "groups": [
            {
                "name": group.name,
                "total": group.total,
                "covered": group.covered,
                "uncovered": group.uncovered,
                "constructs": [
                    {
                        "key": entry.construct.key,
                        "label": entry.construct.label,
                        "required": entry.construct.required,
                        "note": entry.construct.note,
                        "cases": entry.cases,
                        "count": entry.count,
                        "accepting": entry.accepting,
                    }
                    for entry in group.entries
                ],
            }
            for group in report.groups
        ],
        "totals": {
            "constructs": report.total,
            "covered": report.covered,
            "uncovered": report.uncovered,
            "required": len(report.required),
            "required_uncovered": len(report.gaps),
            "gaps": [entry.construct.key for entry in report.gaps],
        },
    }
    return json.dumps(obj, indent=2) + "\n"


# ------------------------------------------------------------------------- cli


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Report Cairn-0 construct coverage of the corpus."
    )
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS), metavar="PATH",
                        help="corpus root, default ./corpus")
    parser.add_argument("--out", default=str(DEFAULT_OUT), metavar="PATH",
                        help="report path, default ./gates/coverage.txt")
    parser.add_argument("--json", action="store_true",
                        help="print the report as JSON instead of text")
    parser.add_argument("--check", action="store_true",
                        help="exit 1 when a required construct has no case")
    opts = parser.parse_args(argv)

    corpus = Path(opts.corpus).resolve()
    if not corpus.is_dir():
        print(f"coverage: no such corpus directory {corpus}", file=sys.stderr)
        return 2
    cases = discover(corpus)
    if not cases:
        print(f"coverage: no cases under {corpus}", file=sys.stderr)
        return 2

    report = build_report(corpus, cases)
    text = render_text(report)
    out = Path(opts.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")

    if opts.json:
        sys.stdout.write(render_json(report))
    else:
        sys.stdout.write(text)
    if opts.check and report.gaps:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
