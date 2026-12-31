#!/usr/bin/env python3
"""Gate G7: the native backend agrees with the C backend.

One program, two backends, the same observable result: stdout, exit status, and the
trap code when it traps. A case the native backend does not cover is counted as
unsupported with the reason the compiler gave, so the report says how far the backend
reaches instead of hiding a gap behind a pass.

`--self-host` also builds the compiler with `--emit=asm` three times, compares the
three binaries, and runs each one. That is the backend compiling its own compiler,
which is the outcome the gate exists to protect.

Run from the repository root:

  python3 tools/g7.py                 # every program both backends can be given
  python3 tools/g7.py --require-all   # also fail on anything unsupported
  python3 tools/g7.py --filter len    # only programs whose name contains "len"
  python3 tools/g7.py --record        # write gates/G7.txt
  python3 tools/g7.py --jobs 8        # faster, same report and order
  python3 tools/g7.py --self-host     # also the native compiler fixpoint
  python3 tools/g7.py --compiler build/dev   # judge a compiler that is not ./boofhead

Exit codes: 0 agreement on every program that compiled, 1 a difference or a self-host
difference, 3 a tooling failure. `--require-all` turns an unsupported program into a
difference.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
GATE = ROOT / "gates" / "G7.txt"
COMPILER = ROOT / "boofhead"
EXAMPLES = ROOT / "examples"
CORPUS = ROOT / "corpus"

sys.path.insert(0, str(TOOLS))
from examples import EXAMPLES as EXAMPLE_TABLE  # noqa: E402
TIMEOUT = 300
TRAP = re.compile(rb"T[0-9]{4}")
UNSUPPORTED = b"the asm backend does not cover"


class Failure(Exception):
    """A build, usage, or tooling failure. Reported, then exit 3."""


def run(argv: list, cwd: Path, extra: dict | None = None, stdin: bytes = b""):
    try:
        return subprocess.run(
            [str(arg) for arg in argv],
            cwd=str(cwd),
            env={**os.environ, **(extra or {})},
            input=stdin,
            capture_output=True,
            timeout=TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}")


def read(path: Path) -> bytes:
    return path.read_bytes() if path.exists() else b""


def case_env(case: Path) -> dict:
    env = dict(os.environ)
    path = case / "env.json"
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        env.update({str(k): str(v) for k, v in raw.items()})
    return env


def targets(needle: str) -> list[dict]:
    """The examples, then every corpus case that is not a diagnostic or a flag case."""
    found: list[dict] = []
    # Use the shared terminating example table; examples/webserver.bh is a
    # long-running server and has no non-interactive terminating mode.
    for filename in sorted(EXAMPLE_TABLE):
        path = EXAMPLES / filename
        name = f"examples/{filename}"
        if needle and needle not in name:
            continue
        found.append({"name": name, "root": path, "cwd": ROOT, "args": [],
                      "stdin": b"", "env": dict(os.environ), "cflags": []})
    for path in sorted(CORPUS.glob("**/main.bh")):
        case = path.parent
        name = f"corpus/{case.relative_to(CORPUS).as_posix()}"
        if needle and needle not in name:
            continue
        if any(
            (case / marker).exists()
            for marker in ("expect.jsonl", "build_flags", "run_flags", "test_flags")
        ):
            continue
        if (case / "deny_nondet").exists():
            continue
        args = []
        if (case / "args.json").exists():
            args = json.loads((case / "args.json").read_text(encoding="utf-8"))
        found.append({
            "name": name, "root": path, "cwd": case, "args": args,
            "stdin": read(case / "stdin"), "env": case_env(case), "cflags": [],
        })
    if not found:
        raise Failure(f"no program matches {needle!r}")
    return found


def observe(target: dict, backend: str, compiler: Path, opt: str = "") -> dict:
    """Run one program through one backend and return what an observer sees."""
    root = target["root"].relative_to(target["cwd"]).as_posix()
    argv = [compiler, "run", root, "--emit=" + backend]
    if opt:
        argv.append(f"--opt={opt}")
    argv += ["--", *target["args"]]
    done = run(argv, target["cwd"], target["env"], target["stdin"])
    stderr = done.stderr
    if done.returncode == 3 and UNSUPPORTED in stderr:
        return {"status": "unsupported", "why": stderr.decode("utf-8", "replace").strip()}
    if b"internal error: cannot " in stderr or b"internal error: cc failed" in stderr:
        return {"status": "broken", "why": stderr.decode("utf-8", "replace").strip()}
    trap = TRAP.search(stderr)
    return {
        "status": "ok",
        "stdout": done.stdout,
        "exit": done.returncode,
        "trap": trap.group(0) if trap else b"",
        "stderr": stderr,
    }


def compare(target: dict, compiler: Path, opt: str = "") -> dict:
    c = observe(target, "c", compiler)
    native = observe(target, "asm", compiler, opt)
    if c["status"] != "ok":
        return {"name": target["name"], "status": "broken",
                "why": f"the C backend failed: {c.get('why', c)}"}
    if native["status"] == "unsupported":
        return {"name": target["name"], "status": "unsupported",
                "why": native["why"].split("cover ", 1)[-1]}
    if native["status"] == "broken":
        return {"name": target["name"], "status": "broken", "why": native["why"]}
    problems = []
    if native["stdout"] != c["stdout"]:
        problems.append(f"stdout {native['stdout']!r}, want {c['stdout']!r}")
    if native["exit"] != c["exit"]:
        problems.append(f"exit {native['exit']}, want {c['exit']}")
    if native["trap"] != c["trap"]:
        problems.append(f"trap {native['trap']!r}, want {c['trap']!r}")
    if problems:
        return {"name": target["name"], "status": "difference",
                "why": "; ".join(problems)}
    if native["stderr"] != c["stderr"]:
        return {"name": target["name"], "status": "stderr", "why": "stderr differs"}
    return {"name": target["name"], "status": "ok"}


def self_host(compiler: Path, opt: str = "") -> tuple[list[str], bool]:
    """Build the compiler three times with the native backend and compare stages."""
    stages = []
    builder: Path = compiler
    for number in (1, 2, 3):
        target = ROOT / "build" / f"g7-self-{number}"
        build_argv = [builder, "build", "selfhost/main.bh", "--emit=asm",
                      "-o", target]
        if opt:
            build_argv.append(f"--opt={opt}")
        done = run(build_argv, ROOT, {"BOOFHEAD_KEEP_C": "1"})
        if done.returncode != 0:
            raise Failure(f"stage {number} build exited {done.returncode}: "
                          f"{done.stderr.decode('utf-8', 'replace').strip()}")
        stages.append((number, target))
        builder = target
    lines = [f"self-host: {len(stages)} native stages built"]
    same = True
    filecmp.clear_cache()
    for index in range(1, len(stages)):
        if not filecmp.cmp(stages[0][1], stages[index][1], shallow=False):
            same = False
            lines.append(f"self-host: stage {index + 1} differs from stage 1")
    if same:
        lines.append("self-host: stages 1, 2 and 3 are byte identical")
    ok = True
    for number, target in stages:
        done = run([target, "run", "examples/hello.bh", "--emit=asm", "--"], ROOT)
        if done.returncode != 0 or done.stdout != b"hello, boofhead\n":
            ok = False
            lines.append(f"self-host: stage {number} failed the hello smoke run")
    if ok:
        lines.append("self-host: every stage runs examples/hello.bh")
    return lines, same and ok


def report(results: list[dict]) -> list[str]:
    counts = Counter(result["status"] for result in results)
    covered = counts["ok"] + counts["stderr"]
    total = len(results)
    lines = [
        f"programs: {total}",
        f"agreement: {counts['ok']} clean, {counts['stderr']} differ in stderr text only",
        f"unsupported: {counts['unsupported']}",
        f"difference: {counts['difference']}",
        f"broken: {counts['broken']}",
        f"coverage: {covered} of {total} programs",
    ]
    for status in ("difference", "broken", "stderr"):
        for result in results:
            if result["status"] == status:
                lines.append(f"{status} {result['name']}: {result['why']}")
    reasons = Counter(
        result["why"] for result in results if result["status"] == "unsupported"
    )
    for reason, count in sorted(reasons.items(), key=lambda pair: (-pair[1], pair[0])):
        lines.append(f"unsupported ({count}): {reason}")
    return lines


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="g7.py", description=__doc__)
    parser.add_argument("--filter", default="", metavar="SUBSTR")
    parser.add_argument("--require-all", action="store_true",
                        help="fail on a program the native backend cannot compile")
    parser.add_argument("--record", action="store_true", help="write gates/G7.txt")
    parser.add_argument("--jobs", type=int, default=1, metavar="N",
                        help="run N programs at once, results stay in order")
    parser.add_argument("--self-host", action="store_true",
                        help="also build the compiler three times with --emit=asm")
    parser.add_argument("--compiler", default=str(COMPILER), metavar="PATH",
                        help="the compiler to judge, default ./boofhead")
    parser.add_argument("--opt", default="", metavar="LEVEL",
                        help="native optimiser level for the native side")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3
    started = time.monotonic()
    compiler = Path(opts.compiler).resolve()
    self_host_ok = True
    self_host_lines: list[str] = []
    try:
        chosen = targets(opts.filter)
        if opts.jobs > 1:
            with ThreadPoolExecutor(max_workers=opts.jobs) as pool:
                results = list(pool.map(
                    lambda t: compare(t, compiler, opts.opt), chosen))
        else:
            results = [compare(target, compiler, opts.opt) for target in chosen]
        if opts.self_host:
            self_host_lines, self_host_ok = self_host(compiler, opts.opt)
    except Failure as exc:
        sys.stderr.write(f"g7: {exc}\n")
        return 3
    lines = report(results)
    lines.append(f"native optimiser level: {opts.opt or '0'}")
    lines.extend(self_host_lines)
    failed = any(result["status"] in ("difference", "broken") for result in results)
    if not self_host_ok:
        failed = True
    if opts.require_all and any(r["status"] == "unsupported" for r in results):
        failed = True
    verdict = "difference" if failed else "agreement"
    lines.append(f"elapsed {time.monotonic() - started:.2f}s")
    lines.append(f"verdict: {verdict}")
    text = "\n".join(["G7 native backend", *lines]) + "\n"
    if opts.record:
        GATE.write_text(text, encoding="utf-8")
        print(f"recorded {GATE.relative_to(ROOT)}")
    print(text)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
