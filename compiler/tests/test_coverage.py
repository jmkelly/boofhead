"""Coverage tool tests: known constructs found, gaps named, negative input safe.

Every assertion drives `tools/coverage.py` as a subprocess against a temporary
corpus, so the test checks the report the corpus owner reads and not the tool's
internals. Nothing here imports the checker or runs the compiler.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "coverage.py"
CORPUS = ROOT / "corpus"

KNOWN = """use buf;
use io;
use vec;

enum Color {
  Red,
  Blue(u16)
}

struct Pair {
  a: i64,
  b: i64,
}

fn bump(v: mut Vec[u16]) -> unit {
  set v[0] = v[0] + 1;
  ret ();
}

fn main() -> i32 {
  let p: Pair = Pair { a: 1, b: 2 };
  let c: Color = Blue(p.a as u16);
  let v: Vec[u16] = vec.init();
  call vec.push(mut v, 7);
  call bump(mut v);
  let z: [u16; 3] = [1; 3];
  let i: u64 = 0;
  while i < 3 {
    set i = i + 1;
  }
  if i == 3 {
    call io.print(z[0], "\\n");
  } else {
    call io.print(v[0], "\\n");
  }
  for k in 0..3 {
    match c {
      Red => { call io.print(k, "\\n"); },
      Blue(n) => { call io.print(n, "\\n"); }
    }
  }
  region {
    let b: Buf = buf.init();
    call buf.push(mut b, 65);
  }
  ret 0;
}
"""

BOUNDS = """use io;
use vec;

fn main() -> i32 {
  let v: Vec[i64] = vec.init();
  call vec.push(mut v, 1);
  call io.print(v[2], "\\n");
  ret 0;
}
"""

DIVZERO = """use io;

fn main() -> i32 {
  let z: i64 = 0;
  call io.print(10 / z, "\\n");
  ret 0;
}
"""

QUIET_BOUNDS = """use io;

fn main() -> i32 {
  let s: str = "abc";
  call io.print(s[3], "\\n");
  ret 0;
}
"""

REJECTED = """use io;

fn main() -> i32 {
  let x: i64 = 1;
  ret 0;
}
"""

BROKEN = """use io;

fn main() -> i32 {
  let x: i64 = 1
  call io.print(x, "\\n");
  ret 0;
}
"""


def write_case(root: Path, name: str, source: str, *, exit_code: int | None = None,
               expect: list[dict] | None = None) -> None:
    case = root / name
    case.mkdir(parents=True)
    (case / "main.crn").write_text(source, encoding="utf-8")
    if exit_code is not None:
        (case / "exit").write_text(f"{exit_code}\n", encoding="utf-8")
    if expect is not None:
        lines = [json.dumps(item, separators=(",", ":")) for item in expect]
        (case / "expect.jsonl").write_text("\n".join(lines) + "\n",
                                          encoding="utf-8")


def run_tool(corpus: Path, out: Path, *flags: str) -> subprocess.CompletedProcess:
    argv = [sys.executable, str(TOOL), "--corpus", str(corpus),
            "--out", str(out), *flags]
    return subprocess.run(argv, cwd=str(ROOT), text=True, capture_output=True)


class CoverageToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.corpus = root / "corpus"
        cls.out = root / "coverage.txt"
        cls.json_out = root / "coverage-json.txt"
        write_case(cls.corpus, "semantic/known", KNOWN)
        write_case(cls.corpus, "traps/index", BOUNDS, exit_code=101)
        write_case(cls.corpus, "traps/divzero", DIVZERO, exit_code=101)
        write_case(cls.corpus, "semantic/rejected", REJECTED, expect=[
            {"code": "E0301", "severity": "error", "file": "main.crn",
             "start": 40, "end": 41},
        ])
        write_case(cls.corpus, "syntax/broken", BROKEN)

        cls.quiet = root / "quiet"
        cls.quiet_out = root / "quiet-coverage.txt"
        write_case(cls.quiet, "semantic/quiet", QUIET_BOUNDS)

        cls.plain = run_tool(cls.corpus, cls.out)
        cls.report = json.loads(run_tool(cls.corpus, cls.json_out, "--json").stdout)
        cls.quiet_report = json.loads(
            run_tool(cls.quiet, cls.quiet_out, "--json").stdout
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def entry(self, key: str) -> dict:
        for group in self.report["groups"]:
            for item in group["constructs"]:
                if item["key"] == key:
                    return item
        self.fail(f"{key} is missing from the construct table")

    def test_default_exit_is_zero_with_gaps(self) -> None:
        self.assertEqual(self.plain.returncode, 0, self.plain.stderr)
        self.assertIn("Cairn-0 construct coverage", self.plain.stdout)

    def test_known_constructs_are_found(self) -> None:
        for key in (
            "stmt.let",
            "stmt.set",
            "stmt.while",
            "stmt.if_else",
            "stmt.for_range",
            "stmt.match_enum",
            "stmt.region",
            "stmt.ret",
            "stmt.ret_unit",
            "stmt.call",
            "type.u16",
            "type.vec",
            "type.buf",
            "type.array",
            "type.struct",
            "type.enum",
            "param.mut",
            "expr.array_repeat",
            "expr.struct_lit_named",
            "expr.call_qualified",
            "builtin.vec.push",
            "builtin.buf.push",
            "builtin.io.print",
            "prec.cast",
            "prec.add",
            "prec.cmp",
        ):
            with self.subTest(construct=key):
                self.assertGreater(self.entry(key)["count"], 0, key)

    def test_known_cases_are_named(self) -> None:
        self.assertEqual(self.entry("stmt.while")["cases"], ["semantic/known"])
        self.assertEqual(self.entry("trap.T0001")["cases"], ["traps/index"])
        self.assertEqual(self.entry("trap.T0003")["cases"], ["traps/divzero"])

    def test_absent_constructs_report_zero(self) -> None:
        for key in (
            "builtin.map.set",
            "builtin.test.assert",
            "stmt.else_if",
            "expr.byte_lit",
            "prec.shift",
            "diag.syntax",
        ):
            with self.subTest(construct=key):
                self.assertEqual(self.entry(key)["count"], 0, key)

    def test_trap_needs_a_trapping_case(self) -> None:
        quiet = {(item["key"]): item for group in self.quiet_report["groups"]
                 for item in group["constructs"]}
        for key in ("trap.T0001", "trap.T0002", "trap.T0003", "trap.T0004",
                    "trap.T0005", "trap.T0006"):
            with self.subTest(construct=key):
                self.assertEqual(quiet[key]["count"], 0, key)

    def test_trap_attribution(self) -> None:
        covered = {item["key"] for group in self.report["groups"]
                   for item in group["constructs"] if item["count"]}
        self.assertIn("trap.T0001", covered)
        self.assertIn("trap.T0003", covered)
        self.assertNotIn("trap.T0002", covered)
        self.assertNotIn("trap.T0005", covered)
        self.assertNotIn("trap.T0006", covered)

    def test_recorded_diagnostics_are_counted(self) -> None:
        self.assertGreater(self.entry("diag.memory")["count"], 0)
        self.assertEqual(self.entry("diag.memory")["cases"], ["semantic/rejected"])
        self.assertEqual(self.entry("diag.syntax")["count"], 0)
        self.assertEqual(self.report["cases"]["rejection"], 1)

    def test_negative_case_does_not_crash(self) -> None:
        self.assertEqual(self.plain.returncode, 0, self.plain.stderr)
        self.assertGreaterEqual(self.report["cases"]["syntax_errors"], 1)
        self.assertEqual(self.report["cases"]["problems"], [])
        self.assertGreater(self.entry("stmt.call")["count"], 0)

    def test_check_names_each_gap(self) -> None:
        checked = run_tool(self.corpus, self.out, "--check")
        self.assertEqual(checked.returncode, 1)
        self.assertIn("gaps:", checked.stdout)
        self.assertIn("builtin.map.set", checked.stdout)
        self.assertIn("trap.T0004", checked.stdout)

    def test_report_file_matches_stdout(self) -> None:
        self.assertTrue(self.out.exists())
        text = self.out.read_text(encoding="utf-8")
        self.assertEqual(text, self.plain.stdout)
        self.assertIn("total:", text)
        self.assertIn("required:", text)

    def test_group_counts_add_up(self) -> None:
        for group in self.report["groups"]:
            with self.subTest(group=group["name"]):
                self.assertEqual(group["total"], len(group["constructs"]))
                self.assertEqual(group["covered"] + group["uncovered"],
                                 group["total"])
        totals = self.report["totals"]
        self.assertGreaterEqual(totals["constructs"], 150)
        self.assertEqual(sum(group["total"] for group in self.report["groups"]),
                         totals["constructs"])
        self.assertEqual(totals["covered"] + totals["uncovered"],
                         totals["constructs"])
        self.assertEqual(totals["required_uncovered"], len(totals["gaps"]))

    def test_real_corpus_is_walked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "coverage.txt"
            run = run_tool(CORPUS, out)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run_tool(CORPUS, out, "--json").stdout)
        expected = 0
        for _dirpath, _dirnames, filenames in os.walk(CORPUS):
            if "main.crn" in filenames:
                expected += 1
        self.assertEqual(report["cases"]["total"], expected)
        found = {item["key"]: item["count"] for group in report["groups"]
                 for item in group["constructs"]}
        for key in ("stmt.match_enum", "builtin.vec.push", "type.i8"):
            with self.subTest(construct=key):
                self.assertGreater(found[key], 0, key)


if __name__ == "__main__":
    unittest.main()
