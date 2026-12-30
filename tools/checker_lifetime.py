#!/usr/bin/env python3
"""Regression test for streaming checker rollback lifetime (issue #26).

A captured function body whose item crosses the item token window is parsed,
rolled back, and retried against a larger window. The retry must restore
`Program.lit_seq` along with the AST, diagnostics, items, and cursor, otherwise
the literals from the abandoned attempt stay as orphan duplicate entries.

The fixture puts one function with enough string-literal statements to cross
the initial 64 KiB window twice. `selfhost/probe_mem.bh stream` runs the same
streaming prepare path as the C build with literal capture enabled and reports
`lit_seq`; the test requires it to equal the exact number of literals.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_COMPILER = ROOT / "boofhead"
PROBE = "selfhost/probe_mem.bh"
LITERALS = 6000


def fixture_text() -> tuple[str, int]:
    lines = ["use io;", "", "fn big() -> i64 {"]
    for i in range(LITERALS):
        lines.append(f'  let s{i}: str = "lit{i}";')
    lines += ["  ret 0;", "}", "", "fn main() -> i32 {", "  ret 0;", "}", ""]
    return "\n".join(lines), LITERALS


def run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess[bytes]:
    done = subprocess.run(
        argv, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=300,
    )
    if done.returncode != 0:
        err = done.stderr.decode("utf-8", "replace").strip()
        out = done.stdout.decode("utf-8", "replace").strip()
        raise RuntimeError(
            f"{' '.join(argv)} exited {done.returncode}: {err or out}"
        )
    return done


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--compiler", default=str(DEFAULT_COMPILER), metavar="PATH",
        help="Boofhead compiler, default ./boofhead",
    )
    opts = parser.parse_args(argv)
    compiler = Path(opts.compiler)
    if not compiler.exists():
        print(f"checker_lifetime: no compiler at {compiler}", file=sys.stderr)
        return 2

    tmp_root = os.environ.get("BOOFHEAD_TMPDIR") or os.environ.get("TMPDIR")
    if tmp_root and not Path(tmp_root).is_dir():
        tmp_root = None
    with tempfile.TemporaryDirectory(
        prefix="boofhead-checker-lifetime-", dir=tmp_root
    ) as work:
        work_path = Path(work)
        probe = work_path / "probe_mem"
        try:
            run(
                [str(compiler), "build", PROBE, "--emit=asm", "-o", str(probe)],
                ROOT,
            )
            source, expected = fixture_text()
            root = work_path / "main.bh"
            root.write_text(source, encoding="utf-8")
            done = run([str(probe), "stream", str(root)], work_path)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            print(f"checker_lifetime: {exc}", file=sys.stderr)
            return 1

    text = done.stdout.decode("utf-8", "replace").strip()
    match = re.search(r"\blit_seq (\d+)\b", text)
    if match is None:
        print(f"checker_lifetime: no lit_seq in probe output: {text!r}",
              file=sys.stderr)
        return 1
    got = int(match.group(1))
    if f"ok 1 errors 0" not in text:
        print(f"checker_lifetime: streaming prepare failed: {text}",
              file=sys.stderr)
        return 1
    if got != expected:
        print(
            f"checker_lifetime: lit_seq has {got} entries after window rollback, "
            f"expected {expected}: {text}",
            file=sys.stderr,
        )
        return 1
    print(f"checker_lifetime: ok, lit_seq {got} matches {expected} literals")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
