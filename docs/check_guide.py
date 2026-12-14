#!/usr/bin/env python3
"""Check every Boofhead snippet in docs/GUIDE.md."""

import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "GUIDE.md"
BOOFHEAD = ROOT / "boofhead"
TAG = re.compile(r"^```boofhead\b")


def blocks(text):
    lines = text.splitlines()
    found = []
    i = 0
    while i < len(lines):
        if not TAG.match(lines[i]):
            i += 1
            continue
        start = i + 1
        i = start
        body = []
        while i < len(lines) and not lines[i].startswith("```"):
            body.append(lines[i])
            i += 1
        found.append((start, body))
        i += 1
    return found


def check(where, body):
    (where / "main.bh").write_text("\n".join(body) + "\n", encoding="utf-8")
    return subprocess.run(
        [str(BOOFHEAD), "check", "main.bh"], cwd=where,
        env={**os.environ, "BOOFHEAD_CACHE": str(where / ".cache")},
        capture_output=True)


def main():
    if not GUIDE.exists():
        print(f"guide: {GUIDE.relative_to(ROOT)} is missing")
        return 1
    found = blocks(GUIDE.read_text(encoding="utf-8"))
    if not found:
        print("guide: no ```boofhead block to check; the check is vacuous")
        return 1
    work = pathlib.Path(tempfile.mkdtemp(prefix="guide-"))
    try:
        for number, (line, body) in enumerate(found, 1):
            where = work / f"b{number}"
            where.mkdir()
            result = check(where, body)
            if result.returncode != 0:
                print(f"FAIL docs/GUIDE.md:{line} block {number}")
                print((result.stdout + result.stderr).decode("utf-8", "replace")[:700])
                return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"guide: {len(found)}/{len(found)} snippets check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
