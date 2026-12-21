#!/usr/bin/env python3
"""Aggregate runner for the Osprey comparison suite.

Verifies every manifest in `examples/osprey/manifests/`, runs every positive
Boofhead port against its recorded expected output, runs the negative-case and
website-doc coverage checkers, and optionally runs the Lean gate.

Run from the repository root:

  python3 tools/osprey_examples.py --check
  python3 tools/osprey_examples.py --check --skip-lean
  python3 tools/osprey_examples.py --record
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples" / "osprey"
MANIFESTS = EXAMPLES / "manifests"
GATE = ROOT / "gates" / "OSPREY-EXAMPLES.txt"
BOOFHEAD = ROOT / "boofhead"
EXPECTED_COUNTS = {
    "runtime_sources": 17,
    "cleanarch_sources": 29,
    "discipline_sources": 43,
    "proof_safety_sources": 8,
    "doc_blocks": 141,
    "failures": 331,
}


class Failure(Exception):
    pass


def load(name: str):
    path = MANIFESTS / name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise Failure(f"cannot read {path.relative_to(ROOT)}: {exc}")


def resolve(rel: str, base: Path) -> Path:
    path = Path(rel)
    if path.is_absolute():
        return path
    candidate = base / path
    return candidate if candidate.exists() else ROOT / path


def expect_mapping(mapping: dict[Path, Path], program: Path, output: Path, label: str) -> None:
    program = program.resolve()
    output = output.resolve()
    if not program.exists():
        raise Failure(f"{label}: missing Boofhead program {program.relative_to(ROOT)}")
    if not output.exists():
        raise Failure(f"{label}: missing expected output {output.relative_to(ROOT)}")
    previous = mapping.get(program)
    if previous is not None and previous != output:
        raise Failure(
            f"{label}: conflicting expected outputs for {program.relative_to(ROOT)}"
        )
    mapping[program] = output


def collect_manifests() -> tuple[dict[Path, Path], dict]:
    mapping: dict[Path, Path] = {}
    summary: dict = {}

    # Runtime handlers/testing/wasm/python: repo-relative paths.
    runtime = load("runtime.json")
    if not isinstance(runtime, list):
        raise Failure("runtime.json: expected a list")
    for entry in runtime:
        if entry.get("boofhead"):
            expect_mapping(
                mapping,
                resolve(entry["boofhead"], ROOT),
                resolve(entry["expected_output"], ROOT),
                "runtime",
            )
    summary["runtime_sources"] = len(runtime)
    summary["runtime_statuses"] = count_status(runtime)

    # Disciplines and proof safety: paths are relative to examples/osprey.
    disciplines = load("disciplines.json")
    if not isinstance(disciplines, list):
        raise Failure("disciplines.json: expected a list")
    for entry in disciplines:
        if entry.get("boofhead"):
            expect_mapping(
                mapping,
                resolve(entry["boofhead"], EXAMPLES),
                resolve(entry["expected_output"], EXAMPLES),
                "disciplines",
            )
    summary["discipline_sources"] = len(disciplines)
    summary["discipline_statuses"] = count_status(disciplines)

    proof_safety = load("proof_safety.json")
    if not isinstance(proof_safety, list):
        raise Failure("proof_safety.json: expected a list")
    for entry in proof_safety:
        if entry.get("boofhead"):
            expect_mapping(
                mapping,
                resolve(entry["boofhead"], EXAMPLES),
                resolve(entry["expected_output"], EXAMPLES),
                "proof_safety",
            )
    summary["proof_safety_sources"] = len(proof_safety)
    summary["proof_safety_statuses"] = count_status(proof_safety)

    # Cleanarch: one consolidated program and its expected output.
    cleanarch = load("cleanarch.json")
    if not isinstance(cleanarch, dict) or not isinstance(cleanarch.get("files"), list):
        raise Failure("cleanarch.json: expected an object with a files list")
    expect_mapping(
        mapping,
        resolve(cleanarch["boofhead_program"], ROOT),
        resolve(cleanarch["expected_output"], ROOT),
        "cleanarch",
    )
    summary["cleanarch_sources"] = len(cleanarch["files"])
    summary["cleanarch_statuses"] = count_status(cleanarch["files"])
    summary["cleanarch_tests"] = cleanarch.get("test_counts", {})

    # Website docs: every block with a port points at a repo-relative program.
    docs = load("docs.json")
    if not isinstance(docs, dict) or not isinstance(docs.get("blocks"), list):
        raise Failure("docs.json: expected an object with a blocks list")
    for entry in docs["blocks"]:
        if entry.get("boofhead"):
            expect_mapping(
                mapping,
                resolve(entry["boofhead"], ROOT),
                resolve(entry["expected_output"], ROOT),
                "docs",
            )
    for name in docs.get("ports", []):
        if not (EXAMPLES / "docs" / name).exists():
            raise Failure(f"docs.json: listed port missing: examples/osprey/docs/{name}")
    summary["doc_blocks"] = len(docs["blocks"])
    summary["doc_statuses"] = docs.get("summary", {}).get("by_status", {})
    summary["doc_ports"] = len(docs.get("ports", []))

    # Failscompilation: manifest is checked by tools/osprey_negatives.py.
    failures = load("failscompilation.json")
    if not isinstance(failures, dict) or not isinstance(failures.get("fixtures"), list):
        raise Failure("failscompilation.json: expected an object with a fixtures list")
    summary["failures"] = len(failures["fixtures"])
    summary["failure_statuses"] = count_status(failures["fixtures"])

    # Every positive .bh port under examples/osprey (excluding negative cases)
    # must have an expected output, and every manifest entry must be a real port.
    positive = sorted(
        path.resolve()
        for path in EXAMPLES.rglob("*.bh")
        if "failscompilation" not in path.relative_to(EXAMPLES).parts
    )
    unmapped = [path for path in positive if path not in mapping]
    if unmapped:
        rel = ", ".join(str(path.relative_to(ROOT)) for path in unmapped)
        raise Failure(f"positive Boofhead ports without expected output: {rel}")
    on_disk = {path.resolve() for path in positive}
    stale = [path for path in mapping if path not in on_disk]
    if stale:
        rel = ", ".join(str(path.relative_to(ROOT)) for path in stale)
        raise Failure(f"manifest points at missing positive port: {rel}")

    for key, want in EXPECTED_COUNTS.items():
        got = summary[key]
        if got != want:
            raise Failure(f"{key}: manifest has {got}, expected {want}")
    summary["positive_ports"] = len(positive)

    # Port coverage by category from manifest files, for the report.
    summary["positive_by_category"] = {
        "runtime": len({p for p in positive if p.is_relative_to(EXAMPLES / "handlers")
                         or p.is_relative_to(EXAMPLES / "testing")
                         or p.is_relative_to(EXAMPLES / "wasm")
                         or p.is_relative_to(EXAMPLES / "python")}),
        "disciplines": len({p for p in positive if p.is_relative_to(EXAMPLES / "disciplines")}),
        "proof_safety": len({p for p in positive if p.is_relative_to(EXAMPLES / "proof")}),
        "cleanarch_todo": len({p for p in positive if p.is_relative_to(EXAMPLES / "cleanarch_todo")}),
        "docs": len({p for p in positive if p.is_relative_to(EXAMPLES / "docs")}),
    }
    return mapping, summary


def count_status(entries: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in entries:
        status = str(entry.get("status", "unknown"))
        counts[status] = counts.get(status, 0) + 1
    return dict(sorted(counts.items()))


def run_positive(mapping: dict[Path, Path], jobs: int) -> list[str]:
    """Run every positive port; return a failure description per failing port."""
    env = dict(os.environ)
    env["BOOFHEAD_CACHE"] = str(ROOT / "build" / "osprey-examples-cache")
    env["BOOFHEAD_TMPDIR"] = str(ROOT / "build" / "osprey-examples-tmp")
    (ROOT / "build" / "osprey-examples-tmp").mkdir(parents=True, exist_ok=True)

    # Build/refresh stage 0 once before workers share the cache directory.
    first = subprocess.run(
        [str(BOOFHEAD), "--version"], cwd=ROOT, env=env,
        capture_output=True, text=True, timeout=180,
    )
    if first.returncode != 0:
        raise Failure(f"boofhead launcher failed: {first.stderr.strip() or first.stdout.strip()}")

    programs = sorted(mapping)

    def one(program: Path) -> tuple[Path, str | None]:
        try:
            done = subprocess.run(
                [str(BOOFHEAD), "run", str(program.relative_to(ROOT))],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=180,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return program, f"cannot run: {exc}"
        if done.returncode != 0:
            detail = (done.stderr.strip() or done.stdout.strip()).splitlines()
            tail = detail[-1] if detail else "no output"
            return program, f"exit {done.returncode}: {tail}"
        expected = mapping[program].read_text(encoding="utf-8")
        if done.stdout != expected:
            return program, "stdout differs from expected output"
        return program, None

    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for program, error in pool.map(one, programs):
            if error:
                failures.append(f"{program.relative_to(ROOT)}: {error}")
    return failures


def run_tool(label: str, argv: list[str], timeout: int) -> tuple[bool, str]:
    try:
        done = subprocess.run(
            argv, cwd=ROOT, capture_output=True, text=True, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"{label}: cannot run: {exc}"
    output = (done.stdout + done.stderr).strip()
    if done.returncode != 0:
        lines = output.splitlines()[-12:]
        return False, f"{label} failed (exit {done.returncode}):\n  " + "\n  ".join(lines)
    lines = [line for line in output.splitlines() if line.strip()]
    return True, lines[-1] if lines else f"{label}: ok"


def docs_check() -> tuple[bool, str]:
    script = ROOT / "tools" / "osprey_docs_examples.py"
    if not script.exists():
        return True, "osprey docs checker absent (skipped)"
    repo = Path(os.environ.get("OSPREY_REPO", "/tmp/opencode/osprey"))
    if (repo / "src" / "toolchain" / "website" / "src").exists():
        return run_tool(
            "docs examples",
            [sys.executable, str(script), "--check", "--osprey-root", str(repo)],
            120,
        )
    return run_tool(
        "docs examples",
        [sys.executable, str(script), "--offline"],
        60,
    )


def fmt_statuses(statuses: dict[str, int]) -> str:
    return ", ".join(f"{count} {status}" for status, count in statuses.items()) or "none"


def build_report(summary: dict, checks: list[tuple[str, bool, str]]) -> tuple[str, bool]:
    ok = all(passed for _, passed, _ in checks)
    lines = [
        "Osprey comparison suite",
        f"source counts: runtime {summary['runtime_sources']} ({fmt_statuses(summary['runtime_statuses'])}), "
        f"cleanarch {summary['cleanarch_sources']} ({fmt_statuses(summary['cleanarch_statuses'])}), "
        f"disciplines {summary['discipline_sources']} ({fmt_statuses(summary['discipline_statuses'])}), "
        f"proof safety {summary['proof_safety_sources']} ({fmt_statuses(summary['proof_safety_statuses'])}), "
        f"docs blocks {summary['doc_blocks']} ({fmt_statuses(summary['doc_statuses'])}), "
        f"failscompilation {summary['failures']} ({fmt_statuses(summary['failure_statuses'])})",
        f"positive Boofhead ports: {summary['positive_ports']} "
        f"(runtime {summary['positive_by_category']['runtime']}, "
        f"disciplines {summary['positive_by_category']['disciplines']}, "
        f"proof safety {summary['positive_by_category']['proof_safety']}, "
        f"cleanarch_todo {summary['positive_by_category']['cleanarch_todo']}, "
        f"docs {summary['positive_by_category']['docs']})",
        f"cleanarch TAP tests: {summary['cleanarch_tests'].get('ported', '?')} ported, "
        f"{summary['cleanarch_tests'].get('passed', '?')} passed, "
        f"{summary['cleanarch_tests'].get('matrix_assertions', '?')} matrix assertions",
    ]
    for label, passed, detail in checks:
        lines.append(f"{'PASS' if passed else 'FAIL'} {label}: {detail}")
    lines.append(f"verdict: {'PASS' if ok else 'FAIL'}")
    return "\n".join(lines) + "\n", ok


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="run all checks (default)")
    parser.add_argument("--record", action="store_true", help="write gates/OSPREY-EXAMPLES.txt")
    parser.add_argument("--skip-lean", action="store_true", help="do not run tools/lean_check.py")
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 4),
                        help="parallel positive-port runs (default: up to 8)")
    parser.add_argument("--verbose", action="store_true", help="print per-port progress")
    args = parser.parse_args(argv)
    if args.record:
        args.check = True
    started = time.monotonic()

    try:
        mapping, summary = collect_manifests()
    except Failure as exc:
        print(f"osprey-examples: {exc}", file=sys.stderr)
        return 1

    checks: list[tuple[str, bool, str]] = []
    if args.verbose:
        print(f"running {len(mapping)} positive Boofhead ports with --jobs={args.jobs}")
    try:
        port_failures = run_positive(mapping, max(1, args.jobs))
    except Failure as exc:
        print(f"osprey-examples: {exc}", file=sys.stderr)
        return 1
    checks.append((
        "positive ports",
        not port_failures,
        f"{len(mapping) - len(port_failures)}/{len(mapping)} matched expected outputs"
        + (": " + "; ".join(port_failures[:5]) if port_failures else ""),
    ))

    negatives = ROOT / "tools" / "osprey_negatives.py"
    if negatives.exists():
        passed, detail = run_tool(
            "failscompilation",
            [sys.executable, str(negatives), "--check"],
            180,
        )
    else:
        passed, detail = False, "tools/osprey_negatives.py missing"
    checks.append(("failscompilation", passed, detail))

    passed, detail = docs_check()
    checks.append(("docs coverage", passed, detail))

    if args.skip_lean:
        checks.append(("lean gate", True, "skipped (--skip-lean)"))
    elif (ROOT / "tools" / "lean_check.py").exists():
        passed, detail = run_tool(
            "lean gate",
            [sys.executable, str(ROOT / "tools" / "lean_check.py"), "--check"],
            600,
        )
        checks.append(("lean gate", passed, detail))
    else:
        checks.append(("lean gate", False, "tools/lean_check.py missing"))

    for label, passed, detail in checks:
        print(f"{'PASS' if passed else 'FAIL'} {label}: {detail}")
    report, ok = build_report(summary, checks)
    if args.record:
        GATE.write_text(report, encoding="utf-8")
        print(f"recorded {GATE.relative_to(ROOT)}")
    print(f"elapsed: {time.monotonic() - started:.1f}s")
    print(f"verdict: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
