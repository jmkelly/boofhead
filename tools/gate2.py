#!/usr/bin/env python3
"""Gate G2. Build the eight examples through the C backend and match recorded output.

Run from the repository root: python3 tools/gate2.py
It writes gates/G2.txt and exits non-zero on any difference.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CAIRN = ROOT / "cairn"
EXAMPLES = {
    "hello.crn": ("hello, cairn\n", 0),
    "sum.crn": ("total = 42\n", 0),
    "shapes.crn": ("1 2 27 0\n", 0),
    "tree.crn": ("total = 12\n", 0),
    "scan.crn": ("small total\n", 0),
    "owned.crn": ("1 0\n", 0),
    "arena.crn": ("acc = 2095104\n", 0),
    "parse.crn": ("num 12\nword ab\nnum 7\n", 0),
}


def run(argv: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        argv, cwd=ROOT, text=True, capture_output=True, timeout=timeout
    )


def main() -> int:
    lines: list[str] = []
    failures = 0
    started = time.monotonic()

    lint = run([sys.executable, "tools/speclint.py"])
    lines.append(f"speclint exit {lint.returncode}")
    if lint.returncode != 0:
        failures += 1
        lines.append(lint.stdout)
        lines.append(lint.stderr)

    lines.append("")
    lines.append("examples")
    check_time = 0.0
    for name, (want_out, want_code) in EXAMPLES.items():
        path = f"examples/{name}"
        t0 = time.monotonic()
        checked = run([str(CAIRN), "check", path])
        check_time += time.monotonic() - t0
        ran = run([str(CAIRN), "run", path])
        ok = (
            checked.returncode == 0
            and ran.returncode == want_code
            and ran.stdout == want_out
        )
        if not ok:
            failures += 1
        status = "PASS" if ok else "FAIL"
        lines.append(
            f"{status} {path}: exit {ran.returncode}, stdout {ran.stdout!r}"
        )
        if not ok:
            lines.append(f"  check exit {checked.returncode}")
            lines.append(f"  want exit {want_code}, stdout {want_out!r}")
            lines.append("  check stderr:")
            lines.extend("    " + line for line in checked.stderr.splitlines())
            lines.append("  run stderr:")
            lines.extend("    " + line for line in ran.stderr.splitlines())

    lines.append("")
    lines.append(f"check time for eight examples: {check_time:.3f}s")

    corpus_runner = ROOT / "tools" / "corpus.py"
    if corpus_runner.exists():
        corpus = run([sys.executable, str(corpus_runner)])
        lines.append("")
        lines.append(f"corpus exit {corpus.returncode}")
        lines.append(corpus.stdout)
        if corpus.returncode != 0:
            failures += 1
        if corpus.stderr:
            lines.append(corpus.stderr)
    else:
        lines.append("corpus runner missing: tools/corpus.py")

    lines.append("")
    lines.append(f"elapsed {time.monotonic() - started:.3f}s")
    lines.append("verdict: " + ("PASS" if failures == 0 else f"FAIL ({failures})"))

    text = "\n".join(lines) + "\n"
    (ROOT / "gates" / "G2.txt").write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
