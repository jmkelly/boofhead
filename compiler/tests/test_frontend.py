"""Front end tests: lexer, parser, and formatter."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

COMPILER = Path(__file__).resolve().parents[1]
ROOT = COMPILER.parent
sys.path.insert(0, str(COMPILER))

from cairn.diag import Diagnostics  # noqa: E402
from cairn import ast  # noqa: E402
from cairn.fmt import format_module  # noqa: E402
from cairn.lexer import lex  # noqa: E402
from cairn.parser import parse_file  # noqa: E402
from cairn.tokens import EOF, FLOAT, INT, PUNCT  # noqa: E402

EXAMPLES = sorted((ROOT / "examples").glob("*.crn"))


def parse_bytes(data: bytes, path: str = "test.crn"):
    diags = Diagnostics()
    module = parse_file(path, data, diags)
    return module, diags


def parse_text(text: str, path: str = "test.crn"):
    return parse_bytes(text.encode("utf-8"), path)


def codes(diags: Diagnostics) -> list[str]:
    return [item.code for item in diags.sorted()]


def format_text(text: str) -> str:
    module, diags = parse_text(text)
    assert diags.errors == 0, codes(diags)
    assert module is not None
    return format_module(module, diags.sources["test.crn"])


class ExampleTests(unittest.TestCase):
    def test_examples_exist(self) -> None:
        self.assertTrue(EXAMPLES)

    def test_parse_every_example_clean(self) -> None:
        for path in EXAMPLES:
            with self.subTest(path=path.name):
                _, diags = parse_bytes(path.read_bytes(), str(path))
                self.assertEqual(diags.errors, 0, codes(diags))

    def test_format_reparse_and_idempotent(self) -> None:
        for path in EXAMPLES:
            with self.subTest(path=path.name):
                data = path.read_bytes()
                module, diags = parse_bytes(data, str(path))
                self.assertEqual(diags.errors, 0, codes(diags))
                self.assertIsNotNone(module)
                first = format_module(module, diags.sources[str(path)])

                module2, diags2 = parse_bytes(first.encode("utf-8"), str(path))
                self.assertEqual(diags2.errors, 0, codes(diags2))
                self.assertIsNotNone(module2)
                second = format_module(module2, diags2.sources[str(path)])
                self.assertEqual(first, second)

    def test_examples_are_stable_under_format(self) -> None:
        for path in EXAMPLES:
            with self.subTest(path=path.name):
                data = path.read_bytes()
                module, diags = parse_bytes(data, str(path))
                self.assertIsNotNone(module)
                first = format_module(module, diags.sources[str(path)])
                module2, diags2 = parse_bytes(first.encode("utf-8"), str(path))
                second = format_module(module2, diags2.sources[str(path)])
                self.assertEqual(first.encode("utf-8"), second.encode("utf-8"))


class LexerTests(unittest.TestCase):
    def lex_text(self, text: str):
        diags = Diagnostics()
        source = diags.add_source("test.crn", text.encode("utf-8"))
        return lex(source, diags), diags

    def test_spans_and_text(self) -> None:
        tokens, diags = self.lex_text("fn main()")
        self.assertEqual(diags.errors, 0)
        self.assertEqual([t.text for t in tokens], ["fn", "main", "(", ")", ""])
        self.assertEqual(tokens[1].span.start, 3)
        self.assertEqual(tokens[1].span.end, 7)
        self.assertEqual(tokens[-1].kind, EOF)

    def test_float_tokenized(self) -> None:
        tokens, diags = self.lex_text("1.5 1.0e9 2.5e-3 1..2")
        self.assertEqual(diags.errors, 0)
        kinds = [t.kind for t in tokens]
        self.assertEqual(kinds.count(FLOAT), 3)
        self.assertEqual(kinds.count(INT), 2)
        self.assertEqual(kinds.count(PUNCT), 1)

    def test_integer_bases(self) -> None:
        tokens, diags = self.lex_text("0x2a 0o52 0b101010 1_000")
        self.assertEqual(diags.errors, 0)
        self.assertEqual([t.value for t in tokens[:-1]], [42, 42, 42, 1000])

    def test_crlf_accepted(self) -> None:
        _, diags = self.lex_text("fn main() {\r\n}\r\n")
        self.assertEqual(diags.errors, 0)

    def test_lone_cr_rejected(self) -> None:
        _, diags = self.lex_text("fn main() {\r}")
        self.assertEqual(codes(diags), ["E0001"])

    def test_invalid_utf8(self) -> None:
        _, diags = parse_bytes(b"fn main() -> i32 { ret 0; }\xff")
        self.assertIn("E0004", codes(diags))

    def test_reserved_word(self) -> None:
        _, diags = self.lex_text("async")
        self.assertEqual(codes(diags), ["E0001"])
        self.assertIn("reserved", diags.items[0].message)


class ParserTests(unittest.TestCase):
    def test_trailing_commas_accepted_and_removed(self) -> None:
        source = """
struct S {
  a: i64,
  b: i64,
}

enum E {
  A,
  B(i64),
}

fn f(a: i64, b: i64,) -> i64 {
  let v: [i64; 2] = [1, 2,];
  match a {
    _ => { ret v[0]; },
  }
}

fn main() -> i32 {
  let x: i64 = f(1, 2,);
  ret 0;
}
"""
        module, diags = parse_text(source)
        self.assertEqual(diags.errors, 0, codes(diags))
        self.assertIsNotNone(module)
        out = format_module(module, diags.sources["test.crn"])
        self.assertNotIn(",\n}", out)
        self.assertNotIn(",)", out)
        self.assertNotIn(",]", out)
        self.assertIn("a: i64,\n  b: i64\n}", out)
        self.assertIn("A,\n  B(i64)\n}", out)
        self.assertIn("f(1, 2)", out)

    def test_comment_preservation(self) -> None:
        source = """// header
use io;

fn main() -> i32 {
  // first
  let x: i32 = 1; // trailing
  ret x; // last
}
// footer
"""
        module, diags = parse_text(source)
        self.assertEqual(diags.errors, 0, codes(diags))
        out = format_module(module, diags.sources["test.crn"])
        for text in ("// header", "// first", "// trailing", "// last", "// footer"):
            self.assertEqual(out.count(text), 1, text)

    def test_comment_only_module(self) -> None:
        out = format_text("// just a comment\n")
        self.assertEqual(out, "// just a comment\n")

    def test_array_repeat_trailing_comma(self) -> None:
        out = format_text(
            "fn main() -> i32 { let z: [u8; 64] = [0; 64,]; ret 0; }"
        )
        self.assertIn("[0; 64]", out)

    def test_empty_struct_and_enum(self) -> None:
        out = format_text("struct S { }\nenum E { }\n")
        self.assertEqual(out, "struct S { }\n\nenum E { }\n")

    def test_byte_literal_roundtrip(self) -> None:
        out = format_text("fn main() -> i32 { let b: u8 = b'A'; ret 0; }")
        self.assertIn("b'A'", out)

    def test_bare_uident_is_a_variant_literal(self) -> None:
        module, diags = parse_text(
            "fn main() -> i32 { let e: Shape = Empty; ret 0; }"
        )
        self.assertEqual(diags.errors, 0, codes(diags))
        let = module.fns[0].body.stmts[0]
        self.assertIsInstance(let, ast.Let)
        self.assertIsInstance(let.init, ast.VariantLit)
        self.assertEqual(let.init.name, "Empty")
        self.assertEqual(let.init.args, [])

    def test_use_items_form_one_group(self) -> None:
        out = format_text("use io;\nuse vec;\nfn main() -> i32 { ret 0; }\n")
        self.assertIn("use io;\nuse vec;\n\nfn main", out)

    def test_missing_annotation_builds_a_let(self) -> None:
        source = "fn main() -> i32 { let x = 1; ret 0; }"
        module, diags = parse_text(source)
        self.assertEqual(codes(diags), ["E0105"])
        self.assertEqual(source[diags.items[0].span.start : diags.items[0].span.end], "x")
        let = module.fns[0].body.stmts[0]
        self.assertIsInstance(let, ast.Let)
        self.assertEqual(let.name, "x")
        self.assertIsInstance(let.type, ast.TypeName)
        self.assertEqual(let.type.name, "unit")
        self.assertIsInstance(let.init, ast.IntLit)

    def test_bad_escape_reports_only_e0007(self) -> None:
        _, diags = parse_text('fn main() -> i32 {\n  ret 0;\n}\n"\\q"\n')
        self.assertEqual(codes(diags), ["E0007"])

    def test_slice_type_is_prefix_only(self) -> None:
        _, diags = parse_text("fn f(a: [i64]) -> unit { ret (); }")
        self.assertIn("E0001", codes(diags))
        _, diags = parse_text("fn f(a: []i64) -> unit { ret (); }")
        self.assertEqual(diags.errors, 0, codes(diags))

    def test_flat_multi_statement_arm_stays_inline(self) -> None:
        out = format_text(
            "fn main() -> i32 {\n"
            "  let x: i64 = 1;\n"
            "  match x {\n"
            "    _ => { let a: i64 = 1; let b: i64 = 2; }\n"
            "  }\n"
            "  ret 0;\n"
            "}\n"
        )
        self.assertIn("_ => { let a: i64 = 1; let b: i64 = 2; }", out)


class NegativeTests(unittest.TestCase):
    def assertCode(self, source: str, code: str) -> None:
        _, diags = parse_text(source)
        self.assertIn(code, codes(diags), codes(diags))

    def test_e0001_unexpected_token(self) -> None:
        self.assertCode("fn main() -> i32 { let x: i32 = @; ret 0; }", "E0001")

    def test_e0001_reserved_word(self) -> None:
        self.assertCode("fn main() -> i32 { let async: i32 = 1; ret 0; }", "E0001")

    def test_e0002_missing_semicolon(self) -> None:
        self.assertCode("fn main() -> i32 { let x: i32 = 1 ret 0; }", "E0002")

    def test_e0005_byte_out_of_range(self) -> None:
        self.assertCode(r'fn main() -> i32 { let s: str = "\x80"; ret 0; }', "E0005")

    def test_e0006_struct_literal_in_condition(self) -> None:
        self.assertCode(
            "struct P { x: i64 }\n"
            "fn main() -> i32 { if P { x: 1 } { ret 0; } ret 0; }",
            "E0006",
        )

    def test_e0007_unknown_escape(self) -> None:
        self.assertCode(r'fn main() -> i32 { let s: str = "\q"; ret 0; }', "E0007")

    def test_unterminated_string(self) -> None:
        self.assertCode('fn main() -> i32 { let s: str = "abc; ret 0; }', "E0003")


if __name__ == "__main__":
    unittest.main()
