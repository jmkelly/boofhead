#!/usr/bin/env python3
"""Build every example and every accepting corpus case without a `deny_nondet` marker
under strict C flags.

Run from the repository root: python3 tools/strict.py [--filter SUBSTR]

Each target is checked, emitted to C, compiled with `-Wall -Wextra -Werror` plus
`-fsanitize=address,undefined`, and run. Its stdout, stderr, and exit code must match
what the corpus records, so the sanitizers see the same program the corpus runs.

Leak detection is off. Region allocation is an arena that frees at region exit, and a
program that never leaves its outer region leaks by design. The sanitizer that matters
here is the address and undefined behaviour checker, not the leak tracer.

A trap exits 101 through `exit`, which the sanitizers do not object to. An ASan or UBSan
report writes to stderr and exits non-zero, so it shows up as a stderr or exit
mismatch.

A case directory may hold `cflags`, whose whitespace separated words are added to the
compile line. The only use is to silence a warning that names a behaviour the case
exists to produce, such as `-Wno-infinite-recursion` on a stack exhaustion case.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "corpus"
EXAMPLES_DIR = ROOT / "examples"

sys.path.insert(0, str(ROOT / "tools"))

from examples import EXAMPLES  # noqa: E402

COMPILER = ROOT / "boofhead"

FLAGS = [
    "-std=gnu11",
    "-O1",
    "-g",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-fno-strict-aliasing",
    "-fsanitize=address,undefined",
    "-fno-omit-frame-pointer",
    "-lm",
]


class Target:
    def __init__(self, name: str, root: Path, stdin: bytes, env: dict[str, str],
                 stdout: bytes, stderr: bytes | None, exit_code: int,
                 argv: list[str], cflags: list[str], cwd: Path | None = None,
                 arg: str = "") -> None:
        self.name = name
        self.root = root
        self.cwd = cwd or root.parent
        self.arg = arg or root.name
        self.stdin = stdin
        self.env = env
        self.stdout = stdout
        self.stderr = stderr
        self.exit_code = exit_code
        self.argv = argv
        self.cflags = cflags


def read(path: Path) -> bytes:
    return path.read_bytes() if path.exists() else b""


def case_env(case_dir: Path) -> dict[str, str]:
    env = dict(os.environ)
    path = case_dir / "env.json"
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        env.update({str(k): str(v) for k, v in raw.items()})
    return env


def targets() -> list[Target]:
    found: list[Target] = []
    for name, (want_out, want_code) in EXAMPLES.items():
        path = EXAMPLES_DIR / name
        found.append(
            Target(
                f"examples/{name}", path, b"", dict(os.environ),
                want_out.encode(), None, want_code, [], [], EXAMPLES_DIR, name,
            )
        )
    for path in sorted(CORPUS.glob("**/main.bh")):
        case = path.parent
        if any(
            (case / marker).exists()
            for marker in ("expect.jsonl", "build_flags", "run_flags", "test_flags")
        ):
            continue
        if (case / "deny_nondet").exists():
            continue
        stderr_path = case / "stderr"
        found.append(
            Target(
                f"corpus/{case.relative_to(CORPUS).as_posix()}",
                path,
                read(case / "stdin"),
                case_env(case),
                read(case / "stdout"),
                stderr_path.read_bytes() if stderr_path.exists() else None,
                int((case / "exit").read_text().strip()) if (case / "exit").exists() else 0,
                json.loads((case / "args.json").read_text())
                if (case / "args.json").exists() else [],
                (case / "cflags").read_text().split()
                if (case / "cflags").exists() else [],
                case, "main.bh",
            )
        )
    return found


def emit_c(compiler: Path, target: Target, workdir: Path) -> str:
    """The C the compiler emits for a target, through its BOOFHEAD_KEEP_C protocol.

    The compiler is run from the target's own directory with the name the case
    records, so a trap string in the emitted C holds the same display path the
    recorded stderr holds.
    """
    done = subprocess.run(
        [str(compiler), "build", target.arg, "-o", str(workdir / "unused")],
        cwd=str(target.cwd),
        env={**os.environ, "BOOFHEAD_KEEP_C": "1", "CC": "true"},
        capture_output=True,
        text=True,
    )
    printed = done.stdout.split()
    if done.returncode != 0 or len(printed) != 1:
        raise RuntimeError(
            f"exit {done.returncode}: {done.stderr.strip() or done.stdout.strip()}"
        )
    path = Path(printed[0])
    return (path if path.is_absolute() else ROOT / path).read_text(encoding="utf-8")


def check_one(target: Target, cc: str, workdir: Path, compiler: Path) -> list[str]:
    problems: list[str] = []
    try:
        text = emit_c(compiler, target, workdir)
    except Exception as exc:  # a crash is a failed target, not a failed run
        return [f"{target.name}: emit failed: {exc}"]

    stem = target.name.replace("/", "_")
    c_path = workdir / f"{stem}.c"
    exe_path = workdir / f"{stem}.exe"
    c_path.write_text(text, encoding="utf-8")

    built = subprocess.run(
        [cc, *FLAGS, *target.cflags, "-o", str(exe_path), str(c_path)],
        capture_output=True,
        text=True,
    )
    if built.returncode != 0:
        problems.append(f"{target.name}: {cc} rejected the C")
        problems.extend("  " + line for line in built.stderr.splitlines()[:12])
        return problems

    env = dict(target.env)
    env["ASAN_OPTIONS"] = "detect_leaks=0"
    env["UBSAN_OPTIONS"] = "print_stacktrace=1:halt_on_error=1"
    ran = subprocess.run(
        [str(exe_path), *target.argv],
        cwd=str(target.root.parent),
        input=target.stdin,
        capture_output=True,
        timeout=120,
        env=env,
    )
    if ran.stdout != target.stdout:
        problems.append(
            f"{target.name}: stdout {ran.stdout!r}, want {target.stdout!r}"
        )
    if target.stderr is not None and ran.stderr != target.stderr:
        problems.append(
            f"{target.name}: stderr {ran.stderr!r}, want {target.stderr!r}"
        )
    if ran.returncode != target.exit_code:
        problems.append(
            f"{target.name}: exit {ran.returncode}, want {target.exit_code}"
        )
        for line in ran.stderr.decode("utf-8", "replace").splitlines()[:12]:
            problems.append("  " + line)
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--filter", default="", metavar="SUBSTR",
                        help="only build targets whose name contains SUBSTR")
    parser.add_argument("--cc", default=os.environ.get("CC", "clang"),
                        help="C compiler, default $CC or clang")
    parser.add_argument("-j", "--jobs", type=int, default=0,
                        help="parallel targets, default min(8, cpu count)")
    parser.add_argument("--compiler", default=str(COMPILER), metavar="PATH",
                        help="Boofhead compiler, default ./boofhead")
    opts = parser.parse_args(argv)

    if shutil.which(opts.cc) is None:
        print(f"strict: no C compiler {opts.cc}", file=sys.stderr)
        return 2
    compiler = Path(opts.compiler)
    if not compiler.exists():
        print(f"strict: no Boofhead compiler {compiler}", file=sys.stderr)
        return 2
    chosen = [t for t in targets() if opts.filter in t.name]
    if not chosen:
        print("strict: no targets", file=sys.stderr)
        return 2

    workdir = Path(tempfile.mkdtemp(prefix="boofhead-strict-"))
    jobs = opts.jobs if opts.jobs > 0 else min(8, os.cpu_count() or 1)
    started = time.monotonic()
    failures = 0
    try:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            results = pool.map(
                lambda t: (t, check_one(t, opts.cc, workdir, compiler)), chosen
            )
            for target, problems in results:
                if problems:
                    failures += 1
                    print(f"FAIL {target.name}")
                    for line in problems:
                        print("  " + line if not line.startswith("  ") else line)
                else:
                    print(f"ok   {target.name}")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    elapsed = time.monotonic() - started
    print(
        f"strict: {len(chosen)} targets, {len(chosen) - failures} clean, "
        f"{failures} failed in {elapsed:.2f}s (j={jobs}, cc={opts.cc}, "
        f"compiler={compiler.name})"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
