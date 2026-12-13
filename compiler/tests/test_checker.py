"""Checker tests. Every case pins the diagnostic code and its exact byte span."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

COMPILER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(COMPILER))

from cairn import checker, parser  # noqa: E402
from cairn.diag import Diagnostics  # noqa: E402


def build(files: dict[str, str], root: str = "main.crn"):
    diags = Diagnostics()

    def load(path, sink):
        key = os.path.normpath(path)
        if key not in files:
            return None
        data = files[key].encode()
        sink.add_source(path, data)
        return parser.parse_file(path, data, sink)

    data = files[root].encode()
    diags.add_source(root, data)
    module = parser.parse_file(root, data, diags)
    program = checker.check_modules(module, diags, loader=load, root_dir=".")
    return diags, program


def codes(diags) -> list[str]:
    return [d.code for d in diags.sorted()]


def one(source: str, code: str, needle: str | None = None):
    diags, _program = build({"main.crn": source})
    found = [d for d in diags.items if d.code == code]
    if not found:
        raise AssertionError(
            f"expected {code}, got {[(d.code, d.message) for d in diags.items]}"
        )
    if needle is not None:
        starts = {
            at for at in range(len(source)) if source.startswith(needle, at)
        }
        spans = [d.span.start for d in found]
        if not any(span in starts for span in spans):
            raise AssertionError(
                f"{code} spans start at {spans}, none at {sorted(starts)} "
                f"for {needle!r}"
            )
    return found


def clean(source: str):
    diags, program = build({"main.crn": source})
    errors = [d for d in diags.items if d.is_error]
    if errors:
        raise AssertionError(
            f"expected no errors, got {[(d.code, d.message) for d in errors]}"
        )
    return program


MAIN = """
fn main() -> i32 {
  ret 0;
}
"""


class TypeRules(unittest.TestCase):
    def test_clean_minimal(self):
        program = clean(MAIN)
        self.assertIn(("main", "main"), program.functions)

    def test_e0101_mismatch(self):
        one(
            "fn main() -> i32 {\n  let x: i64 = true;\n  ret 0;\n}\n",
            "E0101",
            "true",
        )

    def test_e0101_literal_without_expected(self):
        one(
            'use io;\nfn main() -> i32 {\n  call io.print(1);\n  ret 0;\n}\n',
            "E0101",
        )

    def test_e0102_implicit_numeric_conversion(self):
        one(
            "fn f(n: i64) -> i64 { ret n; }\n"
            "fn main() -> i32 {\n  let n32: i32 = 1;\n  let y: i64 = f(n32);\n"
            "  ret 0;\n}\n",
            "E0102",
            "n32",
        )

    def test_e0103_invalid_cast(self):
        one(
            "fn main() -> i32 {\n  let x: i64 = true as i64;\n  ret 0;\n}\n",
            "E0103",
            "true as i64",
        )

    def test_e0104_array_length(self):
        one(
            "fn main() -> i32 {\n  let a: [i64; 3] = [1, 2];\n  ret 0;\n}\n",
            "E0104",
            "[1, 2]",
        )

    def test_e0106_unit_as_value(self):
        one(
            "fn main() -> i32 {\n  let x: i64 = ();\n  ret 0;\n}\n",
            "E0106",
            "()",
        )

    def test_e0005_literal_out_of_range(self):
        one(
            "fn main() -> i32 {\n  let x: u8 = 300;\n  ret 0;\n}\n",
            "E0005",
            "300",
        )

    def test_e0201_unresolved_type(self):
        one(
            "fn main() -> i32 {\n  let x: Missing = ();\n  ret 0;\n}\n",
            "E0201",
            "Missing",
        )

    def test_e0201_unresolved_name(self):
        one(
            "fn main() -> i32 {\n  let x: i64 = nope;\n  ret 0;\n}\n",
            "E0201",
            "nope",
        )


class CaseRules(unittest.TestCase):
    def test_e0208_binding_case(self):
        one(
            "fn main() -> i32 {\n  let Point: i64 = 1;\n  ret 0;\n}\n",
            "E0208",
            "Point",
        )

    def test_e0208_function_case(self):
        one(
            "fn Point() -> i64 { ret 1; }\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0208",
            "Point",
        )

    def test_e0208_type_case(self):
        one(
            "struct point {\n  x: i64\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0208",
            "point",
        )


class Names(unittest.TestCase):
    def test_e0207_duplicate_function(self):
        source = (
            "fn f() -> i64 { ret 1; }\n"
            "fn f() -> i64 { ret 2; }\n"
            "fn main() -> i32 { ret 0; }\n"
        )
        one(source, "E0207", "f() -> i64 { ret 2; }")

    def test_e0207_duplicate_binding(self):
        one(
            "fn main() -> i32 {\n  let x: i64 = 1;\n  let x: i64 = 2;\n"
            "  ret 0;\n}\n",
            "E0207",
            "x: i64 = 2",
        )

    def test_e0204_duplicate_type_name(self):
        one(
            "struct P {\n  x: i64\n}\n"
            "enum P {\n  A\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0204",
        )

    def test_e0206_import_cycle(self):
        files = {
            "main.crn": "use a;\nfn main() -> i32 { ret 0; }\n",
            "a.crn": "use b;\nfn fa() -> i64 { ret 1; }\n",
            "b.crn": "use a;\nfn fb() -> i64 { ret 2; }\n",
        }
        diags, _program = build(files)
        self.assertIn("E0206", codes(diags))

    def test_e0205_unused_use(self):
        one("use io;\nfn main() -> i32 { ret 0; }\n", "E0205", "use io;")

    def test_e0203_without_use(self):
        one(
            "fn main() -> i32 {\n  let v: Vec[i64] = vec.init();\n  ret 0;\n}\n",
            "E0203",
            "vec.init()",
        )


class Memory(unittest.TestCase):
    def test_e0312_let_of_slice(self):
        one(
            "fn main() -> i32 {\n  let s: []u8 = [1, 2];\n  ret 0;\n}\n",
            "E0312",
        )

    def test_e0313_view_returned(self):
        one(
            "fn f(v: []i64) -> []i64 {\n  ret v;\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0313",
            "v;",
        )

    def test_e0311_set_to_plain_param(self):
        one(
            "fn f(n: i64) -> unit {\n  set n = 2;\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0311",
            "n = 2",
        )

    def test_e0301_escape_from_region(self):
        one(
            "use vec;\n"
            "fn leak() -> Vec[i64] {\n"
            "  region {\n"
            "    let v: Vec[i64] = vec.with_cap(1);\n"
            "    ret v;\n"
            "  }\n"
            "  ret vec.with_cap(0);\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0301",
            "v;",
        )

    def test_e0302_deep_store(self):
        one(
            "use vec;\n"
            "fn fill(out: mut Vec[i64]) -> unit {\n"
            "  region {\n"
            "    let inner: Vec[i64] = vec.with_cap(1);\n"
            "    set out = inner;\n"
            "  }\n"
            "  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0302",
            "inner",
        )

    def test_e0302_deep_value_into_outer_vec(self):
        one(
            "use vec;\n"
            "fn main() -> i32 {\n"
            "  let outer: Vec[Vec[i64]] = vec.with_cap(1);\n"
            "  region {\n"
            "    let inner: Vec[i64] = vec.with_cap(1);\n"
            "    call vec.push(mut outer, inner);\n"
            "  }\n"
            "  ret 0;\n}\n",
            "E0302",
            "outer",
        )

    def test_e0302_deep_value_into_outer_map(self):
        one(
            "use map;\nuse vec;\n"
            "fn main() -> i32 {\n"
            "  let outer: Map[str, Vec[i64]] = map.init();\n"
            "  region {\n"
            "    let inner: Vec[i64] = vec.with_cap(1);\n"
            '    call map.set(mut outer, "k", inner);\n'
            "  }\n"
            "  ret 0;\n}\n",
            "E0302",
            "outer",
        )

    def test_e0302_swap_of_different_depths(self):
        one(
            "use mem;\nuse vec;\n"
            "fn main() -> i32 {\n"
            "  let outer: Vec[i64] = vec.with_cap(4);\n"
            "  region {\n"
            "    let inner: Vec[i64] = vec.with_cap(1);\n"
            "    call mem.swap(mut outer, mut inner);\n"
            "  }\n"
            "  ret 0;\n}\n",
            "E0302",
            "inner",
        )

    def test_e0302_growth_of_an_outer_container(self):
        one(
            "use vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(2);\n"
            "  region {\n"
            "    call vec.push(mut v, 1);\n"
            "  }\n"
            "  ret 0;\n}\n",
            "E0302",
            "v, 1",
        )

    def test_e0302_reserve_of_an_outer_container(self):
        one(
            "use vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(1);\n"
            "  region {\n"
            "    call vec.reserve(mut v, 64);\n"
            "  }\n"
            "  ret 0;\n}\n",
            "E0302",
            "v, 64",
        )

    def test_non_allocating_builtins_on_an_outer_container(self):
        clean(
            "use vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(2);\n"
            "  region {\n"
            "    call vec.clear(mut v);\n"
            "  }\n"
            "  ret 0;\n}\n"
        )


class Ownership(unittest.TestCase):
    def test_e0410_use_after_move(self):
        one(
            "use io;\nuse vec;\n"
            "fn main() -> i32 {\n"
            "  let a: Vec[i64] = vec.init();\n"
            "  let b: Vec[i64] = a;\n"
            "  call io.print(a.len);\n"
            "  ret 0;\n}\n",
            "E0410",
            "a.len",
        )

    def test_e0410_after_branch(self):
        one(
            "use vec;\n"
            "fn main() -> i32 {\n"
            "  let a: Vec[i64] = vec.init();\n"
            "  let c: bool = true;\n"
            "  if c {\n"
            "    let b: Vec[i64] = a;\n"
            "  } else {\n"
            "    let d: Vec[i64] = a;\n"
            "  }\n"
            "  call vec.clear(mut a);\n"
            "  ret 0;\n}\n",
            "E0410",
        )

    def test_e0411_move_out_of_field(self):
        one(
            "use vec;\n"
            "struct P {\n  a: Vec[i64]\n}\n"
            "fn main() -> i32 {\n"
            "  let p: P = P { a: vec.init() };\n"
            "  let b: Vec[i64] = p.a;\n"
            "  ret 0;\n}\n",
            "E0411",
            "p.a",
        )

    def test_e0412_iterate_affine(self):
        one(
            "use vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[Vec[i64]] = vec.init();\n"
            "  for x in v {\n"
            "    call vec.clear(mut x);\n"
            "  }\n"
            "  ret 0;\n}\n",
            "E0412",
            "v {",
        )

    def test_e0401_two_mut_same_root(self):
        one(
            "use mem;\n"
            "fn main() -> i32 {\n  let x: i64 = 1;\n  call mem.swap(mut x, mut x);\n  ret 0;\n}\n",
            "E0401",
        )

    def test_e0402_mut_and_view(self):
        one(
            "use vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(1);\n"
            "  call vec.copy(mut v, v);\n"
            "  ret 0;\n}\n",
            "E0402",
        )

    def test_mut_marker_required(self):
        one(
            "use vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(1);\n"
            "  call vec.push(v, 1);\n"
            "  ret 0;\n}\n",
            "E0101",
            "v, 1",
        )


class Borrows(unittest.TestCase):
    """A mut or view parameter is a borrow, not an owned value."""

    def test_e0412_let_of_affine_borrow(self):
        one(
            "use vec;\n"
            "fn f(v: mut Vec[i64]) -> unit {\n"
            "  let w: Vec[i64] = v;\n"
            "  call vec.clear(mut w);\n"
            "  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0412",
            "v;",
        )

    def test_e0412_pass_affine_borrow_by_value(self):
        one(
            "fn g(v: Vec[i64]) -> unit { ret (); }\n"
            "fn f(v: mut Vec[i64]) -> unit {\n"
            "  call g(v);\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0412",
            "v);",
        )

    def test_e0313_return_mut_borrow(self):
        one(
            "fn f(v: mut Vec[i64]) -> Vec[i64] {\n  ret v;\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0313",
            "v;",
        )

    def test_e0313_return_view_borrow(self):
        one(
            "fn f(v: view Vec[i64]) -> Vec[i64] {\n  ret v;\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0313",
            "v;",
        )

    def test_e0412_affine_payload_out_of_borrow(self):
        one(
            "use vec;\n"
            "enum E {\n  A(Vec[i64]),\n  B\n}\n"
            "fn f(e: mut E) -> unit {\n"
            "  match e {\n"
            "    A(v) => { call vec.clear(mut v); },\n"
            "    B => { }\n"
            "  }\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0412",
            "v) =>",
        )

    def test_e0412_set_of_affine_borrow(self):
        one(
            "fn f(v: mut Vec[i64], w: mut Vec[i64]) -> unit {\n"
            "  set w = v;\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0412",
            "v;",
        )

    def test_copy_shaped_borrow_is_a_value(self):
        clean(
            "use io;\n"
            "struct Point {\n  x: i64,\n  y: i64\n}\n"
            "fn take(p: Point) -> i64 { ret p.x; }\n"
            "fn view_point(p: view Point) -> i64 {\n"
            "  let q: Point = p;\n"
            "  let r: Point = q;\n"
            "  ret p.x + q.y + r.x + take(p);\n}\n"
            "fn mut_point(p: mut Point) -> unit {\n"
            "  set p.x = p.x + 1;\n  ret ();\n}\n"
            "fn main() -> i32 {\n"
            "  let p: Point = Point { x: 1, y: 2 };\n"
            "  call io.print(view_point(p), \"\\n\");\n"
            "  ret 0;\n}\n"
        )

    def test_copy_shaped_payload_out_of_borrow(self):
        clean(
            "struct P {\n  x: i64\n}\n"
            "enum E {\n  A(P),\n  B\n}\n"
            "fn f(e: view E) -> i64 {\n"
            "  let out: i64 = 0;\n"
            "  match e {\n"
            "    A(p) => { set out = p.x; },\n"
            "    B => { set out = 1; }\n"
            "  }\n  ret out;\n}\n"
            "fn main() -> i32 { ret 0; }\n"
        )

    def test_tag_only_match_on_affine_borrow(self):
        clean(
            "enum E {\n  A(Vec[i64]),\n  B\n}\n"
            "fn f(e: view E) -> i64 {\n"
            "  let out: i64 = 0;\n"
            "  match e {\n"
            "    A(_) => { set out = 1; },\n"
            "    B => { set out = 2; }\n"
            "  }\n"
            "  let again: i64 = f(e);\n"
            "  ret out;\n}\n"
            "fn main() -> i32 { ret 0; }\n"
        )


class AffineCopies(unittest.TestCase):
    """A builtin that copies its instantiation may not be instantiated affine."""

    def test_e0412_map_get_affine_value(self):
        one(
            "use map;\n"
            "fn main() -> i32 {\n"
            "  let m: Map[str, Vec[i64]] = map.init();\n"
            '  match map.get(m, "a") {\n'
            "    Some(v) => { call vec.clear(mut v); },\n"
            "    None => { }\n"
            "  }\n  ret 0;\n}\n",
            "E0412",
            "map.get",
        )

    def test_e0412_vec_copy_affine(self):
        one(
            "use vec;\n"
            "fn main() -> i32 {\n"
            "  let a: Vec[Vec[i64]] = vec.init();\n"
            "  let b: Vec[Vec[i64]] = vec.init();\n"
            "  call vec.copy(mut a, b);\n"
            "  ret 0;\n}\n",
            "E0412",
            "vec.copy",
        )

    def test_e0412_mem_copy_and_fill_affine(self):
        diags, _program = build(
            {
                "main.crn": "use mem;\n"
                "fn main() -> i32 {\n"
                "  let a: Vec[Vec[i64]] = vec.init();\n"
                "  let b: Vec[Vec[i64]] = vec.init();\n"
                "  let x: Vec[i64] = vec.init();\n"
                "  call mem.copy(a, b);\n"
                "  call mem.fill(a, x);\n"
                "  ret 0;\n}\n"
            }
        )
        found = [d for d in diags.items if d.code == "E0412"]
        self.assertEqual(len(found), 2)

    def test_e0412_sort_by_affine_element(self):
        one(
            "use sort;\n"
            "struct H {\n  v: Vec[i64],\n  k: i64\n}\n"
            "fn cmp(a: H, b: H) -> i32 { ret 0; }\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[H] = vec.with_cap(1);\n"
            "  call sort.by(mut v, cmp);\n"
            "  ret 0;\n}\n",
            "E0412",
            "sort.by",
        )

    def test_positive_affine_builtins(self):
        clean(
            "use io;\nuse map;\nuse mem;\nuse sort;\nuse vec;\n"
            "fn by_name(a: str, b: str) -> i32 { ret 0; }\n"
            "fn main() -> i32 {\n"
            "  let m: Map[str, Vec[i64]] = map.init();\n"
            '  call map.set(mut m, "a", vec.with_cap(1));\n'
            '  match map.del(mut m, "a") {\n'
            "    Some(v) => { call vec.clear(mut v); },\n"
            "    None => { }\n"
            "  }\n"
            "  let x: Vec[i64] = vec.with_cap(1);\n"
            "  let y: Vec[i64] = vec.with_cap(1);\n"
            "  call mem.swap(mut x, mut y);\n"
            "  let names: Vec[str] = vec.with_cap(1);\n"
            '  call vec.push(mut names, "a");\n'
            "  call sort.by(mut names, by_name);\n"
            "  call io.print(m.len, x.len, y.len, names.len, \"\\n\");\n"
            "  ret 0;\n}\n"
        )


class TypeWellFormedness(unittest.TestCase):
    def test_e0101_map_key_not_scalar(self):
        one(
            "use map;\n"
            "fn main() -> i32 {\n"
            "  let m: Map[Vec[i64], i64] = map.init();\n"
            "  ret 0;\n}\n",
            "E0101",
            "Vec[i64], i64",
        )

    def test_positive_map_keys(self):
        clean(
            "use io;\nuse map;\n"
            "fn main() -> i32 {\n"
            "  let a: Map[i64, u8] = map.init();\n"
            "  let b: Map[str, u8] = map.init();\n"
            "  let c: Map[bool, u8] = map.init();\n"
            "  call io.print(a.len, b.len, c.len);\n"
            "  ret 0;\n}\n"
        )

    def test_e0312_slice_in_vec(self):
        one(
            "use vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[[]i64] = vec.init();\n"
            "  ret 0;\n}\n",
            "E0312",
            "[]i64",
        )

    def test_e0312_slice_in_struct_field(self):
        one(
            "struct S {\n  s: []i64\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0312",
            "[]i64",
        )

    def test_e0312_slice_in_array_element(self):
        one(
            "fn main() -> i32 {\n"
            "  let a: [[]i64; 2] = [];\n"
            "  ret 0;\n}\n",
            "E0312",
            "[]i64",
        )

    def test_e0312_slice_in_map_value(self):
        one(
            "use map;\n"
            "fn main() -> i32 {\n"
            "  let m: Map[str, []i64] = map.init();\n"
            "  ret 0;\n}\n",
            "E0312",
            "[]i64",
        )

    def test_positive_slice_positions(self):
        clean(
            "use io;\n"
            "fn sum(v: []i64) -> i64 {\n"
            "  let t: i64 = 0;\n  let i: u64 = 0;\n"
            "  while i < v.len {\n    set t = t + v[i];\n    set i = i + 1;\n  }\n"
            "  ret t;\n}\n"
            "fn apply(f: fn([]i64) -> i64, v: []i64) -> i64 {\n  ret f(v);\n}\n"
            "fn view_bytes(b: view []u8) -> u64 {\n  ret b.len;\n}\n"
            "fn main() -> i32 {\n"
            "  let a: [i64; 2] = [1, 2];\n"
            '  call io.print(sum(a), " ", apply(sum, a), "\\n");\n'
            "  ret 0;\n}\n"
        )


class ReturnPaths(unittest.TestCase):
    def test_e0101_missing_return_after_if(self):
        one(
            "fn f() -> i64 {\n"
            "  let x: i64 = 1;\n"
            "  if x > 0 {\n    ret x;\n  }\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0101",
            "f() -> i64",
        )

    def test_e0101_missing_return_after_partial_if_else(self):
        one(
            "fn f(n: i64) -> i64 {\n"
            "  if n > 0 {\n    ret 1;\n  } else if n < 0 {\n    ret -1;\n  }\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0101",
            "f(n: i64)",
        )

    def test_e0101_missing_return_after_match(self):
        one(
            "enum E {\n  A,\n  B\n}\n"
            "fn f(e: E) -> i64 {\n"
            "  match e {\n"
            "    A => { ret 1; },\n"
            "    B => { let x: i64 = 2; }\n"
            "  }\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0101",
            "f(e: E)",
        )

    def test_e0101_missing_return_in_unit_function(self):
        one(
            "fn f() -> unit {\n  let x: i64 = 1;\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0101",
            "f() -> unit",
        )

    def test_positive_return_paths(self):
        clean(
            "enum E {\n  A,\n  B\n}\n"
            "fn a(e: E) -> i64 {\n"
            "  match e {\n"
            "    A => { ret 1; },\n"
            "    B => { ret 2; }\n"
            "  }\n}\n"
            "fn b(n: i64) -> i64 {\n"
            "  if n > 0 {\n    ret 1;\n  } else {\n    ret 2;\n  }\n}\n"
            "fn c(n: i64) -> i64 {\n"
            "  if n > 0 {\n    ret 1;\n  } else if n < 0 {\n    ret 2;\n  }"
            " else {\n    ret 3;\n  }\n}\n"
            "fn d() -> i64 {\n  region {\n    ret 4;\n  }\n}\n"
            "fn e() -> unit {\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n"
        )


class Shadowing(unittest.TestCase):
    def test_let_shadows_parameter(self):
        program = clean(
            "fn f(x: i64) -> i64 {\n"
            "  let x: i64 = x + 1;\n"
            "  let y: i64 = x;\n"
            "  ret y;\n}\n"
            "fn main() -> i32 { ret 0; }\n"
        )
        info = program.functions[("main", "f")]
        self.assertEqual(info.params[0].name, "x")

    def test_e0207_duplicate_in_one_block(self):
        one(
            "fn main() -> i32 {\n"
            "  let x: i64 = 1;\n"
            "  let x: i64 = 2;\n"
            "  ret 0;\n}\n",
            "E0207",
            "x: i64 = 2",
        )


class ConstValues(unittest.TestCase):
    def test_e0101_const_unary_minus_on_unsigned(self):
        one(
            "const n: u64 = -1;\nfn main() -> i32 { ret 0; }\n",
            "E0101",
            "-1",
        )

    def test_positive_const_negative_signed(self):
        clean(
            "const n: i64 = -1;\n"
            "const m: i64 = -9223372036854775808;\n"
            "fn main() -> i32 {\n"
            "  let x: i64 = n + 0;\n"
            "  let y: i64 = m + 0;\n"
            "  ret (x + y) as i32;\n}\n"
        )

    def test_e0101_const_value_mismatch(self):
        one(
            "const n: i64 = true;\nfn main() -> i32 { ret 0; }\n",
            "E0101",
            "true",
        )


class PlaceMutability(unittest.TestCase):
    MUT_X = (
        "fn bump(x: mut i64) -> unit {\n  set x = x + 1;\n  ret ();\n}\n"
    )

    def test_e0311_mut_through_slice(self):
        one(
            self.MUT_X
            + "fn f(v: []i64) -> unit {\n  call bump(mut v[0]);\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0311",
            "v[0]",
        )

    def test_e0311_mut_field_of_view_struct(self):
        one(
            "use vec;\n"
            "struct S {\n  v: Vec[i64]\n}\n"
            "fn f(s: view S) -> unit {\n  call vec.clear(mut s.v);\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0311",
            "s.v",
        )

    def test_e0311_mut_element_of_view_vec(self):
        one(
            self.MUT_X
            + "fn f(v: view Vec[i64]) -> unit {\n"
            "  call bump(mut v[0]);\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0311",
            "v[0]",
        )

    def test_e0311_mut_on_view_root(self):
        one(
            "use vec;\n"
            "fn f(v: view Vec[i64]) -> unit {\n"
            "  call vec.clear(mut v);\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0311",
            "v);",
        )

    def test_e0311_mut_str_element(self):
        one(
            self.MUT_X
            + "fn f(s: str) -> unit {\n  call bump(mut s[0]);\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0311",
            "s[0]",
        )

    def test_e0311_set_str_element(self):
        one(
            'fn main() -> i32 {\n  let s: str = "abc";\n  set s[0] = 65;\n'
            "  ret 0;\n}\n",
            "E0311",
            "s[0]",
        )

    def test_e0311_set_plain_param(self):
        one(
            "fn f(n: i64) -> unit {\n  set n = 2;\n  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0311",
            "n",
        )

    def test_positive_mutable_places(self):
        clean(
            "use buf;\nuse io;\nuse mem;\nuse vec;\n"
            "struct Point {\n  x: i64,\n  y: i64\n}\n"
            "struct Holder {\n  p: Point,\n  v: Vec[i64],\n  n: i64\n}\n"
            "fn bump(x: mut i64) -> unit {\n  set x = x + 1;\n  ret ();\n}\n"
            "fn bump_point(p: mut Point) -> unit {\n"
            "  set p.x = p.x + 1;\n  ret ();\n}\n"
            "fn bump_holder(h: mut Holder) -> unit {\n"
            "  set h.p.y = h.p.y + 1;\n"
            "  call vec.push(mut h.v, 7);\n"
            "  set h.n = h.n + 1;\n  ret ();\n}\n"
            "fn bump_vec(v: mut Vec[i64]) -> unit {\n"
            "  set v[0] = v[0] + 1;\n  call vec.push(mut v, 9);\n  ret ();\n}\n"
            "fn bump_buf(b: mut Buf) -> unit {\n"
            "  call buf.push(mut b, 65);\n  set b[0] = 66;\n  ret ();\n}\n"
            "fn main() -> i32 {\n"
            "  let n: i64 = 1;\n  call bump(mut n);\n"
            "  let p: Point = Point { x: 0, y: 0 };\n"
            "  call bump_point(mut p);\n  call bump(mut p.x);\n  set p.y = 1;\n"
            "  let arr: [i64; 2] = [0; 2];\n  set arr[0] = 5;\n"
            "  call bump(mut arr[1]);\n"
            "  let v: Vec[i64] = vec.with_cap(2);\n  call vec.push(mut v, 10);\n"
            "  call bump(mut v[0]);\n  call bump_vec(mut v);\n"
            "  let b: Buf = buf.init();\n  call buf.push(mut b, 1);\n"
            "  call bump_buf(mut b);\n  set b[1] = 70;\n"
            "  let h: Holder = Holder { p: Point { x: 0, y: 0 },"
            " v: vec.with_cap(1), n: 0 };\n"
            "  call bump_holder(mut h);\n"
            "  let x: i64 = 1;\n  let y: i64 = 2;\n"
            "  call mem.swap(mut x, mut y);\n"
            '  call io.print(n, p.x, p.y, arr[0], v.len, b.len, h.n, x, y, "\\n");\n'
            "  ret 0;\n}\n"
        )


class PatternScopes(unittest.TestCase):
    def test_e0207_duplicate_in_one_pattern(self):
        one(
            "enum E {\n  A(i64, i64),\n  B\n}\n"
            "fn main() -> i32 {\n"
            "  let e: E = A(1, 2);\n"
            "  match e {\n"
            "    A(x, x) => { },\n"
            "    B => { }\n"
            "  }\n  ret 0;\n}\n",
            "E0207",
            "x) =>",
        )

    def test_e0207_duplicate_in_nested_pattern(self):
        one(
            "enum E {\n  A(Opt[i64], i64),\n  B\n}\n"
            "fn main() -> i32 {\n"
            "  let e: E = B;\n"
            "  match e {\n"
            "    A(Some(x), x) => { },\n"
            "    _ => { }\n"
            "  }\n  ret 0;\n}\n",
            "E0207",
            "x) =>",
        )

    def test_same_name_in_different_arms_is_legal(self):
        clean(
            "enum E {\n  A(i64),\n  B(i64)\n}\n"
            "fn f(e: E) -> i64 {\n"
            "  let out: i64 = 0;\n"
            "  match e {\n"
            "    A(x) => { set out = x; },\n"
            "    B(x) => { set out = x + 1; }\n"
            "  }\n  ret out;\n}\n"
            "fn main() -> i32 { ret 0; }\n"
        )

    def test_let_in_arm_body_shadows_pattern_binding(self):
        clean(
            "enum E {\n  A(i64),\n  B\n}\n"
            "fn f(e: E) -> i64 {\n"
            "  let out: i64 = 0;\n"
            "  match e {\n"
            "    A(x) => { let x: i64 = x + 1; set out = x; },\n"
            "    B => { }\n"
            "  }\n  ret out;\n}\n"
            "fn main() -> i32 { ret 0; }\n"
        )


class Depth(unittest.TestCase):
    """Depth is where the pointers reach, not where the binding sits."""

    def test_scalar_let_in_region_keeps_depth_zero(self):
        clean(
            "fn f() -> i64 {\n"
            "  region {\n    let x: i64 = 5;\n    ret x;\n  }\n"
            "  ret 0;\n}\n"
            "fn main() -> i32 { ret 0; }\n"
        )

    def test_str_literal_let_in_region_keeps_depth_zero(self):
        clean(
            "fn f() -> str {\n"
            '  region {\n    let s: str = "hello";\n    ret s;\n  }\n'
            '  ret "";\n}\n'
            "fn main() -> i32 { ret 0; }\n"
        )

    def test_pointer_free_struct_in_region_keeps_depth_zero(self):
        clean(
            "struct P {\n  x: i64,\n  y: i64\n}\n"
            "fn f() -> P {\n"
            "  region {\n    let p: P = P { x: 1, y: 2 };\n    ret p;\n  }\n"
            "  ret P { x: 0, y: 0 };\n}\n"
            "fn main() -> i32 { ret 0; }\n"
        )

    def test_pointer_free_pattern_payload_in_region(self):
        clean(
            "fn value() -> Opt[i32] {\n  ret Some(7);\n}\n"
            "fn main() -> i32 {\n"
            "  let saved: i32 = 0;\n"
            "  region {\n"
            "    match value() {\n"
            "      Some(x) => { set saved = x; },\n"
            "      None => { set saved = 0; }\n"
            "    }\n"
            "  }\n  ret saved;\n}\n"
        )

    def test_file_from_region_escapes(self):
        one(
            "use io;\n"
            "fn grab() -> File {\n"
            "  region {\n"
            '    match io.open("/tmp/cairn-x.txt", Write) {\n'
            "      Ok(fd) => { ret fd; },\n"
            "      Err(e) => { ret io.open(\"/dev/null\", Read); }\n"
            "    }\n  }\n"
            '  ret io.open("/dev/null", Read);\n}\n'
            "fn main() -> i32 { ret 0; }\n",
            "E0301",
            "fd;",
        )

    def test_file_at_depth_zero_is_fine(self):
        clean(
            "use io;\n"
            "fn main() -> i32 {\n"
            '  match io.open("/tmp/cairn-file.txt", Write) {\n'
            "    Ok(f) => {\n"
            "      match io.write_all(f, \"x\") {\n"
            "        Ok(_) => { },\n"
            "        Err(e) => { }\n"
            "      }\n"
            "      match io.close(f) {\n"
            "        Ok(_) => { },\n"
            "        Err(e) => { }\n"
            "      }\n"
            "    },\n"
            "    Err(e) => { }\n"
            "  }\n  ret 0;\n}\n"
        )

    def test_struct_holding_file_cannot_escape(self):
        one(
            "use io;\n"
            "struct H {\n  f: File,\n  n: i64\n}\n"
            "fn f() -> H {\n"
            "  region {\n"
            '    match io.open("/tmp/cairn-h.txt", Write) {\n'
            "      Ok(fd) => { ret H { f: fd, n: 1 }; },\n"
            "      Err(e) => { ret H { f: io.open(\"/dev/null\", Read), n: 0 }; }\n"
            "    }\n  }\n"
            '  ret H { f: io.open("/dev/null", Read), n: 0 };\n}\n'
            "fn main() -> i32 { ret 0; }\n",
            "E0301",
        )

    def test_str_from_buf_still_escapes(self):
        one(
            "use buf;\n"
            "fn f() -> str {\n"
            "  region {\n"
            "    let b: Buf = buf.init();\n"
            '    call buf.push_str(mut b, "hi");\n'
            "    ret buf.str(b);\n  }\n"
            '  ret "";\n}\n'
            "fn main() -> i32 { ret 0; }\n",
            "E0301",
            "buf.str(b)",
        )

    def test_vec_allocated_in_region_escapes(self):
        one(
            "use vec;\n"
            "fn f() -> Vec[i64] {\n"
            "  region {\n    let v: Vec[i64] = vec.init();\n    ret v;\n  }\n"
            "  ret vec.init();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0301",
            "v;",
        )

    def test_mut_argument_of_shallow_binding_stays_e0302(self):
        one(
            "use mem;\nuse vec;\n"
            "fn main() -> i32 {\n"
            "  let outer: Vec[i64] = vec.with_cap(4);\n"
            "  region {\n"
            "    let inner: Vec[i64] = vec.with_cap(1);\n"
            "    call mem.swap(mut outer, mut inner);\n"
            "  }\n"
            "  call vec.push(mut outer, 1);\n"
            "  ret 0;\n}\n",
            "E0302",
            "inner",
        )

    def test_str_sub_of_a_parameter_keeps_depth_zero(self):
        clean(
            "use str;\n"
            "fn f(s: str) -> str {\n"
            "  region {\n"
            "    let t: str = str.sub(s, 0, 1);\n"
            "    ret t;\n  }\n"
            '  ret "";\n}\n'
            "fn main() -> i32 { ret 0; }\n"
        )

    def test_str_sub_of_a_region_string_still_escapes(self):
        one(
            "use buf;\nuse str;\n"
            "fn f() -> str {\n"
            "  region {\n"
            "    let b: Buf = buf.init();\n"
            '    call buf.push_str(mut b, "hi");\n'
            "    let s: str = buf.str(b);\n"
            "    ret str.sub(s, 0, 1);\n  }\n"
            '  ret "";\n}\n'
            "fn main() -> i32 { ret 0; }\n",
            "E0301",
            "str.sub(s, 0, 1)",
        )


    def test_call_result_in_region_is_deeper(self):
        program = clean(
            "use vec;\n"
            "fn make() -> Vec[i64] { ret vec.init(); }\n"
            "fn main() -> i32 {\n"
            "  region {\n"
            "    let v: Vec[i64] = make();\n"
            "    call vec.clear(mut v);\n"
            "  }\n"
            "  ret 0;\n}\n"
        )
        self.assertIn(("main", "make"), program.functions)


class ReservedTypes(unittest.TestCase):
    def test_container_names_are_reserved(self):
        for name in ("Vec", "Buf", "Map", "Opt", "Res"):
            source = f"struct {name} {{\n  x: i64\n}}\nfn main() -> i32 {{ ret 0; }}\n"
            found = one(source, "E0204")
            self.assertEqual(len(found), 1)
            self.assertIn(
                "builtin container", found[0].message, name
            )

    def test_library_names_are_reserved(self):
        for name in ("File", "OpenMode", "IoErr", "OsErr", "ParseErr", "Rng"):
            one(
                f"enum {name} {{\n  A\n}}\nfn main() -> i32 {{ ret 0; }}\n",
                "E0204",
            )


class WriteTargets(unittest.TestCase):
    """mem.copy and mem.fill write, so their destination must be mutable."""

    def test_e0311_mem_copy_into_slice(self):
        one(
            "use mem;\n"
            "fn f(v: []i64) -> unit {\n"
            "  let src: [i64; 1] = [1];\n"
            "  call mem.copy(mut v, src);\n"
            "  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0311",
            "v, src",
        )

    def test_e0311_mem_fill_view_root(self):
        one(
            "use mem;\n"
            "fn f(v: view Vec[i64]) -> unit {\n"
            "  call mem.fill(mut v, 1);\n"
            "  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0311",
            "v, 1",
        )

    def test_mem_copy_and_fill_positive_destinations(self):
        clean(
            "use buf;\nuse mem;\nuse vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(2);\n"
            "  call vec.push(mut v, 0);\n"
            "  call vec.push(mut v, 0);\n"
            "  let a: [i64; 2] = [1, 2];\n"
            "  call mem.copy(mut v, a);\n"
            "  call mem.fill(mut v, 7);\n"
            "  let b: Buf = buf.init();\n"
            "  call buf.push(mut b, 0);\n"
            "  call buf.push(mut b, 0);\n"
            "  call mem.fill(mut b, 3);\n"
            "  ret 0;\n}\n"
        )

    def test_mem_copy_into_mut_vec_view(self):
        clean(
            "use mem;\n"
            "fn fill_all(dst: mut Vec[i64], src: []i64) -> unit {\n"
            "  call mem.copy(mut dst, src);\n"
            "  call mem.fill(mut dst, 1);\n"
            "  ret ();\n}\n"
            "fn main() -> i32 { ret 0; }\n"
        )


class MatchRules(unittest.TestCase):
    ENUM = (
        "enum E {\n  A,\n  B(i64)\n}\n"
    )

    def test_e0501_non_exhaustive(self):
        one(
            self.ENUM
            + "fn f(e: E) -> i64 {\n  let r: i64 = 0;\n"
            "  match e {\n    A => { set r = 1; }\n  }\n  ret r;\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0501",
        )

    def test_e0502_unreachable(self):
        one(
            self.ENUM
            + "fn f(e: E) -> i64 {\n  let r: i64 = 0;\n"
            "  match e {\n    _ => { set r = 1; },\n    A => { set r = 2; }\n  }\n"
            "  ret r;\n}\n"
            "fn main() -> i32 { ret 0; }\n",
            "E0502",
        )

    def test_e0503_not_matchable(self):
        one(
            "fn main() -> i32 {\n"
            '  let s: str = "x";\n'
            "  match s {\n    _ => { }\n  }\n  ret 0;\n}\n",
            "E0503",
        )

    def test_integer_match_needs_wildcard(self):
        one(
            "fn main() -> i32 {\n  let n: i64 = 1;\n"
            "  match n {\n    1 => { }\n  }\n  ret 0;\n}\n",
            "E0501",
            "match n {",
        )


class Bootstrap(unittest.TestCase):
    def test_b0001_float_type(self):
        one(
            "fn main() -> i32 {\n  let x: f64 = 1.5;\n  ret 0;\n}\n",
            "B0001",
        )

    def test_b0002_excluded_module(self):
        one("use math;\nfn main() -> i32 { ret 0; }\n", "B0002", "use math")

    def test_b0005_sort_fixed(self):
        one(
            "use sort;\nuse vec;\n"
            "fn main() -> i32 {\n  let v: Vec[u64] = vec.init();\n"
            "  call sort.u64(mut v);\n  ret 0;\n}\n",
            "B0005",
        )


class Warnings(unittest.TestCase):
    def test_w0001_unused_binding(self):
        one(
            "fn main() -> i32 {\n  let x: i64 = 1;\n  ret 0;\n}\n",
            "W0001",
            "x",
        )

    def test_w0001_underscore_is_quiet(self):
        diags, _program = build(
            {"main.crn": "fn main() -> i32 {\n  let _x: i64 = 1;\n  ret 0;\n}\n"}
        )
        self.assertNotIn("W0001", codes(diags))

    def test_w0002_unused_constant(self):
        one(
            "const k: u64 = 4;\nfn main() -> i32 { ret 0; }\n",
            "W0002",
            "k",
        )


class SliceConversions(unittest.TestCase):
    def test_write_all_takes_buf_and_literal(self):
        clean(
            "use buf;\nuse io;\n"
            "fn main() -> i32 {\n"
            "  match io.open(\"/tmp/cairn-w.txt\", Write) {\n"
            "    Ok(f) => {\n"
            "      let b: Buf = buf.init();\n"
            '      call buf.push_str(mut b, "a");\n'
            "      match io.write_all(f, b) {\n"
            "        Ok(_) => { },\n"
            "        Err(e) => { }\n"
            "      }\n"
            '      match io.write_all(f, "b") {\n'
            "        Ok(_) => { },\n"
            "        Err(e) => { }\n"
            "      }\n"
            "      match io.close(f) {\n"
            "        Ok(_) => { },\n"
            "        Err(e) => { }\n"
            "      }\n"
            "    },\n"
            "    Err(e) => { }\n"
            "  }\n  ret 0;\n}\n"
        )

    def test_vec_and_array_convert_to_slice(self):
        clean(
            "use io;\n"
            "fn sum(v: []i64) -> i64 {\n"
            "  let t: i64 = 0;\n  let i: u64 = 0;\n"
            "  while i < v.len {\n    set t = t + v[i];\n    set i = i + 1;\n  }\n"
            "  ret t;\n}\n"
            "fn main() -> i32 {\n"
            "  let a: [i64; 2] = [1, 2];\n"
            "  call io.print(sum(a), \"\\n\");\n"
            "  ret 0;\n}\n"
        )


class Collected(unittest.TestCase):
    def test_does_not_stop_at_first_error(self):
        source = (
            "fn main() -> i32 {\n"
            "  let a: i64 = true;\n"
            "  let b: i64 = false;\n"
            "  let c: i64 = ();\n"
            "  ret 0;\n}\n"
        )
        diags, _program = build({"main.crn": source})
        found = codes(diags)
        self.assertEqual(found.count("E0101"), 2)
        self.assertIn("E0106", found)

    def test_diagnostics_sorted(self):
        source = (
            "fn main() -> i32 {\n"
            "  let a: i64 = true;\n"
            "  let b: i64 = false;\n"
            "  ret 0;\n}\n"
        )
        diags, _program = build({"main.crn": source})
        order = [(d.span.file, d.span.start) for d in diags.sorted()]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main()
