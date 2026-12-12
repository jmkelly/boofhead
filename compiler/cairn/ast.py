"""Syntax tree for Cairn. Parser output and the only input to the checker.

The tree keeps the source text of literals and spans on every node. The formatter
needs both; the checker uses spans for diagnostics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Union

from .diag import Span


# ---------------------------------------------------------------- types (syntax)


@dataclass
class TypeNode:
    span: Span


@dataclass
class TypeName(TypeNode):
    name: str


@dataclass
class GenericType(TypeNode):
    name: str
    args: list[TypeNode]


@dataclass
class SliceType(TypeNode):
    elem: TypeNode


@dataclass
class ArrayType(TypeNode):
    elem: TypeNode
    length: int | str  # literal value or a constant name


@dataclass
class FnTypeNode(TypeNode):
    params: list[TypeNode]
    ret: TypeNode


# ------------------------------------------------------------------ expressions


@dataclass
class Expr:
    span: Span


@dataclass
class IntLit(Expr):
    text: str
    value: int


@dataclass
class FloatLit(Expr):
    text: str
    value: float


@dataclass
class StrLit(Expr):
    text: str
    value: bytes


@dataclass
class ByteLit(Expr):
    value: int


@dataclass
class BoolLit(Expr):
    value: bool


@dataclass
class UnitLit(Expr):
    pass


@dataclass
class Name(Expr):
    name: str


@dataclass
class Field(Expr):
    base: Expr
    name: str


@dataclass
class Index(Expr):
    base: Expr
    index: Expr


@dataclass
class Arg:
    expr: Expr
    span: Span


@dataclass
class Call(Expr):
    module: str | None
    name: str
    args: list[Expr]


@dataclass
class FieldInit:
    name: str | None  # None is the shorthand `Point { x, y }`
    value: Expr
    span: Span


@dataclass
class StructLit(Expr):
    name: str
    fields: list[FieldInit]


@dataclass
class VariantLit(Expr):
    name: str
    args: list[Expr]


@dataclass
class ArrayLit(Expr):
    elems: list[Expr]
    # `[value; count]` is stored as (value, count); elems is empty.
    repeat: tuple[Expr, Expr] | None = None


@dataclass
class Unary(Expr):
    op: str
    operand: Expr


@dataclass
class Binary(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass
class Cast(Expr):
    value: Expr
    type: TypeNode


@dataclass
class Paren(Expr):
    inner: Expr


# -------------------------------------------------------------------- patterns


@dataclass
class Pattern:
    span: Span


@dataclass
class PWild(Pattern):
    pass


@dataclass
class PInt(Pattern):
    value: int


@dataclass
class PStr(Pattern):
    value: bytes


@dataclass
class PBool(Pattern):
    value: bool


@dataclass
class PBind(Pattern):
    name: str


@dataclass
class PVariant(Pattern):
    name: str
    args: list[Pattern]


# ------------------------------------------------------------------ statements


@dataclass
class Stmt:
    span: Span


@dataclass
class Block(Stmt):
    stmts: list[Stmt]


@dataclass
class Let(Stmt):
    name: str
    type: TypeNode
    init: Expr


@dataclass
class Set(Stmt):
    place: Expr  # Name, Field, or Index
    value: Expr


@dataclass
class If(Stmt):
    cond: Expr
    then: Block
    els: Block | "If" | None


@dataclass
class While(Stmt):
    cond: Expr
    body: Block


@dataclass
class ForRange(Expr):
    start: Expr
    end: Expr


@dataclass
class ForIter(Expr):
    place: Expr


@dataclass
class For(Stmt):
    name: str
    src: Expr  # ForRange or ForIter
    body: Block


@dataclass
class Arm:
    pattern: Pattern
    body: Block
    span: Span


@dataclass
class Match(Stmt):
    subject: Expr
    arms: list[Arm]


@dataclass
class Ret(Stmt):
    value: Expr


@dataclass
class Break(Stmt):
    pass


@dataclass
class Cont(Stmt):
    pass


@dataclass
class CallStmt(Stmt):
    call: Call


@dataclass
class Region(Stmt):
    body: Block


# ---------------------------------------------------------------- declarations


@dataclass
class Use:
    path: list[str]
    span: Span

    @property
    def leaf(self) -> str:
        return self.path[-1]


@dataclass
class Const:
    name: str
    type: TypeNode
    value: Expr
    span: Span


@dataclass
class FieldDecl:
    name: str
    type: TypeNode
    span: Span


@dataclass
class Struct:
    name: str
    fields: list[FieldDecl]
    span: Span


@dataclass
class Variant:
    name: str
    params: list[TypeNode]
    span: Span


@dataclass
class Enum:
    name: str
    variants: list[Variant]
    span: Span


@dataclass
class Param:
    name: str
    mode: str | None  # None, "view", or "mut"
    type: TypeNode
    span: Span


@dataclass
class Fn:
    name: str
    params: list[Param]
    ret: TypeNode
    body: Block
    span: Span


@dataclass
class Comment:
    text: str
    span: Span
    own_line: bool


@dataclass
class Module:
    path: str  # display path
    name: str  # file stem
    uses: list[Use] = field(default_factory=list)
    consts: list[Const] = field(default_factory=list)
    structs: list[Struct] = field(default_factory=list)
    enums: list[Enum] = field(default_factory=list)
    fns: list[Fn] = field(default_factory=list)
    comments: list[Comment] = field(default_factory=list)
    span: Span | None = None


def as_place(expr: Expr) -> Expr | None:
    """Return the expression if it is a place, else None."""
    if isinstance(expr, (Name, Field, Index)):
        return expr
    if isinstance(expr, Paren):
        return as_place(expr.inner)
    return None


def place_root(expr: Expr) -> str | None:
    if isinstance(expr, Name):
        return expr.name
    if isinstance(expr, (Field, Index)):
        return place_root(expr.base)
    if isinstance(expr, Paren):
        return place_root(expr.inner)
    return None
