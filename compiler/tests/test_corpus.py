"""Corpus runner tests: runner mechanics against a fake compiler, and corpus shape.

The runner is proven here before the real compiler exists. Every burst of runner
behaviour below drives `tools/corpus.py` as a subprocess with a fake `cairn`, so a
failure names the behaviour that broke rather than an internal function.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

COMPILER = Path(__file__).resolve().parents[1]
ROOT = COMPILER.parent
CORPUS = ROOT / "corpus"
TOOL = ROOT / "tools" / "corpus.py"
sys.path.insert(0, str(COMPILER))

from cairn.grammar import CODES  # noqa: E402

FAKE = '''#!/usr/bin/env python3
"""Fake cairn launcher: replays recorded expectations, optionally wrong."""
import json
import os
import sys
from pathlib import Path


def main(argv):
    here = Path.cwd()
    command = argv[0]
    expect = here / "expect.jsonl"
    if command == "check":
        forced = os.environ.get("FAKE_DIAG")
        if forced:
            sys.stdout.write(forced + "\\n")
            return 1
        if expect.exists():
            diags = [json.loads(line) for line in expect.read_text().splitlines() if line.strip()]
            if os.environ.get("FAKE_SPAN_SHIFT"):
                for diag in diags:
                    diag["start"] += 1
                    diag["end"] += 1
            for diag in diags:
                sys.stdout.write(json.dumps(diag) + "\\n")
            # A case whose recorded diagnostics are all warnings still accepts.
            warn_only = bool(diags) and all(
                str(d.get("code", "")).startswith("W") for d in diags
            )
            return int(os.environ.get("FAKE_REJECT_EXIT", "0" if warn_only else "1"))
        sys.stdout.write(os.environ.get("FAKE_CLEAN_OUTPUT", ""))
        return int(os.environ.get("FAKE_CLEAN_EXIT", "0"))
    if command == "run":
        if os.environ.get("FAKE_ECHO_ARGS"):
            out = ("@" + ",".join(argv[2:]) + "\\n").encode()
        elif os.environ.get("FAKE_MIRROR_STDIN"):
            out = sys.stdin.buffer.read()
        elif os.environ.get("FAKE_ECHO_ENV"):
            name = os.environ["FAKE_ECHO_ENV"]
            out = (os.environ.get(name, "<unset>") + "\\n").encode()
        else:
            out = (here / "stdout").read_bytes() if (here / "stdout").exists() else b""
        out += os.environ.get("FAKE_RUN_SUFFIX", "").encode()
        sys.stdout.buffer.write(out)
        sys.stdout.flush()
        if (here / "stderr").exists():
            sys.stderr.buffer.write((here / "stderr").read_bytes())
        sys.stderr.write(os.environ.get("FAKE_STDERR", ""))
        sys.stderr.flush()
        code = os.environ.get("FAKE_RUN_EXIT")
        if code is None:
            code = (here / "exit").read_text().strip() if (here / "exit").exists() else "0"
        return int(code)
    if command == "test":
        return int(os.environ.get("FAKE_TEST_EXIT", "1"))
    if command == "build":
        if not os.environ.get("FAKE_BUILD_SILENT"):
            sys.stderr.write("error[B0003] main.crn:1:1: flag is not in Cairn-0\\n")
        return int(os.environ.get("FAKE_BUILD_EXIT", "1"))
    return 2


sys.exit(main(sys.argv[1:]))
'''


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def diagnostic(code: str, start: int, end: int, line: int = 1, col: int = 1) -> dict:
    return {
        "code": code,
        "severity": "error",
        "file": "main.crn",
        "line": line,
        "col": col,
        "start": start,
        "end": end,
        "message": "fake diagnostic",
    }


class FakeCompilerCase(unittest.TestCase):
    """Runner mechanics, one temporary corpus and fake compiler per test."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="cairn-corpus-"))
        self.corpus = self.tmp / "corpus"
        self.cairn = self.tmp / "cairn"
        write(self.cairn, FAKE)
        self.cairn.chmod(0o755)
        write(self.corpus / "syntax" / "bad" / "main.crn", "fn main() -> i32 { 1 }\n")
        write(
            self.corpus / "syntax" / "bad" / "expect.jsonl",
            json.dumps(diagnostic("E0001", 3, 4, 1, 4)) + "\n",
        )
        write(self.corpus / "runtime" / "good" / "main.crn", "fn main() -> i32 { ret 0; }\n")
        write(self.corpus / "runtime" / "good" / "stdout", "hi\n")
        write(self.corpus / "runtime" / "seven" / "main.crn", "fn main() -> i32 { ret 7; }\n")
        write(self.corpus / "runtime" / "seven" / "stdout", "")
        write(self.corpus / "runtime" / "seven" / "exit", "7\n")
        write(self.corpus / "runtime" / "deny" / "main.crn", "fn main() -> i32 { ret 0; }\n")
        write(self.corpus / "runtime" / "deny" / "deny_nondet", "")
        write(self.corpus / "runtime" / "args" / "main.crn", "fn main() -> i32 { ret 0; }\n")
        write(self.corpus / "runtime" / "args" / "args.json", '["x", "y"]\n')
        write(self.corpus / "runtime" / "args" / "stdout", "")
        write(self.corpus / "semantic" / "build" / "main.crn", "fn main() -> i32 { ret 0; }\n")
        write(self.corpus / "semantic" / "build" / "build_flags", "--emit=native\n")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_tool(self, *extra: str, env: dict | None = None):
        argv = [
            sys.executable,
            str(TOOL),
            "--corpus", str(self.corpus),
            "--cairn", str(self.cairn),
            *extra,
        ]
        merged = dict(os.environ)
        for key in list(merged):
            if key.startswith("FAKE_"):
                del merged[key]
        merged.update(env or {})
        return subprocess.run(argv, capture_output=True, text=True, env=merged)

    def test_accepts_every_case(self) -> None:
        done = self.run_tool()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("corpus: 6 cases, 6 passed, 0 failed", done.stdout)
        for name in ("syntax/bad", "runtime/good", "runtime/seven", "runtime/deny"):
            self.assertIn(f"ok   {name}", done.stdout)

    def test_reports_a_shifted_span(self) -> None:
        done = self.run_tool(env={"FAKE_SPAN_SHIFT": "1"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("FAIL syntax/bad", done.stdout)
        self.assertIn("missing 1x E0001 main.crn 3..4", done.stdout)
        self.assertIn("unexpected 1x E0001 main.crn 4..5", done.stdout)

    def test_requires_exit_one_on_a_rejection(self) -> None:
        done = self.run_tool(env={"FAKE_REJECT_EXIT": "0"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check exited 0, expected 1", done.stdout)

    def test_rejects_diagnostics_on_an_accepting_case(self) -> None:
        stray = json.dumps(diagnostic("E0001", 0, 1))
        done = self.run_tool(env={"FAKE_CLEAN_OUTPUT": stray})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("reported diagnostics on an accepting case", done.stdout)

    def test_detects_a_nonzero_check_exit(self) -> None:
        done = self.run_tool(env={"FAKE_CLEAN_EXIT": "2"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check exited 2, expected 0", done.stdout)

    def test_detects_stdout_and_exit_mismatch(self) -> None:
        done = self.run_tool("--filter", "good", env={"FAKE_RUN_SUFFIX": "extra"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("stdout differs", done.stdout)
        done = self.run_tool("--filter", "good", env={"FAKE_RUN_EXIT": "5"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("exit 5, expected 0", done.stdout)
        done = self.run_tool("--filter", "seven", env={"FAKE_RUN_EXIT": "0"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("exit 0, expected 7", done.stdout)

    def test_deny_nondet_requires_failure(self) -> None:
        done = self.run_tool("--filter", "deny", env={"FAKE_TEST_EXIT": "0"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("test --deny=nondet exited 0, expected 1", done.stdout)

    def test_deny_nondet_case_must_check_clean(self) -> None:
        done = self.run_tool("--filter", "deny", env={"FAKE_CLEAN_EXIT": "1"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("expected a clean check", done.stdout)

    def test_passes_program_arguments(self) -> None:
        expected = self.corpus / "runtime" / "args" / "stdout"
        expected.write_text("@--,x,y\n", encoding="utf-8")
        done = self.run_tool("--filter", "args", env={"FAKE_ECHO_ARGS": "1"})
        self.assertEqual(done.returncode, 0, done.stdout)
        expected.write_text("@--,x\n", encoding="utf-8")
        done = self.run_tool("--filter", "args", env={"FAKE_ECHO_ARGS": "1"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("stdout differs", done.stdout)

    def test_feeds_stdin_and_compares_stderr(self) -> None:
        case = self.corpus / "runtime" / "mirror"
        write(case / "main.crn", "fn main() -> i32 { ret 0; }\n")
        (case / "stdin").write_bytes(b"abc\n")
        (case / "stdout").write_bytes(b"abc\n")
        (case / "stderr").write_bytes(b"note\n")
        done = self.run_tool("--filter", "mirror", env={"FAKE_MIRROR_STDIN": "1"})
        self.assertEqual(done.returncode, 0, done.stdout)
        done = self.run_tool(
            "--filter", "mirror",
            env={"FAKE_MIRROR_STDIN": "1", "FAKE_STDERR": "extra\n"},
        )
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("stderr differs", done.stdout)

    def test_env_json_reaches_the_program(self) -> None:
        case = self.corpus / "runtime" / "envcase"
        write(case / "main.crn", "fn main() -> i32 { ret 0; }\n")
        write(case / "stdout", "teal\n")
        write(case / "env.json", json.dumps({"CAIRN_CASE_TOKEN": "teal"}) + "\n")
        done = self.run_tool("--filter", "envcase", env={"FAKE_ECHO_ENV": "CAIRN_CASE_TOKEN"})
        self.assertEqual(done.returncode, 0, done.stdout)
        (case / "env.json").unlink()
        done = self.run_tool("--filter", "envcase", env={"FAKE_ECHO_ENV": "CAIRN_CASE_TOKEN"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("stdout differs", done.stdout)
        write(case / "env.json", "[]\n")
        done = self.run_tool("--filter", "envcase")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("env.json must be an object", done.stdout)

    def test_warning_case_exits_zero_and_runs(self) -> None:
        case = self.corpus / "semantic" / "warn"
        warn = diagnostic("W0001", 30, 47, 3, 22)
        warn["severity"] = "warning"
        write(case / "main.crn", "fn main() -> i32 { ret 0; }\n")
        write(case / "expect.jsonl", json.dumps(warn) + "\n")
        write(case / "stdout", "ok\n")
        ok = {"FAKE_REJECT_EXIT": "0"}
        done = self.run_tool("--filter", "warn", env=ok)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("ok   semantic/warn", done.stdout)

    def test_warning_case_still_requires_exit_zero(self) -> None:
        case = self.corpus / "semantic" / "warn"
        warn = diagnostic("W0001", 30, 47, 3, 22)
        warn["severity"] = "warning"
        write(case / "main.crn", "fn main() -> i32 { ret 0; }\n")
        write(case / "expect.jsonl", json.dumps(warn) + "\n")
        write(case / "stdout", "ok\n")
        done = self.run_tool("--filter", "warn", env={"FAKE_REJECT_EXIT": "1"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check exited 1, expected 0", done.stdout)

    def test_warning_case_runs_and_compares_stdout(self) -> None:
        case = self.corpus / "semantic" / "warn"
        warn = diagnostic("W0001", 30, 47, 3, 22)
        warn["severity"] = "warning"
        write(case / "main.crn", "fn main() -> i32 { ret 0; }\n")
        write(case / "expect.jsonl", json.dumps(warn) + "\n")
        write(case / "stdout", "ok\n")
        done = self.run_tool(
            "--filter", "warn",
            env={"FAKE_REJECT_EXIT": "0", "FAKE_RUN_SUFFIX": "extra"},
        )
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("stdout differs", done.stdout)

    def test_mixed_case_is_a_rejection_and_is_not_run(self) -> None:
        case = self.corpus / "semantic" / "mixed"
        warn = diagnostic("W0001", 30, 47, 3, 22)
        warn["severity"] = "warning"
        write(case / "main.crn", "fn main() -> i32 { ret 0; }\n")
        write(
            case / "expect.jsonl",
            json.dumps(warn) + "\n" + json.dumps(diagnostic("E0101", 60, 64)) + "\n",
        )
        done = self.run_tool(
            "--filter", "mixed", env={"FAKE_RUN_SUFFIX": "extra"}
        )
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_record_keeps_a_warning_case_and_records_its_run(self) -> None:
        case = self.corpus / "semantic" / "warn"
        warn = diagnostic("W0001", 30, 47, 3, 22)
        warn["severity"] = "warning"
        write(case / "main.crn", "fn main() -> i32 { ret 0; }\n")
        write(case / "expect.jsonl", json.dumps(warn) + "\n")
        write(case / "stdout", "stale\n")
        done = self.run_tool(
            "--filter", "warn", "--record",
            env={"FAKE_REJECT_EXIT": "0", "FAKE_RUN_SUFFIX": "extra\n"},
        )
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("recorded warnings, continuing as an acceptance case", done.stdout)
        self.assertTrue((case / "expect.jsonl").exists())
        self.assertEqual((case / "stdout").read_bytes(), b"stale\nextra\n")

    def test_build_flag_rejection(self) -> None:
        done = self.run_tool("--filter", "build", env={"FAKE_BUILD_EXIT": "0"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("build exited 0, expected 1", done.stdout)
        done = self.run_tool("--filter", "build", env={"FAKE_BUILD_SILENT": "1"})
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("expected B0003", done.stdout)

    def test_list_and_filter(self) -> None:
        done = self.run_tool("--list")
        self.assertEqual(done.returncode, 0)
        self.assertEqual(
            done.stdout.split(),
            ["runtime/args", "runtime/deny", "runtime/good", "runtime/seven",
             "semantic/build", "syntax/bad"],
        )
        done = self.run_tool("--list", "--filter", "runtime")
        self.assertEqual(len(done.stdout.split()), 4)
        done = self.run_tool("--filter", "good")
        self.assertIn("corpus: 1 case, 1 passed, 0 failed", done.stdout)

    def test_parallel_matches_serial(self) -> None:
        serial = self.run_tool("-j", "1")
        parallel = self.run_tool("-j", "4")
        self.assertEqual(serial.returncode, 0, serial.stdout)
        self.assertEqual(parallel.returncode, 0, parallel.stdout)
        def lines(text):
            return [line for line in text.splitlines() if not line.startswith("corpus:")]

        self.assertEqual(lines(serial.stdout), lines(parallel.stdout))

    def test_record_writes_expect_jsonl_and_prints_it(self) -> None:
        forced = json.dumps(diagnostic("E0201", 10, 14, 2, 8))
        done = self.run_tool("--filter", "good", "--record", env={"FAKE_DIAG": forced})
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("record runtime/good", done.stdout)
        self.assertNotIn("FAIL", done.stdout)
        self.assertIn("recorded E0201 main.crn:2:8 10..14 fake diagnostic", done.stdout)
        recorded = (self.corpus / "runtime" / "good" / "expect.jsonl").read_text()
        self.assertEqual(json.loads(recorded)["code"], "E0201")
        # The rewritten case is a rejection case now, so the replay passes.
        done = self.run_tool()
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_record_accepting_case_writes_stdout_and_exit(self) -> None:
        write(self.corpus / "runtime" / "blank" / "main.crn", "fn main() -> i32 { ret 0; }\n")
        done = self.run_tool("--filter", "blank", "--record")
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual((self.corpus / "runtime" / "blank" / "stdout").read_bytes(), b"")
        self.assertIn("recorded exit 0 and 0 stdout bytes", done.stdout)


class RealCorpusShape(unittest.TestCase):
    """The checked-in corpus is what the runner will be pointed at."""

    def cases(self) -> list[Path]:
        return sorted(p.parent for p in CORPUS.glob("**/main.crn"))

    def test_every_group_has_cases(self) -> None:
        names = [case.relative_to(CORPUS).parts[0] for case in self.cases()]
        for group in ("syntax", "semantic", "traps", "runtime"):
            self.assertGreaterEqual(names.count(group), 6, group)

    def test_case_count(self) -> None:
        self.assertGreaterEqual(len(self.cases()), 50)

    def test_layout(self) -> None:
        for case in self.cases():
            self.assertTrue((case / "main.crn").exists(), case)
            expect = case / "expect.jsonl"
            codes = []
            if expect.exists():
                codes = [
                    json.loads(line)["code"]
                    for line in expect.read_text().splitlines() if line.strip()
                ]
            warns = bool(codes) and all(code.startswith("W") for code in codes)
            rejection = expect.exists() and not warns
            deny = (case / "deny_nondet").exists()
            flags = (case / "build_flags").exists()
            if flags:
                self.assertFalse(rejection or deny, f"{case}: build_flags is exclusive")
                for name in ("stdout", "exit", "args.json", "stdin", "stderr",
                             "env.json"):
                    self.assertFalse((case / name).exists(), f"{case}: {name} with build_flags")
            elif rejection:
                self.assertFalse(deny, f"{case}: reject and deny are exclusive")
                for name in ("stdout", "exit", "args.json", "stdin", "stderr",
                             "env.json"):
                    self.assertFalse((case / name).exists(), f"{case}: {name} on a rejection")
            elif not deny:
                self.assertTrue((case / "stdout").exists(), f"{case}: no expected stdout")
            for path in case.rglob("*"):
                if path.is_dir():
                    continue
                name = path.relative_to(case).as_posix()
                known = name in ("main.crn", "expect.jsonl", "stdout", "stderr",
                                 "stdin", "env.json", "exit", "args.json",
                                 "deny_nondet", "build_flags", "cflags")
                self.assertTrue(known or name.startswith("lib/"), f"{case}: stray {name}")
            if (case / "exit").exists():
                int((case / "exit").read_text().strip())
            if (case / "args.json").exists():
                self.assertIsInstance(json.loads((case / "args.json").read_text()), list)
            if (case / "env.json").exists():
                self.assertIsInstance(json.loads((case / "env.json").read_text()), dict)

    def test_spans_point_at_source(self) -> None:
        checked = 0
        for case in self.cases():
            expect_path = case / "expect.jsonl"
            if not expect_path.exists():
                continue
            for line in expect_path.read_text().splitlines():
                if not line.strip():
                    continue
                item = json.loads(line)
                self.assertIn(item["code"], CODES, case)
                source = case / item["file"]
                self.assertTrue(source.exists(), f"{case}: {item['file']} is missing")
                data = source.read_bytes()
                start, end = item["start"], item["end"]
                self.assertGreaterEqual(start, 0, case)
                self.assertGreater(end, start, f"{case}: end is exclusive")
                self.assertLessEqual(end, len(data), case)
                line_no, col = line_col(data, start)
                self.assertEqual((line_no, col), (item["line"], item["col"]), case)
                if "text" in item:
                    self.assertEqual(
                        data[start:end].decode("utf-8"), item["text"], f"{case}: {item}"
                    )
                checked += 1
        self.assertGreaterEqual(checked, 40)

    def test_runner_replays_the_whole_corpus(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="cairn-replay-"))
        try:
            cairn = tmp / "cairn"
            write(cairn, FAKE)
            cairn.chmod(0o755)
            env = dict(os.environ)
            env.pop("FAKE_ECHO_ARGS", None)
            done = subprocess.run(
                [
                    sys.executable,
                    str(TOOL),
                    "--cairn", str(cairn),
                    "-j", "8",
                ],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            count = len(self.cases())
            self.assertIn(f"corpus: {count} cases, {count} passed, 0 failed", done.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def line_col(data: bytes, offset: int) -> tuple[int, int]:
    line = data.count(b"\n", 0, offset) + 1
    last = data.rfind(b"\n", 0, offset)
    return line, offset - last


if __name__ == "__main__":
    unittest.main()
