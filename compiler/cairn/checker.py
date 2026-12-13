"""Module loading, signature extraction, and body checking.

The checker loads the module graph from the root file, collects every type and
function signature, then checks one function body at a time. It never stops at
the first error: every rule appends a diagnostic and returns a recovery type.

Depth follows the one integer model in CONTRACT.md. A function body is at depth
0, a region block adds one, and a call result carries the caller's current depth
when its type can reach a pointer.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from . import ast, library
from .diag import Diagnostics, Span
from .types import (
    BOOL,
    BUF,
    I32,
    I64,
    STR,
    U64,
    U8,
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
    View,
    PRIMS,
    display,
    is_float,
    is_integer,
    is_view_type,
)

IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


# --------------------------------------------------------------------- records


@dataclass
class Binding:
    uid: int
    name: str
    type: Type
    decl: str
    mutable: bool
    depth: int = 0
    span: Span | None = None
    mode: str = ""


@dataclass
class StructInfo:
    name: str
    fields: list[tuple[str, Type]]
    decl: ast.Struct | None
    module: str
    builtin: bool = False


@dataclass
class EnumInfo:
    name: str
    variants: list[tuple[str, list[Type]]]
    decl: ast.Enum | None
    module: str
    builtin: bool = False

    def tag(self, variant: str) -> int:
        for i, (name, _) in enumerate(self.variants):
            if name == variant:
                return i
        return -1


@dataclass
class FuncInfo:
    module: str
    name: str
    params: list[Binding]
    ret: Type
    decl: ast.Fn | None = None


@dataclass
class ConstInfo:
    module: str
    name: str
    type: Type
    value: object
    decl: ast.Const | None = None


@dataclass(frozen=True)
class Direct:
    func: FuncInfo


@dataclass(frozen=True)
class Indirect:
    fn_type: FnPtr


@dataclass(frozen=True)
class Builtin:
    module: str
    name: str
    inst: tuple[Type, ...]


@dataclass
class ForInfo:
    uid: int
    var_type: Type
    kind: str


@dataclass
class ArmInfo:
    subject_type: Type
    tag: int = -1
    payload_types: tuple[Type, ...] = ()


class CheckedProgram:
    """Everything codegen reads. Implements `types.TypeContext`."""

    def __init__(self) -> None:
        self.modules: dict[str, ast.Module] = {}
        self.module_order: list[str] = []
        self.structures: dict[str, StructInfo] = {}
        self.enumerations: dict[str, EnumInfo] = {}
        self.functions: dict[tuple[str, str], FuncInfo] = {}
        self.constants: dict[tuple[str, str], ConstInfo] = {}
        self.expr_types: dict[int, Type] = {}
        self.call_targets: dict[int, object] = {}
        self.bindings: dict[int, Binding] = {}
        self.let_bindings: dict[int, Binding] = {}
        self.for_info: dict[int, ForInfo] = {}
        self.pattern_bindings: dict[int, Binding] = {}
        self.arm_info: dict[int, ArmInfo] = {}
        self.fn_refs: dict[int, FuncInfo] = {}
        self.const_refs: dict[int, ConstInfo] = {}
        self.bare_variants: dict[int, ast.Expr] = {}
        self.variant_refs: dict[int, object] = {}
        self.builtin_signatures: dict[int, library.Signature] = {}
        self.imports: dict[str, set[str]] = {}
        self.root: str = ""
        self._uid = 0

    def new_uid(self) -> int:
        self._uid += 1
        return self._uid

    def struct_fields(self, name: str) -> list[tuple[str, Type]]:
        info = self.structures.get(name)
        return info.fields if info else []

    def enum_variants(self, name: str) -> list[tuple[str, list[Type]]]:
        info = self.enumerations.get(name)
        return info.variants if info else []


# ------------------------------------------------------------------ module load


def display_path(path: str) -> str:
    absolute = os.path.abspath(path)
    try:
        relative = os.path.relpath(absolute, os.getcwd())
    except ValueError:
        return path
    if relative.startswith(".."):
        return path
    return relative


def default_loader(path: str, diags: Diagnostics) -> ast.Module | None:
    from . import parser

    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return None
    shown = display_path(path)
    diags.add_source(shown, data)
    return parser.parse_file(shown, data, diags)


def check_root(
    path: str, diags: Diagnostics, loader=None
) -> CheckedProgram:
    load = loader or default_loader
    module = load(path, diags)
    if module is None:
        diags.error(
            "E0201", Span(display_path(path), 0, 0), f"cannot open `{path}`"
        )
        return CheckedProgram()
    return check_modules(module, diags, loader=load, root_dir=os.path.dirname(path))


def check_modules(
    root: ast.Module, diags: Diagnostics, loader=None, root_dir: str = ""
) -> CheckedProgram:
    checker = Checker(diags, loader or default_loader, root_dir)
    return checker.run(root)


# --------------------------------------------------------------------- helpers


def unparen(expr: ast.Expr) -> ast.Expr:
    while isinstance(expr, ast.Paren):
        expr = expr.inner
    return expr


def place_of(expr: ast.Expr) -> ast.Expr | None:
    return ast.as_place(unparen(expr))


def root_name(expr: ast.Expr) -> str | None:
    return ast.place_root(unparen(expr))


def _type_key(t: Type) -> tuple | None:
    if isinstance(t, Struct):
        return ("s", t.name)
    if isinstance(t, Enum):
        return ("e", t.name)
    return None


def copy_shaped(t: Type, ctx) -> bool:
    """types.copy_shaped, cycle safe.

    The frozen types.py helper recurses into a recursive enum payload with no
    memory of the name it is inside, so it never terminates. A recursive type
    is rejected later for having no finite size; here it is assumed copy shaped
    while it is being visited.
    """
    return _copy_shaped(t, ctx, frozenset())


def _copy_shaped(t: Type, ctx, seen: frozenset) -> bool:
    if isinstance(t, (Prim, FnPtr, Str)):
        return True
    if isinstance(t, Struct) and t.name == "File":
        return True
    if isinstance(t, Array):
        return _copy_shaped(t.elem, ctx, seen)
    key = _type_key(t)
    if key is not None:
        if key in seen:
            return True
        seen = seen | {key}
    if isinstance(t, Struct):
        return all(_copy_shaped(f, ctx, seen) for _, f in ctx.struct_fields(t.name))
    if isinstance(t, Enum):
        return all(
            _copy_shaped(p, ctx, seen)
            for _, params in ctx.enum_variants(t.name)
            for p in params
        )
    if isinstance(t, Opt):
        return _copy_shaped(t.elem, ctx, seen)
    if isinstance(t, Res):
        return _copy_shaped(t.ok, ctx, seen) and _copy_shaped(t.err, ctx, seen)
    return False


def contains_pointer(t: Type, ctx) -> bool:
    """types.contains_pointer, cycle safe. See copy_shaped."""
    return _contains_pointer(t, ctx, frozenset())


def _contains_pointer(t: Type, ctx, seen: frozenset) -> bool:
    if isinstance(t, Prim):
        return False
    if isinstance(t, Struct) and t.name == "File":
        # A File is a bound resource: the region that opened it closes it.
        return True
    if isinstance(t, FnPtr):
        return False
    if isinstance(t, Str):
        return True
    if isinstance(t, Array):
        return _contains_pointer(t.elem, ctx, seen)
    key = _type_key(t)
    if key is not None:
        if key in seen:
            return False
        seen = seen | {key}
    if isinstance(t, Struct):
        return any(
            _contains_pointer(f, ctx, seen) for _, f in ctx.struct_fields(t.name)
        )
    if isinstance(t, Enum):
        return any(
            _contains_pointer(p, ctx, seen)
            for _, params in ctx.enum_variants(t.name)
            for p in params
        )
    if isinstance(t, (Vec, Buf, Map, Slice, View)):
        return True
    if isinstance(t, Opt):
        return _contains_pointer(t.elem, ctx, seen)
    if isinstance(t, Res):
        return _contains_pointer(t.ok, ctx, seen) or _contains_pointer(
            t.err, ctx, seen
        )
    return True


class Checker:
    def __init__(self, diags: Diagnostics, loader, root_dir: str) -> None:
        self.diags = diags
        self.loader = loader
        self.root_dir = root_dir
        self.program = CheckedProgram()
        self.modules: dict[str, ast.Module] = {}
        self.order: list[str] = []
        self.imports: dict[str, set[str]] = {}
        self.use_sites: dict[str, list[tuple[str, Span]]] = {}
        self.used_modules: dict[str, set[str]] = {}
        self.excluded: set[str] = set()
        self.cur_module = ""
        self.cur_fn: FuncInfo | None = None
        self.scopes: list[dict[str, Binding]] = []
        self.moved: set[int] = set()
        self.used: set[int] = set()
        self.bindings: list[Binding] = []
        self.depths: dict[int, int] = {}
        self.depth = 0
        self.loop_depth = 0
        self.const_values: dict[tuple[str, str], object] = {}
        self.used_consts: set[tuple[str, str]] = set()
        self.evaluating: set[tuple[str, str]] = set()
        self.quiet = False
        self.borrow_match = False
        self.match_depth = 0
        self.expr_types = self.program.expr_types

    # ------------------------------------------------------------ entry point
    def run(self, root: ast.Module) -> CheckedProgram:
        program = self.program
        program.root = root.name
        self.load_graph(root)
        program.modules = self.modules
        program.module_order = self.order
        program.imports = self.imports
        if any(d.code.startswith("E000") and d.is_error for d in self.diags.items):
            return program
        self.collect_items()
        if self.diags.errors:
            return program
        self.resolve_signatures()
        if self.diags.errors:
            return program
        for leaf in self.order:
            module = self.modules[leaf]
            for fn in module.fns:
                info = program.functions.get((leaf, fn.name))
                if info is not None:
                    self.check_body(info)
        self.check_entry()
        self.check_unused()
        return program

    def check_unused(self) -> None:
        for leaf in self.order:
            for target, span in self.use_sites.get(leaf, []):
                if target in self.excluded:
                    continue
                if target not in self.used_modules.get(leaf, set()):
                    self.diags.error(
                        "E0205", span, f"`{target}` is imported but never used"
                    )
        for (leaf, name), info in sorted(self.program.constants.items()):
            if info.value is None or name.startswith("_"):
                continue
            if (leaf, name) not in self.used_consts:
                span = Span(leaf, 0, 0)
                if info.decl is not None:
                    span = self.ident_span(info.decl.span, "const", name)
                self.diags.warning("W0002", span, f"unused constant `{name}`")

    # ---------------------------------------------------------- module graph
    def load_graph(self, root: ast.Module) -> None:
        stack: list[str] = []

        def visit(module: ast.Module) -> None:
            leaf = module.name
            self.modules[leaf] = module
            self.imports.setdefault(leaf, set())
            self.use_sites.setdefault(leaf, [])
            self.used_modules.setdefault(leaf, set())
            stack.append(leaf)
            for use in module.uses:
                target = use.leaf
                if not self.check_leaf_case(use, target):
                    continue
                if library.is_builtin_module(target) or library.excluded_module(
                    target
                ):
                    pass
                elif target in stack:
                    cycle = " -> ".join(stack[stack.index(target):] + [target])
                    self.diags.error("E0206", use.span, f"import cycle: {cycle}")
                    continue
                code = library.excluded_module(target)
                if code is not None:
                    self.diags.error(
                        code, use.span, f"`{target}` is not in Cairn-0"
                    )
                    self.excluded.add(target)
                    self.imports[leaf].add(target)
                    self.use_sites[leaf].append((target, use.span))
                    continue
                if library.is_builtin_module(target):
                    self.imports[leaf].add(target)
                    self.use_sites[leaf].append((target, use.span))
                    continue
                path = os.path.join(self.root_dir, *use.path) + ".crn"
                existing = self.modules.get(target)
                if existing is not None:
                    if os.path.abspath(existing.path) != os.path.abspath(path):
                        self.diags.error(
                            "E0204",
                            use.span,
                            f"duplicate module leaf name `{target}`",
                            notes=[f"already loaded from {existing.path}"],
                        )
                        continue
                    self.imports[leaf].add(target)
                    self.use_sites[leaf].append((target, use.span))
                    continue
                child = self.loader(path, self.diags)
                if child is None:
                    self.diags.error(
                        "E0201", use.span, f"cannot open module `{target}`"
                    )
                    continue
                visit(child)
                self.imports[leaf].add(target)
                self.use_sites[leaf].append((target, use.span))
            stack.pop()
            self.order.append(leaf)

        visit(root)
        # A later module can import an earlier one (diamond), so drop duplicates.
        seen: set[str] = set()
        order = []
        for leaf in self.order:
            if leaf not in seen:
                seen.add(leaf)
                order.append(leaf)
        self.order = order

    def check_leaf_case(self, use: ast.Use, leaf: str) -> bool:
        if leaf[:1].isupper():
            self.diags.error(
                "E0208",
                self.ident_span_last(use.span, leaf),
                f"module name `{leaf}` must start with a lowercase letter",
            )
            return False
        return True

    # ------------------------------------------------------------- item pass
    def collect_items(self) -> None:
        program = self.program
        for name, fields in library.BUILTIN_STRUCTS.items():
            program.structures[name] = StructInfo(name, list(fields), None, "", True)
        for name, variants in library.BUILTIN_ENUMS.items():
            program.enumerations[name] = EnumInfo(
                name, [(v, list(p)) for v, p in variants], None, "", True
            )
        for leaf in self.order:
            module = self.modules[leaf]
            for decl in module.structs:
                self.check_case(decl.span, "struct", decl.name, upper=True)
                self.declare_type(decl.name, StructInfo(decl.name, [], decl, leaf), decl.span)
            for decl in module.enums:
                self.check_case(decl.span, "enum", decl.name, upper=True)
                self.declare_type(
                    decl.name, EnumInfo(decl.name, [], decl, leaf), decl.span
                )
        for leaf in self.order:
            module = self.modules[leaf]
            seen_fn: dict[str, Span] = {}
            seen_const: dict[str, Span] = {}
            for decl in module.fns:
                self.check_case(decl.span, "fn", decl.name, upper=False)
                if decl.name in seen_fn:
                    self.diags.error(
                        "E0207", self.ident_span(decl.span, "fn", decl.name),
                        f"duplicate definition of `{decl.name}`",
                        notes=[f"first defined at offset {seen_fn[decl.name].start}"],
                    )
                    continue
                seen_fn[decl.name] = decl.span
                params = [
                    Binding(
                        program.new_uid(),
                        p.name,
                        UNIT,
                        {
                            None: "param",
                            "mut": "mut_param",
                            "view": "view_param",
                        }.get(p.mode, "param"),
                        False,
                        span=p.span,
                        mode=p.mode or "",
                    )
                    for p in decl.params
                ]
                program.functions[(leaf, decl.name)] = FuncInfo(
                    leaf, decl.name, params, UNIT, decl
                )
            for decl in module.consts:
                self.check_case(decl.span, "const", decl.name, upper=False)
                if decl.name in seen_const:
                    self.diags.error(
                        "E0207", self.ident_span(decl.span, "const", decl.name),
                        f"duplicate definition of `{decl.name}`",
                    )
                    continue
                seen_const[decl.name] = decl.span
                program.constants[(leaf, decl.name)] = ConstInfo(
                    leaf, decl.name, UNIT, None, decl
                )
        for leaf in self.order:
            module = self.modules[leaf]
            for decl in module.structs:
                info = program.structures.get(decl.name)
                if info is None or info.decl is not decl:
                    continue
                seen_fields: set[str] = set()
                for field_decl in decl.fields:
                    self.check_case(field_decl.span, "field", field_decl.name, upper=False)
                    if field_decl.name in seen_fields:
                        self.diags.error(
                            "E0207",
                            self.ident_span(field_decl.span, None, field_decl.name),
                            f"duplicate field `{field_decl.name}`",
                        )
                        continue
                    seen_fields.add(field_decl.name)
                    info.fields.append(
                        (field_decl.name, self.resolve_type(field_decl.type, leaf))
                    )
            for decl in module.enums:
                info = program.enumerations.get(decl.name)
                if info is None or info.decl is not decl:
                    continue
                seen_variants: set[str] = set()
                for variant in decl.variants:
                    self.check_case(variant.span, "variant", variant.name, upper=True)
                    if variant.name in seen_variants:
                        self.diags.error(
                            "E0207",
                            self.ident_span(variant.span, None, variant.name),
                            f"duplicate variant `{variant.name}`",
                        )
                        continue
                    seen_variants.add(variant.name)
                    info.variants.append(
                        (
                            variant.name,
                            [self.resolve_type(p, leaf) for p in variant.params],
                        )
                    )
        self.check_finite_types()
        for leaf in self.order:
            for const in self.modules[leaf].consts:
                info = program.constants.get((leaf, const.name))
                if info is None or info.decl is not const:
                    continue
                info.type = self.resolve_type(const.type, leaf)
                kind = info.type
                if not (
                    isinstance(kind, Prim) and kind.name in
                    ("bool", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64")
                ) and kind != STR:
                    self.diags.error(
                        "E0101", const.span,
                        "a constant must have a scalar or `str` type",
                    )
                    continue
                self.check_const_value(const, leaf, info.type)
                value = self.eval_const(const.value, leaf)
                info.value = value
                if value is not None:
                    self.const_values[(leaf, const.name)] = (info)

    def check_finite_types(self) -> None:
        """A named type may not contain itself by value: it has no finite size."""
        graph: dict[str, set[str]] = {}
        spans: dict[str, Span] = {}
        for name, info in self.program.structures.items():
            if info.builtin:
                continue
            graph[name] = self.value_deps([t for _, t in info.fields])
            spans[name] = info.decl.span if info.decl else Span("", 0, 0)
        for name, info in self.program.enumerations.items():
            if info.builtin:
                continue
            graph[name] = self.value_deps(
                [p for _, params in info.variants for p in params]
            )
            spans[name] = info.decl.span if info.decl else Span("", 0, 0)
        for name in graph:
            if self.reaches(graph, name, name, set()):
                self.diags.error(
                    "E0101", spans[name],
                    f"type `{name}` contains itself by value, so it has no "
                    "fixed size",
                )

    def value_deps(self, types: list[Type]) -> set[str]:
        out: set[str] = set()

        def walk(t: Type) -> None:
            if isinstance(t, (Struct, Enum)):
                out.add(t.name)
            elif isinstance(t, Array):
                walk(t.elem)
            elif isinstance(t, Opt):
                walk(t.elem)
            elif isinstance(t, Res):
                walk(t.ok)
                walk(t.err)

        for t in types:
            walk(t)
        return out

    def reaches(
        self, graph: dict[str, set[str]], start: str, at: str, seen: set[str]
    ) -> bool:
        for nxt in graph.get(at, ()):
            if nxt == start:
                return True
            if nxt in seen:
                continue
            seen.add(nxt)
            if self.reaches(graph, start, nxt, seen):
                return True
        return False

    def declare_type(self, name: str, info, span: Span) -> None:
        if name in library.RESERVED_TYPES:
            self.diags.error(
                "E0204", self.ident_span(span, None, name),
                f"`{name}` is reserved by the library",
            )
            return
        if name in library.BUILTIN_CONTAINERS:
            self.diags.error(
                "E0204", self.ident_span(span, None, name),
                f"`{name}` is a builtin container type, reserved by the "
                "language",
            )
            return
        if name in self.program.structures or name in self.program.enumerations:
            self.diags.error(
                "E0204", self.ident_span(span, None, name),
                f"duplicate type name `{name}`",
            )
            return
        if isinstance(info, StructInfo):
            self.program.structures[name] = info
        else:
            self.program.enumerations[name] = info

    # -------------------------------------------------------- signature pass
    def resolve_signatures(self) -> None:
        program = self.program
        for leaf in self.order:
            module = self.modules[leaf]
            for fn in module.fns:
                info = program.functions.get((leaf, fn.name))
                if info is None:
                    continue
                seen: set[str] = set()
                for param, binding in zip(fn.params, info.params):
                    self.check_case(param.span, "parameter", param.name, upper=False)
                    if param.name in seen:
                        self.diags.error(
                            "E0207", self.ident_span(param.span, None, param.name),
                            f"duplicate parameter `{param.name}`",
                        )
                    seen.add(param.name)
                    binding.type = self.resolve_type(
                        param.type, leaf, slice_position="param"
                    )
                    binding.depth = 0
                info.ret = self.resolve_type(
                    fn.ret, leaf, slice_position="return"
                )

    def check_entry(self) -> None:
        root = self.program.root
        entry = self.program.functions.get((root, "main"))
        if entry is None:
            self.diags.error(
                "E0201", Span(self.modules[root].path if root in self.modules else root, 0, 0),
                "the root module must define `fn main() -> i32`",
            )
            return
        if entry.params:
            self.diags.error(
                "E0201", entry.decl.span, "`main` takes no parameters"
            )
        if entry.ret != I32:
            self.diags.error(
                "E0201", entry.decl.span, "`main` must return `i32`"
            )

    # ------------------------------------------------------------ type syntax
    def resolve_type(
        self, node: ast.TypeNode, leaf: str, slice_position: str = "stored"
    ) -> Type:
        if isinstance(node, ast.TypeName):
            return self.named_type(node.name, node.span, leaf)
        if isinstance(node, ast.GenericType):
            return self.generic_type(node, leaf)
        if isinstance(node, ast.SliceType):
            # A slice is a borrow, so it may only be written in a parameter.
            # A return type is rejected by check_ret with E0313, which is the
            # code SPEC 5.5 gives for a view returned from a function.
            if slice_position == "stored":
                self.diags.error(
                    "E0312", node.span,
                    "a slice type may appear only as a parameter",
                )
            return Slice(self.resolve_type(node.elem, leaf))
        if isinstance(node, ast.ArrayType):
            elem = self.resolve_type(node.elem, leaf)
            length = node.length
            if isinstance(length, str):
                info = self.lookup_const(leaf, length)
                if info is not None:
                    self.used_consts.add((info.module, info.name))
                if info is None:
                    self.diags.error(
                        "E0201", node.span, f"unresolved constant `{length}`"
                    )
                    return Array(elem, 1)
                value = info.value
                if not isinstance(value, int) or isinstance(value, bool):
                    self.diags.error(
                        "E0104", node.span,
                        f"`{length}` is not an integer constant",
                    )
                    return Array(elem, 1)
                length = value
            if length < 0:
                self.diags.error("E0104", node.span, "array length is negative")
                return Array(elem, 0)
            return Array(elem, length)
        if isinstance(node, ast.FnTypeNode):
            return FnPtr(
                tuple(
                    self.resolve_type(p, leaf, slice_position="param")
                    for p in node.params
                ),
                self.resolve_type(node.ret, leaf, slice_position="return"),
            )
        return UNIT

    def named_type(self, name: str, span: Span, leaf: str | None = None) -> Type:
        if name in PRIMS:
            if name in ("f32", "f64"):
                self.diags.error(
                    "B0001", span, f"`{name}` is not in Cairn-0"
                )
                return I64
            return PRIMS[name]
        if name == "File":
            return Struct("File")
        if name == "str":
            return STR
        if name == "Buf":
            return BUF
        if name in ("Vec", "Map", "Opt", "Res"):
            self.diags.error(
                "E0101", span, f"`{name}` needs type arguments"
            )
            return UNIT
        struct = self.program.structures.get(name)
        if struct is not None:
            self.mark_type_use(struct.module, leaf)
            return Struct(name)
        enum = self.program.enumerations.get(name)
        if enum is not None:
            self.mark_type_use(enum.module, leaf)
            return Enum(name)
        if name in library.RESERVED_TYPES:
            return Struct(name) if name != "OpenMode" else Enum(name)
        if name in ("View", "view", "mut"):
            self.diags.error("E0312", span, "a view is not a storable type")
            return UNIT
        if name[:1].islower():
            self.diags.error(
                "E0208", span, f"type name `{name}` must start with an uppercase letter"
            )
        else:
            self.diags.error("E0201", span, f"unresolved type `{name}`")
        return UNIT

    def mark_type_use(self, owner: str, leaf: str | None) -> None:
        if not owner or not leaf or owner == leaf:
            return
        self.used_modules.setdefault(leaf, set()).add(owner)

    def generic_type(self, node: ast.GenericType, leaf: str) -> Type:
        args = [self.resolve_type(a, leaf) for a in node.args]
        name = node.name
        if name == "Vec" and len(args) == 1:
            return Vec(args[0])
        if name == "Map" and len(args) == 2:
            key = args[0]
            if not (is_integer(key) or key == STR or key == BOOL):
                self.diags.error(
                    "E0101", node.args[0].span,
                    f"a map key must be an integer, bool, or str, found "
                    f"{display(key)}",
                )
            return Map(key, args[1])
        if name == "Opt" and len(args) == 1:
            return Opt(args[0])
        if name == "Res" and len(args) == 2:
            return Res(args[0], args[1])
        if name in ("Vec", "Map", "Opt", "Res"):
            self.diags.error(
                "E0101", node.span, f"`{name}` takes a different number of arguments"
            )
            return UNIT
        self.diags.error("E0201", node.span, f"unresolved type `{name}`")
        return UNIT

    # -------------------------------------------------------------- constants
    def lookup_const(self, leaf: str, name: str) -> ConstInfo | None:
        info = self.program.constants.get((leaf, name))
        if info is not None:
            return info
        for other in sorted(self.imports.get(leaf, ())):
            info = self.program.constants.get((other, name))
            if info is not None:
                return info
        return None

    def check_const_value(
        self, const: ast.Const, leaf: str, kind: Type
    ) -> None:
        self.cur_module = leaf
        self.scopes = [{}]
        self.cur_fn = None
        self.depth = 0
        self.moved = set()
        self.used = set()
        actual = self.check_expr(const.value, kind)
        self.coerce(actual, kind, const.value.span)

    def eval_const(self, expr: ast.Expr, leaf: str) -> object:
        expr = unparen(expr)
        if isinstance(expr, ast.IntLit):
            return expr.value
        if isinstance(expr, ast.StrLit):
            return expr.value
        if isinstance(expr, ast.BoolLit):
            return expr.value
        if isinstance(expr, ast.ByteLit):
            return expr.value
        if isinstance(expr, ast.Unary) and expr.op == "-":
            inner = self.eval_const(expr.operand, leaf)
            if isinstance(inner, int) and not isinstance(inner, bool):
                return -inner
            return None
        if isinstance(expr, ast.Name):
            key = (leaf, expr.name)
            info = self.lookup_const(leaf, expr.name)
            if info is None:
                self.diags.error(
                    "E0201", expr.span, f"unresolved constant `{expr.name}`"
                )
                return None
            if key in self.evaluating:
                self.diags.error(
                    "E0201", expr.span, f"constant `{expr.name}` refers to itself"
                )
                return None
            if info.value is None:
                self.evaluating.add(key)
                info.value = self.eval_const(info.decl.value, info.module)
                self.evaluating.discard(key)
                if info.value is not None:
                    self.const_values[(info.module, info.name)] = info
            return info.value
        self.diags.error(
            "E0101", expr.span,
            "a constant expression is a literal or another constant",
        )
        return None

    # ------------------------------------------------------------------ bodies
    def check_body(self, info: FuncInfo) -> None:
        self.cur_fn = info
        self.cur_module = info.module
        self.scopes = [{}]
        self.bindings = list(info.params)
        self.used = set()
        self.moved = set()
        self.depth = 0
        self.loop_depth = 0
        for binding in info.params:
            self.scopes[0][binding.name] = binding
        # Parameters are declared outside the body block, so a `let` in the
        # body shadows a parameter legally; only a duplicate in one block is
        # E0207.
        self.scopes.append({})
        self.check_block(info.decl.body, push=False)
        self.scopes.pop()
        self.check_return_path(info)
        for binding in self.bindings:
            if binding.uid in self.used:
                continue
            if binding.name.startswith("_"):
                continue
            self.diags.warning(
                "W0001",
                binding.span or info.decl.body.span,
                f"unused binding `{binding.name}`",
            )

    def check_return_path(self, info: FuncInfo) -> None:
        if self.block_returns(info.decl.body):
            return
        span = self.ident_span(info.decl.span, "fn", info.name)
        self.diags.error(
            "E0101", span,
            f"function returning {display(info.ret)} can reach the end "
            "without a return",
        )

    def block_returns(self, block: ast.Block) -> bool:
        for stmt in block.stmts:
            if stmt is not None and self.stmt_returns(stmt):
                return True
        return False

    def stmt_returns(self, stmt: ast.Stmt) -> bool:
        if isinstance(stmt, ast.Ret):
            return True
        if isinstance(stmt, ast.Region):
            return self.block_returns(stmt.body)
        if isinstance(stmt, ast.Block):
            return self.block_returns(stmt)
        if isinstance(stmt, ast.If):
            if stmt.els is None:
                return False
            if isinstance(stmt.els, ast.If):
                return self.block_returns(stmt.then) and self.stmt_returns(stmt.els)
            return self.block_returns(stmt.then) and self.block_returns(stmt.els)
        if isinstance(stmt, ast.Match):
            if not stmt.arms:
                return False
            return all(self.block_returns(arm.body) for arm in stmt.arms)
        return False

    def check_block(self, block: ast.Block, push: bool = True) -> None:
        if push:
            self.scopes.append({})
        for stmt in block.stmts:
            if stmt is None:
                continue
            self.check_stmt(stmt)
        if push:
            self.scopes.pop()

    def check_stmt(self, stmt: ast.Stmt) -> None:
        if isinstance(stmt, ast.Let):
            self.check_let(stmt)
        elif isinstance(stmt, ast.Set):
            self.check_set(stmt)
        elif isinstance(stmt, ast.If):
            self.check_if(stmt)
        elif isinstance(stmt, ast.While):
            self.check_while(stmt)
        elif isinstance(stmt, ast.For):
            self.check_for(stmt)
        elif isinstance(stmt, ast.Match):
            self.check_match(stmt)
        elif isinstance(stmt, ast.Ret):
            self.check_ret(stmt)
        elif isinstance(stmt, ast.Break):
            if self.loop_depth == 0:
                self.diags.error("E0001", stmt.span, "`break` outside a loop")
        elif isinstance(stmt, ast.Cont):
            if self.loop_depth == 0:
                self.diags.error("E0001", stmt.span, "`cont` outside a loop")
        elif isinstance(stmt, ast.CallStmt):
            self.check_expr(stmt.call, None)
        elif isinstance(stmt, ast.Region):
            self.depth += 1
            self.check_block(stmt.body)
            self.depth -= 1
        elif isinstance(stmt, ast.Block):
            self.check_block(stmt)

    def check_let(self, stmt: ast.Let) -> None:
        span = self.ident_span(stmt.span, "let", stmt.name)
        self.check_case(span, "binding", stmt.name, upper=False)
        scope = self.scopes[-1]
        if stmt.name in scope:
            self.diags.error("E0207", span, f"duplicate binding `{stmt.name}`")
        # The `let` itself reports a slice type with E0312, so the type node
        # stays quiet here to keep one diagnostic per mistake.
        kind = self.resolve_type(
            stmt.type, self.cur_module, slice_position="quiet"
        )
        if is_view_type(kind) or isinstance(kind, View):
            self.diags.error("E0312", stmt.span, "a view is not a storable type")
        actual = self.check_expr(stmt.init, kind)
        self.coerce(actual, kind, stmt.init.span)
        self.consume(stmt.init, actual)
        self.check_store_depth(stmt.init, self.depth, "E0301")
        binding = Binding(
            self.program.new_uid(),
            stmt.name,
            kind,
            "local",
            True,
            self.depths.get(id(unparen(stmt.init)), 0),
            span,
        )
        self.bindings.append(binding)
        scope[stmt.name] = binding
        self.program.let_bindings[id(stmt)] = binding
        self.program.bindings[id(stmt)] = binding

    def check_set(self, stmt: ast.Set) -> None:
        place = place_of(stmt.place)
        if place is None:
            self.diags.error("E0101", stmt.place.span, "`set` needs a place")
            self.check_expr(stmt.value, None)
            return
        saved_quiet = self.quiet
        self.quiet = True
        target = self.check_expr(place, None)
        self.quiet = saved_quiet
        root = self.lookup_root(place)
        if root is not None:
            self.used.add(root.uid)
        else:
            self.diags.error("E0201", stmt.place.span, "unresolved place")
        if not self.place_mutable(place):
            self.diags.error(
                "E0311", stmt.place.span,
                "assignment to a read-only place",
            )
        actual = self.check_expr(stmt.value, target)
        self.coerce(actual, target, stmt.value.span)
        self.consume(stmt.value, actual)
        depth = root.depth if root is not None else self.depth
        self.check_store_depth(stmt.value, depth, "E0302")
        if root is not None:
            self.moved.discard(root.uid)

    def place_mutable(self, place: ast.Expr) -> bool:
        """A place is mutable when its root is a local or a mut parameter and
        every step keeps that right.

        A field keeps the base's right. Indexing an array, Vec, or Buf keeps it;
        indexing a slice or a str never does. An intrinsic `len` or `cap` is
        read only. A view or slice parameter is a borrow and never supplies a
        mutable place.
        """
        node = unparen(place)
        if isinstance(node, ast.Name):
            binding = self.program.bindings.get(id(node))
            if binding is None:
                return False
            return binding.decl in ("local", "mut_param", "pattern")
        if isinstance(node, ast.Field):
            base = self.program.expr_types.get(id(unparen(node.base)))
            if isinstance(base, (Vec, Buf, Slice, Str, Map)) and node.name in (
                "len",
                "cap",
            ):
                return False
            return self.place_mutable(node.base)
        if isinstance(node, ast.Index):
            base = self.program.expr_types.get(id(unparen(node.base)))
            if isinstance(base, (Slice, Str)):
                return False
            if isinstance(base, (Array, Vec, Buf)):
                return self.place_mutable(node.base)
            return False
        return False

    def root_is_intrinsic(self, place: ast.Expr) -> bool:
        expr = unparen(place)
        if not isinstance(expr, ast.Field):
            return False
        if expr.name not in ("len", "cap"):
            return False
        base = self.expr_types.get(id(unparen(expr.base)))
        return isinstance(base, (Vec, Buf, Slice, Str, Map))

    def lookup_root(self, place: ast.Expr) -> Binding | None:
        name = root_name(place)
        if name is None:
            return None
        return self.lookup_binding(name)

    def is_borrow(self, expr: ast.Expr) -> bool:
        """True when reading this place yields memory owned elsewhere.

        A `mut` or `view` parameter is a pointer, and a `[]T` is a borrow by
        definition, so a value read through one may be copied out only when its
        type is copy-shaped.
        """
        node = unparen(expr)
        if isinstance(node, ast.Name):
            binding = self.program.bindings.get(id(node))
            return binding is not None and binding.decl in (
                "mut_param",
                "view_param",
                "slice_param",
            )
        if isinstance(node, ast.Field):
            return self.is_borrow(node.base)
        if isinstance(node, ast.Index):
            return self.is_borrow(node.base)
        return False

    def check_if(self, stmt: ast.If) -> None:
        cond = self.check_expr(stmt.cond, BOOL)
        self.coerce(cond, BOOL, stmt.cond.span)
        saved = set(self.moved)
        self.check_block(stmt.then)
        then_moved = set(self.moved)
        self.moved = set(saved)
        else_moved = set(saved)
        if stmt.els is not None:
            if isinstance(stmt.els, ast.If):
                self.check_if(stmt.els)
            else:
                self.check_block(stmt.els)
            else_moved = set(self.moved)
        self.moved = then_moved | else_moved

    def check_while(self, stmt: ast.While) -> None:
        cond = self.check_expr(stmt.cond, BOOL)
        self.coerce(cond, BOOL, stmt.cond.span)
        saved = set(self.moved)
        self.loop_depth += 1
        self.check_block(stmt.body)
        self.loop_depth -= 1
        self.moved = saved | self.moved

    def check_for(self, stmt: ast.For) -> None:
        span = self.ident_span(stmt.span, "for", stmt.name)
        self.check_case(span, "binding", stmt.name, upper=False)
        source = stmt.src
        if isinstance(source, ast.ForRange):
            start = self.check_expr(source.start, U64)
            self.coerce(start, U64, source.start.span)
            end = self.check_expr(source.end, U64)
            self.coerce(end, U64, source.end.span)
            var_type = U64
            kind = "range"
            var_depth = 0
        elif isinstance(source, ast.ForIter):
            place = place_of(source.place)
            var_depth = 0
            if place is None:
                self.diags.error(
                    "E0101", source.place.span, "`for` needs a place to iterate"
                )
                var_type = UNIT
            else:
                var_type = self.iter_elem(place)
                if contains_pointer(var_type, self.program):
                    var_depth = self.depths.get(
                        id(unparen(place)), self.depth
                    )
            kind = "iter"
        else:
            self.diags.error("E0101", stmt.span, "bad `for` source")
            var_type = UNIT
            kind = "range"
            var_depth = 0
        saved = set(self.moved)
        binding = Binding(
            self.program.new_uid(), stmt.name, var_type, "local", True,
            var_depth, span,
        )
        self.bindings.append(binding)
        self.program.for_info[id(stmt)] = ForInfo(binding.uid, var_type, kind)
        self.program.bindings[id(stmt)] = binding
        self.scopes.append({stmt.name: binding})
        self.loop_depth += 1
        self.check_block(stmt.body, push=False)
        self.loop_depth -= 1
        self.scopes.pop()
        self.moved = saved | self.moved

    def iter_elem(self, place: ast.Expr) -> Type:
        t = self.check_expr(place, None)
        elem: Type | None = None
        if isinstance(t, Array):
            elem = t.elem
        elif isinstance(t, Vec):
            elem = t.elem
        elif isinstance(t, Slice):
            elem = t.elem
        if elem is None:
            self.diags.error(
                "E0101", place.span,
                f"cannot iterate a value of type {display(t)}",
            )
            return UNIT
        if not copy_shaped(elem, self.program):
            self.diags.error(
                "E0412", place.span,
                f"cannot copy an affine element of type {display(elem)}",
            )
        return elem

    def check_ret(self, stmt: ast.Ret) -> None:
        ret = self.cur_fn.ret if self.cur_fn else UNIT
        actual = self.check_expr(stmt.value, ret)
        self.coerce(actual, ret, stmt.value.span)
        if isinstance(ret, View) or is_view_type(ret):
            self.diags.error(
                "E0313", stmt.value.span, "a view cannot be returned"
            )
        elif self.is_borrow(stmt.value) and not copy_shaped(actual, self.program):
            self.diags.error(
                "E0313", stmt.value.span,
                f"cannot return a borrow of {display(actual)}",
            )
        else:
            self.consume(stmt.value, actual)
        self.check_store_depth(stmt.value, 0, "E0301")

    # ------------------------------------------------------------------ match
    def check_match(self, stmt: ast.Match) -> None:
        subject = self.check_expr(stmt.subject, None)
        matchable = (
            isinstance(subject, (Enum, Opt, Res))
            or subject == BOOL
            or is_integer(subject)
        )
        if not matchable:
            self.diags.error(
                "E0503", stmt.subject.span,
                f"{display(subject)} is not matchable",
            )
        borrowed = self.is_borrow(stmt.subject) or isinstance(
            subject, (View, Slice)
        )
        if not borrowed:
            self.consume(stmt.subject, subject)
        saved = self.borrow_match
        self.borrow_match = borrowed
        saved_depth = self.match_depth
        self.match_depth = self.depths.get(id(unparen(stmt.subject)), 0)
        if isinstance(subject, (Enum, Opt, Res)) or subject == BOOL:
            self.check_enum_match(stmt, subject)
        elif is_integer(subject):
            self.check_int_match(stmt, subject)
        else:
            self.check_int_match(stmt, I64)
        self.borrow_match = saved
        self.match_depth = saved_depth

    def check_int_match(self, stmt: ast.Match, subject: Type) -> None:
        seen: set[int] = set()
        catch_all = False
        moved_join: set[int] = set()
        for arm in stmt.arms:
            pat = arm.pattern
            if catch_all:
                self.diags.error(
                    "E0502", pat.span, "an earlier arm already covers this pattern"
                )
            saved = set(self.moved)
            self.scopes.append({})
            inner = pat
            if isinstance(inner, ast.PWild):
                catch_all = True
                self.program.arm_info[id(arm)] = ArmInfo(subject)
            elif isinstance(inner, ast.PBind):
                catch_all = True
                self.program.arm_info[id(arm)] = ArmInfo(subject)
                self.bind_pattern(inner, subject)
            elif isinstance(inner, ast.PInt):
                self.check_int_range(inner, subject)
                if inner.value in seen:
                    self.diags.error(
                        "E0502", pat.span, "this value is already covered"
                    )
                seen.add(inner.value)
                self.program.arm_info[id(arm)] = ArmInfo(subject, inner.value)
            else:
                self.diags.error(
                    "E0101", pat.span,
                    f"pattern does not match {display(subject)}",
                )
                self.program.arm_info[id(arm)] = ArmInfo(subject)
            self.check_block(arm.body, push=True)
            self.scopes.pop()
            moved_join |= self.moved
            self.moved = saved
        self.moved = moved_join
        if not catch_all:
            self.diags.error(
                "E0501", stmt.span, "an integer match needs a `_` arm"
            )

    def check_int_range(self, pat: ast.PInt, subject: Type) -> None:
        if not is_integer(subject):
            return
        bits = int(subject.name[1:])
        signed = subject.name[0] == "i"
        lo = -(2 ** (bits - 1)) if signed else 0
        hi = 2 ** (bits - 1) - 1 if signed else 2 ** bits - 1
        if not (lo <= pat.value <= hi):
            self.diags.error(
                "E0005", pat.span,
                f"pattern {pat.value} does not fit {subject.name}",
            )

    def check_enum_match(self, stmt: ast.Match, subject: Type) -> None:
        variants = self.variants_of(subject)
        seen: dict[int, bool] = {}
        catch_all = False
        moved_join: set[int] = set()
        for arm in stmt.arms:
            pat = arm.pattern
            if catch_all:
                self.diags.error(
                    "E0502", pat.span, "an earlier arm already covers this pattern"
                )
            saved = set(self.moved)
            self.scopes.append({})
            inner = pat
            if isinstance(inner, ast.PWild):
                catch_all = True
                self.program.arm_info[id(arm)] = ArmInfo(subject)
            elif isinstance(inner, ast.PBind):
                catch_all = True
                self.program.arm_info[id(arm)] = ArmInfo(subject)
                self.bind_pattern(inner, subject)
            elif isinstance(inner, ast.PBool) and subject == BOOL:
                tag = 1 if inner.value else 0
                if seen.get(tag):
                    self.diags.error(
                        "E0502", pat.span, "this value is already covered"
                    )
                seen[tag] = True
                self.program.arm_info[id(arm)] = ArmInfo(subject, -1)
            elif isinstance(inner, ast.PVariant) and variants is not None:
                names = [v for v, _ in variants]
                if inner.name not in names:
                    self.diags.error(
                        "E0201", pat.span,
                        f"`{inner.name}` is not a variant of {display(subject)}",
                    )
                    self.program.arm_info[id(arm)] = ArmInfo(subject)
                else:
                    tag = names.index(inner.name)
                    params = variants[tag][1]
                    if seen.get(tag):
                        self.diags.error(
                            "E0502", pat.span, "this variant is already covered"
                        )
                    if tag not in seen:
                        seen[tag] = False
                    if all(
                        isinstance(sub, (ast.PWild, ast.PBind))
                        for sub in inner.args
                    ):
                        seen[tag] = True
                    if len(inner.args) != len(params):
                        self.diags.error(
                            "E0101", pat.span,
                            f"`{inner.name}` takes {len(params)} payload"
                            f"{'s' if len(params) != 1 else ''}",
                        )
                    for sub, ptype in zip(inner.args, params):
                        self.check_pattern(sub, ptype)
                    self.program.arm_info[id(arm)] = ArmInfo(
                        subject, tag, tuple(params)
                    )
            else:
                self.diags.error(
                    "E0101", pat.span, f"pattern does not match {display(subject)}"
                )
                self.program.arm_info[id(arm)] = ArmInfo(subject)
            self.check_block(arm.body, push=True)
            self.scopes.pop()
            moved_join |= self.moved
            self.moved = saved
        self.moved = moved_join
        if not catch_all and variants is not None:
            tags = range(len(variants))
            if seen.keys() != set(tags):
                self.diags.error(
                    "E0501", stmt.span,
                    f"this match does not cover every variant of {display(subject)}",
                )

    def check_pattern(self, pat: ast.Pattern, subject: Type) -> None:
        inner = pat
        if isinstance(inner, ast.PWild):
            return
        if isinstance(inner, ast.PBind):
            self.bind_pattern(inner, subject)
            return
        if isinstance(inner, (ast.PInt, ast.PBool, ast.PStr)):
            self.diags.error(
                "E0101", pat.span,
                f"a literal pattern does not match {display(subject)}",
            )
            return
        if isinstance(inner, ast.PVariant):
            variants = self.variants_of(subject)
            if variants is None:
                self.diags.error(
                    "E0101", pat.span,
                    f"{display(subject)} has no variants",
                )
                return
            names = [v for v, _ in variants]
            if inner.name not in names:
                self.diags.error(
                    "E0201", pat.span,
                    f"`{inner.name}` is not a variant of {display(subject)}",
                )
                return
            params = variants[names.index(inner.name)][1]
            if len(inner.args) != len(params):
                self.diags.error(
                    "E0101", pat.span,
                    f"`{inner.name}` takes {len(params)} payload"
                    f"{'s' if len(params) != 1 else ''}",
                )
            for sub, ptype in zip(inner.args, params):
                self.check_pattern(sub, ptype)
            return
        self.diags.error("E0101", pat.span, "unsupported pattern")

    def bind_pattern(self, pat: ast.PBind, subject: Type) -> None:
        span = self.ident_span_last(pat.span, pat.name)
        if pat.name in self.scopes[-1]:
            self.diags.error(
                "E0207", span,
                f"duplicate binding `{pat.name}` in one pattern",
            )
        if self.borrow_match and not copy_shaped(subject, self.program):
            self.diags.error(
                "E0412", pat.span,
                f"cannot move {display(subject)} out of a borrowed subject",
            )
        self.check_case(span, "binding", pat.name, upper=False)
        binding = Binding(
            self.program.new_uid(), pat.name, subject, "pattern", True,
            self.match_depth if contains_pointer(subject, self.program) else 0,
            span,
        )
        self.bindings.append(binding)
        self.program.pattern_bindings[id(pat)] = binding
        self.program.bindings[id(pat)] = binding
        self.scopes[-1][pat.name] = binding
        if not copy_shaped(subject, self.program) and not is_view_type(subject):
            pass

    def variants_of(self, t: Type):
        if isinstance(t, Enum):
            info = self.program.enumerations.get(t.name)
            return list(info.variants) if info else []
        if isinstance(t, Opt):
            return [("None", []), ("Some", [t.elem])]
        if isinstance(t, Res):
            return [("Ok", [t.ok]), ("Err", [t.err])]
        if t == BOOL:
            return [("false", []), ("true", [])]
        return None

    # ------------------------------------------------------------ expressions
    def record(self, expr: ast.Expr, t: Type, depth: int | None = None) -> Type:
        self.expr_types[id(expr)] = t
        self.depths[id(expr)] = 0 if depth is None else depth
        return t

    def check_expr(self, expr: ast.Expr, expected: Type | None) -> Type:
        if expr is None:
            return UNIT
        if isinstance(expr, ast.Paren):
            t = self.check_expr(expr.inner, expected)
            return self.record(expr, t, self.depths[id(expr.inner)])
        if isinstance(expr, ast.IntLit):
            return self.check_int_lit(expr, expected)
        if isinstance(expr, ast.FloatLit):
            self.diags.error("B0001", expr.span, "float literals are not in Cairn-0")
            return self.record(expr, Prim("f64"))
        if isinstance(expr, ast.StrLit):
            return self.record(expr, STR)
        if isinstance(expr, ast.ByteLit):
            return self.record(expr, U8)
        if isinstance(expr, ast.BoolLit):
            return self.record(expr, BOOL)
        if isinstance(expr, ast.UnitLit):
            return self.record(expr, UNIT)
        if isinstance(expr, ast.Name):
            return self.check_name(expr, expected)
        if isinstance(expr, ast.Field):
            return self.check_field(expr)
        if isinstance(expr, ast.Index):
            return self.check_index(expr)
        if isinstance(expr, ast.Call):
            return self.check_call(expr, expected)
        if isinstance(expr, ast.StructLit):
            return self.check_struct_lit(expr, expected)
        if isinstance(expr, ast.VariantLit):
            return self.check_variant_lit(expr, expected)
        if isinstance(expr, ast.ArrayLit):
            return self.check_array_lit(expr, expected)
        if isinstance(expr, ast.Unary):
            return self.check_unary(expr, expected)
        if isinstance(expr, ast.Binary):
            return self.check_binary(expr, expected)
        if isinstance(expr, ast.Cast):
            return self.check_cast(expr, expected)
        return self.record(expr, UNIT)

    def int_in_range(self, value: int, t: Type) -> bool:
        bits = int(t.name[1:])
        if t.name[0] == "i":
            return -(2 ** (bits - 1)) <= value <= 2 ** (bits - 1) - 1
        return 0 <= value <= 2 ** bits - 1

    def check_int_lit(self, expr: ast.IntLit, expected: Type | None) -> Type:
        if expected is not None and is_float(expected):
            self.diags.error("B0001", expr.span, "float literals are not in Cairn-0")
            return self.record(expr, expected)
        if expected is not None and is_integer(expected):
            if not self.int_in_range(expr.value, expected):
                self.diags.error(
                    "E0005", expr.span,
                    f"literal {expr.value} does not fit {expected.name}",
                )
            return self.record(expr, expected)
        if expected is None:
            self.diags.error(
                "E0101", expr.span,
                "this literal has no expected type",
            )
            return self.record(expr, I64)
        self.diags.error(
            "E0101", expr.span, f"expected {display(expected)}, found an integer"
        )
        return self.record(expr, I64)

    def check_name(self, expr: ast.Name, expected: Type | None = None) -> Type:
        binding = self.lookup_binding(expr.name)
        if binding is not None:
            if binding.uid in self.moved and not self.quiet:
                self.diags.error(
                    "E0410", expr.span, f"`{expr.name}` was moved already"
                )
            self.used.add(binding.uid)
            self.program.bindings[id(expr)] = binding
            depth = (
                binding.depth
                if contains_pointer(binding.type, self.program)
                else 0
            )
            return self.record(expr, binding.type, depth)
        const = self.lookup_const(self.cur_module, expr.name)
        if const is not None:
            self.program.const_refs[id(expr)] = const
            self.used_consts.add((const.module, const.name))
            return self.record(expr, const.type)
        fn = self.program.functions.get((self.cur_module, expr.name))
        if fn is not None:
            self.used_module(self.cur_module)
            self.program.fn_refs[id(expr)] = fn
            return self.record(
                expr, FnPtr(tuple(p.type for p in fn.params), fn.ret)
            )
        if expr.name[:1].isupper():
            # A bare uppercase name is a payload free variant constructor.
            node = ast.VariantLit(expr.span, expr.name, [])
            self.program.bare_variants[id(expr)] = node
            t = self.check_variant_lit(node, expected)
            return self.record(expr, t)
        self.diags.error("E0201", expr.span, f"unresolved name `{expr.name}`")
        return self.record(expr, UNIT)

    def check_field(self, expr: ast.Field) -> Type:
        base = self.check_expr(expr.base, None)
        depth = self.depths[id(unparen(expr.base))]
        if isinstance(base, Struct):
            info = self.program.structures.get(base.name)
            if info is not None:
                for name, ftype in info.fields:
                    if name == expr.name:
                        return self.record(
                            expr,
                            ftype,
                            depth
                            if contains_pointer(ftype, self.program)
                            else 0,
                        )
            self.diags.error(
                "E0201", self.ident_span_last(expr.span, expr.name),
                f"{display(base)} has no field `{expr.name}`",
            )
            return self.record(expr, UNIT)
        if isinstance(base, (Vec, Buf)):
            if expr.name in ("len", "cap"):
                return self.record(expr, U64)
            self.diags.error(
                "E0201", self.ident_span_last(expr.span, expr.name),
                f"{display(base)} has no field `{expr.name}`",
            )
            return self.record(expr, U64)
        if isinstance(base, Slice):
            if expr.name == "len":
                return self.record(expr, U64)
            self.diags.error(
                "E0201", self.ident_span_last(expr.span, expr.name),
                f"{display(base)} has no field `{expr.name}`",
            )
            return self.record(expr, U64)
        if isinstance(base, Str):
            if expr.name == "len":
                return self.record(expr, U64)
            self.diags.error(
                "E0201", self.ident_span_last(expr.span, expr.name),
                f"str has no field `{expr.name}`",
            )
            return self.record(expr, U64)
        if isinstance(base, Map):
            if expr.name == "len":
                return self.record(expr, U64)
            self.diags.error(
                "E0201", self.ident_span_last(expr.span, expr.name),
                f"{display(base)} has no field `{expr.name}`",
            )
            return self.record(expr, U64)
        self.diags.error(
            "E0201", self.ident_span_last(expr.span, expr.name),
            f"{display(base)} has no field `{expr.name}`",
        )
        return self.record(expr, UNIT)

    def check_index(self, expr: ast.Index) -> Type:
        base = self.check_expr(expr.base, None)
        depth = self.depths[id(unparen(expr.base))]
        index = self.check_expr(expr.index, U64)
        self.coerce(index, U64, expr.index.span)
        elem: Type | None = None
        if isinstance(base, Array):
            elem = base.elem
        elif isinstance(base, Vec):
            elem = base.elem
        elif isinstance(base, Slice):
            elem = base.elem
        elif isinstance(base, (Str, Buf)):
            elem = U8
        if elem is None:
            self.diags.error(
                "E0101", expr.base.span,
                f"{display(base)} cannot be indexed",
            )
            return self.record(expr, UNIT)
        result_depth = depth if contains_pointer(elem, self.program) else 0
        return self.record(expr, elem, result_depth)

    # ---------------------------------------------------------------- calls
    def check_call(self, call: ast.Call, expected: Type | None) -> Type:
        if call.module is not None:
            return self.check_qualified_call(call, expected)
        binding = self.lookup_binding(call.name)
        if binding is not None:
            if binding.uid in self.moved:
                self.diags.error(
                    "E0410", call.span, f"`{call.name}` was moved already"
                )
            self.used.add(binding.uid)
            self.program.bindings[id(call)] = binding
            return self.check_indirect(call, binding.type, binding)
        fn = self.program.functions.get((self.cur_module, call.name))
        if fn is not None:
            self.program.call_targets[id(call)] = Direct(fn)
            return self.check_direct(call, fn, expected)
        if call.name[:1].isupper():
            self.diags.error(
                "E0208", call.span,
                f"`{call.name}` is a type name, not a function",
            )
            return self.record(call, UNIT)
        self.diags.error("E0201", call.span, f"unresolved function `{call.name}`")
        for arg in call.args:
            self.check_expr(arg, None)
        return self.record(call, UNIT)

    def check_qualified_call(self, call: ast.Call, expected: Type | None) -> Type:
        module = call.module
        imported = self.imports.get(self.cur_module, set())
        if module not in imported:
            self.diags.error(
                "E0203", call.span,
                f"module `{module}` is used without `use {module};`",
            )
            for arg in call.args:
                self.check_expr(arg, None)
            return self.record(call, expected if expected is not None else UNIT)
        self.used_modules[self.cur_module].add(module)
        if module in self.excluded:
            for arg in call.args:
                self.check_expr(arg, None)
            return self.record(call, expected if expected is not None else I64)
        if library.is_builtin_module(module):
            return self.check_builtin(call, module, expected)
        fn = self.program.functions.get((module, call.name))
        if fn is None:
            self.diags.error(
                "E0201",
                self.ident_span_last(call.span, call.name),
                f"module `{module}` has no function `{call.name}`",
            )
            for arg in call.args:
                self.check_expr(arg, None)
            return self.record(call, UNIT)
        self.program.call_targets[id(call)] = Direct(fn)
        return self.check_direct(call, fn, expected)

    def check_direct(
        self, call: ast.Call, fn: FuncInfo, expected: Type | None
    ) -> Type:
        if len(call.args) != len(fn.params):
            self.diags.error(
                "E0101", call.span,
                f"`{fn.name}` takes {len(fn.params)} argument"
                f"{'s' if len(fn.params) != 1 else ''}, got {len(call.args)}",
            )
        roots: list[tuple[str, str, Span]] = []
        for i, arg in enumerate(call.args):
            if i < len(fn.params):
                self.check_argument(
                    arg, fn.params[i].type, fn.params[i].mode, roots
                )
            else:
                self.check_expr(arg, None)
        self.exclusive(roots)
        depth = self.depth if contains_pointer(fn.ret, self.program) else 0
        return self.record(call, fn.ret, depth)

    def check_indirect(
        self, call: ast.Call, callee: Type, binding: Binding | None
    ) -> Type:
        if not isinstance(callee, FnPtr):
            self.diags.error(
                "E0107", call.span,
                f"{display(callee)} is not a function pointer",
            )
            for arg in call.args:
                self.check_expr(arg, None)
            return self.record(call, UNIT)
        if len(call.args) != len(callee.params):
            self.diags.error(
                "E0107", call.span,
                f"function pointer takes {len(callee.params)} argument"
                f"{'s' if len(callee.params) != 1 else ''}, got {len(call.args)}",
            )
        roots: list[tuple[str, str, Span]] = []
        for i, arg in enumerate(call.args):
            if i < len(callee.params):
                self.check_argument(arg, callee.params[i], "", roots)
            else:
                self.check_expr(arg, None)
        self.exclusive(roots)
        self.program.call_targets[id(call)] = Indirect(callee)
        depth = self.depth if contains_pointer(callee.ret, self.program) else 0
        return self.record(call, callee.ret, depth)

    def check_builtin(
        self, call: ast.Call, module: str, expected: Type | None
    ) -> Type:
        hints = [self.probe(arg) for arg in call.args]
        try:
            sig = library.resolve(module, call.name, hints, expected)
        except library.BuiltinError as err:
            span = call.span
            if err.index is not None and err.index < len(call.args):
                span = call.args[err.index].span
            self.diags.error(err.code, span, err.message)
            for i, arg in enumerate(call.args):
                if i != err.index:
                    self.check_expr(arg, None)
            return self.record(call, expected if expected is not None else UNIT)
        if sig is None:
            self.diags.error(
                "E0201",
                self.ident_span_last(call.span, call.name),
                f"`{module}.{call.name}` is not in the Cairn-0 library",
            )
            for arg in call.args:
                self.check_expr(arg, None)
            return self.record(call, UNIT)
        if sig.copies is not None and not copy_shaped(sig.copies, self.program):
            self.diags.error(
                "E0412", call.span,
                f"`{module}.{call.name}` copies {display(sig.copies)}, "
                "which is affine",
            )
        roots: list[tuple[str, str, Span]] = []
        # Growth allocates in the current region, so a container that is
        # shallower than the caller would be left pointing into memory the
        # region frees. These builtins keep the equal depth rule.
        allocating = f"{module}.{call.name}" in library.ALLOCATING_MUT
        for i, arg in enumerate(call.args):
            if i < len(sig.params):
                self.check_argument(
                    arg,
                    sig.params[i].type,
                    sig.params[i].mode,
                    roots,
                    enforce_depth=allocating,
                )
            else:
                self.check_expr(arg, None)
        self.exclusive(roots)
        self.builtin_depths(module, call.name, call)
        self.program.call_targets[id(call)] = Builtin(module, call.name, sig.inst)
        self.program.builtin_signatures[id(call)] = sig
        depth = self.depth if contains_pointer(sig.ret, self.program) else 0
        if module == "str" and call.name == "sub" and call.args:
            # The result points into the source string, not into the caller's
            # current region.
            depth = self.depths.get(id(unparen(call.args[0])), depth)
        return self.record(call, sig.ret, depth)

    def check_argument(
        self,
        arg: ast.Expr,
        param: Type,
        mode: str,
        roots: list[tuple[str, str, Span]],
        enforce_depth: bool = True,
    ) -> None:
        marker = getattr(arg, "arg_mode", None)
        if mode == "mut" and marker != "mut":
            self.diags.error(
                "E0101", arg.span,
                "a `mut` parameter needs a `mut` argument marker",
            )
        elif mode != "mut" and marker == "mut":
            self.diags.error(
                "E0101", arg.span,
                "`mut` marker on an argument that is not a `mut` parameter",
            )
        elif marker == "view" and mode != "view" and not isinstance(param, Slice):
            self.diags.error(
                "E0101", arg.span,
                "`view` marker on an argument that is not a view or slice",
            )
        place = place_of(arg)
        if mode == "mut":
            if place is None:
                self.diags.error(
                    "E0101", arg.span, "a `mut` argument must be a place"
                )
                self.check_expr(arg, param)
                return
            actual = self.check_expr(place, None)
            self.coerce(actual, param, arg.span)
            if not self.place_mutable(place):
                self.diags.error(
                    "E0311", arg.span,
                    "a `mut` argument must be a mutable place",
                )
            if (
                enforce_depth
                and self.depths.get(id(unparen(place)), 0) != self.depth
            ):
                self.diags.error(
                    "E0302", arg.span,
                    "a `mut` argument must live at the current depth",
                )
            name = root_name(place)
            if name is not None:
                roots.append(("mut", name, arg.span))
            return
        if mode == "view":
            if place is None:
                if isinstance(param, Slice):
                    # A []T is read only, so a Buf, str, or literal may be
                    # viewed directly; codegen builds the {data, len} pair.
                    actual = self.check_expr(arg, param)
                    self.coerce(actual, param, arg.span)
                    return
                self.diags.error(
                    "E0101", arg.span, "a view argument must be a place"
                )
                self.check_expr(arg, param)
                return
            actual = self.check_expr(place, None)
            if isinstance(param, Slice) and not isinstance(actual, Slice):
                self.coerce_slice(actual, param, arg.span)
            else:
                self.coerce(actual, param, arg.span)
            name = root_name(place)
            if name is not None:
                roots.append(("view", name, arg.span))
            return
        if isinstance(param, Slice):
            if place is not None:
                actual = self.check_expr(place, None)
                if self.slice_ok(actual, param):
                    name = root_name(place)
                    if name is not None:
                        roots.append(("view", name, arg.span))
                    return
                self.coerce_slice(actual, param, arg.span)
                return
        actual = self.check_expr(arg, param)
        self.coerce(actual, param, arg.span)
        self.consume(arg, actual)

    def slice_ok(self, actual: Type, param: Slice) -> bool:
        if isinstance(actual, Slice):
            return actual.elem == param.elem
        if isinstance(actual, Vec):
            return actual.elem == param.elem
        if isinstance(actual, Array):
            return actual.elem == param.elem
        if isinstance(actual, (Buf, Str)):
            return param.elem == U8
        return False

    def coerce_slice(self, actual: Type, param: Slice, span: Span) -> None:
        if not self.slice_ok(actual, param):
            elem = None
            if isinstance(actual, (Slice, Vec, Array)):
                elem = actual.elem
            if elem is not None and is_integer(elem) and is_integer(param.elem):
                self.diags.error(
                    "E0102", span,
                    f"expected {display(param)}, found {display(actual)}",
                )
            else:
                self.diags.error(
                    "E0101", span, f"expected {display(param)}, found {display(actual)}"
                )

    def builtin_depths(self, module: str, name: str, call: ast.Call) -> None:
        """Where a builtin stores a value, the store must not reach deeper.

        A builtin with no store (clear, pop, remove, take, reserve, del, sort)
        has no depth rule beyond the mutability of its place. A user function
        keeps the conservative equal depth rule in check_argument.
        """
        args = call.args

        def depth(i: int) -> int:
            return self.depths.get(id(unparen(args[i])), 0)

        key = f"{module}.{name}"
        if key == "mem.copy" and len(args) > 1:
            self.store_depth(depth(1), depth(0), args[1].span)
        elif key == "mem.fill" and len(args) > 1:
            self.store_depth(depth(1), depth(0), args[1].span)
        elif key == "mem.swap" and len(args) > 1:
            if depth(0) != depth(1):
                self.diags.error(
                    "E0302", args[1].span,
                    "two `mut` arguments of mem.swap must live at the "
                    "same depth",
                )

    def store_depth(self, value: int, place: int, span: Span) -> None:
        if value > place:
            self.diags.error(
                "E0302", span,
                f"value at depth {value} stored into a container at "
                f"depth {place}",
            )

    def exclusive(self, roots: list[tuple[str, str, Span]]) -> None:
        for i in range(len(roots)):
            for j in range(i + 1, len(roots)):
                a, b = roots[i], roots[j]
                if a[1] != b[1]:
                    continue
                if a[0] == "mut" and b[0] == "mut":
                    self.diags.error(
                        "E0401", b[2],
                        f"two `mut` arguments reach `{a[1]}` in one call",
                    )
                elif "mut" in (a[0], b[0]):
                    self.diags.error(
                        "E0402", b[2],
                        f"a `mut` argument and a view of `{a[1]}` in one call",
                    )

    # ---------------------------------------------------------- constructors
    def check_struct_lit(self, expr: ast.StructLit, expected: Type | None) -> Type:
        info = self.program.structures.get(expr.name)
        if info is None:
            if expr.name in self.program.enumerations:
                self.diags.error(
                    "E0101", expr.span,
                    f"`{expr.name}` is an enum, not a struct",
                )
            else:
                self.diags.error(
                    "E0201", expr.span, f"unresolved struct `{expr.name}`"
                )
            for init in expr.fields:
                self.check_expr(init.value, None)
            return self.record(expr, UNIT)
        if expected is not None and expected != Struct(expr.name):
            self.diags.error(
                "E0101", expr.span,
                f"expected {display(expected)}, found {expr.name}",
            )
        declared = {name: t for name, t in info.fields}
        seen: set[str] = set()
        depth = 0
        for init in expr.fields:
            name = init.name
            if name is None and isinstance(unparen(init.value), ast.Name):
                name = unparen(init.value).name
            if name is None:
                self.diags.error(
                    "E0101", init.span, "shorthand field needs a name"
                )
                self.check_expr(init.value, None)
                continue
            if name in seen:
                self.diags.error(
                    "E0207", init.span, f"duplicate field `{name}`"
                )
                continue
            seen.add(name)
            ftype = declared.get(name)
            if ftype is None:
                self.diags.error(
                    "E0201", init.span, f"{expr.name} has no field `{name}`"
                )
                self.check_expr(init.value, None)
                continue
            actual = self.check_expr(init.value, ftype)
            self.coerce(actual, ftype, init.value.span)
            self.consume(init.value, ftype)
            depth = max(depth, self.depths.get(id(unparen(init.value)), 0))
        for name, _ in info.fields:
            if name not in seen:
                self.diags.error(
                    "E0101", expr.span, f"missing field `{name}`"
                )
        return self.record(expr, Struct(expr.name), depth)

    def check_variant_lit(
        self, expr: ast.VariantLit, expected: Type | None
    ) -> Type:
        if not expr.args:
            # A bare uppercase name still resolves to a binding, constant, or
            # function so one case rule error does not cascade.
            binding = self.lookup_binding(expr.name)
            if binding is not None:
                self.used.add(binding.uid)
                self.program.variant_refs[id(expr)] = binding
                return self.record(expr, binding.type, binding.depth)
            const = self.lookup_const(self.cur_module, expr.name)
            if const is not None:
                self.used_consts.add((const.module, const.name))
                self.program.variant_refs[id(expr)] = const
                return self.record(expr, const.type)
            fn = self.program.functions.get((self.cur_module, expr.name))
            if fn is not None:
                self.program.variant_refs[id(expr)] = fn
                return self.record(
                    expr, FnPtr(tuple(p.type for p in fn.params), fn.ret)
                )
        if expected is None:
            self.diags.error(
                "E0101", expr.span,
                f"`{expr.name}` needs an expected type",
            )
            for arg in expr.args:
                self.check_expr(arg, None)
            return self.record(expr, UNIT)
        variants = self.variants_of(expected)
        if variants is None or expected == BOOL:
            self.diags.error(
                "E0101", expr.span,
                f"`{expr.name}` is not a variant of {display(expected)}",
            )
            for arg in expr.args:
                self.check_expr(arg, None)
            return self.record(expr, expected)
        names = [v for v, _ in variants]
        if expr.name not in names:
            self.diags.error(
                "E0201", expr.span,
                f"`{expr.name}` is not a variant of {display(expected)}",
            )
            for arg in expr.args:
                self.check_expr(arg, None)
            return self.record(expr, expected)
        params = variants[names.index(expr.name)][1]
        if len(params) != len(expr.args):
            self.diags.error(
                "E0101", expr.span,
                f"`{expr.name}` takes {len(params)} argument"
                f"{'s' if len(params) != 1 else ''}, got {len(expr.args)}",
            )
        depth = 0
        for i, arg in enumerate(expr.args):
            if i < len(params):
                actual = self.check_expr(arg, params[i])
                self.coerce(actual, params[i], arg.span)
                self.consume(arg, params[i])
                depth = max(depth, self.depths.get(id(unparen(arg)), 0))
            else:
                self.check_expr(arg, None)
        return self.record(expr, expected, depth)

    def check_array_lit(self, expr: ast.ArrayLit, expected: Type | None) -> Type:
        if expected is None or not isinstance(expected, Array):
            self.diags.error(
                "E0101", expr.span,
                "an array literal needs an array expected type",
            )
            for item in expr.elems:
                self.check_expr(item, None)
            if expr.repeat is not None:
                self.check_expr(expr.repeat[0], None)
                self.check_expr(expr.repeat[1], None)
            return self.record(expr, expected if expected is not None else UNIT)
        depth = 0
        if expr.repeat is not None:
            value, count = expr.repeat
            actual = self.check_expr(value, expected.elem)
            self.coerce(actual, expected.elem, value.span)
            if not copy_shaped(expected.elem, self.program):
                self.diags.error(
                    "E0412", value.span,
                    "an array repeat needs a copy-shaped value",
                )
            total = self.eval_count(count)
            if total is not None and total != expected.n:
                self.diags.error(
                    "E0104", expr.span,
                    f"array repeat length {total} does not match {expected.n}",
                )
            depth = self.depths.get(id(unparen(value)), 0)
        else:
            if len(expr.elems) != expected.n:
                self.diags.error(
                    "E0104", expr.span,
                    f"array literal has {len(expr.elems)} element"
                    f"{'s' if len(expr.elems) != 1 else ''}, expected {expected.n}",
                )
            for item in expr.elems:
                actual = self.check_expr(item, expected.elem)
                self.coerce(actual, expected.elem, item.span)
                self.consume(item, expected.elem)
                depth = max(depth, self.depths.get(id(unparen(item)), 0))
        return self.record(expr, expected, depth)

    def eval_count(self, expr: ast.Expr) -> int | None:
        inner = unparen(expr)
        if isinstance(inner, ast.IntLit):
            return inner.value
        if isinstance(inner, ast.Name):
            info = self.lookup_const(self.cur_module, inner.name)
            if info is not None and isinstance(info.value, int):
                self.used_consts.add((info.module, info.name))
                return info.value
        return None

    # ------------------------------------------------------------- operators
    def check_unary(self, expr: ast.Unary, expected: Type | None) -> Type:
        if expr.op == "not":
            actual = self.check_expr(expr.operand, BOOL)
            self.coerce(actual, BOOL, expr.operand.span)
            return self.record(expr, BOOL)
        inner = unparen(expr.operand)
        if (
            expr.op == "-"
            and isinstance(inner, ast.IntLit)
            and expected is not None
            and is_integer(expected)
        ):
            self.record(inner, expected)
            self.record(expr, expected, 0)
            if expected.name[0] == "u":
                self.diags.error(
                    "E0101", expr.span,
                    f"unary `-` is not defined on {expected.name}",
                )
                return expected
            value = -inner.value
            if not self.int_in_range(value, expected):
                self.diags.error(
                    "E0005", expr.operand.span,
                    f"literal {value} does not fit {expected.name}",
                )
            return expected
        actual = self.check_expr(expr.operand, expected)
        if is_float(actual):
            self.diags.error(
                "B0001", expr.span, "float arithmetic is not in Cairn-0"
            )
            return self.record(expr, I64)
        if not is_integer(actual):
            self.diags.error(
                "E0101", expr.span,
                f"`{expr.op}` needs an integer, found {display(actual)}",
            )
            return self.record(expr, I64)
        if expr.op == "-" and actual.name[0] == "u":
            self.diags.error(
                "E0101", expr.span,
                f"unary `-` is not defined on {actual.name}",
            )
        return self.record(expr, actual)

    def check_binary(self, expr: ast.Binary, expected: Type | None) -> Type:
        op = expr.op
        if op in ("and", "or"):
            left = self.check_expr(expr.left, BOOL)
            self.coerce(left, BOOL, expr.left.span)
            right = self.check_expr(expr.right, BOOL)
            self.coerce(right, BOOL, expr.right.span)
            return self.record(expr, BOOL)
        if op in ("==", "!=", "<", "<=", ">", ">="):
            left, right = self.operands(expr, None)
            if is_float(left) or is_float(right):
                self.diags.error(
                    "B0001", expr.span, "float comparison is not in Cairn-0"
                )
                return self.record(expr, BOOL)
            if op in ("<", "<=", ">", ">=") and (
                left == BOOL or right == BOOL
            ):
                self.diags.error(
                    "E0101", expr.span,
                    f"`{op}` is not defined on bool",
                )
                return self.record(expr, BOOL)
            if not (
                (is_integer(left) and is_integer(right)) or left == right == BOOL
            ):
                self.diags.error(
                    "E0101", expr.span,
                    f"`{op}` is not defined on {display(left)}",
                )
            elif left != right:
                self.diags.error(
                    "E0102", expr.span,
                    f"`{op}` needs one type, found {display(left)} and {display(right)}",
                )
            return self.record(expr, BOOL)
        left, right = self.operands(expr, expected)
        result = left
        if is_float(left) or is_float(right):
            self.diags.error(
                "B0001", expr.span, "float arithmetic is not in Cairn-0"
            )
            return self.record(expr, I64)
        if isinstance(left, Prim) and left.name == "bool":
            self.diags.error(
                "E0101", expr.span, f"`{op}` is not defined on bool"
            )
            return self.record(expr, BOOL)
        if not is_integer(left) or not is_integer(right):
            self.diags.error(
                "E0101", expr.span,
                f"`{op}` is not defined on {display(left)}",
            )
            return self.record(expr, left if is_integer(left) else I64)
        if left != right:
            self.diags.error(
                "E0102", expr.span,
                f"`{op}` needs one type, found {display(left)} and {display(right)}",
            )
        return self.record(expr, result)

    def operands(
        self, expr: ast.Binary, expected: Type | None
    ) -> tuple[Type, Type]:
        left_lit = isinstance(unparen(expr.left), (ast.IntLit, ast.FloatLit))
        right_lit = isinstance(unparen(expr.right), (ast.IntLit, ast.FloatLit))
        if expected is None and left_lit and not right_lit:
            right = self.check_expr(expr.right, None)
            left = self.check_expr(expr.left, right)
            return left, right
        left = self.check_expr(expr.left, expected)
        right = self.check_expr(expr.right, expected if expected is not None else left)
        return left, right

    def check_cast(self, expr: ast.Cast, expected: Type | None) -> Type:
        target = self.resolve_type(expr.type, self.cur_module)
        actual = self.check_expr(expr.value, target)
        if is_float(actual) or is_float(target):
            self.diags.error("B0001", expr.span, "float casts are not in Cairn-0")
            return self.record(expr, target)
        ok = (is_integer(actual) and is_integer(target)) or (
            (actual == BOOL and target == U8) or (actual == U8 and target == BOOL)
        )
        if not ok:
            self.diags.error(
                "E0103", expr.span,
                f"cannot cast {display(actual)} to {display(target)}",
            )
        return self.record(expr, target)

    # ------------------------------------------------------------- utilities
    def coerce(self, actual: Type, expected: Type, span: Span) -> None:
        if expected is None:
            return
        if actual == expected:
            return
        if isinstance(actual, Prim) and isinstance(expected, Prim):
            if is_float(actual) or is_float(expected):
                return
        if isinstance(actual, FnPtr) and isinstance(expected, FnPtr):
            if len(actual.params) != len(expected.params):
                self.diags.error(
                    "E0107", span, "function pointer arity mismatch"
                )
            else:
                self.diags.error(
                    "E0107", span, "function pointer type mismatch"
                )
            return
        if isinstance(actual, Prim) and isinstance(expected, Prim):
            if is_integer(actual) and is_integer(expected):
                self.diags.error(
                    "E0102", span,
                    f"expected {display(expected)}, found {display(actual)}",
                )
                return
            if actual == UNIT:
                self.diags.error(
                    "E0106", span, "`unit` used where a value is required"
                )
                return
        if isinstance(expected, Slice):
            if self.slice_ok(actual, expected):
                return
        if isinstance(expected, View) and actual == expected.inner:
            return
        if isinstance(actual, View) and actual.inner == expected:
            return
        self.diags.error(
            "E0101", span, f"expected {display(expected)}, found {display(actual)}"
        )

    def consume(self, expr: ast.Expr, t: Type) -> None:
        """A value position: copy-shaped copies, affine moves, and holes are errors."""
        if isinstance(t, View) or is_view_type(t):
            return
        if copy_shaped(t, self.program):
            return
        inner = unparen(expr)
        if self.is_borrow(inner):
            self.diags.error(
                "E0412", expr.span,
                f"cannot copy {display(t)} out of a borrow",
            )
            return
        if isinstance(inner, ast.Name):
            binding = self.program.bindings.get(id(inner))
            if binding is not None and binding.decl in (
                "local", "param", "pattern"
            ):
                self.moved.add(binding.uid)
            return
        place = place_of(inner)
        if place is not None:
            if isinstance(unparen(place), ast.Index):
                self.diags.error(
                    "E0412", expr.span,
                    f"cannot copy {display(t)} out of an element",
                )
            else:
                self.diags.error(
                    "E0411", expr.span,
                    f"cannot move {display(t)} out of a field",
                )

    def check_store_depth(self, expr: ast.Expr, dest: int, code: str) -> None:
        source = self.depths.get(id(unparen(expr)), 0)
        if source > dest:
            self.diags.error(
                code, expr.span,
                f"value at depth {source} stored into a depth {dest} place",
            )

    def probe(self, expr: ast.Expr) -> Type | None:
        expr = unparen(expr)
        if isinstance(expr, ast.StrLit):
            return STR
        if isinstance(expr, ast.BoolLit):
            return BOOL
        if isinstance(expr, ast.ByteLit):
            return U8
        if isinstance(expr, ast.UnitLit):
            return UNIT
        if isinstance(expr, ast.IntLit):
            return None
        if isinstance(expr, ast.FloatLit):
            return Prim("f64")
        if isinstance(expr, ast.Name):
            binding = self.lookup_binding(expr.name)
            if binding is not None:
                return binding.type
            const = self.lookup_const(self.cur_module, expr.name)
            if const is not None:
                return const.type
            fn = self.program.functions.get((self.cur_module, expr.name))
            if fn is not None:
                return FnPtr(tuple(p.type for p in fn.params), fn.ret)
            return None
        if isinstance(expr, ast.Field):
            base = self.probe(expr.base)
            if isinstance(base, Struct):
                for name, ftype in self.program.struct_fields(base.name):
                    if name == expr.name:
                        return ftype
            if isinstance(base, (Vec, Buf, Slice, Str, Map)) and expr.name in (
                "len",
                "cap",
            ):
                return U64
            return None
        if isinstance(expr, ast.Index):
            base = self.probe(expr.base)
            if isinstance(base, (Array, Vec, Slice)):
                return base.elem
            if isinstance(base, (Str, Buf)):
                return U8
            return None
        if isinstance(expr, ast.Cast):
            return self.resolve_type(expr.type, self.cur_module)
        if isinstance(expr, ast.StructLit):
            if expr.name in self.program.structures:
                return Struct(expr.name)
            return None
        if isinstance(expr, ast.VariantLit):
            if not expr.args:
                binding = self.lookup_binding(expr.name)
                if binding is not None:
                    return binding.type
                const = self.lookup_const(self.cur_module, expr.name)
                if const is not None:
                    return const.type
                fn = self.program.functions.get((self.cur_module, expr.name))
                if fn is not None:
                    return FnPtr(tuple(p.type for p in fn.params), fn.ret)
            return None
        if isinstance(expr, ast.Unary):
            return BOOL if expr.op == "not" else self.probe(expr.operand)
        if isinstance(expr, ast.Binary):
            if expr.op in ("and", "or", "==", "!=", "<", "<=", ">", ">="):
                return BOOL
            return self.probe(expr.left) or self.probe(expr.right)
        if isinstance(expr, ast.Call):
            if expr.module is not None:
                if expr.module not in self.imports.get(self.cur_module, set()):
                    return None
                if library.is_builtin_module(expr.module):
                    hints = [self.probe(a) for a in expr.args]
                    try:
                        sig = library.resolve(expr.module, expr.name, hints, None)
                    except library.BuiltinError:
                        return None
                    return sig.ret if sig is not None else None
                fn = self.program.functions.get((expr.module, expr.name))
                return fn.ret if fn is not None else None
            binding = self.lookup_binding(expr.name)
            if binding is not None:
                return binding.type.ret if isinstance(binding.type, FnPtr) else None
            fn = self.program.functions.get((self.cur_module, expr.name))
            return fn.ret if fn is not None else None
        if isinstance(expr, ast.ArrayLit):
            return None
        return None

    def lookup_binding(self, name: str) -> Binding | None:
        for scope in reversed(self.scopes):
            binding = scope.get(name)
            if binding is not None:
                return binding
        return None

    def used_module(self, leaf: str) -> None:
        self.used_modules.setdefault(leaf, set())

    def check_case(
        self, span: Span, kind: str, name: str, upper: bool
    ) -> None:
        if not name:
            return
        first = name[0]
        if upper and not first.isupper():
            self.diags.error(
                "E0208",
                self.ident_span(span, kind, name),
                f"{kind} name `{name}` must start with an uppercase letter",
            )
        elif not upper and first.isupper():
            self.diags.error(
                "E0208",
                self.ident_span(span, kind, name),
                f"{kind} name `{name}` must start with a lowercase letter",
            )

    # ----------------------------------------------------------------- spans
    def ident_span(self, span: Span, keyword: str | None, name: str) -> Span:
        source = self.diags.sources.get(span.file)
        if source is None:
            return span
        text = source.text
        lo = max(0, span.start)
        hi = min(len(text), span.end)
        start = lo
        if keyword is not None:
            at = text.find(keyword, lo - 1, hi)
            if at >= 0:
                start = at + len(keyword)
        for match in IDENT_RE.finditer(text, start, hi):
            if match.group(0) == name:
                return Span(span.file, match.start(), match.end())
        return span

    def ident_span_last(self, span: Span, name: str) -> Span:
        source = self.diags.sources.get(span.file)
        if source is None:
            return span
        text = source.text
        lo = max(0, span.start)
        hi = min(len(text), span.end)
        best: Span | None = None
        for match in IDENT_RE.finditer(text, lo, hi):
            if match.group(0) == name:
                best = Span(span.file, match.start(), match.end())
        return best or self.ident_span(span, None, name)
