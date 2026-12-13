"""Canonical formatter for Cairn (SPEC.md Section 14, CONTRACT.md)."""

from __future__ import annotations

from . import ast
from .diag import Source

_PREC = {
    "*": 4,
    "/": 4,
    "%": 4,
    "*%": 4,
    "+": 5,
    "-": 5,
    "+%": 5,
    "-%": 5,
    "<<": 6,
    ">>": 6,
    "&": 7,
    "^": 8,
    "|": 9,
    "==": 10,
    "!=": 10,
    "<": 10,
    "<=": 10,
    ">": 10,
    ">=": 10,
    "and": 12,
    "or": 13,
}
_CMP = frozenset({"==", "!=", "<", "<=", ">", ">="})


def _prec(expr: ast.Expr) -> int:
    if isinstance(expr, ast.Paren):
        return 0
    if isinstance(expr, ast.Unary):
        return 11 if expr.op == "not" else 2
    if isinstance(expr, ast.Cast):
        return 3
    if isinstance(expr, ast.Binary):
        return _PREC.get(expr.op, 10)
    return 1


def _quote_bytes(value: bytes) -> str:
    out: list[str] = ['"']
    text = value.decode("utf-8", errors="surrogateescape")
    for ch in text:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\0":
            out.append("\\0")
        elif 0x20 <= code < 0x7F:
            out.append(ch)
        elif 0xDC80 <= code <= 0xDCFF:
            out.append(f"\\x{code - 0xDC00:02x}")
        else:
            out.append(f"\\u{{{code:x}}}")
    out.append('"')
    return "".join(out)


def _quote_byte(value: int) -> str:
    if value == 0x27:
        return "b'\\''"
    if value == 0x5C:
        return "b'\\\\'"
    if value == 0x0A:
        return "b'\\n'"
    if value == 0x0D:
        return "b'\\r'"
    if value == 0x09:
        return "b'\\t'"
    if value == 0x00:
        return "b'\\0'"
    if 0x20 <= value < 0x7F:
        return f"b'{chr(value)}'"
    return f"b'\\x{value:02x}'"


class _Formatter:
    def __init__(self, module: ast.Module, source: Source) -> None:
        self.module = module
        self.source = source
        self.comments = sorted(module.comments, key=lambda c: c.span.start)
        self.index = 0
        self.lines: list[str] = []

    # ------------------------------------------------------------------ output

    def line(self, indent: int, text: str) -> None:
        self.lines.append("  " * indent + text)

    def flush(self, offset: int, indent: int, blank: bool = False) -> None:
        while (
            self.index < len(self.comments)
            and self.comments[self.index].span.start < offset
            and not self.comments[self.index].own_line
        ):
            comment = self.comments[self.index]
            self.index += 1
            if self.lines and self.lines[-1] != "":
                self.lines[-1] += " " + comment.text
            else:
                self.line(indent, comment.text)
        if blank and self.lines and self.lines[-1] != "":
            self.lines.append("")
        while (
            self.index < len(self.comments)
            and self.comments[self.index].span.start < offset
        ):
            comment = self.comments[self.index]
            self.index += 1
            self.line(indent, comment.text)

    def flush_all(self) -> None:
        self.flush(1 << 62, 0)

    # ------------------------------------------------------------------- types

    def type(self, node: ast.TypeNode) -> str:
        if isinstance(node, ast.TypeName):
            return node.name
        if isinstance(node, ast.GenericType):
            return f"{node.name}[{', '.join(self.type(a) for a in node.args)}]"
        if isinstance(node, ast.SliceType):
            return "[]" + self.type(node.elem)
        if isinstance(node, ast.ArrayType):
            return f"[{self.type(node.elem)}; {node.length}]"
        if isinstance(node, ast.FnTypeNode):
            params = ", ".join(self.type(p) for p in node.params)
            return f"fn({params}) -> {self.type(node.ret)}"
        raise TypeError(f"unknown type node {node!r}")

    # ------------------------------------------------------------- expressions

    def child(self, expr: ast.Expr, parent: int, side: str) -> str:
        text = self.expr(expr)
        if isinstance(expr, ast.Paren):
            return text
        prec = _prec(expr)
        need = prec > parent
        if prec == parent:
            if side == "left":
                need = isinstance(expr, ast.Binary) and expr.op in _CMP
            elif side == "right":
                need = True
        if need:
            return "(" + text + ")"
        return text

    def expr(self, node: ast.Expr) -> str:
        text = self.expr_plain(node)
        mode = getattr(node, "arg_mode", None)
        if mode:
            return mode + " " + text
        return text

    def expr_plain(self, node: ast.Expr) -> str:
        if isinstance(node, ast.IntLit):
            return node.text
        if isinstance(node, ast.FloatLit):
            return node.text
        if isinstance(node, ast.StrLit):
            return node.text
        if isinstance(node, ast.ByteLit):
            return _quote_byte(node.value)
        if isinstance(node, ast.BoolLit):
            return "true" if node.value else "false"
        if isinstance(node, ast.UnitLit):
            return "()"
        if isinstance(node, ast.Name):
            return node.name
        if isinstance(node, ast.Field):
            return self.child(node.base, 1, "left") + "." + node.name
        if isinstance(node, ast.Index):
            return self.child(node.base, 1, "left") + "[" + self.expr(node.index) + "]"
        if isinstance(node, ast.Call):
            prefix = f"{node.module}." if node.module else ""
            args = ", ".join(self.expr(a) for a in node.args)
            return f"{prefix}{node.name}({args})"
        if isinstance(node, ast.StructLit):
            if not node.fields:
                return f"{node.name} {{ }}"
            fields = []
            for field in node.fields:
                if field.name is None:
                    fields.append(self.expr(field.value))
                else:
                    fields.append(f"{field.name}: {self.expr(field.value)}")
            return f"{node.name} {{ {', '.join(fields)} }}"
        if isinstance(node, ast.VariantLit):
            if not node.args:
                return node.name
            args = ", ".join(self.expr(a) for a in node.args)
            return f"{node.name}({args})"
        if isinstance(node, ast.ArrayLit):
            if node.repeat is not None:
                value, count = node.repeat
                return f"[{self.expr(value)}; {self.expr(count)}]"
            return "[" + ", ".join(self.expr(e) for e in node.elems) + "]"
        if isinstance(node, ast.Unary):
            if node.op == "not":
                return "not " + self.child(node.operand, 11, "operand")
            if node.op in ("mut", "view"):
                return node.op + " " + self.expr(node.operand)
            return node.op + self.child(node.operand, 2, "operand")
        if isinstance(node, ast.Binary):
            prec = _PREC.get(node.op, 10)
            left = self.child(node.left, prec, "left")
            right = self.child(node.right, prec, "right")
            return f"{left} {node.op} {right}"
        if isinstance(node, ast.Cast):
            return self.child(node.value, 3, "left") + " as " + self.type(node.type)
        if isinstance(node, ast.Paren):
            return "(" + self.expr(node.inner) + ")"
        raise TypeError(f"unknown expression node {node!r}")

    def cond(self, node: ast.Expr) -> str:
        text = self.expr(node)
        if isinstance(node, ast.StructLit):
            return "(" + text + ")"
        return text

    # --------------------------------------------------------------- patterns

    def pattern(self, node: ast.Pattern) -> str:
        if isinstance(node, ast.PWild):
            return "_"
        if isinstance(node, ast.PInt):
            return str(node.value)
        if isinstance(node, ast.PStr):
            return _quote_bytes(node.value)
        if isinstance(node, ast.PBool):
            return "true" if node.value else "false"
        if isinstance(node, ast.PBind):
            return node.name
        if isinstance(node, ast.PVariant):
            if not node.args:
                return node.name
            return f"{node.name}({', '.join(self.pattern(a) for a in node.args)})"
        raise TypeError(f"unknown pattern node {node!r}")

    # ------------------------------------------------------------- statements

    def block_body(self, block: ast.Block, indent: int) -> None:
        for stmt in block.stmts:
            self.flush(stmt.span.start, indent)
            self.stmt(stmt, indent)
        self.flush(block.span.end, indent)

    def simple_line(self, stmt: ast.Stmt) -> str | None:
        if isinstance(stmt, ast.Let):
            return (
                f"let {stmt.name}: {self.type(stmt.type)} = {self.expr(stmt.init)};"
            )
        if isinstance(stmt, ast.Set):
            return f"set {self.expr(stmt.place)} = {self.expr(stmt.value)};"
        if isinstance(stmt, ast.Ret):
            return f"ret {self.expr(stmt.value)};"
        if isinstance(stmt, ast.Break):
            return "break;"
        if isinstance(stmt, ast.Cont):
            return "cont;"
        if isinstance(stmt, ast.CallStmt):
            return f"call {self.expr(stmt.call)};"
        return None

    def stmt(self, stmt: ast.Stmt, indent: int) -> None:
        simple = self.simple_line(stmt)
        if simple is not None:
            self.line(indent, simple)
            return
        if isinstance(stmt, ast.If):
            self.if_stmt(stmt, indent, "if")
            return
        if isinstance(stmt, ast.While):
            self.line(indent, f"while {self.cond(stmt.cond)} {{")
            self.block_body(stmt.body, indent + 1)
            self.line(indent, "}")
            return
        if isinstance(stmt, ast.For):
            self.line(indent, f"for {stmt.name} in {self.for_src(stmt.src)} {{")
            self.block_body(stmt.body, indent + 1)
            self.line(indent, "}")
            return
        if isinstance(stmt, ast.Match):
            self.match_stmt(stmt, indent)
            return
        if isinstance(stmt, ast.Region):
            self.line(indent, "region {")
            self.block_body(stmt.body, indent + 1)
            self.line(indent, "}")
            return
        if isinstance(stmt, ast.Block):
            self.line(indent, "{")
            self.block_body(stmt, indent + 1)
            self.line(indent, "}")
            return
        raise TypeError(f"unknown statement node {stmt!r}")

    def if_stmt(self, node: ast.If, indent: int, lead: str) -> None:
        self.line(indent, f"{lead} {self.cond(node.cond)} {{")
        self.block_body(node.then, indent + 1)
        if node.els is None:
            self.line(indent, "}")
        elif isinstance(node.els, ast.If):
            self.if_stmt(node.els, indent, "} else if")
        else:
            self.line(indent, "} else {")
            self.block_body(node.els, indent + 1)
            self.line(indent, "}")

    def for_src(self, node: ast.Expr) -> str:
        if isinstance(node, ast.ForRange):
            return f"{self.expr(node.start)}..{self.expr(node.end)}"
        if isinstance(node, ast.ForIter):
            return self.expr(node.place)
        return self.expr(node)

    def inline_block(self, block: ast.Block) -> str | None:
        if not block.stmts:
            return None
        parts: list[str] = []
        for stmt in block.stmts:
            simple = self.simple_line(stmt)
            if simple is None:
                return None
            parts.append(simple)
        for comment in self.comments[self.index :]:
            if comment.span.start >= block.span.end:
                break
            if comment.span.start > block.span.start:
                return None
        return " ".join(parts)

    def match_stmt(self, node: ast.Match, indent: int) -> None:
        self.line(indent, f"match {self.expr(node.subject)} {{")
        for index, arm in enumerate(node.arms):
            self.flush(arm.span.start, indent + 1)
            comma = "," if index + 1 < len(node.arms) else ""
            pattern = self.pattern(arm.pattern)
            inline = self.inline_block(arm.body)
            if inline is not None:
                candidate = f"{pattern} => {{ {inline} }}{comma}"
                if len("  " * (indent + 1) + candidate) > 100:
                    inline = None
            if inline is not None:
                self.line(indent + 1, candidate)
            else:
                self.line(indent + 1, f"{pattern} => {{")
                self.block_body(arm.body, indent + 2)
                self.line(indent + 1, "}" + comma)
        self.flush(node.span.end, indent + 1)
        self.line(indent, "}")

    # -------------------------------------------------------------------- items

    def item(self, node: object) -> None:
        if isinstance(node, ast.Use):
            self.line(0, f"use {'.'.join(node.path)};")
        elif isinstance(node, ast.Const):
            self.line(
                0,
                f"const {node.name}: {self.type(node.type)} = {self.expr(node.value)};",
            )
        elif isinstance(node, ast.Struct):
            if not node.fields:
                self.line(0, f"struct {node.name} {{ }}")
                return
            self.line(0, f"struct {node.name} {{")
            for index, field in enumerate(node.fields):
                self.flush(field.span.start, 1)
                comma = "," if index + 1 < len(node.fields) else ""
                self.line(1, f"{field.name}: {self.type(field.type)}{comma}")
            self.flush(node.span.end, 1)
            self.line(0, "}")
        elif isinstance(node, ast.Enum):
            if not node.variants:
                self.line(0, f"enum {node.name} {{ }}")
                return
            self.line(0, f"enum {node.name} {{")
            for index, variant in enumerate(node.variants):
                self.flush(variant.span.start, 1)
                params = (
                    "(" + ", ".join(self.type(p) for p in variant.params) + ")"
                    if variant.params
                    else ""
                )
                comma = "," if index + 1 < len(node.variants) else ""
                self.line(1, f"{variant.name}{params}{comma}")
            self.flush(node.span.end, 1)
            self.line(0, "}")
        elif isinstance(node, ast.Fn):
            params = ", ".join(
                (
                    f"{p.name}: "
                    + (f"{p.mode} " if p.mode else "")
                    + self.type(p.type)
                )
                for p in node.params
            )
            self.line(0, f"fn {node.name}({params}) -> {self.type(node.ret)} {{")
            self.block_body(node.body, 1)
            self.line(0, "}")
        else:
            raise TypeError(f"unknown item node {node!r}")

    def run(self) -> str:
        items = sorted(
            [
                *self.module.uses,
                *self.module.consts,
                *self.module.structs,
                *self.module.enums,
                *self.module.fns,
            ],
            key=lambda item: item.span.start,
        )
        for index, item in enumerate(items):
            grouped = (
                index > 0
                and isinstance(item, ast.Use)
                and isinstance(items[index - 1], ast.Use)
            )
            self.flush(item.span.start, 0, blank=index > 0 and not grouped)
            self.item(item)
        self.flush_all()
        return "\n".join(self.lines) + "\n"


def format_module(module: ast.Module, source: Source) -> str:
    return _Formatter(module, source).run()
