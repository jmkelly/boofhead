#!/usr/bin/env python3
"""Validate Boofhead's port of Osprey's failscompilation negative fixtures.

The committed manifest at `examples/osprey/manifests/failscompilation.json`
enumerates every fixture source in Osprey's
`src/osprey/examples/failscompilation` subtree.  Each entry is either mapped to
a small Boofhead negative case under `examples/osprey/failscompilation/cases/`
or recorded as `not-applicable` with the reason the feature is absent.

`--check` verifies the manifest structure and runs `boofhead check --format=json`
on every Boofhead case, comparing the exit code and the exact multiset of error
codes against the case's `.expected` file.  `--osprey-repo` optionally checks
the manifest against a checked-out Osprey tree.  The Osprey tree is never
required for a normal `--check`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = ROOT / "examples/osprey/manifests/failscompilation.json"
DEFAULT_CASES = ROOT / "examples/osprey/failscompilation/cases"
DEFAULT_BOOFHEAD = ROOT / "boofhead"
FIXTURE_SUFFIXES = (".ospo", ".ospml", ".osp")
TIMEOUT = 60


class Failure(Exception):
    pass


def load_json(path: Path, what: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Failure(f"{what}: missing file {path}")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Failure(f"{what}: cannot read {path}: {exc}")


def resolve_case(path_text: str, manifest_path: Path) -> Path:
    path = Path(path_text)
    if path.is_absolute():
        return path
    root_relative = ROOT / path
    if root_relative.exists():
        return root_relative
    manifest_relative = manifest_path.parent / path
    if manifest_relative.exists():
        return manifest_relative
    return root_relative


def parse_expected(case_path: Path) -> dict:
    expected_path = case_path.with_suffix(".expected")
    raw = load_json(expected_path, f"case {case_path.name}")
    if not isinstance(raw, dict):
        raise Failure(f"{expected_path.relative_to(ROOT)}: expected an object")
    exit_code = raw.get("exit")
    if not isinstance(exit_code, int) or isinstance(exit_code, bool) or exit_code != 1:
        raise Failure(
            f"{expected_path.relative_to(ROOT)}: exit must be the integer 1"
        )
    codes = raw.get("codes")
    if not isinstance(codes, list) or not codes or not all(
        isinstance(code, str) and code for code in codes
    ):
        raise Failure(
            f"{expected_path.relative_to(ROOT)}: codes must be a non-empty list of strings"
        )
    if codes != sorted(codes):
        raise Failure(
            f"{expected_path.relative_to(ROOT)}: codes must be sorted"
        )
    return raw


def check_manifest(manifest_path: Path, cases_dir: Path) -> tuple[dict, list[Path]]:
    raw = load_json(manifest_path, "manifest")
    if not isinstance(raw, dict):
        raise Failure("manifest: top level must be an object")
    for key in ("schema", "counts", "fixtures"):
        if key not in raw:
            raise Failure(f"manifest: missing top-level {key}")
    if raw["schema"] != 1:
        raise Failure(f"manifest: unsupported schema {raw['schema']!r}")
    fixtures = raw["fixtures"]
    if not isinstance(fixtures, list):
        raise Failure("manifest: fixtures must be a list")

    problems: list[str] = []
    seen_sources: set[str] = set()
    status_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    referenced: set[Path] = set()

    for index, item in enumerate(fixtures):
        where = f"fixtures[{index}]"
        if not isinstance(item, dict):
            problems.append(f"{where}: entry is not an object")
            continue
        for key in (
            "source",
            "osprey_expected",
            "boofhead_case",
            "status",
            "notes",
        ):
            if key not in item:
                problems.append(f"{where}: missing field {key}")
        source = item.get("source")
        if not isinstance(source, str) or not source:
            problems.append(f"{where}: source must be a non-empty string")
            source = where
        else:
            if source in seen_sources:
                problems.append(f"{where}: duplicate source {source}")
            seen_sources.add(source)
            if not source.endswith(FIXTURE_SUFFIXES):
                problems.append(
                    f"{where}: source {source} is not .ospo/.ospml/.osp"
                )
        expected = item.get("osprey_expected")
        if not isinstance(expected, str) or not expected.strip():
            problems.append(f"{where}: osprey_expected must be a non-empty string")
        diag_count = item.get("osprey_diagnostics")
        if not isinstance(diag_count, int) or isinstance(diag_count, bool) or diag_count < 1:
            problems.append(f"{where}: osprey_diagnostics must be a positive integer")
        category = item.get("category")
        if not isinstance(category, str) or not category:
            problems.append(f"{where}: category must be a non-empty string")
        else:
            category_counts[category] += 1
        osprey_category = item.get("osprey_category")
        if not isinstance(osprey_category, str) or not osprey_category:
            problems.append(f"{where}: osprey_category must be a non-empty string")
        notes = item.get("notes")
        if not isinstance(notes, str) or not notes.strip():
            problems.append(f"{where}: notes must be a non-empty string")
        status = item.get("status")
        if status not in ("rejected-by-boofhead", "not-applicable"):
            problems.append(f"{where}: invalid status {status!r}")
            continue
        status_counts[status] += 1
        case_text = item.get("boofhead_case")
        if status == "rejected-by-boofhead":
            if not isinstance(case_text, str) or not case_text:
                problems.append(f"{where}: rejected fixture has no boofhead_case")
                continue
            case_path = resolve_case(case_text, manifest_path)
            if not case_path.exists():
                problems.append(f"{where}: mapped case does not exist: {case_text}")
                continue
            if case_path.suffix != ".bh":
                problems.append(f"{where}: mapped case is not .bh: {case_text}")
            expected_path = case_path.with_suffix(".expected")
            if not expected_path.exists():
                problems.append(
                    f"{where}: mapped case has no .expected: {case_text}"
                )
            referenced.add(case_path.resolve())
        else:
            if case_text is not None:
                problems.append(f"{where}: not-applicable fixture has a boofhead_case")
            if not notes or not str(notes).strip():
                problems.append(f"{where}: not-applicable fixture needs a reason")

    counts = raw["counts"]
    if not isinstance(counts, dict):
        problems.append("manifest: counts must be an object")
    else:
        expected_counts = {
            "total": len(fixtures),
            "rejected-by-boofhead": status_counts["rejected-by-boofhead"],
            "not-applicable": status_counts["not-applicable"],
            "by_category": dict(sorted(category_counts.items())),
        }
        for key, value in expected_counts.items():
            if counts.get(key) != value:
                problems.append(
                    f"manifest: counts[{key}] is {counts.get(key)!r}, expected {value!r}"
                )
        if "boofhead_cases" in counts:
            actual_cases = sorted(cases_dir.glob("*.bh"))
            if counts["boofhead_cases"] != len(actual_cases):
                problems.append(
                    "manifest: counts[boofhead_cases] is "
                    f"{counts['boofhead_cases']!r}, expected {len(actual_cases)}"
                )
        if "boofhead_cases_referenced" in counts:
            actual_refs = {
                p.resolve()
                for p in cases_dir.glob("*.bh")
                if p.resolve() in referenced
            }
            if counts["boofhead_cases_referenced"] != len(actual_refs):
                problems.append(
                    "manifest: counts[boofhead_cases_referenced] is "
                    f"{counts['boofhead_cases_referenced']!r}, expected {len(actual_refs)}"
                )

    excluded = raw.get("excluded")
    if not isinstance(excluded, list):
        problems.append("manifest: excluded must be a list")
    else:
        for index, item in enumerate(excluded):
            if not isinstance(item, dict) or not item.get("source") or not item.get("reason"):
                problems.append(f"manifest excluded[{index}]: needs source and reason")

    case_paths = sorted(cases_dir.glob("*.bh"), key=lambda p: p.name)
    bh_set = {p.resolve() for p in case_paths}
    expected_set = {p.with_suffix(".bh").resolve() for p in cases_dir.glob("*.expected")}
    for path in sorted(bh_set - expected_set):
        problems.append(f"cases: {path.name} has no .expected")
    for path in sorted(expected_set - bh_set):
        problems.append(f"cases: {path.name} has no .bh source")

    if problems:
        raise Failure("\n".join(problems))
    return raw, case_paths


def check_cases(case_paths: list[Path], compiler: Path, verbose: bool) -> tuple[int, list[str]]:
    if not compiler.exists():
        return 0, [f"compiler does not exist: {compiler}"]
    problems: list[str] = []
    checked = 0
    for case_path in case_paths:
        checked += 1
        try:
            expected = parse_expected(case_path)
        except Failure as exc:
            problems.append(str(exc))
            continue
        rel = case_path.relative_to(ROOT).as_posix() if case_path.is_relative_to(ROOT) else str(case_path)
        argv = [str(compiler), "check", "--format=json", rel]
        try:
            done = subprocess.run(
                argv,
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=TIMEOUT,
                text=True,
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            problems.append(f"{rel}: boofhead check timed out after {TIMEOUT}s")
            continue
        except OSError as exc:
            problems.append(f"{rel}: cannot run compiler: {exc}")
            continue
        if done.returncode != expected["exit"]:
            problems.append(
                f"{rel}: exit {done.returncode}, expected {expected['exit']}"
                f" (stderr: {done.stderr.strip()[:200]})"
            )
            continue
        codes: list[str] = []
        parse_error = False
        for line_number, line in enumerate(done.stdout.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                diag = json.loads(line)
            except json.JSONDecodeError:
                problems.append(
                    f"{rel}: stdout line {line_number} is not JSON: {line[:160]}"
                )
                parse_error = True
                break
            if not isinstance(diag, dict) or "code" not in diag:
                problems.append(f"{rel}: stdout line {line_number} lacks code")
                parse_error = True
                break
            if diag.get("severity", "error") != "warning":
                codes.append(str(diag["code"]))
        if parse_error:
            continue
        codes.sort()
        if codes != expected["codes"]:
            problems.append(
                f"{rel}: error codes {codes} != expected {expected['codes']}"
            )
            continue
        if verbose:
            print(f"ok {rel}: {', '.join(codes)}")
    return checked, problems


def find_osprey_failscompilation(path: Path) -> Path:
    candidates = [
        path,
        path / "src/osprey/examples/failscompilation",
        path / "osprey/src/osprey/examples/failscompilation",
    ]
    for candidate in candidates:
        if candidate.is_dir() and any(candidate.glob("*.ospo")):
            return candidate
    raise Failure(
        f"--osprey-repo: cannot find failscompilation fixtures under {path}"
    )


def check_osprey_repo(manifest: dict, repo_path: Path) -> list[str]:
    root = find_osprey_failscompilation(repo_path)
    repo_sources = sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.suffix in FIXTURE_SUFFIXES
    )
    manifest_sources = sorted(item["source"] for item in manifest["fixtures"])
    repo_set = set(repo_sources)
    manifest_set = set(manifest_sources)
    problems: list[str] = []
    for source in sorted(repo_set - manifest_set):
        problems.append(f"osprey-repo: unlisted fixture {source}")
    for source in sorted(manifest_set - repo_set):
        problems.append(f"osprey-repo: manifest fixture not in repo {source}")
    by_source = {item["source"]: item for item in manifest["fixtures"]}
    for source in repo_sources:
        if source not in by_source:
            continue
        expected_path = root / (source + ".expectedoutput")
        if not expected_path.exists():
            problems.append(f"osprey-repo: {source} has no .expectedoutput")
            continue
        try:
            lines = [
                line
                for line in expected_path.read_text(
                    encoding="utf-8", errors="replace"
                ).splitlines()
                if line.strip()
            ]
        except OSError as exc:
            problems.append(f"osprey-repo: cannot read {expected_path}: {exc}")
            continue
        first = lines[0] if lines else ""
        item = by_source[source]
        if item["osprey_expected"] != first:
            problems.append(
                f"osprey-repo: {source} expected first line differs from manifest"
            )
        if item.get("osprey_diagnostics") != len(lines):
            problems.append(
                f"osprey-repo: {source} diagnostic count "
                f"{item.get('osprey_diagnostics')!r} != {len(lines)}"
            )
        if source in ("infinite_handler_recursion.notimplemented",):
            continue
    # The excluded list should account for the known non-fixture files if present.
    extra = sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.suffix not in FIXTURE_SUFFIXES
    )
    excluded_sources = {
        entry.get("source") for entry in manifest.get("excluded", [])
    }
    for rel in extra:
        if rel == ".cursor/rules/compilationfailurerules.mdc":
            if rel not in excluded_sources:
                problems.append(f"osprey-repo: {rel} should be listed in excluded")
        elif rel == "infinite_handler_recursion.notimplemented":
            if rel not in excluded_sources:
                problems.append(f"osprey-repo: {rel} should be listed in excluded")
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Validate the Osprey failscompilation negative comparison."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify manifest, expected records, and Boofhead rejection cases",
    )
    parser.add_argument(
        "--manifest",
        default=str(DEFAULT_MANIFEST),
        metavar="PATH",
        help="manifest JSON (default: examples/osprey/manifests/failscompilation.json)",
    )
    parser.add_argument(
        "--cases",
        default=str(DEFAULT_CASES),
        metavar="DIR",
        help="negative case directory (default: examples/osprey/failscompilation/cases)",
    )
    parser.add_argument(
        "--boofhead",
        default=str(DEFAULT_BOOFHEAD),
        metavar="PATH",
        help="Boofhead launcher or compiler (default: ./boofhead)",
    )
    parser.add_argument(
        "--osprey-repo",
        metavar="PATH",
        help="optional Osprey checkout; confirms every fixture is listed and summaries match",
    )
    parser.add_argument("--verbose", action="store_true", help="list each passing case")
    args = parser.parse_args(argv)

    # --check is the normal mode; accept no mode flag as check too.
    if not args.check and args.osprey_repo is None:
        args.check = True
    if not args.check and args.osprey_repo is not None:
        args.check = True

    manifest_path = Path(args.manifest).resolve()
    cases_dir = Path(args.cases).resolve()
    compiler = Path(args.boofhead)
    if not compiler.is_absolute():
        compiler = (Path.cwd() / compiler).resolve()

    try:
        manifest, case_paths = check_manifest(manifest_path, cases_dir)
    except Failure as exc:
        print(f"osprey-negatives: {exc}", file=sys.stderr)
        return 1

    problems: list[str] = []
    checked = 0
    if args.check:
        try:
            checked, case_problems = check_cases(case_paths, compiler, args.verbose)
            problems.extend(case_problems)
        except Failure as exc:
            problems.append(str(exc))
    if args.osprey_repo is not None:
        try:
            problems.extend(check_osprey_repo(manifest, Path(args.osprey_repo)))
        except Failure as exc:
            problems.append(str(exc))

    counts = manifest["counts"]
    print(
        "fixtures "
        f"{counts['total']}: {counts['rejected-by-boofhead']} rejected-by-boofhead, "
        f"{counts['not-applicable']} not-applicable"
    )
    print(f"cases checked: {checked}")
    for category, value in sorted(counts["by_category"].items()):
        print(f"  {category}: {value}")
    if problems:
        print(f"FAILED ({len(problems)} problem(s)):", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
