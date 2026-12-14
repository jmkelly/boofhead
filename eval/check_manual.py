#!/usr/bin/env python3
"""Enforce that the manual's Boofhead snippets still compile.

`eval/manual.md` is the only language reference the Boofhead arm of G9 gets, so a
snippet that does not compile costs a solver its whole attempt budget chasing a
defect in the manual. Every fenced block tagged `boofhead` is built here. A block
with no `fn main` is treated as a body fragment and built inside one.

Run from the repository root: python3 eval/check_manual.py
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
MANUAL = ROOT / "eval/manual.md"
BOOFHEAD = ROOT / "boofhead"
MODULES = ("io", "vec", "buf", "map", "str", "math", "sort", "mem", "time",
           "rand", "os", "test")
MAX_LINES = 240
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


def render(body):
    """The block as a buildable program, and whether it needed wrapping."""
    text = "\n".join(body) + "\n"
    if "fn main" in text:
        return text, False
    used = [name for name in MODULES
            if re.search(rf"\b{name}\.", text) and f"use {name};" not in text]
    head = "".join(f"use {name};\n" for name in used)
    body = "\n".join("  " + line if line.strip() else "" for line in body)
    return f"{head}\nfn main() -> i32 {{\n{body}\n  ret 0;\n}}\n", True


def build(where, text):
    (where / "main.bh").write_text(text, encoding="utf-8")
    return subprocess.run(
        [str(BOOFHEAD), "build", "main.bh", "-o", "prog"], cwd=where,
        env={**os.environ, "BOOFHEAD_CACHE": str(where / ".cache")},
        capture_output=True)


def main():
    if not MANUAL.exists():
        print(f"manual: {MANUAL.relative_to(ROOT)} is missing")
        return 1
    text = MANUAL.read_text(encoding="utf-8")
    lines = text.count("\n") + (0 if text.endswith("\n") else 1)
    if lines > MAX_LINES:
        print(f"manual: {lines} lines, over the {MAX_LINES} line budget. A solver has to "
              f"read this inside its attempt, so the budget is the point.")
        return 1
    found = blocks(text)
    work = pathlib.Path(tempfile.mkdtemp(prefix="manual-"))
    bad = 0
    fragments = 0
    for number, (line, body) in enumerate(found, 1):
        where = work / f"b{number}"
        where.mkdir()
        text, wrapped = render(body)
        result = build(where, text)
        if result.returncode == 0:
            fragments += wrapped
            continue
        if not wrapped:
            text, _ = render(body)
            retry = build(where, text)
            if retry.returncode == 0:
                fragments += 1
                continue
        bad += 1
        print(f"FAIL manual.md:{line} block {number}")
        print((result.stdout + result.stderr).decode("utf-8", "replace")[:700])
    shutil.rmtree(work, ignore_errors=True)
    print(f"manual: {len(found) - bad}/{len(found)} snippets build "
          f"({fragments} as fragments), {lines}/{MAX_LINES} lines")
    if not found:
        print("manual: no ```boofhead block to check; the check is vacuous")
        return 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
