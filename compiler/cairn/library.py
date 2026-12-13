"""Builtin library signatures and resolution from argument and expected types.

The checker calls `resolve` with a shallow type hint for each argument (None when
the argument cannot be typed without its expected type, such as an integer
literal) and the expected type of the call. Resolution returns the parameter
types and modes, the result type, and the generic instantiation that codegen
needs. Nothing here looks at statements, so there is no inference across them.
"""

from __future__ import annotations

from dataclasses import dataclass

from .types import (
    BOOL,
    BUF,
    I32,
    I64,
    STR,
    U8,
    U64,
    UNIT,
    Array,
    Buf,
    Enum,
    FnPtr,
    Map,
    Opt,
    Prim,
    Res,
    Slice,
    Str,
    Struct,
    Type,
    Vec,
    display,
    is_float,
    is_integer,
)

FILE = Struct("File")
OPENMODE = Enum("OpenMode")
IOERR = Struct("IoErr")
OSERR = Struct("OsErr")
PARSEERR = Struct("ParseErr")
RNG = Struct("Rng")

BUILTIN_STRUCTS: dict[str, list[tuple[str, Type]]] = {
    "File": [],
    "IoErr": [("kind", I32)],
    "OsErr": [("kind", I32)],
    "ParseErr": [("kind", I32)],
    "Rng": [("state", U64), ("inc", U64)],
}

BUILTIN_ENUMS: dict[str, list[tuple[str, list[Type]]]] = {
    "OpenMode": [("Read", []), ("Write", [])],
}

# Type names the library reserves. A program cannot shadow them.
RESERVED_TYPES = frozenset(
    ["File", "OpenMode", "IoErr", "OsErr", "ParseErr", "Rng"]
)

# The builtin container types are not user definable (SPEC 4.3).
BUILTIN_CONTAINERS = frozenset(["Vec", "Buf", "str", "Map", "Opt", "Res"])

MODULES = frozenset(
    ["vec", "map", "buf", "str", "io", "os", "mem", "sort", "test"]
)

EXCLUDED_MODULES = {"math": "B0002", "time": "B0002", "rand": "B0002"}

FLOAT_BUILTINS = frozenset(["buf.push_f64", "str.parse_f64"])

SORT_FIXED = frozenset(["sort.u64", "sort.i64", "sort.str"])

# Builtins whose mut argument is grown, which allocates in the current region.
# They keep the equal depth rule; the rest use a precise store check.
ALLOCATING_MUT = frozenset(
    [
        "vec.push",
        "vec.insert",
        "vec.copy",
        "vec.reserve",
        "map.set",
        "buf.push",
        "buf.push_str",
        "buf.push_u64",
        "buf.push_i64",
        "buf.push_f64",
    ]
)


class BuiltinError(Exception):
    """A diagnostic raised by resolution. The checker reports it at the call."""

    def __init__(self, code: str, message: str, index: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.index = index


@dataclass(frozen=True)
class Param:
    type: Type
    mode: str = ""  # "", "mut", "view"


@dataclass(frozen=True)
class Signature:
    params: tuple[Param, ...]
    ret: Type
    inst: tuple[Type, ...] = ()
    # Set when the call copies values of this type; affine types are rejected.
    copies: Type | None = None


def is_builtin_module(name: str) -> bool:
    return name in MODULES


def excluded_module(name: str) -> str | None:
    return EXCLUDED_MODULES.get(name)


def _fail(message: str, code: str = "E0101") -> None:
    raise BuiltinError(code, message)


def _arity(args: list[Type | None], want: int) -> None:
    if len(args) != want:
        _fail(f"expected {want} argument{'s' if want != 1 else ''}, got {len(args)}")


def _first(args: list[Type | None], expected: Type | None, kind: type) -> Type | None:
    for t in list(args) + [expected]:
        if isinstance(t, kind):
            return t
    return None


def _elem_of(args: list[Type | None], expected: Type | None) -> Type:
    vec = _first(args, expected, Vec)
    if vec is None:
        _fail("cannot infer the element type")
    return vec.elem


def _map_of(args: list[Type | None], expected: Type | None) -> Map:
    found = _first(args, expected, Map)
    if found is None:
        opt = _first([expected] + args, None, Opt)
        if opt is not None:
            key = next((t for t in args if t is not None and not isinstance(t, (Vec, Map))), None)
            if key is not None:
                return Map(key, opt.elem)
        _fail("cannot infer the map type")
    return found


def _int_like(t: Type | None) -> bool:
    return is_integer(t) if isinstance(t, Type) else False


def _int_or(t: Type | None, fallback: Type) -> Type:
    return t if _int_like(t) else fallback


def _str_res(err: Struct, value: Type) -> Type:
    return Res(value, err)


def resolve(
    module: str, name: str, args: list[Type | None], expected: Type | None
) -> Signature | None:
    """Return the signature for `module.name`, or None when it does not exist."""
    key = f"{module}.{name}"
    if key in FLOAT_BUILTINS:
        _fail(f"`{key}` is float only, which is not in Cairn-0", "B0001")
    if key in SORT_FIXED:
        _fail(f"`{key}` needs a shared element order, not in Cairn-0", "B0005")

    # ---------------------------------------------------------------- vec
    if module == "vec":
        if name == "init":
            _arity(args, 0)
            t = _elem_of([], expected)
            return Signature((), Vec(t), (Vec(t),))
        if name == "with_cap":
            _arity(args, 1)
            t = _elem_of([], expected)
            return Signature((Param(U64),), Vec(t), (Vec(t),))
        if name == "push":
            _arity(args, 2)
            t = _elem_of(args[:1], expected)
            return Signature((Param(Vec(t), "mut"), Param(t)), UNIT, (Vec(t),))
        if name == "pop":
            _arity(args, 1)
            t = _elem_of(args, expected)
            return Signature((Param(Vec(t), "mut"),), Opt(t), (Vec(t),))
        if name == "clear":
            _arity(args, 1)
            t = _elem_of(args, expected)
            return Signature((Param(Vec(t), "mut"),), UNIT, (Vec(t),))
        if name == "insert":
            _arity(args, 3)
            t = _elem_of(args[:1], expected)
            return Signature(
                (Param(Vec(t), "mut"), Param(U64), Param(t)), UNIT, (Vec(t),)
            )
        if name == "remove":
            _arity(args, 2)
            t = _elem_of(args[:1], expected)
            return Signature((Param(Vec(t), "mut"), Param(U64)), t, (Vec(t),))
        if name == "take":
            _arity(args, 2)
            t = _elem_of(args[:1], expected)
            return Signature((Param(Vec(t), "mut"), Param(U64)), Opt(t), (Vec(t),))
        if name == "copy":
            _arity(args, 2)
            t = _elem_of(args[:1], expected)
            return Signature(
                (Param(Vec(t), "mut"), Param(Vec(t), "view")),
                UNIT,
                (Vec(t),),
                copies=t,
            )
        if name == "reserve":
            _arity(args, 2)
            t = _elem_of(args[:1], expected)
            return Signature((Param(Vec(t), "mut"), Param(U64)), UNIT, (Vec(t),))
        return None

    # ---------------------------------------------------------------- map
    if module == "map":
        if name == "init":
            _arity(args, 0)
            m = _map_of([], expected)
            return Signature((), m, (m,))
        if name == "with_cap":
            _arity(args, 1)
            m = _map_of([], expected)
            return Signature((Param(U64),), m, (m,))
        arity = {"get": 2, "set": 3, "del": 2, "has": 2, "keys": 1, "clear": 1}
        if name in arity:
            _arity(args, arity[name])
            m = _map_of(args[:1], expected)
            if name == "get":
                return Signature(
                    (Param(m, "view"), Param(m.key)),
                    Opt(m.value),
                    (m,),
                    copies=m.value,
                )
            if name == "set":
                return Signature(
                    (Param(m, "mut"), Param(m.key), Param(m.value)), UNIT, (m,)
                )
            if name == "del":
                return Signature(
                    (Param(m, "mut"), Param(m.key)), Opt(m.value), (m,)
                )
            if name == "has":
                return Signature((Param(m, "view"), Param(m.key)), BOOL, (m,))
            if name == "clear":
                return Signature((Param(m, "mut"),), UNIT, (m,))
            if name == "keys":
                return Signature((Param(m, "view"),), Vec(m.key), (m,))
        return None

    # ---------------------------------------------------------------- buf
    if module == "buf":
        if name == "init":
            _arity(args, 0)
            return Signature((), BUF)
        if name in ("push", "push_str", "push_u64", "push_i64", "push_f64"):
            _arity(args, 2)
            arg = {"push": U8, "push_str": STR, "push_u64": U64, "push_i64": I64,
                   "push_f64": Prim("f64")}[name]
            return Signature((Param(BUF, "mut"), Param(arg)), UNIT)
        if name == "clear":
            _arity(args, 1)
            return Signature((Param(BUF, "mut"),), UNIT)
        if name == "str":
            _arity(args, 1)
            return Signature((Param(BUF, "view"),), STR)
        return None

    # ---------------------------------------------------------------- str
    if module == "str":
        fixed: dict[str, Signature] = {
            "eq": Signature((Param(STR), Param(STR)), BOOL),
            "cmp": Signature((Param(STR), Param(STR)), I32),
            "sub": Signature((Param(STR), Param(U64), Param(U64)), STR),
            "from_bytes": Signature((Param(Slice(U8), "view"),), STR),
            "find": Signature((Param(STR), Param(STR)), Opt(U64)),
            "parse_i64": Signature((Param(STR),), _str_res(PARSEERR, I64)),
            "parse_u64": Signature((Param(STR),), _str_res(PARSEERR, U64)),
            "parse_f64": Signature((Param(STR),), _str_res(PARSEERR, Prim("f64"))),
            "hash": Signature((Param(STR),), U64),
            "utf8_valid": Signature((Param(Slice(U8), "view"),), BOOL),
        }
        sig = fixed.get(name)
        if sig is None:
            return None
        _arity(args, len(sig.params))
        return sig

    # ---------------------------------------------------------------- io
    if module == "io":
        if name in ("print", "eprint"):
            params = []
            for i, t in enumerate(args):
                if t is None:
                    raise BuiltinError(
                        "E0101",
                        "this literal has no expected type",
                        index=i,
                    )
                if is_float(t):
                    _fail("float printing is not in Cairn-0", "B0001")
                if not (t == STR or t == BOOL or is_integer(t)):
                    _fail(f"cannot print a value of type {display(t)}")
                params.append(Param(t))
            return Signature(tuple(params), UNIT)
        fixed = {
            "open": Signature((Param(STR), Param(OPENMODE)), Res(FILE, IOERR)),
            "close": Signature((Param(FILE),), Res(UNIT, IOERR)),
            "read_all": Signature((Param(FILE),), Res(BUF, IOERR)),
            "write_all": Signature((Param(FILE), Param(Slice(U8), "view")), Res(UNIT, IOERR)),
            "stdin_bytes": Signature((), BUF),
        }
        sig = fixed.get(name)
        if sig is None:
            return None
        _arity(args, len(sig.params))
        return sig

    # ---------------------------------------------------------------- os
    if module == "os":
        fixed = {
            "args": Signature((), Vec(STR)),
            "env": Signature((Param(STR),), Opt(STR)),
            "exit": Signature((Param(I32),), UNIT),
            "trap": Signature((Param(STR),), UNIT),
            "spawn": Signature((Param(Slice(STR), "view"),), Res(I32, OSERR)),
        }
        sig = fixed.get(name)
        if sig is None:
            return None
        _arity(args, len(sig.params))
        return sig

    # ---------------------------------------------------------------- mem
    if module == "mem":
        if name == "swap":
            _arity(args, 2)
            a, b = args[0], args[1]
            if a is None or b is None:
                _fail("cannot infer the element type")
            if a != b:
                _fail("mem.swap needs two places of the same type")
            return Signature((Param(a, "mut"), Param(b, "mut")), UNIT, (a,))
        if name == "copy":
            _arity(args, 2)
            t = _slice_elem(args, expected)
            return Signature(
                (Param(Slice(t), "mut"), Param(Slice(t))), UNIT, (t,), copies=t
            )
        if name == "fill":
            _arity(args, 2)
            t = _slice_elem(args, expected)
            return Signature(
                (Param(Slice(t), "mut"), Param(t)), UNIT, (t,), copies=t
            )
        if name == "eq_bytes":
            _arity(args, 2)
            return Signature((Param(Slice(U8)), Param(Slice(U8))), BOOL, (U8,))
        return None

    # ---------------------------------------------------------------- sort
    if module == "sort":
        if name == "by":
            _arity(args, 2)
            vec = _first(args[:1], None, Vec)
            if vec is None:
                fn = args[1] if len(args) > 1 else None
                if isinstance(fn, FnPtr) and len(fn.params) == 2 and fn.params[0] == fn.params[1]:
                    vec = Vec(fn.params[0])
            if vec is None:
                _fail("cannot infer the element type")
            t = vec.elem
            _arity(args, 2)
            return Signature(
                (Param(Vec(t), "mut"), Param(FnPtr((t, t), I32))),
                UNIT,
                (t,),
                copies=t,
            )
        return None

    # ---------------------------------------------------------------- test
    if module == "test":
        fixed = {
            "assert": Signature((Param(BOOL), Param(STR)), UNIT),
            "eq_i64": Signature((Param(I64), Param(I64)), UNIT),
            "eq_u64": Signature((Param(U64), Param(U64)), UNIT),
            "eq_str": Signature((Param(STR), Param(STR)), UNIT),
            "eq_bytes": Signature((Param(Slice(U8)), Param(Slice(U8))), UNIT),
            "fail": Signature((Param(STR),), UNIT),
        }
        sig = fixed.get(name)
        if sig is None:
            return None
        _arity(args, len(sig.params))
        return sig

    return None


def _slice_elem(args: list[Type | None], expected: Type | None) -> Type:
    for t in args:
        if isinstance(t, (Vec, Array, Slice)):
            return t.elem
        if t is BUF or isinstance(t, (Buf, Str)):
            return U8
    if isinstance(expected, (Vec, Array, Slice)):
        return expected.elem
    _fail("cannot infer the element type")
    raise AssertionError("unreachable")
