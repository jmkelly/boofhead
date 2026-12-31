#!/usr/bin/env python3
"""Gate G8. The v1 surface reached by a case, and reproducible output.

`ROADMAP.md` states G8 as every spec section implemented, every code reachable by a
case, and two builds of the same source byte identical. This tool checks the
mechanical part of that claim:

  builtins    every builtin named in `CONTRACT.md`'s library table is called by at
              least one corpus case or example
  codes       every diagnostic and trap code cited by `SPEC.md` is produced by a case
  exclusions  the `B0xxx` code list in `boofhead grammar` equals the table in
              `ROADMAP.md`, and every listed code is produced by a case
  canonical   `boofhead fmt` accepts every Boofhead source and a second pass changes
              nothing
  examples    every `examples/*.bh` is registered in `tools/examples.py` with its
              recorded stdout, and the table holds no ghost
  grammar     two runs of `boofhead grammar` are byte identical
  cache       a second build of unchanged text runs the toolchain zero times and
              produces the same bytes
  reproduc    two builds of one program with fresh caches are byte identical, for
              both backends

Run from the repository root:

  python3 tools/g8.py              # check and print
  python3 tools/g8.py --record     # also write gates/G8.txt

Exit codes: 0 every check passed, 1 a gap, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "corpus"
EXAMPLES = ROOT / "examples"
BOOFHEAD = ROOT / "boofhead"
CONTRACT = ROOT / "compiler" / "CONTRACT.md"
SPEC = ROOT / "SPEC.md"
ROADMAP = ROOT / "ROADMAP.md"
GATE = ROOT / "gates" / "G8.txt"
CODE = re.compile(r"\b([A-Z]\d{4})\b")
TIMEOUT = 600


class Failure(Exception):
    """A command that had to succeed did not."""


def run(argv: list[str], cwd: Path = ROOT, extra: dict | None = None):
    env = {**os.environ, **(extra or {})}
    try:
        return subprocess.run(
            [str(a) for a in argv], cwd=str(cwd), env=env,
            capture_output=True, timeout=TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {' '.join(map(str, argv))}: {exc}")


def sources(*roots: Path) -> list[Path]:
    found: list[Path] = []
    for root in roots:
        found.extend(sorted(root.rglob("*.bh")))
    return found


def contract_builtins() -> list[tuple[str, str]]:
    """`module.name` pairs in CONTRACT.md's library table."""
    text = CONTRACT.read_text(encoding="utf-8")
    marker = "## Library surface and signatures"
    if marker not in text:
        raise Failure(f"{CONTRACT.name} has no {marker!r}")
    body = text.split(marker, 1)[1]
    fenced = body.split("```")
    if len(fenced) < 2:
        raise Failure("the library table is not a fenced block")
    pairs: list[tuple[str, str]] = []
    for line in fenced[1].splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = re.match(r"\s*([a-z][a-z0-9_]*)\.([a-z0-9_]+)\(", line)
        if match:
            pairs.append((match.group(1), match.group(2)))
            continue
        collapsed = re.match(r"\s*([a-z][a-z0-9_]*)\.([a-z0-9_]+)((?:, [a-z0-9_]+)+):", line)
        if collapsed:
            pairs.append((collapsed.group(1), collapsed.group(2)))
            for name in collapsed.group(3).split(", "):
                if name:
                    pairs.append((collapsed.group(1), name))
    if not pairs:
        raise Failure("the library table names no builtin")
    return sorted(set(pairs))


def b0_cases() -> list[Path]:
    """Case directories whose expectation is a `B0xxx` rejection."""
    found: list[Path] = []
    for expect in CORPUS.rglob("expect.jsonl"):
        text = expect.read_text(encoding="utf-8")
        if re.search(r'"code"\s*:\s*"B\d{4}"', text):
            found.append(expect.parent)
    return found


def called_builtins() -> set[tuple[str, str]]:
    """`module.name` pairs used by a source the compiler is meant to accept.

    A rejection case that names a builtin only proves the rejection, so its
    directory is skipped; otherwise a `B0002` case would satisfy the check for a
    module that does not exist yet.
    """
    pattern = re.compile(r"\b([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)\s*\(")
    skipped = b0_cases()
    called: set[tuple[str, str]] = set()
    for path in sources(CORPUS, EXAMPLES):
        if any(path.is_relative_to(case) for case in skipped):
            continue
        called.update(pattern.findall(path.read_text(encoding="utf-8", errors="replace")))
    return called


def case_codes() -> dict[str, set[str]]:
    """Every code the corpus produces, and one case name per code."""
    found: dict[str, set[str]] = {}
    for case in sorted(p for p in CORPUS.rglob("*") if (p / "main.bh").is_file()):
        name = case.relative_to(CORPUS).as_posix()
        texts: list[str] = []
        expect = case / "expect.jsonl"
        if expect.is_file():
            texts.append(expect.read_text(encoding="utf-8"))
        for extra in ("stderr", "stdout"):
            path = case / extra
            if path.is_file():
                texts.append(path.read_text(encoding="utf-8", errors="replace"))
        for marker, command in (
            ("build_flags", "build"),
            ("run_flags", "run"),
            ("test_flags", "test"),
        ):
            if (case / marker).exists():
                flags = (case / marker).read_text(encoding="utf-8").split()
                done = run([BOOFHEAD, command, "main.bh", *flags], cwd=case)
                texts.append(done.stdout.decode("utf-8", "replace"))
                texts.append(done.stderr.decode("utf-8", "replace"))
        if (case / "deny_nondet").exists():
            done = run([BOOFHEAD, "test", "main.bh", "--deny=nondet"], cwd=case)
            texts.append(done.stdout.decode("utf-8", "replace"))
            texts.append(done.stderr.decode("utf-8", "replace"))
        for text in texts:
            for code in CODE.findall(text):
                found.setdefault(code, set()).add(name)
    return found


def spec_codes() -> set[str]:
    return set(CODE.findall(SPEC.read_text(encoding="utf-8")))


def roadmap_exclusions() -> set[str]:
    text = ROADMAP.read_text(encoding="utf-8")
    marker = "## Boofhead-0 subset"
    if marker not in text:
        raise Failure(f"{ROADMAP.name} has no {marker!r}")
    body = text.split(marker, 1)[1]
    codes: set[str] = set()
    for line in body.splitlines():
        match = re.match(r"\|\s*(B\d{4})\s*\|", line)
        if match:
            codes.add(match.group(1))
    return codes


def grammar() -> tuple[bytes, dict]:
    done = run([BOOFHEAD, "grammar"])
    if done.returncode != 0:
        raise Failure(f"boofhead grammar exited {done.returncode}")
    return done.stdout, json.loads(done.stdout)


def check_builtins(lines: list[str]) -> bool:
    expected = contract_builtins()
    missing = [f"{m}.{n}" for m, n in expected if (m, n) not in called_builtins()]
    lines.append(
        f"builtins: {len(expected) - len(missing)} of {len(expected)} named builtins "
        "are called by a corpus case or example"
    )
    if missing:
        lines.append("  unreached: " + ", ".join(missing))
    return not missing


def check_codes(lines: list[str], produced: dict[str, set[str]]) -> bool:
    wanted = spec_codes()
    missing = sorted(wanted - set(produced))
    lines.append(
        f"codes: {len(wanted) - len(missing)} of {len(wanted)} spec codes are "
        "produced by a case"
    )
    if missing:
        lines.append("  unreached: " + ", ".join(missing))
    return not missing


def check_exclusions(lines: list[str], listed: set[str],
                     produced: dict[str, set[str]]) -> bool:
    """The B0 table, the grammar's list, and the cases all agree."""
    reached = {code for code in produced if code.startswith("B")}
    stale = sorted(reached - listed)
    unreached = sorted(listed - reached)
    lines.append(
        f"exclusions: {len(listed)} B0 codes listed, "
        f"{len(listed) - len(unreached)} reached by a case"
    )
    ok = True
    if stale:
        lines.append("  produced but not listed in ROADMAP.md: " + ", ".join(stale))
        ok = False
    if unreached:
        lines.append("  listed but no case: " + ", ".join(unreached))
        ok = False
    return ok


def rejected_sources() -> set[Path]:
    """Corpus and comparison-negative roots the compiler is expected to reject."""
    rejected: set[Path] = set()
    for expect in CORPUS.rglob("expect.jsonl"):
        text = expect.read_text(encoding="utf-8")
        for line in text.splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            if str(item.get("severity", "error")) == "error":
                rejected.add((expect.parent / "main.bh").resolve())
                break
    negatives = ROOT / "examples" / "comparison" / "failscompilation" / "cases"
    if negatives.is_dir():
        for source in negatives.glob("*.bh"):
            if source.with_suffix(".expected").exists():
                rejected.add(source.resolve())
    return rejected


def check_formatter(lines: list[str]) -> bool:
    """Every accepted source formats, and formatting twice equals formatting once.

    The tree is hand grouped for readability, so the sources are not required to be
    in the formatter's own shape. Idempotence is the invariant that matters: a
    second pass must not move anything. A source the checker rejects is allowed to
    fail, because a formatter cannot format a tree that does not parse.
    """
    paths = sources(ROOT / "selfhost", EXAMPLES, CORPUS)
    rejected = rejected_sources()
    bad: list[str] = []
    skipped = 0
    with tempfile.TemporaryDirectory() as tmp:
        for path in paths:
            once = run([BOOFHEAD, "fmt", path])
            if once.returncode != 0:
                if path.resolve() in rejected and once.returncode == 1:
                    skipped += 1
                    continue
                bad.append(f"{path.relative_to(ROOT).as_posix()} (fmt failed)")
                continue
            staged = Path(tmp) / "staged.bh"
            staged.write_bytes(once.stdout)
            twice = run([BOOFHEAD, "fmt", staged])
            if twice.returncode != 0 or twice.stdout != once.stdout:
                bad.append(f"{path.relative_to(ROOT).as_posix()} (not idempotent)")
    lines.append(
        f"formatter: {len(paths) - len(bad) - skipped} of {len(paths)} sources format "
        f"and are idempotent under a second pass, {skipped} rejected sources skipped"
    )
    for name in bad[:20]:
        lines.append(f"  {name}")
    return not bad


def check_grammar(lines: list[str], first: bytes, listed: set[str]) -> bool:
    second, _ = grammar()
    same = first == second
    parsed = json.loads(first)
    codes = set(parsed.get("codes", {}))
    in_grammar = {code for code in codes if code.startswith("B")}
    lines.append(f"grammar: {len(first)} bytes, stable across two runs: "
                 f"{'yes' if same else 'no'}")
    ok = same
    if in_grammar != listed:
        lines.append("  grammar B0 list and ROADMAP.md table differ: "
                     + ", ".join(sorted(in_grammar ^ listed)))
        ok = False
    return ok


def check_examples(lines: list[str]) -> bool:
    """Every example program is registered with its recorded output, and vice versa."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "examples_table", ROOT / "tools" / "examples.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    table = set(module.EXAMPLES)
    # examples/webserver.bh is a long-running server with no terminating mode;
    # g7 excludes it the same way by walking the shared table.
    excluded = {"webserver.bh"}
    files = {p.name for p in EXAMPLES.glob("*.bh")} - excluded
    missing = sorted(files - table)
    stale = sorted(table - files)
    lines.append(
        f"examples: {len(files) - len(missing)} of {len(files)} programs are registered "
        "in tools/examples.py with their recorded output"
    )
    if missing:
        lines.append("  unregistered: " + ", ".join(missing))
    if stale:
        lines.append("  registered but absent: " + ", ".join(stale))
    return not missing and not stale


def check_cache(lines: list[str]) -> bool:
    """The artifact cache is really consulted, and a hit is byte identical.

    `CC` points at a wrapper that logs every invocation, so a second build that
    still runs the toolchain leaves two lines and fails the check. This is the only
    behaviour the cache has: same text, no work, same bytes.
    """
    target = EXAMPLES / "sum.bh"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        log = root / "cc.log"
        wrapper = root / "cc-log.sh"
        wrapper.write_text(
            "#!/bin/sh\n"
            f"echo run >> {log}\n"
            'exec cc "$@"\n',
            encoding="utf-8",
        )
        wrapper.chmod(0o755)
        env = {"BOOFHEAD_CACHE": str(root / "cache"), "CC": str(wrapper),
               "CCLOG": str(log)}
        first = root / "first"
        second = root / "second"
        done = run([BOOFHEAD, "build", target, "-o", first], extra=env)
        if done.returncode != 0:
            raise Failure(
                f"first cached build exited {done.returncode}: "
                f"{done.stderr.decode('utf-8', 'replace').strip()}"
            )
        once = len(log.read_text(encoding="utf-8").splitlines())
        done = run([BOOFHEAD, "build", target, "-o", second], extra=env)
        if done.returncode != 0:
            raise Failure(
                f"second cached build exited {done.returncode}: "
                f"{done.stderr.decode('utf-8', 'replace').strip()}"
            )
        twice = len(log.read_text(encoding="utf-8").splitlines())
        same = filecmp.cmp(first, second, shallow=False)
        lines.append(
            f"cache: first build ran the toolchain {once} time(s), second build "
            f"ran it {twice - once} time(s), outputs "
            f"{'identical' if same else 'different'}"
        )
        return once > 0 and twice == once and same


def check_reproduc(lines: list[str]) -> bool:
    target = EXAMPLES / "sum.bh"
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        for backend in ("c", "asm"):
            outputs = []
            for index in (0, 1):
                cache = Path(tmp) / f"cache-{backend}-{index}"
                out = Path(tmp) / f"{backend}-{index}"
                argv = [BOOFHEAD, "build", target, "-o", out]
                if backend == "asm":
                    argv.append("--emit=asm")
                done = run(argv, extra={"BOOFHEAD_CACHE": str(cache)})
                if done.returncode != 0:
                    raise Failure(
                        f"build {backend} exited {done.returncode}: "
                        f"{done.stderr.decode('utf-8', 'replace').strip()}"
                    )
                outputs.append(out)
            same = filecmp.cmp(outputs[0], outputs[1], shallow=False)
            lines.append(
                f"reproduc: two {backend} builds of examples/sum.bh are "
                f"{'identical' if same else 'different'} "
                f"({outputs[0].stat().st_size} bytes)"
            )
            ok = ok and same
    return ok


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="g8.py", description=__doc__)
    parser.add_argument("--record", action="store_true", help="write gates/G8.txt")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3

    lines: list[str] = []
    results: list[bool] = []
    try:
        produced = case_codes()
        listed = roadmap_exclusions()
        first, parsed = grammar()
        results.append(check_builtins(lines))
        results.append(check_codes(lines, produced))
        results.append(check_exclusions(lines, listed, produced))
        results.append(check_grammar(lines, first, listed))
        results.append(check_formatter(lines))
        results.append(check_examples(lines))
        results.append(check_cache(lines))
        results.append(check_reproduc(lines))
    except Failure as exc:
        sys.stderr.write(f"g8: {exc}\n")
        return 3

    met = sum(1 for ok in results if ok)
    lines.append(f"checks: {met} of {len(results)} passed")
    verdict = "v1 surface reached" if met == len(results) else "gap"
    lines.append(f"verdict: {verdict}")
    text = "\n".join(["G8 v1 surface", *lines]) + "\n"
    if opts.record:
        GATE.write_text(text, encoding="utf-8")
        print(f"recorded {GATE.relative_to(ROOT)}")
    print(text)
    return 0 if met == len(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
