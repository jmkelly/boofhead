#!/usr/bin/env python3
"""G4 differential runner: compare two Cairn compilers byte for byte.

A compiler is a command taking `check`, `build`, and `run`. Emitted C comes through the
compiler's own protocol, never a private temp file: `CAIRN_KEEP_C=1 CC=true <compiler>
build <root> -o <out>` prints the path of the C it would compile, and the runner reads
it. The host does that today; selfhost/PORT.md promises cairn-c will too.

Exit codes: 0 parity, 1 a difference, 3 a build, usage, or missing-cairn-c failure.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "cairn"
TOOLS = ROOT / "tools"
EXAMPLES = ROOT / "examples"
CORPUS = ROOT / "corpus"
GATE = ROOT / "gates" / "G4.txt"
CAIRN_C = Path("/tmp/cairn-c")
TIMEOUT = 900
CONTEXT = 3

class Failure(Exception):
    """A build, usage, or tooling failure. Reported, then exit 3."""

def run(argv: list, cwd: Path, extra: dict | None = None):
    try:
        return subprocess.run([str(arg) for arg in argv], cwd=str(cwd),
                              env={**os.environ, **(extra or {})},
                              capture_output=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}")

def emit_c(compiler: Path, cwd: Path, root: str, out: Path, env=None) -> bytes:
    """Build through the compiler and return the C text it printed."""
    argv = [compiler, "build", root, "-o", out]
    done = run(argv, cwd, {"CAIRN_KEEP_C": "1", "CC": "true", **(env or {})})
    printed = done.stdout.decode("utf-8", "replace").split()
    if done.returncode != 0:
        raise Failure(f"{' '.join(map(str, argv))} exited {done.returncode}\n"
                      f"{done.stderr.decode('utf-8', 'replace').strip()}")
    if len(printed) != 1:
        raise Failure(f"{compiler} build {root} printed {len(printed)} paths on "
                      f"stdout, expected the one C path: {printed}")
    path = Path(printed[0])
    try:
        return (path if path.is_absolute() else cwd / path).read_bytes()
    except OSError as exc:
        raise Failure(f"{compiler} printed {printed[0]}, unreadable: {exc}")

def difference(label: str, host_c: bytes, other_c: bytes) -> dict:
    """First differing byte, its line, and three lines of context from each side."""
    offset = next((index for index, pair in enumerate(zip(host_c, other_c))
                   if pair[0] != pair[1]), min(len(host_c), len(other_c)))
    line = host_c.count(b"\n", 0, offset) + 1
    text = [f"diff {label}", f"     line {line}, byte offset {offset}, host C "
            f"{len(host_c)} bytes, other C {len(other_c)} bytes"]
    for name, data in (("host", host_c), ("other", other_c)):
        lines = data.split(b"\n")
        at = min(data.count(b"\n", 0, offset), len(lines) - 1)
        text.append(f"     {name}:")
        for number in range(max(0, at - CONTEXT), min(len(lines), at + CONTEXT + 1)):
            body = lines[number].decode("utf-8", "replace")
            text.append(f"{'>' if number == at else ' '}{number + 1:6d} {body}")
    return {"label": label, "offset": offset, "line": line, "text": "\n".join(text)}

def cmp_c(host: Path, other: Path, items: list, other_env=None) -> list[dict]:
    """A difference record for every `(label, cwd, root)` item whose C differs."""
    details: list[dict] = []
    # CC is `true`, so the output path is never written; both compilers share it.
    out = Path(tempfile.gettempdir()) / "g4-out"
    for label, cwd, root in items:
        host_c = emit_c(host, cwd, root, out)
        other_c = emit_c(other, cwd, root, out, other_env)
        if not host_c or not other_c:
            raise Failure(f"{label}: a compiler emitted no C")
        if host_c != other_c:
            details.append(difference(label, host_c, other_c))
    return details

def targets(host: Path, needle: str, examples_only: bool = False) -> list:
    """The eight examples, then every corpus case the host accepts."""
    items = [(f"examples/{path.name}", ROOT, f"examples/{path.name}")
             for path in sorted(EXAMPLES.glob("*.crn"))] if not needle else []
    found = sorted((path.parent for path in CORPUS.glob("**/main.crn")),
                   key=lambda case: case.relative_to(CORPUS).as_posix())
    for case in [] if examples_only else found:
        display = case.relative_to(CORPUS).as_posix()
        if needle and needle not in (case.name, display):
            continue
        if run([host, "check", "--format=json", "main.crn"], case).returncode == 0:
            items.append((display, case, "main.crn"))
    if needle and not items:
        raise Failure(f"no accepting corpus case matches {needle!r}")
    return items

def compiler_for(compiler: str) -> Path:
    """`--compiler`, else a fresh /tmp/cairn-c built from selfhost/main.crn."""
    if compiler:
        if not Path(compiler).exists():
            raise Failure(f"no such compiler {compiler}")
        return Path(compiler).absolute()
    if not (ROOT / "selfhost" / "main.crn").exists():
        raise Failure(f"cannot build {CAIRN_C}: selfhost/main.crn is missing")
    done = run([HOST, "build", "selfhost/main.crn", "-o", CAIRN_C], ROOT)
    if done.returncode != 0 or not CAIRN_C.exists():
        raise Failure(f"./cairn build selfhost/main.crn exited {done.returncode}"
                      f"\n{done.stderr.decode('utf-8', 'replace')}")
    return CAIRN_C

def corpus_run(compiler: Path, needle: str):
    """The corpus summary, failure lines, and exit status for one compiler."""
    argv = [sys.executable, TOOLS / "corpus.py", "--cairn", compiler]
    if needle:
        argv += ["--filter", needle]
    done = run(argv, ROOT)
    lines = done.stdout.decode("utf-8", "replace").splitlines()
    summary = next((re.sub(r" in [\d.]+s \(j=\d+\)$", "", line[7:].strip())
                    for line in lines if line.startswith("corpus:")), "")
    if not summary:
        raise Failure(f"no corpus summary from {compiler}\n"
                      f"{done.stderr.decode('utf-8', 'replace').strip()}")
    fails = [line for line in lines if line.startswith(("FAIL", "     "))]
    return summary, fails, done.returncode == 0

def write_gate(other: Path, diff, corpus) -> None:
    """gates/G4.txt. Stable text, no timestamps, no temp paths."""
    parity = (diff is None or not diff[1]) and (corpus is None or corpus[2])
    lines = ["G4 differential parity", "host: ./cairn", f"cairn-c: {other}",
             diff[0] if diff else "c-diff: not run",
             f"corpus host: {corpus[0]}" if corpus else "corpus: not run",
             f"corpus cairn-c: {corpus[1]}" if corpus else "corpus: not run",
             f"result: {'parity' if parity else 'difference'}"]
    if diff and diff[1]:
        lines += ["differs:"] + [f"  {item['label']}" for item in diff[1]]
    if corpus and not corpus[2]:
        lines += ["corpus differs:"] + [f"  {text.strip()}" for text in corpus[3]]
    GATE.parent.mkdir(parents=True, exist_ok=True)
    GATE.write_text("\n".join(lines) + "\n", encoding="utf-8")

FAKE = '''#!/usr/bin/env python3
"""Fake cairn-c for tools/g4.py --self-test: the host compiler, one C byte changed."""
import os, subprocess, sys, tempfile
from pathlib import Path
HOST = %r
argv = sys.argv[1:]
if not (argv[:1] == ["build"] and os.environ.get("G4_FAKE_FLIP") == "1"):
    sys.exit(subprocess.run([HOST, *argv]).returncode)
done = subprocess.run([HOST, *argv], env=dict(os.environ), capture_output=True)
sys.stderr.buffer.write(done.stderr)
printed = done.stdout.decode().split()
if done.returncode or len(printed) != 1:
    sys.exit(done.returncode or 3)
data = Path(printed[0]).read_bytes()
at = len(data) // 2
handle, out = tempfile.mkstemp(suffix=".c", prefix="g4-fake-")
os.write(handle, data[:at] + (b"Y" if data[at:at + 1] == b"X" else b"X") + data[at + 1:])
os.close(handle)
print(out)
'''

def report(name: str, good: bool, note: str) -> bool:
    print(f"self-test: {'ok  ' if good else 'FAIL'} {name}: {note}")
    return good

def self_test() -> int:
    """Prove the diff logic passes on parity and fails on one changed C byte."""
    tmp = Path(tempfile.mkdtemp(prefix="cairn-g4-selftest-"))
    try:
        fake = tmp / "cairn-c-fake"
        fake.write_text(FAKE % str(HOST), encoding="utf-8")
        fake.chmod(0o755)
        items = targets(HOST, "", examples_only=True)
        details = cmp_c(HOST, HOST, items)
        ok = report("host twice on the examples", not details,
                    f"{len(items)} files, all byte identical")
        details = cmp_c(HOST, fake, items)
        ok = report("fake compiler copying the host", not details,
                    f"{len(items)} files, all byte identical") and ok
        details = cmp_c(HOST, fake, [item for item in items if "sum.crn" in item[0]],
                        {"G4_FAKE_FLIP": "1"})
        found = details[0] if len(details) == 1 else {}
        good = (len(details) == 1 and found.get("label") == "examples/sum.crn"
                and found.get("offset", -1) >= 0 and found.get("line", 0) >= 1)
        ok = report("fake compiler with one C byte changed", good,
                    f"1 file, line {found.get('line', '?')}, "
                    f"byte offset {found.get('offset', '?')}") and ok
        for item in details:
            print(item["text"])
        print("self-test: ok" if ok else "self-test: FAILED")
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="g4.py", description="G4 differential runner: byte identical C.")
    add = parser.add_argument
    add("--self-test", action="store_true", help="prove the diff can pass and can fail")
    add("--c", action="store_true", help="compare emitted C for examples and cases")
    add("--corpus", action="store_true", help="run the corpus through both compilers")
    add("--record", action="store_true", help="write gates/G4.txt from --c and --corpus")
    add("--case", default="", metavar="NAME", help="one corpus case directory name")
    add("--compiler", default="", metavar="PATH", help="cairn-c at PATH, no build")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3
    try:
        if opts.self_test:
            return self_test()
        if not (opts.c or opts.corpus or opts.record):
            raise Failure("choose --self-test, --c, --corpus, or --record")
        other = compiler_for(opts.compiler)
        diff = None
        if opts.c or opts.record:
            items = targets(HOST, opts.case)
            details = cmp_c(HOST, other, items)
            noun = "file" if len(items) == 1 else "files"
            line = (f"c-diff: {len(items)} {noun} compared, "
                    f"{len(items) - len(details)} byte identical, {len(details)} "
                    "different")
            print(line)
            for item in details:
                print(item["text"])
            diff = (line, details)
        corpus = None
        if opts.corpus or opts.record:
            host_summary, host_fails, host_ok = corpus_run(HOST, opts.case)
            other_summary, other_fails, other_ok = corpus_run(other, opts.case)
            print(f"corpus host: {host_summary}")
            print(f"corpus cairn-c: {other_summary}")
            for prefix, fails in (("host", host_fails), ("cairn-c", other_fails)):
                for text in fails:
                    print(f"{prefix} {text}")
            corpus = (host_summary, other_summary, host_ok and other_ok,
                      host_fails + other_fails)
        parity = (diff is None or not diff[1]) and (corpus is None or corpus[2])
        if opts.record:
            write_gate(other, diff, corpus)
            print("recorded gates/G4.txt")
        print("result: parity" if parity else "result: difference")
        return 0 if parity else 1
    except Failure as exc:
        sys.stderr.write(f"g4: {exc}\n")
        return 3

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
