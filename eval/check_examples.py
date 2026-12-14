#!/usr/bin/env python3
"""Check every task.md Example input against the Boofhead reference.

The task prompt shows the example to a solver, so a wrong example is a corpus
defect that the case files cannot catch. Each task's Example section must hold
an "Input" fenced block followed by an "Output" fenced block; a task with no
fenced pair is skipped and counted as unchecked.

Run from the repository root: python3 eval/check_examples.py
"""
import pathlib, subprocess, tempfile, shutil, os, sys, difflib

ROOT = pathlib.Path(__file__).resolve().parent.parent
TASKS = ROOT / "eval/tasks"
BOOFHEAD = ROOT / "boofhead"

def blocks(text):
    lines = text.splitlines()
    found = []
    i = 0
    label = ""
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            i += 1
            body = []
            while i < len(lines) and not lines[i].startswith("```"):
                body.append(lines[i])
                i += 1
            found.append((label, body))
            i += 1
            continue
        if line.strip():
            label = line.strip()
        i += 1
    return found

def example(text):
    if "## Example" not in text:
        return None
    part = text.split("## Example", 1)[1]
    found = blocks(part)
    inp = out = None
    for label, body in found:
        low = label.lower()
        if low.startswith("input"):
            inp = body
        elif low.startswith("output"):
            out = body
    if inp is None or out is None:
        return None
    return ("\n".join(inp) + "\n").encode(), ("\n".join(out) + "\n").encode()

def main():
    bad = 0
    checked = 0
    work = pathlib.Path(tempfile.mkdtemp(prefix="ex-"))
    for task in sorted(TASKS.iterdir()):
        pair = example((task / "task.md").read_text())
        if pair is None:
            continue
        data, want = pair
        d = work / task.name
        d.mkdir()
        shutil.copyfile(task / "ref/main.bh", d / "main.bh")
        build = subprocess.run([str(BOOFHEAD), "build", "main.bh", "--opt=2", "-o", "prog"],
                               cwd=d, env={**os.environ, "BOOFHEAD_CACHE": str(d / ".cache")},
                               capture_output=True)
        if build.returncode != 0:
            print(f"BUILD FAIL {task.name}\n{build.stdout.decode()[:500]}")
            bad += 1
            continue
        run = subprocess.run([str(d / "prog")], cwd=d, input=data, capture_output=True)
        checked += 1
        if run.returncode != 0 or run.stdout != want:
            bad += 1
            print(f"MISMATCH {task.name} exit {run.returncode}")
            print(" input:", data[:120])
            a = want.decode("utf-8", "replace").splitlines(keepends=True)
            b = run.stdout.decode("utf-8", "replace").splitlines(keepends=True)
            print("".join(difflib.unified_diff(a, b, "task.md", "ref"))[:1200])
    shutil.rmtree(work, ignore_errors=True)
    print(f"examples: {checked - bad}/{checked} match")
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
