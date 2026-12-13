"""Code generation tests: emitted C shape and end to end behaviour."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

COMPILER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(COMPILER))

from cairn import checker, codegen, parser  # noqa: E402
from cairn.diag import Diagnostics  # noqa: E402

CC = os.environ.get("CC", "cc")
CFLAGS = ["-std=gnu11", "-O2", "-fno-strict-aliasing", "-lm"]


def compile_source(source: str, root: str = "main.crn"):
    diags = Diagnostics()
    data = source.encode()
    diags.add_source(root, data)
    module = parser.parse_file(root, data, diags)
    program = checker.check_modules(module, diags, loader=None, root_dir=".")
    errors = [d for d in diags.items if d.is_error]
    if errors:
        raise AssertionError(
            "source did not check: "
            + "; ".join(f"{d.code} {d.message}" for d in errors)
        )
    return codegen.generate(program, diags)


def run_source(source: str) -> tuple[str, int, str]:
    text = compile_source(source)
    with tempfile.TemporaryDirectory(prefix="cairn-test-") as tmp:
        c_path = os.path.join(tmp, "main.c")
        bin_path = os.path.join(tmp, "main")
        with open(c_path, "w", encoding="utf-8") as handle:
            handle.write(text)
        built = subprocess.run(
            [CC] + CFLAGS + ["-o", bin_path, c_path],
            capture_output=True,
            text=True,
        )
        if built.returncode != 0:
            raise AssertionError(f"cc failed:\n{built.stderr}\n---\n{text}")
        ran = subprocess.run([bin_path], capture_output=True, text=True)
        return ran.stdout, ran.returncode, ran.stderr


class Emitted(unittest.TestCase):
    def test_prototypes_precede_bodies(self):
        text = compile_source(
            "fn g() -> i64 { ret 1; }\n"
            "fn f() -> i64 { ret g(); }\n"
            "fn main() -> i32 { ret f() as i32; }\n"
        )
        self.assertIn("static i64 F_main_g(void);", text)
        self.assertLess(text.index("static i64 F_main_g(void);"),
                        text.index("F_main_g(void) {\n"))

    def test_main_is_extern_visible(self):
        text = compile_source("fn main() -> i32 { ret 0; }\n")
        self.assertIn("i32 cairn_main(void) {", text)
        self.assertNotIn("static i32 cairn_main", text)

    def test_checked_arithmetic_helper(self):
        text = compile_source(
            "fn main() -> i32 {\n  let a: i64 = 1;\n  let b: i64 = a + 2;\n"
            "  ret b as i32;\n}\n"
        )
        self.assertIn("cairn_add_i64(", text)

    def test_bounds_guard_is_conditional(self):
        text = compile_source(
            "use vec;\n"
            "fn main() -> i32 {\n  let v: Vec[i64] = vec.with_cap(1);\n"
            "  call vec.push(mut v, 1);\n  let x: i64 = v[0];\n"
            "  ret x as i32;\n}\n"
        )
        self.assertIn("cairn_bounds(", text)
        self.assertIn("if (", text)

    def test_region_and_stack_guards(self):
        text = compile_source(
            "use vec;\n"
            "fn f() -> i32 {\n  region {\n    let v: Vec[i64] = vec.init();\n"
            "    call vec.clear(mut v);\n  }\n  ret 0;\n}\n"
            "fn main() -> i32 { ret f(); }\n"
        )
        self.assertIn("cairn_region_enter();", text)
        self.assertIn("cairn_region_exit();", text)
        self.assertIn('cairn_enter("f"', text)
        self.assertIn("cairn_leave();", text)

    def test_string_literal_is_interned_once(self):
        text = compile_source(
            'use io;\nfn main() -> i32 {\n  call io.print("x");\n'
            '  call io.print("x");\n  ret 0;\n}\n'
        )
        self.assertEqual(text.count("static const uint8_t s0[]"), 1)
        self.assertNotIn("static const uint8_t s1[]", text)

    def test_struct_fields_in_declaration_order(self):
        text = compile_source(
            "struct P {\n  y: i64,\n  x: i32\n}\n"
            "fn main() -> i32 {\n  let p: P = P { y: 1, x: 2 };\n"
            "  ret p.x;\n}\n"
        )
        self.assertIn("i64 f_y; i32 f_x;", text)

    def test_enum_tag_and_payload(self):
        text = compile_source(
            "enum E {\n  A,\n  B(i64)\n}\n"
            "fn f(e: E) -> i64 {\n  let r: i64 = 0;\n"
            "  match e {\n    A => { set r = 1; },\n    B(n) => { set r = n; }\n"
            "  }\n  ret r;\n}\n"
            "fn main() -> i32 { ret f(B(7)) as i32; }\n"
        )
        self.assertIn("uint32_t tag;", text)
        self.assertIn("u.v1.f0", text)


class Behaviour(unittest.TestCase):
    def test_hello(self):
        out, code, _err = run_source(
            'use io;\nfn main() -> i32 {\n  call io.print("hi\\n");\n'
            "  ret 0;\n}\n"
        )
        self.assertEqual((out, code), ("hi\n", 0))

    def test_integer_overflow_traps(self):
        out, code, err = run_source(
            "fn main() -> i32 {\n"
            "  let a: i32 = 2147483647;\n"
            "  set a = a + 1;\n"
            "  ret a;\n}\n"
        )
        self.assertEqual(code, 101)
        self.assertIn("T0002", err)

    def test_bounds_trap_reports_position(self):
        out, code, err = run_source(
            "use vec;\n"
            "fn main() -> i32 {\n  let v: Vec[i64] = vec.with_cap(1);\n"
            "  let x: i64 = v[3];\n  ret x as i32;\n}\n"
        )
        self.assertEqual(code, 101)
        self.assertIn("T0001", err)
        self.assertIn("main.crn:4:16", err)

    def test_short_circuit_does_not_run_bounds_check(self):
        out, code, _err = run_source(
            "use io;\nuse vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(0);\n"
            "  let i: u64 = 0;\n"
            "  if i < v.len and v[i] == 0 {\n"
            '    call io.print("bad\\n");\n'
            "  }\n"
            '  call io.print("ok\\n");\n'
            "  ret 0;\n}\n"
        )
        self.assertEqual((out, code), ("ok\n", 0))

    def test_while_condition_reevaluated(self):
        out, code, _err = run_source(
            "use io;\nuse vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(4);\n"
            "  call vec.push(mut v, 1);\n"
            "  call vec.push(mut v, 2);\n"
            "  let i: u64 = 0;\n"
            "  while i < v.len {\n    set i = i + 1;\n  }\n"
            '  call io.print(i, "\\n");\n  ret 0;\n}\n'
        )
        self.assertEqual((out, code), ("2\n", 0))

    def test_opt_match_and_take(self):
        out, code, _err = run_source(
            "use io;\nuse vec;\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(2);\n"
            "  call vec.push(mut v, 5);\n"
            "  let o: Opt[i64] = vec.pop(mut v);\n"
            "  match o {\n"
            '    Some(x) => { call io.print("some ", x, "\\n"); },\n'
            '    None => { call io.print("none\\n"); }\n'
            "  }\n  ret 0;\n}\n"
        )
        self.assertEqual((out, code), ("some 5\n", 0))

    def test_mut_and_view_parameter(self):
        out, code, _err = run_source(
            "use io;\nuse vec;\n"
            "fn sum(v: []i64) -> i64 {\n"
            "  let t: i64 = 0;\n  let i: u64 = 0;\n"
            "  while i < v.len {\n    set t = t + v[i];\n    set i = i + 1;\n  }\n"
            "  ret t;\n}\n"
            "fn add(v: mut Vec[i64], x: i64) -> unit {\n"
            "  call vec.push(mut v, x);\n  ret ();\n}\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(2);\n"
            "  call add(mut v, 3);\n  call add(mut v, 4);\n"
            '  call io.print(sum(v), "\\n");\n  ret 0;\n}\n'
        )
        self.assertEqual((out, code), ("7\n", 0))

    def test_map_and_buf(self):
        out, code, _err = run_source(
            "use buf;\nuse io;\nuse map;\n"
            "fn main() -> i32 {\n"
            "  let m: Map[str, u64] = map.init();\n"
            '  call map.set(mut m, "a", 1);\n'
            '  call map.set(mut m, "b", 2);\n'
            '  let b: Buf = buf.init();\n'
            "  call buf.push_u64(mut b, m.len);\n"
            '  call io.print(buf.str(b), " ");\n'
            '  match map.get(m, "b") {\n'
            '    Some(v) => { call io.print(v, "\\n"); },\n'
            '    None => { call io.print("none\\n"); }\n'
            "  }\n  ret 0;\n}\n"
        )
        self.assertEqual((out, code), ("2 2\n", 0))

    def test_sort_by_thunk(self):
        out, code, _err = run_source(
            "use io;\nuse sort;\nuse vec;\n"
            "fn cmp(a: i64, b: i64) -> i32 {\n"
            "  if a < b { ret -1; }\n  if a > b { ret 1; }\n  ret 0;\n}\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.with_cap(3);\n"
            "  call vec.push(mut v, 3);\n"
            "  call vec.push(mut v, 1);\n"
            "  call vec.push(mut v, 2);\n"
            "  call sort.by(mut v, cmp);\n"
            '  call io.print(v[0], v[1], v[2], "\\n");\n  ret 0;\n}\n'
        )
        self.assertEqual((out, code), ("123\n", 0))

    def test_region_exit_before_ret(self):
        out, code, _err = run_source(
            "use io;\nuse vec;\n"
            "fn f() -> i64 {\n"
            "  region {\n"
            "    let v: Vec[i64] = vec.with_cap(1);\n"
            "    call vec.push(mut v, 9);\n"
            "    ret v[0];\n"
            "  }\n"
            "  ret 0;\n}\n"
            "fn main() -> i32 {\n"
            '  call io.print(f(), "\\n");\n  ret 0;\n}\n'
        )
        self.assertEqual((out, code), ("9\n", 0))

    def test_function_pointer_value(self):
        out, code, _err = run_source(
            "use io;\n"
            "fn inc(a: i64, b: i64) -> i64 { ret a + b; }\n"
            "fn fold(v: []i64, f: fn(i64, i64) -> i64) -> i64 {\n"
            "  let t: i64 = 0;\n  let i: u64 = 0;\n"
            "  while i < v.len {\n    set t = f(t, v[i]);\n    set i = i + 1;\n  }\n"
            "  ret t;\n}\n"
            "fn main() -> i32 {\n"
            "  let a: [i64; 3] = [1, 2, 3];\n"
            '  call io.print(fold(a, inc), "\\n");\n  ret 0;\n}\n'
        )
        self.assertEqual((out, code), ("6\n", 0))

    def test_write_all_takes_buf_and_literal(self):
        out, code, _err = run_source(
            "use buf;\nuse io;\nuse str;\n"
            "fn main() -> i32 {\n"
            '  let path: str = "/tmp/cairn-test-write.txt";\n'
            "  match io.open(path, Write) {\n"
            "    Ok(f) => {\n"
            "      let b: Buf = buf.init();\n"
            '      call buf.push_str(mut b, "a");\n'
            "      match io.write_all(f, b) {\n"
            "        Ok(_) => { },\n"
            '        Err(e) => { call io.print("e1 ", e.kind, "\\n"); }\n'
            "      }\n"
            '      match io.write_all(f, "b") {\n'
            "        Ok(_) => { },\n"
            '        Err(e) => { call io.print("e2 ", e.kind, "\\n"); }\n'
            "      }\n"
            "      call io.close(f);\n"
            "    },\n"
            '    Err(e) => { call io.print("open ", e.kind, "\\n"); }\n'
            "  }\n"
            "  let b2: Buf = buf.init();\n"
            '  call buf.push_str(mut b2, "z");\n'
            "  let s: str = str.from_bytes(b2);\n"
            '  call io.print(s, "\\n");\n'
            "  ret 0;\n}\n"
        )
        self.assertEqual((out, code), ("z\n", 0))

    def test_from_bytes_accepts_literal(self):
        out, code, _err = run_source(
            "use io;\nuse str;\n"
            "fn main() -> i32 {\n"
            '  let s: str = str.from_bytes("cairn");\n'
            '  call io.print(s, " ", s.len, "\\n");\n'
            "  ret 0;\n}\n"
        )
        self.assertEqual((out, code), ("cairn 5\n", 0))

    def test_fall_through_returns_unit(self):
        out, code, _err = run_source(
            "use io;\nuse vec;\n"
            "fn f(v: mut Vec[i64]) -> unit {\n"
            "  call vec.push(mut v, 1);\n"
            "  ret ();\n}\n"
            "fn main() -> i32 {\n"
            "  let v: Vec[i64] = vec.init();\n"
            "  call f(mut v);\n"
            "  call io.print(v.len, \"\\n\");\n  ret 0;\n}\n"
        )
        self.assertEqual((out, code), ("1\n", 0))


class Driver(unittest.TestCase):
    def run_cli(self, *args: str):
        cairn = COMPILER.parent / "cairn"
        return subprocess.run(
            [sys.executable, str(cairn), *args],
            capture_output=True,
            text=True,
        )

    def test_deny_nondet_rejects_stdin_bytes(self):
        with tempfile.TemporaryDirectory(prefix="cairn-deny-") as tmp:
            path = os.path.join(tmp, "main.crn")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(
                    "use io;\nfn main() -> i32 {\n"
                    "  let b: Buf = io.stdin_bytes();\n"
                    '  call io.print(b.len, "\\n");\n  ret 0;\n}\n'
                )
            denied = self.run_cli("test", path, "--deny=nondet")
            self.assertEqual(denied.returncode, 1, denied.stderr)
            self.assertIn("B0002", denied.stderr)
            self.assertIn("stdin_bytes", denied.stderr)
            allowed = self.run_cli("test", path)
            self.assertEqual(allowed.returncode, 0, allowed.stderr)

    def test_deny_nondet_allows_deterministic_program(self):
        with tempfile.TemporaryDirectory(prefix="cairn-deny-") as tmp:
            path = os.path.join(tmp, "main.crn")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(
                    'use io;\nfn main() -> i32 {\n  call io.print("ok\\n");\n'
                    "  ret 0;\n}\n"
                )
            result = self.run_cli("test", path, "--deny=nondet")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "ok\n")


if __name__ == "__main__":
    unittest.main()
