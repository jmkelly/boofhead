"""Semantic types, layout, and copy-shape rules.

Types are structural and hashable. Named struct and enum types carry only their
name; the checker supplies a TypeContext to look up fields and variants.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class Type:
    pass


@dataclass(frozen=True)
class Prim(Type):
    name: str


@dataclass(frozen=True)
class Array(Type):
    elem: Type
    n: int


@dataclass(frozen=True)
class Slice(Type):
    elem: Type


@dataclass(frozen=True)
class FnPtr(Type):
    params: tuple[Type, ...]
    ret: Type


@dataclass(frozen=True)
class Struct(Type):
    name: str


@dataclass(frozen=True)
class Enum(Type):
    name: str


@dataclass(frozen=True)
class Vec(Type):
    elem: Type


@dataclass(frozen=True)
class Buf(Type):
    pass


@dataclass(frozen=True)
class Str(Type):
    pass


@dataclass(frozen=True)
class Map(Type):
    key: Type
    value: Type


@dataclass(frozen=True)
class Opt(Type):
    elem: Type


@dataclass(frozen=True)
class Res(Type):
    ok: Type
    err: Type


@dataclass(frozen=True)
class View(Type):
    inner: Type
    mutable: bool


I8 = Prim("i8")
I16 = Prim("i16")
I32 = Prim("i32")
I64 = Prim("i64")
U8 = Prim("u8")
U16 = Prim("u16")
U32 = Prim("u32")
U64 = Prim("u64")
F32 = Prim("f32")
F64 = Prim("f64")
BOOL = Prim("bool")
UNIT = Prim("unit")

PRIMS = {
    p.name: p
    for p in (I8, I16, I32, I64, U8, U16, U32, U64, F32, F64, BOOL, UNIT)
}

BUF = Buf()
STR = Str()

INT_WIDTH = {
    "i8": 8, "i16": 16, "i32": 32, "i64": 64,
    "u8": 8, "u16": 16, "u32": 32, "u64": 64,
}
INT_SIGNED = {"i8": True, "i16": True, "i32": True, "i64": True,
              "u8": False, "u16": False, "u32": False, "u64": False}
FLOATS = {"f32", "f64"}
SCALARS = set(PRIMS) - {"unit"}


class TypeContext(Protocol):
    def struct_fields(self, name: str) -> list[tuple[str, Type]]: ...

    def enum_variants(self, name: str) -> list[tuple[str, list[Type]]]: ...


def is_prim(t: Type, name: str | None = None) -> bool:
    return isinstance(t, Prim) and (name is None or t.name == name)


def is_integer(t: Type) -> bool:
    return isinstance(t, Prim) and t.name in INT_WIDTH


def is_float(t: Type) -> bool:
    return isinstance(t, Prim) and t.name in FLOATS


def is_numeric(t: Type) -> bool:
    return isinstance(t, Prim) and t.name in INT_WIDTH | FLOATS


def is_signed(t: Type) -> bool:
    return isinstance(t, Prim) and INT_SIGNED.get(t.name, False)


def int_bits(t: Type) -> int:
    return INT_WIDTH[t.name]  # type: ignore[union-attr]


def is_view_type(t: Type) -> bool:
    return isinstance(t, (View, Slice))


def is_storable(t: Type) -> bool:
    """False for values that may exist only for one statement."""
    return not is_view_type(t)


def copy_shaped(t: Type, ctx: TypeContext) -> bool:
    if isinstance(t, Prim):
        return True
    if isinstance(t, (FnPtr, Str)):
        return True
    if isinstance(t, Array):
        return copy_shaped(t.elem, ctx)
    if isinstance(t, Struct):
        return all(copy_shaped(f, ctx) for _, f in ctx.struct_fields(t.name))
    if isinstance(t, Enum):
        return all(
            copy_shaped(p, ctx)
            for _, params in ctx.enum_variants(t.name)
            for p in params
        )
    if isinstance(t, Opt):
        return copy_shaped(t.elem, ctx)
    if isinstance(t, Res):
        return copy_shaped(t.ok, ctx) and copy_shaped(t.err, ctx)
    return False


def contains_pointer(t: Type, ctx: TypeContext) -> bool:
    if isinstance(t, Prim):
        return False
    if isinstance(t, FnPtr):
        return False
    if isinstance(t, Str):
        return True
    if isinstance(t, Array):
        return contains_pointer(t.elem, ctx)
    if isinstance(t, Struct):
        return any(contains_pointer(f, ctx) for _, f in ctx.struct_fields(t.name))
    if isinstance(t, Enum):
        return any(
            contains_pointer(p, ctx)
            for _, params in ctx.enum_variants(t.name)
            for p in params
        )
    if isinstance(t, (Vec, Buf, Map, Slice, View)):
        return True
    if isinstance(t, Opt):
        return contains_pointer(t.elem, ctx)
    if isinstance(t, Res):
        return contains_pointer(t.ok, ctx) or contains_pointer(t.err, ctx)
    return True


def display(t: Type) -> str:
    if isinstance(t, Prim):
        return t.name
    if isinstance(t, Array):
        return f"[{display(t.elem)}; {t.n}]"
    if isinstance(t, Slice):
        return f"[]{display(t.elem)}"
    if isinstance(t, FnPtr):
        args = ", ".join(display(p) for p in t.params)
        return f"fn({args}) -> {display(t.ret)}"
    if isinstance(t, (Struct, Enum)):
        return t.name
    if isinstance(t, Vec):
        return f"Vec[{display(t.elem)}]"
    if isinstance(t, Buf):
        return "Buf"
    if isinstance(t, Str):
        return "str"
    if isinstance(t, Map):
        return f"Map[{display(t.key)}, {display(t.value)}]"
    if isinstance(t, Opt):
        return f"Opt[{display(t.elem)}]"
    if isinstance(t, Res):
        return f"Res[{display(t.ok)}, {display(t.err)}]"
    if isinstance(t, View):
        return f"{'mut' if t.mutable else 'view'} {display(t.inner)}"
    raise AssertionError(f"unhandled type {t!r}")


def align_up(value: int, align: int) -> int:
    return (value + align - 1) // align * align


def size_align(t: Type, ctx: TypeContext) -> tuple[int, int]:
    if isinstance(t, Prim):
        return {
            "i8": (1, 1), "u8": (1, 1), "bool": (1, 1), "unit": (0, 1),
            "i16": (2, 2), "u16": (2, 2),
            "i32": (4, 4), "u32": (4, 4), "f32": (4, 4),
            "i64": (8, 8), "u64": (8, 8), "f64": (8, 8),
        }[t.name]
    if isinstance(t, Array):
        size, align = size_align(t.elem, ctx)
        return size * t.n, align
    if isinstance(t, (Slice, Str)):
        return 16, 8
    if isinstance(t, (FnPtr, View)):
        return 8, 8
    if isinstance(t, (Vec, Buf)):
        return 32, 8
    if isinstance(t, Map):
        return 16, 8
    if isinstance(t, Struct):
        offset = 0
        align = 1
        for _, field in ctx.struct_fields(t.name):
            size, fa = size_align(field, ctx)
            align = max(align, fa)
            offset = align_up(offset, fa) + size
        return align_up(offset, align), align
    if isinstance(t, Enum):
        return _enum_size_align(ctx.enum_variants(t.name), ctx)
    if isinstance(t, Opt):
        return _enum_size_align([("None", []), ("Some", [t.elem])], ctx)
    if isinstance(t, Res):
        return _enum_size_align(
            [("Ok", [t.ok]), ("Err", [t.err])], ctx
        )
    raise AssertionError(f"unhandled type {t!r}")


def _enum_size_align(variants, ctx: TypeContext) -> tuple[int, int]:
    payload_size = 0
    payload_align = 1
    for _, params in variants:
        offset = 0
        for p in params:
            size, pa = size_align(p, ctx)
            payload_align = max(payload_align, pa)
            offset = align_up(offset, pa) + size
        payload_size = max(payload_size, align_up(offset, payload_align))
    offset = align_up(4, payload_align)
    align = max(4, payload_align)
    return align_up(offset + payload_size, align), align


class _OptCtx:
    def __init__(self, t: Opt, outer: TypeContext) -> None:
        self.t = t
        self.outer = outer

    def struct_fields(self, name: str) -> list[tuple[str, Type]]:
        return self.outer.struct_fields(name)

    def enum_variants(self, name: str) -> list[tuple[str, list[Type]]]:
        if name == "Opt":
            return [("None", []), ("Some", [self.t.elem])]
        return self.outer.enum_variants(name)


class _ResCtx:
    def __init__(self, t: Res, outer: TypeContext) -> None:
        self.t = t
        self.outer = outer

    def struct_fields(self, name: str) -> list[tuple[str, Type]]:
        return self.outer.struct_fields(name)

    def enum_variants(self, name: str) -> list[tuple[str, list[Type]]]:
        if name == "Res":
            return [("Ok", [self.t.ok]), ("Err", [self.t.err])]
        return self.outer.enum_variants(name)
