#!/usr/bin/env python3
"""Run the Boofhead conformance corpus.

A case is a directory holding `main.bh`. A case with `expect.jsonl` is a diagnostic
case: `boofhead check --format=json` must match the expected multiset of
`(code, normalized file, start, end)`. When any expected code is not a warning it is a
rejection and check must exit 1. When every expected code is a warning the case still
accepts, so check must exit 0 and the program then runs like an acceptance case. That
is the only way to assert a warning and the silence of a `_name` that must not warn. A
case without `expect.jsonl` is an acceptance case: check must be clean, then
`boofhead run` must match `stdout` byte for
byte and `exit`. `stderr` is compared the same way when the file exists, and `stdin`
is fed to the program, otherwise the program reads end of file. `env.json` is an
object of variables added to the run environment, so a case that reads the
environment does not depend on the host.

A case carrying `build_flags` is a host-flag rejection: `boofhead build main.bh <flags>`
must exit 1 with a `B0003` diagnostic naming `main.bh`. Those flags have no source
span, so the code and the file are the whole evidence. A diagnostic case carrying
`build_diagnostics` must also fail `boofhead build main.bh` and
`boofhead build main.bh --emit=asm` with exit 1 and the same diagnostics as check.
`--boofhead` and `--corpus` exist so the runner can be tested against a fake compiler
and a synthetic corpus.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CORPUS = ROOT / "corpus"
DEFAULT_BOOFHEAD = ROOT / "boofhead"
TIMEOUT = 300


class Problem(Exception):
    pass


def norm_file(case_dir: Path, name: str) -> str:
    """Display path normalized against the case directory."""
    path = Path(name)
    if path.is_absolute():
        try:
            path = path.resolve().relative_to(case_dir.resolve())
        except ValueError:
            return path.as_posix()
    return os.path.normpath(path.as_posix()).replace(os.sep, "/")


def read_bytes(path: Path) -> bytes:
    return path.read_bytes() if path.exists() else b""


def read_jsonl(text: str, what: str) -> list[dict]:
    items: list[dict] = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise Problem(f"{what} line {number} is not JSON: {exc}")
        if not isinstance(obj, dict):
            raise Problem(f"{what} line {number} is not an object")
        for key in ("code", "file", "start", "end"):
            if key not in obj:
                raise Problem(f"{what} line {number} has no {key}")
        items.append(obj)
    return items


def diagnostic_key(case_dir: Path, diag: dict) -> tuple[str, str, int, int]:
    return (
        str(diag["code"]),
        norm_file(case_dir, str(diag["file"])),
        int(diag["start"]),
        int(diag["end"]),
    )


def invoke(
    argv: list[str],
    cwd: Path,
    stdin: bytes | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    """Run one command. No stdin bytes means end of file, never the terminal."""
    try:
        return subprocess.run(
            argv,
            cwd=str(cwd),
            input=stdin if stdin is not None else b"",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=TIMEOUT,
            env=env,
        )
    except FileNotFoundError as exc:
        raise Problem(f"cannot run {argv[0]}: {exc}")
    except subprocess.TimeoutExpired:
        raise Problem(f"{' '.join(argv[1:])} timed out after {TIMEOUT}s")


def check_json(case_dir: Path, compiler: Path) -> list[dict]:
    """Run `boofhead check --format=json`, returning the parsed diagnostics."""
    argv = [str(compiler), "check", "--format=json", "main.bh"]
    done = invoke(argv, case_dir)
    if done.returncode not in (0, 1):
        raise Problem(
            f"{' '.join(argv[1:])} exited {done.returncode}, "
            f"stderr: {done.stderr.decode('utf-8', 'replace').strip()}"
        )
    try:
        text = done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise Problem("diagnostics are not valid UTF-8")
    return read_jsonl(text, "check output")


def expect_diagnostics(
    case_dir: Path, compiler: Path, expected: list[dict]
) -> list[str]:
    argv = [str(compiler), "check", "--format=json", "main.bh"]
    done = invoke(argv, case_dir)
    actual = read_jsonl(done.stdout.decode("utf-8", "replace"), "check output")
    problems: list[str] = []
    # A case whose every expected code is a warning accepts, because a warning does
    # not fail a check. Any error code makes it a rejection.
    warnings = bool(expected) and all(
        str(item["code"]).startswith("W") for item in expected
    )
    want_exit = 0 if warnings else 1
    if done.returncode != want_exit:
        problems.append(f"check exited {done.returncode}, expected {want_exit}")
    want = Counter(diagnostic_key(case_dir, item) for item in expected)
    have = Counter(diagnostic_key(case_dir, item) for item in actual)
    for key, count in sorted((want - have).items()):
        problems.append(
            f"missing {count}x {key[0]} {key[1]} {key[2]}..{key[3]}"
        )
    for key, count in sorted((have - want).items()):
        problems.append(
            f"unexpected {count}x {key[0]} {key[1]} {key[2]}..{key[3]}"
        )
    if warnings:
        problems.extend(expect_acceptance(case_dir, compiler, clean=False))
    elif (case_dir / "build_diagnostics").exists():
        problems.extend(expect_build_diagnostics(case_dir, compiler, actual))
    return problems


def plain_diagnostics(case_dir: Path, text: str) -> list[tuple[str, str, int, int, str]]:
    """Extract the diagnostic header lines from plain-text compiler output."""
    pattern = re.compile(
        r"^(?:error|warning)\[([A-Z]\d{4})\] (.+?):(\d+):(\d+): (.*)$",
        re.MULTILINE,
    )
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return [
        (code, norm_file(case_dir, path), int(line), int(col), message)
        for code, path, line, col, message in pattern.findall(text)
    ]


def expect_build_diagnostics(
    case_dir: Path, compiler: Path, check_diags: list[dict]
) -> list[str]:
    """Build must emit the same diagnostics as check for both C and asm."""
    want = Counter(
        (
            str(diag["code"]),
            norm_file(case_dir, str(diag["file"])),
            int(diag.get("line", 1)),
            int(diag.get("col", 1)),
            str(diag.get("message", "")),
        )
        for diag in check_diags
    )
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="boofhead-build-diag-") as tmp:
        out = str(Path(tmp) / "out")
        for label, extra in (("build", []), ("build --emit=asm", ["--emit=asm"])):
            argv = [str(compiler), "build", "main.bh", *extra, "-o", out]
            done = invoke(argv, case_dir)
            if done.returncode != 1:
                problems.append(
                    f"{label} exited {done.returncode}, expected 1, "
                    f"stderr: {done.stderr.decode('utf-8', 'replace').strip()[:400]}"
                )
            have = Counter(
                plain_diagnostics(
                    case_dir, done.stderr.decode("utf-8", "replace")
                )
            )
            for key, count in sorted((want - have).items()):
                problems.append(f"{label} missing {count}x {key}")
            for key, count in sorted((have - want).items()):
                problems.append(f"{label} unexpected {count}x {key}")
    return problems


def expect_acceptance(
    case_dir: Path, compiler: Path, clean: bool = True
) -> list[str]:
    problems: list[str] = []
    if clean:
        argv = [str(compiler), "check", "--format=json", "main.bh"]
        done = invoke(argv, case_dir)
        if done.returncode != 0:
            text = done.stdout.decode("utf-8", "replace").strip()
            problems.append(f"check exited {done.returncode}, expected 0: {text[:400]}")
            return problems
        stray = done.stdout.decode("utf-8", "replace").strip()
        if stray:
            problems.append(
                f"check reported diagnostics on an accepting case: {stray[:400]}"
            )
            return problems

    args = []
    if (case_dir / "args.json").exists():
        raw = json.loads((case_dir / "args.json").read_text(encoding="utf-8"))
        if not isinstance(raw, list) or not all(isinstance(a, str) for a in raw):
            raise Problem("args.json must be an array of strings")
        args = raw
    run_argv = [str(compiler), "run", "main.bh"]
    if args:
        run_argv.append("--")
        run_argv.extend(args)
    done = invoke(
        run_argv,
        case_dir,
        stdin=read_bytes(case_dir / "stdin"),
        env=run_env(case_dir),
    )
    expected_out = read_bytes(case_dir / "stdout")
    if done.stdout != expected_out:
        problems.append(
            "stdout differs: expected "
            f"{expected_out!r}, got {done.stdout!r}"
        )
    stderr_path = case_dir / "stderr"
    if stderr_path.exists() and done.stderr != stderr_path.read_bytes():
        problems.append(
            f"stderr differs: expected {stderr_path.read_bytes()!r}, "
            f"got {done.stderr!r}"
        )
    exit_file = case_dir / "exit"
    expected_code = int(exit_file.read_text().strip()) if exit_file.exists() else 0
    if done.returncode != expected_code:
        problems.append(f"exit {done.returncode}, expected {expected_code}")
    return problems


def run_env(case_dir: Path) -> dict[str, str]:
    """The host environment plus the case's `env.json`, which is an object."""
    env = dict(os.environ)
    path = case_dir / "env.json"
    if not path.exists():
        return env
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in raw.items()
    ):
        raise Problem("env.json must be an object of string values")
    env.update(raw)
    return env


def expect_nondet_denied(case_dir: Path, compiler: Path) -> list[str]:
    problems: list[str] = []
    # A crashing compiler also exits 1, so require the program to check clean.
    done = invoke([str(compiler), "check", "--format=json", "main.bh"], case_dir)
    if done.returncode != 0 or done.stdout.strip():
        problems.append(
            f"check on a deny_nondet case exited {done.returncode} "
            "with diagnostics, expected a clean check"
        )
        return problems
    argv = [str(compiler), "test", "main.bh", "--deny=nondet"]
    done = invoke(argv, case_dir)
    if done.returncode != 1:
        problems.append(f"test --deny=nondet exited {done.returncode}, expected 1")
    return problems


def expect_ambient_check(case_dir: Path, compiler: Path) -> list[str]:
    """Default check stays clean; --deny=ambient matches expect_ambient.jsonl."""
    problems: list[str] = []
    plain = invoke([str(compiler), "check", "--format=json", "main.bh"], case_dir)
    if plain.returncode != 0 or plain.stdout.strip():
        problems.append(
            f"default check on a deny_ambient case exited {plain.returncode} "
            f"with diagnostics, expected a clean check: "
            f"{plain.stdout.decode('utf-8', 'replace').strip()[:300]}"
        )
        return problems
    done = invoke(
        [str(compiler), "check", "--format=json", "--deny=ambient", "main.bh"],
        case_dir,
    )
    actual = read_jsonl(done.stdout.decode("utf-8", "replace"), "check output")
    expect_path = case_dir / "expect_ambient.jsonl"
    if not expect_path.exists():
        if done.returncode != 0:
            problems.append(
                f"check --deny=ambient exited {done.returncode}, expected 0: "
                f"{done.stdout.decode('utf-8', 'replace').strip()[:300]}"
            )
        if actual:
            problems.append(f"unexpected ambient diagnostics: {actual[:2]}")
        return problems
    expected = read_jsonl(expect_path.read_text(encoding="utf-8"), "expect_ambient.jsonl")
    want_exit = 0 if expected and all(
        str(item["code"]).startswith("W") for item in expected
    ) else 1
    if done.returncode != want_exit:
        problems.append(f"check --deny=ambient exited {done.returncode}, expected {want_exit}")
    want = Counter(diagnostic_key(case_dir, item) for item in expected)
    have = Counter(diagnostic_key(case_dir, item) for item in actual)
    for key, count in sorted((want - have).items()):
        problems.append(f"missing ambient {count}x {key[0]} {key[1]} {key[2]}..{key[3]}")
    for key, count in sorted((have - want).items()):
        problems.append(f"unexpected ambient {count}x {key[0]} {key[1]} {key[2]}..{key[3]}")
    return problems


def expect_build_rejected(case_dir: Path, compiler: Path) -> list[str]:
    """A host flag outside Boofhead-0 is B0003. The span is the root file, not source."""
    flags = (case_dir / "build_flags").read_text(encoding="utf-8").split()
    if (case_dir / "expect.jsonl").exists():
        return ["build_flags and expect.jsonl are exclusive"]
    argv = [str(compiler), "build", "main.bh", *flags]
    done = invoke(argv, case_dir)
    output = (done.stdout + done.stderr).decode("utf-8", "replace")
    problems: list[str] = []
    if done.returncode != 1:
        problems.append(f"build exited {done.returncode}, expected 1")
    codes = re.findall(r"\b([A-Z]\d{4})\b", output)
    if "B0003" not in codes:
        problems.append(f"expected B0003, got: {output.strip()[:200]!r}")
    if "main.bh" not in output:
        problems.append("B0003 diagnostic does not name main.bh")
    return problems


def run_case(case_dir: Path, compiler: Path) -> list[str]:
    if (case_dir / "deny_nondet").exists():
        return expect_nondet_denied(case_dir, compiler)
    if (case_dir / "deny_ambient").exists():
        return expect_ambient_check(case_dir, compiler)
    if (case_dir / "build_flags").exists():
        return expect_build_rejected(case_dir, compiler)
    expect_path = case_dir / "expect.jsonl"
    if expect_path.exists():
        expected = read_jsonl(expect_path.read_text(encoding="utf-8"), "expect.jsonl")
        return expect_diagnostics(case_dir, compiler, expected)
    return expect_acceptance(case_dir, compiler)


def display_name(corpus: Path, case_dir: Path) -> str:
    return case_dir.relative_to(corpus).as_posix()


def discover(corpus: Path, needle: str) -> list[Path]:
    cases: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(corpus):
        dirnames.sort()
        if "main.bh" in filenames:
            dirnames[:] = []
            case_dir = Path(dirpath)
            if needle in display_name(corpus, case_dir):
                cases.append(case_dir)
    return sorted(cases, key=lambda p: display_name(corpus, p))


def record(case_dir: Path, compiler: Path) -> list[str]:
    """Rewrite a case from the compiler. Prints the diagnostics it records."""
    if (case_dir / "deny_nondet").exists():
        return ["skipped (deny_nondet)"]
    if (case_dir / "deny_ambient").exists():
        return ["skipped (deny_ambient)"]
    if (case_dir / "build_flags").exists():
        return ["skipped (build_flags)"]
    notes: list[str] = []
    diags = check_json(case_dir, compiler)
    expect_path = case_dir / "expect.jsonl"
    if diags:
        ordered = sorted(
            diags,
            key=lambda d: (norm_file(case_dir, str(d["file"])), int(d["start"]), str(d["code"])),
        )
        lines = []
        for diag in ordered:
            item = {
                "code": str(diag["code"]),
                "severity": str(diag.get("severity", "error")),
                "file": norm_file(case_dir, str(diag["file"])),
                "line": int(diag.get("line", 1)),
                "col": int(diag.get("col", 1)),
                "start": int(diag["start"]),
                "end": int(diag["end"]),
                "message": str(diag.get("message", "")),
            }
            lines.append(json.dumps(item, ensure_ascii=False, separators=(",", ":")))
            notes.append(
                f"recorded {item['code']} {item['file']}:{item['line']}:{item['col']} "
                f"{item['start']}..{item['end']} {item['message']}"
            )
        expect_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        if any(str(diag.get("severity", "error")) == "error" for diag in diags):
            return notes
        notes.append("recorded warnings, continuing as an acceptance case")
    elif expect_path.exists():
        expect_path.unlink()
        notes.append("removed expect.jsonl: check is clean")
    args = []
    if (case_dir / "args.json").exists():
        raw = json.loads((case_dir / "args.json").read_text(encoding="utf-8"))
        if not isinstance(raw, list) or not all(isinstance(a, str) for a in raw):
            raise Problem("args.json must be an array of strings")
        args = raw
    run_argv = [str(compiler), "run", "main.bh"]
    if args:
        run_argv.append("--")
        run_argv.extend(args)
    done = invoke(
        run_argv,
        case_dir,
        stdin=read_bytes(case_dir / "stdin"),
        env=run_env(case_dir),
    )
    (case_dir / "stdout").write_bytes(done.stdout)
    exit_file = case_dir / "exit"
    if done.returncode == 0:
        if exit_file.exists():
            exit_file.unlink()
    else:
        exit_file.write_text(f"{done.returncode}\n", encoding="utf-8")
    stderr_path = case_dir / "stderr"
    if stderr_path.exists():
        stderr_path.write_bytes(done.stderr)
        notes.append(f"rewrote {len(done.stderr)} stderr bytes")
    elif done.stderr:
        notes.append("stderr is unrecorded, add a stderr file to pin it")
    notes.append(f"recorded exit {done.returncode} and {len(done.stdout)} stdout bytes")
    return notes


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Run the Boofhead conformance corpus.")
    parser.add_argument("--filter", default="", metavar="SUBSTR",
                        help="only run cases whose name contains SUBSTR")
    parser.add_argument("--list", action="store_true", help="list case names and exit")
    parser.add_argument("--record", action="store_true",
                        help="rewrite expect.jsonl, stdout, stderr, and exit from the compiler")
    parser.add_argument("--boofhead", default=str(DEFAULT_BOOFHEAD), metavar="PATH",
                        help="compiler launcher, default ./boofhead")
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS), metavar="PATH",
                        help="corpus root, default ./corpus")
    parser.add_argument("-j", "--jobs", type=int, default=0, metavar="N",
                        help="parallel cases, default one per cpu")
    opts = parser.parse_args(argv)

    corpus = Path(opts.corpus).resolve()
    if not corpus.is_dir():
        print(f"corpus: no such directory {corpus}", file=sys.stderr)
        return 2
    cases = discover(corpus, opts.filter)
    if not cases:
        print("corpus: no cases found", file=sys.stderr)
        return 2
    if opts.list:
        for case_dir in cases:
            print(display_name(corpus, case_dir))
        return 0
    compiler = Path(opts.boofhead)
    if not compiler.is_absolute():
        compiler = (Path.cwd() / compiler).resolve()
    else:
        compiler = compiler.resolve()
    if not compiler.exists():
        print(f"corpus: no such compiler {compiler}", file=sys.stderr)
        return 2

    jobs = opts.jobs if opts.jobs > 0 else max(1, os.cpu_count() or 1)
    started = time.monotonic()
    failures = 0
    names: list[str] = []
    problems: dict[str, list[str]] = {}

    def work(case_dir: Path):
        try:
            if opts.record:
                return display_name(corpus, case_dir), 0, record(case_dir, compiler)
            found = run_case(case_dir, compiler)
            return display_name(corpus, case_dir), len(found), found
        except Problem as exc:
            return display_name(corpus, case_dir), 1, [str(exc)]

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for name, count, messages in pool.map(work, cases):
            names.append(name)
            if count:
                failures += 1
            problems[name] = messages

    for name in sorted(names):
        messages = problems.get(name, [])
        if opts.record:
            print(f"record {name}")
        elif messages:
            print(f"FAIL {name}")
        else:
            print(f"ok   {name}")
        for message in messages:
            print(f"     {message}")

    elapsed = time.monotonic() - started
    total = len(cases)
    noun = "case" if total == 1 else "cases"
    verb = "recorded" if opts.record else "passed"
    print(
        f"corpus: {total} {noun}, {total - failures} {verb}, "
        f"{failures} failed in {elapsed:.2f}s (j={jobs})"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
